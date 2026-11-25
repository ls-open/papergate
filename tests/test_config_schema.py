"""配置契约测试 —— 写错的配置必须报出来。

配置错有两种形态，第一种更隐蔽：

  1. **键名拼错**（`has_data` 写成 `has_dataa`）。load_config 对每个键都带 fallback，
     拼错了不会失败，只会静默按默认值跑——用户以为设了，其实没生效。
  2. **文档承诺、代码没读的键**（文档里提过、实现里没有）。同样静默不生效。

第 1 类靠 check_papergate_config 的未知键校验兜住；最后一个是漂移闸——
新增配置键却忘了登记 CONFIG_SCHEMA 时会红，避免「读得到但会被报成未知」。
"""
import re
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

import check_basic
from _support import ctx_for
from lib_config import CONFIG_SCHEMA, load_config

_PAPERGATE = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.stage_status

_CONFIG_HEAD = """[papergate]
path = ../papergate

[project]
name = {name}
"""


def _warnings_of(config_text: str) -> list[str]:
    root = Path(tempfile.mkdtemp(prefix="pk_cfg_"))
    try:
        (root / ".papergate_config").write_text(config_text, encoding="utf-8")
        cr = check_basic.check_papergate_config(ctx_for(root))
        return [i["message"] for i in cr.warning_items]
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_unknown_key_is_reported_with_suggestion():
    """拼错的键要报出来，并且给出正确的键名。"""
    msgs = _warnings_of(_CONFIG_HEAD.format(name="p") + "has_dataa = true\n")
    assert any("未知字段 'has_dataa'" in m for m in msgs), msgs
    assert any("has_data" in m and "是不是想写" in m for m in msgs), msgs


def test_unknown_section_is_reported():
    """整段拼错（[citation_]）同样要报，否则整段设置静默失效。"""
    msgs = _warnings_of(_CONFIG_HEAD.format(name="p") + "\n[citation_]\noveruse_max = 3\n")
    assert any("未知的配置段 [citation_]" in m for m in msgs), msgs


def test_known_config_has_no_unknown_warnings():
    """合法配置不能误报——误报会让真问题淹没在噪音里。"""
    msgs = _warnings_of(
        _CONFIG_HEAD.format(name="p")
        + "has_data = true\nprimary_language = en\n\n[citation]\noveruse_max = 3\n"
    )
    assert not any("未知" in m for m in msgs), msgs


def test_submission_section_is_known_and_loaded():
    """[submission] active 是合法配置，且 load_config 真的读出它。"""
    root = Path(tempfile.mkdtemp(prefix="pk_subcfg_"))
    try:
        (root / ".papergate_config").write_text(
            _CONFIG_HEAD.format(name=root.name)
            + "\n[submission]\nactive = sage-open\n",
            encoding="utf-8")
        cfg = load_config(root)
        assert cfg["submission_active"] == "sage-open"
        msgs = _warnings_of((root / ".papergate_config").read_text(encoding="utf-8"))
        assert not any("未知" in m for m in msgs), msgs
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_submission_config_defaults_empty():
    root = Path(tempfile.mkdtemp(prefix="pk_subcfg_"))
    try:
        (root / ".papergate_config").write_text(
            _CONFIG_HEAD.format(name=root.name), encoding="utf-8")
        cfg = load_config(root)
        assert cfg["submission_active"] == ""
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_submission_targets_key_is_rejected():
    """[submission] targets 已删除：没人消费的配置项不能继续当合法字段。

    留着它，用户会以为「登记了用过的目标」会影响检查，实际什么都不发生。
    现在写它应当被当成未知键报出来（去 `[submission] active` 指当前包）。
    """
    msgs = _warnings_of(
        _CONFIG_HEAD.format(name="p") + "\n[submission]\ntargets = a, b\n")
    assert any("未知字段 'targets'" in m for m in msgs), msgs


def test_optional_config_without_consumer_warns():
    """可选技能扩展键：没有技能声明消费时，必须明说设置不会生效。"""
    msgs = _warnings_of(
        _CONFIG_HEAD.format(name="p") + "\n[word_count]\nbody_min = 5000\n")
    assert any("可选技能扩展配置" in m and "不会生效" in m for m in msgs), msgs


def test_optional_config_accepted_when_skill_declares_it():
    """技能声明消费后，同一配置键不再报「不会生效」。"""
    root = Path(tempfile.mkdtemp(prefix="pk_skillcfg_"))
    try:
        (root / ".papergate_config").write_text(
            _CONFIG_HEAD.format(name=root.name) + "\n[word_count]\nbody_min = 5000\n",
            encoding="utf-8")
        ctx = ctx_for(root)
        ctx.skill_report = SimpleNamespace(
            config_schema=lambda: {"word_count": {"body_min"}})
        cr = check_basic.check_papergate_config(ctx)
        assert not any("不会生效" in w["message"] for w in cr.warning_items), cr.warning_items
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_removed_note_coverage_section_is_reported():
    """[note_coverage] 已无消费者：不能继续被当成合法配置静默接受。"""
    msgs = _warnings_of(
        _CONFIG_HEAD.format(name="p") + "\n[note_coverage]\nwarn_ratio = 0.5\n")
    assert any("未知的配置段 [note_coverage]" in m for m in msgs), msgs


def test_schema_covers_every_key_the_code_reads():
    """漂移闸：代码里读到的每个配置键，都必须登记在 CONFIG_SCHEMA 里。

    漏登记的后果是——用户写对了键，却被报成「未知字段」。
    """
    pattern = re.compile(
        r'\b(config|cfg|cp)\.(?:get|getint|getfloat|getboolean|has_option)'
        r'\(\s*"([a-z_]+)"\s*,\s*"([a-z_]+)"')
    missing = set()
    for base in (_PAPERGATE / "tools", _PAPERGATE / "skills"):
        for py in base.rglob("*.py"):
            for _, section, key in pattern.findall(py.read_text(encoding="utf-8")):
                if key not in CONFIG_SCHEMA.get(section, set()):
                    missing.add(f"[{section}] {key}  ({py.relative_to(_PAPERGATE)})")
    assert not missing, "以下配置键被代码读取，却没登记进 CONFIG_SCHEMA：\n" + "\n".join(sorted(missing))
