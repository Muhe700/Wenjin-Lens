# -*- coding: utf-8 -*-
"""
app.services.journal_service
============================
期刊检索、评级判定与数据核验领域服务 (Domain Service & Facade)。
统一封装了多级级联检索引擎、广中医认定规则评估、中科院预警风险扫描及决策台账自动沉淀逻辑，
为 Web API 层与 CLI 终端层提供高内聚、低耦合的标准数据交互接口。
"""
import re
from typing import Any, Dict, Optional, Tuple

from app.config import get_api_key
from app.core.constants import LEVEL_LABEL
from app.core.rules import evaluate_level, find_rule
from app.services.academic_api import fetch_open_academic_metadata
from app.services.ai_verifier import fetch_journal_from_gemini, verify_journal_conflict_online
from app.services.catalog_service import (
    check_ei_discontinued,
    find_cas_journal,
    find_chinese_core,
    find_ei_journal,
    find_journal,
    is_issn,
    load_catalog,
)
from app.services.kb_service import find_in_kb, load_kb, upsert_kb_record
from app.services.risk_service import check_cas_warning
from app.services.track_service import build_track_row, upsert_track

# 权威离线目录已完整覆盖的索引维度：严禁动态知识库 (journal_kb.json) 越权覆盖或复活已剔除/过期收录状态
_AUTHORITATIVE_INDEX_FIELDS = (
    "cscd_core",
    "cscd_ext",
    "cssci_core",
    "cssci_ext",
    "pkucore",
    "ei",
    "ahci",
    "scie_zone",
    "ssci_zone",
)


def _sanitize_dynamic_kb(kb_rec: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """剥离动态知识库中属于权威离线目录管辖的索引字段，防止未来目录更新后过期缓存复活误定级。"""
    if not isinstance(kb_rec, dict):
        return kb_rec
    sanitized = dict(kb_rec)
    raw_idx = kb_rec.get("indexes")
    if isinstance(raw_idx, dict):
        clean_idx = dict(raw_idx)
        for f in _AUTHORITATIVE_INDEX_FIELDS:
            if f in clean_idx:
                clean_idx[f] = None if f in ("scie_zone", "ssci_zone") else False
        # 仅保留非权威离线目录覆盖的补充核验字段（如 chss_core/cpci/isr/xhwd/rdfy）
        has_supplemental = any(
            bool(clean_idx.get(k)) for k in ("chss_core", "cpci_s", "cpci_ssh", "isr", "xhwd", "rdfy")
        )
        if not has_supplemental:
            clean_idx["indexes_verified"] = False
        sanitized["indexes"] = clean_idx
    return sanitized


def _parse_cas_zone_strict(val: Any) -> Optional[int]:
    """严格解析中科院分区号（1~4），拒绝将 JCR 分位（如 Q1~Q4）误解析为中科院分区。"""
    if val is None or val == "":
        return None
    s = str(val).strip()
    if re.match(r"^Q[1-4]\b", s, flags=re.IGNORECASE):
        return None
    m = re.search(r"([1-4])", s)
    return int(m.group(1)) if m else None


def _lookup_cas_with_fallback(issn_hint: Optional[str], name_hint: Optional[str], allow_fuzzy: bool = False):
    """先按 ISSN/E-ISSN 查找中科院库；未命中时自动回退按官方全称精确查找（修复 Print/E-ISSN 差异漏升）。"""
    if issn_hint:
        cas_j, cas_kb, cas_by = find_cas_journal(issn_hint, allow_fuzzy=False)
        if cas_j:
            return cas_j, cas_kb, cas_by
    if name_hint:
        return find_cas_journal(name_hint, allow_fuzzy=allow_fuzzy)
    return None, None, None


def _merge_kb_evidence(base_kb: Optional[Dict[str, Any]], extra_kb: Optional[Dict[str, Any]], prefer_base_indexes: bool = True):
    """合并多源知识库证据字典，并检测 SCIE/SSCI 分区冲突。
    返回: (merged_kb, conflict_reasons, reference_tags)
    """
    merged: Dict[str, Any] = {}
    conflict_reasons = []
    ref_tags = []

    for src in (base_kb, extra_kb):
        if not isinstance(src, dict):
            continue
        for tag in src.get("reference_tags") or []:
            if tag and tag not in ref_tags:
                ref_tags.append(tag)

    b_idx = (base_kb or {}).get("indexes") or {}
    e_idx = (extra_kb or {}).get("indexes") or {}

    # 拷贝非索引元数据
    for src in (extra_kb, base_kb):
        if not isinstance(src, dict):
            continue
        for k, v in src.items():
            if k in ("indexes", "reference_tags"):
                continue
            if v and not merged.get(k):
                merged[k] = v

    # 合并索引字段：布尔索引取并集（任一权威源命中即命中），分区字段检测冲突
    merged_idx: Dict[str, Any] = dict(e_idx)
    for k, v in b_idx.items():
        if k in ("scie_zone", "ssci_zone"):
            continue
        if k == "extra":
            merged_extra = list(merged_idx.get("extra") or [])
            for item in v or []:
                if item and "广中医认定" not in str(item) and item not in merged_extra:
                    merged_extra.append(item)
            merged_idx["extra"] = merged_extra
        elif isinstance(v, bool):
            merged_idx[k] = bool(merged_idx.get(k)) or v
        elif v and (prefer_base_indexes or not merged_idx.get(k)):
            merged_idx[k] = v

    for zone_field, label in (("scie_zone", "SCIE"), ("ssci_zone", "SSCI")):
        bv = _parse_cas_zone_strict(b_idx.get(zone_field))
        ev = _parse_cas_zone_strict(e_idx.get(zone_field))
        if bv is not None and ev is not None and bv != ev:
            conflict_reasons.append(
                f"{label} 分区存在多源冲突：知识库记录为 {bv} 区，中科院历史镜像库记录为 {ev} 区，请人工核对发表当年官方分区"
            )
            merged_idx[zone_field] = bv if prefer_base_indexes else ev
        elif bv is not None:
            merged_idx[zone_field] = bv
        elif ev is not None:
            merged_idx[zone_field] = ev
        else:
            merged_idx[zone_field] = None

    # 净化 extra 中可能残留的“广中医认定A*级”字样
    if merged_idx.get("extra"):
        merged_idx["extra"] = [x for x in merged_idx["extra"] if x and "广中医认定" not in str(x)]

    merged_idx["indexes_verified"] = bool(b_idx.get("indexes_verified") or e_idx.get("indexes_verified"))
    merged["indexes"] = merged_idx
    if ref_tags:
        merged["reference_tags"] = ref_tags
    return merged, conflict_reasons, ref_tags


class JournalService:
    """选刊助手核心业务领域服务。"""

    @classmethod
    def _assemble_journal_response(
        cls,
        catalog: Dict[str, Any],
        journal_rec: Dict[str, Any],
        kb_rec: Optional[Dict[str, Any]],
        matched_by: str,
        in_catalog: bool,
        in_official_core: bool,
        used_cas_mirror: bool,
        conflict_reasons: list,
        reference_tags: list,
        auto_track: bool,
        user_id: Optional[str],
    ) -> Dict[str, Any]:
        all_conflicts = list(conflict_reasons or [])
        issn_val = journal_rec.get("issn") or (kb_rec or {}).get("basic", {}).get("issn")
        eissn_val = journal_rec.get("eissn") or (kb_rec or {}).get("basic", {}).get("eissn")
        extra_issns = [x for x in (eissn_val, (kb_rec or {}).get("basic", {}).get("eissn")) if x]

        # 统一核查 EI 已停止收录名单：仅当该刊同时宣称 EI 在库时计为冲突，避免误清零现役 SCIE/SSCI 期刊级别
        ei_disc = check_ei_discontinued(journal_rec["name"], issn=issn_val) or (
            check_ei_discontinued(journal_rec["name"], issn=eissn_val) if eissn_val else None
        )
        ei_discontinued_notice = None
        if ei_disc:
            yr = ei_disc.get("final_year") or "未知年份"
            has_ei_active = bool(((kb_rec or {}).get("indexes") or {}).get("ei"))
            if has_ei_active:
                all_conflicts.append(
                    f"⚠️ EI 收录状态冲突：该刊同时出现在 EI Compendex 2026-08 有效清单与停止收录清单（末期：{yr}），请人工核验最新 EI 检索状态"
                )
            else:
                ei_discontinued_notice = (
                    f"EI 停录提示：该刊曾被 EI 收录，但已出现在 Compendex 停止收录清单（末期：{yr}），当前投稿不计入 EI"
                )

        # 先扫描中科院预警名单，将现行预警纳入定级置信度评估
        warning_info = check_cas_warning(journal_rec["name"], issn_val, extra_issns=extra_issns)

        level_info = evaluate_level(
            catalog=catalog,
            journal_rec=journal_rec,
            kb_rec=kb_rec,
            matched_by=matched_by,
            in_catalog=in_catalog,
            in_official_core=in_official_core,
            used_cas_mirror=used_cas_mirror,
            conflict_reasons=all_conflicts,
            reference_tags=reference_tags,
            warning_info=warning_info,
            ei_discontinued_notice=ei_discontinued_notice,
        )
        best = level_info["level"]
        track_row = build_track_row(
            journal_rec, kb_rec, catalog, best, kb_only=not in_catalog, level_info=level_info
        )
        if auto_track:
            upsert_track(track_row, user_id=user_id)
        return {
            "type": "journal",
            "name": journal_rec["name"],
            "matched_by": matched_by,
            "in_catalog": in_catalog,
            "catalog": journal_rec,
            "kb": kb_rec or {},
            "warning_info": warning_info,
            "level_info": level_info,
            "track_row": track_row,
        }

    @classmethod
    def _assemble_with_cas_and_ei(
        cls,
        catalog: Dict[str, Any],
        journal_rec: Dict[str, Any],
        base_kb: Optional[Dict[str, Any]],
        matched_by: str,
        in_catalog: bool,
        in_official_core: bool,
        auto_track: bool,
        user_id: Optional[str],
        extra_kb: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        issn_hint = journal_rec.get("issn") or (base_kb or {}).get("basic", {}).get("issn")
        eissn_hint = journal_rec.get("eissn") or (base_kb or {}).get("basic", {}).get("eissn")
        merged_kb, conflicts_1, ref_tags_1 = _merge_kb_evidence(base_kb, extra_kb, prefer_base_indexes=True)

        cas_j, cas_kb, _ = _lookup_cas_with_fallback(issn_hint or eissn_hint, journal_rec["name"], allow_fuzzy=False)
        used_cas_mirror = bool(cas_j)
        merged_kb, conflicts_2, ref_tags_2 = _merge_kb_evidence(merged_kb, cas_kb, prefer_base_indexes=True)

        _, ei_kb, _ = find_ei_journal(journal_rec["name"], issn=issn_hint or eissn_hint)
        merged_kb, conflicts_3, ref_tags_3 = _merge_kb_evidence(merged_kb, ei_kb, prefer_base_indexes=True)

        # 若 CAS 有参考指标或异常状态，透传给 journal_rec 以便前端展示
        if cas_j and not journal_rec.get("reference_metrics") and cas_j.get("reference_metrics"):
            journal_rec = {**journal_rec, "reference_metrics": cas_j["reference_metrics"]}
        if cas_j and not journal_rec.get("disclaimer") and cas_j.get("disclaimer"):
            journal_rec = {**journal_rec, "disclaimer": cas_j["disclaimer"]}
        if cas_j and not journal_rec.get("eissn") and cas_j.get("eissn"):
            journal_rec = {**journal_rec, "eissn": cas_j["eissn"]}

        return cls._assemble_journal_response(
            catalog=catalog,
            journal_rec=journal_rec,
            kb_rec=merged_kb,
            matched_by=matched_by,
            in_catalog=in_catalog,
            in_official_core=bool(in_official_core or ei_kb),
            used_cas_mirror=used_cas_mirror,
            conflict_reasons=conflicts_1 + conflicts_2 + conflicts_3,
            reference_tags=list(dict.fromkeys(ref_tags_1 + ref_tags_2 + ref_tags_3)),
            auto_track=auto_track,
            user_id=user_id,
        )

    @classmethod
    def search(cls, query: str, auto_track: bool = True, user_id: Optional[str] = None) -> Dict[str, Any]:
        """执行统一的多层级联选刊检索流程（全库精确匹配优先 -> 风险/停录 -> 索引规则 -> 模糊兜底）。
        彻底根除模糊匹配截胡顶刊（如 Lancet/NEJM）与吞没预警/停录名单的缺陷。
        """
        q = (query or "").strip()
        if not q:
            return {
                "type": "error",
                "message": "查询关键词不能为空",
            }

        catalog = load_catalog()
        kb = load_kb()

        # 1. 广中医校办〔2022〕148号（附件1/308号目录）精确/别名/核心名/ISSN/CN 匹配
        journal_rec, matched_by, candidates = find_journal(catalog, q)
        if journal_rec and "模糊" not in (matched_by or ""):
            kb_rec = _sanitize_dynamic_kb(kb.get("records", {}).get(journal_rec["name"]))
            issn_hint = journal_rec.get("issn") or (kb_rec or {}).get("basic", {}).get("issn")
            core_j, core_kb, _ = find_chinese_core(issn_hint or journal_rec["name"], allow_fuzzy=False)
            if not core_j and issn_hint:
                core_j, core_kb, _ = find_chinese_core(journal_rec["name"], allow_fuzzy=False)
            return cls._assemble_with_cas_and_ei(
                catalog=catalog,
                journal_rec=journal_rec,
                base_kb=core_kb or kb_rec,
                extra_kb=kb_rec if core_kb else None,
                matched_by=matched_by,
                in_catalog=True,
                in_official_core=bool(core_j),
                auto_track=auto_track,
                user_id=user_id,
            )

        # 2. 中文核心 / CSCD / CSSCI / 科技核心 / Nature Index 精确匹配
        core_j, core_kb, core_matched = find_chinese_core(q, allow_fuzzy=False)
        if core_j:
            existing_kb = _sanitize_dynamic_kb(kb.get("records", {}).get(core_j["name"]) or {})
            return cls._assemble_with_cas_and_ei(
                catalog=catalog,
                journal_rec=core_j,
                base_kb=core_kb,
                extra_kb=existing_kb,
                matched_by=core_matched,
                in_catalog=False,
                in_official_core=True,
                auto_track=auto_track,
                user_id=user_id,
            )

        # 3. 本地知识库 (KB) 精确匹配
        kb_name, kb_matched, kb_rec = find_in_kb(kb, q, allow_fuzzy=False)
        if kb_rec:
            safe_kb_rec = _sanitize_dynamic_kb(kb_rec)
            basic = (safe_kb_rec or {}).get("basic") or {}
            synthetic = {
                "name": kb_name,
                "publisher": basic.get("publisher", ""),
                "issn": basic.get("issn", ""),
                "cn": basic.get("cn", ""),
            }
            return cls._assemble_with_cas_and_ei(
                catalog=catalog,
                journal_rec=synthetic,
                base_kb=safe_kb_rec,
                matched_by=kb_matched,
                in_catalog=False,
                in_official_core=False,
                auto_track=auto_track,
                user_id=user_id,
            )

        # 4. 中科院 1~4 区历史开源镜像精确匹配（先于模糊匹配，防止 Lancet/NEJM 等被截胡）
        cas_j, cas_kb, cas_matched = find_cas_journal(q, allow_fuzzy=False)
        if cas_j:
            existing_kb = _sanitize_dynamic_kb(kb.get("records", {}).get(cas_j["name"]) or {})
            merged_kb, conflicts_1, ref_tags_1 = _merge_kb_evidence(cas_kb, existing_kb, prefer_base_indexes=True)
            _, ei_kb, _ = find_ei_journal(cas_j["name"], issn=cas_j.get("issn") or cas_j.get("eissn"))
            merged_kb, conflicts_2, ref_tags_2 = _merge_kb_evidence(merged_kb, ei_kb, prefer_base_indexes=True)
            return cls._assemble_journal_response(
                catalog=catalog,
                journal_rec=cas_j,
                kb_rec=merged_kb,
                matched_by=cas_matched,
                in_catalog=False,
                in_official_core=bool(ei_kb),
                used_cas_mirror=True,
                conflict_reasons=conflicts_1 + conflicts_2,
                reference_tags=list(dict.fromkeys(ref_tags_1 + ref_tags_2)),
                auto_track=auto_track,
                user_id=user_id,
            )

        # 5. EI Compendex (2026-08) 有效源刊精确匹配
        ei_j, ei_kb, ei_matched = find_ei_journal(q, issn=q if is_issn(q) else None)
        if ei_j:
            return cls._assemble_journal_response(
                catalog=catalog,
                journal_rec=ei_j,
                kb_rec=ei_kb,
                matched_by=ei_matched,
                in_catalog=False,
                in_official_core=True,
                used_cas_mirror=False,
                conflict_reasons=[],
                reference_tags=[],
                auto_track=auto_track,
                user_id=user_id,
            )

        # 6. 中科院预警名单 与 EI 停止收录名单精确匹配（两者同步排查，严禁互吞）
        ei_disc = check_ei_discontinued(q, issn=q if is_issn(q) else None)
        warn = check_cas_warning(q, q if is_issn(q) else None)
        if ei_disc or (warn and warn.get("is_warned")):
            display_name = (ei_disc or {}).get("name") or (warn or {}).get("name") or q
            display_issn = (ei_disc or {}).get("issn") or (warn or {}).get("issn") or ""
            # 交叉补充另一种警示
            if ei_disc and not warn:
                warn = check_cas_warning(display_name, display_issn, extra_issns=[ei_disc.get("eissn")])
            if warn and not ei_disc:
                ei_disc = check_ei_discontinued(display_name, issn=display_issn)

            doubts = []
            reasons = []
            category_parts = []
            label_parts = []
            matched_parts = []
            if ei_disc:
                yr = ei_disc.get("final_year") or "未知年份"
                doubts.append(f"该刊曾被 EI 收录，但已于 {yr} 年从 Compendex 源刊清单移除，当前投稿不计入 EI")
                category_parts.append(f"EI已停止收录（末期：{yr}）")
                label_parts.append(f"EI 已于 {yr} 年停止收录")
                matched_parts.append("EI停止收录名单匹配")
            if warn and warn.get("is_warned"):
                doubts.append(f"命中中科院《国际期刊预警名单》({warn.get('year', '')}年：{warn.get('reason', '')})")
                reasons.append(f"命中中科院《国际期刊预警名单》({warn.get('year', '')}年)")
                category_parts.append("预警期刊（未入学校目录）")
                label_parts.append(f"预警期刊（{warn.get('year', '')}年：{warn.get('reason', '')}）")
                matched_parts.append("中科院预警名单匹配")

            return {
                "type": "journal",
                "name": display_name,
                "matched_by": " / ".join(matched_parts),
                "in_catalog": False,
                "catalog": {
                    "name": display_name,
                    "issn": display_issn,
                    "level": None,
                    "category": "；".join(category_parts),
                },
                "kb": {},
                "warning_info": warn if (warn and warn.get("is_warned")) else None,
                "level_info": {
                    "level": None,
                    "label": f"⚠️ 未定级（{'；'.join(label_parts)}）",
                    "reasons": reasons,
                    "upgraded": False,
                    "confidence": "doubtful",
                    "doubt_reasons": doubts,
                    "conditions": [],
                    "reference_tags": [],
                },
                "track_row": None,
            }

        # 7. 索引定级规则直接匹配（置于所有精确刊名之后，避免英文刊名被规则别名抢注）
        rule_hit = find_rule(catalog, q)
        if rule_hit:
            if rule_hit[0] == "need_zone":
                return {
                    "type": "rule_need_zone",
                    "message": f"“{q}”命中 SCIE/SSCI 分区规则但未给出区号，请补充分区，如：SCIE 1区 / SSCI 2区（1~4区）。",
                }
            zone_num = None
            wos_type = ""
            if "scie" in rule_hit[0] or "ssci" in rule_hit[0]:
                wos_type = "SCIE" if "scie" in rule_hit[0] else "SSCI"
                for z_char in ("1", "2", "3", "4"):
                    if z_char in rule_hit[0]:
                        zone_num = int(z_char)
                        break

            disclaimer = ""
            has_catalog_list = False
            catalog_list_title = ""
            target_tab = ""

            if zone_num:
                has_catalog_list = True
                catalog_list_title = f"{wos_type} 中科院 {zone_num} 区收录期刊全文 (历史开源镜像)"
                disclaimer = "⚠️ 过渡期说明：中科院期刊分区表在线服务已停更，当前以 2025 最后发布版本为准，学校学术业绩认定工作属于过渡期。实际成果认定请以学校最新正式通知及学位评定分委员会审核为准。"
                target_tab = "cas_zone"
            elif "pku" in rule_hit[0]:
                has_catalog_list = True
                catalog_list_title = "北京大学《中文核心期刊要目总览》收录期刊全文"
                target_tab = "pkucore"
            elif "cscd" in rule_hit[0]:
                has_catalog_list = True
                catalog_list_title = "CSCD 中国科学引文数据库来源期刊全文"
                target_tab = "cscd"

            return {
                "type": "rule",
                "rule_key": rule_hit[0],
                "level": rule_hit[1],
                "label": LEVEL_LABEL.get(rule_hit[1]),
                "name": rule_hit[2],
                "zone": zone_num,
                "wos_type": wos_type,
                "target_tab": target_tab,
                "has_catalog_list": has_catalog_list,
                "catalog_list_title": catalog_list_title,
                "disclaimer": disclaimer,
                "note": "SCIE/SSCI 分区按论文发表当年中国科学院文献情报中心分区认定"
                if "scie" in rule_hit[0] or "ssci" in rule_hit[0]
                else "",
            }

        # 8. 模糊匹配与候选兜底
        if journal_rec:
            kb_rec = _sanitize_dynamic_kb(kb.get("records", {}).get(journal_rec["name"]))
            return cls._assemble_with_cas_and_ei(
                catalog=catalog,
                journal_rec=journal_rec,
                base_kb=kb_rec,
                matched_by=matched_by,
                in_catalog=True,
                in_official_core=False,
                auto_track=auto_track,
                user_id=user_id,
            )

        if candidates:
            return {
                "type": "candidates",
                "message": f"“{q}”匹配到多个候选，请补充更完整名称：",
                "candidates": candidates[:10],
            }

        # 仅当无精确匹配、无预警、无停录、无规则命中时，才尝试模糊匹配
        core_j, core_kb, core_matched = find_chinese_core(q, allow_fuzzy=True)
        if core_j:
            existing_kb = _sanitize_dynamic_kb(kb.get("records", {}).get(core_j["name"]) or {})
            return cls._assemble_with_cas_and_ei(
                catalog=catalog,
                journal_rec=core_j,
                base_kb=core_kb,
                extra_kb=existing_kb,
                matched_by=core_matched,
                in_catalog=False,
                in_official_core=True,
                auto_track=auto_track,
                user_id=user_id,
            )

        cas_j, cas_kb, cas_matched = find_cas_journal(q, allow_fuzzy=True)
        if cas_j:
            existing_kb = _sanitize_dynamic_kb(kb.get("records", {}).get(cas_j["name"]) or {})
            merged_kb, conflicts_1, ref_tags_1 = _merge_kb_evidence(cas_kb, existing_kb, prefer_base_indexes=True)
            _, ei_kb, _ = find_ei_journal(cas_j["name"], issn=cas_j.get("issn") or cas_j.get("eissn"))
            merged_kb, conflicts_2, ref_tags_2 = _merge_kb_evidence(merged_kb, ei_kb, prefer_base_indexes=True)
            return cls._assemble_journal_response(
                catalog=catalog,
                journal_rec=cas_j,
                kb_rec=merged_kb,
                matched_by=cas_matched,
                in_catalog=False,
                in_official_core=bool(ei_kb),
                used_cas_mirror=True,
                conflict_reasons=conflicts_1 + conflicts_2,
                reference_tags=list(dict.fromkeys(ref_tags_1 + ref_tags_2)),
                auto_track=auto_track,
                user_id=user_id,
            )

        return {
            "type": "not_found",
            "message": f"未在目录中找到“{q}”。可用关键词模糊搜索，或在下方尝试联网核验。",
        }

    @classmethod
    def refresh(cls, query: str, explicit_api_key: Optional[str] = None) -> Tuple[bool, Dict[str, Any]]:
        """聚合免注册开放学术生态 (OpenAlex/DOAJ) 与 Google Gemini AI 深度提炼办刊指标并回写知识库。
        返回: (success: bool, result_dict: dict)
        """
        q = (query or "").strip()
        if not q:
            return False, {"error": "期刊名称不能为空"}

        # 0. 尝试优先推导本地已知的官方 ISSN 刊号
        local_issn = None
        if is_issn(q):
            local_issn = q
        else:
            cat = load_catalog()
            j_res = find_journal(cat, q)
            if isinstance(j_res, tuple) and len(j_res) > 0 and isinstance(j_res[0], dict):
                local_issn = j_res[0].get("issn")
            elif isinstance(j_res, dict):
                local_issn = j_res.get("issn")

            if not local_issn:
                cas_res = find_cas_journal(q)
                if isinstance(cas_res, tuple) and len(cas_res) > 0 and isinstance(cas_res[0], dict):
                    local_issn = cas_res[0].get("issn") or cas_res[0].get("eissn")
                elif isinstance(cas_res, dict):
                    local_issn = cas_res.get("issn") or cas_res.get("eissn")

        # 1. 抓取 OpenAlex / DOAJ 权威学术元数据（防御性隔离外部网络抖动）
        try:
            academic_meta = fetch_open_academic_metadata(issn=local_issn, journal_name=q)
        except Exception:
            academic_meta = {
                "source": "OpenAcademic",
                "openalex": None,
                "doaj": None,
                "apc_summary": "",
                "homepage": "",
                "review_cycle": "",
                "is_oa": None,
            }

        res_data = {
            "basic": {"name": q, "issn": local_issn or ""},
            "indexes": {"indexes_verified": False},
            "impact_factor": {},
            "editor_in_chief": {},
            "scope": "",
            "review_cycle": academic_meta.get("review_cycle") or "",
            "publication_mode": "开放获取(OA)"
            if academic_meta.get("is_oa")
            else ("传统订阅制" if academic_meta.get("is_oa") is False else ""),
            "apc_fee": academic_meta.get("apc_summary") or "",
            "submission_url": academic_meta.get("homepage") or "",
        }

        # 2. 尝试调用 Gemini 提炼办刊方向、主编及复杂中医药办刊范畴
        api_key = get_api_key(explicit_api_key)
        gemini_ok = False
        gemini_err = None
        if api_key:
            gemini_ok, gemini_res = fetch_journal_from_gemini(q, api_key)
            if gemini_ok and isinstance(gemini_res, dict):
                # 严禁未独立核实的 LLM 直接写入 indexes / 置位 indexes_verified=True，避免污染全局知识库定级
                safe_fields = ("scope", "editor_in_chief", "review_cycle", "publication_mode", "apc_fee", "submission_url", "impact_factor", "sources", "updated", "basic")
                for k in safe_fields:
                    v = gemini_res.get(k)
                    if v and (not res_data.get(k) or k in ("scope", "editor_in_chief", "impact_factor")):
                        res_data[k] = v
                if isinstance(res_data.get("impact_factor"), dict):
                    res_data["impact_factor"].setdefault("note", "动态指标来自 AI 联网辅助核验，请以官方最新公布为准")
                res_data["indexes_note"] = gemini_res.get("indexes_note") or "AI 仅补充办刊动态信息，收录索引与定级以本地官方目录为准"
            else:
                gemini_err = str(gemini_res) if gemini_res else "Gemini 请求失败"

        # 判定是否成功获取到了真实有价值的学术数据
        has_academic_meta = bool(
            academic_meta.get("openalex")
            or academic_meta.get("doaj")
            or res_data.get("submission_url")
            or res_data.get("apc_fee")
        )
        has_gemini_data = bool(
            gemini_ok
            and (
                (res_data.get("scope") and res_data.get("scope") != "无")
                or (res_data.get("editor_in_chief") and res_data.get("editor_in_chief", {}).get("name") and res_data.get("editor_in_chief", {}).get("name") != "无")
                or (res_data.get("impact_factor") and (res_data.get("impact_factor", {}).get("jcr_if") or res_data.get("impact_factor", {}).get("cas_zone")))
                or res_data.get("submission_url")
                or res_data.get("apc_fee")
            )
        )

        # 严格防御系统假成功：如果两路皆空，或者配置了API Key但AI报错且无有效学术数据，绝不允许写入空白壳并上报“成功”
        if not has_academic_meta and not has_gemini_data:
            if api_key and gemini_err:
                return False, {
                    "error": f"深度联网查证未完成：AI 服务调用异常（{gemini_err}），且开放学术数据库 (OpenAlex/DOAJ) 未检索到该刊。请检查网络代理或 API Key 配置。"
                }
            elif not api_key:
                return False, {
                    "error": "开放学术库 (OpenAlex/DOAJ) 未检索到该刊，且系统未配置 Gemini API Key 进行深度查证。"
                }
            else:
                return False, {
                    "error": f"未能检索到期刊《{q}》的真实官方数据，请确认期刊官方全称或 ISSN 是否输入正确。"
                }

        # 3. 仅当检索到真实有效的指标数据时，才持久化回写至知识库
        kb = load_kb()
        j_name = res_data.get("basic", {}).get("name") or q
        upsert_kb_record(kb, j_name, res_data)

        msg = "成功完成期刊指标联网查证并已同步沉淀"
        if gemini_ok and has_academic_meta:
            msg = "成功聚合 OpenAlex 开放学术生态与 Gemini AI 深度核验指标"
        elif gemini_ok:
            msg = "成功通过 Gemini AI 联网深度核验期刊指标"
        elif has_academic_meta:
            if gemini_err:
                msg = f"已获取开放学术元数据（注：AI 语义核验遇到异常：{gemini_err}）"
            else:
                msg = "已从 OpenAlex/DOAJ 开放学术数据库获取基础办刊元数据"

        return True, {
            "status": "success",
            "journal": j_name,
            "data": res_data,
            "open_academic": academic_meta,
            "message": msg,
        }

    @classmethod
    def verify_conflict(cls, query: str, explicit_api_key: Optional[str] = None) -> Tuple[bool, Dict[str, Any]]:
        """冲突/高风险时的定向联网多重校验（只读证据链，绝不修改本地目录、不写入 journal_kb.json、不升级定级）。"""
        q = (query or "").strip()
        if not q:
            return False, {"error": "期刊名称不能为空"}

        # 1. 只读检索本地上下文，提取官方刊名、ISSN、冲突原因与高风险状态
        search_res = cls.search(q, auto_track=False)
        journal_name = q
        issn = q if is_issn(q) else ""
        conflict_context: Dict[str, Any] = {}

        if isinstance(search_res, dict) and search_res.get("type") == "journal":
            journal_name = search_res.get("name") or q
            kb = search_res.get("kb") or {}
            basic = kb.get("basic") or {}
            catalog = search_res.get("catalog") or {}
            level_info = search_res.get("level_info") or {}
            warning_info = search_res.get("warning_info") or {}

            issn = basic.get("issn") or catalog.get("issn") or issn
            conflict_context = {
                "confidence": level_info.get("confidence"),
                "level_label": level_info.get("label"),
                "doubt_reasons": level_info.get("doubt_reasons") or [],
                "wos_status_alert": basic.get("wos_status_alert"),
                "is_warned": bool(warning_info.get("is_warned")),
                "warning_year": warning_info.get("year"),
            }

        ok, res = verify_journal_conflict_online(
            journal_name=journal_name,
            issn=issn,
            conflict_context=conflict_context,
            api_key=explicit_api_key,
        )
        if not ok:
            return False, {"error": str(res)}
        return True, res
