"""PaperGate 配置读取 — 定位项目路径、配置校验、git 命令、文体档位、稿件路径解析与 .env 加载。

项目生命周期状态机（阶段/投稿包/返修轮次判定）在 `lib_lifecycle.py`；
两模块单向依赖：`lib_lifecycle` 可以 import 本模块，反过来不行。
"""

import configparser
import os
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
    "submission": {"active"},
}

# 核心会读取、但只由可选技能消费的配置键。核心不据此判定，只把值放进
# project_config 供技能使用；未安装声明该段的技能时，check 会提示「设置不会生效」，
# 避免用户以为阈值已经生效。声明方式：技能的 manifest.yaml 里写 config:。
OPTIONAL_CONFIG = {
    ("word_count", "body_min"),
    ("word_count", "body_max"),
    ("word_count", "abstract_max"),
    ("citation", "total_max"),
    ("citation", "overuse_max"),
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
        "submission_active": config.get("submission", "active", fallback="").strip(),
        "extra_paths": [
            p.strip().strip("/") for p in
            re.split(r"[,\n]+", config.get("project", "extra_paths", fallback=""))
            if p.strip()
        ],
    }


def resolve_manuscript_path(value: str, md_path: Path,
                           skill_csl_dir: Path | None = None) -> tuple[Path, str]:
    """解析稿件 YAML 里的路径值（csl / bibliography），返回 (解析到的路径, 命中的写法)。

      - `'absolute'`      — 绝对路径；
      - `'doc-relative'`  — 相对**稿件所在目录**的路径（Quarto 的解析基准）；
      - `'skill-builtin'` — **仅当传入 `skill_csl_dir` 且值写成纯文件名**（如 `apa.csl`）时，
        本地不存在就到技能内置 `csl/` 目录里按文件名找：技能自带的 30 多个 CSL 从此
        可以零拷贝引用（导出时把内置文件的绝对路径经 `-M csl=` 交给 Quarto）；
      - `''`              — 都没命中（返回最可能的目标路径，供报错展示）。

    **为什么不支持「相对项目根」**：Quarto 渲染时以稿件目录为基准，`csl/x.csl` 这类
    项目根相对写法它不认，会直接 `File '...' not found in resource path` 中断渲染。
    检查若为迁就写法而放行，就是放行一条管线走不通的路径——比报错更坏。
    写错时的可操作提示见 `project_root_relative_hint`。
    """
    p = Path(value).expanduser()
    if p.is_absolute():
        return (p, "absolute") if p.exists() else (p, "")
    cand = md_path.parent / p
    if cand.exists():
        return (cand, "doc-relative")
    if skill_csl_dir is not None and skill_csl_dir.is_dir() and p.parent == Path("."):
        builtin_cand = skill_csl_dir / p.name
        if builtin_cand.exists():
            return (builtin_cand.resolve(), "skill-builtin")
    return (cand, "")


def project_root_relative_hint(value: str, md_path: Path) -> str | None:
    """路径解析不到时，判断是不是「写成了相对项目根」——是则给出改写建议，否则 None。

    只提示不改写：项目根相对是常见笔误（`csl/xxx.csl` 看着就像项目根的 csl 目录），
    但真正定路径的是渲染器，这里能做的是把正确写法直接算给它。
    """
    p = Path(value).expanduser()
    if p.is_absolute():
        return None
    root = find_project_root(md_path.parent)
    if root is None:
        return None
    target = root / p
    if not target.exists():
        return None
    rel = os.path.relpath(target, md_path.parent)
    return (f"`{value}` 是相对**项目根**的写法，渲染器只按**稿件所在目录**解析。"
            f" 改为 `{rel}` 或写绝对路径。")


def load_env_file(env_path=None):
    """从 .env 文件加载环境变量（不覆盖已有环境变量）。

    Args:
        env_path: .env 文件路径。为 None 时自动定位到调用方脚本同级目录。
    """
    if env_path is None:
        import inspect
        caller_file = inspect.stack()[1].filename
        env_path = os.path.join(os.path.dirname(caller_file), ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip("'\"").strip()
            if key and key not in os.environ:
                os.environ[key] = value
