"""笔记索引、摘录分析与证据等级。"""

import re
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - 环境缺 pyyaml 时给出明确错误
    yaml = None
    raise RuntimeError("缺少 PyYAML 依赖，请先安装: pip install pyyaml")


from lib_text import read_file, split_frontmatter

_NOTE_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)")

# ── 新笔记模型：一份笔记 + 可选节，证据按「摘录条目」定级 ──────────────
# 摘录条目形如：
#   - **p.12**｜源侧命题：…｜边界：…
#     > 逐字原文……
# 位置（`**…**` 内）是唯一必需的回查凭据；源侧命题/边界可选。
EXCERPT_SECTION = "摘录"
POINTS_SECTION = "要点"
FULL_TEXT_SECTION = "全文"
_EXCERPT_ITEM_RE = re.compile(r"^-\s+\*\*(?P<loc>[^*]+?)\*\*\s*(?P<rest>.*)$")
_PAGE_LOC_RE = re.compile(r"^p\.\d+(?:-\d+)?$", re.I)
_URL_LOC_RE = re.compile(r"^https?://", re.I)


# ── 新笔记格式解析（check 与 note 读取工具共用）────────────────────
def section_key(title: str) -> str:
    """节标题归一：只去行首编号与首尾空白（确定性处理，不建同义词表）。"""
    return re.sub(r"^[\d.、\s]+", "", title).strip()


def parse_note_sections(body: str) -> dict:
    """切出 {节标题: 行列表}；节标题按 section_key 归一。"""
    sections: dict = {}
    current = None
    for line in body.split("\n"):
        m = _NOTE_HEADING_RE.match(line)
        if m:
            current = section_key(m.group(2))
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(line)
    return sections


def section_content_with_children(body: str, titles: tuple[str, ...]) -> str:
    """返回某个二级节及其全部子节的内容（含 `###` 以下），没有则返回空串。

    `parse_note_sections` 是平铺的：`## 要点` 遇到 `### 核心贡献` 即截断，
    直属正文为空。迁移后的概念笔记正是这种嵌套形态（要点下全是子节），
    若按平铺判断会把整篇判成没有要点。这里按标题级别取到下一个二级标题为止。
    """
    wanted = {section_key(t).lower() for t in titles}
    lines = body.split("\n")
    heads: list[tuple[int, int, str]] = []
    for i, line in enumerate(lines):
        m = _NOTE_HEADING_RE.match(line)
        if m:
            heads.append((i, len(m.group(1)), section_key(m.group(2))))
    for idx, (i, level, title) in enumerate(heads):
        if level != 2 or title.lower() not in wanted:
            continue
        end = len(lines)
        for j, lv2, _ in heads[idx + 1:]:
            if lv2 <= 2:
                end = j
                break
        return "\n".join(lines[i + 1:end]).strip()
    return ""


def parse_excerpt_entries(body: str) -> list:
    """解析 `## 摘录` 下的条目。

    每条以 `- **位置**｜…` 开头，紧随其后的 `>` 块是逐字原文。
    返回 [{loc, meta, quotes}]；没有 `## 摘录` 时返回空列表。
    """
    sections = parse_note_sections(body)
    excerpts: list = []
    for raw in sections.get(EXCERPT_SECTION, []):
        line = raw.strip()
        m = _EXCERPT_ITEM_RE.match(line)
        if m:
            meta = [p.strip() for p in m.group("rest").split("｜") if p.strip()]
            excerpts.append({"loc": m.group("loc").strip(), "meta": meta, "quotes": []})
        elif line.startswith("- "):
            # 没有 `**位置**` 的条目也收下，交给校验报「缺位置」，
            # 而不是静默当成正文——否则缺定位的摘录会被误判为「摘录区为空」。
            meta = [p.strip() for p in line[2:].split("｜") if p.strip()]
            excerpts.append({"loc": "", "meta": meta, "quotes": []})
        elif excerpts and line.startswith(">"):
            quote = line.lstrip(">").strip()
            if quote:
                excerpts[-1]["quotes"].append(quote)
    return excerpts


def excerpt_locator_level(loc: str) -> str | None:
    """单条摘录位置能支撑的证据等级。

    full    可回查原文：页码 `p.N` / `p.N-M`、URL、或字面 `pdf`
    partial 只能到摘要（`abstract`）或无法识别的定位
    None    无位置
    """
    loc = (loc or "").strip()
    if not loc:
        return None
    if _PAGE_LOC_RE.match(loc) or _URL_LOC_RE.match(loc) or loc.lower() == "pdf":
        return "full"
    return "partial"


def analyze_note_content(body: str) -> dict:
    """汇总一份笔记正文对新证据模型的可用信息（不判内容对错，只判结构）。"""
    sections = parse_note_sections(body)
    excerpts = parse_excerpt_entries(body)
    levels = [excerpt_locator_level(e["loc"]) for e in excerpts]
    full_locs = [e["loc"] for e, level in zip(excerpts, levels) if level == "full"]
    only_abstract = bool(excerpts) and all(
        (e["loc"] or "").strip().lower() == "abstract" for e in excerpts)
    has_points = any(line.strip() for line in sections.get(POINTS_SECTION, []))
    has_full_text = bool(section_content_with_children(body, (FULL_TEXT_SECTION,)))
    return {
        "has_excerpt_section": EXCERPT_SECTION in sections,
        "excerpts": excerpts,
        "excerpt_levels": levels,
        "full_excerpt_locs": full_locs,
        "excerpt_only_abstract": only_abstract,
        "has_points": has_points,
        "has_full_text": has_full_text,
    }


# ── 跨源标题比对 ──────────────────────────────────────────────────
# 笔记 frontmatter 的 title 应与 bib 条目对得上，防止文献错配与标题漂移。
# 两侧排版习惯不同，直接比字符串必然不等，故比对前统一归一化。
def build_notes_index(notes_dir: Path, root_dir: Path) -> dict:
    """扫描 notes 目录，返回 {citekey: {path, frontmatter 字段, 摘录分析}}。

    摘录分析由 `analyze_note_content` 给出，`determine_evidence_level`
    与技能前置的 evidence_inventory 都从这里取，避免各自再解析一遍。
    """
    index: dict = {}
    if not notes_dir.exists():
        return index
    for note_file in notes_dir.glob("*.md"):
        if note_file.name == "README.md":
            continue
        citekey = note_file.stem
        content = read_file(note_file)
        _, body = split_frontmatter(content)
        analysis = analyze_note_content(body)
        index[citekey] = {
            "path": str(note_file.relative_to(root_dir)),
            **analysis,
        }
    return index


def determine_evidence_level(has_abstract: bool, note_info):
    """判定单条 citekey 的证据等级（单一模型：一份笔记 + 可选节）。

      任一条摘录 locator 为 `p.N` / `p.N-M` / URL / `pdf` → full
      有 `## 全文`（逐字全文）                              → full（与要点并存也取 full）
      摘录只有 `abstract` 定位                              → partial
      只有 `## 要点`                                        → partial（概述）
      只有标题/空                                            → none

    返回 (level, reason)
    """
    if not note_info:
        if has_abstract:
            return ("partial", "no note, has abstract")
        return ("none", "no note, no abstract")

    full_locs = note_info.get("full_excerpt_locs") or []
    if full_locs:
        return ("full", f"excerpt {full_locs[0]}")
    if note_info.get("has_full_text"):
        return ("full", "full text cached")
    excerpts = note_info.get("excerpts") or []
    if excerpts:
        if note_info.get("excerpt_only_abstract"):
            return ("partial", "excerpt abstract only")
        locs = ", ".join((e.get("loc") or "(no locator)") for e in excerpts[:3])
        return ("partial", f"excerpt locator not verifiable: {locs}")
    if note_info.get("has_points"):
        return ("partial", "points only")
    return ("none", "note has no excerpts or points")


def build_evidence_inventory(bib_entries: list, notes_index: dict) -> dict:
    """构建证据清单（full/partial/none 三级）。"""
    items = {}
    by_level = {"full": 0, "partial": 0, "none": 0}
    none_items = []

    for entry in bib_entries:
        citekey = entry["citekey"]
        note_info = notes_index.get(citekey)
        level, reason = determine_evidence_level(entry["has_abstract"], note_info)

        items[citekey] = {
            "evidence_level": level,
            "evidence_reason": reason,
            "has_abstract": entry["has_abstract"],
            "has_note": citekey in notes_index,
            "note_path": note_info["path"] if note_info else None,
            "has_excerpts": bool(note_info.get("excerpts")) if note_info else False,
            "excerpt_locators": [e.get("loc", "") for e in note_info.get("excerpts", [])]
                                if note_info else [],
            "has_points": bool(note_info.get("has_points")) if note_info else False,
        }
        by_level[level] += 1
        if level == "none":
            none_items.append(citekey)

    return {
        "total_citekeys": len(bib_entries),
        "by_level": by_level,
        "none_items": none_items,
        "items": items,
    }


def _sha256_text(text: str) -> str:
    """文本内容指纹（空文本固定指纹，避免依赖文件是否存在）。"""
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def fingerprint_evidence_inputs(bib_file: Path, paper_md: Path, notes_dir: Path) -> dict:
    """引文审计输入指纹：bib / paper / 笔记内容各自 sha256。

    供技能写入 evidence_inventory.json 的 inputs_fingerprint 字段，
    由技能自行比对判断快照是否过期（笔记/bib/paper 任一变更
    都会使指纹不同）——把"审计用的快照"与"当前输入"的时效性变成确定性信号，
    不再依赖 AI 记得重跑技能前置步骤。
    """
    notes_index = build_notes_index(notes_dir, notes_dir.parent.parent)
    note_texts = []
    # 按路径排序拼接，避免目录枚举顺序导致指纹不稳定；\0 分隔避免文件边界歧义
    for info in sorted(notes_index.values(), key=lambda v: v.get("path", "")):
        p = Path(info.get("path", "")) if isinstance(info.get("path"), str) else None
        if p and (notes_dir.parent.parent / p).exists():
            note_texts.append((notes_dir.parent.parent / p).read_text(encoding="utf-8", errors="replace"))
    return {
        "bib": _sha256_text(read_file(bib_file)),
        "paper": _sha256_text(read_file(paper_md)),
        "notes": _sha256_text("\0".join(note_texts)),
        "note_count": len(note_texts),
    }
