# -*- coding: utf-8 -*-
"""
scripts/manage_db.py
====================
文津·选刊助手 (Wenjin-Lens) 轻量级统一数据管理 CLI。
无需引入 PostgreSQL/MySQL，直接管理 data/ 下的 JSON / SQLite 离线库：

用法：
  python scripts/manage_db.py status              # 查看全部离线库状态、记录数与大小
  python scripts/manage_db.py verify              # 执行数据一致性与防错体检
  python scripts/manage_db.py backup              # 备份当前全部离线库至 data/backup/<时间戳>/
  python scripts/manage_db.py rebuild cas         # 重建中科院2025+JCR/新锐参考库 (先自动备份)
  python scripts/manage_db.py rebuild ei          # 重建 EI Compendex 2026-08 有效/停录库
  python scripts/manage_db.py rebuild all         # 依次重建 cas + ei
"""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
CATALOG_DIR = os.path.join(DATA_DIR, "catalog")
RISK_DIR = os.path.join(DATA_DIR, "risk")
KB_DIR = os.path.join(DATA_DIR, "kb")
BACKUP_ROOT = os.path.join(DATA_DIR, "backup")

MANAGED_FILES = {
    "catalog": os.path.join(CATALOG_DIR, "journal_catalog.json"),
    "chinese_core": os.path.join(CATALOG_DIR, "chinese_core_journals.json"),
    "ei": os.path.join(CATALOG_DIR, "ei_compendex.json"),
    "cas": os.path.join(CATALOG_DIR, "cas_jcr.db"),
    "warning": os.path.join(RISK_DIR, "cas_warning_journals.json"),
    "kb": os.path.join(KB_DIR, "journal_kb.json"),
}


def _file_info(path):
    if not os.path.exists(path):
        return False, "MISSING", "-"
    sz = os.path.getsize(path)
    sz_str = f"{sz / (1024 * 1024):.2f} MB" if sz >= 1024 * 1024 else f"{sz / 1024:.1f} KB"
    mtime = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M")
    return True, sz_str, mtime


def cmd_status():
    print("\n=== 文津·选刊助手 (Wenjin-Lens) 离线数据库状态 ===")
    print(f"{'库名':<15} {'状态':<10} {'记录数':<28} {'大小':<10} {'更新时间'}")
    print("-" * 86)
    for key, path in MANAGED_FILES.items():
        ok, sz_str, mtime = _file_info(path)
        if not ok:
            print(f"{key:<15} {'缺失':<10} {'-':<28} {'-':<10} {'-'}")
            continue
        detail = "-"
        try:
            if path.endswith(".json"):
                with open(path, encoding="utf-8") as f:
                    d = json.load(f)
                if key == "catalog":
                    detail = f"{len(d.get('journals', []))} 刊 / {len(d.get('rules', []))} 规则"
                elif key == "chinese_core":
                    detail = f"{len(d.get('journals', []))} 刊"
                elif key == "ei":
                    detail = f"有效 {len(d.get('journals', []))} / 停录 {len(d.get('discontinued', []))}"
                elif key == "warning":
                    yrs = ",".join(sorted({str(j.get("year", "")) for j in d.get("journals", []) if j.get("year")}))
                    detail = f"{len(d.get('journals', []))} 条 ({yrs})"
                elif key == "kb":
                    recs = d.get("records", {})
                    ver = sum(1 for r in recs.values() if (r.get("indexes") or {}).get("indexes_verified"))
                    detail = f"{len(recs)} 条 (已核验 {ver})"
            elif path.endswith(".db"):
                conn = sqlite3.connect(path)
                cur = conn.cursor()
                total = cur.execute("SELECT COUNT(*) FROM cas_journals").fetchone()[0]
                with_xr = cur.execute("SELECT COUNT(*) FROM cas_journals WHERE xr_zone != ''").fetchone()[0]
                conn.close()
                detail = f"{total} 刊 (新锐参考 {with_xr})"
        except Exception as e:
            detail = f"读取失败: {e}"
        print(f"{key:<15} {'就绪':<10} {detail:<28} {sz_str:<10} {mtime}")
    print("-" * 86)


def cmd_verify():
    print("\n=== 数据库一致性与防错体检 ===")
    issues = []

    # 1. CAS JCR 规则体检
    cas_path = MANAGED_FILES["cas"]
    if os.path.exists(cas_path):
        conn = sqlite3.connect(cas_path)
        cur = conn.cursor()
        esci_b = cur.execute(
            "SELECT COUNT(*) FROM cas_journals WHERE wos_type LIKE '%ESCI%' AND gzucms_level='B'"
        ).fetchone()[0]
        if esci_b:
            issues.append(f"[ERROR] cas_jcr.db 存在 {esci_b} 本 ESCI 被误标为 B 类")
        else:
            print("  [PASS] cas_jcr.db: 无 ESCI 误标 B 类")

        invalid_lv = cur.execute(
            "SELECT COUNT(*) FROM cas_journals WHERE gzucms_level NOT IN ('A1','A2','A3','A4','未定级/待核验')"
        ).fetchone()[0]
        if invalid_lv:
            issues.append(f"[ERROR] cas_jcr.db 存在 {invalid_lv} 条非法 gzucms_level")
        else:
            print("  [PASS] cas_jcr.db: 所有级别标签符合 148 号文口径")
        conn.close()
    else:
        issues.append("[WARN] 缺少 data/catalog/cas_jcr.db")

    # 2. EI 有效库与停录库交叉体检
    ei_path = MANAGED_FILES["ei"]
    if os.path.exists(ei_path):
        with open(ei_path, encoding="utf-8") as f:
            ei = json.load(f)
        active_issns = {
            x for j in ei.get("journals", []) for x in (j.get("issn"), j.get("eissn")) if x
        }
        disc_issns = {
            x for d in ei.get("discontinued", []) for x in (d.get("issn"), d.get("eissn")) if x
        }
        overlap = active_issns & disc_issns
        if overlap:
            print(f"  [WARN] EI 有效与停录存在 {len(overlap)} 个重叠 ISSN（通常为复录/更名，建议人工关注）")
        else:
            print("  [PASS] ei_compendex.json: 有效与停录清单无 ISSN 重叠")
    else:
        issues.append("[WARN] 缺少 data/catalog/ei_compendex.json")

    # 3. 预警名单年份检查
    warn_path = MANAGED_FILES["warning"]
    if os.path.exists(warn_path):
        with open(warn_path, encoding="utf-8") as f:
            w = json.load(f)
        yrs = sorted({str(j.get("year", "")) for j in w.get("journals", []) if j.get("year")})
        print(f"  [PASS] cas_warning_journals.json: {len(w.get('journals', []))} 条，覆盖年份 {yrs}")

    # 4. 广中医目录完整性
    cat_path = MANAGED_FILES["catalog"]
    if os.path.exists(cat_path):
        with open(cat_path, encoding="utf-8") as f:
            cat = json.load(f)
        rule_keys = {r.get("key") for r in cat.get("rules", [])}
        required_keys = {"scie_zone1", "scie_zone4", "cscd_core", "cssci_core", "cssci_ext", "pkucore", "ei"}
        missing_keys = required_keys - rule_keys
        if missing_keys:
            issues.append(f"[ERROR] journal_catalog.json 缺少核心规则: {missing_keys}")
        else:
            print(f"  [PASS] journal_catalog.json: {len(cat.get('journals', []))} 刊 / {len(rule_keys)} 条规则完整")

    if issues:
        print("\n发现问题:")
        for it in issues:
            print(" ", it)
        sys.exit(1)
    print("\n体检完成：未发现阻塞性错误。")


def cmd_backup():
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = os.path.join(BACKUP_ROOT, ts)
    os.makedirs(dest, exist_ok=True)
    copied = 0
    for key, path in MANAGED_FILES.items():
        if os.path.exists(path):
            shutil.copy2(path, os.path.join(dest, os.path.basename(path)))
            copied += 1
    print(f"已备份 {copied} 个数据文件至: {dest}")
    return dest


def cmd_rebuild(target):
    cmd_backup()
    scripts_dir = os.path.join(BASE_DIR, "scripts")
    jobs = {
        "cas": [sys.executable, os.path.join(scripts_dir, "build_cas_jcr.py")],
        "ei": [sys.executable, os.path.join(scripts_dir, "build_ei.py")],
    }
    selected = list(jobs.keys()) if target == "all" else [target]
    for name in selected:
        if name not in jobs:
            print(f"未知重建目标: {name}（支持: cas, ei, all）")
            sys.exit(1)
        print(f"\n>>> 正在重建 [{name}] ...")
        res = subprocess.run(jobs[name], cwd=BASE_DIR)
        if res.returncode != 0:
            print(f"重建 [{name}] 失败，退出码 {res.returncode}")
            sys.exit(res.returncode)
    cmd_verify()


def main():
    parser = argparse.ArgumentParser(description="Wenjin-Lens 轻量级统一数据管理 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="查看全部离线库状态")
    sub.add_parser("verify", help="执行数据一致性体检")
    sub.add_parser("backup", help="备份全部离线库")
    p_reb = sub.add_parser("rebuild", help="备份并重建指定库")
    p_reb.add_argument("target", choices=["cas", "ei", "all"], help="重建目标")
    args = parser.parse_args()

    if args.cmd == "status":
        cmd_status()
    elif args.cmd == "verify":
        cmd_verify()
    elif args.cmd == "backup":
        cmd_backup()
    elif args.cmd == "rebuild":
        cmd_rebuild(args.target)


if __name__ == "__main__":
    main()
