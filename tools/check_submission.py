# PaperGate — submission 阶段检查
import re
import shutil
from pathlib import Path

from check_shared import (
    CheckResult,
    active_package,
    export_package_dirs,
    is_submission_period,
    run_git,
)
from lib_common import (
    block_marker_issues,
    load_frontmatter,
    project_root_relative_hint,
    read_file,
    resolve_manuscript_path,
    split_frontmatter,
)
from lib_config import project_tags





# 章节标题提取：# N. / ## N.M（与 check_writing 章节定义一致）
CHAPTER_HEADING_PATTERN = re.compile(r"^#{1,2}\s+(\d+(?:\.\d+)?)[.\s]")


def _extract_abstract_from_frontmatter(content: str) -> str:
    """从 frontmatter 摘出 abstract 原文；无则空串。"""
    fm = load_frontmatter(content)
    if not fm or not isinstance(fm, dict):
        return ""
    val = fm.get("abstract")
    if isinstance(val, str):
        return val.strip()
    return ""



def _tagged_targets(tags: list[str], project_name: str) -> set[str]:
    """从标签名提取**已归档的投稿目标**集合（`<项目名>-v<主>.<次>-<目标>-<动作>`）。

    目标名可含连字符（`sage-open`、`cur-psychol`），故按右侧定位：先剥动作
    （`submitted` / `revised-R<n>`），再剥版本号，剩下的即目标名。
    """
    out = set()
    for t in tags:
        m = re.match(rf"^{re.escape(project_name)}-v\d+\.\d+-(.+?)-(?:submitted|revised-R\d+)$", t)
        if m:
            out.add(m.group(1))
    return out


def check_submission_tag(ctx, ) -> CheckResult:
    """投稿标签状态：**当前投稿包**就绪但尚无对应目标的 -submitted 标签 → 投稿动作未完成。

    单仓库合并后无 submit/ 分支，投稿动作 = 打 `<项目名>-v<主>.<次>-<目标>-submitted`。
    判据**按目标核对**，不是"项目里有没有任何 -submitted 标签"：曾投过 A 刊的项目改投
    B 刊后，A 的标签仍然在，只按"有无标签"判会让 B 的包静默漏标（实测踩过：改投轮
    的投稿包始终无标签，check 全程不吭声）。版本号按目标各自起算，故新目标首投均为
    `v1.0`。

    当前目标由 `check_shared.active_package` 解析：配置了 `[submission] active` 就只核对
    它；未配置且只有一个包时核对那一个；未配置但有多个包时逐个核对（多包并存是合法
    状态，不再要求"只留一份"）。投稿包未就绪时由 submission_manuscript 检查负责报错。
    """
    cr = CheckResult("投稿标签状态（当前投稿包就绪需打对应目标标签）")
    if not is_submission_period(ctx):
        cr.add(True, detail={"note": "非投稿期，跳过投稿标签检查"})
        return cr

    packages = export_package_dirs(ctx)
    if not packages:
        cr.add(True, detail={"note": "投稿包未就绪，投稿标签检查由投稿包就绪检查负责"})
        return cr

    pkg = active_package(ctx)
    if pkg is not None:
        targets = [pkg.name]
    elif (ctx.project_config or {}).get("submission_active"):
        # active 指向的目录不存在：由投稿包就绪检查点名报错，这里不重复。
        cr.add(True, detail={"note": "配置的当前投稿包不存在，跳过标签核对"})
        return cr
    else:
        # 多包未指定 active：多包并存本身合法，逐个核对各自目标的标签。
        targets = [p.name for p in packages]

    tags = project_tags(ctx.root_dir)
    tagged = _tagged_targets(tags, ctx.root_dir.name)
    untagged = [t for t in targets if t not in tagged]

    for target in untagged:
        cr.add(False, {"target": target, "tags": tags, "tagged_targets": sorted(tagged)},
               error=(f"投稿包 `export/{target}/` 已就绪但尚无对应标签，投稿动作未完成。"
                      f"投稿动作 = 打标签：`git tag {ctx.root_dir.name}-v1.0-{target}-submitted`"
                      "（版本号按目标各自起算，每个目标首投均为 v1.0）"),
               severity="major",
               action={"type": "confirm", "target": "git:tag",
                       "instruction": (f"确认投稿包完整后运行："
                                       f"git tag {ctx.root_dir.name}-v1.0-{target}-submitted")})
    if not untagged:
        cr.add(True, {"targets": targets, "tagged_targets": sorted(tagged)})
    return cr

def _is_newer(src, dst) -> bool:
    """src 是否比 dst 新。留 1 秒余量——同一秒内写出的两个文件不该被判成"改了没重跑"。"""
    try:
        return src.stat().st_mtime > dst.stat().st_mtime + 1
    except OSError:
        return False


def _unique_requirements_txt(pkg_dir: Path):
    """当前包内唯一的格式要求 `.txt`；没有或不止一个 → None（判不了就不冒充判过）。"""
    txts = [p for p in sorted(pkg_dir.glob("*.txt")) if p.is_file()]
    return txts[0] if len(txts) == 1 else None


def check_export_freshness(ctx, ) -> CheckResult:
    """当前投稿包产物新鲜度：包内每个 `.docx` 必须晚于内容源与格式要求。

    单源改造后没有「源稿 → 投稿副本」这条边：`write/paper.md` 就是唯一内容源，
    直接导出成包内 `.docx`。因此判据收敛为一条确定性的生成关系——

        `write/paper.md`（内容源） + 包内唯一 `.txt`（格式要求） → 包内每个 `.docx`

    上游（`write/paper.md` 或格式要求 `.txt`）比某个 `.docx` 新，说明改了之后没重新
    导出，产物是旧版。投稿期这是硬门禁（error）：投出去的版本不是定稿版本；写作期只
    提示（warning），此时包可能还在准备中。

    边界与取舍：
    - **只用 mtime**：这条边是纯生成关系，同一工作副本里时间戳顺序即真相。git 检出/
      复制会重置时间戳，可能漏报——故写作期只 warning；检出后请以重新导出为准。
    - `~$` 开头的 Word 锁文件不是产物，排除。
    - 包内 `.txt` 不唯一（或没有）时，只对照内容源，不猜哪份是格式要求。
    - 判不出当前投稿包（多包未指定 active 等）时静默跳过，由投稿包就绪检查点名报错。
    - **兼容分支（旧项目仍保留 `submission_manuscript.md`）**：此时以该副本作为
      导出内容源（旧工作流的真实来源），并额外核对「源稿 → 副本」这条边；
      两处过期在投稿期同样按 error 处理——旧工作流不构成放过真问题的理由。
    """
    cr = CheckResult("投稿包产物新鲜度（docx 晚于内容源与格式要求）")
    if not ctx.export_dir.exists():
        cr.add(True, detail={"note": "export/ 不存在，跳过产物新鲜度检查"})
        return cr

    pkg = active_package(ctx)
    if pkg is None:
        cr.add(True, detail={"note": "无唯一当前投稿包，跳过（由投稿包就绪检查负责）"})
        return cr

    docxs = [p for p in sorted(pkg.glob("*.docx")) if not p.name.startswith("~$")]
    if not docxs:
        cr.add(True, detail={"note": f"{pkg.name}/ 内无 .docx 产物"})
        return cr

    legacy_copy = pkg / "submission_manuscript.md"
    legacy_mode = legacy_copy.is_file()
    if legacy_mode:
        content_source = legacy_copy
    else:
        if not ctx.paper_md.exists():
            cr.add(True, detail={"note": "write/paper.md 不存在，跳过产物新鲜度检查"})
            return cr
        content_source = ctx.paper_md

    req = _unique_requirements_txt(pkg)
    hard_gate = is_submission_period(ctx)

    # 兼容分支也要判「源稿 → 副本」这条边：旧项目仍有副本时，副本落后于源稿
    # 同样是「投出去的版本不是定稿版本」，不能因为它是旧工作流就放过。
    if legacy_mode and ctx.paper_md.exists() and _is_newer(ctx.paper_md, content_source):
        rel_copy = str(content_source.relative_to(ctx.root_dir))
        cr.add(False, {"file": rel_copy, "stale": ["write/paper.md"]},
               error=(f"{rel_copy} 比 write/paper.md 旧：改了源稿但没同步投稿副本。"
                      f"投稿副本是源稿的派生件，落后于源稿＝投出去的不是定稿版本"),
               severity="major",
               action={"type": "confirm", "target": rel_copy,
                       "instruction": "把 write/paper.md 的最新内容同步到投稿副本，或改为单源直接导出"})

    for docx in docxs:
        # 同一个包里不止一份产物：题页有自己的源稿（Title_Page.docx ↔ title_page.md），
        # 拿 paper.md 去卡它只会造出一条假告警。同 stem 的 .md 优先当上游；
        # 没有同名源稿的才是正文导出，上游是内容源 paper.md。
        paired = [m for m in sorted(pkg.glob("*.md"))
                  if m.stem.lower() == docx.stem.lower()]
        upstreams = (paired if paired else [content_source]) + ([req] if req is not None else [])
        stale = [p for p in upstreams if _is_newer(p, docx)]
        rel = str(docx.relative_to(ctx.root_dir))
        if not stale:
            cr.add(True, {"file": rel, "stale": []})
            continue
        stale_names = "、".join(str(p.relative_to(ctx.root_dir)) for p in stale)
        msg = (f"{rel} 比上游（{stale_names}）旧：上游改过但产物没重新导出。"
               f"投稿包的 .docx 必须晚于内容源与格式要求 .txt，否则投出去的是旧版")
        action = {"type": "confirm", "target": rel,
                  "instruction": (f"重新导出（见 standards/submission/submission.md）："
                                  f"papergate.py export write/paper.md "
                                  f"-f {req.name if req is not None else '<格式要求.txt>'} "
                                  f"-o {docx.relative_to(ctx.root_dir)}")}
        stale_detail = [str(p.relative_to(ctx.root_dir)) for p in stale]
        if hard_gate:
            cr.add(False, {"file": rel, "stale": stale_detail},
                   error=msg, severity="major", action=action)
        else:
            # 写作期：包可能还在准备中，只提示不阻塞
            cr.add(True, {"file": rel, "stale": stale_detail},
                   warning=msg, severity="minor", action=action)
    return cr

def check_export_engine(ctx, ) -> CheckResult:
    """环境依赖检查（导出引擎 md-to-word 是否可用）。

    引擎换了，检查跟着换：从前查 `quarto` 二进制，现在查 `md-to-word` 命令行。
    查的是「能不能导出」，不是「装了哪个版本」——版本下限由适配层 `export_cli.py`
    在每次导出时把关（那里能问到真实运行的版本，比在这里复制一份下限更难失配）。
    """
    cr = CheckResult("环境依赖检查（导出引擎 md-to-word）")
    found = shutil.which("md-to-word")
    if not found:
        cr.add(False, {"md-to-word": False},
               error="未找到导出引擎 md-to-word（投稿包导出必需）。AI 应提醒用户安装："
                     "pip install 'md-to-word-docx>=3.0,<4'",
               severity="major",
               action={"type": "confirm", "target": "system",
                       "instruction": "在终端中运行 pip install 'md-to-word-docx>=3.0,<4' 安装导出引擎"})
    else:
        cr.add(True, {"md-to-word": True, "path": found})
    return cr

_DECLARATION_KEYWORD_RE = re.compile(
    r"declarations|competing interest|conflict of interest|funding|author contributions|ethical statement|致谢|声明",
    re.IGNORECASE,
)


def check_submission_manuscript(ctx, ) -> CheckResult:
    """当前投稿包就绪检查（包目录 + `write/paper.md` + 柔性声明提醒）。

    单源改造后 `write/paper.md` 是唯一内容源，交付稿不再另存一份
    `submission_manuscript.md`。因此本检查只确认「当前包可以导出/提交」：

    1. `export/` 存在，且根层只有子目录（散落文件说明产物没进目标包）；
    2. `export/` 下有投稿包目录；
    3. 能选出**唯一当前包**（`[submission] active` 指定，或未配置且只有一个包）；
       多包并存却未指定 active → error，并给出配置写法；
    4. `write/paper.md` 存在（导出与提交的唯一内容源）。

    **合并说明**：原 `export_structure`（目录存在 + 根层无散落文件）已并入本检查。
    两项都判「当前投稿包能不能提交」，同阶段、同对象；拆开时目录缺失会被两边各报
    一条 error，同一个根因两个红。

    CSL 是否挂载/存在归 `csl_path` 检查。声明件无法自动判定，保留一条上位概念提醒；
    源稿或包内旧副本（兼容期）任一处出现声明关键词即视为已覆盖。

    阶段感知：非投稿期静默跳过，避免审查期项目被"未投稿却被问投稿包"误报 error。
    """
    cr = CheckResult("投稿包就绪检查（目录 + 当前包 + write/paper.md + 声明件提醒）")
    if not is_submission_period(ctx):
        cr.add(True, detail={"note": "非投稿期，跳过投稿包就绪检查"})
        return cr

    # 目录缺失先在这里报一次并给自动修复：此前 export_structure 与本检查各报一条
    # 同一根因（「还没建包」）的 error，读者只会看到两个红，不知道是一个问题。
    if not ctx.export_dir.exists():
        cr.add(False, {"exists": False},
               error="export/ 不存在（投稿包未创建，投稿期必须存在）",
               severity="major",
               action={"type": "auto", "target": "export/",
                       "instruction": "创建 export/ 目录（mkdir -p export）"})
        return cr

    # 根层只允许子目录：散落文件说明有人把产物直接丢在 export/ 下，没有进目标包。
    stray_files = [f for f in ctx.export_dir.iterdir()
                   if f.is_file() and f.name not in (".gitkeep", ".DS_Store")]
    if stray_files:
        file_list = ", ".join(f.name for f in stray_files)
        cr.add(False, {"stray_files": [f.name for f in stray_files]},
               error=f"export/ 根目录下不应直接放置文件（{file_list}）。文件应放在对应子目录下",
               severity="major",
               action={"type": "confirm", "target": "export/",
                       "instruction": f"将 {'/'.join(f.name for f in stray_files)} 移出 export/ 根目录。投稿包放在 <目标>/ 下"})

    packages = export_package_dirs(ctx)
    if not packages:
        cr.add(False, {"exists": False},
               error=("投稿期要求当前投稿包就绪，但 export/ 下没有投稿包目录。"
                      "导出交付稿到 `export/<目标>/` 后再提交"),
               severity="major",
               action={"type": "confirm", "target": "export/",
                       "instruction": ("创建投稿包目录并导出："
                                       "papergate.py export write/paper.md "
                                       "-f <格式要求.txt> -o export/<目标>/<名>.docx")})
        return cr

    configured = (ctx.project_config or {}).get("submission_active") or ""
    names = "、".join(p.name for p in packages)
    if len(packages) > 1 and not configured:
        config_hint = ("[submission]\n"
                       f"active = {packages[0].name}\n"
                       f"targets = {', '.join(p.name for p in packages)}")
        cr.add(False, {"packages": [p.name for p in packages], "active": ""},
               error=(f"export/ 下有多个投稿包（{names}），无法确定当前投稿包。"
                      "请在 .papergate_config 指定当前目标：\n" + config_hint),
               severity="major",
               action={"type": "confirm", "target": ".papergate_config",
                       "instruction": ("在 .papergate_config 增加：\n" + config_hint)})
        return cr

    pkg = active_package(ctx)
    if pkg is None:
        cr.add(False, {"packages": [p.name for p in packages], "active": configured},
               error=(f"配置的当前投稿包 `[submission] active = {configured}` 在 "
                      f"export/ 下不存在（现有：{names}）。修正配置或创建该目标包"),
               severity="major",
               action={"type": "confirm", "target": ".papergate_config",
                       "instruction": f"把 [submission] active 改为现有目标之一（{names}）"})
        return cr

    rel_pkg = str(pkg.relative_to(ctx.root_dir))
    if not ctx.paper_md.exists():
        cr.add(False, {"package": rel_pkg, "paper": False},
               error=(f"当前投稿包 `{rel_pkg}/` 已就绪，但内容源 `write/paper.md` 不存在。"
                      "单源模式下 paper.md 是唯一交付内容源"),
               severity="major",
               action={"type": "confirm", "target": "write/paper.md",
                       "instruction": "在 write/paper.md 完成正文后再导出投稿包"})
        return cr

    cr.add(True, {"package": rel_pkg, "paper": "write/paper.md"})

    # 兼容期遗留：单源之后包内不应再有投稿副本。它不是「多一个文件」，而是同一份内容
    # 的第二个真相源——改了源稿没同步副本，两边就分叉（dissertation 曾整代相差）。
    legacy_copy = pkg / "submission_manuscript.md"
    if legacy_copy.is_file():
        cr.add(True, {"legacy_copy": str(legacy_copy.relative_to(ctx.root_dir))},
               warning=f"{rel_pkg}/ 内仍有 `submission_manuscript.md`（单源之前的投稿副本）。"
                       f"单源后应删除它，直接由 `write/paper.md` 导出；保留会让同一份内容有两个真相源",
               severity="minor",
               action={"type": "confirm", "target": str(legacy_copy.relative_to(ctx.root_dir)),
                       "instruction": "删除该副本，用 `papergate.py export write/paper.md` 直接生成交付稿"})

    # 声明件提醒：源稿 + 包内旧副本（兼容期）任一处出现声明关键词即视为已覆盖。
    main_content = read_file(ctx.paper_md)
    copy_content = read_file(legacy_copy) if legacy_copy.is_file() else ""
    has_decl = (bool(_DECLARATION_KEYWORD_RE.search(main_content))
                or bool(_DECLARATION_KEYWORD_RE.search(copy_content)))
    if has_decl:
        cr.add(True, {"package": rel_pkg, "declarations": "confirmed"})
    else:
        cr.add(True, {"package": rel_pkg, "declarations": "unconfirmed"},
               warning=f"{rel_pkg}/：交稿前请确认声明件已按目标方要求补齐",
               severity="minor")
    return cr

def check_git_tag_naming(ctx, ) -> CheckResult:
    """git tag 命名规范检查（AGENTS.md §四统一格式，只检查本项目前缀的标签）。

    单仓库全局命名空间统一格式: <项目名>-v<主>.<次>-<目标>-<动作>
    - submitted: <项目名>-v1.0-<目标>-submitted
    - revised: <项目名>-v1.1-<目标>-revised-R<n>
    旧无前缀格式（v1.0-<目标>-submitted）已迁移，不做兼容。
    """
    cr = CheckResult("git tag 命名规范")
    prefix = ctx.root_dir.name + "-"
    tags = run_git(ctx, ["tag", "--list", prefix + "*"])
    if tags is None:
        cr.add(False, error="git 命令执行失败，可能不在 git 仓库或 git 未安装",
               severity="major")
        return cr
    if not tags:
        cr.add(True, detail={"note": "无本项目 git tag（投稿前正常）"})
        return cr

    submitted_pat = re.compile(re.escape(prefix) + r"v\d+\.\d+-[\w-]+-submitted$")
    revised_pat = re.compile(re.escape(prefix) + r"v\d+\.\d+-[\w-]+-revised-R\d+$")
    for tag in sorted(tags.splitlines()):
        if submitted_pat.match(tag) or revised_pat.match(tag):
            cr.add(True, {"tag": tag, "valid": True})
        else:
            # 投稿期检查仅在 --stage submission 或 --all 时运行，直接 error
            cr.add(False, {"tag": tag, "valid": False},
                   error=f"tag `{tag}` 不符合统一格式 `<项目名>-v<主>.<次>-<目标>-<动作>`（如 {prefix}v1.0-sage-open-submitted）",
                   severity="major")
    return cr

def check_csl_path(ctx, ) -> CheckResult:
    """CSL 路径检查（单源：只读 `write/paper.md` 的 `csl:` 字段，分阶段语义）。

    - 投稿期（含 --all 且存在投稿痕迹）：校验 `paper.md` 的 `csl:` 指向的 CSL
      文件真实存在，不存在即报错（major）。解析口径 = **渲染器的口径**：绝对路径，
      或相对**稿件所在目录**（即 `write/`）。共用 `lib_common.resolve_manuscript_path`。
    - 写作期 / 修订期：**不要求** CSL 文件存在（还没到导出时）。若挂了 `csl:`，
      提示"到投稿期再挂/补齐"；挂了且文件存在，也提示建议到投稿期再挂，避免提前
      挂载后被遗忘、导出用错样式。均为 warning，不阻塞。

    单源改造后交付稿就是 `write/paper.md`，不再扫描任何
    `submission_manuscript.md` 副本——否则同一份内容会在源稿与旧副本上各判一次。
    """
    cr = CheckResult("CSL 路径检查（paper.md 的 csl 字段）")
    if not ctx.paper_md.exists():
        cr.add(True, detail={"note": "write/paper.md 不存在，跳过"})
        return cr

    content = read_file(ctx.paper_md)
    m = re.search(r"^csl\s*:\s*(.+)$", content, re.MULTILINE) if content else None
    if not m:
        cr.add(True, detail={"note": "write/paper.md 无 csl 字段（跳过）"})
        return cr

    rel = str(ctx.paper_md.relative_to(ctx.root_dir))
    csl_path = m.group(1).strip().strip("'\"").strip()
    # 解析口径与引擎一致：相对 paper.md 所在目录（write/）。共用 lib_common 的同一函数，
    # 避免"投稿检查放行、导出预检拒绝"这种两个检查互相打架的局面。
    resolved, how = resolve_manuscript_path(csl_path, ctx.paper_md)
    hint = project_root_relative_hint(csl_path, ctx.paper_md)

    if is_submission_period(ctx):
        if how:
            cr.add(True, {"file": rel, "csl": csl_path, "exists": True})
        else:
            cr.add(False, {"file": rel, "csl": csl_path, "resolved": str(resolved)},
                   error=(f"{rel} 的 `csl:` 指向的 CSL 文件不存在：`{csl_path}`。"
                          f" 写绝对路径，或写相对**稿件所在目录**（write/）的路径"
                          f"（渲染器只认这两种）。"
                          + (f" {hint}" if hint else "")),
                   severity="major",
                   action={"type": "confirm", "target": rel,
                           "instruction": f"修正 {rel} 的 csl 字段，使其指向真实存在的 CSL 文件"})
        return cr

    # 写作期 / 修订期：单源后 csl 只能挂在源稿上，挂了且文件在就是正常状态，
    # 不再提示"到投稿期再挂"（那句来自副本时代，现在会误导）。
    if how:
        cr.add(True, {"file": rel, "csl": csl_path, "exists": True})
    else:
        cr.add(True, {"file": rel, "csl": csl_path, "exists": False},
               warning=(f"{rel} 挂载了 `csl:` 字段 `{csl_path}`，但对应的 CSL 文件当前不存在——"
                        "导出会失败，先补上文件"
                        + (f"（{hint}）" if hint else "")),
               severity="minor")
    return cr

# 论文侧稿件的对象引用统一用开头带 `%%` 的文本，具体组合与顺序按原样传，不在这里另设一套写法。

# 头部样式行的候选名（中文 / 英文两种写法，引擎两种都认）。长的放前面，
# 否则 `%% Abstract` 会把 `%% Abstract Title` 当成自己。
_HEADER_STYLES = {
    # 单源之后标题与参考文献标题也走样式行（YAML 写这两项会被导出预检挡下）
    "title": ("论文标题", "Title"),
    "references_title": ("参考文献标题", "References Title"),
    "keywords": ("关键词", "Keywords"),
    "abstract": ("摘要", "Abstract"),
    "abstract_title": ("摘要标题", "Abstract Title"),
}
# 裸关键词行（写作 `关键词：…` / `Keywords: …`，允许加粗记号）
_KEYWORDS_LINE_RE = re.compile(r"^\s*\*{0,2}(?:关键词|Keywords)\*{0,2}\s*[:：]")


# 所有头部样式名放在**一个**正则里、长名在前：`%% Abstract Title` 必须先被认成
# `Abstract Title`，否则 `Abstract` 会先吃到它、把摘要标题当成摘要正文（`摘要` 与
# `摘要标题` 同理）。名字后面跟空白或行尾收口——中文名用 `\b` 收不住。
_HEADER_NAMES = sorted({n for names in _HEADER_STYLES.values() for n in names},
                       key=len, reverse=True)
_STYLE_LINE_RE = re.compile(
    rf"^%%\s*(?P<name>{'|'.join(re.escape(n) for n in _HEADER_NAMES)})(?=\s|$)",
    re.MULTILINE)


def _has_style_line(content: str, key: str) -> bool:
    return any(m.group("name") in _HEADER_STYLES[key]
               for m in _STYLE_LINE_RE.finditer(content))


def _has_bare_keywords(content: str) -> bool:
    """`关键词：…` 行没写成 `%% Keywords` 样式行。"""
    for line in content.splitlines():
        if line.lstrip().startswith("%%"):
            continue
        if _KEYWORDS_LINE_RE.match(line):
            return True
    return False


def check_header_wrap(ctx, ) -> CheckResult:
    """交付稿头部样式行检查（标题 / 摘要 / 关键词）。

    交付稿的摘要与关键词必须写成 `%% 样式名 内容` 样式行，不能只挂在 YAML 里——
    导出引擎把 YAML 的 title/abstract/keywords 一律挡下（YAML 没有位置，排不出顺序）。

    单源模式下交付稿就是 `write/paper.md`，直接查它。兼容期若当前投稿包仍保留
    旧副本 `submission_manuscript.md`，则继续查那份副本（避免迁移中的项目被两边
    各判一次）；只认 `active_package` 选出的当前包，不扫全树。
    """
    cr = CheckResult("交付稿头部包裹检查（标题 / 摘要 / 关键词）")
    pkg = active_package(ctx)
    legacy_copy = pkg / "submission_manuscript.md" if pkg is not None else None
    manuscripts = []
    single_source = False
    if legacy_copy is not None and legacy_copy.is_file():
        manuscripts = [legacy_copy]
    elif ctx.paper_md.exists():
        # 没有旧副本时，源稿本身就是交付稿。
        manuscripts = [ctx.paper_md]
        single_source = True
    if not manuscripts:
        cr.add(True, detail={"note": "无交付稿（跳过；投稿期由投稿包就绪检查负责报错）"})
        return cr

    src_content = read_file(ctx.paper_md) if ctx.paper_md and ctx.paper_md.exists() else ""
    src_fm, _ = split_frontmatter(src_content)
    src_has_keywords = bool(src_fm) and bool(re.search(r"^keywords\s*:", src_fm, re.MULTILINE))
    src_has_abstract = bool(_extract_abstract_from_frontmatter(src_content))

    for ms in manuscripts:
        content = read_file(ms)
        rel_path = str(ms.relative_to(ctx.root_dir))
        fm_text, _ = split_frontmatter(content)
        yaml_keywords = bool(fm_text) and bool(re.search(r"^keywords\s*:", fm_text, re.MULTILINE))
        yaml_abstract = bool(_extract_abstract_from_frontmatter(content))

        kw_wrap = _has_style_line(content, "keywords")
        abs_wrap = _has_style_line(content, "abstract")
        abs_title_wrap = _has_style_line(content, "abstract_title")
        bare_keywords = _has_bare_keywords(content)

        errors_before = len(cr.error_items)

        def _fail(what, detail, error, instruction):
            cr.add(False, {"file": rel_path, "issue": what, **detail},
                   error=f"{rel_path} {error}",
                   severity="major",
                   action={"type": "confirm", "target": rel_path, "instruction": instruction})

        if bare_keywords:
            _fail("bare_keywords", {"bare_keywords": True},
                  "有关键词行没写成 `%% Keywords` 样式行——它将以正文样式出现"
                  "（字号/缩进都按正文走，外观上不容易看出来）",
                  "改成一行：\n%% Keywords 关键词1；关键词2；关键词3")
        need_kw = True if single_source else (yaml_keywords or src_has_keywords)
        need_abs = True if single_source else (yaml_abstract or src_has_abstract)
        if single_source:
            # 单源后标题与参考文献标题也必须是样式行（YAML 写这两项会被预检挡下）。
            # 学位论文例外：题目在封面，正文从摘要起，不在正文里重复。
            is_dissertation = (ctx.project_config.get("doc_kind") or "").strip().lower() == "dissertation"
            if not _has_style_line(content, "title") and not is_dissertation:
                _fail("title_missing", {"style_line": "论文标题"},
                      "缺少 `%% 论文标题` 样式行——单源模式下论文标题必须写在正文",
                      "在稿件开头补一行：\n%% 论文标题 <论文标题>")
            if not _has_style_line(content, "references_title"):
                _fail("references_title_missing", {"style_line": "参考文献标题"},
                      "缺少 `%% 参考文献标题` 样式行——参考文献段标题不会出现",
                      "在参考文献前补一行：\n%% 参考文献标题 References")
        if need_kw and not kw_wrap:
            _fail("keywords_missing", {"yaml_keywords": yaml_keywords, "src_has_keywords": src_has_keywords},
                  "的关键词没有 `%% Keywords` 样式行——YAML keywords 不参与排版（引擎直接挡下），"
                  "导出的 docx 将不显示关键词",
                  "在投稿副本正文补上：\n%% Keywords 关键词1；关键词2；关键词3")
        if need_abs and not abs_wrap:
            _fail("abstract_missing", {"yaml_abstract": yaml_abstract, "src_has_abstract": src_has_abstract},
                  "的摘要没有 `%% Abstract` 样式行——YAML abstract 不参与排版"
                  "（引擎直接挡下，位置也无从指定），导出的 docx 将不显示摘要",
                  "把摘要改成样式行：\n%% Abstract Title 摘要\n\n%% Abstract 摘要正文…")

        if len(cr.error_items) > errors_before:
            continue
        if abs_wrap and not abs_title_wrap:
            cr.add(True, {"file": rel_path, "abstract_title_wrap": False},
                   warning=f"{rel_path} 的摘要只有正文样式行，没有 `%% Abstract Title`："
                           f"产物里不会有摘要标题段（模板定义了「摘要标题」样式也会闲置）",
                   severity="minor")
        else:
            cr.add(True, {"file": rel_path, "keywords_wrap": kw_wrap, "abstract_wrap": abs_wrap,
                          "abstract_title_wrap": abs_title_wrap, "note": "头部样式行正常"})
    return cr


def check_submission_requirements_archive(ctx, ) -> CheckResult:
    """投稿要求存档检查：当前投稿包目录下是否存在 submission_requirements.md。

    当前包内无 submission_requirements.md → minor warning。
    该文件是目标方（期刊 / 学位授予单位）投稿要求的**人读存档**：字数限制、摘要格式、
    声明项、引用风格、图表要求等，供后续审计与修订复用（由叙事审计 §4 生成）。
    命名不带"期刊"——学位论文没有期刊，但同样需要这份存档。

    设计边界：只查存在性（确定性），不解析内容——内容质量由审计流程保证。
    """
    cr = CheckResult("投稿要求存档（当前投稿包/submission_requirements.md）")
    if not is_submission_period(ctx):
        cr.add(True, detail={"note": "非投稿期，跳过投稿要求存档检查"})
        return cr
    if not ctx.export_dir.exists():
        cr.add(True, detail={"note": "export/ 不存在，跳过投稿要求存档检查"})
        return cr

    pkg = active_package(ctx)
    if pkg is None:
        cr.add(True, detail={"note": "无唯一当前投稿包，跳过投稿要求存档检查"})
        return cr

    req_file = pkg / "submission_requirements.md"
    rel_pkg = str(pkg.relative_to(ctx.root_dir))
    if req_file.exists():
        cr.add(True, {"package_dir": rel_pkg, "requirements_archive": True})
    else:
        cr.add(True, {"package_dir": rel_pkg, "requirements_archive": False},
               warning=(f"{rel_pkg}/ 缺少 `submission_requirements.md`（投稿要求存档）。"
                        f" 建议整理目标方的字数限制、Abstract 格式、声明项、引用风格等要求写入此文件，"
                        " 供后续修订复用（审查协议由技能提供）"),
               severity="minor",
               action={"type": "confirm", "target": f"{rel_pkg}/submission_requirements.md",
                       "instruction": (f"在 {rel_pkg}/ 创建 submission_requirements.md，"
                                       f"整理目标方的投稿要求（字数/Abstract/声明项/引用风格/图表格式）")})
    return cr


# `generation_log.md` 的四个小节：标准里的小节名 → 认得的同义写法（任一命中即可）
GENERATION_LOG_SECTIONS = {
    "适配项": ("适配项",),
    "4 点渲染抽查结论": ("渲染抽查", "渲染检查", "渲染核对"),
    "自检警告逐条结论": ("自检警告", "警告逐条", "警告结论"),
    "产出清单 + 投稿系统操作项": ("产出清单", "上传清单", "操作项"),
}


def check_generation_log(ctx, ) -> CheckResult:
    """投稿留痕：投稿包下是否有 `generation_log.md`，四节是否齐全。

    standards/submission/submission.md 把它定为投稿包**必写**，且是「该看的看过、
    该判的判过」的唯一验收痕迹。四节里有两节记的正是确定性检查判不出来的东西
    （渲染抽查、自检警告逐条结论）——这份文件在，那些判断才有落点。

    判定分两档，理由是两者确定性不同：

    - **文件不在 → error**。投稿期、投稿包已就绪，却没有任何验收痕迹，
      投稿门禁等于空转。
    - **文件在、缺某节 → warning**。小节标题是自由措辞，同义写法很多，
      按字面硬卡会误伤，提示补齐比阻断更合适。

    写的内容对不对判不了，交人工与审稿。
    """
    cr = CheckResult("投稿留痕 generation_log.md（四节齐全）")
    if not is_submission_period(ctx):
        cr.add(True, detail={"note": "非投稿期，跳过投稿留痕检查"})
        return cr
    if not ctx.export_dir.exists():
        cr.add(True, detail={"note": "export/ 不存在，跳过投稿留痕检查"})
        return cr

    pkg = active_package(ctx)
    if pkg is None:
        cr.add(True, detail={"note": "无唯一当前投稿包，跳过投稿留痕检查"})
        return cr

    rel_pkg = str(pkg.relative_to(ctx.root_dir))
    log_file = pkg / "generation_log.md"
    if not log_file.exists():
        cr.add(False, {"package_dir": rel_pkg, "generation_log": False},
               error=(f"{rel_pkg}/ 缺少 `generation_log.md`。投稿包里它是唯一能证明"
                      "「该看的看过、该判的判过」的痕迹，不能省"),
               action={"type": "confirm", "target": f"{rel_pkg}/generation_log.md",
                       "instruction": "按 standards/submission/submission.md §五 建四节："
                                      "适配项 / 4 点渲染抽查结论 / 自检警告逐条结论 / "
                                      "产出清单与投稿系统操作项"})
        return cr

    headings = [ln.lstrip("#").strip() for ln in
                log_file.read_text(encoding="utf-8", errors="ignore").splitlines()
                if ln.lstrip().startswith("#")]
    missing = [name for name, alts in GENERATION_LOG_SECTIONS.items()
               if not any(alt in h for h in headings for alt in alts)]
    cr.add(not missing, {"package_dir": rel_pkg, "missing_sections": missing},
           warning=(f"{rel_pkg}/generation_log.md 缺小节：{'、'.join(missing)}"
                    "（若用了别的标题写法可忽略）") if missing else None,
           severity="minor")
    return cr


def check_block_separation(ctx, ) -> CheckResult:
    """块级标记与正文的空行分隔（写作期 warning / 投稿期 error 硬门禁）。

    标记（公式 / 分页短代码 / 围栏块 / 表格 / 图片行）与正文粘在一起时，引擎按行分段的
    规则会把它们并进相邻段落：标题被吞成正文、围栏块与表格整块退化成字面文本——产物
    静默走形，链路上不报任何错。哪一侧需要空行按标记各异（不对称），判据表见
    lib_common.block_marker_issues。检测规则本身只有那一份，本函数只负责取文件与分阶段定级。
    """
    cr = CheckResult("块级标记与正文的空行分隔")
    # 源稿始终扫；兼容期若当前包仍保留旧副本，投稿期一并扫（写作期不扫副本，
    # 查旧导出稿只会报出与源稿无关的陈旧问题）。
    files_to_check = [ctx.paper_md]
    if is_submission_period(ctx):
        pkg = active_package(ctx)
        legacy_copy = pkg / "submission_manuscript.md" if pkg is not None else None
        if legacy_copy is not None and legacy_copy.is_file():
            files_to_check.append(legacy_copy)

    all_issues: list = []
    for md_file in files_to_check:
        if not md_file.exists():
            continue
        content = read_file(md_file)
        if not content:
            continue
        rel = str(md_file.relative_to(ctx.root_dir))
        all_issues.extend((rel, no, why) for no, why in block_marker_issues(content))

    if all_issues:
        sample = "; ".join(f"{f}:L{lineno}（{why}）" for f, lineno, why in all_issues[:5])
        msg = (f"发现 {len(all_issues)} 处块级标记与正文没隔开：{sample}。"
               f"导出时它们会被并进相邻段落（标题被吞成正文、表格与围栏块退化成字面文本）。"
               f"在标记与正文之间补空行即可，写法见 md-to-word --guide")
        first_file, first_line, _ = all_issues[0]
        action = {"type": "auto", "target": first_file,
                  "instruction": f"在 {first_file} 第 {first_line} 行把块级标记与正文用空行隔开"}
        # 分阶段严重性：写作期提示即可（不打断行文），投稿期硬门禁
        if is_submission_period(ctx):
            cr.add(False, {"issues": all_issues}, error=msg, severity="major", action=action)
        else:
            cr.add(False, {"issues": all_issues}, warning=msg, severity="minor", action=action)
    else:
        cr.add(True, detail={"note": "块级标记与正文均已隔开空行"})
    return cr





