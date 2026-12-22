# 文津·选刊助手 (Wenjin-Lens) 数据构建与管理脚本说明（scripts/）

日常运行系统**无需**重复执行以下脚本；仅在更新底层离线数据库或做一致性体检时使用。

## 统一数据管理入口（推荐）

```bash
python scripts/manage_db.py status        # 查看全部离线库状态、记录数与大小
python scripts/manage_db.py verify        # 执行数据一致性与防错体检
python scripts/manage_db.py backup        # 备份全部离线库至 data/backup/<时间戳>/
python scripts/manage_db.py rebuild cas   # 自动备份并重建中科院 2025 + JCR/新锐参考库
python scripts/manage_db.py rebuild ei    # 自动备份并重建 EI Compendex 2026-08 库
python scripts/manage_db.py rebuild all   # 依次重建 cas + ei 并自动体检
```

## 单库构建脚本清单

| 脚本文件 | 产物目标路径 | 说明 |
| :--- | :--- | :--- |
| `manage_db.py` | 调度全部离线库 | 轻量级统一数据管理 CLI（盘点 / 体检 / 备份 / 重建） |
| `build_catalog.py` | `data/catalog/journal_catalog.json` | 解析广中医重要期刊目录（附件1）docx，提取 136 刊及 27 条定级规则 |
| `rebuild_from_school_raw.py` | `data/catalog/chinese_core_journals.json`<br>`data/risk/cas_warning_journals.json` | 由学校原始目录（CSCD/CSSCI/北大核心/科技核心/卓越计划/NI/预警）重建核心库与预警库 |
| `build_cas_jcr.py` | `data/catalog/cas_jcr.db` | 构建 2025 中科院最后发布版分区库（忽略 2023 对比表），并关联 JCR 2025 与新锐学术 2026 辅助参考 |
| `build_ei.py` | `data/catalog/ei_compendex.json` | 解析 Elsevier Compendex 官方清单（2026-08），隔离有效源刊与已停止收录名单 |
