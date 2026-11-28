# Literature Manager — 文献笔记规范

> 一份笔记 + 可选节。证据按**摘录条目**定级：位置能回到原文就是一手，
> 只到摘要就是二手。笔记是源侧事实的留痕，不是正文的注脚。

## 一、 什么时候写哪一节
除 `title` 外所有节可选；按这篇文献要承担的证据写，不套模板。

| 节 | 什么时候写 | 对证据等级的作用 |
|:--|:--|:--|
| `## 要点` | 只需记住这篇讲了什么；摘要够支撑时 | `partial`（概述） |
| `## 摘录` | 正文要引具体事实、数字、原话，或需回查 | 有 `p.N`/URL → `full`；只有 `abstract` → `partial` |
| `## 全文` | 想缓存整篇文本供检索/回读；`lit note-build` 自动生成 | `full`（逐字全文；有无可定位摘录另算审计可核性） |
| `## 适用边界`（旧名 `## 不该用来支撑` 仍识别） | 这篇文献自身不支撑什么、适用到哪 | 不参与定级；防误引 |

摘要够支撑就不必建摘录；要正文细节时才写。

**全文是机器产物**：`lit note-build <citekey>` 一条命令写入，开头带
`<!-- 机器生成：lit note-build；… -->` 标记。有标记才允许 `--force` 刷新；
手改过的全文没有这层保护，会被拒绝覆盖——要表达更细的内容请用 `## 摘录`，
不要改全文。全文原样落地（含页眉、原文章节标题），阅读与检索走 `note` 工具，
不要求人直接读 md。

**只写文献侧**：所有节只记源侧事实（样本、设计、结论、适用边界）。不写正文的章节、
假设编号、「支撑/用于」某处——那是正文注释的事；论文结构一改，笔记就会过期。

## 二、 笔记格式
文件放 `references/notes/{citekey}.md`（扁平目录，禁止子目录）。

```markdown
---
title: "论文标题"          # 唯一必填
doi: "10.xxxx/xxxx"        # 可选
source: "作者 (年). 题. 刊."  # 可选，人可读著录
---

## 要点
一两句源侧概述。

## 摘录
- **p.12**｜源侧命题：这段原文在说什么｜边界：不能外推到哪
  > 逐字原文……

## 全文
整篇逐字文本（可检索；按一手证据计；有无可定位摘录另算审计可核性）。

## 适用边界
- 样本是技术爱好者，不外推到普通公众；
- 测的是态度与意向，不含实际使用行为。
```


`title` 会与 bib 标题比对（唯一必填；`doi` / `source` 可选，YAML 合法写法均接受）。

## 三、 摘录条目
摘录是**源侧原文的池子**，逐条追加，只增不改：

```markdown
- **p.12**｜源侧命题：解释缺失使算法厌恶上升｜边界：仅限美国在线样本
  > Participants shown no explanation were 18 pp less likely to follow the algorithm's advice.
```

| 部分 | 写法 | 要求 |
|:--|:--|:--|
| **位置**（`**…**` 内） | `p.12`、`p.12-13`、URL、`abstract`、`pdf` | **必需**；回到原文的机械保证 |
| **逐字原文**（`>` 块） | 照抄，不改写、不合并、不省略中间的话 | **必需** |
| **源侧命题** | 这段原文在说什么（源侧事实） | 可选 |
| **边界** | 源侧适用范围、不能外推到哪（不写正文用途） | 可选 |
| **日期** | `2026-11-22` | 可选 |

能回原文写 `p.N`/`p.N-M`/URL；只有摘要写 `abstract`，判定时按**二手**处理。
位置与原文缺一，`check` 即报 error。

**耦合禁令**：摘录只记源侧事实，不得写「支撑正文 §X 第 N 句」「用于第 3 章」
这类稿侧引用——正文会改，笔记会静默过时。

**摘录回证**：`check` 只核格式，核不了「抄得像不像」。写入时回原文核对：

```bash
python3 ../papergate/papergate.py lit pdf2text --pdf references/pdfs/<citekey>.pdf --output tmp/pdf_text/<citekey>/
# 归一化（去空白/连字符、弯引号→直引号、NFKC、剥 Markdown）后做子串比对
```

`abstract` 来源的摘录必须是 bib `abstract` 字段的子串。

**提取到什么程度**：正文与表格以 `pdf2text` 为准（表格结构可能拆行，关键表对照 PDF 核）；
公式/图片内文字只报页码，需要时直读。脚本点名「正文/表格可疑页」时逐页核对，其余页不必重读。
**多文章 PDF**（合订本、期刊页内含下一篇）只把目标文章的页写进 `## 全文`；脚本不判断文章边界。
**页码**：有印刷页标签时 `p.463` 是印刷页（`note full` 两种都接受）；部分中文期刊没有标签，
这时 `p.N` 就是 PDF 物理页。扫描件提示 `RapidOCR is missing` 可忽略。

## 四、 证据等级（审计口径）
| 等级 | 条件 | 证据力 |
|:--|:--|:--|
| `full` | 任一条摘录位置为 `p.N`/`p.N-M`/URL/`pdf`；或有 `## 全文`（逐字全文） | 一手 |
| `partial` | 摘录只有 `abstract`；或只有 `## 要点`；或只有 bib abstract | 二手，措辞不得超出摘要 |
| `none` | 只有标题/空笔记；或无笔记无 abstract | 不可判，勿写成“原文如此” |

`abstract` 定位须在判定依据里注明「据摘要」。具体数字、措辞强度、提出权归属
仍须回原文核，不能拿摘要顶替。

## 五、 读取与检查
```bash
python3 ../papergate/papergate.py note list                               # 列出笔记与结构概览
python3 ../papergate/papergate.py note show <citekey> --section 摘录       # 定点读某一节
python3 ../papergate/papergate.py note excerpt <citekey> --locator p.12    # 取某条摘录
python3 ../papergate/papergate.py note find "关键词" --scope 摘录          # 摘录内检索
python3 ../papergate/papergate.py note full <citekey> --page p.12          # 按印刷页/物理页取窗口
python3 ../papergate/papergate.py note audit <citekey>                     # 结构审计
python3 ../papergate/papergate.py note locate <citekey> --quote "…"        # 原句回查页码
```

| 检查项 | 管什么 |
|:--|:--|
| `notes_frontmatter` | 新格式只强制 `title`；旧字段仍接受 |
| `evidence_card` | 存在 `## 摘录` 时，核位置与 `>` 引用块是否齐全；抄得准不准需回 PDF 核（`note locate`） |
| `evidence_level` | 按摘录/全文定级（由可选审查技能提供，核心无此项） |
| `notes_flatness` | `references/notes/` 禁止子目录 |
| `notes_bib_closure` | 笔记/PDF 文件名（= citekey）都在 bib 里 |

## 六、 未引用笔记的归档与迁移
**未被正文引用的笔记不迁移**，原格式移到 `references/notes-archive/` 归档。
归档目录与 `notes/` 平级，不在 `notes/` 下——检查与 `prune` 只扫
`references/notes/`，归档笔记不会被误报为孤儿或未引用。

归档笔记日后要重新引用，移回 `references/notes/` 即可。
覆盖率与证据统计只按活跃（被引）笔记算，不把归档数量计入分母。
