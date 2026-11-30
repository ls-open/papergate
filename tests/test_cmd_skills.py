"""`papergate.py skills` 的三条输出契约：列表 / --json / --full。

技能清单是 Agent 发现「装了什么、能跑什么」的唯一入口（AGENTS.md §三），
输出格式变了会直接让消费方读不到命令与检查项。这里用临时技能目录锁住三种形态，
不依赖本机实际安装的私有技能。
"""
import json

import pytest

import cmd_skills

pytestmark = pytest.mark.smoke

_SKILL_MD = """---
name: demo
description: "演示技能"
---

# demo

完整说明正文标记 FULL-BODY-MARKER。
"""

_MANIFEST = """name: demo
version: "1.2.3"
description: "演示技能"
commands:
  - name: demo-cmd
    entry: run.py
    help: "演示命令"
checks:
  - name: demo-check
    entry: run.py
    function: check_demo
    stage: writing
    help: "演示检查"
writes:
  - tmp/skills/demo/
"""


@pytest.fixture()
def skill_world(tmp_path, monkeypatch):
    """只有一个技能的临时世界（框架根由 PAPERGATE_SKILLS_DIR 覆盖）。"""
    skills = tmp_path / "skills"
    skill = skills / "demo"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(_SKILL_MD, encoding="utf-8")
    (skill / "manifest.yaml").write_text(_MANIFEST, encoding="utf-8")
    (skill / "run.py").write_text("def check_demo(ctx):\n    return None\n", encoding="utf-8")
    monkeypatch.setenv("PAPERGATE_SKILLS_DIR", str(skills))
    monkeypatch.chdir(tmp_path)
    return skill


def test_list_output_contract(skill_world, capsys):
    cmd_skills.skills_cmd([])
    out = capsys.readouterr().out
    assert "已安装技能（1）" in out
    assert "demo 1.2.3 [framework]" in out
    assert "演示技能" in out
    assert "demo-cmd" in out
    assert "检查项: 1 项" in out


def test_json_output_contract(skill_world, capsys):
    cmd_skills.skills_cmd(["--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["errors"] == []
    assert len(payload["skills"]) == 1
    spec = payload["skills"][0]
    assert spec["name"] == "demo"
    assert spec["version"] == "1.2.3"
    assert spec["source"] == "framework"
    assert spec["commands"] == [{"name": "demo-cmd", "help": "演示命令"}]
    assert spec["checks"][0]["name"] == "demo-check"
    assert spec["checks"][0]["stage"] == "writing"
    assert "tmp/skills/demo/" in spec["writes"]


def test_full_prints_skill_md(skill_world, capsys):
    cmd_skills.skills_cmd(["demo", "--full"])
    out = capsys.readouterr().out
    assert "demo 1.2.3 [framework]" in out
    assert "FULL-BODY-MARKER" in out
