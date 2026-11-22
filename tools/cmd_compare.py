"""项目骨架对比：同一工作区的项目应共享哪些骨架。

只读、不判错：项目阶段不同（写作/审查/投稿/修订），强制对齐会误报。
这里只把「A 有、B 没有」摆到同一张表上，由人判断是合理差异还是漏配。

动因：给小论文补 `scripts/README.md` 与 `scripts/requirements.txt` 时，才顺带
发现大论文两份都缺。两个项目各看各的，这种「一边有一边没有」永远不会被报出来。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from cmd_project import _resolve_workspace_project
from lib_config import load_config

#: 契约目录（`template/` 的根层目录）。缺一个就是骨架没铺全。
_CONTRACT_DIRS = ("data", "processed", "references", "results", "review", "scripts", "write")


def _count(pattern_dir: Path, pattern: str) -> int:
    return len(list(pattern_dir.glob(pattern))) if pattern_dir.is_dir() else 0


def _probe(root: Path) -> dict:
    """采集一个项目的骨架指纹。只读，不判断好坏。"""
    export_dir = root / "export"
    packages = [d for d in sorted(export_dir.iterdir())
                if d.is_dir() and not d.name.startswith(".")] if export_dir.exists() else []
    notes = _count(root / "references" / "notes", "*.md")
    review_files = sorted(f.name for f in (root / "review").iterdir()
                          if f.is_file() and not f.name.startswith(".")) \
        if (root / "review").is_dir() else []
    root_files = sorted(f.name for f in root.iterdir()
                        if f.is_file() and not f.name.startswith(".")) if root.exists() else []
    csl = sorted(p.name for p in (root / "write").glob("*.csl")) \
        if (root / "write").is_dir() else []
    fmt = sorted(p.name for d in packages for p in d.glob("*.txt"))
    return {
        "缺失契约目录": [d for d in _CONTRACT_DIRS if not (root / d).is_dir()],
        "根层散落文件": root_files,
        "write/paper.md": (root / "write" / "paper.md").exists(),
        "write/research-plan.md": (root / "write" / "research-plan.md").exists(),
        "write/references.bib": (root / "write" / "references.bib").exists(),
        "write 的 CSL": len(csl),
        "scripts/README.md": (root / "scripts" / "README.md").exists(),
        "scripts/requirements.txt": (root / "scripts" / "requirements.txt").exists(),
        "scripts 的 py/R": (_count(root / "scripts", "*.py"), _count(root / "scripts", "*.R")),
        "results/README.md": (root / "results" / "README.md").exists(),
        "results/manifest.json": (root / "results" / "manifest.json").exists(),
        "export 包": [d.name for d in packages],
        "export 包内 submission_requirements.md": any(
            (d / "submission_requirements.md").exists() for d in packages),
        "export 包内上传清单": any((d / "UPLOAD.md").exists() for d in packages),
        "export 包内格式 txt": len(fmt),
        "references/notes 篇数": notes,
        "review/ 文件": review_files,
    }


def _fmt(value) -> str:
    if isinstance(value, bool):
        return "有" if value else "无"
    if isinstance(value, list):
        return "、".join(value) if value else "无"
    if isinstance(value, tuple):
        return f"{value[0]} py / {value[1]} R"
    return str(value)


def _diff_rows(probe_a: dict, probe_b: dict) -> list[dict]:
    rows = []
    for key in probe_a:  # 两个探测函数共用同一组键
        va, vb = probe_a[key], probe_b[key]
        rows.append({"item": key, "a": _fmt(va), "b": _fmt(vb), "differ": va != vb})
    return rows


def _resolve_pair(names: list[str]) -> tuple[Path, Path]:
    workspace_root = None
    if len(names) >= 2:
        _, a = _resolve_workspace_project(names[0])
        _, b = _resolve_workspace_project(names[1])
        return a, b
    # 未给名：取工作区项目；正好两个才自动配对
    _, first = _resolve_workspace_project(names[0]) if names else (None, None)
    workspace_root = first.parent if first is not None else None
    if workspace_root is None:
        cwd = Path.cwd()
        for p in [cwd] + list(cwd.parents):
            if (p / "papergate").is_dir():
                workspace_root = p
                break
    if workspace_root is None:
        print("错误：未找到工作区根（含 papergate/ 目录）")
        sys.exit(1)
    projects = sorted(d for d in workspace_root.iterdir()
                      if d.is_dir() and (d / ".papergate_config").exists())
    if len(projects) != 2:
        print(f"错误：工作区有 {len(projects)} 个项目，无法自动配对")
        print("用法: papergate.py compare <项目A> <项目B>")
        sys.exit(1)
    return projects[0], projects[1]


def compare_cmd(args) -> None:
    """对比两个项目的骨架，只列差异，不判对错。"""
    if "-h" in args or "--help" in args:
        print("用法: papergate.py compare [<项目A> <项目B>] [--json]")
        print("  省略项目名且工作区正好两个项目时自动配对")
        print("  只读对比根目录、write/、scripts/、results/、export/、references/ 的骨架")
        return
    json_output = "--json" in args
    names = [a for a in args if not a.startswith("-")]
    a_root, b_root = _resolve_pair(names)

    def _label(root: Path) -> str:
        try:
            return load_config(root).get("project_name") or root.name
        except Exception:
            return root.name

    rows = _diff_rows(_probe(a_root), _probe(b_root))
    diffs = [r for r in rows if r["differ"]]

    if json_output:
        print(json.dumps({"a": {"name": _label(a_root), "path": str(a_root)},
                          "b": {"name": _label(b_root), "path": str(b_root)},
                          "rows": rows,
                          "differ_count": len(diffs)},
                         ensure_ascii=False, indent=2))
        return

    a_name, b_name = _label(a_root), _label(b_root)
    width = max(len(r["item"]) for r in rows) + 2
    print(f"\n骨架对比: {a_name}  vs  {b_name}")
    print(f"{'项':<{width}}{a_name[:24]:<26}{b_name[:24]}")
    print(f"{'-' * width}{'-' * 26}{'-' * 26}")
    for r in rows:
        mark = "  ≠" if r["differ"] else ""
        print(f"{r['item']:<{width}}{r['a'][:24]:<26}{r['b'][:24]:<26}{mark}")
    print()
    if diffs:
        print(f"共 {len(diffs)} 项不同。**不同不一定是错**：阶段与文种不同（学位论文无投稿系统、"
              f"中英文 CSL 各异）本就该不同；逐项判断是合理差异还是漏配。")
    else:
        print("骨架一致。")
