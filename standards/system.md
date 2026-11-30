# PaperGate 体系结构

> 本文件管**是什么、放哪里**：文件归属、检查状态、技能与配置的通用规则。
> 为什么这样设计见 [`framework/philosophy.md`](../framework/philosophy.md)；代码怎么组织见 `ARCHITECTURE.md`；何时读什么见工作区 `AGENTS.md`。

---

## 一、目录分界

- **`write/` 与 `export/`**：前者是「写什么」（唯一源稿、bib、csl、研究方案），后者是「交什么」（每次投稿的产物、要求存档、生成日志、该包的返修轮次）。换刊改投时整包归档，返修记录跟着走。
- **`review/`（约定，非契约）**：核心不预建、不规定、不检查。审查技能把产物放在 `review/` 下的自定义子路径（在 `manifest.yaml` 的 `writes:` 声明）；定案的返修材料跟着投稿包走（`export/<目标>/R<n>/`）。
- **`tmp/`**：临时文件收容所，git 忽略，按需创建。项目作用域的放项目 `tmp/`，跨项目 / 框架级的放工作区 `tmp/`，技能输出放 `tmp/skills/<技能名>/`；阶段性清理，不放正式产物。git 备份 / bundle 不进 `tmp/`，放 `backups/` 或外置。

### 1.1 文件的四类归属

框架对文件的校验强度，取决于它**是不是框架认识的**：

| 类别 | 判据 | 典型位置 | 校验强度 |
|:--|:--|:--|:--|
| **框架注册** | 框架代码/标准里有读取点或契约 | `write/paper.md`、`write/references.bib`、`references/notes/`、`results/`、`scripts/`、`export/<目标>/` 的产物与日志、`export/<目标>/R<n>/` | **强**：关键物证位置错即 error（`artifact_contract`），内容格式由核心底线检查核对 |
| **项目自留** | 长期保留、框架不读不判 | 对标记录、答辩材料、方法论笔记——放 `write/` 的子目录或 `export/<目标>/` 内 | **弱**：不校验内容与命名；不进项目根层与 `write/` 根层 |
| **技能工作区** | 技能运行时中间物，可重建 | `tmp/skills/<name>/` | 不校验，git 忽略 |
| **临时** | 阶段性产物，可清理 | `tmp/` | 不校验，git 忽略 |

**自留物不要求登记**：长在哪个目录，就放哪个目录的语义位置，不新建筐。根层由 `top_dirs`（项目根层）与 `write_dir_clean`（`write/` 根层）把关。

**逃生阀**：自留物确实必须放在这两处时，在 `.papergate_config` 声明（按根层第一段放行）。这是唯一为「未注册文件」开的配置，不当万能豁免用：

```ini
[project]
extra_paths = notes/, write/notes.md
```

**注册物的反向约束不因自留区放松**：名为 `paper.md` / `research-plan.md` / `response_letter.md` / `revision.json` / `journal_letter.*` / `submission_requirements.md` / `generation_log.md` 的文件一旦存在，必须落在契约位置，放错即 `artifact_contract` error。

---

## 二、检查结果的状态

- **严重性**：`critical` / `major` / `minor` / `info`，决定阻断与行动项优先级。有 `error` 即退出码 1；`warning` 只告警。
- **两种非通过状态**，单独显示、不计入通过数：`unverifiable`（查了但判不了：缺基准、缺元数据）；`skipped`（能力块未启用：没有 `scripts/`、没有 `references/notes/` 等）。

---

## 三、技能与配置

- **技能来源**：`papergate/skills/` + 项目本地 `<项目>/skills/`（同名覆盖），清单以 `papergate.py skills` 为准；契约见 `skills/README.md`。
- **技能脚本用相对自身的路径**（`$SCRIPT_DIR/csl/` 这类），不依赖调用方当前目录。
- **凭据是用户级配置**：放 `~/.config/papergate/<技能名>.env`，不放技能目录（技能目录会被 git 跟踪并分发）。
- **Zotero 多项目隔离**：每个项目在 `.papergate_config` 的 `[zotero]` 配 `collection_key` / `collection_name`；核心只读配置并在未配置时提示。
- **检查阈值**：优先在项目 `.papergate_config` 覆盖（升级框架不冲突）。完整可配项见 `tools/lib_config.py` 的 `CONFIG_SCHEMA`（唯一权威，未知键会被报出）；技能扩展段由其 `manifest.yaml` 的 `config:` 声明，技能未装时写了该段会提示「设置不会生效」。
