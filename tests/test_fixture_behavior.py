"""fixture 行为测试 —— 在真实 demo_project 上验证检查对「正确/错误写法」的判定。

与 test_checks_*.py 的合成片段不同，这里直接吃 tests/fixtures/demo_project 这份
「含正确与错误样本」的仿真论文：
  - paper.md：6 章，§2 用 '## 2.1/2.2' 子节（验证章节分组），§5 故意零引用，
             '**Table 1.**' 真实定义且被正文引用（良样），Table 9 被引用但未定义（坏样）
  - references/notes/ai_cognitive_note.md：generated_by=pdf_extract（良样）
  - references/notes/bad_note.md：generated_by=tots_fake（坏样，应被识别）

每个检查都断言「好样本通过 + 坏样本被抓」，守住此前 5 个反向修复不再回归。
"""
import pytest
import unittest
from pathlib import Path

_PAPERGATE = Path(__file__).resolve().parent.parent
import check  # noqa: E402

from _support import DEMO_FIXTURE as FIXTURE, copy_fixture as _copy_fixture, ctx_for as _ctx_for, write_paper as _write_paper  # noqa: E402

pytestmark = pytest.mark.fixtures

def _messages(cr):
    """汇总 CheckResult 的所有 error + warning 文案，便于按关键词断言。"""
    return [i["message"] for i in cr.error_items] + [i["message"] for i in cr.warning_items]

class TestNotesFrontmatterBehavior(unittest.TestCase):
    """notes_frontmatter：合法笔记通过校验。"""

    def test_pdf_extract_note_accepted(self):
        cr = check.check_notes_frontmatter(_ctx_for(FIXTURE))
        msgs = _messages(cr)
        self.assertFalse(
            any("ai_cognitive_note.md" in m for m in msgs),
            f"合法笔记不应报错: {msgs}",
        )

class TestTableReferencesBehavior(unittest.TestCase):
    """table_references：'**Table 1.**' 真实格式应识别，Table 9 缺定义应被抓。"""

    def test_real_def_format_accepted_missing_flagged(self):
        cr = check.check_table_references(_ctx_for(FIXTURE))
        msgs = _messages(cr)
        # Table 1：定义（**Table 1.**）且被正文引用 → 不应报缺定义
        self.assertFalse(
            any("Table 1" in m and "未找到" in m for m in msgs),
            f"Table 1 真实定义被误报缺定义: {msgs}",
        )
        # Table 2：正文引用但未定义 → 应被抓（写作期为 warning，投稿期为 error）
        self.assertTrue(
            any("Table 2" in m and "未找到" in m for m in msgs),
            f"Table 2 缺定义未被识别: {msgs}",
        )

class TestPaperImageFormatBehavior(unittest.TestCase):
    """fixture 上的格式判定分工：**目录层报，引用层不报**（同一张图只报一次）。

    - 好样本：正文引用 overview.png / architecture.pdf（无损，不应报）
    - 坏样本：结果目录里的 bad_scan.jpg（不合规格式，由 figures_naming 独家报出）

    fixture 的 bad_scan.jpg 存在于磁盘（但格式不合规）：
    文件层存在性由 figure_exists 独家判定；格式合规性由 figures_naming 独家判定；
    图引用检查仅约束正文引用的契约规范（路径前缀与 alt 题注）。
    """

    def test_good_png_pdf_not_flagged(self):
        cr = check.check_paper_image_files(_ctx_for(FIXTURE))
        msgs = _messages(cr)
        bad = [m for m in msgs if "overview.png" in m or "architecture.pdf" in m]
        self.assertFalse(bad, f"PNG/PDF 引用不应被图引用契约报出: {bad}")

    def test_existing_jpg_not_reported_missing(self):
        # 磁盘上存在的图不得被报"不存在"（旧口径按 basename 收 png/pdf 会误报）
        cr = check.check_paper_image_files(_ctx_for(FIXTURE))
        self.assertFalse([m for m in _messages(cr) if "bad_scan.jpg" in m and "不存在" in m],
                         f"文件存在却被报不存在（口径漂移）: {_messages(cr)}")

class TestWritingFormatBehavior(unittest.TestCase):
    """写作期格式类检查 fixture 级样本对（Part 1 覆盖度深化）。

    覆盖 paper_forbidden_syntax / citation_format / paper_title_hierarchy /
    paper_image_files / figure_exists：
      - 好样本：真实 demo_project 当前 paper.md 已是合规写法（路径修复后），断言 0 error
      - 坏样本：在 tmp 副本注入违规片段/文件，断言被抓
    """

    # ── 好样本：真实 fixture 应为合规写法 ──
    def test_good_title_hierarchy_passes(self):
        cr = check.check_paper_title_hierarchy(_ctx_for(FIXTURE))
        self.assertEqual(cr.error_items, [], f"fixture 标题层级合规不应报错: {cr.error_items}")

    def test_good_forbidden_syntax_passes(self):
        cr = check.check_paper_forbidden_syntax(_ctx_for(FIXTURE))
        self.assertEqual(cr.error_items, [], f"fixture 无 :::/wikilink 不应报错: {cr.error_items}")

    def test_good_citation_format_passes(self):
        cr = check.check_citation_format(_ctx_for(FIXTURE))
        self.assertEqual(cr.error_items, [], f"fixture 引用合并规范不应报错: {cr.error_items}")

    def test_good_paper_image_files_passes(self):
        cr = check.check_paper_image_files(_ctx_for(FIXTURE))
        bad = [e for e in cr.error_items if "overview.png" in e["message"] or "architecture.pdf" in e["message"]]
        self.assertEqual(bad, [], f"fixture PNG/PDF 图引用应存在且规范: {bad}")

    # ── 坏样本：tmp 副本注入违规，断言被抓 ──
    def test_bad_title_first_heading_not_level1(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "## 1. Introduction\n\n正文。\n\n# 2. Method\n")
        cr = check.check_paper_title_hierarchy(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "首个 # 标题非 1 级必须报错")
        self.assertTrue(any("1 级" in e["message"] for e in cr.error_items))

    def test_bad_forbidden_syntax_pandoc_block(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 1. Introduction\n\n::: {.columns}\ntext [@Smith2020].\n:::\n\n## References\n")
        cr = check.check_paper_forbidden_syntax(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "paper.md 含 ::: 块必须报错")
        self.assertTrue(any(":::" in e["message"] for e in cr.error_items))

    def test_bad_citation_adjacent_standalone(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 1. Introduction\n\n已有研究 [@Smith2020] [@Jones2021] 表明。\n\n## References\n")
        cr = check.check_citation_format(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "相邻单引用未合并必须报错")
        self.assertTrue(any("引用格式" in e["message"] for e in cr.error_items))

    def test_bad_figure_exists_missing(self):
        tmp = _copy_fixture()
        _write_paper(tmp, "# 1. Introduction\n\n![x](../results/figures/missing_fig.png)\n\n## References\n")
        cr = check.check_figure_exists(_ctx_for(tmp))
        self.assertTrue(cr.error_items, "引用不存在的图必须报错")
        self.assertTrue(any("missing_fig.png" in e["message"] for e in cr.error_items))

if __name__ == "__main__":
    unittest.main()
