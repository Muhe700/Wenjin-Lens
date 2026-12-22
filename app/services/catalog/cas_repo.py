# -*- coding: utf-8 -*-
"""
app.services.catalog.cas_repo
=============================
中科院 1~4 区国际期刊历史开源镜像 SQLite 仓储。
"""
import os
import re
import sqlite3

from app.config import get_catalog_json_path
from app.core.constants import LEVEL_LABEL
from app.core.rules import build_cas_indexes, compute_cas_rule_level, detect_wos_status_alert
from app.services.catalog.gzucms_repo import load_catalog

CAS_DB_PATH = os.path.join(os.path.dirname(get_catalog_json_path()), "cas_jcr.db")
CAS_DISCLAIMER = (
    "⚠️ 过渡期说明：中科院期刊分区表在线服务已停更，当前以 2025 最后发布版本为准，"
    "学校学术业绩认定工作属于过渡期。实际成果认定请以学校最新正式通知及学位评定分委员会审核为准。"
)
REFERENCE_DISCLAIMER = "JCR 2025 分区与新锐学术期刊分区（2026）仅供选刊辅助参考，不作为广中医期刊定级标准。"

_CAS_CATEGORIES_CACHE = None


def clear_cas_cache():
    """清理中科院分区库学科大类缓存。"""
    global _CAS_CATEGORIES_CACHE
    _CAS_CATEGORIES_CACHE = None


def get_cas_db_connection():
    """获取中科院 1~4 区 SQLite 数据库只读连接。"""
    if not os.path.exists(CAS_DB_PATH):
        return None
    conn = sqlite3.connect(CAS_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def search_cas_for_locate(query: str, limit: int = 5):
    """跨目录定位时检索中科院 1~4 区开源镜像库。"""
    if not query or len(query.strip()) < 2:
        return []
    conn = get_cas_db_connection()
    if not conn:
        return []
    try:
        cursor = conn.cursor()
        qn = query.strip()
        clean_issn = re.sub(r"[^0-9Xx]", "", qn).upper()

        rows = []
        if len(clean_issn) >= 7:
            formatted_issn = f"{clean_issn[:4]}-{clean_issn[4:]}" if len(clean_issn) == 8 else clean_issn
            cursor.execute(
                """
                SELECT id, name, issn, eissn, wos_type, category, zone, zone_raw, is_top, jif, jcr_quartile, sub_categories, gzucms_level
                FROM cas_journals
                WHERE issn IN (?, ?) OR eissn IN (?, ?)
                LIMIT ?
                """,
                (clean_issn, formatted_issn, clean_issn, formatted_issn, limit),
            )
            rows = cursor.fetchall()
            if not rows:
                cursor.execute(
                    """
                    SELECT id, name, issn, eissn, wos_type, category, zone, zone_raw, is_top, jif, jcr_quartile, sub_categories, gzucms_level
                    FROM cas_journals
                    WHERE replace(issn, '-', '') = ? OR replace(eissn, '-', '') = ?
                    LIMIT ?
                    """,
                    (clean_issn, clean_issn, limit),
                )
                rows = cursor.fetchall()

        if not rows:
            cursor.execute(
                """
                SELECT id, name, issn, eissn, wos_type, category, zone, zone_raw, is_top, jif, jcr_quartile, sub_categories, gzucms_level
                FROM cas_journals
                WHERE name_lower = ? OR name_lower LIKE ?
                ORDER BY is_top DESC, CAST(jif AS REAL) DESC
                LIMIT ?
                """,
                (qn.lower(), f"%{qn.lower()}%", limit),
            )
            rows = cursor.fetchall()
    finally:
        conn.close()

    results = []
    for r in rows:
        top_str = "Top期刊" if r["is_top"] else ""
        jif_str = f"JIF: {r['jif']}" if r["jif"] else ""
        pos_parts = [p for p in [f"中科院{r['zone']}区", r['category'], top_str, jif_str] if p]
        results.append({
            "catalog_id": "cas_jcr",
            "catalog_title": "中科院1~4区国际期刊 (历史开源镜像)",
            "name": r["name"],
            "issn": r["issn"],
            "eissn": r["eissn"],
            "wos_type": r["wos_type"],
            "category": r["category"],
            "zone": r["zone"],
            "zone_raw": r["zone_raw"],
            "is_top": bool(r["is_top"]),
            "jif": r["jif"],
            "jcr_quartile": r["jcr_quartile"],
            "sub_categories": r["sub_categories"],
            "level": r["gzucms_level"],
            "position_desc": " · ".join(pos_parts),
            "disclaimer": CAS_DISCLAIMER,
        })
    return results


def find_cas_journal(q: str, allow_fuzzy: bool = True):
    """按刊名或 ISSN 在中科院 1~4 区数据库中检索，用于主检索流水线。
    设置 allow_fuzzy=False 时仅执行精确 ISSN/E-ISSN 或全称匹配。
    """
    if not q or not str(q).strip():
        return None, None, None
    qn = str(q).strip()
    clean_issn = re.sub(r"[^0-9Xx]", "", qn).upper()
    conn = get_cas_db_connection()
    if not conn:
        return None, None, None

    row = None
    match_type = ""
    try:
        cursor = conn.cursor()
        if len(clean_issn) >= 7:
            formatted_issn = f"{clean_issn[:4]}-{clean_issn[4:]}" if len(clean_issn) == 8 else clean_issn
            cursor.execute(
                """
                SELECT * FROM cas_journals
                WHERE issn IN (?, ?) OR eissn IN (?, ?)
                LIMIT 1
                """,
                (clean_issn, formatted_issn, clean_issn, formatted_issn),
            )
            row = cursor.fetchone()
            if not row:
                cursor.execute(
                    """
                    SELECT * FROM cas_journals
                    WHERE replace(issn, '-', '') = ? OR replace(eissn, '-', '') = ?
                    LIMIT 1
                    """,
                    (clean_issn, clean_issn),
                )
                row = cursor.fetchone()
            if row:
                match_type = "中科院分区库ISSN匹配"

        if not row:
            cursor.execute(
                "SELECT * FROM cas_journals WHERE name_lower = ? LIMIT 1",
                (qn.lower(),),
            )
            row = cursor.fetchone()
            if row:
                match_type = "中科院分区库精准匹配"

        if not row and allow_fuzzy and len(qn) >= 4:
            cursor.execute(
                """
                SELECT * FROM cas_journals
                WHERE name_lower LIKE ?
                ORDER BY is_top DESC, CAST(jif AS REAL) DESC
                LIMIT 1
                """,
                (f"%{qn.lower()}%",),
            )
            row = cursor.fetchone()
            if row:
                match_type = "中科院分区库模糊匹配"
    finally:
        conn.close()
    if not row:
        return None, None, None

    catalog_data = load_catalog()
    cas_indexes = build_cas_indexes(row["wos_type"], row["zone"], row["sub_categories"])
    wos_alert = detect_wos_status_alert(row["wos_type"])
    calc_level, _, used_minor, best_zone = compute_cas_rule_level(
        catalog_data, row["wos_type"], row["zone"], row["sub_categories"]
    )
    level_label = LEVEL_LABEL.get(calc_level, "未定级/待核验") if calc_level else "未定级/待核验"
    minor_note = f"·小类最高{best_zone}区" if used_minor else ""

    # 安全读取新增参考字段（兼容旧 schema）
    row_keys = set(row.keys())
    jcr_cats = row["jcr_categories"] if "jcr_categories" in row_keys else ""
    xr_zone = row["xr_zone"] if "xr_zone" in row_keys else ""
    xr_major = row["xr_major"] if "xr_major" in row_keys else ""
    xr_top = bool(row["xr_top"]) if "xr_top" in row_keys else False
    xr_sub = row["xr_sub_categories"] if "xr_sub_categories" in row_keys else ""
    xr_year = row["xr_year"] if "xr_year" in row_keys else ""
    is_oa_val = bool(row["is_oa"]) if "is_oa" in row_keys and row["is_oa"] is not None else None

    reference_metrics = {
        "disclaimer": REFERENCE_DISCLAIMER,
        "jcr_2025": {
            "jif": row["jif"] or "",
            "quartile": row["jcr_quartile"] or "",
            "categories": jcr_cats or "",
        },
        "xinrui_2026": {
            "year": xr_year or "2026",
            "major": xr_major or "",
            "zone": xr_zone or "",
            "is_top": xr_top,
            "sub_categories": xr_sub or "",
        },
    }

    journal_rec = {
        "name": row["name"],
        "level": calc_level,
        "category": (
            f"{level_label}（{row['wos_type']} 中科院2025大类{row['zone']}区{minor_note}·过渡期参考）"
            if row["zone"]
            else f"{level_label}（{row['wos_type']}）"
        ),
        "publisher": row["category"] or row["wos_type"],
        "issn": row["issn"],
        "eissn": row["eissn"],
        "is_cas_jcr": True,
        "zone": best_zone or row["zone"],
        "major_zone": row["zone"],
        "is_top": bool(row["is_top"]),
        "is_oa": is_oa_val,
        "wos_type": row["wos_type"],
        "wos_status_alert": wos_alert,
        "jif": row["jif"],
        "jcr_quartile": row["jcr_quartile"],
        "reference_metrics": reference_metrics,
        "disclaimer": CAS_DISCLAIMER,
    }

    extra_tags = [
        f"中科院大类{row['zone']}区 (历史开源镜像)",
        f"{row['category']}大类",
    ]
    if used_minor:
        extra_tags.append(f"小类最高{best_zone}区（大类小类均予认定）")
    if row["is_top"]:
        extra_tags.append("Top期刊")
    if row["jcr_quartile"]:
        extra_tags.append(f"JCR {row['jcr_quartile']}")
    if wos_alert:
        extra_tags.append(f"WoS状态异常: {wos_alert}")

    pub_mode_str = f"国际引文索引期刊 ({row['wos_type']})"
    if is_oa_val is True:
        pub_mode_str = f"开放获取(OA) · {row['wos_type']}"
    elif is_oa_val is False:
        pub_mode_str = f"传统订阅/混合出版 · {row['wos_type']}"

    kb_rec = {
        "basic": {
            "name": row["name"],
            "issn": row["issn"],
            "eissn": row["eissn"],
            "publisher": f"{row['category']} / {row['wos_type']}",
        },
        "indexes": {
            **cas_indexes,
            "cscd_core": False,
            "cscd_ext": False,
            "pkucore": False,
            "extra": extra_tags,
        },
        "impact_factor": {
            "jcr_year": 2025,
            "jcr_if": row["jif"] or "未明",
            "jcr_quartile": row["jcr_quartile"] or "",
            "cas_zone": f"中科院2025大类{row['zone']}区" + (f"（小类最高{best_zone}区）" if used_minor else "") if row["zone"] else "",
            "is_top": bool(row["is_top"]),
            "xr_zone": f"新锐2026 {xr_zone}" + (f"（{xr_major}）" if xr_major else "") if xr_zone else "",
            "note": REFERENCE_DISCLAIMER,
        },
        "reference_metrics": reference_metrics,
        "indexes_note": (
            f"中科院2025最后发布版收录确认：大类{row['zone']}区{minor_note}（{row['category']}大类），"
            f"依广中医校办〔2022〕148号（分类标准参照附件1/308号目录）折算为 {level_label}。"
            f"{' | 新锐2026参考：' + xr_zone if xr_zone else ''}"
            f"{' | JCR 2025参考：' + row['jcr_quartile'] if row['jcr_quartile'] else ''}"
            f"{' | ⚠️ WoS状态异常：' + wos_alert if wos_alert else ''}"
            f"【{CAS_DISCLAIMER} {REFERENCE_DISCLAIMER}】"
        ),
        "editor_in_chief": {},
        "scope": f"学科大类：{row['category']}；细分研究方向：{row['sub_categories']}",
        "review_cycle": "同行评审期刊（时限以期刊官网最新指南为准）",
        "publication_mode": pub_mode_str,
        "apc_fee": "视期刊出版模式而定 (OA期刊需缴纳APC，传统订阅模式通常免费)",
        "submission_url": "暂未收录官方直达投稿网址，请点击“深度联网查证”或通过主办出版社官网核实（切勿轻信搜索引擎广告）",
        "updated": "2025开源镜像已核验",
        "sources": [
            "中科院文献情报中心JCR分区表历史开源镜像（服务已于2026-9-30关停）",
            "Clarivate Web of Science 核心合集",
        ],
    }
    return journal_rec, kb_rec, match_type


def get_cas_journals(
    zone: int = None,
    category: str = None,
    is_top: int = None,
    wos_type: str = None,
    q: str = None,
    page: int = 1,
    page_size: int = 20,
):
    """获取中科院 1~4 区开源镜像期刊列表（支持分页、分区、学科筛选、WoS子库、Top过滤与搜索）。"""
    conn = get_cas_db_connection()
    if not conn:
        return {
            "total": 0,
            "page": page,
            "page_size": page_size,
            "disclaimer": CAS_DISCLAIMER,
            "journals": [],
        }

    cursor = conn.cursor()
    conditions = []
    params = []

    if zone in (1, 2, 3, 4):
        conditions.append("zone = ?")
        params.append(zone)

    if category and category.strip() and category.strip() != "ALL":
        conditions.append("category = ?")
        params.append(category.strip())

    if is_top is not None and is_top in (0, 1):
        conditions.append("is_top = ?")
        params.append(is_top)

    if wos_type and wos_type.strip() and wos_type.strip() != "ALL":
        wt = wos_type.strip().upper()
        conditions.append("wos_type LIKE ?")
        params.append(f"%{wt}%")

    if q and q.strip():
        qn = q.strip().lower()
        clean_issn = re.sub(r"[^0-9Xx]", "", qn).upper()
        if len(clean_issn) >= 7:
            conditions.append("(replace(issn, '-', '') LIKE ? OR replace(eissn, '-', '') LIKE ?)")
            params.extend([f"%{clean_issn}%", f"%{clean_issn}%"])
        else:
            conditions.append("(name_lower LIKE ? OR sub_categories LIKE ?)")
            params.extend([f"%{qn}%", f"%{qn}%"])

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    try:
        cursor = conn.cursor()
        # 计算总数
        cursor.execute(f"SELECT COUNT(*) FROM cas_journals {where_clause}", params)
        total = cursor.fetchone()[0]

        # 分页查询
        offset = max(0, (page - 1) * page_size)
        query_sql = f"""
            SELECT id, name, issn, eissn, wos_type, category, zone, zone_raw, is_top, is_oa, jif, jcr_quartile,
                   xr_zone, xr_major, xr_top, sub_categories, gzucms_level
            FROM cas_journals
            {where_clause}
            ORDER BY zone ASC, is_top DESC, CAST(jif AS REAL) DESC
            LIMIT ? OFFSET ?
        """
        cursor.execute(query_sql, params + [page_size, offset])
        rows = cursor.fetchall()
    finally:
        conn.close()

    journals = []
    for r in rows:
        wos_alert = detect_wos_status_alert(r["wos_type"])
        journals.append({
            "id": r["id"],
            "name": r["name"],
            "issn": r["issn"],
            "eissn": r["eissn"],
            "wos_type": r["wos_type"],
            "wos_status_alert": wos_alert,
            "category": r["category"],
            "zone": r["zone"],
            "zone_raw": r["zone_raw"],
            "is_top": bool(r["is_top"]),
            "is_oa": bool(r["is_oa"]) if "is_oa" in r.keys() and r["is_oa"] is not None else None,
            "jif": r["jif"],
            "jcr_quartile": r["jcr_quartile"],
            "xr_zone": r["xr_zone"],
            "xr_major": r["xr_major"],
            "xr_top": bool(r["xr_top"]),
            "sub_categories": r["sub_categories"],
            "gzucms_level": r["gzucms_level"],
            "reference_disclaimer": REFERENCE_DISCLAIMER,
            "disclaimer": CAS_DISCLAIMER,
        })

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "disclaimer": CAS_DISCLAIMER,
        "journals": journals,
    }


def get_cas_categories():
    """获取中科院分区库所有学科大类列表（带内存缓存）。"""
    global _CAS_CATEGORIES_CACHE
    if _CAS_CATEGORIES_CACHE is not None:
        return _CAS_CATEGORIES_CACHE
    conn = get_cas_db_connection()
    if not conn:
        return []
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT DISTINCT category FROM cas_journals WHERE category != '' ORDER BY category")
        cats = [row[0] for row in cursor.fetchall()]
    finally:
        conn.close()
    _CAS_CATEGORIES_CACHE = cats
    return cats
