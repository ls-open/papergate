# PaperGate — writing 阶段检查包（底座底线版）
from .figures_dataflow import (
    check_figure_exists,
    check_figure_references,
)
from .paper_text import (
    check_citation_format,
    check_paper_comment_blocks,
    check_paper_forbidden_syntax,
    check_paper_image_files,
    check_paper_md_frontmatter,
    check_paper_references_heading,
    check_paper_title_hierarchy,
    check_template_placeholder,
)
from .scripts_structure import (
    check_raw_data_archive,
    check_results_manifest,
    check_write_dir_clean,
)
from .tables import (
    check_table_data_closure,
    check_table_references,
)

__all__ = [
    "check_citation_format",
    "check_figure_exists",
    "check_figure_references",
    "check_paper_comment_blocks",
    "check_paper_forbidden_syntax",
    "check_paper_image_files",
    "check_paper_md_frontmatter",
    "check_paper_references_heading",
    "check_paper_title_hierarchy",
    "check_raw_data_archive",
    "check_results_manifest",
    "check_table_data_closure",
    "check_table_references",
    "check_template_placeholder",
    "check_write_dir_clean",
]
