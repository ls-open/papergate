"""PaperGate 公共函数库：文献库解析与引用匹配。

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

import re

try:
    import yaml
except ImportError:  # pragma: no cover - 环境缺 pyyaml 时给出明确错误
    yaml = None
    raise RuntimeError("缺少 PyYAML 依赖，请先安装: pip install pyyaml")


from lib_text import (
    _CN_NUM_MAP,
    mask_comments,
    paper_reference_titles,
    split_at_references,
    split_frontmatter,
)

CITEKEY_PATTERN = r"[a-zA-Z][a-zA-Z0-9_-]*"
# 加 (?<![\w.]) 前置否定环视，避免把 email 中的 @domain 误识别为 citekey
# （例如 user@domain.com 中的 @domain 不会被匹配）
# 再加域名后缀负向后视：`text @gmail.com` 这类裸邮箱/URL 中 @gmail 也不得被当成 citekey
PAPER_CITE_PATTERN = re.compile(
    r"(?<![\w.])@(" + CITEKEY_PATTERN + r")\b(?!\.[A-Za-z]{2,}(?:[)\],.;:!?/]|\s|$))"
)

# 条目起始锚点：@type{ 或 @type {（允许空白）。条目/字段边界一律用配对花括号扫描
# （见 _iter_bib_entries / _parse_bib_fields），不再用正则非贪婪截断——后者会把
# {LA}TeX 这类嵌套花括号在第一个 } 处截断，静默腐蚀字段值。
_BIB_ENTRY_START_PATTERN = re.compile(r"@(\w+)\s*\{")
# 章节标题正则：匹配 '# N.' / '## N.' 一级或二级「整数编号」标题（兼容 '# 1 Introduction' 与
# '# 1. Introduction' 两种格式）。关键：用 (?!\d) 排除 'N.M' 子节（如 '## 2.1'），
# 否则子节会被误判为独立章并不断重置章节边界，导致顶层章只剩标题两行、引用密度计 0。
CHAPTER_PATTERN = re.compile(
    r"^#{1,3} (?:第\s*([0-9一二三四五六七八九十]+)\s*章\s*|([0-9]+)\.?(?!\d)\s+|([一二三四五六七八九十]+)[、.]\s*)"
)
_BIB_CASE_BRACES = str.maketrans("", "", "{}")

# 排版变体折叠表（弯引号/长短破折号/不断行空格等）。
_TYPO_FOLD = {
    "‘": "'", "’": "'", "“": '"', "”": '"',
    "–": "-", "—": "-", "‑": "-", " ": " ",
}
_KEEP_ALNUM_RE = re.compile(r"[^0-9a-zA-Z一-鿿]+")


def normalize_title(text: str) -> str:
    """标题归一化，供跨源比对（笔记 frontmatter ↔ bib）。不用于展示。

    两侧排版习惯不同，归一化消除形式差异：
    1. 剥除 BibTeX 大小写保护花括号（`{...}`）；
    2. 折叠弯引号、长短破折号、不断行空格等排版变体；
    3. 仅保留字母数字与汉字，去除空白与标点。
    """
    if not text:
        return ""
    t = text.translate(_BIB_CASE_BRACES)
    for src, dst in _TYPO_FOLD.items():
        t = t.replace(src, dst)
    return _KEEP_ALNUM_RE.sub("", t).lower()


# ── 引用支撑句：什么算「一处引用的正文声称」 ──────────────────────────
# 引文审计与 C4 重复检测共用。判定单位是「句子」，小节名仅作为定位地址。
_SENT_SPLIT = re.compile(r"(?<=[。；])")
_CITEKEY_IN_TEXT = re.compile(r"@([A-Za-z][A-Za-z0-9_\-]*)")
_SECTION_LINE = re.compile(r"^#{2,3}\s+(.*)")
_WS_RUN = re.compile(r"\s+")


def cite_sentences(text: str) -> dict:
    """{citekey: {(小节, 句核心)}}——每个引用键的支撑句。

    跳过标题行与表格行：表格里的 `@citekey` 属表注，不参与"支撑句"比对。
    句核心 = 去所有空白后的原句（**保留标点**，故"内容相同、断句不同"仍可区分）。
    注释先掩掉：注释里的引用不是支撑句。
    """
    out: dict = {}
    section = ""
    for para in mask_comments(text).split("\n"):
        m = _SECTION_LINE.match(para)
        if m:
            section = m.group(1).strip()
            continue
        if para.lstrip().startswith(("#", "|")):
            continue
        for sent in _SENT_SPLIT.split(para):
            keys = _CITEKEY_IN_TEXT.findall(sent)
            if not keys:
                continue
            core = _WS_RUN.sub("", sent)
            for k in keys:
                out.setdefault(k, set()).add((section, core))
    return out


# 一篇文献的词数不会低于此值。两种情形都据此设下限——都不是"保留率"该管的事：
# ① **声明的** `source_words` 低于它 → 字段本身填错（该由 notes_frontmatter 报），
#    据此算出的比值没有意义，不能拿来判"分母过时"；
# ② **重算的**词数低于它 → 文字层没取出来（疑扫描件），写回会把基准改坏。
def _skip_braced(part: str, start: int) -> int:
    r"""从 start（指向 {）逐字符扫描到配对的 } 下标（含），支持嵌套与 \{ 转义。

    返回配对 } 的位置；未闭合时返回 len(part)（容错，不抛异常）。
    """
    depth = 0
    n = len(part)
    i = start
    while i < n:
        ch = part[i]
        if ch == "\\" and i + 1 < n:  # 转义字符（\{ 或 \\）跳过，不计入配对
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return n


def _iter_bib_entries(bib_content: str):
    """扫描 bib 全文，产出 (entry_type, citekey, body)（统一底层实现）。

    与旧正则实现的关键差异：
      - 条目边界用配对花括号扫描——@comment/@string 内容里出现的 @xxx{ 不会被误判为新条目
      - 字段值解析走 _parse_bib_fields（嵌套花括号配对），不做非贪婪截断
      - 未闭合条目宽容截断到下一个条目起点（保住后续条目），与旧实现行为兼容

    行首 `%` 注释先整行剥掉：BibTeX/biblatex 的 `%` 注释行（如
    `% @article{ghost, ...}`）不是条目，不剥会被当成真实条目并报缺字段。
    `bib_citekey_lines` 已按行首匹配跳过这类行，两处口径必须一致。
    """
    bib_content = "\n".join(
        "" if line.lstrip().startswith("%") else line
        for line in bib_content.split("\n"))
    n = len(bib_content)
    pos = 0
    while pos < n:
        m = _BIB_ENTRY_START_PATTERN.search(bib_content, pos)
        if not m:
            return
        entry_type = m.group(1).lower()
        open_idx = m.end() - 1  # 指向 {
        close_idx = _skip_braced(bib_content, open_idx)
        if close_idx == n:
            # 未闭合（缺 }）：宽容截断到下一个条目起点，避免吞掉后续条目
            nxt = _BIB_ENTRY_START_PATTERN.search(bib_content, open_idx + 1)
            close_idx = nxt.start() - 1 if nxt else n - 1
        body = bib_content[open_idx + 1:close_idx]
        # body 形如 "citekey, field = value, ..."
        comma = body.find(",")
        citekey = body[:comma].strip() if comma != -1 else body.strip()
        yield entry_type, citekey, body
        pos = close_idx + 1


def _parse_bib_fields(body: str) -> dict:
    r"""扫描条目体（citekey, 之后部分），解析 field = value 对（统一底层实现）。

    value 支持：
      - 花括号包裹（可嵌套，如 {An {ADAS} study}；\{ 转义跳过）→ 去除最外层花括号
      - 双引号包裹（如 title = "A title"；\" / \\ 转义跳过）→ 去除最外层引号
      - 裸值（数字/字符串常量，如 year = 2024、month = jan）
    解析是逐字符扫描而非正则——嵌套花括号不会被非贪婪匹配截断。
    字段名统一转小写（BibTeX 字段名大小写不敏感，Zotero 导出小写，手写/旧库可能大写）。
    """
    fields = {}
    n = len(body)
    i = 0
    while i < n:
        # 跳过空白与逗号
        while i < n and body[i] in " \t\n\r,":
            i += 1
        if i >= n:
            break
        # 字段名（字母/数字/下划线）
        j = i
        while j < n and (body[j].isalnum() or body[j] == "_"):
            j += 1
        if j == i:
            i += 1
            continue
        fname = body[i:j].lower()
        i = j
        # 跳过空白，期待 =
        while i < n and body[i] in " \t\n\r":
            i += 1
        if i >= n or body[i] != "=":
            continue
        i += 1
        while i < n and body[i] in " \t\n\r":
            i += 1
        if i >= n:
            break
        # 值解析
        if body[i] == "{":
            close_idx = _skip_braced(body, i)
            fields[fname] = body[i + 1:close_idx].strip()
            i = close_idx + 1
        elif body[i] == '"':
            j = i + 1
            while j < n:
                if body[j] == "\\":
                    j += 2
                    continue
                if body[j] == '"':
                    break
                j += 1
            fields[fname] = body[i + 1:j].strip()
            i = j + 1 if j < n else j
        else:
            j = i
            while j < n and body[j] not in ",}":
                j += 1
            fields[fname] = body[i:j].strip()
            i = j
    return fields


def normalize_doi(v: str) -> str:
    """DOI 归一化（**唯一实现**）：剥 `https://doi.org/` `http://dx.doi.org/` `doi:` 前缀，
    转小写去空白。

    Zotero 有的条目 doi 字段带 URL 前缀、有的不带；不归一化就出现"A 库查到、B 库查不到"。
    曾有两套实现（一套只剥 `https://doi.org/`，另一套还剥 `dx.doi.org/` 与 `doi:`），
    同一 DOI 在两边不等——故收敛到此处。
    """
    # 先 strip 再剥前缀：正则锚在 ^，带前导空白的 " https://doi.org/…" 会剥不掉
    s = str(v or "").strip()
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", "", s, flags=re.I).strip().lower()


def parse_bib_entries(bib_content: str) -> set:
    """解析 bib 文件，返回所有 citekey 集合（排除 @string/@comment/@preamble）"""
    keys = set()
    for entry_type, citekey, _body in _iter_bib_entries(bib_content):
        if entry_type in ("comment", "string", "preamble"):
            continue
        keys.add(citekey)
    return keys


def parse_bib_keys(bib_content: str) -> list:
    """解析 bib，返回全部 citekey 列表（保留重复定义，排除 @string/@comment/@preamble）。

    与 parse_bib_entries（set 去重）不同：本函数保留重复，供「重复 citekey」检测使用。
    """
    return [
        citekey
        for entry_type, citekey, _body in _iter_bib_entries(bib_content)
        if entry_type not in ("comment", "string", "preamble")
    ]


def bib_citekey_lines(bib_content: str) -> dict:
    """扫描 bib 源文件，返回 {citekey: 条目起始行号}（用于错误定位）。

    兼容 `@type {key,` 空格形态与裸条目（@type{key}）。
    """
    result = {}
    for i, line in enumerate(bib_content.split("\n"), 1):
        m = re.match(r"@\w+\s*\{\s*([^,\s}]+)", line.strip())
        if m:
            result[m.group(1)] = i
    return result


def parse_bib_full(bib_content: str) -> dict:
    """解析 bib，返回 {citekey: {type, fields}}（字段值支持嵌套花括号配对）"""
    result = {}
    for entry_type, citekey, body in _iter_bib_entries(bib_content):
        if entry_type in ("comment", "string", "preamble"):
            continue
        comma = body.find(",")
        fields_body = body[comma + 1:] if comma != -1 else ""
        result[citekey] = {"type": entry_type, "fields": _parse_bib_fields(fields_body)}
    return result


def _body_without_references(paper_content: str) -> str:
    """正文文本：剥 frontmatter → 掩注释 → 切 References。

    三个「正文引用」消费者（parse_paper_citations / count_citations_by_key /
    各检查自建集合）必须同口径。只出现在参考文献区的 `@key` 是书目条目，
    不是正文引用；不切 References 会让未引用清单与证据覆盖率假绿。

    掩码必须先于切分：注释里独占一行的 `# References` 不能把正文腰斩。
    """
    _, body = split_frontmatter(paper_content)
    body = mask_comments(body)
    body, _ = split_at_references(body, paper_reference_titles(paper_content))
    return body


def parse_paper_citations(paper_content: str) -> set:
    """解析 paper **正文引用**，返回所有 @citekey 集合。

    - 剥离 frontmatter（标题/摘要里的 @key 不是正文引用）；
    - 注释先掩掉（注释是内部说明，导出时不出现，不能算引用）；
    - **References 区整段切掉**：只出现在书目列表里的 `@key` 不是引用。
    """
    return set(PAPER_CITE_PATTERN.findall(_body_without_references(paper_content)))


def count_citations_by_key(paper_content: str) -> dict:
    """统计 paper **正文引用**每个 @citekey 的出现次数。

    与 parse_paper_citations（去重集合）不同：保留每次出现计数，供
    「单篇文献被引次数/超频」检查与频次统计使用（AI-native：直出频次分布）。
    口径与 parse_paper_citations 完全一致（frontmatter/注释/References 均剥除）——
    注释里反复写同一个 key 不该算"超频"，参考文献列表里出现一次也不是引用。
    """
    counts: dict = {}
    for key in PAPER_CITE_PATTERN.findall(_body_without_references(paper_content)):
        counts[key] = counts.get(key, 0) + 1
    return counts


def find_citekey_line_numbers(content: str, target_keys: set) -> dict:
    """在文本中查找指定 citekeys 出现的行号（1-indexed）。"""
    if not target_keys or not content:
        return {}
    res: dict = {k: [] for k in target_keys}
    lines = mask_comments(content).splitlines()
    for line_no, line in enumerate(lines, start=1):
        found = set(PAPER_CITE_PATTERN.findall(line)) & target_keys
        for k in found:
            res[k].append(line_no)
    return res


def parse_bib_with_abstracts(bib_content: str) -> dict:
    """解析 bib，返回 {citekey: has_abstract}"""
    result = {}
    entries = parse_bib_full(bib_content)
    for citekey, info in entries.items():
        result[citekey] = "abstract" in info["fields"]
    return result


def extract_chapter_citations(paper_content: str, cite_pattern: re.Pattern = PAPER_CITE_PATTERN) -> dict:
    """扫描 paper.md 提取章节边界和引用键分布。

    返回 {章节标签: {"citekeys": [str], "line_range": [int, int], "count": int}}
    章节以 '# N.' / '## N.' 一级或二级整数编号标题为界（不含 N.M 子节，避免子节被误判为独立章）。
    """
    chapters: dict = {}
    # 注释先掩掉：注释里的 `# 2. Methods` 会造出假章节、切错行号区间（掩码保行号）。
    # 章节边界与引用扫描**必须用同一份掩码文本**——否则注释里的 `@key` 会被计入
    # 章节引用分布（章节线是掩码后的，引用却按原文找）。
    masked = mask_comments(paper_content)
    lines = masked.split("\n")
    current_chapter = None

    for i, line in enumerate(lines, 1):
        m = CHAPTER_PATTERN.match(line)
        if m:
            if current_chapter is not None:
                chapters[current_chapter]["line_range"][1] = i - 1
            raw_ch = m.group(1) or m.group(2) or m.group(3)
            ch_num = _CN_NUM_MAP.get(raw_ch, raw_ch)
            current_chapter = f"§{ch_num}"
            chapters[current_chapter] = {
                "citekeys": [],
                "line_range": [i, len(lines)],
                "count": 0,
            }

    if current_chapter is not None:
        chapters[current_chapter]["line_range"][1] = len(lines)

    for m in cite_pattern.finditer(masked):
        citekey = m.group(1)
        line_no = masked[:m.start()].count("\n") + 1
        for ch, info in chapters.items():
            if info["line_range"][0] <= line_no <= info["line_range"][1]:
                if citekey not in info["citekeys"]:
                    info["citekeys"].append(citekey)
                    info["count"] += 1
                break

    return chapters
