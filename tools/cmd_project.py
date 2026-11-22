"""项目生命周期命令：new / init / remove / list。"""
from __future__ import annotations


import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from cmd_common import (
    _SCRIPT_DIR,
)
from lib_config import (
    detect_stage,
    load_config,
    project_tags,
    run_git,
)


def _resolve_workspace_project(name: str) -> tuple[Path, Path]:
    """把项目名解析为工作区内项目目录，返回 (workspace_root, project_root)。

    匹配口径与 list_projects 一致（工作区根下含 .papergate_config 的目录），
    目录名与 [project] name 都接受；重名时报错列出候选，不擅自挑一个。
    """
    workspace_root = _find_workspace_root()
    if workspace_root is None:
        print("错误：未找到工作区根（含 papergate/ 目录）")
        sys.exit(1)

    candidates = []
    for d in sorted(workspace_root.iterdir()):
        if not (d.is_dir() and (d / ".papergate_config").exists()):
            continue
        if d.resolve() == _SCRIPT_DIR or _SCRIPT_DIR in d.resolve().parents:
            continue  # 框架目录本身不是项目
        try:
            cfg_name = load_config(d).get("project_name") or ""
        except Exception:
            cfg_name = ""
        if name in (d.name, cfg_name):
            candidates.append(d)

    if not candidates:
        available = sorted(d.name for d in workspace_root.iterdir()
                           if d.is_dir() and (d / ".papergate_config").exists())
        print(f"错误：工作区内未找到项目 '{name}'")
        print(f"可用项目: {', '.join(available) if available else '（无）'}")
        sys.exit(1)
    if len(candidates) > 1:
        print(f"错误：'{name}' 匹配到多个项目，无法判定删除哪个：")
        for d in candidates:
            print(f"  {d}")
        print("请改用目录名（而非 .papergate_config 里的 name）精确定位。")
        sys.exit(1)
    return workspace_root, candidates[0]


def remove_cmd(args):
    """删除工作区内的 PaperGate 项目：预检 → 解锁残留 → 删除 → 提交。

    用法（工作区根或项目目录内）:
      python3 papergate.py remove <项目名>                             # 默认干跑，只预检并报告
      python3 papergate.py remove <项目名> --apply                     # 执行删除并提交

    破坏性操作防护（动手前先问「它最坏能毁掉什么、毁掉前有谁拦它」）：
      1) 默认干跑（与 rename 同约定）：报告跟踪文件数（可回滚）、本地非跟踪文件
         体量（**不可回滚**，只在备份里）、git 标签、未提交改动；
      2) 确认执行：冻结/已投稿等高危状态在干跑里明确提示，由用户决定是否 --apply；
    """
    name = ""
    apply_changes = False
    for a in args:
        if a in ("-h", "--help"):
            print("用法: papergate.py remove <项目名> [--apply]")
            print("  默认干跑（只预检并报告，不做任何改动）")
            print("  --apply          执行删除（删目录 → git 暂存并提交）")
            sys.exit(0)
        elif a == "--apply":
            apply_changes = True
        elif a.startswith("-"):
            print(f"错误：未知选项 '{a}'（可用: --apply）")
            sys.exit(2)
        elif name:
            print(f"错误：只接受一个项目名（已给出 '{name}' 与 '{a}'）")
            sys.exit(2)
        else:
            name = a
    if not name:
        print("错误：缺少项目名。用法: papergate.py remove <项目名> [--apply]")
        sys.exit(2)

    workspace_root, project_root = _resolve_workspace_project(name)
    rel = project_root.relative_to(workspace_root)

    # === 预检：把「删掉会失去什么」逐项摆出来 ===
    usage = _scan_project_size(project_root, workspace_root)
    try:
        config = load_config(project_root)
        zotero_key = config.get("zotero_collection_key") or ""
    except Exception:
        zotero_key = ""
    zotero_key = "" if zotero_key in ("TODO_FILL_ME", "TODO") else zotero_key

    dirty = (run_git(workspace_root, ["status", "--porcelain", "--", str(rel)]) or "").splitlines()
    tags = project_tags(project_root)

    print(f"\n项目移除预检: {project_root.name}")
    print(f"  路径: {project_root}")
    print(f"  阶段: {detect_stage(project_root)}")
    print(f"  git 跟踪: {usage['tracked_count']} 个文件"
          f"（删除后可从本提交的父提交取回）")
    if usage["untracked_count"]:
        print(f"  本地非跟踪: {usage['untracked_count']} 个文件 / "
              f"{_fmt_size(usage['untracked_bytes'])} / 占目录 {_fmt_size(usage['total_bytes'])}"
              f"  ⚠ 不在版本控制内，删除后只能靠备份")
    if dirty:
        print(f"  未提交改动: {len(dirty)} 项（git 跟踪文件有改动时随删除一并消失）")
    if tags:
        print(f"  git 标签（保留在仓库命名空间，不随删除消失）: {', '.join(tags)}")
        if any(t.endswith("-submitted") for t in tags):
            print("    ⚠ 该项目有 -submitted 标签（已投稿），删除后本地无投稿包可回溯"
                  "——确认投稿留档在别处")
    if zotero_key:
        print(f"  Zotero 集合: {zotero_key}（线上文献不受影响，如需清理请自行处理）")

    if not apply_changes:
        print("\n干跑结束：未做任何改动。确认无误后执行删除：")
        print(f"  python3 papergate.py remove {name} --apply")
        return

    try:
        shutil.rmtree(project_root)
    except OSError as e:
        print(f"\n错误：删除失败（{e}）。")
        sys.exit(1)
    print(f"已删除目录: {project_root}")

    # === 提交：非 git 仓库（独立形态）无提交可言，明确说明而非静默跳过 ===
    if run_git(workspace_root, ["rev-parse", "--is-inside-work-tree"]) != "true":
        print("ℹ 工作区不是 git 仓库，跳过提交（目录已删除）")
        return
    run_git(workspace_root, ["add", "-A", "--", str(rel)])
    subject = f"[papergate] 框架/清理：移除项目 {project_root.name}（{usage['tracked_count']} 个跟踪文件）"
    body = (f"由 `papergate.py remove --apply` 执行。\n\n"
            f"- git 跟踪文件 {usage['tracked_count']} 个已移除，可从本提交的父提交取回；\n")
    if usage["untracked_count"]:
        body += (f"- 本地非跟踪文件 {usage['untracked_count']} 个 / "
                 f"{_fmt_size(usage['untracked_bytes'])} 随目录删除，git 不可回滚；\n")
    commit = subprocess.run(
        ["git", "commit", "-m", subject, "-m", body],
        cwd=str(workspace_root), capture_output=True, text=True,
    )
    if commit.returncode != 0:
        print(f"⚠ 删除已完成，但提交失败：{commit.stderr.strip() or commit.stdout.strip()}")
        print(f"  变更仍在暂存区，可手动提交：cd {workspace_root} && git commit")
        sys.exit(1)
    head = run_git(workspace_root, ["log", "--oneline", "-1"]) or ""
    print(f"已提交: {head}")


def list_projects(json_output: bool = False):
    """列出工作区下所有 PaperGate 项目"""
    workspace_root = _find_workspace_root()
    if workspace_root is None:
        print("错误：未找到工作区根（含 papergate/ 目录）")
        sys.exit(1)

    projects = []
    for d in sorted(workspace_root.iterdir()):
        if d.is_dir() and (d / ".papergate_config").exists():
            try:
                name = load_config(d).get("project_name") or d.name
            except Exception:
                name = f"(配置损坏: {d.name})"
            stage = detect_stage(d)
            projects.append({"name": name, "path": str(d.relative_to(workspace_root)),
                             "abs_path": str(d), "stage": stage})

    if not projects:
        if json_output:
            print(json.dumps({"workspace": str(workspace_root), "projects": [],
                              "ai_hints": [{"level": "major", "action": "create_project",
                                            "message": "未找到任何项目，AI 应引导用户创建新项目"}]},
                             ensure_ascii=False, indent=2))
        else:
            print("未找到任何 PaperGate 项目")
        return

    # 检测重名项目
    name_counts: dict[str, int] = {}
    for proj in projects:
        name_counts[proj["name"]] = name_counts.get(proj["name"], 0) + 1

    # === JSON 输出（AI 消费） ===
    if json_output:
        ai_hints = []
        # 多项目一键检查建议
        if len(projects) > 1:
            ai_hints.append({
                "level": "info", "action": "batch_check",
                "message": f"检测到 {len(projects)} 个项目，AI 可批量运行 check："
                           f"`for d in {' '.join(p['path'] for p in projects)}; do cd $d && python3 ../papergate/papergate.py check; done`"
            })
        # 重名项目
        duplicates = [n for n, c in name_counts.items() if c > 1]
        if duplicates:
            ai_hints.append({
                "level": "major", "action": "fix_duplicate_name",
                "message": f"存在重名项目: {', '.join(duplicates)}",
                "instruction": "AI 应提醒用户在 .papergate_config 中修改 [project] name 区分"
            })
        # 写作期项目（主动提醒推进写作）
        for proj in projects:
            if proj["stage"] == "写作期":
                ai_hints.append({
                    "level": "minor", "action": "continue_writing",
                    "message": f"项目 {proj['name']} 处于写作期，AI 应主动询问是否需要推进写作"
                })
        # 审查期项目（主动提醒审查闭环）
        for proj in projects:
            if proj["stage"] == "审查期":
                ai_hints.append({
                    "level": "minor", "action": "review_status",
                    "message": f"项目 {proj['name']} 处于审查期，AI 应主动汇报审查闭环状态"
                })

        output = {
            "workspace": str(workspace_root),
            "projects": projects,
            "ai_hints": ai_hints,
        }
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return

    # === 人类可读输出（默认） ===
    print(f"\n工作区: {workspace_root}")
    print(f"{'项目名':<25} {'路径':<20} {'阶段'}")
    print(f"{'─'*25} {'─'*20} {'─'*10}")
    for proj in projects:
        marker = " ⚠重名" if name_counts[proj["name"]] > 1 else ""
        print(f"{proj['name']:<25} {proj['path']:<20} {proj['stage']}{marker}")
    print(f"\n共 {len(projects)} 个项目。用 'cd <项目> && python3 ../papergate/papergate.py status' 查看详情。")
    if any(c > 1 for c in name_counts.values()):
        print("⚠ 存在重名项目，建议在 .papergate_config 中修改 [project] name 区分。")
    print()


def _fmt_size(n: float) -> str:
    """人类可读体积（B/K/M/G）。"""
    if n < 1024:
        return f"{int(n)}B"
    for unit in ("K", "M", "G", "T"):
        n /= 1024
        if n < 1024 or unit == "T":
            return f"{n:.1f}{unit}"
    return f"{n:.1f}T"


def _scan_project_size(project_root: Path, workspace_root: Path) -> dict:
    """统计项目目录体积，并区分 git 跟踪与否（非跟踪部分删了不可回滚）。

    跟踪清单取自 `git ls-files`（仓库根执行，路径限定项目相对路径）；
    磁盘占用以 os.walk 累加 lstat 大小（不跟随符号链接）。
    """
    rel = project_root.relative_to(workspace_root)
    raw = run_git(workspace_root, ["ls-files", "-z", "--", str(rel)]) or ""
    tracked = {workspace_root / p for p in raw.split("\0") if p}

    total = untracked_bytes = untracked_count = 0
    for dirpath, _dirnames, filenames in os.walk(project_root, followlinks=False):
        for name in filenames:
            p = Path(dirpath) / name
            try:
                size = p.lstat().st_size
            except OSError:
                continue
            total += size
            if p not in tracked:
                untracked_count += 1
                untracked_bytes += size
    return {"tracked_count": len(tracked), "total_bytes": total,
            "untracked_count": untracked_count, "untracked_bytes": untracked_bytes}



def _find_workspace_root() -> Path | None:
    """向上查找工作区根（含 papergate/ 目录）。未找到返回 None。"""
    cwd = Path.cwd()
    for p in [cwd] + list(cwd.parents):
        if (p / "papergate").is_dir():
            return p
    return None
