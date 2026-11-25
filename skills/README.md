# 技能（skills/）

```bash
python3 papergate.py skills                 # 列出已安装技能
python3 papergate.py skills <name>          # 看某个技能的命令与说明
python3 papergate.py skills --json          # 机器可读，供 Agent 消费
python3 papergate.py skills <name> --full   # 打印完整 SKILL.md
```

没有列出来的技能，就是没装。不要假设它可用。

---

## 一、为什么放在文件夹，而不是 Agent 技能目录

**技能属于项目/框架，Agent 只是调用者**：各 Agent 的技能目录与清单格式不同，绑死任一会随客户端失效；放在 `skills/` 则换 Agent 无需重装，删目录即卸载对应能力（缺失时的报法见下文技能契约）。

---

## 二、目录形状

```
skills/<name>/
├── SKILL.md          # 必需：Agent 读的说明（YAML frontmatter: name + description）
├── manifest.yaml     # 可选：版本、命令、依赖
└── ...               # 技能自己的代码、脚本、文档，全部自包含
```

技能可以来自两个位置，后加载的覆盖先加载的：

| 位置 | 用途 |
| :--- | :--- |
| `<框架>/skills/` | 框架自带技能 |
| `<项目>/skills/` | 项目本地技能（同名覆盖框架） |

`papergate.py skills` 会标注来源（`[framework]` / `[project]`）。

---

## 三、`SKILL.md`

最小契约只有 YAML frontmatter 里的两个字段：

```markdown
---
name: literature-manager
description: "文献管理：Zotero 同步、文献笔记、bib 条目操作、PDF 文本提取。"
---

# 正文：怎么用、边界在哪、常见错误
```

- `name`：小写字母/数字/连字符，全局唯一；
- `description`：一句话说清「它能做什么」，会被 `skills` 列表直接打印；
- 正文写给 Agent 看，不要求固定结构。

**只放一个 `SKILL.md` 也能被识别**——任何现成的技能包都可以直接放进来，不用写适配层。

---

## 四、`manifest.yaml`（可选）

需要把技能做成命令、或者声明依赖时，才需要它：

```yaml
name: literature-manager
version: 0.1.0
description: "文献管理：Zotero 同步、文献笔记、bib 条目操作、PDF 提取。"
commands:
  - name: lit
    entry: lit.py
    help: "文献管理统一入口"
  - name: literature
    entry: lit.py
    help: "lit 的别名"
requires:
  - requests
  - pypinyin
writes:
  - write/references.bib
  - references/notes/
  - references/pdfs/
```

| 字段 | 必需 | 说明 |
| :--- | :--: | :--- |
| `name` | 否 | 缺省取 `SKILL.md` 的 `name`，再缺省取目录名 |
| `version` | 否 | 缺省 `0.0.0` |
| `description` | 否 | 缺省取 `SKILL.md` 的 `description` |
| `commands` | 否 | 每项必须含 `name` 与 `entry`（相对技能目录） |
| `requires` | 否 | Python 模块名列表；只探测是否安装，不导入 |
| `writes` | 否 | 允许写的路径；缺省只有 `tmp/skills/<name>/` |
| `checks` | 否 | 贡献给 `CHECK_REGISTRY` 的检查项（见下文的检查项一节） |
| `status` | 否 | 补充阶段子状态的钩子（见下文的状态钩子一节） |
| `config` | 否 | 声明技能消费的 `.papergate_config` 扩展段（`section: [keys]`；见下文配置段一节） |

命令接线规则：

- 命令名与核心命令重名 → **核心优先**，技能命令不生效；
- 多个技能声明同名命令 → 先加载者占用，后者不覆盖；
- 技能缺失 → 命令不存在，调用时提示「未知命令」；
- 入口文件不存在 / manifest 写坏 → 该技能加载失败，其他技能与核心照常运行。

### 4.1 检查项（`checks`）

技能不直接改核心的 `CHECK_REGISTRY`，而是声明「叫什么、入口在哪、挂哪个阶段」，
由核心在运行时合并：

```yaml
checks:
  - name: my_check                 # 注册名，与核心检查键同形
    entry: checks.py               # 技能目录内的模块
    function: check_my_rule        # 该模块里的函数名
    stage: [writing, submission]   # 必填；取值同 check.py --stage
    help: "技能自定义检查"          # 可选
```

函数签名与核心检查完全一致：`f(ctx: ProjectContext) -> CheckResult`，
这两个类型从 `skill_api` 导入。合并后技能检查项与核心检查项**无差别**——
同样按阶段筛选、同样进 JSON、同样算 action_items。

接线规则：

- 检查名与核心检查重名 → **核心优先**，技能那条忽略并报错；
- 多个技能声明同名检查 → 先加载者占用；
- **`stage` 必填**：没声明阶段的检查永远不会被选中，等于写了个不跑的检查——
  所以缺 `stage` 直接当加载错误报，不静默通过；
- 入口不存在、模块导不进、函数名写错 → 该技能加载失败，`check` 里单列一项
  「技能加载」（警告）报出来。**装坏的技能比没装更危险，因为它看起来装好了。**

没装某项技能时，它贡献的检查就是 **0 项**——核心检查照常运行；核心不为任何特定技能做特判，
也不替技能声明能力状态。`python3 papergate.py check --list` 只打印已注册的检查项。

### 4.2 状态钩子（`status`）

核心只判粗阶段（由正文/投稿包存在性及 `[project] stage` 显式配置决定）。「第几轮、完成几个模块、还差什么」
属于该能力的知识，不该写进核心的 `detect_status`，由技能补：

```yaml
status:
  entry: status.py
  function: describe
```

```python
def describe(project_root, status):
    return {"substage": "auditing_citation",
            "substage_label": "引文审计进行中",
            "next_step": "按 citation-audit.md 继续"}
```

- 入参：项目根 + 核心已判好的 `status` 字典；返回要**覆盖**的字段（返回 `None` 即不干预）；
- **`stage` 不接受**——阶段状态机归核心，技能只能说明「这个阶段里进行到哪了」；
  其他字段（如技能自己的附加信息）原样并入输出；
- 钩子抛异常 → 忽略该技能并在 stderr 提示，`status` 照常输出。

### 4.3 产出边界

技能大概率会产出文件。产物分三类，规矩不同：

| 类型 | 位置 | 进 git | 判据 |
| :--- | :--- | :-- | :-- |
| **技能私有** | `skills/<name>/`（协议、模板、缓存、配置） | 随技能 | 只服务该技能，项目不需要它 |
| **技能工作区** | `tmp/skills/<name>/`（运行时中间物、抽取文本、生成 wrapper） | 否 | 可重建，且没有检查读它 |
| **项目物证** | `write/`、`export/<目标>/`、`references/`、`results/`、`review/<自定义子目录>/` 等 | 是 | 正式产出与审计物证，核心不规定 `review/` 内部命名 |

**产物位置由项目目录契约定义，技能只是生产者。** 技能取默认落点时一律调用
`skill_api.default_output_dir()`（框架调用时读 `PAPERGATE_SKILL_OUT`，否则按项目根拼
`tmp/skills/<技能名>/`），不要自己拼路径——自己拼会在换项目根或在子目录内运行时漂移。
`writes:` 声明必须落在上面这些区之内，越界直接当加载错误：

> `manifest.writes 的 'output/' 不在产物区内（write、export、references、results、review、tmp）`

**外挂技能不得声明区根**（`write/`、`results/`、`review/` 这种单段）。区根会把项目的
自留物一并认领——例如用户在 `review/` 下放技能报告或自己的对标笔记时，
外挂技能只应在 `writes:` 中声明具体子路径（如 `review/my_skill/`）。核心对 `review/`
不预建、不检查内部结构；区根留给核心与项目自留物；`tmp/` 不在此限。必备技能是稿件契约的生产者，也不受限（现状本来就在具体路径上）。

技能不能自行开辟新的产物区——要加就先进 `standards/` 的目录契约。

四条边界说明：

- `writes` 只接受相对路径，不允许绝对路径或 `..`；
- **框架不拦截实际写入**：`writes` 是「认领」，不是权限位。技能代码以当前用户权限运行，
  所以只装可信来源的技能；技能自己的 CLI 若接受 `--out`，应在写入前拒绝项目外路径；
- **运行后比对（第三方技能兜底）**：经 `papergate.py <技能>` 转发时，框架在运行前后各取
  一次 `git status`，把「新增但不在 `writes` 声明区」的文件列到 stderr。只提示、不移动、
  不改退出码——挪走技能运行必需的文件会制造更难查的问题。第三方技能不需要遵守我们的
  目录规则，但越界物至少是可见的；
- 外来技能的产物要进正式目录必须**显式提升**：复核 → 复制到对应区 → 跑 `check`。

### 4.4 通用技能（没有 `manifest.yaml`）

按标准 Agent Skill 规范写的技能（`SKILL.md` + 自己的脚本）直接放进 `skills/` 即可被
`skills` 发现和读取；不写 `manifest.yaml` 就不会接入框架的命令/检查，也不需要改造。
想接入 `check` 或 `papergate.py` 子命令时再加 `manifest.yaml`。

### 4.5 必备技能

少数技能不是可选能力——核心检查**无条件读它们的产物**。这类由核心声明为必备：

名单的唯一来源是 `tools/skill_loader.py` 的 `REQUIRED_SKILLS`（改名单改代码，不在文档里重复）。
**名单以 `REQUIRED_SKILLS` 为准，本表只解释物证与后果**（表内技能名不是名单，别据此增删）。

| 技能 | 生产的物证 | 缺了会怎样 |
| :-- | :-- | :-- |
| `literature-manager` | `write/references.bib`、`references/notes/`、`references/pdfs/` | 引用闭合、笔记结构这些检查没有对象可查 |
| `md-to-word-academic` | `export/<目标>/` 投稿包 | 投稿期检查读不到产物，且无法重新生成 |

缺失时 `check` 报 **error**（不是「未启用」）：能力缺失必须说成「缺」。「未启用」留给
检索这类真正的可选能力（见上文检查项）。

名字为什么由核心声明、而不由技能自报？**技能没装，谁也报不出自己该在。**

### 4.6 配置段（`config`）

技能读取 `.papergate_config` 的自定义段时，在 manifest 里声明自己消费的键：

```yaml
config:
  word_count: [body_min, body_max, abstract_max]
  citation: [total_max, overuse_max]
```

核心只做两件事：把这些段/键并入配置合法性校验；未安装该技能时，用户写了这段
会收到「可选技能扩展配置，设置不会生效」的 warning，而不是被静默接受。
**值的解释仍归技能**（核心已预读的键会进 `project_config`；新段由技能自行读取
`.papergate_config`），核心不判断阈值是否合理。

没有消费者的配置段不要留在 `CONFIG_SCHEMA` 里——那会变成「写了不生效」的死键。

---

## 五、技能只能用 `tools/skill_api.py`

技能要读配置、日志、bib、frontmatter 时，从 `skill_api` 导入，**不要反向 import
`tools/lib_*` 的内部实现**：

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "tools"))
from skill_api import load_config, read_file, get_logger
```

这段路径注入只适用于**框架自带**技能（`<框架>/skills/<name>/`）。项目本地技能经
`papergate.py` 转发时，框架会注入 `PYTHONPATH`，直接 `from skill_api import ...` 即可。

`skill_api` 是向后兼容承诺：已导出的名字不删、不改签名，新增只追加。

---

## 六、删除与替换

- 删除：直接删掉整个 `skills/<name>/` 目录。框架仍可运行；若删的是必备技能，
  `required_skills` 会因稿件契约没有生产者报 error；
- 替换：项目本地放同名技能即可覆盖框架技能（`skills` 会打印「同名覆盖」）。

凭据属于**用户**，不属于技能：需要密钥的技能（如 Zotero）应把配置放到
`~/.config/papergate/<skill>.env` 或由 `PAPERGATE_*` 环境变量指定，不要把 `.env` 放进技能目录。
