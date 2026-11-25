# PaperGate — framework 阶段专属检查（仅 --framework / 框架仓库运行）
import ast
import re
from pathlib import Path

from check_shared import CheckResult, is_framework_repo
from lib_common import read_file
from lib_config import CONTRACT_DIRS


def extract_refs(content: str, pattern: str) -> set:
    """从文本中提取匹配 pattern 的引用路径（去重）"""
    return set(re.findall(pattern, content))


def check_skill_completeness(ctx, ) -> CheckResult:
    """papergate/skills/ 下每个目录都有 SKILL.md"""
    cr = CheckResult("papergate/skills/ 目录完整性（每个子目录都有 SKILL.md）")
    if not is_framework_repo(ctx):
        cr.add(True, detail={"note": "非框架仓库（论文项目），跳过框架专属检查"})
        return cr
    if not ctx.skill_dir.exists():
        cr.add(True, detail={"note": "未安装任何技能（skills/ 目录不存在，属正常状态）"})
        return cr
    for skill_dir in sorted([d for d in ctx.skill_dir.iterdir()
                             if d.is_dir() and not d.name.startswith(".")]):
        exists = (skill_dir / "SKILL.md").exists()
        cr.add(exists, {"skill": skill_dir.name, "has_skill_md": exists},
               error=f"papergate/skills/{skill_dir.name}/ 缺少 SKILL.md" if not exists else None)
    return cr


# SKILL.md 中的脚本引用：.py/.sh/.js 文件名（含相对路径或 papergate/skills/ 全路径）
_SCRIPT_REF_RE = re.compile(r"([A-Za-z0-9_./-]+\.(?:py|sh|js))\b")


def check_skill_md_references(ctx, ) -> CheckResult:
    """papergate/skills/ 下每个 SKILL.md 引用的脚本文件真实存在"""
    cr = CheckResult("papergate/skills/ SKILL.md 脚本引用有效性（引用的 .py/.sh/.js 均存在）")
    if not is_framework_repo(ctx):
        cr.add(True, detail={"note": "非框架仓库（论文项目），跳过框架专属检查"})
        return cr
    if not ctx.skill_dir.exists():
        cr.add(True, detail={"note": "未安装任何技能（skills/ 目录不存在，属正常状态）"})
        return cr

    for skill_dir in sorted([d for d in ctx.skill_dir.iterdir()
                             if d.is_dir() and not d.name.startswith(".")]):
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.exists():
            continue  # 缺 SKILL.md 由 check_skill_completeness 报
        content = skill_md.read_text(encoding="utf-8")
        refs = set(_SCRIPT_REF_RE.findall(content))
        for ref in sorted(refs):
            if Path(ref).name == "papergate.py":
                continue  # 命令入口，非技能目录内部脚本
            if ref.startswith("//"):
                continue  # URL 链接中的 .py（如 https://.../source.py），非本地脚本
            # 统一按 basename 在本技能目录内递归查找（裸文件名 / 相对路径 / 全路径均覆盖）
            exists = any(p.name == Path(ref).name for p in skill_dir.rglob("*"))
            cr.add(exists, {"skill": skill_dir.name, "ref": ref, "exists": exists},
                   error=f"papergate/skills/{skill_dir.name}/SKILL.md 引用的脚本 `{ref}` 不存在"
                         if not exists else None)
    return cr


def _static_function_defined(entry: Path, function: str) -> tuple[bool, str]:
    """静态判断入口文件里是否定义了函数（`ast.parse`，不 import 技能代码）。

    ARCHITECTURE §1.1：扫描期不执行技能代码。这里只读语法树，函数存在与否是
    确定性事实，不需要导入——导入还会触发技能顶层依赖与副作用。
    """
    try:
        source = entry.read_text(encoding="utf-8")
    except OSError as exc:
        return False, f"读取失败（{exc}）"
    try:
        tree = ast.parse(source, filename=str(entry))
    except SyntaxError as exc:
        return False, f"无法解析（语法错误：{exc.msg}，第 {exc.lineno} 行）"
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function:
            return True, ""
    return False, "未找到该函数定义"


def check_skill_contract(ctx, ) -> CheckResult:
    """技能 manifest 声明 ↔ 代码实现一致性（声明漂移哨兵）

    防的是「manifest 说有这样东西，代码里却没有/没接上」的静默漂移：昨天还在跑的
    检查项，可能在技能精简时被删掉声明或函数，而 `check` 只显示「未启用」或干脆不跑。
    每一项判定都只读文件与语法树，不 import 技能代码（ARCHITECTURE §1.1）。

    判定四条（逐已加载技能）：
      1. `manifest.commands[].entry` 存在；
      2. `manifest.checks[].entry` 存在、`function` 在该文件中定义、检查名进入合并后的
         `CHECK_REGISTRY`（与核心重名被忽略、或多个技能同名只有先加载者生效，都算没接上）；
      3. `manifest.status` 若声明：`entry` 存在、`function` 在该文件中定义；
      4. `manifest.writes` 若声明：每项落在产物区内且不得是区根——直接复用
         `skill_loader` 的既有判断，不在检查里重写一套。

    没有技能的环境（公开仓使用者）照常通过：无声明就无判定项，不会「有技能就报错」。
    """
    cr = CheckResult("技能 manifest 声明 ↔ 实现一致性（入口/函数/注册名/写入区）")
    if not is_framework_repo(ctx):
        cr.add(True, detail={"note": "非框架仓库（论文项目），跳过框架专属检查"})
        return cr

    # 惰性导入：check_framework 被 check.py 顶部导入，此处再导入会形成循环。
    import check as _check
    from skill_loader import (
        WRITABLE_ROOTS,
        _manifest,
        _parse_writes,
        load_skills,
        skill_roots,
    )

    # 框架仓库自身 root_dir == papergate_dir；此时只扫框架技能，避免把同一目录
    # 当成「项目本地覆盖」再扫一遍。
    project_root = None if ctx.root_dir == ctx.papergate_dir else ctx.root_dir
    report = load_skills(skill_roots(project_root))

    # 加载期就被拒的技能（入口缺失、writes 越界、manifest 写坏）同样是声明↔实现
    # 漂移。它们不在 report.skills 里，不单独报出来就会完全消失。
    for message in report.errors:
        cr.add(False, {"skill_error": message},
               error=f"技能未通过 manifest 校验：{message}。"
                     f"修法：补齐声明的入口文件/函数，或修正 manifest.yaml 的字段",
               severity="major")

    if not report.skills:
        cr.add(True, detail={"note": "未安装任何技能（无可校验的 manifest 声明）"})
        return cr

    core_keys = set(_check.CHECK_REGISTRY)
    # 合并后的注册表里「谁占用了这个名字」：与 build_registry 同口径（先加载者占用，
    # 核心优先），因此不需要 import 技能代码也能判断某条声明是否真的接上了。
    merged_owner = {name: skill.name
                    for name, (skill, _check_item) in report.checks().items()}

    for skill in report.skills:
        # 1) commands：入口文件存在（命令在调用时才 import，这里只核对落点）
        for command in skill.commands:
            exists = command.entry.is_file()
            cr.add(exists, {"skill": skill.name, "field": "commands",
                            "command": command.name, "entry": str(command.entry)},
                   error=None if exists else (
                       f"{skill.name}: manifest.commands 的 `{command.name}` 声明入口 "
                       f"`{command.entry}` 不存在。修法：把入口文件放回该路径，"
                       f"或把 manifest 的 entry 改成实际文件名"),
                   severity="major")

        # 2) checks：入口存在 + 函数在入口中定义 + 注册名真的进入合并注册表
        for check_item in skill.checks:
            entry_ok = check_item.entry.is_file()
            cr.add(entry_ok, {"skill": skill.name, "field": "checks",
                              "check": check_item.name, "entry": str(check_item.entry)},
                   error=None if entry_ok else (
                       f"{skill.name}: manifest.checks 的 `{check_item.name}` 声明入口 "
                       f"`{check_item.entry}` 不存在。修法：把入口文件放回该路径，"
                       f"或把 manifest 的 entry 改成实际文件名"),
                   severity="major")
            if not entry_ok:
                continue

            defined, reason = _static_function_defined(check_item.entry, check_item.function)
            cr.add(defined, {"skill": skill.name, "field": "checks",
                             "check": check_item.name, "function": check_item.function},
                   error=None if defined else (
                       f"{skill.name}: manifest.checks 的 `{check_item.name}` 声明函数 "
                       f"`{check_item.function}` 在 `{check_item.entry}` 中{reason}。"
                       f"修法：在入口文件定义该函数（签名 f(ctx) -> CheckResult），"
                       f"或把 manifest 的 function 改成实际函数名"),
                   severity="major")

            if check_item.name in core_keys:
                registered = False
                why = (f"与核心 CHECK_REGISTRY 重名，技能检查已被忽略（核心优先）。"
                       f"修法：改成技能专属名，如 `{skill.name.replace('-', '_')}_"
                       f"{check_item.name}`")
            elif merged_owner.get(check_item.name) != skill.name:
                registered = False
                owner = merged_owner.get(check_item.name) or "其他技能"
                why = (f"与 {owner} 声明的检查项重名，只有先加载者生效，本项未进入"
                       f"合并后的 CHECK_REGISTRY。修法：改成技能专属名，"
                       f"如 `{skill.name.replace('-', '_')}_{check_item.name}`")
            else:
                registered = True
                why = None
            cr.add(registered, {"skill": skill.name, "field": "checks",
                                "check": check_item.name, "registered": registered},
                   error=None if registered else (
                       f"{skill.name}: manifest.checks 的 `{check_item.name}` 未进入合并后的"
                       f" CHECK_REGISTRY——{why}"),
                   severity="major")

        # 3) status 钩子：入口存在 + 函数在入口中定义
        if skill.status is not None:
            entry_ok = skill.status.entry.is_file()
            cr.add(entry_ok, {"skill": skill.name, "field": "status",
                              "entry": str(skill.status.entry)},
                   error=None if entry_ok else (
                       f"{skill.name}: manifest.status 声明入口 "
                       f"`{skill.status.entry}` 不存在。修法：把入口文件放回该路径，"
                       f"或删除 status 声明"),
                   severity="major")
            if entry_ok:
                defined, reason = _static_function_defined(
                    skill.status.entry, skill.status.function)
                cr.add(defined, {"skill": skill.name, "field": "status",
                                 "function": skill.status.function},
                       error=None if defined else (
                           f"{skill.name}: manifest.status 声明的函数 "
                           f"`{skill.status.function}` 在 `{skill.status.entry}` 中{reason}。"
                           f"修法：在入口文件定义该函数（签名 describe(project_root, status)），"
                           f"或把 manifest 的 function 改成实际函数名"),
                       severity="major")

        # 4) writes：只有显式声明才核。直接跑 loader 的解析器，产物区/区根规则单一来源。
        try:
            raw_manifest = _manifest(skill.path)
        except (OSError, ValueError) as exc:  # 理论上加载已通过，防御 manifest 二次读取失败
            cr.add(False, {"skill": skill.name, "field": "writes"},
                   error=f"{skill.name}: 无法读取 manifest.yaml（{exc}）。修法：修正该文件后重跑",
                   severity="major")
        else:
            if "writes" in raw_manifest:
                try:
                    _parse_writes(raw_manifest.get("writes"), skill.name)
                except ValueError as exc:
                    cr.add(False, {"skill": skill.name, "field": "writes"},
                           error=f"{skill.name}: manifest.writes 非法——{exc}。"
                                 f"修法：把每个写入点改成 "
                                 f"{'/'.join(WRITABLE_ROOTS)} 下的具体子路径；"
                                 f"区根（如 write/）留给核心与项目自留物（tmp/ 除外）",
                           severity="major")
                else:
                    cr.add(True, {"skill": skill.name, "field": "writes"})

    return cr


def check_standards_completeness(ctx, ) -> CheckResult:
    """papergate/standards/ 及 framework/ 下必备标准文件齐全"""
    cr = CheckResult("papergate/standards/ 及 framework/ 必备标准文件齐全")
    if not is_framework_repo(ctx):
        cr.add(True, detail={"note": "非框架仓库（论文项目），跳过框架专属检查"})
        return cr
    if not ctx.standards_dir.exists():
        cr.add(False, error="papergate/standards/ 目录不存在")
        return cr
    # 核心标准与框架核心文件（能力块由技能提供，不在核心必需清单内）
    required_standards = [
        "system.md",
        "writing/research-plan.md",
        "writing/data-flow.md",
        "writing/citation-standards.md",
        "submission/submission.md",
    ]
    required_framework = [
        "project-setup.md",
    ]
    for rel_path in required_standards:
        exists = (ctx.standards_dir / rel_path).exists()
        cr.add(exists, {"file": rel_path, "exists": exists},
               error=f"papergate/standards/{rel_path} 缺失（全流程核心标准文件）" if not exists else None)
    framework_dir = ctx.papergate_dir / "framework"
    for fname in required_framework:
        exists = (framework_dir / fname).exists()
        cr.add(exists, {"file": f"framework/{fname}", "exists": exists},
               error=f"papergate/framework/{fname} 缺失（框架专区核心文件）" if not exists else None)
    return cr


def _agents_command_refs(content: str) -> tuple[set[str], set[str]]:
    """从 AGENTS.md 提取 `papergate.py <cmd>` 与 `--stage <stage>` 引用。"""
    commands = set(_AGENT_CMD_RE.findall(content))
    stages = set(_AGENT_STAGE_RE.findall(content))
    return commands, stages


# AGENTS.md 里的可执行引用：命令名与检查阶段。只认紧跟入口的裸命令名，
# 不猜 `<子命令>` 这类占位符；`--help` 等旗子不匹配。
_AGENT_CMD_RE = re.compile(
    r"(?:papergate\.py|__PAPERGATE_(?:PROJECT_)?CMD__)\s+([a-z][a-z0-9-]*)")
_AGENT_STAGE_RE = re.compile(r"--stage\s+([a-z][a-z0-9-]*)")


def check_agents_command_refs(ctx, ) -> CheckResult:
    """AGENTS.md 的命令/阶段引用必须真实存在（导航文档漂移哨兵）。

    导航文档最容易被「代码删了、文档留着」拖漂。这里只核确定性事实：
    `papergate.py <cmd>` 的命令必须在核心命令表或框架随附技能命令里；
    `--stage <x>` 必须在 CHECK_DOMAINS 里。只报 warning（文档提示），
    不阻断发布；新增命令/阶段时同步文档即可。
    """
    cr = CheckResult("AGENTS.md 命令/阶段引用有效性（导航文档漂移哨兵）")
    if not is_framework_repo(ctx):
        cr.add(True, detail={"note": "非框架仓库（论文项目），跳过框架专属检查"})
        return cr

    # 惰性导入，避免 check_framework ↔ check/cmd_common 的循环依赖。
    from check_shared import CHECK_DOMAINS
    from cmd_common import COMMANDS, INTERNAL_COMMAND_NAMES
    from skill_loader import load_skills

    workspace_root = ctx.standards_dir.parent.parent
    agent_files = [p for p in (workspace_root / "AGENTS.md",
                                ctx.papergate_dir / "template" / "AGENTS.md")
                   if p.exists()]
    if not agent_files:
        cr.add(True, warning="工作区根与 template/ 均无 AGENTS.md，无法核对命令引用",
               severity="minor")
        return cr

    # 文档哨兵核对的是「框架随附的技能」；不用 skill_roots()，避免测试用
    # PAPERGATE_SKILLS_DIR 指向空目录时把随附命令误报成不存在。
    framework_skills = ctx.papergate_dir / "skills"
    report = load_skills([(framework_skills, "framework")] if framework_skills.is_dir() else [])
    known_commands = set(COMMANDS) | set(INTERNAL_COMMAND_NAMES) | set(report.commands())
    known_stages = set(CHECK_DOMAINS)
    for path in agent_files:
        content = read_file(path)
        commands, stages = _agents_command_refs(content)
        unknown_commands = sorted(commands - known_commands)
        unknown_stages = sorted(stages - known_stages)
        for command in unknown_commands:
            cr.add(True, {"file": str(path), "command": command, "known": False},
                   warning=f"{path.name} 引用了不存在的命令 `{command}`"
                           "（同步命令表或恢复命令）",
                   severity="minor")
        for stage in unknown_stages:
            cr.add(True, {"file": str(path), "stage": stage, "known": False},
                   warning=f"{path.name} 引用了不存在的检查阶段 `--stage {stage}`"
                           f"（可选: {'/'.join(sorted(known_stages))}）",
                   severity="minor")
        if not unknown_commands and not unknown_stages:
            cr.add(True, {"file": str(path), "commands": len(commands), "stages": len(stages)})
    return cr


def check_system_md_consistency(ctx, ops_files: list | None = None) -> CheckResult:
    """standards/ 与 framework/ 文档登记一致性（AGENTS.md 哨兵）

    收敛边界（存在性审计）：保留唯一确定且有价值的哨兵：
    standards/ 或 framework/ 下新增文件若未在 AGENTS.md 登记，导航清单会悄悄过期。
    只报 warning，登记与否由 AI 现场判断。
    """
    cr = CheckResult("standards/ 与 framework/ 文档登记一致性（AGENTS.md 哨兵）")
    if not is_framework_repo(ctx):
        cr.add(True, detail={"note": "非框架仓库（论文项目），跳过框架专属检查"})
        return cr
    if ops_files is None:
        ops_files = sorted(ctx.standards_dir.rglob("*.md")) + sorted((ctx.papergate_dir / "framework").glob("*.md"))
    actual_files = {f.name for f in ops_files}

    # AGENTS.md 登记清单（单一来源）：standards/、framework/ 路径 + <审计名>-audit.md 通配
    # 取先存在的那份：工作区根（多项目共用）；框架仓库自身则回退到自带模板
    agent_md_refs = set()
    workspace_root = ctx.standards_dir.parent.parent
    agent_md_path = next(
        (p for p in (workspace_root / "AGENTS.md", ctx.papergate_dir / "template" / "AGENTS.md") if p.exists()),
        None,
    )
    agent_md_content = read_file(agent_md_path) if agent_md_path else ""
    if agent_md_content:
        agent_md_refs |= extract_refs(agent_md_content, r"standards/(?:[a-z_-]+/)?([a-z_-]+\.md)")
        agent_md_refs |= extract_refs(agent_md_content, r"papergate/standards/(?:[a-z_-]+/)?([a-z_-]+\.md)")
        agent_md_refs |= extract_refs(agent_md_content, r"framework/([a-z_-]+\.md)")
        agent_md_refs |= extract_refs(agent_md_content, r"papergate/framework/([a-z_-]+\.md)")
    else:
        cr.add(True, warning="工作区根与 papergate/template/ 均无 AGENTS.md，无法核对 standards/ 登记（新增标准文件请登记到 AGENTS.md §二）",
               severity="minor")

    unregistered = sorted(actual_files - agent_md_refs)
    for fname in unregistered:
        cr.add(True, {"file": fname, "registered": False},
               warning=f"papergate/standards/ 或 framework/ 下文件未在 AGENTS.md 登记: `{fname}`（导航清单漂移哨兵；确认为正式标准文件请在 AGENTS.md §二登记）",
               severity="minor")
    if not unregistered and agent_md_content:
        cr.add(True, detail={"note": "standards/ 及 framework/ 全部文件均已登记 AGENTS.md"})

    cr.add_detail({
        "agent_md_source": str(agent_md_path) if agent_md_path else None,
        "agent_md_listed": sorted(agent_md_refs),
        "actual_files": sorted(actual_files),
        "unregistered": unregistered,
    })
    return cr


# standards/ 文档中 `check_<name>` 记号的白名单（非函数名，但属框架固定词汇）
_CODE_REF_WHITELIST = {
    "check_key",      # action 结构字段名（check_shared.CheckResult）
    "check_my_rule",  # ARCHITECTURE 新增检查项指南的示例函数名
}


def check_standards_code_refs(ctx, ) -> CheckResult:
    """文档引用的 check_* 记号必须真实存在（改名残留哨兵）。

    扫 standards/、framework/、skills/、template/ 与 ARCHITECTURE.md：技能文档与项目模板
    同样会被当成可照做的说明读，里面写一个不存在的检查名，读的人会去等一个不会发生的拦截。
    """
    cr = CheckResult("文档 check_* 引用有效性（standards/ + framework/ + skills/ + template/，改名残留哨兵）")
    if not is_framework_repo(ctx):
        cr.add(True, detail={"note": "非框架仓库（论文项目），跳过框架专属检查"})
        return cr

    defined: set[str] = set()
    tools_dir = ctx.papergate_dir / "tools"
    # 检查实现可能在单文件（check_basic.py/check_framework.py）或域包（check_writing/ / check_references/）里
    py_files = set(tools_dir.glob("*.py"))
    for pkg in tools_dir.glob("check_*"):
        if pkg.is_dir():
            py_files |= set(pkg.rglob("*.py"))
    for py in sorted(py_files):
        try:
            src = py.read_text(encoding="utf-8")
        except OSError:
            continue
        defined |= set(re.findall(r"^def (check_[a-z_]+)\(", src, re.M))
    # 技能自带脚本也是真实存在的名字（如 md-to-word-academic/export_cli.py），
    # 不进这个集合会把它们误报成改名残留。
    modules = ({p.stem for p in tools_dir.glob("check_*.py")}
               | {p.name for p in tools_dir.glob("check_*") if p.is_dir()}
               | {p.stem for p in (ctx.papergate_dir / "skills").rglob("check_*.py")})

    docs = (sorted(ctx.standards_dir.rglob("*.md"))
            + sorted((ctx.papergate_dir / "framework").glob("*.md"))
            + sorted((ctx.papergate_dir / "skills").rglob("*.md"))
            + sorted((ctx.papergate_dir / "template").glob("*.md"))
            + [ctx.papergate_dir / "ARCHITECTURE.md"])
    seen: set[tuple[str, str]] = set()
    for doc in docs:
        if not doc.exists():
            continue
        content = read_file(doc)
        for m in re.finditer(r"\b(check_[a-z_]{2,})\b", content):
            token = m.group(1)
            if token in defined or token in modules or token in _CODE_REF_WHITELIST:
                continue
            if (token, doc.name) in seen:
                continue
            seen.add((token, doc.name))
            cr.add(True, {"file": doc.name, "token": token},
                   warning=f"{doc.name} 引用了不存在的 `{token}`（改名残留？请修正文档引用）",
                   severity="minor")
    if not seen:
        cr.add(True, detail={"note": "standards/、framework/、skills/ 与 ARCHITECTURE.md 的 check_* 引用全部有效"})
    return cr


# 模板完整性清单。**新增 template/ 文件时必须同步这里**——漏加不会报错，只会让
# 该文件被删/漏提交时无人发现（.gitkeep 尤其隐蔽：一丢，空目录就不进 git，
# `papergate new` 出来的项目少一个目录，而框架侧毫无提示）。
# `tests/test_checks_basic.py` 锁「template/ 下每个文件都在清单里」，防清单漂移。
TEMPLATE_REQUIRED_FILES = (
    ".papergate_config",
    ".gitignore",
    ".gitattributes",
    "AGENTS.md",  # 工作区级导航入口（init 生成；项目内不留第二份）
    # 空目录靠 .gitkeep 留在 git 里，缺一个 = 项目少一个目录
    "data/.gitkeep",
    "processed/.gitkeep",
    "references/notes/.gitkeep",
    "references/pdfs/.gitkeep",
    "results/figures/.gitkeep",
    "write/research-plan.md",
    "write/paper.md",
    "write/references.bib",
    "scripts/__init__.py",
    "scripts/config.py",
    "scripts/config.R",
    "scripts/lib_chart_style.py",
    "scripts/pipe_meta.py",
)
# 契约目录清单的单一实现在 lib_config.CONTRACT_DIRS（cmd_compare 也引用它）。
# 目录单独核：上面的文件都可能在、而某个目录整体丢失（如 results/ 本身）


def check_template_completeness(ctx, ) -> CheckResult:
    """template/ 目录完整性（papergate new 依赖）"""
    cr = CheckResult("papergate/template/ 模板完整性")
    if not is_framework_repo(ctx):
        cr.add(True, detail={"note": "非框架仓库（论文项目），跳过框架专属检查"})
        return cr
    template_dir = ctx.standards_dir.parent / "template"
    if not template_dir.exists():
        cr.add(False, error="papergate/template/ 目录不存在（papergate new 无法工作）")
        return cr

    required_files = TEMPLATE_REQUIRED_FILES
    required_dirs = CONTRACT_DIRS

    for rel in required_files:
        path = template_dir / rel
        exists = path.exists()
        cr.add(exists, {"file": rel, "exists": exists},
               error=f"模板缺少: template/{rel}" if not exists else None)
    for rel in required_dirs:
        exists = (template_dir / rel).is_dir()
        cr.add(exists, {"dir": rel, "exists": exists},
               error=f"模板缺少目录: template/{rel}/" if not exists else None)
    return cr


def check_root_agent_md(ctx, ) -> CheckResult:
    """可用的 AGENTS.md 存在（导航入口，工作区级或框架自带模板）

    两种工作区形态各有唯一一份，取先存在的那份：
      - 工作区形态：工作区根 AGENTS.md（多项目共用一份）
      - 框架仓库自身：`papergate/template/AGENTS.md`（init 的模板）
    两份都没有 → error：AI 拿不到路由表，standards/ 里的标准无从按阶段取用。
    """
    cr = CheckResult("可用 AGENTS.md 存在性（工作区根 / 框架模板）")
    if not is_framework_repo(ctx):
        cr.add(True, detail={"note": "非框架仓库（论文项目），跳过框架专属检查"})
        return cr
    workspace_root = ctx.standards_dir.parent.parent  # papergate/standards → papergate → workspace
    candidates = [workspace_root / "AGENTS.md", ctx.papergate_dir / "template" / "AGENTS.md"]
    found = next((p for p in candidates if p.exists()), None)
    cr.add(found is not None,
           {"workspace": str(workspace_root),
            "agent_md": str(found) if found else None,
            "candidates": [str(p) for p in candidates]},
           error="缺少可用的 AGENTS.md（工作区根与 papergate/template/ 均无）——AI 没有导航入口" if found is None else None)
    return cr
