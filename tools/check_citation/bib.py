# PaperGate — citation 域检查（注册为 writing+citation 多阶段）
from collections import Counter
import re


from check_shared import (
    CheckResult,
    is_early_draft,
    read_paper,
    stage_severity,
)
from lib_common import (
    CITEKEY_PATTERN,
    bib_citekey_lines,
    mojibake_hits,
    parse_bib_entries,
    parse_bib_full,
    parse_bib_keys,
    parse_paper_citations,
    read_file,
)

#: 单篇文献被引次数上限：超过只提醒（同一篇撑起多段论证通常是论证单一）

REQUIRED_FIELDS_BY_TYPE = {
    "article": ("journal",),
    "book": ("publisher",),
    "inproceedings": ("booktitle",),
    "conference": ("booktitle",),
    "incollection": ("booktitle", "publisher"),
    "phdthesis": ("school",),
    "mastersthesis": ("school",),
    "techreport": ("institution",),
}


def check_citation_bidirectional(ctx, ) -> CheckResult:
    """paper.md 与 references.bib 的双向引用校验"""
    cr = CheckResult("引用双向校验（paper↔bib）")
    paper_content = read_paper(ctx)
    bib_content = read_file(ctx.bib_file)

    if not paper_content:
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr
    if not bib_content:
        cr.add(False, error="references.bib 不存在")
        return cr

    bib_keys = parse_bib_entries(bib_content)
    paper_cites = parse_paper_citations(paper_content)

    missing_in_bib = paper_cites - bib_keys
    for key in sorted(missing_in_bib):
        cr.add(False, error=f"paper.md 引用 `@{key}` 但 bib 中不存在")

    unused_in_paper = bib_keys - paper_cites
    # 候选库检查：未引用比例可配置范围 [warn, error]（原固定 10% 误伤工作库）
    # 社科 / 计算社科工作库常态为 50–70% 未引用（先广撒网拉库、定稿前精选引用），
    # 故固定 10% 会误伤工作流。范围语义：
    #   ratio ≤ warn_ratio        → 精选库，干净（无提示）
    #   warn_ratio < ratio ≤ error_ratio → 工作库常态，warning(minor) 不阻塞
    #   ratio > error_ratio       → 库未精选 / 误拉全集，error(major) 阻塞投稿
    # 阈值可在 .papergate_config 的 [citation] 段覆盖：
    #   unused_warn_ratio = 0.50   （默认）
    #   unused_error_ratio = 0.85  （默认）
    # 早期草稿（is_early_draft：正文 < 2000 词）阶段 error 分支降级 warning。
    cfg = getattr(ctx, "project_config", {}) or {}
    warn_ratio = float(cfg.get("citation_unused_warn_ratio", 0.50))
    err_ratio = float(cfg.get("citation_unused_error_ratio", 0.85))
    unused_ratio = len(unused_in_paper) / len(bib_keys) if bib_keys else 0
    early = is_early_draft(ctx)
    detail = {
        "unused_count": len(unused_in_paper),
        "total_bib": len(bib_keys),
        "unused_ratio": round(unused_ratio, 3),
        "warn_ratio": warn_ratio,
        "error_ratio": err_ratio,
    }
    if unused_ratio > err_ratio:
        if early:
            cr.add(True, detail,
                   warning=(f"候选库偏大: {len(unused_in_paper)}/{len(bib_keys)} = {unused_ratio:.0%} 未引用"
                            f"（早期草稿暂不严格阻塞；error 阈值 ≤{err_ratio:.0%}；工作库请调高 [citation] unused_error_ratio 或精选集合）"),
                   severity="major",
                   action={"type": "confirm", "target": "write/references.bib",
                           "instruction": "精选 Zotero 集合重新 pull，或删除未引用条目，或在 [citation] 调高阈值"})
        else:
            cr.add(False, detail,
                   error=(f"候选库过大: {len(unused_in_paper)}/{len(bib_keys)} = {unused_ratio:.0%} 未引用"
                          f"（error 阈值 ≤{err_ratio:.0%}；工作库请在 .papergate_config [citation] 调高 unused_error_ratio 或精选 Zotero 集合）"),
                   severity="major",
                   action={"type": "confirm", "target": "write/references.bib",
                           "instruction": "精选 Zotero 集合重新 pull，或删除未引用条目，或在 [citation] 调高阈值"})
    elif unused_ratio > warn_ratio:
        cr.add(True, detail,
               warning=(f"候选库偏大(工作库常态): {len(unused_in_paper)}/{len(bib_keys)} = {unused_ratio:.0%} 未引用"
                        f"（warn>{warn_ratio:.0%}；社科/计算社科工作库常见 50–70%）"),
               severity="minor")
    else:
        # 未超工作库阈值：给一条汇总，不逐条刷屏（完整列表见 detail.unused_in_paper）。
        # 逐条报会让 10–20 条候选文献占满警告区，真问题反而被淹。
        cr.add(True, detail)
        if unused_in_paper:
            preview = "、".join(f"@{k}" for k in sorted(unused_in_paper)[:12])
            more = "" if len(unused_in_paper) <= 12 else f" 等 {len(unused_in_paper)} 条"
            cr.add(True, {"unused_count": len(unused_in_paper)},
                   warning=(f"bib 中有 {len(unused_in_paper)} 条未在 paper.md 引用"
                            f"（{preview}{more}）——工作库常态，投稿前精选；"
                            "完整列表见诊断 unused_in_paper"),
                   severity="minor")

    matched = len(paper_cites & bib_keys)
    for _ in range(matched):
        cr.add(True)

    cr.add_detail({
        "paper_citations": sorted(paper_cites),
        "bib_entries": sorted(bib_keys),
        "missing_in_bib": sorted(missing_in_bib),
        "unused_in_paper": sorted(unused_in_paper),
    })
    return cr

def check_bib_quality(ctx, bib_entries: dict | None = None) -> CheckResult:
    """bib 条目质量检查。

    检查每个条目的字段完整性：
      - 必填: title, author, year（所有类型）
      - @article 需 journal；@book 需 publisher
      - @inproceedings/@conference 需 booktitle
      - @incollection 需 booktitle + publisher
      - @phdthesis/@mastersthesis 需 school
      - @techreport 需 institution
      - DOI/URL 建议有（经典老书豁免）
      - @article 的 volume+pages 完整性（arXiv/SSRN 预印本豁免）
      - 排除常见元数据问题（类型-字段错配、journal 为 deleted DOI 占位符等）

    收敛边界（存在性审计）：必填字段/DOI/卷页/类型-字段错配等确定性核心保留
    error；污染类分支（AI Smry 占位符、JATS/HTML 标签、占位期刊词表）收敛为
    最小精确标记并降 warning 交 AI（zotero pull 会自动清理，非阻塞信号）。
    """
    cr = CheckResult("bib 条目质量")
    bib_content = read_file(ctx.bib_file) if (ctx.bib_file and ctx.bib_file.exists()) else ""
    if bib_entries is None:
        if not bib_content:
            cr.add(False, error="references.bib 不存在")
            return cr
        bib_entries = parse_bib_full(bib_content)

    if not bib_entries:
        # 空 bib 的严重性取决于正文有没有引用：还没有 @citekey 说明文献库尚未接入
        # （研究方案阶段正常），给 warning 让新项目一出生不必为这件事红；正文已经有
        # 引用而 bib 为空，则每条引用都悬空，仍是 error。
        paper_cites = parse_paper_citations(read_paper(ctx))
        if paper_cites:
            cr.add(False, {"paper_citations": len(paper_cites)},
                   error=(f"bib 文件中无有效条目，但正文已有 {len(paper_cites)} 个 @citekey 引用"
                          "——引用全部悬空，先用文献技能同步 references.bib"))
            return cr
        cr.add(True, {"entries": 0},
               warning=("references.bib 尚无条目，正文也还没有 @citekey——文献库未接入。"
                        "开始写作引用前，先按 literature-manager 的说明同步 bib"),
               severity="minor")
        return cr

    # 构建 citekey → bib 文件行号映射
    citekey_line = bib_citekey_lines(bib_content)

    # Known problematic journal names (Zotero export bugs)
    problematic_journals = {
        "crossref listing of deleted dois",
        "deleted doi",
    }

    for citekey, info in sorted(bib_entries.items()):
        entry_type = info["type"]
        fields = info["fields"]

        # title
        if "title" not in fields:
            cr.add(False, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "field": "title"},
                   error=f"[{citekey}] 缺少 title")
        else:
            cr.add(True, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "field": "title", "value": fields["title"][:60]})

        # author
        if "author" not in fields:
            cr.add(False, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "field": "author"},
                   error=f"[{citekey}] 缺少 author")
        else:
            cr.add(True, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "field": "author", "exists": True})

        # year
        if "year" not in fields:
            cr.add(False, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "field": "year"},
                   error=f"[{citekey}] 缺少 year")
        else:
            y = fields["year"].strip()
            cr.add(True, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "field": "year", "value": y})

        # 类型特有必填字段（数据表驱动；journal 含占位符污染检测）
        for field in REQUIRED_FIELDS_BY_TYPE.get(entry_type, ()):
            if field not in fields:
                cr.add(False, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "missing": field},
                       error=f"[{citekey}] @{entry_type} 缺 {field} 字段（BibTeX 规范要求）",
                       severity="major")
                continue
            if field == "journal":
                journal = fields["journal"].strip().lower()
                if journal in problematic_journals:
                    cr.add(True, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "journal": fields["journal"]},
                           warning=f"[{citekey}] journal 字段异常: `{fields['journal']}`（Zotero 导出占位符）。AI 应重新导出 bib（通过 `literature zotero pull`）",
                           severity="minor",
                           action={"type": "confirm", "target": f"bib:{citekey}",
                                   "instruction": f"通过 `文献技能` 重新同步 bib 重新导出 bib，修复 {citekey} 的占位 journal 字段"})
                else:
                    cr.add(True, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "journal": fields["journal"][:60]})

        # DOI/URL 检查：@book/@techreport/@misc 豁免（经典/内部报告/软件数据集无 DOI 是常态）
        doi_or_url = "doi" in fields or "url" in fields
        exempt_no_doi = entry_type in ("book", "techreport", "misc")
        if not doi_or_url and not exempt_no_doi:
            severity = stage_severity(ctx, "minor", "major")
            if severity == "major":
                cr.add(False, {"citekey": citekey, "bib_line": citekey_line.get(citekey)},
                       error=f"[{citekey}] 缺少 DOI 和 URL（投稿期必须补全）",
                       severity="major")
            else:
                cr.add(True, {"citekey": citekey, "bib_line": citekey_line.get(citekey)},
                       warning=f"[{citekey}] 缺少 DOI 和 URL")

        # abstract presence at bib level (Zotero 有但 bib 遗漏) — G4：降级为 info 级 detail，
        # 不再进 warnings（实测 33 条 100% 雷同 warning 淹没真信号；导出遗漏非阻塞）
        has_abstract = "abstract" in fields
        cr.add(True, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "has_abstract": has_abstract,
                      "note": "bib 中无 abstract 字段（Zotero 可能有，导出时遗漏）" if not has_abstract else None})

        # volume + pages for @article
        # 有 DOI 但无 volume/pages → 可能是 Online First/Ahead of Print（正常状态），仅 warning
        # 无 DOI 且无 volume/pages → 信息严重不足，投稿期为 error
        # 预印本（arXiv/SSRN）无 volume/pages 是预期的，豁免
        if entry_type == "article":
            has_vol = "volume" in fields
            has_pages = "pages" in fields
            has_doi = "doi" in fields
            if not has_vol and not has_pages:
                journal_name = fields.get("journal", "").lower()
                # arXiv: "arXiv:2301.001"/"arXiv preprint ..."；SSRN: Zotero 通常导出为
                # "SSRN Electronic Journal"（而非裸 "ssrn"），故用 startswith 匹配
                is_preprint = journal_name.startswith("arxiv") or journal_name.startswith("ssrn")
                if is_preprint:
                    cr.add(True, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "has_volume": False, "has_pages": False,
                                  "note": "预印本（arXiv/SSRN），无 volume/pages 是预期的"})
                elif has_doi:
                    # Online First / Ahead of Print — 有 DOI 但尚无卷期页码，常态
                    cr.add(True, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "has_volume": False, "has_pages": False},
                           warning=f"[{citekey}] @article 缺 volume 和 pages（可能为 Online First，若有卷号请在 Zotero 补全）")
                else:
                    severity_vp = stage_severity(ctx, "minor", "major")
                    if severity_vp == "major":
                        cr.add(False, {"citekey": citekey, "has_volume": False, "has_pages": False},
                               error=f"[{citekey}] @article 缺 volume/pages 且无 DOI（信息严重不足，请通过 Zotero 补全元数据）",
                               severity="major")
                    else:
                        cr.add(True, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "has_volume": False, "has_pages": False},
                               warning=f"[{citekey}] @article 缺 volume/pages 且无 DOI")

        # AI Smry 占位符检测（Zotero AI Summary 插件残留，可能在任意字段）
        ai_smry_fields = []
        for fname, fval in fields.items():
            if "AI Smry" in fval or "AI Summary" in fval:
                ai_smry_fields.append(fname)
        if ai_smry_fields:
            cr.add(True, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "ai_smry_fields": ai_smry_fields},
                   warning=f"[{citekey}] 字段 {ai_smry_fields} 含 Zotero AI 摘要占位符。AI 应重新运行 `文献技能` 重新同步 bib 同步（已自动清理）",
                   severity="minor",
                   action={"type": "confirm", "target": f"bib:{citekey}",
                           "instruction": f"通过 `文献技能` 重新同步 bib 重新导出 bib，清理 {citekey} 的 AI 摘要占位符"})

        # JATS XML 标签 / HTML 标记残留检测（Zotero 导出常见污染）
        jats_html_pattern = re.compile(r"<jats:\w+>|</jats:\w+>|<p>|</p>|<i>|</i>|<sub>|</sub>|<sup>|</sup>")
        dirty_fields = []
        for fname, fval in fields.items():
            if jats_html_pattern.search(fval):
                dirty_fields.append(fname)
        if dirty_fields:
            cr.add(True, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "dirty_fields": dirty_fields},
                   warning=f"[{citekey}] 字段 {dirty_fields} 含 JATS/HTML 标签。AI 应重新运行 `文献技能` 重新同步 bib 同步（已自动清理）",
                   severity="minor",
                   action={"type": "confirm", "target": f"bib:{citekey}",
                           "instruction": f"通过 `文献技能` 重新同步 bib 重新导出 bib，清理 {citekey} 的 JATS/HTML 标签残留"})

        # 类型-字段错配检测 (Type-Field Mismatch)
        # Zotero format=bibtex 已正确映射 itemType → BibTeX 类型，
        # 以下检查仅在字段错配时触发（Zotero 数据残留/迁移不干净）
        if entry_type == "book":
            if "journal" in fields:
                cr.add(False, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "entry_type": "book", "bad_field": "journal"},
                       error=f"[{citekey}] @book 专著条目中混入了期刊专属字段 `journal: {fields['journal'][:50]}`。请在 Zotero 中确认类型是否应为 journalArticle 或清理 journal 字段",
                       severity="major")
            if "number" in fields or "issue" in fields:
                cr.add(True, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "entry_type": "book", "bad_field": "number"},
                       warning=f"[{citekey}] @book 专著中出现了期刊期号字段 number/issue。建议在 Zotero 中核对清洗")

        elif entry_type == "inproceedings":
            if "journal" in fields and "booktitle" not in fields:
                cr.add(False, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "entry_type": "inproceedings", "bad_field": "journal"},
                       error=f"[{citekey}] @inproceedings 会议论文错用了 `journal` 字段。AI 应在 Zotero 中将类型或字段更正为 booktitle/proceedingsTitle",
                       severity="major")

        elif entry_type == "incollection":
            if "journal" in fields and "booktitle" not in fields:
                cr.add(False, {"citekey": citekey, "bib_line": citekey_line.get(citekey), "entry_type": "incollection", "bad_field": "journal"},
                       error=f"[{citekey}] @incollection 使用了 journal 字段而非 booktitle。AI 应在 Zotero 中确认类型是否应为 journalArticle",
                       severity="major")

        # keywords 标签过量检测（提醒用 update --tags 线上清理，不做程序一刀切——留哪些受控词由 AI 判断）
        if "keywords" in fields:
            kws = [k.strip() for k in fields["keywords"].split(",") if k.strip()]
            if len(kws) > 12:
                cr.add(True, detail={"citekey": citekey, "keywords_count": len(kws)},
                       warning=f"[{citekey}] keywords 标签较多({len(kws)}个)，可能含数据库杂乱标签（如 INSPEC 受控词）。用 zotero update --tags 整体覆盖清理后 pull")

        # mojibake 双重编码检测（固定序列单一来源 lib_common.mojibake_hits；
        # Zotero bibtex 导出 charset 解码错误的产物）
        moji_entries = []
        for fname, fval in fields.items():
            hits = mojibake_hits(fval)
            if hits:
                moji_entries.append((fname, hits))
        if moji_entries:
            moji_fields = [fname for fname, _ in moji_entries]
            markers = sorted({m for _, hits in moji_entries for m in hits})
            cr.add(True, {"citekey": citekey, "bib_line": citekey_line.get(citekey),
                          "moji_fields": moji_fields, "markers": markers},
                   warning=f"[{citekey}] 字段 {moji_fields} 含 mojibake 双重编码（命中: {'/'.join(markers[:3])}）。重跑 `文献技能` 重新同步 bib 即可清除（已修复 UTF-8 解码）",
                   severity="minor",
                   action={"type": "confirm", "target": f"bib:{citekey}",
                           "instruction": f"运行 `文献技能` 重新同步 bib 重新同步 bib，清除 {citekey} 的 mojibake 字段"})

    return cr

def check_bib_git_tracked(ctx, ) -> CheckResult:
    """references.bib 版本控制保护检查（由 Git 跟踪防篡改，替代脆弱的 OS 内核锁）。

    项目不在 Git 仓库内时记 add_unverifiable——"是否被跟踪"无从判定，
    绝不能报「已纳入 Git 版本保护」这种不存在的保证。
    """
    cr = CheckResult("references.bib 版本控制保护（Git 跟踪防篡改）")
    if not ctx.bib_file.exists():
        cr.add(True, detail={"note": "references.bib 不存在"})
        return cr

    from lib_config import run_git
    is_git = run_git(ctx.root_dir, ["rev-parse", "--is-inside-work-tree"]) == "true"
    if not is_git:
        # 非 git 仓库时"是否被跟踪"无从谈起：不得落到"已纳入 Git 版本保护"
        # （那会给出一个根本不存在的保证）。记未判定，明确说明补 git 后如何判。
        cr.add_unverifiable(
            {"file": "references.bib", "tracked": None},
            reason="references.bib 版本控制保护无法判定：项目不在 Git 仓库内。"
                   "先 `git init` 并把项目纳入版本控制，再重跑本检查；"
                   "在此之前 bib 没有 Git 提供的不可篡改版本保护")
        return cr

    rel_bib = str(ctx.bib_file.relative_to(ctx.root_dir)) if ctx.bib_file.is_relative_to(ctx.root_dir) else str(ctx.bib_file)
    untracked = run_git(ctx.root_dir, ["ls-files", "--others", "--exclude-standard", rel_bib]) or ""
    if untracked.strip():
        cr.add(False, {"file": "references.bib", "tracked": False},
               error=f"references.bib 未被 Git 跟踪。建议运行 `git add {rel_bib}` 提交入库，以获得 Git 提供的不可篡改版本保护",
               severity="major")
        return cr

    cr.add(True, {"file": "references.bib", "tracked": True, "note": "已纳入 Git 版本保护"})
    return cr

def check_bib_duplicate_citekeys(ctx, ) -> CheckResult:
    """bib 中是否有重复 citekey（会导致 Quarto 引用混乱）。

    parse_bib_full 用 dict 存储，重复 citekey 会被静默覆盖。
    本检查用 parse_bib_keys 保留全部定义，检测重复。
    """
    cr = CheckResult("bib 重复 citekey")
    bib_content = read_file(ctx.bib_file)
    if not bib_content:
        cr.add(False, error="references.bib 不存在")
        return cr

    # 保留全部定义（含重复）供计数
    entry_keys = parse_bib_keys(bib_content)
    counts = Counter(entry_keys)
    dups = {k: v for k, v in counts.items() if v > 1}
    if dups:
        for k, v in sorted(dups.items()):
            cr.add(False, {"citekey": k, "count": v},
                   error=f"bib 中 citekey `{k}` 重复 {v} 次（Quarto 会引用第一个，后续被静默覆盖）")
    else:
        cr.add(True, detail={"total_entries": len(entry_keys), "duplicates": 0})

    # citekey 字符合法性检查（citekey 规范：字母开头，仅含字母数字下划线连字符）
    citekey_pat = re.compile(r"^" + CITEKEY_PATTERN + r"$")
    for citekey in sorted(set(entry_keys)):
        if not citekey_pat.match(citekey):
            cr.add(False, {"citekey": citekey, "char_valid": False},
                   error=f"citekey `{citekey}` 含非法字符（应为 {CITEKEY_PATTERN}）",
                   severity="major")
    return cr
