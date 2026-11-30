# PaperGate 体系概况

> **本文件是体系的「结构说明」**：模块边界、调度机制、通用规则与坐标系。
> **「何时读什么」不在这里**——导航单点在 `AGENTS.md`，本文件各节只写机制与结构，其余一律指路。
>
> **三份体系文档的分工**（避免同一规则写在多处）：`framework/philosophy.md` 管**为什么**（原则与不做什么）；本文件管**是什么、放哪里**（结构、归属、坐标系、通用规则）；`ARCHITECTURE.md` 管**代码怎么组织**（模块、注册表、修改步骤）。规则只在其中一处写全，其余处用链接指向。

---

## 〇、设计原则

PaperGate 的设计原则见 [framework/philosophy.md](../framework/philosophy.md)：确定性交给代码、状态在文件里、未启用 ≠ 通过、显式胜过推断、判定不了 ≠ 没问题。

---

## 一、体系结构

**仓库形态由使用方式决定**：框架与论文项目可以同仓（单仓库），也可以各自独立仓（同目录同级的两个仓库，推荐）。投稿包与标签管理见 `submission/submission.md §一`。

**两方向分块**（按"处理对象"在物理目录层完全分离）：

- **框架侧**（改 framework 才读）：`papergate/framework/` + `papergate/tools/` + `papergate/tests/` + `ARCHITECTURE.md`
- **论文侧**（处理论文才读）：`papergate/standards/`（核心分 `writing/`、`submission/`）+ `papergate/skills/` + 项目内 `write/` / `export/` / `references/` / `scripts/` / `data/` / `processed/` / `results/` / `tmp/`

> **`write/` 与 `export/` 的分界**：前者是「写什么」（唯一源稿、bib、csl、研究方案），后者是「交什么」（每次投稿的全部：产物、要求存档、生成日志、该包的返修轮次）。换刊改投时整包归档，返修记录跟着走。

> **关于审查目录（约定，非契约）**：核心模板不预建 `review/`。做审查的第三方技能约定把产物放在 `review/` 下的自定义子路径（在 `manifest.yaml` 的 `writes:` 中声明），目录命名与流程由技能自己定；**核心不预建、不规定、不检查其内部结构，也不特判任何审查技能**。定案的返修材料推荐跟着投稿包走（`export/<目标>/R<n>/`）。

`tmp/` 是临时文件收容所（`.gitignore` 排除），按需创建，模板不预建。git 备份 / bundle **禁止进 `tmp/`**，放 `backups/` 或外置。**改 framework 代码前先读 `ARCHITECTURE.md`**（模块边界/调用关系/关键机制）。

工作阶段（写作/投稿/修订，另有准备期）该读哪些文档见 `AGENTS.md §二 文档导航`，阶段判断用 `papergate.py status`。

### 1.1 文件的四类归属

框架对文件的校验强度，取决于它**是不是框架认识的**。四类：

| 类别 | 判据 | 典型位置 | 校验强度 |
|:--|:--|:--|:--|
| **框架注册** | 框架代码/标准里有读取点或契约 | `write/paper.md`、`write/references.bib`、`references/notes/`、`results/`、`scripts/`、`export/<目标>/` 的产物与日志、`export/<目标>/R<n>/` | **强**：关键物证位置错即 error（`artifact_contract`），内容格式由核心底线检查核对 |
| **项目自留** | 长期保留、框架不读不判 | 对标记录、答辩材料、方法论笔记——放 `write/` 的子目录或 `export/<目标>/` 内 | **弱**：不校验内容与命名；不进项目根层与 `write/` 根层 |
| **技能工作区** | 技能运行时中间物，可重建 | `tmp/skills/<name>/` | 不校验，git 忽略 |
| **临时** | 阶段性产物，可清理 | `tmp/` | 不校验，git 忽略 |

**自留物不要求登记**：长在哪个目录，就放哪个目录的语义位置，不新建筐。根层仍由
`top_dirs`（项目根层）与 `write_dir_clean`（`write/` 根层）把关。

**逃生阀**：自留物确实必须放在这两处时，在 `.papergate_config` 声明：

```ini
[project]
extra_paths = notes/, write/notes.md
```

框架按根层第一段放行（`notes/` 放行根层那个目录，`write/notes.md` 放行 write 根层那个文件）。**这是唯一为「未注册文件」开的配置，不当万能豁免用**——多数自留物放 `write/` 子目录或 `export/<目标>/` 即可，无需声明。

**注册物的反向约束不因自留区放松**：名为 `paper.md` / `research-plan.md` / `response_letter.md` / `revision.json` / `journal_letter.*` / `submission_requirements.md` / `generation_log.md` 的文件一旦存在，必须落在契约位置；放错地方不是「没检查到」，而是 `artifact_contract` 的 error。

---

## 二、跨模块共用的坐标系

### 严重性体系（Severity System）

Severity 术语定义为两套独立用途的坐标轴（分属不同场景，不归一）：

1. **自动化行为轴**（`critical` / `major` / `minor` / `info`）：用于 `check.py` 脚本执行、阻断判定与 Action Items 优先级。只要产生 `error` 均阻断退出（退出码 1），`warning` 仅告警不阻断。

   除通过/警告/错误外还有两种非通过状态，都单独显示、都不计入通过数：
   - `unverifiable`：查了但判不了（缺基准、缺元数据）；
   - `skipped`：能力块未启用（没有 `scripts/`、没有 `references/notes/` 等），本次没跑。
2. **学术严重性轴**（`Critical` / `Major` / `Minor` / `Safe`）：供技能定义其审计等级时使用（核心只保留语义坐标，不内置任何协议）。

| 学术严重度 | 判定要点（影响范围） |
|:---|:---|
| **Critical** | 核心论点、因果结论、主要数值矛盾、撤稿文献 |
| **Major** | 辅助论点、次要统计、证据等级不足、语境偏差 |
| **Minor** | 笔误、行文不畅、图表标签样式、非关键格式瑕疵 |
| **Safe** | 纯事实核对、通过项确认、无实质影响的小调整 |

> 本节只定义**等级语义**；各等级的修复权限由技能在其协议中定义，
> 人机边界的设计依据见 [framework/philosophy.md](../framework/philosophy.md) §二。

---

## 三、技能体系

**技能来源**：框架自带 `papergate/skills/` + 项目本地 `<项目>/skills/`（同名覆盖），以 `papergate.py skills` 的输出为准。当前对话按索引判断需要哪个技能后，用 `papergate.py skills <name> --full` 读取完整说明。

> **关键要求**：所有技能脚本使用相对路径（`$SCRIPT_DIR/csl/` 这类），不依赖调用方的当前目录；凭据属于**用户级配置**，放 `~/.config/papergate/<技能名>.env`，不要放进技能目录——技能目录是 git 追踪的，会被分发出去。

**技能清单由 `papergate.py skills` 实时生成**（调用方式见 `AGENTS.md §五`），本文件不重复。

---

## 四、通用规则

### 4.1 写作规范
写作期确定性规则（frontmatter / 标题层级 / 禁止语法 / 图片存在与引用闭环 / 表格引用与数据源映射 / bib 闭合与防篡改 / 原始数据存档 / `csl:` 路径）**由 `papergate.py check --stage writing` 自动校验**。

### 4.2 可选能力与修订流程
核心专注提供通用的学术底线校验与阶段路由；深度引文/叙事/数值审计协议，以及多轮返修脚本、Word 差异对比与投稿标签自动化校验，由**可插拔技能**按需提供（未安装对应技能时核心不强制介入，详见 `skills/README.md` 与 `standards/submission/submission.md §三`）。

### 4.3 Zotero 集合多项目隔离
每个项目对应一个 Zotero 集合，在项目 `.papergate_config` 的 `[zotero]` section 配置 `collection_key`/`collection_name` 实现隔离。文献管理由技能提供；核心只读取配置并在未配置时提示。

### 4.4 引用 / 笔记检查阈值配置
`.papergate_config` 可覆盖检查阈值（默认值即工作库常态）。**优先走项目级配置**，这样跟着框架升级不用处理冲突；直接改框架代码也可以，那是你自己的副本，只是升级时要自己合并差异。完整可配置项见 `tools/lib_config.py` 的 `CONFIG_SCHEMA`（唯一权威；写了不认识的键会被 check 报出来）。可选技能的扩展段由技能在 `manifest.yaml` 的 `config:` 中声明；未安装该技能时，写了该段 check 会提示「设置不会生效」，不静默接受。

---

## 五、测试与仿真项目

框架测试体系是**独立模块**（`tests/`），含仿真项目（`tests/fixtures/demo_project*`）与 CI。正常 AI 工作流不深入此模块；**需要跑测试/改检查项/操作仿真项目时**，入口见 `tests/README.md`。

---

## 六、新增模块指南

**新增检查项的详细步骤见 `ARCHITECTURE.md` 的检查注册表一节**（定义 → 注册 → 测试 → 在 `tests/fixtures/CLAIMS.md` 登记声称，三处同步由测试锁死）；设计约束同在该文件。**新增可选能力不用改核心**：建 `skills/<name>/`（`SKILL.md` + 可选 `manifest.yaml`，契约见 `skills/README.md`）即可。
