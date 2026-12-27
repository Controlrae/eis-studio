"""사용 설명서(Markdown) → PDF (docs 폴더에 생성, 저장소에는 넣지 않음).   실행:  python tools/build_manual.py

Markdown 을 HTML 로 바꾼 뒤 Qt(QTextDocument + QPdfWriter)로 A4 PDF 를 만든다. 한글은 '맑은 고딕' 으로 넣는다.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANUALS = [("docs/USER_MANUAL.ko.md", "docs/USER_MANUAL.ko.pdf", "EIS Studio 사용 설명서"),
           ("docs/USER_MANUAL.md", "docs/USER_MANUAL.pdf", "EIS Studio User Manual")]

CSS = """
body { font-family: 'Malgun Gothic'; font-size: 9.5pt; color: #1a1a1a; }
h1 { font-size: 22pt; color: #0b3d6b; margin-top: 0; }
h2 { font-size: 15pt; color: #0b3d6b; margin-top: 18px; }
h3 { font-size: 12pt; color: #14507f; margin-top: 14px; }
p, li { line-height: 135%; }
code { font-family: 'Consolas'; background-color: #eef1f4; }
th { background-color: #dfe8f1; font-weight: bold; }
td, th { padding: 4px; }
hr { color: #b8c2cc; }
"""


def normalize(md: str) -> str:
    """목록·표 앞에 빈 줄이 없으면 넣는다 (Markdown 변환기가 문단으로 붙여 버리는 것을 막음)."""
    out: list[str] = []
    kind_prev = ""
    for line in md.split("\n"):
        s = line.lstrip()
        kind = "table" if s.startswith("|") else "list" if re.match(r"(- |\d+\. )", s) else "text" if s else ""
        if kind in ("table", "list") and kind_prev == "text" and not line.startswith("  "):
            out.append("")
        out.append(line)
        kind_prev = kind
    return "\n".join(out)


def build(src: Path, dst: Path, title: str) -> int:
    import markdown
    from PySide6.QtCore import QMarginsF, QSizeF
    from PySide6.QtGui import QFont, QPageLayout, QPageSize, QPdfWriter, QTextDocument

    html = markdown.markdown(normalize(src.read_text(encoding="utf-8")), extensions=["tables", "sane_lists"])
    html = html.replace("<table>", '<table border="1" cellspacing="0" cellpadding="4" width="100%">')
    dst.parent.mkdir(parents=True, exist_ok=True)
    writer = QPdfWriter(str(dst))
    writer.setTitle(title)
    writer.setCreator("EIS Studio")
    writer.setResolution(96)
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(16, 16, 16, 18), QPageLayout.Millimeter))
    doc = QTextDocument()
    doc.setDefaultFont(QFont("Malgun Gothic", 10))
    doc.setDefaultStyleSheet(CSS)
    doc.setHtml(f"<html><body>{html}</body></html>")
    rect = writer.pageLayout().paintRectPixels(writer.resolution())
    doc.setPageSize(QSizeF(rect.width(), rect.height()))
    doc.print_(writer)
    return doc.pageCount()


def main() -> int:
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    for src, dst, title in MANUALS:
        n = build(ROOT / src, ROOT / dst, title)
        print(f"{dst}: {n} pages, {(ROOT / dst).stat().st_size} bytes")
    _ = app
    return 0


if __name__ == "__main__":
    sys.exit(main())
