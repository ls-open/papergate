#!/usr/bin/env python3
"""PaperGate 统一入口：命令转发到 tools/ 脚本、cmd_* 模块与 skills/ 技能。

命令实现按域拆在 tools/cmd_*.py；本文件只保留命令表、参数分派与技能转发。
"""
from __future__ import annotations  # noqa: E402

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path  # noqa: E402

# 先把 tools/ 放上 sys.path，cmd_common / lib_* 才能按契约静态导入
_SCRIPT_DIR = Path(__file__).resolve().parent
TOOLS_DIR = _SCRIPT_DIR / "tools"
sys.path.insert(0, str(TOOLS_DIR))

from cmd_common import (  # noqa: E402
    COMMANDS,
    INTERNAL_COMMAND_NAMES,
    TEMPLATE_DIR,
    _all_commands,
    _install_hooks,
    _skill_report,
    get_version,
)
from lib_config import find_project_root, run_git  # noqa: E402
from cmd_compare import compare_cmd  # noqa: E402
from cmd_hooks import hooks_cmd  # noqa: E402
from cmd_project import list_projects, remove_cmd  # noqa: E402
from cmd_record import record_cmd  # noqa: E402
from cmd_skills import skills_cmd  # noqa: E402
from cmd_status import show_status, wordcount  # noqa: E402
from cmd_status import _apply_skill_status as _cmd_apply_skill_status  # noqa: E402
from lib_log import configure_logging  # noqa: F401, E402


def _framework_relpath(project_path: Path) -> str:
    """框架相对项目的位置，写进 .papergate_config 的 `[papergate] path`。

    按实际相对位置算，不假定项目与 papergate/ 平级：模板写死 `../papergate` 只在平级时
    成立，项目放深一层（papers/2026/x）就会找不到框架，而失败现象是「配置读取回退到
    默认值」这类沉默错误。无共同祖先时（跨盘 / 框架经符号链接指向别处）相对路径会绕
    一大圈且不可移植 → 直接写绝对路径（`lib_config` 与 `_install_hooks` 都按
    `project_root / path` 拼接，绝对路径同样成立）。
    """
    try:
        shared = os.path.commonpath([str(_SCRIPT_DIR), str(project_path)])
    except ValueError:
        shared = os.path.abspath(os.sep)
    if shared == os.path.abspath(os.sep):
        return str(_SCRIPT_DIR)
    return os.path.relpath(_SCRIPT_DIR, project_path).replace(os.sep, "/")

def _init_workspace(workspace_root: Path, quiet: bool = False,
                    framework_from_ws: str | None = None,
                    framework_from_project: str | None = None) -> None:
    """初始化工作区：根 AGENTS.md + .gitignore + git 仓库。"""
    framework_from_ws = framework_from_ws or _SCRIPT_DIR.name
    framework_from_project = framework_from_project or f"../{framework_from_ws}"
    agents_path = workspace_root / "AGENTS.md"
    if not agents_path.exists():
        template = (TEMPLATE_DIR / "AGENTS.md").read_text(encoding="utf-8")
        template = template.replace("__PAPERGATE_DIR__", framework_from_ws)
        template = template.replace("__PAPERGATE_CMD__",
                                    f"python3 {framework_from_ws}/papergate.py")
        template = template.replace("__PAPERGATE_PROJECT_CMD__",
                                    f"python3 {framework_from_project}")
        agents_path.write_text(template, encoding="utf-8")
        if not quiet:
            print(f" ✓ 已生成 {agents_path}")

    gitignore_path = workspace_root / ".gitignore"
    marker = "# PaperGate workspace"
    block = f"{marker}\n{framework_from_ws}/\ntmp/\n.env\n"
    if gitignore_path.exists():
        current = gitignore_path.read_text(encoding="utf-8")
        if marker not in current:
            gitignore_path.write_text(current.rstrip() + "\n\n" + block, encoding="utf-8")
    else:
        gitignore_path.write_text(block, encoding="utf-8")

    inside_git = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"], cwd=str(workspace_root),
        capture_output=True, text=True,
    ).stdout.strip() == "true"
    if not inside_git:
        result = subprocess.run(["git", "init"], cwd=str(workspace_root),
                                capture_output=True, text=True)
        if result.returncode != 0:
            print(f" ⚠ git init 失败: {result.stderr.strip() or result.stdout.strip()}")
        elif not quiet:
            print(" ✓ 已初始化工作区 git 仓库")

def init_cmd() -> None:
    """在工作区根初始化 PaperGate。"""
    workspace_root = Path.cwd().resolve()
    expected = _SCRIPT_DIR.parent.resolve()
    if workspace_root != expected:
        print(f"错误：请在框架的上一级目录运行 init（当前 {workspace_root}，预期 {expected}）")
        sys.exit(1)
    print(f"初始化工作区: {workspace_root}")
    _init_workspace(workspace_root)
    print()
    print("下一步:")
    print(f"  python3 {_SCRIPT_DIR.name}/papergate.py new <项目名>")
    print(f"  cd <项目名> && python3 ../{_SCRIPT_DIR.name}/papergate.py status")

def create_new_project(name: str, no_data: bool = False):
    """从模板创建新项目目录。"""
    if name in ("--help", "-h"):
        print("用法: papergate new <项目名> [--no-data]")
        print("在项目目录创建新论文项目（模板复制 + 配置 + git 集成 + 自检）")
        print("选项: --no-data  纯写作/理论项目，不创建 data/processed/scripts 并关闭数据检查")
        sys.exit(0)
    if not name:
        print("错误：缺少项目名。用法: papergate new <项目名> [--no-data]")
        sys.exit(1)

    # 支持绝对/相对路径（含 / 的视为路径），取 basename 作为项目名
    if "/" in name or name.startswith("."):
        project_path = Path(name).resolve()
        base_name = project_path.name
    else:
        base_name = name
        cwd = Path.cwd()
        project_path = cwd / name

    # 项目名校验 — 拒绝会破坏路径/INI 的字符
    if not re.fullmatch(r"[\w\u4e00-\u9fff-]+", base_name):
        print(f"错误：项目名 '{base_name}' 含非法字符。只允许字母、数字、下划线、连字符、中文。")
        sys.exit(1)
    if base_name in ("papergate", "."):
        print(f"错误：项目名不能为 '{base_name}'（与框架冲突）。")
        sys.exit(1)
    # 拒绝在 papergate/ 框架目录内部创建项目
    # 判据用**解析后的目标路径**（而非 cwd）：`papergate new papergate/foo` 这类路径
    # 形态入参走到这里时 cwd 可能仍在工作区根，只查 cwd 会漏放。
    target_path = project_path.resolve()
    if target_path == _SCRIPT_DIR or _SCRIPT_DIR in target_path.parents:
        print("错误：不能在 papergate/ 框架目录内部创建项目。请切换到工作区根目录。")
        sys.exit(1)
    if project_path.exists():
        print(f"错误：目录已存在: {project_path}")
        sys.exit(1)

    # 工作区根 = 项目所在目录；框架位置按实际相对路径写进 AGENTS.md
    workspace_root = project_path.parent.resolve()
    framework_from_ws = None
    for child in workspace_root.iterdir():
        try:
            if child.is_dir() and child.resolve() == _SCRIPT_DIR.resolve():
                framework_from_ws = child.name
                break
        except OSError:
            continue
    if framework_from_ws is None:
        framework_from_ws = os.path.relpath(_SCRIPT_DIR, workspace_root).replace(os.sep, "/")
    framework_from_project = _framework_relpath(project_path)
    _init_workspace(
        workspace_root, quiet=True,
        framework_from_ws=framework_from_ws,
        framework_from_project=framework_from_project,
    )

    # 1. 复制模板（含全部目录和文件；AGENTS.md 只放工作区根一份）
    print(f"创建项目: {project_path}")
    shutil.copytree(TEMPLATE_DIR, project_path,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc', 'AGENTS.md'))

    # 单工作区形态：项目纳入工作区仓库，不独立 git init（避免嵌套仓库）
    in_existing_repo = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"], cwd=str(workspace_root),
        capture_output=True, text=True,
    ).stdout.strip() == "true"

    # 2. 写 .papergate_config：项目名占位符 + 框架相对路径
    cfg_path = project_path / ".papergate_config"
    cfg_content = cfg_path.read_text(encoding="utf-8")
    # 用 base_name（非入参 name）替换：路径形态入参（如 /abs/proj）会把绝对路径
    # 整条写进 [project] name，破坏 list/status 的项目名显示。
    cfg_content = cfg_content.replace("__PROJECT_NAME__", base_name)
    # 框架路径按**实际相对位置**算（见 _framework_relpath）。
    kit_rel = _framework_relpath(project_path)
    cfg_content = cfg_content.replace("path = ../papergate", f"path = {kit_rel}")
    if no_data:
        for sub in ("data", "processed", "scripts"):
            shutil.rmtree(project_path / sub, ignore_errors=True)
        cfg_content = cfg_content.replace("has_data = true", "has_data = false")
        cfg_content = cfg_content.replace("has_scripts = true", "has_scripts = false")
    cfg_path.write_text(cfg_content, encoding="utf-8")

    # references.bib 由 Git 纳入版本控制跟踪保护，无需施加单机物理锁

    # 3. git 集成

    if in_existing_repo:
        print(" 工作区是 git 仓库，新项目纳入现有仓库，不独立 git init")
        staged = subprocess.run(
            ["git", "add", project_path.name], cwd=str(workspace_root),
            capture_output=True, text=True,
        )
        if staged.returncode == 0:
            print(" ✓ 项目文件已暂存（git commit 提交）")
        else:
            print(f" ⚠ git add 失败: {staged.stderr.strip() or staged.stdout.strip()}")
        print(" 提示：提交时 git add <项目名>/ && git commit")
        # 单仓库形态：确保仓库根已启用共享钩子（全新工作区根 hooksPath 为空，
        # 不装则提交全程无校验——在项目目录执行 _install_hooks 会写到仓库根 .git，天然全局生效）
        root_hooks = subprocess.run(
            ["git", "config", "--get", "core.hooksPath"], cwd=str(project_path),
            capture_output=True, text=True,
        ).stdout.strip()
        if not root_hooks:
            err = _install_hooks(project_path)
            if err:
                print(f" ⚠ 钩子启用失败: {err}（可稍后运行 `python3 ../papergate/papergate.py hooks install`）")
            else:
                print(" ✓ 仓库根共享钩子已启用（提交格式校验 + 测试守卫）")
        else:
            print(f" ✓ 仓库根共享钩子已启用（core.hooksPath={root_hooks}）")
    else:
        print("初始化工作区 git 仓库...")
        for args, desc in [
            (["git", "init"], "git init"),
            (["git", "add", "."], "git add"),
            # 初始提交同样遵守提交规范，否则新项目第一次 check 就带一条格式 warning
            (["git", "commit", "-m", "[papergate] 配置/新增：项目初始化脚手架"], "git commit"),
        ]:
            r = subprocess.run(args, cwd=str(workspace_root), capture_output=True, text=True)
            if r.returncode != 0:
                print(f"⚠ {desc} 失败: {r.stderr.strip() or r.stdout.strip()}")
                if "commit" in desc:
                    print(" 提示：检查 git user.name / git user.email 是否配置")
                break

        # 4. git 钩子**不自动装**：这是用户自己的仓库，commit-msg 钩子会强制
        #    `[<应用标识>] 领域/类型：` 格式并引入 pre-push 跑测试；未经用户同意改写
        #    其仓库的提交行为不是脚手架该做的事。需要时显式启用（见下方提示）。
        print(" 提示：提交格式校验钩子未启用（可选）。启用后提交须符合 `[<应用标识>] <领域>/<类型>：<说明>`：")
        print(f"   cd {project_path.name} && python3 {kit_rel}/papergate.py hooks install")

    # 5. 验证（自检失败/超时都必须显式报出——静默通过会让"项目创建完成"成为假信号）
    self_check_failed = False
    print("运行体系自检...")
    try:
        result = subprocess.run(
            [sys.executable, str(TOOLS_DIR / "check.py")],
            cwd=str(project_path),
            capture_output=True,
            text=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        self_check_failed = True
        print(" ⚠ 自检超时（>60 秒）未完成——骨架已创建，请稍后手动运行 check 确认")
    else:
        print(result.stdout)
        if result.returncode != 0:
            self_check_failed = True
            # 新建的骨架自带模板占位符/空正文，报错属预期；关键是**别把它当成通过**
            print(f" ⚠ 自检未通过（退出码 {result.returncode}）——骨架已创建，"
                  "请按上面报告逐项处理（空骨架先报模板占位符、字数不足属预期，填入内容后即消），"
                  f"复验：`python3 {kit_rel}/papergate.py check`")
        if result.stderr.strip():
            print(f" ⚠ 自检 stderr:\n{result.stderr.strip()}")

    # 结论行不得与上面的告警相矛盾：自检未通过时只说"骨架已创建"
    headline = ("项目骨架已创建（自检未通过，见上方报告）" if self_check_failed
                else "项目创建完成")
    print(f"\n{headline}: {project_path}")
    print("下一步:")
    print(f" 1. cd {name}")
    print(" 2. 编辑 write/research-plan.md 填写研究问题和方法")
    print(" 3. 配置文献库（可选，需安装文献管理技能）：在 .papergate_config 的 [zotero] collection_key 填集合 Key；"
          "未安装技能时文献能力显示「未启用」，核心照常检查稿件契约")
    print(f" 4. 开始写作后运行: python3 {kit_rel}/papergate.py check --all")
    if not no_data:
        print(" 5. R 脚本说明：项目若不用 R 分析，可直接删除 scripts/config.R 模板（与 data-flow.md §R 路径定位规范无关后即可删，无须占位）")


def _apply_skill_status(project_root: Path, status_info: dict) -> dict:
    """入口包装：把技能扫描结果显式传入，测试替换入口的 `_skill_report` 仍生效。"""
    return _cmd_apply_skill_status(project_root, status_info, _skill_report())


def main():
    configure_logging() # 诊断日志走 stderr，不污染 stdout（check 的 JSON/报告通道）
    if len(sys.argv) >= 2 and sys.argv[1] in ("-v", "--version"):
        print(f"PaperGate {get_version()}")
        sys.exit(0)

    incomplete = _kit_incomplete()
    if incomplete:
        print(f"错误：{incomplete}", file=sys.stderr)
        sys.exit(1)

    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print("PaperGate 统一入口 — 项目管理、核心技能与工具调度")
        print()
        print("用法:")
        print("  python3 papergate.py <命令> [参数...]")
        print()
        print("项目管理:")
        print(f"  {'init':22s} 初始化工作区（根 AGENTS.md + .gitignore + git）")
        print(f"  {'new <项目名>':22s} 从模板创建新项目（工作区 git + 自检 + 钩子）")
        print(f"  {'remove <项目名>':22s} 删除项目（默认干跑；--apply 执行）")
        print(f"  {'status [--json]':22s} 查看当前项目状态（阶段/git/文献/论文/check）")
        print(f"  {'list [--json]':22s} 列出工作区所有项目")
        print(f"  {'compare [A] [B]':22s} 对比两个项目的骨架（只列差异，不判对错）")
        print(f"  {'hooks install/status':22s} 启用/查看共享 git 钩子（格式校验/暂存区门卫/测试守卫，项目目录内运行）")
        print(f"  {'wordcount [--json]':22s} 统计论文正文词数")
        print(f"  {'record [--all|产物]':22s} 留档分析产物与环境档案（定稿备查，豁免过期告警）")
        print()
        print("技能 (skills/):")
        skill_report = _skill_report()
        if skill_report.skills:
            for skill in skill_report.skills:
                print(f"  {skill.name:22s} {skill.description}")
        else:
            print("  （未安装技能）")
        print(f"  {'skills':22s} 列出已安装技能、能力与命令")
        print()
        print("辅助工具:")
        for cmd in ("check", "note", "diff", "rename", "revision"):
            if cmd in COMMANDS:
                path = COMMANDS[cmd]
                text = path.read_text(encoding="utf-8")
                doc = text.split('"""')[1].strip().split("\n")[0] if '"""' in text else ""
                print(f"  {cmd:22s} {doc}")
        print()
        print("示例:")
        print("  papergate.py status                       # 查看当前项目状态")
        print("  papergate.py check --all                  # 运行全量自检")
        print("  papergate.py record --all                 # 留档当前分析结果与环境档案")
        print("  papergate.py export paper.md -o jms.docx  # 导出 Word")
        sys.exit(0)

    cmd = sys.argv[1]

    # 技能发现：列已安装技能 / 看某个技能怎么用
    if cmd == "skills":
        skills_cmd(sys.argv[2:])
        return

    # 内部命令：本地处理，不转发
    if cmd == "init":
        init_cmd()
        return
    if cmd == "new":
        new_args = sys.argv[2:]
        no_data = "--no-data" in new_args
        pos = [a for a in new_args if a != "--no-data"]
        create_new_project(pos[0] if pos else "", no_data=no_data)
        return
    if cmd == "status":
        if "-h" in sys.argv or "--help" in sys.argv:
            print("用法: papergate status [--json]")
            print("显示项目状态（阶段/状态/数据/检查错误/标签）")
            sys.exit(0)
        # 支持 papergate.py status --json（AI 友好的机器可读输出）
        json_output = "--json" in sys.argv
        show_status(json_output=json_output)
        return
    if cmd == "list":
        if "-h" in sys.argv or "--help" in sys.argv:
            print("用法: papergate list [--json]")
            print("列出工作区所有项目与阶段")
            sys.exit(0)
        json_output = "--json" in sys.argv
        list_projects(json_output=json_output)
        return
    if cmd == "compare":
        compare_cmd(sys.argv[2:])
        return
    if cmd == "record":
        record_cmd(sys.argv[2:])
        return
    if cmd == "hooks":
        hooks_cmd(sys.argv[2:])
        return
    if cmd == "remove":
        remove_cmd(sys.argv[2:])
        return
    if cmd == "wordcount":
        if "-h" in sys.argv or "--help" in sys.argv:
            print("用法: papergate wordcount [--json]")
            print("统计论文正文词数（项目根同 status/list/check：向上查找 .papergate_config，子目录内可运行）")
            sys.exit(0)
        json_output = "--json" in sys.argv
        # 项目根口径与 status/list/check 统一（find_project_root）：用 cwd 会在子目录内误报"未找到"
        project_root = find_project_root(Path.cwd())
        if project_root is None:
            print("错误：当前目录不在任何 PaperGate 项目内（未找到 .papergate_config）")
            sys.exit(1)
        wordcount(project_root, json_output=json_output)
        return
    commands = _all_commands(_skill_report())
    if cmd not in commands:
        print(f"错误：未知命令 '{cmd}'")
        print(f"可用命令: {', '.join(INTERNAL_COMMAND_NAMES)}, "
              f"{', '.join(sorted(commands.keys()))}")
        sys.exit(1)

    target = commands[cmd]
    if not target.exists():
        print(f"错误：工具脚本不存在: {target}")
        sys.exit(1)

    # 转发到对应工具脚本（传入剩余参数）。
    # 带上 PYTHONPATH=tools/：技能脚本要按契约 `from skill_api import ...` 取核心能力，
    # 而 execv 起的是新进程，不会继承当前 sys.path。
    env = dict(os.environ)
    tools_dir = str(TOOLS_DIR)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = f"{tools_dir}{os.pathsep}{existing}" if existing else tools_dir

    # 外挂技能的文件兜底：技能可能不知道我们的目录规则（第三方技能更是如此）。
    # 调用前给它一个明确的落点，调用后对比 git 状态，把「新增但不在声明区」的文件列出来。
    # 不自动搬动——挪走技能运行必需的文件会制造更难查的问题。
    project_root = find_project_root(Path.cwd())
    is_skill_cmd = cmd not in COMMANDS
    skill_spec = _skill_for_command(cmd) if is_skill_cmd else None
    # 声明区与默认落点都按**提供命令的技能**取名：命令名（export）与技能名
    # （md-to-word-academic）不一定相同，按命令名查会漏掉 writes 声明。
    skill_name = skill_spec.name if skill_spec is not None else cmd
    if project_root is not None:
        env["PAPERGATE_PROJECT_ROOT"] = str(project_root)
        env["PAPERGATE_SKILL_OUT"] = str(project_root / "tmp" / "skills" / skill_name)
    before = _git_changed_paths(project_root) if (is_skill_cmd and project_root) else set()
    proc = subprocess.run([sys.executable, str(target)] + sys.argv[2:], env=env)
    if is_skill_cmd and project_root is not None:
        _report_undeclared_skill_output(project_root, cmd, before)
    sys.exit(proc.returncode)


def _skill_for_command(cmd: str):
    """执行某命令的技能（按 manifest.commands 反查，不假定命令名 == 技能名）。"""
    try:
        for spec in _skill_report().skills:
            if any(c.name == cmd for c in getattr(spec, "commands", ())):
                return spec
    except Exception:
        return None
    return None


def _git_status_z(project_root: Path) -> str | None:
    """原样返回 `git status --porcelain -z` 的 stdout（非 git 项目返回 None）。

    不能借 `run_git`：它会对 stdout 做 `.strip()`，把首行状态里的前导空格
    （` M path` 的 X 列）吃掉，后续按 `XY path` 解析就会少切一个字符
    （`icv-…` → `cv-…`）。
    """
    try:
        res = subprocess.run(
            ["git", "status", "--porcelain", "-z", "--untracked-files=all"],
            cwd=str(project_root), capture_output=True, text=True,
        )
    except OSError:
        return None
    return res.stdout if res.returncode == 0 else None


def _git_repo_prefix(project_root: Path) -> str:
    """项目根相对 git 仓库根的路径前缀（带尾斜杠；根即仓库时为空串）。

    `git status` 的路径是**仓库根相对**的。工作区里项目是仓库的子目录时，
    路径形如 `icv-sentiment-analysis/export/…`；直接拿它和 manifest 的
    `export/` 比前缀，会把项目内的合法产出误判成越界。
    """
    top = run_git(project_root, ["rev-parse", "--show-toplevel"])
    if not top:
        return ""
    try:
        rel = project_root.resolve().relative_to(Path(top).resolve()).as_posix()
    except ValueError:
        return ""
    return "" if rel in ("", ".") else rel + "/"


def _git_changed_paths(project_root: Path) -> set[str]:
    """`git status --porcelain -z` 里出现的工作区路径集合（项目根相对；非 git 返回空集）。

    `-z` 下每条记录以 NUL 分隔：普通项是 `XY <path>`；重命名/复制项是
    `XY <new>\0<old>`——第二段**不带状态前缀**，必须原样取。逐段切前 3 个字符会把
    旧路径截成残片（`old/path.md` → `pth.md`），进而误报成「技能写出的越界文件」。
    """
    out = _git_status_z(project_root)
    if not out:
        return set()
    prefix = _git_repo_prefix(project_root)

    def rel(path: str) -> str:
        return path[len(prefix):] if prefix and path.startswith(prefix) else path

    paths: set[str] = set()
    items = out.split("\0")
    i = 0
    while i < len(items):
        item = items[i]
        if len(item) <= 3:
            i += 1
            continue
        status, path = item[:2], item[3:]
        paths.add(rel(path))
        # 重命名（R）/ 复制（C）会紧跟一段不带前缀的旧路径。
        if "R" in status or "C" in status:
            i += 1
            if i < len(items) and items[i]:
                paths.add(rel(items[i]))
        i += 1
    return paths


def _report_undeclared_skill_output(project_root: Path, cmd: str, before: set[str]) -> None:
    """技能运行后，列出新增/改动但不在其 writes 声明区内的文件。

    这是「取能力、不取文件规则」的兜底：第三方技能不会按我们的目录契约写文件，
    框架改不了它，只能在事后把越界物摆到台面上。只提示，不移动、不改退出码。
    """
    after = _git_changed_paths(project_root)
    changed = after - before
    if not changed:
        return
    spec = _skill_for_command(cmd)
    writes: tuple[str, ...] = spec.writes if spec is not None else ()
    skill_name = spec.name if spec is not None else cmd
    undeclared = [p for p in sorted(changed)
                  if not any(p == w.rstrip("/") or p.startswith(w) for w in writes)]
    if not undeclared:
        return
    print("提示：以下文件由技能写出，但不在其声明的产物区内：", file=sys.stderr)
    for p in undeclared:
        print(f"  - {p}", file=sys.stderr)
    print(f"  技能的默认落点是 tmp/skills/{skill_name}/；属项目物证请显式提升到契约目录，"
          f"属中间物请移入该目录或删除。", file=sys.stderr)


def _kit_incomplete() -> str | None:
    """框架数据目录是否齐全。

    本框架不是库：standards/template/skills/tools 是**数据**，按 `__file__` 相对定位。
    `pip install .`（非 editable）只装 `papergate.py` 一个模块，数据不会跟着走，
    第一条命令就会死在 FileNotFoundError 上。这里给出可执行的提示。
    """
    missing = [n for n in ("standards", "template", "tools", "skills")
               if not (_SCRIPT_DIR / n).is_dir()]
    if not missing:
        return None
    # 只在「装进 site-packages」这一种情况下报：测试会刻意构造只含 papergate.py 的
    # 模拟框架目录来验路径守卫，那种目录不该被这条拦下。
    in_site = any(p in _SCRIPT_DIR.parts for p in ("site-packages", "dist-packages"))
    if not in_site:
        return None
    return (f"框架数据目录缺失: {', '.join(missing)}（{_SCRIPT_DIR}）\n"
            "这通常意味着装成了非 editable 包。框架按源码树工作，请改用\n"
            "  pip install -e .\n"
            "或直接 clone 仓库使用（见 README「安装」）。")


if __name__ == "__main__":
    main()
