"""PaperGate 配置读取 — 定位项目路径、配置校验、git 命令与文体档位。

项目生命周期状态机（阶段/投稿包/返修轮次判定）已拆入 `lib_lifecycle.py`；
本模块保留兼容重导出，既有 `from lib_config import ...` 调用无需修改。
"""

import configparser
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional


# 字数档次预设区间
# ---- 字数区间：(文体, 语言) → 基准 ----
#
# 只给两种有可靠共识的组合。其余组合框架不猜：硬套任一端都会把正常稿件判成
# 「严重超出/不足」，不如只报告字数、由项目在 [word_count] 显式给区间。
WORD_COUNT_RANGES = {
    ("journal", "en"): {"body_min": 6000, "body_max": 10000, "abstract_max": 300},
    ("dissertation", "zh"): {"body_min": 20000, "body_max": 120000, "abstract_max": 500},
}


def word_count_range(doc_kind: str, lang: str) -> dict | None:
    """按 (文体, 语言) 取字数基准；无基准返回 None（只报告字数，不判定）。"""
    key = ((doc_kind or "journal").strip().lower(), (lang or "en").strip().lower())
    return WORD_COUNT_RANGES.get(key)


# ---- 文体档位（.papergate_config [document] kind）----
DOC_KIND_PROFILES: dict[str, dict[str, Any]] = {
    "journal": {
        "label": "期刊论文（IMRaD）",
        "citation_total_min": 30,
        "citation_total_max": None,
        "citation_recent_ratio_min": 0.40,
        "citation_foreign_min": 0,
        "density_baseline": "imrad",
    },
    "dissertation": {
        "label": "学位论文",
        "citation_total_min": 50,
        "citation_total_max": None,
        "citation_recent_ratio_min": 1.0 / 3.0,
        "citation_foreign_min": 20,
        "density_baseline": "thesis",
    },
}

# ---- paths ----

#: 项目骨架的契约目录（`template/` 的根层目录）。缺一个就是骨架没铺全。
#: 单一真相源：check_framework 的模板完整性检查与 cmd_compare 的骨架对比都引用它，
#: 两处各写一份清单迟早会分叉（一处加目录、另一处不知道）。
#: 注：review/ 不在核心骨架内（技能按约定使用，见 system.md）。
CONTRACT_DIRS = ("data", "processed", "references", "results", "scripts", "write")


def find_project_root(start: Path | None = None) -> Path | None:
    """从 start 向上查找包含 .papergate_config 的目录。未找到返回 None。"""
    if start is None:
        start = Path.cwd()
    for parent in [start] + list(start.parents):
        if (parent / ".papergate_config").exists():
            return parent
    return None


def is_framework_root(path: Path) -> bool:
    """目录是否为 PaperGate 框架仓库根：同时含 `VERSION` 与 `tools/check.py`。"""
    return (path / "VERSION").is_file() and (path / "tools" / "check.py").is_file()


def detect_framework_root(start: Path | None = None) -> Path | None:
    """从 start 向上查找框架仓库根（`is_framework_root` 判据）。"""
    cur = (start or Path.cwd()).resolve()
    for parent in [cur, *cur.parents]:
        if is_framework_root(parent):
            return parent
    return None


def _read_config_parser(project_root: Path, warn: bool = False) -> configparser.ConfigParser:
    """读取 `<project_root>/.papergate_config`；缺失或损坏时返回空 ConfigParser。"""
    config = configparser.ConfigParser()
    cfg_path = project_root / ".papergate_config"
    try:
        config.read(cfg_path, encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError):
        if warn:
            print(f"警告：.papergate_config 格式损坏或编码错误，已回退默认配置: {cfg_path}",
                  file=sys.stderr)
    return config


def write_dir_of(project_root: Path,
                 config: Optional[configparser.ConfigParser] = None) -> Path:
    """`[project] write_dir` 的轻量读取（不经 load_config 的完整路径解析）。"""
    config = _read_config_parser(project_root) if config is None else config
    return project_root / config.get("project", "write_dir", fallback="write")


def active_submission_target(project_root: Path,
                             config: Optional[configparser.ConfigParser] = None) -> str:
    """`[submission] active` 的轻量读取（不经 load_config 的完整路径解析）。"""
    config = _read_config_parser(project_root) if config is None else config
    return config.get("submission", "active", fallback="").strip()


def run_git(cwd: Path, args: list) -> Optional[str]:
    """运行 git 命令，返回 stdout.strip()。"""
    try:
        result = subprocess.run(
            ["git"] + args, cwd=str(cwd), capture_output=True, text=True, timeout=10,
        )
        return result.stdout.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return None


def run_git_result(cwd: Path, args: list) -> tuple[Optional[int], str]:
    """运行 git，返回 `(returncode, stdout.strip())`；执行异常返回 `(None, "")`。"""
    try:
        result = subprocess.run(
            ["git"] + args, cwd=str(cwd), capture_output=True, text=True, timeout=10,
        )
        return result.returncode, result.stdout.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return None, ""


# .papergate_config 认识的键。**只列代码真正会读的**——文档里提过但没实现的键
# 故意不收，让 check_papergate_config 把它当未知字段报出来，而不是默默忽略。
# 新增配置键时同步这里；tests/test_config_schema.py 会扫描源码比对，漏了会红。
CONFIG_SCHEMA = {
    "papergate": {"path"},
    "project": {
        "name", "has_data", "has_scripts", "primary_language",
        "write_dir", "scripts_dir", "results_dir", "notes_dir", "pdfs_dir", "bib_file",
        "extra_paths",
        "stage",
    },
    "document": {"kind"},
    "zotero": {"collection_key", "collection_name"},
    "word_count": {"body_min", "body_max", "abstract_max"},
    "citation": {"unused_warn_ratio", "unused_error_ratio", "total_max", "overuse_max"},
    "note_coverage": {"warn_ratio", "error_ratio"},
    "submission": {"active"},
}


def load_config(project_root: Path) -> dict:
    """读取 .papergate_config，返回配置字典。

    配置文件缺失或格式损坏时回退到默认值（不中断 CLI）——损坏的配置
    不应让整个框架不可用，各检查项会基于默认路径自行发现真实问题。
    """
    config = _read_config_parser(project_root, warn=True)

    papergate_path = config.get("papergate", "path", fallback=None)
    if papergate_path:
        papergate_dir = (project_root / papergate_path).resolve()
    else:
        papergate_dir = project_root.parent / "papergate"

    return {
        "papergate_dir": papergate_dir,
        "write_dir": project_root / config.get("project", "write_dir", fallback="write"),
        "scripts_dir": project_root / config.get("project", "scripts_dir", fallback="scripts"),
        "results_dir": project_root / config.get("project", "results_dir", fallback="results"),
        "notes_dir": project_root / config.get("project", "notes_dir", fallback="references/notes"),
        "pdfs_dir": project_root / config.get("project", "pdfs_dir", fallback="references/pdfs"),
        "bib_file": project_root / config.get("project", "bib_file", fallback="write/references.bib"),
        "project_root": project_root,
        "project_name": config.get("project", "name", fallback=None),
        "has_data": config.getboolean("project", "has_data", fallback=True),
        "has_scripts": config.getboolean("project", "has_scripts", fallback=True),
        "primary_language": config.get("project", "primary_language", fallback="en"),
        "doc_kind": config.get("document", "kind", fallback="journal"),
        "word_count_custom_body_min": config.getint("word_count", "body_min", fallback=None),
        "word_count_custom_body_max": config.getint("word_count", "body_max", fallback=None),
        "word_count_custom_abstract_max": config.getint("word_count", "abstract_max", fallback=None),
        "citation_unused_warn_ratio": config.getfloat("citation", "unused_warn_ratio", fallback=0.50),
        "citation_unused_error_ratio": config.getfloat("citation", "unused_error_ratio", fallback=0.85),
        "citation_volume_total_max": config.getint("citation", "total_max", fallback=None),
        "citation_overuse_max": config.getint("citation", "overuse_max", fallback=None),
        "zotero_collection_key": config.get("zotero", "collection_key", fallback=None),
        "note_coverage_warn_ratio": config.getfloat("note_coverage", "warn_ratio", fallback=0.50),
        "note_coverage_error_ratio": config.getfloat("note_coverage", "error_ratio", fallback=0.30),
        "submission_active": config.get("submission", "active", fallback="").strip(),
        "extra_paths": [
            p.strip().strip("/") for p in
            re.split(r"[,\n]+", config.get("project", "extra_paths", fallback=""))
            if p.strip()
        ],
    }


# 向下兼容重导出：生命周期状态机已迁至 lib_lifecycle.py。
# 必须**惰性**转发（PEP 562）：lib_lifecycle 自身依赖本模块的配置原语，
# 若在导入期反向 import 它，先导入 lib_lifecycle 的进程会拿到半初始化模块
# （ImportError: partially initialized module）。模块级 __getattr__ 让依赖保持单向。
_LIFECYCLE_EXPORTS = frozenset({
    "JOURNAL_LETTER_EXTS",
    "REVISION_DIR_RE",
    "REVISION_JOURNAL_LETTER",
    "REVISION_LETTER",
    "REVISION_MANIFEST",
    "STAGE_KEY_MAP",
    "_paper_body_is_empty",
    "current_package",
    "detect_stage",
    "detect_status",
    "export_dir_of",
    "export_package_dirs_of",
    "has_submission_evidence",
    "latest_revision_dir",
    "package_deliverables",
    "package_has_deliverable",
    "project_tags",
    "revision_letter_state",
    "revision_package_of",
    "revision_round_dirs",
})


def __getattr__(name: str) -> Any:
    if name in _LIFECYCLE_EXPORTS:
        import lib_lifecycle

        return getattr(lib_lifecycle, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
