# -*- coding: utf-8 -*-
"""
app.web.routers.search_router
=============================
期刊检索与 AI 联网核验路由：
提供期刊 9 项选刊核心指标检索、收录定级规则判定、候选词推荐及基于 OpenAlex/DOAJ/Gemini 的深度事实查证。
"""
import hmac
import threading
import time
from typing import Optional
from fastapi import APIRouter, Header, HTTPException, Query, Request

from app.config import get_refresh_api_token
from app.models.schemas import (
    ConflictVerifyResponseDTO,
    JournalSuggestResponseDTO,
    RefreshResponseDTO,
    SearchResponseDTO,
)
from app.services.catalog_service import suggest_journals
from app.services.journal_service import JournalService
from app.services.log_service import record_event

router = APIRouter(prefix="/api", tags=["选刊检索与深度核验"])

_REFRESH_RATE_LOCK = threading.Lock()
_REFRESH_LAST_TS = {}
_REFRESH_COOLDOWN_SEC = 2.0


def _extract_client_ip(request: Request) -> str:
    """提取真实客户端 IP：在 Nginx 本机反代 (127.0.0.1 / ::1) 场景下优先读取 X-Real-IP / X-Forwarded-For，避免所有公网用户共用同一限流桶。"""
    peer = (request.client.host if request.client else "") or ""
    if peer in ("127.0.0.1", "::1", "localhost", ""):
        x_real_ip = (request.headers.get("x-real-ip") or "").strip()
        if x_real_ip:
            return x_real_ip
        xff = (request.headers.get("x-forwarded-for") or "").strip()
        if xff:
            first_ip = xff.split(",")[0].strip()
            if first_ip:
                return first_ip
    return peer or "unknown"


def _guard_online_quota(request: Request, refresh_token: Optional[str]) -> None:
    """共享的联网配额保护：校验可选访问口令 (X-Refresh-Token) 与同 IP 冷却限流。"""
    expected_token = get_refresh_api_token()
    if expected_token:
        provided = (refresh_token or "").strip()
        if not provided or not hmac.compare_digest(provided, expected_token):
            raise HTTPException(status_code=401, detail="联网核验需要有效的访问口令 (X-Refresh-Token)")

    client_ip = _extract_client_ip(request)
    now = time.monotonic()
    with _REFRESH_RATE_LOCK:
        last_ts = _REFRESH_LAST_TS.get(client_ip, 0.0)
        if now - last_ts < _REFRESH_COOLDOWN_SEC:
            raise HTTPException(status_code=429, detail="请求过于频繁，请稍候再试")
        _REFRESH_LAST_TS[client_ip] = now
        if len(_REFRESH_LAST_TS) > 1000:
            cutoff = now - 60.0
            for k in [k for k, v in _REFRESH_LAST_TS.items() if v < cutoff]:
                _REFRESH_LAST_TS.pop(k, None)


@router.get("/search/suggest", response_model=JournalSuggestResponseDTO)
def api_search_suggest(
    request: Request,
    q: str = Query("", description="模糊检索关键词（刊名、简称、ISSN、CN、主办单位）"),
    limit: int = Query(12, ge=1, le=30, description="最多返回建议条数"),
):
    """模糊检索实时联想接口：跨广中医308号目录、中文核心/CSCD/CSSCI及中科院分区库返回高相关候选期刊。"""
    query_str = (q or "").strip()
    if not query_str:
        return {"query": "", "total": 0, "suggestions": []}
    t0 = time.perf_counter()
    try:
        items = suggest_journals(query_str, limit=limit)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        # 联想请求高频触发，仅记录异常或慢查询（>= 500ms）以保持日志清晰可读
        if elapsed_ms >= 500.0:
            record_event(
                "suggest",
                query=query_str,
                status_code=200,
                duration_ms=elapsed_ms,
                ok=True,
                level="warning",
                result_type=f"slow({len(items)})",
                client_ip=_extract_client_ip(request),
            )
        return {"query": query_str, "total": len(items), "suggestions": items}
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        record_event(
            "suggest",
            query=query_str,
            status_code=500,
            duration_ms=elapsed_ms,
            ok=False,
            level="error",
            result_type="exception",
            error=f"{type(exc).__name__}: {exc}",
            client_ip=_extract_client_ip(request),
        )
        raise


@router.get("/search", response_model=SearchResponseDTO)
def api_search(
    request: Request,
    q: str = Query(..., description="期刊名称、ISSN、CN 或 索引关键词"),
    user_id: Optional[str] = Header(None, alias="X-User-ID"),
    uid: Optional[str] = Query(None, alias="user_id"),
):
    """核心检索接口：输入期刊名/ISSN/CN/索引规则，返回 9 项选刊核心数据。"""
    t0 = time.perf_counter()
    client_ip = _extract_client_ip(request)
    query_str = (q or "").strip()
    if not query_str:
        record_event(
            "search",
            query="",
            status_code=400,
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            ok=False,
            level="warning",
            result_type="bad_request",
            error="查询关键词不能为空",
            client_ip=client_ip,
        )
        raise HTTPException(status_code=400, detail="查询关键词不能为空")

    effective_uid = uid or user_id
    try:
        result = JournalService.search(query_str, auto_track=True, user_id=effective_uid)
    except Exception as exc:
        record_event(
            "search",
            query=query_str,
            status_code=500,
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            ok=False,
            level="error",
            result_type="exception",
            error=f"{type(exc).__name__}: {exc}",
            client_ip=client_ip,
        )
        raise

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    rtype = str(result.get("type") or "")
    data_obj = result.get("data") if isinstance(result.get("data"), dict) else {}
    confidence = str(
        data_obj.get("confidence_status")
        or (data_obj.get("gzucms_level_meta") or {}).get("confidence")
        or ""
    )
    if rtype == "error":
        err_msg = result.get("message", "检索失败")
        record_event(
            "search",
            query=query_str,
            status_code=400,
            duration_ms=elapsed_ms,
            ok=False,
            level="error",
            result_type=rtype,
            error=err_msg,
            client_ip=client_ip,
        )
        raise HTTPException(status_code=400, detail=err_msg)

    is_not_found = rtype in ("not_found", "empty") or (rtype == "journal" and not data_obj)
    record_event(
        "search",
        query=query_str,
        status_code=200,
        duration_ms=elapsed_ms,
        ok=True,
        level="warning" if (is_not_found or confidence == "doubtful") else "info",
        result_type=rtype or "ok",
        confidence=confidence,
        error="未命中收录期刊" if is_not_found else "",
        client_ip=client_ip,
    )
    return result


@router.post("/refresh", response_model=RefreshResponseDTO)
def api_refresh(
    request: Request,
    q: str = Query(..., description="待联网查证的期刊名称"),
    refresh_token: Optional[str] = Header(None, alias="X-Refresh-Token"),
):
    """聚合 Google Gemini 与 OpenAlex / DOAJ 开放学术生态，联网核验指标并自动回写知识库。"""
    t0 = time.perf_counter()
    client_ip = _extract_client_ip(request)
    query_str = (q or "").strip()
    if not query_str:
        raise HTTPException(status_code=400, detail="期刊名称不能为空")

    try:
        _guard_online_quota(request, refresh_token)
        success, res = JournalService.refresh(query_str)
    except HTTPException as exc:
        record_event(
            "refresh",
            query=query_str,
            status_code=exc.status_code,
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            ok=False,
            level="warning" if exc.status_code in (401, 429) else "error",
            result_type="http_error",
            error=str(exc.detail),
            client_ip=client_ip,
        )
        raise
    except Exception as exc:
        record_event(
            "refresh",
            query=query_str,
            status_code=500,
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            ok=False,
            level="error",
            result_type="exception",
            error=f"{type(exc).__name__}: {exc}",
            client_ip=client_ip,
        )
        raise

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if not success:
        err_msg = res.get("error", "联网核验未完成，请检查配置或网络状态")
        record_event(
            "refresh",
            query=query_str,
            status_code=400,
            duration_ms=elapsed_ms,
            ok=False,
            level="error",
            result_type="failed",
            error=err_msg,
            client_ip=client_ip,
        )
        raise HTTPException(status_code=400, detail=err_msg)

    record_event(
        "refresh",
        query=query_str,
        status_code=200,
        duration_ms=elapsed_ms,
        ok=True,
        level="info",
        result_type="verified",
        client_ip=client_ip,
    )
    return res


@router.post("/verify-conflict", response_model=ConflictVerifyResponseDTO)
def api_verify_conflict(
    request: Request,
    q: str = Query(..., description="存在冲突或高风险状态、需定向联网多重校验的期刊名称或 ISSN"),
    refresh_token: Optional[str] = Header(None, alias="X-Refresh-Token"),
):
    """冲突/高风险时的定向联网多重校验：按需触发，返回分级来源证据链，绝不自动升级或改写本地官方定级。"""
    t0 = time.perf_counter()
    client_ip = _extract_client_ip(request)
    query_str = (q or "").strip()
    if not query_str:
        raise HTTPException(status_code=400, detail="期刊名称不能为空")

    try:
        _guard_online_quota(request, refresh_token)
        success, res = JournalService.verify_conflict(query_str)
    except HTTPException as exc:
        record_event(
            "verify_conflict",
            query=query_str,
            status_code=exc.status_code,
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            ok=False,
            level="warning" if exc.status_code in (401, 429) else "error",
            result_type="http_error",
            error=str(exc.detail),
            client_ip=client_ip,
        )
        raise
    except Exception as exc:
        record_event(
            "verify_conflict",
            query=query_str,
            status_code=500,
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            ok=False,
            level="error",
            result_type="exception",
            error=f"{type(exc).__name__}: {exc}",
            client_ip=client_ip,
        )
        raise

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if not success:
        err_msg = res.get("error", "联网多重校验未完成，请检查配置或网络状态")
        record_event(
            "verify_conflict",
            query=query_str,
            status_code=400,
            duration_ms=elapsed_ms,
            ok=False,
            level="error",
            result_type="failed",
            error=err_msg,
            client_ip=client_ip,
        )
        raise HTTPException(status_code=400, detail=err_msg)

    record_event(
        "verify_conflict",
        query=query_str,
        status_code=200,
        duration_ms=elapsed_ms,
        ok=True,
        level="info",
        result_type="verified",
        client_ip=client_ip,
    )
    return res
