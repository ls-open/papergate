"""Zotero 线上定位辅助的行为测试（不触网）。

锁住一条安全边界：`_search_item_key` 是线上写操作（PATCH citationKey）的前置
定位，必须校验返回条目的 DOI/标题，不能取 Zotero 模糊搜索的首条——否则会把
另一篇文献的 citationKey 改掉。
"""
import pytest

import sync_zotero as sz

pytestmark = pytest.mark.skills


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def _items(*rows):
    return [{"data": row} for row in rows]


def test_search_by_title_requires_exact_match(monkeypatch):
    monkeypatch.setattr(
        sz, "_get",
        lambda path, params=None: FakeResponse(
            payload=_items({"key": "WRONG", "title": "A Different Paper"})),
    )
    assert sz._search_item_key(title="The Right Paper") is None


def test_search_by_title_accepts_exact_match(monkeypatch):
    monkeypatch.setattr(
        sz, "_get",
        lambda path, params=None: FakeResponse(
            payload=_items({"key": "RIGHT", "title": "The Right Paper"})),
    )
    assert sz._search_item_key(title="The Right Paper") == "RIGHT"


def test_search_by_title_rejects_ambiguous_match(monkeypatch):
    monkeypatch.setattr(
        sz, "_get",
        lambda path, params=None: FakeResponse(
            payload=_items({"key": "A", "title": "Same Title"},
                           {"key": "B", "title": "Same Title"})),
    )
    assert sz._search_item_key(title="Same Title") is None


def test_search_by_doi_skips_non_matching_first_result(monkeypatch):
    monkeypatch.setattr(
        sz, "_get",
        lambda path, params=None: FakeResponse(
            payload=_items({"key": "WRONG", "DOI": "10.1/other"},
                           {"key": "RIGHT", "DOI": "10.1/WANT"})),
    )
    assert sz._search_item_key(doi="10.1/want") == "RIGHT"


def test_search_without_query_returns_none(monkeypatch):
    calls = []
    monkeypatch.setattr(sz, "_get", lambda *a, **k: calls.append(a))
    assert sz._search_item_key() is None
    assert calls == []


class _BibResponse(FakeResponse):
    def __init__(self, content=b"", headers=None, status_code=200, text=""):
        super().__init__(status_code=status_code, payload=None)
        self.content = content
        self.headers = headers or {}
        self.text = text


def test_clean_bib_fields_keeps_address_and_ai_summary_text(tmp_path):
    bib = tmp_path / "references.bib"
    bib.write_text(
        "@book{k1,\n"
        "\ttitle = {Book},\n"
        "\taddress = {Cambridge},\n"
        "\tpublisher = {MIT Press},\n"
        "\tcopyright = {2020 MIT},\n"
        "\tabstract = {A study about AI Summary plugins.},\n"
        "}\n",
        encoding="utf-8",
    )
    sz._clean_bib_fields(bib)
    text = bib.read_text(encoding="utf-8")
    assert "address = {Cambridge}" in text, "出版地必须保留"
    assert "AI Summary plugins" in text, "正文摘要不得因含 AI Summary 被清掉"
    assert "copyright" not in text, "copyright 仍按既有规则清理"


def test_fetch_bibtex_paginates_by_total_results(monkeypatch):
    pages = [
        _BibResponse(content=b"@article{a, title={A}}\n", headers={"Total-Results": "150"}),
        _BibResponse(content=b"@article{b, title={B}}\n", headers={"Total-Results": "150"}),
        _BibResponse(content=b""),
    ]

    def fake_get(path, params=None):
        return pages.pop(0)

    monkeypatch.setattr(sz, "_get", fake_get)
    assert sz._fetch_bibtex("/collections/K/items") == (
        "@article{a, title={A}}\n@article{b, title={B}}\n")


def test_fetch_bibtex_raises_instead_of_returning_partial(monkeypatch):
    monkeypatch.setattr(
        sz, "_get",
        lambda path, params=None: _BibResponse(status_code=500, text="boom"))
    with pytest.raises(RuntimeError, match="500"):
        sz._fetch_bibtex("/collections/K/items")


def test_get_retries_on_429_then_succeeds(monkeypatch):
    monkeypatch.setattr(sz, "API_KEY", "test-key")
    monkeypatch.setattr(sz, "USER_ID", "1")
    calls = []

    def fake_get(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            return _BibResponse(status_code=429, headers={"Retry-After": "0"})
        return _BibResponse(status_code=200)

    monkeypatch.setattr(sz.requests, "get", fake_get)
    monkeypatch.setattr(sz.time, "sleep", lambda *_: None)
    assert sz._get("/items").status_code == 200
    assert len(calls) == 2
