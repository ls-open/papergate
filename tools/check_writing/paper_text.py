# PaperGate — writing 检查：正文格式（frontmatter/摘要/字数/标题层级/语法/标点/p 值/图/占位符）
import re
import os
from pathlib import Path

from check_shared import CheckResult, is_early_draft
from lib_common import (
    PAPER_CITE_PATTERN,
    count_paper_body_words,
    count_words,
    load_frontmatter,
    mask_comments,
    mask_style_lines,
    paper_reference_titles,
    parse_frontmatter_dict,
    read_file,
    split_at_references,
    split_frontmatter,
    strip_table_rows,
    style_line_values,
)
from lib_config import word_count_range

from ._common import (_split_sections, caption_defs_refs, mask_code_fences,
                      paper_lang)


def check_word_count(ctx, ) -> CheckResult:
    """字数统计（含区间判定 + 各章节字数报告）。

    根据 .papergate_config [word_count] 的配置：
      - profile: ultra_short / short / medium / standard / long / ultra_long / custom
    区间判定（以 body_min / body_max 为基准）：
      - 低于下限 80%      → major error（严重不足，阻塞流程）
      - 低于下限但 ≥80%  → warning（低于下限）
      - 超出上限但 ≤120% → warning（超出上限）
      - 超出上限 120%     → major error（严重超标，阻塞流程）

    detail 口径：
      - counted_words：与 `status` / `wordcount` 同一个 count_paper_body_words；
      - table_count / fig_count：**题注定义数**（不是表格行数/图片引用数），
        与 table_references / figure_references 共用 caption_defs_refs。
    """
    cr = CheckResult("字数统计")
    content = read_file(ctx.paper_md)
    if not content:
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr

    # ── 1. 解析配置 ──
    # 项目显式给了 body_min/body_max 就用它；否则按 (文体, 语言) 取基准；
    # 两者都没有 → 不设区间，只报告字数（硬套一个区间只会误判）
    bmin = ctx.project_config.get("word_count_custom_body_min")
    bmax = ctx.project_config.get("word_count_custom_body_max")
    amax = ctx.project_config.get("word_count_custom_abstract_max")

    limits: dict | None
    if bmin is not None and bmax is not None:
        limits = {"body_min": bmin, "body_max": bmax, "abstract_max": amax or 300}
        profile_label = "custom"
    else:
        limits = word_count_range(ctx.project_config.get("doc_kind", "journal"), paper_lang(ctx))
        profile_label = "default"

    # ── 2. 解析 YAML ──（统一走 lib_common：frontmatter 切分 + YAML 解析，替代手写块标量正则）
    yaml_block, raw_body = split_frontmatter(content)
    # 注释是内部说明、导出时剔除，不能计入字数（掩码保行号，章节统计仍指得准）。
    # `%%` 样式行同理：标题/摘要/题注都是排版指令，不是正文。
    body = mask_style_lines(mask_comments(raw_body))
    fm_dict = parse_frontmatter_dict(yaml_block) or {}
    abstract_value = fm_dict.get("abstract")
    abstract_text_yaml = abstract_value if isinstance(abstract_value, str) else ""
    if not abstract_text_yaml.strip():
        # 单源后摘要写在 `%% 摘要` 行（引擎不接受 YAML abstract）
        abstract_text_yaml = "\n".join(style_line_values(content, {"摘要", "Abstract"}))
    abstract_words_yaml = count_words(abstract_text_yaml)

    body_text, _refs_text = split_at_references(body, paper_reference_titles(content))

    # 按一级标题分节统计字数（不解释章节含义）
    sections = _split_sections(body_text)
    section_words = {title: count_words(text) for title, text in sections.items()}
    # 分节篇幅占比：只统计真正的一级节（排除 __preamble 前导段），分母取**各节
    # 字数之和**（不是 body_words——后者含前导段），这样 section_ratio 之和恒为 1，
    # 便于横向比较各节相对体量。
    heading_words = {t: n for t, n in section_words.items() if t != "__preamble"}
    section_total = sum(heading_words.values())
    section_ratio = {
        title: (round(words / section_total, 4) if section_total else 0.0)
        for title, words in heading_words.items()
    }

    # Keywords：稿件写在前置元数据的 keywords:（列表或单行）；body 里没有关键词行。
    # 早点写的是 `**Keywords**`（那是文献笔记的格式，正文恒不命中），恒为 0。
    keywords_value = fm_dict.get("keywords")
    if isinstance(keywords_value, list):
        keywords_words = count_words("；".join(str(k) for k in keywords_value))
    elif isinstance(keywords_value, str):
        keywords_words = count_words(keywords_value)
    else:
        keywords_words = 0

    # 正文总字数（不含参考文献）
    body_words = count_words(body_text)

    # body_only: 去掉表格行（统一走 lib_common.strip_table_rows）
    body_no_tables_words = count_words(strip_table_rows(body_text))

    # 核心判定值：与 status / wordcount / is_early_draft **同一个函数**。
    # 此处不再自写一套"切 References + 剥表格"的逻辑——口径一旦分叉，
    # 同一篇稿子在不同命令下会得到不同字数。
    counted_words = count_paper_body_words(content, paper_reference_titles(content))

    # 图表数 = **题注定义数**，与 table_references / figure_references 的判定
    # 共用 caption_defs_refs（含 `%% 表格题注/图片题注` 样式行、独立题注行、
    # 图片 alt 题注）。此前这里只数 `**表 N` 与 `![](...)`，同一稿件在两处
    # 会得出不同数字。题注提取用未掩 `%%` 行的正文，否则样式行题注看不见。
    caption_body, _ = split_at_references(
        mask_comments(raw_body), paper_reference_titles(content))
    zh = paper_lang(ctx) == "zh"
    table_word = r"(?:表|Table)" if zh else r"Table"
    fig_word = r"(?:图|Figure|Fig\.)" if zh else r"(?:Figure|Fig\.)"
    table_idx = caption_defs_refs(
        caption_body, table_word,
        chap_ref_re=re.compile(rf"\b{table_word}\s*(\d+)[-.](\d+)"),
        plain_ref_re=re.compile(rf"\b{table_word}\s*(\d+)(?![-.]\d)"))
    fig_idx = caption_defs_refs(
        caption_body, fig_word,
        chap_ref_re=re.compile(rf"\b{fig_word}\s*(\d+)[-.](\d+)"),
        plain_ref_re=re.compile(rf"\b{fig_word}\s*(\d+)(?![-.]\d)"),
        md_alt_defs=True)
    table_count = len(table_idx.chapter_defs) + len(table_idx.plain_defs)
    fig_count = len(fig_idx.chapter_defs) + len(fig_idx.plain_defs)

    # ── 4. 区间判定 ──
    findings = []
    # 单位随语言：中文论文的绝对字数要求（学校 1000 字、2-5 万字）就是以"字"计的
    unit = "字" if paper_lang(ctx) == "zh" else "词"

    if limits:
        bmin, bmax = limits["body_min"], limits["body_max"]
        if counted_words < bmin * 0.8:
            findings.append(("major", f"正文：{counted_words} {unit}，低于下限 {bmin} 的 80%（{int(bmin * 0.8)} {unit}），严重不足"))
        elif counted_words < bmin:
            findings.append(("warning", f"正文：{counted_words} {unit}，低于下限 {bmin} {unit}"))
        elif counted_words > bmax * 1.2:
            findings.append(("major", f"正文：{counted_words} {unit}，超出上限 {bmax} 的 120%（{int(bmax * 1.2)} {unit}），严重超标"))
        elif counted_words > bmax:
            findings.append(("warning", f"正文：{counted_words} {unit}，超出上限 {bmax} {unit}"))
        else:
            findings.append(("ok", f"正文：{counted_words} {unit}，在 {bmin}-{bmax} 区间内"))

        if limits.get("abstract_max") and abstract_words_yaml > limits["abstract_max"]:
            findings.append(("warning", f"摘要：{abstract_words_yaml} {unit}，超出上限 {limits['abstract_max']} {unit}"))
    else:
        findings.append(("info", f"框架对该（文体, 语言）组合无字数基准，只报告不判定："
                                 f"正文 {counted_words} {unit}。需要区间就在 .papergate_config "
                                 f"[word_count] 写 body_min / body_max"))

    # ── 5. 组装结果 ──
    detail = {
        "profile": profile_label,
        "counted_words": counted_words,
        "body_min": limits["body_min"] if limits else None,
        "body_max": limits["body_max"] if limits else None,
        "body_words": body_words,
        "body_no_tables_words": body_no_tables_words,
        "abstract_words": abstract_words_yaml,
        "keywords_words": keywords_words,
        "table_count": table_count,
        "fig_count": fig_count,
        "section_words": section_words,
        # 各一级节字数 / 各节字数之和。配置了 [structure] section_ratio 时可据此判越界，
        # 但该配置键当前不在 CONFIG_SCHEMA 内（会被判定为未知字段），故这一版只报数、
        # 不做配置门禁——避免加一个框架自己都不认识的配置段。
        "section_ratio": section_ratio,
    }

    has_warning = any(s == "warning" for s, _ in findings)
    has_major = any(s == "major" for s, _ in findings)

    if has_major:
        error_msg = "; ".join(m for s, m in findings if s == "major")
        cr.add(False, detail, error=error_msg, severity="major")
    elif has_warning:
        warning_msg = "; ".join(m for s, m in findings if s == "warning")
        # warning-only 是"已核查、有问题但不阻塞"；ok 必须为 True，
        # 否则 check_report 会把它算成"未通过"（与 error 混为一谈）。
        cr.add(True, detail, warning=warning_msg, severity="minor")
    else:
        status = "; ".join(m for _, m in findings)
        cr.add(True, {**detail, "status": status})

    return cr

def check_abstract_format(ctx, ) -> CheckResult:
    """检查 Abstract 格式。

    摘要写在 `%% 摘要` 样式行（单源后引擎只认这一种；旧项目的 YAML `abstract: |` 也认）。

    识别结构化摘要（有 Purpose/Design/Findings/Originality 子标题）
    与简约摘要（连续段落、无子标题）两种格式。
    不预设期刊要求，仅报告格式类型和字数。
    """
    cr = CheckResult("摘要格式检查")
    content = read_file(ctx.paper_md)
    if not content:
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr

    # 单源后摘要可以是 `%% 摘要` 行（引擎不认 YAML abstract）；先取样式行
    style_abstract = "\n".join(style_line_values(content, {"摘要", "Abstract"}))
    fm: dict | None
    if style_abstract.strip():
        fm = {"abstract": style_abstract}
    else:
        # 解析 YAML frontmatter（统一入口 lib_common.load_frontmatter）
        fm = load_frontmatter(content)
    if fm is None:
        if is_early_draft(ctx):
            cr.add(True, warning="未找到 Abstract（早期草稿阶段，暂不阻塞；定稿前需补 `%% 摘要`）",
                   severity="minor")
        else:
            cr.add(False, error="未找到 Abstract（paper.md 里既无 `%% 摘要` 样式行，也无 YAML `abstract:`）",
                   severity="major",
                   action={"type": "confirm", "target": "paper.md",
                           "instruction": "在 paper.md 里加一行 `%% 摘要 <摘要正文>`（单源写法）；"
                                          "结构化摘要模板：**Purpose**: ... / **Design/methodology/approach**: ... / **Findings**: ... / **Originality/value**: ..."})
        return cr

    abstract_text = (fm.get("abstract") or "").strip()
    abstract_source = "yaml" if abstract_text else ""
    if fm.get("abstract-title"):
        cr.add_detail({"abstract_title": str(fm["abstract-title"]), "note": "YAML abstract-title 已设置"})

    if not abstract_text:
        if is_early_draft(ctx):
            cr.add(True, warning="未找到 Abstract（早期草稿阶段，暂不阻塞；定稿前需补 `%% 摘要`）",
                   severity="minor")
        else:
            cr.add(False, error="未找到 Abstract（paper.md 里缺少 `%% 摘要` 样式行）",
                   severity="major",
                   action={"type": "confirm", "target": "paper.md",
                           "instruction": "在 paper.md 里加一行 `%% 摘要 <摘要正文>`；"
                                          "结构化与否及各节标题按目标期刊指南（写作格式标准）"})
        return cr

    total_words = count_words(abstract_text)

    # 结构化识别（中性检测）：加粗子标题存在即 structured，不做特定期刊标题集合断言。
    # 各节是否齐全由目标期刊标准判定，避免不同期刊模板分类漂移。
    structured_subheadings = re.findall(r"\*\*([A-Za-z/一-鿿]+)\*\*\s*[–-]?\s*", abstract_text)
    found_set = set(structured_subheadings)

    if found_set:
        section_words = {}
        sections = re.split(r"(?=\*\*[A-Za-z/一-鿿]+\*\*\s*[–-]?\s*)", abstract_text)
        for sec in sections:
            sec_match = re.match(r"\*\*([A-Za-z/一-鿿]+)\*\*\s*[–-]?\s*(.*)", sec, re.DOTALL)
            if sec_match:
                section_words[sec_match.group(1)] = count_words(sec_match.group(2))

        cr.add(True, detail={
            "format": "structured",
            "source": abstract_source,
            "total_words": total_words,
            "subheadings_found": sorted(found_set),
            "section_words": section_words,
            "note": "各节是否齐全按目标期刊指南判定（写作格式标准），check 不做期刊特定标题集断言",
        })
    else:
        # It's a plain abstract (single paragraph or multi-paragraph without subheadings)
        paragraphs = [p.strip() for p in abstract_text.split("\n\n") if p.strip()]
        cr.add(True, detail={
            "format": "plain",
            "source": abstract_source,
            "total_words": total_words,
            "paragraphs": len(paragraphs),
            "paragraph_words": [count_words(p) for p in paragraphs],
        })

    return cr

def check_paper_md_frontmatter(ctx, ) -> CheckResult:
    """paper.md 是否存在且有必需的 frontmatter（含 title 字段）"""
    cr = CheckResult("paper.md frontmatter（title + bibliography）")
    if not ctx.paper_md.exists():
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr

    content = read_file(ctx.paper_md)
    fm = load_frontmatter(content)
    if fm is None:
        cr.add(False, error="paper.md 缺少 YAML frontmatter 或 frontmatter 非法")
        return cr

    # title 字段单独处理（必填，Quarto 渲染为 Title 样式；缺失则论文大标题无法正确导出）
    title_value = fm.get("title")
    has_yaml_title = bool(str(title_value).strip()) if title_value is not None else False
    # 单源之后标题也可以写成 `%% 论文标题`（引擎只认这一种；YAML title 会被预检挡下）
    has_style_title = bool(style_line_values(content, {"论文标题", "Title"}))
    has_title = has_yaml_title or has_style_title
    is_dissertation = (ctx.project_config.get("doc_kind") or "").strip().lower() == "dissertation"
    if has_title:
        cr.add(True, {"field": "title", "exists": True,
                      "via": "yaml" if has_yaml_title else "style"})
    elif is_dissertation:
        # 学位论文的题目在封面（学校模板另给），正文从摘要起，不在正文里重复题目。
        # 强制要求 `%% 论文标题` 会把题目塞进摘要页，正是「削足适履」。
        cr.add(True, {"field": "title", "exists": False,
                      "note": "学位论文正文不写题目（题目在封面与摘要页页眉）"})
    else:
        cr.add(False, {"field": "title", "exists": False},
               error="paper.md 缺少论文标题：YAML `title:` 或 `%% 论文标题 <标题>` 二者其一",
               severity="major",
               action={"type": "confirm", "target": "paper.md:frontmatter",
                       "instruction": "在 paper.md 顶部加一行 `%% 论文标题 <真实标题>`（AI 从论文内容/研究方案推断真实标题，禁止用占位符），并删除正文里的裸文本标题或 `# 标题`；YAML `title:` 是旧写法，md-to-word 只认样式行"})

    # link-citations / reference-section-title 是 Quarto 时代字段：md-to-word 只认
    # bibliography 与 csl，前者缺失时预检会挡；这两项留着无害但不该强制。
    required_fields = ["bibliography"]
    field_defaults = {"bibliography": "references.bib"}
    for field in required_fields:
        has = field in fm
        cr.add(has, {"field": field, "exists": has},
               error=f"paper.md frontmatter 缺少 `{field}`" if not has else None,
               severity="major" if not has else None,
               action={"type": "auto", "target": "paper.md:frontmatter",
                       "fix": {"field": field, "value": field_defaults[field]},
                       "instruction": f"在 paper.md frontmatter 中补充 `{field}: {field_defaults[field]}`"} if not has else None)

    # 值校验（确定性检查：标准值有唯一正确形态）
    # bibliography 必须指向存在的文件（write/ 下）
    if fm.get("bibliography") is not None:
        bib_value = str(fm["bibliography"]).strip()
        bib_file = ctx.root_dir / "write" / bib_value
        bib_ok = bib_file.exists()
        cr.add(bib_ok, {"field": "bibliography", "value": bib_value, "exists": bib_ok},
               error=f"paper.md frontmatter `bibliography: {bib_value}` 指向的文件不存在（应在 write/ 下存在 `{bib_value}`）" if not bib_ok else None,
               severity="major" if not bib_ok else None,
               action={"type": "confirm", "target": "paper.md:frontmatter",
                        "instruction": "修正 `bibliography` 为存在的 bib 文件名（默认 `references.bib`），或确认 write/ 下存在对应文件"} if not bib_ok else None)

    # `link-citations` 不校验：它是 Quarto 时代字段，md-to-word 不读它。
    # 曾在这里要求「写了就必须 true」，等于给一个引擎不看的字段设门禁——
    # 作者按提示改完，导出行为不会有一丝变化。留着只会制造虚假动作。
    return cr

def check_paper_references_heading(ctx, ) -> CheckResult:
    """检测 paper.md 正文中是否手动写了 `# References` 标题（确定性强阻塞，error）。

    单源之后参考文献标题由 `%% 参考文献标题 <标题>` 样式行承担，导出时引擎按它插入。
    正文末尾再写一个 `# References` / `# 参考文献`，导出的文献列表就会出现两个标题
    （一个来自样式行、一个来自正文），结构错乱。

    正确做法：删掉正文里的 `# References`，标题只在 `%%` 样式行写一次。
    """
    cr = CheckResult("paper.md 无手动 References 标题（由 `%% 参考文献标题` 样式行控制）")
    if not ctx.paper_md.exists():
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr

    content = read_file(ctx.paper_md)
    _, body = split_frontmatter(content)
    body = mask_comments(body)  # 注释里的 `# References` 不是手动标题

    # 动态识别标题：frontmatter `reference-section-title`（旧项目）或默认 References /
    # 参考文献。样式行本身不以 `#` 开头，不会被当成正文标题。
    ref_titles = "|".join(re.escape(t) for t in paper_reference_titles(content))
    has_ref_heading = bool(re.search(rf"^#+\s+(?:{ref_titles})\s*$", body, re.MULTILINE))
    if has_ref_heading:
        cr.add(False, {"issue": "body_has_references_heading"},
               error="paper.md 正文包含手动 `# References` 或 `# 参考文献` 标题。"
                       "参考文献标题已由 `%% 参考文献标题` 样式行承担，正文再写一个会让导出结果"
                       "出现两个标题、文献列表结构错乱。删掉正文这一行，标题只写在样式行里",
               severity="major",
               action={"type": "auto",
                       "target": "write/paper.md",
                       "instruction": "删除正文里的 `# References` / `# 参考文献` 行；"
                                       "标题只保留在 `%% 参考文献标题` 样式行"})
    else:
        cr.add(True, detail={"note": "正文无手动 References 标题（正确，由 frontmatter 控制）"})
    return cr

def check_paper_title_hierarchy(ctx, ) -> CheckResult:
    """paper.md 标题层级检查（写作期就应遵守，避免导出时再处理）

    检查项（确定性错误，无 stage_severity）：
    1. YAML frontmatter 后到第一个 `#` 之间不应有裸文本标题（应为 YAML title）
    2. 第一个 `#` 标题必须是 1 级（不能从 ## 开始）
    3. 标题层级必须连续（不能从 # 跳到 ###）
    4. 章节编号深度必须等于 `#` 数量（# 1. → 1 级，## 2.1 → 2 级）
    5. Abstract 若用 `#` 标题，必须是 1 级（单源写法优先放 `%% 摘要` 样式行）

    原理：`#` 固定映射 Word 的 Heading 1，论文大标题用 YAML `title` 而非 `#`，
    所以正文里第一个 `#` 就是一级章节，层级不能跳、编号深度必须与 `#` 数量一致。
    """
    cr = CheckResult("paper.md 标题层级（# 1 级起、连续、编号深度匹配）")
    if not ctx.paper_md.exists():
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr

    content = read_file(ctx.paper_md)
    content = mask_comments(content)  # 注释不是标题；`%%` 行在下面的循环里单独跳过
    lines = content.splitlines()

    # 定位 YAML frontmatter 结束位置
    yaml_end = 0
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                yaml_end = i + 1
                break

    # 检查 1：YAML 后到第一个 `#` 之间的裸文本标题
    first_heading_line = None
    bare_text_lines = []
    for i in range(yaml_end, len(lines)):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            continue
        # 注释已被 mask_comments 换成点线（保行号），不是正文；不跳过会把
        # 模板里的写作提示当成裸文本标题，新建项目第一次自检就报假错。
        if not stripped.strip("."):
            continue
        if stripped.startswith("#"):
            first_heading_line = i
            break
        # 非空、非 # 开头、非表格/列表/引用 → 可能是裸文本标题
        # 容忍：表格行 |...|、列表 - / * / 编号 1. 、引用 >、注释 <!--、图片 ![、
        # 围栏 ```、YAML 残留 ---（架构图/摘要要点等合法前置内容）
        # 块级短代码 `{{< pagebreak >}}` / `{{< toc >}}` / `{{< section … >}}`
        # 在单源稿件里是合法的前置/分节指令，不是裸文本。
        if (stripped.startswith(("|", "-", "*", ">", "<!--", "![", "```", "~~~", "%%", "{{<"))
                or stripped == "---"
                or re.match(r"^\d+[.)]\s", stripped)):
            continue
        bare_text_lines.append((i + 1, stripped[:60]))

    if bare_text_lines and first_heading_line is not None:
        # YAML 后、第一个 # 前有裸文本 → 可能是论文标题误写为裸文本
        sample = bare_text_lines[0]
        cr.add(False, {"bare_text_count": len(bare_text_lines), "first": sample},
               error=f"paper.md YAML frontmatter 后有裸文本（L{sample[0]}: \"{sample[1]}\"），疑似论文标题误写。论文大标题应写 YAML `title:` 或 `%% 论文标题 <标题>`，不能写裸文本",
               severity="major",
               action={"type": "confirm", "target": f"paper.md:L{sample[0]}",
                       "instruction": "将裸文本移到 YAML frontmatter 的 `title:` 字段，删除正文中的裸文本行"})
    elif bare_text_lines and first_heading_line is None:
        # 全文无 `#` 标题，仅有裸文本 → 严重问题
        cr.add(False, {"bare_text_count": len(bare_text_lines)},
               error=f"paper.md 未检测到任何 `#` 标题，仅有 {len(bare_text_lines)} 行裸文本。论文应有 `# 1. Introduction` 等章节标题",
               severity="major")
        return cr
    else:
        cr.add(True, detail={"note": "YAML 后无裸文本标题"})

    if first_heading_line is None:
        cr.add(False, error="paper.md 未检测到任何 `#` 标题（应有 `# 1. Introduction` 等章节）",
               severity="major")
        return cr

    # 检查 2-4：扫描所有 # 标题，校验层级连续 + 编号深度匹配
    prev_level = 0
    heading_count = 0
    for i in range(first_heading_line, len(lines)):
        line = lines[i]
        stripped = line.strip()
        m = re.match(r'^(#{1,6})\s+(.+?)\s*$', stripped)
        if not m:
            continue
        hashes, title = m.group(1), m.group(2)
        level = len(hashes)
        heading_count += 1

        # 检查 2：第一个标题必须 1 级
        if prev_level == 0 and level != 1:
            cr.add(False, {"line": i + 1, "level": level, "title": title[:40]},
                   error=f"第一个 `#` 标题是 {level} 级（L{i+1}: `{'#'*level} {title[:40]}`），应为 1 级。标题层级必须从 `#`（1 级）开始",
                   severity="major",
                   action={"type": "confirm", "target": f"paper.md:L{i+1}",
                           "instruction": f"将 `{'#'*level} {title}` 改为 `# {title}`（1 级）"})

        # 检查 3：层级不能跳级
        if prev_level > 0 and level > prev_level + 1:
            cr.add(False, {"line": i + 1, "prev_level": prev_level, "level": level, "title": title[:40]},
                   error=f"标题层级跳级（L{i+1}）：从 {prev_level} 级直接跳到 {level} 级（`{'#'*level} {title[:40]}`），应先出现 {prev_level+1} 级标题",
                   severity="major",
                   action={"type": "confirm", "target": f"paper.md:L{i+1}",
                           "instruction": f"将 `{'#'*level} {title}` 改为 `{'#'*(prev_level+1)} {title}`（{prev_level+1} 级）"})

        # 检查 4：一级编号标题必须带句点（# 1. Introduction）；编号深度 = # 数量
        # 注：子节（## 2.1 / ### 1.1.1）的句点是编号分隔符，标题前不带额外句点，不在此检查范围
        num_match = re.match(r'^(\d+(?:\.\d+)*)(\.?)\s+', title)
        if num_match:
            number_str, dot = num_match.group(1), num_match.group(2)
            # 中文论文（GB 风格 `# 1 引言`）不强制数字后句点；英文论文要求 `# 1. Introduction`
            if number_str.count('.') == 0 and not dot and paper_lang(ctx) != "zh":
                cr.add(False, {"line": i + 1, "title": title[:40]},
                       error=f"一级章节编号标题缺少句点（L{i+1}: `{'#'*level} {title[:40]}`）。一级编号格式必须为 `# 1. Introduction`（数字后带英文句点），当前写成了 `# 1 Introduction`",
                       severity="major",
                       action={"type": "confirm", "target": f"paper.md:L{i+1}",
                               "instruction": f"将 `{'#'*level} {title[:40]}` 改为 `{'#'*level} {number_str}. {title[num_match.end():].strip()}`（数字后补英文句点）"})
            number_depth = number_str.count('.') + 1
            if number_depth != level:
                cr.add(False, {"line": i + 1, "level": level, "number_depth": number_depth, "title": title[:40]},
                       error=f"编号深度不匹配（L{i+1}）：`{'#'*level} {title[:40]}` 的 `#` 数量为 {level}，但章节编号 `{number_str}` 深度为 {number_depth}。编号深度应等于 `#` 数量",
                       severity="major",
                       action={"type": "confirm", "target": f"paper.md:L{i+1}",
                               "instruction": "调整 `#` 数量或章节编号，使两者匹配（如 `# 1.` → 1 级，`## 2.1` → 2 级）"})

        # 检查 5：Abstract 若用 # 标题，必须 1 级
        if re.match(r'^abstract\s*$', title, re.IGNORECASE) and level != 1:
            cr.add(False, {"line": i + 1, "level": level, "title": title[:40]},
                   error=f"Abstract 标题是 {level} 级（L{i+1}: `{'#'*level} {title}`）。单源写法应把摘要放进 `%% 摘要` 样式行；若坚持用正文标题，只能是 1 级 `# Abstract`（`## Abstract` 导出后不是 Abstract 样式）",
                   severity="major",
                   action={"type": "confirm", "target": f"paper.md:L{i+1}",
                           "instruction": f"删除 `{'#'*level} {title}`，改用 `%% 摘要 <摘要正文>`；若坚持正文标题则改为 `# Abstract`（1 级）"})

        prev_level = level

    if heading_count == 0:
        cr.add(False, error="paper.md 未检测到任何 `#` 标题（应有 `# 1. Introduction` 等章节）",
               severity="major")
    else:
        cr.add(True, detail={"heading_count": heading_count})

    return cr

def check_paper_image_files(ctx, ) -> CheckResult:
    """图引用契约（合并自 paper_image_alt / paper_image_files / paper_image_format）

    - 路径必须指向配置的 figures_dir 相对 write/ 的规范前缀
    - 反向：figures_dir 下未被引用的图 → 提示（可能是中间产物或漏引）

    alt 非空这条契约**已删除**（2026-11-22）：它原本的依据是 Quarto 的图题映射，
    而当前导出链路（md-to-word）的图题写在 `%% 图题` 行里，方括号只剩路径与宽度。
    继续要求 alt 非空，只会逼作者把图题塞进方括号，制造"图题与图注混在一格"的老问题。

    **图文件是否存在不在此检查**——那是 `figure_exists` 的职责（文件层唯一权威）：
    它按 paper.md 的实际路径逐一 os.path.exists，任何路径形态（含非规范前缀、绝对
    路径、子目录、点分相对路径）都算数，且挂 writing + submission 两阶段。
    本检查专注**引用写法契约**（规范路径前缀与反向未引用），避免双重口径判断漂移。

    **格式限制也不在此检查**——那是 `figures_naming` 的职责（目录白名单反向：
    不是 png/pdf 即违规，已覆盖目录内全部文件）。本检查曾另有一份"引用里出现
    .jpg/.jpeg 即报错"，与它重叠：规范前缀一旦合规，被引用的图必在 figures_dir 内，
    那条只是目录扫描的子集，同一张图两个 error。指向目录外的图由本检查的**路径
    前缀**分支拦下，格式不必再判一遍。

    命名规范（figures_naming）、表格映射（table_data_closure）分属其他检查。
    """
    cr = CheckResult("图引用契约（路径规范与反向未引用）")
    content = read_file(ctx.paper_md)
    if not content:
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr

    content = mask_comments(content)  # 注释里的图不是引用（否则反向未引用假绿）
    img_pattern = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")

    # ── 1) 路径规范 + 反向（需 figures_dir；存在性归 figure_exists） ──
    figures_dir = ctx.figures_dir
    if not figures_dir.exists():
        cr.add(True, warning=f"{os.path.relpath(figures_dir, ctx.root_dir)}/ 目录不存在（可能还没生成图）")
        return cr

    img_refs = [m.group(2) for m in img_pattern.finditer(content)]
    if not img_refs:
        cr.add(True, detail={"note": "未找到图片引用"})
        return cr

    actual_figs = {f.name for f in figures_dir.rglob("*")
                   if f.is_file() and f.suffix.lower() in (".png", ".pdf")}
    paper_imgs = set()
    # 规范前缀由配置的 figures_dir 相对 write/ 计算（自定义 results_dir 不再被绕过）
    fig_prefix = os.path.relpath(str(figures_dir), str(ctx.write_dir)) + "/"

    for img_ref in img_refs:
        if img_ref.startswith("http"):
            cr.add(True, {"ref": img_ref, "external": True})
            continue
        is_correct = img_ref.startswith(fig_prefix)
        cr.add(is_correct, {"ref": img_ref, "correct": is_correct},
               error=f"图片路径不符合规范: `{img_ref}`（AI 应改为 `{fig_prefix}xxx.png` 或 `.pdf`）" if not is_correct else None,
               severity="major" if not is_correct else None,
               action={"type": "auto", "target": f"paper.md:{img_ref}",
                        "fix": {"old_path": img_ref, "new_prefix": fig_prefix},
                        "instruction": f"将图片路径 `{img_ref}` 改为 `{fig_prefix}<文件名>`"} if not is_correct else None)
        if not is_correct:
            continue
        paper_imgs.add(Path(img_ref).name)

    # 反向检查按 stem 聚类：同源文件（.png/.pdf/.mmd/.svg 等）任一被引即视为该图已用，
    # 避免把"同一张图的另一格式"误报为未引用（如 path_model.pdf 未被引但 path_model.png 已引）
    paper_stems = {Path(p).stem for p in paper_imgs}
    unreferenced = {f for f in actual_figs if Path(f).stem not in paper_stems}
    if unreferenced:
        preview = sorted(unreferenced)[:5]
        suffix = "..." if len(unreferenced) > 5 else ""
        # 反向未引用属告知性（info），AI 可暂不处理——可能是脚本中间产物或暂未使用
        cr.add(True, warning=f"results/figures/ 中有 {len(unreferenced)} 个图未被 paper.md 引用: {', '.join(preview)}{suffix}",
               severity="info",
               action={"type": "confirm", "target": "results/figures/",
                       "priority": "info",
                       "instruction": f"确认这 {len(unreferenced)} 个图是中间产物（可清理）还是遗漏引用（需在正文补充）"})

    return cr

def check_paper_comment_blocks(ctx, ) -> CheckResult:
    """HTML 注释块 `<!-- ... -->`：未闭合报错，行内注释提示。

    注释是正式允许的写法：导出时引擎整块剔除，用来放口径说明、待办、与正文
    对照的内部备注。两条硬规矩由本检查守着：

    1. **必须闭合**——未闭合的注释会把后半篇正文一起吞掉（导出后正文消失），
       而作者只会在拿到 PDF 时才发现；
    2. **不写在行内**——引擎剔除行内注释后会在原处留下空格（实测），
       中英文混排时多一个空格就是排版瑕疵，所以提示改为独占一行。

    注释**内容**不参与任何判定：引用、题注、字数统计都走 `mask_comments`。
    """
    cr = CheckResult("注释块完整性（<!-- -->）")
    content = read_file(ctx.paper_md)
    if not content:
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr

    # 代码块里的 <!-- 是示例文本，不算注释
    body = mask_code_fences(content)

    pos = 0
    while True:
        start = body.find("<!--", pos)
        if start < 0:
            break
        end = body.find("-->", start + 4)
        line = body[:start].count("\n") + 1
        if end < 0:
            cr.add(False, {"line": line, "unclosed": True},
                   error=(f"L{line}: 注释块 `<!--` 未闭合。未闭合的注释会把后半篇正文一起"
                          f"吞掉（导出后正文消失），请补上 `-->`"),
                   severity="major",
                   action={"type": "confirm", "target": f"paper.md:{line}",
                           "instruction": "补上 `-->`，或删除这个 `<!--`"})
            break

        line_start = body.rfind("\n", 0, start) + 1
        line_end = body.find("\n", end)
        line_end = len(body) if line_end < 0 else line_end
        before = body[line_start:start].strip()
        after = body[end + 3:line_end].strip()
        if before or after:
            cr.add(True, {"line": line, "inline": True},
                   warning=(f"L{line}: 注释写在行内。导出时引擎会剔除注释并在原处留下空格，"
                            f"中英混排会多出一个空格；建议把注释独占一行"),
                   severity="minor",
                   action={"type": "confirm", "target": f"paper.md:{line}",
                           "instruction": "把 `<!-- ... -->` 挪到单独一行"})
        pos = end + 3

    if not cr.error_items:
        cr.add(True, detail={"note": "注释块均已闭合"})
    return cr


def check_paper_forbidden_syntax(ctx, ) -> CheckResult:
    """paper.md 中不应出现旧 `:::` 块与 Obsidian wikilink（`%% 样式行` 已合法）。"""
    cr = CheckResult("paper.md 禁用语法（无导出样式行、无 wikilink）")
    content = read_file(ctx.paper_md)
    if not content:
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr
    # 排除围栏代码块：代码示例中的 [[x]] / ::: 是演示文本，非论文正文违规
    content = mask_comments(content)
    content = mask_code_fences(content)

    lines = content.split("\n")
    # `%% 样式行` 自 2026-11-22 起是**源稿的正式写法**（单源：源稿即交付稿）。
    # 旧引擎的 `:::` 块仍要拦——新引擎会直接判错，留着只会让人以为它还有效。
    style_line_hits = [i for i, line in enumerate(lines, 1)
                       if re.match(r"^:::\w*", line.strip())]
    cr.add(len(style_line_hits) == 0,
           {"style_lines": len(style_line_hits), "lines": style_line_hits},
           error=(f"paper.md 中发现 {len(style_line_hits)} 处旧引擎写法（`:::` 块）: "
                  f"L{', '.join(str(x) for x in style_line_hits)}。新引擎不认这种写法，"
                  f"排版请改用 `%% 样式行`") if style_line_hits else None,
           severity="major" if style_line_hits else None,
           action={"type": "confirm", "target": "paper.md",
                   "instruction": "删掉 `:::` 标记，改为普通段落或 `%% 样式行`"} if style_line_hits else None)

    # 图片 wikilink: ![[xxx]]
    image_wikilinks = re.findall(r"!\[\[[^\]]+\]\]", content)
    # 文本 wikilink: [[xxx]]（排除已被图片 wikilink 匹配的部分）
    text_wikilinks = re.findall(r"(?<!!)\[\[[^\]]+\]\]", content)
    total_wikilinks = len(image_wikilinks) + len(text_wikilinks)
    wikilink_lines = [i for i, line in enumerate(lines, 1) if "[[" in line and "]]" in line]
    cr.add(total_wikilinks == 0,
           {"image_wikilinks": len(image_wikilinks), "text_wikilinks": len(text_wikilinks),
            "wikilink_lines": wikilink_lines[:10]},
           error=f"paper.md 中发现 {total_wikilinks} 处 Obsidian wikilink（图片 {len(image_wikilinks)} + 文本 {len(text_wikilinks)}）: 涉及行 L{', '.join(str(x) for x in wikilink_lines[:10])}{'...' if len(wikilink_lines) > 10 else ''}。AI 应改为标准语法：图片→![描述](../results/figures/xxx.png)，文献→@citekey。Obsidian wikilink 会破坏管线，不应为查看方便而保留" if total_wikilinks else None,
           severity="major" if total_wikilinks else None,
           action={"type": "confirm", "target": "paper.md",
                   "instruction": "将 ![[xxx]] 改为 ![描述](../results/figures/xxx.png)（描述需人工确认）；将 [[文献名]] 改为 @citekey（citekey 无法从文献名自动推断，需 AI 查 bib 后人工确认正确 citekey，避免错误引用静默注入）"} if total_wikilinks else None)
    return cr

# ── 符号卫生 helper（check_paper_symbols 专用）──
# 判据只有一条：**不看上下文就能判定是错的**。出现即说明稿源被污染或排版失误，
# 不需要判断意图。明确排除「AI 偏好的合法写法」——em dash、直角引号、列表密度、
# 中英间空格：人都这么写、期刊也这么排，按符号抓只会误伤（2026-11 检索结论：
# 出版方不把任何排版符号作为 AI 判定信号）。

_HR_PATTERN = re.compile(r"^[-*_]{3,}\s*$")


def _strip_frontmatter_block(content: str) -> str:
    """去掉文件开头的 YAML frontmatter，返回正文（无 frontmatter 时原样返回）。

    切分走 lib_common.split_frontmatter（与全系统同一份，容错 BOM / CRLF /
    收尾 `---` 在 EOF）。裸 `content.find("---", 3)` 不行：遇 BOM 时
    `startswith("---")` 不成立 → frontmatter 被当成正文扫（其中的 `---` 边界会被
    报成分隔线）；遇 frontmatter 内含内联 `---`（如 `title: a --- b`）则切在错误位置。
    这里仍只做字符串切分，不进 YAML 解析——符号类检查不需要理解 frontmatter 语义，
    只需不把 frontmatter 的 `---` 边界当成正文分隔线。

    返回的正文从收尾分隔符后的换行算起（split_frontmatter 把那一个换行吞掉，此处补回
    一个 \n）：调用方按此计行号，少一个换行会让报出的 `L<n>` 整体差 1。
    CRLF 文件补 \n 而非 \r\n 不影响结果——调用方都只按 \n 分行。

    已知边界（来自 split_frontmatter 本身的定义，全系统一致）：空 frontmatter
    （`---\n---\n`，分隔符之间没有任何内容）不被识别为 frontmatter，那两个 `---`
    会被报成分隔线。这是该输入在全系统其它消费者处的同口径行为，不在此另开特例。
    """
    _, body = split_frontmatter(content)
    if len(body) == len(content):   # 无 frontmatter（split_frontmatter 原样返回）
        return content
    return "\n" + body


def _horizontal_rule_lines(content: str) -> list[int]:
    """分隔线（--- / *** / ___）行号列表。"""
    body = mask_code_fences(mask_comments(_strip_frontmatter_block(content)))  # 排除代码块内的 --- 示例
    return [i for i, line in enumerate(body.split("\n"), 1)
            if _HR_PATTERN.match(line.strip())]


def _punctuation_mix_lines(content: str) -> list[str]:
    """中英文标点疑似混用的行号列表（`L<n>` 字符串）。

    代码围栏与表格行做结构性排除（确定性高，非词表）。
    """
    body = _strip_frontmatter_block(content)
    cjk = re.compile(r"[一-鿿]")
    issues = []
    in_fence = False
    for i, line in enumerate(body.split("\n"), 1):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        # 表格行以 | 包裹，行尾标点无句子语义，排除
        if stripped.startswith("|") and stripped.endswith("|"):
            continue
        if stripped.startswith("#") or stripped.startswith(">"):
            continue
        if (stripped.endswith(".") if cjk.search(stripped) else stripped.endswith("。")):
            issues.append(f"L{i}")
    return issues


# (key, 说明, 正则, 修复建议) — 每条都是「出现即缺陷」，不做密度阈值。
# (key, 说明, 正则, 修复建议, 是否阻塞)
# 阻塞组 = 外来物：论文里**不该存在**的东西（模型残留、全角字母数字、图形 emoji）。
# 这些没有「用得对不对」的判断余地，出现即 error，挡在导出与审查之前。
# 其余是排版笔误或两可符号：确定性强但只影响观感，一律 warning。
# 装饰符号（dingbats：✓ ★ ⚠ ☑）单列 warning——表格里用 ✓ 表示「有/支持」是
# 人类合法写法，与图形 emoji 一起阻塞会误伤。
_SYMBOL_RULES = (
    ("model_marker", "模型内部标记残留",
     re.compile(r"oaicite|【citation|<\|[^|]*\|>|turn\d+search", re.I),
     "删除模型输出残留标记", True),
    ("invisible", "不可见字符（零宽/不换行空格/BOM）",
     re.compile("[\u200b-\u200f\u2060\ufeff\u00a0]"),
     "删除；词间需要留白时用普通空格", False),
    ("fullwidth_alnum", "全角字母/数字",
     re.compile(r"[Ａ-Ｚａ-ｚ０-９]"),
     "改为半角", True),
    ("emoji", "emoji（图形表情）",
     re.compile(r"[\U0001F000-\U0001FAFF]"),
     "删除；正文不用表情符号", True),
    ("dingbat", "装饰符号（✓ ★ ⚠ 等）",
     re.compile(r"[\u2600-\u27BF]"),
     "正文删除装饰符；表格需打勾时用文字或其他合法写法", False),
    ("cjk_halfwidth_punct", "中文后紧跟半角标点",
     re.compile(r"[\u4e00-\u9fff][,;:?!]"),
     "改为全角 ，；：？！", False),
    ("cjk_dots", "省略号写成英文点号",
     re.compile(r"(?<=[\u4e00-\u9fff])\.{3,}|。{3,}"),
     "改为 ……", False),
)


# ── 标点密度（写作习惯提示，不是正确性判定）──
# 中文基线：文献库 16 篇中文文献全文（13.7 万汉字）+ 1 篇同体裁学位论文（4.3 万汉字），
#   合并 18 万字；各标点中位数 分号 2.2 / 冒号 5.1 / 括号 6.2 / 顿号 12.3（每千字）。
# 英文基线：已发表论文全文 95 万词（取自笔记 `## 全文`）。
# 只用有差距的两种：中文分号、英文破折号。冒号在中英文稿里都与人类持平，不作指标；
# 顿号低于文献中位数；括号在结果章是「（β=…，p<…）」规范写法，按密度报必误伤。
# 阈值取基线约 2 倍（≈文献上四分位）：低于此不报，正常列举不误伤。
_DENSITY: dict[str, dict] = {
    "zh": {"unit": "千字", "min_unit": 500,
           "marks": {"；": ("分号", 4.5)},
           "ref": {"；": 2.3}},
    "en": {"unit": "千词", "min_unit": 800,
           "marks": {"—": ("破折号", 1.5)},
           "ref": {"—": 0.7}},
}


def _density_body(content: str) -> str:
    """去 frontmatter、注释、样式行、代码块与表格行，只留正文段落与标题。"""
    body = mask_code_fences(mask_style_lines(mask_comments(_strip_frontmatter_block(content))))
    keep = []
    for line in body.split("\n"):
        s = line.strip()
        if not s or s.startswith("|"):
            continue
        if s.startswith("```") or s.startswith("~~~"):
            continue
        keep.append(line)
    return "\n".join(keep)


def _punctuation_density(content: str) -> dict | None:
    """超标则返回 {lang, unit, vals, over, ref, hot}，否则 None。

    hot = 该标记密度最高的三个二级节 [(值, 标题, 标记)]，便于定位长并列句。
    """
    body = _density_body(content)
    cjk = len(re.findall(r"[\u4e00-\u9fff]", body))
    if cjk >= _DENSITY["zh"]["min_unit"]:
        lang, denom = "zh", cjk
    else:
        denom = len(re.findall(r"[A-Za-z][A-Za-z'-]*", body))
        if denom < _DENSITY["en"]["min_unit"]:
            return None
        lang = "en"
    cfg = _DENSITY[lang]
    vals = {m: round(body.count(m) / denom * 1000, 1) for m in cfg["marks"]}
    over = {m: v for m, v in vals.items() if v >= cfg["marks"][m][1]}
    if not over:
        return None
    hot = []
    heads = [(m.start(), m.group(1).strip()) for m in re.finditer(r"^##\s+(.+)$", body, re.M)]
    for idx, (pos, title) in enumerate(heads):
        end = heads[idx + 1][0] if idx + 1 < len(heads) else len(body)
        seg = body[pos:end]
        n = (len(re.findall(r"[\u4e00-\u9fff]", seg)) if lang == "zh"
             else len(re.findall(r"[A-Za-z][A-Za-z'-]*", seg)))
        if n < 200:
            continue
        for m in over:
            v = seg.count(m) / n * 1000
            if v >= cfg["marks"][m][1]:
                hot.append((round(v, 1), title, m))
    hot.sort(reverse=True)
    return {"lang": lang, "unit": cfg["unit"], "vals": vals,
            "over": over, "ref": cfg["ref"], "hot": hot[:3]}


def check_paper_symbols(ctx, ) -> CheckResult:
    """paper.md 符号卫生（分隔线 / 模型标记 / 不可见字符 / 全角字母数字 /
    emoji / 装饰符号 / 半角标点 / 省略号 / 行尾标点混合）。

    与 `paper_forbidden_syntax`（会毁导出产物的语法）分界：本项判的是**确定性缺陷**
    ——出现即说明有东西混进了稿源，不需要判断上下文。其中「外来物」（模型残留标记、
    全角字母数字、图形 emoji）论文里不该存在，一律 error 阻塞；其余是排版笔误或
    两可符号（不可见字符、装饰符号 ✓ ★ ⚠、半角标点、英文点号省略号），一律 warning。

    不并入本项：连续空行（纯审美，无缺陷信号）；em dash 密度、直角引号、列表
    密度（人类合法写法，按符号抓必误伤）。
    """
    cr = CheckResult("paper.md 符号卫生（符号与标点）")
    content = read_file(ctx.paper_md)
    if not content:
        cr.add(True, {"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr
    # 注释与 `%%` 样式行是排版指令，不参与符号判定；代码块内的示例符号同理
    masked_no_fence = mask_style_lines(mask_comments(content))
    masked = mask_code_fences(masked_no_fence)

    for key, label, pattern, fix, blocking in _SYMBOL_RULES:
        lines = sorted({masked[:m.start()].count("\n") + 1 for m in pattern.finditer(masked)})
        where = "、".join(f"L{x}" for x in lines[:8])
        msg = f"paper.md 中发现 {len(lines)} 行{label}（{where}）。{fix}"
        action = {"type": "confirm", "target": "paper.md",
                  "instruction": f"{fix}；涉及 {where}"}
        if blocking:
            # ok 是「本题不阻塞」：有命中才 False，无命中必须是 True，
            # 否则干净稿会记成「已检查但未通过」（通过 0/1、没有 error 可读）。
            cr.add(not lines, {key: len(lines), "lines": lines[:5]},
                   error=msg if lines else None,
                   severity="major" if lines else None,
                   action=action if lines else None)
        else:
            cr.add(True, {key: len(lines), "lines": lines[:5]},
                   warning=msg if lines else None,
                   severity="minor" if lines else None,
                   action=action if lines else None)

    # ── 分隔线 ──
    hr_lines = _horizontal_rule_lines(content)
    cr.add(len(hr_lines) == 0, {"hr_count": len(hr_lines), "hr_lines": hr_lines},
           warning=f"paper.md 中发现 {len(hr_lines)} 处分隔线（--- / *** / ___）: L{', '.join(str(x) for x in hr_lines)}。分隔线在学术论文中通常非必要，且紧接段落后会被 Markdown 解析成标题，建议删除" if hr_lines else None,
           severity="minor" if hr_lines else None,
           action={"type": "confirm", "target": "paper.md",
                   "instruction": "删除分隔线行（--- / *** / ___）"} if hr_lines else None)

    # ── 行尾中英标点混合 ──
    punct_lines = _punctuation_mix_lines(masked_no_fence)
    cr.add(len(punct_lines) == 0, {"suspected_lines": punct_lines},
           warning=f"paper.md 中发现可能存在中英文标点混合（{len(punct_lines)} 行，供 AI 现场确认）。中文内容句尾应用 `。` 而非 `.`；英文内容句尾应用 `.` 而非 `。`；代码块/表格/URL 行可能误报，请逐行判断" if punct_lines else None,
           severity="minor" if punct_lines else None,
           action={"type": "confirm", "target": "paper.md",
                   "instruction": "逐行检查疑似标点混合的行，确认后更正：中文句号用 `。`，英文句号用 `.`；代码块/表格/URL 行确认无误则忽略"} if punct_lines else None)

    # ── 标点密度（写作习惯提示，不阻塞）──
    dens = _punctuation_density(content)
    if dens:
        labels = _DENSITY[dens["lang"]]["marks"]
        parts = "、".join(f"{labels[m][0]} {v}/{dens['unit']}（参照文约 {dens['ref'][m]}）"
                          for m, v in dens["over"].items())
        hot = "；".join(f"§{t}（{labels[m][0]} {v}）" for v, t, m in dens["hot"])
        cr.add(True, {"density": dens["vals"], "over": dens["over"],
                      "hot_sections": [(t, m, v) for v, t, m in dens["hot"]]},
               warning=f"paper.md 标点密度偏高（写作习惯提示，不阻塞）：{parts}。"
                       + (f"最密的节：{hot}。" if hot else "")
                       + "多为一句里并列多个分句，可拆成短句或分条列举；确属内容需要可忽略",
               severity="info",
               action={"type": "confirm", "target": "paper.md",
                       "instruction": "检查密度偏高处，把长并列句拆成短句或分条列举；确属内容需要则忽略"})
    else:
        cr.add(True, {"density": "within_baseline"})

    return cr


#: 字面编号引用：`[1]` / `[1,2]` / `[1-3]`（含全角逗号与短横/破折号分隔）。
#: 每个编号要求 **≥ 1**（`[1-9]\d*`）：文献编号从 1 起，`[0, 1]` 这类数学区间
#: 不是引用（词内 `bounded on [0, 1]` 曾因此被误计 1 处）。
#: 只认**纯数字**内容——`[@key]`、`[^1]`（脚注）天然不匹配；`[1](url)`（Markdown
#: 链接）与 `[1]: url`（链接定义）由尾部否定断言排除；`[[1]]`（wikilink）由前置断言排除。
_NUMERIC_CITE_NUM = r"[1-9]\d*"
_NUMERIC_CITE_RE = re.compile(
    rf"(?<!\[)\[({_NUMERIC_CITE_NUM}(?:\s*[,，–—-]\s*{_NUMERIC_CITE_NUM})*)\](?!\s*[(:])")

#: 公式环境：块级 `$$…$$`、`\[…\]`、`\(…\)` 与行内 `$…$`。公式里的 `[1, 2]`
#: 是区间/下标，不是引用；掩码保行号。
_BLOCK_MATH_RE = re.compile(r"\$\$.*?\$\$", re.S)
_BRACKET_MATH_RE = re.compile(r"\\\[.*?\\\]", re.S)
_PAREN_MATH_RE = re.compile(r"\\\(.*?\\\)", re.S)
_INLINE_MATH_RE = re.compile(r"(?<!\\)\$(?!\$)(?:\\.|[^$\n\\])+\$")


def _mask_keep_newlines(text: str) -> str:
    """把文本的每个非换行字符换成 '.'，保留换行与总行号。"""
    return "".join("\n" if c == "\n" else "." for c in text)


def _mask_math(text: str) -> str:
    """公式环境掩码为 '.'（保行号）。

    字面编号引用检测只关心正文叙述里的 `[1]`；公式中的 `$[1,2]$`、`[[1]]` 之类
    是数学记号，先掩掉再扫描可避免误报。只影响“漏报”不影响“误报”。
    """
    for rx in (_BLOCK_MATH_RE, _BRACKET_MATH_RE, _PAREN_MATH_RE, _INLINE_MATH_RE):
        text = rx.sub(lambda m: _mask_keep_newlines(m.group(0)), text)
    return text


def _numeric_citation_hits(content: str) -> tuple[list[tuple[int, str]], bool]:
    """扫描正文中的字面编号引用与 @citekey，返回 ([(行号, 原文), ...], 是否用 @citekey)。

    排除：代码块、HTML 注释、`%%` 样式行、公式环境、参考文献区、Markdown 链接
    （`[1](url)` / `[1]: url`）与 wikilink（`[[1]]`）。行号是 paper.md 的 1-based 行号。
    """
    masked = _mask_math(mask_style_lines(mask_code_fences(mask_comments(content))))
    body, refs_text = split_at_references(masked, paper_reference_titles(content))
    # 参考文献区在 masked 里整块掩掉（保行号），否则书目列表 `[1] Smith…` 会被
    # 当成正文引用——这是本检查最大的误报源。
    if refs_text.strip():
        idx = masked.find(refs_text)
        if idx >= 0:
            masked = masked[:idx] + _mask_keep_newlines(refs_text) + masked[idx + len(refs_text):]
        else:  # 退化：至少用已切除参考文献的正文扫描（行号可能偏移）
            masked = body
    hits: list[tuple[int, str]] = []
    for lineno, line in enumerate(masked.split("\n"), 1):
        for m in _NUMERIC_CITE_RE.finditer(line):
            hits.append((lineno, m.group(0)))
    return hits, bool(PAPER_CITE_PATTERN.search(body))


def check_citation_format(ctx, ) -> CheckResult:
    """paper.md 引用格式规范（多引用合并、括号内空白、源稿引用形态混用）"""
    cr = CheckResult("paper.md 引用格式规范（多引用合并、括号内空白、引用形态）")
    content = read_file(ctx.paper_md)
    if not content:
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr

    lines = mask_code_fences(mask_comments(content)).split("\n") # 排除代码块与注释内的示例
    adj_lines = []
    bracket_ws_lines = []
    for i, line in enumerate(lines, 1):
        if re.search(r"\]\s+\[@", line):
            adj_lines.append(i)
        if re.search(r"\[\s+@[^\]]+\]|\[@[^\]]+\s\]", line):
            bracket_ws_lines.append(i)

    adj_cites = len(adj_lines)
    bracket_ws = len(bracket_ws_lines)
    total = adj_cites + bracket_ws
    detail = {"adjacent_standalone": adj_cites, "adjacent_lines": adj_lines,
              "bracket_whitespace": bracket_ws, "bracket_ws_lines": bracket_ws_lines}
    cr.add(total == 0, detail,
           error=f"paper.md 中发现 {total} 处引用格式问题（相邻单引用 {adj_cites} 处 + 括号内空白 {bracket_ws} 处）。多个引用应合并为 [@key1; @key2] 格式，括号内不应有额外空格" if total else None,
           severity="major" if total else None,
           action={"type": "confirm", "target": "paper.md",
                   "instruction": "合并相邻 [@a] [@b] 为 [@a; @b]，去除括号内多余空格"} if total else None)

    # ── 源稿引用形态混用（诊断性，不阻塞）──
    # 源稿应由 `@citekey` 单一承载，编号 `[1]` 是 CSL 渲染后的结果。同一篇里两种
    # 形态并存，说明有内容是“从成品反向粘贴”回来的——渲染时编号会与 CSL 重新生成的
    # 编号错位。阈值设「≥2 处字面编号 + ≥1 个 @key」：单处 `[1]` 可能只是纯文本
    # 列举（如「三档：A[1]、B[2]」），门槛过低会制造噪音。
    literal_hits, has_citekey = _numeric_citation_hits(content)
    literal_lines = []
    for lineno, _ in literal_hits:
        if lineno not in literal_lines:
            literal_lines.append(lineno)
    mixed = len(literal_hits) >= 2 and has_citekey
    mix_detail = {
        "literal_numeric_citations": len(literal_hits),
        "literal_numeric_lines": literal_lines[:10],
        "has_citekey": has_citekey,
        "mixed_citation_format": mixed,
    }
    if mixed:
        head = ", ".join(f"L{x}" for x in literal_lines[:5])
        if len(literal_lines) > 5:
            head += "..."
        cr.add(True, mix_detail,
               warning=(f"paper.md 引用形态混用：正文同时存在 {len(literal_hits)} 处字面编号引用"
                        f"（{head}）与 @citekey。源稿应统一用 @citekey，编号由 CSL 渲染，"
                        "否则渲染出的编号会与手写编号错位"),
               severity="minor",
               action={"type": "confirm", "target": "paper.md",
                       "instruction": "把手写的 [1] / [1,2] / [1-3] 换成对应的 @citekey 引用，"
                                      "由 CSL 统一渲染编号"})
    else:
        cr.add(True, mix_detail)

    return cr

def check_paper_stat_format(ctx, ) -> CheckResult:
    """paper.md 统计报告格式检查（确定性、零误报部分）

    数值格式的确定性下沉：
    1. p 值不可写为 `p = 0.000` / `p = .000`（APA 要求写 `p < .001` 或精确值）
    2. p 值**无前导 0**（格式标准 §6.2：p 值惯例为 `.05` 而非 `0.05`）
    3. p 值**精确到三位**（`p = .034`；`p = .0001` 四位小数违规）

    设计约束（准确性优先）：只检查 100% 确定的错误，避免误报：
      - 只在 `p` 上下文中匹配（不误伤回归系数/时间戳等其他 0.001 数字）
      - 合法写法放行：`p = .034`、`p < .001`、显著性星号 `* p < .05` 等
      - 代码围栏（``` 块）内不检查
    """
    cr = CheckResult("paper.md 统计报告格式（p 值写法）")
    content = read_file(ctx.paper_md)
    if not content:
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr
    content = mask_comments(content)  # 注释里举反例（如"不要写 p = 0.000"）不是违规

    # p 值后接 = 或 < 的数值表达式。捕获：
    #   1) 带前导 0：p = 0.034 / p < 0.001（英文 APA 惯例无前导 0；中文论文 `P = 0.034`、`P < 0.001` 为常见合法写法，放行）
    #   2) 四位及以上小数：p = .0001 / p = 0.0001（两种语言均违规，精确到三位）
    #   3) 三个零：p = 0.000 / p = .000（两种语言均违规，应写 p < .001）
    # 不匹配合法写法：p = .034（无前导 0 三位）、p < .001、p = .05、p < .01
    # p 前后允许被 $ 包裹（LaTeX 分隔符 $p$ < 0.001）或括号包裹（\(p\)），
    # 避免这类写法被 \b 单词边界漏掉（原正则对 $p$ 不触发边界，导致漏报）。
    # 中文适配：允许「p值」（最常见的中文写法，曾整体漏检）与全角运算符 ＝ ＜。
    zh = paper_lang(ctx) == "zh"
    pattern = re.compile(
        r"(?i)(?:\$|\(|\[)?\bp(?:值)?\*?(?:\$|\)|\])?\s*[=＝<＜]\s*"
        r"((?:0+)?\.\d{2,})"   # 数值：可选前导 0 + 点 + 2 位以上小数
    )

    issues = []
    in_code = False
    for i, line in enumerate(content.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        for m in pattern.finditer(line):
            val = m.group(1)
            # 判定违规类型
            leading_zero = val.startswith("0")
            dec_digits = len(val.split(".")[-1])
            is_zero_p = (val.replace(".", "") == "0" * len(val.replace(".", ""))) if val.replace(".", "") else False
            if is_zero_p:
                issues.append((i, stripped[:80], f"零值 p: {m.group(0)}（应写 p < .001）"))
            elif dec_digits >= 4:
                issues.append((i, stripped[:80], f"超过三位小数: {m.group(0)}"))
            elif leading_zero and not zh:
                issues.append((i, stripped[:80], f"带前导 0: {m.group(0)}"))

    hint = ("（p 值惯例：精确到三位、`0.000` 写 `< .001`" +
            ("；英文 APA 惯例无前导 0，如 `p = .034`、`p < .001`" if not zh else "") + "）")
    cr.add(len(issues) == 0, {"p_format_issues": issues},
           error=(f"paper.md 中发现 {len(issues)} 处 p 值格式不规范: " +
                  "; ".join(f"L{i}: {reason}" for i, _, reason in issues[:5]) +
                  (hint if issues else "")) if issues else None,
           severity="major" if issues else None,
           action={"type": "confirm", "target": "paper.md",
                   "instruction": "修正 p 值写法：精确到三位（`0.0001`→`.0001`）、`0.000` 写 `p < .001`" +
                                  ("；英文论文按 APA 无前导 0（`0.034`→`.034`）" if not zh else "")} if issues else None)
    return cr

def check_template_placeholder(ctx, ) -> CheckResult:
    """检测从模板复制的 placeholder 内容是否已被替换"""
    cr = CheckResult("模板占位符检测（paper.md / research-plan.md 是否仍为模板状态）")

    # paper.md: 检查是否包含模板占位标记。单源后标题写在 `%% 论文标题` 样式行，
    # 旧式 `# 论文标题` 也要认——否则新建项目把占位标题直接导出也无人提示。
    if ctx.paper_md.exists():
        content = read_file(ctx.paper_md)
        if content:
            style_title = " ".join(style_line_values(content, {"论文标题", "Title"})).strip()
            has_placeholder_title = (
                "# 论文标题" in content
                or (style_title in {"论文标题", "Title"})
            )
            cr.add(not has_placeholder_title,
                   {"file": "paper.md", "placeholder_title": has_placeholder_title},
                   error=("paper.md 仍是模板占位标题（`%% 论文标题 论文标题` 或 `# 论文标题`），"
                          "请替换为论文实际标题") if has_placeholder_title else None,
                   severity="major" if has_placeholder_title else None)
        else:
            cr.add(False, {"file": "paper.md", "placeholder_title": True},
                   error="paper.md 为空，请从模板填写论文内容", severity="major")
    else:
        cr.add(True, {"file": "paper.md", "placeholder_title": False})

    # research-plan.md: 检查是否包含 HTML 注释（模板指引标记）
    if ctx.research_plan.exists():
        content = read_file(ctx.research_plan)
        if content:
            has_comments = "<!--" in content
            cr.add(not has_comments,
                   {"file": "research-plan.md", "has_comment_placeholder": has_comments},
                   error="research-plan.md 仍包含模板 HTML 注释（<!-- ... -->），请按 research-plan.md 填写实际内容" if has_comments else None,
                   severity="major" if has_comments else None)
        else:
            cr.add(False, {"file": "research-plan.md", "has_comment_placeholder": True},
                   error="research-plan.md 为空，请按 research-plan.md 填写", severity="major")
    else:
        cr.add(True, {"file": "research-plan.md", "has_comment_placeholder": False})

    return cr
