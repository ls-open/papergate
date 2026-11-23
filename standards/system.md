# PaperGate 体系概况

> **本文件是体系的「结构说明」**：模块边界、调度机制、通用规则与坐标系。
> **「何时读什么」不在这里**——导航单点在 `AGENTS.md`，本文件各节只写机制与结构，其余一律指路。

---

## 〇、设计原则

PaperGate 的设计原则见 [framework/philosophy.md](../framework/philosophy.md)：确定性交给代码、状态在文件里、未启用 ≠ 通过、显式胜过推断、判定不了 ≠ 没问题。

---

## 一、体系结构

**仓库形态由使用方式决定**：框架与论文项目可以同仓（单仓库），也可以各自独立仓（同目录同级的两个仓库，推荐）。投稿包与标签管理见 `submission/submission.md §一`。

**两方向分块**（按"处理对象"在物理目录层完全分离）：

- **框架侧**（改 framework 才读）：`papergate/framework/` + `papergate/tools/` + `papergate/tests/` + `ARCHITECTURE.md`
- **论文侧**（处理论文才读）：`papergate/standards/`（核心分 `writing/`、`submission/`）+ `papergate/skills/` + 项目内 `write/` / `export/` / `references/` / `review/` / `scripts/` / `data/` / `processed/` / `results/` / `tmp/`

> **`write/` 与 `export/` 的分界**：前者是「写什么」（唯一源稿、bib、csl、研究方案），后者是「交什么」（每次投稿的全部：产物、要求存档、生成日志、该包的返修轮次）。换刊改投时整包归档，返修记录跟着走。

> **`review/` 放什么**：审查证据与审查相关的项目自留材料。框架唯一读取的是技能生成的 `review/sessions/<会话>/`（只核对目录命名，不设轮次门禁）；旧式审计报告、对标记录等项目自留材料可以放这里，但不进项目根层。**定案的返修材料跟着投稿包走**（`export/<目标>/R<n>/history/`），不要在 `review/` 与投稿包各留一份。审查协议与标准随 `review-audit` 技能，核心不提供审查标准。

`tmp/` 是临时文件收容所（`.gitignore` 排除），按需创建，模板不预建。**改 framework 代码前先读 `ARCHITECTURE.md`**（模块边界/调用关系/关键机制）。

四个工作阶段（写作/审查/投稿/修订，另有准备期）该读哪些文档见 `AGENTS.md §二 文档导航`，阶段判断用 `papergate.py status`。

### 1.1 文件的三类归属

框架对文件的校验强度，取决于它**是不是框架认识的**。三类：

| 类别 | 判据 | 典型位置 | 校验强度 |
|:--|:--|:--|:--|
| **框架注册** | 框架代码/标准里有读取点或契约 | `write/paper.md`、`write/references.bib`、`export/<目标>/` 的产物与要求存档、`results/`、`scripts/`、`review/sessions/`、`export/<目标>/R<n>/` | **强**：位置错即 error（`artifact_contract`），内容格式有专门检查 |
| **项目自留** | 长期保留、框架不读不判 | 对标记录、答辩材料、方法论笔记、过程审计——放 `review/`、`write/` 的子目录、`export/<目标>/` 内 | **弱**：不校验内容与命名；不进项目根层与 `write/` 根层 |
| **技能工作区** | 技能运行时中间物，可重建 | `tmp/skills/<name>/` | 不校验，git 忽略 |
| **临时** | 阶段性产物，可清理 | `tmp/` | 不校验，git 忽略 |

**为什么不要求登记自留文件**：不可能提前知道一个项目会长出什么（对标记录、答辩包、审稿问答、外部模板……）。要求登记等于逼人为每个新文件先设计一次归属，反过来限制使用。**自留物的默认答案是"放在已有目录的语义位置"**，不是"新建一个筐"。

**默认不放行的只有两处**：项目根层（`top_dirs` 查设计外目录与散落文件）与 `write/` 根层的散落 `.md`（`write_dir_clean`）。这两处是"结构契约"的第一屏，散落物会让目录失去可读性。

**逃生阀**：自留物确实必须放在这两处时，在 `.papergate_config` 声明：

```ini
[project]
extra_paths = notes/, write/notes.md
```

框架按根层第一段放行（`notes/` 放行根层那个目录，`write/notes.md` 放行 write 根层那个文件）。**这是唯一为「未注册文件」开的配置，不当万能豁免用**——多数自留物放 `review/` 或 `write/` 子目录即可，无需声明。

**注册物的反向约束不因自留区放松**：名为 `paper.md` / `research-plan.md` / `response_letter.md` / `revision.json` / `journal_letter.*` / `submission_requirements.md` / `generation_log.md` 的文件一旦存在，必须落在契约位置；放错地方不是「没检查到」，而是 `artifact_contract` 的 error。

---

## 二、跨模块共用的坐标系

### 2.4 严重性体系（Severity System）

Severity 术语定义为两套独立用途的坐标轴（分属不同场景，不归一）：

1. **自动化行为轴**（`critical` / `major` / `minor` / `info`）：用于 `check.py` 脚本执行、阻断判定与 Action Items 优先级。只要产生 `error` 均阻断退出（退出码 1），`warning` 仅告警不阻断。

   除通过/警告/错误外还有两种非通过状态，都单独显示、都不计入通过数：
   - `unverifiable`：查了但判不了（缺基准、缺元数据）；
   - `skipped`：能力块未启用（没有 `scripts/`、没有 `references/notes/` 等），本次没跑。
2. **学术严重性轴**（`Critical` / `Major` / `Minor` / `Safe`）：供审查技能定义其审查等级时使用（核心只保留语义坐标，不内置审查协议）。

| 学术严重度 | 判定要点（影响范围） |
|:---|:---|
| **Critical** | 核心论点、因果结论、主要数值矛盾、撤稿文献 |
| **Major** | 辅助论点、次要统计、证据等级不足、语境偏差 |
| **Minor** | 笔误、行文不畅、图表标签样式、非关键格式瑕疵 |
| **Safe** | 纯事实核对、通过项确认、无实质影响的小调整 |

> 本节只定义**等级语义**；各等级的修复权限由审查技能在其协议中定义，
> 人机边界的设计依据见 [framework/philosophy.md](../framework/philosophy.md) §二。

---

## 三、技能体系

**技能来源**：框架自带 `papergate/skills/` + 项目本地 `<项目>/skills/`（同名覆盖），以 `papergate.py skills` 的输出为准。当前对话按索引判断需要哪个技能后，`Read papergate/skills/<name>/SKILL.md` 获取详细使用说明。

> **关键要求**：所有技能脚本使用相对路径（`$SCRIPT_DIR/csl/` 这类），不依赖调用方的当前目录；凭据属于**用户级配置**，放 `~/.config/papergate/<技能名>.env`，不要放进技能目录——技能目录是 git 追踪的，会被分发出去。

**技能清单（含统一 CLI 入口与触发条件）见 `AGENTS.md §五`**，本文件不重复（新增做法见 §六）。

---

## 四、通用规则

### 4.1 写作规范
写作期格式规则（图片路径 / 表格数字来源 / `%% 样式行` 契约 / frontmatter / bib 来源 / citekey 同步）**全部由 `papergate.py check --stage writing` 自动校验**。写作时直接跑 `papergate.py check` 即可。

### 4.2 修订 SOP
修订目录结构 `export/<目标>/R<轮次>/`（直接在当前投稿包内，不再有 `revisions/` 中间层）：`revision.json`（`round` / `journal` / `base_tag` 等字段）+ `response_letter.md`（逐条回复，每条一个 `### ` 小节）+ 期刊来信原件（pdf / 邮件导出 / docx / txt / md）。用 `papergate.py revision new R<n>` 建骨架（只补缺失文件，不覆盖）。完整流程见 `submission/submission.md §三/§四`；`check` 的 `revision_dirs` 核对件在不在、占位填没填、轮次登记是否自洽，**不判回复质量**。

### 4.3 Zotero 集合多项目隔离
每个项目对应一个 Zotero 集合，在项目 `.papergate_config` 的 `[zotero]` section 配置 `collection_key`/`collection_name` 实现隔离。文献管理由技能提供；核心只读取配置并在未配置时提示。

### 4.4 引用 / 笔记检查阈值配置
`.papergate_config` 可覆盖检查阈值（默认值即工作库常态）。**优先走项目级配置**，这样跟着框架升级不用处理冲突；直接改框架代码也可以，那是你自己的副本，只是升级时要自己合并差异。完整可配置项见 `papergate/tools/lib_config.py` 的 `CONFIG_SCHEMA`（唯一权威；写了不认识的键会被 check 报出来）。

---

## 五、测试与仿真项目

框架测试体系是**独立模块**（`tests/`），含仿真项目（`tests/fixtures/demo_project*`）与 CI。正常 AI 工作流不深入此模块；**需要跑测试/改检查项/操作仿真项目时**，入口见 `papergate/tests/README.md`。

---

## 六、新增模块指南

**新增检查项的详细步骤见 `ARCHITECTURE.md §3.1`**（定义 → 注册 → 测试 → 在 `tests/fixtures/CLAIMS.md` 登记声称，三处同步由测试锁死；设计约束见 §五）。**新增可选能力（审查/文献/检索）不用改核心**：建 `skills/<name>/`（`SKILL.md` + 可选 `manifest.yaml`，契约见 `skills/README.md`）即可。
