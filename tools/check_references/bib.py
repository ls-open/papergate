# PaperGate — citation 域检查（底座底线：双向闭环 / git 跟踪 / 重复 citekey）
from collections import Counter
import re

from check_shared import (
    CheckResult,
    is_early_draft,
    read_paper,
)
from lib_common import (
    CITEKEY_PATTERN,
    parse_bib_entries,
    parse_bib_keys,
    parse_paper_citations,
    read_file,
)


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
