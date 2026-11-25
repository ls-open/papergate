"""骨架对比命令：只列差异，不判对错。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import cmd_compare  # noqa: E402


def _project(root: Path, *, readme_in_scripts: bool) -> Path:
    for d in ("data", "processed", "references", "results", "review", "scripts", "write", "export"):
        (root / d).mkdir(parents=True, exist_ok=True)
    (root / "write" / "paper.md").write_text("正文", encoding="utf-8")
    (root / "write" / "references.bib").write_text("", encoding="utf-8")
    (root / "results" / "manifest.json").write_text("{}", encoding="utf-8")
    if readme_in_scripts:
        (root / "scripts" / "README.md").write_text("管线", encoding="utf-8")
    return root


def test_probe_reports_missing_and_present(tmp_path):
    a = _project(tmp_path / "a", readme_in_scripts=True)
    b = _project(tmp_path / "b", readme_in_scripts=False)
    pa, pb = cmd_compare._probe(a), cmd_compare._probe(b)
    assert pa["scripts/README.md"] is True
    assert pb["scripts/README.md"] is False
    assert pa["缺失契约目录"] == []
    assert pa["write/paper.md"] is True


def test_diff_rows_marks_one_sided_item(tmp_path):
    a = _project(tmp_path / "a", readme_in_scripts=True)
    b = _project(tmp_path / "b", readme_in_scripts=False)
    rows = cmd_compare._diff_rows(cmd_compare._probe(a), cmd_compare._probe(b))
    row = next(r for r in rows if r["item"] == "scripts/README.md")
    assert (row["a"], row["b"], row["differ"]) == ("有", "无", True)
    same = next(r for r in rows if r["item"] == "write/paper.md")
    assert same["differ"] is False


def test_contract_dirs_has_a_single_source():
    """骨架契约目录不得再各写一份：check_framework 与 cmd_compare 引用同一常量。"""
    import check_framework
    from lib_config import CONTRACT_DIRS

    assert cmd_compare.CONTRACT_DIRS is CONTRACT_DIRS
    assert check_framework.CONTRACT_DIRS is CONTRACT_DIRS
    assert len(CONTRACT_DIRS) == 6


def test_fmt_handles_bool_list_tuple():
    assert cmd_compare._fmt(True) == "有"
    assert cmd_compare._fmt(False) == "无"
    assert cmd_compare._fmt([]) == "无"
    assert cmd_compare._fmt(["a", "b"]) == "a、b"
    assert cmd_compare._fmt((3, 2)) == "3 py / 2 R"
