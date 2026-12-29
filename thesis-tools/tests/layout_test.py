#!/usr/bin/env python3
"""Tests of the form of the document (spec 012i) on made-up documents: page numbers, headings, floating tables and the List of Acronyms.

usage: layout_test.py [--self-test]   (--self-test mutates a copy of the code one way at a time and requires the tests to fail for each)
"""
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.environ.get("THESIS_TOOLS_DIR", os.path.dirname(HERE))
sys.path[:0] = [CODE, HERE]

from docx import Document  # noqa: E402
from docx.opc.constants import RELATIONSHIP_TYPE as RT  # noqa: E402
from docx.oxml import OxmlElement  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402
from docx.parts.hdrftr import FooterPart  # noqa: E402

import build as B  # noqa: E402
import docxlib as L  # noqa: E402
import layout  # noqa: E402
import make_docs as M  # noqa: E402

MODULES = ("build", "docxlib", "chapters", "numbering", "audit", "edits", "layout", "bibliography")


def element(tag, **attributes):
    e = OxmlElement(f"w:{tag}")
    for name, value in attributes.items():
        e.set(qn(f"w:{name}"), str(value))
    return e


def section(doc, paragraph, footers, start=None, fmt=None, title_page=False):
    """Ends a section at `paragraph` (None: the body's last section). `footers`: {"default"|"even"|"first": typed text, "PAGE" for a field or "" for none}."""
    sect = element("sectPr")
    if paragraph is None:
        sect = doc.element.body.find(qn("w:sectPr"))
    else:
        paragraph._p.get_or_add_pPr().append(sect)
    for kind, content in footers.items():
        part = FooterPart.new(doc.part.package)
        reference = element("footerReference", type=kind)
        reference.set(qn("r:id"), doc.part.relate_to(part, RT.FOOTER))
        sect.insert(0, reference)
        p = part.element.find(qn("w:p"))
        if content == "PAGE":
            holder = M.new().add_paragraph()
            M.field(holder, "PAGE", "2")
            for r in holder._p.findall(qn("w:r")):
                p.append(r)
        else:
            for piece in content.split("+") if content else []:
                p.append(M._run(piece))
    number = element("pgNumType")
    if start is not None:
        number.set(qn("w:start"), str(start))
    if fmt:
        number.set(qn("w:fmt"), fmt)
    if number.attrib:
        sect.append(number)
    if title_page:
        sect.append(element("titlePg"))
    return sect


def thesis(acronyms=("AKS – Azure Kubernetes Service", "VM – Virtual Machine")):
    """A cover, two front sections that both start at 1, the List of Acronyms and Chapter 1 in one section that starts at 0, as v13 has them."""
    doc = M.new()
    if "Caption" not in {s.style_id for s in doc.styles}:
        doc.styles.add_style("Caption", 1)
    section(doc, M.para(doc, "Title"), {"default": ""})
    section(doc, M.para(doc, "Abstract"), {"even": "PAGE", "default": "PAGE"}, start=1, fmt="lowerRoman")
    section(doc, M.para(doc, "Contents"), {"even": "viii", "default": "ix"}, start=1, fmt="lowerRoman")
    M.para(doc, "List of Acronyms", "Heading 1")  # the style id is Heading1, as in v13
    for entry in acronyms:
        short, rest = entry.split(" ", 1)
        p = M.para(doc)
        p.paragraph_format.left_indent = -9525
        p.add_run(short).bold = True
        p.add_run(" " + rest)
    M.para(doc, "").paragraph_format.page_break_before = True
    M.chapter(doc, 1, "Introduction")
    M.heading(doc, " Objectives")
    p = M.para(doc, "Context", "Heading 4")
    p.add_run(":")
    M.para(doc, "Words that end in a colon:", "03NORMAL")
    section(doc, M.para(doc, "old one"), {"first": "1+xii", "even": "PAGE", "default": ""}, start=0, title_page=True)
    M.chapter(doc, 2, "Literature Review")
    M.para(doc, "old two")
    M.heading(doc, "References:")
    M.para(doc, "[1] A source")
    return doc


def sections(doc):
    return list(doc.element.body.iter(qn("w:sectPr")))


def numbering_of(sect):
    number = sect.find(qn("w:pgNumType"))
    return None if number is None else {k.split("}")[1]: v for k, v in number.attrib.items()}


def footers(doc, sect):
    """{kind: (typed words, holds a PAGE field)}."""
    out = {}
    for reference in sect.findall(qn("w:footerReference")):
        part = doc.part.related_parts[reference.get(qn("r:id"))]
        instructions = "".join(t.text or "" for t in part.element.iter(qn("w:instrText")))
        typed, depth = "", 0
        for r in part.element.iter(qn("w:r")):
            kinds = [c.get(qn("w:fldCharType")) for c in r.findall(qn("w:fldChar"))]
            depth += kinds.count("begin") - kinds.count("end")
            if depth == 0:
                typed += L.text_of(r)
        out[reference.get(qn("w:type"))] = (typed, "PAGE" in instructions)
    return out


def words(doc):
    return [L.text_of(p) for p in doc.element.body.iter(qn("w:p"))]


def paragraph(doc, text):
    return next(p for p in doc.element.body.iter(qn("w:p")) if L.text_of(p) == text)


class PageNumbers(unittest.TestCase):
    def setUp(self):
        self.doc = thesis()
        layout.page_numbers(self.doc)

    def test_a_typed_page_number_becomes_a_field(self):
        for sect in sections(self.doc)[1:]:
            for kind, found in footers(self.doc, sect).items():
                self.assertEqual(found, ("", True), f"{kind} of {numbering_of(sect)}")

    def test_the_footer_of_the_cover_stays_empty(self):
        self.assertEqual(footers(self.doc, sections(self.doc)[0]), {"default": ("", False)})

    def test_the_front_matter_is_numbered_without_a_restart(self):
        front = [numbering_of(s) for s in sections(self.doc)[1:4]]
        self.assertEqual(front, [{"start": "1", "fmt": "lowerRoman"}, {"fmt": "lowerRoman"}, {"fmt": "lowerRoman"}])

    def test_chapter_one_starts_a_section_on_page_one(self):
        last = paragraph(self.doc, "VM – Virtual Machine")
        self.assertIsNotNone(last.find(f"{qn('w:pPr')}/{qn('w:sectPr')}"))
        following = last.getnext()
        self.assertEqual(L.text_of(following), "CHAPTER 1")
        self.assertEqual(numbering_of(sections(self.doc)[4]), {"start": "1"})

    def test_what_holds_something_is_not_taken_for_the_page_break(self):
        doc = thesis()
        M.bookmark(next(p for p in doc.paragraphs if p.paragraph_format.page_break_before), "_Ref_here", 7)
        with self.assertRaises(L.Refused) as r:
            layout.page_numbers(doc)
        self.assertIn("Chapter 1", str(r.exception))


class Headings(unittest.TestCase):
    def test_a_heading_loses_its_spaces_and_colon_and_stays_with_the_next_paragraph(self):
        doc = thesis()
        layout.headings(doc)
        for text in ("Objectives", "Context", "References", "Introduction"):
            self.assertIsNotNone(paragraph(doc, text).find(f"{qn('w:pPr')}/{qn('w:keepNext')}"), text)
        self.assertIn("Words that end in a colon:", words(doc))
        self.assertIsNone(paragraph(doc, "Words that end in a colon:").find(f"{qn('w:pPr')}/{qn('w:keepNext')}"))


class Unfloat(unittest.TestCase):
    def test_a_floating_table_and_its_framed_caption_are_set_in_the_text(self):
        doc = M.new()
        other = doc.add_table(rows=1, cols=1)
        other.cell(0, 0).text = "stays"
        table = doc.add_table(rows=2, cols=1)
        for n, row in enumerate(table.rows):
            row.cells[0].text = f"row {n}"
        table._tbl.tblPr.append(element("tblpPr", vertAnchor="text", tblpY=127))
        caption = M.para(doc, "Table 1 - Roadmap")
        caption._p.get_or_add_pPr().insert(0, element("framePr", wrap="around", y=7452))
        layout.unfloat(doc)
        self.assertEqual(list(doc.element.body.iter(qn("w:tblpPr"), qn("w:framePr"))), [])
        rows = table._tbl.findall(qn("w:tr"))
        self.assertTrue(all(row.find(f"{qn('w:trPr')}/{qn('w:cantSplit')}") is not None for row in rows))
        self.assertTrue(all(p.find(f"{qn('w:pPr')}/{qn('w:keepNext')}") is not None for p in table._tbl.iter(qn("w:p"))))
        self.assertEqual(list(other._tbl.iter(qn("w:keepNext"), qn("w:cantSplit"))), [])


class Acronyms(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = os.path.join(self.dir, "acronyms.tsv")

    def apply(self, content, doc=None):
        with open(self.path, "w") as f:
            f.write(content)
        doc = doc or thesis()
        layout.acronyms(doc, self.path)
        return doc

    def test_the_list_is_that_of_the_file_in_order_and_in_the_look_of_v13(self):
        doc = self.apply("# a comment\nVM\tVirtual Machine\ncd\tsmall letters\nAPI\tApplication Programming Interface\n")
        listed = words(doc)
        start = listed.index("List of Acronyms")
        self.assertEqual(listed[start + 1:start + 5], ["API – Application Programming Interface", "cd – small letters", "VM – Virtual Machine", ""])
        entry = paragraph(doc, "API – Application Programming Interface")
        self.assertIsNotNone(entry.find(f"{qn('w:pPr')}/{qn('w:ind')}"))
        self.assertEqual([(L.text_of(r), r.find(f"{qn('w:rPr')}/{qn('w:b')}") is not None) for r in entry.findall(qn("w:r"))],
                         [("API", True), (" – Application Programming Interface", False)])

    def test_an_entry_given_twice_or_without_its_meaning_is_refused(self):
        for content, said in (("VM\tVirtual Machine\nVM\tanother\n", "acronyms.tsv:2"), ("VM\n", "acronyms.tsv:1"), ("VM\t \n", "acronyms.tsv:1"),
                              ("# nothing\n", "no entry")):
            with self.assertRaises(L.Refused) as r:
                self.apply(content)
            self.assertIn(said, str(r.exception))

    def test_a_paragraph_that_is_not_an_entry_is_not_dropped(self):
        with self.assertRaises(L.Refused) as r:
            self.apply("VM\tVirtual Machine\n", thesis(("AKS – Azure Kubernetes Service", "Words between the entries")))
        self.assertIn("Words between", str(r.exception))


def with_appendices():
    """thesis() with the divider page and an appendix between Chapter 2 and the references, as v13 has them."""
    doc = thesis()
    title = next(p for p in doc.paragraphs if p.text == "References:")
    for text, style in (("Appendices", "02CAPITULOSINICIAISEFINAIS"), ("Appendix A — Scripts", "06TITULOCAPITULO"), ("a listing", None)):
        title._p.addprevious(M.para(doc, text, style)._p)
    return doc


class References(unittest.TestCase):
    def test_the_list_comes_before_the_divider_of_the_appendices(self):
        doc = with_appendices()
        layout.references_first(doc)
        self.assertEqual(words(doc)[-6:], ["old two", "References:", "[1] A source", "Appendices", "Appendix A — Scripts", "a listing"])
        self.assertEqual(doc.element.body[-1].tag, qn("w:sectPr"))
        layout.references_first(doc)
        self.assertEqual(words(doc)[-5:], ["References:", "[1] A source", "Appendices", "Appendix A — Scripts", "a listing"])

    def test_without_appendices_nothing_moves(self):
        doc = thesis()
        before = words(doc)
        layout.references_first(doc)
        self.assertEqual(words(doc), before)

    def test_a_section_that_ends_in_the_list_is_refused(self):
        doc = with_appendices()
        M.section_break(next(p for p in doc.paragraphs if p.text == "[1] A source"))
        with self.assertRaises(L.Refused):
            layout.references_first(doc)


class Built(unittest.TestCase):
    def test_a_build_with_a_text_gives_the_form_and_records_the_list(self):
        directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, directory)
        text, out = os.path.join(directory, "text"), os.path.join(directory, "out")
        os.makedirs(text)
        for name, content in (("acronyms.tsv", "VM\tVirtual Machine\n"), ("edits.md", "@ 1 | old one\n- old\n+ new\n")):
            with open(os.path.join(text, name), "w") as f:
                f.write(content)
        base = M.save(thesis(), os.path.join(directory, "thesis-v13.docx"))
        source = M.new()
        M.chapter(source, 2, "Literature Review")
        M.para(source, "new two")
        M.heading(source, "References:")
        M.para(source, "[1] A source")
        manifest = B.build(base, M.save(source, os.path.join(directory, "extract.docx")), out, ("2", "references"), text=text)
        doc = Document(os.path.join(out, "thesis-v14.docx"))
        self.assertIn("acronyms.tsv", manifest["text"]["files"])
        self.assertNotIn("AKS – Azure Kubernetes Service", words(doc))
        self.assertIn("Objectives", words(doc))
        self.assertIn("new one", words(doc))
        self.assertEqual(numbering_of(sections(doc)[4]), {"start": "1"})

    def test_a_build_with_a_text_puts_the_references_before_the_appendices(self):
        directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, directory)
        text, out = os.path.join(directory, "text"), os.path.join(directory, "out")
        os.makedirs(text)
        with open(os.path.join(text, "edits.md"), "w") as f:
            f.write("@ 1 | old one\n- old\n+ new\n")
        base = M.save(with_appendices(), os.path.join(directory, "thesis-v13.docx"))
        source = M.new()
        M.chapter(source, 2, "Literature Review")
        M.para(source, "new two [1]")
        M.heading(source, "References:")
        M.para(source, "[1] A source")
        B.build(base, M.save(source, os.path.join(directory, "extract.docx")), out, ("2", "references"), text=text)
        found = words(Document(os.path.join(out, "thesis-v14.docx")))
        self.assertLess(next(i for i, t in enumerate(found) if "A source" in t), found.index("Appendices"))


DEFECTS = (
    ("layout", "typed page numbers stay", "if not TYPED_NUMBER.fullmatch(words) or", "if words or"),
    ("layout", "an empty footer stays empty", "if not TYPED_NUMBER.fullmatch(words) or", "if not words or not TYPED_NUMBER.fullmatch(words) or"),
    ("layout", "the cover gets a number", "for _, section in sections[numbered[0]:]:", "for _, section in sections:"),
    ("layout", "a first footer without a title page is left", 'shown = {"default", "even"} | ({"first"} if', 'shown = {"default", "even"} | (set() if'),
    ("layout", "the front matter restarts", "                number.attrib.pop(w(\"start\"), None)\n                if n < main:", "                if n < main:"),
    ("layout", "chapter 1 counts from where the lists stop", 'numbering(section).set(w("start"), "1")', 'numbering(section).set(w("start"), "0")'),
    ("layout", "there is no section before chapter 1", "    split_before_chapter_one(body, found[\"1\"][0])\n", ""),
    ("layout", "anything may be taken for the page break", "while empty(elements[last]):", "while not L.text_of(elements[last]).strip():"),
    ("layout", "the colon of a heading stays", '.rstrip().rstrip(":").rstrip())', ".rstrip())"),
    ("layout", "a heading may end a page", "p.element.get_or_add_pPr().get_or_add_keepNext()\n\n\ndef unfloat", "pass\n\n\ndef unfloat"),
    ("layout", "body text is trimmed", "p.style not in HEADINGS or", "False or"),
    ("layout", "a table stays floating", "properties.remove(gone)", "pass"),
    ("layout", "a caption stays framed", "frame.getparent().remove(frame)", "pass"),
    ("layout", "a row may split", 'row.get_or_add_trPr().append(element("cantSplit"))', "pass"),
    ("layout", "the list is in the order of the file", "return sorted(entries.items(), key=lambda entry: (entry[0].casefold(), entry[0]))", "return list(entries.items())"),
    ("layout", "an entry may be given twice", "if short in entries:", "if False:"),
    ("layout", "an entry may have no meaning", "if not short or not meaning:", "if not short:"),
    ("layout", "other paragraphs of the list are dropped", "if not ENTRY.match(L.text_of(e)):", "if False:"),
    ("build", "the list is not written", "layout.acronyms(document, listing)", "pass"),
    ("build", "the headings are left", "layout.headings(document)", "pass"),
    ("layout", "the references stay last", "    for e in moved:\n        divider.addprevious(e)", "    for e in moved:\n        pass"),
    ("layout", "a section break moves with the list", "if any(section_of(e) is not None for e in moved):", "if False:"),
    ("build", "the references are not moved", "layout.references_first(document)", "pass"),
    ("chapters", "the list is not recorded", '("references.tsv", "edits.md", "acronyms.tsv", "bibliography.tsv")', '("references.tsv", "edits.md", "bibliography.tsv")'),
)

if __name__ == "__main__":
    if "--self-test" in sys.argv:
        import selftest
        sys.exit(selftest.self_test("layout", __file__, CODE, MODULES, DEFECTS))
    unittest.main()
