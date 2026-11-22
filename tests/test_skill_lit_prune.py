"""`lit prune` / bib item-key 注入 / `--citekey` 集合操作的行为测试。

覆盖三块，全程不碰真实 Zotero/网络：
1. pull 后处理：item key 注入 bib 的配对、幂等、更新、歧义跳过；
2. `collections add/remove --citekey`：优先 bib `key` 字段，缺失才本地比对；
3. `prune`：默认预览不动文件/不发 PATCH；`--apply` 移出集合、删孤儿笔记、
   把孤儿 PDF 移到 `tmp/orphan-pdfs/`（不硬删）。
"""
import argparse
import json
from pathlib import Path

import pytest

import sync_zotero as sz

pytestmark = pytest.mark.skills


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self.text = text

    def json(self):
        return self._payload


def _bib_text(*entries: str) -> str:
    return "\n\n".join(entries) + "\n"


def _entry(citekey: str, title: str, doi: str = "", key: str = "") -> str:
    key_line = f"\tkey = {{{key}}},\n" if key else ""
    doi_line = f"\tdoi = {{{doi}}},\n" if doi else ""
    return (
        f"@article{{{citekey},\n"
        f"\ttitle = {{{title}}},\n"
        f"{doi_line}"
        f"{key_line}"
        f"\tyear = {{2024}},\n"
        f"}}"
    )


# ── 1. bib item key 注入 ──────────────────────────────────────────────

def test_inject_inserts_by_doi_and_title():
    bib = _bib_text(
        _entry("smith2024", "A Study", doi="10.1234/abc"),
        _entry("jones2023", "Other Work"),
        _entry("lonely2020", "Not In Zotero"),
    )
    item_map = {
        "by_doi": {"10.1234/abc": {"ITEMAAAA"}},
        "by_title": {"otherwork": {"ITEMBBBB"}},
    }

    text, stats = sz._inject_item_keys(bib, item_map)

    assert "\tkey = {ITEMAAAA}," in text
    assert "\tkey = {ITEMBBBB}," in text
    assert "Not In Zotero" in text and "key = {ITEM" not in text.split("lonely2020")[1]
    assert stats == {"paired": 2, "inserted": 2, "updated": 0,
                     "unchanged": 0, "unmatched": 1, "skipped_conflict": 0}


def test_inject_is_idempotent():
    bib = _bib_text(_entry("smith2024", "A Study", doi="10.1234/abc"))
    item_map = {"by_doi": {"10.1234/abc": {"ITEMAAAA"}}, "by_title": {}}

    once, _ = sz._inject_item_keys(bib, item_map)
    twice, stats = sz._inject_item_keys(once, item_map)

    assert twice == once
    assert once.count("key = {ITEMAAAA}") == 1
    assert stats["unchanged"] == 1 and stats["inserted"] == 0


def test_inject_updates_changed_key():
    bib = _bib_text(_entry("smith2024", "A Study", key="OLDKEY01"))
    item_map = {"by_doi": {}, "by_title": {"astudy": {"NEWKEY02"}}}

    text, stats = sz._inject_item_keys(bib, item_map)

    assert "key = {NEWKEY02}" in text
    assert "OLDKEY01" not in text
    assert text.count("key =") == 1
    assert stats["updated"] == 1 and stats["inserted"] == 0


def test_inject_skips_ambiguous_title_instead_of_guessing():
    bib = _bib_text(_entry("smith2024", "Shared Title"))
    item_map = {"by_doi": {}, "by_title": {"sharedtitle": {"ITEMAAAA", "ITEMBBBB"}}}

    text, stats = sz._inject_item_keys(bib, item_map)

    assert "key = {" not in text
    assert stats["paired"] == 0 and stats["unmatched"] == 1


def test_build_item_key_map_ignores_children_and_keeps_ambiguity():
    items = [
        {"data": {"key": "ITEMAAAA", "itemType": "journalArticle",
                  "title": "Same Title", "DOI": "https://doi.org/10.1/X"}},
        {"data": {"key": "ITEMBBBB", "itemType": "journalArticle",
                  "title": "Same Title", "DOI": "10.1/x"}},
        {"data": {"key": "ATTACH01", "itemType": "attachment", "title": "Same Title"}},
    ]
    item_map = sz._build_item_key_map(items)
    assert item_map["by_title"]["sametitle"] == {"ITEMAAAA", "ITEMBBBB"}
    assert item_map["by_doi"]["10.1/x"] == {"ITEMAAAA", "ITEMBBBB"}
    assert "ATTACH01" not in item_map["by_title"]["sametitle"]


def test_pull_writes_item_key_into_bib(tmp_path, monkeypatch):
    root = _make_project(tmp_path, "")
    monkeypatch.setattr(sz, "_project_root", lambda: root)

    class _BibtexResponse:
        status_code = 200
        headers = {"Total-Results": "1"}
        text = ""
        content = (b"@article{smith2024,\n\ttitle = {A Study},\n"
                   b"\tdoi = {10.1234/abc},\n\tyear = {2024},\n}\n")

    monkeypatch.setattr(sz, "_get", lambda path, params=None: _BibtexResponse())
    monkeypatch.setattr(sz, "_paginate", lambda path, params=None, limit=100: [
        {"data": {"key": "ITEMAAAA", "itemType": "journalArticle",
                  "title": "A Study", "DOI": "https://doi.org/10.1234/abc"}},
    ])

    args = argparse.Namespace(collection="COL1", output=None, json=True)
    payload = sz._run_pull_inner(args, root / "write" / "references.bib")

    text = (root / "write" / "references.bib").read_text(encoding="utf-8")
    assert "\tkey = {ITEMAAAA}," in text
    assert payload["itemKeys"]["paired"] == 1
    assert payload["itemKeys"]["inserted"] == 1


# ── 2. --citekey 解析 ────────────────────────────────────────────────

def _make_project(tmp_path: Path, bib: str) -> Path:
    (tmp_path / "write").mkdir()
    (tmp_path / ".papergate_config").write_text(
        "[project]\nwrite_dir = write\n\n[zotero]\ncollection_key = COL1\ncollection_name = Demo\n",
        encoding="utf-8",
    )
    (tmp_path / "write" / "references.bib").write_text(bib, encoding="utf-8")
    return tmp_path


def test_resolve_citekey_prefers_bib_key_without_network(tmp_path, monkeypatch):
    root = _make_project(tmp_path, _bib_text(_entry("smith2024", "A Study", key="ITEMAAAA")))
    monkeypatch.setattr(sz, "_project_root", lambda: root)

    def _no_network(*args, **kwargs):
        raise AssertionError("有 bib key 时不应拉集合")

    monkeypatch.setattr(sz, "_paginate", _no_network)
    args = argparse.Namespace(collection=None)
    targets, errors = sz._resolve_citekey_targets(args, ["smith2024"])

    assert errors == []
    assert targets == [{"item_key": "ITEMAAAA", "citekey": "smith2024",
                        "basis": "bib key 字段"}]


def test_resolve_citekey_falls_back_to_local_title_match(tmp_path, monkeypatch):
    root = _make_project(tmp_path, _bib_text(_entry("jones2023", "Second Work")))
    monkeypatch.setattr(sz, "_project_root", lambda: root)
    monkeypatch.setattr(sz, "_paginate", lambda *a, **k: [
        {"data": {"key": "ITEMCCCC", "itemType": "journalArticle",
                  "title": "Second Work", "collections": ["COL1"]}},
    ])
    args = argparse.Namespace(collection=None)
    targets, errors = sz._resolve_citekey_targets(args, ["jones2023"])

    assert errors == []
    assert targets[0]["item_key"] == "ITEMCCCC"
    assert "标题唯一匹配" in targets[0]["basis"]


def test_resolve_citekey_reports_missing_key_explicitly(tmp_path, monkeypatch):
    root = _make_project(tmp_path, _bib_text(_entry("known2024", "Known", key="ITEMAAAA")))
    monkeypatch.setattr(sz, "_project_root", lambda: root)
    args = argparse.Namespace(collection=None)

    targets, errors = sz._resolve_citekey_targets(args, ["known2024", "missing2020"])

    assert [t["citekey"] for t in targets] == ["known2024"]
    assert len(errors) == 1 and "missing2020" in errors[0]


def test_collections_remove_citekey_preview_is_citekey_primary(tmp_path, monkeypatch, capsys):
    root = _make_project(tmp_path, _bib_text(_entry("smith2024", "A Study", key="ITEMAAAA")))
    monkeypatch.setattr(sz, "_project_root", lambda: root)
    monkeypatch.setattr(sz, "_get", lambda *a, **k: FakeResponse(payload={
        "data": {"key": "ITEMAAAA", "collections": ["COL1", "COL2"]}, "version": 5,
    }))

    def _no_patch(*a, **k):
        raise AssertionError("预览模式不应发 PATCH")

    monkeypatch.setattr(sz.requests, "patch", _no_patch)
    args = argparse.Namespace(action="remove", key="COL1", item=None,
                              citekey=["smith2024"], yes=False, collection=None)

    assert sz.cmd_collections(args) == 0
    out = capsys.readouterr().out
    assert "[smith2024]" in out
    assert "item ITEMAAAA" in out
    assert "将移出集合 COL1" in out


def test_collections_aborts_before_partial_apply_on_bad_citekey(
        tmp_path, monkeypatch, capsys):
    root = _make_project(tmp_path, _bib_text(_entry("smith2024", "A Study", key="ITEMAAAA")))
    monkeypatch.setattr(sz, "_project_root", lambda: root)

    def _no_patch(*a, **k):
        raise AssertionError("定位失败时不应发任何 PATCH")

    monkeypatch.setattr(sz.requests, "patch", _no_patch)
    args = argparse.Namespace(action="remove", key="COL1", item=None,
                              citekey=["smith2024", "missing2020"], yes=True,
                              collection=None)

    assert sz.cmd_collections(args) == 1
    err = capsys.readouterr().err
    assert "missing2020" in err
    assert "已中止" in err


def test_collection_membership_preview_does_not_patch(monkeypatch):
    item = {"data": {"key": "ITEMAAAA", "collections": ["COL1", "COL2"]}, "version": 7}
    monkeypatch.setattr(sz, "_get", lambda *a, **k: FakeResponse(payload=item))

    def _no_patch(*a, **k):
        raise AssertionError("预览模式不应发 PATCH")

    monkeypatch.setattr(sz.requests, "patch", _no_patch)
    result = sz._change_collection_membership("COL1", "ITEMAAAA", add=False, yes=False)

    assert result["status"] == "preview"
    assert result["reason"] == "将移出"
    assert result["collections"] == ["COL1", "COL2"]


def test_collection_membership_apply_removes_only_target(monkeypatch):
    item = {"data": {"key": "ITEMAAAA", "collections": ["COL1", "COL2"]}, "version": 7}
    monkeypatch.setattr(sz, "_get", lambda *a, **k: FakeResponse(payload=item))
    calls = []

    def _patch(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse(status_code=204)

    monkeypatch.setattr(sz.requests, "patch", _patch)
    result = sz._change_collection_membership("COL1", "ITEMAAAA", add=False, yes=True)

    assert result["status"] == "removed"
    assert calls[0][1]["json"] == {"collections": ["COL2"]}
    assert calls[0][1]["headers"]["If-Unmodified-Since-Version"] == "7"


# ── 3. prune ─────────────────────────────────────────────────────────

def _prune_project(tmp_path: Path) -> Path:
    root = _make_project(tmp_path, _bib_text(
        _entry("used1", "Used One", key="ITEMK0001"),
        _entry("unused1", "Unused One", key="ITEMK0002"),
        _entry("unused2", "Unused Two"),
    ))
    (root / "write" / "paper.md").write_text("# 1 Intro\n\nSee @used1.\n", encoding="utf-8")
    notes = root / "references" / "notes"
    pdfs = root / "references" / "pdfs"
    notes.mkdir(parents=True)
    pdfs.mkdir(parents=True)
    for name in ("used1", "unused1", "orphan"):
        (notes / f"{name}.md").write_text(f"# {name}\n", encoding="utf-8")
        (pdfs / f"{name}.pdf").write_bytes(b"%PDF-1.4 fake")
    return root


ONLINE_ITEMS = [
    {"data": {"key": "ITEMK0002", "itemType": "journalArticle", "title": "Unused One",
              "collections": ["COL1", "COL2"]}},
    {"data": {"key": "ITEMK0003", "itemType": "journalArticle", "title": "Unused Two",
              "collections": ["COL1"]}},
]


def _install_prune_network(monkeypatch):
    def _paginate(path, params=None, limit=100):
        if path == "/collections/COL1/items/top":
            return ONLINE_ITEMS
        if path == "/collections":
            return [{"data": {"key": "COL1", "name": "Demo"}},
                    {"data": {"key": "COL2", "name": "Shared"}}]
        return []

    monkeypatch.setattr(sz, "_paginate", _paginate)


def _prune_args(**overrides):
    base = dict(unused=True, orphans=False, keep=[], collection=None,
                apply=False, json=False, cmd="prune")
    base.update(overrides)
    return argparse.Namespace(**base)


def test_prune_unused_preview_lists_impact_without_changes(tmp_path, monkeypatch, capsys):
    root = _prune_project(tmp_path)
    monkeypatch.setattr(sz, "_project_root", lambda: root)
    _install_prune_network(monkeypatch)

    def _no_patch(*a, **k):
        raise AssertionError("预览不应发 PATCH")

    monkeypatch.setattr(sz.requests, "patch", _no_patch)

    assert sz.cmd_prune(_prune_args()) == 0
    out = capsys.readouterr().out

    assert "[unused1]" in out and "[unused2]" in out
    assert "[used1]" not in out
    assert "其他集合: 1" in out and "Shared(COL2)" in out
    assert "references/notes/orphan.md" in out
    assert "references/pdfs/orphan.pdf" in out
    assert (root / "references" / "notes" / "orphan.md").exists()
    assert (root / "references" / "pdfs" / "orphan.pdf").exists()


def test_prune_keep_excludes_entries(tmp_path, monkeypatch, capsys):
    root = _prune_project(tmp_path)
    monkeypatch.setattr(sz, "_project_root", lambda: root)
    _install_prune_network(monkeypatch)

    assert sz.cmd_prune(_prune_args(keep=[["unused2"]])) == 0
    out = capsys.readouterr().out
    assert "[unused1]" in out
    assert "[unused2]" not in out


def test_prune_unused_apply_removes_from_collection_and_cleans_orphans(
        tmp_path, monkeypatch, capsys):
    root = _prune_project(tmp_path)
    monkeypatch.setattr(sz, "_project_root", lambda: root)
    _install_prune_network(monkeypatch)

    online = {
        "ITEMK0002": {"data": {"key": "ITEMK0002", "collections": ["COL1", "COL2"]},
                      "version": 3},
        "ITEMK0003": {"data": {"key": "ITEMK0003", "collections": ["COL1"]}, "version": 4},
    }
    monkeypatch.setattr(sz, "_get", lambda path, params=None: FakeResponse(payload=online[path.rsplit("/", 1)[-1]]))
    patches = []

    def _patch(url, **kwargs):
        patches.append((url, kwargs["json"]))
        return FakeResponse(status_code=204)

    monkeypatch.setattr(sz.requests, "patch", _patch)

    assert sz.cmd_prune(_prune_args(apply=True)) == 0

    assert sorted(p[1]["collections"] for p in patches) == [[], ["COL2"]]
    # 孤儿笔记删除；孤儿 PDF 移到 tmp/orphan-pdfs/（不硬删）
    assert not (root / "references" / "notes" / "orphan.md").exists()
    assert not (root / "references" / "pdfs" / "orphan.pdf").exists()
    assert (root / "tmp" / "orphan-pdfs" / "orphan.pdf").is_file()
    # 仍留在 bib 里的 unused1 笔记/PDF 不删（下一次 pull 后才会变成孤儿）
    assert (root / "references" / "notes" / "unused1.md").exists()
    assert (root / "references" / "pdfs" / "unused1.pdf").exists()


def test_prune_orphans_apply_moves_pdf_without_overwrite(tmp_path, monkeypatch, capsys):
    root = _prune_project(tmp_path)
    monkeypatch.setattr(sz, "_project_root", lambda: root)
    orphan_dir = root / "tmp" / "orphan-pdfs"
    orphan_dir.mkdir(parents=True)
    (orphan_dir / "orphan.pdf").write_bytes(b"existing")

    assert sz.cmd_prune(_prune_args(unused=False, orphans=True, apply=True)) == 0

    assert not (root / "references" / "notes" / "orphan.md").exists()
    assert (orphan_dir / "orphan-1.pdf").is_file()
    assert (orphan_dir / "orphan.pdf").read_bytes() == b"existing"


def test_prune_json_preview_is_single_json_document(tmp_path, monkeypatch, capsys):
    root = _prune_project(tmp_path)
    monkeypatch.setattr(sz, "_project_root", lambda: root)
    _install_prune_network(monkeypatch)

    assert sz.cmd_prune(_prune_args(json=True)) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "unused"
    assert {row["citekey"] for row in payload["unused"]} == {"unused1", "unused2"}
    assert payload["orphans"] == {
        "notes": ["references/notes/orphan.md"],
        "pdfs": ["references/pdfs/orphan.pdf"],
    }
