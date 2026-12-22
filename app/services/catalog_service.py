# -*- coding: utf-8 -*-
"""
app.services.catalog_service
============================
目录服务向后兼容门面 (Compatibility Facade)。
核心实现已按领域职责拆分为 `app.services.catalog` 模块包：
- `gzucms_repo`: 广中医校办〔2020〕308号官方目录仓储
- `chinese_core_repo`: 中文核心 / CSCD / CSSCI 离线索引仓储
- `cas_repo`: 中科院 1~4 区历史开源镜像 SQLite 仓储
- `ei_repo`: EI Compendex (2026-08) 有效源刊与停刊名单仓储
- `locator_service`: 跨目录精准定位聚合服务
- `suggest_service`: 跨库模糊检索实时联想服务

保留本模块重导出所有公开符号，确保现有路由、脚本、命令行与单元测试零改动兼容。
"""
from app.services.catalog import (
    CAS_DB_PATH,
    CAS_DISCLAIMER,
    REFERENCE_DISCLAIMER,
    _fuzzy_match_score,
    check_ei_discontinued,
    clear_catalog_caches,
    find_cas_journal,
    find_chinese_core,
    find_ei_journal,
    find_journal,
    get_cas_categories,
    get_cas_db_connection,
    get_cas_journals,
    is_issn,
    load_catalog,
    load_chinese_core,
    load_chinese_core_full,
    load_ei_db,
    locate_journal_in_all_indexes,
    search_cas_for_locate,
    search_catalog,
    suggest_journals,
)

__all__ = [
    "CAS_DB_PATH",
    "CAS_DISCLAIMER",
    "REFERENCE_DISCLAIMER",
    "clear_catalog_caches",
    "load_catalog",
    "is_issn",
    "find_journal",
    "search_catalog",
    "load_chinese_core",
    "load_chinese_core_full",
    "find_chinese_core",
    "get_cas_db_connection",
    "search_cas_for_locate",
    "find_cas_journal",
    "get_cas_journals",
    "get_cas_categories",
    "load_ei_db",
    "find_ei_journal",
    "check_ei_discontinued",
    "locate_journal_in_all_indexes",
    "_fuzzy_match_score",
    "suggest_journals",
]
