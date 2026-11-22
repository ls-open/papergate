#!/usr/bin/env python3
"""管线产出登记（自动写 results/manifest.json）。

用法（分析脚本规范，见 papergate/standards/writing/data-flow.md §1.3）：

    from pipe_meta import finalize_manifest

    OUTPUTS = [RESULTS / "regression_results.csv"]   # 本脚本产出的文件（声明一次）
    INPUTS = [PROCESSED_DIR / "dataset.csv"]         # 输入依赖（可选，声明一次）

    # ... 分析逻辑 ...
    finalize_manifest(OUTPUTS, inputs=INPUTS, params={"model": "..."})

自动登记内容（无需手动填写）：
  - 脚本路径与依赖指纹（管线脚本本身）
  - 输入依赖的指纹（inputs 声明一次，之后每次运行自动刷新）
  - 运行时间（UTC ISO）、项目 git commit
  - 环境指纹（env 字段：locale / runtime / 平台 / 关键包版本，见 _env_fingerprint）
  - 参数（params 原样写入）

检查项 results_manifest 据此检测"管线过期"：任一依赖在登记后发生**内容**变更，
即提示该结果由旧管线产出、需重跑。登记由脚本每次运行自动完成，不依赖人工记忆。

产物分两级（kind，见 data-flow.md §1.3）：
  - analysis（默认）：可重跑分析产出，登记脚本/输入/环境锁 deps，检测端据此判过期
  - snapshot：一次性定稿的事实（采集原始数据、静态清单），不登记 deps——
    采集依赖网络/网站结构，不可复现，永不触发"重跑"提示；只记产出与采集时间

采集脚本（collect_*）结尾调用：

    from pipe_meta import finalize_snapshot
    finalize_snapshot(OUTPUTS, params={"collected_at": "2026-08-09"})

**快照定稿即入库（硬规则）**：finalize_snapshot 登记后应立即把 data/ 提交入库
（防篡改由 Git 版本控制 + manifest 登记承担，不靠文件锁）。重跑 collect 是显式决策：
重跑后重新登记并提交，旧版本随时可从 Git 取回。

R 等非 Python 管线脚本可在结尾调用同一登记的 CLI 入口：

    python3 scripts/pipe_meta.py --script scripts/model.R \\
        --outputs results/out.txt --inputs processed/data.csv
    python3 scripts/pipe_meta.py --script scripts/collect_x.py --kind snapshot \\
        --outputs data/raw.csv
"""

import json
import locale
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def _file_digest(path: Path, chunk: int = 1 << 20) -> str:
    """文件内容 sha256（分块读）。与 tools/lib_common.py 的 file_digest 对齐。

    用于变更指纹的权威判定：git checkout/restore 等只触碰 mtime 不改内容，
    纯 mtime 指纹会误报"变更"；内容 hash 只随实际内容变化。
    """
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def _stat_sig(path: Path) -> dict:
    """文件变更指纹：mtime + size（json 可序列化，快速短路键）+ 内容 sha256（权威判定）。

    校验端先以 size+mtime 快速判定"未变"（不读内容），疑似变更时再以 hash
    裁决，区分"内容真变"与"仅 mtime 被 git 触碰"；旧登记（无 hash 字段）回退
    mtime+size 语义，下次重跑自动升级为带 hash 的新格式。
    """
    st = path.stat()
    return {"mtime": st.st_mtime, "size": st.st_size, "hash": _file_digest(path)}


def _git_head(project_root: Path):
    """取项目当前 commit（失败时返回 None，不阻断登记）。"""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(project_root),
            capture_output=True,
            text=True,
            timeout=5,
        )
        return out.stdout.strip() or None
    except Exception:
        return None


def _resolve(project_root: Path, p) -> Path:
    path = Path(p)
    return path if path.is_absolute() else project_root / path


def _env_fingerprint(project_root: Path, producer_is_r: bool = False) -> dict:
    """环境指纹：locale + runtime + 平台 + 关键包版本。

    这是**诊断**信息，不是门禁输入：results_manifest 检查按产出脚本语言只判对应的那个
    locale 键（.py → `lc_collate`；.R → `r_lc_collate`），其余字段供人工溯源
    （版本差异本身不告警——噪音大于信号）。

    为什么要看 locale：它是隐式进程级设置，输入文件一字未改，排序规则变了结果就变，
    且任何基于文件哈希/长度的检查都发现不了（2026-09 实战事故，见 data-flow.md §1.6）。

    **producer_is_r 的用意**：R 脚本经 system2 调用本 CLI 登记，此时**本进程不是产出
    数据的那一个**——它没 import config、locale 是环境默认值，记成 `lc_collate` 会被
    误判为漂移。故 R 产出时把本进程的 locale 记为 `lc_collate_registrar`（不参与判定），
    真正参与判定的是 config.R 写下的 `r_lc_collate`。

    R 侧指纹由 scripts/config.R 的 write_env_r() 写入 results/diagnostics/env_r.json，
    此处读入并以 r_ 前缀并入。
    """
    import platform as _platform

    def _pkg(name):
        try:
            import importlib.metadata as _md
            return _md.version(name)
        except Exception:
            return None

    here_lc = locale.setlocale(locale.LC_COLLATE)
    env = {
        "lc_collate_registrar" if producer_is_r else "lc_collate": here_lc,
        "lc_numeric": locale.setlocale(locale.LC_NUMERIC),
        "python": _platform.python_version(),
        "platform": _platform.platform(),
    }
    for p in ("numpy", "pandas", "scipy", "statsmodels"):
        v = _pkg(p)
        if v:
            env[f"pkg_{p}"] = v

    r_json = project_root / "results" / "diagnostics" / "env_r.json"
    if r_json.exists():
        try:
            r_env = json.loads(r_json.read_text(encoding="utf-8"))
            if isinstance(r_env, dict):
                env.update({f"r_{k}": v for k, v in r_env.items()})
        except (OSError, ValueError):
            pass
    return env


def finalize_manifest(outputs, inputs=None, params=None, project_root=None, script=None,
                      kind="analysis"):
    """登记本次分析产出到 results/manifest.json。

    Args:
        outputs: 本脚本产出的文件（Path/str 列表，相对 project_root 或绝对路径）
        inputs: 输入依赖文件（可选，Path/str 列表；kind=snapshot 时忽略）
        params: 关键参数字典（可选，原样写入，如 {"k": 10, "bootstrap": 1000}）
        project_root: 项目根目录（默认取当前工作目录）
        script: 产出脚本路径（可选；默认取调用进程的 argv[0]，
                供 R 等脚本经 CLI 登记时显式指定，避免登记到 CLI 自身）
        kind: 产物类型 "analysis"（默认，可重跑，登记 deps 判过期）或
              "snapshot"（一次性定稿事实，如采集原始数据；不登记 deps，
              永不触发重跑提示，只记产出与登记时间）

    Returns:
        manifest 文件路径
    """
    if kind not in ("analysis", "snapshot"):
        raise ValueError(f"kind 必须是 'analysis' 或 'snapshot'，得到 {kind!r}")

    project_root = Path(project_root or os.getcwd()).resolve()
    results_dir = project_root / "results"
    results_dir.mkdir(parents=True, exist_ok=True)

    if script is not None:
        script_path = Path(script).resolve()
    else:
        script_path = Path(sys.argv[0]).resolve() if sys.argv and sys.argv[0] else None
    deps = {}
    env = None
    if kind == "analysis":
        if script_path and script_path.exists():
            rel = str(script_path.relative_to(project_root)) if script_path.is_relative_to(project_root) else None
            if rel:
                deps[rel] = _stat_sig(script_path)
        for p in inputs or []:
            pp = _resolve(project_root, p)
            if pp.exists():
                rel = str(pp.relative_to(project_root)) if pp.is_relative_to(project_root) else None
                if rel:
                    deps[rel] = _stat_sig(pp)
        env = _env_fingerprint(project_root, producer_is_r=str(script_path or "").endswith(".R"))

    script_rel = None
    if script_path and script_path.is_relative_to(project_root):
        script_rel = str(script_path.relative_to(project_root))

    manifest_path = results_dir / "manifest.json"
    manifest = {}
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            manifest = {}
    manifest.setdefault("format", 1)
    manifest.setdefault("project", project_root.name)
    entries = manifest.setdefault("entries", {})

    git_head = _git_head(project_root)
    for out in outputs:
        op = _resolve(project_root, out)
        if not op.exists():
            continue
        rel = str(op.relative_to(project_root)) if op.is_relative_to(project_root) else None
        if not rel:
            continue
        entries[rel] = {
            "output": rel,
            "kind": kind,
            "script": script_rel,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "git_head": git_head,
            "deps": deps,
            "env": env,
            "params": params or {},
        }

    tmp = manifest_path.with_name(manifest_path.name + ".tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, manifest_path)
    return manifest_path


def finalize_snapshot(outputs, params=None, project_root=None, script=None):
    """登记一次性定稿的事实产出（采集原始数据等）到 results/manifest.json。

    与 finalize_manifest(kind="snapshot") 等价：不登记脚本/输入 deps，
    永不触发"重跑"提示。params 可携带来源/批次信息，如
    {"source": "dongchedi", "batch": "20260809"}。
    """
    return finalize_manifest(outputs, params=params, project_root=project_root,
                             script=script, kind="snapshot")


def _cli():
    """CLI 入口：供 R 等非 Python 管线脚本在结尾调用同一登记逻辑。"""
    import argparse

    ap = argparse.ArgumentParser(
        description="管线产出登记（results/manifest.json），供 R 等非 Python 管线脚本结尾调用")
    ap.add_argument("--script", required=True, help="产出脚本路径（相对项目根或绝对路径）")
    ap.add_argument("--outputs", nargs="+", required=True, help="本脚本产出的文件（相对项目根）")
    ap.add_argument("--inputs", nargs="*", default=None, help="输入依赖文件（相对项目根，仅 kind=analysis）")
    ap.add_argument("--kind", default="analysis", choices=["analysis", "snapshot"],
                    help="产物类型：analysis（可重跑，默认）或 snapshot（一次性定稿事实，如采集数据）")
    ap.add_argument("--project-root", default=".", help="项目根目录（默认当前工作目录）")
    args = ap.parse_args()
    if args.kind == "snapshot":
        # 走 finalize_snapshot 而非 finalize_manifest：两者登记的 kind 不同，
        # snapshot 不记 deps、永不触发"重跑"提示（见 data-flow §1.2）
        finalize_snapshot(args.outputs, project_root=args.project_root, script=args.script)
    else:
        finalize_manifest(args.outputs, inputs=args.inputs, project_root=args.project_root,
                          script=args.script, kind=args.kind)


if __name__ == "__main__":
    _cli()
