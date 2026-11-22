# PaperGate — citation 域检查（注册为 writing+citation 多阶段）
import difflib
import re


from check_shared import (
    CheckResult,
)
from lib_common import (
    CITEKEY_PATTERN,
    build_evidence_inventory,
    build_notes_index,
    normalize_title,
    load_frontmatter,
    parse_bib_entries,
    parse_bib_full,
    parse_bib_with_abstracts,
    parse_paper_citations,
    read_file,
    split_frontmatter,
)

#: 单篇文献被引次数上限：超过只提醒（同一篇撑起多段论证通常是论证单一）

def check_notes_frontmatter(ctx, ) -> CheckResult:
    """references/notes/ 下笔记的 frontmatter 字段完整性 + 值合法性"""
    cr = CheckResult("笔记 frontmatter（必填字段 + 值合法性）")
    if not ctx.notes_dir.exists():
        cr.add_skipped("文献笔记块未启用：无 references/notes/（不用笔记也能写稿，"
                       "引用闭合由 citation_bidirectional 保证；放笔记后此项自动生效）")
        return cr

    note_files = [f for f in ctx.notes_dir.glob("*.md") if f.name != "README.md"]
    if not note_files:
        cr.add(True, detail={"note": "未找到笔记文件"})
        return cr

    required_fields = ["title", "source", "citekey", "note_type", "generated_by"]
    # 合法值（与笔记规范一致，三层各有生成入口：
    #   full_text↔pdf_extract（L0 文本层）、evidence_card↔card_extract（L1 卡片）、
    #   concept_note↔ai_summary（L2 概念）。三层都可长期存在、可随时转换）
    valid_note_types = {"evidence_card", "concept_note", "full_text"}
    valid_generated_by = {"card_extract", "ai_summary", "pdf_extract"}
    valid_source_kinds = {"pdf", "abstract", "web"}
    for note_file in sorted(note_files):
        content = read_file(note_file)
        fm = load_frontmatter(content)
        if fm is None:
            cr.add(False, {"file": note_file.name, "has_frontmatter": False},
                   error=f"{note_file.name} 缺少 YAML frontmatter 或 frontmatter 非法（必填字段：title/source/citekey/note_type/generated_by；evidence_card 另需 source_kind）",
                   severity="major")
            continue
        # 1. 字段存在性
        for field in required_fields:
            has = field in fm
            cr.add(has, {"file": note_file.name, "field": field, "exists": has},
                   error=f"{note_file.name} frontmatter 缺少 `{field}`" if not has else None,
                   severity="major" if not has else None,
                   action={"type": "confirm", "target": f"references/notes/{note_file.name}",
                           "instruction": f"在 {note_file.name} frontmatter 中补充 `{field}` 字段。citekey 应与文件名一致；note_type ∈ {{full_text, evidence_card, concept_note}}；generated_by ∈ {{pdf_extract, card_extract, ai_summary}}"} if not has else None)
        # 2. note_type 值合法性
        if fm.get("note_type") is not None:
            nt_val = str(fm["note_type"]).strip().lower()
            valid = nt_val in valid_note_types
            cr.add(valid, {"file": note_file.name, "field": "note_type", "value": nt_val, "valid": valid},
                   error=f"{note_file.name} note_type='{nt_val}' 不是合法值（合法: {sorted(valid_note_types)}）" if not valid else None,
                   severity="major" if not valid else None)
        # 3. generated_by 值合法性
        if fm.get("generated_by") is not None:
            gb_val = str(fm["generated_by"]).strip().lower()
            valid = gb_val in valid_generated_by
            cr.add(valid, {"file": note_file.name, "field": "generated_by", "value": gb_val, "valid": valid},
                   error=f"{note_file.name} generated_by='{gb_val}' 不是合法值（合法: {sorted(valid_generated_by)}）" if not valid else None,
                   severity="major" if not valid else None)
        # 4. note_type ↔ generated_by 绑定（三层各对应一个生成入口，见 note-guide §一）
        if fm.get("note_type") is not None and fm.get("generated_by") is not None:
            nt_val = str(fm["note_type"]).strip().lower()
            gb_val = str(fm["generated_by"]).strip().lower()
            expected_gb = {"evidence_card": {"card_extract"},
                           "concept_note": {"ai_summary"},
                           "full_text": {"pdf_extract"}}.get(nt_val)
            pair_ok = (expected_gb is not None and gb_val in expected_gb)
            if not pair_ok:
                cr.add(False, {"file": note_file.name, "note_type": nt_val, "generated_by": gb_val,
                               "expected": sorted(expected_gb) if expected_gb else None},
                       error=f"{note_file.name} note_type='{nt_val}' 与 generated_by='{gb_val}' 不匹配（绑定：full_text↔pdf_extract、evidence_card↔card_extract、concept_note↔ai_summary）",
                       severity="major")
        # 5. source_kind：evidence_card 必填，决定摘录的「位置」怎么写
        #    （source_words 已无消费方：L0 文本层笔记里留着不报错，也不要求新笔记填写）
        if fm.get("note_type") is not None:
            nt_val = str(fm["note_type"]).strip().lower()
            if nt_val == "evidence_card":
                sk_val = str(fm.get("source_kind") or "").strip().lower()
                if not sk_val:
                    cr.add(False, {"file": note_file.name, "field": "source_kind", "exists": False},
                           error=f"{note_file.name} 证据卡缺少 `source_kind`（pdf / abstract / web——决定摘录位置写页码还是摘要）",
                           severity="major",
                           action={"type": "confirm", "target": f"references/notes/{note_file.name}",
                                   "instruction": "在 frontmatter 补 `source_kind`：有 PDF 写 \"pdf\"，只有摘要写 \"abstract\"，网页来源写 \"web\""})
                elif sk_val not in valid_source_kinds:
                    cr.add(False, {"file": note_file.name, "source_kind": sk_val},
                           error=f"{note_file.name} source_kind='{sk_val}' 不是合法值（合法: {sorted(valid_source_kinds)}）",
                           severity="major")
        # 6. 引号风格统一（note-guide.md §1.1）：字符串字段一律双引号，
        #    纯数字字段（source_words/year 等）不引号
        fm_raw, _ = split_frontmatter(content)
        quote_issues = _frontmatter_quote_issues(fm_raw)
        if quote_issues:
            cr.add(False, {"file": note_file.name, "quote_issues": quote_issues},
                   error=f"{note_file.name} frontmatter 引号风格不统一（字符串字段应使用双引号，如 note_type: \"evidence_card\"）: {', '.join(quote_issues)}",
                   severity="major",
                   action={"type": "confirm", "target": f"references/notes/{note_file.name}",
                           "instruction": f"将 {note_file.name} frontmatter 的 {'/'.join(quote_issues)} 字段改为双引号字符串；纯数字字段（source_words/year）保持不引号"})
        # 7. 字段集合：frontmatter 只放通用字段（note-guide.md §1.1 上表即全集）
        allowed_field_list = ["title", "source", "citekey", "doi", "note_type",
                              "generated_by", "source_kind", "source_words",
                              "generated_at", "lang"]
        allowed_fields = set(allowed_field_list)
        unknown_fields = [k for k in fm if k not in allowed_fields]
        if unknown_fields:
            cr.add(False, {"file": note_file.name, "unknown_fields": unknown_fields},
                   error=f"{note_file.name} frontmatter 含未知字段 {', '.join(unknown_fields)}（frontmatter 只放 title/source/citekey/doi/note_type/generated_by/source_kind/source_words/generated_at/lang；abstract/keywords 等非通用内容放正文）",
                   severity="major",
                   action={"type": "confirm", "target": f"references/notes/{note_file.name}",
                           "instruction": f"删除 {note_file.name} frontmatter 的 {'/'.join(unknown_fields)} 字段；如需保留内容（如摘要/关键词），放入正文对应章节"})
        # 8. 字段顺序：按 note-guide.md §1.1 模板顺序（title/source/citekey/doi/note_type/generated_by/source_words/generated_at/lang）
        canon_order = [k for k in allowed_field_list if k in fm]
        if list(fm.keys()) != canon_order:
            cr.add(False, {"file": note_file.name, "actual": list(fm.keys()), "expected": canon_order},
                   error=f"{note_file.name} frontmatter 字段顺序偏离标准模板（应为 title/source/citekey/doi/note_type/generated_by/source_words/generated_at/lang，按存在字段顺序排列）",
                   severity="major",
                   action={"type": "confirm", "target": f"references/notes/{note_file.name}",
                           "instruction": f"将 {note_file.name} frontmatter 字段按标准模板顺序排列"})
        # 8.5 lang 合法值（文献语言：zh/en；缺省时按论文 primary_language）
        lang_val = str(fm.get("lang") or "").strip().lower()
        if lang_val and lang_val not in ("zh", "en"):
            cr.add(False, {"file": note_file.name, "lang": lang_val},
                   error=f"{note_file.name} frontmatter lang 取值 [{lang_val}] 非法（应为 zh/en；文献语言保留原始语言，Zotero 同步时从 language 字段填入）",
                   severity="major",
                   action={"type": "confirm", "target": f"references/notes/{note_file.name}",
                           "instruction": f"将 {note_file.name} frontmatter 的 lang 改为 zh 或 en"})
        # 9. 字符串字段值禁止字面 unicode 转义（生成 bug 痕迹，如 source: "...50–80..."
        #    应写为真正的 en-dash 字符 –；PyYAML 会解释双引号内的 \uXXXX，必须扫原始文本）
        lit_esc_re = re.compile(r"\\[uU][0-9a-fA-F]{4,8}")
        esc_hits = sorted({m.group(0) for m in lit_esc_re.finditer(fm_raw)})
        if esc_hits:
            cr.add(False, {"file": note_file.name, "literal_escapes": esc_hits},
                   error=f"{note_file.name} frontmatter 含字面 unicode 转义序列（生成 bug 痕迹，如 source: \"...50\\u201380...\" 应写为真正的 en-dash 字符 –）: {', '.join(esc_hits)}",
                   severity="major",
                   action={"type": "confirm", "target": f"references/notes/{note_file.name}",
                           "instruction": f"将 {note_file.name} frontmatter 中的字面转义 {'/'.join(esc_hits)} 替换为对应 Unicode 字符（如 \\u2013 → –）"})
    _check_note_title_vs_bib(cr, ctx, note_files)
    return cr


def _check_note_title_vs_bib(cr, ctx, note_files: list) -> None:
    """10. 笔记 title 与 bib 条目对照，防止文献错配与标题漂移。

    比对前进行归一化（`normalize_title`），消除 BibTeX 大小写保护花括号与排版差异。

    聚合报告，不逐篇报警：按相似度分层，低相似度单独提示，全量差异进 detail。
    """
    if not (ctx.bib_file and ctx.bib_file.exists()):
        return
    bib = parse_bib_full(read_file(ctx.bib_file))
    if not bib:
        return

    soft: list = []      # 相似度 ≥ 阈值：措辞微差（如笔记多标版次），不点名
    hard: list = []      # 相似度 < 阈值：**像是另一篇论文**，点名
    for note_file in sorted(note_files):
        fm = load_frontmatter(read_file(note_file))
        if fm is None:
            continue
        entry = bib.get(str(fm.get("citekey") or note_file.stem))
        if not entry:
            continue
        note_title = normalize_title(str(fm.get("title") or ""))
        bib_title = normalize_title(str(entry["fields"].get("title") or ""))
        if not note_title or not bib_title or note_title == bib_title:
            continue
        ratio = difflib.SequenceMatcher(None, note_title, bib_title).ratio()
        row = {"file": note_file.name, "ratio": round(ratio, 3),
               "note_title": str(fm.get("title") or ""),
               "bib_title": str(entry["fields"].get("title") or "")}
        (hard if ratio < _TITLE_DRIFT_SOFT_RATIO else soft).append(row)

    if not (hard or soft):
        cr.add(True, detail={"note": "全部笔记 title 与 bib 条目一致（归一化后逐字）"})
        return

    def _name(rows: list, k: int = 8) -> str:
        names = [r["file"] for r in rows[:k]]
        return "、".join(names) + (f" 等 {len(rows)} 篇" if len(rows) > k else "")

    msg = f"笔记 title 与 bib 不一致 {len(hard) + len(soft)}/{len(note_files)} 篇"
    if hard:
        msg += f"（**疑似张冠李戴** {len(hard)} 篇：{_name(hard)}）"
    if soft:
        msg += f"（措辞微差 {len(soft)} 篇）"
    cr.add(False, {"hard": hard, "soft": soft,
                   "soft_ratio": _TITLE_DRIFT_SOFT_RATIO},
           warning=msg)


def _frontmatter_quote_issues(yaml_text: str) -> list[str]:
    """frontmatter 引号风格一致性检查：返回违规字段名列表。

    统一标准：字符串字段一律双引号；纯数字（source_words/year/volume 等）、
    `|` 块、流集合（`[a, b]`）与空值豁免。
    """
    issues = []
    for line in yaml_text.splitlines():
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):(.*)$", line)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        # 剥离行内 YAML 注释（`key: "v" # 备注`），否则行尾判引号会误报
        if " #" in val:
            val = val.split(" #", 1)[0].strip()
        if val == "" or val == "|" or val.startswith("|"):
            continue
        if re.fullmatch(r"-?\d+", val):
            continue
        if val.startswith("[") or val.startswith("{"):
            continue
        if val.startswith('"') and val.endswith('"') and len(val) >= 2:
            continue
        issues.append(key)
    return issues

# ── 笔记 frontmatter 著录 ↔ bib 一致性 ──────────────────────────────
# 笔记 frontmatter 的 `source:` 是自由文本著录（"作者 (年). 标题. 期刊, 卷, 页."），
# 与 bib 的 year / 出版出处（journal / booktitle / publisher）比对。
#
# 著录细节比对属于纯确定性检查，不涉及主观语义判断。
# 出处比对采用显著 token 重合判定，容忍刊名缩写与全称并存差异；低于阈值提示确认，不硬性阻塞。
# 笔记 title 与 bib title 的相似度分层线（归一化后的字符级相似度）。
# ≥ 此值视为"措辞微差"（副标题、版次等）；< 此值视为"疑似另一篇论文"。
_TITLE_DRIFT_SOFT_RATIO = 0.8

_VENUE_STOPWORDS = frozenset({
    "journal", "of", "the", "and", "for", "in", "on", "part",
    "series", "a", "an", "to", "with", "&",
})
# 判定：**显著 token 零重合**即告警。刻意不用比例阈值——刊名缩写是常见写法
# （如 frontmatter 写 "Transportation Research Part F, 35"，bib 写全称
# "Transportation Research Part F: Traffic Psychology and Behaviour"，重合率仅 40%），
# 用比例阈值会把这些**正确著录**判成问题。本项要抓的是「**根本是另一个刊物**」
# （如 bib 为 Transportation Research Part D、frontmatter 写成 Energy Policy，重合 0）。
# 代价是"同一刊不同分辑"（Part D vs Part F）这类细差抓不到——可接受的漏报。
_VENUE_MIN_OVERLAP = 0      # 允许的显著 token 重合数下限（>0 即视为同一出处）
_YEAR_IN_SOURCE = re.compile(r"[（(]\s*((?:19|20)\d{2})\s*[)）]")


def _venue_tokens(text: str) -> set:
    """出版出处的显著 token 集（去功能词、去标点、转小写、取长度 ≥3）。"""
    words = re.findall(r"[A-Za-z]{3,}", text or "")
    return {w.lower() for w in words if w.lower() not in _VENUE_STOPWORDS}


def _bib_venue(fields: dict) -> str:
    """bib 条目的出版出处：期刊 → 会议集 → 出版社（按此优先级取第一个非空）。"""
    for f in ("journal", "booktitle", "publisher"):
        v = str(fields.get(f) or "").strip()
        if v:
            return v
    return ""


def _year_from_source(source: str) -> str | None:
    """从自由文本著录里取年份：优先 `(YYYY)` 形式，退化到首个 19xx/20xx。"""
    m = _YEAR_IN_SOURCE.search(source or "")
    if m:
        return m.group(1)
    m = re.search(r"\b((?:19|20)\d{2})\b", source or "")
    return m.group(1) if m else None


def _check_note_bibliography(cr, note_name: str, fm_data: dict, bib_fields: dict) -> None:
    """笔记 frontmatter 著录（年份 / 出版出处）↔ bib 比对。

    两项均**只提示不阻塞**：著录错不影响引文内容判定，但会让"这篇到底发在哪"失去可溯源性。
    任一侧缺字段即跳过（缺字段是"查不了"，不是"有问题"）。
    """
    source = str(fm_data.get("source") or "").strip()
    if not source:
        cr.add(True, {"file": note_name, "note": "frontmatter 无 source 字段，跳过著录比对"})
        return

    # ── 年份 ──
    # 容差 ±1：在线首发年与纸版见刊年常相差 1 年，两边均属有效著录。
    # 容差后仍能准确拦截相差多岁或录入错误的异常年份。
    bib_year = str(bib_fields.get("year") or "").strip()
    note_year = _year_from_source(source)
    if bib_year and note_year:
        try:
            ok = abs(int(bib_year) - int(note_year)) <= 1
        except ValueError:
            ok = (bib_year == note_year)
        cr.add(ok, {"file": note_name, "field": "year", "bib": bib_year, "note": note_year},
               warning=f"笔记 `{note_name}` 的年份与 bib 不一致：frontmatter 著录为 {note_year}，bib 为 {bib_year}"
                       if not ok else None,
               severity="minor" if not ok else None)
    else:
        cr.add(True, {"file": note_name, "field": "year", "note": "任一侧缺年份，跳过"})

    # ── 出版出处（journal / booktitle / publisher）──
    bib_venue = _bib_venue(bib_fields)
    if not bib_venue:
        cr.add(True, {"file": note_name, "field": "venue", "note": "bib 无出处字段（如纯 @misc），跳过"})
        return
    toks = _venue_tokens(bib_venue)
    if not toks:
        cr.add(True, {"file": note_name, "field": "venue", "note": "出处名无显著 token，跳过"})
        return
    shared = toks & _venue_tokens(source)
    ok = len(shared) > _VENUE_MIN_OVERLAP
    cr.add(ok, {"file": note_name, "field": "venue", "bib": bib_venue,
                "shared_tokens": sorted(shared)},
           warning=f"笔记 `{note_name}` 的出版出处与 bib **完全不同**（显著词零重合）："
                   f"bib 为 `{bib_venue}`；frontmatter 著录为 `{source[:120]}`。"
                   f"请核对是否为著录错误（如 `zhao_exploring_2023` 曾把 Transportation Research Part D 写成 Energy Policy）"
                   if not ok else None,
           severity="minor" if not ok else None)


def check_notes_bib_closure(ctx, bib_keys: set | None = None) -> CheckResult:
    """references/ 闭环（合并自 notes_bib_closure + pdfs_naming）：
    notes/*.md 与 pdfs/*.pdf 文件名（= citekey）都须在 bib 中存在；
    另查笔记 frontmatter 的著录（年份 / 出版出处）与 bib 是否一致。"""
    cr = CheckResult("references ↔ bib 闭环（notes + pdfs 文件名 = citekey 且在 bib 中存在）")

    # bib 全文解析：著录比对需要字段值，而 `bib_keys` 可能是调用方传入的（只含键集）——
    # 故**无条件**解析一次，不放在 `if bib_keys is None` 分支里（曾因此使著录比对静默失效）。
    bib_content = read_file(ctx.bib_file)
    if not bib_content:
        cr.add(True, detail={"note": "references.bib 不存在或为空"})
        return cr
    bib_full = parse_bib_full(bib_content)
    if bib_keys is None:
        bib_keys = parse_bib_entries(bib_content)

    # ── notes 部分（含 frontmatter citekey 一致性） ──
    if not ctx.notes_dir.exists():
        cr.add_skipped("文献笔记块未启用：无 references/notes/（本项只核对 notes↔pdfs 对齐）")
    else:
        note_files = [f for f in ctx.notes_dir.glob("*.md") if f.name != "README.md"]
        if not note_files:
            cr.add(True, detail={"note": "references/notes/ 下无笔记"})

        for note_file in sorted(note_files):
            citekey_from_name = note_file.stem

            # 文件名合法性检查（citekey 规范：字母开头，仅含字母数字下划线连字符）
            name_valid = bool(re.match(CITEKEY_PATTERN + r"$", citekey_from_name))
            if not name_valid:
                cr.add(False, {"file": note_file.name, "citekey": citekey_from_name, "name_valid": False},
                       error=f"{note_file.name} 文件名不符合 citekey 规范（应为 {CITEKEY_PATTERN}，字母开头仅含字母数字下划线连字符）",
                       severity="major")
                continue

            in_bib = citekey_from_name in bib_keys
            cr.add(in_bib, {"file": note_file.name, "citekey": citekey_from_name, "in_bib": in_bib},
                   error=f"{note_file.name} 的 citekey `{citekey_from_name}` 不在 references.bib 中（孤儿笔记）。AI 应删除该笔记或将其 citekey 加入 bib" if not in_bib else None,
                   severity="major" if not in_bib else None)

            content = read_file(note_file)
            fm_data = load_frontmatter(content)
            if fm_data:
                citekey_from_fm = str(fm_data.get("citekey") or "").strip()
                if citekey_from_fm:
                    consistent = (citekey_from_fm == citekey_from_name)
                    cr.add(consistent, {"file": note_file.name, "fm_citekey": citekey_from_fm, "name_citekey": citekey_from_name, "consistent": consistent},
                           error=f"笔记 `{note_file.name}` frontmatter citekey=`{citekey_from_fm}` 与文件名 citekey=`{citekey_from_name}` 不一致" if not consistent else None)

                _check_note_bibliography(cr, note_file.name, fm_data,
                                         bib_full.get(citekey_from_name, {}).get("fields", {}))

    # ── pdfs 部分 ──
    if not ctx.pdfs_dir.exists():
        cr.add_skipped("PDF 块未启用：无 references/pdfs/（PDF 在 .gitignore 中，只在本机存在）")
    else:
        pdf_files = sorted(ctx.pdfs_dir.glob("*.pdf"))
        if not pdf_files:
            cr.add(True, detail={"note": "references/pdfs/ 下无 PDF 文件"})

        for pdf_file in pdf_files:
            citekey_from_name = pdf_file.stem

            # 文件名合法性检查（citekey 规范：字母开头，仅含字母数字下划线连字符）
            name_valid = bool(re.match(CITEKEY_PATTERN + r"$", citekey_from_name))
            if not name_valid:
                cr.add(False, {"file": pdf_file.name, "citekey": citekey_from_name, "name_valid": False},
                       error=f"{pdf_file.name} 文件名不符合 citekey 规范（应为 {CITEKEY_PATTERN}，字母开头仅含字母数字下划线连字符）",
                       severity="major")
                continue

            in_bib = citekey_from_name in bib_keys
            cr.add(in_bib, {"file": pdf_file.name, "citekey": citekey_from_name, "in_bib": in_bib},
                   error=f"{pdf_file.name} 的 citekey `{citekey_from_name}` 不在 references.bib 中（孤儿 PDF）" if not in_bib else None,
                   severity="major" if not in_bib else None)
    return cr

#: 文献体量统计的可判定下限：bib 中带 year / language 字段的引用占比低于此值即
#: 不予判定（走 add_unverifiable）。Zotero 导出的条目通常带这两项，但手工录入 /
#: 网页条目常缺 language——缺字段不等于"没有外文文献"，虚报不达标比不报更糟。
def check_evidence_level(ctx, bib_abstracts: dict | None = None, notes_index: dict | None = None) -> CheckResult:
    """证据可用性预统计（被引口径 full/partial/none）
    
    判定规则（唯一实现在 `lib_common.determine_evidence_level`）：
      full    原文级：证据卡 source_kind ∈ {pdf, web}；L0 文本层 full_text
      partial 二手：concept_note、证据卡 source_kind=abstract、无笔记但有 abstract
      none    无笔记 + bib 无 abstract
    只统计 paper.md 实际引用的条目（与审查前置步骤的被引 none 口径一致）；
    未引用条目由 check_citation_bidirectional 另行提示，不计入证据缺口。

    两种"没得统计"的情形必须分开记（见 README §三）：
      · paper.md 尚未创建 → 「首次创建前正常」（与同域 check_citation_bidirectional /
        check_citation_volume 同一说法），记 add(True) 带 note；
      · paper.md 已存在但正文无任何 @citekey → 该判而判不了（full/partial/none 与
        笔记覆盖率均无统计对象），记 add_unverifiable，不得记成全 0 的"通过"。
    """
    cr = CheckResult("证据可用性预统计（full/partial/none）")
    bib_content = read_file(ctx.bib_file)
    if not bib_content:
        cr.add(False, error="references.bib 不存在")
        return cr

    if bib_abstracts is None:
        bib_abstracts = parse_bib_with_abstracts(bib_content)
    if notes_index is None:
        notes_index = build_notes_index(ctx.notes_dir, ctx.root_dir)

    paper_content = read_file(ctx.paper_md)
    if not paper_content:
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr
    paper_cites = parse_paper_citations(paper_content)
    if not paper_cites:
        # 正文一个 @citekey 都没有：被引条目的证据等级与笔记覆盖率都无从统计。
        # 这既非"证据齐备"也非"证据缺口"，是全 0 的"通过"最容易掩盖的静默失效。
        cr.add_unverifiable(
            {"total": 0, "full": 0, "partial": 0, "none": 0, "none_items": [],
             "total_cited": 0, "with_notes": 0, "without_notes": 0, "coverage_pct": 0.0},
            reason="证据可用性无法判定：write/paper.md 已存在但正文未检测到任何 @citekey 引用，"
                   "full/partial/none 分级与笔记覆盖率均无统计对象。"
                   "待正文写入引用（或论文确为无引用的非研究型文稿）后重跑")
        return cr
    bib_entries = [
        {"citekey": k, "has_abstract": v}
        for k, v in bib_abstracts.items()
        if k in paper_cites
    ]
    inventory = build_evidence_inventory(bib_entries, notes_index)

    # ── 笔记覆盖率（并入自 check_note_coverage：paper 引用中有笔记的比例） ──
    bib_keys = set(bib_abstracts)
    valid_cites = paper_cites & bib_keys
    with_notes = [k for k in sorted(valid_cites) if k in notes_index]
    without_notes = [k for k in sorted(valid_cites) if k not in notes_index]
    coverage = len(with_notes) / len(valid_cites) if valid_cites else 0

    cr.add(True, detail={
        "total": inventory["total_citekeys"],
        "full": inventory["by_level"]["full"],
        "partial": inventory["by_level"]["partial"],
        "none": inventory["by_level"]["none"],
        "none_items": inventory["none_items"],
        "total_cited": len(valid_cites),
        "with_notes": len(with_notes),
        "without_notes": len(without_notes),
        "coverage_pct": round(coverage * 100, 1),
        "missing_notes": without_notes,
    })

    for citekey in inventory["none_items"]:
        cr.add(True, warning=f"证据缺口（none）: `{citekey}` 无笔记且 bib 无 abstract")

    if inventory["total_citekeys"] > 0 and inventory["by_level"]["none"] > 0:
        # 与引用标准对齐（citation-standards.md：被引 none > 0 → 暂停审查交用户决策）：
        # 写作期给 warning 提醒；审查门禁（严格语境）升为 error，
        # 防带着证据缺口进审计。审查门禁运行时 ctx.stage 是含 "review" 的 list。
        n_none = inventory["by_level"]["none"]
        n_pct = n_none / inventory["total_citekeys"] * 100
        # 证据缺口是确定性事实，但"有缺口就不能进入审查"是政策，不是事实：
        # 作者可能已按 PDF 逐句核过。审查期只加重提示，不阻塞——引文审计在
        # none > 0 时暂停由审查协议自己判，不靠这条检查替它做决定。
        strict = isinstance(ctx.stage, list) and "review" in ctx.stage
        if strict:
            cr.add(True, warning=(f"被引条目存在 {n_none} 个证据缺口（none 级，占 {n_pct:.0f}%）"
                                  "——进入引文审计前建议补齐笔记或 abstract，或确认已按 PDF 人工核过"),
                   severity="major")
        else:
            cr.add(True, warning=f"被引条目存在 {n_none} 个证据缺口（none 级，占 {n_pct:.0f}%）。AI 应提醒用户补齐笔记或 abstract，或删除无证据引用；引文审计会在 none > 0 时暂停")
    elif inventory["total_citekeys"] > 0 and inventory["by_level"]["none"] / inventory["total_citekeys"] > 0.2:
        cr.add(True, warning=f"被引条目 none 级占比 {inventory['by_level']['none']/inventory['total_citekeys']*100:.0f}%（超过 20%，AI 应提醒用户补齐笔记或 abstract，或删除无证据引用）")

    # ── 覆盖率阈值提示（柔性：coverage ≥ warn 干净；[err, warn) 偏低 minor；< err 过低 major） ──
    if valid_cites:
        cfg = getattr(ctx, "project_config", {}) or {}
        warn_ratio = float(cfg.get("note_coverage_warn_ratio", 0.50))
        err_ratio = float(cfg.get("note_coverage_error_ratio", 0.30))
        preview = ", ".join(without_notes[:8]) if without_notes else ""
        missing_preview = f"（无笔记: {preview}{'...' if len(without_notes) > 8 else ''}）" if without_notes else ""
        if coverage < err_ratio:
            cr.add(True, warning=f"笔记覆盖率过低（{coverage*100:.0f}%，低于 {err_ratio:.0%}）：被引文献大量缺笔记，AI 应优先为 A 级文献补笔记{missing_preview}",
                   severity="major")
        elif coverage < warn_ratio:
            cr.add(True, warning=f"笔记覆盖率偏低（{coverage*100:.0f}%，低于 {warn_ratio:.0%}）：建议补关键文献笔记{missing_preview}")

    return cr

def check_notes_flatness(ctx, ) -> CheckResult:
    """references/notes/ 目录扁平化（禁止子目录）"""
    cr = CheckResult("references/notes/ 目录扁平（禁止子目录）")
    if not ctx.notes_dir.exists():
        cr.add_skipped("文献笔记块未启用：无 references/notes/")
        return cr
    subdirs = [d for d in ctx.notes_dir.iterdir() if d.is_dir()]
    if subdirs:
        dir_list = ", ".join(d.name for d in subdirs)
        cr.add(False, {"subdirs": [d.name for d in subdirs]},
               error=f"references/notes/ 下发现子目录: {dir_list}。要求扁平结构，所有笔记以 `{{citekey}}.md` 直接放在 notes/ 下",
               severity="major")
    else:
        cr.add(True, detail={"note": "无子目录，结构扁平"})
    return cr

# ── 证据卡（note_type: evidence_card）─────────────────────────────────────
#
# 笔记干两件活：**留痕**（PDF 不进 git，换台机器只有笔记能证明原文说过什么）与
# **读细节**（方法、数据、表）。旧设计让一条笔记同时干这两件——把 PDF 全文重打一遍：
# 贵（单篇可达 8 万字节）、有损（表题注在、表体没了），而核心只查"抄得像不像原文"，
# 从不查"这条笔记撑不撑得住正文那句话"；后者一直是审计 Agent 在判。
#
# 拆开：笔记只留六块骨架与摘录，细节回 PDF 读。摘录必须带位置（页码／摘要／URL）——
# 「最终以 PDF 为准」不是一句态度，就是这个位置字段；没有它，回不去。
EVIDENCE_CARD_SECTIONS = ("研究问题", "方法", "关键发现", "边界", "摘录", "不该用来支撑")
EVIDENCE_CARD_SOURCE_KINDS = {"pdf", "abstract", "web"}
_CARD_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
_CARD_EXCERPT_RE = re.compile(r"^-\s+\*\*(?P<loc>[^*]+?)\*\*\s*(?P<rest>.*)$")
_CARD_PAGE_RE = re.compile(r"^p\.\d+(?:-\d+)?$")


def _card_section_key(title: str) -> str:
    """节标题归一：只去行首编号与首尾空白（确定性处理，不建同义词表）。"""
    return re.sub(r"^[\d.、\s]+", "", title).strip()


def _parse_evidence_card(body: str) -> tuple[dict, list]:
    """切出 {节标题: 行列表} 与摘录条目列表。

    摘录条目形如：

        - **p.12**｜支撑：算法厌恶在解释缺失时显著上升｜2026-11-06
          > 逐字原文……

    位置在 `**…**` 里，其余用 `｜` 分隔；原文是紧随其后的 `>` 引用块。
    """
    sections: dict = {}
    current = None
    for line in body.split("\n"):
        m = _CARD_HEADING_RE.match(line)
        if m:
            current = _card_section_key(m.group(1))
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(line)

    excerpts: list = []
    for raw in sections.get("摘录", []):
        line = raw.strip()
        m = _CARD_EXCERPT_RE.match(line)
        if m:
            meta = [p.strip() for p in m.group("rest").split("｜") if p.strip()]
            excerpts.append({"loc": m.group("loc").strip(), "meta": meta, "quotes": []})
        elif excerpts and line.startswith(">"):
            quote = line.lstrip(">").strip()
            if quote:
                excerpts[-1]["quotes"].append(quote)
    return sections, excerpts


def _excerpt_problems(entry: dict, source_kind: str) -> list:
    """单条摘录的问题清单（空 = 合格）。判据都在格式里，不猜内容对不对。"""
    problems = []
    loc = entry["loc"]
    if not loc:
        problems.append("缺位置")
    elif source_kind == "pdf" and not _CARD_PAGE_RE.match(loc):
        problems.append(f"位置 `{loc}` 不是页码（pdf 来源应写 p.12）")
    elif source_kind == "abstract" and loc.lower() != "abstract":
        problems.append(f"位置 `{loc}` 应为 abstract")
    elif source_kind == "web" and not loc.lower().startswith("http"):
        problems.append(f"位置 `{loc}` 应为 URL")
    if not entry["quotes"]:
        problems.append("缺原文（没有 `>` 引用块）")
    elif not any(meta.startswith("支撑") for meta in entry["meta"]):
        problems.append("缺「支撑：…」（这段原文能证明什么）")
    return problems


def check_evidence_card(ctx, ) -> CheckResult:
    """证据卡质量：六块齐、摘录带位置、被引文献至少一条实引原文。

    笔记按**层级**组织，不是一个必须转换的格式（note-guide.md §一）：

    - L0 `full_text`：文本层，全文或整段转写，原文级；
    - L1 `evidence_card`：证据卡，从 L0 摘录，供引文回证；
    - L2 `concept_note`：无原文来源的二手概括。

    三层都可以长期存在，也可以随时互相转换。本项只对**已经是证据卡**的笔记
    判质量；full_text / concept_note 不参与判定，只计入层级分布。检查报告
    显示实际分布，不把"没有证据卡"当成待办——用哪层由作者按证据需要决定。
    """
    cr = CheckResult("证据卡（引用必须有可回查的原文与位置）")
    if not ctx.notes_dir.exists():
        cr.add_skipped("文献笔记块未启用：无 references/notes/（不用笔记也能写稿；"
                       "放笔记后此项自动生效）")
        return cr

    note_files = [f for f in ctx.notes_dir.glob("*.md") if f.name != "README.md"]
    if not note_files:
        cr.add(True, detail={"note": "未找到笔记文件"})
        return cr

    cards: dict = {}
    layers = {"full_text": 0, "evidence_card": 0, "concept_note": 0}
    for note_file in sorted(note_files):
        content = read_file(note_file)
        fm = load_frontmatter(content)
        if fm is None:
            continue
        note_type = str(fm.get("note_type") or "").strip().lower()
        if note_type in layers:
            layers[note_type] += 1
        if note_type != "evidence_card":
            continue
        _, body = split_frontmatter(content)
        sections, excerpts = _parse_evidence_card(body)
        cards[note_file.stem] = {
            "file": note_file.name,
            "source_kind": str(fm.get("source_kind") or "").strip().lower(),
            "sections": sections,
            "excerpts": excerpts,
        }

    cited: set = set()
    if getattr(ctx, "paper_md", None) and ctx.paper_md.exists():
        cited = parse_paper_citations(read_file(ctx.paper_md))

    if not cited:
        cr.add(True, detail={"note": "正文尚无引用（首次写作前正常）",
                             "evidence_cards": len(cards)})
        return cr

    text_layer = 0   # 被引文献里用 L0 文本层的篇数
    concept_layer = 0  # 被引文献里用 L2 概念笔记的篇数
    absent = 0
    broken: list = []
    for citekey in sorted(cited):
        card = cards.get(citekey)
        if card is None:
            note_path = ctx.notes_dir / f"{citekey}.md"
            if note_path.exists():
                # 非卡片层：不判内容，只计入层级分布
                note_fm = load_frontmatter(read_file(note_path)) or {}
                if str(note_fm.get("note_type") or "").strip().lower() == "concept_note":
                    concept_layer += 1
                else:
                    text_layer += 1
            else:
                absent += 1          # 无笔记：归 evidence_level 判，不在此重复
            continue
        problems: list = []
        missing_sections = [s for s in EVIDENCE_CARD_SECTIONS if s not in card["sections"]]
        if missing_sections:
            problems.append("缺节 " + "、".join(missing_sections))
        if card["source_kind"] not in EVIDENCE_CARD_SOURCE_KINDS:
            problems.append(f"source_kind=`{card['source_kind'] or '(空)'}` 非法"
                            f"（应为 {'/'.join(sorted(EVIDENCE_CARD_SOURCE_KINDS))}）")
        if not card["excerpts"]:
            problems.append("摘录区为空（被引用的文献至少要有一条实引原文）")
        for idx, entry in enumerate(card["excerpts"], 1):
            entry_problems = _excerpt_problems(entry, card["source_kind"])
            if entry_problems:
                problems.append(f"第 {idx} 条摘录：" + "；".join(entry_problems))
        if problems:
            broken.append((card["file"], problems))

    detail = {
        "cited_total": len(cited),
        "evidence_cards_in_use": len(cited) - text_layer - concept_layer - absent,
        "text_layer_in_use": text_layer,
        "concept_layer_in_use": concept_layer,
        "no_note": absent,
        "evidence_cards_total": len(cards),
        "layers": layers,
        "broken": [{"file": f, "problems": p} for f, p in broken],
    }

    if broken:
        for note_name, problems in broken[:8]:
            cr.add(False, {"file": note_name, "problems": problems},
                   error=f"{note_name} 证据卡不合格：{'；'.join(problems)}",
                   severity="major",
                   action={"type": "confirm", "target": f"references/notes/{note_name}",
                           "instruction": f"按笔记规范补齐六块（{'/'.join(EVIDENCE_CARD_SECTIONS)}），"
                                          f"并为每条摘录补位置（p.N／abstract／URL）、实引原文与「支撑：…」"})
        if len(broken) > 8:
            cr.add(False, {"omitted": len(broken) - 8},
                   error=f"另 {len(broken) - 8} 篇证据卡不合格（明细见 "
                         f"results/diagnostics/papergate_check.json）", severity="minor")
        return cr

    covered = detail["evidence_cards_in_use"]
    layer_note = (f"被引文献：证据卡 {covered} 篇、文本层 {text_layer} 篇、"
                  f"概念笔记 {concept_layer} 篇、无笔记 {absent} 篇")
    if text_layer or concept_layer or absent:
        # 不是待办：文本层笔记本身就是原文级证据，L1 卡片只是可选的深化形态。
        # 无笔记的缺口由 evidence_level 报，这里不重复。
        cr.add(True, {**detail, "note": layer_note})
        return cr

    cr.add(True, detail={**detail, "note": f"被引文献均有证据卡（{covered}/{len(cited)}）；{layer_note}"})
    return cr

# C4-b 重复检测的两个参数。判据只取"**近乎逐字相同**"，不做语义相似——
# 同一文献在综述/假设推导/讨论各引一次、措辞相近，是**正常学术实践**（C4 的主体判据
# 也只查"矛盾"不查"不同用途"）；**逐字相同**才是复制粘贴，读起来像凑数。
