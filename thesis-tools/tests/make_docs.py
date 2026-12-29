"""Made-up Word documents with the parts of the thesis the tools rely on: its chapter and caption styles, section breaks, images, links, bookmarks, fields and code."""
import base64
import copy
import io
import json
import struct
import zlib

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches

PARAGRAPH_STYLES = ("02CAPITULOSINICIAISEFINAIS", "03NORMAL", "05CAPTULO", "06TITULOCAPITULO", "07SECCAO", "08SUBSECO", "Heading4", "FencedCodebash", "FencedCodeyaml", "TOC1", "TableofFigures")


def new():
    doc = Document()
    have = {s.style_id for s in doc.styles}
    for name in PARAGRAPH_STYLES:
        if name not in have:
            doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    for name, kind in (("Hyperlink", WD_STYLE_TYPE.CHARACTER), ("GridTable5Dark-Accent1", WD_STYLE_TYPE.TABLE)):
        if name not in have:
            doc.styles.add_style(name, kind)
    return doc


def para(doc, text="", style=None, font=None):
    p = doc.add_paragraph(style=style)
    if text:
        run = p.add_run(text)
        if font:
            run.font.name = font
    return p


def chapter(doc, number, title):
    para(doc, f"CHAPTER {number}", "05CAPTULO")
    para(doc, title, "06TITULOCAPITULO")


def heading(doc, title):
    para(doc, title, "06TITULOCAPITULO")


def section_break(p, start=None):
    sect = OxmlElement("w:sectPr")
    if start is not None:
        number = OxmlElement("w:pgNumType")
        number.set(qn("w:start"), str(start))
        sect.append(number)
    p._p.get_or_add_pPr().append(sect)
    return p


def png(shade):
    """A 1x1 PNG of one grey, so that two shades are two different images."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(bytes([0, shade]))) + chunk(b"IEND", b"")


def image(doc, shade):
    p = doc.add_paragraph()
    p.add_run().add_picture(io.BytesIO(png(shade)), width=Inches(1))
    return p


def _run(text):
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = text
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    r.append(t)
    return r


def external_link(doc, p, url, text):
    h = OxmlElement("w:hyperlink")
    h.set(qn("r:id"), doc.part.relate_to(url, RT.HYPERLINK, is_external=True))
    h.append(_run(text))
    p._p.append(h)


def internal_link(p, anchor, text):
    h = OxmlElement("w:hyperlink")
    h.set(qn("w:anchor"), anchor)
    h.append(_run(text))
    p._p.append(h)


def bookmark(p, name, number):
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(number))
    start.set(qn("w:name"), name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(number))
    p._p.insert(1 if p._p.pPr is not None else 0, start)
    p._p.append(end)


def field(p, instruction, cached):
    def char(kind):
        r = OxmlElement("w:r")
        c = OxmlElement("w:fldChar")
        c.set(qn("w:fldCharType"), kind)
        r.append(c)
        return r
    instr = OxmlElement("w:r")
    t = OxmlElement("w:instrText")
    t.text = f" {instruction} "
    instr.append(t)
    for element in (char("begin"), instr, char("separate"), _run(cached), char("end")):
        p._p.append(element)


def caption(doc, kind, number, text, mark=None, mark_id=900):
    p = para(doc, f"{kind} ", "Caption")
    field(p, f"SEQ {kind} \\* ARABIC", str(number))
    p.add_run(f" - {text}")
    if mark:
        bookmark(p, mark, mark_id)
    return p


def numbered(doc, text, num_id):
    p = para(doc, text)
    num = p._p.get_or_add_pPr().get_or_add_numPr()
    num.get_or_add_ilvl().val = 0
    num.get_or_add_numId().val = num_id
    return p


def contents(doc, entries):
    """A table of contents as Word makes it: a content control whose entries link to bookmarks."""
    sdt = OxmlElement("w:sdt")
    properties = OxmlElement("w:sdtPr")
    part = OxmlElement("w:docPartObj")
    gallery = OxmlElement("w:docPartGallery")
    gallery.set(qn("w:val"), "Table of Contents")
    part.append(gallery)
    properties.append(part)
    sdt.append(properties)
    content = OxmlElement("w:sdtContent")
    for anchor, text in entries:
        p = para(doc, "", "TOC1")
        internal_link(p, anchor, text)
        content.append(p._p)
    sdt.append(content)
    doc.element.body.insert(len(doc.element.body) - 1, sdt)


def control(tag, text, number):
    """A citation control as Mendeley makes it."""
    sdt = OxmlElement("w:sdt")
    properties = OxmlElement("w:sdtPr")
    for name, value in (("w:tag", tag), ("w:id", str(number))):
        element = OxmlElement(name)
        element.set(qn("w:val"), value)
        properties.append(element)
    content = OxmlElement("w:sdtContent")
    content.append(_run(text))
    sdt.append(properties)
    sdt.append(content)
    return sdt


def mendeley_tag(*items):
    """The tag of a citation control of Mendeley Cite that cites these items."""
    data = {"citationID": "MENDELEY_CITATION_" + "-".join(i["id"] for i in items), "citationItems": [{"id": i["id"], "itemData": i} for i in items]}
    return "MENDELEY_CITATION_v3_" + base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()


def webextension(doc):
    """The part in which Mendeley Cite lists the citations of a document."""
    xml = ('<we:webextension xmlns:we="http://schemas.microsoft.com/office/webextensions/webextension/2010/11" id="{1}"><we:properties>'
           '<we:property name="MENDELEY_BIBLIOGRAPHY_IS_DIRTY" value="false"/><we:property name="MENDELEY_CITATIONS" value="[]"/>'
           '</we:properties></we:webextension>')
    part = Part(PackURI("/word/webextensions/webextension1.xml"), "application/vnd.ms-office.webextension+xml", xml.encode(), doc.part.package)
    doc.part.relate_to(part, "http://schemas.microsoft.com/office/2011/relationships/webextension")


def body_texts(doc):
    return ["".join(t.text or "" for t in p.iter(qn("w:t"))) for p in doc.element.body.iter(qn("w:p"))]


def save(doc, path):
    doc.save(path)
    return path


def clone(element):
    return copy.deepcopy(element)
