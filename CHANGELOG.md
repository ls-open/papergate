# 更新记录

## 1.2.0 — 2026-11-30

### 文档与架构精简

- **AGENTS 模板 192 → 75 行**：保留五条红线；命令表只留 5 条常用命令，其余指向 `--help`；投稿/修订标签规则移入 `standards/submission/submission.md §一`，框架发布标签移入 `CONTRIBUTING.md`
- **`system.md` 重组**：收敛为「是什么、放哪里」（文件归属、检查状态、技能与配置），删除学术严重性轴；写明与 `philosophy.md`、`ARCHITECTURE.md` 的分工
- **拆除 `lib_common` 聚合层**：调用方直接导入 `lib_text` / `lib_bib` / `lib_notes` / `lib_config`；稿件路径解析与 `.env` 加载归入 `lib_config`，输入指纹归入 `lib_notes`，删除 238 行中转层
- **清理历史演进叙述**：检查与生命周期工具统一描述现状，历史交给 git 与 CHANGELOG

### 检查与清理

- **元检查精简**：移除 `system_md_consistency`、`standards_code_refs` 两个告警级哨兵（框架自检 12 → 10 项）；保留有真实踩坑记录的 CLAIMS / AGENTS 同源 / 签名契约等锁
- **迁移期残留收尾**：删除 `submission_manuscript.md` 旧副本守卫与 manifest 的 `frozen/recorded` 字段清理；`lib_lifecycle` 的 CJK 正则改为从 `lib_text` 导入（单一来源）

### 架构与模块化

- **框架自检与生命周期拆解**：框架自身校验拆入 `tools/check_framework.py`，阶段状态机与修订判据拆入 `tools/lib_lifecycle.py`（`lib_config.py` 不再重导出生命周期符号，核心一律直接从 `lib_lifecycle` 导入）
- **配置解析与正文读取收敛**：统一 `_read_config_parser` 入口，`ProjectContext.read_paper()` / `read_paper(ctx)` 缓存减少多检查重复 IO
- **独立仓钩子适配**：`tools/git-hooks/pre-commit` 与 `pre-push` 适配框架独立仓库与工作区仓库两种路径

### 精简与去耦

- **去除 `review/` 预建契约**：删除 `template/review/.gitkeep`，`review` 不再在新建项目时预建或纳入目录强制契约；`check_top_dirs` 对齐 `has_data` / `has_scripts` 开关
- **`new --no-data`**：支持创建纯写作/理论项目（跳过 `data/` / `processed/` / `scripts/` 并关闭对应数据检查）
- **精简 `note` 与移除孤儿 `gist` 机制**：移除 `note --at/--abstract/--list/--search` 旧低层参数模式及无消费方的笔记节摘要（`gist`）解析与统计逻辑
- **学科范式与私有技能引用解耦**：`academic-design.md` 移入 `examples/` 作为实证社科领域参考范例；清理公开标准与模板中对私有技能的直接引用
- **精简核心底座并下沉可插拔技能（社会科学定位）**：
  - 将偏流程/阈值类的审查与返修/投稿辅助能力（`revision` / `diff`、引用体量与重复检测、标题/关键词包裹、标签与留痕归档、脚本结构与图命名/DPI 等）从核心底座移出，并扩充 `tools/skill_api.py` 稳定接口供可插拔技能接入
  - 统一简化文献笔记为单一演进模型，清理 `note_type` / `generated_by` / `source_kind` 双分支判断、YAML 双引号洁癖及 `source` 启发式匹配等历史包袱
  - 解耦 `lib_lifecycle.py` 中对 `review/` 的硬编码推断：核心不再推断「审查期」，也不设 `review` 检查阶段；审查由技能自行调度（本仓审查技能改用 `audit-checks` 命令）；`review/` 仅作为技能产物目录约定，`status` / `compare` 不再读取
  - 精简 `standards/` 文档体量并消除全部过期 `check_*` 引用告警，同步更新 `AGENTS.md`、`skills/README.md` 与 `ARCHITECTURE.md`

### 导出技能

- **适配 md-to-word 4.0**：版本约束由 `>=3.5.0,<4` 改为 `>=4.0.0,<5`，引擎下限提升到 4.0；移除 4.0 已删除的 `--keep-pages`；接入 `--validate-only` 与 `--blind-review`；成功时打印实际使用的格式来源；`warnings` 与普通信息分开标注；投稿期自检新增引擎版本判定，旧版本在 `check` 阶段即报错，不再拖到导出时才失败

### 修复与文档对齐

- **入口与标准文档收口**：`AGENTS.md` 删除项目分类的社科表述，压缩技能产物与命令表；`system.md` 修正文件分类计数与技能清单指针；`philosophy.md` 补「审查不进阶段状态机」「学科范式不进核心标准」两条边界
- **配置归属**：`manifest.yaml` 新增 `config:`，技能可声明消费的 `.papergate_config` 扩展段；未安装消费技能时 `check` 明说「设置不会生效」；移除无消费者的 `[note_coverage]`
- **原始数据存档升级**：`raw_data_archive` 写作期 warning、投稿期 error——不可复现的原始数据不能过投稿门禁
- **文档哨兵**：新增 `agents_command_refs`，校验 `AGENTS.md` 里的 `papergate.py <cmd>` 与 `--stage <x>` 引用真实存在
- 对齐隐藏目录过滤、`check --list` 修订期分组展示、审查门禁警告透传、内建命令表同步
- 修正 `note-guide.md`、`project-setup.md`、`CLAIMS.md`、`tests/fixtures/README.md`、`CONTRIBUTING.md`、`md-to-word-academic/SKILL.md` 中的过时描述
- 为 `examples/demo-paper` 的 15 篇示例笔记补齐 `## 摘录`，实现写作与引用检查 0 error / 0 warning
- 消除 `lib_config` ↔ `lib_lifecycle` 循环导入：删除兼容重导出，依赖保持单向（`lib_lifecycle` → `lib_config`）
- 阶段中文名单一来源：`check_report` 与 `status` 统一从 `STAGE_KEY_MAP` 取阶段名，不再各自维护映射表
- **核心不再特判审查**：删除 `review` 检查阶段、`review_capability` 伪检查项、投稿期自动附带 review 检查、`status` 的审查技能字段与提示；审查什么时候跑、跑哪些，全部由技能决定，审查准入门禁也移入技能流程
- `paper_title_hierarchy` 直接挂 `writing` + `submission`
- `cmd_compare` 的契约目录探测遵守 `has_data` / `has_scripts`，纯写作项目不再被报「缺失 data/processed/scripts」
- `ProjectContext` 移除 `sessions_dir` 字段（技能自行从 `review_dir` 推导自己的子路径，核心不再持有技能目录结构）
- **生命周期阶段与检查域分开定义**：生命周期阶段是 `prepare/writing/submission/revision`；`prepare` 只用于状态判定，没有检查项。检查域先收敛为 `basic/writing/citation/submission/revision`，随后移除 `citation`（见下条）
- **恢复简洁的管线过期检查**：`results_manifest` 重新作为核心检查（写作期 warning / 投稿期 error），复用 `lib_manifest` 原语，只判「有脚本无登记 / 登记产出缺失 / 依赖已变更」
- **兼容通用技能**：只有 `SKILL.md`（无 `manifest.yaml`）的标准技能可直接被发现和使用，不接入框架命令/检查，也不要求改造
- **移除 `citation` 检查域**：引用/笔记类检查全部挂在 `writing`，`citation` 从未对应生命周期，`--stage citation` 只是重复入口；检查域收敛为 `basic/writing/submission/revision`
- **技能命令/检查重名可见**：`skills` 输出与 `--json` 增加冲突列表（先加载者生效），不再静默吞掉后者的声明
- **收敛单一真源**：删除 `CHECK_STAGES` 兼容别名（统一 `CHECK_DOMAINS`）；`check --list` 分组顺序与阶段名从 `CHECK_DOMAINS` / `STAGE_KEY_MAP` 派生；生命周期阶段清单与配置声明阶段名同样从 `STAGE_KEY_MAP` 派生，不再手写第二份
- **`check_citation/` 更名 `check_references/`**：原包名沿用一个已删除的检查域，现按检查对象命名；引用类检查仍挂 `writing`
- **测试标记对齐**：`stage_citation` / `stage_review` 更名为 `stage_references` / `stage_status`；标准与文档中残留的 `--stage citation` 示例改为 `--stage writing`
- **PDF 提取口径**：默认用 PyMuPDF 2.1 版面感知文本层保证正文与表格结构；公式/图片内文字只报页码、需要时直读；印刷页码写入页标记并由 `note locate` 返回；不做自动多模型路由
- **笔记边界节改为「适用边界」**：只写文献自身的适用范围与不支撑什么，不绑定正文位置、章节或假设；旧名「不该用来支撑」仍识别
- **笔记全文截断修复**：分节只认四个已知节名，`## 全文` 里粘贴的 PDF `#`/`###` 标题不再截断全文；`note audit` 不再把可选的「无摘录/无全文」当问题
- **页码坐标统一**：`note full --page` 同时接受印刷页与物理页，输出标注两者；`note locate` 归一化补 NFKC（全角 Ｋａｎｏ ≡ 半角 Kano）

## 1.1.0 — 2026-11-23

### 单源稿与投稿包（破坏性变更）

- **`write/paper.md` 是唯一内容源**：源稿允许 `%%` 注释/样式行（导出时剥离，字数不统计）；
  删除「投稿副本」与 `submission_manuscript.md` 兼容分支——同一份内容不再有两个真相源
- **投稿包上移到项目根 `export/<目标>/`**：导出产物、格式要求、生成日志与返修轮次
  `R<n>/` 同处一包；多包并存用 `[submission] active` 指定当前目标
- **投稿期检查改单源口径**：当前包解析 + 产物必须晚于 `write/paper.md` 与格式要求；
  新鲜度按 git 提交顺序优先、mtime 兜底
- **包就绪单一判据**：`status` 与投稿检查共用 `package_has_deliverable`；包内暂无
  docx 时记「无法判定」，不再出现「status 说未完成、check 全绿」
- **阶段判定跟随配置**：`detect_status` 读 `[project] write_dir`，不再硬编码 `write/`

### 模块与工具

- CLI 按命令域拆出 `cmd_*`；`lib_common` 拆为 `lib_text` / `lib_bib` / `lib_notes`
  （聚合成统一入口）；`check_citation` 拆包；manifest 写入收口 `lib_manifest`
- 新增 `compare`（项目骨架差异）、分节篇幅占比与源稿引用形态诊断、引文定位与声明件判据
- `note list/show/find/full/audit/locate` 取代 `note-sec`，按页码/上下文窗口取全文
- 符号卫生：`paper_polish` 收窄为 `paper_symbols`；模型标记/全角字母/图形 emoji 阻塞，
  装饰符号（✓ ★ ⚠）与排版笔误提示，标点密度对照文献库中文全文给 info
- 字数统计剥离 `%%` 样式行；删除 `check_ledger`、`lib_docx_theme` 及对应测试
- 审查标准移出核心，协议随外部审查技能；`check --stage review` 只保留目录命名检查
- **检查结果语义对齐**：`ok` 只表示「不阻塞」，warning 记通过；无 error/skipped/
  unverifiable 的未通过视为缺陷，新增不变量测试防止静默失败

### 修订、笔记与技能

- **修订期工程支撑**：`papergate.py revision new R1` 在 `export/<目标>/R<n>/` 下生成
  `revision.json`（`round` / `journal` / `base_tag` 等字段）与回复信骨架；只补缺失文件、
  不覆盖已有内容
- **回复信进度判定**：按**槽位填没填**判（占位清空 + 至少一条 `### ` 逐条小节），
  空骨架不会被当成「回复信已写」；当前轮次取轮次号最大者
- **`revision_dirs` 检查**：核对回复信、期刊来信原件、占位替换、`revision.json` 轮次与
  目录名一致、投稿版 tag 可解析。只核确定性事实，不判回复质量
- **增量复审**：`submission.md §三` 给出以投稿版 tag 为 since 的口径与「意见类型→受影响
  模块」映射；审查技能 `review.md` 增加「修订期增量复审」节（按模块算覆盖，`round.json`
  只写本轮真重审的模块）
- **导出适配层与引擎对齐**：旗子原样透传（`-f`、`--base-template`、`--preset`、`--lang`、
  `--keep-until` 等），引擎下限 **3.5.0**；`SKILL.md` 只讲论文侧多出来的两件事，其余指向
  引擎文档
- **修订期是独立阶段键**：`revision` 与 `writing` 分开，写作/引用检查由
  `check_shared.STAGE_INHERITS` 显式继承，修订专属检查另行声明；`status` 建议
  `--stage revision`
- **期刊来信固定主干名**：`journal_letter.<扩展名>`（pdf/eml/msg/docx/md…）。未按此命名时
  报「命名不规范」，不猜文件名
- **审查门禁保留逐项修复指令**：沿用检查自带的结构化 `action`（改哪个文件、怎么改），
  无 `action` 的才给兜底
- **阶段提示显示阶段名**（如「修订期」），不露出内部键

- **文献笔记改「证据卡」**：只留六块骨架（研究问题／方法／关键发现／边界／摘录／不该用来
  支撑）与**带位置的摘录**，方法细节回 PDF 读。frontmatter 新增 `source_kind`
  （pdf｜abstract｜web），同时决定摘录位置写法（`p.12`｜`abstract`｜URL）与证据等级
- **五项转录保真度检查退役**：`note_structure` / `note_gist` / `note_heading_gaps` /
  `note_table_gaps` / `note_word_preservation` 不再运行
- **`evidence_card` 检查**：六块齐不齐、每条摘录有没有位置与原文、被正文引用的文献至少
  一条实引原文；报覆盖率不逐篇刷屏，旧格式笔记计入「未转换」
- **证据等级**：`determine_evidence_level` 按 `source_kind` 定级，pdf/web 一手，abstract
  二手；`concept_note` 为 **partial**（AI 概括不等于原文）
- **`refresh-words` 命令与 `source_words` 要求退役**（保留率检查已无消费方）
- **测试与发布产物隔离**：`PAPERGATE_SKILLS_DIR` 可覆盖框架技能目录，测试默认指向空目录，
  本机私有技能不干扰「未装技能」类断言
- **`dist.py` 容忍「已跟踪但工作树已删」的文件**（删了还没提交时不崩）

- **技能可贡献检查项**：`manifest.yaml` 新增 `checks:`（注册名 / 入口 / 函数 / 阶段），
  合并后与核心检查项同等对待——同阶段筛选、同 JSON、同 action_items，`check --list` 一并列出；
  与核心检查项重名一律拒绝
- **技能可补充阶段子状态**：`manifest.yaml` 新增 `status:`，核心只判粗阶段，
  「第几轮、完成到哪」由能力自报；`stage` 不允许技能改写
- 技能命令转发带上 `PYTHONPATH`，技能脚本才 import 得到 `skill_api`
- 技能加载失败（入口缺失 / 模块导不进 / 函数名写错 / 检查项缺 `stage`）逐条报出，
  不再静默降级为「未启用」——装坏比没装更危险
- **技能分档**：`literature-manager` / `md-to-word-academic` 由核心声明为**必备**
  （`REQUIRED_SKILLS`）——核心检查无条件读它们的产物，缺了报 error 而不是「未启用」；
  审查、检索仍是可选。新检查项 `required_skills`
- **`writes` 有了约束**：声明的路径必须落在产物区内
  （`write/` `export/` `references/` `results/` `review/` `tmp/`），越界即加载失败。
  技能不能自行开辟产物区——产物位置由目录契约定义，技能只是生产者
- 新增 `framework/philosophy.md`：设计哲学与「有意不做」的红线，作为改框架时的单一理由来源
- README 精简：去掉会过时的计数（检查项数、测试数、示例输出），改为给出可自查的命令

## 1.0.0 — 首次公开发布

- 核心框架：项目骨架、稿件契约、阶段状态机、导出适配层
- 检查项覆盖基础、写作、引用、投稿各阶段（权威清单以 `check --list` 为准）
- **准备期**：正文一字未写的项目只跑基础检查，内容类检查显示不运行，避免新建项目一上来就满屏红叉；写了第一个字即回到写作期
- **配置校验**：`.papergate_config` 里的未知配置段与未知字段会被报出来，拼错的键给出正确写法，避免「写了却不生效」
- 修正 `[citation] overuse_max`：文档与提示文案一直让用户配它，代码此前并未读取，现已生效
- 技能可插拔：技能放在文件夹里，不装进 Agent 的技能目录；没装的能力显示「未启用」，不产出假的通过
- 示例项目 `examples/demo-paper` 写作期检查 0 error
- 测试随仓库演进，CI 覆盖 Python 3.11 / 3.13
