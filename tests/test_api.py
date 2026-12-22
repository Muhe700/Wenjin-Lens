# -*- coding: utf-8 -*-
"""
tests/test_api.py
=================
FastAPI 核心 RESTful API 接口与 DTO 契约集成测试。
"""
import pytest
from fastapi.testclient import TestClient
from app.web.api import app

client = TestClient(app)


def test_api_health():
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["app"] == "Wenjin-Lens"


def test_api_favicon():
    response = client.get("/favicon.ico")
    assert response.status_code in (200, 204)


def test_api_catalog():
    response = client.get("/api/catalog")
    assert response.status_code == 200
    data = response.json()
    assert "categories" in data
    assert "journals" in data
    assert data["total_journals"] > 0


def test_api_stats():
    response = client.get("/api/stats")
    assert response.status_code == 200
    data = response.json()
    assert "catalog_journals" in data
    assert "kb_records" in data
    assert "track_records" in data


def test_api_search_success():
    response = client.get("/api/search?q=中国中西医结合杂志")
    assert response.status_code == 200
    data = response.json()
    assert data["type"] == "journal"
    assert data["name"] == "中国中西医结合杂志"
    assert "level_info" in data
    assert "track_row" in data


def test_api_search_suggest_fuzzy():
    """验证模糊检索联想接口 /api/search/suggest 支持子串、多词及按序模糊匹配。"""
    # 1. 空查询返回空列表
    r_empty = client.get("/api/search/suggest?q=")
    assert r_empty.status_code == 200
    assert r_empty.json()["suggestions"] == []

    # 2. 中文简称/按序子序列模糊匹配（中药志 -> 中国中药杂志）
    r_cn = client.get("/api/search/suggest?q=中药志")
    assert r_cn.status_code == 200
    data_cn = r_cn.json()
    assert data_cn["total"] > 0
    assert any("中国中药杂志" in item["name"] for item in data_cn["suggestions"])

    # 3. 英文多词模糊匹配
    r_en = client.get("/api/search/suggest?q=sleep med")
    assert r_en.status_code == 200
    data_en = r_en.json()
    assert data_en["total"] > 0
    assert any("sleep" in item["name"].lower() for item in data_en["suggestions"])


def test_api_search_empty():
    response = client.get("/api/search?q=")
    assert response.status_code == 400


def test_api_track():
    response = client.get("/api/track")
    assert response.status_code == 200
    data = response.json()
    assert "total" in data
    assert "records" in data


def test_api_filter():
    response = client.get("/api/filter?expr=level=B类&scope=official")
    assert response.status_code == 200
    data = response.json()
    assert "records" in data
    assert data["total"] > 0


def test_api_cas_categories():
    response = client.get("/api/indexes/cas/categories")
    assert response.status_code == 200
    data = response.json()
    assert "categories" in data
    assert isinstance(data["categories"], list)


def test_api_search_chinese_core_journal():
    """验证检索全国中文核心期刊（如中草药、中国中药杂志）返回 200，且 level_info 不触发校验异常。"""
    for q in ("中草药", "中国中药杂志"):
        resp = client.get(f"/api/search?q={q}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["type"] == "journal"
        assert "level_info" in data
        assert data["level_info"]["level"] in ("A1", "A2", "A3", "A4", "B", None)


def test_api_search_unrated_journal_with_none_level(isolated_kb):
    """验证当期刊未定级 (level is None) 时，FastAPI ResponseValidationError 不会发生，返回 200 OK。"""
    from app.models.schemas import LevelInfoDTO
    dto = LevelInfoDTO(level=None, label="不符合/待核验", reasons=[], upgraded=False)
    assert dto.level is None
    assert dto.label == "不符合/待核验"

    # 在隔离的临时知识库中写入测试期刊，绝不污染真实 journal_kb.json
    from app.services.kb_service import load_kb, upsert_kb_record
    kb = load_kb()
    test_journal = "测试未定级非核心学报"
    upsert_kb_record(kb, test_journal, {
        "basic": {"name": test_journal, "in_catalog": False},
        "indexes": {"indexes_verified": True},
        "scope": "中西医结合实验研究"
    })
    resp = client.get(f"/api/search?q={test_journal}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["type"] == "journal"
    assert data["level_info"]["level"] is None
    assert data["level_info"]["label"] == "未定级/待核验"
    assert data["level_info"]["confidence"] == "doubtful"


def test_academic_api_resilience(monkeypatch):
    """验证当 OpenAlex 返回的 issn 为 None、空列表或缺失时，fetch_open_academic_metadata 健壮容错不崩溃。"""
    from app.services.academic_api import fetch_open_academic_metadata

    def mock_fetch_openalex(issn, journal_name):
        return {
            "success": True,
            "data": {
                "source": "OpenAlex",
                "display_name": "Mock Journal",
                "publisher": "Mock University",
                "homepage_url": "https://example.com",
                "is_oa": True,
                "is_in_doaj": False,
                "apc_usd": 1500,
                "apc_prices": [],
                "cited_by_count": 10,
                "works_count": 100,
                "h_index": 2,
                "issn": None,  # 模拟造成 NoneType subscriptable 的核心场景
                "type": "journal",
            },
        }

    monkeypatch.setattr("app.services.academic_api.fetch_openalex_journal", mock_fetch_openalex)
    meta = fetch_open_academic_metadata(journal_name="Mock Journal")
    assert meta["openalex"] is not None
    assert meta["openalex"]["issn"] is None
    assert meta["apc_summary"] == "官方APC: $1500"
    assert meta["homepage"] == "https://example.com"
    assert meta["is_oa"] is True


def test_api_refresh_endpoint(isolated_kb, monkeypatch):
    """验证 /api/refresh 接口能够成功处理期刊核验，且未核实 AI 输出不会污染 indexes_verified。"""
    def mock_fetch_open_academic(issn=None, journal_name=None):
        return {
            "source": "OpenAcademic",
            "openalex": {"id": "W123", "display_name": journal_name, "issn": [issn] if issn else []},
            "doaj": None,
            "apc_summary": "官方APC: 免费",
            "homepage": "https://acsjournals.onlinelibrary.wiley.com/journal/15424863",
            "review_cycle": "12周",
            "is_oa": True,
        }

    def mock_fetch_gemini(journal_name, api_key=None, proxy=None):
        return True, {
            "basic": {"name": journal_name},
            "indexes": {"indexes_verified": True, "scie_zone": 1, "ssci_zone": 1},
            "scope": "Mock oncology review scope",
        }

    monkeypatch.setattr("app.services.journal_service.fetch_open_academic_metadata", mock_fetch_open_academic)
    monkeypatch.setattr("app.services.journal_service.fetch_journal_from_gemini", mock_fetch_gemini)
    monkeypatch.setenv("GEMINI_API_KEY", "mock-key-for-test")

    # 针对 CAS 期刊测试 refresh（写入 isolated_kb，绝不污染真实 KB）
    resp = client.post("/api/refresh?q=CA-A CANCER JOURNAL FOR CLINICIANS")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert data["data"]["indexes"]["indexes_verified"] is False
    assert data["data"]["indexes"].get("ssci_zone") is None


def test_api_add_track_rejects_not_found():
    """验证 POST /api/track 对不存在的期刊返回 404，绝不虚假提示收录成功。"""
    resp = client.post("/api/track?name=完全不存在的测试期刊_XYZ99999")
    assert resp.status_code == 404


def test_api_refresh_optional_token_guard(isolated_kb, monkeypatch):
    """验证设置 REFRESH_API_TOKEN 后，/api/refresh 校验 X-Refresh-Token。"""
    monkeypatch.setenv("REFRESH_API_TOKEN", "secret-refresh-token")
    r_no_tok = client.post("/api/refresh?q=Nature")
    assert r_no_tok.status_code == 401
    r_bad_tok = client.post("/api/refresh?q=Nature", headers={"X-Refresh-Token": "wrong"})
    assert r_bad_tok.status_code == 401


def test_api_export_rebuilds_when_csv_newer(tmp_path, monkeypatch):
    """验证导出 Excel 时若 CSV 更新于 XLSX 会自动重建最新 XLSX。"""
    import os, time, openpyxl
    from app.services.track_service import save_track
    rows1 = [{"期刊名称": "旧记录刊", "广中医认定级别": "B类"}]
    save_track(rows1, user_id="exp_test")
    from app.config import get_track_csv_path, get_track_xlsx_path
    csv_p = get_track_csv_path("exp_test")
    xlsx_p = get_track_xlsx_path("exp_test")
    # 写入更新后的 CSV 但保留较旧时间戳的 XLSX
    import csv
    from app.core.constants import TRACK_HEADERS
    old_ts = os.path.getmtime(xlsx_p) - 10
    os.utime(xlsx_p, (old_ts, old_ts))
    with open(csv_p, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=TRACK_HEADERS)
        w.writeheader()
        w.writerow({"期刊名称": "最新记录刊", "广中医认定级别": "A类1级"})
    resp = client.get("/api/track/export?user_id=exp_test")
    assert resp.status_code == 200
    wb = openpyxl.load_workbook(xlsx_p)
    vals = [r[0] for r in wb.active.iter_rows(min_row=2, values_only=True)]
    wb.close()
    assert "最新记录刊" in vals


def test_api_multi_user_track_and_delete_endpoints(tmp_path, monkeypatch):
    """验证 API 层的多用户台账隔离、单期刊删除与清空功能。"""
    monkeypatch.setattr("app.config.TRACK_DATA_DIR", str(tmp_path))

    headers_a = {"X-User-ID": "test_prof_zhang"}
    headers_b = {"X-User-ID": "test_prof_li"}

    # 1. 验证用户 张老师 通过搜索自动入库
    resp_search = client.get("/api/search?q=中草药", headers=headers_a)
    assert resp_search.status_code == 200

    # 检查用户 张老师 的台账中有且仅有 1 篇
    resp_track_a = client.get("/api/track", headers=headers_a)
    assert resp_track_a.status_code == 200
    assert resp_track_a.json()["total"] == 1
    assert resp_track_a.json()["records"][0]["期刊名称"] == "中草药"

    # 检查用户 李老师 的台账为空
    resp_track_b = client.get("/api/track", headers=headers_b)
    assert resp_track_b.status_code == 200
    assert resp_track_b.json()["total"] == 0

    # 2. 验证用户 李老师 手动 POST 添加期刊
    resp_add = client.post("/api/track?name=中国中药杂志", headers=headers_b)
    assert resp_add.status_code == 200
    assert resp_add.json()["status"] == "success"
    assert client.get("/api/track", headers=headers_b).json()["total"] == 1

    # 3. 验证删除期刊接口 DELETE /api/track?name=...
    resp_del = client.delete("/api/track?name=中草药", headers=headers_a)
    assert resp_del.status_code == 200
    assert resp_del.json()["status"] == "success"
    assert resp_del.json()["remaining"] == 0
    assert client.get("/api/track", headers=headers_a).json()["total"] == 0
    # 李老师的台账不受任何影响
    assert client.get("/api/track", headers=headers_b).json()["total"] == 1

    # 4. 验证清空台账接口 DELETE /api/track/clear
    resp_clear = client.delete("/api/track/clear", headers=headers_b)
    assert resp_clear.status_code == 200
    assert resp_clear.json()["status"] == "success"
    assert client.get("/api/track", headers=headers_b).json()["total"] == 0

    # 5. 验证导出台账
    resp_export = client.get("/api/track/export", headers=headers_a)
    assert resp_export.status_code == 200


def test_api_refresh_failure_handling(monkeypatch):
    """验证当 AI 接口报错且开放学术库未找到时，系统拒绝虚假成功，返回 400 且不写入知识库空白记录。"""
    from unittest.mock import patch
    from app.services.kb_service import load_kb

    bogus_name = "完全虚构测试刊名_999xyz"

    def mock_fetch_gemini(journal_name, api_key=None, proxy=None):
        return False, "Google API 异常 (HTTP 429: Quota exceeded)"

    def mock_fetch_open_academic(issn=None, journal_name=None):
        return {
            "source": "OpenAcademic",
            "openalex": None,
            "doaj": None,
            "apc_summary": "",
            "homepage": "",
            "review_cycle": "",
            "is_oa": None,
        }

    monkeypatch.setattr("app.services.journal_service.fetch_journal_from_gemini", mock_fetch_gemini)
    monkeypatch.setattr("app.services.journal_service.fetch_open_academic_metadata", mock_fetch_open_academic)

    resp = client.post(f"/api/refresh?q={bogus_name}")
    # 必须返回 400，绝不允许返回 200 虚假成功！
    assert resp.status_code == 400
    err_detail = resp.json().get("detail", "")
    assert "深度联网查证未完成" in err_detail or "Quota exceeded" in err_detail or "未检索到" in err_detail

    # 验证知识库中绝对没有被污染写入该期刊的空白壳
    kb = load_kb()
    assert bogus_name not in kb.get("records", {})


def test_conflict_verify_domain_trust_and_queries():
    """验证冲突定向取证的域名可信度分级与多查询词构造逻辑。"""
    from app.services.ai_verifier import (
        _HIGH_TRUST_DOMAINS,
        _MEDIUM_TRUST_DOMAINS,
        _build_conflict_queries,
        _classify_domain_trust,
    )

    high_host = "mjl." + _HIGH_TRUST_DOMAINS[0]
    med_host = "www." + _MEDIUM_TRUST_DOMAINS[0]
    low_host = "blog.unknown-site.test"

    d1, lvl1, _ = _classify_domain_trust("https://" + high_host + "/profile")
    assert d1 == high_host and lvl1 == "high"

    d2, lvl2, _ = _classify_domain_trust("https://" + med_host + "/journal")
    assert d2 == _MEDIUM_TRUST_DOMAINS[0] and lvl2 == "medium"

    d3, lvl3, _ = _classify_domain_trust("https://" + low_host + "/post")
    assert d3 == low_host and lvl3 == "low"

    queries = _build_conflict_queries(
        "Bioengineered",
        issn="2165-5979",
        conflict_context={"doubt_reasons": ["EI Compendex 停录冲突"]},
    )
    assert len(queries) == 2
    assert "2165-5979" in queries[0]
    assert "on hold" in queries[0].lower()
    assert "ei compendex" in queries[1].lower()


def test_api_verify_conflict_evidence_chain_and_safety_lock(monkeypatch):
    """验证 POST /api/verify-conflict 返回分级证据链、非对称安全锁，且绝不污染 journal_kb.json。"""
    import importlib
    from app.services.ai_verifier import _HIGH_TRUST_DOMAINS, _MEDIUM_TRUST_DOMAINS
    from app.services.kb_service import load_kb

    search_router_mod = importlib.import_module("app.web.routers.search_router")
    search_router_mod._REFRESH_LAST_TS.clear()
    monkeypatch.setattr(search_router_mod, "get_refresh_api_token", lambda: "")
    monkeypatch.setattr("app.services.ai_verifier.get_tavily_api_key", lambda explicit=None: "test-tavily-key")
    monkeypatch.setattr("app.services.ai_verifier.get_api_key", lambda explicit=None: "")

    high_host = "mjl." + _HIGH_TRUST_DOMAINS[0]
    med_host = "www." + _MEDIUM_TRUST_DOMAINS[0]
    low_host = "blog.unknown-site.test"

    def mock_tavily_raw(query, tavily_key, opener, max_results=4):
        return [
            {
                "title": "Unknown Blog Discussion",
                "url": "https://" + low_host + "/bioengineered",
                "content": "Someone asked if this journal is still indexed.",
            },
            {
                "title": "Community Journal Status",
                "url": "https://" + med_host + "/bioengineered",
                "content": "Users reported on hold status.",
            },
            {
                "title": "Official Master Journal List - On Hold Notice",
                "url": "https://" + high_host + "/bioengineered",
                "content": "This journal is currently On Hold due to quality concerns.",
                "published_date": "2025-03-10",
            },
        ]

    monkeypatch.setattr("app.services.ai_verifier._search_tavily_raw", mock_tavily_raw)

    kb_before = load_kb()
    target = "Bioengineered_Conflict_Test_Journal"
    resp = client.post(f"/api/verify-conflict?q={target}")
    assert resp.status_code == 200
    body = resp.json()

    assert body["status"] == "success"
    assert body["verdict"] == "suspected_on_hold"
    assert body["risk_escalation"] is True
    assert "非对称安全锁" in body["safety_note"]
    assert len(body["evidences"]) == 3
    # 验证按可信度排序：high -> medium -> low
    assert [e["trust_level"] for e in body["evidences"]] == ["high", "medium", "low"]
    assert body["evidences"][0]["domain"] == high_host

    # 验证只读约束：绝对不会向 journal_kb.json 写入新记录
    kb_after = load_kb()
    assert target not in kb_after.get("records", {})
    assert len(kb_after.get("records", {})) == len(kb_before.get("records", {}))


def test_api_verify_conflict_token_guard_and_missing_keys(monkeypatch):
    """验证 /api/verify-conflict 共享 X-Refresh-Token 口令鉴权，且无 Key 时优雅报错。"""
    import importlib

    search_router_mod = importlib.import_module("app.web.routers.search_router")
    search_router_mod._REFRESH_LAST_TS.clear()
    monkeypatch.setattr(search_router_mod, "get_refresh_api_token", lambda: "secret-token-123")

    resp_unauth = client.post("/api/verify-conflict?q=Nature")
    assert resp_unauth.status_code == 401

    search_router_mod._REFRESH_LAST_TS.clear()
    monkeypatch.setattr("app.services.ai_verifier.get_tavily_api_key", lambda explicit=None: "")
    monkeypatch.setattr("app.services.ai_verifier.get_api_key", lambda explicit=None: "")

    resp_no_key = client.post(
        "/api/verify-conflict?q=Nature",
        headers={"X-Refresh-Token": "secret-token-123"},
    )
    assert resp_no_key.status_code == 400
    assert "未配置" in resp_no_key.json().get("detail", "")

