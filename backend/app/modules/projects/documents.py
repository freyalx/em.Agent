"""Extract original text with locators. Scanned images stay marked as needing text."""

import csv
import re
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from app.modules.zpj_contracts import ValidationError
from docx import Document as Word
from openpyxl import load_workbook
from PIL import Image
from pypdf import PdfReader

FORMATS = {
    ".pdf",
    ".docx",
    ".pptx",
    ".xlsx",
    ".csv",
    ".txt",
    ".md",
    ".png",
    ".jpg",
    ".jpeg",
}
MAX_BYTES = 50 * 1024 * 1024


def blocks(path: Path, suffix: str):
    if suffix in {".docx", ".pptx", ".xlsx"}:
        with ZipFile(path) as z:
            if sum(i.file_size for i in z.infolist()) > 150 * 1024 * 1024:
                raise ValueError("解压后体积超限")
    if suffix == ".pdf":
        for n, page in enumerate(PdfReader(path).pages, 1):
            yield f"第{n}页", page.extract_text()
    elif suffix == ".docx":
        doc = Word(path)
        for n, p in enumerate(doc.paragraphs, 1):
            yield f"第{n}段", p.text
        for n, t in enumerate(doc.tables, 1):
            for i, row in enumerate(t.rows, 1):
                yield f"表{n}第{i}行", " ".join(c.text for c in row.cells)
    elif suffix == ".pptx":
        with ZipFile(path) as z:
            for name in sorted(z.namelist(), key=lambda name: (len(name), name)):
                match = re.fullmatch(r"ppt/slides/slide(\d+)\.xml", name)
                if match:
                    slide = ElementTree.fromstring(z.read(name))
                    yield (
                        f"幻灯片{match[1]}",
                        " ".join(t.text or "" for t in slide.findall(".//{*}t")),
                    )
    elif suffix == ".xlsx":
        book = load_workbook(path.open("rb"), read_only=True, data_only=True)
        try:
            for sheet in book:
                for n, row in enumerate(sheet.values, 1):
                    yield (
                        f"{sheet.title} 第{n}行",
                        " ".join(str(c) for c in row if c is not None),
                    )
        finally:
            book.close()
    elif suffix in {".png", ".jpg", ".jpeg"}:
        with Image.open(path) as img:
            img.verify()
    else:
        with path.open(encoding="utf-8-sig") as f:
            for n, s in enumerate(csv.reader(f) if suffix == ".csv" else f, 1):
                yield f"第{n}行", " ".join(s) if isinstance(s, list) else s


def parse(path, suffix):
    result = []
    size = 0
    for location, content in blocks(path, suffix):
        text = content.strip().replace("\x00", "")
        if not text:
            continue
        size += len(text)
        if size > 3_000_000 or len(result) > 150_000:
            raise ValidationError(message="请拆分大文档后上传")
        result.append({"locator": location, "text": text})
    return result
