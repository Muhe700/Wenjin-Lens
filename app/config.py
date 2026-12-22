# -*- coding: utf-8 -*-
"""
app.config
==========
全局配置管理与文件路径解析服务。
统一管理 data/、config/ 与环境变量的加载，支持向后兼容。
"""
import json
import os
import sys

def get_project_root():
    """获取项目根目录绝对路径（兼容 PyInstaller 打包与常规运行）。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    # app/config.py 的父目录的父目录即为项目根目录
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PROJECT_ROOT = get_project_root()
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
RAW_DATA_DIR = os.path.join(DATA_DIR, "raw")
CATALOG_DATA_DIR = os.path.join(DATA_DIR, "catalog")
KB_DATA_DIR = os.path.join(DATA_DIR, "kb")
TRACK_DATA_DIR = os.path.join(DATA_DIR, "track")
LOG_DATA_DIR = os.path.join(DATA_DIR, "logs")
CONFIG_DIR = os.path.join(PROJECT_ROOT, "config")

# 确保运行时目录存在
for d in (DATA_DIR, RAW_DATA_DIR, CATALOG_DATA_DIR, KB_DATA_DIR, TRACK_DATA_DIR, LOG_DATA_DIR, CONFIG_DIR):
    os.makedirs(d, exist_ok=True)


def get_catalog_json_path():
    """获取检索目录 JSON 路径（优先 data/catalog/，后向兼容根目录）。"""
    primary = os.path.join(CATALOG_DATA_DIR, "journal_catalog.json")
    if os.path.exists(primary):
        return primary
    fallback = os.path.join(PROJECT_ROOT, "journal_catalog.json")
    if os.path.exists(fallback):
        return fallback
    return primary


def get_catalog_csv_path():
    """获取检索目录 CSV 路径。"""
    primary = os.path.join(CATALOG_DATA_DIR, "journal_catalog.csv")
    if os.path.exists(primary):
        return primary
    fallback = os.path.join(PROJECT_ROOT, "journal_catalog.csv")
    if os.path.exists(fallback):
        return fallback
    return primary


def get_kb_json_path():
    """获取知识库 JSON 路径（优先 data/kb/，后向兼容根目录）。"""
    primary = os.path.join(KB_DATA_DIR, "journal_kb.json")
    if os.path.exists(primary):
        return primary
    fallback = os.path.join(PROJECT_ROOT, "journal_kb.json")
    if os.path.exists(fallback):
        return fallback
    return primary


import re

def sanitize_user_id(user_id=None):
    """清理并校验 user_id，防范路径穿越攻击。"""
    if not user_id:
        return "default"
    s = str(user_id).strip()
    cleaned = re.sub(r"[^\w\-\u4e00-\u9fa5]", "_", s)
    cleaned = cleaned.strip("_")
    cleaned = cleaned[:64]
    return cleaned if cleaned else "default"


def get_config_json_path():
    """获取配置文件路径（优先 config/config.json，后向兼容根目录）。"""
    primary = os.path.join(CONFIG_DIR, "config.json")
    if os.path.exists(primary):
        return primary
    fallback = os.path.join(PROJECT_ROOT, "config.json")
    if os.path.exists(fallback):
        return fallback
    return primary


def load_config_data():
    """加载配置 JSON 文件数据字典。"""
    cfg_file = get_config_json_path()
    if os.path.exists(cfg_file):
        try:
            with open(cfg_file, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def get_api_key(explicit_key=None):
    """安全读取 API Key：
    优先级：命令行显式指定 > 系统环境变量 GEMINI_API_KEY > config/config.json > None。
    物理隔离保障：不在代码或公共仓库留存任何明文 Key。"""
    if explicit_key and explicit_key.strip():
        return explicit_key.strip()
    key = os.getenv("GEMINI_API_KEY")
    if key and key.strip():
        return key.strip()
    data = load_config_data()
    val = data.get("gemini_api_key", "").strip()
    if val and val != "YOUR_GEMINI_API_KEY_HERE":
        return val
    return None


def get_proxy():
    """读取本地网络代理设置：
    优先级：config.json 中的 proxy > 系统环境变量 HTTPS_PROXY / HTTP_PROXY > None。"""
    data = load_config_data()
    val = data.get("proxy", "").strip()
    if val:
        return val
    for env_k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        env_val = os.getenv(env_k)
        if env_val and env_val.strip():
            return env_val.strip()
    return None


def get_gemini_base_url():
    """获取 Gemini API 基础接入点地址（支持 Cloudflare Worker / 自建反向代理）。
    优先级：环境变量 GEMINI_BASE_URL > config.json 中的 gemini_base_url > 官方默认端点。
    """
    env_url = os.getenv("GEMINI_BASE_URL")
    if env_url and env_url.strip():
        return env_url.strip().rstrip("/")
    data = load_config_data()
    val = data.get("gemini_base_url", "").strip()
    if val:
        return val.rstrip("/")
    return "https://generativelanguage.googleapis.com"


def get_tavily_api_key(explicit_key=None):
    """安全读取 Tavily Search API Key（用于免绑卡实时联网检索）：
    优先级：显式参数 > 系统环境变量 TAVILY_API_KEY > config/config.json > None。"""
    if explicit_key and explicit_key.strip():
        return explicit_key.strip()
    key = os.getenv("TAVILY_API_KEY")
    if key and key.strip():
        return key.strip()
    data = load_config_data()
    val = data.get("tavily_api_key", "").strip()
    if val and val != "YOUR_TAVILY_API_KEY_HERE":
        return val
    return None


def get_gemini_proxy_token():
    """读取 Cloudflare Worker 反代私有口令 (X-Proxy-Token)：
    优先级：环境变量 GEMINI_PROXY_TOKEN > config/config.json 中的 gemini_proxy_token > None。"""
    env_tok = os.getenv("GEMINI_PROXY_TOKEN")
    if env_tok and env_tok.strip():
        return env_tok.strip()
    data = load_config_data()
    val = str(data.get("gemini_proxy_token", "") or "").strip()
    return val or None


def get_refresh_api_token():
    """可选的 /api/refresh 访问口令，防止公开部署时被恶意消耗外部 API 额度。"""
    env_tok = os.getenv("REFRESH_API_TOKEN")
    if env_tok and env_tok.strip():
        return env_tok.strip()
    data = load_config_data()
    val = str(data.get("refresh_api_token", "") or "").strip()
    return val or None


def get_cors_allow_origins():
    """读取 CORS 允许来源列表，支持通过环境变量 CORS_ALLOW_ORIGINS（逗号分隔）收紧。"""
    raw = os.getenv("CORS_ALLOW_ORIGINS", "*").strip()
    if not raw or raw == "*":
        return ["*"]
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    return origins or ["*"]


def get_track_dir():
    """动态获取追踪台账根目录（兼容运行时及测试 monkeypatch）。"""
    return TRACK_DATA_DIR


def get_track_csv_path(user_id=None):
    """获取追踪表 CSV 路径（统一存放在 data/track/ 或 data/track/users/{user_id}/）。"""
    track_dir = get_track_dir()
    uid = sanitize_user_id(user_id)
    if uid == "default":
        return os.path.join(track_dir, "journal_track.csv")
    user_dir = os.path.join(track_dir, "users", uid)
    os.makedirs(user_dir, exist_ok=True)
    return os.path.join(user_dir, "journal_track.csv")


def get_track_xlsx_path(user_id=None):
    """获取追踪表 Excel 路径（统一存放在 data/track/ 或 data/track/users/{user_id}/）。"""
    track_dir = get_track_dir()
    uid = sanitize_user_id(user_id)
    if uid == "default":
        return os.path.join(track_dir, "journal_track.xlsx")
    user_dir = os.path.join(track_dir, "users", uid)
    os.makedirs(user_dir, exist_ok=True)
    return os.path.join(user_dir, "journal_track.xlsx")

