"""阶段矩阵测试 —— 同一错误样本在写作期 vs 投稿期的行为。

这是 PaperGate「分阶段严重性」机制的反向校验：一个仿真项目（demo_project）
同时携带写作期（paper.md）与投稿期（submission_manuscript.md）工件，本文件
验证「同一份错误样本在写作期只是 warning、到投稿期变为阻塞 error」，以及
投稿期专属检查的阶段路由（只在投稿期触发）。

不依赖 git：直接构造 ctx 并设置 ctx.stage，调用单个检查函数；投稿副本由 fixture
自带（good 样本），bad 变体在临时副本上覆写。
"""
import pytest
import shutil as _shutil
import unittest
from pathlib import Path

_PAPERGATE = Path(__file__).resolve().parent.parent
import check  # noqa: E402
import check_writing  # noqa: E402
import check_submission  # noqa: E402

from _support import copy_fixture as _copy_fixture, ctx_for as _ctx_for  # noqa: E402

pytestmark = pytest.mark.stage_review

def _ms(tmp: Path) -> Path:
    return tmp / "write" / "paper.md"

def _err_msgs(cr):
    return [i["message"] for i in cr.error_items]

def _warn_msgs(cr):
    return [i["message"] for i in cr.warning_items]

class TestTableRefsStageFlip(unittest.TestCase):
    def test_table2_missing_warning_in_writing_error_in_submission(self):
        """fixture 正文提到 Table 2 但未定义：写作期 warning，投稿期升 error 硬门禁。

        单仓库形态（2026-08 起）源稿始终保留，table_refs 注册 writing+submission
        双阶段（docstring 声称「投稿期 error 阻塞」的行为锁，2026-08-16 落地）。
        """
        tmp = _copy_fixture()
        try:
            ctx_w = _ctx_for(tmp)
            ctx_w.stage = "writing"
            cr_w = check_writing.check_table_references(ctx_w)
            self.assertTrue(any("Table 2" in m and "未找到定义" in m for m in _warn_msgs(cr_w)),
                             "写作期 Table 2 未定义应为 warning")
            self.assertFalse(any("未找到对应的" in m for m in _err_msgs(cr_w)),
                              "写作期 Table 2 不应阻塞（非 error）")

            ctx_s = _ctx_for(tmp)
            ctx_s.stage = "submission"
            cr_s = check_writing.check_table_references(ctx_s)
            self.assertTrue(any("Table 2" in m and "未找到定义" in m for m in _err_msgs(cr_s)),
                            "投稿期 Table 2 未定义应为 error（硬门禁）")

            stages = check.CHECK_REGISTRY["table_refs"][1]
            self.assertIn("submission", stages,
                          "单仓库形态源稿始终保留，table_refs 应注册到 submission（投稿前闭环）")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

class TestCslPathStageRouting(unittest.TestCase):
    def test_csl_missing_errors_only_at_submission(self):
        """单源只查 write/paper.md：投稿期缺文件 error，写作期仅提示（到投稿期再补）。

        csl_path 仍注册于 writing+submission：写作期提前挂载要能被提醒。
        """
        tmp = _copy_fixture()
        try:
            paper = tmp / "write" / "paper.md"
            paper.write_text("---\ncsl: /abs/csl/ieee.csl\n---\n# Title\nBody.\n",
                             encoding="utf-8")

            ctx_s = _ctx_for(tmp)
            ctx_s.stage = "submission"
            cr_s = check_submission.check_csl_path(ctx_s)
            self.assertTrue(any("不存在" in m for m in _err_msgs(cr_s)),
                            "投稿期 csl 文件不存在必须 error")

            ctx_w = _ctx_for(tmp)
            ctx_w.stage = "writing"
            cr_w = check_submission.check_csl_path(ctx_w)
            self.assertEqual(cr_w.error_items, [], "写作期不要求 CSL 文件存在")
            self.assertTrue(cr_w.warning_items, "写作期应提示到投稿期再补齐")

            # 路由不变量：csl_path 注册于 writing + submission（非 review）
            stages = check.CHECK_REGISTRY["csl_path"][1]
            self.assertIn("writing", stages)
            self.assertIn("submission", stages)
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_writing_mounts_csl_is_quiet(self):
        """写作期 write/paper.md 挂载相对 csl（文件存在）：单源后是正常状态，不告警。"""
        tmp = _copy_fixture()
        try:
            (tmp / "csl").mkdir(parents=True, exist_ok=True)
            (tmp / "csl" / "ieee.csl").write_text("CSL", encoding="utf-8")
            # 相对路径按稿件所在目录解析（渲染器口径）：paper.md 在 write/ 下，故写 ../csl/
            paper = tmp / "write" / "paper.md"
            paper.parent.mkdir(parents=True, exist_ok=True)
            paper.write_text("---\ncsl: ../csl/ieee.csl\n---\n# Title\nBody.\n", encoding="utf-8")
            ctx = _ctx_for(tmp)
            ctx.stage = "writing"
            cr = check_submission.check_csl_path(ctx)
            self.assertEqual(cr.warning_items, [], "挂了且文件在不应提示")
            self.assertEqual(cr.error_items, [], "写作期相对 csl 文件存在不应 error")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

        routed_sub = dict(check.get_checks_for_stage(["submission"]))
        for k in ("paper_image_files",
                  "table_data_closure", "paper_forbidden_syntax"):
            self.assertNotIn(k, routed_sub, f"{k} 不应注册到 submission")
        routed = dict(check.get_checks_for_stage(["review"]))
        self.assertNotIn("table_refs", routed)
        self.assertNotIn("paper_image_files", routed)
        self.assertNotIn("table_data_closure", routed)

if __name__ == "__main__":
    unittest.main()
