"""准备期测试 —— 空正文的项目不按「不合格」处理。

判据只有一条：正文除 YAML frontmatter 与 HTML 注释外**一个字都没有**，
且没有任何阶段进展证据。本文件锁死三件事：

  1. 新建的空项目判为准备期，内容类检查不跑；
  2. 写了第一个字就立刻回到写作期——宁可多报一次错，也不把真问题藏进「未就绪」；
  3. 有任何进展证据（审查会话 / 修订目录 / 投稿标签）就不是准备期。

第 2 条是这个设计唯一真正的风险：判空太宽，真错误会被吞掉。
"""
import shutil
import tempfile
from pathlib import Path

import pytest

from lib_lifecycle import STAGE_KEY_MAP, detect_status

pytestmark = pytest.mark.stage_status

_TEMPLATE_STYLE = """---
bibliography: references.bib
title: "论文标题"
---

<!-- 论文正文从这里开始。写完第一节就把本行删掉。 -->
"""


def _project(paper_body: str | None) -> Path:
    """建一个最小项目：write/paper.md 内容由 paper_body 决定（None = 文件不存在）。"""
    root = Path(tempfile.mkdtemp(prefix="pk_prepare_"))
    write = root / "write"
    write.mkdir(parents=True)
    if paper_body is not None:
        (write / "paper.md").write_text(paper_body, encoding="utf-8")
    return root


def test_empty_project_is_prepare_stage():
    """空项目：正文没有 → 准备期，而不是「写作期写得很差」。"""
    root = _project(None)
    try:
        st = detect_status(root)
        assert st["stage"] == "准备期"
        assert st["substage"] == "not_started"
        assert st["checks"] == ["--stage basic"]
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_template_only_paper_is_prepare_stage():
    """只有 frontmatter 和模板注释，正文为空 → 准备期。"""
    root = _project(_TEMPLATE_STYLE)
    try:
        assert detect_status(root)["stage"] == "准备期"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_bom_frontmatter_only_paper_is_prepare_stage():
    """BOM 开头 + 只有 frontmatter/注释 → 仍是准备期（判空不能漏掉 BOM）。

    回归：手写的 `startswith("---")` 遇到 UTF-8 BOM 不认 frontmatter，把整块 YAML
    当正文，空项目被判成写作期。
    """
    root = _project("﻿---\nbibliography: references.bib\n---\n\n<!-- 待写 -->\n")
    try:
        assert detect_status(root)["stage"] == "准备期"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_one_written_char_leaves_prepare_stage():
    """写了一个字就不再是准备期。判空必须窄，否则真错误会被藏进「未就绪」。"""
    root = _project(_TEMPLATE_STYLE + "\n本文研究数字金融对居民消费的影响。\n")
    try:
        assert detect_status(root)["stage"] == "写作期"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_explicit_stage_beats_prepare_stage():
    """显式配置 `[project] stage` 优先于「正文为空」的准备期判定。"""
    root = _project(None)
    try:
        (root / ".papergate_config").write_text(
            "[project]\nname = demo\nstage = submission\n", encoding="utf-8")
        st = detect_status(root)
        assert st["stage"] == "投稿期"
        assert st["stage_source"] == "config"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_prepare_stage_maps_to_prepare_key():
    """阶段名到检查阶段的映射必须在 STAGE_KEY_MAP 里登记。"""
    assert STAGE_KEY_MAP["准备期"] == "prepare"


def test_single_source_package_without_copy_is_submission_stage():
    """单源：包内没有 submission_manuscript.md，但有导出 docx → 仍是投稿期。

    这条锁的是一个静默失败：阶段判定原先只认稿件副本，单源项目会被判成写作期，
    于是投稿期检查整批不跑，而 check 依旧是绿的。
    """
    root = _project("# 1. Introduction\n\n正文。\n")
    try:
        pkg = root / "export" / "cur-psychol"
        pkg.mkdir(parents=True)
        (pkg / "正文.docx").write_bytes(b"x")
        assert detect_status(root)["stage"] == "投稿期"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_empty_package_dir_is_incomplete_submission():
    """空包目录不算就绪：投稿期、但标 incomplete（沿用既有语义）。"""
    root = _project("# 1. Introduction\n\n正文。\n")
    try:
        (root / "export" / "cur-psychol").mkdir(parents=True)
        st = detect_status(root)
        assert st["stage"] == "投稿期"
        assert st["substage"] == "incomplete"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_declared_stage_overrides_inference(tmp_path):
    """`[project] stage` 显式声明优先于文件推断，并标明来源。"""
    from lib_lifecycle import detect_status
    root = tmp_path / "p"
    (root / "write").mkdir(parents=True)
    (root / "write" / "paper.md").write_text("# 1. Introduction\n\n正文。\n", encoding="utf-8")
    (root / ".papergate_config").write_text(
        "[project]\nname = demo\nstage = revision\n", encoding="utf-8")
    st = detect_status(root)
    assert st["stage"] == "修订期"
    assert st["stage_source"] == "config"


def test_lifecycle_stages_and_check_domains_are_distinct():
    """位置与检查域是两件事：prepare 只用于状态判定，没有检查项。"""
    from check_shared import CHECK_DOMAINS
    from lib_lifecycle import LIFECYCLE_STAGES

    assert "citation" not in CHECK_DOMAINS
    assert "citation" not in LIFECYCLE_STAGES
    assert "prepare" in LIFECYCLE_STAGES
    assert "prepare" not in CHECK_DOMAINS
