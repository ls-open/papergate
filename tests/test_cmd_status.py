"""`papergate wordcount` 的编码容错。

与 status 同口径：稿件不是合法 UTF-8 时降级读取（errors="replace"），
不能因为一个历史遗留文件让整条命令崩掉。
"""
import json

import pytest

import cmd_status
import lib_lifecycle

pytestmark = pytest.mark.smoke


def test_detect_status_honors_configured_write_dir(tmp_path):
    """阶段判定必须跟 `[project] write_dir` 走，不能硬编码 write/paper.md。

    否则把源稿目录改名后，正文已经写了，status 仍判「准备期」。
    """
    (tmp_path / ".papergate_config").write_text(
        "[project]\nname = demo\nwrite_dir = manuscript\n", encoding="utf-8")
    manuscript = tmp_path / "manuscript"
    manuscript.mkdir()
    (manuscript / "paper.md").write_text(
        "# 1. Introduction\n\nbody text\n", encoding="utf-8")

    status = lib_lifecycle.detect_status(tmp_path)

    assert status["stage"] == "写作期", status


def test_wordcount_non_utf8_paper_does_not_crash(tmp_path, capsys):
    write = tmp_path / "write"
    write.mkdir()
    (write / "paper.md").write_bytes(b"\xff\xfe\x00\x80 normal words\n")

    cmd_status.wordcount(tmp_path)

    out = capsys.readouterr().out
    assert "正文词数:" in out


def test_wordcount_json_contract(tmp_path, capsys):
    write = tmp_path / "write"
    write.mkdir()
    (write / "paper.md").write_text("# 1. Introduction\n\nhello world\n", encoding="utf-8")

    cmd_status.wordcount(tmp_path, json_output=True)

    payload = json.loads(capsys.readouterr().out)
    assert payload["words"] > 0
    assert payload["paper_md"].endswith("paper.md")
