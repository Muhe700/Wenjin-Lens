# -*- coding: utf-8 -*-
"""
app.services.catalog
====================
目录服务模块化包：统一聚合广中医 308 号官方目录、中文核心/CSCD/CSSCI、
中科院 1~4 区历史开源镜像、EI Compendex 2026-08、跨目录定位与模糊联想子模块。
"""
from app.services.catalog.cas_repo import (
    CAS_DB_PATH,
    CAS_DISCLAIMER,
    REFERENCE_DISCLAIMER,
    clear_cas_cache,
    find_cas_journal,
    get_cas_categories,
    get_cas_db_connection,
    get_cas_journals,
    search_cas_for_locate,
)
from app.services.catalog.chinese_core_repo import (
    clear_chinese_core_cache,
    find_chinese_core,
    load_chinese_core,
    load_chinese_core_full,
)
from app.services.catalog.ei_repo import (
    check_ei_discontinued,
    clear_ei_cache,
    find_ei_journal,
    load_ei_db,
)
from app.services.catalog.gzucms_repo import (
    clear_gzucms_cache,
    find_journal,
    is_issn,
    load_catalog,
    search_catalog,
)
from app.services.catalog.locator_service import locate_journal_in_all_indexes
from app.services.catalog.suggest_service import _fuzzy_match_score, suggest_journals


def clear_catalog_caches():
    """清理全部目录子模块内存缓存，用于热更新或单元测试隔离。"""
    clear_gzucms_cache()
    clear_chinese_core_cache()
    clear_cas_cache()
    clear_ei_cache()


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
