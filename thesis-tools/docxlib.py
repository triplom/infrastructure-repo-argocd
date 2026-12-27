"""The structure of the thesis .docx the tools of spec 012 rely on: chapters by their heading styles, and each paragraph with its chapter and kind."""
import dataclasses
import difflib
import re

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree

MONOSPACE = ("Consolas", "Courier New")
CITATION = re.compile(r"\[(\d{1,3}(?:\s*[-–,]\s*\d{1,3})*)\]")
ENTRY = re.compile(r"^\s*\[(\d{1,3})\]\s*(.*)")


class Refused(Exception):
    pass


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
    """The key of the chapter an element of the body starts ("2", "appendix-a", "references"), or None. The divider page before the appendices has its
    own key, "appendices", so that the chapter before it ends there."""
    if element.tag != w("p"):
        return None
    style, text = style_of(element), text_of(element).strip()
    if style == "05CAPTULO":
        number = re.match(r"chapter\s+(\d+)", text, re.I)
        return number.group(1) if number else None
    if style == "02CAPITULOSINICIAISEFINAIS" and text.lower().startswith("appendices"):
        return "appendices"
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


def cited_numbers(text):
    """The numbers a text cites, ranges ("[3]–[5]", "[3] to [5]", "[3-5]") included."""
    text = re.sub(r"\]\s*(?:[-–]|\bto\b)\s*\[", "-", text)
    out = []
    for group in CITATION.findall(text):
        for part in group.split(","):
            ends = [int(x) for x in re.split(r"[-–]", part)]
            out.extend(number for number in range(ends[0], ends[-1] + 1) if number)
    return out


def references(found):
    """{number: entry} of the reference list among these paragraphs."""
    entries = {}
    for p in found:
        entry = ENTRY.match(p.text) if p.chapter == "references" else None
        if entry:
            entries[int(entry.group(1))] = entry.group(2).strip()
    return entries


def changed_entries(old, new):
    """The numbers that mean another source in the list `new` than in the list `old`."""
    return {n for n in new if n in old and difflib.SequenceMatcher(None, old[n], new[n]).ratio() < 0.6}


def renumber_drawings(kept, moved):
    """The drawings of the elements `moved` into a document get numbers that those of `kept` do not have."""
    taken = [int(d.get("id")) for e in kept for d in e.iter(qn("wp:docPr"))]
    next_number = max(taken, default=0)
    for e in moved:
        for drawing in e.iter(qn("wp:docPr")):
            next_number += 1
            drawing.set("id", str(next_number))


def move_break(sections, new):
    """The section break of a replaced chapter goes to the end of what replaces it."""
    if not sections:
        return
    last = new[-1]
    if last.tag != w("p"):
        paragraph = OxmlElement("w:p")
        last.addnext(paragraph)
        last = paragraph
    last.get_or_add_pPr().append(sections[0])


def drop_unused(document, kinds):
    """Pictures and links of removed chapters do not stay in the file."""
    used = {value for element in document.element.iter() for value in element.attrib.values()}
    for rid, relation in list(document.part.rels.items()):
        if relation.reltype in kinds and rid not in used:
            del document.part.rels[rid]
