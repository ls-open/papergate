"""检查正确性测试 —— 写作期（check_writing 模块）逐检查 GOOD/BAD 对。

每个目标检查给一对（或一组）用例，断言 error_items 空(GOOD)/非空含特征文案(BAD)。
原先散落在 round2/3/5/6/7/8/9/10/11/13 与 test_checks_correctness_more.py 的写作期检查
在此集中，已去重（例如 paper_symbols / title_hierarchy /
forbidden_syntax / citation_format 曾跨多个 round 重复）。
"""
import pytest
import json
import unittest
from pathlib import Path

_PAPERGATE = Path(__file__).resolve().parent.parent
import check # noqa: E402

from _support import copy_fixture as _copy_fixture, ctx_for as _ctx_for, write_paper as _write_paper  # noqa: E402

pytestmark = pytest.mark.stage_writing

def _copy_fixture_zh(doc_kind=None):
    """复制 fixture 并把项目语言改为中文（primary_language=zh，须落在 [project] 段）。

    doc_kind 非空时追加 `[document] kind = <doc_kind>`：文体档位驱动字数默认档
    与引用基准，默认缺省即 journal（与真实项目一致）。
    """
    tmp = _copy_fixture()
    cfg = tmp / ".papergate_config"
    text = cfg.read_text(encoding="utf-8")
    assert "[project]" in text, "fixture 配置缺少 [project] 段"
    text = text.replace("[project]", "[project]\nprimary_language = zh", 1)
    if doc_kind:
        text += f"\n[document]\nkind = {doc_kind}\n"
    cfg.write_text(text, encoding="utf-8")
    return tmp

# 通用 GOOD 基线：真实标题、普通段落、单空行分隔、英文引用
_PAPER_GOOD = """# Sample Paper

## Introduction

Recent work shows strong results in natural language processing [@Smith2020].

## Method

We propose a unified framework for document understanding.

## References
"""

# 模板标题未替换
_PAPER_TEMPLATE_TITLE = """# 论文标题

## Introduction

Recent work shows strong results [@Smith2020].

## References
"""

# 含 Pandoc ::: 块与 Obsidian wikilink
_PAPER_FORBIDDEN = """# Sample Paper

## Introduction

::: {.columns}
Recent work shows strong results [@Smith2020].
:::

See also [[Smith2020]] for related discussion.

## References
"""

# 正文含分隔线 ---
_PAPER_HR = """# Sample Paper

## Introduction

Recent work shows strong results [@Smith2020].

---

## Method

We propose a unified framework.

## References
"""

# 中文句尾用英文句号 → 标点混合
_PAPER_PUNCT_BAD = """# Sample Paper

## Introduction

这是一段中文测试句子. 英文句尾应为 period.

## References
"""

# 标题层级：首个 # 是 2 级（缺 1 级）
_PAPER_HIER_BAD = """## 1. Introduction

Recent work shows strong results [@Smith2020].

## 2. Method

We propose a unified framework.

## References
"""

# 相邻单引用未合并
_PAPER_CITE_BAD = """# Sample Paper

## Introduction

Recent work shows strong results [@Smith2020] [@Jones2021].

## References
"""

class TestPaperTitleHierarchy(unittest.TestCase):
    def test_good_hierarchy(self):
        tmp = _copy_fixture()
        # 1 级起、层级连续、编号深度匹配（# 数量 == 编号深度）
        _write_paper(tmp, "# 1. Introduction\n\n正文。\n\n## 2.1 Method\n\n正文。\n\n## References\n")
        cr = check.check_paper_title_hierarchy(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"标题层级规范不应报错: {cr.error_items}")

    def test_bad_first_heading_not_level1(self):
        tmp = _copy_fixture()
        _write_paper(tmp, _PAPER_HIER_BAD)
        cr = check.check_paper_title_hierarchy(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "首个 # 标题非 1 级必须报错")
        self.assertTrue(any("1 级" in e["message"] for e in cr.error_items))

    def test_bad_missing_dot_after_number(self):
        tmp = _copy_fixture()
        # 编号标题缺句点（# 1 Introduction）—— 标准要求 # 1. Introduction
        _write_paper(tmp, "# 1 Introduction\n\n正文。\n\n# 2. Method\n")
        cr = check.check_paper_title_hierarchy(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "编号标题缺少句点必须报错")
        self.assertTrue(any("句点" in e["message"] for e in cr.error_items),
                        f"应提示补句点: {cr.error_items}")

    def test_good_unnumbered_headings_ok(self):
        tmp = _copy_fixture()
        # 无编号标题（# Abstract / ## References）不受编号格式约束
        _write_paper(tmp, "# Abstract\n\n摘要。\n\n# 1. Introduction\n\n正文。\n")
        cr = check.check_paper_title_hierarchy(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"无编号标题不应被编号格式检查误伤: {cr.error_items}")

    def test_comment_before_first_heading_not_bare_text(self):
        # 注释经 mask_comments 变成点线（保行号）；不能把模板写作提示当成裸文本标题，
        # 否则新建项目第一次自检就报假错。
        tmp = _copy_fixture()
        _write_paper(tmp, "---\nbibliography: references.bib\n---\n\n"
                          "<!-- 写作提示：替换下面的占位 -->\n\n"
                          "%% 论文标题 Sample Title\n\n# 1. Introduction\n\n正文。\n")
        cr = check.check_paper_title_hierarchy(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"注释不应被当成裸文本: {cr.error_items}")

    def test_zh_heading_without_dot_allowed(self):
        # 中文论文（GB 风格 `# 1 引言`）不强制编号后句点
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 1 引言\n\n正文。\n\n# 2 文献综述\n\n正文。\n")
        cr = check.check_paper_title_hierarchy(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"中文编号标题无句点不应报错: {cr.error_items}")

class TestCommentBlocks(unittest.TestCase):
    """注释块：必须闭合、不写行内；内容本身不参与任何判定。"""

    def test_closed_block_passes(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 1. Intro\n\n<!-- 内部说明：这句话不导出 -->\n\n正文。\n")
        cr = check.check_paper_comment_blocks(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], cr.error_items)
        self.assertEqual(cr.warning_items, [], cr.warning_items)

    def test_unclosed_comment_is_error(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 1. Intro\n\n<!-- 忘了收尾\n\n后面这些正文会被一起吞掉。\n")
        cr = check.check_paper_comment_blocks(_ctx_for(tmp))
        self.assertTrue(any("未闭合" in e["message"] for e in cr.error_items), cr.error_items)

    def test_inline_comment_warns(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 1. Intro\n\n正文 <!-- 旁注 --> 继续。\n")
        cr = check.check_paper_comment_blocks(_ctx_for(tmp))
        self.assertTrue(any("行内" in w["message"] for w in cr.warning_items), cr.warning_items)

    def test_marker_inside_code_fence_is_ignored(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 1. Intro\n\n```\n<!-- 示例 -->\n```\n")
        cr = check.check_paper_comment_blocks(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], cr.error_items)


class TestMaskComments(unittest.TestCase):
    """掩码必须保行号——所有报错都按行号定位。"""

    def test_line_count_preserved(self):
        from lib_common import mask_comments
        src = "a\n<!-- 多行\n注释 -->\nb\n"
        masked = mask_comments(src)
        self.assertEqual(masked.count("\n"), src.count("\n"))
        self.assertNotIn("注释", masked)
        self.assertIn("b", masked)

    def test_unclosed_masks_to_end(self):
        from lib_common import mask_comments
        masked = mask_comments("a\n<!-- 未闭合\nb\nc\n")
        self.assertNotIn("b", masked)
        self.assertNotIn("c", masked)

    def test_citekey_in_comment_is_masked(self):
        from lib_common import mask_comments
        self.assertNotIn("@smith_2020", mask_comments("正文 <!-- @smith_2020 --> 续\n"))

    def test_marker_inside_fence_does_not_swallow_rest(self):
        """围栏里的未闭合 `<!--` 是示例文本，不能让它把后面的正文全掩掉。"""
        from lib_common import mask_comments
        src = "```\n<!-- 示例\n```\n后面的正文要保留\n"
        masked = mask_comments(src)
        self.assertIn("后面的正文要保留", masked)

    def test_fence_marker_inside_comment_does_not_switch_state(self):
        """注释里写三个反引号，不能把注释后面的正文当成代码块。"""
        from lib_common import mask_comments
        src = "<!--\n```\n-->\n正文保留\n"
        self.assertIn("正文保留", mask_comments(src))

    def test_blank_lines_inside_comment_are_neutralised(self):
        """注释里的空行若不中和，连续空行检测会命中一段看不见的空隙。"""
        from lib_common import mask_comments
        masked = mask_comments("<!--\n\n\n-->\n")
        self.assertNotIn("\n\n\n", masked)
        self.assertEqual(masked.count("\n"), 4)


class TestPaperForbiddenSyntax(unittest.TestCase):
    def test_good_no_forbidden_syntax(self):
        tmp = _copy_fixture()
        _write_paper(tmp, _PAPER_GOOD)
        cr = check.check_paper_forbidden_syntax(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"paper.md 无 ::: / 无 wikilink 不应报错: {cr.error_items}")

    def test_bad_pandoc_block_fails(self):
        tmp = _copy_fixture()
        _write_paper(tmp, _PAPER_FORBIDDEN)
        cr = check.check_paper_forbidden_syntax(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "paper.md 含 ::: 块必须报错")
        self.assertTrue(any(":::" in e["message"] or "导出辅助语法" in e["message"]
                            for e in cr.error_items))

    def test_style_line_in_source_is_allowed(self):
        """`%% 样式行` 自单源改造起是源稿的正式写法，不再报错。"""
        tmp = _copy_fixture()
        _write_paper(tmp, _PAPER_GOOD + "\n%% 论文标题 混进源稿的标题\n")
        cr = check.check_paper_forbidden_syntax(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], cr.error_items)

    def test_old_triple_colon_block_still_fails(self):
        """旧引擎的 `:::` 写法仍要拦——新引擎会直接判错。"""
        tmp = _copy_fixture()
        _write_paper(tmp, _PAPER_GOOD + "\n::: {.callout}\n示例\n:::\n")
        cr = check.check_paper_forbidden_syntax(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "paper.md 含 `:::` 块必须报错")

    def test_bad_wikilink_fails(self):
        tmp = _copy_fixture()
        _write_paper(tmp, _PAPER_FORBIDDEN)
        cr = check.check_paper_forbidden_syntax(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "paper.md 含 Obsidian wikilink 必须报错")
        self.assertTrue(any("wikilink" in e["message"] for e in cr.error_items))

class TestCitationFormat(unittest.TestCase):
    def test_good_merged_citation_passes(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# Sample Paper\n\n## Introduction\n\n已有研究 [@Smith2020; @Jones2021] 表明。\n\n## References\n")
        cr = check.check_citation_format(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"合并引用格式正确不应报错: {cr.error_items}")

    def test_bad_adjacent_standalone_fails(self):
        tmp = _copy_fixture()
        _write_paper(tmp, _PAPER_CITE_BAD)
        cr = check.check_citation_format(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "相邻单引用未合并必须报错")
        self.assertTrue(any("引用格式" in e["message"] for e in cr.error_items))
        self.assertTrue(all(e["severity"] == "major" for e in cr.error_items), "引用格式检查 severity 应为 major（硬规，仍阻塞）")

    def test_mixed_literal_numeric_and_citekey_warns(self):
        """同一篇稿件 `@citekey` 与字面编号 `[1]` 并存 → warning（不是 error）。"""
        tmp = _copy_fixture()
        _write_paper(tmp, (
            "# Sample Paper\n\n## Introduction\n\n"
            "Recent work [@Smith2020] shows results. Prior work [1] and [2] agree.\n\n"
            "## References\n"))
        cr = check.check_citation_format(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"混用应为 warning 而非 error: {cr.error_items}")
        self.assertTrue(any("引用形态混用" in w["message"] for w in cr.warning_items),
                        f"混用应报引用形态 warning: {cr.warning_items}")
        self.assertTrue(all(w["severity"] == "minor" for w in cr.warning_items))

    def test_only_citekey_does_not_warn(self):
        tmp = _copy_fixture()
        _write_paper(tmp, (
            "# Sample Paper\n\n## Introduction\n\n"
            "Recent work [@Smith2020; @Jones2021] shows results.\n\n"
            "## References\n"))
        cr = check.check_citation_format(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"只用 @citekey 不应告警: {cr.warning_items}")

    def test_only_literal_numeric_without_citekey_does_not_warn(self):
        """只有字面编号、没有 @citekey（如纯文本列举）不告警——本项只诊断“混用”。"""
        tmp = _copy_fixture()
        _write_paper(tmp, (
            "# Sample Paper\n\n## Introduction\n\n"
            "三档方案：A[1]、B[2]，各有优劣。\n\n"
            "## References\n"))
        cr = check.check_citation_format(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"无 @citekey 时不应告警: {cr.warning_items}")

    def test_markdown_links_do_not_count_as_literal_citations(self):
        """`[1](url)` 是 Markdown 链接，不是编号引用，不得触发混用告警。"""
        tmp = _copy_fixture()
        _write_paper(tmp, (
            "# Sample Paper\n\n## Introduction\n\n"
            "See [1](https://example.com/a) and [2](https://example.com/b); "
            "related work [@Smith2020] agrees.\n\n"
            "## References\n"))
        cr = check.check_citation_format(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"Markdown 链接不应误报: {cr.warning_items}")

    def test_math_interval_with_zero_is_not_literal_citation(self):
        """`bounded on [0, 1]` 是数学区间，编号从 1 起，含 0 的括号不算引用。

        回归：曾把 `[0, 1]` 计为 1 处字面编号引用（小论文 L227）。
        """
        tmp = _copy_fixture()
        _write_paper(tmp, (
            "# Sample Paper\n\n## Introduction\n\n"
            "The loss is bounded on [0, 1], as shown by [@Smith2020].\n\n"
            "## References\n"))
        cr = check.check_citation_format(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"数学区间 [0, 1] 不应告警: {cr.warning_items}")
        mix_detail = next(d for d in cr.details if "literal_numeric_citations" in d)
        self.assertEqual(mix_detail["literal_numeric_citations"], 0,
                         f"[0, 1] 不应计入字面编号引用: {mix_detail}")

    def test_literal_citation_with_comma_space_still_counted(self):
        """`[1, 2]`（逗号后带空格）仍是合法字面引用形态，不能被区间排除误伤。"""
        tmp = _copy_fixture()
        _write_paper(tmp, (
            "# Sample Paper\n\n## Introduction\n\n"
            "Prior studies [1, 2] and [3, 4] agree, while [@Smith2020] disagrees.\n\n"
            "## References\n"))
        cr = check.check_citation_format(_ctx_for(tmp))
        mix_detail = next(d for d in cr.details if "literal_numeric_citations" in d)
        self.assertEqual(mix_detail["literal_numeric_citations"], 2,
                         f"[1, 2] 与 [3, 4] 应各计 1 处字面引用: {mix_detail}")
        self.assertTrue(cr.warning_items, "带空格的字面引用与 @key 混用应告警")

class TestTemplatePlaceholder(unittest.TestCase):
    def test_good_no_placeholder_title(self):
        tmp = _copy_fixture()
        _write_paper(tmp, _PAPER_GOOD)
        cr = check.check_template_placeholder(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"paper.md 已是真实标题不应报错: {cr.error_items}")

    def test_bad_template_title_detected(self):
        tmp = _copy_fixture()
        _write_paper(tmp, _PAPER_TEMPLATE_TITLE)
        cr = check.check_template_placeholder(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "应检出模板标题 `# 论文标题`")
        self.assertTrue(any("论文标题" in e["message"] for e in cr.error_items))

class TestPaperMdFrontmatter(unittest.TestCase):
    _PAPER_GOOD_FM = """---
title: "Sample Paper"
bibliography: references.bib
link-citations: true
reference-section-title: References
---

## Introduction

Recent work shows strong results [@Smith2020].

## Method

We propose a unified framework.

## References
"""
    _PAPER_BAD_FM = """# Sample Paper

## Introduction

Recent work shows strong results [@Smith2020].

## Method

We propose a unified framework.
"""

    def test_good_valid_frontmatter_passes(self):
        tmp = _copy_fixture()
        _write_paper(tmp, self._PAPER_GOOD_FM)
        cr = check.check_paper_md_frontmatter(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"frontmatter 字段齐全不应报错: {cr.error_items}")

    def test_bad_missing_frontmatter_fails(self):
        tmp = _copy_fixture()
        _write_paper(tmp, self._PAPER_BAD_FM)
        cr = check.check_paper_md_frontmatter(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "缺少 YAML frontmatter 必须报错")
        self.assertTrue(any("frontmatter" in e["message"] for e in cr.error_items))

    def test_bad_bibliography_points_to_missing_file(self):
        # bibliography 指向不存在的文件 → 报错（导出引用会断裂）
        tmp = _copy_fixture()
        _write_paper(tmp, """---
title: "Sample Paper"
bibliography: refs_typo.bib
link-citations: true
reference-section-title: References
---

## Introduction

Recent work [@Smith2020].
""")
        cr = check.check_paper_md_frontmatter(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "bibliography 指向不存在文件必须报错")
        self.assertTrue(any("bibliography" in e["message"] and "不存在" in e["message"] for e in cr.error_items))

    def test_link_citations_not_gated(self):
        """link-citations 是 Quarto 时代字段：写了 false 也不该报错。

        md-to-word 不读这个字段，拿它设门禁只会制造虚假动作——改完导出行为不变。
        """
        tmp = _copy_fixture()
        _write_paper(tmp, """---
title: "Sample Paper"
bibliography: references.bib
link-citations: false
reference-section-title: References
---

## Introduction

Recent work [@Smith2020].
""")
        cr = check.check_paper_md_frontmatter(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], "link-citations 不是引擎字段，不该设门禁")

    def test_quarto_era_fields_no_longer_required(self):
        """link-citations / reference-section-title 是 Quarto 时代字段，不再强制。

        md-to-word 只认 bibliography 与 csl；参考文献标题改由 `%% 参考文献标题` 承担。
        """
        fm = """---
title: "Sample Paper"
bibliography: references.bib
---

## Introduction

Recent work [@Smith2020].
"""
        tmp = _copy_fixture()
        _write_paper(tmp, fm)
        cr = check.check_paper_md_frontmatter(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], cr.error_items)



class TestPaperImageFiles(unittest.TestCase):
    _PAPER_IMG_GOOD = "# Sample Paper\n\n## Introduction\n\n![框架图](../results/figures/fig1.png)\n\n## References\n"
    _PAPER_IMG_BAD_MISSING = "# Sample Paper\n\n## Introduction\n\n![框架图](../results/figures/fig2.png)\n\n## References\n"
    _PAPER_IMG_BAD_PATH = "# Sample Paper\n\n## Introduction\n\n![架构图](fig1_architecture.png)\n\n## References\n"

    def test_good_correct_path_and_exists(self):
        tmp = _copy_fixture()
        figs = tmp / "results" / "figures"
        figs.mkdir(parents=True, exist_ok=True)
        (figs / "fig1.png").write_text("fake", encoding="utf-8")
        _write_paper(tmp, self._PAPER_IMG_GOOD)
        cr = check.check_paper_image_files(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"路径规范且引用存在的图不应报错: {cr.error_items}")

    def test_bad_wrong_path_fails(self):
        # 图引用未指向 ../results/figures/ → 必须报路径规范 error
        tmp = _copy_fixture()
        figs = tmp / "results" / "figures"
        figs.mkdir(parents=True, exist_ok=True)
        (figs / "fig1_architecture.png").write_text("fake", encoding="utf-8")
        _write_paper(tmp, self._PAPER_IMG_BAD_PATH)
        cr = check.check_paper_image_files(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "图片路径未指向 ../results/figures/ 必须报错")
        self.assertTrue(any("图片路径不符合规范" in e["message"] for e in cr.error_items))

    def test_bad_referenced_image_missing(self):
        # 路径规范但文件不存在 → 存在性 error 由**文件层唯一权威** figure_exists 报出
        # （该判定曾在本检查里重复实现一份，口径与 severity 都不同，已收敛为一条）
        tmp = _copy_fixture()
        figs = tmp / "results" / "figures"
        figs.mkdir(parents=True, exist_ok=True)
        (figs / "fig1.png").write_text("fake", encoding="utf-8")
        _write_paper(tmp, self._PAPER_IMG_BAD_MISSING)
        ctx = _ctx_for(tmp)
        cr = check.check_figure_exists(ctx)
        self.assertTrue(cr.error_items, "引用不存在的图必须报错")
        self.assertTrue(any("fig2.png" in e["message"] for e in cr.error_items))
        # 契约层不再重复报存在性（同一缺失图只报一条，避免两个 severity 打架）
        self.assertEqual(check.check_paper_image_files(ctx).error_items, [])

class TestPaperImageFormat(unittest.TestCase):
    def test_good_png_pdf_pass(self):
        tmp = _copy_fixture()
        figs = tmp / "results" / "figures"
        figs.mkdir(parents=True, exist_ok=True)
        (figs / "fig1.png").write_text("fake", encoding="utf-8")
        (figs / "fig2.pdf").write_text("fake", encoding="utf-8")
        _write_paper(tmp, "# Sample\n\n![图1](../results/figures/fig1.png)\n\n![图2](../results/figures/fig2.pdf)\n")
        cr = check.check_paper_image_files(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"PNG/PDF 引用不应报错: {cr.error_items}")

    def test_format_not_judged_here(self):
        """格式不归本检查——目录白名单（figures_naming）已覆盖，本层判会重叠报两次。

        还原护栏：加回"引用里出现 .jpg/.jpeg 即报错"时本用例失败（同一张图两个 error）。
        """
        tmp = _copy_fixture()
        for name in ("fig1.jpg", "fig1.JPEG"):
            (tmp / "results" / "figures" / name).write_text("", encoding="utf-8")
        _write_paper(tmp, "# Sample\n\n![图1](../results/figures/fig1.jpg)\n"
                          "\n![图2](../results/figures/fig1.JPEG)\n")
        cr = check.check_paper_image_files(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [],
                         f"格式判断归 figures_naming，本层不该报: {[e['message'] for e in cr.error_items]}")

    def test_ref_outside_figures_dir_still_caught_by_path_branch(self):
        """目录外的图不再由格式分支兜底，必须仍被**路径前缀**分支拦下（否则漏网）。"""
        tmp = _copy_fixture()
        (tmp / "data" / "scan.jpg").write_text("", encoding="utf-8")
        _write_paper(tmp, "# Sample\n\n![图1](../data/scan.jpg)\n")
        cr = check.check_paper_image_files(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "目录外引用必须被路径规范拦下")
        self.assertTrue(any("路径不符合规范" in e["message"] for e in cr.error_items))

    def test_no_image_refs_ok(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# Sample\n\n正文无图。\n")
        cr = check.check_paper_image_files(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], "无图片引用不应报错")

class TestPaperReferencesHeading(unittest.TestCase):
    # 该检查为 error 级（正文手写 ## References 会导出双标题、docx 损坏），断言 error_items
    def test_good_no_manual_references_heading(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# Title\n\n## Introduction\n\n正文引用 [@Smith2020]。\n")
        cr = check.check_paper_references_heading(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"无手动 References 标题不应报错: {cr.error_items}")
        self.assertEqual(cr.ok, cr.total)

    def test_bad_paper_manual_references_heading_errors(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# Title\n\n## Introduction\n\n正文引用 [@Smith2020]。\n\n## References\n")
        cr = check.check_paper_references_heading(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "正文手写 ## References 必须报错（会导出双标题、docx 损坏）")
        self.assertTrue(any("References" in e["message"] for e in cr.error_items))

    def test_bad_chinese_manual_references_heading_errors(self):
        """正文手写 `# 参考文献` 同样必须报错（默认标题集合含中文）。

        回归：默认只返回 ("References",)，中文标题假通过，导出后双标题。
        """
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 1 引言\n\n正文引用 [@Smith2020]。\n\n# 参考文献\n")
        cr = check.check_paper_references_heading(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "正文手写 # 参考文献 必须报错（会导出双标题）")
        self.assertTrue(any(d.get("issue") == "body_has_references_heading"
                            for d in cr.details),
                        f"应由 References 标题分支命中: {cr.details}")

# ── P1 补充：写作期其余检查（含写作期 warning 级） ──

_PAPER_ABSTRACT_GOOD = """---
title: "Sample Paper"
abstract: |
  This study proposes a unified framework for document understanding.
  The approach improves robustness across domains.
---

# 1. Introduction

We propose a unified framework for document understanding [@Smith2020].

## References
"""

_PAPER_TABLE = """# 1. Introduction

As shown in Table 1, the method works well.

| Metric | Value |
|--------|-------|
| A | 1 |
| B | 2 |

**Table 1.** Summary of results.

## References
"""

_PAPER_TABLE_BAD = """# 1. Introduction

See Table 2 for the missing definition.

## References
"""

class TestPaperImageAltContract(unittest.TestCase):
    """alt 非空契约已于 2026-11-22 删除：图题归 `%% 图题` 行，方括号只放路径与宽度。"""

    def _run(self, tmp, md_img: str):
        import shutil as _sh
        figs = tmp / "results" / "figures"
        _sh.rmtree(figs, ignore_errors=True)
        figs.mkdir(parents=True, exist_ok=True)
        (figs / "fig1.png").write_text("fake", encoding="utf-8")
        _write_paper(tmp, f"# 1. Introduction\n\n{md_img}\n\n## References\n")
        return check.check_paper_image_files(_ctx_for(tmp))

    def test_alt_present_passes(self):
        tmp = _copy_fixture()
        cr = self._run(tmp, "![图 1](../results/figures/fig1.png)")
        self.assertEqual(cr.warning_items, [], f"规范路径不应告警: {cr.warning_items}")

    def test_empty_alt_is_accepted(self):
        """空方括号是**推荐**写法（图题在 `%% 图题` 行），不能反过来报错。"""
        tmp = _copy_fixture()
        cr = self._run(tmp, "![](../results/figures/fig1.png){width=12cm}")
        self.assertEqual(cr.warning_items, [], f"空 alt 不应告警: {cr.warning_items}")
        self.assertEqual(cr.error_items, [], cr.error_items)

class TestTableReferences(unittest.TestCase):
    def test_good_table_def_and_cite(self):
        tmp = _copy_fixture()
        _write_paper(tmp, _PAPER_TABLE)
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"表定义与引用闭环不应告警: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_bad_cited_without_def_warns(self):
        tmp = _copy_fixture()
        _write_paper(tmp, _PAPER_TABLE_BAD)
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertTrue(cr.warning_items, "写作期引用未定义表应告警")
        self.assertTrue(any("Table 2" in w["message"] for w in cr.warning_items))

    def test_zh_table_def_and_cite(self):
        # 中文论文：`**表 1.` 定义 + "表 1" 引用应闭环（zh 同时认"表"与"Table"）
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 1 引言\n\n如表 1 所示。\n\n**表 1.** 描述统计\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"中文表定义与引用闭环不应告警: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_zh_table_cited_without_def_warns(self):
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 1 引言\n\n如表 2 所示。\n\n**表 1.** 描述统计\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertTrue(cr.warning_items, "中文论文引用未定义表应告警")
        self.assertTrue(any("表 2" in w["message"] for w in cr.warning_items))

    def test_zh_style_line_caption_accepted(self):
        """单源题注写 `%% 表格题注`：算定义，且样式行本身不算正文引用。"""
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 3 研究设计\n\n如表 3-1 所示。\n\n"
                         "%% 表格题注 表 3-1 研究假设汇总\n\n"
                         "| 假设 | 内容 |\n|:--|:--|\n| H1 | x |\n\n"
                         "%% 表注 注：N=100。\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"样式行题注应算定义: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_good_zh_chapter_table_def_and_cite(self):
        # 章式编号：无表的章（1/2）不告警，有表的章内连续且引用闭环 → 零告警
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 3 研究设计\n\n如表 3-1 所示。\n\n**表 3-1.** 研究假设汇总\n\n"
                         "# 4 实证分析\n\n如表 4-1 与表 4-2 所示。\n\n"
                         "**表 4-1.** 描述统计\n\n**表 4-2.** 相关矩阵\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"章式编号闭环且无表章不告警: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_good_dot_chapter_table_def_and_cite(self):
        # 点号章式编号：支持点号表编号（如 表 3.1、Table 4.2）闭环
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 3 研究设计\n\n如表 3.1 所示。\n\n**表 3.1** 研究假设汇总\n\n"
                         "# 4 实证分析\n\n如表 4.1 与表 4.2 所示。\n\n"
                         "**表 4.1** 描述统计\n\n**表 4.2** 相关矩阵\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"点号章式编号闭环不应告警: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_plain_numbering_out_of_order_warns(self):
        # 平铺编号（小论文写法 Table 1/2/3，无章号）同样须按出现顺序——
        # 两种编号风格都要支持（大论文用章式 X-Y，小论文用平铺 N）。
        tmp = _copy_fixture()
        _write_paper(tmp, "# Results\n\nAs shown in Table 2 and Table 1.\n\n"
                         "**Table 2.** Correlation\n\n**Table 1.** Descriptives\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertTrue(any("出现顺序" in w["message"] for w in cr.warning_items),
                        f"平铺编号倒序应告警: {cr.warning_items}")

    def test_zh_chapter_table_out_of_order_warns(self):
        # 回归护栏：编号集合完整（{1,2} 无缺号）但**出现顺序倒置** → 必须告警。
        # 旧实现只比 sorted 集合，{1..9} 齐全即放行，漏掉了倒序。
        tmp = _copy_fixture_zh()
        # 故意用论文真实写法（`**表4-2 标题**`，无空格无句点），锁住该格式的解析
        _write_paper(tmp, "# 4 实证分析\n\n如表4-1 与表4-2 所示。\n\n"
                         "**表4-2 相关矩阵**\n\n**表4-1 描述统计**\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertTrue(any("出现顺序" in w["message"] for w in cr.warning_items),
                        f"编号倒序应告警: {cr.warning_items}")

    def test_zh_chapter_table_in_order_ok(self):
        # 反向护栏：顺序正确时不得因新增的顺序校验产生噪音
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 实证分析\n\n如表4-1 与表4-2 所示。\n\n"
                         "**表4-1 描述统计**\n\n**表4-2 相关矩阵**\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"顺序正确不应告警: {cr.warning_items}")

    def test_bad_zh_chapter_gap_warns(self):
        # 有表的章内跳号 → warning；无表的章不误报
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 实证分析\n\n**表 4-1.** 描述统计\n\n**表 4-3.** 相关矩阵\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertTrue(any("表 4-2 被跳过" in w["message"] for w in cr.warning_items),
                        f"章内跳号应告警: {cr.warning_items}")
        self.assertFalse(any("表 1 被跳过" in w["message"] or "表 2 被跳过" in w["message"]
                             for w in cr.warning_items),
                         f"无表的章不应告警: {cr.warning_items}")

    def test_bad_zh_chapter_mixed_style_warns(self):
        # 章式与平铺定义混用 → 风格提示
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 实证分析\n\n**表 4-1.** 描述统计\n\n**表 5.** 平铺定义\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertTrue(any("混用" in w["message"] for w in cr.warning_items),
                        f"风格混用应告警: {cr.warning_items}")

    def test_submission_stage_gap_errors(self):
        # 投稿期：平铺编号跳号 → error 硬门禁（docstring 声称「投稿期 error 阻塞」的行为锁）
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 实证分析\n\n如表 4-1 与表 4-3 所示。\n\n"
                         "**表 4-1.** 描述统计\n\n**表 4-3.** 相关矩阵\n\n## References\n")
        ctx = _ctx_for(tmp)
        ctx.stage = "submission"
        cr = check.check_table_references(ctx)
        self.assertTrue(cr.error_items, "投稿期表格闭环缺口必须报 error")
        self.assertTrue(any("表 4-2 被跳过" in e["message"] for e in cr.error_items),
                        f"投稿期应报跳号 error: {[e['message'] for e in cr.error_items]}")

    def test_submission_stage_unreferenced_def_errors(self):
        # 投稿期：已定义未引用 → error 硬门禁
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 实证分析\n\n**表 4-1.** 描述统计\n\n## References\n")
        ctx = _ctx_for(tmp)
        ctx.stage = "submission"
        cr = check.check_table_references(ctx)
        self.assertTrue(any("表 4-1" in e["message"] for e in cr.error_items),
                        f"投稿期未引用定义应报 error: {[e['message'] for e in cr.error_items]}")

    def test_writing_stage_same_gap_stays_warning(self):
        # 写作期同一缺口仍为 warning（阶段严重性机制：写作不阻塞）
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 实证分析\n\n**表 4-1.** 描述统计\n\n**表 4-3.** 相关矩阵\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], "写作期缺口不应阻塞")
        self.assertTrue(any("表 4-2 被跳过" in w["message"] for w in cr.warning_items))

class TestTableReferencesSameSectionRule(unittest.TestCase):
    """表侧「题注须在其所在小节内被引用」规则（图侧同规则）。

    防的是"表题注落在某节、引用却在相隔数节的别处"——全篇引用闭环成立，
    但读者读到表题注的上下文里没有任何指向它的指引。
    """

    def test_good_ref_in_same_section_passes(self):
        # 回归护栏：引用与题注同处 `## 4.2`，规则不得误报
        tmp = _copy_fixture()
        _write_paper(tmp, "# 4. Results\n\n## 4.2 Analysis\n\n"
                         "As shown in Table 1, the effect is robust.\n\n"
                         "**Table 1. Summary of Main Results**\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"同小节内引用不应告警: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_bad_ref_only_in_other_section_warns(self):
        # 引用在 `## 4.1`、题注在 `## 4.2` → 同小节规则应告警（且不是"未引用"）
        tmp = _copy_fixture()
        _write_paper(tmp, "# 4. Results\n\n## 4.1 Overview\n\n"
                         "As shown in Table 1, the effect is robust.\n\n"
                         "## 4.2 Analysis\n\n"
                         "**Table 1. Summary of Main Results**\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertTrue(any("所在小节内没有引用" in w["message"] for w in cr.warning_items),
                        f"题注所在小节内无引用应告警: {cr.warning_items}")
        self.assertFalse(any("未引用" in w["message"] for w in cr.warning_items),
                         f"别节有引用时不应再报'未引用'（同因重复）: {cr.warning_items}")

    def test_bad_ref_only_in_other_section_errors_in_submission(self):
        """投稿期同一缺口升 error（同小节引用是投稿硬门禁，不能永远只是 warning）。

        回归：_check_def_cited_in_section 收了 issue_fn 却没用，投稿期只出 warning。
        """
        tmp = _copy_fixture()
        _write_paper(tmp, "# 4. Results\n\n## 4.1 Overview\n\n"
                         "As shown in Table 1, the effect is robust.\n\n"
                         "## 4.2 Analysis\n\n"
                         "**Table 1. Summary of Main Results**\n\n## References\n")
        ctx = _ctx_for(tmp)
        ctx.stage = "submission"
        cr = check.check_table_references(ctx)
        self.assertTrue(any("所在小节内没有引用" in e["message"] for e in cr.error_items),
                        f"投稿期同小节缺口应为 error: {[e['message'] for e in cr.error_items]}")

    def test_comment_references_heading_does_not_truncate_table_check(self):
        """注释里独占一行的 `# References` 不能把正文截断（先掩码再切分）。

        回归：先 split_at_references 再 mask_comments 时，正文在注释处腰斩，
        注释之后的真实题注全部看不见，产生"引用未定义"假报。
        """
        tmp = _copy_fixture()
        # 题注在注释前、引用在注释后：先切 References 会让后半篇消失，
        # 题注变成"已定义但未引用"；先掩码则两者都保留、闭环通过。
        _write_paper(tmp, "# 4. Results\n\n## 4.1 Overview\n\n"
                         "**Table 1. Summary of Main Results**\n\n"
                         "<!--\n# References\n-->\n\n"
                         "## 4.2 Analysis\n\n"
                         "As shown in Table 1, the effect is robust.\n\n"
                         "## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertFalse(any("未引用" in w["message"] for w in cr.warning_items),
                         f"注释后的引用应被看见: {cr.warning_items}")
        self.assertFalse(any("未找到定义" in w["message"] for w in cr.warning_items),
                         f"题注应被看见: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_unreferenced_table_not_double_reported(self):
        # 全篇零引用 → 只报"未引用"一条，同小节规则不重复报（一处问题只报一次）
        tmp = _copy_fixture()
        _write_paper(tmp, "# 4. Results\n\n## 4.2 Analysis\n\n"
                         "**Table 1. Summary of Main Results**\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertFalse(any("所在小节内没有引用" in w["message"] for w in cr.warning_items),
                         f"零引用表应由'未引用'条目覆盖，不重复报: {cr.warning_items}")
        self.assertTrue(any("未引用" in w["message"] for w in cr.warning_items))

    def test_zh_plain_caption_line_def_and_cite(self):
        """不带加粗标记的独立题注行（`表 X-Y …`）亦算定义。

        回归护栏：只认加粗编号会让普通独立题注行被误判为正文引用。
        中文独立题注形式必须被稳定识别为定义。
        """
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 实证分析\n\n如表4-1 所示。\n\n表4-1 描述统计\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [],
                         f"非加粗题注行应被识别为定义: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_zh_plain_caption_with_sentence_punct_is_not_def(self):
        """边界：题注行内一旦出现句末标点即不再算定义——防把叙述句误认成题注。

        "表1 汇总了结果。" 开头是编号，但含"。"，判为正文引用而非定义；
        此时无任何定义 → 应报"引用未定义"。
        """
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 1 引言\n\n表1 汇总了结果。\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertTrue(any("表 1" in w["message"] for w in cr.warning_items),
                        f"含句末标点的行不应被当作题注定义: {cr.warning_items}")

    def test_mixed_caption_styles_warns(self):
        """同篇内混用两种题注写法 → 提示统一（不判定哪种对，两种写法各自合法）。"""
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 实证分析\n\n如表4-1 与表4-2 所示。\n\n"
                         "**表4-1 描述统计**\n\n表4-2 回归结果\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        hits = [w for w in cr.warning_items if "混用" in w["message"]]
        self.assertTrue(hits, f"题注写法混用应提示: {cr.warning_items}")
        self.assertIn("加粗编号式 1 处", hits[0]["message"], "应给出两种写法各自的处数")
        self.assertIn("独立题注行 1 处", hits[0]["message"])
        self.assertEqual(cr.error_items, [], "写法混用属观感问题，不进 error")

    def test_inline_bold_mention_is_not_a_caption_style(self):
        """边界：正文里偶有一处 `**表 4-1**`（行中加粗强调）不算"换了一种题注写法"。

        否则学位论文（全文独立题注行）会被偶发的正文加粗误判成混用——这正是
        caption_styles 只认**行首**加粗编号的原因。
        """
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 实证分析\n\n如表4-1 与表4-2 所示，参见 **表4-1** 的说明。\n\n"
                         "表4-1 描述统计\n\n表4-2 回归结果\n\n## References\n")
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertFalse([w for w in cr.warning_items if "混用" in w["message"]],
                         f"行中加粗不算题注写法: {cr.warning_items}")


class TestFigureReferences(unittest.TestCase):
    """图引用闭环（figure_references）：题注 ↔ 引用闭环 / 编号连续 / 出现顺序 / 同小节引用。

    与 check_figure_exists（图文件是否存在）互补：本检查管内容层编号与引用。
    图侧此前的空白——表有 table_refs 而图只有"文件在不在"，题注编号写错、
    引用指向不存在的图都不会被任何检查发现。
    """

    def test_good_caption_and_cite_same_section(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 1. Introduction\n\n## 1.1 Motivation\n\n"
                         "As shown in Figure 1, the pipeline has three stages.\n\n"
                         "**Figure 1. Framework overview**\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"图题注与同小节引用闭环不应告警: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_zh_chapter_caption_and_cite_same_section(self):
        # 中文大论文写法：`**图1-1 研究框架图**` 题注 + "如图1-1 所示" 引用（无空格）
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 1 绪论\n\n## 1.3 研究思路\n\n"
                         "总体框架如图1-1 所示。\n\n**图1-1 研究框架图**\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"中文章式图题注闭环不应告警: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_zh_plain_caption_line_and_cite(self):
        """学位论文写法：非加粗题注行（`图4-4 …`）与加粗写法等价，须被识别为定义。

        回归护栏——同表侧 test_zh_plain_caption_line_def_and_cite。
        """
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 数据与变量测量\n\n## 4.3 主题分析\n\n"
                         "K 选择诊断结果如图4-1 所示。\n\n"
                         "图4-1 STM 主题数 K 诊断\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [],
                         f"非加粗图题注行应被识别为定义: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_zh_dot_chapter_caption_and_cite(self):
        # 点号章式图题注与引用闭环（图 4.1）
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 数据与变量测量\n\n## 4.3 主题分析\n\n"
                         "K 选择诊断结果如图 4.1 所示。\n\n"
                         "**图 4.1 STM 主题数 K 诊断**\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"中文点号章式图题注闭环不应告警: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_en_dot_chapter_caption_and_cite(self):
        # 英文点号章式图题注与引用闭环（Figure 2.1）
        tmp = _copy_fixture()
        _write_paper(tmp, "# 2. Method\n\n## 2.1 Architecture\n\n"
                         "As shown in Figure 2.1, the pipeline has three stages.\n\n"
                         "**Figure 2.1. Framework overview**\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"英文点号章式图题注闭环不应告警: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_zh_mixed_bold_and_plain_captions(self):
        """两种题注写法混用：编号顺序仍按合并后的阅读顺序判定，且只报"写法混用"一条。

        图4-1 用加粗写法、图4-2 用非加粗写法：若两侧各建各的序列，"出现顺序"
        校验会失效；合并排序后 4-1 → 4-2 递增。写法本身不再被禁止（两种都对），
        但**同篇混用**要提示统一——这是本用例与"识别兼容"用例的分界：
        兼容保证的是"不误报定义缺失"，本项保证的是"写法一致"。
        """
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 数据与变量测量\n\n## 4.1 数据来源\n\n"
                         "如图4-1 与图4-2 所示。\n\n"
                         "**图4-1 数据采集流程图**\n\n图4-2 样本价格分布\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertTrue(any("混用" in w["message"] for w in cr.warning_items),
                        f"两种题注写法混用应提示统一写法: {cr.warning_items}")
        self.assertTrue(all("混用" in w["message"] for w in cr.warning_items),
                        f"混用下编号顺序应正常（除'写法混用'外不应有告警）: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_bad_cited_without_caption_warns(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 4. Results\n\n## 4.2 Analysis\n\n"
                         "As shown in Figure 2, the trend is clear.\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertTrue(any("Figure 2" in w["message"] and "未找到题注" in w["message"]
                            for w in cr.warning_items),
                        f"引用未定义图应告警: {cr.warning_items}")

    def test_bad_caption_never_cited_warns(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 4. Results\n\n## 4.2 Analysis\n\n"
                         "**Figure 1. Framework overview**\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertTrue(any("Figure 1" in w["message"] and "未引用" in w["message"]
                            for w in cr.warning_items),
                        f"定义了却全篇无引用应告警: {cr.warning_items}")

    def test_zh_chapter_caption_out_of_order_warns(self):
        # 章式倒序：图4-2 的题注排在 图4-1 之前（集合 {1,2} 完整，只比集合会漏）
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 实证分析\n\n## 4.3 主题分析\n\n"
                         "如图4-1 与图4-2 所示。\n\n"
                         "**图4-2 相关矩阵**\n\n**图4-1 描述统计**\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertTrue(any("出现顺序" in w["message"] for w in cr.warning_items),
                        f"章式图号倒序应告警: {cr.warning_items}")

    def test_plain_caption_out_of_order_warns(self):
        # 平铺倒序（小论文写法）：Figure 2 的题注排在 Figure 1 之前
        tmp = _copy_fixture()
        _write_paper(tmp, "# 4. Results\n\n## 4.2 Analysis\n\n"
                         "As shown in Figure 2 and Figure 1.\n\n"
                         "**Figure 2. Correlation matrix**\n\n"
                         "**Figure 1. Descriptives**\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertTrue(any("出现顺序" in w["message"] for w in cr.warning_items),
                        f"平铺图号倒序应告警: {cr.warning_items}")

    def test_bad_caption_section_has_no_cite_warns(self):
        # 题注在 `## 1.2`、引用只在 `## 1.1` → 同小节规则告警（引用闭环本身成立）
        tmp = _copy_fixture()
        _write_paper(tmp, "# 1. Introduction\n\n## 1.1 Background\n\n"
                         "We discuss Figure 1 in detail here.\n\n"
                         "## 1.2 Method\n\n"
                         "**Figure 1. Framework overview**\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertTrue(any("所在小节内没有引用" in w["message"] for w in cr.warning_items),
                        f"题注所在小节内无引用应告警: {cr.warning_items}")
        self.assertFalse(any("未引用" in w["message"] for w in cr.warning_items),
                         f"别节有引用时不应再报'未引用'（同因重复）: {cr.warning_items}")

    def test_markdown_image_line_not_counted_as_reference(self):
        """回归护栏：图片行的编号是**定义**，不是正文引用。

        若把图片行算作引用，"只有图、正文没提"的稿子会假闭环（图从未被引用却判为
        已引用）。此稿正文确实没提 Figure 1，故应报"题注未被引用"——正是它没被当成
        引用的证据；同时不得报"未找到题注"——alt 式题注（导出侧唯一题注位置）是定义。
        """
        tmp = _copy_fixture()
        _write_paper(tmp, "# 4. Results\n\n## 4.2 Analysis\n\n"
                         "![Figure 1. Framework overview](../results/figures/overview.png)\n\n"
                         "## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertTrue(any("未引用" in w["message"] for w in cr.warning_items),
                        f"图未被正文引用应告警（图片行未被算成引用）: {cr.warning_items}")
        self.assertFalse(any("未找到题注" in w["message"] for w in cr.warning_items),
                         f"alt 题注应被识别为定义: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_alt_caption_closes_the_loop(self):
        """alt 式题注 + 正文引用 = 闭环（导出侧写法，此前被误判为"未找到题注"）。"""
        tmp = _copy_fixture()
        _write_paper(tmp, "# 4. Results\n\n## 4.2 Analysis\n\n"
                         "As shown in Figure 1, results improve [@Smith2020].\n\n"
                         "![Figure 1. Framework overview](../results/figures/overview.png)\n\n"
                         "## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"alt 题注 + 正文引用应闭环: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_alt_without_number_is_not_a_caption(self):
        """纯描述性 alt（`![研究框架图]`）不是题注——题注由独立题注行承担。

        否则学位论文（alt 只写图名、题注另起一行）会被判成"有题注但未引用"。
        """
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 实证分析\n\n## 4.1 概述\n\n"
                         "如图4-1 所示。\n\n"
                         "![研究框架图](../results/figures/overview.png)\n\n"
                         "图4-1 研究框架图\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"描述性 alt 不应产生题注: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_plain_def_and_cite_no_image_line_passes(self):
        # 反向护栏：无图片行时，平铺题注 + 引用应零告警（排除规则不吞正文引用）
        tmp = _copy_fixture()
        _write_paper(tmp, "# 4. Results\n\n## 4.1 Overview\n\n"
                         "As shown in Figure 1, results improve.\n\n"
                         "**Figure 1. Main results**\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"正文引用不应被排除规则吞掉: {cr.warning_items}")

    def test_zh_compound_word_not_counted_as_reference(self):
        # `图` 后紧跟中文字（图表/图像）是复合词不是编号引用；同时真引用不被连带吞掉
        tmp = _copy_fixture_zh()
        _write_paper(tmp, "# 4 实证分析\n\n## 4.3 主题分析\n\n"
                         "本文的图表体系与研究框架图4-1 呼应。\n\n"
                         "**图4-1 数据分析流程**\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"复合词'图表'不应产生噪音: {cr.warning_items}")
        self.assertEqual(cr.error_items, [])

    def test_submission_stage_missing_caption_errors(self):
        # 分阶段严重性：同一缺口投稿期升 error 硬门禁（写作期 warning）
        tmp = _copy_fixture()
        _write_paper(tmp, "# 4. Results\n\n## 4.2 Analysis\n\n"
                         "As shown in Figure 3, the trend is clear.\n\n## References\n")
        ctx = _ctx_for(tmp)
        ctx.stage = "submission"
        cr = check.check_figure_references(ctx)
        self.assertTrue(cr.error_items, "投稿期图引用缺口必须报 error")
        self.assertTrue(any("Figure 3" in e["message"] for e in cr.error_items),
                        f"投稿期应报缺题注 error: {[e['message'] for e in cr.error_items]}")

    def test_bold_alt_caption_recognized_without_false_order_error(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 4. Results\n\n## 4.1 Overview\n\n"
                          "As shown in Figure 1, results improve.\n\n"
                          "![**Figure 1.** *Diagnostic plots*](results/figures/plot.pdf)\n\n"
                          "**Table 1.** *Sample summary*\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"带加粗的 alt 题注不应误报倒序或定义缺失: {cr.error_items}")
        # 此时表和图均为加粗编号，不应报跨类不一致
        self.assertFalse(any("跨类不一致" in w.get("message", "") for w in cr.warning_items))

    def test_cross_style_consistency_not_warned(self):
        """图题与表题为独立样式体系，不再强制跨类绑定（表加粗而图平铺不应警告）。"""
        tmp = _copy_fixture()
        _write_paper(tmp, "# 4. Results\n\n## 4.1 Overview\n\n"
                          "As shown in Figure 1, results improve.\n\n"
                          "![Figure 1. Diagnostic plots](results/figures/plot.pdf)\n\n"
                          "**Table 1.** *Sample summary*\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n## References\n")
        cr = check.check_figure_references(_ctx_for(tmp))
        self.assertFalse(any("跨类不一致" in w.get("message", "") for w in cr.warning_items),
                         f"图表样式允许各自独立，不应警告跨类不一致: {cr.warning_items}")

    def test_registered_in_writing_and_submission(self):
        # 注册表契约：figure_references 与 table_refs 同样挂 writing+submission
        # （投稿期 error 分支若未挂 submission，就是死代码）
        stages = check.CHECK_REGISTRY["figure_references"][1]
        for s in ("writing", "submission"):
            self.assertIn(s, stages, f"figure_references 应注册到 {s}")


class TestTableDataSource(unittest.TestCase):
    def test_good_table_with_data_file(self):
        tmp = _copy_fixture()
        (tmp / "results").mkdir(parents=True, exist_ok=True)
        (tmp / "results" / "analysis.json").write_text("{}", encoding="utf-8")
        _write_paper(tmp, _PAPER_TABLE)
        cr = check.check_table_data_closure(_ctx_for(tmp))
        # 合并后无 manifest 仍会提示配置（table_map 是唯一权威）；数据文件存在则不再额外告警
        self.assertEqual(cr.error_items, [], f"表存在且 results/ 有数据源不应报错: {cr.error_items}")
        self.assertFalse(any("没有数据文件" in w["message"] for w in cr.warning_items),
                         f"有数据文件时不应报存在性闸门: {cr.warning_items}")

    def test_bad_table_without_results_warns(self):
        tmp = _copy_fixture()
        import shutil as _sh
        _sh.rmtree(tmp / "results", ignore_errors=True)
        _write_paper(tmp, _PAPER_TABLE)
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertTrue(cr.warning_items, "写作期有表但 results/ 缺失应告警")
        self.assertTrue(any("results/" in w["message"] for w in cr.warning_items),
                        f"缺失 results/ 应报存在性闸门: {cr.warning_items}")

class TestTableDataClosure(unittest.TestCase):
    def _write_manifest(self, tmp, mapping):
        (tmp / "results").mkdir(parents=True, exist_ok=True)
        (tmp / "results" / "table_map.json").write_text(
            json.dumps(mapping), encoding="utf-8")

    def test_good_manifest_complete_passes(self):
        # manifest 完整声明 + 数据文件存在 → 精确通过（无语义猜测）
        tmp = _copy_fixture()
        self._write_manifest(tmp, {"1": "descriptive_statistics.csv"})
        (tmp / "results" / "descriptive_statistics.csv").write_text("a,b\n", encoding="utf-8")
        _write_paper(tmp, "**Table 1.** *Descriptive Statistics of Key Variables*\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"manifest 完整不应报错: {cr.error_items}")
        self.assertEqual(cr.warning_items, [], f"manifest 完整不应告警: {cr.warning_items}")

    def test_no_manifest_warns(self):
        # 无 manifest → warning 提示配置（暴露问题，不静默放行）
        tmp = _copy_fixture()
        (tmp / "results").mkdir(parents=True, exist_ok=True)
        (tmp / "results" / "descriptive_statistics.csv").write_text("a,b\n", encoding="utf-8")
        _write_paper(tmp, "**Table 1.** *Descriptive Statistics*\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertTrue(any("table_map.json" in w["message"] for w in cr.warning_items),
                        f"无 manifest 应提示配置: {cr.warning_items}")

    def test_manifest_missing_table_warns(self):
        # manifest 存在但未覆盖某表格 → warning 提示补充
        tmp = _copy_fixture()
        self._write_manifest(tmp, {"1": "descriptive_statistics.csv"})
        (tmp / "results" / "descriptive_statistics.csv").write_text("a,b\n", encoding="utf-8")
        _write_paper(tmp, "**Table 1.** *Descriptive Statistics*\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n**Table 2.** *Correlation Matrix*\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertTrue(any("Table 2" in w["message"] and "table_map" in w["message"] for w in cr.warning_items),
                        f"未覆盖的表格应提示: {cr.warning_items}")

    def test_manifest_file_missing_fails(self):
        # manifest 指向的文件不存在 → error（无论写作/投稿，数据缺失是真问题）
        tmp = _copy_fixture()
        self._write_manifest(tmp, {"1": "missing_results.csv"})
        _write_paper(tmp, "**Table 1.** *Descriptive Statistics*\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "manifest 指向缺失文件必须报错")
        self.assertTrue(any("missing_results.csv" in e["message"] for e in cr.error_items))

    def test_hyphen_title_with_manifest_passes(self):
        # 连字符标题 + manifest 声明 → 精确命中，无需语义拆词
        tmp = _copy_fixture()
        self._write_manifest(tmp, {"1": "mixed_effects_did_results.csv"})
        (tmp / "results" / "mixed_effects_did_results.csv").write_text("a,b\n", encoding="utf-8")
        _write_paper(tmp, "**Table 1.** *Mixed-Effects DiD Model Results*\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"manifest 声明连字符标题应精确通过: {cr.error_items}")
        self.assertEqual(cr.warning_items, [], f"manifest 完整不应告警: {cr.warning_items}")

    def test_array_manifest_multi_source_passes(self):
        # 一张表对应多个数据源（数组声明），文件均存在 → 精确通过
        tmp = _copy_fixture()
        self._write_manifest(tmp, {"1": ["descriptive_statistics.csv", "correlation_matrix.csv"]})
        (tmp / "results" / "descriptive_statistics.csv").write_text("a,b\n", encoding="utf-8")
        (tmp / "results" / "correlation_matrix.csv").write_text("a,b\n", encoding="utf-8")
        _write_paper(tmp, "**Table 1.** *Descriptive Statistics and Correlation*\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"数组声明多数据源且文件存在不应报错: {cr.error_items}")
        self.assertEqual(cr.warning_items, [], f"数组声明完整不应告警: {cr.warning_items}")

    def test_array_manifest_missing_one_fails(self):
        # 数组声明中任一文件缺失 → 报错（精确核对每个文件）
        tmp = _copy_fixture()
        self._write_manifest(tmp, {"1": ["descriptive_statistics.csv", "missing_results.csv"]})
        (tmp / "results" / "descriptive_statistics.csv").write_text("a,b\n", encoding="utf-8")
        _write_paper(tmp, "**Table 1.** *Descriptive Statistics and Correlation*\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "数组声明中缺失文件必须报错")
        self.assertTrue(any("missing_results.csv" in e["message"] for e in cr.error_items))

    def test_no_table_definitions_ok(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 1. Introduction\n\n无表格的正文。\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"无表格定义不应报错: {cr.error_items}")

    def test_table_map_file_unregistered_in_manifest_warns(self):
        # table_map 引用文件在 manifest.json 未登记 → warning（溯源断点）
        tmp = _copy_fixture()
        self._write_manifest(tmp, {"1": "descriptive_statistics.csv"})
        (tmp / "results" / "descriptive_statistics.csv").write_text("a,b\n", encoding="utf-8")
        (tmp / "results" / "manifest.json").write_text(
            json.dumps({"format": 1, "entries": {}}), encoding="utf-8")
        _write_paper(tmp, "**Table 1.** *Descriptive Statistics*\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertTrue(
            any("未在" in w["message"] and "manifest" in w["message"] for w in cr.warning_items),
            f"table_map 引用文件未登记应告警: {[w['message'] for w in cr.warning_items]}",
        )

    def test_table_map_file_registered_passes(self):
        # table_map 引用文件已在 manifest 登记（含 results/ 前缀与纯文件名两种 key）→ 不告警
        tmp = _copy_fixture()
        self._write_manifest(tmp, {"1": "descriptive_statistics.csv"})
        (tmp / "results" / "descriptive_statistics.csv").write_text("a,b\n", encoding="utf-8")
        (tmp / "results" / "manifest.json").write_text(
            json.dumps({"format": 1, "entries": {
                "results/descriptive_statistics.csv": {"kind": "analysis"}}}),
            encoding="utf-8")
        _write_paper(tmp, "**Table 1.** *Descriptive Statistics*\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"已登记不应告警: {cr.warning_items}")

    def test_good_zh_chapter_map_with_null_concept_table(self):
        # 章式编号 + 概念表显式 null 声明 + 数据表映射 → 零告警零报错
        tmp = _copy_fixture_zh()
        self._write_manifest(tmp, {"3-1": None, "4-1": "descriptive_statistics.csv"})
        (tmp / "results" / "descriptive_statistics.csv").write_text("a,b\n", encoding="utf-8")
        _write_paper(tmp, "**表 3-1.** 研究假设汇总\n\n**表 4-1.** 描述统计\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"章式映射 + null 概念表不应报错: {cr.error_items}")
        self.assertEqual(cr.warning_items, [], f"章式映射 + null 概念表不应告警: {cr.warning_items}")

    def test_bad_zh_chapter_table_undeclared_warns(self):
        # 中文论文的表格定义应被 closure 检查覆盖（曾因只认 Table 英文而静默空转）
        tmp = _copy_fixture_zh()
        self._write_manifest(tmp, {"4-1": "descriptive_statistics.csv"})
        (tmp / "results" / "descriptive_statistics.csv").write_text("a,b\n", encoding="utf-8")
        _write_paper(tmp, "**表 3-1.** 研究假设汇总\n\n**表 4-1.** 描述统计\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertTrue(any("表 3-1" in w["message"] and "table_map" in w["message"] for w in cr.warning_items),
                        f"中文章式表未声明数据源应告警: {[w['message'] for w in cr.warning_items]}")

    def test_good_string_value_single_file_normalized(self):
        # 映射值为字符串（非数组）也应正确核对文件存在，而非逐字符拆分
        tmp = _copy_fixture_zh()
        self._write_manifest(tmp, {"4-1": "descriptive_statistics.csv"})
        (tmp / "results" / "descriptive_statistics.csv").write_text("a,b\n", encoding="utf-8")
        _write_paper(tmp, "**表 4-1.** 描述统计\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"字符串值应归一为单文件清单: {cr.error_items}")

    def test_orphan_map_key_warns(self):
        # 单向前提下的漏网情形：正文每张表都声明了数据源，映射里却多出一个键。
        # 该键已随表号调整/删表失效，按它溯源会查到不相干的文件
        # （实战：5-8 指向 WCB 结果，而正文表5-8 实为研究假设汇总）。
        tmp = _copy_fixture_zh()
        self._write_manifest(tmp, {"5-8": "assumption_summary.csv", "5-9": "leftover.csv"})
        (tmp / "results" / "assumption_summary.csv").write_text("a,b\n", encoding="utf-8")
        (tmp / "results" / "leftover.csv").write_text("a,b\n", encoding="utf-8")
        _write_paper(tmp, "**表 5-8.** 研究假设检验结果汇总\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"不应报错（只提醒）: {cr.error_items}")
        self.assertTrue(any(d.get("orphan_keys") == ["5-9"] for d in cr.details),
                        f"多余键应被列出: {cr.details}")
        self.assertTrue(any("不存在的表" in w["message"] and "5-9" in w["message"]
                            for w in cr.warning_items),
                        f"应提示失效键: {[w['message'] for w in cr.warning_items]}")

    def test_no_orphan_keys_no_warning(self):
        tmp = _copy_fixture_zh()
        self._write_manifest(tmp, {"4-1": "descriptive_statistics.csv"})
        (tmp / "results" / "descriptive_statistics.csv").write_text("a,b\n", encoding="utf-8")
        _write_paper(tmp, "**表 4-1.** 描述统计\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        cr = check.check_table_data_closure(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"映射与正文表一一对应不应告警: {cr.warning_items}")

    def test_table_sort_key_natural_order(self):
        # "4-1" 应排在 "10-1" 前（字母序会把 10 排到 4 前面）
        from check_writing.tables import _table_sort_key
        labels = ["10-1", "4-2", "4-10", "4-1"]
        self.assertEqual(sorted(labels, key=_table_sort_key),
                         ["4-1", "4-2", "4-10", "10-1"])

class TestWriteDirClean(unittest.TestCase):
    def test_good_no_stray(self):
        tmp = _copy_fixture()
        cr = check.check_write_dir_clean(_ctx_for(tmp))
        self.assertEqual(cr.warning_items, [], f"write/ 仅标准文件不应告警: {cr.warning_items}")

    def test_bad_stray_md_warns(self):
        tmp = _copy_fixture()
        (tmp / "write" / "old_draft.md").write_text("# old", encoding="utf-8")
        cr = check.check_write_dir_clean(_ctx_for(tmp))
        self.assertTrue(cr.warning_items, "write/ 下非预期 .md 应告警")
        self.assertTrue(any("非预期" in w["message"] for w in cr.warning_items))

    def test_extra_paths_allows_declared_md(self):
        """项目自留的 write/ 根层 md：[project] extra_paths 声明后放行。"""
        tmp = _copy_fixture()
        (tmp / "write" / "notes.md").write_text("# 方法论笔记", encoding="utf-8")
        ctx = _ctx_for(tmp)
        ctx.project_config["extra_paths"] = ["write/notes.md"]
        cr = check.check_write_dir_clean(ctx)
        self.assertEqual(cr.warning_items, [], f"已声明的自留文件不应告警: {cr.warning_items}")



class TestTableReferencesReverseFixes(unittest.TestCase):
    def test_good_real_def_format(self):
        tmp = _copy_fixture()
        paper = (
            "# 1. Introduction\n"
            "As shown in Table 1, the method works well.\n\n"
            "**Table 1. Cohort Definition and Baseline Sentiment**\n\n"
            "## References\n"
        )
        _write_paper(tmp, paper)
        cr = check.check_table_references(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"**Table 1. Title** 真实格式应被识别为定义: {cr.error_items}")
        self.assertTrue(
            not any("Table 1" in w["message"] for w in cr.warning_items),
            f"不应误报 Table 1 缺定义: {cr.warning_items}",
        )

class TestNoPaperMd(unittest.TestCase):
    """写作期项目尚无 paper.md（规划期正常状态）时，paper 依赖检查应通过而非报错。

    回归：曾把"paper.md 不存在"计为 error（15 项，check 退出码恒 1），与
    check_paper_references_heading 的"首次创建前正常"口径矛盾——统一为通过+说明。
    """

    _PAPER_DEPENDENT = [
        "check_paper_md_frontmatter",
        "check_paper_title_hierarchy",
        "check_paper_image_files",
        "check_paper_forbidden_syntax",
        "check_citation_format",
        "check_citation_bidirectional",
        "check_table_references",
        "check_table_data_closure",
        "check_figure_references",
    ]

    def test_missing_paper_passes_all(self):
        tmp = _copy_fixture()
        (tmp / "write" / "paper.md").unlink()
        ctx = _ctx_for(tmp)
        for name in self._PAPER_DEPENDENT:
            cr = getattr(check, name)(ctx)
            self.assertEqual(cr.error_items, [],
                             f"{name} 在无 paper.md 时不应报 error: {cr.error_items}")

class TestFigureExists(unittest.TestCase):
    """paper.md 图引用闭环（防图文件丢失，critical 级）

    R3-PRI-001 同源对比 bib_not_ignored（critical）：图/文件丢失不易察觉。
    """

    def test_good_all_figures_exist_passes(self):
        tmp = _copy_fixture()
        # 真实图文件来自 fixture demo_project 的 results/figures/overview.png
        # paper.md 在 tmp/write/，约定引用路径为 ../results/figures/<name>（相对 write/）
        src = tmp / "results" / "figures" / "overview.png"
        if not src.exists():
            self.skipTest("fixture 缺 overview.png，跳过")
        _write_paper(tmp, "# 1. Test\n\n![架构](../results/figures/overview.png)\n")
        cr = check.check_figure_exists(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [],
                         f"图引用闭环时不应报 error: {cr.error_items}")

    def test_bad_missing_figure_fails_critical(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 1. Test\n\n![缺失](../results/figures/nonexistent_xyz_999.png)\n")
        cr = check.check_figure_exists(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "引用不存在的图应报 error")
        self.assertTrue(
            any("nonexistent_xyz_999" in e["message"] for e in cr.error_items),
            f"错误消息应包含缺失图名: {cr.error_items}",
        )
        # critical 级
        self.assertTrue(
            any(e.get("severity") == "critical" for e in cr.error_items),
            f"figure_exists 报 critical 级: {cr.error_items}",
        )

    def test_remote_url_skipped(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 1. Test\n\n![远端](https://example.com/fig.png)\n")
        cr = check.check_figure_exists(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [],
                         f"远端 URL 不应报 error: {cr.error_items}")

    def test_data_uri_skipped(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 1. Test\n\n![内联](data:image/png;base64,abc)\n")
        cr = check.check_figure_exists(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [],
                         f"data URI 不应报 error: {cr.error_items}")




class TestSplitSectionsHeadingVariants(unittest.TestCase):
    def test_all_caps_and_cjk_sections(self):
        from check_writing._common import _split_sections
        text = (
            "# INTRODUCTION\nFirst paragraph.\n\n"
            "# 2. LITERATURE REVIEW\nSecond paragraph.\n\n"
            "# 方法论\n第三段。\n"
        )
        sections = _split_sections(text)
        self.assertIn("INTRODUCTION", sections)
        self.assertIn("2. LITERATURE REVIEW", sections)
        self.assertIn("方法论", sections)
        self.assertEqual(sections["INTRODUCTION"], "First paragraph.")


class TestTableCaptionVariants(unittest.TestCase):
    def test_non_bold_table_caption_extracted(self):
        from check_writing.tables import check_table_data_closure
        tmp = _copy_fixture()
        # 英文项目默认匹配 Table N
        paper_content = (
            "# 1. Introduction\n\n"
            "Table 1 Sample Descriptive Statistics\n\n"
            "| Var | Mean |\n|---|---|\n| X | 1.0 |\n\n"
            "As shown in Table 1...\n"
        )
        _write_paper(tmp, paper_content)
        cr = check_table_data_closure(_ctx_for(tmp))
        self.assertFalse(any("未发现表格定义" in str(d.get("note", "")) for d in cr.details))


if __name__ == "__main__":
    unittest.main()
