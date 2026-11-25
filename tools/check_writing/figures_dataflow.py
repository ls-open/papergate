# PaperGate — writing 检查：图引用存在性与题注闭环
import os
import re
from pathlib import Path

from check_shared import CheckResult, is_submission_period, read_paper
from lib_common import (mask_comments, paper_reference_titles,
                        split_at_references, split_frontmatter)

from ._common import caption_defs_refs, caption_mix_issue, paper_lang
# 图与表的编号语义（顺序即编号、章内连续、同小节引用）完全相同，判定逻辑共用一份，
# 仅"问题落到哪条检查名下"不同（表 → _add_table_issue，图 → _add_figure_issue）。
from .tables import _check_def_cited_in_section, _check_def_order

# Markdown 图片语法：![alt](path) 或 ![alt](path "title")。取路径组。
_IMG_REF_PATTERN = re.compile(r'!\[[^\]]*\]\(([^)\s]+)(?:\s+"[^"]*")?\)')


def _referenced_images(ctx) -> list[tuple[str, int, Path]]:
    """paper.md 引用的本地图片：[(写法, 行号, 磁盘路径)]，按出现顺序。

    远程 URL / data URI / 协议相对 URL 不入列（不是本地文件）；相对路径相对 paper.md
    所在目录解析。
    """
    # 注释先掩掉：注释里的 `![](...)` 不是引用（否则对被删的图报 critical）。
    # 读取走 read_file 的容错口径（非 UTF-8 历史稿件降级 replace），
    # 不能直接 read_text(encoding="utf-8")——一个编码异常会让整项检查抛错。
    content = mask_comments(read_paper(ctx))
    if not content:
        return []
    paper_dir = ctx.paper_md.parent
    refs: list[tuple[str, int, Path]] = []
    for m in _IMG_REF_PATTERN.finditer(content):
        ref = m.group(1).strip()
        if ref.startswith(("http://", "https://", "data:", "//")):
            continue
        full = Path(ref) if os.path.isabs(ref) else (paper_dir / ref)
        refs.append((ref, content[: m.start()].count("\n") + 1, full))
    return refs


def check_figure_exists(ctx, ) -> CheckResult:
    """检查 paper.md 所有 Markdown 图引用是否真实存在（防图丢失，critical 级）。

    规范（R3-PRI-001 同源对比 bib_not_ignored=critical）：
    - 扫 paper.md 的所有 `![alt](path)` 语法
    - 对每个本地路径（排除 http:// https:// data: //）验证 os.path.exists
    - 相对路径相对 paper.md 所在目录解析
    - 不存在 → error（critical，severity="critical"）
    """
    cr = CheckResult("paper.md 图引用闭环（防图文件丢失，critical 级）")
    if not ctx.paper_md.exists():
        cr.add(True, detail={"note": "paper.md 不存在，跳过"})
        return cr

    missing: list[tuple[str, int]] = [
        (ref, line) for ref, line, full in _referenced_images(ctx) if not full.exists()
    ]

    if missing:
        rel_paper = str(ctx.paper_md.relative_to(ctx.root_dir))
        for path, line in missing:
            cr.add(
                False,
                {"file": rel_paper, "missing": path, "line": line},
                error=(f"{rel_paper} L{line} 引用图 `{path}` 不存在"
                       f"（critical：防图丢失）"),
                severity="critical",
                action={"type": "confirm", "target": rel_paper,
                        "instruction": (f"确认 {rel_paper} L{line} 引用的图 `{path}` "
                                        f"是否被误删/移动；如丢弃该图则从 paper.md 移除"
                                        f"对应行，否则恢复图文件")},
            )
    else:
        cr.add(True, detail={"note": "paper.md 所有图引用闭环"})
    return cr


def _add_figure_issue(cr: CheckResult, submission: bool, message: str,
                      action: dict | None = None):
    """图引用问题按阶段分流：写作期 warning（不阻塞），投稿期 error（硬门禁）。

    与 _add_table_issue 同模式（check_writing/tables.py）：图/表的引用闭环都是
    "投稿前必须闭环"的硬约束，写作期则只提示、不打断写作流。
    """
    if submission:
        cr.add(False, error=message + "（投稿期硬门禁，投稿前必须闭环）", severity="major",
               action=action)
    else:
        cr.add(True, warning=message, severity="minor", action=action)


def check_figure_references(ctx, ) -> CheckResult:
    """图引用闭环：paper.md 正文提到的图与**图题注**是否双向闭合。

    图侧分工：
      - 文件层 check_figure_exists：`![alt](path)` 指向的图文件是否存在（防图丢失）
      - 内容层（本检查）：题注编号与正文引用是否闭环、连续、有序、同节

    分阶段严重性（沿用表侧 _add_table_issue 模式：写作期 warning、投稿期 error）：
      - 写作期：只提示不阻塞。
      - 投稿期：error 硬门禁。引用闭环、章内连续、出现顺序、同小节引用必须全部达标。

    编号风格两种（自动检测，正文出现任一章式 `**图 X-Y` 题注即进入章式模式）：
      - 平铺编号：Figure 1 / Figure 2 / ...（小论文写法，连续无跳跃）
      - 章式编号：图 3-1 / 图 4-2 / ...（大论文写法，有图的章内从 1 连续）
    """
    cr = CheckResult("图引用闭环（paper↔图题注）")
    content = read_paper(ctx)
    if not content:
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr

    _, body_all = split_frontmatter(content)
    line_offset = content[:len(content) - len(body_all)].count("\n")
    body = mask_comments(body_all)
    body, _ = split_at_references(body, paper_reference_titles(content))

    zh = paper_lang(ctx) == "zh"
    fig_word = r"(?:图|Figure|Fig\.)" if zh else r"(?:Figure|Fig\.)"
    fig_label = "图" if zh else "Figure"

    mix = caption_mix_issue(body, fig_word, fig_label, line_offset, check_alt=True)
    if mix:
        mix_detail, mix_warning, mix_action = mix
        cr.add(True, mix_detail, warning=mix_warning, severity="minor", action=mix_action)

    if zh:
        chap_ref_re = re.compile(rf"{fig_word}(?![一-鿿])\s*(\d+)[-.](\d+)")
        plain_ref_re = re.compile(rf"{fig_word}(?![一-鿿])\s*(\d+)(?![-.]\d)")
    else:
        chap_ref_re = re.compile(rf"\b{fig_word}\s*(\d+)[-.](\d+)")
        plain_ref_re = re.compile(rf"\b{fig_word}\s*(\d+)(?![-.]\d)")
    idx = caption_defs_refs(body, fig_word, chap_ref_re=chap_ref_re,
                            plain_ref_re=plain_ref_re, md_alt_defs=True)

    submission = is_submission_period(ctx)
    if idx.chapter_mode:
        if idx.plain_defs:
            _add_figure_issue(cr, submission, (
                f"图编号风格混用：正文同时出现章式（{fig_label} X-Y）与"
                f"平铺（{fig_label} N）题注，建议统一为章式编号"))
        for n in sorted(idx.plain_refs):
            if any(ch == n for ch, _ in idx.chapter_defs):
                _add_figure_issue(cr, submission, (
                    f"正文引用 {fig_label} {n} 未带分图号（章式编号下建议写完整编号，"
                    f"如 {fig_label} {n}-1）"))
            else:
                _add_figure_issue(cr, submission, (
                    f"正文提到 {fig_label} {n} 但未找到题注（写作期允许，AI 写作时需补全题注）"))
        for ch, num in sorted(idx.chapter_refs):
            if (ch, num) not in idx.chapter_defs:
                _add_figure_issue(cr, submission, (
                    f"正文提到 {fig_label} {ch}-{num} 但未找到题注（写作期允许，"
                    f"AI 写作时需补全——独立一行写 `{fig_label} {ch}-{num} …`，"
                    f"或加粗编号写 `**{fig_label} {ch}-{num} …**`）"))
        for ch, num in sorted(idx.chapter_defs):
            if (ch, num) not in idx.chapter_refs:
                _add_figure_issue(cr, submission, (
                    f"{fig_label} {ch}-{num} 已有题注但正文中未引用。建议写作时就建立引用"
                    f"（如 '{fig_label} {ch}-{num} 所示'），不要留到投稿前处理"),
                    action={"type": "confirm", "target": f"paper.md:figure_{ch}_{num}_ref",
                            "instruction": f"在正文中引用 {fig_label} {ch}-{num}"
                                           f"（写作期可暂缓，但建议尽早建立引用习惯）"})
        by_chapter: dict[int, list[int]] = {}
        for ch, num in idx.chapter_defs:
            by_chapter.setdefault(ch, []).append(num)
        for ch, nums in sorted(by_chapter.items()):
            for k in range(1, max(nums) + 1):
                if k not in nums:
                    _add_figure_issue(cr, submission, (
                        f"图编号不连续: {fig_label} {ch}-{k} 被跳过"
                        "（写作期允许，投稿前需补全或调整编号）"))
        _check_def_order(cr, submission, idx.chapter_def_seq, fig_label,
                         lambda k: f"{k[0]}-{k[1]}",
                         kind="图", issue_fn=_add_figure_issue)
        _check_def_cited_in_section(cr, submission, body, idx.chapter_def_pos,
                                    idx.chapter_ref_pos,
                                    label=fig_label, kind="图", unit="figure",
                                    issue_fn=_add_figure_issue)
        for ch, num in sorted(idx.chapter_defs | idx.chapter_refs):
            cr.add(True, {"figure": f"{ch}-{num}",
                          "has_caption": (ch, num) in idx.chapter_defs,
                          "has_reference": (ch, num) in idx.chapter_refs})
        return cr

    for ch, num in sorted(idx.chapter_refs):
        _add_figure_issue(cr, submission, (
            f"正文提到 {fig_label} {ch}-{num} 但未找到题注（写作期允许，"
            f"AI 写作时需补全 `**{fig_label} {ch}-{num} ...**` 题注）"))

    all_refs = idx.plain_refs | idx.plain_defs
    if not all_refs:
        cr.add(True, detail={"note": "未发现图引用"})
        return cr

    max_num = max(all_refs)
    expected_nums = set(range(1, max_num + 1))

    missing_defs = idx.plain_refs - idx.plain_defs
    unreferenced_defs = idx.plain_defs - idx.plain_refs
    gaps = expected_nums - all_refs

    for n in sorted(missing_defs):
        _add_figure_issue(cr, submission,
                          f"正文提到 {fig_label} {n} 但未找到题注（写作期允许，"
                          f"AI 写作时需补全 `**{fig_label} {n}. ...**` 题注）")

    _check_def_order(cr, submission, idx.plain_def_seq, fig_label,
                     kind="图", issue_fn=_add_figure_issue)
    _check_def_cited_in_section(cr, submission, body, idx.plain_def_pos, idx.plain_ref_pos,
                                label=fig_label, kind="图", unit="figure",
                                issue_fn=_add_figure_issue)

    for n in sorted(unreferenced_defs):
        _add_figure_issue(cr, submission,
                          f"{fig_label} {n} 已有题注但正文中未引用。建议写作时就建立引用"
                          f"（如 '{fig_label} {n} 所示'），不要留到投稿前处理",
                          action={"type": "confirm", "target": f"paper.md:figure_{n}_ref",
                                  "instruction": f"在正文中引用 {fig_label} {n}"
                                                 f"（写作期可暂缓，但建议尽早建立引用习惯）"})

    for n in sorted(gaps):
        _add_figure_issue(cr, submission,
                          f"图编号不连续: {fig_label} {n} 被跳过（写作期允许，投稿前需补全或调整编号）")

    for n in sorted(all_refs):
        cr.add(True, {"figure": n, "has_caption": n in idx.plain_defs,
                      "has_reference": n in idx.plain_refs})

    return cr
