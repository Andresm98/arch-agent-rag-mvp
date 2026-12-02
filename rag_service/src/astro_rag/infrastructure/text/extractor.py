"""Adaptador TextExtractorPort: PDF, DOCX, TXT/MD y HTML."""

from __future__ import annotations

import io
import re
from html.parser import HTMLParser


class MultiFormatExtractor:
    def extract(self, filename: str, data: bytes) -> str:
        ext = filename.lower().rsplit(".", 1)[-1]
        match ext:
            case "pdf":
                from pypdf import PdfReader

                reader = PdfReader(io.BytesIO(data))
                return "\n\n".join(page.extract_text() or "" for page in reader.pages)
            case "docx":
                from docx import Document

                return "\n\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)
            case "html" | "htm":
                return _html_to_text(data.decode("utf-8", errors="ignore"))
            case "txt" | "md" | "tex":
                return data.decode("utf-8", errors="ignore")
            case _:
                raise ValueError(f"Formato no soportado: .{ext}")


class _TextCollector(HTMLParser):
    SKIP = {"script", "style", "nav", "header", "footer"}
    BLOCK = {"p", "div", "section", "h1", "h2", "h3", "h4", "li", "br", "tr"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def _html_to_text(html: str) -> str:
    collector = _TextCollector()
    collector.feed(html)
    text = "".join(collector.parts)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()
