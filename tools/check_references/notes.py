# PaperGate — 引用与文献库检查（挂 writing；revision 经 STAGE_INHERITS 复用）
import difflib
import re


from check_shared import (
    CheckResult,
    read_paper,
)
from lib_text import load_frontmatter, read_file, split_frontmatter
from lib_bib import (
    CITEKEY_PATTERN,
    normalize_title,
    parse_bib_entries,
    parse_bib_full,
    parse_paper_citations,
)
from lib_notes import (EXCERPT_SECTION, parse_excerpt_entries,
                      parse_note_sections)

#: 单篇文献被引次数上限：超过只提醒（同一篇撑起多段论证通常是论证单一）

def check_notes_frontmatter(ctx, ) -> CheckResult:
    """references/notes/ 下笔记的 frontmatter 基本有效性（必填 title + 标题对照）。"""
    cr = CheckResult("笔记 frontmatter（必填 title 与标题对照）")
    if not ctx.notes_dir.exists():
        cr.add_skipped("文献笔记块未启用：无 references/notes/（不用笔记也能写稿，"
                       "引用闭合由 citation_bidirectional 保证；放笔记后此项自动生效）")
        return cr

    note_files = [f for f in ctx.notes_dir.glob("*.md") if f.name != "README.md"]
    if not note_files:
        cr.add(True, detail={"note": "未找到笔记文件"})
        return cr

    lit_esc_re = re.compile(r"\\[uU][0-9a-fA-F]{4,8}")
    for note_file in sorted(note_files):
        content = read_file(note_file)
        fm = load_frontmatter(content)
        if fm is None:
            cr.add(False, {"file": note_file.name, "has_frontmatter": False},
                   error=f"{note_file.name} 缺少 YAML frontmatter 或 frontmatter 非法（必填：title）",
                   severity="major")
            continue

        has_title = bool(str(fm.get("title") or "").strip())
        cr.add(has_title, {"file": note_file.name, "field": "title", "exists": has_title},
               error=f"{note_file.name} frontmatter 缺少 `title`" if not has_title else None,
               severity="major" if not has_title else None,
               action={"type": "confirm", "target": f"references/notes/{note_file.name}",
                       "instruction": f"在 {note_file.name} frontmatter 中补充 `title` 字段。"} if not has_title else None)

        lang_val = str(fm.get("lang") or "").strip().lower()
        if lang_val and lang_val not in ("zh", "en"):
            cr.add(False, {"file": note_file.name, "lang": lang_val},
                   error=f"{note_file.name} frontmatter lang 取值 [{lang_val}] 非法（应为 zh/en）",
                   severity="major",
                   action={"type": "confirm", "target": f"references/notes/{note_file.name}",
                           "instruction": f"将 {note_file.name} frontmatter 的 lang 改为 zh 或 en"})

        fm_raw, _ = split_frontmatter(content)
        esc_hits = sorted({m.group(0) for m in lit_esc_re.finditer(fm_raw)})
        if esc_hits:
            cr.add(False, {"file": note_file.name, "literal_escapes": esc_hits},
                   error=f"{note_file.name} frontmatter 含字面 unicode 转义序列: {', '.join(esc_hits)}",
                   severity="major",
                   action={"type": "confirm", "target": f"references/notes/{note_file.name}",
                           "instruction": f"将 {note_file.name} frontmatter 中的字面转义 {'/'.join(esc_hits)} 替换为真实 Unicode 字符"})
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
    cr.add(True, {"hard": hard, "soft": soft,
                  "soft_ratio": _TITLE_DRIFT_SOFT_RATIO},
           warning=msg)


# 笔记 title 与 bib title 的相似度分层线（归一化后的字符级相似度）。
# ≥ 此值视为"措辞微差"（副标题、版次等），不点名；< 此值视为"疑似另一篇论文"。
_TITLE_DRIFT_SOFT_RATIO = 0.8


def check_notes_bib_closure(ctx, bib_keys: set | None = None) -> CheckResult:
    """references/ 闭环（notes + pdfs 文件名 = citekey 且在 bib 中存在）。"""
    cr = CheckResult("references ↔ bib 闭环（notes + pdfs 文件名 = citekey 且在 bib 中存在）")

    bib_content = read_file(ctx.bib_file)
    if not bib_content:
        cr.add(True, detail={"note": "references.bib 不存在或为空"})
        return cr
    if bib_keys is None:
        bib_keys = parse_bib_entries(bib_content)

    # ── notes 部分 ──
    if not ctx.notes_dir.exists():
        cr.add_skipped("文献笔记块未启用：无 references/notes/（本项只核对 notes↔pdfs 对齐）")
    else:
        note_files = [f for f in ctx.notes_dir.glob("*.md") if f.name != "README.md"]
        if not note_files:
            cr.add(True, detail={"note": "references/notes/ 下无笔记"})

        for note_file in sorted(note_files):
            citekey_from_name = note_file.stem

            name_valid = bool(re.match(CITEKEY_PATTERN + r"$", citekey_from_name))
            if not name_valid:
                cr.add(False, {"file": note_file.name, "citekey": citekey_from_name, "name_valid": False},
                       error=f"{note_file.name} 文件名不符合 citekey 规范（应为 {CITEKEY_PATTERN}）",
                       severity="major")
                continue

            in_bib = citekey_from_name in bib_keys
            cr.add(in_bib, {"file": note_file.name, "citekey": citekey_from_name, "in_bib": in_bib},
                   error=f"{note_file.name} 的 citekey `{citekey_from_name}` 不在 references.bib 中（孤儿笔记）" if not in_bib else None,
                   severity="major" if not in_bib else None)

            content = read_file(note_file)
            fm_data = load_frontmatter(content)
            if fm_data:
                citekey_from_fm = str(fm_data.get("citekey") or "").strip()
                if citekey_from_fm:
                    consistent = (citekey_from_fm == citekey_from_name)
                    cr.add(consistent, {"file": note_file.name, "fm_citekey": citekey_from_fm, "name_citekey": citekey_from_name, "consistent": consistent},
                           error=f"笔记 `{note_file.name}` frontmatter citekey=`{citekey_from_fm}` 与文件名 citekey=`{citekey_from_name}` 不一致" if not consistent else None)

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

# ── 摘录（有 `## 摘录` 即参与质量核对）─────────────────────────────────
#
# 新模型里笔记只需要 title，`## 摘录` 可选。证据力由「摘录条目的位置」定级：
# 位置能回到原文（p.N／p.N-M／URL／pdf）→ full；只到 abstract → partial。
# 因此这里只核**格式**：每条摘录至少要有位置与 `>` 逐字原文。六块固定标题、
# 「支撑：…」都不再强制；没有 `## 摘录` 的笔记不报「缺证据卡」，
# 它的等级由 evidence_level 如实降级。
EVIDENCE_CARD_SOURCE_KINDS = {"pdf", "abstract", "web"}
_CARD_PAGE_RE = re.compile(r"^p\.\d+(?:-\d+)?$")
# 兼容 check_references/__init__ 的既有重导出；解析实现已统一到 lib_notes。
_CARD_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
_CARD_EXCERPT_RE = re.compile(r"^-\s+\*\*(?P<loc>[^*]+?)\*\*\s*(?P<rest>.*)$")


def _card_section_key(title: str) -> str:
    """兼容旧导出：节标题归一。"""
    return re.sub(r"^[\d.、\s]+", "", title).strip()


def _parse_evidence_card(body: str) -> tuple[dict, list]:
    """切出 {节标题: 行列表} 与摘录条目列表（新模型共享解析，见 lib_notes）。"""
    return parse_note_sections(body), parse_excerpt_entries(body)


def _excerpt_problems(entry: dict, _source_kind: str = "") -> list:
    """单条摘录的问题清单（空 = 合格）：位置接受 p.N / p.N-M / URL / abstract / pdf，且须有逐字原文。"""
    problems = []
    loc = entry["loc"]
    if not loc:
        problems.append("缺位置")
    elif not (
        _CARD_PAGE_RE.match(loc)
        or loc.lower().startswith("http")
        or loc.lower() in ("abstract", "pdf")
    ):
        problems.append(f"位置 `{loc}` 应为 p.N / p.N-M / URL / abstract / pdf")
    if not entry["quotes"]:
        problems.append("缺原文（没有 `>` 引用块）")
    return problems


def check_evidence_card(ctx, ) -> CheckResult:
    """摘录质量：有 `## 摘录` 的笔记，每条摘录至少带位置与逐字原文。"""
    cr = CheckResult("摘录（引用必须有可回查的原文与位置）")
    if not ctx.notes_dir.exists():
        cr.add_skipped("文献笔记块未启用：无 references/notes/（不用笔记也能写稿；"
                       "放笔记后此项自动生效）")
        return cr

    note_files = [f for f in ctx.notes_dir.glob("*.md") if f.name != "README.md"]
    if not note_files:
        cr.add(True, detail={"note": "未找到笔记文件"})
        return cr

    excerpt_notes: dict = {}
    for note_file in sorted(note_files):
        content = read_file(note_file)
        fm = load_frontmatter(content)
        if fm is None:
            continue
        _, body = split_frontmatter(content)
        sections, excerpts = _parse_evidence_card(body)
        if EXCERPT_SECTION not in sections:
            continue
        excerpt_notes[note_file.stem] = {
            "file": note_file.name,
            "excerpts": excerpts,
        }

    cited: set = set()
    if getattr(ctx, "paper_md", None) and ctx.paper_md.exists():
        cited = parse_paper_citations(read_paper(ctx))

    if not cited:
        cr.add(True, detail={"note": "正文尚无引用（首次写作前正常）",
                             "excerpt_notes": len(excerpt_notes)})
        return cr

    without_excerpt = 0
    absent = 0
    broken: list = []
    for citekey in sorted(cited):
        card = excerpt_notes.get(citekey)
        if card is None:
            if (ctx.notes_dir / f"{citekey}.md").exists():
                without_excerpt += 1
            else:
                absent += 1
            continue
        problems: list = []
        if not card["excerpts"]:
            problems.append("摘录区为空（有 `## 摘录` 但没有任何条目）")
        for idx, entry in enumerate(card["excerpts"], 1):
            entry_problems = _excerpt_problems(entry)
            if entry_problems:
                problems.append(f"第 {idx} 条摘录：" + "；".join(entry_problems))
        if problems:
            broken.append((card["file"], problems))

    detail = {
        "cited_total": len(cited),
        "notes_with_excerpt_in_use": len(cited) - without_excerpt - absent,
        "notes_without_excerpt_in_use": without_excerpt,
        "no_note": absent,
        "excerpt_notes_total": len(excerpt_notes),
        "broken": [{"file": f, "problems": p} for f, p in broken],
    }

    if broken:
        for note_name, problems in broken[:8]:
            cr.add(False, {"file": note_name, "problems": problems},
                   error=f"{note_name} 摘录不合格：{'；'.join(problems)}",
                   severity="major",
                   action={"type": "confirm", "target": f"references/notes/{note_name}",
                           "instruction": "为每条摘录补位置（p.N／p.N-M／URL／abstract／pdf）"
                                          "与其后 `>` 引用块中的逐字原文"})
        if len(broken) > 8:
            cr.add(False, {"omitted": len(broken) - 8},
                   error=f"另 {len(broken) - 8} 篇摘录不合格（明细见 "
                         f"results/diagnostics/papergate_check.json）", severity="minor")
        return cr

    coverage_note = (f"被引文献：有摘录 {detail['notes_with_excerpt_in_use']} 篇、"
                     f"有笔记无摘录 {without_excerpt} 篇、无笔记 {absent} 篇")
    cr.add(True, detail={**detail, "note": coverage_note})
    return cr

# C4-b 重复检测的两个参数。判据只取"**近乎逐字相同**"，不做语义相似——
# 同一文献在综述/假设推导/讨论各引一次、措辞相近，是**正常学术实践**（C4 的主体判据
# 也只查"矛盾"不查"不同用途"）；**逐字相同**才是复制粘贴，读起来像凑数。
