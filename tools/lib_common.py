"""PaperGate 公共函数库：路径、环境与产物指纹。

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
  build_notes_index — 扫描笔记元数据
  extract_chapter_citations — 按章节提取引用分布
  determine_evidence_level — 判定证据等级
  Heading / parse_gist / list_headings — 笔记标题树与节摘要解析（note-sec 与 check 共用）
  find_project_root / resolve_manuscript_path — 稿件 YAML 路径值（csl / bibliography）解析
"""

import os
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - 环境缺 pyyaml 时给出明确错误
    yaml = None
    raise RuntimeError("缺少 PyYAML 依赖，请先安装: pip install pyyaml")


from lib_notes import build_notes_index
from lib_text import read_file

# ── 聚合重导出：调用方仍从 lib_common 取，内部按域拆在 lib_text/bib/notes ──
from lib_text import (  # noqa: F401
    MIN_PLAUSIBLE_SOURCE_WORDS,
    MOJIBAKE_MARKERS,
    MOJIBAKE_PAIR_RE,
    STYLE_LINE_RE,
    TOC_MARKER_RE,
    _CJK_CHAR_RE,
    _CJK_PUNCT_RE,
    _CN_NUM_MAP,
    _DIV_OPEN_RE,
    _HEADING_RE,
    _HTML_COMMENT_RE,
    _IMAGE_ONLY_RE,
    _MATH_INLINE_RE,
    _MATH_ONLY_RE,
    _NONCJK_WORD_RE,
    _PAGEBREAK_RE,
    _SECTION_RE,
    _SHORTCODE_MARKERS,
    _SHORTCODE_RE,
    _TABLE_ROW_RE,
    _fence_line_flags,
    _is_prose_line,
    _shortcode_marker,
    block_marker_issues,
    count_paper_body_words,
    count_words,
    load_frontmatter,
    mask_code_fences,
    mask_comments,
    mask_style_lines,
    mojibake_count,
    mojibake_hits,
    paper_reference_titles,
    parse_frontmatter_dict,
    split_at_references,
    split_frontmatter,
    strip_non_prose,
    strip_table_rows,
    style_line_values,
    unknown_shortcode_issues,
)

from lib_bib import (  # noqa: F401
    CHAPTER_PATTERN,
    CITEKEY_PATTERN,
    PAPER_CITE_PATTERN,
    _BIB_CASE_BRACES,
    _BIB_ENTRY_START_PATTERN,
    _CITEKEY_IN_TEXT,
    _KEEP_ALNUM_RE,
    _SECTION_LINE,
    _SENT_SPLIT,
    _TYPO_FOLD,
    _WS_RUN,
    _iter_bib_entries,
    _parse_bib_fields,
    _skip_braced,
    bib_citekey_lines,
    cite_sentences,
    count_citations_by_key,
    extract_chapter_citations,
    find_citekey_line_numbers,
    normalize_doi,
    normalize_title,
    parse_bib_entries,
    parse_bib_full,
    parse_bib_keys,
    parse_bib_with_abstracts,
    parse_paper_citations,
)

from lib_notes import (  # noqa: F401
    GIST_EXEMPT_TITLES,
    GIST_MAX_WORDS,
    GIST_MIN_BODY_WORDS,
    GIST_PREFIX,
    Heading,
    _GIST_RE,
    _NOTE_HEADING_RE,
    build_evidence_inventory,
    determine_evidence_level,
    gist_status,
    list_headings,
    needs_gist,
    parse_gist,
)


def find_project_root(start: Path) -> Path | None:
    """从 start 逐级上溯，找到含 .papergate_config 的目录（论文项目根）。找不到返回 None。"""
    for d in (start, *start.parents):
        if (d / ".papergate_config").exists():
            return d
    return None


def resolve_manuscript_path(value: str, md_path: Path,
                           skill_csl_dir: Path | None = None) -> tuple[Path, str]:
    """解析稿件 YAML 里的路径值（csl / bibliography），返回 (解析到的路径, 命中的写法)。

      - `'absolute'`      — 绝对路径；
      - `'doc-relative'`  — 相对**稿件所在目录**的路径（Quarto 的解析基准）；
      - `'skill-builtin'` — **仅当传入 `skill_csl_dir` 且值写成纯文件名**（如 `apa.csl`）时，
        本地不存在就到技能内置 `csl/` 目录里按文件名找：技能自带的 30 多个 CSL 从此
        可以零拷贝引用（导出时把内置文件的绝对路径经 `-M csl=` 交给 Quarto）；
      - `''`              — 都没命中（返回最可能的目标路径，供报错展示）。

    **为什么不支持「相对项目根」**：Quarto 渲染时以稿件目录为基准，`csl/x.csl` 这类
    项目根相对写法它不认，会直接 `File '...' not found in resource path` 中断渲染。
    检查若为迁就写法而放行，就是放行一条管线走不通的路径——比报错更坏。
    写错时的可操作提示见 `project_root_relative_hint`。
    """
    p = Path(value).expanduser()
    if p.is_absolute():
        return (p, "absolute") if p.exists() else (p, "")
    cand = md_path.parent / p
    if cand.exists():
        return (cand, "doc-relative")
    if skill_csl_dir is not None and skill_csl_dir.is_dir() and p.parent == Path("."):
        builtin_cand = skill_csl_dir / p.name
        if builtin_cand.exists():
            return (builtin_cand.resolve(), "skill-builtin")
    return (cand, "")


def project_root_relative_hint(value: str, md_path: Path) -> str | None:
    """路径解析不到时，判断是不是「写成了相对项目根」——是则给出改写建议，否则 None。

    只提示不改写：项目根相对是常见笔误（`csl/xxx.csl` 看着就像项目根的 csl 目录），
    但真正定路径的是渲染器，这里能做的是把正确写法直接算给它。
    """
    p = Path(value).expanduser()
    if p.is_absolute():
        return None
    root = find_project_root(md_path.parent)
    if root is None:
        return None
    target = root / p
    if not target.exists():
        return None
    rel = os.path.relpath(target, md_path.parent)
    return (f"`{value}` 是相对**项目根**的写法，渲染器只按**稿件所在目录**解析。"
            f" 改为 `{rel}` 或写绝对路径。")


def load_env_file(env_path=None):
    """从 .env 文件加载环境变量（不覆盖已有环境变量）。

    Args:
        env_path: .env 文件路径。为 None 时自动定位到调用方脚本同级目录。
    """
    if env_path is None:
        import inspect
        caller_file = inspect.stack()[1].filename
        env_path = os.path.join(os.path.dirname(caller_file), ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip("'\"").strip()
            if key and key not in os.environ:
                os.environ[key] = value


def _sha256_text(text: str) -> str:
    """文本内容指纹（空文本固定指纹，避免依赖文件是否存在）。"""
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def file_digest(path, chunk: int = 1 << 20) -> str:
    """文件内容 sha256（分块读，作为变更指纹的权威判定）。

    相对 mtime+size：git checkout/restore/切换分支会触碰文件 mtime 而不改内容，
    纯 mtime 指纹会误报"变更"；内容 hash 只随实际内容变化。调用方应先用
    stat（size+mtime）快速短路，仅疑似变更时再读全文 hash，避免对大文件
    （如冻结的 data/ 采集 CSV）反复读盘。与 pipe_meta.py 内嵌 _file_digest 对齐。
    """
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def fingerprint_evidence_inputs(bib_file: Path, paper_md: Path, notes_dir: Path) -> dict:
    """引文审计输入指纹：bib / paper / 笔记内容各自 sha256。

    供审查技能写入 evidence_inventory.json 的 inputs_fingerprint 字段，
    由技能自行比对判断快照是否过期（笔记/bib/paper 任一变更
    都会使指纹不同）——把"审计用的快照"与"当前输入"的时效性变成确定性信号，
    不再依赖 AI 记得重跑审查前置步骤。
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

