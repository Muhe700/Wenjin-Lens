# -*- coding: utf-8 -*-
"""
scripts/rebuild_from_school_raw.py
==================================
以学校提供的全部权威原始索引目录（data/raw/）为唯一标准，
彻底重建：
  - data/catalog/chinese_core_journals.json
  - data/risk/cas_warning_journals.json

数据源（全部位于 data/raw/）：
  1. CSCD来源期刊目录_2025-2026.pdf       (文本层)
  2. 中国科技核心期刊目录_2025_学术卷.pdf   (文本层)
  3. 中国科技核心期刊目录_2025_科普卷.pdf   (文本层)
  4. 中国科技期刊卓越行动计划入选期刊目录.pdf (文本层)
  5. Nature_Index期刊目录.pdf              (文本层)
  6. 北大中文核心期刊目录_2023版.pdf        (MinerU OCR Markdown)
  7. CSSCI来源期刊目录_2025-2026.pdf       (MinerU OCR Markdown)
  8. CSSCI来源期刊扩展版目录_2025-2026.pdf  (MinerU OCR Markdown)
  9. 中科院国际期刊预警名单_2020/2021/2023/2024.pdf (文本层)
"""
import argparse
import html
import json
import os
import re
import sys
import pymupdf

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(PROJECT_ROOT, "data", "raw")
OUT_CORE_PATH = os.path.join(PROJECT_ROOT, "data", "catalog", "chinese_core_journals.json")
OUT_WARN_PATH = os.path.join(PROJECT_ROOT, "data", "risk", "cas_warning_journals.json")

DEFAULT_OCR_DIR = (
    r"C:\Users\vrgqb\.gemini\antigravity\brain\b3b2cf20-73c4-4321-9fe5-b17113cdec3a\scratch\ocr_out"
)


def norm_key(text: str) -> str:
    """规范化刊名用于跨目录去重合并（统一忽略中英文括号、点号与空白，确保北大核心与CSSCI同名刊完美合并）。"""
    if not text:
        return ""
    s = html.unescape(str(text)).strip().lower()
    s = s.replace("·", ".").replace("•", ".")
    s = re.sub(r"[\s\(\)（）\.\-—_，,：:；;、/]+", "", s)
    return s


def norm_issn(issn: str) -> str:
    if not issn:
        return ""
    cleaned = re.sub(r"[^0-9Xx]", "", str(issn)).upper()
    if len(cleaned) == 8:
        return f"{cleaned[:4]}-{cleaned[4:]}"
    return str(issn).strip()


def clean_journal_name(name: str) -> str:
    s = html.unescape(str(name)).strip()
    s = re.sub(r"\s+", " ", s)
    s = s.replace("（", "(").replace("）", ")")
    return s.strip()


# ----------------------------------------------------------------------
# 1. 解析 CSCD 2025-2026（核心库 C / 扩展库 E）
# ----------------------------------------------------------------------
def parse_cscd(pdf_path: str):
    doc = pymupdf.open(pdf_path)
    tokens = []
    for page in doc:
        for line in page.get_text().splitlines():
            t = line.strip()
            if not t:
                continue
            if t in ("序号", "刊名", "ISSN", "CN", "核心库/", "扩展库", "核心库/扩展库"):
                continue
            tokens.append(t)
    doc.close()

    rows = []
    i = 0
    n = len(tokens)
    expected_seq = 1
    issn_re = re.compile(r"^\d{4}-\d{3}[\dXx]$")
    cn_re = re.compile(r"^\d{2}-\d{4}/[A-Za-z0-9]+$")

    while i < n:
        if tokens[i].isdigit() and int(tokens[i]) == expected_seq:
            seq = expected_seq
            i += 1
            name_parts = []
            while i < n and not issn_re.match(tokens[i]) and not cn_re.match(tokens[i]) and tokens[i] not in ("C", "E"):
                name_parts.append(tokens[i])
                i += 1
            issn = ""
            if i < n and issn_re.match(tokens[i]):
                issn = tokens[i]
                i += 1
            cn = ""
            if i < n and cn_re.match(tokens[i]):
                cn = tokens[i]
                i += 1
            lib_type = ""
            if i < n and tokens[i] in ("C", "E"):
                lib_type = tokens[i]
                i += 1
            name = clean_journal_name(" ".join(name_parts))
            rows.append({
                "seq": seq,
                "name": name,
                "issn": norm_issn(issn),
                "cn": cn,
                "lib_type": lib_type,
            })
            expected_seq += 1
        else:
            # 容错：若跨页页眉或行尾序号跳跃，尝试跳过非序号行
            i += 1

    return rows


# ----------------------------------------------------------------------
# 2. 解析中国科技核心期刊目录 2025（学术卷 & 科普卷）
# ----------------------------------------------------------------------
def parse_cstpcd(pdf_path: str, is_popular: bool = False):
    doc = pymupdf.open(pdf_path)
    code_re = re.compile(r"^[A-Z][A-Z0-9]{2,6}$")
    rows = []
    skip_exact = {"序号", "期刊代码", "期刊名称", "中国科学技术信息研究所"}

    for page in doc:
        lines = [l.strip() for l in page.get_text().splitlines() if l.strip()]
        filtered = []
        for l in lines:
            if l in skip_exact:
                continue
            if "中国科技核心期刊目录" in l or "科普卷" in l or "2025年10月30日发布" in l:
                continue
            if re.match(r"^\d+/\d+$", l):
                continue
            filtered.append(l)

        i = 0
        m = len(filtered)
        while i < m:
            if filtered[i].isdigit() and i + 2 < m and code_re.match(filtered[i + 1]):
                seq = int(filtered[i])
                code = filtered[i + 1]
                name_parts = [filtered[i + 2]]
                i += 3
                # 处理长刊名换行
                while i < m and not (filtered[i].isdigit() and i + 1 < m and code_re.match(filtered[i + 1])):
                    name_parts.append(filtered[i])
                    i += 1
                rows.append({
                    "seq": seq,
                    "code": code,
                    "name": clean_journal_name(" ".join(name_parts)),
                    "is_popular": is_popular,
                })
            else:
                i += 1
    doc.close()
    return rows


# ----------------------------------------------------------------------
# 3. 解析中国科技期刊卓越行动计划入选期刊目录
# ----------------------------------------------------------------------
def parse_excellence(pdf_path: str):
    doc = pymupdf.open(pdf_path)
    rows = []
    current_tier = "领军期刊类项目"
    tier_keywords = ["领军期刊类项目", "重点期刊类项目", "梯队期刊类项目", "高起点新刊类项目", "集群化试点项目"]

    for page in doc:
        txt = page.get_text()
        for kw in tier_keywords:
            if kw in txt:
                pass
        # 按表格和上方标题顺序检测 tier
        blocks = page.get_text("blocks")
        tier_positions = []
        for b in blocks:
            btxt = b[4].strip()
            for kw in tier_keywords:
                if kw in btxt:
                    tier_positions.append((b[1], kw))

        tables = page.find_tables().tables
        for t in tables:
            top_y = t.bbox[1]
            # 更新当前 tier（如果在表格上方有新标题）
            for py, kw in sorted(tier_positions):
                if py < top_y:
                    current_tier = kw
            for r in t.extract():
                if not r or not r[0]:
                    continue
                idx = str(r[0]).strip()
                if not idx.isdigit():
                    continue
                # 兼容不同列数（3~5列）
                cols = [str(c or "").replace("\n", "").strip() for c in r]
                name = clean_journal_name(cols[1]) if len(cols) > 1 else ""
                publisher = cols[2] if len(cols) > 2 else ""
                supervisor = cols[3] if len(cols) > 3 else ""
                if name:
                    rows.append({
                        "seq": int(idx),
                        "name": name,
                        "publisher": publisher,
                        "supervisor": supervisor,
                        "tier": current_tier,
                    })
    doc.close()
    return rows


# ----------------------------------------------------------------------
# 4. 解析 Nature Index 期刊目录
# ----------------------------------------------------------------------
def parse_nature_index(pdf_path: str):
    doc = pymupdf.open(pdf_path)
    full_text = "\n".join(p.get_text() for p in doc)
    doc.close()

    rows = []
    current_group = "Four Subjects (82)"
    for line in full_text.splitlines():
        s = line.strip()
        if not s:
            continue
        if "health sciences" in s.lower():
            current_group = "Health Sciences (69)"
            continue
        if "nature index journals" in s.lower() and "82" in s:
            current_group = "Four Subjects (82)"
            continue
        m = re.match(r"^(\d+)\.\s+(.+?)\s*$", s)
        if m:
            rows.append({
                "seq": int(m.group(1)),
                "name": clean_journal_name(m.group(2)),
                "group": current_group,
            })
    return rows


# ----------------------------------------------------------------------
# 5. 解析 MinerU OCR Markdown：CSSCI 来源版 & 扩展版
# ----------------------------------------------------------------------
def parse_cssci_md(md_path: str):
    with open(md_path, encoding="utf-8") as f:
        content = f.read()
    rows = []
    for tr in re.findall(r"<tr>(.*?)</tr>", content, re.S):
        tds = [re.sub(r"<[^>]+>", "", td).strip() for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(tds) >= 2 and tds[0].isdigit():
            rows.append({
                "seq": int(tds[0]),
                "name": clean_journal_name(tds[1]),
                "subject": tds[2].strip() if len(tds) >= 3 else "",
            })
    return rows


# ----------------------------------------------------------------------
# 6. 解析 MinerU OCR Markdown：北大中文核心期刊目录（2023版）
# ----------------------------------------------------------------------
def parse_pkucore_md(md_path: str):
    with open(md_path, encoding="utf-8") as f:
        content = f.read()

    rows = []
    current_cat = "综合人文、社会科学类"
    seen_keys = set()

    skip_phrases = (
        "北大中文核心期刊目录", "期刊名称", "刊名", "分类", "序号",
        "第一编", "第二编", "第三编", "第四编", "第五编", "第六编", "第七编",
        "中文核心期刊要目总览", "注：", "说明：", "共", "种）", "种)"
    )

    # 切分成 HTML <table> 块 和 普通文本块，按顺序保留分类上下文
    parts = re.split(r"(<table>.*?</table>)", content, flags=re.S)
    for part in parts:
        part_s = part.strip()
        if not part_s:
            continue
        if part_s.startswith("<table>"):
            for tr in re.findall(r"<tr>(.*?)</tr>", part_s, re.S):
                tds = [re.sub(r"<[^>]+>", "", td).strip() for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
                if not tds or tds[0] == "序号":
                    continue
                if len(tds) == 3:
                    seq_s, cat_s, name_s = tds
                    if cat_s and re.search(r"[\u4e00-\u9fa5]", cat_s):
                        current_cat = re.sub(r"[(（]\d+种[)）]", "", cat_s).strip()
                    name = clean_journal_name(name_s)
                elif len(tds) == 2:
                    if tds[0].isdigit():
                        name = clean_journal_name(tds[1])
                    else:
                        cat_s, name_s = tds
                        if cat_s and re.search(r"[\u4e00-\u9fa5]", cat_s):
                            current_cat = re.sub(r"[(（]\d+种[)）]", "", cat_s).strip()
                        name = clean_journal_name(name_s)
                else:
                    continue

                if name and len(name) >= 2 and not any(name == p for p in skip_phrases):
                    k = norm_key(name)
                    if k and k not in seen_keys:
                        seen_keys.add(k)
                        rows.append({"name": name, "category": current_cat})
        else:
            for line in part_s.splitlines():
                t = line.strip()
                if not t:
                    continue
                # 标题行可能包含分类名
                if t.startswith("#"):
                    heading = re.sub(r"^#+\s*", "", t).strip()
                    if any(w in heading for w in ("类", "编", "学", "经济", "医学", "工程", "农业", "综合")):
                        if "北大中文核心" not in heading:
                            # 如果是像 "## 学术论坛" 这种 OCR 误把刊名当成 heading 的情况，当成刊名收录
                            if re.search(r"[(（]\d+\s*种[)）]", heading) or heading.endswith("类"):
                                current_cat = re.sub(r"[(（]\d+\s*种[)）]", "", heading).strip()
                            else:
                                name = clean_journal_name(heading)
                                k = norm_key(name)
                                if k and k not in seen_keys and not any(sp in name for sp in ("第", "目录")):
                                    seen_keys.add(k)
                                    rows.append({"name": name, "category": current_cat})
                    continue

                # 过滤页码/表头/说明文字
                if t.isdigit() or re.match(r"^\d+\s*/\s*\d+$", t) or re.match(r"^-\s*\d+\s*-$", t):
                    continue
                if t.startswith("注") or len(t) > 65:
                    continue
                if re.search(r"[(（]\d+\s*种[)）]$", t):
                    current_cat = re.sub(r"[(（]\d+\s*种[)）]$", "", t).strip()
                    continue
                if t in ("序号", "分类", "刊名"):
                    continue
                # 去掉行首误粘连的序号
                t = re.sub(r"^\d{1,4}\s+", "", t).strip()
                name = clean_journal_name(t)
                if len(name) < 2 or name.isdigit():
                    continue
                k = norm_key(name)
                if k and k not in seen_keys:
                    seen_keys.add(k)
                    rows.append({"name": name, "category": current_cat})

    return rows


# ----------------------------------------------------------------------
# 7. 解析中科院国际期刊预警名单 2020 / 2021 / 2023 / 2024
# ----------------------------------------------------------------------
def parse_warnings():
    # 按 normalized name 聚合多年度历史
    by_key = {}

    def add_entry(name, year, subject="", risk_level="", reason="", issn=""):
        n_clean = clean_journal_name(name)
        if not n_clean or n_clean in ("期刊", "刊名", "学科", "预警", "预警等级", "预警原因"):
            return
        k = norm_key(n_clean)
        rec = by_key.get(k)
        if not rec:
            rec = {
                "name": n_clean,
                "issn": norm_issn(issn),
                "subject": subject or "",
                "year": year,
                "risk_level": risk_level or "预警",
                "reason": reason or "",
                "history": [],
            }
            by_key[k] = rec
        else:
            if issn and not rec["issn"]:
                rec["issn"] = norm_issn(issn)
            if subject and not rec["subject"]:
                rec["subject"] = subject
            # 最新年份优先展示
            if int(year) >= int(rec["year"]):
                rec["year"] = year
                if risk_level:
                    rec["risk_level"] = risk_level
                if reason:
                    rec["reason"] = reason
        rec["history"].append({
            "year": year,
            "subject": subject,
            "risk_level": risk_level or "预警",
            "reason": reason,
        })

    year_counts = {}
    for yr in ("2020", "2021", "2023", "2024"):
        pdf_path = os.path.join(RAW_DIR, f"中科院国际期刊预警名单_{yr}.pdf")
        doc = pymupdf.open(pdf_path)
        current_subject = ""
        count = 0
        for page in doc:
            for t in page.find_tables().tables:
                for r in t.extract():
                    cols = [str(c or "").replace("\n", " ").strip() for c in r]
                    if not any(cols):
                        continue
                    if cols[0] in ("学科", "期刊", "刊名") and len(cols) >= 2:
                        continue
                    if yr == "2024":
                        name = cols[0]
                        issn = cols[1] if len(cols) > 1 else ""
                        reason = cols[2] if len(cols) > 2 else ""
                        if name:
                            add_entry(name, yr, reason=reason, risk_level="预警", issn=issn)
                            count += 1
                    else:
                        subj = cols[0] if len(cols) > 0 else ""
                        name = cols[1] if len(cols) > 1 else ""
                        lvl = cols[2] if len(cols) > 2 else ""
                        if subj:
                            current_subject = subj
                        if name:
                            add_entry(name, yr, subject=current_subject, risk_level=lvl)
                            count += 1
        doc.close()
        year_counts[yr] = count

    # 整理历史与年份字符串，按最新年份降序排序
    journals = []
    for rec in by_key.values():
        years = sorted({h["year"] for h in rec["history"]}, reverse=True)
        rec["years"] = years
        if not rec["reason"]:
            rec["reason"] = f"入选{rec['year']}年中科院《国际期刊预警名单》（等级：{rec['risk_level']}）"
        journals.append(rec)

    journals.sort(key=lambda x: (-int(x["year"]), x["name"].lower()))
    return journals, year_counts


# ----------------------------------------------------------------------
# 8. 广中医 308 号文（148 号文附件1）折算级别判定
# ----------------------------------------------------------------------
def compute_gzucms_level(rec: dict) -> str:
    if rec.get("cscd_core") or rec.get("cssci"):
        return "A2"
    if rec.get("pkucore") or rec.get("cssci_ext"):
        return "A3"
    if rec.get("cscd_ext"):
        return "A4"
    # 注意：中国科技核心期刊(CSTPCD)、Nature Index、卓越行动计划仅作参考标签，不直接赋予 308 号文 A 类定级
    return "未定级"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ocr-dir", default=DEFAULT_OCR_DIR)
    args = parser.parse_args()

    print("=== 1. 解析 CSCD 2025-2026 ===")
    cscd_rows = parse_cscd(os.path.join(RAW_DIR, "CSCD来源期刊目录_2025-2026.pdf"))
    cscd_c = sum(1 for r in cscd_rows if r["lib_type"] == "C")
    cscd_e = sum(1 for r in cscd_rows if r["lib_type"] == "E")
    print(f"  提取总数: {len(cscd_rows)} (核心库 C={cscd_c}, 扩展库 E={cscd_e})")

    print("=== 2. 解析中国科技核心期刊目录 2025（学术卷 & 科普卷）===")
    cstpcd_rows = parse_cstpcd(os.path.join(RAW_DIR, "中国科技核心期刊目录_2025_学术卷.pdf"), is_popular=False)
    cstpcd_pop_rows = parse_cstpcd(os.path.join(RAW_DIR, "中国科技核心期刊目录_2025_科普卷.pdf"), is_popular=True)
    print(f"  学术卷: {len(cstpcd_rows)} | 科普卷: {len(cstpcd_pop_rows)}")

    print("=== 3. 解析中国科技期刊卓越行动计划入选期刊目录 ===")
    exc_rows = parse_excellence(os.path.join(RAW_DIR, "中国科技期刊卓越行动计划入选期刊目录.pdf"))
    print(f"  入选期刊: {len(exc_rows)}")

    print("=== 4. 解析 Nature Index 期刊目录 ===")
    ni_rows = parse_nature_index(os.path.join(RAW_DIR, "Nature_Index期刊目录.pdf"))
    print(f"  Nature Index: {len(ni_rows)}")

    print("=== 5. 解析 CSSCI 2025-2026（来源版 & 扩展版 OCR）===")
    cssci_rows = parse_cssci_md(os.path.join(args.ocr_dir, "cssci_source_2025_2026.md"))
    cssci_ext_rows = parse_cssci_md(os.path.join(args.ocr_dir, "cssci_ext_2025_2026.md"))
    print(f"  CSSCI 来源版: {len(cssci_rows)} | CSSCI 扩展版: {len(cssci_ext_rows)}")

    print("=== 6. 解析北大中文核心期刊目录（2023版 OCR）===")
    pku_rows = parse_pkucore_md(os.path.join(args.ocr_dir, "pkucore_2023.md"))
    print(f"  北大核心 2023: {len(pku_rows)}")

    print("=== 7. 合并构建权威总库 chinese_core_journals.json ===")
    merged = {}
    issn_to_key = {}

    def get_or_create(name: str, issn: str = "", cn: str = ""):
        k = norm_key(name)
        inorm = norm_issn(issn)
        if inorm and inorm in issn_to_key:
            k = issn_to_key[inorm]
        if k not in merged:
            merged[k] = {
                "name": clean_journal_name(name),
                "issn": inorm,
                "cn": cn or "",
                "publisher": "",
                "subject": "",
                "cscd_core": False,
                "cscd_ext": False,
                "pkucore": False,
                "cssci": False,
                "cssci_ext": False,
                "cstpcd": False,
                "cstpcd_popular": False,
                "excellence_action_plan": False,
                "excellence_tier": "",
                "nature_index": False,
                "nature_index_group": "",
                "gzucms_level": "",
                "extra": [],
                "aliases": [],
            }
        rec = merged[k]
        if inorm and not rec["issn"]:
            rec["issn"] = inorm
        if inorm:
            issn_to_key[inorm] = k
        if cn and not rec["cn"]:
            rec["cn"] = cn
        cname = clean_journal_name(name)
        if cname != rec["name"] and cname not in rec["aliases"]:
            rec["aliases"].append(cname)
        return rec

    for r in cscd_rows:
        rec = get_or_create(r["name"], r["issn"], r["cn"])
        if r["lib_type"] == "C":
            rec["cscd_core"] = True
        elif r["lib_type"] == "E":
            rec["cscd_ext"] = True

    for r in pku_rows:
        rec = get_or_create(r["name"])
        rec["pkucore"] = True
        if r["category"] and not rec["subject"]:
            rec["subject"] = r["category"]

    for r in cssci_rows:
        rec = get_or_create(r["name"])
        rec["cssci"] = True
        if r["subject"] and not rec["subject"]:
            rec["subject"] = r["subject"]

    for r in cssci_ext_rows:
        rec = get_or_create(r["name"])
        rec["cssci_ext"] = True
        if r["subject"] and not rec["subject"]:
            rec["subject"] = r["subject"]

    for r in cstpcd_rows:
        rec = get_or_create(r["name"])
        rec["cstpcd"] = True

    for r in cstpcd_pop_rows:
        rec = get_or_create(r["name"])
        rec["cstpcd_popular"] = True

    for r in exc_rows:
        rec = get_or_create(r["name"])
        rec["excellence_action_plan"] = True
        rec["excellence_tier"] = r["tier"]
        if r["publisher"] and not rec["publisher"]:
            rec["publisher"] = r["publisher"]

    for r in ni_rows:
        rec = get_or_create(r["name"])
        rec["nature_index"] = True
        rec["nature_index_group"] = r["group"]

    journals = []
    for rec in merged.values():
        lvl = compute_gzucms_level(rec)
        rec["gzucms_level"] = lvl
        tags = []
        if rec["nature_index"]:
            tags.append(f"Nature Index ({rec['nature_index_group']})")
        if rec["cscd_core"]:
            tags.append("CSCD核心库(2025-2026)")
        if rec["cscd_ext"]:
            tags.append("CSCD扩展库(2025-2026)")
        if rec["pkucore"]:
            tags.append("北大核心(2023版)")
        if rec["cssci"]:
            tags.append("CSSCI来源版(2025-2026)")
        if rec["cssci_ext"]:
            tags.append("CSSCI扩展版(2025-2026)")
        if rec["cstpcd"]:
            tags.append("中国科技核心期刊(2025学术卷)")
        if rec["cstpcd_popular"]:
            tags.append("中国科技核心期刊(2025科普卷)")
        if rec["excellence_action_plan"]:
            tags.append(f"中国科技期刊卓越行动计划({rec['excellence_tier']})")
        if lvl != "未定级":
            tags.append(f"广中医认定{lvl}级")
        rec["extra"] = tags
        if not rec["aliases"]:
            del rec["aliases"]
        journals.append(rec)

    journals.sort(key=lambda x: x["name"].lower())

    core_payload = {
        "meta": {
            "title": "广州中医药大学官方提供权威期刊索引目录合集",
            "version": "2025-2026 学校标准版",
            "source_note": "仅依据学校提供的原始目录文件构建，已彻底移除全部历史第三方下载数据（MEDLINE / 旧版中科院分区镜像）。",
            "pku_version": "北京大学《中文核心期刊目录》（2023版）",
            "cscd_version": "CSCD 来源期刊目录（2025-2026）",
            "cssci_version": "CSSCI 来源期刊及扩展版目录（2025-2026）",
            "cstpcd_version": "2025年中国科技核心期刊目录（学术卷/科普卷）",
            "excellence_version": "中国科技期刊卓越行动计划入选期刊目录",
            "nature_index_version": "Nature Index 期刊目录（82 + 69）",
            "total_journals": len(journals),
            "pku_core_count": sum(1 for j in journals if j["pkucore"]),
            "cscd_core_count": sum(1 for j in journals if j["cscd_core"]),
            "cscd_ext_count": sum(1 for j in journals if j["cscd_ext"]),
            "cssci_count": sum(1 for j in journals if j["cssci"]),
            "cssci_ext_count": sum(1 for j in journals if j["cssci_ext"]),
            "cstpcd_count": sum(1 for j in journals if j["cstpcd"]),
            "cstpcd_popular_count": sum(1 for j in journals if j["cstpcd_popular"]),
            "excellence_count": sum(1 for j in journals if j["excellence_action_plan"]),
            "nature_index_count": sum(1 for j in journals if j["nature_index"]),
            "acknowledgement_rule": "依据广州中医药大学校办〔2022〕148号（附件1/校办〔2020〕308号目录）：CSCD核心版/CSSCI来源版折算A2级，北大核心/CSSCI扩展版折算A3级，CSCD扩展版折算A4级；科技核心/卓越行动计划/Nature Index仅作参考标签，不直接定级。",
        },
        "journals": journals,
    }

    with open(OUT_CORE_PATH, "w", encoding="utf-8") as f:
        json.dump(core_payload, f, ensure_ascii=False, indent=2)
    print(f"  已写入: {OUT_CORE_PATH} (共 {len(journals)} 种独立期刊)")

    print("=== 8. 重建中科院国际期刊预警名单 cas_warning_journals.json ===")
    warn_journals, warn_year_counts = parse_warnings()
    warn_payload = {
        "meta": {
            "source": "中国科学院文献情报中心《国际期刊预警名单》（学校提供 2020/2021/2023/2024 合并去重版）",
            "updated": "2024",
            "years_covered": ["2020", "2021", "2023", "2024"],
            "year_counts": warn_year_counts,
            "total_unique": len(warn_journals),
            "description": "汇总学校提供的 2020、2021、2023、2024 年官方预警名单 PDF，按最新年份与预警原因优先展示，保留完整历史记录。",
        },
        "journals": warn_journals,
    }
    with open(OUT_WARN_PATH, "w", encoding="utf-8") as f:
        json.dump(warn_payload, f, ensure_ascii=False, indent=2)
    print(f"  已写入: {OUT_WARN_PATH} (共 {len(warn_journals)} 种独立期刊, 分年: {warn_year_counts})")


if __name__ == "__main__":
    main()
