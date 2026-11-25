# PaperGate — writing 检查：正文核心底线（frontmatter/标题层级/注释/语法/图/引用格式/占位符）
import os
import re
from pathlib import Path

from check_shared import CheckResult, read_paper
from lib_common import (
    PAPER_CITE_PATTERN,
    load_frontmatter,
    mask_comments,
    mask_style_lines,
    paper_reference_titles,
    read_file,
    split_at_references,
    split_frontmatter,
    style_line_values,
)

from ._common import mask_code_fences, paper_lang


def check_paper_md_frontmatter(ctx, ) -> CheckResult:
    """paper.md 是否存在且有必需的 frontmatter（含 title 字段）"""
    cr = CheckResult("paper.md frontmatter（title + bibliography）")
    if not ctx.paper_md.exists():
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr

    content = read_paper(ctx)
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

    content = read_paper(ctx)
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

    content = read_paper(ctx)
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
    content = read_paper(ctx)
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
    content = read_paper(ctx)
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
    content = read_paper(ctx)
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
    content = read_paper(ctx)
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

def check_template_placeholder(ctx, ) -> CheckResult:
    """检测从模板复制的 placeholder 内容是否已被替换"""
    cr = CheckResult("模板占位符检测（paper.md / research-plan.md 是否仍为模板状态）")

    # paper.md: 检查是否包含模板占位标记。单源后标题写在 `%% 论文标题` 样式行，
    # 旧式 `# 论文标题` 也要认——否则新建项目把占位标题直接导出也无人提示。
    if ctx.paper_md.exists():
        content = read_paper(ctx)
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
