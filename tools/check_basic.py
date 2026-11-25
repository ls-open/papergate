# PaperGate — basic 阶段检查（项目基础契约、仓库卫生、git 规范）
import configparser
import difflib
import fnmatch
import os
import re
from pathlib import Path

from check_shared import CheckResult, is_framework_repo, run_git_result
from lib_common import read_file
from lib_config import CONFIG_SCHEMA, DOC_KIND_PROFILES, OPTIONAL_CONFIG

def check_papergate_config(ctx, ) -> CheckResult:
    """.papergate_config 存在且格式正确"""
    cr = CheckResult(".papergate_config 配置文件")
    cfg_path = ctx.root_dir / ".papergate_config"
    if not cfg_path.exists():
        cr.add(False, error=".papergate_config 不存在（运行 papergate new 创建项目）")
        return cr

    cfg = configparser.ConfigParser()
    cfg.read(cfg_path)

    # [papergate] path
    has_papergate_path = cfg.has_option("papergate", "path")
    cr.add(has_papergate_path, {"section": "papergate", "key": "path", "exists": has_papergate_path},
           error=".papergate_config 缺少 [papergate] path" if not has_papergate_path else None)

    if has_papergate_path:
        pk_path = (ctx.root_dir / cfg.get("papergate", "path")).resolve()
        pk_exists = pk_path.exists()
        cr.add(pk_exists, {"papergate_dir": str(pk_path), "exists": pk_exists},
               error=f"papergate path 指向不存在的目录: {pk_path}" if not pk_exists else None)

    # [project] name
    has_project_name = cfg.has_option("project", "name")
    cr.add(has_project_name, {"section": "project", "key": "name", "exists": has_project_name},
           error=".papergate_config 缺少 [project] name" if not has_project_name else None)

    # 项目名 vs 目录名一致性（warning）
    if has_project_name:
        cfg_name = cfg.get("project", "name")
        name_matches_dir = cfg_name == ctx.root_dir.name
        cr.add(True, {"cfg_name": cfg_name, "dir_name": ctx.root_dir.name, "match": name_matches_dir},
               warning=f".papergate_config 的 name '{cfg_name}' 与目录名 '{ctx.root_dir.name}' 不一致" if not name_matches_dir else None)

    # [project] 声明字段完整性（缺失 → warning 提示显式声明；默认值兜底但不静默，
    # 否则项目漂移不可见——曾出现旧项目缺字段、框架静默 fallback 无人察觉）
    declared_fields = {"has_data": "true", "has_scripts": "true",
                       "primary_language": "en"}
    missing_fields = [f for f in declared_fields if not cfg.has_option("project", f)]
    if missing_fields:
        defaults = {f: declared_fields[f] for f in missing_fields}
        cr.add(True, {"missing": missing_fields, "defaults": defaults},
               warning=".papergate_config [project] 缺少字段: " + ", ".join(missing_fields) +
                       "。当前按默认值处理（" +
                       ", ".join(f"{k}={v}" for k, v in defaults.items()) +
                       "）。建议对照 papergate/template/.papergate_config 显式声明，避免配置漂移不可见")

    # [document] kind 枚举校验（warning，不阻塞）
    #
    # kind 拼错（如 `disseration`）会静默回退到 journal 档：项目以为按学位论文判定，
    # 实跑期刊档。"配置写了却没生效"比报错更难发现，故显式 warning。
    # 取值以 lib_config.DOC_KIND_PROFILES 为唯一权威，不在此另抄一份词表。
    if cfg.has_option("document", "kind"):
        kind_raw = cfg.get("document", "kind").strip()
        kind_allowed = sorted(DOC_KIND_PROFILES)
        if kind_raw and kind_raw.lower() not in DOC_KIND_PROFILES:
            # 带档位中文名（DOC_KIND_PROFILES[label]）：光看 journal / dissertation 这两个
            # 英文键，作者得回 lib_config 才知道指的是"期刊论文(IMRaD) / 学位论文"。
            options = "、".join(f"{k} → {DOC_KIND_PROFILES[k]['label']}" for k in kind_allowed)
            cr.add(True, {"section": "document", "key": "kind",
                          "value": kind_raw, "allowed": kind_allowed},
                   warning=f".papergate_config [document] kind = '{kind_raw}' 不是已知文体档位"
                           f"（可选: {options}）。当前会静默按 journal 档判定"
                           "（引用阈值 / 各章密度基准 / 字数默认档全走期刊档），与配置意图不符；"
                           "请修正取值或从 .papergate_config 中删除该项")

    # [zotero] collection_key 校验
    if cfg.has_option("zotero", "collection_key"):
        coll = cfg.get("zotero", "collection_key").strip()
        if coll == "TODO_FILL_ME" or not coll:
            # 模板占位符未替换 → 视为未配置
            cr.add(True, {"zotero_collection_key": coll, "configured": False},
                   warning=".papergate_config 的 [zotero] collection_key 仍为占位符 'TODO_FILL_ME'。"
                          "文献管理能力需安装 literature-manager 技能（技能未安装时本项只提示，不代管文献库）")
        else:
            valid = bool(re.fullmatch(r"[A-Z0-9]{8}", coll))
            cr.add(True, {"zotero_collection_key": coll, "valid": valid},
                   warning=f"[zotero] collection_key '{coll}' 不符合 8 位大写字母数字格式（Zotero 集合 Key 标准格式）" if not valid else None)
    else:
        # 未配置 [zotero] section 时提醒（warning，不阻塞）
        cr.add(True, {"zotero_configured": False},
               warning=".papergate_config 未配置 [zotero] section（多项目隔离需要）。"
                      "文献管理由 literature-manager 技能提供；技能未安装时本项只提示，不代管文献库")

    # 未知键校验：拼错的键会被 load_config 静默忽略（全部走 fallback），
    # 用户以为设了、其实没生效。「配置写了却没生效」比报错更难发现，
    # 所以这里逐个比对 CONFIG_SCHEMA，而不是等出了问题再回头查。
    #
    # 技能扩展段：技能可在 manifest.yaml 的 `config:` 里声明自己消费的段/键。
    # OPTIONAL_CONFIG 里的键由核心读取、但只由可选技能解释；没有已安装技能声明
    # 消费它时，必须明确说「设置不会生效」，否则就是另一种沉默通过。
    report = getattr(ctx, "skill_report", None)
    skill_config = report.config_schema() if report is not None else {}
    for section in cfg.sections():
        allowed = CONFIG_SCHEMA.get(section)
        declared = skill_config.get(section, set())
        if allowed is None and not declared:
            cr.add(True, {"section": section, "known": False},
                   warning=f".papergate_config 有未知的配置段 [{section}]，框架不会读取它，"
                           "里面写的设置全部不生效；若为拼写错误，对照 template/.papergate_config")
            continue
        for key in cfg.options(section):
            if key in (allowed or set()) and (section, key) not in OPTIONAL_CONFIG:
                continue
            if key in declared:
                continue
            if (section, key) in OPTIONAL_CONFIG:
                cr.add(True, {"section": section, "key": key, "known": True,
                              "optional": True, "consumed": False},
                       warning=f".papergate_config 的 [{section}] {key} 属于可选技能扩展配置；"
                               "当前没有已安装技能声明消费它，这项设置不会生效"
                               "（安装对应技能后自动生效，或删除该设置）",
                       severity="minor")
                continue
            close = difflib.get_close_matches(key, sorted(allowed or ()), n=1)
            hint = f"，是不是想写 '{close[0]}'？" if close else ""
            cr.add(True, {"section": section, "key": key, "known": False},
                   warning=f".papergate_config 的 [{section}] 有未知字段 '{key}'{hint}"
                           "框架会忽略它，这项设置不会生效")

    return cr


def check_required_skills(ctx, ) -> CheckResult:
    """核心稿件契约的产物生产者是否在位（references.bib / 笔记 / 投稿包）。

    这些技能不是可选能力：核心检查无条件读它们的产物，缺了不是少一块功能，
    而是稿件契约根本没人生产。与 `export_engine`（查导出引擎二进制的 error）
    同级——能力缺失必须说成「缺」，不能说成「未启用」。
    """
    from skill_loader import REQUIRED_SKILLS

    cr = CheckResult("必备技能在位（稿件契约的产物生产者）")
    report = ctx.skill_report
    if report is None:  # 未经 check.py 装配（直接调用 build_context 的场景）
        cr.add(True, detail={"note": "未提供技能扫描结果，跳过"})
        return cr
    installed = {s.name for s in report.skills}
    for name in REQUIRED_SKILLS:
        present = name in installed
        cr.add(present, {"skill": name, "installed": present},
               error=None if present else (
                   f"必备技能 `{name}` 未安装：核心的稿件契约（参考文献 / 文献笔记 / 投稿包）"
                   f"没有生产者。装回 `skills/{name}/`，或确认项目确实不需要该产物"),
               severity="major",
               action=None if present else {
                   "type": "confirm", "target": "system",
                   "instruction": f"把 `{name}` 技能目录放回 `skills/`（框架级或项目级均可）"})
    return cr


def check_top_dirs(ctx, ) -> CheckResult:
    """顶层必需目录是否存在 + 设计外目录反向校验"""
    cr = CheckResult("顶层目录完整性")
    required = [ctx.skill_dir, ctx.write_dir]
    has_data = ctx.project_config.get("has_data", True)
    has_scripts = ctx.project_config.get("has_scripts", True)
    expected = [ctx.results_dir, ctx.root_dir / "references", ctx.standards_dir]
    if has_scripts:
        expected.append(ctx.scripts_dir)
    if has_data:
        expected.extend([ctx.root_dir / "data", ctx.root_dir / "processed"])

    for d in required:
        exists = d.exists()
        cr.add(exists, {"dir": d.name, "exists": exists, "level": "required"},
               error=f"必需目录 {d.name}/ 不存在" if not exists else None)

    for d in expected:
        exists = d.exists()
        cr.add(True, {"dir": d.name, "exists": exists, "level": "expected"},
               warning=f"目录 {d.name}/ 不存在（项目推进后会创建）" if not exists else None,
               # target 必须是 autofix 认得的**规范目录记号**（_fix_mkdir 只按
               # "results/" / "export/" 分派到 ctx 路径，故须走 ctx 而非裸 mkdir，
               # 否则自定义 results_dir 的项目会被写错位置）。此处原写 "results/figures"
               # 不在分派表内 → 该自动修复恒不生效、被记成 skipped（静默失效）。
               action={"type": "auto", "target": "results/",
                       "instruction": "创建 results/ 和 results/figures/ 目录（mkdir -p results/figures）"}
               if not exists and d == ctx.results_dir else None)

    # 反向校验：项目根目录下出现设计外目录 → error（结构即契约）
    # 设计内目录 = 模板预置 + tmp/ 收容所；隐藏目录（.git/.github/.idea 等）不参与校验
    # 仅对论文项目生效；框架仓库自身有独立 tests/ 结构（docs/skills 等不在白名单内），跳过
    if not is_framework_repo(ctx):
        # 设计内目录 = 按配置可改名的目录（取当前名字）+ 固定区名 + 收容所。
        # 不能整份并入 CONTRACT_DIRS：改了 write_dir 后，遗留的旧 `write/` 会被放行。
        allowed = {
            ctx.write_dir.name, ctx.scripts_dir.name, ctx.results_dir.name,
            "references", "data", "processed",
            ctx.review_dir.name, ctx.export_dir.name, "tmp",
            # 项目本地技能目录：技能系统扫描 `<项目>/skills/`（同名覆盖框架技能），
            # 不在这里放行的话，按文档装一个技能反而会被判成结构违规。
            "skills",
        }
        # 项目自留路径（[project] extra_paths）：框架不认识、但项目长期保留的东西。
        # 只按根层第一段匹配——声明 `notes/` 即允许根层那个目录，声明 `NOTES.md` 即
        # 允许那个文件。这是「结构即契约」的唯一逃生阀，不鼓励滥用：
        # `write/` 子目录、`export/<目标>/` 内的自留物本来就无需登记。
        extra_roots = {(p.split("/")[0]) for p in ctx.project_config.get("extra_paths", []) if p}
        allowed |= {name for name in extra_roots if not Path(name).suffix}
        for d in sorted(ctx.root_dir.iterdir()) if ctx.root_dir.exists() else []:
            if d.is_dir() and not d.name.startswith(".") and d.name not in allowed:
                cr.add(False, {"dir": d.name, "design_scope": sorted(allowed)},
                       error=f"项目根目录出现设计外目录 `{d.name}`（设计内目录: {', '.join(sorted(allowed))}）。多余目录应移入对应标准目录或删除",
                       severity="major",
                       action={"type": "confirm", "target": f"dir:{d.name}",
                               "instruction": f"确认 `{d.name}/` 的归属：临时产物移入 tmp/，正式产出移入对应标准目录，废弃则删除"})

        # 根层散落文件：项目级说明/依赖清单以外的单个文件，通常是顺手丢下的草稿、
        # 备份或一次性脚本。它们不属于任何目录契约，久了就成了「没人知道该不该删」的
        # 东西。隐藏文件（.papergate_config / .gitignore 等）是配置，不查。
        # 依赖清单必须与脚本同目录（`scripts/requirements.txt`），根层不再放行；
        # 它放在根层会让人以为「项目根装依赖」，而实际运行口径是 scripts/ 下的分析管线。
        root_files = {"README.md", "AGENTS.md",
                      "pyproject.toml", "Makefile", "LICENSE", "CITATION.cff"}
        root_files |= extra_roots
        for f in sorted(ctx.root_dir.iterdir()) if ctx.root_dir.exists() else []:
            if f.is_file() and not f.name.startswith(".") and f.name not in root_files:
                if f.name == "requirements.txt":
                    fix_hint = ("依赖清单放到 `scripts/requirements.txt`（与脚本同目录）；"
                                "项目根不再接收 requirements.txt")
                    tail = "依赖清单必须放在 `scripts/` 下。"
                else:
                    fix_hint = (f"确认 `{f.name}` 的归属：临时产物移入 tmp/，"
                                f"正式产出移入对应标准目录（write/ export/ results/），"
                                f"废弃则删除")
                    tail = "文件应归入对应目录，临时产物进 tmp/"
                cr.add(False, {"file": f.name, "design_scope": sorted(root_files)},
                       error=(f"项目根目录出现散落文件 `{f.name}`（允许的根层文件: "
                              f"{', '.join(sorted(root_files))}）。{tail}"),
                       severity="major",
                       action={"type": "confirm", "target": f"file:{f.name}",
                               "instruction": fix_hint})
    return cr

#: 扫描物证契约时跳过的目录：版本库内部、缓存、技能包（可能含同名模板）、临时区。
_ARTIFACT_SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".ruff_cache",
                       "node_modules", "skills", "tmp"}


def _path_matches(rel: str, pattern: str) -> bool:
    """按**整段**匹配相对路径：`*` 只吃一段，不跨 `/`。

    直接用 `fnmatch(path, pattern)` 不行——它的 `*` 会跨目录分隔符，
    于是 `export/*/R*/response_letter.md` 会连
    `export/cur-psychol/R1/backup/response_letter.md` 一起放行，
    恰好漏掉"包内再嵌一层"这种最需要被发现的错位。
    """
    rel_parts = rel.split("/")
    pat_parts = pattern.split("/")
    return (len(rel_parts) == len(pat_parts)
            and all(fnmatch.fnmatchcase(a, b) for a, b in zip(rel_parts, pat_parts)))


def check_artifact_contract(ctx, ) -> CheckResult:
    """关键物证必须在契约位置：出现在别处 = 有一批检查正在静默失效。

    框架里大量检查以「文件不存在 = 首次创建前正常」跳过（`paper.md 不存在`、
    `未找到投稿稿`、`非修订期` 等）。路径或文件名一改——合并源稿与交付稿、
    修订目录迁入投稿包、投稿包换名——这些检查不会报错，只会安静地不再检查，
    于是 `check` 全绿而实际没查。

    本检查不做正向的「必须有」，只做反向的「不许在别处」：物证一旦存在，
    就必须落在它该在的位置。它同时是重构的探针——迁移后忘了同步契约，
    这里会立刻亮红，而不是等下次检查发现不了问题。
    """
    cr = CheckResult("物证契约（关键文件必须在约定位置）")
    if is_framework_repo(ctx):
        cr.add(True, detail={"note": "框架仓库自身，跳过项目物证契约"})
        return cr

    write = ctx.write_dir.name
    exp = ctx.export_dir.relative_to(ctx.root_dir).as_posix()
    # 返修轮次的契约位置写通用模式 `export/*/R*/`，不绑定当前 active 包：
    # 契约是「文件只许出现在这类位置」，多包并存或尚未指定 active 时同样成立。
    contracts: list[tuple[str, tuple[str, ...]]] = [
        ("paper.md", (f"{write}/paper.md",)),
        ("research-plan.md", (f"{write}/research-plan.md",)),
        ("response_letter.md", (f"{exp}/*/R*/response_letter.md",)),
        ("revision.json", (f"{exp}/*/R*/revision.json",)),
        ("journal_letter.*", (f"{exp}/*/R*/journal_letter.*",)),
        ("submission_requirements.md", (f"{exp}/*/submission_requirements.md",)),
        ("generation_log.md", (f"{exp}/*/generation_log.md",)),
    ]

    offenders: list[tuple[str, tuple[str, ...]]] = []
    if ctx.root_dir.exists():
        for p in ctx.root_dir.rglob("*"):
            if not p.is_file():
                continue
            rel = p.relative_to(ctx.root_dir)
            if any(part in _ARTIFACT_SKIP_DIRS or part.startswith(".")
                   for part in rel.parts[:-1]):
                continue
            for name_pat, allowed in contracts:
                if not fnmatch.fnmatch(rel.name, name_pat):
                    continue
                if not any(_path_matches(rel.as_posix(), pat) for pat in allowed):
                    offenders.append((rel.as_posix(), allowed))
                break

    for rel, allowed in offenders:
        cr.add(False, {"file": rel, "expected": list(allowed)},
               error=(f"`{rel}` 不在契约位置（应在 {' / '.join(allowed)}）。"
                      f"关键物证放错位置会让依赖它的检查静默跳过——不是它没问题，是没人再看它"),
               severity="major",
               action={"type": "confirm", "target": rel,
                       "instruction": "移回契约位置；若这是有意的新布局，先改契约（本检查与 "
                                      "lib_config 里的路径）再迁移，别让检查悄悄失效"})
    if not offenders:
        cr.add(True, detail={"contracts": len(contracts)})
    return cr


def check_gitignore(ctx, ) -> CheckResult:
    """.gitignore 是否包含关键条目"""
    cr = CheckResult(".gitignore 关键条目")
    content = read_file(ctx.gitignore)
    if not content:
        cr.add(False, error=".gitignore 不存在")
        return cr

    required_patterns = {
        # 两种写法都认：整目录忽略 `references/pdfs/`，或忽略内容但保留占位符
        # `references/pdfs/*`（后者才能让 .gitkeep 进 git，目录不会在克隆后消失）
        "references/pdfs/": r"^references/pdfs/?(\*)?$",
        ".env": r"^\.env$",
        "__pycache__/": r"^__pycache__/?$",
    }
    lines = {line.strip() for line in content.splitlines() if line.strip() and not line.startswith("#")}
    for label, pattern in required_patterns.items():
        found = any(re.match(pattern, line) for line in lines)
        cr.add(found, {"pattern": label, "found": found},
               error=f".gitignore 缺少 `{label}`" if not found else None)
    return cr

def check_gitattributes(ctx, ) -> CheckResult:
    """跨平台 .gitattributes 是否存在且含行尾归一化。

    防止 Windows (CRLF) 与 macOS/Linux (LF) 协作时行尾抖动；
    防止中文文件名在 macOS (NFD) 与 Linux/Windows (NFC) 间被 Git 误判为重命名。
    """
    cr = CheckResult(".gitattributes 跨平台配置")
    content = read_file(ctx.gitattributes)
    if not content:
        cr.add(False, error=".gitattributes 不存在（跨平台协作时会导致行尾抖动和中文文件名 NFC/NFD 不一致）")
        return cr

    # 必须含 text=auto（行尾归一化）
    has_text_auto = bool(re.search(r"^\*\s+text=auto", content, re.MULTILINE))
    cr.add(has_text_auto, {"has_text_auto": has_text_auto},
           error=".gitattributes 缺少 `* text=auto`（行尾归一化基础条目）" if not has_text_auto else None)

    # 必须标记二进制文件（避免 PNG/PDF 被 git 行尾转换损坏——不可逆）
    binary_checks = [
        (r"^\*\.png\s+binary", "png"),
        (r"^\*\.pdf\s+binary", "pdf"),
    ]
    for pat, ext in binary_checks:
        found = bool(re.search(pat, content, re.MULTILINE))
        cr.add(found, {"binary_ext": ext, "found": found},
               error=f".gitattributes 未标记 `*.{ext} binary`（PNG/PDF 被行尾转换损坏不可逆，必须标记）" if not found else None,
               severity="major" if not found else None,
               action={"type": "auto", "target": ".gitattributes",
                       "fix": {"ext": ext},
                       "instruction": f"追加一行 `*.{ext} binary`"} if not found else None)
    return cr

def check_env_not_tracked(ctx, ) -> CheckResult:
    """检查 .env 文件是否被 git 意外 track + 权限是否过宽（密钥泄漏防护）。

    .gitignore 只防止未 track 的文件被加入，已 track 的 .env 不会被 .gitignore 忽略。
    如果 .env 曾被误提交后又在 .gitignore 中添加，git 仍会跟踪其变更，导致密钥泄漏。

    权限检查：.env 包含 Zotero API key 等敏感信息，文件权限 > 600（含 group/world 读）
    会被同机用户读到，扫描项目内（含子目录）所有 .env 文件，权限过宽时 warning 提醒 chmod 600。
    """
    cr = CheckResult(".env 未被 git track + 权限检查")
    rc, tracked = run_git_result(ctx, ["ls-files"])
    if rc is None:
        cr.add(False, error="git 命令执行失败，可能未安装 git",
               severity="major")
        return cr
    if rc != 0:
        # 非 git 目录下 `git ls-files` 返回 128、stdout 为空；用 run_git 的
        # `is None` 判不出来（非零退出也返回空串），会把「无法核查」当成「没有 .env」。
        # 这里不是「有问题」，是「判不了」——按 CheckResult 口径记 unverifiable，
        # 不阻塞（发布产物导出目录没有 .git，仍要能自检通过）。
        cr.add_unverifiable(
            {"command": "git ls-files"},
            reason="不在 git 仓库内（或 git 命令失败），无法核查 .env 是否被跟踪；"
                   "在仓库内运行或初始化 git 后可判定")
        return cr
    # 1. git track 检查（保持原行为）
    env_files = [f for f in tracked.splitlines()
                 if f == ".env" or f.endswith("/.env")]
    if env_files:
        cr.add(False, {"tracked_env_files": env_files},
               error=f".env 被 git track（密钥可能泄漏）: {env_files}。运行 `git rm --cached <file>` 移除跟踪",
               severity="critical",
               action={"type": "confirm", "target": f"git:{env_files[0]}",
                       "instruction": f"运行 `git rm --cached {env_files[0]}` 移除跟踪，然后 commit。若密钥已泄漏，立即在 Zotero/相关服务轮换密钥"} if env_files else None)
        return cr

    # 2. 文件权限检查（新增）：扫描项目内（含子目录）所有 .env 文件
    project_root = ctx.root_dir
    env_files_fs = []
    for env_path in project_root.rglob(".env"):
        # 排除 .env.example / .env.sample 等模板（仅匹配文件名恰好是 .env）
        if env_path.name != ".env":
            continue
        # 排除 .git 内部
        if ".git" in env_path.parts:
            continue
        env_files_fs.append(env_path)

    if not env_files_fs:
        cr.add(True, detail={"note": "无 .env 被 track"})
        return cr

    # 检查每个 .env 权限，过宽（含 group/world 读）报 warning
    wide_perm_files = []
    for env_path in env_files_fs:
        mode = env_path.stat().st_mode & 0o777
        if mode & 0o044:  # group-readable (0o040) 或 world-readable (0o004)
            wide_perm_files.append((str(env_path.relative_to(project_root)), oct(mode)))

    if wide_perm_files:
        rels = [f"{f} ({p})" for f, p in wide_perm_files]
        cr.add(True, {"wide_perm_env_files": wide_perm_files},
               warning=(f".env 文件权限过宽（密钥可能被同机用户读取）: {rels}。"
                        f"运行 `chmod 600 <file>` 限制仅属主可读写"),
               severity="major",
               action={"type": "auto", "target": wide_perm_files[0][0],
                       "instruction": f"运行 `chmod 600 {wide_perm_files[0][0]}` 收紧权限"})
    else:
        cr.add(True, detail={"note": f"找到 {len(env_files_fs)} 个 .env 文件，权限均 ≤ 600"})
    return cr

def check_env_placeholders(ctx, ) -> CheckResult:
    """技能 env 配置完整性（合并自 env_examples + env_placeholders）。

    - .env.example 必须存在（配置契约模板）
    - .env 未配置时提示创建（不再静默跳过）
    - 占位符判定：与 .env.example 对应 key 的示例值精确比对（主），
      常见占位词（你的/your_/YOUR_）兜底；禁止继续扩词表。
    """
    cr = CheckResult("技能 env 配置完整性（.env.example + 占位符）")
    if not is_framework_repo(ctx):
        cr.add(True, detail={"note": "非框架仓库（论文项目），跳过框架专属检查"})
        return cr
    PLACEHOLDER_PATTERNS = ["你的", "your_", "your-", "YOUR_"]
    # 只校验声明了 env 契约的技能（.env.example 或 .env）；核心技能不再内置具体清单
    env_skills = sorted(
        d.name for d in ctx.skill_dir.iterdir()
        if d.is_dir() and not d.name.startswith(".")
        and ((d / ".env.example").exists() or (d / ".env").exists())
    ) if ctx.skill_dir.exists() else []
    for skill_name in env_skills:
        skill_dir = ctx.skill_dir / skill_name
        # .env.example 存在性 + 示例值表（精确比对基准）
        example_vals: dict[str, str] = {}
        example_path = skill_dir / ".env.example"
        if example_path.exists():
            for line in example_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                example_vals[key.strip()] = val.strip().strip("'\"")
        else:
            cr.add(True, {"skill": skill_name, "has_env_example": False},
                   warning=f"papergate/skills/{skill_name}/ 缺少 .env.example",
                   severity="minor")

        env_path = ctx.skill_dir / skill_name / ".env"
        config_home = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
        user_env = config_home / "papergate" / f"{skill_name}.env"
        if not env_path.exists() and not user_env.exists():
            cr.add(True, {"skill": skill_name, "has_env": False},
                   warning=f"papergate/skills/{skill_name}/.env 尚未配置（首次使用前 cp .env.example .env，"
                           f"或放到 {user_env}）",
                   severity="minor")
            continue
        if not env_path.exists():
            env_path = user_env
        content = env_path.read_text(encoding="utf-8", errors="ignore")
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, _, val = line.partition("=")
            val = val.strip().strip("'\"")
            if not val:
                continue
            is_placeholder = any(p in val for p in PLACEHOLDER_PATTERNS)
            if not is_placeholder and example_vals.get(key) and val == example_vals[key]:
                is_placeholder = True  # 与示例占位值完全一致 → 未替换
            if is_placeholder:
                cr.add(True, {"skill": skill_name, "key": key, "value": val},
                       warning=f"papergate/skills/{skill_name}/.env 中 {key} 仍为占位符 `{val}`，未填入真实密钥。AI 应在调用对应技能前提醒用户配置",
                       severity="minor")
    if not cr.total:
        cr.add(True, detail={"note": "所有 .env 密钥已配置（无占位符）"})
    return cr

def check_bib_not_ignored(ctx, ) -> CheckResult:
    """write/references.bib 未被 .gitignore 忽略。

    bib 是引用库（paper.md 通过 bibliography 字段引用），
    若被 .gitignore 误加，clone 项目后引用全失效，且不易察觉。
    """
    cr = CheckResult("references.bib 未被 .gitignore 忽略")
    # git check-ignore：命中返回 0（被忽略），未命中返回 1（未忽略），
    # 其余返回码表示命令本身失败（不在 git 仓库等）。只看 stdout 会把失败当「未忽略」。
    rc, _out = run_git_result(ctx, ["check-ignore", str(ctx.bib_file)])
    if rc is None:
        cr.add(False, error="git 不可用，无法确认 references.bib 是否被 .gitignore 忽略",
               severity="major")
        return cr
    if rc not in (0, 1):
        # 非 git 目录返回 128：判不了，不等于「没被忽略」。
        cr.add_unverifiable(
            {"command": "git check-ignore", "returncode": rc},
            reason="不在 git 仓库内（或 git 命令失败），无法确认 references.bib 是否被忽略；"
                   "在仓库内运行后可判定")
        return cr
    is_ignored = rc == 0
    cr.add(not is_ignored, {"bib_path": str(ctx.bib_file.relative_to(ctx.root_dir)), "ignored": is_ignored},
           error=f"{ctx.bib_file.relative_to(ctx.root_dir)} 被 .gitignore 忽略（引用库丢失会导致 Quarto 引用全失效）" if is_ignored else None,
           severity="critical" if is_ignored else None,
           action={"type": "confirm", "target": ".gitignore",
                   "instruction": f"从 .gitignore 中移除对 {ctx.bib_file.relative_to(ctx.root_dir)} 的忽略规则，然后 `git add {ctx.bib_file.relative_to(ctx.root_dir)}`"} if is_ignored else None)
    return cr

def check_hardcoded_paths(ctx, ) -> CheckResult:
    """scripts/ 硬编码路径提示（高置信绝对路径，AI 现场判断）

    收敛边界（存在性审计）：通用前缀词表（/home/、/data/、/mnt/ 等）误报面大，
    不再使用。只报告当前机器家目录与工作区根这两个确定性高置信前缀——
    出现即说明路径不可移植，但是否必须改由 AI 按 config.py 约定现场判断，
    故仅 warning 不阻塞。
    """
    cr = CheckResult("scripts/ 硬编码路径提示（高置信绝对路径）")
    if not ctx.scripts_dir.exists():
        cr.add_skipped("数据块未启用：无 scripts/（只写稿、不做分析的项目属正常）")
        return cr

    # 高置信前缀：当前机器家目录 + 工作区根（均来自运行时真实值，非词表）
    prefixes = []
    home = str(Path.home())
    if home and home != "/":
        prefixes.append(home)
    try:
        root = str(ctx.root_dir.resolve())
    except (OSError, RuntimeError):
        root = ""
    if root and root != "/":
        prefixes.append(root)
    prefixes = sorted(set(prefixes), key=len, reverse=True)
    # 前缀后须紧跟路径分隔符/引号/空白等边界，避免 /Users/foo 误命中 /Users/foobar
    patterns = [re.compile(re.escape(p) + r"(?=[/\\'\"\s\)\],]|$)") for p in prefixes]

    found_any = False
    # Python 与 R 脚本都要查：R 里的绝对路径同样不可移植。
    script_files = sorted(
        p for p in ctx.scripts_dir.rglob("*")
        if p.is_file() and p.suffix in (".py", ".R", ".r"))
    for py_file in script_files:
        rel = py_file.relative_to(ctx.root_dir)
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        for lineno, line in enumerate(content.splitlines(), 1):
            stripped = line.strip()
            # 跳过注释和空行
            if stripped.startswith("#") or not stripped:
                continue
            hit = next((p for p, pat in zip(prefixes, patterns) if pat.search(stripped)), None)
            if hit is None:
                continue
            found_any = True
            cr.add(True, {"file": str(rel), "line": lineno, "code": stripped.strip(), "prefix": hit},
                   warning=f"{rel}:L{lineno} 疑似硬编码绝对路径 `{hit}`（不可移植）。AI 现场判断：项目内路径应改用 config.py 中的路径常量",
                   severity="minor",
                       action={"type": "confirm", "target": f"file:{rel}",
                               "instruction": f"确认 L{lineno} 是否为项目内绝对路径；若是，替换为 config.py 中的路径变量"})
    if not found_any:
        cr.add(True, detail={"note": "未检测到高置信硬编码绝对路径"})
    return cr

def check_git_commit_messages(ctx, ) -> CheckResult:
    """最近 5 条 commit message 格式（<领域>/<类型>：<说明>）"""
    cr = CheckResult("最近 commit message 格式（<领域>/<类型>：<说明>）")
    if not ctx.root_dir:
        cr.add(True, detail={"note": "项目根目录未设置"})
        return cr
    # 单仓库形态：限定项目目录，只看本项目提交（全仓库 log 会混入其他项目）
    # 非零返回码同样是非 git / 空仓库的信号——不能只看 `is None`。
    rc, result = run_git_result(ctx, ["log", "--oneline", "-5", "--", "."])
    if rc != 0:
        cr.add(True, detail={"note": "非 git 仓库、尚无 commit 或 git 命令失败"})
        return cr

    # 检测仓库类型：PaperGate 框架 vs 论文项目（统一走 check_shared.is_framework_repo 单一实现）
    is_papergate_repo = is_framework_repo(ctx)

    # 结构校验（形状优先，不绑词表）：<hash> [标识] <类别>/<动作>：<说明>
    # [标识] 前缀必选，与 commit-msg 钩子口径一致（tools/git-hooks/commit-msg）；
    # 标识 = 字母/数字/连字符 1-20 位，大小写不区分。标识是否在 AGENTS.md 清单内
    # 不硬校验（新应用会不断出现，硬清单会误拦）。「领域/类型」词表开放
    # （引用/修正/论文/扩写/适配… 均被实际使用），硬编码词表会对合法 commit
    # 产生大量误报（违反"少参数默认对"），故只校验结构，具体用词人工复核。
    pattern = re.compile(
        r"^[a-f0-9]+\s+\[[A-Za-z0-9-]{1,20}\]\s+(\S+)/(.+?)[:：]"
    )
    lines = result.strip().split("\n")
    lines = [line.strip() for line in lines if line.strip()]
    if not lines:
        cr.add(True, detail={"note": "非 git 仓库或尚无 commit（不视为格式合规）"})
        return cr
    violations = []
    for line in lines:
        if not pattern.match(line):
            violations.append(line)

    if violations:
        detail = "; ".join(v[:60] for v in violations[:3])
        repo_type = "PaperGate 框架" if is_papergate_repo else "论文项目"
        cr.add(True, {"violations": violations},
               warning=f"以下 commit message 不符合 `{repo_type}` 的 `[标识] <领域>/<类型>：<说明>` 格式"
                       f"（缺少 [标识] 前缀或结构不符，与 commit-msg 钩子同口径）: {detail}",
               severity="minor")
    else:
        cr.add(True, detail={"note": f"最近 {len(lines)} 条 commit 格式合规"})
    return cr
