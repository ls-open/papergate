---
name: literature-manager
description: "Academic literature management: Zotero sync, bibliography (.bib) maintenance, OpenAlex metadata lookup (title/year/DOI/citations/OA status), unused/orphan cleanup, and multi-modal PDF-to-Markdown note extraction (pdf2text text layer + AI direct PDF reading for figures, formulas and abnormal pages). Use when user asks to manage literature, sync Zotero, Zotero同步, 查文献, 查DOI, 查被引, OpenAlex, 清理未引用, 孤儿PDF, prune, 文献笔记, PDF转笔记, 提取PDF, 导入PDF, 删除文献, or organize .bib references."
compatibility: "全平台（无 macOS 专属依赖）。Zotero 同步与 OpenAlex 查询的凭据放在用户级配置（模板见 .env.example），不必放进技能目录。"
---

# Literature Manager（文献管理技能）

Zotero 线上文献库为单一事实源（SSOT），`.bib` 为 Git 跟踪的编译产物。所有文献的采集、增删均在 Zotero 中操作，通过 `papergate.py lit zotero pull` 单向同步到项目。

> **统一入口**：`python3 ../papergate/papergate.py lit` (或 `literature`)
> **前置依赖**：Zotero 读写需要凭据。推荐放到用户级配置（不跟技能目录走）：
> `mkdir -p ~/.config/papergate && cp .env.example ~/.config/papergate/literature-manager.env`，填入
> `ZOTERO_API_KEY` / `ZOTERO_USER_ID`。`ZOTERO_STORAGE_DIR` 可选，指定 Zotero 本地 storage 目录
> （`import-pdf` 用；缺省 `~/Zotero/storage`）。
> 也可用 `PAPERGATE_LITERATURE_ENV` 显式指定 env 文件路径；技能目录下的旧 `.env` 仍兼容，
> 但凭据属于用户级配置，建议迁到 `~/.config/papergate/literature-manager.env`。
> 没配时请求会被 Zotero 拒绝（HTTP 403），而报错本身不会指出是缺凭证。

---

## 〇、 人机分工（先读）

- **用户负责添加文献**：在 Zotero 客户端 / 浏览器 Connector 完成入库。AI 不代加文献，也**不做「从 OpenAlex 自动导入 Zotero」**——OpenAlex 只用于查证与补元数据。
- **AI 负责其余操作**：查找与核验（`openalex`）、清理（`prune` 未引用/孤儿）、按 citekey 移出或加入集合（`collections add/remove --citekey`）、更新元数据（`zotero update`）、同步 bib（`pull`）、维护笔记与 PDF。
- **citekey 是主键**：`prune` / `collections` 的输出以 citekey 开头，item key 只作辅助显示（AI 手里通常只有 citekey）。
- **破坏性操作默认预览**：`prune` 必须显式 `--apply`，`collections remove` 必须显式 `--yes`；预览会列全将受影响的条目与文件。

---

## 工具使用规范：优先使用内置提取管线
文献笔记提取与生成时，走内置的 `pdf2text.py` 版面感知文本层（PyMuPDF 2.1：阅读顺序、标题、表格、页码）+ AI 直读 PDF 这两条路，并遵守同目录 `note-guide.md` 的精修规范。

**提取口径**：默认提取正文与表格（表格结构可能拆行，关键表对照 PDF 核）；公式/图片内文字只报页码，需要时直读那一页。
脚本点名「正文/表格可疑页」时逐页核对，其余页不重复读；兜底是 AI 直读 PDF。

---

## 一、 Zotero 线上管理与同步

### 1. 同步到本地
```bash
# 项目目录内直接拉取（自动读取 .papergate_config 绑定的集合，单向同步覆盖本地 .bib）
python3 ../papergate/papergate.py lit zotero pull
```
> pull 会把 Zotero **item key** 作为 BibTeX `key` 字段写进每条 bib
> （`key = {ABCD1234},`），后续按 citekey 加/移出集合、prune 都可零搜索定位。
> 幂等：重复 pull 只更新同值；标题/DOI 配对不上的条目**跳过不写**，不猜。

### 2. 删除文献
```bash
# 按 bib citekey 删除（推荐：经集合本地比对定位，最贴合工作流）
python3 ../papergate/papergate.py lit zotero delete --citekey <citekey>
# 按 Zotero Item Key 删除（key 从 search 或 info 获取）
python3 ../papergate/papergate.py lit zotero delete --key <KEY>
# 按 DOI 删除
python3 ../papergate/papergate.py lit zotero delete --doi <DOI>
# 需要交互确认时加 --interactive（-I）
python3 ../papergate/papergate.py lit zotero delete --key <KEY> --interactive
# 永久删除（不可恢复）：缺省只移入回收站，确认无误后才加 --purge
python3 ../papergate/papergate.py lit zotero delete --key <KEY> --purge
```
> 删除默认跳过确认，直接执行；加 `--interactive`（`-I`）时弹出确认提示。
> ⚠ **`delete` 是整库级操作**——删的是条目本身，**它在所有集合的归属同时消失**，
> 而本工作区多个论文项目**共用一个 Zotero 库**。**只想把某篇移出本项目集合，用
> `collections remove`，不要用 `delete`**；执行前先确认该条目不再被任何项目需要。
> ⚠ **`delete` 之后本地笔记/PDF 默认保留**（只提示不删）：线上条目缺省只是移入
> 回收站、可恢复（`--purge` 才是永久删除），本地文件删掉没有这层兜底。
> 确认不再需要时，加 `--clean-local` 才会连带删除
> `references/notes/<citekey>.md` 与 `references/pdfs/<citekey>.pdf`。
> 命名约定：面向用户的接口统一用 `citekey`；`citationKey` 仅指 Zotero 7 官方 API 字段。
> citekey/DOI 定位走项目集合本地比对，不依赖搜索 API 对这些字段的全文索引；
> 删除后需 `pull` 同步本地 bib。

### 3. 添加文献（人机协作）
- **AI 负责前置查重与给入口**：运行 `papergate.py lit zotero search --query "<关键词>"` 确认未收录后，提供 DOI/官方链接；
- **用户负责一键入库**：用户在浏览器中点击 Zotero Connector 技能添加；
- **AI 负责后置拉取与核对**：用户添加后运行 `pull`，核对元数据与 citekey。

### 4. 从 Zotero Storage 导入 PDF

**先查库，再谈别处。** 需要某篇的 PDF 时，第一反应不是去网上找，而是问本地库要：

```bash
# 单篇：按 citekey 精确定位（推荐；顺带回答「这篇我们有没有 PDF」）
python3 ../papergate/papergate.py lit zotero import-pdf --citekey <citekey>
# 批量：把当前项目 bib 关联的 PDF 全部导入
python3 ../papergate/papergate.py lit zotero import-pdf
```

归属走 **Zotero 本地库**（`storage/<附件key>/` + `itemAttachments`），不靠文件名：
连接器会自动重命名，手动导入则常保留下载时的原名，文件名不能当主键。
库读不到时直接报错，不退回文件名猜测。

**导入后看核对结果**：成功行会带 `内容核对一致` / `内容无法核对（无文本层，需人工确认）`；
不一致会直接跳过——归属对不代表条目下挂的就是对的 PDF，这一行要看见。

---

## 二、 写文献笔记的标准流程

**一条命令先拿到全文**（查库 → 提取 → 写入 → 自检）：

```bash
python3 ../papergate/papergate.py lit note-build <citekey>
```

笔记不存在就新建，有笔记就补 `## 全文`；已有机器生成的全文默认不动（`--force` 刷新），
手工写过全文的拒绝覆盖。全文按 PDF 页序原样落地，页标记为 `<!-- Page N -->`
（有刊印页标签时括注），不改标题、不删页眉、不猜页码。

**其余各节按需补**（见 [`note-guide.md`](./note-guide.md) §一）：摘要够支撑就
不建摘录；要引具体原文时，再读那几页并写 `## 摘录`：

| # | 步骤 | 做什么 |
|:--:|:--|:--|
| 1 | **读那几页** | 要引的信息在哪页就 `note full <citekey> --page p.N` 取哪页；**不要通读全文再复述** |
| 2 | **落摘录** | `## 摘录` 下每条写「位置 + `>` 逐字原文」，源侧命题/边界可选（`note-guide.md` §三） |
| 3 | **摘录回证** | 每条 `p.N` 摘录回原文做归一化子串比对（`note-guide.md` §三）。**对不上就查清**：改写过，还是页码记错 |

> ⚠ **回证不是可选项。** 摘录只靠自觉就只是一份抄写，核过才算证据。
> 全文由机器生成，**不要手改**——改了就不再自动刷新；需要更细的内容用摘录表达。

### 直读 PDF 规范（必读）

- **必须带 `pages` 参数**，不带会直接返回 `[Unsupported Document]`。单页 `pages: "3"`，连续页 `pages: "3-5"`；
- **PDF 超过 10 页时 `pages` 为必填**；
- **单次最多 20 页**，整本请按 20 页一批分批读取；
- 文本层异常（稀疏/乱码，`pdf2text` 会告警）、公式/图片内文字（提取结果是占位块，脚本会提示处数）、复杂表格，一律直接读该页，**无需任何本地预处理**。

### 没有 PDF 时

只有摘要就把摘录位置写成 `abstract`（判定按**二手**）；网页写 URL。
没有可回查原文时就只写 `## 要点`，不冒充原文证据。

---

## 三、 OpenAlex 外部元数据检索（补充来源）

OpenAlex 是**查元数据与年份**的外部补充来源，不替代 Zotero/CNKI：

| 能做什么 | 不能做什么 |
|:---|:---|
| 按关键词查英文文献、核对标题/作者/年份/期刊/卷期页 | **不是文献事实源**——结果不自动进 `.bib`，引用前必须经 Zotero 入库并核验原文 |
| 按 DOI 或 Work ID 查单篇元数据、被引数、OA 状态 | **不提供全文**；`PDF` 只是开放获取副本链接，可能失效或需机构权限 |
| 补全 DOI、确认英文文献是否存在 | 中文文献覆盖弱（大量中文期刊元数据缺失），中文检索请用 CNKI/Zotero |
| 看摘要（OpenAlex `abstract_inverted_index` 已还原） | 摘要可能缺失（输出「OpenAlex 未提供」），缺失不等于没有摘要 |

```bash
# 关键词检索（默认 10 条；--year 支持 2023 / 2020-2026 / 2020- / -2026）
python3 ../papergate/papergate.py lit openalex search "reproducibility data sharing" --max 5 --year 2020-2026
# 只看开放获取
python3 ../papergate/papergate.py lit openalex search "platform rating" --oa
# 按 DOI / OpenAlex Work ID 查单篇
python3 ../papergate/papergate.py lit openalex work 10.1234/abc
python3 ../papergate/papergate.py lit openalex work W2741809807
# 机器读取
python3 ../papergate/papergate.py lit openalex search "trust calibration" --json
```

- **凭据**：`OPENALEX_API_KEY` 可选。没配也能查，但公共额度约 **100 次/天**，命令会显式提示；配置方法见 `.env.example`。
- **缓存**：结果缓存在项目 `tmp/cache/openalex/`，TTL **7 天**，同一请求不重复打 API；`--refresh` 强制重取。
- **错误**：401/403 = key 无效；429 = 限流（按提示等待或配置 key）；404 = DOI/ID 不存在或未被收录；网络错误会提示检查代理。
- **引用边界**：OpenAlex 只用于元数据核对与发现线索。引用标准要求候选**回库核验**（`note find "<关键词>" --scope 摘录`），不得把 OpenAlex 的摘要当作已读证据。

---

## 四、 常用命令速查

| 场景 | 命令 |
|:---|:---|
| 本地 bib 列表 | `python3 ../papergate/papergate.py lit list` |
| Zotero 库信息与统计 | `python3 ../papergate/papergate.py lit zotero info` |
| API 连通性检查 | `python3 ../papergate/papergate.py lit zotero health` |
| 同步项目 bib | `python3 ../papergate/papergate.py lit zotero pull` |
| 删除 Zotero 条目 | `python3 ../papergate/papergate.py lit zotero delete --key <KEY> [--interactive] [--clean-local]`（`--clean-local` 才连带删本地笔记/PDF，缺省只提示） |
| 从集合移除条目 | `python3 ../papergate/papergate.py lit zotero collections remove --key <集合KEY> (--citekey <ck...> \| --item <KEY...>) [--yes]`（citekey 优先；缺省预览） |
| 把已有条目加入集合 | `python3 ../papergate/papergate.py lit zotero collections add --key <集合KEY> (--citekey <ck...> \| --item <KEY...>) [--yes]` |
| 清理未引用条目 | `python3 ../papergate/papergate.py lit prune --unused [--keep <ck...>] [--apply] [--json]`（缺省预览；`--apply` 只移出集合，不删 Zotero 条目） |
| 清理孤儿笔记/PDF | `python3 ../papergate/papergate.py lit prune --orphans [--apply] [--json]`（笔记删除；PDF 移到 `tmp/orphan-pdfs/` 不硬删） |
| 列出重复文献 | `python3 ../papergate/papergate.py lit zotero duplicates`（**只报告**；清理请到 Zotero 客户端的「重复条目」面板合并——客户端会保留字段并转移子条目） |
| 导入 PDF 附件 | `python3 ../papergate/papergate.py lit zotero import-pdf` |
| **结构化读取笔记** | `note show <citekey>`（要点+摘录+边界）/ `--section 摘录`；`note excerpt <citekey> --locator p.12`；`note find "<关键词>" --scope 摘录`；`note full <citekey> --page p.473`；`note audit <citekey>`；`note locate <citekey> --quote "…"` |
| **库内找相关文献** | `python3 ../papergate/papergate.py lit related --terms "可复现性\|reproducibility, 数据共享\|data sharing" [--exclude k1,k2]`<br>`\|`＝同一概念的中英/同义写法（任一命中即算）；`,`＝两个概念（要求同段都出现） |
| **外部查文献元数据** | `python3 ../papergate/papergate.py lit openalex search "<query>" [--max N] [--year 2020-2026] [--oa] [--json]`（英文/有 DOI 文献为主；结果须回 Zotero 核验） |
| **按 DOI/ID 查单篇** | `python3 ../papergate/papergate.py lit openalex work <10.xxxx/xxx \| W...> [--json]` |
| 搜索文献库 | `python3 ../papergate/papergate.py lit zotero search --query "<关键词>"`（`--all` 含回收站） |
| 条目详情 | `python3 ../papergate/papergate.py lit zotero item --key <KEY>` |
| 修改条目字段 | `python3 ../papergate/papergate.py lit zotero update --key <KEY> --language en` |
| 导出集合 | `python3 ../papergate/papergate.py lit zotero export --collection <集合KEY> --format bibtex --output <路径>` |
| 列出集合 | `python3 ../papergate/papergate.py lit zotero collections list` |
| 新建集合 | `python3 ../papergate/papergate.py lit zotero collections create --name <集合名>` |
| 重命名集合 | `python3 ../papergate/papergate.py lit zotero collections rename --key <集合KEY> --name <新名>` |

---

## 五、 清理与集合维护

### 5.1 按 citekey 加/移出集合

`--citekey` 与 `--item` 并列，可多个、可逗号分隔。定位优先级：

1. bib 里 pull 注入的 `key` 字段（零网络）；
2. 没有 `key` 字段时才走 `_locate_item_locally`（拉一次集合，按 citationKey / 标题 / DOI 本地比对）。

**任一 citekey 定位失败会中止整条命令**（不做部分执行），错误里带上该 citekey。
缺省仍是预览；`--yes` 才实际 PATCH 条目的 `collections` 字段。条目本身不删，
其他集合归属不动。

```bash
# 预览：把 [smith2024] 移出当前项目集合
python3 ../papergate/papergate.py lit zotero collections remove --key <集合KEY> --citekey smith2024
# 执行
python3 ../papergate/papergate.py lit zotero collections remove --key <集合KEY> --citekey smith2024 --yes
# 加入多个（逗号/空格均可）
python3 ../papergate/papergate.py lit zotero collections add --key <集合KEY> --citekey a,b c --yes
```

### 5.2 `prune`：未引用条目与孤儿文件

**默认预览，`--apply` 才执行。预览列全将受影响的条目与文件。**

```bash
# 正文（write/paper.md）未引用的 bib 条目；--keep 保护暂不处理的 key
python3 ../papergate/papergate.py lit prune --unused [--keep ck1,ck2 ...] [--apply] [--json]
# bib 中已不存在的笔记/PDF
python3 ../papergate/papergate.py lit prune --orphans [--apply] [--json]
```

- **`--unused` 预览**：逐条列 `[citekey]`、标题、笔记/PDF 有无、item key、是否还在其他集合。
- **`--unused --apply`**：把条目**移出项目集合**（复用 collections 的 remove 逻辑；库内条目不删），并顺带执行孤儿清理（删孤儿笔记、移孤儿 PDF）。
- **`--orphans --apply`**：只处理文件——孤儿笔记删除，孤儿 PDF 移到 `tmp/orphan-pdfs/`（**不硬删**，便于复核）。只扫 `references/notes/`；归档目录 `references/notes-archive/` 不参与。
- **未引用笔记的归档**：不迁移，原格式移到 `references/notes-archive/`（与 `notes/` 平级）。归档笔记不会被当作活跃笔记或孤儿；日后重新引用时，先迁成新格式再移回 `references/notes/`。
- **推荐节奏**：`prune --unused --apply` → `lit zotero pull`（bib 随之移除）→ `prune --orphans --apply` 清理对应笔记/PDF。
- 正文引用扫描**保守**：注释里的 `@key` 也算「用过」，只会少删、不会误删。
- 所有输出以 citekey 为主键；item key 只作辅助显示。

> 笔记规范与提取精修详见同目录 [`note-guide.md`](./note-guide.md)；库全景对账原理、API 字段映射与深度排查见同目录 [`reference.md`](./reference.md)。
