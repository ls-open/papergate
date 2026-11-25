"""引用域检查包：bib（文献库）/ notes（笔记与证据）/ volume（体量与重复）。

原 `check_citation.py` 是 1400+ 行单体；按子域拆开后由本模块统一重导出，
`from check_citation import check_bib_quality` 等调用方无需改动。
"""
from .bib import (
    check_citation_bidirectional,
    check_bib_quality,
    check_bib_git_tracked,
    check_bib_duplicate_citekeys,
)
from .notes import (
    check_notes_frontmatter,
    check_notes_bib_closure,
    check_evidence_level,
    check_notes_flatness,
    check_evidence_card,
    _check_note_title_vs_bib,
    _TITLE_DRIFT_SOFT_RATIO,
    _CARD_HEADING_RE,
    _CARD_EXCERPT_RE,
    _CARD_PAGE_RE,
    _card_section_key,
    _parse_evidence_card,
    _excerpt_problems,
)
from .volume import (
    check_citation_volume,
    check_citation_repetition,
    check_citation_overuse,
    _VOLUME_FIELD_COVERAGE_MIN,
    _ZH_LANG_PREFIXES,
    _check_citation_volume,
    _DUP_MIN_CHARS,
    _DUP_CONTAIN_RATIO,
    _CITE_REF_RE,
    _dup_pairs,
)

__all__ = [
    "check_citation_bidirectional",
    "check_bib_quality",
    "check_bib_git_tracked",
    "check_bib_duplicate_citekeys",
    "check_notes_frontmatter",
    "check_notes_bib_closure",
    "check_evidence_level",
    "check_notes_flatness",
    "check_evidence_card",
    "_check_note_title_vs_bib",
    "_TITLE_DRIFT_SOFT_RATIO",
    "_CARD_HEADING_RE",
    "_CARD_EXCERPT_RE",
    "_CARD_PAGE_RE",
    "_card_section_key",
    "_parse_evidence_card",
    "_excerpt_problems",
    "check_citation_volume",
    "check_citation_repetition",
    "check_citation_overuse",
    "_VOLUME_FIELD_COVERAGE_MIN",
    "_ZH_LANG_PREFIXES",
    "_check_citation_volume",
    "_DUP_MIN_CHARS",
    "_DUP_CONTAIN_RATIO",
    "_CITE_REF_RE",
    "_dup_pairs",
]
