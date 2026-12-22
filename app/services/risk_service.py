# -*- coding: utf-8 -*-
"""
app.services.risk_service
=========================
学术风险排查服务：自动对照中国科学院文献情报中心《国际期刊预警名单》。
支持按期刊全称、别名或 ISSN 毫秒级离线比对，提示论文工厂、引用操纵与学术治理风险。
"""
import json
import os
import re
from app.config import DATA_DIR
from app.core.rules import normalize

WARNING_DB_PATH = os.path.join(DATA_DIR, "risk", "cas_warning_journals.json")


_WARNING_DB_CACHE = None
_WARNING_DB_MTIME = None


def load_warning_db():
    """加载中科院预警期刊离线数据库（带 mtime 自动失效）。"""
    global _WARNING_DB_CACHE, _WARNING_DB_MTIME
    if not os.path.exists(WARNING_DB_PATH):
        return {"meta": {}, "journals": []}
    cur_mtime = os.path.getmtime(WARNING_DB_PATH)
    if _WARNING_DB_CACHE is not None and _WARNING_DB_MTIME == cur_mtime:
        return _WARNING_DB_CACHE
    try:
        with open(WARNING_DB_PATH, encoding="utf-8") as f:
            data = json.load(f)
            _WARNING_DB_CACHE = data
            _WARNING_DB_MTIME = cur_mtime
            return data
    except Exception:
        return {"meta": {}, "journals": []}


def check_cas_warning(journal_name, issn=None, extra_issns=None):
    """核验某期刊是否在中科院国际期刊预警名单中。
    返回: dict(is_warned=True, ...) 或 None
    """
    db = load_warning_db()
    journals = db.get("journals", [])
    if not journals:
        return None

    # 1. 优先按 ISSN / E-ISSN 比对
    cand_issns = set()
    for val in [issn] + list(extra_issns or []):
        if val:
            clean = re.sub(r"[^0-9Xx]", "", str(val)).upper()
            if len(clean) >= 7:
                cand_issns.add(clean)

    # 2. 从名称中尝试提取 ISSN
    name_clean = normalize(journal_name)
    m = re.search(r"(\d{4}-?\d{3}[0-9Xx])", journal_name or "")
    if m:
        cand_issns.add(re.sub(r"[^0-9Xx]", "", m.group(1)).upper())

    if cand_issns:
        for j in journals:
            j_issn = re.sub(r"[^0-9Xx]", "", j.get("issn", "")).upper()
            if j_issn and j_issn in cand_issns:
                return {
                    "is_warned": True,
                    "name": j["name"],
                    "issn": j["issn"],
                    "year": j.get("year", ""),
                    "risk_level": j.get("risk_level", "预警"),
                    "reason": j.get("reason", "学术治理风险"),
                    "publisher": j.get("publisher", ""),
                    "subject": j.get("subject", ""),
                    "warning_text": f"【中科院预警期刊({j.get('year')}年)】预警原因：{j.get('reason')}",
                }

    # 3. 按期刊英文全称比对
    for j in journals:
        target_n = normalize(j["name"])
        if name_clean and name_clean == target_n:
            return {
                "is_warned": True,
                "name": j["name"],
                "issn": j["issn"],
                "year": j.get("year", ""),
                "risk_level": j.get("risk_level", "预警"),
                "reason": j.get("reason", "学术治理风险"),
                "publisher": j.get("publisher", ""),
                "subject": j.get("subject", ""),
                "warning_text": f"【中科院预警期刊({j.get('year')}年)】预警原因：{j.get('reason')}",
            }

    return None
