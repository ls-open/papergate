"""PaperGate 公共函数库：笔记标题树、摘要与证据清单。

提供 check.py 及技能共享的工具函数，
避免代码重复（DRY）。

函数清单：
  read_file — 安全读取文件
  split_frontmatter — 切分 YAML frontmatter 边界
  parse_frontmatter_dict — YAML 解析 frontmatter 文本（含块标量）
  load_frontmatter — 从全文解析 frontmatter 为 dict（统一入口）
  parse_bib_entries — 提取 citekey 集合
  parse_bib_full — 完整解析 bib 条目
  parse_paper_citations — 提取 paper 全部 @citekey
  parse_bib_with_abstracts — 提取 {citekey: has_abstract}
  build_notes_index — 扫描笔记元数据（含摘录分析）
  extract_chapter_citations — 按章节提取引用分布
  determine_evidence_level — 判定证据等级（新格式按摘录/全文，旧格式按 note_type）
  Heading / parse_gist / list_headings — 笔记标题树与节摘要解析（note 与 check 共用）
  parse_note_sections / parse_excerpt_entries / analyze_note_content — 新笔记格式解析
  find_project_root / resolve_manuscript_path — 稿件 YAML 路径值（csl / bibliography）解析
"""

import re
from pathlib import Path
from typing import NamedTuple

try:
    import yaml
except ImportError:  # pragma: no cover - 环境缺 pyyaml 时给出明确错误
    yaml = None
    raise RuntimeError("缺少 PyYAML 依赖，请先安装: pip install pyyaml")


from lib_text import (count_words, load_frontmatter, read_file,
                      split_frontmatter, strip_non_prose)

GIST_PREFIX = "本节："
_GIST_RE = re.compile(r"^>\s*" + GIST_PREFIX + r"\s*(.+?)\s*$")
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


class Heading(NamedTuple):
    """笔记正文的一个标题节点。

    gist 是提取时新写的节摘要（note-guide.md §2.2），兼作导航；
    **它不是证据**——引用判定仍须回原文（note show / note full）。
    """

    level: int
    title: str
    gist: str | None = None
    body_words: int = 0   # 本节**自身**正文词数（不含子节）

    def display(self, show_gist: bool = True) -> str:
        """渲染成一行：`标题 — 摘要`（无摘要或 show_gist=False 时只有标题）。"""
        if show_gist and self.gist:
            return f"{self.title} — {self.gist}"
        return self.title


def parse_gist(body: str) -> str | None:
    """从一段正文里取节摘要行，无则 None。

    只认**段首第一个非空行**——正文中间的引用块不得被当成节摘要。
    """
    for line in body.split("\n"):
        if not line.strip():
            continue
        m = _GIST_RE.match(line)
        return m.group(1) if m else None
    return None


def list_headings(body: str) -> list:
    """列出笔记正文所有标题，返回 [Heading(level, title, gist, body_words)]。

    level = # 个数；gist = 节摘要（§2.2）；body_words = 本节**自身正文**词数——
    即"到下一个同级或更高级标题为止"的区间里，**剔除子节部分**后的词数。

    body_words 走 `strip_non_prose`：**表格与图注不算正文**，与论文侧同一口径。
    否则整节就是一张表的节（缩略语表、图表索引）会被算得很长，
    进而被 `needs_gist` 要求写摘要——而那种节的"摘要"只能是标题的同义反复。
    """
    lines = body.split("\n")
    heads = []  # [(行号, level, title)]
    for i, line in enumerate(lines):
        m = _NOTE_HEADING_RE.match(line)
        if m:
            heads.append((i, len(m.group(1)), m.group(2).strip()))
    out = []
    for idx, (i, level, title) in enumerate(heads):
        end = heads[idx + 1][0] if idx + 1 < len(heads) else len(lines)
        seg = lines[i + 1:end]
        own = [ln for ln in seg if not _NOTE_HEADING_RE.match(ln)]
        out.append(Heading(level, title,
                           parse_gist("\n".join(seg)),
                           count_words(strip_non_prose("\n".join(own)))))
    return out


# 节摘要的内容下限：本节自身正文短于摘要本身的长度时，"概括它"没有意义。
# 全库实测（2940 个 ≥H2 节）只免掉 2%，且集中在真正退化的 H5（64%）——
# 而非按深度截断（H2/H3/H4 的正文中位数为 954/394/277 词，到 H4 都还有实打实的内容）。
GIST_MIN_BODY_WORDS = 40

# 节摘要行自身的长度上限（note-guide.md §2.2）。与 GIST_MIN_BODY_WORDS 同为 40，
# 但**判的是两回事**：前者是"这一节值不值得概括"，后者是"这条摘要写多长"。
GIST_MAX_WORDS = 40


# 豁免标题：摘要本身与参考文献/致谢类不写节摘要（note-guide.md §2.2）。
GIST_EXEMPT_TITLES = frozenset({
    "abstract", "摘要",
    "references", "bibliography", "参考文献", "引用文献",
    "notes", "acknowledgments", "acknowledgements", "致谢",
})


def needs_gist(h: Heading) -> bool:
    """该节是否应有摘要。**"这一节该不该有摘要"只由本函数回答**——渲染与校验共用，不会两边漂。

    三个条件：≥H2；标题不在 GIST_EXEMPT_TITLES；自身正文不短于 GIST_MIN_BODY_WORDS。
    纯结构性父节（自身无正文、直接是子标题）自然落在第三条之外，无需另设特例。
    """
    return (h.level >= 2
            and h.title.strip().lower() not in GIST_EXEMPT_TITLES
            and h.body_words >= GIST_MIN_BODY_WORDS)


def gist_status(headings: list) -> dict:
    """统计一组标题的节摘要状况：应有 / 已写 / 缺哪些 / 超长哪些。

    **"缺"= `needs_gist()` 为真却没有摘要行，不等于"裸标题"。**
    这是本函数存在的理由：note-guide 曾写「裸标题即漏写」——那句话是错的。
    结构性父节（自身正文 0 词，直接是子标题）本就不该有摘要，裸着是正常的；
    照那句话去补，等于往笔记里塞一批违规摘要。**该不该有，只能由 needs_gist 算，不能靠看标题树。**
    """
    required = [h for h in headings if needs_gist(h)]
    written = [h for h in required if h.gist]
    return {
        "required": len(required),
        "written": len(written),
        "missing": [h.title for h in required if not h.gist],
        "oversize": [h.title for h in written if count_words(h.gist) > GIST_MAX_WORDS],
    }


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
    与审查前置的 evidence_inventory 都从这里取，避免各自再解析一遍。
    """
    index: dict = {}
    if not notes_dir.exists():
        return index
    for note_file in notes_dir.glob("*.md"):
        if note_file.name == "README.md":
            continue
        citekey = note_file.stem
        content = read_file(note_file)
        fm = load_frontmatter(content)
        _, body = split_frontmatter(content)
        analysis = analyze_note_content(body)
        index[citekey] = {
            "path": str(note_file.relative_to(root_dir)),
            "note_type": str(fm.get("note_type") or "").strip().lower() if fm else "",
            "generated_by": str(fm.get("generated_by") or "").strip().lower() if fm else "",
            "source_kind": str(fm.get("source_kind") or "").strip().lower() if fm else "",
            **analysis,
        }
    return index


def determine_evidence_level(has_abstract: bool, note_info):
    """判定单条 citekey 的证据等级。

    **新模型（一份笔记 + 可选节）**：等级看「读到了什么」，与「有没有可定位摘录」
    是两个维度（后者由 evidence_card / 「被引但无摘录」清单管）。
      任一条摘录 locator 为 `p.N` / `p.N-M` / URL / `pdf` → full
      有 `## 全文`（逐字全文）                              → full（与要点并存也取 full）
      摘录只有 `abstract` 定位                              → partial
      只有 `## 要点`                                        → partial（概述）
      只有标题/空                                            → none

    **旧格式兼容（迁移期）**：笔记带 `note_type` 时仍按原规则判——
      full    证据卡 source_kind ∈ {pdf, web}；或 full_text + pdf_extract
      partial concept_note + ai_summary；证据卡 source_kind=abstract；
              无笔记但 bib 有 abstract
      none    无笔记 + bib 无 abstract

    **levels 是给审计判「措辞强度允不允许」用的**，所以"哪里来的"决定等级：
    摘要概括与原文摘录即使都"有笔记"，证据力不同。

    返回 (level, reason)
    """
    if not note_info:
        if has_abstract:
            return ("partial", "no note, has abstract")
        return ("none", "no note, no abstract")

    note_type = note_info.get("note_type", "")
    generated_by = note_info.get("generated_by", "")
    source_kind = note_info.get("source_kind", "")

    # ── 新格式：notetype 已不再要求，按摘录条目判 ──
    if not note_type:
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

    # ── 旧格式兼容：迁移完成后可删 ──
    if note_type == "evidence_card":
        if source_kind in ("pdf", "web"):
            return ("full", f"evidence card from {source_kind}")
        if source_kind == "abstract":
            return ("partial", "evidence card from abstract only")
        return ("partial", f"evidence card with unknown source_kind: {source_kind or '(missing)'}")
    if note_type == "full_text" and generated_by == "pdf_extract":
        return ("full", "full note available")
    if note_type == "concept_note" and generated_by == "ai_summary":
        return ("partial", "concept note (AI summary, not original text)")
    if note_type in ("full_text", "concept_note"):
        return ("partial", f"note with unknown generated_by: {generated_by or '(missing)'}")

    return ("partial", f"unexpected combination: type={note_type}, gen={generated_by}")


def build_evidence_inventory(bib_entries: list, notes_index: dict) -> dict:
    """构建证据清单（full/partial/none 三级）。

    Args:
        bib_entries: [{"citekey": str, "has_abstract": bool}, ...]
        notes_index: {citekey: {note_type, generated_by, path}}
    Returns:
        {"total_citekeys": int, "by_level": {full/partial/none: int},
         "none_items": [str], "items": {citekey: {...}}}
    """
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
            "note_type": note_info.get("note_type", "") if note_info else "",
            "generated_by": note_info.get("generated_by", "") if note_info else "",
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
