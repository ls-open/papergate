#!/usr/bin/env python3
"""OpenAlex 元数据检索：查文献、核对年份/DOI/被引/OA 状态。

定位：**补元数据，不替代 Zotero/CNKI**。OpenAlex 以英文、有 DOI 的文献为主，
中文文献覆盖弱，摘要可能缺失，不提供全文。它回答「这篇文献的元数据是什么」，
不回答「这篇文献值不值得引」——引用前仍须进 Zotero 库核验原文。

用法:
  python3 ../papergate/papergate.py lit openalex search "<query>" [--max N] [--year 2020-2026] [--oa] [--json]
  python3 ../papergate/papergate.py lit openalex work <doi|W...> [--json]

凭据：读取 OPENALEX_API_KEY（可选）。无 key 时照常查询，但公共额度约 100 次/天。
缓存：项目 tmp/cache/openalex/，TTL 7 天；--refresh 强制重取。

退出码：0 成功；1 网络/服务端错误；2 参数错误；3 未找到；4 鉴权/限流。
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote

import requests

_SCRIPT_DIR = Path(__file__).parent.resolve()
sys.path.insert(0, str(_SCRIPT_DIR))
sys.path.insert(0, str(_SCRIPT_DIR.parent.parent / "tools"))
from skill_api import configure_logging, find_project_root, get_logger  # noqa: E402
from sync_zotero import _load_literature_env  # noqa: E402

# 凭据与 Zotero 共用同一套加载顺序（显式路径 > 用户配置 > 技能目录 .env）。
_load_literature_env()

logger = get_logger(__name__)

BASE_URL = "https://api.openalex.org"
DEFAULT_MAX = 10
MAX_PER_PAGE = 200          # OpenAlex 单页上限
CACHE_TTL_SECONDS = 7 * 24 * 3600
CACHE_VERSION = 1
TIMEOUT = 20

NO_KEY_NOTE = (
    "未配置 OPENALEX_API_KEY：使用 OpenAlex 公共额度（约 100 次/天）。"
    "申请 key 后写入 ~/.config/papergate/literature-manager.env"
)


class OpenAlexError(Exception):
    """OpenAlex 查询失败；exit_code 供 CLI 如实上抛。"""

    exit_code = 1


class UsageError(OpenAlexError):
    exit_code = 2


class NotFoundError(OpenAlexError):
    exit_code = 3


class AuthError(OpenAlexError):
    exit_code = 4


class RateLimitError(OpenAlexError):
    exit_code = 4


def _api_key():
    return (os.environ.get("OPENALEX_API_KEY") or "").strip()


def _warn_no_key():
    """无 key 不是错误，但必须显式提示——否则用户会以为限流是数据缺失。"""
    if not _api_key():
        print(f"提示：{NO_KEY_NOTE}", file=sys.stderr)


def _cache_root():
    """项目级缓存目录；不在项目内时退回当前目录。"""
    root = find_project_root()
    return (root or Path.cwd()) / "tmp" / "cache" / "openalex"


def _cache_key(path, params):
    """请求指纹：api_key 不参与（换 key 不改变结果），参数排序保证同请求同 key。"""
    clean = {k: v for k, v in params.items() if k != "api_key"}
    raw = json.dumps({"v": CACHE_VERSION, "path": path, "params": clean},
                     sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _read_cache(cache_file):
    try:
        if time.time() - cache_file.stat().st_mtime > CACHE_TTL_SECONDS:
            return None
        payload = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("v") != CACHE_VERSION:
        return None
    data = payload.get("data")
    return data if isinstance(data, dict) else None


def _write_cache(cache_file, data):
    """缓存写失败不影响查询：结果已拿到，缓存只是省流量。"""
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_file.with_name(f"{cache_file.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"v": CACHE_VERSION, "fetched_at": time.time(), "data": data},
                                  ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, cache_file)
    except OSError as e:
        logger.warning("缓存写入失败（不影响本次查询）: %s", e)


def _error_detail(resp):
    try:
        payload = resp.json()
    except ValueError:
        return (resp.text or "").strip()[:200]
    if isinstance(payload, dict):
        for key in ("message", "error", "detail"):
            value = payload.get(key)
            if value:
                return str(value)[:300]
    return str(payload)[:200]


def _check_response(resp, not_found):
    code = resp.status_code
    if code == 404:
        raise NotFoundError(not_found)
    if code in (401, 403):
        raise AuthError(
            f"OpenAlex 拒绝访问（{code}）：OPENALEX_API_KEY 可能无效或已过期。"
            "检查凭据，或临时清空该变量改用公共额度（约 100 次/天）。"
        )
    if code == 429:
        retry = (resp.headers or {}).get("Retry-After")
        wait = f"约 {retry} 秒后" if retry else "几分钟后"
        raise RateLimitError(
            f"触发 OpenAlex 限流（429）：请{wait}重试。"
            "无 key 时公共额度约 100 次/天；配置 OPENALEX_API_KEY 可提高额度。"
        )
    if code >= 500:
        raise OpenAlexError(f"OpenAlex 服务端错误（{code}），请稍后重试。")
    if code != 200:
        raise OpenAlexError(f"OpenAlex 返回异常状态 {code}：{_error_detail(resp)}")


def _http_get(path, params):
    try:
        return requests.get(
            BASE_URL + path,
            params=params,
            timeout=TIMEOUT,
            headers={"User-Agent": "papergate-literature-manager"},
        )
    except requests.exceptions.RequestException as e:
        raise OpenAlexError(f"网络连接失败：无法访问 OpenAlex（{e}）。检查网络/代理后重试。")


def _api_get(path, params, refresh=False, not_found="OpenAlex 未找到对应资源。"):
    """带 7 天缓存的 GET；返回 (data, 是否命中缓存)。"""
    params = dict(params or {})
    key = _api_key()
    if key:
        params["api_key"] = key

    cache_file = _cache_root() / f"{_cache_key(path, params)}.json"
    if not refresh:
        cached = _read_cache(cache_file)
        if cached is not None:
            return cached, True

    resp = _http_get(path, params)
    _check_response(resp, not_found)
    try:
        data = resp.json()
    except ValueError:
        raise OpenAlexError("OpenAlex 返回了无法解析的响应（非 JSON）。")
    if not isinstance(data, dict):
        raise OpenAlexError("OpenAlex 返回的响应结构异常（顶层不是对象）。")

    _write_cache(cache_file, data)
    return data, False


def reconstruct_abstract(inverted):
    """把 OpenAlex 的 abstract_inverted_index 还原为正常词序文本。

    格式：{词: [位置, ...]}。位置可能有空洞或重复词，按位置排序即可还原；
    缺失/格式异常时返回空串——**没有摘要**必须表现为空，不能编造。
    """
    if not isinstance(inverted, dict) or not inverted:
        return ""
    positioned = []
    for word, positions in inverted.items():
        if not isinstance(positions, (list, tuple)):
            continue
        for pos in positions:
            if isinstance(pos, int) and pos >= 0:
                positioned.append((pos, str(word)))
    positioned.sort(key=lambda item: item[0])
    return " ".join(word for _, word in positioned)


def _first_url(*values):
    for value in values:
        if isinstance(value, str) and value.startswith("http"):
            return value
    return ""


def _pdf_url(work):
    best = work.get("best_oa_location") or {}
    primary = work.get("primary_location") or {}
    candidates = [best.get("pdf_url"), primary.get("pdf_url")]
    for loc in work.get("locations") or []:
        if isinstance(loc, dict):
            candidates.append(loc.get("pdf_url"))
    return _first_url(*candidates)


def normalize_work(work):
    """OpenAlex work → 稳定、扁平的字段集（文本与 JSON 共用）。"""
    biblio = work.get("biblio") or {}
    primary = work.get("primary_location") or {}
    source = primary.get("source") or {}
    open_access = work.get("open_access") or {}

    authors = []
    for authorship in work.get("authorships") or []:
        name = (authorship.get("author") or {}).get("display_name")
        if name:
            authors.append(name)

    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", work.get("doi") or "", flags=re.I).strip()
    first_page = biblio.get("first_page") or ""
    last_page = biblio.get("last_page") or ""
    if first_page and last_page and first_page != last_page:
        pages = f"{first_page}-{last_page}"
    else:
        pages = first_page or last_page

    return {
        "id": work.get("id") or "",
        "doi": doi,
        "title": work.get("display_name") or work.get("title") or "",
        "authors": authors,
        "year": work.get("publication_year"),
        "publication_date": work.get("publication_date") or "",
        "type": work.get("type") or "",
        "venue": source.get("display_name") or "",
        "volume": biblio.get("volume") or "",
        "issue": biblio.get("issue") or "",
        "pages": pages,
        "cited_by_count": work.get("cited_by_count") or 0,
        "is_oa": bool(open_access.get("is_oa")),
        "oa_status": open_access.get("oa_status") or "closed",
        "pdf_url": _pdf_url(work),
        "oa_url": open_access.get("oa_url") or "",
        "landing_page_url": primary.get("landing_page_url") or "",
        "abstract": reconstruct_abstract(work.get("abstract_inverted_index")),
    }


def _parse_year_filter(spec):
    """`2020` / `2020-2026` / `2020-` / `-2026` → OpenAlex filter 值。"""
    spec = (spec or "").strip()
    if re.fullmatch(r"\d{4}", spec):
        return spec
    match = re.fullmatch(r"(\d{4})?-(\d{4})?", spec)
    if not match or not (match.group(1) or match.group(2)):
        raise UsageError(
            f"--year 格式无法识别：{spec!r}。示例：2023、2020-2026、2020-、-2026。"
        )
    start, end = match.group(1), match.group(2)
    if start and end:
        if int(start) > int(end):
            raise UsageError(f"--year 起点大于终点：{spec!r}。")
        return f"{start}-{end}"
    if start:
        return f">{int(start) - 1}"
    return f"<{int(end) + 1}"


def search(query, max_results=DEFAULT_MAX, year=None, oa_only=False, refresh=False):
    query = (query or "").strip()
    if not query:
        raise UsageError('检索词不能为空。用法: lit openalex search "<query>"')
    if not 1 <= max_results <= MAX_PER_PAGE:
        raise UsageError(f"--max 必须在 1-{MAX_PER_PAGE} 之间。")

    filters = []
    if year:
        filters.append(f"publication_year:{_parse_year_filter(year)}")
    if oa_only:
        filters.append("is_oa:true")

    params = {"search": query, "per-page": str(max_results)}
    if filters:
        params["filter"] = ",".join(filters)

    _warn_no_key()
    not_found = "OpenAlex 检索接口返回 404：请检查请求或稍后重试。"
    data, cached = _api_get("/works", params, refresh=refresh, not_found=not_found)
    results = [normalize_work(item) for item in data.get("results") or []
               if isinstance(item, dict)]
    meta = data.get("meta") or {}
    return {
        "source": "openalex",
        "cached": cached,
        "no_api_key": not _api_key(),
        "query": query,
        "year": year or "",
        "oa_only": bool(oa_only),
        "count": meta.get("count", len(results)),
        "returned": len(results),
        "results": results,
    }


def _normalize_identifier(raw):
    """DOI / OpenAlex Work ID → API 路径片段。"""
    value = (raw or "").strip()
    if not value:
        raise UsageError("需要 DOI 或 OpenAlex Work ID。")
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value, flags=re.I)
    value = re.sub(r"^doi:\s*", "", value, flags=re.I)
    if re.fullmatch(r"10\.\d{4,9}/\S+", value):
        return f"doi:{value}"
    match = re.fullmatch(r"(?:https?://openalex\.org/)?(W\d+)", value, flags=re.I)
    if match:
        return match.group(1).upper()
    raise UsageError(
        f"无法识别的标识符：{raw!r}。请给 DOI（如 10.1234/abc）"
        "或 OpenAlex Work ID（如 W2741809807）。"
    )


def fetch_work(identifier, refresh=False):
    path = f"/works/{quote(_normalize_identifier(identifier), safe='/:')}"
    not_found = (
        f"未找到该文献：{identifier}。确认 DOI/ID 是否正确；"
        "也可能未被 OpenAlex 收录（中文文献覆盖较弱）。"
    )
    _warn_no_key()
    data, cached = _api_get(path, {}, refresh=refresh, not_found=not_found)
    return {
        "source": "openalex",
        "cached": cached,
        "no_api_key": not _api_key(),
        "work": normalize_work(data),
    }


def _authors_line(authors, limit=6):
    if not authors:
        return "作者未知"
    shown = ", ".join(authors[:limit])
    if len(authors) > limit:
        shown += f" 等（共 {len(authors)} 人）"
    return shown


def _volume_issue_pages(work):
    volume = work.get("volume") or ""
    issue = work.get("issue") or ""
    pages = work.get("pages") or ""
    parts = ""
    if volume:
        parts = volume
    if issue:
        parts += f"({issue})"
    if pages:
        parts += f": {pages}" if parts else pages
    return parts


def _print_work_text(work, index=None):
    head = f"[{index}] " if index is not None else ""
    print(f"{head}{work.get('title') or '（无标题）'}")
    print(f"    作者: {_authors_line(work.get('authors'))}")

    place = " · ".join(str(x) for x in [work.get("year") or "", work.get("venue") or ""] if x)
    if work.get("type"):
        place = f"{place} · {work['type']}" if place else work["type"]
    if place:
        print(f"    出处: {place}")

    facts = []
    vip = _volume_issue_pages(work)
    if vip:
        facts.append(f"卷期页: {vip}")
    if work.get("doi"):
        facts.append(f"DOI: {work['doi']}")
    facts.append(f"被引: {work.get('cited_by_count', 0)}")
    facts.append(f"OA: {work.get('oa_status')}")
    print("    " + " · ".join(facts))

    if work.get("abstract"):
        print(f"    摘要: {work['abstract']}")
    else:
        print("    摘要: （OpenAlex 未提供）")
    if work.get("pdf_url"):
        print(f"    PDF: {work['pdf_url']}")
    if work.get("landing_page_url"):
        print(f"    页面: {work['landing_page_url']}")
    if work.get("id"):
        print(f"    OpenAlex: {work['id']}")


def _print_search_text(data):
    scope = []
    if data.get("year"):
        scope.append(f"年份 {data['year']}")
    if data.get("oa_only"):
        scope.append("仅 OA")
    suffix = f"（{'；'.join(scope)}）" if scope else ""
    cache_note = "，缓存" if data.get("cached") else ""
    print(f"OpenAlex 检索：{data['query']}{suffix}")
    print(f"命中 {data['count']} 条，显示 {data['returned']} 条{cache_note}")

    if not data["results"]:
        print("\n无结果。可放宽 --year / 去掉 --oa，或换英文关键词"
              "（OpenAlex 对中文文献覆盖较弱）。")
        return

    for i, work in enumerate(data["results"], 1):
        print()
        _print_work_text(work, index=i)


def _print_json(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def build_parser():
    parser = argparse.ArgumentParser(
        prog="lit openalex",
        description="OpenAlex 元数据检索（英文/有 DOI 文献为主，不提供全文）",
        epilog=(
            "凭据：OPENALEX_API_KEY 可选；无 key 约 100 次/天。"
            "缓存：项目 tmp/cache/openalex/，TTL 7 天，--refresh 强制重取。"
        ),
    )
    sub = parser.add_subparsers(dest="action", required=True)

    p_search = sub.add_parser("search", help="按关键词检索文献")
    p_search.add_argument("query", nargs="+", help="检索词（英文效果最好）")
    p_search.add_argument("--max", type=int, default=DEFAULT_MAX,
                          help=f"返回条数，1-{MAX_PER_PAGE}（默认 {DEFAULT_MAX}）")
    p_search.add_argument("--year", help="年份或区间：2023 / 2020-2026 / 2020- / -2026")
    p_search.add_argument("--oa", action="store_true", help="只返回开放获取（OA）文献")
    p_search.add_argument("--refresh", action="store_true", help="忽略缓存重新请求")
    p_search.add_argument("--json", action="store_true", help="输出 JSON（进度提示走 stderr）")

    p_work = sub.add_parser("work", help="按 DOI 或 OpenAlex Work ID 查单篇")
    p_work.add_argument("identifier", help="DOI（10.1234/abc）或 OpenAlex ID（W2741809807）")
    p_work.add_argument("--refresh", action="store_true", help="忽略缓存重新请求")
    p_work.add_argument("--json", action="store_true", help="输出 JSON（进度提示走 stderr）")
    return parser


def main(argv=None):
    configure_logging()
    args = build_parser().parse_args(argv)
    try:
        if args.action == "search":
            data = search(" ".join(args.query), args.max, args.year, args.oa, args.refresh)
            if args.json:
                _print_json(data)
            else:
                _print_search_text(data)
        else:
            data = fetch_work(args.identifier, args.refresh)
            if args.json:
                _print_json(data)
            else:
                cache_note = "，缓存" if data.get("cached") else ""
                print(f"OpenAlex 文献{cache_note}")
                print()
                _print_work_text(data["work"])
        return 0
    except OpenAlexError as e:
        print(f"错误: {e}", file=sys.stderr)
        return e.exit_code


if __name__ == "__main__":
    sys.exit(main())
