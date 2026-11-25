"""CLI 公共层：框架路径、版本、命令表、技能扫描与钩子安装。

入口 papergate.py 只做转发；各命令实现按域拆在 cmd_*.py，共用这里的路径与
技能发现（技能扫描的单一实现仍是 skill_loader.skill_roots）。
"""
from __future__ import annotations


import os
import subprocess
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = _SCRIPT_DIR / "tools"
TEMPLATE_DIR = _SCRIPT_DIR / "template"
VERSION_FILE = _SCRIPT_DIR / "VERSION"

sys.path.insert(0, str(TOOLS_DIR))
from lib_config import find_project_root, is_framework_root as _lib_is_framework_root  # noqa: E402
from skill_loader import load_skills, skill_roots  # noqa: E402


def get_version() -> str:
    """读取 VERSION 文件供 `-v` 展示。缺失则回退 unknown。

    关于这个版本号的定位（别再往它身上加承诺）：
      - VERSION **文件**是承重的——`tools/check.py:detect_framework_root` 用
        「同时含 tools/check.py 与 VERSION」判定框架根，删文件会废掉
        `check --framework` 的自动识别；数字内容本身不被任何逻辑消费。
      - 框架与项目同仓、无远端、无分发流程，**版本兼容性语义由 git 承担**
        （README §三「状态在文件里」）：要追溯「哪个框架版本跑了这次检查」，
        `git rev-parse HEAD` 是权威，比手写版本号精确。
      - 项目 tag 里的 `v<主>.<次>`（如 `<项目名>-v1.1-<目标>-submitted`）
        是另一回事：那是论文版本（v1.0 首投 / v1.1 返修重投），有语义且被
        `submission_tag` / `git_tag_naming` 等依赖，勿与框架版本混同。
    """
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip() or "unknown"
    except Exception:
        return "unknown"

INTERNAL_COMMAND_NAMES = (
    "init", "new", "remove", "status", "list",
    "compare", "record", "hooks", "wordcount", "skills",
)

COMMANDS = {
    "check": TOOLS_DIR / "check.py",
    "rename": TOOLS_DIR / "rename_notes.py",
    "diff": TOOLS_DIR / "diff_docx.py",
    "note": TOOLS_DIR / "note_section.py",
    "revision": TOOLS_DIR / "revision_new.py",
}

# 审查、文献等能力由 skills/ 提供，核心不保留对应命令；知网检索不附带。
# 技能契约见 skills/README.md。


def _skill_report():
    """技能目录的单一实现来自 skill_loader.skill_roots（与 check.py 共用）。"""
    return load_skills(skill_roots(find_project_root(Path.cwd())))


def _all_commands(report) -> dict[str, Path]:
    """核心命令 + 技能命令（技能不能覆盖核心命令）。"""
    commands = dict(COMMANDS)
    for name, command in report.commands().items():
        commands.setdefault(name, command.entry)
    return commands


# 技能状态钩子不得改写的字段：阶段状态机归核心，技能只补
# 「这个阶段里进行到哪了」（第几轮、完成几个模块、差什么）以及它自己的附加信息。
_STATUS_PROTECTED_KEYS = ("stage",)


def is_framework_root(path: Path) -> bool:
    """该目录是不是框架仓库根（VERSION + tools/check.py 同时在）。

    判据的单一实现在 `lib_config.is_framework_root`；这里保留同名导出，
    供 cmd_hooks 等既有调用方从本模块取（不构造检查上下文）。
    """
    return _lib_is_framework_root(path)


def _install_hooks(project_path: Path) -> str | None:
    """在项目仓库启用共享 git 钩子（core.hooksPath → 框架 tools/git-hooks/）。

    路径取自 .papergate_config [papergate] path（与框架引用同一假设），相对**仓库根**解析
    （git 运行钩子时 cwd 为仓库根，见下方实测注释），框架更新钩子即自动生效。
    返回错误信息（成功返回 None）。
    """
    import configparser
    cfg_path = project_path / ".papergate_config"
    if cfg_path.exists():
        cfg = configparser.ConfigParser()
        cfg.read(cfg_path, encoding="utf-8")
        kit_dir = (project_path / cfg.get("papergate", "path", fallback="../papergate")).resolve()
    elif is_framework_root(project_path):
        # 框架仓库自身没有 .papergate_config（它的提交也要过同一套格式校验）
        kit_dir = project_path.resolve()
    else:
        return "未找到 .papergate_config（当前目录不是 PaperGate 项目）"
    repo_root = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=str(project_path),
                               capture_output=True, text=True).stdout.strip()
    if not repo_root:
        return "当前目录不是 git 仓库"
    hooks_abs = (kit_dir / "tools" / "git-hooks").resolve()
    if not hooks_abs.is_dir():
        return f"框架钩子目录不存在: {hooks_abs}"
    # git 在钩子运行时 cwd 为仓库根，相对 hooksPath 按仓库根解析（实测确认，非 .git 目录）
    rel = os.path.relpath(hooks_abs, repo_root)
    subprocess.run(["git", "config", "core.hooksPath", rel], cwd=str(project_path), check=True)
    return None
