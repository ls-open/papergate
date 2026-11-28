#!/usr/bin/env python3
"""一条命令生成文献笔记全文：查库 → 提取 → 写入 → 自检。

    python3 ../papergate/papergate.py lit note-build <citekey> [--force]

做的事只有一件：把 PDF 文本层原样放进 `references/notes/<citekey>.md` 的 `## 全文`。
不改标题层级、不删页眉页脚、不猜刊印页码——提取物是机器产物，读它的是 `note` 工具，
各节由已知标题（要点/摘录/全文/适用边界）区分，正文里出现 `##` 不会打断全文。

写入规则：
- 笔记不存在 → 建 frontmatter（title 取自 bib）+ `## 全文`；
- 有笔记无全文 → 追加；
- 已有机器生成的全文 → 默认不动（`--force` 才刷新）；
- 已有手工全文 → 拒绝覆盖。

管道型脚本：进度走 logger（stderr）。
"""

import argparse
import re
import sys
from pathlib import Path

_HERE = Path(__file__).parent.resolve()
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_HERE.parent.parent / "tools"))

from skill_api import configure_logging, find_project_root, get_logger, load_config, parse_bib_full  # noqa: E402
from sync_zotero import resolve_pdf_for_citekey  # noqa: E402
from pdf2text import extract_pages_meta, page_quality_hints  # noqa: E402
from lib_pdf_extract import build_markdown, text_health_warnings  # noqa: E402

logger = get_logger(__name__)

#: 全文节的机器标记。刷新时据它判断「这篇全文是机器写的（可覆盖）」还是「人改过的（不可覆盖）」。
MARK = "<!-- 机器生成：lit note-build；手改后本节不再自动刷新 -->"


def _build_note_section(metas: list) -> tuple[str, list[str]]:
    """逐页原样拼成 `## 全文`，返回 (节文本, 健康告警)。

    页标记复用 `lib_pdf_extract.build_markdown`（`note full --page` 认这个格式），
    不另写一份——否则两处的省略规则迟早分叉。文本层健康检查同样沿用它，
    稀疏页/乱码/星号腐蚀不会被静默写进全文。
    """
    pages = [m["text"] for m in metas]
    body = build_markdown(pages, page_labels=[m.get("label", "") for m in metas])
    warnings = text_health_warnings(pages)
    must, optional = page_quality_hints(metas)
    if must:
        warnings.append("正文/表格可疑页："
                        + "、".join(f"p{n}" for n in list(must)[:10]) + "；建议直读核对")
    if optional:
        warnings.append("公式/图片内文字：" + "、".join(f"p{n}" for n in list(optional)[:10]))
    head = "（逐字文本，按 PDF 页序；有页标签时括注刊印页。）"
    return f"## 全文\n\n{head}\n\n{body}\n", warnings


def _split_fulltext(text: str) -> tuple[str, str]:
    """把笔记拆成 (全文之前, 全文节)；没有全文节时后半为空。"""
    if "## 全文" not in text:
        return text, ""
    head, tail = text.split("## 全文", 1)
    return head, "## 全文" + tail


def _write_note(note_path: Path, citekey: str, meta: dict, section: str, force: bool) -> str:
    section = section.replace("## 全文\n", f"## 全文\n\n{MARK}\n", 1)

    if note_path.exists():
        text = note_path.read_text(encoding="utf-8")
        head, full = _split_fulltext(text)
        if full:
            if MARK not in full:
                raise RuntimeError(f"{note_path.name} 已有手工全文，不覆盖；如确需替换请先删除该节")
            if not force:
                return "已有机器生成的全文，未改动（刷新加 --force）"
            note_path.write_text(head + section, encoding="utf-8")
            return "已刷新全文"
        # 追加到末尾：全文最长，放最后——人打开笔记先看到要点/摘录/边界，不必翻过全文
        note_path.write_text(text.rstrip() + "\n\n" + section, encoding="utf-8")
        return "已追加全文"

    # bib 用花括号保护大小写（{Interpretation}），write 进笔记前要剥掉，否则标题会和 bib 对不上
    title = re.sub(r"[{}]", "", meta.get("title") or citekey).replace('"', "'")
    authors = (meta.get("author") or meta.get("authors") or "").replace('"', "'")
    year = (meta.get("year") or "").strip()
    source = f'source: "{authors} ({year}). {title}."\n' if authors else ""
    note_path.write_text(
        f'---\ntitle: "{title}"\n{source}---\n\n{section}', encoding="utf-8")
    return "已新建笔记（frontmatter + 全文）"


def _selfcheck(note_path: Path, n_pages: int, extracted_chars: int) -> tuple[bool, str]:
    """回读笔记核对：页数齐全、内容量正常、全文节可被解析。"""
    from note_section import _split_note_sections

    text = note_path.read_text(encoding="utf-8")
    body = text.split("---", 2)[-1]
    secs = [s for s in _split_note_sections(body) if s["title"].strip() == "全文"]
    if not secs:
        return False, "全文节缺失"
    content = secs[0]["content"]
    pages = content.count("<!-- Page ")
    chars = len(content)
    ok = pages == n_pages and chars >= 0.85 * extracted_chars
    msg = f"页 {pages}/{n_pages}，字 {chars:,}（提取 {extracted_chars:,}），全文可解析"
    return ok, msg


def build_note(root: Path, citekey: str, force: bool = False) -> tuple[str, bool, str]:
    """生成/补写 `## 全文`，返回 (动作, 自检是否通过, 检查信息)。

    import-pdf 导入成功后直接调用它，`lit note-build` 也走这里——同一条路径。
    失败抛 RuntimeError，由调用方决定是报错退出还是只告警（导入场景不该因提取失败回滚）。
    """
    cfg = load_config(root)
    bib = Path(cfg["bib_file"])
    if not bib.is_absolute():
        bib = root / bib
    if not bib.exists():
        raise RuntimeError(f"未找到 bib：{bib}（先 lit zotero pull）")
    entries = parse_bib_full(bib.read_text(encoding="utf-8", errors="ignore"))
    if citekey not in entries:
        raise RuntimeError(f"bib 中没有 citekey `{citekey}`")
    fields = entries[citekey].get("fields", {})

    # 目录以项目配置为准：导入与笔记必须落在同一处，否则项目自定义目录时
    # 会出现「导入了一份、note-build 又复制一份」的重复文件。
    pdfs_dir = root / cfg.get("pdfs_dir", "references/pdfs")
    notes_dir = root / cfg.get("notes_dir", "references/notes")

    pdf = resolve_pdf_for_citekey(citekey, pdfs_dir, root=root)
    metas = extract_pages_meta(str(pdf))
    if sum(len(m["text"]) for m in metas) < 200:
        raise RuntimeError("文本层基本为空（疑似扫描件），改由 AI 直读 PDF")

    section, warnings = _build_note_section(metas)
    for w in warnings:
        logger.warning(w)
    note_path = notes_dir / f"{citekey}.md"
    note_path.parent.mkdir(parents=True, exist_ok=True)
    action = _write_note(note_path, citekey, fields, section, force)
    ok, msg = _selfcheck(note_path, len(metas), sum(len(m["text"]) for m in metas))
    return action, ok, msg


def main():
    configure_logging()
    parser = argparse.ArgumentParser(description="生成/补写文献笔记的 ## 全文")
    parser.add_argument("citekey")
    parser.add_argument("--force", action="store_true", help="刷新已有的机器生成全文")
    args = parser.parse_args()

    root = find_project_root(Path.cwd()) or Path.cwd()
    try:
        action, ok, msg = build_note(root, args.citekey, args.force)
    except RuntimeError as e:
        logger.error(str(e))
        sys.exit(1)

    logger.info(f"{action}: {root / 'references' / 'notes' / (args.citekey + '.md')}")
    logger.info(f"检查：{msg}" + ("" if ok else "  ← 不一致，请核对"))
    sys.exit(0 if ok else 2)


if __name__ == "__main__":
    main()
