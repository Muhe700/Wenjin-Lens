# -*- coding: utf-8 -*-
"""
app.services.catalog.ei_repo
============================
Elsevier EI Compendex (2026-08) 有效源刊与停止收录名单离线索引仓储。
"""
import json
import os
import re
import threading

from app.config import get_catalog_json_path
from app.core.rules import normalize

_EI_LOCK = threading.RLock()
_EI_CACHE = None
_EI_MTIME = None
_EI_BY_NAME = {}
_EI_BY_ISSN = {}
_EI_DISC_BY_NAME = {}
_EI_DISC_BY_ISSN = {}


def clear_ei_cache():
    """清理 EI Compendex 内存缓存与哈希索引（线程安全）。"""
    global _EI_CACHE, _EI_MTIME, _EI_BY_NAME, _EI_BY_ISSN, _EI_DISC_BY_NAME, _EI_DISC_BY_ISSN
    with _EI_LOCK:
        _EI_CACHE = None
        _EI_MTIME = None
        _EI_BY_NAME = {}
        _EI_BY_ISSN = {}
        _EI_DISC_BY_NAME = {}
        _EI_DISC_BY_ISSN = {}


def load_ei_db():
    """加载 Elsevier EI Compendex (2026-08) 离线索引库并构建 O(1) 哈希索引（线程安全 + 原子替换 + mtime 自动失效）。"""
    global _EI_CACHE, _EI_MTIME, _EI_BY_NAME, _EI_BY_ISSN, _EI_DISC_BY_NAME, _EI_DISC_BY_ISSN
    ei_path = os.path.join(os.path.dirname(get_catalog_json_path()), "ei_compendex.json")
    if not os.path.exists(ei_path):
        with _EI_LOCK:
            _EI_CACHE = {"meta": {}, "journals": [], "discontinued": []}
            _EI_MTIME = None
            return _EI_CACHE
    cur_mtime = os.path.getmtime(ei_path)
    if _EI_CACHE is not None and _EI_MTIME == cur_mtime:
        return _EI_CACHE
    with _EI_LOCK:
        cur_mtime = os.path.getmtime(ei_path)
        if _EI_CACHE is not None and _EI_MTIME == cur_mtime:
            return _EI_CACHE
        try:
            with open(ei_path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            _EI_CACHE = {"meta": {}, "journals": [], "discontinued": []}
            return _EI_CACHE

        by_name = {}
        by_issn = {}
        disc_by_name = {}
        disc_by_issn = {}
        for j in data.get("journals", []):
            for key_name in (j.get("name"), j.get("zh_name")):
                kn = normalize(key_name)
                if kn and kn not in by_name:
                    by_name[kn] = j
            for issn_val in (j.get("issn"), j.get("eissn")):
                ck = re.sub(r"[^0-9Xx]", "", str(issn_val or "")).upper()
                if ck and ck not in by_issn:
                    by_issn[ck] = j
        for d in data.get("discontinued", []):
            dn = normalize(d.get("name"))
            if dn and dn not in disc_by_name:
                disc_by_name[dn] = d
            for issn_val in (d.get("issn"), d.get("eissn")):
                ck = re.sub(r"[^0-9Xx]", "", str(issn_val or "")).upper()
                if ck and ck not in disc_by_issn:
                    disc_by_issn[ck] = d

        _EI_BY_NAME = by_name
        _EI_BY_ISSN = by_issn
        _EI_DISC_BY_NAME = disc_by_name
        _EI_DISC_BY_ISSN = disc_by_issn
        _EI_CACHE = data
        _EI_MTIME = cur_mtime
        return data


def find_ei_journal(q: str, issn: str = None):
    """查询有效 EI Compendex (2026-08) 期刊。返回 (journal_rec, kb_rec, matched_by) 或 (None, None, None)。"""
    load_ei_db()
    if not _EI_BY_NAME and not _EI_BY_ISSN:
        return None, None, None

    matched = None
    match_type = ""
    for cand in (issn, q):
        if not cand:
            continue
        ck = re.sub(r"[^0-9Xx]", "", str(cand)).upper()
        if len(ck) >= 7 and ck in _EI_BY_ISSN:
            matched = _EI_BY_ISSN[ck]
            match_type = "EI源刊ISSN匹配"
            break
    if not matched and q:
        qn = normalize(q)
        if qn in _EI_BY_NAME:
            matched = _EI_BY_NAME[qn]
            match_type = "EI源刊精确匹配"

    if not matched:
        return None, None, None

    display_name = matched.get("zh_name") or matched.get("name")
    kb_rec = {
        "basic": {
            "name": display_name,
            "issn": matched.get("issn", ""),
            "eissn": matched.get("eissn", ""),
            "publisher": matched.get("publisher", ""),
        },
        "indexes": {
            "indexes_verified": True,
            "ei": True,
            "extra": ["EI Compendex (2026-08 有效收录)"],
        },
        "indexes_note": f"EI Compendex 收录确认：Elsevier 2026-08 官方源刊清单（状态：{matched.get('ei_status_2026', 'Active')}）",
        "updated": "EI Compendex 2026-08",
        "sources": ["Elsevier Engineering Village Compendex Source List (2026-08-07)"],
    }
    journal_rec = {
        "name": display_name,
        "level": "A4",
        "category": "A类4级（EI Compendex）",
        "publisher": matched.get("publisher", ""),
        "issn": matched.get("issn", ""),
        "eissn": matched.get("eissn", ""),
        "is_ei": True,
    }
    return journal_rec, kb_rec, match_type


def check_ei_discontinued(q: str, issn: str = None):
    """检查期刊是否属于 EI 已停止收录（DISCONTINUED）名单。"""
    load_ei_db()
    for cand in (issn, q):
        if not cand:
            continue
        ck = re.sub(r"[^0-9Xx]", "", str(cand)).upper()
        if len(ck) >= 7 and ck in _EI_DISC_BY_ISSN:
            return _EI_DISC_BY_ISSN[ck]
    if q:
        qn = normalize(q)
        if qn in _EI_DISC_BY_NAME:
            return _EI_DISC_BY_NAME[qn]
    return None
