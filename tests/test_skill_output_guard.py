"""技能文件兜底：运行后把「写出但不在声明区」的文件摆到台面上。

第三方技能不知道我们的目录规则，框架改不了它；能做的只是给它一个默认落点
（`tmp/skills/<name>/`），并在运行后对比 git 状态。这里锁住「只提示、不移动、
不改退出码」的边界。
"""
from types import SimpleNamespace

import papergate


def test_undeclared_output_reported(tmp_path, capsys, monkeypatch):
    status = "?? scratch/foo.md\0 M write/references.bib\0"
    monkeypatch.setattr(papergate, "run_git", lambda root, args: status)
    monkeypatch.setattr(
        papergate, "_skill_report",
        lambda: SimpleNamespace(skills=[
            SimpleNamespace(name="demo", writes=("tmp/skills/demo/", "write/references.bib"),
                            commands=(SimpleNamespace(name="demo"),)),
        ]),
    )
    papergate._report_undeclared_skill_output(tmp_path, "demo", set())
    err = capsys.readouterr().err
    assert "scratch/foo.md" in err
    assert "write/references.bib" not in err, "声明区内的文件不应被点名"
    assert "tmp/skills/demo/" in err


def test_no_output_quiet(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(papergate, "run_git", lambda root, args: "")
    papergate._report_undeclared_skill_output(tmp_path, "demo", set())
    assert capsys.readouterr().err == ""


def test_declared_output_not_reported(tmp_path, capsys, monkeypatch):
    status = "?? tmp/skills/demo/cache.json\0"
    monkeypatch.setattr(papergate, "run_git", lambda root, args: status)
    monkeypatch.setattr(
        papergate, "_skill_report",
        lambda: SimpleNamespace(skills=[
            SimpleNamespace(name="demo", writes=("tmp/skills/demo/",),
                            commands=(SimpleNamespace(name="demo"),)),
        ]),
    )
    papergate._report_undeclared_skill_output(tmp_path, "demo", set())
    assert capsys.readouterr().err == ""
