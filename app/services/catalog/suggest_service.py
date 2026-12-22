# -*- coding: utf-8 -*-
"""
app.services.catalog.suggest_service
====================================
跨目录模糊检索实时联想服务：整合广中医308号目录、中文核心/CSCD/CSSCI及中科院分区库。
"""
import re

from app.core.constants import LEVEL_LABEL
from app.core.rules import compute_level, detect_wos_status_alert, normalize
from app.services.catalog.cas_repo import get_cas_db_connection
from app.services.catalog.chinese_core_repo import load_chinese_core
from app.services.catalog.ei_repo import load_ei_db
from app.services.catalog.gzucms_repo import load_catalog


def _fuzzy_match_score(query_norm: str, tokens: list, target_norm: str) -> int:
    """计算模糊匹配得分（0 表示未命中，分值越高越相关）。
    支持：精确匹配 > 前缀匹配 > 子串匹配 > 多词全命中 > 按序子序列模糊匹配。
    """
    if not query_norm or not target_norm:
        return 0
    if query_norm == target_norm:
        return 100
    if target_norm.startswith(query_norm):
        return 88
    if query_norm in target_norm:
        return 76 - min(12, max(0, len(target_norm) - len(query_norm)) // 4)
    if len(tokens) > 1 and all(tok in target_norm for tok in tokens):
        return 62
    # 按字符顺序子序列模糊匹配（如“中药志”→“中国中药杂志”，“针灸志”→“针灸临床杂志”）
    if len(query_norm) >= 2 and len(target_norm) >= len(query_norm):
        pos = 0
        for ch in query_norm:
            idx = target_norm.find(ch, pos)
            if idx == -1:
                return 0
            pos = idx + 1
        span_ratio = len(query_norm) / max(1, len(target_norm))
        return 35 + int(span_ratio * 20)
    return 0


def suggest_journals(query: str, limit: int = 12):
    """跨广中医308号目录、中文核心/CSCD/CSSCI及中科院分区库执行模糊检索联想。
    返回按相关性降序排列的去重期刊候选列表。
    """
    raw_q = (query or "").strip()
    if not raw_q:
        return []

    qn = normalize(raw_q)
    raw_lower = raw_q.lower()
    tokens = [normalize(t) for t in re.split(r"[\s\-_/·]+", raw_q) if normalize(t)]
    clean_issn = re.sub(r"[^0-9Xx]", "", raw_q).upper()
    is_issn_like = len(clean_issn) >= 4 and re.fullmatch(r"[0-9X]+", clean_issn) is not None

    results_map = {}

    def _upsert(name: str, score: int, payload: dict):
        key = normalize(name)
        if not key:
            return
        existing = results_map.get(key)
        if existing is None or score > existing["_score"]:
            results_map[key] = {**payload, "_score": score}

    # 预构建中文核心索引用于同步 308 号目录“从高认定”升级级别
    chinese_core_list = load_chinese_core()
    core_by_name = {}
    core_by_issn = {}
    for cj in chinese_core_list:
        cn_n = normalize(cj.get("name", ""))
        if cn_n and cn_n not in core_by_name:
            core_by_name[cn_n] = cj
        c_issn = re.sub(r"[^0-9Xx]", "", str(cj.get("issn", ""))).upper()
        if c_issn and c_issn not in core_by_issn:
            core_by_issn[c_issn] = cj

    # 1. 广中医 308 号官方目录（权重最高 +15）
    catalog = load_catalog()
    for j in catalog.get("journals", []):
        name = j.get("name", "")
        name_n = normalize(name)
        score = _fuzzy_match_score(qn, tokens, name_n)
        for alias in j.get("aliases", []) or []:
            score = max(score, _fuzzy_match_score(qn, tokens, normalize(alias)))
        j_issn_clean = re.sub(r"[^0-9Xx]", "", str(j.get("issn", ""))).upper() if j.get("issn") else ""
        if is_issn_like and j_issn_clean:
            if clean_issn in j_issn_clean:
                score = max(score, 90)
        if not score and len(qn) >= 2 and qn in normalize(j.get("publisher", "")):
            score = 42
        if score > 0:
            matched_core = (core_by_issn.get(j_issn_clean) if j_issn_clean else None) or core_by_name.get(name_n)
            upgrade_kb = None
            if matched_core:
                upgrade_kb = {
                    "indexes": {
                        "cscd_core": bool(matched_core.get("cscd_core")),
                        "cscd_ext": bool(matched_core.get("cscd_ext")),
                        "cssci_core": bool(matched_core.get("cssci")),
                        "cssci_ext": bool(matched_core.get("cssci_ext")),
                        "pkucore": bool(matched_core.get("pkucore")),
                    }
                }
            calc_lvl, _, _ = compute_level(catalog, j, upgrade_kb)
            lvl = calc_lvl or j.get("level")
            _upsert(name, score + 15, {
                "name": name,
                "issn": j.get("issn", ""),
                "cn": j.get("cn", ""),
                "publisher": j.get("publisher", ""),
                "level": lvl,
                "level_label": LEVEL_LABEL.get(lvl, lvl or ""),
                "source_tag": "广中医308号目录",
                "match_type": "exact" if score >= 95 else ("substring" if score >= 62 else "fuzzy"),
            })

    # 2. 中文核心 / CSCD / CSSCI 离线库（权重 +8）
    for j in load_chinese_core():
        name = j.get("name", "")
        name_n = normalize(name)
        score = _fuzzy_match_score(qn, tokens, name_n)
        if is_issn_like and j.get("issn"):
            j_issn = re.sub(r"[^0-9Xx]", "", str(j.get("issn", ""))).upper()
            if clean_issn in j_issn:
                score = max(score, 88)
        if score == 0 and len(qn) >= 3 and j.get("cn") and qn in normalize(j.get("cn", "")):
            score = 72
        if score > 0:
            tags = []
            if j.get("cscd_core"):
                tags.append("CSCD核心")
            elif j.get("cscd_ext"):
                tags.append("CSCD扩展")
            if j.get("pkucore"):
                tags.append("北大核心")
            if j.get("cssci"):
                tags.append("CSSCI")
            elif j.get("cssci_ext"):
                tags.append("CSSCI扩展")
            source_tag = " / ".join(tags) if tags else "中文核心扩充库"
            idx_obj = {
                "cscd_core": bool(j.get("cscd_core")),
                "cscd_ext": bool(j.get("cscd_ext")),
                "cssci_core": bool(j.get("cssci")),
                "cssci_ext": bool(j.get("cssci_ext")),
                "pkucore": bool(j.get("pkucore")),
            }
            lvl, _, _ = compute_level(catalog, None, {"indexes": idx_obj})
            _upsert(name, score + 8, {
                "name": name,
                "issn": j.get("issn", ""),
                "cn": j.get("cn", ""),
                "publisher": j.get("publisher", ""),
                "level": lvl,
                "level_label": LEVEL_LABEL.get(lvl, "核心库收录") if lvl else "参考收录",
                "source_tag": source_tag,
                "match_type": "exact" if score >= 95 else ("substring" if score >= 62 else "fuzzy"),
            })

    # 2.5 EI Compendex (2026-08) 有效源刊联想
    if len(raw_q) >= 2:
        ei_data = load_ei_db()
        for j in ei_data.get("journals", []):
            name = j.get("zh_name") or j.get("name") or ""
            score = _fuzzy_match_score(qn, tokens, normalize(name))
            if j.get("zh_name") and j.get("name"):
                score = max(score, _fuzzy_match_score(qn, tokens, normalize(j.get("name"))))
            if is_issn_like:
                for iv in (j.get("issn"), j.get("eissn")):
                    ck = re.sub(r"[^0-9Xx]", "", str(iv or "")).upper()
                    if ck and clean_issn in ck:
                        score = max(score, 84)
            if score > 0:
                _upsert(name, score + 3, {
                    "name": name,
                    "issn": j.get("issn") or j.get("eissn") or "",
                    "cn": "",
                    "publisher": j.get("publisher", ""),
                    "level": "A4",
                    "level_label": LEVEL_LABEL.get("A4", "A类4级"),
                    "source_tag": "EI Compendex",
                    "match_type": "exact" if score >= 95 else ("substring" if score >= 62 else "fuzzy"),
                })

    # 3. 中科院 1~4 区国际期刊库 (SQLite 快速模糊检索)
    if len(raw_q) >= 2:
        conn = get_cas_db_connection()
        if conn:
            try:
                cur = conn.cursor()
                if is_issn_like and len(clean_issn) >= 4:
                    cur.execute(
                        """
                        SELECT name, issn, eissn, wos_type, category, zone, is_top, gzucms_level
                        FROM cas_journals
                        WHERE replace(issn, '-', '') LIKE ? OR replace(eissn, '-', '') LIKE ?
                        ORDER BY is_top DESC, zone ASC
                        LIMIT 12
                        """,
                        (f"%{clean_issn}%", f"%{clean_issn}%"),
                    )
                else:
                    raw_tokens = [t for t in re.split(r"\s+", raw_lower) if len(t) >= 2]
                    if len(raw_tokens) > 1:
                        where_parts = " AND ".join(["name_lower LIKE ?"] * len(raw_tokens))
                        params = [f"%{t}%" for t in raw_tokens]
                        cur.execute(
                            f"""
                            SELECT name, issn, eissn, wos_type, category, zone, is_top, gzucms_level
                            FROM cas_journals
                            WHERE {where_parts}
                            ORDER BY is_top DESC, zone ASC, CAST(jif AS REAL) DESC
                            LIMIT 15
                            """,
                            params,
                        )
                    else:
                        cur.execute(
                            """
                            SELECT name, issn, eissn, wos_type, category, zone, is_top, gzucms_level
                            FROM cas_journals
                            WHERE name_lower LIKE ?
                            ORDER BY is_top DESC, zone ASC, CAST(jif AS REAL) DESC
                            LIMIT 15
                            """,
                            (f"%{raw_lower}%",),
                        )
                for r in cur.fetchall():
                    r_name = r["name"]
                    score = _fuzzy_match_score(qn, tokens, normalize(r_name))
                    if is_issn_like:
                        score = max(score, 85)
                    if score > 0:
                        if r["is_top"]:
                            score += 4
                        wos_alert = detect_wos_status_alert(r["wos_type"])
                        if wos_alert:
                            lvl = None
                            lvl_label = f"暂停认定（WoS {wos_alert}）"
                        else:
                            lvl = r["gzucms_level"] or None
                            lvl_label = LEVEL_LABEL.get(lvl, lvl or "国际期刊") if lvl else "国际期刊"
                        zone_str = f"中科院{r['zone']}区" if r["zone"] else ""
                        source_parts = [p for p in (r["wos_type"], zone_str) if p]
                        _upsert(r_name, score, {
                            "name": r_name,
                            "issn": r["issn"] or r["eissn"] or "",
                            "cn": "",
                            "publisher": r["category"] or r["wos_type"] or "",
                            "level": lvl,
                            "level_label": lvl_label,
                            "source_tag": " · ".join(source_parts) or "国际期刊库",
                            "match_type": "exact" if score >= 95 else ("substring" if score >= 62 else "fuzzy"),
                        })
            finally:
                conn.close()

    ranked = sorted(results_map.values(), key=lambda x: (-x["_score"], len(x["name"])))
    for item in ranked:
        item.pop("_score", None)
    return ranked[:limit]
