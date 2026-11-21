"""物证契约：关键文件不在约定位置时必须报错，而不是让检查静默跳过。

这组测试锁的是一个真实的重构风险：框架里大量检查以「文件不存在 = 首次创建前
正常」跳过。路径一改（合并源稿与交付稿、修订目录迁入投稿包、投稿包换名），
那些检查不会报错，只会安静地不再检查——`check` 全绿，而实际没查。

本检查只做反向断言：物证一旦存在，就必须落在它该在的位置。
"""
import tempfile
import unittest
from pathlib import Path

import check  # noqa: E402

from _support import ctx_for  # noqa: E402

CONFIG = "[papergate]\npath = {pg}\n[project]\nname = demo-proj\n"


def _project(root: Path) -> Path:
    root = root / "demo-proj"
    (root / "write").mkdir(parents=True, exist_ok=True)
    framework = Path(check.__file__).resolve().parent.parent
    (root / ".papergate_config").write_text(CONFIG.format(pg=framework), encoding="utf-8")
    return root


def _touch(root: Path, rel: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x\n", encoding="utf-8")


class TestArtifactContract(unittest.TestCase):

    def _cr(self, root: Path):
        return check.check_artifact_contract(ctx_for(root))

    def test_contract_layout_passes(self):
        with tempfile.TemporaryDirectory() as d:
            root = _project(Path(d))
            for rel in (
                "write/paper.md",
                "write/research-plan.md",
                "review/revisions/R1/response_letter.md",
                "review/revisions/R1/revision.json",
                "review/revisions/R1/journal_letter.docx",
                "write/export/cur-psychol/submission_manuscript.md",
                "write/export/cur-psychol/submission_requirements.md",
                "write/export/cur-psychol/generation_log.md",
            ):
                _touch(root, rel)
            cr = self._cr(root)
            self.assertEqual(cr.errors, [], cr.errors)

    def test_response_letter_outside_revisions_is_error(self):
        """把回复信挪出 review/revisions/ 却忘了同步契约 → 必须立刻亮红。"""
        with tempfile.TemporaryDirectory() as d:
            root = _project(Path(d))
            _touch(root, "review/R1/response_letter.md")
            cr = self._cr(root)
            joined = "\n".join(cr.errors)
            self.assertIn("review/R1/response_letter.md", joined)
            self.assertIn("契约位置", joined)

    def test_submission_manuscript_in_subdirectory_is_error(self):
        """包内再嵌一层：通配只认一层，嵌套目录里的同名文件不再被任何检查看见。"""
        with tempfile.TemporaryDirectory() as d:
            root = _project(Path(d))
            _touch(root, "write/export/cur-psychol/backup/submission_manuscript.md")
            cr = self._cr(root)
            self.assertTrue(any("backup/submission_manuscript.md" in e for e in cr.errors), cr.errors)

    def test_paper_md_elsewhere_is_error(self):
        with tempfile.TemporaryDirectory() as d:
            root = _project(Path(d))
            _touch(root, "write/draft/paper.md")
            cr = self._cr(root)
            self.assertTrue(any("write/draft/paper.md" in e for e in cr.errors), cr.errors)

    def test_tmp_and_hidden_dirs_are_ignored(self):
        """tmp/ 是可弃临时区、隐藏目录是工具内部——同名文件不算物证。"""
        with tempfile.TemporaryDirectory() as d:
            root = _project(Path(d))
            _touch(root, "tmp/response_letter.md")
            _touch(root, ".backup/submission_manuscript.md")
            _touch(root, "skills/demo/paper.md")
            cr = self._cr(root)
            self.assertEqual(cr.errors, [], cr.errors)

    def test_other_markdown_is_not_constrained(self):
        """契约只认那几类物证，普通笔记/草稿不参与位置断言。"""
        with tempfile.TemporaryDirectory() as d:
            root = _project(Path(d))
            _touch(root, "write/notes.md")
            _touch(root, "review/plan.md")
            cr = self._cr(root)
            self.assertEqual(cr.errors, [], cr.errors)

    def test_empty_project_passes(self):
        """全新项目：没有物证就没有可放错的东西，不报错。"""
        with tempfile.TemporaryDirectory() as d:
            root = _project(Path(d))
            cr = self._cr(root)
            self.assertEqual(cr.errors, [], cr.errors)


if __name__ == "__main__":
    unittest.main()
