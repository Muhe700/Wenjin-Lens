# -*- coding: utf-8 -*-
"""
app.services.catalog.gzucms_repo
================================
广中医校办〔2020〕308号官方重要期刊目录仓储：
负责主数据加载（带 mtime 缓存失效）、ISSN 格式判断、精确/核心名/ISSN/CN/模糊匹配与关键词检索。
"""
import json
import os
import re

from app.config import get_catalog_json_path
from app.core.rules import normalize

_CATALOG_CACHE = None
_CATALOG_MTIME = None


def clear_gzucms_cache():
    """清理广中医目录内存缓存。"""
    global _CATALOG_CACHE, _CATALOG_MTIME
    _CATALOG_CACHE = None
    _CATALOG_MTIME = None


def load_catalog(path=None):
    """加载检索目录主数据 (journal_catalog.json)，带内存缓存与 mtime 自动失效。"""
    global _CATALOG_CACHE, _CATALOG_MTIME
    target = path or get_catalog_json_path()
    if not os.path.exists(target):
        return {"meta": {}, "categories": [], "journals": [], "rules": []}
    cur_mtime = os.path.getmtime(target)
    if not path and _CATALOG_CACHE is not None and _CATALOG_MTIME == cur_mtime:
        return _CATALOG_CACHE
    with open(target, encoding="utf-8") as f:
        data = json.load(f)
        if not path:
            _CATALOG_CACHE = data
            _CATALOG_MTIME = cur_mtime
        return data


def is_issn(q):
    """判断字符串是否为标准 ISSN 号（如 1673-1727 或 16731727）。"""
    if not q:
        return False
    return re.fullmatch(r"\d{4}-?\d{3}[0-9Xx]", q.strip()) is not None


def find_journal(catalog, q):
    """按名称/别名/ISSN 精确或模糊匹配，返回 (journal_rec, matched_by, candidates)。"""
    if not q or not str(q).strip():
        return None, "", []
    qn = normalize(q)
    candidates = []

    # 1. 精确匹配与别名匹配
    qn_core = re.sub(r"\(.*?\)", "", qn)
    q_paren = "".join(re.findall(r"\((.*?)\)", qn))
    for j in catalog.get("journals", []):
        name_n = normalize(j.get("name", ""))
        alias_n = [normalize(a) for a in j.get("aliases", [])]
        if qn == name_n or qn in alias_n:
            return j, "精确匹配", [j]
        # 去掉括号附注后再比较（如 医学与哲学(对应曾用名…)）
        name_core = re.sub(r"\(.*?\)", "", name_n)
        if qn == name_core:
            return j, "核心名匹配", [j]
        # 支持输入带曾用名括号的刊名（如“医学与哲学（人文社会医学版）”）
        if qn_core and q_paren and qn_core == name_core:
            if q_paren in name_n or any(q_paren in a for a in alias_n):
                return j, "别名/曾用名匹配", [j]

    # 2. ISSN 匹配
    if is_issn(q):
        q_issn = q.strip().replace("-", "").upper()
        for j in catalog.get("journals", []):
            if j.get("issn", "").replace("-", "").upper() == q_issn:
                return j, "ISSN匹配", [j]

    # 3. CN 刊号匹配
    cn_clean = q.strip().replace("CN", "").replace("：", "").replace(":", "").strip()
    for j in catalog.get("journals", []):
        j_cn = j.get("cn", "").replace("CN", "").replace("：", "").replace(":", "").strip()
        if cn_clean and j_cn and cn_clean.upper() == j_cn.upper():
            return j, "CN刊号匹配", [j]

    # 4. 子串模糊匹配（仅正向包含，杜绝短刊名反向误命中如 "新医学" 误命中 "世界最新医学信息文摘"）
    for j in catalog.get("journals", []):
        name_n = normalize(j.get("name", ""))
        if len(qn) >= 2 and qn in name_n:
            candidates.append(j)

    if len(candidates) == 1:
        return candidates[0], "模糊匹配", candidates
    return None, "模糊匹配", candidates


def search_catalog(catalog, keyword):
    """在目录中按关键词搜索期刊。"""
    key = normalize(keyword)
    if not key:
        return []
    hits = []
    for j in catalog.get("journals", []):
        blob = normalize(
            j.get("name", "")
            + " "
            + j.get("publisher", "")
            + " "
            + j.get("issn", "")
            + " "
            + j.get("cn", "")
        )
        if key in blob:
            hits.append(j)
    return hits
