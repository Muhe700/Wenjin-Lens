# -*- coding: utf-8 -*-
"""
app.services.kb_service
=======================
期刊知识库服务：加载、持久化已核验动态字段，支持目录外期刊的检索与入库。
"""
import datetime
import json
import os
import tempfile
import threading
import time
from contextlib import contextmanager
from app.config import get_kb_json_path
from app.core.rules import normalize
from app.services.catalog_service import is_issn

_KB_LOCK = threading.RLock()
_HELD_LOCKS = threading.local()


@contextmanager
def _file_lock(lock_path: str, retries: int = 40, retry_delay: float = 0.05):
    """跨平台可重入进程文件锁（POSIX fcntl / Windows msvcrt）+ 线程锁（带有限重试防短暂争用）。"""
    abs_lock = os.path.abspath(lock_path)
    os.makedirs(os.path.dirname(abs_lock), exist_ok=True)
    held = getattr(_HELD_LOCKS, "paths", None)
    if held is None:
        held = set()
        _HELD_LOCKS.paths = held

    if abs_lock in held:
        yield
        return

    with _KB_LOCK:
        f = open(abs_lock, "a+", encoding="utf-8")
        locked = False
        try:
            if os.name == "nt":
                import msvcrt
                last_err = None
                for _ in range(retries):
                    try:
                        f.seek(0)
                        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                        locked = True
                        break
                    except OSError as exc:
                        last_err = exc
                        time.sleep(retry_delay)
                if not locked and last_err is not None:
                    raise TimeoutError(f"获取文件锁超时: {abs_lock}") from last_err
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                locked = True
            held.add(abs_lock)
            yield
        finally:
            held.discard(abs_lock)
            if locked:
                try:
                    if os.name == "nt":
                        import msvcrt
                        f.seek(0)
                        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(f.fileno(), fcntl.LOCK_UN)
                except Exception:
                    pass
            f.close()


def atomic_write_text(target_path: str, content: str, encoding: str = "utf-8"):
    """同目录临时文件 + os.replace 原子写入（含 Windows 短暂占用重试），防止并发或崩溃导致文件截断损坏。"""
    target_dir = os.path.dirname(os.path.abspath(target_path))
    os.makedirs(target_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".wenjin_", suffix=".tmp", dir=target_dir)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        last_err = None
        for attempt in range(8):
            try:
                os.replace(tmp_path, target_path)
                last_err = None
                break
            except PermissionError as exc:
                last_err = exc
                time.sleep(0.05 * (attempt + 1))
        if last_err is not None:
            raise last_err
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        raise


def load_kb(path=None):
    """加载期刊知识库 (journal_kb.json)。"""
    target = path or get_kb_json_path()
    if not os.path.exists(target):
        return {"meta": {}, "records": {}}
    try:
        with open(target, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"meta": {}, "records": {}}


def save_kb(kb, path=None):
    """原子加锁写回知识库文件。"""
    target = path or get_kb_json_path()
    payload = json.dumps(kb, ensure_ascii=False, indent=2)
    with _file_lock(target + ".lock"):
        atomic_write_text(target, payload, encoding="utf-8")


def find_in_kb(kb, q, allow_fuzzy: bool = True):
    """在知识库中查找目录外已核验期刊（按名称/别名/ISSN，可选子串模糊匹配）。"""
    if not q or not str(q).strip():
        return None, None, None
    records = kb.get("records") or {}
    qn = normalize(q)
    # 精确/别名/ISSN
    for name, rec in records.items():
        basic = rec.get("basic") or {}
        if basic.get("in_catalog"):
            continue
        cand_names = [name] + (basic.get("aliases") or [])
        if qn in [normalize(n) for n in cand_names]:
            return name, "知识库记录", rec
        issn = (basic.get("issn") or "").replace("-", "").upper()
        if is_issn(q) and issn == q.strip().replace("-", "").upper():
            return name, "知识库记录(ISSN)", rec
    if not allow_fuzzy:
        return None, None, None
    # 子串模糊
    hits = []
    for name, rec in records.items():
        basic = rec.get("basic") or {}
        if basic.get("in_catalog"):
            continue
        if len(qn) >= 3 and qn in normalize(name):
            hits.append((name, rec))
    if len(hits) == 1:
        return hits[0][0], "知识库记录(模糊)", hits[0][1]
    return None, None, None


def init_kb(catalog, kb=None, path=None):
    """由目录初始化/重建知识库骨架。"""
    kb = kb or load_kb(path)
    records = {}
    for j in catalog.get("journals", []):
        rec = kb.get("records", {}).get(j["name"], {})
        rec.setdefault(
            "indexes",
            {
                "indexes_verified": False,
                "scie_zone": None,
                "ssci_zone": None,
                "cscd_core": False,
                "cscd_ext": False,
                "cssci_core": False,
                "cssci_ext": False,
                "pkucore": False,
                "chss_core": False,
                "ahci": False,
                "ei": False,
                "cpci_s": False,
                "cpci_ssh": False,
                "isr": False,
                "xhwd": False,
                "rdfy": False,
            },
        )
        rec.setdefault("impact_factor", {})
        rec.setdefault("editor_in_chief", {})
        rec.setdefault("scope", "")
        rec.setdefault("review_cycle", "")
        rec.setdefault("publication_mode", "")
        rec.setdefault("apc_fee", "")
        rec.setdefault("submission_url", "")
        rec.setdefault("sources", [])
        records[j["name"]] = rec
    kb["meta"] = {
        "note": "动态字段（收录索引、影响因子、主编、收稿方向、审稿周期、出版方式、版面费、投稿方式）由联网检索核验后补充；缺失时程序输出“待核验”。",
        "updated": datetime.date.today().isoformat(),
    }
    kb["records"] = records
    target = path or get_kb_json_path()
    save_kb(kb, target)
    return kb, target


def upsert_kb_record(kb, journal_name, record_data, path=None):
    """将联网核验获取到的记录原子合并回知识库（重新读取磁盘最新版本，防止并发覆盖）。"""
    target_path = path or get_kb_json_path()
    with _file_lock(target_path + ".lock"):
        fresh_kb = load_kb(target_path) if os.path.exists(target_path) else (kb or {"meta": {}, "records": {}})
        fresh_kb.setdefault("records", {})
        if journal_name not in fresh_kb["records"]:
            fresh_kb["records"][journal_name] = {}
        target = fresh_kb["records"][journal_name]
        for k, v in record_data.items():
            if isinstance(v, dict) and isinstance(target.get(k), dict):
                for sub_k, sub_v in v.items():
                    if sub_v is not None and sub_v != "" and sub_v is not False:
                        target[k][sub_k] = sub_v
                    elif sub_k not in target[k]:
                        target[k][sub_k] = sub_v
            else:
                if v or k not in target:
                    target[k] = v
        fresh_kb.setdefault("meta", {})["updated"] = datetime.date.today().isoformat()
        atomic_write_text(target_path, json.dumps(fresh_kb, ensure_ascii=False, indent=2), encoding="utf-8")
        if isinstance(kb, dict):
            kb.clear()
            kb.update(fresh_kb)
        return fresh_kb
