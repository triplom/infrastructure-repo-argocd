"""The form of the document (spec 012i), whatever its words: page numbers are fields, the front matter is numbered in lower roman without a restart and Chapter 1
starts on page 1; a heading has no space or colon at either end and stays with what follows it; no table floats and no caption is in a frame; the List of
Acronyms is that of acronyms.tsv; the references come before the appendices.
"""
import copy
import re

from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

import docxlib as L
from docxlib import Refused, w

HEADINGS = ("02CAPITULOSINICIAISEFINAIS", "05CAPTULO", "06TITULOCAPITULO", "07SECCAO", "08SUBSECO", "Heading1", "Heading2", "Heading3", "Heading4")
TYPED_NUMBER = re.compile(r"(?:\d+|[ivxl]+|\d+[ivxl]+)?", re.I)
ACRONYM_LIST = "list of acronyms"
ENTRY = re.compile(r"\s*[A-Za-z][\w/ ]*?\s*[-–—]\s+\S")


def element(tag, **attributes):
    e = OxmlElement(f"w:{tag}")
    for name, value in attributes.items():
        e.set(qn(f"w:{name}"), str(value))
    return e


def section_of(paragraph):
    return paragraph.find(f"{w('pPr')}/{w('sectPr')}") if paragraph.tag == w("p") else None


def empty(e):
    """A paragraph that holds nothing but, perhaps, a page break."""
    return e.tag == w("p") and not L.text_of(e).strip() and next(e.iter(w("drawing"), w("pict"), w("object"), w("bookmarkStart"), w("sectPr"), w("fldChar"), w("sdt")), None) is None


def split_before_chapter_one(body, first):
    """The List of Acronyms ends the front matter with a section break, in place of the page break before Chapter 1."""
    elements = list(body)
    breaks = [i for i in range(first) if section_of(elements[i]) is not None]
    if not breaks:
        return
    last = first - 1
    while empty(elements[last]):
        last -= 1
    if last == breaks[-1]:
        return
    between = elements[last + 1:first]
    if elements[last].tag != w("p") or section_of(elements[first - 1]) is not None:
        raise Refused("there is no place for the section break before Chapter 1")
    if not any(e.find(f"{w('pPr')}/{w('pageBreakBefore')}") is not None or e.find(f".//{w('br')}[@{w('type')}='page']") is not None for e in between):
        raise Refused("there is no page break just before Chapter 1 for the section break to take the place of")
    section = copy.deepcopy(section_of(elements[breaks[-1]]))
    for number in section.findall(w("pgNumType")):
        number.attrib.pop(w("start"), None)
    elements[last].get_or_add_pPr()._insert_sectPr(section)
    for e in between:
        body.remove(e)


def numbering(section):
    found = section.find(w("pgNumType"))
    if found is None:
        found = element("pgNumType")
        section.insert_element_before(found, "w:cols", "w:formProt", "w:vAlign", "w:noEndnote", "w:titlePg", "w:textDirection", "w:bidi", "w:rtlGutter", "w:docGrid",
                                      "w:printerSettings", "w:sectPrChange")
    return found


def page_field(part):
    """The footer says the page number with a field where it says it with typed text, or says nothing."""
    root = part.element
    if any("PAGE" in (t.text or "") for t in root.iter(w("instrText"))) or any("PAGE" in f.get(w("instr"), "") for f in root.iter(w("fldSimple"))):
        return
    words = "".join(t.text or "" for t in root.iter(w("t"))).strip()
    if not TYPED_NUMBER.fullmatch(words) or next(root.iter(w("drawing"), w("pict")), None) is not None:
        return
    paragraphs = list(root.iter(w("p")))
    target = next((p for p in paragraphs if L.text_of(p).strip()), paragraphs[0])
    look = next((r.find(w("rPr")) for r in target.iter(w("r")) if r.find(w("rPr")) is not None), None)
    for r in [r for p in paragraphs for r in p.findall(w("r"))]:
        r.getparent().remove(r)
    instruction = element("instrText")
    instruction.text = " PAGE \\* MERGEFORMAT "
    instruction.set(qn("xml:space"), "preserve")
    cached = element("t")
    cached.text = "1"
    for content in (element("fldChar", fldCharType="begin"), instruction, element("fldChar", fldCharType="separate"), cached, element("fldChar", fldCharType="end")):
        run = element("r")
        if look is not None:
            run.append(copy.deepcopy(look))
        run.append(content)
        target.append(run)


def references_first(document):
    """The ISCTE template puts the references after the conclusions: the list and its title go before the divider page of the appendices."""
    body = document.element.body
    found = L.chapter_map(list(body))
    if "references" not in found or "appendices" not in found or found["references"][0] < found["appendices"][0]:
        return
    elements = list(body)
    divider, moved = elements[found["appendices"][0]], elements[slice(*found["references"])]
    if any(section_of(e) is not None for e in moved):
        raise Refused("a section ends inside the reference list, which cannot be moved before the appendices")
    for e in moved:
        divider.addprevious(e)


def page_numbers(document):
    body = document.element.body
    found = L.chapter_map(list(body))
    if "1" not in found:
        return
    split_before_chapter_one(body, found["1"][0])
    first = L.chapter_map(list(body))["1"][0]
    sections = [(i, section_of(e)) for i, e in enumerate(body) if section_of(e) is not None]
    sections.append((len(body) - 1, body.find(w("sectPr"))))
    sections = [(i, s) for i, s in sections if s is not None]
    main = next(n for n, (i, _) in enumerate(sections) if i >= first)
    numbered = [n for n, (_, s) in enumerate(sections) if s.find(w("pgNumType")) is not None]
    if not numbered or numbered[0] >= main:
        return
    for n, (_, section) in enumerate(sections):
        if n == main:
            numbering(section).set(w("start"), "1")
            numbering(section).attrib.pop(w("fmt"), None)
        elif n > numbered[0]:
            for number in section.findall(w("pgNumType")):
                number.attrib.pop(w("start"), None)
                if n < main:
                    number.set(w("fmt"), "lowerRoman")
    for _, section in sections[numbered[0]:]:
        shown = {"default", "even"} | ({"first"} if section.find(w("titlePg")) is not None else set())
        for reference in section.findall(w("footerReference")):
            if reference.get(w("type")) in shown:
                page_field(document.part.rels[reference.get(qn("r:id"))].target_part)


def headings(document):
    for p in L.paragraphs(document.element.body):
        if p.contents or p.style not in HEADINGS or not L.text_of(p.element).strip():
            continue
        texts = list(p.element.iter(w("t")))
        whole = "".join(t.text or "" for t in texts)
        start = len(whole) - len(whole.lstrip())
        end = len(whole.rstrip().rstrip(":").rstrip())
        at = 0
        for t in texts:
            length = len(t.text or "")
            t.text = (t.text or "")[max(start - at, 0):max(end - at, 0)]
            t.set(qn("xml:space"), "preserve")
            at += length
        p.element.get_or_add_pPr().get_or_add_keepNext()


def unfloat(document):
    body = document.element.body
    for table in list(body.iter(w("tbl"))):
        properties = table.find(w("tblPr"))
        floating = None if properties is None else properties.find(w("tblpPr"))
        if floating is None:
            continue
        for gone in (floating, *properties.findall(w("tblOverlap"))):
            properties.remove(gone)
        for row in table.findall(w("tr")):
            row.get_or_add_trPr().append(element("cantSplit"))
        for p in table.iter(w("p")):
            p.get_or_add_pPr().get_or_add_keepNext()
    for frame in list(body.iter(w("framePr"))):
        frame.getparent().remove(frame)


def read_acronyms(path):
    entries = {}
    with open(path) as f:
        for n, line in enumerate(f.read().split("\n"), 1):
            if not line.strip() or line.startswith("#"):
                continue
            short, _, meaning = (part.strip() for part in line.partition("\t"))
            if not short or not meaning:
                raise Refused(f"acronyms.tsv:{n}: an entry is: acronym<TAB>meaning")
            if short in entries:
                raise Refused(f"acronyms.tsv:{n}: {short} is there twice")
            entries[short] = meaning
    if not entries:
        raise Refused("acronyms.tsv: there is no entry")
    return sorted(entries.items(), key=lambda entry: (entry[0].casefold(), entry[0]))


def acronyms(document, path):
    entries = read_acronyms(path)
    paragraphs = list(L.paragraphs(document.element.body))
    heading = next((p.element for p in paragraphs if not p.contents and p.chapter == "front" and p.text.strip().lower() == ACRONYM_LIST), None)
    if heading is None:
        raise Refused("acronyms.tsv: the thesis has no List of Acronyms")
    old, e = [], heading.getnext()
    while e is not None and e.tag == w("p") and L.chapter_start(e) is None and not empty(e):
        if not ENTRY.match(L.text_of(e)):
            raise Refused(f"the List of Acronyms has a paragraph that is not an entry: {L.text_of(e)[:40]!r}")
        old.append(e)
        if section_of(e) is not None:
            break
        e = e.getnext()
    if not old:
        raise Refused("the List of Acronyms has no entry to take the look from")
    looks = [L.canonical(x.pPr) if x.pPr is not None else "" for x in old]
    model = old[looks.index(max(looks, key=looks.count))]
    runs = [r for r in model.findall(w("r")) if L.text_of(r).strip()]
    bold = next((r.find(w("rPr")) for r in runs if r.find(f"{w('rPr')}/{w('b')}") is not None), None)
    plain = next((r.find(w("rPr")) for r in runs if r.find(f"{w('rPr')}/{w('b')}") is None), None)
    last = old[-1]
    for short, meaning in entries:
        new = element("p")
        if model.pPr is not None:
            new.append(copy.deepcopy(model.pPr))
            for section in new.pPr.findall(w("sectPr")):
                new.pPr.remove(section)
        for text, look in ((short, bold), (f" – {meaning}", plain)):
            run = element("r")
            if look is not None:
                run.append(copy.deepcopy(look))
            t = element("t")
            t.text = text
            t.set(qn("xml:space"), "preserve")
            run.append(t)
            new.append(run)
        last.addnext(new)
        last = new
    section = section_of(old[-1])
    if section is not None:
        last.get_or_add_pPr()._insert_sectPr(section)
    for e in old:
        heading.getparent().remove(e)
