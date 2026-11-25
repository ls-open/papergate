# PaperGate

> 论文写作里最贵的不是「写不出来」，是**不知道什么时候可以交**。

PaperGate 面向社会科学论文全周期（支持含数据分析项目与 `--no-data` 纯写作项目），把「什么时候可以交」变成机器可执行的契约：`standards/` 写清通用底线，
`check` 把确定性不一致变成 `exit 1` 和可执行的行动项，`status` 用目录、文件和 git tag
回答「现在该干什么」，其余学科/期刊特定流程交由 `skills/` 可插拔扩展。

它管的是**稿件、文献、图表、数据、导出件之间的一致性**，以及一个长任务在换人、换机器、
隔一周回来之后还能不能接上。

**它是什么**：一个本地研究工作区框架。核心只做四件事——阶段路由（准备 / 写作 / 投稿 / 修订）、
确定性检查（引用闭合、图表↔结果文件、原始数据存档、投稿包）、Git 物证与标签，外加两个默认
适配技能（文献管理、Markdown→Word 导出）。审查、返修、检索等能力按需以技能接入。

**它不是什么**：不是编辑器、文献管理器或 AI 写作工具，也不替你判断学术质量。它只负责回答：
现在的稿子与证据、数据、投稿要求之间，还有哪些**确定性的不一致**。

---

## 5 分钟跑通

```bash
mkdir my-research && cd my-research
git clone https://github.com/ls-open/papergate.git papergate

pip install PyYAML                           # 核心依赖（init/check 解析 frontmatter 需要）
python3 papergate/papergate.py init          # 工作区根：AGENTS.md + .gitignore + git
python3 papergate/papergate.py new paper-a   # 从模板建项目
cd paper-a && python3 ../papergate/papergate.py status
```

```
my-research/
├── AGENTS.md      ← Agent 从工作区根打开时自动加载；整棵工作区只有这一份
├── papergate/     ← 框架（独立 git）
├── paper-a/       ← 论文项目
└── paper-b/
```

项目正文还空着时停在**准备期**，只跑配置、目录、技能这类基础检查；
写下第一个字就回到写作期，字数、标题、引用这些内容检查自动恢复。

想直接敲 `papergate` 而不是长路径，再装一次入口（数据仍留在源码树）：

```bash
pip install -e papergate
pip install -e "papergate[all]"    # 连导出、文献管理、Word 对比一起装
```

需要 Python 3.11+。核心检查需要 PyYAML；可选组（`[export]` / `[literature]` / `[docx]`）
只影响对应技能能不能用。

---

## 三层，一条主链路

```
标准层   standards/*.md        规则：什么算对
检查层   tools/check_*.py      执行：不达标 exit 1，并给出行动项
执行层   skills/ + 你的脚本    产出：稿件、图表、数据、Word
```

再加两个支撑：**阶段状态机**（准备 / 写作 / 审查 / 投稿 / 修订）和**检查内核**
（`ProjectContext` / `CheckResult` / 阶段严重性）。

命令一览：`python3 papergate.py --help`（由代码生成，不会漂）。

---

## 核心与技能的分界

**核心不在，项目开不了工；技能不在，开得了工，只是少一块能力。**判据是核心检查读不读技能产物：读的是**必备**（缺了报 error），否则为**可选**（缺了就没有对应命令/检查，不影响核心）。分界见 [`framework/philosophy.md` §三](framework/philosophy.md)，必备名单与缺失行为见 [`skills/README.md` §4.5](skills/README.md)。

---

## 自己验证

```bash
cd ../papergate                      # 从上一节的 paper-a 回到框架仓库根
python3 papergate.py check --list    # 当前全部检查项（按阶段分组，权威清单）
python3 papergate.py check --framework   # 框架自检，应 0 error
python3 -m pytest -q                 # 全量测试，应 0 失败
python3 tools/dist.py --dry-run      # 发布产物会复制哪些文件
```

仓库自带 `examples/demo-paper`，一个写了一半的项目，可直接跑 `check` 看真实输出。

---

## 想知道更多

| 想知道 | 读 |
|:--|:--|
| **为什么这样设计**、什么决定不做 | [`framework/philosophy.md`](framework/philosophy.md) |
| 模块边界、新增检查项怎么加 | [`ARCHITECTURE.md`](ARCHITECTURE.md) |
| 怎么写一个技能 | [`skills/README.md`](skills/README.md) |
| 新项目怎么起、旧项目怎么迁 | [`framework/project-setup.md`](framework/project-setup.md) |
| 测试体系 | [`tests/README.md`](tests/README.md) |
| 项目内的 AI 导航 | `AGENTS.md`（`init` 生成到工作区根） |

---

有意不做的事（红线清单与理由）见 [`framework/philosophy.md` §六](framework/philosophy.md)。

---

## 参与

最有用的三种贡献：报一条判错的检查、加一条带失败用例的检查、补一个学科的标准。
流程和硬要求见 [`CONTRIBUTING.md`](CONTRIBUTING.md)，版本记录见 [`CHANGELOG.md`](CHANGELOG.md)。

## License

MIT，见 [`LICENSE`](LICENSE)。
