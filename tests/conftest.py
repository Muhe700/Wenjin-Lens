# -*- coding: utf-8 -*-
"""
tests/conftest.py
=================
Pytest 全局上下文、路径初始化与测试隔离（防止测试污染真实 data/track/、data/kb/ 与限流状态）。
"""
import os
import shutil
import sys
import pytest

# 确保项目根目录在 sys.path 首位
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)


@pytest.fixture(autouse=True)
def _reset_refresh_rate_limit():
    """每次测试前清理 /api/refresh 内存冷却表，防止测试间互相触发 429。"""
    import importlib
    sr_mod = importlib.import_module("app.web.routers.search_router")
    sr_mod._REFRESH_LAST_TS.clear()
    yield


@pytest.fixture(autouse=True)
def _isolate_track_dir(tmp_path_factory, monkeypatch):
    """默认将测试期间的追踪台账重定向到临时目录，杜绝在 data/track/users/ 残留垃圾目录。"""
    fake_track_dir = tmp_path_factory.mktemp("wenjin_track")
    monkeypatch.setattr("app.config.TRACK_DATA_DIR", str(fake_track_dir))
    yield fake_track_dir


@pytest.fixture()
def isolated_kb(tmp_path, monkeypatch):
    """提供独立复制的 journal_kb.json，防止写操作测试污染生产知识库。"""
    src = os.path.join(ROOT_DIR, "data", "kb", "journal_kb.json")
    dst = tmp_path / "journal_kb.json"
    if os.path.exists(src):
        shutil.copy2(src, dst)
    else:
        dst.write_text('{"meta": {}, "records": {}}', encoding="utf-8")
    monkeypatch.setattr("app.config.get_kb_json_path", lambda: str(dst))
    monkeypatch.setattr("app.services.kb_service.get_kb_json_path", lambda: str(dst))
    return str(dst)
