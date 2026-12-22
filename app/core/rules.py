# -*- coding: utf-8 -*-
"""
app.core.rules
==============
广中医重要期刊认定规则引擎与多索引收录计算模块。
实现核心特性：
  1. 多索引收录解析（同一期刊支持同时命中 CSCD、北大核心、SCIE、EI 等多个索引）
  2. 广中医“从高认定”仲裁（根据目录备注1：本表中所列刊物如进入更高级别，则按高级别期刊认定）
"""
import re
from app.core.constants import (
    LEVEL_ORDER,
    LEVEL_LABEL,
    KB_INDEX_TO_RULE,
    OWN_JOURNALS,
    RULE_QUERY_ALIASES,
)


def parse_zone_number(val):
    """从文本或数字中提取 1~4 区号，未匹配返回 None。"""
    if val is None or val == "":
        return None
    m = re.search(r"([1-4])", str(val))
    return int(m.group(1)) if m else None


def extract_best_cas_zone(major_zone, sub_categories_text=None):
    """依广中医备注 2、3“大类小类均予认定”，取大类与所有小类中的最高分区（数字最小）。
    返回: (best_zone: Optional[int], used_minor: bool, major_int: Optional[int])
    """
    major_int = parse_zone_number(major_zone)
    candidates = []
    if major_int is not None:
        candidates.append(major_int)

    minor_ints = []
    if sub_categories_text:
        # 兼容格式如: "PHARMACOLOGY(2区)；CHEMISTRY(1 [Q1])；MEDICINE(3)"
        for m in re.finditer(r"\(\s*([1-4])(?:\s*区|\s*\[|\s*\))", str(sub_categories_text)):
            minor_ints.append(int(m.group(1)))
        candidates.extend(minor_ints)

    if not candidates:
        return None, False, major_int
    best_zone = min(candidates)
    used_minor = major_int is not None and best_zone < major_int
    return best_zone, used_minor, major_int


def detect_wos_status_alert(wos_type):
    """检测 Clarivate Web of Science 异常收录状态（OnHold / Suppressed）。"""
    wt = str(wos_type or "").upper()
    if "SUPPRESSED" in wt:
        return "Suppressed"
    if "ONHOLD" in wt or "ON HOLD" in wt:
        return "OnHold"
    return None


def build_cas_indexes(wos_type, major_zone, sub_categories_text=None):
    """根据 WoS 子库与中科院大小类分区生成标准 indexes 字典，供 compute_level 唯一定级使用。
    注意：
      1. ESCI 不属于广中医 148 号文（附件1/308号目录）B 类（校内限定目录），绝不折算为 B 类。
      2. WoS 状态为 Suppressed（镇压/剔除审查）或 OnHold（暂停收录审查）时，不赋予 SCIE/SSCI/AHCI 定级资格，防止已异常期刊误定为 A 类。
    """
    wt = str(wos_type or "").upper()
    best_zone, used_minor, major_int = extract_best_cas_zone(major_zone, sub_categories_text)
    status_alert = detect_wos_status_alert(wt)
    is_suspended = status_alert in ("Suppressed", "OnHold")
    return {
        "indexes_verified": False,  # 开源历史镜像仅作参考/暂定，不冒充官方实时核验
        "scie_zone": best_zone if (not is_suspended and "SCIE" in wt and best_zone is not None) else None,
        "ssci_zone": best_zone if (not is_suspended and "SSCI" in wt and best_zone is not None) else None,
        "ahci": (not is_suspended) and ("AHCI" in wt),
        "cas_major_zone": major_int,
        "cas_best_zone": best_zone,
        "cas_used_minor": used_minor,
        "wos_status_alert": status_alert,
    }


def compute_cas_rule_level(catalog, wos_type, major_zone, sub_categories_text=None):
    """通过 journal_catalog.json 的统一规则引擎计算中科院期刊折算级别（无硬编码）。
    返回: (level_or_none, reasons, used_minor, best_zone)
    """
    idx = build_cas_indexes(wos_type, major_zone, sub_categories_text)
    best, reasons, _ = compute_level(catalog, None, {"indexes": idx})
    return best, reasons, idx["cas_used_minor"], idx["cas_best_zone"]


def normalize(s):
    """归一化：去空白、书名号、引号等装饰字符，转小写。"""
    if not s:
        return ""
    s = str(s).strip().lower()
    s = s.replace("《", "").replace("》", "").replace("「", "").replace("」", "")
    s = re.sub(r"\s+", "", s)
    s = s.replace("（", "(").replace("）", ")")
    return s


def is_rule_query(q):
    """判定输入是否为“索引规则查询”：
    含中文（如“北大核心”“SCIE 1区”），或为短英文索引词（如 SCIE/SSCI/EI/ISR）。
    纯英文长名称（如期刊英文名含 science/scie 子串）不做规则查询，避免误判。"""
    q_str = str(q).strip()
    has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in q_str)
    if has_cjk:
        return True
    return len(normalize(q_str)) <= 8


def _match_rule_alias(alias_norm: str, q_raw_lower: str, qn: str, is_zone_alias: bool = False) -> bool:
    """安全匹配索引规则别名：
    - 含中文别名沿用子串匹配；
    - 纯 ASCII 缩写别名（如 ei / isr / ahci / a&hci / scie）要求精确匹配或词边界匹配，
      防止 'Beijing' / 'Ageing' 误撞 'ei' 或 'Science' 误撞 'scie'。
    """
    has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in alias_norm)
    if has_cjk:
        return alias_norm in qn
    if qn == alias_norm:
        return True
    escaped = re.escape(alias_norm)
    if is_zone_alias:
        # 允许 'scie 1区' / 'scie1区' / 'ssci二区' 等紧跟分区词的写法
        return re.search(rf"(?<![a-z0-9]){escaped}(?=(?:[1-4一二三四]区)|[^a-z0-9]|$)", q_raw_lower) is not None
    # 非分区类短英文缩写必须满足独立词边界（如 'ei compendex' / 'a&hci' / 'cpci-s'）
    return re.search(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])", q_raw_lower) is not None


def find_rule(catalog, q):
    """索引规则查询：返回 (rule_key, level, rule_name) 或 (need_zone, None, None) 或 None。"""
    if not is_rule_query(q):
        return None
    q_raw_lower = str(q).strip().lower()
    qn = normalize(q)
    rules_by_key = {r["key"]: r for r in catalog.get("rules", [])}
    zone_missing = False
    for key, aliases in RULE_QUERY_ALIASES.items():
        is_zone = key in ("scie_zone", "ssci_zone")
        for a in aliases:
            if _match_rule_alias(normalize(a), q_raw_lower, qn, is_zone_alias=is_zone):
                # 分区类规则需要具体区号
                if is_zone:
                    zone = None
                    m = re.search(r"([1-4])区", qn)
                    if m:
                        zone = m.group(1)
                    else:
                        for zh, num in (("一", "1"), ("二", "2"), ("三", "3"), ("四", "4")):
                            if f"{zh}区" in qn:
                                zone = num
                                break
                    if not zone:
                        zone_missing = True
                        continue
                    fkey = f"{key}{zone}"
                else:
                    fkey = key
                r = rules_by_key.get(fkey)
                if r:
                    return (fkey, r["level"], r["name"])
    # 直接输入规则全名
    for r in catalog.get("rules", []):
        if normalize(r["name"]) == qn or normalize(r["name"]) in qn:
            return (r["key"], r["level"], r["name"])
    if zone_missing:
        return ("need_zone", None, None)
    return None


def kb_rule_hits(kb_rec):
    """由知识库索引字段得出命中的 (rule_key) 列表。"""
    hits = []
    if not kb_rec:
        return hits
    indexes = kb_rec.get("indexes") or {}
    for field, tmpl in KB_INDEX_TO_RULE:
        val = indexes.get(field)
        if not val:
            continue
        if field in ("scie_zone", "ssci_zone"):
            m = re.search(r"([1-4])", str(val))
            if m:
                hits.append(tmpl.format(zone=m.group(1)))
        else:
            hits.append(tmpl)
    return hits


def compute_level(catalog, journal_rec, kb_rec):
    """计算广中医认定级别，返回 (best_level, reasons, upgraded)。
    同时支持单刊多索引收录，并依广中医备注1“从高认定”。
    仅承认 journal_catalog.json 中的官方列名与 rules 规则，不做硬编码兜底。"""
    rules_by_key = {r["key"]: r for r in catalog.get("rules", [])}
    levels = []
    reasons = []
    if journal_rec and journal_rec.get("level") in LEVEL_ORDER:
        lv = journal_rec["level"]
        levels.append(lv)
        reasons.append(f"目录列名：{journal_rec.get('category','')}（{journal_rec.get('name','')}）")
    for key in kb_rule_hits(kb_rec):
        r = rules_by_key.get(key)
        if r:
            levels.append(r["level"])
            reasons.append(f"索引命中：{r['name']} → {r['level']}")
    if not levels:
        return None, reasons, False
    best = min(levels, key=lambda x: LEVEL_ORDER.get(x, 99))
    # “进入更高级别，按高级别认定”：索引规则级别高于目录直接列名级别
    catalog_level = journal_rec["level"] if (journal_rec and journal_rec.get("level") in LEVEL_ORDER) else None
    upgraded = (
        catalog_level is not None
        and LEVEL_ORDER.get(best, 99) < LEVEL_ORDER.get(catalog_level, 99)
        and any(reason.startswith("索引命中") for reason in reasons)
    )
    return best, reasons, upgraded


def evaluate_level(
    catalog,
    journal_rec,
    kb_rec,
    matched_by="",
    in_catalog=False,
    in_official_core=False,
    used_cas_mirror=False,
    conflict_reasons=None,
    reference_tags=None,
    warning_info=None,
    ei_discontinued_notice=None,
):
    """统一评级评估函数（宁可不定级/标注存疑，也不胡乱定级）。
    返回标准 level_info 字典:
      - level: A1/A2/A3/A4/B 或 None
      - label: 中文级别标签
      - reasons: 判定依据
      - upgraded: 是否触发备注1从高升级
      - confidence: verified / tentative / doubtful
      - doubt_reasons: 存疑或待核验原因列表
      - conditions: 备注与适用条件提示
      - reference_tags: 仅作参考、不参与308号文硬定级的学术标签（如 Nature Index / 科技核心 / 卓越计划）
    """
    best, reasons, upgraded = compute_level(catalog, journal_rec if in_catalog else None, kb_rec)
    doubt_reasons = list(conflict_reasons or [])
    conditions = []
    ref_tags = list(reference_tags or [])

    idx = (kb_rec or {}).get("indexes") or {}
    journal_name = (journal_rec or {}).get("name") or (kb_rec or {}).get("basic", {}).get("name") or ""

    # 1. 适用条件与备注提示
    if idx.get("scie_zone"):
        conditions.append("SCIE 分区按论文正式发表当年中国科学院文献情报中心分区（大类小类均予认定）为准")
        if idx.get("cas_used_minor"):
            reasons.append(
                f"依据备注2（大类小类均予认定）：小类最高 {idx.get('cas_best_zone')} 区高于大类 {idx.get('cas_major_zone')} 区"
            )
    if idx.get("ssci_zone"):
        conditions.append("SSCI 分区：2020-12-31 前发表按科睿唯安执行，2021-01-01 起按中科院分区（大类小类均予认定）执行")
        if idx.get("cas_used_minor"):
            reasons.append(
                f"依据备注3（大类小类均予认定）：小类最高 {idx.get('cas_best_zone')} 区高于大类 {idx.get('cas_major_zone')} 区"
            )
    if idx.get("xhwd"):
        conditions.append("《新华文摘》需为论文全文转载")
    if idx.get("rdfy"):
        conditions.append("《人大复印报刊资料》需 3000 字以上全文转载，不含文摘/索引系列及原发性期刊")
    if journal_name in OWN_JOURNALS:
        conditions.append("目录备注4：本单位期刊每人每次职称申报仅限使用 1 篇作为有效业绩")
    if ei_discontinued_notice:
        conditions.append(ei_discontinued_notice)

    # 2. WoS 收录状态异常警示（OnHold / Suppressed）
    wos_alert = idx.get("wos_status_alert")
    if wos_alert == "Suppressed":
        doubt_reasons.append(
            "⚠️ Clarivate Web of Science 状态异常：该刊处于 Suppressed（镇压/剔除审查）状态，已暂停按 SCIE/SSCI/AHCI 定级，当前投稿可能无法被正式检索或认定"
        )
    elif wos_alert == "OnHold":
        doubt_reasons.append(
            "⚠️ Clarivate Web of Science 状态异常：该刊处于 On Hold（暂停收录审查）状态，审查期间论文暂不入库，已暂停按 SCIE/SSCI/AHCI 定级"
        )

    # 2.5 中科院国际期刊预警名单时效分层提示（近两年现行预警强制标存疑；2020-2023 历史预警作为条件提示）
    has_active_warning = False
    if warning_info and warning_info.get("is_warned"):
        raw_years = warning_info.get("years") or ([warning_info.get("year")] if warning_info.get("year") else [])
        parsed_years = []
        for y in raw_years:
            m_yr = re.search(r"(20\d{2})", str(y or ""))
            if m_yr:
                parsed_years.append(int(m_yr.group(1)))
        latest_warn_year = max(parsed_years) if parsed_years else 0
        warn_yr_str = str(warning_info.get("year") or (latest_warn_year if latest_warn_year else ""))
        warn_reason = warning_info.get("reason") or "中科院国际期刊预警名单"
        if latest_warn_year >= 2024:
            has_active_warning = True
            doubt_reasons.insert(
                0,
                f"⚠️ 中科院国际期刊预警警示：该刊已列入 {warn_yr_str} 年中科院《国际期刊预警名单》（{warn_reason}），多数单位不予认定或从严审核，请务必核实学校最新政策",
            )
        else:
            conditions.append(
                f"历史预警提示：该刊曾列入 {warn_yr_str} 年中科院《国际期刊预警名单》（{warn_reason}），近年未再上榜，建议核实学校最新政策是否仍受限"
            )

    # 3. 模糊匹配熔断：未通过刊名全称/别名/ISSN/CN 唯一精确命中时，强制标为存疑
    is_fuzzy = "模糊" in (matched_by or "")
    if is_fuzzy:
        doubt_reasons.append(f"当前仅通过“{matched_by}”命中，建议核对官方全称或 ISSN/CN 后再确认级别")

    # 4. 冲突熔断：存在跨信源冲突时，宁可标为存疑也不静默选边
    has_conflict = bool(conflict_reasons)
    has_wos_alert = bool(wos_alert)

    # 5. 判定置信度
    if has_conflict or is_fuzzy or has_wos_alert or has_active_warning:
        confidence = "doubtful"
    elif best is None:
        confidence = "doubtful"
        if ref_tags:
            doubt_reasons.append(
                f"该刊命中参考标签（{'；'.join(ref_tags)}），但未列入广中医校办〔2022〕148号（附件1/308号目录）硬定级规则，暂不自动定级"
            )
        else:
            doubt_reasons.append("未命中广中医校办〔2022〕148号（附件1/308号目录）列名及任何已核验 A 类索引规则，暂不定级")
    elif used_cas_mirror and not (in_catalog and LEVEL_ORDER.get(journal_rec.get("level"), 99) <= LEVEL_ORDER.get(best, 99)):
        # 最终最高级别依赖历史开源中科院镜像时，标为暂定/需核验
        confidence = "tentative"
        doubt_reasons.append(
            "当前最高级别依据中科院 2025 最后发布版本（该在线服务已停更，学校学术业绩认定工作属于过渡期），请以学校最新正式通知为准"
        )
    elif not in_catalog and not in_official_core and not idx.get("indexes_verified"):
        confidence = "tentative"
        doubt_reasons.append("收录索引尚未通过官方离线目录或人工核验确认，建议联网多源校准")
    else:
        confidence = "verified"

    # 若存在冲突，且没有官方目录硬保底（或唯一依据本身就是冲突的 EI），则宁可不定级
    effective_level = best
    has_only_conflicted_ei = (
        has_conflict
        and any("EI 收录状态冲突" in str(c) for c in (conflict_reasons or []))
        and not in_catalog
        and not any(
            idx.get(k)
            for k in ("scie_zone", "ssci_zone", "cscd_core", "cscd_ext", "cssci_core", "cssci_ext", "pkucore", "ahci")
        )
    )
    if (has_conflict and not in_catalog and not in_official_core) or has_only_conflicted_ei:
        effective_level = None
        label = "存疑/暂不定级（多源冲突，请核验）"
    elif effective_level:
        base_label = LEVEL_LABEL.get(effective_level, effective_level)
        if confidence == "doubtful":
            label = f"{base_label}（存疑待核）"
        elif confidence == "tentative":
            label = f"{base_label}（暂定/待核当年分区）"
        else:
            label = base_label
    elif wos_alert == "Suppressed":
        label = "未定级/暂停认定（WoS Suppressed 镇压审查）"
    elif wos_alert == "OnHold":
        label = "未定级/暂停认定（WoS On Hold 暂停收录审查）"
    else:
        label = "未定级/待核验"

    return {
        "level": effective_level,
        "label": label,
        "reasons": reasons,
        "upgraded": upgraded if effective_level else False,
        "confidence": confidence,
        "doubt_reasons": doubt_reasons,
        "conditions": conditions,
        "reference_tags": ref_tags,
    }


def index_summary(kb_rec):
    """把知识库索引字段汇总成一行文本（用分号串联所有命中索引）。"""
    idx = (kb_rec or {}).get("indexes") or {}
    parts = []
    if idx.get("scie_zone"):
        parts.append(f"SCIE(中科院{idx['scie_zone']}区)")
    if idx.get("ssci_zone"):
        parts.append(f"SSCI(中科院{idx['ssci_zone']}区)")
    for field, label in (
        ("cscd_core", "CSCD核心版"),
        ("cscd_ext", "CSCD扩展版"),
        ("cssci_core", "CSSCI核心版"),
        ("cssci_ext", "CSSCI扩展版"),
        ("pkucore", "北大核心"),
        ("chss_core", "人文社科核心要览"),
        ("ahci", "A&HCI"),
        ("ei", "EI"),
        ("cpci_s", "CPCI-S"),
        ("cpci_ssh", "CPCI-SSH"),
        ("isr", "ISR"),
        ("xhwd", "新华文摘转载"),
        ("rdfy", "人大复印转载"),
    ):
        if idx.get(field):
            parts.append(label)
    if idx.get("extra"):
        parts.extend(idx["extra"])
    if not parts:
        if kb_rec and idx.get("indexes_verified"):
            return "未命中主流索引"
        return "待核验"
    return "；".join(parts)
