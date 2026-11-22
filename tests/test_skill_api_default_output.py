"""`skill_api.default_output_dir()` 落点解析契约。

锁死四件事：
1. `PAPERGATE_SKILL_OUT`（框架调用技能时注入）优先级最高；
2. 无注入时按项目根拼 `tmp/skills/<skill_name>/`，项目根可来自
   `PAPERGATE_PROJECT_ROOT` 或向上找到的 `.papergate_config`；
3. 不在项目内时回退当前工作目录；
4. 省略 `skill_name` 时返回所有技能共用的 `tmp/skills/`。
"""
from pathlib import Path

import pytest

import skill_api

pytestmark = pytest.mark.smoke


def _clear_skill_env(monkeypatch) -> None:
    monkeypatch.delenv("PAPERGATE_SKILL_OUT", raising=False)
    monkeypatch.delenv("PAPERGATE_PROJECT_ROOT", raising=False)


def test_skill_out_env_takes_priority(tmp_path, monkeypatch):
    out = tmp_path / "custom" / "out"
    monkeypatch.setenv("PAPERGATE_SKILL_OUT", str(out))
    # 即使同时给了项目根，也必须用框架注入的落点（越界检查按同一个值比对）
    monkeypatch.setenv("PAPERGATE_PROJECT_ROOT", str(tmp_path / "project"))
    assert skill_api.default_output_dir("demo") == out


def test_project_root_env_is_used(tmp_path, monkeypatch):
    _clear_skill_env(monkeypatch)
    monkeypatch.setenv("PAPERGATE_PROJECT_ROOT", str(tmp_path))
    assert skill_api.default_output_dir("demo") == tmp_path / "tmp" / "skills" / "demo"


def test_finds_project_root_upward_from_cwd(tmp_path, monkeypatch):
    _clear_skill_env(monkeypatch)
    (tmp_path / ".papergate_config").write_text(
        "[papergate]\npath = .\n\n[project]\nname = demo\n", encoding="utf-8")
    nested = tmp_path / "write" / "nested"
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)

    expected = tmp_path / "tmp" / "skills" / "demo"
    assert skill_api.default_output_dir("demo").resolve() == expected.resolve()


def test_falls_back_to_cwd_without_project(tmp_path, monkeypatch):
    _clear_skill_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    # tmp_path 的祖先里不会有 .papergate_config；回退到当前工作目录
    expected = tmp_path / "tmp" / "skills" / "demo"
    assert skill_api.default_output_dir("demo").resolve() == expected.resolve()


def test_skill_name_can_be_omitted(tmp_path, monkeypatch):
    _clear_skill_env(monkeypatch)
    monkeypatch.setenv("PAPERGATE_PROJECT_ROOT", str(tmp_path))
    assert skill_api.default_output_dir() == tmp_path / "tmp" / "skills"


def test_injected_out_is_returned_verbatim_even_without_skill_name(tmp_path, monkeypatch):
    out = tmp_path / "injected"
    monkeypatch.setenv("PAPERGATE_SKILL_OUT", str(out))
    assert skill_api.default_output_dir() == Path(out)


def test_returns_path_without_creating_it(tmp_path, monkeypatch):
    _clear_skill_env(monkeypatch)
    monkeypatch.setenv("PAPERGATE_PROJECT_ROOT", str(tmp_path))
    target = skill_api.default_output_dir("demo")
    assert isinstance(target, Path)
    assert not target.exists(), "default_output_dir 只定义落点，不替调用方建目录"
