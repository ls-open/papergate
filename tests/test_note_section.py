"""note_section.py 入口契约与 lib_common 标题/节摘要测试。"""
import subprocess
import sys
import unittest
from pathlib import Path

import pytest

_PAPERGATE = Path(__file__).resolve().parent.parent
_TOOLS = _PAPERGATE / "tools"
import lib_common as lc  # noqa: E402
import note_section as ns  # noqa: E402

pytestmark = pytest.mark.skills


_NOTE = """---
title: Test Paper
citekey: test_paper_2020
note_type: full_text
generated_by: pdf_extract
---

# Introduction

This paper uses MANOVA for analysis.

## Method

> 本节：用 PROCESS 宏做中介检验，bootstrap 5000 次。

The PROCESS macro was used for mediation.

### Sub section

> 本节：报告 bootstrap 置信区间与效应量。

Detailed bootstrap confidence intervals are reported.

> 本节：这行在段的中间，不是节摘要——不应被认作本节的摘要。

## Results

MANOVA showed significant effects.
"""


class TestListHeadings(unittest.TestCase):
    def test_list_headings_levels(self):
        _, body = ns.split_frontmatter(_NOTE)
        headings = lc.list_headings(body)
        self.assertEqual(headings[0].level, 1)
        self.assertEqual(headings[0].title, "Introduction")
        self.assertIsNone(headings[0].gist)
        self.assertEqual(headings[1].level, 2)
        self.assertEqual(headings[1].title, "Method")
        self.assertEqual(headings[1].gist, "用 PROCESS 宏做中介检验，bootstrap 5000 次。")
        self.assertEqual(headings[2].level, 3)
        self.assertEqual(headings[2].title, "Sub section")

    def test_gist_only_at_section_start(self):
        """段中出现的 `> 本节：` 不得被认作本节的摘要。"""
        _, body = ns.split_frontmatter(_NOTE)
        headings = lc.list_headings(body)
        sub = next(h for h in headings if h.title == "Sub section")
        self.assertEqual(sub.gist, "报告 bootstrap 置信区间与效应量。")
        self.assertIsNone(next(h for h in headings if h.title == "Results").gist)

    def test_parse_gist_ignores_leading_blank_lines(self):
        self.assertEqual(lc.parse_gist("\n\n> 本节：只有这一行。\n正文"), "只有这一行。")

    def test_parse_gist_returns_none_without_gist(self):
        self.assertIsNone(lc.parse_gist("普通正文，没有摘要行。"))
        self.assertIsNone(lc.parse_gist(""))


class TestNoteCliContract(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run(
            [sys.executable, str(_TOOLS / "note_section.py"), *args],
            capture_output=True, text=True,
        )

    def test_no_args_exits_2(self):
        p = self._run()
        self.assertEqual(p.returncode, 2)
        self.assertIn("子命令", p.stdout)

    def test_help_exits_0_without_legacy_section(self):
        p = self._run("--help")
        self.assertEqual(p.returncode, 0)
        self.assertNotIn("低层兼容模式", p.stdout)
        self.assertNotIn("--abstract", p.stdout)

    def test_legacy_flags_exit_2(self):
        for flag in ("--at", "--abstract", "--list", "--search"):
            p = self._run(flag)
            self.assertEqual(p.returncode, 2)
            self.assertIn("未知子命令", p.stderr)
