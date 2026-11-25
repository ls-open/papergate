# 投稿流程规范

> 适用范围：创建投稿包、单源 Word 导出、多期刊管理、审稿修订与换刊重投
> 前置条件：`write/paper.md` 已完成（若安装了独立审查技能，建议先完成其审查闭环）

---

## 〇、需要用户决策的时刻

| 时机 | 要用户决定什么 | AI 先备好 |
|:-----|:---------------|:----------|
| 准备投稿 | 前置检查不通过时是否仍继续导出 | 工作区自检结果、目标期刊要求摘要 |
| 生成投稿包 | 实质性改写正文；声明项内容（资助、CRediT、利益冲突等）；投稿信（Cover Letter） | 目标刊格式规范（`export/<目标>/submission_requirements.md`）与声明项草案 |
| 投稿打标签前 | 是否确认打 tag、目标期刊名称 | `export/<目标>/` 下交付件完整，字数/CSL/结构核对结论 |
| 收到审稿意见 / 被拒后 | 修订策略（是否重跑分析）；被拒后改投目标刊 | 意见归类摘要、新旧目标格式差异 |

---

## 一、单源架构与多期刊管理

`write/paper.md` 是**唯一内容源**，直接导出为目标投稿包内的 `.docx`（禁止在投稿包内另存 `submission_manuscript.md` 副本）。源稿内允许保留 `%%` 样式行（导出排版指令）与 `<!-- -->` 注释（导出时剔除）。

```
main                                      ← 单一分支：源稿与各期刊投稿包并存
  ├── write/paper.md                      ← 唯一内容源（含 %% 样式行、csl: 与注释）
  └── export/<目标>/                      ← 目标投稿包（.docx/.pdf + 题页 + 格式要求 + 留痕）
      └── R<n>/                           ← （可选）返修轮次目录（回复信、来信原件等）
  tag: <项目名>-v<主版本>.<次版本>-<目标>-<动作>
```

**管理规则**：
1. **多包共存**：`export/` 下可保留多个目标包，通过 `.papergate_config` 的 `[submission] active = <目标>` 指定当前活跃包（仅有一个包时自动识别）。
2. **标签约定**：标签格式统一为 `<项目名>-v<主版本>.<次版本>-<目标>-submitted`（修订为 `-revised-R<n>`）；每个新目标独立从 `v1.0` 起算（详见 `AGENTS.md §四`）。

---

## 二、投稿包导出与核心自检

导出技术命令由必备技能 `md-to-word-academic` 提供（`papergate.py export <稿件.md> -f <格式要求.txt> -o export/<目标>/<输出>.docx --pdf`）；具体排版与 `%%` 样式语法以 `md-to-word --guide` 为准。

**主要自动核对项（`papergate.py check --stage submission`；完整清单以 `check --list` 为准）**：

| 检查项 | 核对内容 |
|:-------|:---------|
| `submission_manuscript` | `export/` 无根目录散落文件、能解析出唯一当前包、`write/paper.md` 存在、无遗留 `submission_manuscript.md` 副本，交付 `.docx` 存在，并提醒核对声明件 |
| `export_freshness` | 当前包内 `.docx` 必须晚于 `write/paper.md`（或同名 `.md`）与唯一格式 `.txt`（投稿期过期则阻塞） |
| `csl_path` | `write/paper.md` 挂载的 `csl:` 路径（绝对路径或相对 `write/`）真实存在 |
| `figure_exists` / `figure_references` / `table_refs` | 图不丢失、图表引用与题注闭环（语义见 `standards/writing/data-flow.md`） |

> **渲染人工抽查（必做）**：导出 `--pdf` 后，务必人工抽查首页信息、宽表换行与分页、公式编号、参考文献排版，并记录要点于 `export/<目标>/generation_log.md`；需要盲审脱敏时，作者/致谢/资助信息独立放入 `title_page.md` → `Title_Page.docx`，主稿中保持中性自引。

---

## 三、同一期刊修订与换刊重投

1. **同一期刊 Revise & Resubmit**：
   - 在 `main` 上修改 `write/paper.md`（涉及数据重分析时先更新 `scripts/` 与 `results/`，再同步正文与 `table_map.json`）；
   - 按上文导出步骤重新生成 `export/<目标>/` 中的 `.docx`；
   - 在 `export/<目标>/R<轮次>/` 中保存期刊来信与逐条回复信（确保客观修改均能核实到实际文件或结果产物，仅做已有内容澄清时标明原文位置）；
   - 定稿提交后打修订标签 `<项目名>-v<主版本>.<次版本>-<目标>-revised-R<轮次>`。
   > 若工作区安装了返修或投稿辅助技能，可使用其提供的轮次脚手架、Word 差异对比、标签及留痕自动化检查（执行 `papergate.py skills` 查看已安装能力）。
2. **被拒后改投新期刊**：
   - 保留原目标包作为存档，新建 `export/<新目标>/`，在 `.papergate_config` 切换 `[submission] active`；
   - 更新 `write/paper.md` 的 `csl:` 与结构/字数适配，按上文导出步骤验证；
   - 新目标首次投稿标签重新从 `v1.0` 起算。
