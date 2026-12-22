# -*- coding: utf-8 -*-
"""
app.web.routers.logs_router
===========================
运行日志只读查看与清理路由：
方便开发者查看每次查询、联网核验的耗时、状态与报错信息，辅助排障与迭代优化。
"""
import hmac
from typing import Optional
from fastapi import APIRouter, Header, HTTPException, Query

from app.config import get_refresh_api_token
from app.services.log_service import clear_logs, list_logs

router = APIRouter(prefix="/api", tags=["运行日志"])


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
    expected_token = get_refresh_api_token()
    if expected_token:
        provided = (refresh_token or "").strip()
        if not provided or not hmac.compare_digest(provided, expected_token):
            raise HTTPException(status_code=401, detail="清空日志需要有效的访问口令 (X-Refresh-Token)")
    cleared = clear_logs()
    return {"status": "ok", "cleared": cleared}
