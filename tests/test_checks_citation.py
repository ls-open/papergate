"""检查正确性测试 —— 引用与文献库检查（check_references 模块）逐检查 GOOD/BAD 对。

每个目标检查给一对（或一组）用例，断言 error_items 空(GOOD)/非空含特征文案(BAD)。
原先散落在 test_checks_correctness.py / round3/4/6/9/10 的引用期检查在此集中，已去重
（例如 bib_duplicate_citekeys、notes_frontmatter、citation_bidirectional 曾跨多文件重复）。
"""
import pytest
import re
import shutil
import subprocess
import unittest
from pathlib import Path

_PAPERGATE = Path(__file__).resolve().parent.parent
import check # noqa: E402
import check_references  # noqa: E402
import lib_common  # noqa: E402

from _support import DEMO_FIXTURE as FIXTURE, clear_notes as _clear_notes, copy_fixture as _copy_fixture, ctx_for as _ctx_for, git_init as _git_init, write_paper as _write_paper  # noqa: E402

pytestmark = pytest.mark.stage_references

_BIB_GOOD = """@article{Smith2020,
  title = {Good Work},
  author = {Smith, A.},
  year = {2020},
  journal = {J. Test}
}
@article{Jones2021,
  title = {Other Work},
  author = {Jones, B.},
  year = {2021},
  journal = {J. Test}
}
"""

_BIB_DUP = """@article{Smith2020,
  title = {A}, author = {X}, year = {2020}, journal = {J}
}
@article{Smith2020,
  title = {B}, author = {Y}, year = {2021}, journal = {J}
}
@article{Jones2021,
  title = {C}, author = {Z}, year = {2022}, journal = {J}
}
"""

_BIB_NO_JOURNAL = """@article{Smith2020,
  title = {Good Work},
  author = {Smith, A.},
  year = {2020}
}
"""

_BIB5 = """@article{A, title = {A}, author = {X}, year = {2020}, journal = {J}}
@article{B, title = {B}, author = {Y}, year = {2021}, journal = {J}}
@article{C, title = {C}, author = {Z}, year = {2022}, journal = {J}}
@article{D, title = {D}, author = {W}, year = {2023}, journal = {J}}
@article{E, title = {E}, author = {V}, year = {2024}, journal = {J}}
"""

_NOTE_GOOD = """---
title: "Good Note"
source: "Smith2020"
citekey: "Good2020"
note_type: "full_text"
generated_by: "pdf_extract"
source_words: 1000
---
正文内容。
"""

_NOTE_BAD = """---
title: "Bad Note"
citekey: "Bad2020"
note_type: "concept_note"
generated_by: "ai_summary"
---
正文内容（缺少 source 字段）。
"""

_PAPER_GHOST = """# Sample Paper

## Introduction

We cite a real entry [@Smith2020] and a ghost entry [@Ghost2022].

## References
"""

class TestBibDuplicateCitekeys(unittest.TestCase):
    def test_good_no_duplicate(self):
        ctx = _ctx_for(FIXTURE)
        cr = check.check_bib_duplicate_citekeys(ctx)
        self.assertEqual(cr.error_items, [], f"无重复 citekey 不应报错: {cr.error_items}")

    def test_bad_duplicate_detected(self):
        tmp = _copy_fixture()
        try:
            ctx = _ctx_for(tmp)
            ctx.bib_file.write_text(_BIB_DUP, encoding="utf-8")
            cr = check.check_bib_duplicate_citekeys(ctx)
            self.assertTrue(cr.error_items, "重复 citekey 必须报错（Pandoc 会静默覆盖）")
            self.assertTrue(any("Smith2020" in e["message"] for e in cr.error_items))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

class TestCitationBidirectional(unittest.TestCase):
    def test_good_bidirectional_passes(self):
        ctx = _ctx_for(FIXTURE)
        cr = check.check_citation_bidirectional(ctx)
        self.assertEqual(cr.error_items, [], f"双向引用一致不应报错: {cr.error_items}")

    def test_bad_citation_missing_in_bib_fails(self):
        tmp = _copy_fixture()
        try:
            _write_paper(tmp, _PAPER_GHOST)
            ctx = _ctx_for(tmp)
            cr = check.check_citation_bidirectional(ctx)
            self.assertTrue(cr.error_items, "引用 bib 中不存在的 @Ghost2022 必须报错")
            self.assertTrue(any("Ghost2022" in e["message"] for e in cr.error_items))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

class TestCitationBodyScope(unittest.TestCase):
    def test_key_only_in_references_is_not_a_body_citation(self):
        """只在参考文献区出现的 @key 不算正文引用（所有正文引用集合先切 References）。"""
        tmp = _copy_fixture()
        _write_paper(tmp, "# T\n\n## I\n\nReal [@Smith2020].\n\n"
                         "## References\n@Jones2021\n")
        cr = check.check_citation_bidirectional(_ctx_for(tmp))
        detail = next(d for d in cr.details if "paper_citations" in d)
        self.assertEqual(detail["paper_citations"], ["Smith2020"],
                         f"参考文献区的 @Jones2021 不应算正文引用: {detail}")

    def test_comment_references_heading_does_not_truncate_body(self):
        """注释里独占一行的 `# References` 不能截断正文（先掩码再切分）。"""
        tmp = _copy_fixture()
        _write_paper(tmp, "# T\n\n## I\n\n<!--\n# References\n-->\n\n"
                         "After comment [@Smith2020].\n")
        cr = check.check_citation_bidirectional(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"注释后的引用不应丢失: {cr.error_items}")
        detail = next(d for d in cr.details if "paper_citations" in d)
        self.assertIn("Smith2020", detail["paper_citations"])


class TestCitationBidirectionalEarlyDraft(unittest.TestCase):
    # 候选库范围（FW-2）：由固定 10% 改为 [warn 0.50, error 0.85]
    # 1 个被引 + 15 个未引用 → 94% 未引用，远超 error 阈值 0.85
    _BIB_CANDIDATE_BLOAT = (
        "@article{Smith2020, title={T}, author={S}, year={2020}, journal={J}}\n"
        + "".join(
            f"@article{{Unused{i}, title={{U{i}}}, author={{X}}, year={{202{i}}}, journal={{J}}\n"
            for i in range(1, 16)
        )
    )

    def _write_short(self, tmp):
        # 早期草稿：正文 < 2000 词
        _write_paper(tmp, "# T\n\n## I\n\nx [@Smith2020]\n\n## References\n")

    def _write_long(self, tmp):
        # 成熟稿：正文 >= 2000 词
        long_body = "\n".join(f"word{i}" for i in range(2200))
        _write_paper(tmp, f"# Title\n\n## Introduction\n\n{long_body}\n\n## References\n")

    def test_early_draft_candidate_bloat_warns(self):
        tmp = _copy_fixture()
        try:
            (tmp / "write" / "references.bib").write_text(self._BIB_CANDIDATE_BLOAT, encoding="utf-8")
            self._write_short(tmp)
            cr = check.check_citation_bidirectional(_ctx_for(tmp))
            self.assertFalse(cr.error_items, f"早期草稿候选库注水应不阻塞: {cr.error_items}")
            self.assertTrue(any("候选库偏大" in w["message"] for w in cr.warning_items),
                            "早期草稿候选库注水应告警(major)")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_mature_candidate_bloat_fails(self):
        tmp = _copy_fixture()
        try:
            (tmp / "write" / "references.bib").write_text(self._BIB_CANDIDATE_BLOAT, encoding="utf-8")
            self._write_long(tmp)
            cr = check.check_citation_bidirectional(_ctx_for(tmp))
            self.assertTrue(cr.error_items, "成熟稿候选库注水必须报错")
            self.assertTrue(any("候选库过大" in e["message"] for e in cr.error_items))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_mature_working_library_warns_not_fails(self):
        # 工作库常态：1 被引 + 2 未引 = 67% 未引，落在 (warn 0.50, error 0.85] 区间
        bib = (
            "@article{Smith2020, title={T}, author={S}, year={2020}, journal={J}}\n"
            "@article{Unused1, title={U1}, author={X}, year={2021}, journal={J}}\n"
            "@article{Unused2, title={U2}, author={Y}, year={2022}, journal={J}}\n"
        )
        tmp = _copy_fixture()
        try:
            (tmp / "write" / "references.bib").write_text(bib, encoding="utf-8")
            body = "\n".join(f"word{i}" for i in range(2200))
            _write_paper(tmp, f"# Title\n\n## Introduction\n\nSmith2020 shows X [@Smith2020]. {body}\n\n## References\n")
            cr = check.check_citation_bidirectional(_ctx_for(tmp))
            self.assertFalse(cr.error_items, f"工作库 67% 未引应不阻塞: {cr.error_items}")
            self.assertTrue(
                any("候选库偏大(工作库常态)" in w["message"] for w in cr.warning_items),
                "工作库 67% 未引应给 warn 区间提示",
            )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

class TestNotesFrontmatter(unittest.TestCase):
    def test_good_no_note_files(self):
        tmp = _copy_fixture()
        _clear_notes(tmp)
        cr = check.check_notes_frontmatter(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], f"无笔记文件不应报错: {cr.error_items}")

    def test_good_valid_note_passes(self):
        tmp = _copy_fixture()
        try:
            _clear_notes(tmp)
            (tmp / "references" / "notes" / "Good2020.md").write_text(_NOTE_GOOD, encoding="utf-8")
            ctx = _ctx_for(tmp)
            cr = check.check_notes_frontmatter(ctx)
            self.assertEqual(cr.error_items, [], f"6 字段齐全且值合法的笔记不应报错: {cr.error_items}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_good_lang_zh_passes(self):
        # lang: zh 合法（文献语言字段，Zotero 同步时从 bib language 填入）
        tmp = _copy_fixture()
        try:
            _clear_notes(tmp)
            note = _NOTE_GOOD.replace("source_words: 1000\n", 'source_words: 1000\nlang: "zh"\n')
            (tmp / "references" / "notes" / "Good2020.md").write_text(note, encoding="utf-8")
            cr = check.check_notes_frontmatter(_ctx_for(tmp))
            self.assertEqual(cr.error_items, [], f"lang: zh 应合法: {cr.error_items}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_bad_lang_invalid_fails(self):
        # lang 取值非法（如 fr）必须报错
        tmp = _copy_fixture()
        try:
            _clear_notes(tmp)
            note = _NOTE_GOOD.replace("source_words: 1000\n", 'source_words: 1000\nlang: "fr"\n')
            (tmp / "references" / "notes" / "Good2020.md").write_text(note, encoding="utf-8")
            cr = check.check_notes_frontmatter(_ctx_for(tmp))
            self.assertTrue(cr.error_items, "lang 非法值必须报错")
            self.assertTrue(any("lang" in e["message"] for e in cr.error_items))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_new_format_title_only_passes(self):
        """新模型只强制 title；source/doi 与旧格式字段都可缺省。"""
        tmp = _copy_fixture()
        try:
            _clear_notes(tmp)
            note = '---\ntitle: "Title Only"\n---\n\n## 要点\n只有一条概述。\n'
            (tmp / "references" / "notes" / "Bad2020.md").write_text(note, encoding="utf-8")
            ctx = _ctx_for(tmp)
            cr = check.check_notes_frontmatter(ctx)
            self.assertEqual(cr.error_items, [], f"title-only 笔记不应报错: {cr.error_items}")

            note_no_source = _NOTE_BAD  # 缺 source，但 title 在
            (tmp / "references" / "notes" / "Bad2020.md").write_text(note_no_source, encoding="utf-8")
            cr = check.check_notes_frontmatter(_ctx_for(tmp))
            self.assertEqual(cr.error_items, [], f"source 已可选，不应报缺字段: {cr.error_items}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_missing_title_fails(self):
        tmp = _copy_fixture()
        try:
            _clear_notes(tmp)
            note = '---\nsource: "Smith (2020)."\n---\n\n## 要点\n概述。\n'
            (tmp / "references" / "notes" / "Bad2020.md").write_text(note, encoding="utf-8")
            cr = check.check_notes_frontmatter(_ctx_for(tmp))
            self.assertTrue(cr.error_items, "缺 title 必须报错")
            self.assertTrue(any("`title`" in e["message"] for e in cr.error_items))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_good_concept_note_without_source_words_passes(self):
        # concept_note（ai_summary）不需要 source_words
        tmp = _copy_fixture()
        try:
            _clear_notes(tmp)
            note = (_NOTE_GOOD.replace('note_type: "full_text"', 'note_type: "concept_note"')
                              .replace('generated_by: "pdf_extract"', 'generated_by: "ai_summary"')
                              .replace("source_words: 1000\n", ""))
            (tmp / "references" / "notes" / "Good2020.md").write_text(note, encoding="utf-8")
            cr = check.check_notes_frontmatter(_ctx_for(tmp))
            self.assertEqual(cr.error_items, [], f"合法 concept_note 不应报错: {cr.error_items}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_unquoted_yaml_strings_and_custom_fields_pass(self):
        # 放宽格式洁癖：合法 YAML 裸字符串与自定义字段不应阻塞写作
        tmp = _copy_fixture()
        try:
            _clear_notes(tmp)
            note = "---\ntitle: Plain Title\ntags: [demo]\n---\n\n## 要点\n概述。\n"
            (tmp / "references" / "notes" / "Good2020.md").write_text(note, encoding="utf-8")
            cr = check.check_notes_frontmatter(_ctx_for(tmp))
            self.assertEqual(cr.error_items, [], f"合法 YAML 不应报错: {cr.error_items}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_bad_literal_unicode_escape_fails(self):
        # 字符串字段值出现字面 unicode 转义（生成 bug 痕迹，如 50–80）必须报错；
        # PyYAML 会解释双引号内的 \uXXXX，因此检查必须基于原始文本
        tmp = _copy_fixture()
        try:
            _clear_notes(tmp)
            note = _NOTE_GOOD.replace(
                'source: "Smith2020"', 'source: "Smith (2020). Pages 50\\u201380."'
            )
            (tmp / "references" / "notes" / "Good2020.md").write_text(note, encoding="utf-8")
            cr = check.check_notes_frontmatter(_ctx_for(tmp))
            self.assertTrue(cr.error_items, "字面 unicode 转义必须报错")
            self.assertTrue(
                any("unicode 转义" in e["message"] for e in cr.error_items),
                f"报错应指出字面转义问题: {cr.error_items}",
            )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

class TestNotesBibClosure(unittest.TestCase):
    _BIB_SMITH = """@article{Smith2020,
  title = {Good Work},
  author = {Smith, A.},
  year = {2020},
  journal = {J. Test}
}
"""

    def test_good_citekey_in_bib_passes(self):
        tmp = _copy_fixture()
        try:
            _clear_notes(tmp)
            (tmp / "references" / "notes" / "Smith2020.md").write_text("# note\n", encoding="utf-8")
            (tmp / "write" / "references.bib").write_text(self._BIB_SMITH, encoding="utf-8")
            ctx = _ctx_for(tmp)
            cr = check.check_notes_bib_closure(ctx)
            self.assertEqual(cr.error_items, [], f"笔记 citekey 在 bib 中存在不应报错: {cr.error_items}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_bad_orphan_note_fails(self):
        tmp = _copy_fixture()
        try:
            _clear_notes(tmp)
            (tmp / "references" / "notes" / "Orphan999.md").write_text("# orphan\n", encoding="utf-8")
            # bib 非空但不含 Orphan999 → 孤儿笔记应报错（空 bib 时该检查直接放行）
            (tmp / "write" / "references.bib").write_text(self._BIB_SMITH, encoding="utf-8")
            ctx = _ctx_for(tmp)
            cr = check.check_notes_bib_closure(ctx)
            self.assertTrue(cr.error_items, "孤儿笔记（citekey 不在 bib）必须报错")
            self.assertTrue(any("孤儿" in e["message"] for e in cr.error_items))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

class TestNotesFlatness(unittest.TestCase):
    def test_good_flat_notes_passes(self):
        tmp = _copy_fixture()
        try:
            notes = tmp / "references" / "notes"
            notes.mkdir(parents=True, exist_ok=True)
            (notes / "Smith2020.md").write_text("# note\n", encoding="utf-8")
            ctx = _ctx_for(tmp)
            cr = check.check_notes_flatness(ctx)
            self.assertEqual(cr.error_items, [], f"notes 扁平（仅 .md 文件）不应报错: {cr.error_items}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_bad_subdir_fails(self):
        tmp = _copy_fixture()
        try:
            notes = tmp / "references" / "notes"
            notes.mkdir(parents=True, exist_ok=True)
            (notes / "sub").mkdir()
            ctx = _ctx_for(tmp)
            cr = check.check_notes_flatness(ctx)
            self.assertTrue(cr.error_items, "notes 下出现子目录必须报错")
            self.assertTrue(any("子目录" in e["message"] for e in cr.error_items))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

# ── P1 补充：引用期其余多阶段检查 ──

_BIB_ABSTRACT = """@article{Smith2020,
  title = {Good Work}, author = {Smith, A.}, year = {2020}, journal = {J. Test},
  abstract = {This is an abstract.}
}
"""

_BIB_NO_ABSTRACT = """@article{Smith2020,
  title = {Good Work}, author = {Smith, A.}, year = {2020}, journal = {J. Test}
}
"""

_NOTE_FULL = """---
title: "Good Note"
source: "Smith2020"
citekey: "Smith2020"
note_type: "full_text"
generated_by: "pdf_extract"
source_words: 1000
---
## Abstract
Note abstract.

## Introduction
Body of intro.

## Method
Body of method.

## Results
Body of results.

## Discussion
Body of discussion.

## Conclusion
Body of conclusion.

## References
Some references.
"""

_NOTE_FULL_BAD = """---
title: "Bad Note"
source: "Smith2020"
citekey: "Smith2020"
note_type: "full_text"
generated_by: "pdf_extract"
source_words: 1000
---
## Introduction
Only intro, missing other IMRaD sections.
"""

_NOTE_FULL_NO_ANCHOR = """---
title: "No Anchor Note"
source: "Smith2020"
citekey: "Smith2020"
note_type: "full_text"
generated_by: "pdf_extract"
source_words: 1000
---
Raw extracted text without any structured section headings.
"""

class TestBibGitTracked(unittest.TestCase):
    def test_untracked_bib_fails(self):
        tmp = _copy_fixture()
        _git_init(tmp)
        # 将 references.bib 从 git 暂存区移出作为未跟踪文件
        rel_bib = "write/references.bib"
        subprocess.run(["git", "rm", "--cached", "-f", rel_bib], cwd=str(tmp), capture_output=True)
        ctx = _ctx_for(tmp)
        cr = check.check_bib_git_tracked(ctx)
        self.assertTrue(cr.error_items, "未被 Git 跟踪的 references.bib 必须报错")
        self.assertTrue(any("未被 Git 跟踪" in e["message"] for e in cr.error_items))

    def test_tracked_bib_passes(self):
        tmp = _copy_fixture()
        _git_init(tmp)
        subprocess.run(["git", "add", "write/references.bib"], cwd=str(tmp), capture_output=True)
        ctx = _ctx_for(tmp)
        cr = check.check_bib_git_tracked(ctx)
        self.assertEqual(cr.error_items, [], f"Git 跟踪保护下的 bib 不应报错: {cr.error_items}")

    def test_non_git_project_is_unverifiable_not_protected(self):
        """非 git 仓库时不得报「已纳入 Git 版本保护」——那是根本不存在的保证。"""
        tmp = _copy_fixture()  # 未 git init
        cr = check.check_bib_git_tracked(_ctx_for(tmp))
        self.assertEqual(cr.error_items, [], "非 git 项目不该臆断为 error")
        self.assertTrue(cr.unverifiable, f"应记未判定: {cr.unverifiable}")
        rendered = " ".join(cr.unverifiable + [str(d) for d in cr.details])
        self.assertNotIn("已纳入", rendered)
        self.assertIn("Git", cr.unverifiable[0])

_NOTE_NEW_EXCERPT = """---
title: "Good Note"
doi: "10.1/abc"
source: "Smith (2020). Good Note."
---
## 要点
This paper reports an effect.
## 摘录
- **p.12**｜源侧命题：解释缺失升高算法厌恶
  > Participants shown no explanation were 18 pp less likely to follow the advice.
"""


_CHINESE_NOTE = """---
title: "中文文献笔记"
source: "闫伟 (2026). 具身智能应用的隐私政策友好度评价研究. 农业图书情报学报."
citekey: "yanwei_privacy_2026"
note_type: "full_text"
generated_by: "pdf_extract"
source_words: 800
lang: "zh"
---
## 摘要
论文摘要。

## 引言
研究背景。

## 方法
研究方法。

## 结果
研究结果。

## 讨论
讨论内容。

## 结论
研究结论。

## 参考文献
[1] 参考文献内容。
"""

_CHINESE_NOTE_NO_LANG = _CHINESE_NOTE.replace('lang: "zh"\n', '')

def _set_project_lang(tmp: Path, lang: str) -> None:
    cfg = tmp / ".papergate_config"
    text = cfg.read_text(encoding="utf-8")
    if "primary_language" in text:
        text = re.sub(r"primary_language\s*=.*", f"primary_language = {lang}", text)
    else:
        text = text.replace("[project]", f"[project]\nprimary_language = {lang}", 1)
    cfg.write_text(text, encoding="utf-8")

_BODY = ("The study reports a controlled experiment with three conditions and sixty participants recruited from a local university. Dependent measures include reaction time in milliseconds, error rate, subjective workload on a seven-point scale, and a short post-task questionnaire administered at the end of the session. All sessions were conducted in a single laboratory under constant lighting."
         " ")

_NOTE_GIST_FULL = f"""---
title: Annotated Paper
citekey: annotated_paper_2021
note_type: full_text
generated_by: pdf_extract
source_words: 1200
---

# Annotated Paper

## Abstract

This is the abstract.

## 1. Introduction

> 本节：交代研究背景与问题。

{_BODY}

### 1.1 Sub

> 本节：子节的方法说明。

{_BODY}

## References

[1] Something.
"""

_NOTE_GIST_LEGACY = f"""---
title: Legacy Paper
citekey: legacy_paper_2019
note_type: full_text
generated_by: pdf_extract
source_words: 1200
---

# Legacy Paper

## Abstract

Abstract text.

## 1. Introduction

No gist here.

{_BODY}

## References

[1] Something.
"""

_NOTE_GIST_PARTIAL = f"""---
title: Half Done Paper
citekey: half_done_2022
note_type: full_text
generated_by: pdf_extract
source_words: 1200
---

# Half Done Paper

## Abstract

Abstract text.

## 1. Introduction

> 本节：交代研究背景与问题。

{_BODY}

## 2. Method

Missing gist on purpose.

{_BODY}

## References

[1] Something.
"""

_CONCEPT_BODY = (
    "这篇概念笔记记录该领域的概念框架与研究脉络，梳理核心贡献、关键发现、"
    "方法学取向与适用边界，并标注与本文研究问题的关联点，供写作时快速定位可用论点，"
    "不承担逐节摘要导航的职责，故各节正文写足字数以免因正文过短而落空判据。"
)

_NOTE_GIST_CONCEPT = """---
title: Concept Only
citekey: concept_only_2020
note_type: concept_note
generated_by: ai_summary
---

# Concept Only

## 核心贡献

""" + _CONCEPT_BODY + """

## 关键发现

""" + _CONCEPT_BODY + """
"""
class TestPdfsNaming(unittest.TestCase):
    def test_good_pdf_matches_bib(self):
        tmp = _copy_fixture()
        try:
            _clear_notes(tmp)  # 只测 pdfs 部分，避免 fixture 坏笔记干扰
            ctx = _ctx_for(tmp)
            ctx.pdfs_dir.mkdir(parents=True, exist_ok=True)
            (ctx.pdfs_dir / "Smith2020.pdf").write_text("x", encoding="utf-8")
            cr = check.check_notes_bib_closure(ctx)
            self.assertEqual(cr.error_items, [], f"PDF 文件名=citekey 不应报错: {cr.error_items}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_bad_orphan_pdf_fails(self):
        tmp = _copy_fixture()
        try:
            _clear_notes(tmp)
            ctx = _ctx_for(tmp)
            ctx.pdfs_dir.mkdir(parents=True, exist_ok=True)
            (ctx.pdfs_dir / "Ghost999.pdf").write_text("x", encoding="utf-8")
            cr = check.check_notes_bib_closure(ctx)
            self.assertTrue(cr.error_items, "PDF 文件名不在 bib 必须报错（孤儿 PDF）")
            self.assertTrue(any("孤儿" in e["message"] for e in cr.error_items))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

def _write_density_paper(path: Path, counts: dict):
    """构造 paper.md，counts: 章节号(1-6) -> 该章引用键数。"""
    titles = {1: "Introduction", 2: "Related Work", 3: "Methods",
              4: "Results", 5: "Discussion", 6: "Conclusion"}
    lines = []
    for sec in range(1, 7):
        lines.append(f"## {sec}. {titles[sec]}")
        for i in range(counts.get(sec, 0)):
            lines.append(f"Statement [@c{sec}_{i}].")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")

class TestChapterExtractionReverseFixes(unittest.TestCase):
    def test_extract_excludes_subsections(self):
        import lib_common
        content = (
            "# 2. Literature Review\n"
            "## 2.1 Sub A\n"
            "Cite [@a2020].\n"
            "## 2.2 Sub B\n"
            "Cite [@b2021].\n"
            "# 3. Methods\n"
        )
        chapters = lib_common.extract_chapter_citations(content)
        self.assertIn("§2", chapters)
        self.assertNotIn("§2.1", chapters, "子节不应被拆成独立章")
        self.assertIn("a2020", chapters["§2"]["citekeys"])
        self.assertIn("b2021", chapters["§2"]["citekeys"])

if __name__ == "__main__":
    unittest.main()


class TestNoteTitleVsBib(unittest.TestCase):
    """笔记 title 与 bib 对照——**标题错了就是张冠李戴**。

    动因：2026-09 实测 `meyer_noise_2019` 的 frontmatter title/source 写的是另一篇论文
    （Transportation Research Part F, 79, 215-228），正文/PDF/bib 三者一致。
    标题写错不会被任何既有检查发现，而据它做的判定会跟着一起错。

    夹具用**真实长度的标题**：判据是字符级相似度，短标题会把一点小增删放大成大幅掉分
    （"Smith2020 Title" 加个版次就掉到 0.7），那是夹具失真，不是判据要处理的情形。
    """

    _BIB_NOTE = "Smith2020"
    _BIB_TITLE = ("Exploring the determinants of review latency in collaborative "
                  "document editing workflows")

    _TMPL = ('---\ntitle: "{title}"\nsource: "x"\ncitekey: "{citekey}"\n'
             'note_type: "concept_note"\ngenerated_by: "ai_summary"\n---\n\n# H\n\nbody\n')

    def _run(self, *notes, bib_title=None):
        tmp = _copy_fixture()
        _clear_notes(tmp)
        bib = tmp / "write" / "references.bib"
        bib.write_text(
            re.sub(r"(@article\{%s,[^}]*?title\s*=\s*)\{[^}]*\}" % self._BIB_NOTE,
                   lambda m: m.group(1) + "{" + (bib_title or self._BIB_TITLE) + "}",
                   bib.read_text(encoding="utf-8"), count=1, flags=re.S),
            encoding="utf-8")
        for citekey, title in notes:
            (tmp / "references" / "notes" / f"{citekey}.md").write_text(
                self._TMPL.format(title=title, citekey=citekey), encoding="utf-8")
        return check.check_notes_frontmatter(_ctx_for(tmp))

    def _drift(self, cr):
        for d in cr.details:
            if "hard" in d:
                return d
        return None

    def test_matching_title_passes(self):
        cr = self._run((self._BIB_NOTE, self._BIB_TITLE))
        self.assertIsNone(self._drift(cr), f"一致不应报: {cr.warning_items}")

    def test_bibtex_case_braces_do_not_count_as_drift(self):
        """bib 侧带大小写保护花括号是常态（全库 139 条），不得因此报警。"""
        cr = self._run((self._BIB_NOTE, self._BIB_TITLE.replace("review", "{Review}")))
        self.assertIsNone(self._drift(cr))

    def test_typographic_variants_do_not_count_as_drift(self):
        cr = self._run((self._BIB_NOTE, self._BIB_TITLE.replace("editing", "editing\u2014")))
        self.assertIsNone(self._drift(cr))

    def test_different_paper_is_flagged_hard(self):
        """另一篇论文的标题 → 归入"疑似张冠李戴"，点名。"""
        cr = self._run((self._BIB_NOTE, "A meta-analysis of soil carbon sequestration in boreal forests"))
        d = self._drift(cr)
        self.assertIsNotNone(d, "不同论文应被报")
        self.assertEqual([r["file"] for r in d["hard"]], ["Smith2020.md"])

    def test_minor_wording_difference_is_not_named(self):
        """同一篇的措辞微差不点名——实测 13 处里 6 处属此类，点名即噪声。"""
        cr = self._run((self._BIB_NOTE, self._BIB_TITLE + " (Second Edition)"))
        d = self._drift(cr)
        self.assertIsNotNone(d, "有差异仍应记录（进 detail）")
        self.assertEqual(d["hard"], [], "微差不得进 hard")
        self.assertEqual(len(d["soft"]), 1)
        self.assertNotIn("Smith2020.md", cr.warning_items[0]["message"],
                         "微差不点名，否则就是刷屏")

    def test_reports_are_aggregated_into_one_warning(self):
        """多篇不一致只出一条汇总警告，不逐篇刷屏。"""
        cr = self._run((self._BIB_NOTE, "A meta-analysis of soil carbon in boreal forests"),
                       ("Jones2021", "Unrelated paper beta about marine biology"))
        self.assertEqual(len(cr.warning_items), 1, f"应聚合成一条: {cr.warning_items}")
        self.assertIn("2/2", cr.warning_items[0]["message"])

    def test_missing_bib_entry_is_not_flagged(self):
        """bib 里没有该 citekey 不归本项管（由 citation_bidirectional 负责）。"""
        cr = self._run(("NoSuchKey2099", "Whatever title"))
        self.assertIsNone(self._drift(cr))



class TestChapterPatternChineseNumerals(unittest.TestCase):
    """测试章节提取支持中文数字与汉字章节标记（如 ## 第一章 绪论，## 一、引言）。"""

    def test_extracts_chinese_chapters(self):
        text = (
            "## 第一章 绪论\n\n研究背景 @meyer_noise_2019。\n\n"
            "## 第二章 文献综述\n\n相关文献 @wu_sci-fi_2025。\n\n"
            "## 第三章 实证分析\n\n数据结果 @gong_2023。\n"
        )
        chapters = lib_common.extract_chapter_citations(text)
        self.assertIn("§1", chapters)
        self.assertIn("meyer_noise_2019", chapters["§1"]["citekeys"])
        self.assertIn("§2", chapters)
        self.assertIn("wu_sci-fi_2025", chapters["§2"]["citekeys"])
        self.assertIn("§3", chapters)
        self.assertIn("gong_2023", chapters["§3"]["citekeys"])

    def test_extracts_dunhao_chapters(self):
        text = (
            "# 一、引言\n\n正文 @meyer_noise_2019。\n\n"
            "# 二、理论背景\n\n正文 @wu_sci-fi_2025。\n"
        )
        chapters = lib_common.extract_chapter_citations(text)
        self.assertIn("§1", chapters)
        self.assertIn("§2", chapters)





# ── 证据卡：笔记只留六块骨架与摘录，细节回 PDF 读（note-guide.md §二） ──
_CARD_OK = """---
title: "Test Paper"
source: "Doe (2020). Test Paper. J. Test."
citekey: "doe_test_2020"
note_type: "evidence_card"
generated_by: "card_extract"
source_kind: "pdf"
generated_at: "2026-11-06"
lang: "en"
---

## 研究问题

解释缺失如何影响算法厌恶。

## 方法

两项实验，N = 412。

## 关键发现

解释缺失组采纳率下降 18 个百分点。

## 边界

样本为美国在线被试，不外推到线下情境。

## 摘录

- **p.12**｜支撑：解释缺失升高算法厌恶｜2026-11-06
  > Participants shown no explanation were 18 pp less likely to follow the algorithm's advice.

## 不该用来支撑

人群差异（本样本无跨文化比较）。
"""


class TestEvidenceCard(unittest.TestCase):
    """证据卡判据：六块齐、摘录带位置、被引文献至少一条实引原文。

    这几条是本轮设计的骨架——**位置字段是「以 PDF 为准」的机械保证**：
    没有 p.N／abstract／URL，摘录就回不到原文，等于又一份无来源的转录。
    """

    def _check(self, card: str = _CARD_OK, paper: str = "既有研究已证实这一点 @doe_test_2020。"):
        tmp = _copy_fixture(test_case=self)
        _clear_notes(tmp)
        (tmp / "references" / "notes" / "doe_test_2020.md").write_text(card, encoding="utf-8")
        _write_paper(tmp, paper)
        return check_references.check_evidence_card(_ctx_for(tmp))

    def test_complete_card_passes(self):
        cr = self._check()
        self.assertEqual(cr.error_items, [], f"合格证据卡不应报错: {cr.error_items}")

    def test_optional_sections_are_not_required(self):
        """新模型不再要求六块固定标题；只保留 `## 摘录` 也应合格。"""
        cr = self._check(_CARD_OK.replace("## 边界\n\n样本为美国在线被试，不外推到线下情境。\n\n", ""))
        self.assertEqual(cr.error_items, [], f"缺可选节不应报错: {cr.error_items}")

    def test_new_format_note_without_six_sections_passes(self):
        note = ('---\ntitle: "New Model"\n---\n\n'
                "## 摘录\n- **p.12**｜源侧命题：某事实\n  > Verbatim quote.\n")
        cr = self._check(note)
        self.assertEqual(cr.error_items, [], f"新格式只有 title + 摘录应合格: {cr.error_items}")

    def test_invalid_locator_is_error(self):
        cr = self._check(_CARD_OK.replace("**p.12**", "**第 12 页**"))
        self.assertTrue(cr.error_items, "无效摘录位置格式应报错")
        self.assertTrue(any("应为 p.N" in e["message"] for e in cr.error_items))

    def test_excerpt_without_quote_is_error(self):
        cr = self._check(_CARD_OK.replace(
            "  > Participants shown no explanation were 18 pp less likely to follow the algorithm's advice.\n", ""))
        self.assertTrue(cr.error_items, "摘录没有原文等于没有证据")
        self.assertTrue(any("缺原文" in e["message"] for e in cr.error_items))

    def test_support_and_boundary_are_optional(self):
        cr = self._check(_CARD_OK.replace("｜支撑：解释缺失升高算法厌恶", "｜源侧命题：随便看看"))
        self.assertEqual(cr.error_items, [], f"源侧命题不再是必填: {cr.error_items}")

    def test_new_format_missing_locator_is_error(self):
        note = ('---\ntitle: "No Loc"\n---\n\n'
                "## 摘录\n- ｜源侧命题：某事实\n  > Verbatim quote.\n")
        cr = self._check(note)
        self.assertTrue(cr.error_items, "摘录缺位置必须报错")
        self.assertTrue(any("缺位置" in e["message"] for e in cr.error_items),
                        f"报错应指出缺位置: {cr.error_items}")

    def test_empty_excerpt_section_is_error(self):
        cr = self._check(_CARD_OK.split("## 摘录")[0] + "## 摘录\n\n## 不该用来支撑\n\n人群差异。\n")
        self.assertTrue(cr.error_items, "被引文献的摘录区不能为空")
        self.assertTrue(any("摘录区为空" in e["message"] for e in cr.error_items))

    def test_text_layer_note_is_counted_not_blamed(self):
        """L0 文本层笔记是合法层级，不是「待转换的旧格式」——不报错也不报警。"""
        text_layer = "---\ntitle: \"T\"\nsource: \"D (2020).\"\ncitekey: \"doe_test_2020\"\n" \
                     "note_type: \"full_text\"\ngenerated_by: \"pdf_extract\"\n---\n\n# T\n\n正文。\n"
        cr = self._check(text_layer)
        self.assertEqual(cr.error_items, [], f"文本层笔记不应报错: {cr.error_items}")
        self.assertEqual(cr.warning_items, [], f"文本层笔记不应产生转换警告: {cr.warning_items}")

    def test_no_notes_dir_is_skipped(self):
        tmp = _copy_fixture(test_case=self)
        (tmp / "write" / "paper.md").write_text("正文 @doe_test_2020。", encoding="utf-8")
        shutil.rmtree(tmp / "references" / "notes")
        cr = check_references.check_evidence_card(_ctx_for(tmp))
        self.assertTrue(cr.skipped_items, "无 notes 目录应报「未启用」而不是通过")
