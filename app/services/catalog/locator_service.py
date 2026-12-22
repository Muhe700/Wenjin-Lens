# -*- coding: utf-8 -*-
"""
app.services.catalog.locator_service
====================================
跨目录精准定位服务：聚合广中医308号、CSCD、北大核心、中科院预警、中科院1~4区镜像及折算规则。
"""
import re

from app.core.rules import normalize
from app.services.catalog.cas_repo import search_cas_for_locate
from app.services.catalog.chinese_core_repo import load_chinese_core
from app.services.catalog.ei_repo import check_ei_discontinued, find_ei_journal
from app.services.catalog.gzucms_repo import is_issn, load_catalog


def locate_journal_in_all_indexes(query: str):
    """跨所有权威索引目录（广中医308号、CSCD、北大核心、中科院预警及折算规则）精准定位期刊。"""
    if not query or not str(query).strip():
        return {
            "query": "",
            "found": False,
            "summary": "请输入期刊名称、ISSN、CN 或 检索规则进行跨目录精准定位",
            "matches": {
                "gzucms": [],
                "cscd": [],
                "pkucore": [],
                "cas_warning": [],
                "rules": [],
            },
        }

    qn = normalize(query)
    catalog = load_catalog()
    chinese_core = load_chinese_core()
    from app.services.risk_service import load_warning_db
    warning_db = load_warning_db()

    matches = {
        "gzucms": [],
        "cscd": [],
        "pkucore": [],
        "cssci": [],
        "ei": [],
        "cas_warning": [],
        "rules": [],
    }

    # 1. 广中医 308 号目录定位
    for cat in catalog.get("categories", []):
        cat_level = cat.get("level", "")
        cat_name = cat.get("name", "")
        for idx, item in enumerate(cat.get("items", [])):
            item_name = item.get("name", "")
            item_name_n = normalize(item_name)
            item_pub_n = normalize(item.get("publisher", ""))
            item_rem_n = normalize(item.get("remark", ""))

            matched = False
            if qn == item_name_n or (len(qn) >= 2 and qn in item_name_n):
                matched = True
            elif len(qn) >= 3 and (qn in item_pub_n or qn in item_rem_n):
                matched = True

            if matched:
                matches["gzucms"].append({
                    "catalog_id": "gzucms",
                    "catalog_title": "广中医重要期刊目录（校办〔2020〕308号）",
                    "level": cat_level,
                    "category": cat_name,
                    "serial": item.get("serial", str(idx + 1)),
                    "position_index": idx + 1,
                    "position_desc": f"广中医308号目录【{cat_name}】第 {item.get('serial', idx + 1)} 项",
                    "name": item_name,
                    "publisher": item.get("publisher", ""),
                    "remark": item.get("remark", ""),
                })

    # 2. CSCD / 北大核心 / CSSCI 库定位
    cscd_total = sum(1 for item in chinese_core if item.get("cscd_core") or item.get("cscd_ext"))
    for idx, j in enumerate(chinese_core):
        j_name = j.get("name", "")
        j_name_n = normalize(j_name)
        j_issn = normalize(j.get("issn", ""))
        j_cn = normalize(j.get("cn", ""))
        j_pub_n = normalize(j.get("publisher", ""))

        matched = False
        if qn == j_name_n or (len(qn) >= 3 and qn in j_name_n):
            matched = True
        elif is_issn(query) and j_issn and re.sub(r"[^0-9Xx]", "", j_issn).upper() == re.sub(r"[^0-9Xx]", "", qn).upper():
            matched = True
        elif j_cn and len(qn) >= 4 and qn in j_cn:
            matched = True
        elif len(qn) >= 4 and qn in j_pub_n:
            matched = True

        if matched:
            # CSCD 匹配
            if j.get("cscd_core") or j.get("cscd_ext"):
                cscd_type = "CSCD核心版 (从高升A2)" if j.get("cscd_core") else "CSCD扩展版 (认定A4)"
                matches["cscd"].append({
                    "catalog_id": "cscd",
                    "catalog_title": "中国科学引文数据库 (CSCD 2025-2026)",
                    "type": cscd_type,
                    "position_index": idx + 1,
                    "position_desc": f"CSCD 来源库（共 {cscd_total} 项）",
                    "name": j_name,
                    "issn": j.get("issn", ""),
                    "cn": j.get("cn", ""),
                    "publisher": j.get("publisher", ""),
                    "subject": j.get("subject", ""),
                    "extra": j.get("extra", []),
                })

            # 北大核心匹配
            if j.get("pkucore"):
                matches["pkucore"].append({
                    "catalog_id": "pkucore",
                    "catalog_title": "北京大学《中文核心期刊要目总览》(第10版/2023版)",
                    "type": "中文核心期刊 (从高升A3)",
                    "position_index": idx + 1,
                    "position_desc": f"北大中文核心目录第 {idx + 1} 项",
                    "name": j_name,
                    "issn": j.get("issn", ""),
                    "cn": j.get("cn", ""),
                    "publisher": j.get("publisher", ""),
                    "subject": j.get("subject", ""),
                    "extra": j.get("extra", []),
                })

            # CSSCI 匹配
            if j.get("cssci") or j.get("cssci_ext"):
                cssci_type = "CSSCI来源期刊 (从高升A2)" if j.get("cssci") else "CSSCI扩展版 (认定A3)"
                matches["cssci"].append({
                    "catalog_id": "cssci",
                    "catalog_title": "中文社会科学引文索引 (CSSCI 2025-2026)",
                    "type": cssci_type,
                    "position_index": idx + 1,
                    "position_desc": f"CSSCI 目录：{cssci_type}",
                    "name": j_name,
                    "issn": j.get("issn", ""),
                    "cn": j.get("cn", ""),
                    "publisher": j.get("publisher", ""),
                    "subject": j.get("subject", ""),
                })

    # 2.5 EI Compendex (2026-08) 定位
    ei_j, _, _ = find_ei_journal(query, issn=query if is_issn(query) else None)
    if ei_j:
        matches["ei"].append({
            "catalog_id": "ei",
            "catalog_title": "EI Compendex 有效源刊清单 (2026-08)",
            "type": "EI Compendex (认定A4)",
            "position_desc": "EI Compendex 有效收录源刊",
            "name": ei_j.get("name", query),
            "issn": ei_j.get("issn", ""),
            "publisher": ei_j.get("publisher", ""),
        })
    ei_disc = check_ei_discontinued(query, issn=query if is_issn(query) else None)
    if ei_disc:
        yr = ei_disc.get("final_year") or "未知年份"
        matches["ei"].append({
            "catalog_id": "ei_discontinued",
            "catalog_title": "EI Compendex 已停止收录清单",
            "type": f"EI已停录 (末期: {yr})",
            "position_desc": f"⚠️ EI 已于 {yr} 年停止收录",
            "name": ei_disc.get("name", query),
            "issn": ei_disc.get("issn", ""),
            "publisher": ei_disc.get("publisher", ""),
        })

    # 3. 中科院国际期刊预警名单定位
    for idx, w in enumerate(warning_db.get("journals", [])):
        w_name = w.get("name", "")
        w_name_n = normalize(w_name)
        w_issn = normalize(w.get("issn", ""))

        matched = False
        # 预警名单严格精准匹配（仅限刊名全等或 ISSN 全等），杜绝 "Nature" 误命中 "Discrete Dynamics in Nature and Society"
        if qn == w_name_n:
            matched = True
        elif is_issn(query) and w_issn and re.sub(r"[^0-9Xx]", "", w_issn).upper() == re.sub(r"[^0-9Xx]", "", qn).upper():
            matched = True

        if matched:
            matches["cas_warning"].append({
                "catalog_id": "cas_warning",
                "catalog_title": "中国科学院文献情报中心《国际期刊预警名单》",
                "risk_level": w.get("risk_level", "预警"),
                "year": w.get("year", ""),
                "reason": w.get("reason", "学术治理风险"),
                "position_index": idx + 1,
                "position_desc": f"中科院预警名单第 {idx + 1} 项 ({w.get('year')}年)",
                "name": w_name,
                "issn": w.get("issn", ""),
                "subject": w.get("subject", ""),
                "publisher": w.get("publisher", ""),
            })

    # 4. 广中医目录认定与升级折算规则
    for idx, rule in enumerate(catalog.get("rules", [])):
        rule_name = rule.get("name", "")
        rule_key = rule.get("key", "")
        if qn in normalize(rule_name) or qn in normalize(rule_key):
            matches["rules"].append({
                "catalog_id": "rules",
                "catalog_title": "广中医重要期刊认定与升级折算规则",
                "name": rule_name,
                "level": rule.get("level", ""),
                "label": rule.get("label", ""),
                "note": rule.get("note", ""),
                "position_desc": f"规则第 {idx + 1} 条：{rule_name} → {rule.get('label')}",
            })

    # 5. 中科院 1~4 区国际期刊开源历史镜像检索 (附关停历史声明)
    cas_hits = search_cas_for_locate(query, limit=5)
    matches["cas_jcr"] = cas_hits

    # 构造人性化总结
    found_catalogs = []
    if matches["gzucms"]:
        top = matches["gzucms"][0]
        found_catalogs.append(f"【广中医附件1/308号目录·{top['category']}】第{top['serial']}项")
    if matches["cscd"]:
        found_catalogs.append("【CSCD数据库】")
    if matches["pkucore"]:
        found_catalogs.append("【北大中文核心要目总览】")
    if matches["cssci"]:
        found_catalogs.append("【CSSCI来源及扩展版】")
    if matches["ei"]:
        found_catalogs.append("【EI Compendex清单】")
    if matches["cas_jcr"]:
        cas_top = matches["cas_jcr"][0]
        found_catalogs.append(f"【中科院{cas_top.get('zone', '')}区·开源镜像】")
    if matches["cas_warning"]:
        found_catalogs.append("⚠️【中科院预警名单】")
    if matches["rules"]:
        found_catalogs.append("【认定折算规则】")

    total_hits = sum(len(v) for v in matches.values())
    found = total_hits > 0
    if found:
        summary = f"已在 {'、'.join(found_catalogs)} 中命中精准匹配！"
    else:
        summary = f"未在各大权威目录中检索到“{query}”，建议检查名称拼写或使用统一刊号 (ISSN/CN) 再次定位。"

    return {
        "query": query,
        "found": found,
        "summary": summary,
        "matches": matches,
    }
