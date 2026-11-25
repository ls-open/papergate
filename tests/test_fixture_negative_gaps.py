"""fixture 级负例缺口补齐 —— 在现有 fixture 的 tmp 副本注入错误，验证关键检查能抓出。

目标：弥补 Goal 4 盘点中「缺少 fixture 级坏样本」的关键检查。沿用 test_fixture_behavior
的 _copy_fixture / _ctx_for 模式，在真实 demo_project 的 tmp 副本里注入错误，断言检查
报错/告警（与合成片段测试互补，不删除后者）。

覆盖的核心检查（其余负例由合成片段测试覆盖，此处不重复）：
  - bib_git_tracked（bib 未纳入 Git 跟踪必须报错）
  - write_dir_clean（write/ 下非预期 .md → 告警）
"""
import pytest
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

_PAPERGATE = Path(__file__).resolve().parent.parent
import check          # noqa: E402

from _support import copy_fixture as _copy_fixture, ctx_for as _ctx_for_base, git_init as _git_init  # noqa: E402


pytestmark = pytest.mark.stage_references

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

class TestRPipelineNegative(unittest.TestCase):
    """R 管线也要纳入「有脚本就该有登记」，R 里的绝对路径也必须被扫到。"""

    def _ctx(self, tmp: Path):
        (tmp / ".papergate_config").write_text(
            "[project]\nname = demo\nhas_data = true\n", encoding="utf-8")
        (tmp / "scripts").mkdir()
        (tmp / "results").mkdir()
        return _ctx_for_base(tmp)

    def test_r_only_pipeline_without_manifest_warns(self):
        tmp = Path(tempfile.mkdtemp(prefix="pk_rpipe_"))
        try:
            ctx = self._ctx(tmp)
            ctx.stage = ["writing"]
            (tmp / "scripts" / "collect_x.R").write_text("x <- 1\n", encoding="utf-8")
            cr = check.check_results_manifest(ctx)
            self.assertTrue(cr.warning_items, "R-only 管线无 manifest 必须告警")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_r_script_absolute_path_flagged(self):
        tmp = Path(tempfile.mkdtemp(prefix="pk_rpath_"))
        try:
            ctx = self._ctx(tmp)
            ctx.stage = ["writing"]
            (tmp / "scripts" / "clean_x.R").write_text(
                f'd <- read.csv("{Path.home()}/data.csv")\n', encoding="utf-8")
            cr = check.check_hardcoded_paths(ctx)
            hits = cr.error_items + cr.warning_items
            self.assertTrue(any("clean_x.R" in str(i) for i in hits),
                            "R 脚本里的绝对路径必须被 hardcoded_paths 抓到")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
