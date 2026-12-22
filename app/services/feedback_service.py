# -*- coding: utf-8 -*-
"""
app.services.feedback_service
=============================
轻量级意见反馈服务：
- 将用户提交的 Bug、界面排版、数据或功能建议持久化到 data/logs/feedback.jsonl
- 线程安全读写，方便开发者在页面中直接查看、标记处理状态与跟进修改
"""
import datetime
import json
import os
import threading
import uuid
from typing import Any, Dict, List

from app.config import LOG_DATA_DIR

_LOCK = threading.Lock()
_VALID_CATEGORIES = ("bug", "ui", "data", "feature", "other")
_VALID_STATUSES = ("open", "done")


def get_feedback_path() -> str:
    os.makedirs(LOG_DATA_DIR, exist_ok=True)
    return os.path.join(LOG_DATA_DIR, "feedback.jsonl")


def _truncate(value: Any, max_len: int) -> str:
    if value is None:
        return ""
    s = str(value).strip()
    if len(s) > max_len:
        return s[: max_len - 1] + "…"
    return s


def _read_all_locked() -> List[Dict[str, Any]]:
    path = get_feedback_path()
    if not os.path.exists(path):
        return []
    items: List[Dict[str, Any]] = []
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict) and obj.get("id"):
                        items.append(obj)
                except Exception:
                    continue
    except Exception:
        pass
    return items


def _write_all_locked(items: List[Dict[str, Any]]) -> None:
    path = get_feedback_path()
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        for item in items:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
    os.replace(tmp_path, path)


def add_feedback(
    *,
    content: str,
    category: str = "ui",
    contact: str = "",
    page_context: str = "",
) -> Dict[str, Any]:
    clean_content = _truncate(content, 1000)
    if not clean_content:
        raise ValueError("反馈内容不能为空")

    cat = (category or "ui").strip().lower()
    if cat not in _VALID_CATEGORIES:
        cat = "other"

    entry: Dict[str, Any] = {
        "id": uuid.uuid4().hex[:10],
        "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "category": cat,
        "content": clean_content,
        "contact": _truncate(contact, 100),
        "page_context": _truncate(page_context, 200),
        "status": "open",
    }

    with _LOCK:
        path = get_feedback_path()
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def list_feedback(*, status: str = "", limit: int = 100) -> Dict[str, Any]:
    st = (status or "").strip().lower()
    cap = max(1, min(int(limit or 100), 300))

    with _LOCK:
        items = _read_all_locked()

    total = len(items)
    open_count = sum(1 for x in items if x.get("status") != "done")

    filtered: List[Dict[str, Any]] = []
    for item in reversed(items):
        if st and st != "all" and item.get("status") != st:
            continue
        filtered.append(item)
        if len(filtered) >= cap:
            break

    return {
        "summary": {
            "total": total,
            "open_count": open_count,
            "done_count": total - open_count,
        },
        "items": filtered,
    }


def update_feedback_status(feedback_id: str, status: str) -> Dict[str, Any]:
    fid = (feedback_id or "").strip()
    new_status = (status or "").strip().lower()
    if new_status not in _VALID_STATUSES:
        raise ValueError("状态必须为 open 或 done")

    with _LOCK:
        items = _read_all_locked()
        target = None
        for item in items:
            if item.get("id") == fid:
                item["status"] = new_status
                item["updated_ts"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                target = item
                break
        if target is None:
            raise KeyError("未找到该条反馈")
        _write_all_locked(items)
    return target


def delete_feedback(feedback_id: str) -> bool:
    fid = (feedback_id or "").strip()
    with _LOCK:
        items = _read_all_locked()
        new_items = [x for x in items if x.get("id") != fid]
        if len(new_items) == len(items):
            return False
        _write_all_locked(new_items)
    return True
