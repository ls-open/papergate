"""两份 AGENTS.md 的同源哨兵。

框架里同时存在两份导航文档：
  - 工作区根 `AGENTS.md`（同目录两仓形态，多项目共用）
  - `template/AGENTS.md`（工作区根模板，由 `init` 生成到工作区根）

约定：**正文必须逐字同源**——工作区那份 = 模板按 `init` 的同一口径替换三个
占位符后的实例；本地个性化内容只能追加在文末「## 附 本工作区本地约定」一节。
正文一旦分叉，说明改了一份漏了另一份，开源模板与本地实际使用会悄悄背离。

开源分发出去的框架仓没有上级 `AGENTS.md`，此测试自动跳过。
"""

import difflib
from pathlib import Path

import pytest

pytestmark = pytest.mark.smoke

KIT = Path(__file__).resolve().parent.parent
WORKSPACE_AGENT = KIT.parent / "AGENTS.md"
TEMPLATE_AGENT = KIT / "template" / "AGENTS.md"

# 本地个性化内容的唯一入口；其余正文必须与模板实例完全一致
LOCAL_SECTION_MARKER = "\n---\n\n## 附 本工作区本地约定"


def _template_instance(template: str) -> str:
    """按 `papergate.py _init_workspace` 的同一口径替换占位符。"""
    return (
        template
        .replace("__PAPERGATE_DIR__", KIT.name)
        .replace("__PAPERGATE_CMD__", f"python3 {KIT.name}/papergate.py")
        .replace("__PAPERGATE_PROJECT_CMD__", f"python3 ../{KIT.name}/papergate.py")
    )


@pytest.fixture(scope="module")
def texts() -> tuple[str, str]:
    if not WORKSPACE_AGENT.is_file():
        pytest.skip("无上级工作区 AGENTS.md（开源分发的框架仓），跳过")
    return (
        WORKSPACE_AGENT.read_text(encoding="utf-8"),
        TEMPLATE_AGENT.read_text(encoding="utf-8"),
    )


def test_workspace_body_equals_template_instance(texts):
    """正文必须同源；只有文末的本地约定一节允许不同。"""
    workspace, template = texts
    expected = _template_instance(template)

    if LOCAL_SECTION_MARKER in workspace:
        body, local_section = workspace.split(LOCAL_SECTION_MARKER, 1)
        assert local_section.strip(), "本地约定一节存在但内容为空"
    else:
        body = workspace

    if body == expected:
        return

    diff = "".join(difflib.unified_diff(
        expected.splitlines(keepends=True),
        body.splitlines(keepends=True),
        "template/AGENTS.md（替换占位符后）",
        "工作区 AGENTS.md（附录之前）",
        n=2,
    ))
    pytest.fail(
        "工作区 AGENTS.md 正文与模板实例不一致（差异如下）。"
        "正文必须同源；本地个性化内容只能追加在文末"
        f"「{LOCAL_SECTION_MARKER.strip()}」之后。\n{diff[:3000]}"
    )


def test_both_files_exist(texts):
    """模板必须存在；它缺失时 `new` 会静默不写项目级 AGENTS.md。"""
    assert TEMPLATE_AGENT.is_file()
