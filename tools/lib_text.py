"""PaperGate 公共函数库：文本层（frontmatter/掩码/短代码/字数/乱码）。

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
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - 环境缺 pyyaml 时给出明确错误
    yaml = None
    raise RuntimeError("缺少 PyYAML 依赖，请先安装: pip install pyyaml")


_CN_NUM_MAP = {"一": "1", "二": "2", "三": "3", "四": "4", "五": "5", "六": "6", "七": "7", "八": "8", "九": "9", "十": "10"}



#: `%% 样式行`：`%% <样式名> <内容>`，一行一段。单源之后它同时出现在源稿里，
#: 因此"正文检查"必须先把它掩掉——样式行不是正文（不进字数、不参与标题层级、
#: 不参与版面判定），但题注检查要用它，所以掩码只在这些检查里按需调用。
STYLE_LINE_RE = re.compile(r"^\s*%%\s+(\S+)(?:\s+(.*))?$")


def mask_style_lines(content: str) -> str:
    """把 `%% 样式行` 整行掩码为 '.'，保留行号。

    只掩"整行以 %% 开头"的行；行内出现的 `%%` 是正文（如百分号写法），不掩。
    """
    return "\n".join(
        "." * len(line) if STYLE_LINE_RE.match(line) else line
        for line in content.split("\n"))


def style_line_values(content: str, names: set[str]) -> list[str]:
    """取指定 `%%` 样式行的内容部分（不含样式名），按出现顺序。

    摘要/关键词这类"一条样式行一段"的内容用它取，避免各检查各写一份正则。
    """
    out: list[str] = []
    for line in content.split("\n"):
        m = STYLE_LINE_RE.match(line)
        if m and m.group(1) in names:
            out.append((m.group(2) or "").strip())
    return out


def _fence_line_flags(lines: list[str]) -> list[bool]:
    """逐行标记是否属于围栏代码块（含围栏分隔行本身），与 mask_code_fences 同口径。"""
    flags: list[bool] = []
    in_fence = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            flags.append(True)
            in_fence = not in_fence
            continue
        flags.append(in_fence)
    return flags


def mask_comments(content: str) -> str:
    """把 HTML 注释 `<!-- ... -->` 掩码为 '.'，保留总行数与行号不变。

    注释是**内部说明**：导出时引擎会整块剔除，正文里不会出现。检查若照原文解析，
    注释里的 `@citekey`、表题、图引用、`---`、空行都会被当成真内容——轻则误报，
    重则形成假闭环（注释里提一句 `@wu_2020`，引用检查就以为它被引用了）。

    三个必须同时成立的性质：

    1. **保行号**：只把非换行字符换成 '.'，任何按行号定位的报错仍指得准；
    2. **与代码围栏互不干扰**：单遍识别两种状态。围栏里的 `<!--` 是示例文本，
       不掩；注释里的 ``` 不切换围栏。两个正则先后套会互相吞内容——先掩注释时，
       围栏内一个未闭合的 `<!--` 会一路吞到文件末尾；先掩围栏时，注释里一个 ```
       会把后面的正文当代码。
    3. **注释内的空行也中和掉**：连续空行检测（`\\n{3,}`）看的是换行本身，
       光把非空字符换成 '.' 留下的是空行，仍会命中；所以整行落在注释里的空行
       补一个 '.'（行数不变）。

    未闭合的 `<!--` 会一直掩到文件末尾（不让后半篇变成"正文"），是否报错由
    `paper_comment_blocks` 检查负责——掩码函数只负责不出错。
    """
    lines = content.split("\n")
    fences = _fence_line_flags(lines)

    line_starts: list[int] = []
    offset = 0
    for line in lines:
        line_starts.append(offset)
        offset += len(line) + 1
    total = len(content)

    # 注释区间（绝对偏移）：起点落在围栏里的 `<!--` 是示例，跳过
    spans: list[tuple[int, int]] = []
    pos = 0
    while True:
        start = content.find("<!--", pos)
        if start < 0:
            break
        line_no = content.count("\n", 0, start)
        if fences[line_no] if line_no < len(fences) else False:
            pos = start + 4
            continue
        end = content.find("-->", start + 4)
        if end < 0:
            spans.append((start, total))
            break
        spans.append((start, end + 3))
        pos = end + 3

    if not spans:
        return content

    out: list[str] = []
    for idx, line in enumerate(lines):
        if fences[idx]:
            out.append(line)
            continue
        start = line_starts[idx]
        end = start + len(line)
        if not line.strip():
            # 整行为空且落在注释里 → 补 '.'，让"连续空行"检测看不见它
            out.append("." if any(a <= start and start < b for a, b in spans) else line)
            continue
        chars = list(line)
        touched = False
        for a, b in spans:
            lo, hi = max(a, start), min(b, end)
            if lo < hi:
                touched = True
                for k in range(lo - start, hi - start):
                    chars[k] = "."
        out.append("".join(chars) if touched else line)
    return "\n".join(out)


def mask_code_fences(content: str) -> str:
    """围栏代码块（``` / ~~~）内各行掩码为 '.'，保留总行数与行号不变。

    正文写法类检查（wikilink/分隔线/连续空行/引用格式等）用本函数排除代码块
    内容——方法学论文常在代码块中展示示例语法，其中的 [[x]]、---、连续空行
    是演示文本而非论文正文违规。掩码字符非空，不会误触发连续空行检测。
    """
    out = []
    in_fence = False
    for line in content.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            out.append(".")
            continue
        out.append("." if in_fence else line)
    return "\n".join(out)


# ── 块级标记：独占一行、并与正文隔开空行 ──────────────────────────────
# 下列标记紧贴正文时 Pandoc 会把它并进相邻段落，产物静默走形。**哪一侧要空行不是
# 对称的**，下表逐例渲染核对产物段落得出（"前粘/后粘"= 与正文行直接相邻）：
#   标记            前粘                        后粘
#   $$…$$ 公式       无害                        标题/正文段被并进同一段
#   {{< pagebreak >}} 无害                       同上
#   图片独占一行      并进上一段（样式跟着上一段）   标题被并进图片段
#   ::: 围栏首行      整块退化成字面文本            —（后面是块内容）
#   表格首行          表格退化成字面文本            —（后面是表行）
#   标题 / 围栏尾行 / 表格末行 之后的标记：两种粘法都无害，故不检查
_MATH_ONLY_RE = re.compile(r"^\s*\$\$(\s*\{#eq-[^}]+\})?\s*$")
_MATH_INLINE_RE = re.compile(r"^\s*\$\$\s*\S.*\$\$(\s*\{#eq-[^}]+\})?\s*$")
_PAGEBREAK_RE = re.compile(r"^\s*\{\{<\s*pagebreak\s*>\}\}\s*$")
# 「独占一行的目录标记」的**唯一**口径：本模块的整行校验、expand_markers 的展开、
# 模板生成的结构样式触发闸门都用这一份。此前三处各写一份正则，其中一份
# 漏了 `$`，于是 `{{< toc >}} 后面还有字`（本就该被"未独占一行"拦下的行）也会触发
# "目录样式未声明"。`depth` 组供展开时取层级，不关心层级的调用方忽略它即可。
TOC_MARKER_RE = re.compile(r"^\s*\{\{<\s*toc(?:\s+(?P<depth>\d+))?\s*>\}\}\s*$")
_SECTION_RE = re.compile(r"^\s*\{\{<\s*section\b[^>]*>\}\}\s*$")

# 独占一行的短代码标记 → (整行正则, 报错用的名字)。三者规则相同：整行只放标记本身，
# 且后一行留空（前粘无害，理由同 pagebreak）；表外的短代码由
# unknown_shortcode_issues 拦，不放行。
_SHORTCODE_MARKERS = {
    "pagebreak": (_PAGEBREAK_RE, "分页"),
    "toc": (TOC_MARKER_RE, "目录"),
    "section": (_SECTION_RE, "分节"),
}
_SHORTCODE_RE = re.compile(r"\{\{<\s*([A-Za-z][\w-]*)")
_DIV_OPEN_RE = re.compile(r"^\s*:::\s*\{.*\}\s*$")
_TABLE_ROW_RE = re.compile(r"^\s*\|")
_IMAGE_ONLY_RE = re.compile(r"^\s*!\[[^\]]*\]\([^)]+\)(\s*\{[^}]*\})?\s*$")
_HEADING_RE = re.compile(r"^\s*#{1,6}\s")


def _is_prose_line(line: str) -> bool:
    """该行是不是正文（非空、非 ---、非标题、非任何块级标记行）。"""
    s = line.strip()
    if not s or s == "---" or _HEADING_RE.match(line):
        return False
    if s[0] in "|>!" or s.startswith(":::"):
        return False
    return not (_MATH_ONLY_RE.match(line) or _MATH_INLINE_RE.match(line)
                or any(rex.match(line) for rex, _ in _SHORTCODE_MARKERS.values()))


def _shortcode_marker(line: str):
    """该行出现的短代码名；不是「独占一行」表里的标记则返回 None。"""
    m = _SHORTCODE_RE.search(line)
    return m.group(1) if m and m.group(1) in _SHORTCODE_MARKERS else None


def unknown_shortcode_issues(text: str) -> list:
    """不认识的短代码 → [(行号, 名字)]；空列表 = 没有。

    Quarto 对不认识的短代码只打一行 WARNING 便**整段丢弃**（拼错一个字母 = 静默少一个
    分节符），故必须拦。
    """
    if not text:
        return []
    issues = []
    for i, line in enumerate(mask_code_fences(text).split("\n")):
        for m in _SHORTCODE_RE.finditer(line):
            if m.group(1) not in _SHORTCODE_MARKERS:
                issues.append((i + 1, m.group(1)))
    return issues


def block_marker_issues(text: str) -> list:
    """块级标记写法问题 → [(行号, 说明)]；空列表 = 全部规范。

    两类问题：与正文粘在一起（判据见上方实测表，按标记各查它实际会被吞的那一侧）、
    以及分页短代码没独占一行。代码块内的示例不参与（mask_code_fences）。
    """
    if not text:
        return []
    lines = mask_code_fences(mask_style_lines(mask_comments(text))).split("\n")
    issues: list[tuple[int, str]] = []

    def after_glued(i: int) -> bool:
        """后一行是正文或标题 → 会被并进同一段。"""
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        return _is_prose_line(nxt) or bool(_HEADING_RE.match(nxt))

    def before_glued(i: int) -> bool:
        return i > 0 and _is_prose_line(lines[i - 1])

    in_math = False
    for i, line in enumerate(lines):
        no = i + 1
        if _MATH_ONLY_RE.match(line):
            in_math = not in_math
            if not in_math and after_glued(i):
                issues.append((no, "公式收尾行后无空行"))
            continue
        if in_math:
            continue
        if "$$" in line:
            # 独立成行的一种写法就是 $$…$$；与文字同行的，后处理重构为居中表格时会
            # 连同该段正文一起替换掉（实测丢过正文数据点），故单列一条。
            if not _MATH_INLINE_RE.match(line):
                issues.append((no, "公式与文字同行（未独立成行）"))
            elif after_glued(i):
                issues.append((no, "公式后无空行"))
        elif (marker := _shortcode_marker(line)) is not None:
            whole_line_re, label = _SHORTCODE_MARKERS[marker]
            if not whole_line_re.match(line):
                issues.append((no, f"{label}短代码未独占一行"))
            elif after_glued(i):
                issues.append((no, f"{label}短代码后无空行"))
        elif _DIV_OPEN_RE.match(line):
            if before_glued(i):
                issues.append((no, "围栏块首行前无空行"))
        elif _IMAGE_ONLY_RE.match(line):
            if before_glued(i):
                issues.append((no, "图片行前无空行"))
            if after_glued(i):
                issues.append((no, "图片行后无空行"))
        elif _TABLE_ROW_RE.match(line) and not (i and _TABLE_ROW_RE.match(lines[i - 1])):
            if before_glued(i):
                issues.append((no, "表格首行前无空行"))
    return issues


def read_file(path: Path) -> str:
    """安全读取文件，不存在返回空字符串。

    编码容错：标准 UTF-8 解码优先；历史遗留非 UTF-8 文件（如 latin-1 编码的
    bib/笔记）降级为 errors="replace"，保证确定性检查不因单个文件编码而崩溃。
    """
    if not path.exists():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="utf-8", errors="replace")


def split_frontmatter(text: str) -> tuple[str, str]:
    """拆分 YAML frontmatter，返回 (frontmatter_text, body_text)。

    统一实现：全系统各模块（note_section/rename_notes/check_shared/check_writing 等）
    解析 frontmatter 都走这里，避免正则写法不一致导致解析结果漂移。
    无 frontmatter 时返回 ("", 原文本)。

    容错：UTF-8 BOM、CRLF 行尾、末尾 `---` 无尾换行（EOF）均支持；
    返回的 body 已剥离 BOM。
    """
    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")
    # \u5185\u5bb9\u6bb5\u6574\u4f53\u53ef\u9009\uff1a\u7a7a frontmatter\uff08`---\n---`\uff09\u662f\u5408\u6cd5\u7684 YAML\uff0c\u6b64\u65f6\u4e24\u4e2a\u5206\u9694\u7b26\u4e4b\u95f4
    # \u4e00\u4e2a\u6362\u884c\u90fd\u6ca1\u6709\uff0c\u5bb9\u4e0d\u4e0b `(.*?)\r?\n`\u3002\u4e0d\u8fd9\u6837\u5199\u5b83\u4f1a\u6574\u5757\u4e0d\u5339\u914d\uff0c\u5206\u9694\u7b26\u6f0f\u8fdb\u6b63\u6587\u3002
    m = re.match(r"^---[ \t]*\r?\n(?:(.*?)\r?\n)?---[ \t]*(?:\r?\n|$)", text, re.DOTALL)
    if not m:
        return "", text
    return m.group(1) or "", text[m.end():]


def paper_reference_titles(content: str) -> tuple[str, ...]:
    """References 标题集合：frontmatter `reference-section-title`（若有）优先，否则默认 References。

    **默认必须同时含 `References` 与 `参考文献`**：正文手写中文标题的稿件若只认
    英文名，`check_paper_references_heading` 拼出的正则漏掉中文标题 → 假通过，
    导出后出现双标题。自定义标题也不取代这两个默认名（旧项目可能中英混写）。
    """
    default_titles = ("References", "参考文献")
    fm = load_frontmatter(content)
    title = (fm or {}).get("reference-section-title")
    if isinstance(title, str) and title.strip():
        return (title.strip(),) + default_titles
    return default_titles


def split_at_references(body: str, reference_titles: tuple[str, ...] = ("References", "参考文献")) -> tuple[str, str]:
    """将正文在参考文献处切分为 (去除参考文献后的正文, 纯粹的参考文献文本)。

    支持 '# References' / '## References' / '# 参考文献'（及 reference_titles 指定的自定义标题）；
    仅切除纯粹的《参考文献》区块：从匹配到 References 或 参考文献 开始，直到遇到下一个同级或更高级标题
    （例如 '# 附录'、'# 致谢'、'## 附录'、'## Appendix'、'# 攻读学位期间'、'# 个人简历' 等）为止；
    参考文献之后的内容（附录、致谢、成果清单等）保留在主体正文中，供字数统计、图表闭环和引文闭环使用。
    兼容 CRLF、行尾空格、标题后无换行（EOF）。无匹配时返回 (原文, "")。
    """
    titles_list = list(reference_titles) if reference_titles else []
    for default_t in ("References", "参考文献"):
        if default_t not in titles_list:
            titles_list.append(default_t)
    titles = "|".join(re.escape(t) for t in titles_list)
    m = re.search(rf"^(#{{1,6}})[ \t]+(?:{titles})[ \t]*\r?$", body, re.MULTILINE)
    if not m:
        return body, ""
    ref_level = len(m.group(1))
    nl = body.rfind("\n", 0, m.start())
    if nl != -1 and nl > 0 and body[nl - 1] == "\r":
        nl -= 1
    before = body[:nl] if nl != -1 else ""
    eol = body.find("\n", m.end())
    if eol == -1:
        return before, ""

    # 从参考文献标题行下一行起，查找下一个结束参考文献区块的同级/更高级标题或典型文后独立部分
    end_pat = rf"^(?:#{{1,{ref_level}}}[ \t]+\S.*|#{{1,6}}[ \t]+(?:附录|致谢|鸣谢|Appendix|Appendices|攻读|成果|简历|声明|独创性|后记).*)$"
    next_m = re.search(end_pat, body[eol + 1:], re.MULTILINE | re.IGNORECASE)
    if next_m:
        next_pos = (eol + 1) + next_m.start()
        refs_text = body[eol + 1:next_pos].rstrip("\r\n")
        subsequent = body[next_pos:]
        sep = "\r\n\r\n" if "\r\n" in body else "\n\n"
        before_clean = before.rstrip("\r\n")
        main_body = f"{before_clean}{sep}{subsequent}" if before else subsequent
        return main_body, refs_text
    else:
        refs_text = body[eol + 1:]
        return before, refs_text


# ---- 笔记标题树与节摘要（note-guide.md §2.2）----
#
# 解析只此一份：note_security 的 --list 渲染与 check 的节摘要覆盖率检查共用，
# 避免"渲染用一套正则、校验用另一套"而漂移。

MIN_PLAUSIBLE_SOURCE_WORDS = 200


# ── 字数口径：对齐 Word「字数统计」的中文口径 ────────────────────────────
# 学校与期刊的实际尺子是 Word 的字数统计，框架不能自定一套。Word 对中文的
# 「字数」=「中文字符和朝鲜语单词」+「非中文单词」，即：
#   汉字（含扩展 A / 兼容区）、中文标点与全角符号   逐字计 1
#   字母/数字串                                     每串计 1
#   半角 ASCII 标点、空白                           不计
# 摘要上限、正文字数区间这类**与外部标准比对的绝对门禁**靠它；框架内部两段
# 之间比长短则无所谓口径。
_CJK_CHAR_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
# 中文标点：U+3001–U+303F（、。〈〉《》…）+ 全角形式 U+FF00–U+FFEF。
# 显式排除 U+3000（全角空格）——那是空白，不是字。另收常用中文引号与破折号。
_CJK_PUNCT_RE = re.compile(r"[、-〿＀-￯‘’“”–—…]")
# 非中文"单词"：字母数字串，允许内部含 . , ' ’ -（让 59,182 / 0.961 算作 1 词）
_NONCJK_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:[.,'’-][A-Za-z0-9]+)*")


def count_words(text: str) -> int:
    """中英文混合字数（统一口径，status 与 check 共用）——**对齐 Word 字数统计**。

    汉字与中文标点逐个计 1，非中文按字母/数字串计 1 词；半角标点与空白不计。
    口径依据见上方注释块。
    """
    if not text:
        return 0
    cn = len(_CJK_CHAR_RE.findall(text))
    punct = len(_CJK_PUNCT_RE.findall(text))
    en = len(_NONCJK_WORD_RE.findall(text))
    return cn + punct + en


# mojibake 固定序列（单一来源）：UTF-8 双重编码 / 提取乱码标记。
# check_bib_quality（bib 字段）与 pdf2text 文本健康提示共用，
# 避免同一概念多份维护导致漂移。
# 注意：不收录裸 "Ã"（正常葡萄牙语如 SÃO/AVALIAÇÃO 会误命中）；
# "Ã + 高位字节" 的组合（Ã©/Ã£/Ãµ 等）由 MOJIBAKE_PAIR_RE 精确匹配。
MOJIBAKE_MARKERS = (
    "\ufffd",
    "â€œ", "â€\u009d", "â€™", "â€“", "â€”", "â€¦", "â€",
    "ï¼ˆ", "ï¼‰", "ï¼Œ", "ï¼š", "ï¼›", "ï¼Ÿ", "ï¼",
    "ã€\x80", "ã€\x8a", "ã€\x8b",
    "Â\xa0",
    # 中文生态特有乱码：GBK 错编产物 + 双重编码 CJK 高频字（精确序列，无误报风险）
    "锟斤拷", "烫烫烫", "ä¸­", "æ–‡", "çš„",
)

# UTF-8 双重编码的 C3 字节被误读为 "Ã" + 高位字节（U+0080-U+00FF），
# 覆盖显式表未列出的少见组合（Ã€/Ãµ/Ã± 等）；"Ã" 后跟 ASCII（如 SÃO 的 ÃO）
# 是正常拉丁字符，不命中。
MOJIBAKE_PAIR_RE = re.compile(r"Ã[\u0080-\u00ff]")


def mojibake_hits(text: str) -> list:
    """返回 text 中命中的 mojibake 标记（显式序列 + Ã 高位组合），按出现顺序去重。

    长序列优先匹配并从文本中移除后再查短标记，避免前缀重叠
    （如 â€ 是 â€œ/â€™ 的前缀）导致同一字形重复报告。
    """
    ordered = []
    seen = set()
    residual = text
    for marker in sorted(MOJIBAKE_MARKERS, key=len, reverse=True):
        if marker in residual:
            if marker not in seen:
                seen.add(marker)
                ordered.append(marker)
            residual = residual.replace(marker, "\x00")
    ordered += [m.group(0) for m in MOJIBAKE_PAIR_RE.finditer(residual)]
    return ordered


def mojibake_count(text: str) -> int:
    """返回 text 中 mojibake 标记总出现次数（显式序列 + Ã 高位组合）。

    长序列优先计数并从文本中移除后再查短标记，避免前缀重叠重复计数。
    """
    total = 0
    residual = text
    for marker in sorted(MOJIBAKE_MARKERS, key=len, reverse=True):
        n = residual.count(marker)
        if n:
            total += n
            residual = residual.replace(marker, "\x00")
    total += len(MOJIBAKE_PAIR_RE.findall(residual))
    return total


def strip_table_rows(body: str) -> str:
    """剔除表格行（整行以 | 开头且以 | 结尾）后的正文，供字数/草稿口径共用。"""
    return "\n".join(
        line for line in body.split("\n")
        if not (line.strip().startswith("|") and line.strip().endswith("|"))
    )


_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


def strip_non_prose(body: str) -> str:
    """剔除"不是散文"的内容：`%%` 样式行 + Markdown 表格行 + 图表占位/图注（HTML 注释）。

    **"正文有多少字"一律按散文算**——表格与图注是散文的附件，不是散文本身。
    三个理由：
    1. 图注可能很长（实测有一条约 100+ 词的 Table caption），计入会让"这一节有多短"失真；
    2. 纯表格节（缩略语表、图表索引、题项清单）的"正文"整节就是表，
       按字面算它很长，实际一句散文都没有；
    3. 单源之后标题/摘要/关键词/题注/表注都写成 `%%` 样式行，它们是稿件的元数据与
       附件，不是正文。不剥会随排版方式变化——实测同一篇稿子把 YAML 摘要改成
       `%% 摘要` 后 wordcount 虚增 455 词（见 `STYLE_LINE_RE` 的约定）。

    注释与散文同处一行时**只剔注释、保留散文**（实测存在这种写法：
    `<!-- Figure 2: … --> Moreover, consumers express…`），故按区间剔而非按行剔。
    样式行则整行都是元数据，直接按行剔。

    与 `strip_table_rows` 的关系：后者只管表格，是本文的一个子集；
    论文侧（`count_paper_body_words`）与笔记侧（`list_headings` 的 body_words）
    同用本文，**"正文"在两侧是同一个口径**。
    """
    no_style = "\n".join("" if STYLE_LINE_RE.match(line) else line
                         for line in body.split("\n"))
    return _HTML_COMMENT_RE.sub("", strip_table_rows(no_style))


def count_paper_body_words(content: str, reference_titles: tuple[str, ...] | None = None) -> int:
    """论文正文字数（统一口径：剥离 frontmatter/References/表格与图注后 count_words）。

    status、check_word_count、is_early_draft 共用，消除三处口径漂移。

    顺序固定为 **先 mask_comments 再 split_at_references**：注释是内部说明，
    导出时整块剔除；注释里独占一行的 `# References` 若参与切分，会把正文腰斩，
    字数（以及引用/图表检查）随之失真。掩码保行号，切分仍指得准。
    """
    _, body = split_frontmatter(content)
    body = mask_comments(body)
    if reference_titles is None:
        reference_titles = paper_reference_titles(content)
    body, _ = split_at_references(body, reference_titles)
    return count_words(strip_non_prose(body))


def parse_frontmatter_dict(fm_text: str) -> dict | None:
    """YAML 解析 frontmatter 文本，返回字段 dict。

    统一实现：所有需要 frontmatter 值的调用方
    都走这里，按 YAML 语义解析（缩进/空行/引号/折叠由解析器处理），
    消除各模块手写正则导致的解析结果漂移。无 frontmatter 或 YAML 非法返回 None。
    """
    if not fm_text:
        return None
    try:
        data = yaml.safe_load(fm_text)
    except yaml.YAMLError:
        return None
    return data if isinstance(data, dict) else None


def load_frontmatter(text: str) -> dict | None:
    """从全文解析 frontmatter 为 dict（统一入口）。无/非法 frontmatter 返回 None。"""
    fm_text, _ = split_frontmatter(text)
    return parse_frontmatter_dict(fm_text)
