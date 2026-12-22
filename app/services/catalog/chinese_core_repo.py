# -*- coding: utf-8 -*-
"""
app.services.catalog.chinese_core_repo
======================================
全国中文核心期刊（北大核心 / CSCD / CSSCI / 科技核心 / 卓越行动计划 / Nature Index）离线索引仓储。
"""
import json
import os
import re
import threading

from app.config import get_catalog_json_path
from app.core.constants import LEVEL_LABEL
from app.core.rules import compute_level, normalize
from app.services.catalog.gzucms_repo import is_issn, load_catalog

_CHINESE_CORE_LOCK = threading.RLock()
_CHINESE_CORE_CACHE = None
_CHINESE_CORE_MTIME = None
_CHINESE_CORE_FULL_CACHE = None
_CHINESE_CORE_FULL_MTIME = None

_CHINESE_CORE_BY_NAME = {}
_CHINESE_CORE_BY_ISSN = {}
_CHINESE_CORE_BY_CN = {}


def clear_chinese_core_cache():
    """清理中文核心库内存缓存与哈希索引（线程安全）。"""
    global _CHINESE_CORE_CACHE, _CHINESE_CORE_MTIME, _CHINESE_CORE_FULL_CACHE, _CHINESE_CORE_FULL_MTIME
    global _CHINESE_CORE_BY_NAME, _CHINESE_CORE_BY_ISSN, _CHINESE_CORE_BY_CN
    with _CHINESE_CORE_LOCK:
        _CHINESE_CORE_CACHE = None
        _CHINESE_CORE_MTIME = None
        _CHINESE_CORE_FULL_CACHE = None
        _CHINESE_CORE_FULL_MTIME = None
        _CHINESE_CORE_BY_NAME = {}
        _CHINESE_CORE_BY_ISSN = {}
        _CHINESE_CORE_BY_CN = {}


def _build_chinese_core_index(journals):
    """构建中文核心期刊 O(1) 毫秒级内存索引，返回新字典供原子替换。"""
    by_name = {}
    by_issn = {}
    by_cn = {}
    for j in journals:
        name_n = normalize(j.get("name", ""))
        if name_n:
            by_name[name_n] = j
        for a in j.get("aliases", []):
            an = normalize(a)
            if an and an not in by_name:
                by_name[an] = j
        issn = j.get("issn", "")
        if issn:
            clean = re.sub(r"[^0-9Xx]", "", issn).upper()
            if clean:
                by_issn[clean] = j
        cn = j.get("cn", "")
        if cn:
            cn_clean = normalize(cn)
            if cn_clean:
                by_cn[cn_clean] = j
    return by_name, by_issn, by_cn


def load_chinese_core():
    """加载全国中文核心期刊与 CSCD 离线全量索引库（线程安全 + 原子替换 + mtime 自动失效）。"""
    global _CHINESE_CORE_CACHE, _CHINESE_CORE_MTIME
    global _CHINESE_CORE_BY_NAME, _CHINESE_CORE_BY_ISSN, _CHINESE_CORE_BY_CN
    core_path = os.path.join(os.path.dirname(get_catalog_json_path()), "chinese_core_journals.json")
    if not os.path.exists(core_path):
        return []
    cur_mtime = os.path.getmtime(core_path)
    if _CHINESE_CORE_CACHE is not None and _CHINESE_CORE_MTIME == cur_mtime:
        return _CHINESE_CORE_CACHE
    with _CHINESE_CORE_LOCK:
        cur_mtime = os.path.getmtime(core_path)
        if _CHINESE_CORE_CACHE is not None and _CHINESE_CORE_MTIME == cur_mtime:
            return _CHINESE_CORE_CACHE
        try:
            with open(core_path, encoding="utf-8") as f:
                data = json.load(f)
                journals = data.get("journals", [])
                by_name, by_issn, by_cn = _build_chinese_core_index(journals)
                _CHINESE_CORE_BY_NAME = by_name
                _CHINESE_CORE_BY_ISSN = by_issn
                _CHINESE_CORE_BY_CN = by_cn
                _CHINESE_CORE_CACHE = journals
                _CHINESE_CORE_MTIME = cur_mtime
                return journals
        except Exception:
            return []


def load_chinese_core_full():
    """加载全国中文核心期刊与 CSCD 离线全量数据 (含 meta 与 journals，线程安全 + mtime 自动失效)。"""
    global _CHINESE_CORE_FULL_CACHE, _CHINESE_CORE_FULL_MTIME
    core_path = os.path.join(os.path.dirname(get_catalog_json_path()), "chinese_core_journals.json")
    if not os.path.exists(core_path):
        return {"meta": {}, "journals": []}
    cur_mtime = os.path.getmtime(core_path)
    if _CHINESE_CORE_FULL_CACHE is not None and _CHINESE_CORE_FULL_MTIME == cur_mtime:
        return _CHINESE_CORE_FULL_CACHE
    with _CHINESE_CORE_LOCK:
        cur_mtime = os.path.getmtime(core_path)
        if _CHINESE_CORE_FULL_CACHE is not None and _CHINESE_CORE_FULL_MTIME == cur_mtime:
            return _CHINESE_CORE_FULL_CACHE
        try:
            with open(core_path, encoding="utf-8") as f:
                data = json.load(f)
                _CHINESE_CORE_FULL_CACHE = data
                _CHINESE_CORE_FULL_MTIME = cur_mtime
                return data
        except Exception:
            return {"meta": {}, "journals": []}


def find_chinese_core(q, allow_fuzzy: bool = True):
    """在中文核心期刊数据库中精确或模糊匹配，返回 (journal_rec, kb_rec, matched_by) 或 (None, None, None)。
    设置 allow_fuzzy=False 时仅执行 O(1) 精确刊名/别名/ISSN/CN 匹配（供多库精准优先仲裁使用）。
    """
    if not q or not str(q).strip():
        return None, None, None
    raw_q = str(q).strip()
    qn = normalize(raw_q)
    core_journals = load_chinese_core()

    matched_j = None
    match_type = ""

    # 1. O(1) 精确刊名与别名哈希检索
    if qn in _CHINESE_CORE_BY_NAME:
        matched_j = _CHINESE_CORE_BY_NAME[qn]
        match_type = "核心库精确匹配"
    # 2. O(1) ISSN 哈希检索
    elif is_issn(raw_q):
        clean_q = re.sub(r"[^0-9Xx]", "", raw_q).upper()
        if clean_q in _CHINESE_CORE_BY_ISSN:
            matched_j = _CHINESE_CORE_BY_ISSN[clean_q]
            match_type = "核心库ISSN匹配"
    # 3. O(1) CN 刊号哈希检索
    elif qn in _CHINESE_CORE_BY_CN:
        matched_j = _CHINESE_CORE_BY_CN[qn]
        match_type = "核心库CN匹配"
    elif allow_fuzzy:
        # 4. 降级模糊匹配（英文/ASCII 使用词边界保留空格，杜绝 'vein' 撞 'Automotive Innovation' / 'esci' 撞 'Earthquake Science'）
        has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in raw_q)
        raw_lower = raw_q.lower()
        ascii_pat = None
        if not has_cjk and len(raw_lower) >= 3:
            ascii_pat = re.compile(rf"(?<![a-z0-9]){re.escape(raw_lower)}(?![a-z0-9])", re.IGNORECASE)
        for j in core_journals:
            if j.get("cn") and len(qn) >= 4 and qn in normalize(j.get("cn")):
                matched_j = j
                match_type = "核心库CN匹配"
                break
            j_name = j.get("name", "")
            if has_cjk:
                if len(qn) >= 3 and qn in normalize(j_name):
                    matched_j = j
                    match_type = "核心库模糊匹配"
                    break
            elif ascii_pat is not None and len(raw_lower) >= 4 and ascii_pat.search(j_name):
                matched_j = j
                match_type = "核心库模糊匹配"
                break

    if matched_j:
        j = matched_j

        idx_notes = []
        reference_tags = []
        if j.get("nature_index"):
            tag = f"Nature Index ({j.get('nature_index_group', '')})".strip()
            idx_notes.append(tag)
            reference_tags.append(tag)
        if j.get("cscd_core"):
            idx_notes.append("CSCD核心库(2025-2026)")
        if j.get("cscd_ext"):
            idx_notes.append("CSCD扩展库(2025-2026)")
        if j.get("pkucore"):
            idx_notes.append("北大中文核心期刊目录(2023版)")
        if j.get("cssci"):
            idx_notes.append("CSSCI来源期刊(2025-2026)")
        if j.get("cssci_ext"):
            idx_notes.append("CSSCI来源期刊扩展版(2025-2026)")
        if j.get("cstpcd"):
            tag = "中国科技核心期刊(2025学术卷)"
            idx_notes.append(tag)
            reference_tags.append(tag)
        if j.get("cstpcd_popular"):
            tag = "中国科技核心期刊(2025科普卷)"
            idx_notes.append(tag)
            reference_tags.append(tag)
        if j.get("excellence_action_plan"):
            tag = f"中国科技期刊卓越行动计划({j.get('excellence_tier', '')})".strip()
            idx_notes.append(tag)
            reference_tags.append(tag)

        # 过滤静态数据中残留的“广中医认定A*级”硬编码标签，避免与单一规则引擎定级结果自相矛盾
        clean_extra = [
            e for e in (j.get("extra") or [])
            if e and "广中医认定" not in str(e)
        ]

        kb_rec = {
            "basic": {
                "name": j["name"],
                "issn": j.get("issn", ""),
                "cn": j.get("cn", ""),
                "publisher": j.get("publisher", ""),
            },
            "indexes": {
                "indexes_verified": True,
                "scie_zone": None,
                "ssci_zone": None,
                "cscd_core": bool(j.get("cscd_core")),
                "cscd_ext": bool(j.get("cscd_ext")),
                "cssci_core": bool(j.get("cssci")),
                "cssci_ext": bool(j.get("cssci_ext")),
                "pkucore": bool(j.get("pkucore")),
                "chss_core": False,
                "ahci": False,
                "ei": False,
                "extra": clean_extra,
            },
            "reference_tags": reference_tags,
            "indexes_note": "学校权威目录收录确认：" + "；".join(idx_notes),
            "impact_factor": {},
            "editor_in_chief": j.get("editor", {}),
            "scope": j.get("scope", ""),
            "review_cycle": j.get("review_cycle", ""),
            "publication_mode": j.get("publication_mode", ""),
            "apc_fee": j.get("apc_fee", ""),
            "submission_url": j.get("submission_url", ""),
            "updated": "学校权威目录(2025-2026)已核验",
            "sources": [
                "广州中医药大学提供官方原始索引目录（CSCD 2025-2026 / 北大核心2023 / CSSCI 2025-2026 / 科技核心2025 / 卓越行动计划 / Nature Index）",
            ],
        }

        # 唯一规则源定级：严禁在此处硬编码级别（修复此前 CSSCI/CSSCI扩展降级、科技核心/NI 误定级问题）
        catalog_data = load_catalog()
        calc_level, _, _ = compute_level(catalog_data, None, kb_rec)
        if calc_level:
            category_desc = f"{LEVEL_LABEL.get(calc_level, calc_level)}（依广中医校办〔2022〕148号附件1/308号目录规则）"
        elif reference_tags:
            category_desc = f"未定级（仅参考标签：{'；'.join(reference_tags)}）"
        else:
            category_desc = "未定级/待核验"

        journal_rec = {
            "name": j["name"],
            "level": calc_level,
            "category": category_desc,
            "publisher": j.get("publisher", ""),
            "issn": j.get("issn", ""),
            "cn": j.get("cn", ""),
            "is_chinese_core": True,
            "reference_tags": reference_tags,
        }
        return journal_rec, kb_rec, match_type

    return None, None, None
