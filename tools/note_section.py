#!/usr/bin/env python3
"""note — 结构化读取文献笔记（AI 只调接口，不直接读 md）。

子命令:
  python3 papergate.py note list [--has-excerpt|--no-excerpt|--full] [--json]
  python3 papergate.py note show <citekey> [--section 要点|摘录|全文|边界] [--json]
  python3 papergate.py note find "<query>" [--scope 摘录|要点|全文] [--json]
  python3 papergate.py note excerpt <citekey> [--locator "p.12"] [--json]
  python3 papergate.py note full <citekey> (--page N | --around "<query>") [--json]
  python3 papergate.py note audit <citekey> [--json]
  python3 papergate.py note locate <citekey> --quote "..." [--json]

输出约束：show 默认不返回全文；full 必须给 --page 或 --around，单次硬上限
6000 字；所有命令都给「还有 N 条」式截断提示。
"""

import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, NoReturn

from lib_text import read_file, split_frontmatter
from lib_config import find_project_root
from lib_text import parse_frontmatter_dict

NOTE_SUBCOMMANDS = ("list", "show", "find", "excerpt", "full", "audit", "locate")

_POINT_TITLES = ("要点",)
_EXCERPT_TITLES = ("摘录",)
_FULL_TITLES = ("全文",)
_BOUNDARY_TITLES = ("适用边界", "不该用来支撑", "边界")

_DEFAULT_FULL_CHARS = 3000
_MAX_FULL_CHARS = 6000
_MAX_SHOW_CHARS = 12000
_PAGE_MARKER_RE = re.compile(
    r"^\s*<!--\s*Page\s+(\d+)(?:\s*\|\s*p\.([^>\s]+))?\s*-->\s*$",
    re.IGNORECASE)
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


def _norm_section_title(title: str) -> str:
    """去掉标题编号与尾随冒号，供节名别名匹配。"""
    t = title.strip()
    t = re.sub(r"^(?:\d+(?:\.\d+)*[.)、]?\s*|[一二三四五六七八九十]+[、.)]\s*)", "", t)
    return t.strip().strip("：: ").lower()


_SECTION_TITLES = frozenset(
    _norm_section_title(t)
    for t in (_POINT_TITLES + _EXCERPT_TITLES + _FULL_TITLES + _BOUNDARY_TITLES)
)


def _split_note_sections(body: str) -> list[dict]:
    """把正文切成标题节：每节含 title/level/content（不含标题行）。

    只认四个已知节名（要点/摘录/全文/适用边界）作边界——`## 全文` 里粘贴的
    PDF 文本本身带 `#`/`###` 标题，不能把它们当成新节，否则全文会被截断。
    """
    lines = body.split("\n")
    heads: list[tuple[int, int, str]] = []
    for i, line in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if m and _norm_section_title(m.group(2)) in _SECTION_TITLES:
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


def _sections_matching(sections: list[dict], titles: tuple) -> list[dict]:
    wanted = {a.lower() for a in titles}
    return [s for s in sections if _norm_section_title(s["title"]) in wanted]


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
    sections = _split_note_sections(body)

    excerpts: list[dict] = []
    for sec in _sections_matching(sections, _EXCERPT_TITLES):
        excerpts.extend(_parse_excerpts(sec["content"]))

    full_parts = [s["content"] for s in _sections_matching(sections, _FULL_TITLES)
                  if s["content"].strip()]
    full_text = "\n\n".join(full_parts) if full_parts else ""

    return {
        "path": path,
        "citekey": str(fm.get("citekey") or path.stem).strip(),
        "title": str(fm.get("title") or "").strip(),
        "doi": str(fm.get("doi") or "").strip(),
        "source": str(fm.get("source") or "").strip(),
        "frontmatter": fm,
        "sections": sections,
        "excerpts": excerpts,
        "full_text": full_text,
        "point_sections": _sections_matching(sections, _POINT_TITLES),
        "boundary_sections": _sections_matching(sections, _BOUNDARY_TITLES),
    }


def _frontmatter_info(fm: dict) -> dict:
    fields = list(fm.keys())
    valid = [k for k in fields if fm.get(k) not in (None, "")]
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
            markers.append((int(m.group(1)), i, (m.group(2) or "").strip()))
    if not markers:
        return [], "unmarked"
    out = []
    for idx, (page, start, label) in enumerate(markers):
        end = markers[idx + 1][1] if idx + 1 < len(markers) else len(lines)
        seg = "\n".join(lines[start + 1:end]).strip()
        out.append({"page": page, "label": label, "text": seg, "chars": len(seg)})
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
        if _norm_section_title(sec["title"]) == _norm_section_title(heading):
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
                "hint": "本篇无 `## 全文` 节。"}
    pages, kind = _page_segments(full_text)
    page_status = "未标" if kind == "unmarked" else "有"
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
        print(f"- {m['citekey']}  摘录:{len(m['excerpts'])}  全文:{full}"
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
        print(f"# {citekey}")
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

    lines = [f"# {citekey}"]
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
        # 文档历来写作 `--page p.12`；剥掉 p. 前缀，物理页与刊印页都能匹配
        raw = page_raw.strip()
        if raw.lower().startswith("p."):
            raw = raw[2:].strip()
        page = _parse_positive_int(raw, "--page")
        if kind == "unmarked":
            _note_die("本篇全文无页码，用 --around 或先跑 note locate", code=1)
        seg = next((p for p in pages
                    if str(p["page"]) == raw or (p.get("label") or "") == raw), None)
        if seg is None:
            available = "、".join(str(p["page"]) for p in pages) or "无"
            _note_die(f"未找到第 {page} 页（可用物理页：{available}）", code=1)
        page = seg["page"]
        page_label = seg.get("label") or None
        text = seg["text"]
        total_chars = len(full_text)
    else:
        window = _window_around(full_text, around or "", chars)
        if window is None:
            _note_die(f"全文未找到 [{around}]", code=1)
        text, around_pos = window
        page = _page_for_offset(full_text, around_pos)
        page_label = next((p.get("label") for p in pages if p["page"] == page), None)
        total_chars = len(full_text)

    text, truncated = _truncate_text(text, chars)
    if flags["json"]:
        _emit_json({
            "citekey": model["citekey"],
            "path": str(model["path"]),
            "mode": "page" if page_raw is not None else "around",
            "page": page,
            "page_label": page_label,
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

    shown = (f"p.{page_label}（PDF 第 {page} 页）" if page_label and page_label != str(page)
             else (f"p.{page}" if page is not None else f"--around {around}"))
    loc = f"{shown}（--around {around}）" if page_raw is None and page is not None else shown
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
    fm_info = _frontmatter_info(model["frontmatter"])
    missing_locator = sum(1 for e in model["excerpts"] if not e["locator"])
    has_full = bool(model["full_text"].strip())
    pages, kind = _page_segments(model["full_text"]) if has_full else ([], "none")
    page_status = ("none" if not has_full else ("有" if kind == "marked" else "未标"))

    issues = []
    if has_full and kind == "unmarked":
        issues.append("全文无页码标记，可按需用 note locate --quote 定位")
    if missing_locator:
        issues.append(f"{missing_locator} 条摘录缺定位")
    if fm_info["missing_required"]:
        issues.append("frontmatter 缺必填字段：" + "、".join(fm_info["missing_required"]))

    payload = {
        "citekey": model["citekey"],
        "path": str(model["path"]),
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
    print(f"frontmatter 有效字段: {', '.join(fm_info['valid_fields']) or '（无）'}")
    if fm_info["missing_required"]:
        print(f"frontmatter 缺必填: {', '.join(fm_info['missing_required'])}")
    print(f"摘录: {len(model['excerpts'])} 条（缺定位 {missing_locator} 条）")
    print(f"全文: {'有' if has_full else '无（可选）'}"
          + (f"（页码：{page_status}）" if has_full else ""))
    print(f"边界节: {'有' if model['boundary_sections'] else '无'}")
    print("问题: " + ("；".join(issues) if issues else "无"))


def _norm_match_text(text: str) -> str:
    """定位用归一化：NFKC（全角→半角）→ casefold → 去空白标点，只留字母/数字/CJK。"""
    text = unicodedata.normalize("NFKC", text).casefold()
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


def _page_labels_from_markdown(text: str) -> dict:
    """从 `<!-- Page N | p.465 -->` 取物理页 → 印刷页映射。"""
    labels = {}
    for line in text.split("\n"):
        m = _PAGE_MARKER_RE.match(line)
        if m and m.group(2):
            labels[int(m.group(1))] = m.group(2)
    return labels


def _load_pdf_pages(project_root: Path, citekey: str):
    """按需取带页标记的全文：缓存 → PDF 文本层。返回 (pages, labels, source, reason)。"""
    cache = project_root / "tmp" / "pdf_text" / citekey / f"{citekey}.md"
    if cache.is_file():
        cached = read_file(cache)
        pages = _pages_from_markdown(cached)
        if pages:
            return pages, _page_labels_from_markdown(cached), "cache", None

    pdf = project_root / "references" / "pdfs" / f"{citekey}.pdf"
    if not pdf.is_file():
        return None, {}, None, f"未找到 PDF: {pdf}"

    try:
        import pymupdf  # noqa: F401  # 先探测依赖，避免 pdf2text 直接 sys.exit
    except ImportError:
        try:
            import fitz  # noqa: F401  # 旧版 PyMuPDF
        except ImportError:
            return None, None, "需要 PyMuPDF（pip install 'PyMuPDF>=2.1'）才能从 PDF 提取文本层"

    skill_dir = Path(__file__).resolve().parent.parent / "skills" / "literature-manager"
    if str(skill_dir) not in sys.path:
        sys.path.insert(0, str(skill_dir))
    try:
        import pdf2text
        from lib_pdf_extract import build_markdown
        metas = pdf2text.extract_pages_meta(str(pdf))
    except SystemExit:
        return None, {}, None, f"PDF 文本层提取失败: {pdf.name}"
    except Exception as e:  # pragma: no cover - 依赖/损坏 PDF 的兜底
        return None, {}, None, f"PDF 文本层提取失败: {e}"
    pages_text = [m["text"] for m in metas]
    labels = {i + 1: m["label"] for i, m in enumerate(metas) if m["label"]}
    if not any(t.strip() for t in pages_text):
        return None, {}, None, "PDF 文本层为空（疑似扫描版），无法定位"

    content = build_markdown(pages_text, page_labels=[m["label"] for m in metas])
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(content, encoding="utf-8")
    pages = [(i + 1, t) for i, t in enumerate(pages_text)]
    return pages, labels, "pdf", None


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
    pages, labels, source, reason = _load_pdf_pages(project_root, path.stem)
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

    label = labels.get(candidates[0]) if len(candidates) == 1 and labels else None
    payload = {
        "citekey": model["citekey"],
        "query": quote,
        "matched": matched,
        "ambiguous": ambiguous,
        "locator": f"p.{candidates[0]}" if len(candidates) == 1 else None,
        "page_label": label,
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
    elif label and label != str(candidates[0]):
        print(f"{model['citekey']}：p.{label}（PDF 第 {candidates[0]} 页，来源：{source}）")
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
        sys.exit(2)
    if args[0] in ("-h", "--help"):
        _print_note_help()
        sys.exit(0)
    _note_die(f"未知子命令 `{args[0]}`（可用: {', '.join(NOTE_SUBCOMMANDS)}）", code=2)


if __name__ == "__main__":
    main()
