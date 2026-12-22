# -*- coding: utf-8 -*-
"""
scripts/build_ei.py
===================
从 Elsevier 官方 Compendex 源刊清单构建离线 EI 索引库：
  输入: 【重要！！】学术业绩文件/COMPENDEX_Source-list-082026.xlsx
  输出: data/catalog/ei_compendex.json

原则：
  - 仅将「SERIALS」和「CHINESE JRS on SERIALS LIST」中处于有效/保持收录状态的期刊纳入 active 列表；
  - 将「DISCONTINUED」单独存入 discontinued 列表，用于提示“已停止收录，当前无价值”，绝不用于定级。
"""
import json
import os
import re
import openpyxl

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_XLSX = os.path.join(BASE_DIR, "【重要！！】学术业绩文件", "COMPENDEX_Source-list-082026.xlsx")
OUT_JSON = os.path.join(BASE_DIR, "data", "catalog", "ei_compendex.json")


def norm_issn(val):
    s = re.sub(r"[^0-9Xx]", "", str(val or "")).upper()
    if len(s) == 8:
        return f"{s[:4]}-{s[4:]}"
    return ""


def build():
    if not os.path.exists(SRC_XLSX):
        raise FileNotFoundError(f"未找到 EI 源文件: {SRC_XLSX}")

    wb = openpyxl.load_workbook(SRC_XLSX, read_only=True, data_only=True)

    # 1. 解析 CHINESE JRS on SERIALS LIST（中文刊名与2026收录状态）
    ws_cn = wb["CHINESE JRS on SERIALS LIST"]
    cn_by_issn = {}
    cn_discontinued = set()
    cn_active_count = 0
    for i, row in enumerate(ws_cn.iter_rows(values_only=True)):
        if i < 2:
            continue
        issn = norm_issn(row[0])
        eissn = norm_issn(row[1])
        zh_name = str(row[2] or "").strip()
        en_name = str(row[4] or "").strip()
        status = str(row[6] or "").strip()
        oa_status = str(row[7] or "").strip()

        status_lower = status.lower()
        is_stopped = any(k in status_lower for k in ("discontin", "stop", "remove", "停止", "剔除", "暂缓"))
        if is_stopped:
            if issn:
                cn_discontinued.add(issn)
            if eissn:
                cn_discontinued.add(eissn)
            continue

        info = {
            "zh_name": zh_name,
            "en_name": en_name,
            "status": status,
            "oa_status": oa_status,
        }
        if issn:
            cn_by_issn[issn] = info
        if eissn:
            cn_by_issn[eissn] = info
        cn_active_count += 1

    # 2. 解析 SERIALS（有效期刊）
    ws_ser = wb["SERIALS"]
    active = []
    active_issns = set()
    for i, row in enumerate(ws_ser.iter_rows(values_only=True)):
        if i < 2:
            continue
        title = str(row[0] or "").strip()
        if not title:
            continue
        src_type = str(row[1] or "").strip()
        issn = norm_issn(row[2])
        eissn = norm_issn(row[3])
        publisher = str(row[4] or "").strip()
        country = str(row[5] or "").strip()
        lang = str(row[6] or "").strip()
        subjects = [str(row[c]).strip() for c in range(7, min(15, len(row))) if row[c] and str(row[c]).strip() != "-"]

        cn_info = cn_by_issn.get(issn) or cn_by_issn.get(eissn) or {}
        if issn in cn_discontinued or eissn in cn_discontinued:
            continue

        rec = {
            "name": title,
            "zh_name": cn_info.get("zh_name", ""),
            "source_type": src_type,
            "issn": issn,
            "eissn": eissn,
            "publisher": publisher,
            "country": country,
            "language": lang,
            "subjects": subjects,
            "ei_status_2026": cn_info.get("status", "Active"),
        }
        active.append(rec)
        if issn:
            active_issns.add(issn)
        if eissn:
            active_issns.add(eissn)

    # 补漏：若中文表中有效但未在 SERIALS 匹配到的 ISSN
    for issn_val, info in cn_by_issn.items():
        if issn_val and issn_val not in active_issns and info.get("zh_name"):
            active.append({
                "name": info.get("en_name") or info["zh_name"],
                "zh_name": info["zh_name"],
                "source_type": "Journal",
                "issn": issn_val,
                "eissn": "",
                "publisher": "",
                "country": "China",
                "language": "Chinese",
                "subjects": [],
                "ei_status_2026": info.get("status", "Active"),
            })
            active_issns.add(issn_val)

    # 3. 解析 DISCONTINUED（仅作停录警告，绝不用于定级）
    ws_dis = wb["DISCONTINUED"]
    discontinued = []
    for i, row in enumerate(ws_dis.iter_rows(values_only=True)):
        if i < 3:
            continue
        title = str(row[0] or "").strip()
        if not title:
            continue
        issn = norm_issn(row[1])
        eissn = norm_issn(row[2])
        publisher = str(row[3] or "").strip()
        final_year = str(row[4] or "").strip()
        discontinued.append({
            "name": title,
            "issn": issn,
            "eissn": eissn,
            "publisher": publisher,
            "final_year": final_year,
        })

    wb.close()

    out = {
        "meta": {
            "source": "Elsevier Engineering Village Compendex Source List (2026-08-07)",
            "active_count": len(active),
            "chinese_active_count": cn_active_count,
            "discontinued_count": len(discontinued),
            "note": "仅 active 列表纳入 EI Compendex (A类4级) 定级；discontinued 仅作历史停录警示，绝不定级。",
        },
        "journals": active,
        "discontinued": discontinued,
    }
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    sz = os.path.getsize(OUT_JSON) / 1024 / 1024
    print(
        f"EI Compendex 构建完成: active={len(active)} (含中文={cn_active_count}), "
        f"discontinued={len(discontinued)}, {sz:.2f} MB -> {OUT_JSON}"
    )


if __name__ == "__main__":
    build()
