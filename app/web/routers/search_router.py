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
    q: str = Query("", description="模糊检索关键词（刊名、简称、ISSN、CN、主办单位）"),
    limit: int = Query(12, ge=1, le=30, description="最多返回建议条数"),
):
    """模糊检索实时联想接口：跨广中医308号目录、中文核心/CSCD/CSSCI及中科院分区库返回高相关候选期刊。"""
    query_str = (q or "").strip()
    if not query_str:
        return {"query": "", "total": 0, "suggestions": []}
    items = suggest_journals(query_str, limit=limit)
    return {"query": query_str, "total": len(items), "suggestions": items}


@router.get("/search", response_model=SearchResponseDTO)
def api_search(
    q: str = Query(..., description="期刊名称、ISSN、CN 或 索引关键词"),
    user_id: Optional[str] = Header(None, alias="X-User-ID"),
    uid: Optional[str] = Query(None, alias="user_id"),
):
    """核心检索接口：输入期刊名/ISSN/CN/索引规则，返回 9 项选刊核心数据。"""
    query_str = (q or "").strip()
    if not query_str:
        raise HTTPException(status_code=400, detail="查询关键词不能为空")

    effective_uid = uid or user_id
    result = JournalService.search(query_str, auto_track=True, user_id=effective_uid)
    if result.get("type") == "error":
        raise HTTPException(status_code=400, detail=result.get("message", "检索失败"))

    return result


@router.post("/refresh", response_model=RefreshResponseDTO)
def api_refresh(
    request: Request,
    q: str = Query(..., description="待联网查证的期刊名称"),
    refresh_token: Optional[str] = Header(None, alias="X-Refresh-Token"),
):
    """聚合 Google Gemini 与 OpenAlex / DOAJ 开放学术生态，联网核验指标并自动回写知识库。"""
    query_str = (q or "").strip()
    if not query_str:
        raise HTTPException(status_code=400, detail="期刊名称不能为空")

    _guard_online_quota(request, refresh_token)

    success, res = JournalService.refresh(query_str)
    if not success:
        raise HTTPException(
            status_code=400,
            detail=res.get("error", "联网核验未完成，请检查配置或网络状态"),
        )
    return res


@router.post("/verify-conflict", response_model=ConflictVerifyResponseDTO)
def api_verify_conflict(
    request: Request,
    q: str = Query(..., description="存在冲突或高风险状态、需定向联网多重校验的期刊名称或 ISSN"),
    refresh_token: Optional[str] = Header(None, alias="X-Refresh-Token"),
):
    """冲突/高风险时的定向联网多重校验：按需触发，返回分级来源证据链，绝不自动升级或改写本地官方定级。"""
    query_str = (q or "").strip()
    if not query_str:
        raise HTTPException(status_code=400, detail="期刊名称不能为空")

    _guard_online_quota(request, refresh_token)

    success, res = JournalService.verify_conflict(query_str)
    if not success:
        raise HTTPException(
            status_code=400,
            detail=res.get("error", "联网多重校验未完成，请检查配置或网络状态"),
        )
    return res
