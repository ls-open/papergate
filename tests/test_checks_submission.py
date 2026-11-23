"""检查正确性测试 —— 投稿期（check_submission 模块）逐检查 GOOD/BAD 对。

投稿期检查多数依赖 git 仓库与 export/ 投稿包结构，故每个用例用
「复制 fixture 到临时目录 → git init / 构造投稿包」构造，保持 fixture 干净。

pandoc 依赖检查通过 mock shutil.which 实现 GOOD/BAD（CI 环境 pandoc 可能未装）。
"""
import os
import pytest
import shutil as _shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

_PAPERGATE = Path(__file__).resolve().parent.parent
import check_submission # noqa: E402

from _support import copy_fixture as _copy_fixture, ctx_for as _ctx_for, git_init as _git_init  # noqa: E402

pytestmark = pytest.mark.stage_submission

class TestSubmissionTag(unittest.TestCase):
    """投稿标签状态：**当前目标**的投稿包就绪但未打对应标签 → 投稿动作未完成。"""

    def _commit_all(self, tmp: Path):
        (tmp / "dummy.txt").write_text("x", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=str(tmp), check=True, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", "写作/新增：初稿"],
                       cwd=str(tmp), check=True, capture_output=True)

    def test_untagged_new_target_flagged_despite_old_tag(self):
        """改投新期刊后，旧刊标签仍在 —— 但新目标的包没打标签，必须报出来。

        回归护栏：原实现是"项目里有没有任何 -submitted 标签"，曾投过 A 刊就永远放行，
        改投 B 刊的包可静默漏标（实测踩过：某轮的投稿包始终无标签，check 全程不吭声）。
        """
        tmp = _copy_fixture()
        try:
            _git_init(tmp)
            self._commit_all(tmp)
            # 旧目标已归档；当前投稿包是 sage-open（fixture 自带）——两者不同
            subprocess.run(["git", "tag", f"{tmp.name}-v1.0-apjml-submitted"],
                           cwd=str(tmp), check=True, capture_output=True)
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_tag(ctx)
            self.assertTrue(cr.error_items, "当前目标的包无标签必须报错（旧刊标签不得顶替）")
            self.assertTrue(any("sage-open" in e["message"] for e in cr.error_items),
                            f"错误应点名当前目标: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_matching_revised_tag_counts_as_archived(self):
        """同目标的修订标签也算该目标已归档（`revised-R<n>` 后缀）。"""
        tmp = _copy_fixture()
        try:
            _git_init(tmp)
            self._commit_all(tmp)
            subprocess.run(["git", "tag", f"{tmp.name}-v1.1-sage-open-revised-R1"],
                           cwd=str(tmp), check=True, capture_output=True)
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_tag(ctx)
            self.assertEqual(cr.error_items, [], f"同目标修订标签应算已归档: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_multiple_targets_without_active_checks_each_target(self):
        """多包并存本身合法：未指定 active 时逐个核对目标标签，不再要求「只留一份」。"""
        tmp = _copy_fixture()
        try:
            _git_init(tmp)
            self._commit_all(tmp)
            other = tmp / "export" / "old-journal"
            other.mkdir(parents=True, exist_ok=True)
            (other / "body.docx").write_text("x", encoding="utf-8")
            subprocess.run(["git", "tag", f"{tmp.name}-v1.0-sage-open-submitted"],
                           cwd=str(tmp), check=True, capture_output=True)
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_tag(ctx)
            self.assertTrue(any("old-journal" in e["message"] for e in cr.error_items),
                            f"未打标签的目标应报 error 并点名: {cr.error_items}")
            self.assertFalse(any("只应保留" in w["message"] for w in cr.warning_items),
                             f"多包并存不应再按旧单包假设告警: {cr.warning_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_multiple_targets_with_active_only_checks_active(self):
        """配置 active 后只核对当前目标，已退役目标未打标签也不点名。"""
        tmp = _copy_fixture()
        try:
            _git_init(tmp)
            self._commit_all(tmp)
            other = tmp / "export" / "old-journal"
            other.mkdir(parents=True, exist_ok=True)
            (other / "body.docx").write_text("x", encoding="utf-8")
            cfg = tmp / ".papergate_config"
            cfg.write_text(cfg.read_text(encoding="utf-8")
                           + "\n[submission]\nactive = sage-open\n",
                           encoding="utf-8")
            subprocess.run(["git", "tag", f"{tmp.name}-v1.0-sage-open-submitted"],
                           cwd=str(tmp), check=True, capture_output=True)
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_tag(ctx)
            self.assertEqual(cr.error_items, [],
                             f"active 目标已打标签，不应再检查其他包: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_good_submitted_tag_passes(self):
        tmp = _copy_fixture()
        try:
            _git_init(tmp)
            (tmp / "dummy.txt").write_text("x", encoding="utf-8")
            subprocess.run(["git", "add", "-A"], cwd=str(tmp), check=True, capture_output=True)
            subprocess.run(["git", "commit", "-q", "-m", "写作/新增：初稿"],
                           cwd=str(tmp), check=True, capture_output=True)
            subprocess.run(["git", "tag", f"{tmp.name}-v1.0-sage-open-submitted"],
                           cwd=str(tmp), check=True, capture_output=True)
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_tag(ctx)
            self.assertEqual(cr.error_items, [], f"已打投稿标签不应报错: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_bad_missing_tag_fails(self):
        # 投稿包就绪（fixture 的 export 包内有 docx）但无 -submitted 标签 → error
        tmp = _copy_fixture()
        try:
            _git_init(tmp)
            (tmp / "dummy.txt").write_text("x", encoding="utf-8")
            subprocess.run(["git", "add", "-A"], cwd=str(tmp), check=True, capture_output=True)
            subprocess.run(["git", "commit", "-q", "-m", "写作/新增：初稿"],
                           cwd=str(tmp), check=True, capture_output=True)
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_tag(ctx)
            self.assertTrue(cr.error_items, "投稿包就绪未打标签必须报错")
            self.assertTrue(any("标签" in e["message"] for e in cr.error_items))
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_bad_git_missing_fails(self):
        # run_git 仅在 git 二进制缺失（异常）时返回 None → git 执行失败 error
        tmp = _copy_fixture()
        try:
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            with mock.patch.object(check_submission, "project_tags", return_value=[]):
                cr = check_submission.check_submission_tag(ctx)
            self.assertTrue(cr.error_items, "投稿包就绪但标签缺失必须报错")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

class TestExportDir(unittest.TestCase):
    def test_good_export_dir_exists(self):
        tmp = _copy_fixture()
        try:
            (tmp / "export").mkdir(parents=True, exist_ok=True)
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertEqual(cr.error_items, [], f"export/ 存在不应报错: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_bad_export_dir_missing_fails(self):
        tmp = _copy_fixture()
        try:
            # fixture 现已自带 export/（含投稿副本），此处显式移除以模拟缺失
            _shutil.rmtree(tmp / "export", ignore_errors=True)
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertTrue(cr.error_items, "export/ 缺失必须报错（投稿期必须存在）")
            self.assertTrue(any("export" in e["message"] for e in cr.error_items))
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

class TestExportStructure(unittest.TestCase):
    def test_good_no_stray_files(self):
        tmp = _copy_fixture()
        try:
            export = tmp / "export"
            export.mkdir(parents=True, exist_ok=True)
            (export / "sage-open").mkdir(exist_ok=True) # 子目录允许（fixture 可能已带）
            (export / ".gitkeep").write_text("", encoding="utf-8")
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertEqual(cr.error_items, [], f"无 stray 文件不应报错: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_bad_stray_file_fails(self):
        tmp = _copy_fixture()
        try:
            export = tmp / "export"
            export.mkdir(parents=True, exist_ok=True)
            (export / "loose.docx").write_text("x", encoding="utf-8") # 根目录直接放文件
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertTrue(cr.error_items, "export/ 根目录 stray 文件必须报错")
            self.assertTrue(any("stray" in e["message"].lower() or "直接" in e["message"] for e in cr.error_items))
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

class TestExportEngine(unittest.TestCase):
    """引擎名与安装方式属于导出技能，检查项由 manifest.checks 接线。"""

    @staticmethod
    def _engine_check():
        from pathlib import Path

        from skill_loader import load_entry_function
        entry = (Path(__file__).resolve().parent.parent / "skills"
                 / "md-to-word-academic" / "export_cli.py")
        return load_entry_function(entry, "check_export_engine")

    def test_good_engine_installed(self):
        tmp = _copy_fixture()
        try:
            ctx = _ctx_for(tmp)
            with mock.patch("shutil.which", return_value="/usr/local/bin/md-to-word"):
                cr = self._engine_check()(ctx)
            self.assertEqual(cr.error_items, [], f"引擎已装不应报错: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_bad_engine_missing_fails(self):
        """没有引擎就导不投稿包——这条要拦在导出之前，而不是导出时才失败。"""
        tmp = _copy_fixture()
        try:
            ctx = _ctx_for(tmp)
            with mock.patch("shutil.which", return_value=None):
                cr = self._engine_check()(ctx)
            self.assertTrue(cr.error_items, "引擎未装必须报错")
            self.assertTrue(any("md-to-word" in e["message"] for e in cr.error_items))
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

class TestSubmissionManuscript(unittest.TestCase):
    def test_good_manuscript_with_csl(self):
        tmp = _copy_fixture()
        try:
            ms = tmp / "write" / "paper.md"
            ms.parent.mkdir(parents=True, exist_ok=True)
            ms.write_text("csl: sage-open\n# Title\nBody.\n", encoding="utf-8")
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertEqual(cr.error_items, [], f"含 csl 且无图引用不应报错: {cr.error_items}")
            # 声明件无法自动判定 → 投稿期**单条**上位概念提醒：不列清单、不按文体分流。
            # 还原护栏：本条数上限锁死"最多一条"，防止再长出第二个分支／第二串清单。
            decl = [w["message"] for w in cr.warning_items if "声明件" in w["message"]]
            self.assertEqual(len(decl), 1, f"应只有一条声明件提醒: {decl}")
            self.assertNotIn("独创性声明 / 授权使用", decl[0], "不该枚举声明件清单")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_package_without_deliverable_is_unverifiable_not_silent_pass(self):
        """包内暂无 docx：记「无法判定」，不能算通过、也不能报 error。

        单源流程允许投稿前才导出；status 此时会说「尚未准备完整」。自检必须
        与之同口径——否则 status 说没完成、check 却全绿，两套信号互相打脸。
        """
        tmp = _copy_fixture()
        try:
            ms = tmp / "write" / "paper.md"
            ms.parent.mkdir(parents=True, exist_ok=True)
            ms.write_text("# Title\nBody.\n", encoding="utf-8")
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertEqual(cr.error_items, [])
            self.assertTrue(
                any("暂无 .docx 交付稿" in i["message"] for i in cr.unverifiable_items),
                f"无交付稿应记 unverifiable: {cr.unverifiable_items}")
            self.assertLess(cr.ok, cr.total, "没有交付稿时不能算全绿")

            # 放入交付稿后转为已判定通过
            (ctx.export_dir / "sage-open" / "manuscript.docx").write_bytes(b"x")
            cr2 = check_submission.check_submission_manuscript(ctx)
            self.assertEqual(cr2.unverifiable_items, [])
            self.assertEqual(cr2.ok, cr2.total)
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_manuscript_with_declarations_section_passes_without_warning(self):
        """文内已包含声明项（如 Declarations / Funding / 致谢 等）时直接绿灯通过，无声明件警告。"""
        tmp = _copy_fixture()
        try:
            ms = tmp / "write" / "paper.md"
            ms.parent.mkdir(parents=True, exist_ok=True)
            ms.write_text("csl: sage-open\n# Title\nBody.\n\n## Declarations\n\n### Funding\nSupported by NSFC.\n", encoding="utf-8")
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertEqual(cr.error_items, [])
            self.assertFalse(any("声明件" in w["message"] for w in cr.warning_items),
                             "包含声明节时不应抛出声明件警告")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_declarations_confirmed_switch_is_not_a_schema_key_and_is_ignored(self):
        """`declarations_confirmed` 从未进入 CONFIG_SCHEMA（死开关），不得再影响判定。"""
        from lib_config import CONFIG_SCHEMA
        self.assertNotIn("declarations_confirmed", CONFIG_SCHEMA.get("submission", set()))
        tmp = _copy_fixture()
        try:
            ms = tmp / "write" / "paper.md"
            ms.parent.mkdir(parents=True, exist_ok=True)
            ms.write_text("# Title\nBody.\n", encoding="utf-8")
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            ctx.project_config["declarations_confirmed"] = True
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertEqual(cr.error_items, [])
            self.assertTrue(any("声明件" in w["message"] for w in cr.warning_items),
                            "死开关不应再抑制声明件提醒")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_declaration_reminder_ignores_doc_kind(self):
        """声明件提醒与文体无关：期刊与学位论文拿到的**同一条**上位概念提醒。

        还原护栏：一旦按 doc_kind 分流（期刊列数据可得性、学位论文列独创性声明），
        两个文体的话术就分叉了——本用例失败。分叉是"这里加一堆"的入口。
        """
        tmp = _copy_fixture()
        try:
            ms = tmp / "write" / "paper.md"
            ms.parent.mkdir(parents=True, exist_ok=True)
            ms.write_text("csl: sage-open\n# Title\nBody.\n", encoding="utf-8")
            cfg = tmp / ".papergate_config"
            base = cfg.read_text(encoding="utf-8")

            def _reminder() -> str:
                ctx = _ctx_for(tmp)
                ctx.stage = "submission"
                msgs = [w["message"] for w in check_submission.check_submission_manuscript(ctx).warning_items]
                return " ".join(msgs)

            journal = _reminder()
            cfg.write_text(base + "\n[document]\nkind = dissertation\n", encoding="utf-8")
            thesis = _reminder()
            self.assertEqual(journal, thesis, "声明件提醒不应随 doc_kind 分叉")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_bad_no_package_fails(self):
        tmp = _copy_fixture()
        try:
            # 投稿期（显式阶段）没有任何投稿包目录必须报错
            _shutil.rmtree(tmp / "export", ignore_errors=True)
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertTrue(cr.error_items, "投稿期无投稿包必须报错")
            self.assertTrue(any("投稿包" in e["message"] for e in cr.error_items))
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_multiple_packages_without_active_errors_with_config_hint(self):
        """多包并存但未指定 active → error，并给出可照抄的配置写法。"""
        tmp = _copy_fixture()
        try:
            other = tmp / "export" / "old-journal"
            other.mkdir(parents=True, exist_ok=True)
            (other / "body.docx").write_text("x", encoding="utf-8")
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertTrue(cr.error_items, "多包未指定 active 必须报错")
            msg = " ".join(e["message"] for e in cr.error_items)
            self.assertIn("[submission]", msg)
            self.assertIn("active =", msg)
            # targets 已删除（无人消费的配置项不再让用户填）
            self.assertNotIn("targets =", msg)
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_multiple_packages_with_active_checks_only_active(self):
        """配置 active 后只检查当前包：另一个包缺件不牵连。"""
        tmp = _copy_fixture()
        try:
            other = tmp / "export" / "old-journal"
            other.mkdir(parents=True, exist_ok=True)
            cfg = tmp / ".papergate_config"
            cfg.write_text(cfg.read_text(encoding="utf-8")
                           + "\n[submission]\nactive = sage-open\n",
                           encoding="utf-8")
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertEqual(cr.error_items, [], f"active 包就绪不应报错: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_single_source_package_without_copy_passes(self):
        """单源：包内无 submission_manuscript.md，只要包目录 + paper.md 在就通过。"""
        tmp = _copy_fixture()
        try:
            for stale in (tmp / "export").glob("**/submission_manuscript.md"):
                stale.unlink()
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertEqual(cr.error_items, [], f"单源就绪不应报错: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_manuscript_missing_outside_submission_silent(self):
        # G3：非投稿期（写作/审查）缺 manuscript 静默跳过（note，不 error 不 warning）
        tmp = _copy_fixture()
        try:
            _shutil.rmtree(tmp / "export", ignore_errors=True)
            ctx = _ctx_for(tmp)
            ctx.stage = "writing"
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertEqual(cr.error_items, [],
                             f"非投稿期缺 manuscript 不应 error: {cr.error_items}")
            self.assertEqual(cr.warning_items, [],
                             f"非投稿期缺 manuscript 不应 warning（G3 静默）: {cr.warning_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_manuscript_absolute_image_warns_not_fails(self):
        """绝对路径图片引用是正常做法（export.sh 支持），不报错也不提示。

        图片/表格是否单独上传由作者按目标要求自行决定，框架不做检查。
        """
        tmp = _copy_fixture()
        try:
            ms = tmp / "write" / "paper.md"
            ms.parent.mkdir(parents=True, exist_ok=True)
            ms.write_text("csl: sage-open\n# Title\n![fig](/Users/me/fig.png)\n", encoding="utf-8")
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertEqual(cr.error_items, [], f"绝对路径图片引用不应报错: {cr.error_items}")
            self.assertFalse(any("图片引用" in w["message"] for w in cr.warning_items),
                             f"不再提示图片上传方式: {cr.warning_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

class TestExportFreshness(unittest.TestCase):
    """投稿包新鲜度：包内每个 .docx 必须晚于 write/paper.md 与唯一格式要求 .txt。

    单源后没有「源稿 → 投稿副本」这条边，产物由 write/paper.md + 格式要求直接生成。
    """

    @staticmethod
    def _stamp(path: Path, ts: int) -> None:
        path.write_bytes(b"x")
        os.utime(path, (ts, ts))

    def _project(self):
        """复制 fixture，并清掉旧式投稿副本（单源项目的真实形态）。"""
        tmp = _copy_fixture()
        for stale in (tmp / "export").glob("**/submission_manuscript.md"):
            stale.unlink()
        venue = tmp / "export" / "sage-open"
        venue.mkdir(parents=True, exist_ok=True)
        return tmp, venue

    def _check(self, tmp, stage="submission"):
        ctx = _ctx_for(tmp)
        ctx.stage = stage
        return check_submission.check_export_freshness(ctx)

    def test_docx_newer_than_paper_passes(self):
        """无副本（单源）：docx 晚于 paper.md 与格式要求 → 通过。"""
        tmp, venue = self._project()
        try:
            self._stamp(tmp / "write" / "paper.md", 10)
            self._stamp(venue / "sage-open_format.txt", 20)
            self._stamp(venue / "正文.docx", 40)
            cr = self._check(tmp)
            self.assertEqual(cr.error_items, [], f"新鲜产物不应报错: {cr.error_items}")
            self.assertEqual(cr.warning_items, [], f"投稿期不应有警告: {cr.warning_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_paper_newer_than_docx_errors(self):
        """改了源稿没重新导出 → 投稿期硬门禁 error。"""
        tmp, venue = self._project()
        try:
            self._stamp(venue / "sage-open_format.txt", 20)
            self._stamp(venue / "正文.docx", 40)
            self._stamp(tmp / "write" / "paper.md", 60)
            cr = self._check(tmp)
            self.assertTrue(cr.error_items, "paper.md 比 docx 新必须报错")
            self.assertTrue(any("paper.md" in e["message"] and "旧" in e["message"]
                                for e in cr.error_items), cr.error_items)
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_requirements_newer_than_docx_errors(self):
        """格式要求改了没重新导出 → 同样 error。"""
        tmp, venue = self._project()
        try:
            self._stamp(tmp / "write" / "paper.md", 10)
            self._stamp(venue / "正文.docx", 40)
            self._stamp(venue / "sage-open_format.txt", 60)
            cr = self._check(tmp)
            self.assertTrue(cr.error_items, "格式要求比 docx 新必须报错")
            self.assertTrue(any("format.txt" in e["message"] for e in cr.error_items),
                            cr.error_items)
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_product_with_own_source_pairs_to_that_source(self):
        """题页有自己的源稿：拿 paper.md 去卡它只会造出假告警。

        Title_Page.docx ↔ title_page.md 同 stem，上游是 title_page.md 而非内容源。
        """
        tmp, venue = self._project()
        try:
            self._stamp(tmp / "write" / "paper.md", 60)
            self._stamp(venue / "sage-open_format.txt", 10)
            self._stamp(venue / "title_page.md", 10)
            self._stamp(venue / "Title_Page.docx", 40)
            cr = self._check(tmp)
            self.assertEqual(cr.error_items, [], f"题页不依赖 paper.md: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_product_stale_against_own_source_errors(self):
        """题页比自己的源稿旧 → 仍然要报（换成自己的上游，不是不查）。"""
        tmp, venue = self._project()
        try:
            self._stamp(tmp / "write" / "paper.md", 5)
            self._stamp(venue / "sage-open_format.txt", 10)
            self._stamp(venue / "Title_Page.docx", 40)
            self._stamp(venue / "title_page.md", 60)
            cr = self._check(tmp)
            self.assertTrue(cr.error_items, cr.error_items)
            self.assertTrue(any("title_page.md" in e["message"] for e in cr.error_items),
                            cr.error_items)
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_writing_stage_is_warning_only(self):
        """写作期同一问题只提示（不打断准备过程）。"""
        tmp, venue = self._project()
        try:
            self._stamp(venue / "sage-open_format.txt", 20)
            self._stamp(venue / "正文.docx", 40)
            self._stamp(tmp / "write" / "paper.md", 60)
            cr = self._check(tmp, stage="writing")
            self.assertEqual(cr.error_items, [], "写作期不应阻塞")
            self.assertTrue(cr.warning_items, "写作期应提示产物过期")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_multiple_packages_without_active_skips(self):
        """多包未指定 active → 判不出当前包，跳过（由就绪检查点名报错）。"""
        tmp, venue = self._project()
        try:
            other = tmp / "export" / "old-journal"
            other.mkdir(parents=True, exist_ok=True)
            self._stamp(venue / "正文.docx", 10)
            self._stamp(other / "旧稿.docx", 10)
            cr = self._check(tmp)
            self.assertEqual(cr.error_items + cr.warning_items, [],
                             "无当前包时不应猜测该查哪一份")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_multiple_packages_with_active_checks_only_active(self):
        """配置 active → 只对当前包判；旧包过期不牵连。"""
        tmp, venue = self._project()
        try:
            other = tmp / "export" / "old-journal"
            other.mkdir(parents=True, exist_ok=True)
            self._stamp(venue / "sage-open_format.txt", 10)
            self._stamp(venue / "正文.docx", 50)
            self._stamp(other / "旧稿.docx", 5)
            self._stamp(tmp / "write" / "paper.md", 20)
            cfg = tmp / ".papergate_config"
            cfg.write_text(cfg.read_text(encoding="utf-8")
                           + "\n[submission]\nactive = sage-open\n",
                           encoding="utf-8")
            cr = self._check(tmp)
            self.assertEqual(cr.error_items, [],
                             f"旧包过期不应牵连当前包: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_lock_file_not_treated_as_product(self):
        """Word 的 ~$ 锁文件不是产物（时间戳永远是"刚刚"）。"""
        tmp, venue = self._project()
        try:
            self._stamp(tmp / "write" / "paper.md", 10)
            self._stamp(venue / "正文.docx", 40)
            self._stamp(venue / "~$正文.docx", 999)
            cr = self._check(tmp)
            self.assertEqual(cr.error_items + cr.warning_items, [],
                             f"~$ 锁文件不应参与新鲜度判定: {cr.error_items + cr.warning_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_no_unique_requirements_compares_paper_only(self):
        """格式要求 .txt 不唯一 → 不猜哪份是要求，只对照 paper.md。"""
        tmp, venue = self._project()
        try:
            self._stamp(tmp / "write" / "paper.md", 10)
            self._stamp(venue / "正文.docx", 40)
            self._stamp(venue / "a.txt", 60)
            self._stamp(venue / "b.txt", 60)
            cr = self._check(tmp)
            self.assertEqual(cr.error_items, [], "格式要求不唯一时应跳过这条边而不是误报")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_skip_when_no_export_or_paper(self):
        tmp, venue = self._project()
        try:
            _shutil.rmtree(tmp / "export", ignore_errors=True)
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_export_freshness(ctx)
            self.assertEqual(cr.warning_items, [], "缺 export/ 应跳过而非告警")
            self.assertEqual(cr.error_items, [], "缺 export/ 不应报错")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)


class TestGitTagNaming(unittest.TestCase):
    """标签命名规范：只检查本项目前缀标签，格式 <项目名>-v<主>.<次>-<目标>-<动作>。"""

    def _commit_dummy(self, tmp):
        (tmp / "dummy.txt").write_text("x", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=str(tmp), check=True, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", "写作/新增：初稿"],
                       cwd=str(tmp), check=True, capture_output=True)

    def test_good_no_tags(self):
        tmp = _copy_fixture()
        try:
            _git_init(tmp)
            ctx = _ctx_for(tmp)
            cr = check_submission.check_git_tag_naming(ctx)
            self.assertEqual(cr.error_items, [], f"无 tag 不应报错: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_good_valid_submitted_tag(self):
        tmp = _copy_fixture()
        try:
            _git_init(tmp)
            self._commit_dummy(tmp)
            subprocess.run(["git", "tag", f"{tmp.name}-v1.0-sage-open-submitted"],
                           cwd=str(tmp), check=True, capture_output=True)
            ctx = _ctx_for(tmp)
            cr = check_submission.check_git_tag_naming(ctx)
            self.assertEqual(cr.error_items, [], f"合法 submitted tag 不应报错: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_bad_invalid_tag_fails(self):
        tmp = _copy_fixture()
        try:
            _git_init(tmp)
            self._commit_dummy(tmp)
            subprocess.run(["git", "tag", f"{tmp.name}-v1.0-invalid"],
                           cwd=str(tmp), check=True, capture_output=True)
            ctx = _ctx_for(tmp)
            cr = check_submission.check_git_tag_naming(ctx)
            self.assertTrue(cr.error_items, "非法 tag 命名必须报错（项目前缀但不符合格式）")
            self.assertTrue(any("不符合统一格式" in e["message"] for e in cr.error_items))
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_non_git_repo_is_unverifiable_not_pass(self):
        """非 git 目录下 `git tag` 返回 128、stdout 为空：必须声明无法判定。"""
        tmp = _copy_fixture()  # 不 git init
        try:
            cr = check_submission.check_git_tag_naming(_ctx_for(tmp))
            self.assertEqual(cr.error_items, [], "判不了不是「有问题」，不应阻塞")
            self.assertTrue(cr.unverifiable, "非 git 目录必须显式声明无法判定")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_other_project_tags_ignored(self):
        # 单仓库全局命名空间：其他项目前缀的标签不属本项目，不校验不报错
        tmp = _copy_fixture()
        try:
            _git_init(tmp)
            self._commit_dummy(tmp)
            subprocess.run(["git", "tag", "other-project-v1.0-sage-open-submitted"],
                           cwd=str(tmp), check=True, capture_output=True)
            ctx = _ctx_for(tmp)
            cr = check_submission.check_git_tag_naming(ctx)
            self.assertEqual(cr.error_items, [], f"他项目标签不应报错: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

class TestSubmissionPeriodGate(unittest.TestCase):
    """G3 门控：非投稿期（basic 阶段 / --all 无投稿痕迹）投稿期检查静默跳过。

    实测误报源（report-real-usage E P0）：--all 对 4 个非投稿项目产生
    4 warning + 1 error 纯噪声。门控后仅在显式投稿阶段或项目呈现投稿痕迹时运行。
    """

    def test_basic_stage_skips_silently(self):
        tmp = _copy_fixture()
        try:
            ctx = _ctx_for(tmp)  # stage="basic"（自动检测写作/审查期）
            cr = check_submission.check_submission_tag(ctx)
            self.assertEqual(cr.error_items, [], f"非投稿期不应 error: {cr.error_items}")
            self.assertEqual(cr.warning_items, [], f"非投稿期应静默跳过: {cr.warning_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_all_no_submission_traces_skips_silently(self):
        # G3 核心场景：--all 下无投稿痕迹项目不误报（修复 aic 项目 export 缺失 error）
        tmp = _copy_fixture()
        try:
            _shutil.rmtree(tmp / "export", ignore_errors=True)
            ctx = _ctx_for(tmp)
            ctx.stage = "all"
            cr = check_submission.check_submission_manuscript(ctx)
            self.assertEqual(cr.error_items, [],
                             f"--all 下非投稿项目不应报 export 缺失: {cr.error_items}")
            self.assertEqual(cr.warning_items, [], "--all 下非投稿项目应静默跳过")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_all_with_submission_traces_runs(self):
        # 门控的另一面：--all 下项目有投稿痕迹（export 产物存在）→ 投稿期检查照常运行
        tmp = _copy_fixture()
        try:
            ctx = _ctx_for(tmp)
            ctx.stage = "all"
            cr = check_submission.check_submission_tag(ctx)
            # fixture 自带投稿包但未打标签 → 检查运行并报"未打标签"（证明门控放行）
            self.assertTrue(cr.error_items,
                            f"投稿痕迹项目在 --all 下应运行（未打标签应报错）: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

class TestBlockSeparation(unittest.TestCase):
    """块级标记与正文的空行分隔（写作期 warning / 投稿期 error）。

    标记紧贴正文时 Quarto 会把它们并进相邻段落：标题被吞成正文、围栏块与表格整块
    退化成字面文本（逐例实测，判据表见 lib_common.block_marker_issues）。
    源稿始终扫；投稿副本只在投稿期扫。
    """

    BAD_PAPER = """---
title: "测试公式紧接段"
author: "Test"
date: "2026"
---

# Test

## Methods

前文段紧接公式（无空行）。
$$
Y = \\beta_0 + \\beta_1 X + \\epsilon
$$ {#eq-test}
后文段紧接公式结束（也无空行）。
"""

    GOOD_PAPER = """---
title: "测试公式空行分隔"
author: "Test"
date: "2026"
---

# Test

## Methods

前文段与公式间有空行。

$$
Y = \\beta_0 + \\beta_1 X + \\epsilon
$$ {#eq-test}

后文段与公式结束也间有空行。
"""

    def _run(self, paper_content: str, stage: str = "submission"):
        tmp = _copy_fixture()
        try:
            paper_md = tmp / "write" / "paper.md"
            paper_md.write_text(paper_content, encoding="utf-8")
            ctx = _ctx_for(tmp)
            ctx.stage = stage
            return check_submission.check_block_separation(ctx)
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_bad_formula_no_separation_errors_at_submission(self):
        """BAD + 投稿期：报 error（硬门禁）——公式与正文被吞进同一段，导出后正文丢失。"""
        cr = self._run(self.BAD_PAPER)
        self.assertTrue(cr.error_items, f"投稿期应报 error: {cr.warning_items}")
        self.assertTrue(all(e["severity"] == "major" for e in cr.error_items))
        msg = " ".join(i.get("message", "") for i in cr.error_items)
        self.assertIn("没隔开", msg, f"error 应明确块级标记与正文没隔开: {msg}")

    def test_good_formula_with_separation_passes(self):
        """GOOD：公式前后均有空行 → 通过。"""
        cr = self._run(self.GOOD_PAPER)
        issues = cr.error_items + cr.warning_items
        self.assertEqual(issues, [],
                         f"公式前后有空行不应报错: {issues}")

    def test_single_line_equation_bad_and_good(self):
        """单行公式：紧接段报 warning，空行分隔则通过。"""
        bad_single = """---
title: "Single Bad"
---
前文文本
$$ Y = \\beta X $$ {#eq-single}
后文文本
"""
        cr = self._run(bad_single)
        issues = cr.error_items + cr.warning_items
        self.assertTrue(issues, "单行公式无空行应报 warning")
        self.assertTrue(any("无空行" in i.get("message", "") for i in issues))

        good_single = """---
title: "Single Good"
---
前文文本

$$ Y = \\beta X $$ {#eq-single}

后文文本
"""
        cr_good = self._run(good_single)
        self.assertEqual(cr_good.error_items + cr_good.warning_items, [], "单行公式有空行应通过")

    def test_code_fence_equation_ignored(self):
        """代码块内的 $$ 不应误判为公式。"""
        paper_with_code = """---
title: "Code Fence"
---
前文文本
```markdown
$$
y = x
$$
```
后文文本
"""
        cr = self._run(paper_with_code)
        self.assertEqual(cr.error_items + cr.warning_items, [], "代码块内的 $$ 不应报公式空行问题")

    def test_inline_mixed_equation_warns(self):
        """行内文字与 $$ 混排未独立成行应报 warning。"""
        mixed_paper = """---
title: "Mixed"
---
这是一段说明文字 $$ Y = X $$ 紧接着说明。
"""
        cr = self._run(mixed_paper)
        issues = cr.error_items + cr.warning_items
        self.assertTrue(issues, "行内文字混排 $$ 应报 warning")
        self.assertTrue(any("未独立成行" in i.get("message", "") for i in issues))

    def test_writing_stage_reports_as_warning(self):
        """写作期同样检查源稿，但只提示（warning）——不打断行文，投稿期才硬门禁。

        规则判的是 Markdown 写法，写作期即可发现，补空行是零成本修复。
        """
        cr = self._run(self.BAD_PAPER, stage="writing")
        self.assertEqual(cr.error_items, [], "写作期不应阻断")
        self.assertTrue(cr.warning_items, "写作期应提示")
        self.assertTrue(all(w["severity"] == "minor" for w in cr.warning_items))
        self.assertEqual(cr.ok, cr.total, "warning 不阻塞，应计入通过（ok 口径）")

    def test_writing_stage_does_not_scan_submission_copy(self):
        """写作期不扫投稿副本：那时副本多为陈旧导出稿，报出来只会误导。"""
        tmp = _copy_fixture()
        try:
            (tmp / "write" / "paper.md").write_text(self.GOOD_PAPER, encoding="utf-8")
            export = tmp / "export" / "apjml"
            export.mkdir(parents=True, exist_ok=True)
            (export / "submission_manuscript.md").write_text(self.BAD_PAPER, encoding="utf-8")
            ctx = _ctx_for(tmp)
            ctx.stage = "writing"
            cr = check_submission.check_block_separation(ctx)
            self.assertEqual(cr.error_items + cr.warning_items, [],
                             f"写作期不应扫投稿副本: {cr.warning_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

class TestCrossCopyRemoved(unittest.TestCase):
    """单源后源稿与交付稿恒等，交叉一致性检查已从注册表移除。"""

    def test_cross_copy_consistency_not_registered(self):
        import check
        self.assertNotIn("cross_copy_consistency", check.CHECK_REGISTRY)

    def test_check_submission_has_no_cross_copy_function(self):
        self.assertFalse(hasattr(check_submission, "check_cross_copy_consistency"))


if __name__ == "__main__":
    unittest.main()




class TestExportFreshnessGitAware(unittest.TestCase):
    """新鲜度判据：git 提交顺序优先，mtime 只在有未提交改动时兜底。"""

    @staticmethod
    def _project():
        tmp = _copy_fixture()
        for stale in (tmp / "export").glob("**/submission_manuscript.md"):
            stale.unlink()
        venue = tmp / "export" / "sage-open"
        venue.mkdir(parents=True, exist_ok=True)
        return tmp, venue

    @staticmethod
    def _commit_at(tmp, rel, ts):
        import subprocess as sp
        env = {"GIT_AUTHOR_DATE": f"@{ts}", "GIT_COMMITTER_DATE": f"@{ts}"}
        sp.run(["git", "add", rel], cwd=tmp, check=True, capture_output=True)
        sp.run(["git", "commit", "-qm", f"add {rel}"], cwd=tmp, check=True,
               capture_output=True, env={**__import__("os").environ, **env})

    def test_commit_order_wins_over_mtime(self):
        import os
        import subprocess as sp
        tmp, venue = self._project()
        try:
            sp.run(["git", "init", "-q"], cwd=tmp, check=True, capture_output=True)
            paper = tmp / "write" / "paper.md"
            docx = venue / "正文.docx"
            self._commit_at(tmp, "write/paper.md", 1_700_000_000)
            docx.write_text("x", encoding="utf-8")
            self._commit_at(tmp, "export/sage-open/正文.docx", 1_700_000_100)
            # mtime 反过来：docx 更旧，但提交顺序是 docx 更晚 → 不应判过期
            os.utime(paper, (2_000_000_000, 2_000_000_000))
            os.utime(docx, (1_500_000_000, 1_500_000_000))
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_export_freshness(ctx)
            self.assertEqual(cr.error_items, [], f"提交顺序更该被信: {cr.error_items}")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_dirty_upstream_falls_back_to_mtime(self):
        import os
        import subprocess as sp
        tmp, venue = self._project()
        try:
            sp.run(["git", "init", "-q"], cwd=tmp, check=True, capture_output=True)
            paper = tmp / "write" / "paper.md"
            docx = venue / "正文.docx"
            self._commit_at(tmp, "write/paper.md", 1_700_000_000)
            docx.write_text("x", encoding="utf-8")
            self._commit_at(tmp, "export/sage-open/正文.docx", 1_700_000_100)
            paper.write_text(paper.read_text(encoding="utf-8") + "\n改过。\n", encoding="utf-8")
            os.utime(paper, (2_000_000_000, 2_000_000_000))
            ctx = _ctx_for(tmp)
            ctx.stage = "submission"
            cr = check_submission.check_export_freshness(ctx)
            self.assertTrue(cr.error_items, "未提交的上游改动必须按 mtime 判过期")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)
