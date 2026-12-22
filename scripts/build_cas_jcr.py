# -*- coding: utf-8 -*-
"""
scripts/build_cas_jcr.py
========================
构建 2025 中科院最后发布版期刊分区数据库 (data/catalog/cas_jcr.db)。
数据来源（全部使用本地文件，不再依赖在线拉取）：
  1. 【重要！！】学术业绩文件/2025中科院分区表完整版附2023vs2025对比版.xlsx
     仅读取「完整版」工作表，完全忽略「2023 vs 2025分区对比」历史数据。
  2. data/raw/reference/FQBJCR2025-UTF8.csv (补充 ISSN/EISSN/WoS子库/大类/小类1~6)
  3. data/raw/reference/JCR2025-UTF8.csv    (辅助参考，不作为广中医定级标准)
  4. data/raw/reference/XR2026-UTF8.csv     (新锐学术2026分区，辅助参考，不作为广中医定级标准)

定级原则：
  统一调用 app.core.rules.compute_cas_rule_level()，落实广中医“大类小类均予认定（从高）”，
  4区=A4、ESCI不定级、AHCI不压过1区。
"""
import csv
import os
import re
import sqlite3
import sys

import openpyxl

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from app.core.rules import compute_cas_rule_level, parse_zone_number
from app.services.catalog_service import load_catalog

DB_PATH = os.path.join(BASE_DIR, "data", "catalog", "cas_jcr.db")
USER_CAS_XLSX = os.path.join(
    BASE_DIR, "【重要！！】学术业绩文件", "2025中科院分区表完整版附2023vs2025对比版.xlsx"
)
FQB_CSV = os.path.join(BASE_DIR, "data", "raw", "reference", "FQBJCR2025-UTF8.csv")
JCR_CSV = os.path.join(BASE_DIR, "data", "raw", "reference", "JCR2025-UTF8.csv")
XR_CSV = os.path.join(BASE_DIR, "data", "raw", "reference", "XR2026-UTF8.csv")

TRANSITION_DISCLAIMER = (
    "⚠️ 过渡期说明：中科院期刊分区表在线服务已停更，当前以 2025 最后发布版本为准，"
    "学校学术业绩认定工作处于过渡期。实际成果认定请以学校最新正式通知及学位评定分委员会审核为准。"
)
REFERENCE_DISCLAIMER = "JCR 2025 分区与新锐学术期刊分区（2026）仅供选刊辅助参考，不作为广中医期刊定级标准。"


def clean_issn(val):
    if not val:
        return ""
    s = re.sub(r"[^0-9Xx]", "", str(val)).upper()
    if len(s) == 8:
        return f"{s[:4]}-{s[4:]}"
    return str(val).strip().upper()


def key_issn(val):
    return re.sub(r"[^0-9Xx]", "", str(val or "")).upper()


def load_user_cas_2025():
    """仅读取「完整版」工作表（忽略 2023 对比表）。"""
    if not os.path.exists(USER_CAS_XLSX):
        return {}
    wb = openpyxl.load_workbook(USER_CAS_XLSX, read_only=True, data_only=True)
    ws = wb["完整版"]
    mapping = {}
    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i == 0:
            continue
        name = str(row[0] or "").strip()
        if not name:
            continue
        zone = parse_zone_number(row[1])
        is_top = 1 if str(row[2] or "").strip() == "是" else 0
        is_oa = 1 if str(row[3] or "").strip() == "是" else 0
        mapping[name.lower()] = {
            "name": name,
            "zone": zone,
            "is_top": is_top,
            "is_oa": is_oa,
        }
    wb.close()
    print(f"用户上传 2025 完整版工作表加载: {len(mapping)} 条（已忽略 2023 对比表）")
    return mapping


def load_jcr_map():
    """加载 JCR 2025 辅助参考指标。"""
    jcr_map = {}
    if not os.path.exists(JCR_CSV):
        return jcr_map
    with open(JCR_CSV, encoding="utf-8-sig", errors="ignore") as f:
        for r in csv.DictReader(f):
            jname = (r.get("Journal") or "").strip().lower()
            issn_k = key_issn(r.get("ISSN"))
            eissn_k = key_issn(r.get("EISSN"))
            sub_q = []
            for i in range(1, 7):
                cat = (r.get(f"Category_{i}") or "").strip()
                q = (r.get(f"IF Quartile(2025)_{i}") or "").strip()
                rk = (r.get(f"IF Rank(2025)_{i}") or "").strip()
                if cat:
                    sub_q.append(f"{cat}({q}{(' ' + rk) if rk else ''})")
            info = {
                "jif": (r.get("IF(2025)") or "").strip(),
                "jcr_q": (r.get("IF Quartile(2025)_1") or "").strip(),
                "jcr_categories": "；".join(sub_q),
            }
            if jname:
                jcr_map[jname] = info
            if issn_k:
                jcr_map[f"issn:{issn_k}"] = info
            if eissn_k:
                jcr_map[f"issn:{eissn_k}"] = info
    print(f"JCR 2025 辅助参考库加载: {len(jcr_map)} 条映射")
    return jcr_map


def load_xr_map():
    """加载新锐学术期刊分区（2026）辅助参考指标。"""
    xr_map = {}
    if not os.path.exists(XR_CSV):
        return xr_map
    with open(XR_CSV, encoding="utf-8-sig", errors="ignore") as f:
        for r in csv.DictReader(f):
            jname = (r.get("Journal") or r.get("刊名") or "").strip().lower()
            issn_k = key_issn(r.get("ISSN"))
            eissn_k = key_issn(r.get("EISSN"))
            sub_xr = []
            for i in range(1, 7):
                cn_cat = (r.get(f"小类{i}中文名") or r.get(f"小类{i}英文名") or "").strip()
                z = (r.get(f"小类{i}新锐分区") or "").strip()
                if cn_cat:
                    sub_xr.append(f"{cn_cat}({z})" if z else cn_cat)
            info = {
                "xr_year": (r.get("年份") or "2026").strip(),
                "xr_major": (r.get("大类中文名") or r.get("大类英文名") or "").strip(),
                "xr_zone": (r.get("大类新锐分区") or "").strip(),
                "xr_top": 1 if str(r.get("Top") or "").strip() == "是" else 0,
                "xr_sub_categories": "；".join(sub_xr),
                "xr_warning": (r.get("预警标记") or "").strip(),
            }
            if jname:
                xr_map[jname] = info
            if issn_k:
                xr_map[f"issn:{issn_k}"] = info
            if eissn_k:
                xr_map[f"issn:{eissn_k}"] = info
    print(f"新锐学术 2026 辅助参考库加载: {len(xr_map)} 条映射")
    return xr_map


def build():
    catalog = load_catalog()
    user_cas = load_user_cas_2025()
    jcr_map = load_jcr_map()
    xr_map = load_xr_map()

    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
    CREATE TABLE cas_journals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        name_lower TEXT NOT NULL,
        issn TEXT,
        eissn TEXT,
        wos_type TEXT,
        category TEXT,
        zone INTEGER,
        zone_raw TEXT,
        is_top INTEGER,
        is_oa INTEGER,
        jif TEXT,
        jcr_quartile TEXT,
        jcr_categories TEXT,
        xr_zone TEXT,
        xr_major TEXT,
        xr_top INTEGER,
        xr_sub_categories TEXT,
        xr_year TEXT,
        sub_categories TEXT,
        gzucms_level TEXT,
        disclaimer TEXT
    );
    """)
    for idx_sql in (
        "CREATE INDEX idx_cas_name ON cas_journals(name_lower);",
        "CREATE INDEX idx_cas_issn ON cas_journals(issn);",
        "CREATE INDEX idx_cas_eissn ON cas_journals(eissn);",
        "CREATE INDEX idx_cas_zone ON cas_journals(zone);",
        "CREATE INDEX idx_cas_cat ON cas_journals(category);",
        "CREATE INDEX idx_cas_gz_level ON cas_journals(gzucms_level);",
    ):
        cursor.execute(idx_sql)

    insert_rows = []
    seen_names = set()

    with open(FQB_CSV, encoding="utf-8-sig", errors="ignore") as f:
        for r in csv.DictReader(f):
            name = (r.get("Journal") or "").strip()
            if not name:
                continue
            name_lower = name.lower()
            seen_names.add(name_lower)

            u_rec = user_cas.get(name_lower)
            wos = (r.get("Web of Science") or "").strip()
            cat = (r.get("大类") or "").strip()
            raw_zone = (r.get("大类分区") or "").strip()
            zone_val = (u_rec["zone"] if u_rec and u_rec["zone"] is not None else parse_zone_number(raw_zone))
            is_top = u_rec["is_top"] if u_rec else (1 if (r.get("Top") or "").strip() == "是" else 0)
            is_oa = u_rec["is_oa"] if u_rec else (1 if (r.get("Open Access") or "").strip() == "是" else 0)

            issn_raw = (r.get("ISSN/EISSN") or "").strip()
            parts = [clean_issn(x) for x in issn_raw.split("/") if x.strip()]
            issn = parts[0] if len(parts) > 0 else ""
            eissn = parts[1] if len(parts) > 1 else ""

            sub_cats = []
            for i in range(1, 7):
                sub_name = (r.get(f"小类{i}") or "").strip()
                sub_z = (r.get(f"小类{i}分区") or "").strip()
                if sub_name:
                    sub_cats.append(f"{sub_name}({sub_z})" if sub_z else sub_name)
            sub_cat_str = "；".join(sub_cats)

            j_metric = (
                jcr_map.get(f"issn:{key_issn(issn)}")
                or jcr_map.get(f"issn:{key_issn(eissn)}")
                or jcr_map.get(name_lower)
                or {}
            )
            xr_metric = (
                xr_map.get(f"issn:{key_issn(issn)}")
                or xr_map.get(f"issn:{key_issn(eissn)}")
                or xr_map.get(name_lower)
                or {}
            )

            calc_level, _, _, best_zone = compute_cas_rule_level(catalog, wos, zone_val, sub_cat_str)
            gz_level = calc_level or "未定级/待核验"
            if best_zone is not None and zone_val is None:
                zone_val = best_zone

            insert_rows.append((
                name,
                name_lower,
                issn,
                eissn,
                wos,
                cat,
                zone_val,
                raw_zone,
                is_top,
                is_oa,
                j_metric.get("jif", ""),
                j_metric.get("jcr_q", ""),
                j_metric.get("jcr_categories", ""),
                xr_metric.get("xr_zone", ""),
                xr_metric.get("xr_major", ""),
                xr_metric.get("xr_top", 0),
                xr_metric.get("xr_sub_categories", ""),
                xr_metric.get("xr_year", ""),
                sub_cat_str,
                gz_level,
                TRANSITION_DISCLAIMER,
            ))

    cursor.executemany("""
    INSERT INTO cas_journals (
        name, name_lower, issn, eissn, wos_type, category, zone, zone_raw,
        is_top, is_oa, jif, jcr_quartile, jcr_categories,
        xr_zone, xr_major, xr_top, xr_sub_categories, xr_year,
        sub_categories, gzucms_level, disclaimer
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
    """, insert_rows)

    conn.commit()
    conn.close()
    db_size = os.path.getsize(DB_PATH) / 1024 / 1024
    print(f"成功构建 2025 中科院分区 + JCR/新锐参考库: {len(insert_rows)} 条, {db_size:.2f} MB -> {DB_PATH}")


if __name__ == "__main__":
    build()
