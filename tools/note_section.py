#!/usr/bin/env python3
"""note — 结构化读取文献笔记（AI 只调接口，不直接读 md）。

子命令（推荐，见 §note 子命令）:
  python3 papergate.py note list [--has-excerpt|--no-excerpt|--full] [--json]
  python3 papergate.py note show <citekey> [--section 要点|摘录|全文|边界] [--json]
  python3 papergate.py note find "<query>" [--scope 摘录|要点|全文] [--json]
  python3 papergate.py note excerpt <citekey> [--locator "p.12"] [--json]
  python3 papergate.py note full <citekey> (--page N | --around "<query>") [--json]
  python3 papergate.py note audit <citekey> [--json]
  python3 papergate.py note locate <citekey> --quote "..." [--json]

低层兼容模式（读任意笔记文件/目录）:
  python3 papergate.py note <note.md> --abstract           # 读摘要（正文 ## Abstract / ## 摘要 段，按笔记 lang 适配）
  python3 papergate.py note <note.md> --list               # 标题树 + 节摘要（--no-gist 只看标题）
  python3 papergate.py note <note.md> --at "2.1"           # 读取某小节（标题树节点/路径）
  python3 papergate.py note <note.md> --search "关键词"     # 关键词定位：返回命中所在小节标题 + 上下文
  python3 papergate.py note <note1.md> <note2.md> ... --list  # 批量目录视图（多篇笔记标题树）

设计目标:
  笔记内容读取遵循"通用字段 + 正文标题"原则：
    1. frontmatter 只放每篇文献都有的通用字段（title/source/citekey/note_type/generated_by
       等），保证所有文献类型（期刊/书籍/报告）都能填。
    2. 非通用内容（摘要、关键词、各章节）放正文：摘要用 `## Abstract`（zh 笔记
       `## 摘要`）标题段，AI 用 `--abstract` 读取正文；
       正文章节用 `--list` 拉标题树 + `--at` 读目标小节。不预设"哪章是摘要/方法"，
       完全通用。
    3. sections 字段仅作历史兼容，新体系不依赖它。

节摘要:
  提取时在每个标题下写一行 `> 本节：…`（≤40 字，见 note-guide.md §2.2），
  `--list` 会把它并到标题后面。**摘要是导航，不是证据**——判定仍须 `--at` 回原文。
  旧笔记无此行的照常工作（该节只显示标题）。

  `--list` 末尾另给一行**回执**（"应有 N 节，已写 M 条，缺 …"）——它是提取完的
  自检依据。**不要靠"看到裸标题"判断漏写**：结构性父节本就该裸着，判据只有
  `lib_common.needs_gist()` 一处，回执就是它的答案。

标题层级宽容性:
  --list 按实际层级渲染（# = 顶层，## = 子层，### = 孙层），不预设标题级别。
  精修时只需保证"正文使用了标题标记"，具体用几个 # 均可被本工具正确列出。

frontmatter 陷阱:
  frontmatter 中 sections 值形如 `abstract: "## Abstract"`，直接用原始字符串在
  正文中定位会误匹配 frontmatter 本身。本工具一律先切掉 frontmatter 再定位正文。
"""

import json
import re
import sys
from pathlib import Path
from typing import Any, NoReturn

from lib_common import (GIST_MAX_WORDS, Heading, gist_status, list_headings,
                        read_file, split_frontmatter)
from lib_config import find_project_root
from lib_text import parse_frontmatter_dict

def direct_child_counts(headings: list[Heading]) -> list[int]:
    """每个标题的**直接**子节数。

    按层级栈求父节：当前标题的父节＝最近一个层级比它浅的祖先
    （层级跳跃如 H2→H4 时，H2 即其父节；连续同层则先弹出上一个同层节点）。
    """
    counts = [0] * len(headings)
    stack: list[tuple[int, int]] = []      # [(下标, 层级)]
    for i, h in enumerate(headings):
        while stack and stack[-1][1] >= h.level:
            stack.pop()
        if stack:
            counts[stack[-1][0]] += 1
        stack.append((i, h.level))
    return counts


def render_tree(headings: list[Heading], fold_deep: int | None = None,
                show_gist: bool = True) -> str:
    """把标题列表渲染成树状目录。

    fold_deep: 大于该层级的标题折叠为 "…+N 子节" 计数（批量视图用，防教科书级刷屏）；
               None 表示全量渲染（单篇 --list）。
    show_gist: 标题后是否附节摘要（`标题 — 摘要`）。

    **无摘要但有子节的标题补标 `（N 子节）`**：纯结构性父节按 `needs_gist()` 本就不写摘要
    （note-guide §2.2），裸标题会让目录树首层看不出它下面挂了什么。这里补的是
    **结构信息**（树已经显示、只是分散在下方各行），不是内容摘要——故不违反
    「不给父节写违规摘要」这条底线，也无需任何人工维护。
    已有摘要的标题不补：摘要已经说明了这一节讲什么，再加计数是噪声。
    """
    counts = direct_child_counts(headings)
    lines = []
    base = min((h.level for h in headings), default=1)
    folded = 0  # 当前待折叠的子节计数
    for idx, h in enumerate(headings):
        if fold_deep is not None and h.level > fold_deep:
            folded += 1
            continue
        if folded:
            # folded 只在 fold_deep is not None 且 lv > fold_deep 时累加，
            # 故进入此分支时 fold_deep 必非 None（mypy 需显式断言才能推断）。
            assert fold_deep is not None
            lines.append(f"{'  ' * (fold_deep - base + 1)}+{folded} 子节")
            folded = 0
        indent = "  " * (h.level - base)
        label = h.display(show_gist)
        if not h.gist and counts[idx]:
            label += f"（{counts[idx]} 子节）"
        lines.append(f"{indent}{label}")
    if folded:
        assert fold_deep is not None
        lines.append(f"{'  ' * (fold_deep - base + 1)}+{folded} 子节")
    return "\n".join(lines)


def render_gist_receipt(headings: list, max_names: int = 6) -> str:
    """节摘要回执：`--list` 尾部一行机器算出来的"这篇补到哪了"。

    存在的理由——**自检不能靠看**。判据是 `needs_gist()`（≥H2 且自身正文 ≥40 词且非豁免），
    结构性父节本就该裸着，所以"看到裸标题就去补"会把一批违规摘要写进笔记。
    回执把这条判据的答案直接摆出来，AI 无需自己判断、也无需另跑一条命令
    （SKILL.md 第 4 步本来就叫提取完跑 `--list`，回执落在它一定会看到的地方）。

    required 为 0 时返回空串——没有可摘要的节，多打一行是噪声。
    """
    st = gist_status(headings)
    if not st["required"]:
        return ""
    if not st["missing"] and not st["oversize"]:
        return f"（节摘要：{st['written']}/{st['required']} 节已写）"

    def _name(names: list) -> str:
        shown = "、".join(names[:max_names])
        return shown + f" 等 {len(names)} 节" if len(names) > max_names else shown

    parts = [f"应有 {st['required']} 节，已写 {st['written']} 条"]
    if st["missing"]:
        parts.append(f"缺 {len(st['missing'])} 条：{_name(st['missing'])}")
    if st["oversize"]:
        parts.append(f"另有 {len(st['oversize'])} 条超 {GIST_MAX_WORDS} 字：{_name(st['oversize'])}")
    return "（节摘要：" + "；".join(parts) + "）"


def extract_at(body: str, target: str) -> str:
    """按标题文本定位读取。

    target 可以是完整标题（如 "## METHOD" 或 "METHOD"）或编号前缀（如 "2.1"）。
    返回目标标题到下一个同级/更高级标题之间的内容。

    匹配优先级：精确 == > 编号节点本身（^2 空格/结尾）> 编号子节（^2.）>
    前缀/后缀兜底——避免 `--at Method` 命中 Methodology、`--at 2` 命中 2.1。
    """
    lines = body.split("\n")
    headings = []
    for idx, line in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.+)$", line)
        if m:
            headings.append((idx, len(m.group(1)), m.group(2).strip()))

    target_norm = target.strip().lstrip("#").strip().lower()
    start_idx = None
    start_level = None

    def _rank(title_norm: str) -> int | None:
        if title_norm == target_norm:
            return 0
        if re.fullmatch(r"\d+(\.\d+)*", target_norm):
            if re.match(rf"^{re.escape(target_norm)}(?:[ \t]|$)", title_norm):
                return 1  # 编号节点本身（章/节）
            if re.match(rf"^{re.escape(target_norm)}\.", title_norm):
                return 2  # 该编号下的子节
        if title_norm.startswith(target_norm) or title_norm.endswith(target_norm):
            return 3
        return None

    best_rank = None
    for idx, lv, title in headings:
        title_norm = title.lower()
        rank = _rank(title_norm)
        if rank is not None and (best_rank is None or rank < best_rank):
            best_rank = rank
            start_idx = idx
            start_level = lv

    if start_idx is None:
        return ""

    result = []
    heading_line = lines[start_idx]
    for line in lines[start_idx:]:
        m = re.match(r"^(#{1,6})\s+(.+)$", line)
        if m:
            lv = len(m.group(1))
            if start_level is not None and lv <= start_level and line is not heading_line:
                break
        result.append(line)
    content = "\n".join(result).strip()
    # 只有标题本身、无正文内容（章下全是同级子节时）→ 返回空，由调用方提示用 --list/子节
    if content == heading_line.strip():
        return ""
    return content


def find_section_context(body: str, keyword: str, context_lines: int = 3,
                         regex: bool = False, line_offset: int = 0) -> list:
    """关键词定位：在正文中搜索 keyword（默认大小写不敏感子串，支持中英文；
    regex=True 时按正则表达式匹配，忽略大小写），
    返回命中位置列表，每项 = {section, line_no, context}。
    section 为命中行所属的小节标题（向上最近的一个标题，无则空）。
    context 为命中行前后各 context_lines 行的原文。
    line_no 为文件原始行号（line_offset = 剥离 frontmatter 占用的行数）。
    """
    lines = body.split("\n")
    headings = []
    for idx, line in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.+)$", line)
        if m:
            headings.append((idx, m.group(2).strip()))

    if regex:
        try:
            pattern = re.compile(keyword, re.IGNORECASE)
        except re.error as e:
            raise ValueError(f"无效正则 [{keyword}]: {e}") from e
        match = lambda line: pattern.search(line) is not None  # noqa: E731
    else:
        kw = keyword.lower()
        match = lambda line: kw in line.lower()  # noqa: E731

    hits = []
    for idx, line in enumerate(lines):
        if keyword and match(line):
            # 向上找最近标题作为所属小节
            section = next((t for hi, t in reversed(headings) if hi < idx), "")
            lo = max(0, idx - context_lines)
            hi = min(len(lines), idx + context_lines + 1)
            hits.append({
                "section": section,
                "line_no": idx + 1 + line_offset,
                "context": "\n".join(lines[lo:hi]),
            })
    return hits


def render_search_results(hits: list, keyword: str, max_hits: int | None = None) -> str:
    """渲染关键词命中结果；max_hits 限制输出条数（超出提示剩余数），默认 10（防刷屏）。"""
    if not hits:
        return f"正文中未找到关键词 [{keyword}]。可先用 --list 查看实际标题，或换关键词重试。"
    if max_hits is None:
        max_hits = 10
    shown = hits[:max_hits]
    blocks = []
    for h in shown:
        loc = f"第 {h['line_no']} 行"
        section = f"（小节：{h['section']}）" if h["section"] else ""
        blocks.append(f"### {loc}{section}\n\n{h['context']}")
    header = f"关键词 [{keyword}] 命中 {len(hits)} 处"
    if len(shown) < len(hits):
        header += f"，仅显示前 {len(shown)} 处"
    body = "\n\n---\n\n".join(blocks)
    tail = (f"\n\n> 另有 {len(hits) - len(shown)} 处未显示。"
            f"可加 --max <N> 增加条数，或换更精确的关键词/正则。") if len(shown) < len(hits) else ""
    return f"{header}：\n\n{body}{tail}"


_MODES = ("--abstract", "--list", "--search", "--at")
_OPTS = ("--max", "--regex", "--from", "--no-gist")


def _parse_args(args: list) -> dict:
    """解析 CLI 参数：位置参数（笔记路径）+ 互斥模式 + 选项。

    模式参数后跟值（--at/--search/--max），值紧随其后。
    返回 {paths, mode, target, max_hits, regex}。
    """
    parsed: dict[str, Any] = {"paths": [], "mode": None, "target": None,
                              "max_hits": None, "regex": False, "show_gist": True}
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("--"):
            if a in _MODES:
                if parsed["mode"] is not None:
                    print("错误：--abstract / --list / --at / --search "
                          "为互斥模式，只能指定一个", file=sys.stderr)
                    sys.exit(2)
                parsed["mode"] = a
                if a in ("--at", "--search"):
                    if i + 1 >= len(args) or args[i + 1].startswith("--") or not args[i + 1]:
                        print(f"错误：{a} 需要参数", file=sys.stderr)
                        sys.exit(2)
                    parsed["target"] = args[i + 1]
                    i += 1
            elif a == "--max":
                if i + 1 >= len(args) or args[i + 1].startswith("--"):
                    print("错误：--max 需要数字参数", file=sys.stderr)
                    sys.exit(2)
                try:
                    parsed["max_hits"] = int(args[i + 1])
                except ValueError:
                    print(f"错误：--max 需要整数，收到 [{args[i + 1]}]", file=sys.stderr)
                    sys.exit(2)
                if parsed["max_hits"] <= 0:
                    print("错误：--max 需为正整数", file=sys.stderr)
                    sys.exit(2)
                i += 1
            elif a == "--regex":
                parsed["regex"] = True
            elif a == "--no-gist":
                parsed["show_gist"] = False
            else:
                print(f"错误：未知选项 [{a}]", file=sys.stderr)
                sys.exit(2)
        else:
            parsed["paths"].append(a)
        i += 1
    return parsed


def _load(note_path) -> tuple:
    """读取笔记，返回 (frontmatter, body, line_offset)。

    line_offset = 剥离 frontmatter 占用的行数（frontmatter + 两个 --- 分隔行），
    用于 --search 的行号换算为文件原始行号。
    """
    path = Path(note_path)
    if not path.exists():
        print(f"错误：笔记不存在 {note_path}", file=sys.stderr)
        sys.exit(1)
    if path.is_dir():
        print(f"错误：{note_path} 是目录，--abstract/--list/--at/--search 需要笔记文件",
              file=sys.stderr)
        sys.exit(2)
    raw = read_file(path)
    fm, body = split_frontmatter(raw)
    line_offset = raw.count("\n") - body.count("\n")
    return fm, body, line_offset


def _print_search(note_path: str, target: str, regex: bool, max_hits: int | None,
                  exit_on_miss: bool = True, silent_miss: bool = False) -> bool:
    """对单篇笔记执行 --search 并输出；返回是否命中。

    exit_on_miss：单篇模式无命中时退出 1；
    silent_miss：批量模式无命中的笔记完全静默（聚焦命中，全部未命中时由调用方汇总）。
    """
    fm, body, line_offset = _load(note_path)
    try:
        hits = find_section_context(body, target, regex=regex, line_offset=line_offset)
    except ValueError as e:
        print(f"错误：{e}", file=sys.stderr)
        sys.exit(2)
    if not hits and silent_miss:
        return False
    name = Path(note_path).stem
    print(f"## {name}\n")
    print(render_search_results(hits, target, max_hits))
    if not hits and exit_on_miss:
        sys.exit(1)
    return bool(hits)


def _print_help():
    print("用法: papergate.py note [<note.md|dir...>] [--abstract | --list | --at <目标> | "
          "--search <关键词>] [选项]")
    print("  --abstract            读摘要（正文 ## Abstract / ## 摘要 段，按笔记 lang 适配）")
    print("  --list                列出整棵标题树 + 节摘要，末尾附节摘要回执（多篇笔记为批量目录视图，不带回执）")
    print("  --at <目标>           读取目标小节（编号前缀或标题，如 \"2.1\"）")
    print("  --search <关键词>     关键词定位：返回命中所在小节标题 + 上下文（支持多篇/全库）")
    print("选项:")
    print("  --max <N>             --search 最多显示 N 处命中（默认 10）")
    print("  --regex               --search 按正则匹配（忽略大小写）")
    print("  --no-gist             --list 只显示标题，不附节摘要")
    print("说明:")
    print("  未提供路径且当前项目存在 references/notes/ 目录时，--search/--list 默认扫描全库笔记。")
    print("退出码: 0=成功取到内容/全部命中；1=未找到/有缺失；2=用法错误")


# ═══════════════════════════════════════════════════════════════════════
# note 子命令：结构化读取（AI 只调接口，不直读 md）
# ═══════════════════════════════════════════════════════════════════════
#
# 与低层 --list/--at/--abstract/--search 并存的是「按笔记语义取内容」的一组
# 子命令。旧笔记（note_type: full_text|evidence_card|concept_note）与新笔记
# （title [+doi/source] + 可选 ## 要点/摘录/全文/不该用来支撑）都能读：
#
#   note list   [--has-excerpt|--no-excerpt|--full] [--limit N] [--json]
#   note show   <citekey> [--section 要点|摘录|全文|边界] [--limit N] [--json]
#   note find   "<query>" [--scope 摘录|要点|全文] [--limit N] [--json]
#   note excerpt <citekey> [--locator "p.12"] [--limit N] [--json]
#   note full   <citekey> (--page N | --around "<query>") [--chars 3000] [--json]
#   note audit  <citekey> [--json]
#   note locate <citekey> --quote "..." [--json]
#
# 输出约束：show 默认不返回全文；full 必须给 --page 或 --around，单次硬上限
# 6000 字；所有命令都给「还有 N 条」式截断提示。

NOTE_SUBCOMMANDS = ("list", "show", "find", "excerpt", "full", "audit", "locate")

# 新格式的规范节名 → 旧格式里承担同一角色的节名。归一化后按小写精确匹配。
_POINT_ALIASES = ("要点", "核心贡献", "关键发现", "研究问题", "方法", "摘要", "abstract")
_EXCERPT_ALIASES = ("摘录", "证据摘录")
_FULL_ALIASES = ("全文",)
_BOUNDARY_ALIASES = ("边界", "不该用来支撑", "局限", "适用范围")

_DEFAULT_FULL_CHARS = 3000
_MAX_FULL_CHARS = 6000
_MAX_SHOW_CHARS = 12000
_PAGE_MARKER_RE = re.compile(r"^\s*<!--\s*Page\s+(\d+)\s*-->\s*$", re.IGNORECASE)
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_LOCATOR_FALLBACK_RE = re.compile(
    r"\b(?:p\.\s*\d+(?:\s*[-–,]\s*\d+)*|https?://[^\s｜|]+)", re.IGNORECASE)


def _note_die(msg: str, code: int = 2) -> NoReturn:
    print(f"错误：{msg}", file=sys.stderr)
    sys.exit(code)


def _emit_json(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _parse_sub_args(args: list, value_opts: tuple = (), flag_opts: tuple = ()):
    """解析子命令参数；--json 对所有子命令通用。"""
    values = {k: None for k in value_opts}
    flags: dict[str, bool] = {k: False for k in flag_opts}
    flags["json"] = False
    pos: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--json":
            flags["json"] = True
        elif a in value_opts:
            if i + 1 >= len(args) or args[i + 1].startswith("--"):
                _note_die(f"{a} 需要参数")
            values[a] = args[i + 1]
            i += 1
        elif a in flag_opts:
            flags[a] = True
        elif a.startswith("--"):
            _note_die(f"未知选项 [{a}]")
        else:
            pos.append(a)
        i += 1
    return pos, values, flags


def _parse_positive_int(raw: str | None, name: str) -> int | None:
    if raw is None:
        return None
    try:
        value = int(raw)
    except ValueError:
        _note_die(f"{name} 需要整数，收到 [{raw}]")
    if value <= 0:
        _note_die(f"{name} 需为正整数")
    return value


def _notes_dir() -> Path:
    """定位 references/notes/：优先当前项目，其次当前目录。"""
    cwd = Path.cwd()
    candidates = []
    root = find_project_root(cwd)
    if root is not None:
        candidates.append(root / "references" / "notes")
    candidates.append(cwd / "references" / "notes")
    for cand in candidates:
        if cand.is_dir():
            return cand
    return candidates[0]


def _project_root(notes_dir: Path | None = None) -> Path:
    root = find_project_root(Path.cwd())
    if root is not None:
        return root
    if notes_dir is not None and notes_dir.name == "notes" and notes_dir.parent.name == "references":
        return notes_dir.parent.parent
    return Path.cwd()


def _iter_notes(notes_dir: Path):
    if not notes_dir.is_dir():
        _note_die(f"未找到笔记目录: {notes_dir}", code=1)
    for path in sorted(notes_dir.glob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        yield path


def _resolve_note(spec: str, notes_dir: Path) -> Path | None:
    direct = Path(spec)
    if direct.is_file():
        return direct
    cand = notes_dir / (spec if spec.lower().endswith(".md") else f"{spec}.md")
    if cand.is_file():
        return cand
    return None


def _norm_title(title: str) -> str:
    """去掉标题编号与尾随冒号，供节名别名匹配。"""
    t = title.strip()
    t = re.sub(r"^(?:\d+(?:\.\d+)*[.)、]?\s*|[一二三四五六七八九十]+[、.)]\s*)", "", t)
    return t.strip().strip("：: ").lower()


def _split_sections(body: str) -> list[dict]:
    """把正文切成标题节：每节含 title/level/content（不含标题行）。"""
    lines = body.split("\n")
    heads: list[tuple[int, int, str]] = []
    for i, line in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if m:
            heads.append((i, len(m.group(1)), m.group(2).strip()))
    out = []
    for idx, (i, level, title) in enumerate(heads):
        end = len(lines)
        for j, lv2, _ in heads[idx + 1:]:
            if lv2 <= level:
                end = j
                break
        out.append({
            "title": title,
            "level": level,
            "line": i + 1,
            "content": "\n".join(lines[i + 1:end]).strip("\n"),
        })
    return out


def _sections_matching(sections: list[dict], aliases: tuple) -> list[dict]:
    wanted = {a.lower() for a in aliases}
    return [s for s in sections if _norm_title(s["title"]) in wanted]


def _preferred_sections(sections: list[dict], primary: str, aliases: tuple) -> list[dict]:
    """优先取标准节名；没有才回退旧别名。

    旧笔记可能只有 `## 核心贡献` 等别名节；新格式一律用标准节名。
    标准节存在时只取标准节，避免同时命中父节与旧别名。
    """
    primary_match = _sections_matching(sections, (primary,))
    return primary_match or _sections_matching(sections, aliases)


def _parse_excerpts(section_content: str) -> list[dict]:
    """解析 `## 摘录` 下的条目：位置（粗体）+ 支撑 + 原文引用块。

    兼容两种写法：`- **p.12**｜支撑：…｜2026-11-06` + 缩进 `> 原文`，
    以及没有引用块、正文直接跟在条目行后的旧写法。无定位的条目 locator=None，
    由 audit 统计（**不猜页码**）。
    """
    items: list[list[str]] = []
    cur: list[str] = []
    for line in section_content.split("\n"):
        m = re.match(r"^(\s*)[-*+]\s+(.*)$", line)
        if m and len(m.group(1)) <= 2:
            if cur:
                items.append(cur)
            cur = [m.group(2)]
        elif cur:
            cur.append(line)
    if cur:
        items.append(cur)

    out = []
    for item_lines in items:
        if not item_lines:
            continue
        header = item_lines[0].strip()
        rest = item_lines[1:]
        locator = None
        bm = _BOLD_RE.search(header)
        if bm:
            locator = bm.group(1).strip() or None
        if not locator:
            lm = _LOCATOR_FALLBACK_RE.search(header)
            if lm:
                locator = lm.group(0).strip()
        dm = _DATE_RE.search(header)
        quote_lines = []
        for ln in rest:
            qm = re.match(r"^\s*>\s?(.*)$", ln)
            if qm:
                quote_lines.append(qm.group(1))
        text = "\n".join(quote_lines).strip()
        if not text:
            text = "\n".join(ln.strip() for ln in rest if ln.strip()).strip("｜| ")

        support = header
        if bm:
            support = (header[:bm.start()] + header[bm.end():]).strip()
        if dm:
            support = support.replace(dm.group(0), "")
        support = support.strip("｜|:：- ").strip()
        out.append({
            "locator": locator,
            "support": support or None,
            "date": dm.group(1) if dm else None,
            "text": text,
            "header": header,
        })
    return out


def _note_model(path: Path) -> dict:
    raw = read_file(path)
    fm_text, body = split_frontmatter(raw)
    fm = parse_frontmatter_dict(fm_text) or {}
    sections = _split_sections(body)
    note_type = str(fm.get("note_type") or "").strip().lower()
    fmt = "legacy" if note_type else "new"

    excerpts: list[dict] = []
    for sec in _sections_matching(sections, _EXCERPT_ALIASES):
        excerpts.extend(_parse_excerpts(sec["content"]))

    full_parts = [s["content"] for s in _sections_matching(sections, _FULL_ALIASES)
                  if s["content"].strip()]
    if full_parts:
        full_text = "\n\n".join(full_parts)
    elif fmt == "legacy" and note_type == "full_text":
        full_text = body.strip("\n")
    else:
        full_text = ""

    return {
        "path": path,
        "citekey": str(fm.get("citekey") or path.stem).strip(),
        "title": str(fm.get("title") or "").strip(),
        "doi": str(fm.get("doi") or "").strip(),
        "source": str(fm.get("source") or "").strip(),
        "frontmatter": fm,
        "format": fmt,
        "note_type": note_type,
        "sections": sections,
        "excerpts": excerpts,
        "full_text": full_text,
        "point_sections": _preferred_sections(sections, "要点", _POINT_ALIASES),
        "boundary_sections": _preferred_sections(sections, "不该用来支撑", _BOUNDARY_ALIASES),
    }


def _frontmatter_info(fm: dict, fmt: str) -> dict:
    fields = list(fm.keys())
    valid = [k for k in fields if fm.get(k) not in (None, "")]
    if fmt == "legacy":
        required = ["title", "source", "citekey", "note_type", "generated_by"]
        if str(fm.get("note_type") or "").strip().lower() == "evidence_card":
            required.append("source_kind")
    else:
        required = ["title"]
    missing = [k for k in required if not str(fm.get(k) or "").strip()]
    return {
        "fields": fields,
        "valid_fields": valid,
        "required_fields": required,
        "missing_required": missing,
    }


def _page_segments(text: str) -> tuple[list[dict], str]:
    """按 `<!-- Page N -->` 切页；无页标记返回 ([], "unmarked")。

    **不拿 `##` 标题冒充页码**：旧转录没有页标记时，页码不可知，
    `note full --page` 必须明确拒绝并使用 `--around`/`note locate`。
    """
    lines = text.split("\n")
    markers = []
    for i, line in enumerate(lines):
        m = _PAGE_MARKER_RE.match(line)
        if m:
            markers.append((int(m.group(1)), i))
    if not markers:
        return [], "unmarked"
    out = []
    for idx, (page, start) in enumerate(markers):
        end = markers[idx + 1][1] if idx + 1 < len(markers) else len(lines)
        seg = "\n".join(lines[start + 1:end]).strip()
        out.append({"page": page, "text": seg, "chars": len(seg)})
    return out, "marked"


def _page_for_offset(text: str, pos: int) -> int | None:
    cur = None
    offset = 0
    for line in text.split("\n"):
        m = _PAGE_MARKER_RE.match(line)
        if m:
            cur = int(m.group(1))
        if offset > pos:
            break
        offset += len(line) + 1
    return cur


def _window_around(text: str, query: str, chars: int) -> tuple[str, int] | None:
    pos = text.lower().find(query.lower())
    if pos < 0:
        return None
    half = max(0, chars // 2)
    start = max(0, pos - half)
    end = min(len(text), start + chars)
    start = max(0, end - chars)
    segment = text[start:end]
    if start > 0:
        segment = "…" + segment
    if end < len(text):
        segment = segment + "…"
    return segment, pos


def _truncate_text(text: str, chars: int) -> tuple[str, bool]:
    if len(text) <= chars:
        return text, False
    return (text[:chars].rstrip()
            + f"\n\n…（已截断：本段共 {len(text)} 字，仅显示前 {chars} 字；"
              f"可用 --chars 调整，上限 {_MAX_FULL_CHARS}）"), True


def _apply_show_cap(text: str) -> tuple[str, bool]:
    if len(text) <= _MAX_SHOW_CHARS:
        return text, False
    return (text[:_MAX_SHOW_CHARS].rstrip()
            + f"\n\n…（输出已截断：共 {len(text)} 字，上限 {_MAX_SHOW_CHARS} 字）"), True


def _locator_match(locator: str | None, query: str) -> bool:
    """位置前缀/包含匹配：`p.12` 命中 `p.12`、`p.12-13`；不命中 `p.123` 的 `p.12` 之外项。"""
    if not locator:
        return False
    norm = re.sub(r"\s+", "", locator.lower())
    q = re.sub(r"\s+", "", query.lower())
    if not q:
        return False
    if norm == q:
        return True
    if norm.startswith(q):
        # 前缀要落在数字边界上：p.12 命中 p.12-13，但不许 p.1 命中 p.12
        rest = norm[len(q):]
        if not rest or not rest[0].isdigit():
            return True
    return re.search(rf"(^|[^0-9a-z]){re.escape(q)}([^0-9a-z]|$)", norm) is not None


def _excerpt_payload(e: dict) -> dict:
    return {k: e.get(k) for k in ("locator", "support", "date", "text", "header")}


def _render_excerpts(excerpts: list[dict], limit: int, heading: str = "摘录") -> tuple[str, int, int]:
    shown = excerpts[:limit]
    lines = [f"## {heading}（{len(excerpts)} 条）"]
    if not excerpts:
        lines.append("（无摘录）")
    for i, e in enumerate(shown, 1):
        loc = e["locator"] or "（缺定位）"
        meta = f"｜{e['support']}" if e["support"] else ""
        date = f"｜{e['date']}" if e["date"] else ""
        lines.append(f"{i}. **{loc}**{meta}{date}")
        if e["text"]:
            for ln in e["text"].split("\n"):
                lines.append(f"   > {ln}")
    remaining = len(excerpts) - len(shown)
    if remaining > 0:
        lines.append(f"还有 {remaining} 条，用 --limit 查看。")
    return "\n".join(lines), len(shown), remaining


def _render_sections(sections: list[dict], heading: str) -> str:
    lines = [f"## {heading}"]
    if not sections:
        lines.append("（无）")
    for sec in sections:
        # 标准节名与请求的 heading 相同时不重复加子标题：`## 要点` 的内容
        # 已经包含 `### 核心贡献` 等子节，再加一个 `### 要点` 只是噪音。
        if _norm_title(sec["title"]) == _norm_title(heading):
            lines.append(sec["content"].strip() or "（空）")
        else:
            lines.append(f"### {sec['title']}")
            lines.append(sec["content"].strip() or "（空）")
    return "\n".join(lines)


def _full_index(model: dict) -> dict:
    full_text = model["full_text"]
    if not full_text.strip():
        return {"available": False, "segmentation": "none", "total_chars": 0,
                "pages": [], "page_status": "none",
                "hint": "本篇无全文节（旧 evidence_card/concept_note 通常没有）。"}
    pages, kind = _page_segments(full_text)
    if model["format"] == "legacy" and kind == "unmarked":
        page_status = "未标（旧转录）"
    elif kind == "unmarked":
        page_status = "未标"
    else:
        page_status = "有"
    return {
        "available": True,
        "segmentation": kind,
        "total_chars": len(full_text),
        "page_status": page_status,
        "pages": [{"page": p["page"], "chars": p["chars"]} for p in pages],
        "hint": ("正文须用 note full <citekey> --page N 或 --around \"关键词\"。"
                 if kind == "marked" else
                 "本篇全文无页码，用 note full --around 或先跑 note locate --quote 定位。"),
    }


def _render_full_index(model: dict, idx: dict) -> str:
    if not idx["available"]:
        return f"## 全文\n\n{idx['hint']}"
    lines = ["## 全文（索引）",
             f"页码：{idx['page_status']}",
             f"共 {idx['total_chars']} 字"]
    if idx["pages"]:
        lines.append("页 / 字符数：")
        for p in idx["pages"]:
            lines.append(f"- p.{p['page']}（{p['chars']} 字）")
    else:
        lines.append("（无页标记，无法按页索引）")
    lines.append(idx["hint"])
    return "\n".join(lines)


def _cmd_list(args: list) -> None:
    pos, vals, flags = _parse_sub_args(
        args, value_opts=("--limit",),
        flag_opts=("--has-excerpt", "--no-excerpt", "--full"))
    if pos:
        _note_die("note list 不接受位置参数")
    if flags["--has-excerpt"] and flags["--no-excerpt"]:
        _note_die("--has-excerpt 与 --no-excerpt 互斥")
    limit = _parse_positive_int(vals["--limit"], "--limit") or 200

    notes = []
    for path in _iter_notes(_notes_dir()):
        model = _note_model(path)
        if flags["--has-excerpt"] and not model["excerpts"]:
            continue
        if flags["--no-excerpt"] and model["excerpts"]:
            continue
        if flags["--full"] and not model["full_text"].strip():
            continue
        notes.append(model)
    notes.sort(key=lambda m: m["citekey"])

    shown = notes[:limit]
    remaining = len(notes) - len(shown)
    if flags["json"]:
        _emit_json([{
            "citekey": m["citekey"],
            "path": str(m["path"]),
            "format": m["format"],
            "title": m["title"],
            "sections": [s["title"] for s in m["sections"]],
            "excerpt_count": len(m["excerpts"]),
            "has_excerpt": bool(m["excerpts"]),
            "has_full_text": bool(m["full_text"].strip()),
        } for m in shown])
        return

    print(f"共 {len(notes)} 篇笔记")
    if not notes:
        print("无匹配笔记。")
        return
    for m in shown:
        full = "有" if m["full_text"].strip() else "无"
        print(f"- {m['citekey']}  {m['format']}  摘录:{len(m['excerpts'])}  全文:{full}"
              f"  {m['title']}")
    if remaining > 0:
        print(f"还有 {remaining} 篇，用 --limit 查看。")


def _cmd_show(args: list) -> None:
    pos, vals, flags = _parse_sub_args(
        args, value_opts=("--section", "--limit"))
    if len(pos) != 1:
        _note_die("用法: note show <citekey> [--section 要点|摘录|全文|边界]")
    section = vals["--section"]
    allowed = ("要点", "摘录", "全文", "边界")
    if section is not None and section not in allowed:
        _note_die(f"--section 只接受 {'/'.join(allowed)}")
    limit = _parse_positive_int(vals["--limit"], "--limit") or 10

    notes_dir = _notes_dir()
    path = _resolve_note(pos[0], notes_dir)
    if path is None:
        _note_die(f"未找到笔记: {pos[0]}", code=1)
    model = _note_model(path)
    citekey = model["citekey"]

    if section == "全文":
        idx = _full_index(model)
        if flags["json"]:
            # 固定字段：与默认 show 同一套键，full_text 只在 --section 全文 时非空
            _emit_json({
                "citekey": citekey,
                "path": str(model["path"]),
                "format": model["format"],
                "title": model["title"],
                "doi": model["doi"],
                "source": model["source"],
                "section": "全文",
                "sections": [],
                "excerpts": [],
                "excerpt_total": len(model["excerpts"]),
                "excerpt_count": len(model["excerpts"]),
                "remaining_excerpts": 0,
                "full_text": idx,
                "hint": idx["hint"],
                "truncated": False,
            })
            return
        print(f"# {citekey}（{model['format']}）")
        print()
        print(_render_full_index(model, idx))
        return

    if section == "要点":
        sections = model["point_sections"]
    elif section == "边界":
        sections = model["boundary_sections"]
    else:
        sections = (model["point_sections"] + model["boundary_sections"]
                    if section is None else [])

    all_excerpt_total = len(model["excerpts"])
    excerpts = model["excerpts"] if section in (None, "摘录") else []
    shown_excerpts = excerpts[:limit]
    remaining = (all_excerpt_total - len(shown_excerpts)
                 if section in (None, "摘录") else 0)

    if flags["json"]:
        _emit_json({
            "citekey": citekey,
            "path": str(model["path"]),
            "format": model["format"],
            "title": model["title"],
            "doi": model["doi"],
            "source": model["source"],
            "section": section,
            "sections": [{"title": s["title"], "content": s["content"]} for s in sections],
            "excerpts": [_excerpt_payload(e) for e in shown_excerpts],
            "excerpt_total": all_excerpt_total,
            "excerpt_count": all_excerpt_total,
            "remaining_excerpts": remaining,
            "full_text": None,
            "hint": None,
            "truncated": False,
        })
        return

    lines = [f"# {citekey}（{model['format']}）"]
    if model["title"]:
        lines.append(f"标题: {model['title']}")
    if model["doi"]:
        lines.append(f"DOI: {model['doi']}")
    if model["source"]:
        lines.append(f"来源: {model['source']}")
    lines.append("")

    if section in (None, "要点"):
        lines.append(_render_sections(model["point_sections"], "要点"))
        lines.append("")
    if section in (None, "摘录"):
        text, _, _ = _render_excerpts(excerpts, limit)
        lines.append(text)
        lines.append("")
    if section in (None, "边界"):
        lines.append(_render_sections(model["boundary_sections"], "边界"))
        lines.append("")

    text, _ = _apply_show_cap("\n".join(lines).rstrip())
    print(text)


def _search_excerpts(model: dict, query: str) -> list[dict]:
    q = query.lower()
    hits = []
    for e in model["excerpts"]:
        hay = "\n".join(filter(None, (e["header"], e["text"], e["support"])))
        if q in hay.lower():
            snippet = (e["text"] or e["support"] or e["header"]).strip()
            hits.append({
                "citekey": model["citekey"],
                "scope": "摘录",
                "locator": e["locator"],
                "section": "摘录",
                "text": snippet[:500],
            })
    return hits


def _first_matching_line(content: str, query: str) -> tuple[str, int]:
    q = query.lower()
    offset = 0
    for line in content.split("\n"):
        if q in line.lower():
            return line.strip(), offset
        offset += len(line) + 1
    return "", 0


def _search_points(model: dict, query: str) -> list[dict]:
    q = query.lower()
    hits = []
    for sec in model["point_sections"]:
        if q in sec["content"].lower():
            line, _ = _first_matching_line(sec["content"], query)
            hits.append({
                "citekey": model["citekey"],
                "scope": "要点",
                "locator": f"要点/{sec['title']}",
                "section": sec["title"],
                "text": line[:500],
            })
    return hits


def _search_full(model: dict, query: str) -> list[dict]:
    if not model["full_text"]:
        return []
    line, offset = _first_matching_line(model["full_text"], query)
    if not line:
        return []
    page = _page_for_offset(model["full_text"], offset)
    return [{
        "citekey": model["citekey"],
        "scope": "全文",
        "locator": f"p.{page}" if page is not None else "全文",
        "section": "全文",
        "text": line[:500],
    }]


def _cmd_find(args: list) -> None:
    pos, vals, flags = _parse_sub_args(
        args, value_opts=("--scope", "--limit"))
    if len(pos) != 1 or not pos[0].strip():
        _note_die('用法: note find "<query>" [--scope 摘录|要点|全文]')
    query = pos[0]
    scope = vals["--scope"]
    if scope is not None and scope not in ("摘录", "要点", "全文"):
        _note_die("--scope 只接受 摘录/要点/全文")
    limit = _parse_positive_int(vals["--limit"], "--limit") or 10

    notes_dir = _notes_dir()
    models = [_note_model(p) for p in _iter_notes(notes_dir)]

    if scope == "摘录":
        hits = [h for m in models for h in _search_excerpts(m, query)]
    elif scope == "要点":
        hits = [h for m in models for h in _search_points(m, query)]
    elif scope == "全文":
        hits = [h for m in models for h in _search_full(m, query)]
    else:
        # 默认：优先摘录，摘录无命中再退到要点（两者都不搜全文，避免刷屏）
        hits = [h for m in models for h in _search_excerpts(m, query)]
        if not hits:
            hits = [h for m in models for h in _search_points(m, query)]

    shown = hits[:limit]
    remaining = len(hits) - len(shown)
    if flags["json"]:
        _emit_json({
            "query": query,
            "scope": scope or "auto",
            "total": len(hits),
            "count": len(hits),
            "shown": len(shown),
            "hits": shown,
        })
        return

    if not hits:
        print(f"无命中：{query}")
        return
    print(f"命中 {len(hits)} 处（范围：{scope or '摘录优先，其次要点'}）")
    for h in shown:
        loc = h["locator"] or "（缺定位）"
        print(f"- {h['citekey']}｜{h['scope']}｜{loc}｜{h['text']}")
    if remaining > 0:
        print(f"还有 {remaining} 条，用 --limit 查看。")


def _cmd_excerpt(args: list) -> None:
    pos, vals, flags = _parse_sub_args(
        args, value_opts=("--locator", "--limit"))
    if len(pos) != 1:
        _note_die('用法: note excerpt <citekey> [--locator "p.12"]')
    notes_dir = _notes_dir()
    path = _resolve_note(pos[0], notes_dir)
    if path is None:
        _note_die(f"未找到笔记: {pos[0]}", code=1)
    model = _note_model(path)
    locator_filter = vals["--locator"]
    limit = _parse_positive_int(vals["--limit"], "--limit") or 50

    excerpts = model["excerpts"]
    if locator_filter is not None:
        excerpts = [e for e in excerpts if _locator_match(e["locator"], locator_filter)]
    shown = excerpts[:limit]

    if flags["json"]:
        _emit_json({
            "citekey": model["citekey"],
            "locator_filter": locator_filter,
            "total": len(excerpts),
            "count": len(excerpts),
            "shown": len(shown),
            "excerpts": [_excerpt_payload(e) for e in shown],
        })
        return

    if not model["excerpts"]:
        print(f"{model['citekey']}：本篇无摘录。")
        return
    if not excerpts:
        print(f"{model['citekey']}：无匹配定位 [{locator_filter}] 的摘录。")
        return
    text, _, _ = _render_excerpts(excerpts, limit)
    print(f"# {model['citekey']}\n")
    print(text)


def _cmd_full(args: list) -> None:
    pos, vals, flags = _parse_sub_args(
        args, value_opts=("--page", "--around", "--chars"))
    if len(pos) != 1:
        _note_die('用法: note full <citekey> (--page N | --around "<query>")')
    page_raw = vals["--page"]
    around = vals["--around"]
    if (page_raw is None) == (around is None):
        _note_die("--page 与 --around 必须且只能给一个")
    if around is not None and not around.strip():
        _note_die("--around 需要非空关键词")
    chars = _parse_positive_int(vals["--chars"], "--chars") or _DEFAULT_FULL_CHARS
    clamped = chars > _MAX_FULL_CHARS
    chars = min(chars, _MAX_FULL_CHARS)

    notes_dir = _notes_dir()
    path = _resolve_note(pos[0], notes_dir)
    if path is None:
        _note_die(f"未找到笔记: {pos[0]}", code=1)
    model = _note_model(path)
    full_text = model["full_text"]
    if not full_text.strip():
        _note_die(f"{model['citekey']}：本篇无全文，无法取窗口。", code=1)

    pages, kind = _page_segments(full_text)
    page = None
    around_pos = None
    if page_raw is not None:
        page = _parse_positive_int(page_raw, "--page")
        if kind == "unmarked":
            _note_die("本篇全文无页码，用 --around 或先跑 note locate", code=1)
        seg = next((p for p in pages if p["page"] == page), None)
        if seg is None:
            available = "、".join(str(p["page"]) for p in pages) or "无"
            _note_die(f"未找到第 {page} 页（可用页：{available}）", code=1)
        text = seg["text"]
        total_chars = len(full_text)
    else:
        window = _window_around(full_text, around or "", chars)
        if window is None:
            _note_die(f"全文未找到 [{around}]", code=1)
        text, around_pos = window
        page = _page_for_offset(full_text, around_pos)
        total_chars = len(full_text)

    text, truncated = _truncate_text(text, chars)
    if flags["json"]:
        _emit_json({
            "citekey": model["citekey"],
            "path": str(model["path"]),
            "format": model["format"],
            "mode": "page" if page_raw is not None else "around",
            "page": page if page_raw is not None else page,
            "around": around,
            "chars": chars,
            "clamped": clamped,
            "segmentation": kind,
            "total_chars": total_chars,
            "truncated": truncated,
            "text": text,
            "content": text,
        })
        return

    loc = f"p.{page}" if page_raw is not None else (
        f"p.{page}（--around {around}）" if page is not None else f"--around {around}")
    print(f"# {model['citekey']} — {loc}")
    print()
    print(text)
    if clamped:
        print(f"\n（--chars 超过上限，已按 {_MAX_FULL_CHARS} 字截取）")


def _cmd_audit(args: list) -> None:
    pos, _, flags = _parse_sub_args(args)
    if len(pos) != 1:
        _note_die("用法: note audit <citekey>")
    notes_dir = _notes_dir()
    path = _resolve_note(pos[0], notes_dir)
    if path is None:
        _note_die(f"未找到笔记: {pos[0]}", code=1)
    model = _note_model(path)
    fm_info = _frontmatter_info(model["frontmatter"], model["format"])
    missing_locator = sum(1 for e in model["excerpts"] if not e["locator"])
    has_full = bool(model["full_text"].strip())
    pages, kind = _page_segments(model["full_text"]) if has_full else ([], "none")
    legacy = model["format"] == "legacy"
    page_status = ("none" if not has_full else
                   ("未标（旧转录）" if legacy and kind == "unmarked" else
                    ("有" if kind == "marked" else "未标")))

    issues = []
    if legacy:
        issues.append("旧格式，待迁移")
    if legacy and has_full and kind == "unmarked":
        issues.append("旧格式全文无页码（页码：未标（旧转录）），可按需用 note locate --quote 定位")
    if missing_locator:
        issues.append(f"{missing_locator} 条摘录缺定位")
    if not model["excerpts"]:
        issues.append("无摘录")
    if not has_full:
        issues.append("无全文")
    if fm_info["missing_required"]:
        issues.append("frontmatter 缺必填字段：" + "、".join(fm_info["missing_required"]))

    payload = {
        "citekey": model["citekey"],
        "path": str(model["path"]),
        "format": model["format"],
        "legacy": legacy,
        "note_type": model["note_type"] or None,
        "frontmatter": fm_info,
        "frontmatter_valid_fields": fm_info["valid_fields"],
        "sections": [s["title"] for s in model["sections"]],
        "excerpt_count": len(model["excerpts"]),
        "missing_locator": missing_locator,
        "excerpts": {
            "count": len(model["excerpts"]),
            "missing_locator": missing_locator,
        },
        "has_excerpt": bool(model["excerpts"]),
        "has_full_text": has_full,
        "full_text_pages": page_status,
        "has_boundary": bool(model["boundary_sections"]),
        "issues": issues,
    }
    if flags["json"]:
        _emit_json(payload)
        return

    print(f"# {model['citekey']}")
    print(f"格式: {'旧格式（待迁移）' if legacy else '新格式'}")
    print(f"frontmatter 有效字段: {', '.join(fm_info['valid_fields']) or '（无）'}")
    if fm_info["missing_required"]:
        print(f"frontmatter 缺必填: {', '.join(fm_info['missing_required'])}")
    print(f"摘录: {len(model['excerpts'])} 条（缺定位 {missing_locator} 条）")
    print(f"全文: {'有' if has_full else '无'}"
          + (f"（页码：{page_status}）" if has_full else ""))
    print(f"边界节: {'有' if model['boundary_sections'] else '无'}")
    print("问题: " + ("；".join(issues) if issues else "无"))


def _norm_match_text(text: str) -> str:
    """定位用归一化：casefold，去掉空白与标点，只留字母/数字/CJK。"""
    text = text.casefold()
    return re.sub(r"[^\w一-鿿]+", "", text, flags=re.UNICODE)


def _pages_from_markdown(text: str) -> list[tuple[int, str]]:
    pages: list[tuple[int, str]] = []
    cur = None
    buf: list[str] = []
    for line in text.split("\n"):
        m = _PAGE_MARKER_RE.match(line)
        if m:
            if cur is not None:
                pages.append((cur, "\n".join(buf)))
            cur = int(m.group(1))
            buf = []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        pages.append((cur, "\n".join(buf)))
    return pages


def _load_pdf_pages(project_root: Path, citekey: str):
    """按需取带页标记的全文：缓存 → PDF 文本层。返回 (pages, source, reason)。"""
    cache = project_root / "tmp" / "pdf_text" / citekey / f"{citekey}.md"
    if cache.is_file():
        cached = read_file(cache)
        pages = _pages_from_markdown(cached)
        if pages:
            return pages, "cache", None

    pdf = project_root / "references" / "pdfs" / f"{citekey}.pdf"
    if not pdf.is_file():
        return None, None, f"未找到 PDF: {pdf}"

    try:
        import fitz  # noqa: F401  # 先探测依赖，避免 pdf2text 直接 sys.exit
    except ImportError:
        return None, None, "需要 PyMuPDF（pip install PyMuPDF）才能从 PDF 提取文本层"

    skill_dir = Path(__file__).resolve().parent.parent / "skills" / "literature-manager"
    if str(skill_dir) not in sys.path:
        sys.path.insert(0, str(skill_dir))
    try:
        import pdf2text
        from lib_pdf_extract import build_markdown
        pages_text = pdf2text.extract_pages(str(pdf))
    except SystemExit:
        return None, None, f"PDF 文本层提取失败: {pdf.name}"
    except Exception as e:  # pragma: no cover - 依赖/损坏 PDF 的兜底
        return None, None, f"PDF 文本层提取失败: {e}"
    if not any(t.strip() for t in pages_text):
        return None, None, "PDF 文本层为空（疑似扫描版），无法定位"

    content = build_markdown(pages_text)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(content, encoding="utf-8")
    pages = [(i + 1, t) for i, t in enumerate(pages_text)]
    return pages, "pdf", None


def _cmd_locate(args: list) -> None:
    pos, vals, flags = _parse_sub_args(args, value_opts=("--quote",))
    if len(pos) != 1:
        _note_die('用法: note locate <citekey> --quote "..."')
    quote = vals["--quote"]
    if quote is None or not quote.strip():
        _note_die("--quote 需要非空原文片段")

    notes_dir = _notes_dir()
    path = _resolve_note(pos[0], notes_dir)
    if path is None:
        _note_die(f"未找到笔记: {pos[0]}", code=1)
    model = _note_model(path)
    project_root = _project_root(notes_dir)

    # PDF/缓存按文件名（= citekey 命名规范）定位，不依赖 frontmatter 是否写对
    pages, source, reason = _load_pdf_pages(project_root, path.stem)
    if pages is None and model["full_text"]:
        # PDF/缓存不可得时的最后兜底：笔记全文若自带页标记，仍可给出真实页码
        note_pages, kind = _page_segments(model["full_text"])
        if kind == "marked":
            pages = [(p["page"], p["text"]) for p in note_pages]
            source, reason = "note", None

    qnorm = _norm_match_text(quote)
    if not qnorm:
        _note_die("--quote 归一化后为空（只有空白/标点）")

    candidates: list[int] = []
    occurrences = 0
    if pages:
        parts = []
        offsets: list[tuple[int, int]] = []
        cursor = 0
        for page_no, text in pages:
            norm = _norm_match_text(text)
            offsets.append((cursor, page_no))
            parts.append(norm)
            cursor += len(norm)
        combined = "".join(parts)
        start = 0
        while True:
            idx = combined.find(qnorm, start)
            if idx < 0:
                break
            occurrences += 1
            page_no = next(p for off, p in reversed(offsets) if off <= idx)
            if page_no not in candidates:
                candidates.append(page_no)
            start = idx + 1

    matched = bool(candidates)
    ambiguous = len(candidates) > 1
    if matched:
        reason = "ok"
    elif pages is not None:
        reason = "全文未找到该句（归一化匹配）"
    elif reason is None:
        reason = "全文未找到该句（归一化匹配）"

    payload = {
        "citekey": model["citekey"],
        "query": quote,
        "matched": matched,
        "ambiguous": ambiguous,
        "locator": f"p.{candidates[0]}" if len(candidates) == 1 else None,
        "candidates": [f"p.{p}" for p in candidates],
        "occurrences": occurrences,
        "source": source,
        "reason": reason,
    }
    if flags["json"]:
        _emit_json(payload)
        return

    if not matched:
        print(f"{model['citekey']}：未定位到该句（{reason}）")
        return
    if ambiguous:
        print(f"{model['citekey']}：多处命中，候选页 "
              f"{'、'.join(payload['candidates'])}（ambiguous）")
    else:
        print(f"{model['citekey']}：{payload['locator']}（来源：{source}）")


def _print_note_help(sub: str | None = None) -> None:
    print("用法: papergate.py note <子命令> [参数...]")
    print()
    print("子命令:")
    print("  list    [--has-excerpt|--no-excerpt|--full] [--limit N] [--json]")
    print("          列出笔记与结构概况")
    print("  show    <citekey> [--section 要点|摘录|全文|边界] [--limit N] [--json]")
    print("          默认返回 要点+摘录+边界，**不返回全文**；--section 全文 只给索引/页标记")
    print('  find    "<query>" [--scope 摘录|要点|全文] [--limit N] [--json]')
    print("          优先搜摘录，其次要点；无命中明确说「无」")
    print('  excerpt <citekey> [--locator "p.12"] [--limit N] [--json]')
    print("          列摘录；--locator 做前缀/包含匹配（p.12 命中 p.12-13）")
    print('  full    <citekey> (--page N | --around "<query>") [--chars 3000] [--json]')
    print(f"          取全文窗口；单次上限 {_MAX_FULL_CHARS} 字")
    print("  audit   <citekey> [--json]")
    print("          报告 frontmatter/摘录/全文/边界与迁移状态")
    print('  locate  <citekey> --quote "..." [--json]')
    print("          旧全文无页码时，从 PDF 文本层定位真实页码（绝不编页码）")
    print()
    print("低层兼容模式:")
    print('  note <note.md> [--abstract | --list | --at <目标> | --search <关键词>]')


def note_main(args: list) -> None:
    sub = args[0]
    rest = args[1:]
    if "-h" in rest or "--help" in rest:
        _print_note_help(sub)
        return
    handlers = {
        "list": _cmd_list,
        "show": _cmd_show,
        "find": _cmd_find,
        "excerpt": _cmd_excerpt,
        "full": _cmd_full,
        "audit": _cmd_audit,
        "locate": _cmd_locate,
    }
    handlers[sub](rest)


def main():
    args = sys.argv[1:]
    if args and args[0] in NOTE_SUBCOMMANDS:
        note_main(args)
        return
    if not args:
        _print_note_help()
        print()
        _print_help()
        sys.exit(2)
    if args[0] in ("-h", "--help"):
        _print_note_help()
        print()
        _print_help()
        sys.exit(0)

    parsed = _parse_args(args)

    if parsed["mode"] is None:
        print("错误：未指定操作模式（--abstract / --list / --at / --search）",
              file=sys.stderr)
        sys.exit(2)

    # 路径缺省推导与目录展开
    if not parsed["paths"]:
        default_notes_dir = Path.cwd() / "references" / "notes"
        if default_notes_dir.is_dir():
            mds = sorted(default_notes_dir.glob("*.md"))
            if mds:
                parsed["paths"] = [str(m) for m in mds]

    if not parsed["paths"]:
        print("错误：未指定笔记文件（且当前项目 references/notes/ 下无 .md 文件）", file=sys.stderr)
        sys.exit(2)

    # 目录参数展开为 .md 文件列表
    expanded_paths = []
    for p_str in parsed["paths"]:
        p = Path(p_str)
        if p.is_dir():
            mds = sorted(p.glob("*.md"))
            if not mds:
                print(f"错误：目录 {p_str} 下未找到 .md 笔记文件", file=sys.stderr)
                sys.exit(2)
            expanded_paths.extend([str(m) for m in mds])
        else:
            expanded_paths.append(p_str)
    parsed["paths"] = expanded_paths

    if parsed["mode"] == "--search" and len(parsed["paths"]) > 1:
        # 批量搜索：多篇笔记同关键词（无命中笔记静默，聚焦命中）
        found_any = False
        for note_path in parsed["paths"]:
            found_any |= _print_search(note_path, parsed["target"],
                                       parsed["regex"], parsed["max_hits"],
                                       exit_on_miss=False, silent_miss=True)
        if not found_any:
            print(f"全部 {len(parsed['paths'])} 篇笔记均未命中 [{parsed['target']}]。")
            sys.exit(1)
        return

    note_path = parsed["paths"][0]
    name = Path(note_path).stem

    # 批量目录视图：多篇笔记 + --list
    if parsed["mode"] == "--list" and len(parsed["paths"]) > 1:
        for note_path in parsed["paths"]:
            fm, body, _ = _load(note_path)
            headings = list_headings(body)
            print(f"## {Path(note_path).stem}")
            if not headings:
                print("  （无标题结构）")
            else:
                tree = render_tree(headings, fold_deep=3,
                                   show_gist=parsed["show_gist"])
                for line in tree.split("\n"):
                    print(f"  {line}")
            print()
        return

    fm, body, _ = _load(note_path)

    if parsed["mode"] == "--abstract":
        # 通用设计：frontmatter 只放每篇文献都有的通用字段；abstract 属于非通用内容，
        # 放正文 `## Abstract` 标题段，由 AI 按标题层级定位，适配不同文献类型。
        # zh 笔记（lang: zh）用 `## 摘要` 标题段，锚点按笔记语言适配。
        lang_zh = fm is not None and bool(re.search(r"(?im)^lang:\s*['\"]?zh['\"]?\s*$", fm))
        abstract_section = ""
        for anchor in (("摘要", "Abstract") if lang_zh else ("Abstract", "摘要")):
            abstract_section = extract_at(body, anchor)
            if abstract_section:
                break
        if abstract_section:
            print(f"## {name}\n")
            print(abstract_section)
        else:
            print(f"## {name}\n")
            print("未找到摘要：正文无 `## Abstract`/`## 摘要` 段（该文献可能没有摘要，如书籍/报告）。")
            sys.exit(1)
        return

    if parsed["mode"] == "--list":
        headings = list_headings(body)
        print(f"## {name}\n")
        if not headings:
            print("正文中未发现任何标题。")
        else:
            print(render_tree(headings, show_gist=parsed["show_gist"]))
            # 回执只在单篇视图给：批量视图是浏览用的，121 篇各带一行即刷屏。
            receipt = render_gist_receipt(headings) if parsed["show_gist"] else ""
            if receipt:
                print(f"\n{receipt}")
        return

    if parsed["mode"] == "--search":
        _print_search(note_path, parsed["target"], parsed["regex"], parsed["max_hits"])
        return

    if parsed["mode"] == "--at":
        section = extract_at(body, parsed["target"])
        if section:
            print(f"## {name}\n")
            print(section)
        else:
            print(f"## {name}\n")
            print(f"目标 [{parsed['target']}] 下无正文内容（可能是只有子节的章，或标题不存在）。"
                  f"可先用 --list 查看实际标题/子节，再用 --at <子节> 精确读取。")
            sys.exit(1)
        return


if __name__ == "__main__":
    main()
