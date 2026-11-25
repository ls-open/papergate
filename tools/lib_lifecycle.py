"""PaperGate 项目生命周期状态机：投稿包、返修轮次、阶段与子阶段判定。"""

import configparser
import re
from pathlib import Path
from typing import Any, Optional

from lib_config import (
    _read_config_parser,
    active_submission_target,
    run_git,
    write_dir_of,
)


def export_dir_of(project_root: Path) -> Path:
    """投稿交付根目录：项目根下的 `export/`（与 `write/` 平级）。

    `write/` 只放写作源（paper.md / bib / csl / research-plan），
    `export/` 放「一次投稿的全部」：导出产物、格式要求存档、生成日志，
    以及该包的返修工作台（`export/<目标>/R<n>/`）。换刊改投时整包归档，
    返修记录自然跟着走。
    """
    return project_root / "export"


def export_package_dirs_of(project_root: Path) -> list[Path]:
    """`export/` 下的投稿包目录（非隐藏子目录，按名称排序）。"""
    export_dir = export_dir_of(project_root)
    if not export_dir.exists():
        return []
    return sorted(p for p in export_dir.iterdir()
                  if p.is_dir() and not p.name.startswith("."))


def package_deliverables(pkg_dir: Path) -> list[Path]:
    """投稿包顶层的交付稿（`.docx`，排除 Word 锁文件）。

    `R<n>/` 里的 docx 是返修工作台的原件（如送审版 A′），不是当前包的交付稿；
    单源流程下当前包的主稿在投稿前由 `write/paper.md` 生成。
    """
    if not pkg_dir.exists():
        return []
    return [p for p in sorted(pkg_dir.glob("*.docx"))
            if not p.name.startswith("~$")]


def package_has_deliverable(pkg_dir: Path) -> bool:
    """当前投稿包是否已有交付稿。status 的「包完整」与投稿期检查共用此判据。"""
    return bool(package_deliverables(pkg_dir))


def current_package(project_root: Path, active: str = "") -> Optional[Path]:
    """当前投稿包：`active` 命中同名子目录；未指定且恰好一个 → 取它；否则 None。"""
    packages = export_package_dirs_of(project_root)
    if not packages:
        return None
    active = (active or "").strip()
    if active:
        return next((p for p in packages if p.name == active), None)
    return packages[0] if len(packages) == 1 else None


def has_submission_evidence(project_root: Path) -> bool:
    """项目是否存在投稿痕迹：export/ 已有投稿包产物（非 .gitkeep/.DS_Store）。

    单一来源：check_shared.is_submission_period 与 detect_status 共用，
    避免两套“投稿期判定”信号集漂移。单仓库合并后不再有 submit/ 分支，
    投稿包直接在 main 上提交，痕迹判定纯文件驱动。
    """
    export_dir = export_dir_of(project_root)
    return export_dir.exists() and any(
        not p.name.startswith(".") for p in export_dir.iterdir()
    )


def project_tags(project_root: Path) -> list:
    """列出本项目相关的 git 标签（按 `<项目名>-` 前缀过滤）。

    单仓库合并后所有项目共享一个 git 仓库，标签是全局命名空间，必须带项目前缀；
    无前缀标签（框架 v1.0.0 等）不属于任何项目。按 creatordate 倒序（最新在前）。
    """
    prefix = project_root.name + "-"
    tags = run_git(project_root, ["tag", "--list", prefix + "*", "--sort=-creatordate"]) or ""
    return tags.splitlines()


# 中文阶段标签 → check 阶段键（与 detect_stage 输出对齐；集中定义，避免调用方重复映射）
STAGE_KEY_MAP = {
    "准备期": "prepare",
    "写作期": "writing",
    "审查期": "review",
    "投稿期": "submission",
    # 修订期是一个**位置**，不是一个检查域：它照跑 writing + citation 的检查，
    # 再加自己的几项（见 check_shared.STAGE_INHERITS）。过去这里写 "writing"，
    # 把位置抹成了检查域，下游再也分不清"在修订期"与"在写作期"。
    "修订期": "revision",
}


def _paper_body_is_empty(paper_md: Path) -> bool:
    """正文除 YAML frontmatter 与 HTML 注释外，是否一个字都没有。

    这是「准备期」的唯一内容判据。刻意取得很保守：只要用户写了第一个字，
    就回到写作期，该报的错照报。宁可多报一次错，也不要把真问题藏进「未就绪」。
    """
    if not paper_md.exists():
        return True
    try:
        text = paper_md.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    # 惰性导入：lib_text 不依赖 lib_lifecycle，避免启动时互相牵连。
    from lib_text import split_frontmatter
    _, text = split_frontmatter(text)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return not text.strip()


def detect_stage(project_root: Path) -> str:
    """推断项目当前阶段（向下兼容），返回 detect_status 的 stage 字段。

    判定规则（与 ARCHITECTURE §3.2 一致），按优先级从上到下取第一个命中：
    1. 正文区一字未写，且无审查会话 / 修订目录 / 投稿包 / 投稿标签 → 准备期
    2. 投稿包内有 R<n>/ 且曾投过稿（任一 tag 含 -submitted） → 修订期
    3. 投稿包就绪（export/ 下有非隐藏子目录） → 投稿期
    4. 曾投过稿、无活跃修订、无审查会话 → 写作期（substage=resubmit，退稿重投）
    5. review/sessions/ 非空 → 审查期
    6. 以上均不匹配 → 写作期（默认）
    """
    return detect_status(project_root)["stage"]


# ---- 修订期：回复信状态判据 ----
REVISION_LETTER = "response_letter.md"
REVISION_MANIFEST = "revision.json"
REVISION_JOURNAL_LETTER = "journal_letter"
JOURNAL_LETTER_EXTS = (".pdf", ".eml", ".msg", ".docx", ".doc", ".txt", ".md", ".html", ".htm")
REVISION_DIR_RE = re.compile(r"^R(\d+)")
_LETTER_PLACEHOLDER_RE = re.compile(r"<([^<>\n]{1,60})>")
_LETTER_PLACEHOLDER_WORD_RE = re.compile(r"(?i)^\s*(tbd|todo|fixme|placeholder|xxx)\b")
_CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿]")  # 与 lib_common._CJK_CHAR_RE 同集
_LETTER_ENTRY_RE = re.compile(r"^###\s+\S|^#\s*G\d+\b", re.M)
_FENCE_RE = re.compile(r"^```.*?^```", re.M | re.S)


def _is_placeholder_token(token: str) -> bool:
    return bool(_CJK_RE.search(token) or _LETTER_PLACEHOLDER_WORD_RE.match(token))


def revision_letter_state(letter: Path) -> dict:
    """回复信的填写状态（修订期子阶段与 revision_dirs 检查共用同一判据）。"""
    state: dict[str, Any] = {"exists": False, "placeholders": [], "entries": 0, "written": False}
    if not letter.is_file():
        return state
    state["exists"] = True
    try:
        text = letter.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return state
    text = _FENCE_RE.sub("", text)
    placeholders = [
        (no, m.group(0))
        for no, line in enumerate(text.splitlines(), 1)
        for m in _LETTER_PLACEHOLDER_RE.finditer(line)
        if _is_placeholder_token(m.group(1))
    ]
    state["placeholders"] = placeholders
    state["entries"] = len(_LETTER_ENTRY_RE.findall(text))
    state["written"] = not placeholders and state["entries"] >= 1
    return state


def _revision_round_no(dir_name: str) -> int:
    """目录名里的轮次号（`R3` → 3）；不是 `R<n>` 开头返回 0。"""
    m = REVISION_DIR_RE.match(dir_name)
    return int(m.group(1)) if m else 0


def revision_round_dirs(revisions_dir: Optional[Path]) -> list[Path]:
    """修订轮次目录（`R<n>` 开头），按轮次号升序；命名不规范的目录不列入。"""
    if revisions_dir is None or not revisions_dir.exists():
        return []
    dirs = [d for d in revisions_dir.iterdir()
            if d.is_dir() and not d.name.startswith(".") and REVISION_DIR_RE.match(d.name)]
    return sorted(dirs, key=lambda d: (_revision_round_no(d.name), d.name))


def latest_revision_dir(revisions_dir: Optional[Path]) -> Optional[Path]:
    """当前修订轮次目录：轮次号最大者（同号取 mtime 最新）。"""
    if revisions_dir is None or not revisions_dir.exists():
        return None
    rounds = revision_round_dirs(revisions_dir)
    if rounds:
        return max(rounds, key=lambda d: (_revision_round_no(d.name), d.stat().st_mtime))
    others = [d for d in revisions_dir.iterdir()
              if d.is_dir() and not d.name.startswith(".")]
    if not others:
        return None
    return max(others, key=lambda d: (d.stat().st_mtime, d.name))


def revision_package_of(project_root: Path, active: str = "") -> Optional[Path]:
    """当前**修订**包：`active` 命中且含轮次时用它，否则退回第一个含轮次的包。"""
    packages = export_package_dirs_of(project_root)
    current = current_package(project_root, active)
    rev_packages = [p for p in packages if revision_round_dirs(p)]
    if current is not None and (not rev_packages or current in rev_packages):
        return current
    return rev_packages[0] if rev_packages else current


_DECLARED_STAGES = {
    "writing": ("写作期", "writing", "写作中（配置声明）",
                ["--stage writing", "--stage citation"], "继续写作与引用整理"),
    "review": ("审查期", "auditing", "审查中（配置声明）",
               ["--stage review", "--stage writing"], "按审查技能继续审计"),
    "submission": ("投稿期", "ready", "投稿准备（配置声明）",
                   ["--stage review", "--stage submission"], "核对投稿包并打 tag"),
    "revision": ("修订期", "revising", "修订中（配置声明）",
                 ["--stage revision", "--stage review"], "逐条处理审稿意见，修改 paper.md"),
}


def _declared_stage(project_root: Path,
                    config: Optional[configparser.ConfigParser] = None) -> str:
    """`[project] stage` 的显式声明；未配置或值不认识时返回空串（回退到文件推断）。"""
    config = _read_config_parser(project_root) if config is None else config
    value = config.get("project", "stage", fallback="").strip().lower()
    return value if value in _DECLARED_STAGES else ""


def detect_status(project_root: Path) -> dict:
    """推断项目完整状态（阶段 + 子阶段 + 证据文件 + 建议检查项）。"""
    cfg = _read_config_parser(project_root)
    declared = _declared_stage(project_root, cfg)
    if declared:
        stage, substage, label, checks, next_step = _DECLARED_STAGES[declared]
        return {
            "stage": stage,
            "substage": substage,
            "substage_label": label,
            "evidence": [f"config:[project] stage = {declared}"],
            "checks": checks,
            "next_step": next_step,
            "stage_source": "config",
        }

    tags = "\n".join(project_tags(project_root))

    paper_md = write_dir_of(project_root, cfg) / "paper.md"
    sessions_dir = project_root / "review" / "sessions"
    export_dir = export_dir_of(project_root)
    packages = export_package_dirs_of(project_root)

    revisions_dir = revision_package_of(project_root, active_submission_target(project_root, cfg))
    rev_packages = [p for p in packages if revision_round_dirs(p)]

    def _has_real_entries(d: Path) -> bool:
        return d.exists() and any(not p.name.startswith(".") for p in d.iterdir())

    has_sessions = _has_real_entries(sessions_dir)
    has_revisions = bool(rev_packages)
    has_paper = paper_md.exists()

    def rel(p):
        return str(p.relative_to(project_root)) if p.exists() else None

    def latest_tag_info():
        if not tags:
            return None
        t = tags.split("\n")[0].strip()
        return {"tag": t, "is_submitted": "-submitted" in t}

    def project_submission_info():
        if not tags:
            return None
        all_tags = tags.split("\n")
        return {"has_submitted_ever": any("-submitted" in t for t in all_tags)}

    sub_info = project_submission_info()

    # ── 准备期 ──
    if (_paper_body_is_empty(paper_md)
            and not has_sessions
            and not has_revisions
            and not has_submission_evidence(project_root)
            and not (sub_info and sub_info["has_submitted_ever"])):
        return {
            "stage": "准备期",
            "substage": "not_started",
            "substage_label": "项目已创建，正文还没有开始写",
            "evidence": [],
            "checks": ["--stage basic"],
            "next_step": "先填 write/research-plan.md 的研究问题与方法，再写 paper.md 的第一节",
        }

    # ── 修订期 ──
    if has_revisions and revisions_dir is not None and sub_info and sub_info["has_submitted_ever"]:
        tag_info = latest_tag_info()
        evidence = [str(revisions_dir.relative_to(project_root).as_posix()) + "/"]
        if tag_info:
            evidence.append("tag:" + tag_info["tag"])
        rev_dir = latest_revision_dir(revisions_dir)
        letter = rev_dir / REVISION_LETTER if rev_dir else revisions_dir / REVISION_LETTER
        letter_state = revision_letter_state(letter)
        if rev_dir is not None and letter_state["exists"]:
            evidence.append(rel(letter))
        checks = ["--stage revision"]
        if letter_state["written"]:
            paper_revised = (paper_md.exists()
                             and letter.stat().st_mtime < paper_md.stat().st_mtime)
            newest_docx = None
            if paper_md.exists():
                docxs = [p for p in revisions_dir.glob("*.docx")
                         if not p.name.startswith("~$")]
                if docxs:
                    candidate = max(docxs, key=lambda p: p.stat().st_mtime)
                    if paper_md.stat().st_mtime < candidate.stat().st_mtime:
                        newest_docx = candidate
            if newest_docx is not None:
                evidence.append(rel(newest_docx))
                return {
                    "stage": "修订期",
                    "substage": "revision_exported",
                    "substage_label": "修订稿已导出，待复核并打 revised 标签",
                    "evidence": evidence,
                    "checks": checks + ["--stage review"],
                    "next_step": ("复核导出件与回复信逐条对应后，打 "
                                  "`<项目名>-v<主>.<次>-<目标>-revised-R<n>` 标签"),
                }
            if paper_revised:
                return {
                    "stage": "修订期",
                    "substage": "revision_drafted",
                    "substage_label": "回复信已写、正稿已改，待导出",
                    "evidence": evidence,
                    "checks": checks + ["--stage review"],
                    "next_step": "按回复信逐条核对改动，重新导出投稿包",
                }
            return {
                "stage": "修订期",
                "substage": "response_done",
                "substage_label": "回复信已写，待修订 paper",
                "evidence": evidence,
                "checks": checks + ["--stage review"],
                "next_step": "逐条处理审稿意见，修改 paper.md",
            }
        if letter_state["exists"]:
            detail = []
            if letter_state["placeholders"]:
                detail.append(f"{len(letter_state['placeholders'])} 处占位未填")
            if not letter_state["entries"]:
                detail.append("缺逐条小节（`### `）")
            return {
                "stage": "修订期",
                "substage": "revising",
                "substage_label": "回复信骨架已建，尚未写完（" + "，".join(detail) + "）",
                "evidence": evidence,
                "checks": checks,
                "next_step": "先按条写回 response_letter.md（占位清空、每条意见一个小节），再改 paper.md",
            }
        return {
            "stage": "修订期",
            "substage": "revising",
            "substage_label": "收到审稿意见，待写回复信和修订",
            "evidence": evidence,
            "checks": checks,
            "next_step": f"阅读审稿意见，开始写 {rev_dir.name + '/' if rev_dir else ''}{REVISION_LETTER}"
                         "（`papergate.py revision new` 可生成骨架）",
        }

    # ── 投稿期 ──
    if has_submission_evidence(project_root):
        candidates: list[tuple[Path, Path | None]] = []
        for d in packages:
            if package_has_deliverable(d):
                candidates.append((d, None))

        if candidates:
            all_tags_list = project_tags(project_root)
            parsed = []
            for d, manuscript in candidates:
                journal = d.name
                rel_m = str(manuscript.relative_to(project_root)) if manuscript is not None else None
                rel_dir = str(d.relative_to(project_root))

                def _pkg_mtime() -> float:
                    if manuscript is not None and manuscript.exists():
                        return manuscript.stat().st_mtime
                    return max((q.stat().st_mtime for q in d.glob("*.docx")
                                if not q.name.startswith("~$")), default=0.0)

                matched_tag = None
                for t in all_tags_list:
                    if f"-{journal.lower()}-submitted" in t.lower():
                        matched_tag = t
                        break
                if not matched_tag and len(candidates) == 1 and all_tags_list:
                    if "-submitted" in all_tags_list[0]:
                        matched_tag = all_tags_list[0]

                if matched_tag:
                    diff_out = run_git(project_root, ["diff", "--name-only", f"{matched_tag}..HEAD", "--", rel_dir])
                    dirty_out = run_git(project_root, ["status", "--porcelain", "--", rel_dir])
                    has_changes = bool((diff_out and diff_out.strip()) or (dirty_out and dirty_out.strip()))
                    parsed.append({
                        "status_kind": "updated" if has_changes else "submitted",
                        "journal": journal,
                        "manuscript": rel_m,
                        "tag": matched_tag,
                        "mtime": _pkg_mtime(),
                    })
                else:
                    is_new_journal = bool(sub_info and sub_info["has_submitted_ever"])
                    parsed.append({
                        "status_kind": "new_journal" if is_new_journal else "first_time",
                        "journal": journal,
                        "manuscript": rel_m,
                        "tag": latest_tag_info()["tag"] if (latest_tag_info() and is_new_journal) else None,
                        "mtime": _pkg_mtime(),
                    })

            active = next((p for p in parsed if p["status_kind"] in ("updated", "new_journal", "first_time")), None)
            if not active:
                active = max(parsed, key=lambda x: x["mtime"])

            evidence = [active["manuscript"] or f"{export_dir.name}/{active['journal']}/"]
            if active["tag"]:
                evidence.append("tag:" + active["tag"])

            if active["status_kind"] == "submitted":
                return {
                    "stage": "投稿期",
                    "substage": "submitted",
                    "substage_label": f"已投稿至 {active['journal']}（tag: {active['tag']}），审稿中",
                    "evidence": evidence,
                    "checks": ["--stage review", "--stage submission"],
                    "next_step": f"等待期刊审稿意见；若收到返修意见在 `{export_dir.name}/{active['journal']}/R1/` 开始修订",
                }
            elif active["status_kind"] == "updated":
                return {
                    "stage": "投稿期",
                    "substage": "ready",
                    "substage_label": f"投稿包已更新（距上次投稿 tag: {active['tag']} 有新修改），待打新 tag 后提交",
                    "evidence": evidence,
                    "checks": ["--stage review", "--stage submission"],
                    "next_step": "确认投稿包完整性 → 打新版本 tag（如升级次版本号）→ 提交期刊系统",
                }
            elif active["status_kind"] == "new_journal":
                return {
                    "stage": "投稿期",
                    "substage": "ready",
                    "substage_label": f"新期刊（{active['journal']}）投稿包就绪，待打 tag 后提交",
                    "evidence": evidence,
                    "checks": ["--stage review", "--stage submission"],
                    "next_step": f"确认投稿包完整性 → 打 git tag ({project_root.name}-v1.0-{active['journal']}-submitted) → 提交期刊系统",
                }
            else:
                return {
                    "stage": "投稿期",
                    "substage": "ready",
                    "substage_label": "投稿包完整，待打 tag 后提交",
                    "evidence": evidence,
                    "checks": ["--stage review", "--stage submission"],
                    "next_step": f"确认投稿包完整性 → 打 git tag ({project_root.name}-v1.0-{active['journal']}-submitted) → 提交期刊系统",
                }
        else:
            evidence = [f"{export_dir.name}/ (incomplete)"]
            return {
                "stage": "投稿期",
                "substage": "incomplete",
                "substage_label": "投稿包已开始，但尚未准备完整",
                "evidence": evidence,
                "checks": ["--stage review", "--stage submission"],
                "next_step": "完成投稿包准备（Read papergate/standards/submission/submission.md）",
            }

    # ── 退稿重投 ──
    if sub_info and sub_info["has_submitted_ever"] and not has_revisions and not has_sessions:
        tag_info = latest_tag_info()
        evidence = []
        if tag_info:
            evidence.append("tag:" + tag_info["tag"])
        return {
            "stage": "写作期",
            "substage": "resubmit",
            "substage_label": f"前次投稿已完成（tag: {tag_info['tag'] if tag_info else '未标记'}）。修改后准备投下一个期刊",
            "evidence": evidence,
            "checks": ["--stage writing", "--stage citation"],
            "next_step": "根据新期刊要求修改 paper.md → 写完后走标准流程（审查 → 投稿）",
        }

    # ── 审查期 ──
    if has_sessions:
        evidence = ["review/sessions/"]
        session_dirs = [d for d in sessions_dir.iterdir()
                        if d.is_dir() and not d.name.startswith(".")]
        if session_dirs:
            target = max(session_dirs, key=lambda d: (d.stat().st_mtime, d.name))
            evidence.append(str(target.relative_to(project_root)))
            if paper_md.exists() and target.stat().st_mtime < paper_md.stat().st_mtime:
                return {
                    "stage": "写作期",
                    "substage": "post_review_revision",
                    "substage_label": "审查后稿件已修改，待重新审查或进入投稿",
                    "evidence": evidence + [rel(paper_md)],
                    "checks": ["--stage writing", "--stage citation"],
                    "next_step": "改稿完成后重跑审查，或按目标要求进入投稿准备",
                }
            return {
                "stage": "审查期",
                "substage": "auditing",
                "substage_label": "审查会话进行中（审查能力由技能提供，未安装技能时无内置审查检查）",
                "evidence": evidence,
                "checks": ["--stage review", "--stage writing", "--stage citation"],
                "next_step": "安装审查技能后运行 check --stage review；或按技能说明继续审查",
            }

        return {
            "stage": "审查期",
            "substage": "ready",
            "substage_label": "审查就绪，尚未创建审查会话",
            "evidence": evidence,
            "checks": ["--stage review", "--stage writing", "--stage citation"],
            "next_step": "安装审查技能并创建审查会话",
        }

    # ── 写作期（默认） ──
    if not has_paper:
        return {
            "stage": "写作期",
            "substage": "not_started",
            "substage_label": "未检测到 write/paper.md，按写作期处理",
            "evidence": [],
            "checks": ["--all"],
            "next_step": "开始写 paper.md，配置研究方案和参考文献",
        }

    return {
        "stage": "写作期",
        "substage": "writing",
        "substage_label": "写作中",
        "evidence": [rel(paper_md)],
        "checks": ["--stage writing", "--stage citation"],
        "next_step": "继续写作，注意引用完整性和格式规范",
    }
