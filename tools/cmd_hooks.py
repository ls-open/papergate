"""git 钩子管理命令。"""
from __future__ import annotations

import os
import subprocess

import sys
from pathlib import Path

from cmd_common import (
    _install_hooks,
    is_framework_root,
)


def hooks_cmd(args):
    """管理共享 git 钩子（commit-msg 提交格式 / pre-commit 门卫+静态校验 / pre-push 测试守卫）。

    三个钩子各司其职（都在框架 tools/git-hooks/ 内，随框架更新自动生效）:
      commit-msg — 提交信息格式校验
      pre-commit — 暂存区门卫：大文件 / 密钥凭证 / merge conflict 标记；
                   暂存内容涉及框架代码时另跑 ruff + mypy（与 CI lint job 同命令）。
                   **不跑测试**（46s 不适合每次提交，pre-push 或手动跑）
      pre-push   — push 前跑全量 pytest，失败阻止 push

    子命令:
      install — 设置 core.hooksPath 指向框架 tools/git-hooks/（路径取自
                .papergate_config [papergate] path，相对仓库根解析；框架仓库自身没有
                .papergate_config，直接指向自己的 tools/git-hooks/）
      status  — 显示当前 hooksPath 与钩子状态

    用法（项目目录内）:
      python3 ../papergate/papergate.py hooks install
      python3 ../papergate/papergate.py hooks status
    """
    action = args[0] if args else "status"
    if action in ("-h", "--help"):
        print("用法: papergate hooks <install|status>")
        print("  install — 设置 core.hooksPath 指向框架 tools/git-hooks/")
        print("  status  — 显示当前 hooksPath 与钩子状态")
        print()
        print("框架提供的三个钩子（随框架更新自动生效，无需重装）:")
        print("  commit-msg — 提交信息格式校验")
        print("  pre-commit — 暂存区门卫：大文件 / 密钥凭证 / merge conflict 标记；框架代码改动另跑 ruff + mypy")
        print("  pre-push   — push 前跑全量 pytest，失败阻止 push")
        sys.exit(0)
    if action not in ("install", "status"):
        print(f"错误：未知 hooks 子命令 '{action}'（可用: install / status）")
        sys.exit(2)

    if action == "install":
        err = _install_hooks(Path.cwd())
        if err:
            print(f"错误：{err}")
            sys.exit(1)
        print(f" ✓ hooks 已启用: core.hooksPath = "
              f"{subprocess.run(['git', 'config', '--get', 'core.hooksPath'], cwd=str(Path.cwd()), capture_output=True, text=True).stdout.strip()}")
        print("   commit-msg（提交格式校验）/ pre-commit（门卫 + 框架代码 ruff/mypy）/ pre-push（测试守卫）自动生效；框架更新钩子无需重装")
        sys.exit(0)

    # status
    cfg_path = Path.cwd() / ".papergate_config"
    if not cfg_path.exists() and not is_framework_root(Path.cwd()):
        print("错误：当前目录不是 PaperGate 项目（未找到 .papergate_config）。请先 cd <项目> 再运行。")
        sys.exit(1)
    git_dir = subprocess.run(["git", "rev-parse", "--git-dir"], cwd=str(Path.cwd()),
                             capture_output=True, text=True).stdout.strip()
    git_dir_path = Path(git_dir) if os.path.isabs(git_dir) else (Path.cwd() / git_dir)
    cur = subprocess.run(["git", "config", "--get", "core.hooksPath"], cwd=str(Path.cwd()),
                         capture_output=True, text=True).stdout.strip()
    if not cur:
        print(" 未启用（core.hooksPath 未设置）——运行 `python3 ../papergate/papergate.py hooks install` 启用")
        sys.exit(0)
    # git 按工作区根解析相对 hooksPath（仓库内相对路径），不按 .git 目录解析
    resolved = (git_dir_path.parent.resolve() / cur).resolve()
    print(f" core.hooksPath = {cur}")
    print(f" 解析目标: {resolved}")
    print(" 钩子脚本:", "存在" if resolved.is_dir() else f"缺失（{resolved} 不是目录）")
    sys.exit(0)
