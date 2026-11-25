"""框架自检 `skill_contract`：manifest 声明 ↔ 代码实现一致性。

锁死五类漂移：
1. commands / checks / status 声明的入口文件不存在；
2. checks / status 声明的函数在入口文件里没有定义（静态 AST，不 import 技能代码）；
3. 检查项没真正进入合并后的 CHECK_REGISTRY（与核心重名 / 被先加载技能占用）；
4. writes 越界或声明产物区根（加载期拒绝的要被报出来，不能悄悄消失）；
5. 没有技能的环境照常通过（公开仓使用者不该因「没装私有技能」报错）。
"""
import textwrap
from pathlib import Path

import pytest

import check

from _support import DEMO_FIXTURE, ctx_for

_PAPERGATE = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.smoke


def _skill(root: Path, name: str, manifest: str | None = None,
           files: dict[str, str] | None = None) -> Path:
    skill_dir = root / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f'---\nname: {name}\ndescription: "测试技能"\n---\n\n# {name}\n', encoding="utf-8")
    if manifest is not None:
        (skill_dir / "manifest.yaml").write_text(textwrap.dedent(manifest), encoding="utf-8")
    for rel, content in (files or {}).items():
        path = skill_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content), encoding="utf-8")
    return skill_dir


def _framework_ctx():
    """框架仓库形态的 ctx（is_framework_repo 守卫放行）。

    判据是 root 同时含 VERSION 与 tools/check.py；直接借用真实框架根即可
    （技能扫描根由 `PAPERGATE_SKILLS_DIR` 指向测试临时目录，不读真实 skills/）。
    """
    ctx = ctx_for(DEMO_FIXTURE)
    ctx.root_dir = _PAPERGATE
    ctx.papergate_dir = _PAPERGATE
    return ctx


def _run(tmp_path, monkeypatch):
    """把技能扫描根指向 tmp_path 后跑检查，返回 CheckResult。"""
    monkeypatch.setenv("PAPERGATE_SKILLS_DIR", str(tmp_path))
    return check.check_skill_contract(_framework_ctx())


def _errors(cr) -> str:
    return "\n".join(item["message"] for item in cr.error_items)


CHECK_MODULE = """
    from skill_api import CheckResult

    def check_demo(ctx):
        return CheckResult("演示检查")
"""

STATUS_MODULE = """
    def describe(project_root, status):
        return None
"""


# ---- 通过路径 ----

def test_no_skills_passes(tmp_path, monkeypatch):
    cr = _run(tmp_path, monkeypatch)
    assert cr.error_items == [], _errors(cr)
    assert cr.total >= 1, "无技能时应明确说明「无可校验声明」，而不是 0 项静默通过"


def test_valid_manifest_passes(tmp_path, monkeypatch):
    _skill(tmp_path, "demo", """
        name: demo
        description: "完整声明"
        commands:
          - name: demo
            entry: demo.py
        checks:
          - name: demo_rule
            entry: checks.py
            function: check_demo
            stage: writing
        status:
          entry: status.py
          function: describe
        writes:
          - review/sessions/
        """, {"demo.py": "print('ok')\n", "checks.py": CHECK_MODULE,
              "status.py": STATUS_MODULE})
    cr = _run(tmp_path, monkeypatch)
    assert cr.error_items == [], _errors(cr)


def test_required_skill_may_claim_area_root(tmp_path, monkeypatch):
    """必备技能是稿件契约的生产者，可声明区根（loader 既有例外），本检查不得误报。"""
    from skill_loader import REQUIRED_SKILLS

    name = REQUIRED_SKILLS[0]
    _skill(tmp_path, name, f"""
        name: {name}
        description: "必备技能"
        writes:
          - export/
        """)
    cr = _run(tmp_path, monkeypatch)
    assert cr.error_items == [], _errors(cr)


def test_symlinked_skill_dir_is_checked(tmp_path, monkeypatch):
    """技能目录可能是软链：resolve 后按真实文件判断，不假设在仓库内。"""
    real = tmp_path / "external-skills"
    _skill(real, "linked", """
        name: linked
        description: "软链技能"
        commands:
          - name: linked
            entry: linked.py
        """, {"linked.py": "print('ok')\n"})
    root = tmp_path / "skills"
    root.mkdir()
    try:
        (root / "linked").symlink_to(real / "linked", target_is_directory=True)
    except OSError as exc:  # 少数文件系统不支持符号链接
        pytest.skip(f"当前文件系统不支持符号链接: {exc}")

    monkeypatch.setenv("PAPERGATE_SKILLS_DIR", str(root))
    cr = check.check_skill_contract(_framework_ctx())
    assert cr.error_items == [], _errors(cr)


def test_non_framework_repo_is_skipped(tmp_path, monkeypatch):
    ctx = ctx_for(DEMO_FIXTURE)
    ctx.papergate_dir = tmp_path / "external-papergate"
    cr = check.check_skill_contract(ctx)
    assert cr.error_items == []


# ---- 声明 ↔ 实现漂移 ----

def test_missing_command_entry_reported(tmp_path, monkeypatch):
    _skill(tmp_path, "demo", """
        name: demo
        description: "入口缺失"
        commands:
          - name: demo
            entry: missing.py
        """)
    cr = _run(tmp_path, monkeypatch)
    message = _errors(cr)
    assert "demo" in message
    assert "missing.py" in message
    assert "入口" in message


def test_missing_check_function_reported(tmp_path, monkeypatch):
    _skill(tmp_path, "demo", """
        name: demo
        description: "函数缺失"
        checks:
          - name: demo_rule
            entry: checks.py
            function: check_absent
            stage: writing
        """, {"checks.py": CHECK_MODULE})
    cr = _run(tmp_path, monkeypatch)
    message = _errors(cr)
    assert "demo" in message
    assert "check_absent" in message
    assert "未找到" in message
    assert "checks.py" in message


def test_check_name_colliding_with_core_reported(tmp_path, monkeypatch):
    """技能检查名与核心重名 → build_registry 会忽略它，这里必须报出来。"""
    _skill(tmp_path, "demo", """
        name: demo
        description: "重名"
        checks:
          - name: papergate_config
            entry: checks.py
            function: check_demo
            stage: basic
        """, {"checks.py": CHECK_MODULE})
    cr = _run(tmp_path, monkeypatch)
    message = _errors(cr)
    assert "demo" in message
    assert "papergate_config" in message
    assert "核心" in message


def test_duplicate_check_name_across_skills_reported(tmp_path, monkeypatch):
    """多个技能声明同名检查：只有先加载者生效，被挤掉的技能必须报出来。"""
    for name in ("aaa-skill", "zzz-skill"):
        _skill(tmp_path, name, f"""
            name: {name}
            description: "同名检查"
            checks:
              - name: shared_rule
                entry: checks.py
                function: check_demo
                stage: writing
            """, {"checks.py": CHECK_MODULE})
    cr = _run(tmp_path, monkeypatch)
    message = _errors(cr)
    assert "zzz-skill" in message
    assert "shared_rule" in message
    assert "重名" in message
    assert not any(item["message"].startswith("aaa-skill:")
                   for item in cr.error_items), "先加载者应正常注册，不该被报错"


def test_missing_status_entry_reported(tmp_path, monkeypatch):
    _skill(tmp_path, "demo", """
        name: demo
        description: "status 入口缺失"
        status:
          entry: missing_status.py
          function: describe
        """)
    cr = _run(tmp_path, monkeypatch)
    message = _errors(cr)
    assert "demo" in message
    assert "missing_status.py" in message


def test_missing_status_function_reported(tmp_path, monkeypatch):
    _skill(tmp_path, "demo", """
        name: demo
        description: "status 函数缺失"
        status:
          entry: status.py
          function: describe
        """, {"status.py": "def other(project_root, status):\n    return None\n"})
    cr = _run(tmp_path, monkeypatch)
    message = _errors(cr)
    assert "demo" in message
    assert "describe" in message
    assert "未找到" in message


def test_writes_outside_artifact_roots_reported(tmp_path, monkeypatch):
    _skill(tmp_path, "demo", """
        name: demo
        description: "越界写入"
        writes:
          - output/
        """)
    cr = _run(tmp_path, monkeypatch)
    message = _errors(cr)
    assert "demo" in message
    assert "产物区" in message


def test_writes_area_root_reported(tmp_path, monkeypatch):
    _skill(tmp_path, "demo", """
        name: demo
        description: "声明区根"
        writes:
          - review/
        """)
    cr = _run(tmp_path, monkeypatch)
    message = _errors(cr)
    assert "demo" in message
    assert "区根" in message


def test_syntax_error_in_entry_is_reported_not_raised(tmp_path, monkeypatch):
    """入口文件语法坏了：静态解析要说清原因，不能抛异常打断整轮检查。"""
    _skill(tmp_path, "demo", """
        name: demo
        description: "语法错误"
        checks:
          - name: demo_rule
            entry: checks.py
            function: check_demo
            stage: writing
        """, {"checks.py": "def check_demo(:\n    pass\n"})
    cr = _run(tmp_path, monkeypatch)
    message = _errors(cr)
    assert "demo" in message
    assert "语法错误" in message
