# 项目搭建与迁移

> 两种起点、同一个流程：从零建项目，或把已有的论文项目搬进 PaperGate。
> 共同原则：**先建标准空架子，再往里搬，不在原结构上修补**。

## 一、建骨架

```bash
cd <工作区根>
python3 papergate/papergate.py new <项目名> [--no-data]
cd <项目名> && python3 ../papergate/papergate.py status
```

`new` 从 `template/` 复制完整骨架、替换项目名、按实际相对位置写入 `[papergate] path`、纳入工作区 git；纯写作/理论项目加 `--no-data` 可跳过 `data/`、`processed/`、`scripts/` 并把 `has_data` / `has_scripts` 设为 `false`。工作区已是 git 仓库且 `core.hooksPath` 为空时启用共享钩子（否则只提示手动 `hooks install`），最后跑一次自检。**不要手抄模板**——手抄会漏掉钩子、带上 `__pycache__`，且 `sed -i ''` 只在 macOS 可用。

项目内不生成 `AGENTS.md`：导航只放工作区根一份，两处各留一份必然漂移。

## 二、文献库（`literature-manager` 是必备技能）

这一节不能跳过：写 `references.bib` 和文献笔记的就是这个技能，缺了 `check` 会报 error。

**不用 Zotero 也要走完**——把 `[zotero]` 留空并在注释里写明「本项目不走 Zotero，bib 手工维护」，
这样 `check` 只会提示「文献库未接」，而不是当它不存在。

配 Zotero 的话，列出已有集合 → 确认选哪个 → 把 Key 与名称填入 `.papergate_config`：

```ini
[zotero]
collection_key = <选中的 Key>
collection_name = <选中的集合名>
```

然后按技能说明同步 `.bib`。

## 三、项目类型（`.papergate_config` 的 `[project]`）

```ini
[project]
has_data = true       # false 时跳过表格数据源、数据闭环等检查
has_scripts = true    # false 时跳过脚本命名与产出登记等检查
primary_language = en # en（默认）| zh

[document]
kind = journal        # journal（默认）| dissertation（学位论文，按培养单位档位判引用与字数）
```

## 四、把已有项目搬进来

前置：工作区已具备 PaperGate 结构（根 `AGENTS.md` + `papergate/`）。按以下顺序做，**不要在原结构上修补**：

1. **建骨架**：按上面的脚手架步骤走全（模板复制 + 项目名替换 + git 集成 + 钩子 + 首次自检，一步不少）。
2. **配置文献库**：把 Zotero 集合 Key 填入 `.papergate_config`。
3. **移入原始数据**：只移 `data/` 下的原始数据（CSV/JSON），不要移中间产物。
4. **移入脚本**：逐个确认能跑通；硬编码路径改为 `from config import XXX_DIR`；每个脚本加 docstring（格式见 `standards/writing/data-flow.md` 的分析脚本工程约定）。
5. **重跑管线**：按顺序跑全部脚本，确认输出正确。
6. **移入正文**：`write/paper.md`。`write/references.bib` 不随文件搬移——迁移后由 `papergate.py lit zotero pull` 从 Zotero 线上库重新拉取并入库（bib 唯一更新路径，见 `standards/writing/citation-standards.md` 的 `.bib` 单向同步一节）。
7. **移入文献**：`references/notes/` 与 `references/pdfs/`。
8. **提交与验证**：首次 commit 用 `[<应用标识>] 写作/新增：项目标准化迁移`，再跑 `python3 ../papergate/papergate.py check` 确认 0 error。

## 五、不变量

- `papergate/` 与工作区根 `AGENTS.md` 是共享资源，不复制进项目目录。
- 先写研究方案（`write/research-plan.md`），再动正文。
- 改旧脚本不如按新标准重写，成本可能更低。
