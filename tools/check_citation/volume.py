# PaperGate — citation 域检查（注册为 writing+citation 多阶段）
import datetime
import re


from check_shared import (
    citation_density_baseline,
    CheckResult,
    stage_severity,
)
from lib_config import DOC_KIND_PROFILES
from lib_common import (
    count_citations_by_key,
    cite_sentences,
    mask_comments,
    normalize_title,
    extract_chapter_citations,
    parse_paper_citations,
    paper_reference_titles,
    read_file,
    split_at_references,
    split_frontmatter,
)

#: 单篇文献被引次数上限：超过只提醒（同一篇撑起多段论证通常是论证单一）

CITATION_OVERUSE_MAX = 5

# 各 BibTeX 类型特有必填字段（title/author/year 全类型必填，见 check_bib_quality）。
# 数据表驱动，避免逐类型 if/elif 链；journal 另有占位符污染检测（见 check_bib_quality）。
_VOLUME_FIELD_COVERAGE_MIN = 0.8

#: 视为中文的语言值前缀（Zotero 常见 `zh` / `zh-CN` / `chinese` / `chi`）。
_ZH_LANG_PREFIXES = ("zh", "chi", "中文", "汉语")


def _check_citation_volume(cr, ctx, cited_keys: set, bib_entries: dict | None) -> None:
    """文献体量：总引用数 / 近五年占比 / 外文文献数。

    **四项对所有文体一致判定**——文体差异只体现在档位数值（`DOC_KIND_PROFILES`），
    不按文体在代码里分叉出两套行为。**只有总量上限**可由项目配置
    `[citation] total_max` 覆盖（它是目标刊属性）；下限 / 时效 / 外文三项目前
    只取框架档位默认值，文案不得声称可配置。

    各轴判什么：
    - **下限 / 时效 / 外文**：论文本身的体量，对着**源稿**判。
    - **上限**：语义上是**目标刊**属性（CP ≤60、Nature 常见上百），且源稿按目标裁剪
      是正常操作（源稿保持期刊无关）——故**投稿期对着投稿副本判**，无副本时退回源稿。
      默认不设上限；项目知道目标刊上限时用 `[citation] total_max` 显式设。

    bib 缺 year / language 字段、覆盖率不足时该轴记 add_unverifiable——**不虚报达标
    也不虚报不达标**（判定不了 ≠ 没问题，见 README §三）。
    """
    doc_kind = (ctx.project_config.get("doc_kind") or "journal").strip().lower()
    profile = DOC_KIND_PROFILES.get(doc_kind, DOC_KIND_PROFILES["journal"])

    # 阈值来源：文体档位给基准；只有总量上限允许项目覆盖（它是目标刊属性）。
    # 下限 / 时效 / 外文三项 lib_config 尚未映射项目配置，不能写成"项目配置可覆盖"。
    min_total = profile["citation_total_min"]
    max_total = ctx.project_config.get("citation_volume_total_max", profile["citation_total_max"])
    min_ratio = profile["citation_recent_ratio_min"]
    min_foreign = profile["citation_foreign_min"]

    total = len(cited_keys)
    entries = bib_entries or {}
    this_year = datetime.date.today().year

    year_known = recent = 0
    lang_known = foreign = 0
    for key in cited_keys:
        fields = (entries.get(key) or {}).get("fields") or {}
        year = str(fields.get("year") or (fields.get("date") or ""))[:4]
        if year.isdigit():
            year_known += 1
            if this_year - int(year) <= 5:
                recent += 1
        lang = str(fields.get("language") or "").strip().lower()
        if lang:
            lang_known += 1
            if not lang.startswith(_ZH_LANG_PREFIXES):
                foreign += 1

    recent_pct = f"{100 * recent / year_known:.0f}%" if year_known else "—"
    cr.add_detail({
        "doc_kind": doc_kind,
        "total_cited": total,
        "recent5": recent,
        "recent5_pct": recent_pct,
        "year_known": year_known,
        "foreign": foreign,
        "lang_known": lang_known,
        "limits": {"total_min": min_total, "total_max": max_total,
                   "recent_ratio_min": min_ratio, "foreign_min": min_foreign},
    })

    sev = stage_severity(ctx, "minor", "major")
    is_error = sev == "major"

    def _gate(ok: bool, msg: str, item_detail: dict) -> None:
        cr.add(True, item_detail, **({("error" if is_error else "warning"): msg} if not ok else {}),
               severity=sev)

    if min_total:
        _gate(total >= min_total,
              f"文献总量不足：正文引用去重 {total} 篇 < 下限 {min_total} 篇"
              f"（下限来源：框架默认档位 {doc_kind}）",
              {"total_cited": total, "min": min_total})

    if max_total:
        # 上限是**目标刊**属性。单源后没有「源稿 → 投稿副本裁剪」这一步：交付稿就是源稿，
        # 所以直接在源稿上判——投某个刊就把引用裁到该刊上限，正是单源模型的要求。
        _gate(total <= max_total,
              f"文献总量超上限：正文引用去重 {total} 篇 > 上限 {max_total} 篇"
              f"（上限来源："
              f"{'项目配置 [citation] total_max' if ctx.project_config.get('citation_volume_total_max') is not None else f'框架默认档位 {doc_kind}'}）",
              {"total_cited": total, "max": max_total})

    if min_foreign:
        if lang_known < total * _VOLUME_FIELD_COVERAGE_MIN:
            cr.add_unverifiable(
                {"total_cited": total, "lang_known": lang_known, "foreign": foreign},
                reason=f"外文文献数无法判定：{total} 篇被引文献中仅 {lang_known} 篇在 bib 里带 "
                       f"language 字段（需 ≥{int(total * _VOLUME_FIELD_COVERAGE_MIN)} 篇）。"
                       "请用 文献技能同步补全条目语言字段后重跑")
        else:
            _gate(foreign >= min_foreign,
                  f"外文文献不足：{foreign} 篇 < 下限 {min_foreign} 篇"
                  f"（下限来源：框架默认档位 {doc_kind}）",
                  {"foreign": foreign, "min": min_foreign})

    if min_ratio:
        if year_known < total * _VOLUME_FIELD_COVERAGE_MIN:
            cr.add_unverifiable(
                {"total_cited": total, "year_known": year_known, "recent5": recent},
                reason=f"近五年占比无法判定：{total} 篇被引文献中仅 {year_known} 篇在 bib 里带 "
                       f"出版年字段。请同步补全年份后重跑")
        else:
            need = int(min_ratio * total) + (1 if min_ratio * total % 1 else 0)
            _gate(recent >= need,
                  f"近五年文献占比不足：{recent}/{total} = {recent_pct} < 下限 "
                  f"{int(min_ratio * 100)}%（{need} 篇；下限来源：框架默认档位 {doc_kind}）",
                  {"recent5": recent, "total": total, "recent5_pct": recent_pct,
                   "min_pct": int(min_ratio * 100)})


def check_citation_volume(ctx, bib_entries: dict | None = None) -> CheckResult:
    """引用密度检查：各章节引用键数（citation-standards.md §二柔性基准）

    采用"绝对值与百分比取较低者"的柔性规则，适配不同规模论文。
    注：段占比和平均每段引用数需要段落解析，此处只检查引用键数。
    段级密度由审查技能/人工判断。
    """
    cr = CheckResult("引用密度（各章节引用键数）")
    paper_content = read_file(ctx.paper_md)
    if not paper_content:
        cr.add(True, detail={"note": "write/paper.md 不存在（首次创建前正常）"})
        return cr

    # 剥离 frontmatter 与 References 后再统计（与其他检查的输入清洗约定一致）：
    # frontmatter 中的 citekey 或嵌入的原始 bibtex 会虚增章节引用密度。
    # 先掩注释再切 References——注释里独占一行的 `# References` 不能腰斩正文。
    _, _body = split_frontmatter(paper_content)
    _body = mask_comments(_body)
    _body, _ = split_at_references(_body, paper_reference_titles(paper_content))
    chapters = extract_chapter_citations(_body)
    all_paper_citekeys = set(parse_paper_citations(_body))
    if not chapters:
        # 解析失败保护：不能静默通过，否则引用密度检查形同虚设
        cr.add(True, detail={"note": "未检测到章节"},
               warning="paper.md 中未检测到章节标题（格式应为 '# N. 标题' 或 '# 第N章 标题'，支持 1-3 级标题）。章节引用密度检查无法执行，请检查标题格式。")
        # 核心解耦：即使未分出章节，仍需核验全文总引用量与时效性门禁，不能静默跳过
        _check_citation_volume(cr, ctx, all_paper_citekeys, bib_entries)
        return cr

    # 计算全文总引用键数（去重）
    all_citekeys = set(all_paper_citekeys)
    for info in chapters.values():
        all_citekeys.update(info["citekeys"])
    total_citekeys = len(all_citekeys)

    baseline = citation_density_baseline(ctx.project_config.get("doc_kind", "journal"))
    for ch_label, (min_keys, pct_min) in baseline.items():
        if ch_label not in chapters:
            # 章节缺失不静默通过：5 章合并结构（如 §5 含 Conclusion）也允许，
            # 但需确认引用已转移到合并章节
            cr.add(True, {"chapter": ch_label, "exists": False},
                   warning=f"paper.md 未检测到 {ch_label} 章节（若为合并结构，请确认引用已转移到合并章节；否则应补全章节）")
            continue

        info = chapters[ch_label]
        actual_keys = info["count"]

        if min_keys == 0:
            # §4 Results 不限
            cr.add(True, {"chapter": ch_label, "actual": actual_keys, "min": "不限"})
            continue

        # 柔性规则：绝对值和百分比满足任一即达标
        meets_absolute = actual_keys >= min_keys
        if pct_min and total_citekeys > 0:
            threshold_pct = max(1, int(total_citekeys * pct_min))
            meets_pct = actual_keys >= threshold_pct
            meets = meets_absolute or meets_pct
            threshold_desc = f"≥{min_keys} 或 ≥总引用{int(pct_min*100)}%({threshold_pct})"
        else:
            meets = meets_absolute
            threshold_desc = f"≥{min_keys}"

        detail = {
            "chapter": ch_label,
            "actual_keys": actual_keys,
            "min_keys": min_keys,
            "pct_min": pct_min,
            "total_citekeys": total_citekeys,
            "citekeys": info["citekeys"],
        }
        if not meets:
            if stage_severity(ctx, "minor", "major") == "major":
                cr.add(False, detail,
                       error=f"{ch_label} 引用键数不足: {actual_keys} < {threshold_desc}（投稿期硬门禁，必须达标后再投稿）",
                       severity="major")
            else:
                cr.add(True, detail,
                       warning=f"{ch_label} 引用键数不足: {actual_keys} < {threshold_desc}（写作期提示，投稿前必须达标）。AI 可在后续写作中补充引用",
                       severity="minor")
        else:
            cr.add(True, detail)

    # 文献体量（总量 / 时效 / 外文）——与各章密度同属"引用够不够"的题，共用本项
    _check_citation_volume(cr, ctx, all_citekeys, bib_entries)

    return cr

_DUP_MIN_CHARS = 15      # 归一化后短于这个长度不参检——短句天然容易撞
_DUP_CONTAIN_RATIO = 0.8  # 一个包含另一个时，长度比超过此值才算重复
_CITE_REF_RE = re.compile(r"@[A-Za-z][A-Za-z0-9_\-]*")


def _dup_pairs(sentences: dict) -> list:
    """在同一 citekey 的支撑句里找**近乎逐字相同**的成对。

    三条排除（都从我方"误报"顾虑来）：
    1. 归一化后 < `_DUP_MIN_CHARS` 字 → 短句（"……的评审时延研究"）天然易撞，不算；
    2. **摘要节内** → 摘要是全文浓缩，与正文某句撞是正常的（同 C2 的豁免理由）；
    3. **同一小节内** → 那是"一段里重复引一篇"，另一回事，由 overuse 管。
    """
    def norm(core: str) -> str:
        # **先摘掉 `@citekey` 再归一化**——它是引用标记不是散文。
        # 不摘的话，「评审时延研究 @some_key」光键名就贡献 11 个字符，
        # 一句 6 字的话会被顶过 `_DUP_MIN_CHARS`，短句豁免直接失效。
        return normalize_title(_CITE_REF_RE.sub("", core))

    by_key: dict = {}
    for key, entries in sentences.items():
        # 每条支撑句带小节地址；(小节, 句) 去重后再两两比
        items = sorted({(sec, core) for sec, core in entries})
        seen: list = []
        for sec, core in items:
            if "abstract" in sec.lower() or "摘要" in sec:
                continue
            n = norm(core)
            if len(n) < _DUP_MIN_CHARS:
                continue
            seen.append((sec, core, n))
        for i in range(len(seen)):
            for j in range(i + 1, len(seen)):
                s1, c1, n1 = seen[i]
                s2, c2, n2 = seen[j]
                if s1 == s2:
                    continue          # 同一小节内不查（见 docstring 第 3 条）
                if n1 == n2:
                    by_key.setdefault(key, []).append(
                        {"section_a": s1, "section_b": s2, "kind": "完全相同", "excerpt": c1})
                elif n1 in n2 or n2 in n1:
                    short, long_ = (n1, n2) if len(n1) < len(n2) else (n2, n1)
                    if len(short) / len(long_) >= _DUP_CONTAIN_RATIO:
                        by_key.setdefault(key, []).append(
                            {"section_a": s1, "section_b": s2, "kind": "近乎相同",
                             "excerpt": c1 if len(n1) < len(n2) else c2})
    return [{"citekey": k, "pairs": v} for k, v in sorted(by_key.items())]


def check_citation_repetition(ctx, ) -> CheckResult:
    """同一 citekey 的支撑句**近乎逐字相同**（C4 的第二个子判据）。

    C4 的主体判据查「**矛盾**」，并明确豁免"同一文献在不同章节各引一次"。
    但豁免得过头会漏掉另一种缺陷：**同一句话在两处各引一次、措辞雷同**——
    读起来像凑数。本项补这一格：判据只取"**近乎逐字相同**"，不做语义相似。

    **聚类、info 级、不阻塞**：风格问题，且判据是字符级（渐变量），做成闸门必然误伤。

    **为什么值得做**：它排除的三类（短句撞车、摘要与正文撞、同段重复引）都是
    "看起来像重复但其实正常"的情形，剔掉之后剩下的假阳性很低——这类检查唯一的风险
    就是误报刷屏，所以排除项写死了，宁漏不误。
    """
    cr = CheckResult("引用支撑句重复（同键近乎逐字相同）")
    if not ctx.paper_md.exists():
        cr.add(True, detail={"note": "write/paper.md 不存在"})
        return cr

    content = read_file(ctx.paper_md)
    _, body = split_frontmatter(content)
    # 先掩注释再切 References（与 check_word_count / count_paper_body_words 同序）
    body = mask_comments(body)
    body, _ = split_at_references(body, paper_reference_titles(content))
    hits = _dup_pairs(cite_sentences(body))

    if not hits:
        cr.add(True, detail={"note": "未发现同键支撑句近乎逐字相同的情形"})
        return cr

    total = sum(len(h["pairs"]) for h in hits)
    names = "、".join(h["citekey"] for h in hits[:5])
    more = f" 等 {len(hits)} 个键" if len(hits) > 5 else ""
    cr.add(True, {"groups": hits}, severity="info",
           warning=f"疑似重复表述 {total} 组（{len(hits)} 个 citekey：{names}{more}）"
                   f"——同一句话在两处各引一次，读起来像凑数；详见 JSON")
    return cr


def check_citation_overuse(ctx, ) -> CheckResult:
    """单篇文献被引次数统计与超频提醒

    统计 write/paper.md 正文每个 @citekey 的出现次数（原语
    lib_common.count_citations_by_key），输出频次分布直方图（被引 1 次/
    2 次/…/N 次的文献各几篇）与超阈值清单——AI 可据此决定拆引/改引。

    阈值 = .papergate_config [citation] overuse_max（默认 5，可配；
    学位论文常自定更严的单篇上限，故按项目配置）。超频仅 warning：
    同一文献在摘要+方法+讨论被多次引用也可能合法，属语义/风格判断，不给 error。
    """
    cr = CheckResult("单篇文献被引次数统计与超频提醒")
    content = read_file(ctx.paper_md)
    if not content:
        cr.add(True, detail={"note": "write/paper.md 不存在或为空，跳过"})
        return cr
    counts = count_citations_by_key(content)
    if not counts:
        cr.add(True, detail={"note": "正文未检出 @citekey 引用，跳过"})
        return cr
    # 阈值来自项目配置 [citation] overuse_max，未配置时回退常量。
    # 文档和下面的提示文案一直告诉用户可以配——这里必须真读，否则那句话是假的。
    threshold = (ctx.project_config or {}).get("citation_overuse_max") or CITATION_OVERUSE_MAX
    hist = {n: 0 for n in range(1, max(counts.values()) + 1)}
    for c in counts.values():
        hist[c] += 1
    over = {k: c for k, c in counts.items() if c > threshold}
    detail = {
        "total_refs_cited": len(counts),
        "threshold": threshold,
        "histogram": hist,  # {被引次数: 文献篇数}
        "over_threshold": {k: c for k, c in sorted(over.items(), key=lambda kv: (-kv[1], kv[0]))},
    }
    if over:
        ranked = sorted(over.items(), key=lambda kv: (-kv[1], kv[0]))
        top = "、".join(f"`@{k}`（{c} 次）" for k, c in ranked[:8])
        more = " 等" if len(over) > 8 else ""
        cr.add(
            True, detail,
            warning=(f"{len(over)}/{len(counts)} 篇文献被引超过阈值 {threshold} 次：{top}{more}。"
                     f"同一文献高频重复常意味着「反复翻炒」或可改引更相关来源；"
                     f"频次分布见 detail.histogram，超频清单见 detail.over_threshold。"
                     f"如需放宽阈值，在 .papergate_config [citation] overuse_max 调整"),
            severity="minor",
        )
    else:
        cr.add(True, detail)
    return cr
