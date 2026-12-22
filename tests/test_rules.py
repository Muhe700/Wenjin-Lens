# -*- coding: utf-8 -*-
"""
tests/test_rules.py
===================
选刊规则判定与从高认定引擎单元测试。
"""
import pytest
from app.core.rules import (
    compute_cas_rule_level,
    compute_level,
    evaluate_level,
    extract_best_cas_zone,
    find_rule,
    normalize,
)


def test_normalize():
    assert normalize("  中华中医药杂志  ") == "中华中医药杂志"
    assert normalize("Journal of TCM (English)") == "journaloftcm(english)"
    assert normalize("1673-1727") == "1673-1727"
    assert normalize("《中草药》") == "中草药"
    assert normalize("") == ""


def test_compute_level_catalog_b():
    # 308 目录内的 B 类期刊
    catalog = {"rules": []}
    journal_rec = {"name": "广州中医药大学学报", "level": "B", "category": "重要期刊B类"}
    kb_rec = None
    level, reasons, upgraded = compute_level(catalog, journal_rec, kb_rec)
    assert level == "B"
    assert upgraded is False


def test_compute_level_cscd_core_a2():
    # CSCD 核心版折算 A类2级，同时命中北大核心 (A3)
    catalog = {
        "rules": [
            {"key": "cscd_core", "name": "CSCD核心库", "level": "A2"},
            {"key": "pkucore", "name": "中文核心期刊", "level": "A3"},
        ]
    }
    journal_rec = {"name": "中华中医药杂志", "level": "B", "category": "重要期刊B类"}
    kb_rec = {
        "indexes": {
            "indexes_verified": True,
            "cscd_core": True,
            "pkucore": True,
        }
    }
    # 根据从高认定原则，目录B类升级为 A2
    level, reasons, upgraded = compute_level(catalog, journal_rec, kb_rec)
    assert level == "A2"
    assert upgraded is True


def test_compute_level_pkucore_a3():
    # 纯北大核心折算 A类3级
    catalog = {
        "rules": [
            {"key": "pkucore", "name": "中文核心期刊", "level": "A3"},
        ]
    }
    journal_rec = None
    kb_rec = {
        "indexes": {
            "indexes_verified": True,
            "cscd_core": False,
            "pkucore": True,
        }
    }
    level, reasons, upgraded = compute_level(catalog, journal_rec, kb_rec)
    assert level == "A3"
    assert upgraded is False


def test_find_rule():
    catalog = {
        "rules": [
            {"key": "pkucore", "name": "中文核心期刊要目总览", "level": "A3"},
            {"key": "cscd_core", "name": "中国科学引文数据库核心库", "level": "A2"},
        ]
    }
    res = find_rule(catalog, "北大核心")
    assert res is not None
    key, level, name = res
    assert level == "A3"
    assert key == "pkucore"

    res_none = find_rule(catalog, "一个完全不存在的非索引长文本名称测试")
    assert res_none is None


def test_cas_rule_level_zone4_esci_minor_and_ahci():
    catalog = {
        "rules": [
            {"key": "scie_zone1", "name": "SCIE 1区", "level": "A1"},
            {"key": "scie_zone2", "name": "SCIE 2区", "level": "A2"},
            {"key": "scie_zone3", "name": "SCIE 3区", "level": "A3"},
            {"key": "scie_zone4", "name": "SCIE 4区", "level": "A4"},
            {"key": "ssci_zone1", "name": "SSCI 1区", "level": "A1"},
            {"key": "ssci_zone4", "name": "SSCI 4区", "level": "A4"},
            {"key": "ahci", "name": "A&HCI", "level": "A2"},
        ]
    }
    # 1. SCIE 4区 必须为 A4（修复此前错标为 A3）
    lvl4, _, _, _ = compute_cas_rule_level(catalog, "SCIE", 4, "MEDICINE(4区)")
    assert lvl4 == "A4"

    # 2. ESCI 绝不能折算为 B 类（校内限定目录）
    lvl_esci, _, _, _ = compute_cas_rule_level(catalog, "ESCI", None, None)
    assert lvl_esci is None

    # 3. 大小类均予认定：大类 3区 + 小类 2区 → A2
    best_z, used_minor, major_z = extract_best_cas_zone(3, "PHARMACOLOGY(2区)；CHEMISTRY(3区)")
    assert (best_z, used_minor, major_z) == (2, True, 3)
    lvl_minor, _, _, _ = compute_cas_rule_level(catalog, "SCIE", 3, "PHARMACOLOGY(2区)；CHEMISTRY(3区)")
    assert lvl_minor == "A2"

    # 4. AHCI + SSCI 1区：从高认定必须为 A1（修复此前 AHCI 覆盖 1区）
    lvl_ahci_ssci1, _, _, _ = compute_cas_rule_level(catalog, "AHCI;SSCI", 1, "HISTORY(1区)")
    assert lvl_ahci_ssci1 == "A1"


def test_evaluate_level_doubtful_on_conflict_and_fuzzy_and_ref_tags():
    catalog = {
        "rules": [
            {"key": "cssci_core", "name": "CSSCI核心版", "level": "A2"},
            {"key": "cssci_ext", "name": "CSSCI扩展版", "level": "A3"},
            {"key": "scie_zone2", "name": "SCIE 2区", "level": "A2"},
        ]
    }
    # 1. 多源冲突且无官方目录硬保底 -> 宁可不定级，标为 doubtful
    res_conflict = evaluate_level(
        catalog=catalog,
        journal_rec={"name": "Mock Journal"},
        kb_rec={"indexes": {"scie_zone": 2}},
        matched_by="精确匹配",
        in_catalog=False,
        in_official_core=False,
        used_cas_mirror=True,
        conflict_reasons=["SCIE 分区存在多源冲突：知识库记录为 2 区，中科院历史镜像库记录为 3 区"],
    )
    assert res_conflict["level"] is None
    assert res_conflict["confidence"] == "doubtful"
    assert "冲突" in res_conflict["label"]

    # 2. 模糊匹配 -> 强制标为 doubtful
    res_fuzzy = evaluate_level(
        catalog=catalog,
        journal_rec={"name": "Mock Journal"},
        kb_rec={"indexes": {"indexes_verified": True, "cssci_core": True}},
        matched_by="模糊匹配",
        in_catalog=False,
        in_official_core=True,
    )
    assert res_fuzzy["level"] == "A2"
    assert res_fuzzy["confidence"] == "doubtful"
    assert "存疑" in res_fuzzy["label"]

    # 3. 仅有参考标签（如科技核心/Nature Index）无308号文规则 -> 不自动定级
    res_ref = evaluate_level(
        catalog=catalog,
        journal_rec={"name": "Mock Core"},
        kb_rec={"indexes": {"indexes_verified": True}},
        matched_by="核心库精确匹配",
        in_catalog=False,
        in_official_core=True,
        reference_tags=["中国科技核心期刊(2025学术卷)"],
    )
    assert res_ref["level"] is None
    assert res_ref["confidence"] == "doubtful"
    assert res_ref["reference_tags"] == ["中国科技核心期刊(2025学术卷)"]


def test_find_chinese_core_cssci_levels_match_308():
    from app.services.catalog_service import find_chinese_core, load_chinese_core
    core = load_chinese_core()
    # 找一本纯 CSSCI 核心（非 CSCD 核心、非北大核心）验证不再被降为 A3
    cssci_only = next(
        (j for j in core if j.get("cssci") and not j.get("cscd_core")),
        None,
    )
    if cssci_only:
        j_rec, _, _ = find_chinese_core(cssci_only["name"])
        assert j_rec["level"] == "A2"

    # 找一本纯 CSSCI 扩展（非 CSCD 核心、非北大核心、非 CSSCI 核心）验证不再被降为 A4
    cssci_ext_only = next(
        (j for j in core if j.get("cssci_ext") and not j.get("cscd_core") and not j.get("pkucore") and not j.get("cssci")),
        None,
    )
    if cssci_ext_only:
        j_rec, _, _ = find_chinese_core(cssci_ext_only["name"])
        assert j_rec["level"] == "A3"


def test_merge_kb_evidence_detects_zone_conflict():
    from app.services.journal_service import _merge_kb_evidence
    base_kb = {"indexes": {"indexes_verified": True, "scie_zone": 2, "cscd_core": True}}
    cas_kb = {"indexes": {"indexes_verified": False, "scie_zone": 3, "extra": ["中科院大类3区"]}}
    merged, conflicts, _ = _merge_kb_evidence(base_kb, cas_kb)
    assert len(conflicts) == 1
    assert "SCIE 分区存在多源冲突" in conflicts[0]
    assert merged["indexes"]["cscd_core"] is True
    assert merged["indexes"]["scie_zone"] == 2


def test_ei_active_and_discontinued_lookup():
    from app.services.catalog_service import check_ei_discontinued, find_ei_journal
    from app.services.journal_service import JournalService

    # 1. 有效中文 EI 期刊（如 声学学报 / 0371-0025）
    ei_j, ei_kb, matched_by = find_ei_journal("声学学报")
    assert ei_j is not None
    assert ei_kb["indexes"]["ei"] is True
    assert "EI" in matched_by

    # 2. 已停止收录期刊绝不判定为 EI A4
    disc = check_ei_discontinued("Academic Journal of Manufacturing Engineering")
    assert disc is not None
    ei_j_stopped, _, _ = find_ei_journal("Academic Journal of Manufacturing Engineering")
    assert ei_j_stopped is None

    res = JournalService.search("Academic Journal of Manufacturing Engineering", auto_track=False)
    assert res["type"] == "journal"
    assert res["level_info"]["level"] is None
    assert "停止收录" in res["level_info"]["label"]


def test_prelaunch_regression_top_journals_and_issn_fallback():
    """回归验证：Lancet/NEJM 不再被核心库模糊匹配截胡；eScience/Bioactive Materials Print/E-ISSN 正常升级 A1。"""
    from app.services.journal_service import JournalService

    for q in ("Lancet", "New England Journal of Medicine", "Lancet Neurology", "Lancet Oncology"):
        res = JournalService.search(q, auto_track=False)
        assert res["type"] == "journal"
        assert res["level_info"]["level"] == "A1", f"{q} expected A1, got {res['level_info']}"

    for q in ("eScience", "Bioactive Materials", "Carbon Energy"):
        res = JournalService.search(q, auto_track=False)
        assert res["type"] == "journal"
        assert res["level_info"]["level"] == "A1", f"{q} expected A1, got {res['level_info']}"

    # 曾用名括号刊名
    res_med_phil = JournalService.search("医学与哲学（人文社会医学版）", auto_track=False)
    assert res_med_phil["type"] == "journal"
    assert res_med_phil["level_info"]["level"] == "B"


def test_prelaunch_regression_rule_aliases_and_fuzzy_boundaries():
    """回归验证：Beijing/Ageing 不误撞 EI，A&HCI 正常命中，Vein/ESCI 不误撞空格拼接英文刊名。"""
    from app.services.journal_service import JournalService

    for q in ("Beijing", "Ageing"):
        res = JournalService.search(q, auto_track=False)
        assert res.get("rule_key") != "ei", f"{q} falsely matched EI rule"

    res_ahci = JournalService.search("A&HCI", auto_track=False)
    assert res_ahci["type"] == "rule"
    assert res_ahci["rule_key"] == "ahci"
    assert res_ahci["level"] == "A2"

    res_vein = JournalService.search("Vein", auto_track=False)
    assert res_vein.get("name") != "Automotive Innovation"

    res_esci = JournalService.search("ESCI", auto_track=False)
    assert res_esci.get("name") != "Earthquake Science"


def test_prelaunch_regression_warnings_onhold_and_ei_overlap():
    """回归验证：全部 135 条预警期刊均触发 warning_info；OnHold/Suppressed 与 EI 有效/停录重叠均标为存疑。"""
    from app.services.journal_service import JournalService
    from app.services.risk_service import load_warning_db

    warn_list = load_warning_db()["journals"]
    missed = []
    for item in warn_list:
        r = JournalService.search(item["name"], auto_track=False)
        if not (r.get("warning_info") and r["warning_info"].get("is_warned")):
            missed.append(item["name"])
    assert missed == [], f"Missed warnings for: {missed}"

    # OnHold 状态必须标记 doubtful 且带 OnHold 提示
    r_hold = JournalService.search("Bioengineered", auto_track=False)
    assert r_hold["level_info"]["confidence"] == "doubtful"
    assert any("On Hold" in d or "OnHold" in d for d in r_hold["level_info"]["doubt_reasons"])

    # EI 有效与停录重叠期刊必须提示冲突
    r_overlap = JournalService.search("Neutrosophic Sets and Systems", auto_track=False)
    assert r_overlap["level_info"]["confidence"] == "doubtful"
    assert any("EI 收录状态冲突" in d for d in r_overlap["level_info"]["doubt_reasons"])


def test_ai_verifier_sends_proxy_token_header(monkeypatch):
    """验证配置 GEMINI_PROXY_TOKEN 后 ai_verifier 会附带 X-Proxy-Token 请求头。"""
    import io, json
    from app.services import ai_verifier

    captured = {}

    class DummyResp:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return json.dumps({
                "steps": [{"type": "model_output", "content": [{"type": "text", "text": '{"basic":{"name":"Test"}}'}]}]
            }).encode("utf-8")

    class DummyOpener:
        def open(self, req, timeout=20):
            captured["headers"] = dict(req.header_items())
            return DummyResp()

    monkeypatch.setenv("GEMINI_PROXY_TOKEN", "my-worker-secret")
    monkeypatch.setattr(ai_verifier.urllib.request, "build_opener", lambda *a, **k: DummyOpener())
    ok, data = ai_verifier.fetch_journal_from_gemini("Test Journal", api_key="dummy-key")
    assert ok is True
    assert captured["headers"].get("X-proxy-token") == "my-worker-secret"


def test_ei_discontinued_does_not_wipe_active_scie_level():
    """回归验证：现役 SCIE/SSCI 期刊历史上从 EI 停录，不得误清零其有效 A 类定级。"""
    from app.services.journal_service import JournalService

    r1 = JournalService.search("International Journal of Agricultural and Biological Engineering", auto_track=False)
    assert r1["type"] == "journal"
    assert r1["level_info"]["level"] == "A3"
    assert any("EI 停录提示" in c for c in r1["level_info"]["conditions"])

    r2 = JournalService.search("ICGA Journal", auto_track=False)
    assert r2["type"] == "journal"
    assert r2["level_info"]["level"] == "A4"

    # EI 有效与停录重叠且无其他核心资格时，应清零定级并标存疑
    r3 = JournalService.search("Neutrosophic Sets and Systems", auto_track=False)
    assert r3["level_info"]["level"] is None
    assert r3["level_info"]["confidence"] == "doubtful"


def test_wos_suppressed_and_onhold_do_not_receive_a_tier():
    """回归验证：WoS Suppressed 与 OnHold 期刊暂停赋予 SCIE/SSCI/AHCI A 类定级。"""
    from app.services.journal_service import JournalService

    # 纯 WoS 异常期刊（无其他有效核心收录）：完全不给定级
    for name in ("Climate Change Economics", "Heliyon", "Ukrainian Journal of Physical Optics"):
        res = JournalService.search(name, auto_track=False)
        assert res["type"] == "journal"
        assert res["level_info"]["level"] is None, f"{name} should not get A-tier"
        assert res["level_info"]["confidence"] == "doubtful"

    # 同时在 EI 在库的 OnHold 期刊：SCIE 1区 A1 被阻断，仅保留 EI A4 且强制标为 doubtful
    res_iv = JournalService.search("IEEE Transactions on Intelligent Vehicles", auto_track=False)
    assert res_iv["level_info"]["level"] != "A1"
    assert res_iv["level_info"]["confidence"] == "doubtful"
    assert any("On Hold" in d for d in res_iv["level_info"]["doubt_reasons"])


def test_stale_kb_cannot_resurrect_delisted_authoritative_indexes(monkeypatch):
    """回归验证：动态知识库 (journal_kb.json) 残留的过期索引不可复活已剔除目录的 A 类定级。"""
    from app.services import journal_service

    fake_kb = {
        "meta": {"updated": "2020-01-01"},
        "records": {
            "Stale Delisted Journal": {
                "basic": {"name": "Stale Delisted Journal", "issn": "9999-8888"},
                "indexes": {
                    "indexes_verified": True,
                    "pkucore": True,
                    "cscd_core": True,
                    "scie_zone": 1,
                    "ei": True,
                },
            }
        },
    }
    monkeypatch.setattr(journal_service, "load_kb", lambda *a, **k: fake_kb)
    res = journal_service.JournalService.search("Stale Delisted Journal", auto_track=False)
    assert res["type"] == "journal"
    assert res["level_info"]["level"] is None
    assert res["level_info"]["confidence"] == "doubtful"


def test_cas_warning_temporal_stratification():
    """回归验证：2024/2025 现行预警强制标为 doubtful；2020-2023 历史预警作为条件提示。"""
    from app.services.journal_service import JournalService

    r_recent = JournalService.search("CANCERS", auto_track=False)
    assert r_recent["level_info"]["confidence"] == "doubtful"
    assert any("中科院国际期刊预警警示" in d for d in r_recent["level_info"]["doubt_reasons"])

    r_hist = JournalService.search("AEROSPACE", auto_track=False)
    assert r_hist["warning_info"]["is_warned"] is True
    assert any("历史预警提示" in c for c in r_hist["level_info"]["conditions"])


def test_filter_and_suggest_consistency_with_upgrades():
    """回归验证：智能筛选与联想下拉同步应用 308 号目录从高升级，且官方筛选排除非148未定级刊。"""
    from app.services.catalog.suggest_service import suggest_journals
    from app.services.track_service import get_filterable_rows

    rows = get_filterable_rows(scope="official")
    by_name = {r["期刊名称"]: r for r in rows}
    assert "A类2级" in by_name["中华中医药杂志"]["广中医认定级别"]
    assert "中国医药导报" not in by_name  # 仅科技核心参考标签，不纳入官方业绩筛选

    sugs = suggest_journals("中华中医药杂志", limit=3)
    assert sugs and sugs[0]["level"] == "A2"

    sugs_hold = suggest_journals("Heliyon", limit=3)
    assert sugs_hold and sugs_hold[0]["level"] is None
