"""新笔记模型：一份笔记 + 可选节，证据按摘录条目定级。

覆盖：
  - determine_evidence_level 的新格式规则（title only / 要点 / 摘录 p.12 / abstract / 全文）
  - 旧格式 note_type/source_kind 兼容
  - check_evidence_card 由 `## 摘录` 触发，只核位置与逐字原文
  - notes-archive 归档目录不被活跃笔记检查扫描
"""
import shutil
import unittest

import check
import lib_notes

from _support import clear_notes as _clear_notes
from _support import copy_fixture as _copy_fixture, ctx_for as _ctx_for
from _support import write_paper as _write_paper


def _note(body: str, *, title: str = "Test Paper", extra_fm: str = "") -> str:
    return f'---\ntitle: "{title}"\n{extra_fm}---\n\n{body}'


class TestDetermineEvidenceLevelNewModel(unittest.TestCase):
    def _level(self, body: str, *, has_abstract: bool = False, extra_fm: str = ""):
        info = lib_notes.analyze_note_content(body)
        info.update({"note_type": "", "generated_by": "", "source_kind": ""})
        return lib_notes.determine_evidence_level(has_abstract, info)

    def test_title_only_is_none(self):
        self.assertEqual(self._level(""), ("none", "note has no excerpts or points"))

    def test_points_only_is_partial(self):
        self.assertEqual(self._level("## 要点\n摘要够用。\n"),
                         ("partial", "points only"))


    def test_excerpt_page_is_full(self):
        self.assertEqual(
            self._level("## 摘录\n- **p.12**｜源侧命题：某事实\n  > 原文。\n"),
            ("full", "excerpt p.12"))

    def test_excerpt_page_range_is_full(self):
        self.assertEqual(
            self._level("## 摘录\n- **p.12-13**｜源侧命题：某事实\n  > 原文。\n"),
            ("full", "excerpt p.12-13"))

    def test_excerpt_url_is_full(self):
        self.assertEqual(
            self._level("## 摘录\n- **https://example.com/a**｜源侧命题：某事实\n  > 原文。\n"),
            ("full", "excerpt https://example.com/a"))

    def test_excerpt_abstract_only_is_partial(self):
        self.assertEqual(
            self._level("## 摘录\n- **abstract**｜源侧命题：某事实\n  > 摘要原文。\n"),
            ("partial", "excerpt abstract only"))

    def test_full_text_cache_is_full(self):
        self.assertEqual(
            self._level("## 全文\n整篇缓存。\n"),
            ("full", "full text cached"))

    def test_full_text_with_points_is_full(self):
        """全文（逐字原文）优先于要点：等级看读到了什么，不因没写摘录而降级。"""
        self.assertEqual(
            self._level("## 要点\n概述。\n## 全文\n整篇逐字缓存。\n"),
            ("full", "full text cached"))

    def test_mixed_excerpts_with_one_page_is_full(self):
        body = ("## 摘录\n- **abstract**｜源侧命题：甲\n  > 摘要。\n"
                "- **p.3**｜源侧命题：乙\n  > 原文。\n")
        self.assertEqual(self._level(body), ("full", "excerpt p.3"))


class TestDetermineEvidenceLevelLegacy(unittest.TestCase):
    def test_legacy_evidence_card_pdf_is_full(self):
        info = {"note_type": "evidence_card", "generated_by": "card_extract",
                "source_kind": "pdf"}
        self.assertEqual(lib_notes.determine_evidence_level(False, info),
                         ("full", "evidence card from pdf"))

    def test_legacy_concept_note_is_partial(self):
        info = {"note_type": "concept_note", "generated_by": "ai_summary",
                "source_kind": ""}
        self.assertEqual(lib_notes.determine_evidence_level(False, info),
                         ("partial", "concept note (AI summary, not original text)"))

    def test_legacy_full_text_is_full(self):
        info = {"note_type": "full_text", "generated_by": "pdf_extract",
                "source_kind": ""}
        self.assertEqual(lib_notes.determine_evidence_level(False, info),
                         ("full", "full note available"))


class TestBuildNotesIndex(unittest.TestCase):
    def test_new_format_analysis_is_indexed(self):
        tmp = _copy_fixture()
        try:
            _clear_notes(tmp)
            (tmp / "references" / "notes" / "Smith2020.md").write_text(
                _note("## 要点\n概述。\n## 摘录\n- **p.12**｜源命题：甲\n  > 原文。\n"),
                encoding="utf-8")
            idx = lib_notes.build_notes_index(tmp / "references" / "notes", tmp)
            self.assertEqual(idx["Smith2020"]["note_type"], "")
            self.assertTrue(idx["Smith2020"]["has_points"])
            self.assertEqual([e["loc"] for e in idx["Smith2020"]["excerpts"]], ["p.12"])
            self.assertEqual(idx["Smith2020"]["full_excerpt_locs"], ["p.12"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestEvidenceCardTrigger(unittest.TestCase):
    def _check(self, note: str):
        tmp = _copy_fixture()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        _clear_notes(tmp)
        (tmp / "references" / "notes" / "Smith2020.md").write_text(note, encoding="utf-8")
        _write_paper(tmp, "# 1\n正文 @Smith2020。\n")
        return check.check_evidence_card(_ctx_for(tmp))

    def test_excerpt_section_triggers_without_old_fields(self):
        cr = self._check(_note("## 摘录\n- **p.12**｜源命题：甲\n  > 原文。\n"))
        self.assertEqual(cr.error_items, [], f"新格式摘录应合格: {cr.error_items}")

    def test_missing_locator_is_error(self):
        cr = self._check(_note("## 摘录\n- 没有位置\n  > 原文。\n"))
        self.assertTrue(any("缺位置" in e["message"] for e in cr.error_items),
                        f"缺位置应报错: {cr.error_items}")

    def test_missing_verbatim_quote_is_error(self):
        cr = self._check(_note("## 摘录\n- **p.12**｜源命题：甲\n"))
        self.assertTrue(any("缺原文" in e["message"] for e in cr.error_items),
                        f"缺逐字原文应报错: {cr.error_items}")

    def test_support_and_boundary_not_required(self):
        cr = self._check(_note("## 摘录\n- **p.12**\n  > 原文。\n"))
        self.assertEqual(cr.error_items, [], f"源侧命题/边界可选: {cr.error_items}")

    def test_note_without_excerpt_section_not_blamed(self):
        cr = self._check(_note("## 要点\n只有概述。\n"))
        self.assertEqual(cr.error_items, [], f"无摘录笔记不应报缺证据卡: {cr.error_items}")

    def test_empty_excerpt_section_is_error(self):
        cr = self._check(_note("## 摘录\n\n## 要点\n概述。\n"))
        self.assertTrue(any("摘录区为空" in e["message"] for e in cr.error_items),
                        f"空摘录区应报错: {cr.error_items}")


class TestNotesArchive(unittest.TestCase):
    """未引用笔记归档到 references/notes-archive/，不参与活跃笔记检查。"""

    def test_archive_is_not_scanned_as_active_note(self):
        tmp = _copy_fixture()
        try:
            _clear_notes(tmp)
            notes = tmp / "references" / "notes"
            (notes / "Smith2020.md").write_text(_note("## 要点\n概述。\n"), encoding="utf-8")
            archive = tmp / "references" / "notes-archive"
            archive.mkdir(parents=True, exist_ok=True)
            (archive / "Archived2020.md").write_text(
                '---\ntitle: "Archived"\nnote_type: "full_text"\n---\n正文。\n',
                encoding="utf-8")

            idx = lib_notes.build_notes_index(notes, tmp)
            self.assertNotIn("Archived2020", idx, "归档目录不应进入活跃笔记索引")

            bib = ("@article{Smith2020, title={T}, author={S}, year={2020}, journal={J}}\n")
            (tmp / "write" / "references.bib").write_text(bib, encoding="utf-8")
            ctx = _ctx_for(tmp)
            closure = check.check_notes_bib_closure(ctx)
            self.assertEqual(closure.error_items, [],
                             f"归档笔记不应被当成孤儿笔记: {closure.error_items}")
            flat = check.check_notes_flatness(ctx)
            self.assertEqual(flat.error_items, [],
                             f"归档目录是 notes/ 的兄弟目录，不应触发子目录报错: {flat.error_items}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
