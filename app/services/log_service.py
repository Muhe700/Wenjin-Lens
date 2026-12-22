# -*- coding: utf-8 -*-
"""
app.services.log_service
========================
轻量级运行日志服务：
- 线程安全地将每次查询、联网核验与未捕获异常写入 data/logs/runtime.jsonl
- 内存保留最近 500 条记录，启动时自动回放，查询接口毫秒级响应
- 单文件超过 5 MB 自动轮转（保留 1 份 .1 备份），避免磁盘无限增长
- 严禁记录 API Key、Token 或请求头等敏感信息
"""
import collections
import datetime
import json
import os
import threading
from typing import Any, Dict, List, Optional

from app.config import LOG_DATA_DIR

_MAX_MEMORY_ITEMS = 500
_MAX_FILE_BYTES = 5 * 1024 * 1024

_LOCK = threading.Lock()
_BUFFER: collections.deque = collections.deque(maxlen=_MAX_MEMORY_ITEMS)
_LOADED = False


def get_runtime_log_path() -> str:
    os.makedirs(LOG_DATA_DIR, exist_ok=True)
    return os.path.join(LOG_DATA_DIR, "runtime.jsonl")


def _ensure_loaded_locked() -> None:
    global _LOADED
    if _LOADED:
        return
    _LOADED = True
    path = get_runtime_log_path()
    if not os.path.exists(path):
        return
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()
        for line in lines[-_MAX_MEMORY_ITEMS:]:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    _BUFFER.append(item)
            except Exception:
                continue
    except Exception:
        pass


def _rotate_if_needed_locked(path: str) -> None:
    try:
        if os.path.exists(path) and os.path.getsize(path) >= _MAX_FILE_BYTES:
            backup = path + ".1"
            if os.path.exists(backup):
                os.remove(backup)
            os.replace(path, backup)
    except Exception:
        pass


def _truncate(value: Any, max_len: int) -> str:
    if value is None:
        return ""
    s = str(value).strip()
    if len(s) > max_len:
        return s[: max_len - 1] + "…"
    return s


def record_event(
    event: str,
    *,
    query: str = "",
    status_code: int = 200,
    duration_ms: float = 0.0,
    ok: bool = True,
    level: Optional[str] = None,
    result_type: str = "",
    confidence: str = "",
    error: str = "",
    client_ip: str = "",
) -> Dict[str, Any]:
    """记录一条结构化运行日志。"""
    if level not in ("info", "warning", "error"):
        if not ok or status_code >= 500:
            level = "error"
        elif status_code >= 400 or result_type in ("not_found", "doubtful") or error:
            level = "warning"
        else:
            level = "info"

    entry: Dict[str, Any] = {
        "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "event": _truncate(event, 40),
        "level": level,
        "query": _truncate(query, 120),
        "status_code": int(status_code),
        "duration_ms": round(float(duration_ms), 1),
        "ok": bool(ok),
        "result_type": _truncate(result_type, 32),
        "confidence": _truncate(confidence, 24),
        "error": _truncate(error, 400),
        "client_ip": _truncate(client_ip, 64),
    }

    with _LOCK:
        _ensure_loaded_locked()
        _BUFFER.append(entry)
        path = get_runtime_log_path()
        _rotate_if_needed_locked(path)
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception:
            pass

    return entry


def list_logs(
    *,
    level: str = "",
    event: str = "",
    q: str = "",
    limit: int = 100,
) -> Dict[str, Any]:
    """查询最近运行日志与统计摘要（最新记录在前）。"""
    lvl = (level or "").strip().lower()
    evt = (event or "").strip().lower()
    kw = (q or "").strip().lower()
    cap = max(1, min(int(limit or 100), _MAX_MEMORY_ITEMS))

    with _LOCK:
        _ensure_loaded_locked()
        snapshot: List[Dict[str, Any]] = list(_BUFFER)

    total = len(snapshot)
    error_count = sum(1 for x in snapshot if x.get("level") == "error")
    warning_count = sum(1 for x in snapshot if x.get("level") == "warning")
    avg_ms = round(
        sum(float(x.get("duration_ms") or 0.0) for x in snapshot) / total, 1
    ) if total else 0.0

    filtered: List[Dict[str, Any]] = []
    for item in reversed(snapshot):
        if lvl and lvl != "all" and item.get("level") != lvl:
            continue
        if evt and evt != "all" and (item.get("event") or "").lower() != evt:
            continue
        if kw:
            haystack = " ".join([
                str(item.get("query") or ""),
                str(item.get("error") or ""),
                str(item.get("event") or ""),
                str(item.get("result_type") or ""),
            ]).lower()
            if kw not in haystack:
                continue
        filtered.append(item)
        if len(filtered) >= cap:
            break

    return {
        "summary": {
            "total": total,
            "error_count": error_count,
            "warning_count": warning_count,
            "avg_ms": avg_ms,
        },
        "items": filtered,
    }


def clear_logs() -> int:
    """清空内存缓存与磁盘运行日志，返回清除条数。"""
    with _LOCK:
        _ensure_loaded_locked()
        cleared = len(_BUFFER)
        _BUFFER.clear()
        path = get_runtime_log_path()
        try:
            if os.path.exists(path):
                with open(path, "w", encoding="utf-8"):
                    pass
        except Exception:
            pass
    return cleared
