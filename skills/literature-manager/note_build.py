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
from pdf2text import extract_pages_meta  # noqa: E402

logger = get_logger(__name__)

#: 全文节的机器标记。刷新时据它判断「这篇全文是机器写的（可覆盖）」还是「人改过的（不可覆盖）」。
MARK = "<!-- 机器生成：lit note-build；手改后本节不再自动刷新 -->"


def _build_note_section(metas: list) -> str:
    """逐页原样拼成 `## 全文`：不改标题、不删页眉、不猜页码。

    页标记沿用 pdf2text 的 `<!-- Page N -->` 格式（`note full --page` 认这个）；
    PDF 自带刊印页标签时一并写出。任何「推断」都不做——猜错比不猜更糟。
    """
    blocks = []
    for i, meta in enumerate(metas, 1):
        label = (meta.get("label") or "").strip()
        mark = f"<!-- Page {i} | p.{label} -->" if label else f"<!-- Page {i} -->"
        blocks.append(f"{mark}\n\n{meta['text'].strip()}")
    head = "（逐字文本，按 PDF 页序；有页标签时括注刊印页。）"
    return f"## 全文\n\n{head}\n\n" + "\n\n".join(blocks) + "\n"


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
        # 插在「适用边界」之前——全文是主体，边界收尾；没有边界节就追加到末尾
        anchor = next((f"\n## {t}" for t in ("适用边界", "不该用来支撑", "边界")
                       if f"\n## {t}" in text), None)
        if anchor:
            text = text.replace(anchor, "\n" + section + anchor, 1)
            note_path.write_text(text, encoding="utf-8")
        else:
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


def main():
    configure_logging()
    parser = argparse.ArgumentParser(description="生成/补写文献笔记的 ## 全文")
    parser.add_argument("citekey")
    parser.add_argument("--force", action="store_true", help="刷新已有的机器生成全文")
    args = parser.parse_args()

    root = find_project_root(Path.cwd()) or Path.cwd()
    bib = Path(load_config(root)["bib_file"])
    if not bib.is_absolute():
        bib = root / bib
    entries = parse_bib_full(bib.read_text(encoding="utf-8", errors="ignore"))
    if args.citekey not in entries:
        logger.error(f"bib 中没有 citekey `{args.citekey}`")
        sys.exit(1)
    fields = entries[args.citekey].get("fields", {})

    try:
        pdf = resolve_pdf_for_citekey(args.citekey, root / "references" / "pdfs")
    except RuntimeError as e:
        logger.error(str(e))
        sys.exit(1)

    metas = extract_pages_meta(str(pdf))
    if sum(len(m["text"]) for m in metas) < 200:
        logger.error("文本层基本为空（疑似扫描件），改由 AI 直读 PDF")
        sys.exit(1)

    section = _build_note_section(metas)
    note_path = root / "references" / "notes" / f"{args.citekey}.md"
    note_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        action = _write_note(note_path, args.citekey, fields, section, args.force)
    except RuntimeError as e:
        logger.error(str(e))
        sys.exit(1)

    ok, msg = _selfcheck(note_path, len(metas), sum(len(m["text"]) for m in metas))
    logger.info(f"{action}: {note_path}")
    logger.info(f"检查：{msg}" + ("" if ok else "  ← 不一致，请核对"))
    sys.exit(0 if ok else 2)


if __name__ == "__main__":
    main()
