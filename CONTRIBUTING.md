# 参与

目前的检查只覆盖通用场景。不同学科、不同学校、不同期刊的规矩差别很大，补充这些是最直接的帮助。

## 一、报一个「这条检查判错了」

提 issue 时请带上：

- 你的 `.papergate_config`（去掉里面可能有的本地路径）
- 触发问题的那一段稿件内容
- `check --all` 的完整输出：项目内运行 `cd <项目> && python3 ../papergate/papergate.py check --all`；
  框架仓根运行 `python3 papergate.py check --all`

## 二、加一条检查项

检查项是按契约注册的。动手前先看 [`ARCHITECTURE.md`](ARCHITECTURE.md) 的「新增检查项」一节，以及 `standards/` 里对应的规则文档。

三条硬要求：

- **新检查必须配一条会失败的用例。** 只写能通过的用例，等于没写。
- **判不了的不要判。** 如果这条规则需要人来判断，就别做成检查，写进标准文档，让 `check` 显示「需要人看」。
- **加完之后 `check --framework` 必须是 0 error。**

## 三、补一份学科参考范例

`standards/` 只收通用的、可判定的底线。学科写作范式放 `examples/`（如 `academic-design.md`），
或做成技能；不要把某个学科、学校或期刊的假设写进核心标准。

## 四、写一个技能

审查、检索、导出这类**能力块**不进核心，做成技能就行：一个目录 + `SKILL.md`，
要贡献命令或检查项再加 `manifest.yaml`。完整契约见 [`skills/README.md`](skills/README.md)。

两条最容易踩的：

- **检查项必须声明 `stage`。** 没声明阶段的检查永远不会被选中，等于写了个不跑的检查——
  加载时直接报错。
- **对核心只走 `skill_api`。** 不要在技能里 `import tools/lib_*` 的内部实现，
  那不在兼容承诺内，核心重构会把你弄坏。

## 提交前

```bash
python3 -m pytest -q                 # 全量测试，必须 0 失败
python3 papergate.py check --framework   # 框架自检，必须 0 error
ruff check tools/ skills/ tests/ papergate.py && mypy tools/ tests/ papergate.py  # 与 pre-commit 钩子同口径
```

commit 信息按仓库自己的格式写：`[标识] <领域>/<类型>：<说明>`，钩子会校验。框架发布标签用 `v<主版本>.<次版本>.<修订>`。

## 不会合并的改动

- 把检查放宽到永远能过。能力没装时显示「未启用」，比给一个假的通过更好。
- 把只服务某一个项目的路径、字段、学科假设写进框架本体。这类东西属于技能或配置文件。
