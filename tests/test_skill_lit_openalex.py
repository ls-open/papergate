"""`lit openalex` 行为测试：解析、摘要还原、缓存、错误提示。

全程 monkeypatch 掉 HTTP——这些测试**不碰网络**，也不需要真实 API key。
覆盖四件事：
1. OpenAlex work JSON → 稳定字段（作者/年份/卷期页/DOI/被引/OA/PDF）；
2. `abstract_inverted_index` 按位置还原词序（缺失时为空，不编造）；
3. 同请求第二次走缓存，不重复打 API；
4. 429 限流的中文提示与退出码（含 Retry-After）。
"""
import pytest

import openalex

pytestmark = pytest.mark.skills


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json body")
        return self._payload


WORK = {
    "id": "https://openalex.org/W123456",
    "doi": "https://doi.org/10.1234/abc",
    "display_name": "Reproducibility in practice",
    "publication_year": 2024,
    "publication_date": "2024-05-01",
    "type": "article",
    "authorships": [
        {"author": {"display_name": "Alice Smith"}},
        {"author": {"display_name": "Bob Jones"}},
    ],
    "primary_location": {
        "source": {"display_name": "Journal of Tests"},
        "landing_page_url": "https://example.org/article",
        "pdf_url": None,
    },
    "best_oa_location": {"pdf_url": "https://example.org/article.pdf"},
    "open_access": {"is_oa": True, "oa_status": "gold", "oa_url": "https://example.org/article"},
    "biblio": {"volume": "12", "issue": "3", "first_page": "45", "last_page": "67"},
    "cited_by_count": 42,
    "abstract_inverted_index": {
        "We": [0],
        "study": [1],
        "reproducibility.": [2],
    },
}

SEARCH_PAYLOAD = {
    "meta": {"count": 1, "per_page": 10},
    "results": [WORK],
}


class HttpStub:
    """记录请求次数与参数；始终返回同一响应。"""

    def __init__(self, response):
        self.response = response
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs.get("params") or {}))
        return self.response


@pytest.fixture
def env(monkeypatch, tmp_path):
    """隔离缓存目录与凭据；返回 (module, cache_root)。"""
    cache_root = tmp_path / "cache"
    monkeypatch.setattr(openalex, "_cache_root", lambda: cache_root)
    monkeypatch.setenv("OPENALEX_API_KEY", "")
    return openalex, cache_root


def _install(monkeypatch, stub):
    monkeypatch.setattr(openalex.requests, "get", stub)


def test_search_parses_results(env, monkeypatch):
    module, _ = env
    stub = HttpStub(FakeResponse(payload=SEARCH_PAYLOAD))
    _install(monkeypatch, stub)

    data = module.search("reproducibility", max_results=5, year="2020-2026", oa_only=True)

    assert data["count"] == 1
    assert data["returned"] == 1
    assert data["cached"] is False
    work = data["results"][0]
    assert work["title"] == "Reproducibility in practice"
    assert work["authors"] == ["Alice Smith", "Bob Jones"]
    assert work["year"] == 2024
    assert work["venue"] == "Journal of Tests"
    assert (work["volume"], work["issue"], work["pages"]) == ("12", "3", "45-67")
    assert work["doi"] == "10.1234/abc"
    assert work["cited_by_count"] == 42
    assert work["is_oa"] is True
    assert work["oa_status"] == "gold"
    assert work["pdf_url"] == "https://example.org/article.pdf"
    assert work["abstract"] == "We study reproducibility."

    _, params = stub.calls[0]
    assert params["search"] == "reproducibility"
    assert params["per-page"] == "5"
    assert params["filter"] == "publication_year:2020-2026,is_oa:true"


def test_abstract_is_rebuilt_in_position_order():
    inverted = {"world.": [2], "hello": [0], "brave": [1]}
    assert openalex.reconstruct_abstract(inverted) == "hello brave world."
    assert openalex.reconstruct_abstract({}) == ""
    assert openalex.reconstruct_abstract(None) == ""


def test_missing_abstract_is_empty_not_invented(env, monkeypatch):
    module, _ = env
    work = dict(WORK)
    work.pop("abstract_inverted_index")
    _install(monkeypatch, HttpStub(FakeResponse(payload={"meta": {"count": 1}, "results": [work]})))

    result = module.search("x")
    assert result["results"][0]["abstract"] == ""


def test_cache_hit_does_not_repeat_request(env, monkeypatch):
    module, cache_root = env
    stub = HttpStub(FakeResponse(payload=SEARCH_PAYLOAD))
    _install(monkeypatch, stub)

    first = module.search("reproducibility")
    second = module.search("reproducibility")

    assert len(stub.calls) == 1
    assert first["cached"] is False
    assert second["cached"] is True
    assert second["results"] == first["results"]
    assert list(cache_root.glob("*.json")), "缓存文件应落在 tmp/cache/openalex/"


def test_refresh_bypasses_cache(env, monkeypatch):
    module, _ = env
    stub = HttpStub(FakeResponse(payload=SEARCH_PAYLOAD))
    _install(monkeypatch, stub)

    module.search("reproducibility")
    module.search("reproducibility", refresh=True)
    assert len(stub.calls) == 2


def test_expired_cache_refetches(env, monkeypatch):
    module, cache_root = env
    stub = HttpStub(FakeResponse(payload=SEARCH_PAYLOAD))
    _install(monkeypatch, stub)

    module.search("reproducibility")
    for path in cache_root.glob("*.json"):
        old = 0  # 1970：必然超过 7 天 TTL
        import os
        os.utime(path, (old, old))
    module.search("reproducibility")
    assert len(stub.calls) == 2


def test_rate_limit_message_and_exit_code(env, monkeypatch):
    module, _ = env
    _install(monkeypatch, HttpStub(
        FakeResponse(status_code=429, headers={"Retry-After": "120"}, text="too many")
    ))

    with pytest.raises(module.RateLimitError) as exc:
        module.search("x")

    message = str(exc.value)
    assert "限流" in message and "429" in message
    assert "120 秒" in message
    assert "OPENALEX_API_KEY" in message
    assert exc.value.exit_code == 4


def test_invalid_key_message(env, monkeypatch):
    module, _ = env
    _install(monkeypatch, HttpStub(FakeResponse(status_code=401, text="unauthorized")))

    with pytest.raises(module.AuthError) as exc:
        module.search("x")
    assert "OPENALEX_API_KEY" in str(exc.value)
    assert exc.value.exit_code == 4


def test_no_key_hint_goes_to_stderr(env, monkeypatch, capsys):
    module, _ = env
    _install(monkeypatch, HttpStub(FakeResponse(payload=SEARCH_PAYLOAD)))

    module.search("x")
    err = capsys.readouterr().err
    assert "约 100 次/天" in err
    assert "OPENALEX_API_KEY" in err


def test_work_by_doi_builds_api_path(env, monkeypatch):
    module, _ = env
    stub = HttpStub(FakeResponse(payload=WORK))
    _install(monkeypatch, stub)

    data = module.fetch_work("https://doi.org/10.1234/abc")
    assert data["work"]["doi"] == "10.1234/abc"
    url, params = stub.calls[0]
    assert url.endswith("/works/doi:10.1234/abc")
    assert params == {}  # 无 key 时不伪造 mailto 等参数


def test_work_not_found_message(env, monkeypatch):
    module, _ = env
    _install(monkeypatch, HttpStub(FakeResponse(status_code=404, text="not found")))

    with pytest.raises(module.NotFoundError) as exc:
        module.fetch_work("W999")
    assert "未找到" in str(exc.value)
    assert exc.value.exit_code == 3


@pytest.mark.parametrize("raw,expected", [
    ("10.1234/abc", "doi:10.1234/abc"),
    ("doi:10.1234/abc", "doi:10.1234/abc"),
    ("https://openalex.org/W2741809807", "W2741809807"),
    ("w2741809807", "W2741809807"),
])
def test_identifier_normalization(raw, expected):
    assert openalex._normalize_identifier(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("2023", "2023"),
    ("2020-2026", "2020-2026"),
    ("2020-", ">2019"),
    ("-2026", "<2027"),
])
def test_year_filter_formats(raw, expected):
    assert openalex._parse_year_filter(raw) == expected


def test_invalid_year_is_usage_error():
    with pytest.raises(openalex.UsageError):
        openalex._parse_year_filter("2026-2020")
    with pytest.raises(openalex.UsageError):
        openalex._parse_year_filter("last year")


def test_main_json_output(env, monkeypatch, capsys):
    module, _ = env
    _install(monkeypatch, HttpStub(FakeResponse(payload=SEARCH_PAYLOAD)))

    assert module.main(["search", "reproducibility", "--json"]) == 0
    out = capsys.readouterr().out
    import json
    payload = json.loads(out)
    assert payload["source"] == "openalex"
    assert payload["results"][0]["title"] == "Reproducibility in practice"


def test_main_error_exit_code(env, monkeypatch, capsys):
    module, _ = env
    _install(monkeypatch, HttpStub(FakeResponse(status_code=429, text="too many")))

    assert module.main(["search", "x"]) == 4
    assert "限流" in capsys.readouterr().err


def test_cache_dir_is_under_project_tmp(monkeypatch, tmp_path):
    """非项目目录退回 cwd；项目内落在 <项目>/tmp/cache/openalex/。"""
    module = openalex
    project = tmp_path / "paper"
    project.mkdir()
    (project / ".papergate_config").write_text("[project]\n", encoding="utf-8")
    monkeypatch.setattr(module, "find_project_root", lambda: project)
    assert module._cache_root() == project / "tmp" / "cache" / "openalex"
