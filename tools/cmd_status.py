"""状态与字数命令：status / wordcount。"""
from __future__ import annotations

import json
import sys
import time
import lib_manifest

from pathlib import Path

from cmd_common import (
    _STATUS_PROTECTED_KEYS,
    _skill_report,
)
from lib_common import parse_bib_entries, count_paper_body_words, read_file
from lib_config import (
    detect_status,
    find_project_root,
    load_config,
    project_tags,
    run_git,
    run_git_result,
)


def _apply_skill_status(project_root: Path, status_info: dict, report=None) -> dict:
    """把已装技能的状态补充钩子合进 status_info。

    核心只判粗阶段（如配置声明 `stage = review` 或外部技能目录 `review/sessions/` 非空 → 审查期）；
    审查内部进度怎么解读属于技能知识，不该写进核心的 detect_status。技能没装就用核心的粗判定，不报错。
    """
    from skill_loader import load_entry_function

    report = report or _skill_report()
    for spec, hook in report.status_hooks():
        try:
            func = load_entry_function(hook.entry, hook.function)
            override = func(project_root, status_info)
        except Exception as exc:  # 技能坏了不拖垮 status，但要看得见
            print(f"提示：技能 {spec.name} 的状态钩子执行失败，已忽略（{exc}）", file=sys.stderr)
            continue
        if isinstance(override, dict):
            status_info.update({k: v for k, v in override.items()
                                if k not in _STATUS_PROTECTED_KEYS})
    return status_info


def show_status(json_output: bool = False):
    """显示当前项目状态概览"""
    cwd = Path.cwd()
    project_root = find_project_root(cwd)
    if project_root is None:
        print("错误：当前目录不在任何 PaperGate 项目内（未找到 .papergate_config）")
        print("提示：切换到项目目录，或用 'papergate list' 查看所有项目")
        sys.exit(1)

    # 用 load_config 代替内联 configparser 读取（load_config 内部捕获异常）
    config = load_config(project_root)
    name = project_root.name

    # 阶段推断（共用一次 detect_status 与 _skill_report 调用，避免重复执行 git / 技能扫描）
    skill_report = _skill_report()
    status_info = detect_status(project_root)
    status_info = _apply_skill_status(project_root, status_info, skill_report)
    stage = status_info.get("stage", "?")

    # git 状态（统一 run_git；非 git 仓库返回 None）
    # 非 git 目录下 git 仍会执行，只是以 128 退出、stdout 为空——必须看返回码，
    # 否则「git 不可用」会被显示成「(无分支)」。
    rc, branch = run_git_result(project_root, ["branch", "--show-current"])
    if rc != 0:
        branch = "(git 不可用)"
    elif not branch:
        branch = "(无分支)"
    last_commit = run_git(project_root, ["log", "--oneline", "-1"]) or ""
    recent_commits = (run_git(project_root, ["log", "--oneline", "-3"]) or "").split("\n")
    # 单仓库：status 限定项目目录（全仓库 status 会混入其他项目的改动）
    porcelain = run_git(project_root, ["status", "--porcelain", "--", "."]) or ""
    dirty = bool(porcelain)
    # 单仓库：标签按项目前缀过滤（全局命名空间）
    tags_raw = "\n".join(project_tags(project_root))
    tags = tags_raw or ""

    # 文献统计
    bib_file = config["bib_file"]
    notes_dir = config["notes_dir"]
    pdfs_dir = config["pdfs_dir"]

    bib_content = bib_file.read_text(encoding="utf-8", errors="ignore") if bib_file.exists() else ""
    bib_count = len(parse_bib_entries(bib_content))
    notes_count = len(list(notes_dir.glob("*.md"))) if notes_dir.exists() else 0
    pdfs_count = len(list(pdfs_dir.glob("*.pdf"))) if pdfs_dir.exists() else 0

    # paper.md 统一次数计算
    paper_md = config["write_dir"] / "paper.md"
    paper_words = count_paper_words(paper_md)

    # research-plan
    plan = config["write_dir"] / "research-plan.md"
    plan_exists = plan.exists()

    # review sessions
    sessions_dir = project_root / "review" / "sessions"
    sessions = []
    if sessions_dir.exists() and any(sessions_dir.iterdir()):
        sessions = sorted([d.name for d in sessions_dir.iterdir() if d.is_dir()])

    # Zotero 集合配置（load_config 已含 zotero_collection_key）
    zotero_key = config.get("zotero_collection_key")
    zotero_configured = bool(zotero_key) and zotero_key not in ("TODO_FILL_ME", "TODO")

    # check 摘要 — 仅从 JSON 文件读。不存在则显式标记"未运行"
    # 路径口径必须与落盘方一致：check_shared.build_context 用 results_dir/diagnostics，
    # 故此处同样从 config 派生（硬编码 results/ 会让覆盖 results_dir 的项目永远显示"未运行"）
    check_errors = "—"
    check_warnings = "—"
    check_stale = True
    check_stage = "—"
    check_generated_at = "—"
    results_dir_cfg = config.get("results_dir")
    check_json_path = ((results_dir_cfg or (project_root / "results"))
                       / "diagnostics" / "papergate_check.json")
    if check_json_path.exists():
        try:
            with open(check_json_path, "r", encoding="utf-8") as f:
                check_data = json.load(f)
            check_errors = str(len(check_data.get("errors", [])))
            check_warnings = str(len(check_data.get("warnings", [])))
            check_stage = check_data.get("stage", "—")
            check_generated_at = time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(check_json_path.stat().st_mtime))
            # 检查缓存是否过时：比对 git HEAD 时间戳
            check_mtime = check_json_path.stat().st_mtime
            head_time_str = run_git(project_root, ["log", "-1", "--format=%ct"])
            if head_time_str:
                head_ts = int(head_time_str.strip())
                check_stale = check_mtime < head_ts
            else:
                check_stale = False
        except (OSError, json.JSONDecodeError):
            # 损坏/不可读 ≠ 0 错误（见 README §三「判定不了 ≠ 没问题」）
            check_errors = "?"
            check_warnings = "?"
            check_stage = "?"

    # AI hints 的错误数口径：未运行（"—"）记 0（另有 stale 提示兜底）；
    # 结果不可读（"?"）传 None，由 _build_status_hints 升级为 critical 提示。
    check_errors_hint: int | None = None if check_errors == "?" else (
        int(check_errors) if check_errors.isdigit() else 0)

    # === 结果时效：manifest 产出是否由最新代码/输入产出（复用 lib_manifest 判定）===
    # 只读展示；过期判定与 scripts_structure.check_results_manifest 共享同一原语。
    # 数据采集快照数归入 snapshot_total（"旧"是快照的正常属性，不提示重跑）。
    # 下方按「有 manifest」重赋值为异构 dict（计数 int / 明细 list）；不标注时
    # mypy 会把类型钉在首个字面量上（dict[str, bool]），重赋值与读取全部报错
    results_fresh: dict = {"manifest_available": False}
    if results_dir_cfg and results_dir_cfg.exists():
        manifest_data = lib_manifest.load_manifest(results_dir_cfg)
        manifest_entries = {}
        if manifest_data and isinstance(manifest_data.get("entries"), dict):
            manifest_entries = manifest_data["entries"]
        analysis = {rel: e for rel, e in manifest_entries.items()
                    if isinstance(e, dict) and (e.get("kind") or "analysis") == "analysis"}
        if analysis:
            table_map = lib_manifest.load_table_map(results_dir_cfg)
            current_list, stale_list, missing_list = [], [], []
            for rel, entry in sorted(analysis.items()):
                if not (project_root / rel).exists():
                    missing_list.append({"output": rel,
                                         "tables": lib_manifest.tables_for_output(table_map, rel)})
                    continue
                stale_deps = lib_manifest.stale_deps_for(project_root, entry)
                if stale_deps:
                    stale_list.append({
                        "output": rel,
                        "script": entry.get("script"),
                        "generated_at": entry.get("generated_at"),
                        "stale_deps": sorted(set(stale_deps)),
                        "tables": lib_manifest.tables_for_output(table_map, rel),
                    })
                else:
                    current_list.append(rel)
            results_fresh = {
                "manifest_available": True,
                "analysis_total": len(analysis),
                "snapshot_total": sum(1 for e in manifest_entries.values()
                                      if isinstance(e, dict) and e.get("kind") == "snapshot"),
                "current": len(current_list),
                "stale_count": len(stale_list),
                "stale": stale_list,
                "missing_output": missing_list,
            }

    # === JSON 输出（AI 友好） ===
    if json_output:
        status = {
            "project": {
                "name": name,
                "path": str(project_root),
                "stage": stage,
                "substage": status_info.get("substage"),
                "substage_label": status_info.get("substage_label"),
                "evidence": status_info.get("evidence", []),
                "checks": status_info.get("checks", []),
                "next_step": status_info.get("next_step"),
            },
            "git": {
                "branch": branch,
                "last_commit": last_commit,
                "recent_commits": recent_commits,
                "dirty": dirty,
                "tags": tags.split("\n") if tags else [],
            },
            "literature": {
                "bib_count": bib_count,
                "notes_count": notes_count,
                "pdfs_count": pdfs_count,
            },
            "paper": {
                "exists": paper_md.exists(),
                "words": paper_words,
            },
            "research_plan": {
                "exists": plan_exists,
            },
            "review": {
                "sessions_count": len(sessions),
                "latest_session": sessions[-1] if sessions else None,
            },
            "zotero": {
                "configured": zotero_configured,
                "collection_key": zotero_key,
            },
            "check": {
                "errors": check_errors,
                "warnings": check_warnings,
                "stage": check_stage,
                "generated_at": check_generated_at,
                "stale": check_stale,
            },
            "results": results_fresh,
            "ai_hints": _build_status_hints(stage, dirty, check_errors_hint,
                                            paper_words, bib_count, zotero_configured, plan_exists, check_stale),
        }
        print(json.dumps(status, ensure_ascii=False, indent=2))
        return

    # === 人类可读输出（默认） ===
    print(f"\n{'='*50}")
    print(f"项目: {name}")
    print(f"路径: {project_root}")
    print(f"{'='*50}")
    print(f"阶段: {stage}")
    substage_label = status_info.get("substage_label")
    if substage_label:
        print(f"状态: {substage_label}")
    checks = status_info.get("checks", [])
    if checks:
        # 条目本身就是完整参数（`--stage writing`、`--all`），直接拼即可。
        # 旧写法先剥 `--stage ` 再统一加回去，遇到 `--all` 会拼成
        # 「--stage --all」这种不存在的命令。
        print(f"建议检查: {' '.join(checks)}")
    next_step = status_info.get("next_step")
    if next_step:
        print(f"下一步: {next_step}")
    print(f"分支: {branch}")
    if last_commit:
        print(f"最近: {last_commit}")
    if recent_commits:
        print("近 3 次提交:")
        for c in recent_commits:
            print(f" {c}")
    print(f"状态: {'⚠ 有未提交的修改' if dirty else '✓ 工作区干净'}")
    if tags:
        print(f"标签: {tags.replace(chr(10), ', ')}")
    print(f"\n文献: bib {bib_count} 条 | 笔记 {notes_count} 篇 | PDF {pdfs_count} 个")
    if results_fresh.get("manifest_available"):
        results_total = results_fresh["analysis_total"]
        results_stale = results_fresh["stale_count"]
        if results_stale == 0:
            print(f"结果时效: ✓ {results_total} 个分析结果均为最新代码产出")
        else:
            parts = []
            if results_stale:
                stale_tables = sorted({t for s in results_fresh["stale"]
                                       for t in s.get("tables", [])})
                no_ref = sum(1 for s in results_fresh["stale"] if not s.get("tables"))
                seg = f"{results_stale}/{results_total} 条由过期管线产出"
                if stale_tables:
                    seg += f"，涉论文表 {'/'.join(stale_tables)}"
                if no_ref:
                    seg += f"（另 {no_ref} 条无表引用）"
                parts.append(seg + "，建议重跑脚本并登记")
            print(f"结果时效: ⚠ {'；'.join(parts)}")
    if paper_md.exists():
        print(f"论文: {paper_md.name} ({paper_words:,} 字)")
    else:
        print("论文: 未创建 paper.md")
    print(f"方案: {'✓ 已创建' if plan_exists else '✗ 未创建'}")
    has_review_skill = "review" in skill_report.stage_coverage()
    if sessions:
        print(f"审查: {len(sessions)} 个 session（最近: {sessions[-1]}）")
    elif has_review_skill:
        print("审查: 无 session 记录")
    if zotero_configured:
        print(f"Zotero: 已配置集合 {zotero_key}")
    else:
        print("Zotero: 未配置项目级集合（用 .env 默认）")

    print(f"\n{'─'*50}")
    # 本节是**读取缓存**，不是现场运行 check——文案不得让读者以为刚跑过自检
    print("上次自检结果:")
    if check_errors == "?":
        print(f"⚠ 基础检查: 结果不可读（{check_json_path} 存在但无法解析）")
        print(" 运行 'python3 ../papergate/papergate.py check' 重新生成")
    elif check_errors in ("0", "—"):
        status_icon = "✓" if check_errors == "0" else "○"
        label = (f"{check_errors} 错误, {check_warnings} 警告" if check_errors != "—"
                 else f"未运行（{check_json_path} 不存在）")
        print(f"{status_icon} 基础检查: {label}")
    else:
        print(f"✗ 基础检查: {check_errors} 错误, {check_warnings} 警告")
        print(" 运行 'python3 ../papergate/papergate.py check' 查看详情")
    if check_stage != "—":
        print(f"  检查范围: {check_stage} | 生成于 {check_generated_at}")
    # 无结果可"过时"（未运行 / 不可读）时不得打印 stale 提示——否则与上一行矛盾
    if check_stale and check_errors not in ("?", "—"):
        print(" ⚠ 上次 check 运行后 git 有新的提交，结果可能已过时")
    print()


def _build_status_hints(stage: str, dirty: bool, errors: int | None, paper_words: int,
                        bib_count: int, zotero_configured: bool, plan_exists: bool,
                        check_stale: bool = False) -> list:
    """根据项目状态生成 AI 行动提示（AI-native：主动提醒）。

    errors 三态：>0 错误数；0 = 无错误（或尚未跑过 check）；**None = 上次结果不可读**
    （文件在但解析失败）——此时必须给 critical，不得静默当 0（README §三「判定不了 ≠ 没问题」）。
    """
    hints = []
    if errors is None:
        hints.append({"level": "critical", "action": "check",
                      "message": "上次 check 结果不可读（JSON 无法解析），不得当作 0 错误——"
                                 "AI 应重新运行 `python3 ../papergate/papergate.py check` 后再判断"})
    elif check_stale:
        hints.append({"level": "info", "action": "check",
                      "message": "check 结果可能已过时，运行 `python3 ../papergate/papergate.py check` 更新"})
    if dirty:
        hints.append({"level": "warn", "action": "commit",
                      "message": "工作区有未提交的修改，AI 应提醒用户决定是否 commit 后再继续"})
    if errors is not None and errors > 0:
        hints.append({"level": "critical", "action": "check",
                      "message": f"基础检查有 {errors} 个错误，AI 应运行 check 查看详情并主动修复"})
    if not zotero_configured:
        hints.append({"level": "major", "action": "config_zotero",
                      "message": "未配置 Zotero 集合，AI 应主动引导用户配置（collections 命令列出或新建）"})
    if not plan_exists:
        hints.append({"level": "major", "action": "create_plan",
                      "message": "未创建研究方案，AI 应引导用户填写 write/research-plan.md（项目起点）"})
    if stage == "写作期":
        if paper_words == 0:
            hints.append({"level": "major", "action": "start_writing",
                          "message": "paper.md 为空或不存在，AI 应引导用户开始写作"})
        elif paper_words < 1000:
            hints.append({"level": "minor", "action": "continue_writing",
                          "message": f"paper.md 仅 {paper_words} 字，AI 应提醒用户持续推进写作"})
        if bib_count == 0:
            hints.append({"level": "major", "action": "import_literature",
                          "message": "bib 为空，AI 应引导用户通过 Zotero 导出 bib"})
    elif stage == "审查期":
        hints.append({"level": "info", "action": "review",
                      "message": "处于审查期，AI 应主动汇报上一轮审查的闭环状态"})
    elif stage == "投稿期":
        hints.append({"level": "info", "action": "submission",
                      "message": "处于投稿期，AI 应主动检查投稿包完整性（详见 submission.md §二/§五）"})
    return hints


def count_paper_words(paper_path: Path) -> int:
    """统计论文正文字数（统一口径：剥离 frontmatter/References/表格行后 count_words）。

    与 check_word_count / is_early_draft 共用 lib_common.count_paper_body_words。
    """
    if not paper_path.exists():
        return 0
    content = paper_path.read_text(encoding="utf-8", errors="ignore")
    return count_paper_body_words(content)


def wordcount(project_root: Path, json_output: bool = False):
    """统计论文正文词数。"""
    paper_md = project_root / "write" / "paper.md"
    if not paper_md.exists():
        print("错误：未找到 write/paper.md")
        sys.exit(1)

    # 与 status 同口径：非 UTF-8 稿件降级读取，不因编码问题崩溃。
    text = read_file(paper_md)
    words = count_paper_body_words(text)

    if json_output:
        print(json.dumps({"paper_md": str(paper_md), "words": words}, ensure_ascii=False))
    else:
        print(f"正文词数: {words}")
        print(f"文件路径: {paper_md}")
