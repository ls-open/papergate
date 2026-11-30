"""引用域检查包（底座底线版）：bib 闭环与防篡改 / notes 结构与摘录底线。"""
from .bib import (
    check_citation_bidirectional,
    check_bib_git_tracked,
    check_bib_duplicate_citekeys,
)
from .notes import (
    check_notes_frontmatter,
    check_notes_bib_closure,
    check_notes_flatness,
    check_evidence_card,
)

__all__ = [
    "check_citation_bidirectional",
    "check_bib_git_tracked",
    "check_bib_duplicate_citekeys",
    "check_notes_frontmatter",
    "check_notes_bib_closure",
    "check_notes_flatness",
    "check_evidence_card",
]
