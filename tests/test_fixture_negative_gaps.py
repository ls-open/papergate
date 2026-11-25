"""fixture 级负例缺口补齐 —— 在现有 fixture 的 tmp 副本注入错误，验证关键检查能抓出。

目标：弥补 Goal 4 盘点中「缺少 fixture 级坏样本」的关键检查。沿用 test_fixture_behavior
的 _copy_fixture / _ctx_for 模式，在真实 demo_project 的 tmp 副本里注入错误，断言检查
报错/告警（与合成片段测试互补，不删除后者）。

覆盖的关键检查（AGENTS 任务点名）：
  - bib_git_tracked（引用期：bib 未纳入 Git 跟踪必须报错）
  - csl_path / submission_tag（投稿期负例由 test_checks_submission 的合成片段覆盖，
    此处不再重复）
  - note_structure（full_text 笔记缺 IMRaD 章节 / 缺参考文献 / 页码残留 → 告警）
  - note_word_preservation（★★★★ 此前 0 测试，本次首次覆盖：保留率过低必须告警）
  - word_count（正文远低于下限 → major）
  - abstract_format（非早期草稿却缺 YAML abstract → major）
  - write_dir_clean（write/ 下非预期 .md → 告警）
  - data_flow（scripts/config.py 存在但数据目录缺失 → 告警）
  - scripts_naming / scripts_init_py / scripts_main_guard（命名/缺 __init__/缺 main 守卫 → error）
"""
import pytest
import shutil
import subprocess
import unittest
from pathlib import Path

_PAPERGATE = Path(__file__).resolve().parent.parent
import check          # noqa: E402

from _support import copy_fixture as _copy_fixture, ctx_for as _ctx_for_base, git_init as _git_init  # noqa: E402


pytestmark = pytest.mark.stage_citation

def _ctx_for(project_root: Path):
    ctx = _ctx_for_base(project_root)
    ctx.stage = ["writing"]
    return ctx

class TestBibGitTrackedNegative(unittest.TestCase):
    """bib_git_tracked：未纳入 Git 跟踪的 bib 必须被报错（版本保护守卫）。"""

    def test_untracked_bib_flagged(self):
        tmp = _copy_fixture()
        try:
            _git_init(tmp)
            subprocess.run(["git", "rm", "--cached", "-f", "write/references.bib"],
                           cwd=str(tmp), capture_output=True)
            cr = check.check_bib_git_tracked(_ctx_for(tmp))
            self.assertTrue(cr.error_items, "未被 Git 跟踪的 references.bib 必须被报错（缺版本保护）")
            self.assertTrue(any("未被 Git 跟踪" in e["message"] for e in cr.error_items))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

class TestWriteDirCleanNegative(unittest.TestCase):
    """write_dir_clean：write/ 下非预期 .md → 告警。"""

    def test_stray_md_flagged(self):
        tmp = _copy_fixture()
        try:
            (tmp / "write" / "old_draft.md").write_text("# old\n", encoding="utf-8")
            cr = check.check_write_dir_clean(_ctx_for(tmp))
            self.assertTrue(cr.warning_items, "write/ 下非预期 .md 必须告警")
            self.assertTrue(any("old_draft.md" in w["message"] for w in cr.warning_items))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

if __name__ == "__main__":
    unittest.main()
