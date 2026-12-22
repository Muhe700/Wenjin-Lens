# -*- coding: utf-8 -*-
"""
app.web.routers.logs_router
===========================
运行日志与意见反馈路由：
方便开发者查看每次查询的耗时/状态/报错，以及直接读取、处理用户提交的意见反馈。
"""
import hmac
from typing import Optional
from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field

from app.config import get_refresh_api_token
from app.services.feedback_service import (
    add_feedback,
    delete_feedback,
    list_feedback,
    update_feedback_status,
)
from app.services.log_service import clear_logs, list_logs

router = APIRouter(prefix="/api", tags=["运行日志与意见反馈"])


def _require_optional_token(refresh_token: Optional[str]) -> None:
    expected_token = get_refresh_api_token()
    if expected_token:
        provided = (refresh_token or "").strip()
        if not provided or not hmac.compare_digest(provided, expected_token):
            raise HTTPException(status_code=401, detail="需要有效的访问口令 (X-Refresh-Token)")


class FeedbackCreateRequest(BaseModel):
    category: str = Field("ui", description="反馈分类：bug / ui / data / feature / other")
    content: str = Field(..., min_length=1, max_length=1000, description="反馈内容")
    contact: str = Field("", max_length=100, description="可选联系方式或备注")
    page_context: str = Field("", max_length=200, description="提交时的页面上下文")


class FeedbackStatusRequest(BaseModel):
    status: str = Field(..., description="状态：open / done")


@router.get("/logs")
def api_get_logs(
    level: str = Query("", description="过滤级别：info / warning / error"),
    event: str = Query("", description="过滤事件：search / suggest / refresh / verify_conflict / http_error"),
    q: str = Query("", description="按查询词、错误消息或事件关键词过滤"),
    limit: int = Query(100, ge=1, le=500, description="最多返回条数"),
):
    """获取最近的运行日志与统计摘要（最新在前）。"""
    return list_logs(level=level, event=event, q=q, limit=limit)


@router.delete("/logs")
def api_clear_logs(
    refresh_token: Optional[str] = Header(None, alias="X-Refresh-Token"),
):
    """清空运行日志。若服务端配置了 REFRESH_API_TOKEN，则需携带有效 X-Refresh-Token。"""
    _require_optional_token(refresh_token)
    cleared = clear_logs()
    return {"status": "ok", "cleared": cleared}


@router.get("/feedback")
def api_get_feedback(
    status: str = Query("", description="过滤状态：open / done"),
    limit: int = Query(100, ge=1, le=300, description="最多返回条数"),
):
    """获取用户意见反馈列表与统计（最新在前）。"""
    return list_feedback(status=status, limit=limit)


@router.post("/feedback")
def api_create_feedback(payload: FeedbackCreateRequest):
    """提交一条新的意见反馈。"""
    try:
        item = add_feedback(
            content=payload.content,
            category=payload.category,
            contact=payload.contact,
            page_context=payload.page_context,
        )
        return {"status": "ok", "item": item}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.patch("/feedback/{feedback_id}")
def api_update_feedback(
    feedback_id: str,
    payload: FeedbackStatusRequest,
    refresh_token: Optional[str] = Header(None, alias="X-Refresh-Token"),
):
    """更新反馈处理状态（open / done）。"""
    _require_optional_token(refresh_token)
    try:
        item = update_feedback_status(feedback_id, payload.status)
        return {"status": "ok", "item": item}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/feedback/{feedback_id}")
def api_delete_feedback(
    feedback_id: str,
    refresh_token: Optional[str] = Header(None, alias="X-Refresh-Token"),
):
    """删除一条反馈记录。"""
    _require_optional_token(refresh_token)
    ok = delete_feedback(feedback_id)
    if not ok:
        raise HTTPException(status_code=404, detail="未找到该条反馈")
    return {"status": "ok", "deleted": feedback_id}
