# 研究工作区（AGENTS.md）

> 本文件是**工作区级导航的唯一来源**：Agent 从工作区根打开时自动加载。
> 框架在 `__PAPERGATE_DIR__/`，不进工作区 git；每篇论文是下面的一个项目目录。
>
> **不要在项目里再放第二份 AGENTS.md。** 导航只有这一份。

---

## §一 工作区结构

```
工作区根/（本文件所在目录，工作区 git 仓库）
├── AGENTS.md              ← 唯一导航入口
├── __PAPERGATE_DIR__/     ← 框架（独立 git，工作区 .gitignore 忽略）
├── tmp/                   ← 临时文件（git 忽略）
├── paper-a/               ← 论文项目（自带 .papergate_config）
│   ├── write/             ← paper.md、研究方案、references.bib
│   ├── references/        ← notes/、pdfs/
│   ├── results/           ← 分析产出 + manifest.json + figures/
│   └── tmp/skills/        ← 技能默认输出（git 忽略）
└── paper-b/
```

命令入口，按你在哪一层决定：

| 在哪 | 命令 |
|:--|:--|
| 工作区根 | `__PAPERGATE_CMD__ <命令>` |
| 项目目录内 | `__PAPERGATE_PROJECT_CMD__ <命令>` |

---

## §二 文档导航

阶段由 `status` 判定，无需手工推断。文档相对 `__PAPERGATE_DIR__/`。
**本表只答「读什么」；「跑什么命令」见 §六。**

### 2.1 论文全流程标准（按阶段读）

| 阶段 | 文档 | 用途 |
|:-----|:-----|:-----|
| **随时** | `standards/system.md` | 体系结构说明（模块边界、通用规则、严重性坐标系、`tmp/` 归属）|
| | `standards/academic-design.md` | 学术论文高级设计范式与审美指南（架构动线/样本/话语/图表/引文）|
| **写作** writing | `standards/writing/research-plan.md` | 研究方案指南（项目起点）|
| | `standards/writing/data-flow.md` | 数据流与分析脚本规范（含**原始数据存档**门禁与**入库边界**：git 只放原始事实与论文物证）|
| | `standards/writing/citation-standards.md` | 引用标准（A/B/C 等级、密度基准、语境匹配）——**引用类判决的唯一权威** |
| **审查** review | `skills/<技能名>/`（若已安装） | 审查协议随**技能**走。**未装该技能时 `check --stage review` 显示「未启用」，不是通过** |
| **投稿** submission | `standards/submission/submission.md` | 投稿包准备、Word 导出、多期刊管理 |
| **修订** revision | `standards/submission/submission.md §三/§四` + 技能侧审查协议 | 多轮修订 SOP（`revision new` 建轮次目录）+ 复审 |

> **check 什么时候跑**：写作中随时跑（Agent-First 极简输出）；审查启动前跑 `--stage review`。

### 2.2 框架开发与维护（仅修改/扩展框架时读取）

| 文档 | 用途 |
|:-----|:-----|
| `framework/philosophy.md` | 设计哲学：人机边界、核心与技能分界、什么决定不做（改框架的单一理由来源）|
| `framework/project-setup.md` | 项目搭建与迁移（脚手架、文献库配置、搬入已有项目）|
| `ARCHITECTURE.md` | 框架架构（模块边界/调用关系/新增检查项步骤，改代码前必读）|
| `skills/README.md` | 技能契约（`manifest.yaml` 字段、检查项接线、产出边界、必备技能）|
| `tests/README.md` | 测试体系说明（跑测试/加测试/仿真项目）|
| `skills/<技能>/SKILL.md` | 技能说明（文献笔记指南见 `literature-manager/note-guide.md`）|

---

## §三 新会话怎么了解现状

**不自动执行任何启动序列**，需要了解现状时按需跑。

```bash
__PAPERGATE_CMD__ new paper-a           # 首次：创建论文项目（自带自检）
cd paper-a
__PAPERGATE_PROJECT_CMD__ skills        # 有哪些技能可用、各自能做什么
__PAPERGATE_PROJECT_CMD__ status        # 当前项目阶段 / git / 文献 / 上次自检
__PAPERGATE_PROJECT_CMD__ check --stage writing
git log --oneline -5
```

阶段、状态、待办以 `status` 为准；技能以 `skills` 为准，没列出来的就是没装，不要假设可用。

---

## §四 提交规范

AI 改完代码或文档后及时提交。**论文原稿（`write/` 正文）的提交必须等用户确认**，不得自动提交；研究方案、数据、文献、框架、工具等其他改动不受此限。同一主题/同一批的连续小修（如多个单行修正）可合并为一次提交，避免同主题碎片提交刷屏；不同主题仍各自提交。

**框架与工作区是两个仓库**：论文侧在工作区根 commit；`__PAPERGATE_DIR__/` 侧 `cd __PAPERGATE_DIR__` 再 commit（框架仓有自己的 `.git` 与钩子）。同一批改动若跨两仓，分别提交，不混为一条。

格式：

```
[<应用标识>] <领域>/<类型>：<简要说明>
```

- **应用标识**：在哪个应用里提交就写哪个应用的标识（如 `claude-code`、`cursor`）
- **领域**：常用词即可，**词表开放**（只校验结构，不硬校验用词）。项目目录常用 `写作` / `审查` / `投稿` / `文献` / `数据`；框架目录常用 `框架` / `工具` / `标准` / `技能` / `发布`
- **类型**：新增 / 修正 / 优化 / 修复 / 清理 / 重构等，同为开放词表
- **描述要求**：至少 10 个字符，确保有足够的信息量说明做了什么

**Git 标签**（单仓库全局命名空间，论文标签带项目名前缀防冲突）：

- 论文项目：`<项目名>-v<主版本>.<次版本>-<目标>-<动作>`
  - `<目标>`：这份投稿包投给谁——期刊用刊名简写，学位论文写 `thesis`
  - `<动作>`：投稿 `submitted` / 修订 `revised-R<n>`
  - **版本号按 `<目标>` 各自起算**（不是全局计数器）：每个目标首投均为 `v1.0`，同一目标内修订升次版本；换目标改投是**新目标、重新从 `v1.0` 起**——`<项目名>-v1.0-<目标A>-submitted` 与 `<项目名>-v1.0-<目标B>-submitted` 是两份互不相干的投稿包。`<主版本>` 留给同一目标内的重大改版，常态不动
- 框架（`__PAPERGATE_DIR__`）：`v<主版本>.<次版本>.<修订>` 发布标记，不套用论文的目标-动作格式

### 提交后汇报

每次提交后，在回复末尾标注已提交的模块和 commit hash：
`📦 <模块> 已提交: <hash> <commit 标题>`

---

## §五 技能索引

PaperGate 的技能放在 `<框架>/skills/` 与 `<项目>/skills/`，用 `skills` 命令查看与调用（清单由代码生成，不会漂）：

```bash
__PAPERGATE_PROJECT_CMD__ skills                 # 列出已安装技能与命令
__PAPERGATE_PROJECT_CMD__ skills <name>          # 看某个技能怎么用
__PAPERGATE_PROJECT_CMD__ skills <name> --full   # 打印完整 SKILL.md
```

任何带 `SKILL.md` 的目录都能放进来；没有列出的技能就是没装，不要假设可用。必备技能缺失时 `check` 报 **error**，不是「未启用」——名单以 `tools/skill_loader.py` 的 `REQUIRED_SKILLS` 为准，本文件不复述名单（避免两处名单漂移）。

**技能产出边界**：技能会产出文件，但产物落在哪由目录契约定，技能只能认领、不能开辟。

| 位置 | 放什么 | 是否进 git |
|:--|:--|:--|
| `tmp/skills/<技能名>/` | 技能默认输出；随便写 | 否（`tmp/` 已忽略） |
| `write/`、`export/`、`references/`、`results/`、`review/` | 正式产物，只放**提升过**的内容 | 是 |

1. 外来技能默认只能写 `tmp/skills/<技能名>/`；
2. `manifest.yaml` 的 `writes:` 只能声明上述产物区内的**具体子路径**（如 `review/sessions/`）；外挂技能不得占用区根本身，越界直接加载失败（必备技能例外）；
3. 要让技能产物进入正式目录，必须**显式提升**：复核 → 复制到 `write/` 或 `results/` → 跑 `check`。

---

## §六 命令速查表

> **本表只列「跑什么」。读什么见 §二**——两处不重复同一份文档清单。
> 项目级命令（check / review / note / diff / rename / export）在**项目目录内**运行；
> 工作区命令（new / list / remove / compare）在工作区根运行。

| 场景 | 命令 |
|:-----|:------|
| 项目状态 | `__PAPERGATE_PROJECT_CMD__ status [--json]`（阶段/git/文献/论文/上次自检）|
| 工作区项目列表 | `__PAPERGATE_CMD__ list [--json]` |
| 项目骨架对比 | `__PAPERGATE_CMD__ compare [<项目A> <项目B>]`（只列差异，不判对错）|
| 技能清单 | `__PAPERGATE_PROJECT_CMD__ skills` |
| 体系自检 | `__PAPERGATE_PROJECT_CMD__ check`（`--all` 全量；全量异常见 `results/diagnostics/papergate_check.json`）|
| 自检问题先修再进 | `check --stage writing --stage citation`（看全部）→ `--fixable` / `--severity <级别>` / `--priority required` → `--fix` |
| 审查期自检 | `check --stage review --quiet`（未装审查技能显示「未启用」）|
| 框架自检 | `cd __PAPERGATE_DIR__ && python3 papergate.py check --framework` |
| 检查项权威清单 | `check --list`（含技能贡献的检查项）|
| 仿真项目（演示/测试）| `__PAPERGATE_DIR__/tests/fixtures/demo_project*`，说明见 `tests/README.md` |
| 框架测试 | `cd __PAPERGATE_DIR__/tests && python3 -m pytest -q` |
| 产物定稿留档 | `__PAPERGATE_PROJECT_CMD__ record [--all \| <产物路径>]`（封存环境与产物，豁免过期告警）|
| 字数统计 | `__PAPERGATE_PROJECT_CMD__ wordcount [--json]` |
| 提交格式钩子 | `__PAPERGATE_PROJECT_CMD__ hooks install`（格式校验/暂存区门卫/测试守卫；状态：`hooks status`）|
| 引文审计（若已装对应技能）| `__PAPERGATE_PROJECT_CMD__ review …`（生成证据快照）／`audit-diff --since <commit>`（算增量复审范围）|
| 笔记结构化读取 | `__PAPERGATE_PROJECT_CMD__ note list [--has-excerpt\|--no-excerpt\|--full]`；`note show <citekey> [--section 要点\|摘录\|全文\|边界]`；`note find "<query>" [--scope 摘录\|要点\|全文]`；`note excerpt <citekey> [--locator "p.12"]`；`note full <citekey> (--page N \| --around "<query>") [--chars N]`；`note audit <citekey>`；`note locate <citekey> --quote "..."` |
| 导出正文为 Word | `__PAPERGATE_PROJECT_CMD__ export <稿件.md> [-f <格式要求.txt>] [-o <输出.docx>]`（默认输出 `export/<稿件名>.docx`，格式要求取同目录唯一 `.txt`；`--pdf` 出抽查件）|
| 从参考 docx 反推格式要求 | `md-to-word-template <参考.docx> -o <草稿.txt>`（末尾列「需人工确认」项，逐条核对）|
| 查导出能力与写法 | `md-to-word --guide` / `md-to-word --contract` |
| Word 对比 | `__PAPERGATE_PROJECT_CMD__ diff <版A.docx> <版B.docx>`（段落级差异）|
| 修订轮脚手架 | `__PAPERGATE_PROJECT_CMD__ revision new R<n> [--journal <目标>] [--date YYYY-MM-DD]`（建目录与回复信骨架，只补缺失、不覆盖）|
| citekey 同步 | `__PAPERGATE_PROJECT_CMD__ rename`（默认 dry-run，`--apply` 执行）|
| 发布产物导出 | `cd __PAPERGATE_DIR__ && python3 tools/dist.py [--with-tests]` |
| 新项目创建 | `__PAPERGATE_CMD__ new <项目名>`（工作区 git + 自检 + 钩子；脚手架标准见 `framework/project-setup.md`）|
| 项目移除 | `__PAPERGATE_CMD__ remove <项目名>`（默认干跑；`--apply` 执行）|

---

## §七 工具调用规范：内置工具优先与异常升级

AI 在执行操作时遵循以下准则：

1. **内置工具优先**：框架已内置学术全流程工具链（`lit` / `export` / `check` 等），应 100% 优先调用；技能提供的能力先跑 `skills` 确认已装再调用。
2. **未覆盖场景的升级确认**：框架工具无法满足或执行报错时，**严禁私自手写一次性临时脚本绕过**——先向用户说明原因与拟写脚本的逻辑，**取得确认后再写**；完成后评估是否值得沉淀为框架工具。
3. **`.bib` 来源由文献技能负责**：安装了 `literature-manager` 时，`write/references.bib` 是单向同步的编译产物，默认不手改；文献增删改在文献库操作后同步。bib 由 Git 跟踪，误改可 `git checkout -- <bib>` 恢复。
4. **笔记一律用 `note` 工具读取，不直接读 md**：先 `note list` 看有哪些笔记与结构，`note show <citekey>` 取要点/摘录/边界，`note find "<query>"` 跨库定位，`note full <citekey> --page N` 或 `--around "…"` 取全文窗口；旧全文无页码时用 `note locate --quote "…"` 定位。严禁全量读取笔记 md。
5. **跨目录命令用绝对路径**：一律写 `cd <绝对路径> && <命令>`，或直接给绝对路径。
6. **产物留档（`record`）触发时机**：当论文数值已写入正文定稿，或仅对脚本做了注释、排版、日志微调导致 `check` 提示脚本变更时，确认数据源与核心算法未变后，直接运行 `record` 留档备查以消除虚警，不盲目重跑管线。

---

## §八 修改决策原则

| 变更类型 | 处理方式 |
|:---------|:---------|
| 一眼正确的修改 | 直接改 |
| 影响论文但不改原意 | 直接改 |
| 数据或方法变更 | 先问用户 |
| 拿不准的文件 | 先问用户 |
| **框架检查项误报 / 门禁与目标期刊要求冲突** | **严禁削足适履**——先判断「是论文该改、还是规则该改」，向用户说明后按共识行动，绝不为迁就框架而扭曲论文 |
| **确认的框架小瑕疵 / 工具报错 / 可脚本化操作** | 顺手修框架或简要建议（框架在实战中才暴露问题，这是主要发现通道） |

---

## §九 临时文件（tmp）归属与清理

`tmp/` 是临时文件收容所，不是某项目的私有物，也不是备份区。完整规则见 `__PAPERGATE_DIR__/standards/system.md`。实操要点：

| 场景 | 放哪 |
|:-----|:-----|
| 项目作用域临时产物（审计报告、草稿、任务简报） | 该项目内 `tmp/` |
| 跨项目 / 框架级临时产物 | 工作区级 `tmp/` |
| 技能输出而未提升为正式产物的 | `tmp/skills/<技能名>/` |
| 一次性任务简报 / 提示词 | 同样进 `tmp/`，不单列文件夹 |
| git 备份 / bundle | **禁止进 `tmp/`**，放单独 `backups/` 或外置 |

规则：
1. 所有 `tmp/` 由根目录 `.gitignore` 统一排除，不进版本控制。
2. 清理是**阶段性**的（一个工作阶段结束后统一清），不把 `tmp/` 当永久存档，也不放正式产物。
3. 不确定某文件是否临时 → 默认进对应项目 `tmp/`，不要丢在仓库根目录未跟踪。
