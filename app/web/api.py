# -*- coding: utf-8 -*-
"""
app.web.api
===========
FastAPI Web API 核心服务入口：
采用模块化路由器架构，聚合选刊检索、台账决策、目录统计及静态前端资源。
各模块之间通过标准 RESTful 接口与 Pydantic 契约规范传输数据。
"""
import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from fastapi.responses import FileResponse, JSONResponse, Response

from app.config import get_cors_allow_origins
from app.services.log_service import record_event
from app.web.routers import catalog_router, search_router, track_router
from app.web.routers.logs_router import router as logs_router

app = FastAPI(
    title="文津·选刊助手 API (Wenjin-Lens)",
    description="面向高校教师与学术研究者的智能选刊与期刊等级核验 API 服务（模块化微内核架构）",
    version="2.4.0",
)

from starlette.middleware.gzip import GZipMiddleware

# 跨域策略：默认允许任意来源但关闭凭据透传（兼容 X-User-ID 自定义头，避免 wildcard + credentials 风险）
allow_origins = get_cors_allow_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=(allow_origins != ["*"]),
    allow_methods=["*"],
    allow_headers=["*"],
)

# 开启 GZip 压缩，大幅减少全景索引库及筛选列表等大体积 JSON 的网络传输耗时
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.exception_handler(Exception)
async def global_exception_handler(request, exc: Exception):
    """捕获未处理异常并写入运行日志，便于排障且不泄露敏感栈信息。"""
    query = request.query_params.get("q", "") if request.query_params else ""
    client_ip = (
        (request.headers.get("x-real-ip") or "").strip()
        or (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        or (request.client.host if request.client else "unknown")
    )
    record_event(
        "http_error",
        query=query or request.url.path,
        status_code=500,
        duration_ms=0.0,
        ok=False,
        level="error",
        result_type="exception",
        error=f"{type(exc).__name__}: {exc}",
        client_ip=client_ip,
    )
    return JSONResponse(status_code=500, content={"detail": f"服务内部错误：{type(exc).__name__}"})


# 挂载各领域模块化路由器
app.include_router(search_router)
app.include_router(track_router)
app.include_router(catalog_router)
app.include_router(logs_router)

# 挂载静态 Web 资源目录
static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

# 挂载 favicon.ico 响应，防止浏览器 404
@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    fav_path = os.path.join(static_dir, "favicon.ico")
    if os.path.exists(fav_path):
        return FileResponse(fav_path)
    logo_path = os.path.join(static_dir, "images", "logo.jpg")
    if os.path.exists(logo_path):
        return FileResponse(logo_path, media_type="image/jpeg")
    return Response(status_code=204)

if os.path.exists(static_dir):
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")
