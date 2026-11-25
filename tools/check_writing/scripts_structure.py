# PaperGate — writing 检查：原始数据存档与 write 目录整洁度
from check_shared import CheckResult, is_early_draft
from lib_config import run_git


def check_raw_data_archive(ctx, ) -> CheckResult:
    """原始数据存档：data/ 已进版本控制，且没有未提交改动。"""
    cr = CheckResult("原始数据存档（已入库且无未提交改动）")
    if not ctx.project_config.get("has_data", True):
        cr.add_skipped("数据块未启用：.papergate_config 里 has_data = false")
        return cr

    data_dir = ctx.root_dir / "data"
    files = ([p for p in data_dir.rglob("*") if p.is_file() and not p.name.startswith(".")]
             if data_dir.exists() else [])
    if not files:
        if is_early_draft(ctx):
            cr.add_skipped("数据块未启用：data/ 尚无可归档数据（早期草稿）")
        else:
            cr.add(True, {"files": 0},
                   warning="data/ 为空：原始数据尚未归档，分析结果将无法追溯",
                   severity="minor")
        return cr

    own_repo = (data_dir / ".git").exists()
    repo = data_dir if own_repo else ctx.root_dir
    prefix = "." if own_repo else "data/"

    if run_git(repo, ["rev-parse", "--is-inside-work-tree"]) != "true":
        cr.add(True, {"files": len(files)},
               warning=f"原始数据未归档：data/ 的 {len(files)} 个文件不在任何 git 仓库内。"
                       "原始数据不可再生，未入库意味着被覆盖后无法找回",
               severity="major")
        return cr

    def _real(lines: str | None) -> list[str]:
        return [ln for ln in (lines or "").splitlines()
                if ln.strip() and not ln.strip().endswith((".gitkeep", ".DS_Store"))]

    ignored = _real(run_git(repo, ["ls-files", "--others", "--ignored",
                                   "--exclude-standard", "--", prefix]))
    if ignored:
        shown = "、".join(ignored[:5]) + (" 等" if len(ignored) > 5 else "")
        cr.add(True, {"files": len(files), "ignored": ignored},
               warning=f"原始数据被 .gitignore 排除：{len(ignored)} 个文件不会入库（{shown}）。"
                       "原始数据不可再生，被排除等于没有存档",
               severity="major",
               action={"type": "confirm", "target": ".gitignore",
                       "instruction": "从 .gitignore 移除 data/ 的排除规则后提交原始数据"})
        return cr

    pending = _real(run_git(repo, ["ls-files", "--others", "--exclude-standard", "--", prefix]))
    if pending:
        shown = "、".join(pending[:5]) + (" 等" if len(pending) > 5 else "")
        cr.add(True, {"files": len(files), "untracked": pending},
               warning=f"原始数据未入库：data/ 有 {len(pending)} 个文件未被 git 跟踪（{shown}）。"
                       "采集多依赖网络、不可复现，覆盖后只能靠备份找回",
               severity="major",
               action={"type": "confirm", "target": "data/",
                       "instruction": "确认这批是定稿原始数据后 git add data/ 并提交；"
                                      "确需排除的超大文件用 .gitignore 显式豁免"})
        return cr

    dirty = run_git(repo, ["status", "--porcelain", "--", prefix]) or ""
    modified = [ln for ln in dirty.splitlines()
                if ln.strip() and not ln.strip().startswith("??")]
    if modified:
        shown = "、".join(ln[3:] for ln in modified[:5]) + (" 等" if len(modified) > 5 else "")
        cr.add(True, {"files": len(files), "modified": modified},
               warning=f"原始数据有未提交改动：{len(modified)} 个文件（{shown}）。"
                       "原始数据应只追加不改写——改写前的版本只存在于 Git 历史里，未提交时无法恢复",
               severity="major")
        return cr

    cr.add(True, {"files": len(files), "repo": str(repo)})
    return cr


def check_write_dir_clean(ctx, ) -> CheckResult:
    """write/ 下是否有非预期 .md 文件（stray 文件提醒）。"""
    cr = CheckResult("write/ 目录整洁度")
    if not ctx.write_dir.exists():
        cr.add(True, {"write_dir_exists": False})
        return cr
    allowed_md = {"paper.md", "research-plan.md"}
    allowed_md |= {p.split("/", 1)[1] for p in ctx.project_config.get("extra_paths", [])
                   if p.startswith("write/") and p.endswith(".md")
                   and p.count("/") == 1}
    stray = []
    for f in ctx.write_dir.glob("*.md"):
        if f.name in allowed_md:
            continue
        stray.append(f.name)
    if stray:
        cr.add(True, {"stray_files": stray},
               warning=f"write/ 下有非预期 .md 文件: {', '.join(stray)}（根目录只放 paper.md 稿源与 research-plan.md 研究方案）",
               severity="minor",
               action={"type": "confirm", "target": f"write/{stray[0]}",
                       "instruction": f"检查 {', '.join(stray)} 是否为旧版本或笔记，归档或删除"})
    else:
        cr.add(True, {"stray_files": []})
    return cr
