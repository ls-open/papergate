"""留档命令：把产物与当前脚本指纹对齐（不设永久豁免）。"""
from __future__ import annotations



import json
import os
import sys
from pathlib import Path

import lib_manifest
from lib_config import (
    find_project_root,
)


def record_cmd(args: list[str]):
    """把产物与当前脚本指纹对齐（确认"未重跑也一致"），不设永久豁免。"""
    if "-h" in args or "--help" in args:
        print("用法: papergate record [产物相对路径 ... | --all]")
        print("把指定产出的依赖指纹对齐到当前脚本，供代码仅注释/格式变动时消除过期虚警；")
        print("确认之后脚本若再改动，过期检测照常告警（留档不是静音开关）。")
        sys.exit(0)

    project_root = find_project_root(Path.cwd())
    if project_root is None:
        print("错误：当前目录不在任何 PaperGate 项目内（未找到 .papergate_config）")
        sys.exit(1)

    manifest_path = project_root / "results" / "manifest.json"
    if not manifest_path.exists():
        print("错误：results/manifest.json 不存在，无可留档产出。")
        sys.exit(1)

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"错误：无法读取 results/manifest.json: {e}")
        sys.exit(1)

    entries = manifest.get("entries") or {}
    if not entries:
        print("提示：manifest 中无任何登记条目。")
        return

    # 支持一次留档多个产物：早期版本只取 args[0]，多传的参数被静默丢弃，
    # 曾导致"两件产物只登记了一件"且无人察觉（2026-11-14 实战事故）。
    targets = [a for a in args if a != "--all"]
    all_targets = (not targets) or ("--all" in args)
    norm_targets = set()
    for t in targets:
        nt = Path(t).as_posix()
        norm_targets.add(nt[2:] if nt.startswith("./") else nt)

    count = 0
    matched = set()

    def _targets_of(rel_out: str) -> set[str]:
        """manifest 条目能被哪些用户写法命中：全路径、文件名、路径后缀。

        后缀匹配是实战补丁：条目登记为 `results/diag/summary.csv`，用户只记得
        子目录里的 `diag/summary.csv`，原实现按「全路径或纯文件名」比对，两条都不中，
        于是「产物明明在 manifest 里」却被报成未找到。按 `/` 边界做后缀匹配既覆盖
        这种写法，又不会让 `summary.csv` 误伤 `model_summary.csv`（后者的分隔符是 `_`）。
        """
        names = {rel_out, Path(rel_out).name}
        parts = Path(rel_out).parts
        for i in range(1, len(parts)):
            names.add("/".join(parts[i:]))
        return names

    for rel_out, entry in entries.items():
        if not all_targets:
            hit = norm_targets & _targets_of(rel_out)
            if not hit:
                continue
            matched |= hit
        # 写动作收敛到 lib_manifest：与 pipe_meta 的条目结构同源
        lib_manifest.realign_entry(entry, project_root, rel_out)
        count += 1

    missing = sorted(norm_targets - matched)
    if missing:
        print(f"错误：manifest 中未找到匹配的产物条目 {', '.join(missing)}（未写入任何改动；"
              f"可用 --all 或产物相对路径/文件名指定）")
        sys.exit(1)

    tmp_manifest = manifest_path.with_name(manifest_path.name + ".tmp")
    tmp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_manifest, manifest_path)
    print(f"✓ 已留档 {count} 项分析产物（脚本指纹已对齐当前版本，脚本再改动仍会重新告警）。")
