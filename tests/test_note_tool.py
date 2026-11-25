"""`note` 结构化读取工具测试（list/show/find/excerpt/full/audit/locate）。

覆盖两种笔记格式：新格式（title [+doi/source] + 可选 ## 要点/摘录/全文/不该用来支撑）
与旧格式（note_type: full_text|evidence_card|concept_note）。旧笔记在迁移完成前
必须照常可读，且审计给出「旧格式，待迁移」标记。
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skills

PAPERGATE = Path(__file__).resolve().parent.parent
TOOLS = PAPERGATE / "tools"

_NOTE_NEW = """---
title: "New Paper"
doi: "10.1/x"
source: "Author (2024). New Paper."
---

## 要点

- 关键结论：X 导致 Y 上升 12%。

## 摘录

- **p.3**｜支撑：主效应存在｜2024-01-01
  > X significantly increased Y by 12%.
- **p.3-4**｜支撑：跨页证据｜2024-01-01
  > The effect persisted across both pages.
- **p.12**｜支撑：后文证据
  > This excerpt has a locator.
- 缺定位条目
  > An excerpt without a locator.

## 全文

<!-- Page 1 -->

Introduction text about alpha and beta. The quick brown fox.

<!-- Page 2 -->

Methods text with the phrase LOCATE ME across the page. More words here to make a window.

<!-- Page 3 -->

Results text with the same LOCATE ME phrase appearing again.

## 不该用来支撑

- 不能说明因果。
"""

_NOTE_UNMARKED_FULL = """---
title: "Old Paper"
source: "Old (2019). Old Paper."
---

## 全文

Unmarked introduction without page markers. The legacy quote is here.
"""

_NOTE_PLAIN = """---
title: "Plain Paper"
---

## 要点

Plain point only.
"""


def _make_project(root: Path) -> Path:
    (root / ".papergate_config").write_text("[project]\nname = test\n", encoding="utf-8")
    notes = root / "references" / "notes"
    notes.mkdir(parents=True)
    (notes / "new_note_2024.md").write_text(_NOTE_NEW, encoding="utf-8")
    (notes / "old_note_2019.md").write_text(_NOTE_UNMARKED_FULL, encoding="utf-8")
    (notes / "plain_note_2020.md").write_text(_NOTE_PLAIN, encoding="utf-8")
    (notes / "README.md").write_text("index\n", encoding="utf-8")
    return notes


@pytest.fixture
def project(tmp_path: Path) -> Path:
    _make_project(tmp_path)
    return tmp_path


def _run(*args, cwd: Path):
    return subprocess.run(
        [sys.executable, str(TOOLS / "note_section.py"), *args],
        cwd=str(cwd), capture_output=True, text=True,
    )


def _json(*args, cwd: Path):
    proc = _run(*args, "--json", cwd=cwd)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


# ── 命令注册 ─────────────────────────────────────────────────────────

def test_note_registered_note_sec_removed():
    import cmd_common
    assert "note" in cmd_common.COMMANDS
    assert "note-sec" not in cmd_common.COMMANDS


# ── list 的三种筛选 ──────────────────────────────────────────────────

def test_list_all_ignores_readme(project):
    data = _json("list", cwd=project)
    keys = {item["citekey"] for item in data}
    assert keys == {"new_note_2024", "old_note_2019", "plain_note_2020"}


def test_list_has_excerpt(project):
    data = _json("list", "--has-excerpt", cwd=project)
    assert [item["citekey"] for item in data] == ["new_note_2024"]
    assert data[0]["excerpt_count"] == 4


def test_list_no_excerpt(project):
    data = _json("list", "--no-excerpt", cwd=project)
    assert {item["citekey"] for item in data} == {"old_note_2019", "plain_note_2020"}


def test_list_full(project):
    data = _json("list", "--full", cwd=project)
    # 新格式 ## 全文 + 旧格式 note_type: full_text
    assert {item["citekey"] for item in data} == {"new_note_2024", "old_note_2019"}


def test_list_limit_reports_remaining(project):
    proc = _run("list", "--limit", "1", cwd=project)
    assert proc.returncode == 0, proc.stderr
    assert "还有 2 篇，用 --limit" in proc.stdout


def test_list_json_fields(project):
    item = _json("list", cwd=project)[0]
    assert set(item) == {
        "citekey", "path", "title", "sections",
        "excerpt_count", "has_excerpt", "has_full_text",
    }


# ── show：默认不含全文 ───────────────────────────────────────────────

def test_show_default_excludes_full_text(project):
    proc = _run("show", "new_note_2024", cwd=project)
    assert proc.returncode == 0, proc.stderr
    assert "关键结论" in proc.stdout          # 要点
    assert "X significantly increased" in proc.stdout  # 摘录
    assert "不能说明因果" in proc.stdout        # 边界
    assert "quick brown fox" not in proc.stdout  # 全文不得出现
    assert "## 要点" in proc.stdout


def test_show_json_default_has_no_full_section(project):
    data = _json("show", "new_note_2024", cwd=project)
    titles = [s["title"] for s in data["sections"]]
    assert "要点" in titles
    assert "不该用来支撑" in titles
    assert "全文" not in titles
    assert data["excerpt_total"] == 4


def test_show_section_full_returns_index_not_body(project):
    proc = _run("show", "new_note_2024", "--section", "全文", cwd=project)
    assert proc.returncode == 0, proc.stderr
    assert "页码：有" in proc.stdout
    assert "p.1" in proc.stdout and "p.3" in proc.stdout
    assert "quick brown fox" not in proc.stdout
    assert "--page" in proc.stdout

    data = _json("show", "new_note_2024", "--section", "全文", cwd=project)
    assert data["full_text"]["available"] is True
    assert [p["page"] for p in data["full_text"]["pages"]] == [1, 2, 3]


def test_show_points_only_note_does_not_crash(project):
    notes = project / "references" / "notes"
    (notes / "concept_2018.md").write_text(
        '---\ntitle: "C"\n---\n\n## 要点\n\n二手概括。\n',
        encoding="utf-8",
    )
    proc = _run("show", "concept_2018", cwd=project)
    assert proc.returncode == 0, proc.stderr
    assert "二手概括" in proc.stdout


def test_show_limit_reports_remaining(project):
    proc = _run("show", "new_note_2024", "--limit", "2", cwd=project)
    assert proc.returncode == 0, proc.stderr
    assert "还有 2 条，用 --limit" in proc.stdout


# ── full：必须带 page/around，且截断 ────────────────────────────────

def test_full_requires_page_or_around(project):
    proc = _run("full", "new_note_2024", cwd=project)
    assert proc.returncode == 2
    assert "必须且只能给一个" in proc.stderr

    proc2 = _run("full", "new_note_2024", "--page", "1", "--around", "x", cwd=project)
    assert proc2.returncode == 2


def test_full_page_returns_only_that_page(project):
    data = _json("full", "new_note_2024", "--page", "1", cwd=project)
    assert data["mode"] == "page"
    assert data["page"] == 1
    assert "quick brown fox" in data["text"]
    assert "LOCATE ME" not in data["text"]


def test_full_around_returns_window(project):
    data = _json("full", "new_note_2024", "--around", "LOCATE ME", "--chars", "120",
                 cwd=project)
    assert data["mode"] == "around"
    assert data["page"] == 2
    assert "LOCATE ME" in data["text"]


def test_full_truncates_and_reports(project):
    data = _json("full", "new_note_2024", "--page", "1", "--chars", "20", cwd=project)
    assert data["truncated"] is True
    assert "已截断" in data["text"]


def test_full_chars_capped_at_6000(project):
    data = _json("full", "new_note_2024", "--page", "1", "--chars", "99999", cwd=project)
    assert data["clamped"] is True
    assert data["chars"] == 6000


def test_full_page_rejects_unmarked_legacy_text(project):
    proc = _run("full", "old_note_2019", "--page", "1", cwd=project)
    assert proc.returncode == 1
    assert "本篇全文无页码，用 --around 或先跑 note locate" in proc.stderr


def test_full_around_works_on_legacy_text(project):
    data = _json("full", "old_note_2019", "--around", "legacy quote", cwd=project)
    assert "legacy quote" in data["text"]
    assert data["segmentation"] == "unmarked"


# ── find：摘录优先，其次要点 ────────────────────────────────────────

def test_find_hits_excerpt_first(project):
    data = _json("find", "主效应", cwd=project)
    assert data["total"] == 1
    hit = data["hits"][0]
    assert hit["scope"] == "摘录"
    assert hit["locator"] == "p.3"


def test_find_falls_back_to_points(project):
    data = _json("find", "关键结论", cwd=project)
    assert data["total"] == 1
    assert data["hits"][0]["scope"] == "要点"


def test_find_scope_full(project):
    data = _json("find", "LOCATE ME", "--scope", "全文", cwd=project)
    assert data["total"] >= 1
    assert data["hits"][0]["locator"] == "p.2"


def test_find_no_hit_says_none(project):
    proc = _run("find", "zzz_never_there", cwd=project)
    assert proc.returncode == 0, proc.stderr
    assert "无命中" in proc.stdout


def test_find_limit_reports_remaining(project):
    proc = _run("find", "e", "--limit", "1", cwd=project)
    assert proc.returncode == 0, proc.stderr
    assert "还有" in proc.stdout
    assert "用 --limit" in proc.stdout


# ── excerpt：locator 前缀/包含匹配 ──────────────────────────────────

def test_excerpt_lists_all(project):
    data = _json("excerpt", "new_note_2024", cwd=project)
    assert data["total"] == 4
    assert [e["locator"] for e in data["excerpts"]][:3] == ["p.3", "p.3-4", "p.12"]


def test_excerpt_locator_prefix_matches_range(project):
    data = _json("excerpt", "new_note_2024", "--locator", "p.3", cwd=project)
    assert data["total"] == 2
    assert {e["locator"] for e in data["excerpts"]} == {"p.3", "p.3-4"}


def test_excerpt_locator_does_not_match_longer_page(project):
    # p.1 不得命中 p.12（数字边界）
    data = _json("excerpt", "new_note_2024", "--locator", "p.1", cwd=project)
    assert data["total"] == 0


def test_excerpt_limit_reports_remaining(project):
    proc = _run("excerpt", "new_note_2024", "--limit", "1", cwd=project)
    assert proc.returncode == 0, proc.stderr
    assert "还有 3 条，用 --limit" in proc.stdout


# ── audit：单模型审计输出 ──────────────────────────────────────────

def test_audit_new_format(project):
    data = _json("audit", "new_note_2024", cwd=project)
    assert data["excerpts"] == {"count": 4, "missing_locator": 1}
    assert data["has_full_text"] is True
    assert data["full_text_pages"] == "有"
    assert data["has_boundary"] is True


def test_audit_unmarked_full_text(project):
    data = _json("audit", "old_note_2019", cwd=project)
    assert data["has_full_text"] is True
    assert data["full_text_pages"] == "未标"
    assert any("全文无页码标记" in issue for issue in data["issues"])


def test_audit_without_excerpt_is_readable(project):
    data = _json("audit", "plain_note_2020", cwd=project)
    assert data["has_excerpt"] is False
    assert data["has_full_text"] is False
    assert data["frontmatter"]["missing_required"] == []


# ── locate：真实页码，绝不编造 ──────────────────────────────────────

def test_locate_unique_match(project):
    data = _json("locate", "new_note_2024", "--quote", "quick brown fox", cwd=project)
    assert data["matched"] is True
    assert data["ambiguous"] is False
    assert data["locator"] == "p.1"


def test_locate_ambiguous_returns_all_candidates(project):
    data = _json("locate", "new_note_2024", "--quote", "LOCATE ME", cwd=project)
    assert data["matched"] is True
    assert data["ambiguous"] is True
    assert data["locator"] is None
    assert data["candidates"] == ["p.2", "p.3"]


def test_locate_no_match_returns_reason(project):
    data = _json("locate", "new_note_2024", "--quote", "sentence never written", cwd=project)
    assert data["matched"] is False
    assert data["locator"] is None
    assert data["reason"]


def test_locate_no_pdf_and_no_page_markers(project):
    data = _json("locate", "old_note_2019", "--quote", "legacy quote", cwd=project)
    assert data["matched"] is False
    assert "未找到 PDF" in data["reason"]


def test_locate_does_not_modify_note(project):
    note = project / "references" / "notes" / "new_note_2024.md"
    before = note.read_text(encoding="utf-8")
    _json("locate", "new_note_2024", "--quote", "quick brown fox", cwd=project)
    assert note.read_text(encoding="utf-8") == before


def test_locate_json_fields(project):
    data = _json("locate", "new_note_2024", "--quote", "quick brown fox", cwd=project)
    assert set(data) == {
        "citekey", "query", "matched", "ambiguous", "locator", "page_label",
        "candidates", "occurrences", "source", "reason",
    }


def test_page_marker_with_printed_label_is_parsed():
    """`<!-- Page 3 | p.465 -->`：物理页照常切分，印刷页单独可取。"""
    from note_section import _page_labels_from_markdown, _pages_from_markdown

    text = "<!-- Page 1 | p.463 -->\n\nfoo\n\n<!-- Page 2 -->\n\nbar\n"
    pages = _pages_from_markdown(text)
    assert [p for p, _t in pages] == [1, 2]
    assert _page_labels_from_markdown(text) == {1: "463"}


# ── 旧低层模式已移除 ────────────────────────────────────────────────

def test_legacy_flags_rejected(project):
    note = project / "references" / "notes" / "new_note_2024.md"
    for args in ((str(note), "--list"), ("--at", "Method"), ("--abstract",)):
        proc = _run(*args, cwd=project)
        assert proc.returncode == 2
        assert "未知子命令" in proc.stderr


def test_flat_points_section_not_duplicated(project):
    """`## 要点` 平铺时，不应再输出一个多余的 `### 要点` 子标题。"""
    notes = project / "references" / "notes"
    (notes / "flat_2025.md").write_text(
        '---\ntitle: "Flat"\n---\n\n## 要点\n\n**核心贡献**：贡献正文。\n',
        encoding="utf-8",
    )
    proc = _run("show", "flat_2025", "--section", "要点", cwd=project)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.count("贡献正文") == 1
    assert "### 要点" not in proc.stdout


def test_boundary_section_accepts_applicability_title(tmp_path):
    """`## 适用边界` 与旧名 `## 不该用来支撑` 等价识别。"""
    from note_section import _note_model

    note = tmp_path / "x_2024.md"
    note.write_text('---\ntitle: "X"\n---\n\n## 适用边界\n- 样本仅限美国。\n',
                    encoding="utf-8")
    model = _note_model(note)
    assert [s["title"] for s in model["boundary_sections"]] == ["适用边界"]


def test_full_section_keeps_pdf_headings(tmp_path):
    """`## 全文` 里粘贴的 PDF 标题（#/###）不能被当成新节截断。"""
    from note_section import _note_model

    note = tmp_path / "y_2024.md"
    note.write_text(
        '---\ntitle: "Y"\n---\n\n## 全文\n<!-- Page 1 | p.10 -->\n\n'
        '# Author Name\n\n### Introduction\n\nbody text.\n\n'
        '## 适用边界\n- 仅限美国样本。\n',
        encoding="utf-8")
    model = _note_model(note)
    assert "### Introduction" in model["full_text"]
    assert "body text." in model["full_text"]
    assert [s["title"] for s in model["boundary_sections"]] == ["适用边界"]


def test_page_normalization_is_nfkc():
    """全角 Ｋａｎｏ 与半角 Kano 归一化后一致（note locate 回证）。"""
    from note_section import _norm_match_text

    assert _norm_match_text("模糊 Kano 模型") == _norm_match_text("模糊 Ｋａｎｏ 模型")


def test_page_segments_keep_printed_label():
    from note_section import _page_segments

    segs, kind = _page_segments("<!-- Page 11 | p.473 -->\n\ntext\n")
    assert kind == "marked"
    assert segs[0]["page"] == 11
    assert segs[0]["label"] == "473"
