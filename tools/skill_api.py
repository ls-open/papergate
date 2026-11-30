"""技能稳定接口（Skill API）。

技能与框架之间只有这一层契约：技能需要读配置、日志、bib、frontmatter 时，
从这里导入，不要反向 import `tools/lib_*` 的内部实现。

向后兼容承诺：本模块已导出的名字不删、不改签名；新增能力只追加。
技能被移除时，核心不依赖它；核心改动时，尽量不改这里。

技能贡献检查项时，函数的签名与核心检查一致：`f(ctx: ProjectContext) -> CheckResult`。
`CheckResult` / `ProjectContext` / `build_context` 就是为此导出的——不要在技能里
反向 import `tools/check_shared.py`，那不在兼容承诺内。
"""

import os
from pathlib import Path

from check_shared import (  # noqa: F401
    CHECK_DOMAINS,
    CheckResult,
    ProjectContext,
    active_package,
    build_context,
    citation_density_baseline,
    export_package_dirs,
    is_early_draft,
    is_submission_period,
    read_paper,
    stage_severity,
)
from check_writing._common import (  # noqa: F401
    split_sections as split_paper_sections,
    caption_defs_refs,
    paper_lang,
)
from lib_text import (  # noqa: F401
    MIN_PLAUSIBLE_SOURCE_WORDS,
    block_marker_issues,
    count_paper_body_words,
    count_words,
    load_frontmatter,
    mask_code_fences,
    mask_comments,
    mask_style_lines,
    mojibake_count,
    mojibake_hits,
    paper_reference_titles,
    parse_frontmatter_dict,
    read_file,
    split_at_references,
    split_frontmatter,
    strip_non_prose,
    strip_table_rows,
    style_line_values,
)
from lib_bib import (  # noqa: F401
    PAPER_CITE_PATTERN,
    bib_citekey_lines,
    cite_sentences,
    count_citations_by_key,
    extract_chapter_citations,
    normalize_doi,
    normalize_title,
    parse_bib_entries,
    parse_bib_full,
    parse_bib_keys,
    parse_bib_with_abstracts,
    parse_paper_citations,
)
from lib_notes import (  # noqa: F401
    build_evidence_inventory,
    build_notes_index,
    fingerprint_evidence_inputs,
)
from lib_config import (  # noqa: F401
    load_env_file,
    project_root_relative_hint,
    resolve_manuscript_path,
)
from lib_config import (  # noqa: F401
    DOC_KIND_PROFILES,
    active_submission_target,
    find_project_root,
    load_config,
    run_git,
    run_git_result,
    word_count_range,
)
from lib_lifecycle import (  # noqa: F401
    JOURNAL_LETTER_EXTS,
    REVISION_DIR_RE,
    REVISION_JOURNAL_LETTER,
    REVISION_LETTER,
    REVISION_MANIFEST,
    current_package,
    export_dir_of,
    package_has_deliverable,
    project_tags,
    revision_letter_state,
    revision_round_dirs,
)
from lib_log import configure_logging, get_logger  # noqa: F401


def default_output_dir(skill_name: str | None = None) -> Path:
    """技能默认输出目录（**这是取默认落点的唯一入口，技能不要自己拼路径**）。

    解析顺序（先命中先返回）：

    1. `PAPERGATE_SKILL_OUT`——框架经 `papergate.py` 转发技能命令时注入的绝对路径，
       已含技能名；技能被框架调用时一律用它，保证落点与框架的越界检查口径一致。
    2. 项目根下 `tmp/skills/<skill_name>/`——项目根优先取 `PAPERGATE_PROJECT_ROOT`
       （框架注入），否则从当前目录向上找 `.papergate_config`（`find_project_root`）。
    3. 当前工作目录下 `tmp/skills/<skill_name>/`——不在任何项目内时的兜底。

    `skill_name` 省略时返回 `tmp/skills/`（所有技能共用的暂存根）。目录不在这里创建：
    调用方需要时自行 `mkdir(parents=True, exist_ok=True)`——框架只定义「落点在哪」。

    技能硬编码 `tmp/skills/<name>/` 会在两种情况下漂移：框架换项目根、或调用方从
    子目录运行。走本函数，落点始终与框架的运行后越界检查使用同一判据。
    """
    override = os.environ.get("PAPERGATE_SKILL_OUT")
    if override:
        return Path(override).expanduser()

    project_root_env = os.environ.get("PAPERGATE_PROJECT_ROOT")
    root = Path(project_root_env).expanduser() if project_root_env else find_project_root()
    base = root if root is not None else Path.cwd()

    staging = base / "tmp" / "skills"
    return staging / skill_name if skill_name else staging

