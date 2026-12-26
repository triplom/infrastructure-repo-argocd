"""The structure of the thesis .docx the tools of spec 012 rely on: chapters by their heading styles, and each paragraph with its chapter and kind."""
import dataclasses
import re

from docx.oxml.ns import qn
from lxml import etree

MONOSPACE = ("Consolas", "Courier New")


def w(tag):
    return qn("w:" + tag)


def text_of(element):
    return "".join((e.text or "") if e.tag == w("t") else "-" for e in element.iter(w("t"), w("noBreakHyphen")))


def style_of(element):
    style = element.find(f"{w('pPr')}/{w('pStyle')}")
    return style.get(w("val")) if style is not None else ""


def canonical(element):
    """The XML of an element without what differs between two saves of the same content."""
    xml = etree.tostring(element, method="c14n").decode()
    xml = re.sub(r' xmlns:\w+="[^"]*"', "", xml)
    return re.sub(r' w(?:14|15)?:(?:rsid\w*|paraId|textId)="[^"]*"', "", xml)


def chapter_start(element):
    """The key of the chapter an element of the body starts ("2", "appendix-a", "references"), or None."""
    if element.tag != w("p"):
        return None
    style, text = style_of(element), text_of(element).strip()
    if style == "05CAPTULO":
        number = re.match(r"chapter\s+(\d+)", text, re.I)
        return number.group(1) if number else None
    if style == "06TITULOCAPITULO":
        letter = re.match(r"appendix\s+([a-z])\b", text, re.I)
        if letter:
            return "appendix-" + letter.group(1).lower()
        if text.lower().startswith("references"):
            return "references"
    return None


def chapter_map(body):
    """{key: (first element, element after the last)} in document order; the section of the body belongs to no chapter."""
    found = {}
    for i, element in enumerate(body):
        key = chapter_start(element)
        if key is None:
            continue
        if key in found:
            raise ValueError(f"chapter {key} starts twice")
        found[key] = i
    end = len(body) - 1 if body and body[-1].tag == w("sectPr") else len(body)
    starts = list(found.values()) + [end]
    return {key: (starts[n], starts[n + 1]) for n, key in enumerate(found)}


@dataclasses.dataclass
class Paragraph:
    element: object
    chapter: str
    style: str
    text: str
    code: bool
    contents: bool  # an entry of the table of contents or of a list of figures or tables: Word makes it again
    targets: list = dataclasses.field(default_factory=list)


def is_code(paragraph, style):
    if style.startswith("FencedCode"):
        return True
    text, monospaced = text_of(paragraph), 0
    for run in paragraph.iter(w("r")):
        fonts = run.find(f"{w('rPr')}/{w('rFonts')}")
        if fonts is not None and fonts.get(w("ascii")) in MONOSPACE:
            monospaced += len(text_of(run))
    return monospaced > len(text) / 2


def paragraphs(body):
    """Every paragraph of the body in order, those of tables and content controls included."""
    chapter = "front"
    for element in body:
        chapter = chapter_start(element) or chapter
        toc = element.tag == w("sdt") and any(g.get(w("val")) == "Table of Contents" for g in element.iter(w("docPartGallery")))
        for p in [element] if element.tag == w("p") else element.iter(w("p")):
            style = style_of(p)
            listed = style.startswith("TOC") or style == "TableofFigures"
            yield Paragraph(p, chapter, style, text_of(p), is_code(p, style), toc or listed)
