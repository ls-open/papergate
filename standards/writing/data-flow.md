# 数据流与图表产出规范

> 适用范围：实证与数据分析项目（纯写作/理论项目在 `.papergate_config` 设 `has_data = false`、`has_scripts = false` 后跳过本规范中的数据与脚本检查）

---

## 一、整体数据流

```
data/ → processed/ → scripts/ 分析 → results/ (CSV/JSON/TXT/图表) → write/paper.md
                                      ↕
                               results/figures/ (论文用图)
```

- `data/` 只读不改，清洗结果写入 `processed/`
- 管线输出写入 `results/`（图存 `results/figures/`）
- `write/paper.md` 中的图和表数据来源对应 `results/` 下的产出

### 原始数据存档（`raw_data_archive` 自动检查）

原始数据是唯一不可再生的事实。`raw_data_archive`（写作期 warning、投稿期 error）只核一条不变式——**`data/` 内容已纳入版本控制且无未提交改动**：

| 情形 | 处理 |
|:--|:--|
| `data/` 无业务文件 | 提醒补齐原始数据（纯写作项目设 `has_data = false`） |
| 有文件但被 `.gitignore` 排除或未 `git add` | 必须追踪入库（否则重跑或覆盖后无法追溯） |
| 已跟踪但有未提交改动 | 先确认再提交，避免改写前版本丢失 |

重新采集是显式决策：更新 `data/` 并提交后，再重跑下游脚本与核对正文数字。

写作期数据还在变，只提示；投稿期它和格式门禁同级——原始数据没入库，投出去的结论就无法复现。

---

## 二、分析脚本工程约定（推荐实践）

> 以下为保证可复现性的推荐工程结构（非核心强制门禁；由 AI 与研究者按项目复杂度灵活采用）。

1. **脚本命名与入口**：
   - `scripts/config.py` / `scripts/config.R`：集中管理路径常量，推荐在入口处锁定 `LC_COLLATE`；
   - 按角色前缀组织脚本：`collect_`（采集）、`clean_`（清洗）、`feature_`（特征）、`model_`（建模）、`analyze_`（主分析）、`robust_`（稳健性）、`figure_`（绘图）；
   - R 脚本避免 `getwd()`，建议通过向上定位 `.papergate_config` 推导项目根路径。
2. **产出登记与留档（`results/manifest.json` + `papergate.py record`）**：
   - 脚本结尾可调用 `scripts/pipe_meta.py` 的 `finalize_manifest()` 登记输出与输入依赖，供 `papergate.py status` 与 `check` 的 `results_manifest` 识别陈旧产出；
   - 当论文数值定稿或仅修改了脚本注释/排版导致 `status` 提示陈旧时，运行 `papergate.py record [--all | <产物路径>]` 将依赖指纹对齐到当前版本，消除虚警。

---

## 三、图表产出与引用契约

### 3.1 图（`figure_exists` + `figure_references` 自动检查）

- 论文用图推荐输出至 `results/figures/`，优先使用无损位图（`.png`，建议 300 DPI）或矢量图（`.pdf`），文件名采用语义描述名（避免绑定正文章节序号）。
- **核心自动化校验**：
  - **`figure_exists`（始终 critical）**：`write/paper.md` 中所有本地图片路径 `![alt](path)` 必须真实存在，防止图丢失。
  - **`figure_references`**（写作期 warning，投稿期升为 error）：正文图引用与图题注（`**图 N.**` / `**Figure N.**` / 图片 `alt`）双向闭环、编号连续有序、同小节引用。

### 3.2 表与数据源映射（`table_data_closure` + `table_refs` 自动检查）

- `write/paper.md` 的表格数字应来自 `results/*.csv` / `*.json` / `*.txt`。
- **`results/table_map.json`**：显式声明「表格编号 → 数据文件」，例如：
  ```json
  {
    "1": "descriptive_stats.csv",
    "2": ["regression_results.json", "robustness_check.csv"],
    "3": null
  }
  ```
  无数据源的概念/理论表写 `null`（或 `"none"` / `[]`）免检。
- **核心自动化校验**：
  - **`table_data_closure`**：核对每张正文表已在 `table_map.json` 声明且对应结果文件存在。
  - **`table_refs`（投稿期硬门禁）**：核对正文表格引用与 `**Table N.**` / `**表 N.**` 题注双向闭环、顺序连续及同小节引用。

---

## 四、入库边界（Git 放什么）

**原则：Git 只保留两类物证——不可再生的原始事实（`data/`），以及论文对外声称的成果（`write/`、`export/`、被正文引用的图表与表源、`results/manifest.json`）。**
可由脚本重新生成的中间数据与模型权重（`processed/`、`results/diagnostics/`、`results/models/`、`references/pdfs/`、`tmp/`）统一由 `.gitignore` 排除。
