#!/usr/bin/env python3
"""PDF 转文本层 Markdown：逐页索引，供检索、摘录回证与笔记全文生成。

用法:
  python3 pdf2text.py --pdf references/pdfs/<citekey>.pdf --output tmp/pdf_text/<citekey>/

源 PDF 命名规范：{citekey}.pdf
输出 MD：{output}/<PDF 文件名>.md（按命名规范即 {citekey}.md；每页以 <!-- Page N --> 分隔）

设计说明：
- 本脚本只做文本层提取，纯本地，不调用任何 API。PyMuPDF 2.1 起用
  `to_markdown(page_chunks=True)`：带版面分析的文本层（阅读顺序、标题层级、表格、
  题注/脚注块）；旧版 PyMuPDF 自动回退 `get_text()`。
- 用途：① 全量文本索引（检索与按页定位）；② 摘录回证时按页比对原文；③ 与
  `note-build` 共用同一份页标记契约，由后者写入笔记的 `## 全文`。
  **本脚本不写笔记**：文本层留在 tmp 可重建，需要判断时按页码直读 PDF。
- 公式/图片内文字不转写：脚本按页报出，需要公式时直读那一页；正文段落与表格结构才是默认保证。
- 扫描版/乱码/旋转/镜像 PDF（文本层为空或异常）时输出空正文并提示改走 AI 直读 PDF。
  （PDF 提取只有「文本层」与「直读」两条路，模型直读本身即覆盖 OCR 与看图两种旧兜底。）
- 词数口径与框架 check 一致（CJK 逐字 + 英文单词），见 lib_pdf_extract.py。
- 管道型脚本规范：进度/错误走 logger（stderr），stdout 留空。
"""

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "tools"))
from skill_api import configure_logging, get_logger
from lib_pdf_extract import build_markdown, extraction_word_count, text_health_warnings

logger = get_logger(__name__)

# PDF 常用连字（ffi/ffl/fl 等）与软连字符，get_text 可能原样吐出
_LIGATURES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl",
    "\ufb03": "ffi", "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st",
    "\u00ad": "",
}

def _clean_page_text(text: str) -> str:
    for old, new in _LIGATURES.items():
        text = text.replace(old, new)
    # 跨行断词合并（英文 hyphen 断行），保留真正的连字符
    return re.sub(r"(\w)-\n(\w)", r"\1\2", text)


def extract_pages_meta(pdf_path):
    """每页：{"text": Markdown, "label": 印刷页码, "classes": 版面块类型}。

    PyMuPDF >= 2.1 走 `to_markdown(page_chunks=True)`（版面感知：阅读顺序、标题、
    表格、题注/脚注块）；更老的版本回退 `get_text()`，页标记格式不变。
    """
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf
        except ImportError:
            logger.error("需要 PyMuPDF: pip install 'PyMuPDF>=2.1'")
            sys.exit(1)

    try:
        doc = pymupdf.open(pdf_path)
    except Exception as e:
        logger.error(f"无法打开 PDF: {e}")
        sys.exit(1)

    metas = []
    try:
        if hasattr(doc, "to_markdown"):
            for i, chunk in enumerate(doc.to_markdown(page_chunks=True)):
                text = chunk.get("text", "")
                if not text.strip():  # 版面分析对部分扫描件返回空，退回纯文本层
                    text = doc[i].get_text()
                metas.append({
                    "text": _clean_page_text(text),
                    "label": (doc[i].get_label() or "").strip(),
                    "classes": [b.get("class") for b in (chunk.get("page_boxes") or [])],
                })
        else:  # 旧版 PyMuPDF：只有纯文本层
            for i in range(doc.page_count):
                metas.append({"text": _clean_page_text(doc[i].get_text()),
                              "label": (doc[i].get_label() or "").strip(),
                              "classes": []})
    finally:
        doc.close()

    return metas


def extract_pages(pdf_path):
    """兼容旧调用：只返回逐页文本。"""
    return [m["text"] for m in extract_pages_meta(pdf_path)]


def page_quality_hints(metas):
    """按页给出两类清单，不做自动多模型路由。

    - must：影响正文/表格可信度，建议直读核对；
    - optional：公式/图片内文字，需要时再读。
    """
    must, optional = {}, {}
    for i, meta in enumerate(metas, 1):
        if "Start of picture text" in meta["text"]:
            optional.setdefault(i, []).append("公式/图片内文字")
        if "table" in meta["classes"] and "|" not in meta["text"]:
            must.setdefault(i, []).append("表格可能丢失")
        if extraction_word_count(meta["text"]) < 30:
            must.setdefault(i, []).append("页面文本稀疏")
    return must, optional


def main():
    configure_logging()
    parser = argparse.ArgumentParser(description="PDF 转文本层 Markdown（供混合模式精修）")
    parser.add_argument("--pdf", required=True, help="PDF 文件路径")
    parser.add_argument("--output", required=True,
                        help="输出目录（写入 <PDF 文件名>.md；按命名规范即 <citekey>.md）")
    args = parser.parse_args()

    if not os.path.exists(args.pdf):
        logger.error(f"PDF 文件不存在: {args.pdf}")
        sys.exit(1)

    logger.info(f"提取文本层: {args.pdf}")
    metas = extract_pages_meta(args.pdf)
    pages = [m["text"] for m in metas]
    logger.info(f" 共 {len(pages)} 页")

    content = build_markdown(pages, page_labels=[m["label"] for m in metas])
    word_count = extraction_word_count(content)
    if word_count < 40:
        logger.warning("文本层基本为空，疑似扫描版/损坏 PDF——改由 AI 直读 PDF 提取（直读必须带 pages 参数）")
    for w in text_health_warnings(pages):
        logger.warning(f"{w}——建议改由 AI 直读 PDF 提取（直读必须带 pages 参数）")
    must, optional = page_quality_hints(metas)
    if must:
        shown = "、".join(f"p{n}（{'/'.join(w)}）" for n, w in list(must.items())[:10])
        more = f" 等 {len(must)} 页" if len(must) > 10 else ""
        logger.warning(f"正文/表格可疑页：{shown}{more}；建议直读核对")
    if optional:
        shown = "、".join(f"p{n}" for n in list(optional)[:10])
        more = f" 等 {len(optional)} 页" if len(optional) > 10 else ""
        logger.info(f"公式/图片内文字：{shown}{more}；需要时直读")

    out_name = os.path.splitext(os.path.basename(args.pdf))[0] + ".md"
    os.makedirs(args.output, exist_ok=True)
    out_path = os.path.join(args.output, out_name)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(content)

    logger.info(f" 共 {word_count} 词（CJK 逐字 + 英文单词口径），已输出: {out_path}")
    logger.info(" 下一步：按 note-guide 的「什么时候写哪一节」与「摘录条目」整理笔记；"
                "公式/图片与点名的可疑页由 AI 直读 PDF 补全（直读必须带 pages 参数）")
    logger.info(" 收尾：精修完成后**提请作者对照 PDF 抽查几页**（章节完整性 / 关键数字 / 图表）——"
                "文本层的损坏脚本查不全，这一步兜不住就没人兜了")


if __name__ == "__main__":
    main()
