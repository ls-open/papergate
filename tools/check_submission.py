# PaperGate — submission 阶段检查
import re
from pathlib import Path

from check_shared import (
    CheckResult,
    active_package,
    export_package_dirs,
    is_submission_period,
    read_paper,
    run_git,
)
from lib_common import (
    project_root_relative_hint,
    resolve_manuscript_path,
)
from lib_lifecycle import package_has_deliverable


def _is_newer(src, dst) -> bool:
    """src 是否比 dst 新。留 1 秒余量——同一秒内写出的两个文件不该被判成"改了没重跑"。"""
    try:
        return src.stat().st_mtime > dst.stat().st_mtime + 1
    except OSError:
        return False


def _commit_ts(ctx, rel: str) -> int | None:
    """文件最后一次提交的 Unix 时间；不在 git 或从未提交时返回 None。"""
    out = run_git(ctx, ["log", "-1", "--format=%ct", "--", rel])
    try:
        return int(out.strip()) if out and out.strip() else None
    except ValueError:
        return None


def _is_newer_git(ctx, src: Path, dst: Path) -> bool:
    """src 是否比 dst 新：**git 提交时间优先，mtime 兜底**。

    纯 mtime 在 git checkout / 换分支 / 复制目录后会整体重置，把「产物比源稿旧」
    误报成「产物比源稿新」，或反过来。两个文件都干净且都有提交时，提交顺序才是
    它们先后的事实；任一有未提交改动，才退回 mtime（工作区里的真实顺序只有时间戳知道）。
    """
    try:
        s_rel = src.relative_to(ctx.root_dir).as_posix()
        d_rel = dst.relative_to(ctx.root_dir).as_posix()
    except ValueError:
        return _is_newer(src, dst)
    s_dirty = bool(run_git(ctx, ["status", "--porcelain", "--", s_rel]).strip())
    d_dirty = bool(run_git(ctx, ["status", "--porcelain", "--", d_rel]).strip())
    if not s_dirty and not d_dirty:
        s_ts, d_ts = _commit_ts(ctx, s_rel), _commit_ts(ctx, d_rel)
        if s_ts is not None and d_ts is not None:
            return s_ts > d_ts
    return _is_newer(src, dst)


def _unique_format_txt(pkg_dir: Path):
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
    - **判据**：两个文件都干净且都有提交时，比较各自的最后一次 commit 时间；任一有未
      提交改动（或不在 git / 从未提交）时退回 mtime。纯 mtime 在 checkout 后会整体重置，
      提交顺序才是它们先后的事实。
    - `~$` 开头的 Word 锁文件不是产物，排除。
    - 包内 `.txt` 不唯一（或没有）时，只对照内容源，不猜哪份是格式要求。
    - 判不出当前投稿包（多包未指定 active 等）时静默跳过，由投稿包就绪检查点名报错。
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

    if not ctx.paper_md.exists():
        cr.add(True, detail={"note": "write/paper.md 不存在，跳过产物新鲜度检查"})
        return cr
    content_source = ctx.paper_md

    req = _unique_format_txt(pkg)
    hard_gate = is_submission_period(ctx)

    for docx in docxs:
        # 同一个包里不止一份产物：题页有自己的源稿（Title_Page.docx ↔ title_page.md），
        # 拿 paper.md 去卡它只会造出一条假告警。同 stem 的 .md 优先当上游；
        # 没有同名源稿的才是正文导出，上游是内容源 paper.md。
        paired = [m for m in sorted(pkg.glob("*.md"))
                  if m.stem.lower() == docx.stem.lower()]
        upstreams = (paired if paired else [content_source]) + ([req] if req is not None else [])
        stale = [p for p in upstreams if _is_newer_git(ctx, p, docx)]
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
    4. `write/paper.md` 存在（导出与提交的唯一内容源）；
    5. 包内已有 `.docx` 交付稿。没有则记「无法判定」（单源流程在投稿前才导出），
       与 `status` 的「包完整」共用 `package_has_deliverable`，不再出现
       「status 说未完成、check 全绿」的两套口径。

    **合并说明**：原 `export_structure`（目录存在 + 根层无散落文件）已并入本检查。
    两项都判「当前投稿包能不能提交」，同阶段、同对象；拆开时目录缺失会被两边各报
    一条 error，同一个根因两个红。

    CSL 是否挂载/存在归 `csl_path` 检查。声明件无法自动判定，保留一条上位概念提醒；
    只看源稿（交付稿就是它），包内遗留的旧副本会单独报错要求删除。

    阶段感知：非投稿期静默跳过，避免写作/修订期项目被"未投稿却被问投稿包"误报 error。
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
                       f"active = {packages[0].name}")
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

    # 交付稿在不在：与 status 的「包完整」共用 package_has_deliverable。
    # 单源流程允许包内暂时没有 docx（投稿前才导出），那是「无法判定交付件」，
    # 不是「已核查通过」——否则 status 说未完成、check 却全绿，两套口径互相打脸。
    if package_has_deliverable(pkg):
        cr.add(True, {"package": rel_pkg, "deliverable": "present"})
    else:
        cr.add_unverifiable(
            {"package": rel_pkg, "deliverable": None},
            reason=(f"{rel_pkg}/ 内暂无 .docx 交付稿：单源流程在投稿前由 write/paper.md "
                    "生成，本次无法核对交付件本身（status 会显示「尚未准备完整」）；"
                    "导出后重跑本检查即可判定"))

    # 单源之后包内不应再有投稿副本。它不是「多一个文件」，而是同一份内容的第二个
    # 真相源——改了源稿没同步副本，两边就分叉（dissertation 曾整代相差）。
    legacy_copy = pkg / "submission_manuscript.md"
    if legacy_copy.is_file():
        cr.add(False, {"legacy_copy": str(legacy_copy.relative_to(ctx.root_dir))},
               error=f"{rel_pkg}/ 内不应再有 `submission_manuscript.md`：单源后 `write/paper.md` "
                     f"就是交付稿，保留副本会让同一份内容有两个真相源",
               severity="major",
               action={"type": "confirm", "target": str(legacy_copy.relative_to(ctx.root_dir)),
                       "instruction": "删除该副本，用 `papergate.py export write/paper.md` 直接生成交付稿"})

    # 声明件提醒：只看源稿（交付稿就是它）。
    main_content = read_paper(ctx)
    has_decl = bool(_DECLARATION_KEYWORD_RE.search(main_content))
    if has_decl:
        cr.add(True, {"package": rel_pkg, "declarations": "confirmed"})
    else:
        cr.add(True, {"package": rel_pkg, "declarations": "unconfirmed"},
               warning=f"{rel_pkg}/：交稿前请确认声明件已按目标方要求补齐",
               severity="minor")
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

    content = read_paper(ctx)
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
