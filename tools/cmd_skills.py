"""技能清单命令。"""
from __future__ import annotations

import json
import sys

from cmd_common import (
    _skill_report,
)


def skills_cmd(args: list[str]) -> None:
    """列出已安装技能，或显示某个技能的完整用法。"""
    if "-h" in args or "--help" in args:
        print("用法: papergate.py skills [<name>] [--json] [--full]")
        print("  无参数      列出已安装技能、能力与命令")
        print("  <name>      查看某个技能的用法（--full 打印完整 SKILL.md）")
        print("  --json      机器可读输出，供 Agent 消费")
        return
    json_output = "--json" in args
    full = "--full" in args
    names = [a for a in args if not a.startswith("-")]
    report = _skill_report()

    if json_output:
        payload = {
            "skills": [
                {
                    "name": s.name,
                    "version": s.version,
                    "source": s.source,
                    "description": s.description,
                    "path": str(s.skill_md),
                    "commands": [{"name": c.name, "help": c.help} for c in s.commands],
                    "checks": [{"name": c.name,
                                "stage": list(c.stage) if isinstance(c.stage, (tuple, list)) else c.stage,
                                "help": c.help} for c in s.checks],
                    "status_hook": s.status.function if s.status is not None else None,
                    "missing_requires": s.missing_requires(),
                    "writes": list(s.writes),
                    "config": {section: list(keys) for section, keys in s.config},
                    "framed": s.framed,
                }
                for s in report.skills
            ],
            "errors": report.errors,
            "conflicts": report.conflicts,
            "overridden": report.overridden,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    if names:
        spec = report.get(names[0])
        if spec is None:
            print(f"错误：未安装技能 '{names[0]}'")
            print("运行 `papergate.py skills` 查看已安装技能。")
            sys.exit(1)
        print(f"{spec.name} {spec.version} [{spec.source}]")
        print(spec.description)
        if spec.commands:
            print("命令:")
            for command in spec.commands:
                print(f"  {command.name:18s} {command.help}")
        if spec.checks:
            print("检查项:")
            for check_spec in spec.checks:
                stages = ("、".join(check_spec.stage) if isinstance(check_spec.stage, (tuple, list))
                          else check_spec.stage)
                print(f"  {check_spec.name:18s} [{stages}] {check_spec.help}".rstrip())
        if spec.status is not None:
            print(f"状态钩子: {spec.status.function}（补充阶段子状态）")
        if spec.config:
            print("消费的配置段:")
            for section, keys in spec.config:
                print(f"  [{section}] {', '.join(keys)}")
        missing = spec.missing_requires()
        if missing:
            print(f"缺少依赖: {', '.join(missing)}")
        print("可写路径:")
        for path in spec.writes:
            print(f"  {path}")
        print(f"完整说明: {spec.skill_md}")
        if full:
            print()
            print(spec.skill_md.read_text(encoding="utf-8"))
        return

    report.commands()
    report.checks()
    print(f"已安装技能（{len(report.skills)}）")
    for spec in report.skills:
        print(f"  {spec.name} {spec.version} [{spec.source}]")
        print(f"      {spec.description}")
        if spec.commands:
            print(f"      命令: {', '.join(c.name for c in spec.commands)}")
        if spec.checks:
            stages = {s for c in spec.checks
                      for s in ((c.stage,) if isinstance(c.stage, str) else c.stage)}
            print(f"      检查项: {len(spec.checks)} 项（覆盖 {', '.join(sorted(stages))}）")
        if spec.status is not None:
            print("      状态钩子: 补充阶段子状态")
        if spec.config:
            print(f"      配置段: {', '.join(section for section, _ in spec.config)}")
        if not spec.framed:
            print("      类型: 通用技能（只读 SKILL.md，未接入框架命令/检查）")
        missing = spec.missing_requires()
        if missing:
            print(f"      缺少依赖: {', '.join(missing)}")
        print(f"      可写: {', '.join(spec.writes)}")
        print(f"      说明: {spec.skill_md}")
    if report.errors:
        print()
        print("加载失败:")
        for error in report.errors:
            print(f"  - {error}")
    if report.overridden:
        print()
        print("同名覆盖:")
        for note in report.overridden:
            print(f"  - {note}")
    if report.conflicts:
        print()
        print("冲突（先加载者生效）：")
        for msg in report.conflicts:
            print(f"  ⚠ {msg}")
    print()
    print("技能位于 <框架>/skills/ 与 <项目>/skills/；用 `papergate.py skills <name>` 查看用法。")
    print("接入新技能：把带 SKILL.md 的目录放进 skills/（或项目 skills/），再跑一次本命令。")


# ============================================================
# 内部命令：new / status / list / remove / hooks / wordcount
# ============================================================
