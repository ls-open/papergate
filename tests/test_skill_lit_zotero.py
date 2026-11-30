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
