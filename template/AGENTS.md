# 研究工作区（AGENTS.md）

> 工作区级导航的唯一来源，Agent 从工作区根打开时自动加载。
> 框架在 `__PAPERGATE_DIR__/`（独立 git，工作区不跟踪）；每篇论文是一个项目目录。

**红线**

1. `write/paper.md` 的提交必须等用户确认。
2. 笔记只用 `note` 工具读，不全量读笔记 md。
3. 检查与论文要求冲突时，先判断该改论文还是改规则，向用户说明后按共识行动；不为过检查扭曲、删减论文。
4. 改结论、数值、数据口径、引用对象或研究方法，先问用户；拿不准的文件也先问。错别字、标点、明显笔误直接改。
5. 框架与工作区是两个仓库，分别提交。

---

## 一、结构

```
工作区根/（工作区 git）
├── AGENTS.md
├── __PAPERGATE_DIR__/ — 框架（独立 git）
├── tmp/ — 跨项目临时文件
└── <项目>/ — 自带 .papergate_config
    ├── write/ — paper.md、研究方案、references.bib
    ├── export/<目标>/ — 投稿包（docx、要求存档、留痕）
    ├── references/ — notes/、pdfs/
    ├── results/ — 分析产出、manifest.json、figures/
    ├── data/ processed/ scripts/ — 仅数据项目
    └── tmp/ — 项目临时文件；技能默认输出 tmp/skills/<技能名>/
```

`tmp/` 均不进 git，不放正式产物和 git 备份；细则见 `__PAPERGATE_DIR__/standards/system.md`。

---

## 二、读什么

阶段以 `status` 为准。路径相对 `__PAPERGATE_DIR__/`。

| 时机 | 文档 |
|:--|:--|
| 随时 | `standards/system.md`（结构、文件归属、严重性）；`examples/academic-design.md`（学科范式，可选）|
| 写作 | `standards/writing/research-plan.md`、`standards/writing/data-flow.md`（纯写作项目跳过）、`standards/writing/citation-standards.md` |
| 投稿 / 修订 | `standards/submission/submission.md`（修订与改投见 §三）|
| 改框架 | 先读 `ARCHITECTURE.md`；另见 `framework/philosophy.md`、`framework/project-setup.md`、`skills/README.md` |

---

## 三、命令

项目目录内（完整命令见 `__PAPERGATE_PROJECT_CMD__ --help`；跨目录一律 `cd <绝对路径> && …`）：

```bash
__PAPERGATE_PROJECT_CMD__ status                     # 阶段 / 状态 / 待办
__PAPERGATE_PROJECT_CMD__ check --stage writing      # 自检，先修再进；--fix 自动修；报告在 results/diagnostics/papergate_check.json
__PAPERGATE_PROJECT_CMD__ skills [<name> [--full]]   # 已装技能；没列出的就是没装
__PAPERGATE_PROJECT_CMD__ note list|show|find|full   # 读笔记（参数见 note --help）
__PAPERGATE_PROJECT_CMD__ record [--all|<产物>]      # 数值已定稿、或脚本仅非实质改动时留档，消除过期提示，不盲目重跑
```

工作区根：`__PAPERGATE_CMD__ new <项目名> [--no-data]` / `list` / `remove <项目名>`（默认干跑）。

- 框架自带工具优先，不另写替代实现。
- 装了 `literature-manager` 时，`write/references.bib` 是同步产物，不手改；文献在文献库改后同步。
- 外来技能只写 `tmp/skills/<技能名>/`，产物进正式目录须复核并跑 `check`（契约见 `skills/README.md §4.3`）。
- 发现框架误报或小瑕疵，顺手修框架或向用户简要建议。

---

## 四、提交

- 改完及时提交；同主题连续小修合并为一次。论文侧在工作区根提交，框架侧 `cd __PAPERGATE_DIR__` 再提交。
- 格式 `[<应用标识>] <领域>/<类型>：<说明>`，标识写当前应用，说明不少于 10 字，如 `[claude] 写作/修正：统一第三章术语表述`；词表开放，由钩子校验（`hooks install`）。
- 投稿 / 修订标签规则见 `standards/submission/submission.md §一`。
- 提交后在回复末尾标注 `📦 <模块> 已提交: <hash> <commit 标题>`。
