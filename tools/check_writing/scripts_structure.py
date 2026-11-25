# PaperGate — writing 检查：原始数据存档、管线登记与 write 目录整洁度
import lib_manifest
from check_shared import CheckResult, is_early_draft, is_submission_period
from lib_config import run_git

_PIPELINE_PREFIXES = ("collect_", "clean_", "feature_", "model_",
                      "analyze_", "robust_", "figure_")


def check_raw_data_archive(ctx, ) -> CheckResult:
    """原始数据存档：data/ 已进版本控制，且没有未提交改动。

    写作期只提示（warning），投稿期作为硬门禁（error）：原始数据不可再生，
    没入库就谈不上复现。投稿检查若仍只 warning，等于「不可复现也能过投稿门」。
    """
    cr = CheckResult("原始数据存档（已入库且无未提交改动）")
    if not ctx.project_config.get("has_data", True):
        cr.add_skipped("数据块未启用：.papergate_config 里 has_data = false")
        return cr

    submission = is_submission_period(ctx)

    def _issue(detail: dict, message: str, severity: str, action: dict | None = None):
        """写作期 warning / 投稿期 error；两类都保留可执行 action。"""
        if submission:
            cr.add(False, detail, error=message, severity="major", action=action)
        else:
            cr.add(True, detail, warning=message, severity=severity, action=action)

    data_dir = ctx.root_dir / "data"
    files = ([p for p in data_dir.rglob("*") if p.is_file() and not p.name.startswith(".")]
             if data_dir.exists() else [])
    if not files:
        if is_early_draft(ctx) and not submission:
            cr.add_skipped("数据块未启用：data/ 尚无可归档数据（早期草稿）")
        else:
            _issue({"files": 0},
                   "data/ 为空：原始数据尚未归档，分析结果将无法追溯",
                   "minor")
        return cr

    own_repo = (data_dir / ".git").exists()
    repo = data_dir if own_repo else ctx.root_dir
    prefix = "." if own_repo else "data/"

    if run_git(repo, ["rev-parse", "--is-inside-work-tree"]) != "true":
        _issue({"files": len(files)},
               f"原始数据未归档：data/ 的 {len(files)} 个文件不在任何 git 仓库内。"
               "原始数据不可再生，未入库意味着被覆盖后无法找回",
               "major")
        return cr

    def _real(lines: str | None) -> list[str]:
        return [ln for ln in (lines or "").splitlines()
                if ln.strip() and not ln.strip().endswith((".gitkeep", ".DS_Store"))]

    ignored = _real(run_git(repo, ["ls-files", "--others", "--ignored",
                                   "--exclude-standard", "--", prefix]))
    if ignored:
        shown = "、".join(ignored[:5]) + (" 等" if len(ignored) > 5 else "")
        _issue({"files": len(files), "ignored": ignored},
               f"原始数据被 .gitignore 排除：{len(ignored)} 个文件不会入库（{shown}）。"
               "原始数据不可再生，被排除等于没有存档",
               "major",
               action={"type": "confirm", "target": ".gitignore",
                       "instruction": "从 .gitignore 移除 data/ 的排除规则后提交原始数据"})
        return cr

    pending = _real(run_git(repo, ["ls-files", "--others", "--exclude-standard", "--", prefix]))
    if pending:
        shown = "、".join(pending[:5]) + (" 等" if len(pending) > 5 else "")
        _issue({"files": len(files), "untracked": pending},
               f"原始数据未入库：data/ 有 {len(pending)} 个文件未被 git 跟踪（{shown}）。"
               "采集多依赖网络、不可复现，覆盖后只能靠备份找回",
               "major",
               action={"type": "confirm", "target": "data/",
                       "instruction": "确认这批是定稿原始数据后 git add data/ 并提交；"
                                      "确需排除的超大文件用 .gitignore 显式豁免"})
        return cr

    dirty = run_git(repo, ["status", "--porcelain", "--", prefix]) or ""
    modified = [ln for ln in dirty.splitlines()
                if ln.strip() and not ln.strip().startswith("??")]
    if modified:
        shown = "、".join(ln[3:] for ln in modified[:5]) + (" 等" if len(modified) > 5 else "")
        _issue({"files": len(files), "modified": modified},
               f"原始数据有未提交改动：{len(modified)} 个文件（{shown}）。"
               "原始数据应只追加不改写——改写前的版本只存在于 Git 历史里，未提交时无法恢复",
               "major")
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


def check_results_manifest(ctx, ) -> CheckResult:
    """管线产出登记与过期检测（results/manifest.json）。

    只做一件事：有管线脚本就该有登记；登记过的分析产出，依赖变了就提示重跑。
    快照条目（kind=snapshot）不参与过期判定；投稿期升级为 error。
    """
    cr = CheckResult("管线产出登记与过期检测（results/manifest.json）")
    if not ctx.project_config.get("has_data", True):
        cr.add_skipped("数据块未启用：.papergate_config 里 has_data = false")
        return cr

    submission = is_submission_period(ctx)
    # 管线脚本按文件名前缀识别，Python 与 R 一视同仁（data-flow 明确支持 R 管线）。
    scripts = ([p for p in ctx.scripts_dir.iterdir()
                if p.is_file() and p.suffix in (".py", ".R", ".r")
                and p.name.startswith(_PIPELINE_PREFIXES)]
               if ctx.scripts_dir.exists() else [])
    manifest_path = ctx.results_dir / "manifest.json"
    if not manifest_path.exists():
        if not scripts:
            cr.add_skipped("未接管线：没有管线脚本，也没有 results/manifest.json")
            return cr
        msg = (f"results/manifest.json 不存在（有 {len(scripts)} 个管线脚本）——"
               "分析脚本应登记产出与依赖：Python 在结尾调用 pipe_meta.finalize_manifest()，"
               "R 脚本调用 `python3 scripts/pipe_meta.py --script … --outputs …`")
        cr.add(not submission, {"manifest": "missing", "scripts": len(scripts)},
               error=msg if submission else None,
               warning=None if submission else msg,
               severity="major",
               action={"type": "confirm", "target": "scripts/",
                       "instruction": "Python 管线：from pipe_meta import finalize_manifest，"
                                      "结尾调用 finalize_manifest(OUTPUTS, inputs=INPUTS)；"
                                      "R 管线：结尾调用 python3 scripts/pipe_meta.py 登记"})
        return cr

    manifest = lib_manifest.load_manifest(ctx.results_dir)
    if manifest is None:
        cr.add(True, {"manifest": "invalid"},
               warning="results/manifest.json 不是合法 JSON", severity="major")
        return cr

    entries = manifest.get("entries") or {}
    if not entries:
        cr.add(True, {"manifest": "empty"},
               warning="results/manifest.json 无登记条目", severity="major")
        return cr

    table_map = lib_manifest.load_table_map(ctx.results_dir) or {}
    issues = 0
    for rel_out, entry in sorted(entries.items()):
        out_path = ctx.root_dir / rel_out
        if not out_path.exists():
            msg = f"manifest 声明产出不存在: `{rel_out}`"
            cr.add(not submission, {"output": rel_out},
                   error=msg if submission else None,
                   warning=None if submission else msg, severity="major")
            issues += 1
            continue
        if entry.get("kind") == "snapshot":
            continue
        stale = lib_manifest.stale_deps_for(ctx.root_dir, entry)
        if not stale:
            continue
        detail = {"output": rel_out, "stale_deps": stale}
        tables = lib_manifest.tables_for_output(table_map, rel_out)
        if tables:
            detail["tables"] = tables
        shown = "、".join(sorted(set(stale)))
        msg = (f"`{rel_out}` 由过期管线产出：{shown} 已变更，需重跑；"
               "若仅注释/格式微调，可执行 `papergate record` 留档")
        cr.add(not submission, detail,
               error=msg if submission else None,
               warning=None if submission else msg, severity="major")
        issues += 1

    if issues == 0:
        cr.add(True, {"entries": len(entries)})
    return cr
