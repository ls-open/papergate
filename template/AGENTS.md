# 研究工作区（AGENTS.md）

> 本文件是**工作区级导航的唯一来源**：Agent 从工作区根打开时自动加载。
> 框架在 `__PAPERGATE_DIR__/`，不进工作区 git；每篇论文是下面的一个项目目录。

> **首要红线**（细则见括号内所在节）：
> 1. `write/paper.md` 的提交必须等用户确认（§四）。
> 2. 笔记只用 `note` 工具读取，不全量读笔记 md（§七）。
> 3. 框架检查与论文要求冲突时，先判断改哪边；不为过检查而扭曲论文、删减内容（§八）。
> 4. 数据或研究方法的变更先问用户（§八）。
> 5. 框架与工作区是两个仓库，分别提交（§四）。

---

## §一 工作区结构

```
工作区根/（本文件所在目录，工作区 git 仓库）
├── AGENTS.md — 唯一导航入口
├── __PAPERGATE_DIR__/ — 框架（独立 git，工作区 .gitignore 忽略）
├── tmp/ — 临时文件（git 忽略）
├── paper-a/ — 论文项目（自带 .papergate_config）
│   ├── write/ — paper.md、研究方案、references.bib
│   ├── export/ — 投稿包（<目标>/：docx、要求存档、留痕）
│   ├── references/ — notes/、pdfs/
│   ├── results/ — 分析产出 + manifest.json + figures/
│   ├── data/ processed/ scripts/ — 仅含数据项目（--no-data 省略）
│   └── tmp/skills/ — 技能默认输出（git 忽略）
└── paper-b/
```

命令前缀：工作区根用 `__PAPERGATE_CMD__`，项目目录内用 `__PAPERGATE_PROJECT_CMD__`。

---

## §二 文档导航

阶段由 `status` 判定，无需手工推断。文档相对 `__PAPERGATE_DIR__/`。
**本表只答「读什么」；命令不在此列。**

### 2.1 论文全流程标准（按阶段读）

| 阶段 | 文档 | 用途 |
|:-----|:-----|:-----|
| **随时** | `standards/system.md` | 体系结构说明（模块边界、通用规则、严重性坐标系、`tmp/` 归属）|
| | `examples/academic-design.md` | 学科写作范式参考示例（非强制，按需阅读）|
| **写作** writing | `standards/writing/research-plan.md` | 研究方案指南（项目起点）|
| | `standards/writing/data-flow.md` | 数据流与图表契约（`raw_data_archive` / `table_map.json` / 入库边界；纯写作项目跳过）|
| | `standards/writing/citation-standards.md` | 引用标准（正文语法、证据纪律、核心闭合底线与单笔记模型）|
| **投稿** submission | `standards/submission/submission.md` | 投稿包准备、单源 Word 导出、多期刊管理 |
| **修订** revision | `standards/submission/submission.md §三` + 可选技能 | 同一期刊修订（R&R）与被拒换刊重投SOP |

### 2.2 框架开发与维护（仅修改/扩展框架时读取）

| 文档 | 用途 |
|:-----|:-----|
| `framework/philosophy.md` | 设计哲学：人机边界、核心与技能分界、什么决定不做（改框架的单一理由来源）|
| `framework/project-setup.md` | 项目搭建与迁移（脚手架、文献库配置、搬入已有项目）|
| `ARCHITECTURE.md` | 框架架构（模块边界/调用关系/新增检查项步骤，改代码前必读）|
| `skills/README.md` | 技能契约（`manifest.yaml` 字段、检查项接线、产出边界、必备技能）|
| `tests/README.md` | 测试体系说明（跑测试/加测试/仿真项目）|
| `skills/<技能>/SKILL.md` | 技能说明（文献笔记指南见 `literature-manager/note-guide.md`）|
| `skills/literature-manager/reference.md` | Zotero API 写请求与故障排查（按需）|

---

## §三 新会话怎么了解现状

**不自动执行任何启动序列**，需要了解现状时按需跑。

```bash
cd <项目>
__PAPERGATE_PROJECT_CMD__ status # 阶段 / 状态 / 文献 / 论文 / 上次自检
__PAPERGATE_PROJECT_CMD__ skills # 有哪些技能可用、各自能做什么
git log --oneline -5
```

阶段、状态、待办以 `status` 为准。

---

## §四 提交规范

AI 改完代码或文档后及时提交。**`write/paper.md` 的提交必须等用户确认**，不得自动提交；研究方案、数据、文献、框架、工具等其他改动不受此限。同一主题/同一批的连续小修（如多个单行修正）可合并为一次提交，避免同主题碎片提交刷屏；不同主题仍各自提交。

**框架与工作区是两个仓库**：论文侧在工作区根 commit；`__PAPERGATE_DIR__/` 侧 `cd __PAPERGATE_DIR__` 再 commit（框架仓有自己的 `.git` 与钩子）。同一批改动若跨两仓，分别提交，不混为一条。

格式：

```
[<应用标识>] <领域>/<类型>：<简要说明>
```

- **应用标识**：1–20 位字母/数字/连字符；在哪个应用里提交就写哪个应用的标识
- **领域**：常用词即可，**词表开放**（只校验结构，不硬校验用词）。项目目录常用 `写作` / `审查` / `投稿` / `文献` / `数据`；框架目录常用 `框架` / `工具` / `标准` / `技能` / `发布`
- **类型**：新增 / 修正 / 优化 / 修复 / 清理 / 重构等，同为开放词表
- **描述要求**：至少 10 个字符，确保有足够的信息量说明做了什么

**Git 标签**（单仓库全局命名空间，论文标签带项目名前缀防冲突）：

- 论文项目：`<项目名>-v<主版本>.<次版本>-<目标>-<动作>`
  - `<目标>`：这份投稿包投给谁——期刊用刊名简写，学位论文写 `thesis`
  - `<动作>`：投稿 `submitted` / 修订 `revised-R<n>`
  - **版本号按 `<目标>` 各自起算**（不是全局计数器）：每个目标首投均为 `v1.0`，同一目标内修订升次版本；换目标改投是**新目标、重新从 `v1.0` 起**——`<项目名>-v1.0-<目标A>-submitted` 与 `<项目名>-v1.0-<目标B>-submitted` 是两份互不相干的投稿包。`<主版本>` 留给同一目标内的重大改版，常态不动
  - **补正**：同一目标内、正文不变的投稿包重导出或模板修正，不是新一轮修订，动作仍用 `submitted`，次版本升一位（如 `<项目名>-v1.1-<目标>-submitted`）。已打出的历史标签不追改，本规则只适用于此后打出的标签
- 框架（`__PAPERGATE_DIR__`）：`v<主版本>.<次版本>.<修订>` 发布标记，不套用论文的目标-动作格式

**提交后汇报**：每次提交后，在回复末尾标注 `📦 <模块> 已提交: <hash> <commit 标题>`。

---

## §五 技能使用与产出边界

PaperGate 的技能放在 `<框架>/skills/` 与 `<项目>/skills/`，用 `skills` 命令查看与调用（清单由代码生成，不会漂）：

```bash
__PAPERGATE_PROJECT_CMD__ skills # 列出已安装技能与命令
__PAPERGATE_PROJECT_CMD__ skills <name> # 看某个技能怎么用
__PAPERGATE_PROJECT_CMD__ skills <name> --full # 打印完整 SKILL.md
```

任何带 `SKILL.md` 的目录都能放进 `<框架>/skills/<技能名>/` 或 `<项目>/skills/<技能名>/`；没有列出的技能就是没装，不要假设可用。必备技能缺失时 `check` 报 **error**，不是「未启用」——名单以 `__PAPERGATE_DIR__/tools/skill_loader.py` 的 `REQUIRED_SKILLS` 为准。

**技能产出边界**：产物位置由目录契约定，技能只能认领、不能开辟。外来技能默认只写 `tmp/skills/<技能名>/`（不进 git）；`manifest.yaml` 的 `writes:` 只能声明 `write/`、`export/`、`references/`、`results/`、`review/<子目录>/` 内的**具体子路径**——区根留给核心与项目自留物，必备技能例外；临时产物要进正式目录，须复核、复制、跑 `check`。完整契约见 `skills/README.md §4.3`。

---

## §六 命令速查表

> **本表只列「跑什么」；读什么不在此重复。**
> 项目级命令在**项目目录内**运行；工作区命令（new / list / remove / compare）在工作区根运行。

| 场景 | 命令 |
|:-----|:------|
| 项目状态 | `__PAPERGATE_PROJECT_CMD__ status [--json]`（阶段/状态/文献/论文/上次自检等）|
| 工作区项目列表 | `__PAPERGATE_CMD__ list [--json]` |
| 项目骨架对比 | `__PAPERGATE_CMD__ compare [<项目A> <项目B>]`（只列差异，不判对错）|
| 技能清单与命令 | `__PAPERGATE_PROJECT_CMD__ skills [<name> [--full]]`（无参数列出技能；带名字看命令与说明；`--full` 打完整说明）|
| 体系自检 | `__PAPERGATE_PROJECT_CMD__ check`（`--all` 全量；全量异常见 `results/diagnostics/papergate_check.json`）|
| 自检问题先修再进 | `check --stage writing`（看全部）→ `--fixable` / `--severity <级别>` / `--priority required` → `--fix` |
| 框架自检 | `cd __PAPERGATE_DIR__ && python3 papergate.py check --framework` |
| 检查项权威清单 | `check --list`（含技能贡献的检查项）|
| 产物定稿留档 | `__PAPERGATE_PROJECT_CMD__ record [--all \| <产物路径>]`（封存环境与产物，消除过期提示）|
| 字数统计 | `__PAPERGATE_PROJECT_CMD__ wordcount [--json]` |
| 提交格式钩子 | `__PAPERGATE_PROJECT_CMD__ hooks install`（格式校验/暂存区门卫/测试守卫；状态：`hooks status`）|
| 笔记结构化读取 | `__PAPERGATE_PROJECT_CMD__ note <子命令>`（list / show / find / excerpt / full / audit / locate；参数见 `note --help`）|
| 导出正文为 Word | `__PAPERGATE_PROJECT_CMD__ export <稿件.md> [-f <格式要求.txt>] [-o <输出.docx>] [--pdf]`（默认落点与格式要求取法见 `standards/submission/submission.md §二`）|
| 导出配套工具 | `md-to-word-template <参考.docx> -o <草稿.txt>`（反推格式要求）；`md-to-word --guide` / `--contract`（引擎手册与格式词表）|
| citekey 同步 | `__PAPERGATE_PROJECT_CMD__ rename`（默认 dry-run，`--apply` 执行）|
| 新项目创建 | `__PAPERGATE_CMD__ new <项目名> [--no-data]`（工作区 git + 自检；纯写作项目加 `--no-data`；脚手架标准见 `framework/project-setup.md`）|
| 项目移除 | `__PAPERGATE_CMD__ remove <项目名>`（默认干跑；`--apply` 执行）|

---

## §七 工具调用规范

AI 在执行操作时遵循以下准则：

1. **内置工具优先**：框架自带学术全流程工具链（`lit` / `export` / `check` 等）应优先调用，不另写替代实现；技能提供的能力先跑 `skills` 确认已装再调用。
2. **`.bib` 来源由文献技能负责**：安装了 `literature-manager` 时，`write/references.bib` 是单向同步的编译产物，默认不手改；文献增删改在文献库操作后同步。bib 由 Git 跟踪，误改可 `git checkout -- <bib>` 恢复。
3. **笔记一律用 `note` 工具读取，不直接读 md**：先 `note list` 看有哪些笔记与结构，`note show <citekey>` 取要点/摘录/适用边界，`note find "<query>"` 跨库定位，`note full <citekey> --page N` 或 `--around "…"` 取全文窗口；旧全文无页码时用 `note locate --quote "…"` 定位。严禁全量读取笔记 md。
4. **跨目录命令用绝对路径**：一律写 `cd <绝对路径> && <命令>`，或直接给绝对路径。
5. **产物留档（`record`）触发时机**：当论文数值已写入正文定稿，或仅对脚本做了注释、排版、日志微调导致 `check` 提示脚本变更时，确认数据源与核心算法未变后，直接运行 `record` 留档备查以消除虚警，不盲目重跑管线。

---

## §八 修改决策原则

| 变更类型 | 处理方式 |
|:---------|:---------|
| 一眼正确、不改变含义的修改（错别字、标点、明显笔误、对齐格式） | 直接改 |
| 改变结论、数值、数据口径或引用对象的修改 | 先问用户 |
| 数据或方法变更 | 先问用户 |
| 拿不准的文件 | 先问用户 |
| **框架检查项误报 / 门禁与目标期刊要求冲突** | **严禁削足适履**——先判断「是论文该改、还是规则该改」，向用户说明后按共识行动，绝不为迁就框架而扭曲论文 |
| **确认的框架小瑕疵 / 工具报错 / 可脚本化操作** | 顺手修框架或简要建议（框架在实战中才暴露问题，这是主要发现通道） |

---

## §九 临时文件（tmp）归属与清理

`tmp/` 是临时文件收容所，不是某项目的私有物，也不是备份区。**规则以 `__PAPERGATE_DIR__/standards/system.md` 为准**，此处只留速查：

| 场景 | 放哪 |
|:-----|:-----|
| 项目作用域临时产物（审计报告、草稿、任务简报） | 该项目内 `tmp/` |
| 跨项目 / 框架级临时产物 | 工作区级 `tmp/` |
| 技能输出而未提升为正式产物的 | `tmp/skills/<技能名>/` |
| 一次性任务简报 / 提示词 | 同样进 `tmp/`，不单列文件夹 |
| git 备份 / bundle | **禁止进 `tmp/`**，放单独 `backups/` 或外置 |

所有 `tmp/` 由根目录 `.gitignore` 统一排除；清理是**阶段性**的，不放永久存档或正式产物；不确定是否临时，就进对应项目 `tmp/`，不要丢在仓库根目录未跟踪。
