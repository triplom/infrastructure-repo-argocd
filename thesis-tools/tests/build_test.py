#!/usr/bin/env python3
"""Tests of thesis-tools/build.py (spec 012) on made-up documents: what is taken from the source, what stays as in the base, and what is refused.

usage: build_test.py [--self-test]   (--self-test mutates a copy of the code one way at a time and requires the tests to fail for each)
"""
import contextlib
import hashlib
import io
import json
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

import build as B  # noqa: E402
import docxlib as L  # noqa: E402
import make_docs as M  # noqa: E402

MODULES = ("build", "docxlib", "chapters", "numbering", "edits", "layout", "bibliography")
TAKE = ("2", "3", "references")
FAKE_POWERSHELL = """#!{python}
import os, shutil, sys
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
TEMP = {temp!r}
args = sys.argv[1:]
if "-Command" in args:
    print(TEMP)
    sys.exit(0)
script = args.index("-File") + 1
assert os.path.isfile(args[script]) and args[script].endswith("word.ps1"), "the script of Word is not there"
a = dict(zip(args[script + 1::2], args[script + 2::2]))
{body}
print("Microsoft Word 16.0.1")
"""
SAVES = 'shutil.copyfile(a["-Source"], a["-Updated"])\n'
PDF = 'open(a["-Pdf"], "w").write("pdf")\n'


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def base_document():
    doc = M.new()
    M.para(doc, "Acknowledgements", "02CAPITULOSINICIAISEFINAIS")
    M.contents(doc, [("_Toc1", "Literature Review 3")])
    M.chapter(doc, 1, "Introduction")
    M.para(doc, "kept one [1]")
    M.chapter(doc, 2, "Literature Review")
    M.para(doc, "old two")
    M.image(doc, 10)
    M.external_link(doc, M.para(doc, "old link "), "https://old.example/", "old")
    M.chapter(doc, 3, "Methodology")
    M.para(doc, "old three")
    M.section_break(M.para(doc, "old end of three"), start=1)
    M.chapter(doc, 4, "Proposed Solution")
    M.para(doc, "kept four")
    M.image(doc, 20)
    M.external_link(doc, M.para(doc, "kept link "), "https://kept.example/", "kept")
    M.heading(doc, "Appendix A — Scripts")
    M.para(doc, "kept appendix")
    M.heading(doc, "References:")
    M.para(doc, "[1] old entry")
    return doc


def source_document():
    doc = M.new()
    M.chapter(doc, 1, "Introduction")
    M.para(doc, "a note of the extract, never taken")
    M.chapter(doc, 2, "Literature Review")
    M.para(doc, "new two [2]")
    M.image(doc, 30)
    M.external_link(doc, M.para(doc, "new link "), "https://new.example/", "new")
    M.chapter(doc, 3, "Methodology")
    M.para(doc, "new three")
    M.heading(doc, "References:")
    M.bookmark(M.para(doc, "[1] new entry"), "_ref_1", 501)
    M.bookmark(M.para(doc, "[2] another entry"), "_ref_2", 502)
    return doc


def images(doc):
    """The bytes of every picture of the body, in order."""
    return [doc.part.rels[b.get(qn("r:embed"))].target_part.blob for b in doc.element.body.iter(qn("a:blip"))]


def links(doc):
    return [doc.part.rels[h.get(qn("r:id"))].target_ref for h in doc.element.body.iter(qn("w:hyperlink")) if h.get(qn("r:id"))]


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.base = os.path.join(self.dir, "thesis-v13.docx")
        self.source = os.path.join(self.dir, "extract.docx")
        self.out = os.path.join(self.dir, "out")

    def make(self, base=None, source=None):
        M.save(base or base_document(), self.base)
        M.save(source or source_document(), self.source)

    def build(self, base=None, source=None, **options):
        self.make(base, source)
        manifest = B.build(self.base, self.source, self.out, TAKE, **options)
        return manifest, Document(os.path.join(self.out, "thesis-v14.docx"))

    def refused(self, words, base=None, source=None, take=TAKE):
        self.make(base, source)
        with self.assertRaises(B.Refused) as r:
            B.build(self.base, self.source, self.out, take)
        self.assertIn(words, str(r.exception))
        self.assertFalse(os.path.exists(os.path.join(self.out, "thesis-v14.docx")), "a refused build writes no document")


class Chapters(unittest.TestCase):
    def test_the_chapters_are_found(self):
        doc = M.new()
        M.para(doc, "front")
        M.chapter(doc, 1, "Introduction")
        M.para(doc, "", "05CAPTULO")
        M.para(doc, "", "06TITULOCAPITULO")
        M.para(doc, "Chapter 2", "05CAPTULO")
        M.para(doc, "Literature Review", "06TITULOCAPITULO")
        M.heading(doc, "Appendix B — Workflows")
        M.heading(doc, "References:")
        M.para(doc, "[1] x")
        found = L.chapter_map(list(doc.element.body))
        self.assertEqual(list(found), ["1", "2", "appendix-b", "references"])
        self.assertEqual(found["1"], (1, 5))
        self.assertEqual(found["2"], (5, 7))
        self.assertEqual(found["references"], (8, 10), "the last chapter ends before the section of the body")

    def test_a_chapter_twice_is_refused(self):
        doc = M.new()
        M.chapter(doc, 2, "a")
        M.chapter(doc, 2, "b")
        with self.assertRaises(ValueError):
            L.chapter_map(list(doc.element.body))


class Transplant(Case):
    def test_the_named_chapters_come_from_the_source(self):
        _, out = self.build()
        texts = M.body_texts(out)
        for new in ("new two [2]", "new three", "[1] new entry", "[2] another entry"):
            self.assertIn(new, texts)
        for old in ("old two", "old three", "old end of three", "[1] old entry"):
            self.assertNotIn(old, texts)
        self.assertNotIn("a note of the extract, never taken", texts)
        self.assertEqual(list(L.chapter_map(list(out.element.body))), ["1", "2", "3", "4", "appendix-a", "references"])

    def test_everything_else_is_the_base_unchanged(self):
        _, out = self.build()
        before = Document(self.base)

        def outside(doc):
            body = list(doc.element.body)
            taken = [i for key, (a, b) in L.chapter_map(body).items() if key in TAKE for i in range(a, b)]
            return [L.canonical(e) for i, e in enumerate(body) if i not in taken]
        self.assertEqual(outside(out), outside(before))

    def test_the_base_is_not_written(self):
        self.make()
        before = sha(self.base), sha(self.source)
        B.build(self.base, self.source, self.out, TAKE)
        self.assertEqual((sha(self.base), sha(self.source)), before)
        self.assertNotEqual(sha(os.path.join(self.out, "thesis-v14.docx")), before[0])

    def test_the_section_break_stays_at_the_end_of_chapter_three(self):
        _, out = self.build()
        body = list(out.element.body)
        start, end = L.chapter_map(body)["3"]
        breaks = [i for i, e in enumerate(body) if e.tag == qn("w:p") and e.find(f"{qn('w:pPr')}/{qn('w:sectPr')}") is not None]
        self.assertEqual(breaks, [end - 1])
        self.assertEqual(L.text_of(body[end - 1]), "new three")
        self.assertEqual(body[end - 1].find(f"{qn('w:pPr')}/{qn('w:sectPr')}/{qn('w:pgNumType')}").get(qn("w:start")), "1")

    def test_a_chapter_ending_in_a_table_keeps_its_break(self):
        source = source_document()
        table = source.add_table(rows=1, cols=1)
        table.cell(0, 0).text = "cell"
        heading = [p for p in source.paragraphs if p.text == "References:"][0]
        heading._p.addprevious(table._tbl)
        _, out = self.build(source=source)
        body = list(out.element.body)
        end = L.chapter_map(body)["3"][1]
        self.assertIsNotNone(body[end - 1].find(f"{qn('w:pPr')}/{qn('w:sectPr')}"))
        self.assertEqual(body[end - 2].tag, qn("w:tbl"))

    def test_two_section_breaks_in_a_replaced_chapter_are_refused(self):
        base = base_document()
        M.section_break([p for p in base.paragraphs if p.text == "old three"][0])
        self.refused("section breaks", base=base)

    def test_a_section_break_in_the_source_is_refused(self):
        source = source_document()
        M.section_break([p for p in source.paragraphs if p.text == "new three"][0])
        self.refused("section break", source=source)

    def test_images_come_with_their_bytes(self):
        _, out = self.build()
        self.assertEqual(images(out), [M.png(30), M.png(20)])
        blobs = [p.blob for p in out.part.package.iter_parts() if str(p.partname).startswith("/word/media/")]
        self.assertNotIn(M.png(10), blobs, "the picture of a removed chapter does not stay in the file")

    def test_drawing_numbers_stay_unique(self):
        base = base_document()
        kept = [e for e in base.element.body.iter(qn("wp:docPr"))][-1]
        kept.set("id", "1")
        _, out = self.build(base=base)
        numbers = [d.get("id") for d in out.element.body.iter(qn("wp:docPr"))]
        self.assertEqual(len(numbers), len(set(numbers)))

    def test_links_come_with_their_address(self):
        _, out = self.build()
        self.assertEqual(links(out), ["https://new.example/", "https://kept.example/"])
        targets = [r.target_ref for r in out.part.rels.values() if r.reltype == RT.HYPERLINK]
        self.assertNotIn("https://old.example/", targets)

    def test_a_relationship_of_another_kind_is_refused(self):
        source = source_document()
        styles = [i for i, r in source.part.rels.items() if r.reltype == RT.STYLES][0]
        element = OxmlElement("w:object")
        element.set(qn("r:id"), styles)
        [p for p in source.paragraphs if p.text == "new three"][0]._p.append(element)
        self.refused("relationship", source=source)

    def test_a_missing_style_is_refused(self):
        source = source_document()
        source.styles.add_style("OnlyHere", 1)
        M.para(source, "styled", "OnlyHere")
        heading = [p for p in source.paragraphs if p.text == "References:"][0]
        heading._p.addprevious(source.paragraphs[-1]._p)
        self.refused("OnlyHere", source=source)

    def test_a_different_list_numbering_is_refused(self):
        source = source_document()
        p = M.numbered(source, "item", 1)
        [q for q in source.paragraphs if q.text == "new three"][0]._p.addnext(p._p)
        numbering = source.part.numbering_part.element
        abstract = numbering.find(qn("w:num")).find(qn("w:abstractNumId")).get(qn("w:val"))
        level = [a for a in numbering.findall(qn("w:abstractNum")) if a.get(qn("w:abstractNumId")) == abstract][0].find(qn("w:lvl"))
        level.find(qn("w:lvlText")).set(qn("w:val"), "changed")
        self.refused("numbering", source=source)

    def test_comments_and_notes_are_refused(self):
        for tag in ("w:commentReference", "w:footnoteReference"):
            source = source_document()
            element = OxmlElement(tag)
            element.set(qn("w:id"), "1")
            [p for p in source.paragraphs if p.text == "new three"][0]._p.append(element)
            self.refused("comment or note", source=source)

    def test_a_bookmark_that_exists_is_refused(self):
        base = base_document()
        M.bookmark([p for p in base.paragraphs if p.text == "kept four"][0], "_ref_1", 7)
        self.refused("_ref_1", base=base)

    def test_a_chapter_that_is_missing_is_refused(self):
        self.refused("chapter 5", take=("5",))


def numbered_base():
    doc = M.new()
    M.chapter(doc, 1, "Introduction")
    M.caption(doc, "Table", 1, "Roadmap")
    M.chapter(doc, 2, "Literature Review")
    M.para(doc, "old two")
    M.chapter(doc, 3, "Methodology")
    M.para(doc, "old three")
    M.chapter(doc, 4, "Proposed Solution")
    M.caption(doc, "Figure", 7, "Pipeline")
    M.caption(doc, "Table", 2, "Principles")
    M.heading(doc, "References:")
    M.para(doc, "[1] old entry")
    return doc


def numbered_source(*more):
    """Chapters 2 and 3 as the extract has them: numbers typed by hand, with letters, beside numbers of fields."""
    doc = M.new()
    M.chapter(doc, 1, "Introduction")
    M.para(doc, "note")
    M.chapter(doc, 2, "Literature Review")
    M.para(doc, "Table 1a - Studies", "Caption")
    p = M.para(doc, "As Table ")
    p.add_run("1a").italic = True
    p.add_run(" and Table 2 show, see Table 2 of [51].")
    M.para(doc, "Table 1b - Metrics (Table 6 of [51])", "Caption")
    M.para(doc, "Tables 1a and 1b, Figure 8 and Figure 8a.")
    M.field(M.para(doc, "shown in "), "REF _Ref_elsewhere \\h", "Table 2")
    for text, style in more:
        M.para(doc, text, style)
    M.chapter(doc, 3, "Methodology")
    M.caption(doc, "Table", 2, "Strings")
    M.para(doc, "Figure 8a - Hits", "Caption")
    M.caption(doc, "Figure", 8, "PRISMA")
    M.heading(doc, "References:")
    M.para(doc, "[1] new entry")
    return doc


def instructions(paragraph):
    return [i.text.strip() for i in paragraph.iter(qn("w:instrText"))]


class Numbers(Case):
    def found(self, doc, start):
        return next(p for p in doc.element.body.iter(qn("w:p")) if L.text_of(p).startswith(start))

    def test_captions_are_numbered_by_fields_in_the_order_of_the_document(self):
        _, out = self.build(numbered_base(), numbered_source())
        captions = [p for p in out.element.body.iter(qn("w:p")) if L.style_of(p) == "Caption"]
        self.assertEqual([L.text_of(p) for p in captions],
                         ["Table 1 - Roadmap", "Table 2 - Studies", "Table 3 - Metrics (Table 6 of [51])", "Table 4 - Strings", "Figure 1 - Hits",
                          "Figure 2 - PRISMA", "Figure 3 - Pipeline", "Table 5 - Principles"])
        for p in captions:
            self.assertEqual([i.split()[0] for i in instructions(p)], ["SEQ"], L.text_of(p))

    def test_typed_names_follow_their_captions(self):
        _, out = self.build(numbered_base(), numbered_source())
        first = self.found(out, "As Table")
        self.assertEqual(L.text_of(first), "As Table 2 and Table 4 show, see Table 2 of [51].")
        self.assertEqual(L.text_of(self.found(out, "Tables ")), "Tables 2 and 3, Figure 2 and Figure 1.")
        targets = [i.split()[1] for i in instructions(first)]
        self.assertEqual([i.split()[0] for i in instructions(first)], ["REF", "REF"])
        marked = {m.get(qn("w:name")): m.getparent() for m in out.element.body.iter(qn("w:bookmarkStart"))}
        self.assertEqual([L.text_of(marked[t]) for t in targets], ["Table 2 - Studies", "Table 4 - Strings"])
        number = next(r for r in first.iter(qn("w:r")) if L.text_of(r) == "2")
        self.assertIsNotNone(number.find(f"{qn('w:rPr')}/{qn('w:i')}"), "the number keeps the look of the typed one")

    def test_a_name_keeps_its_number_when_word_makes_the_fields_again(self):
        _, out = self.build(numbered_base(), numbered_source())
        body = out.element.body
        ends = {e.get(qn("w:id")): e for e in body.iter(qn("w:bookmarkEnd"))}
        marks = [m for m in body.iter(qn("w:bookmarkStart")) if m.get(qn("w:name")).startswith("_Ref_typed_")]
        self.assertEqual(len(marks), 5)  # Word replaces the result of a field, and a bookmark inside it goes with it
        for mark in marks:
            edges = (mark.getnext(), ends[mark.get(qn("w:id"))].getprevious())
            self.assertEqual([c.get(qn("w:fldCharType")) for edge in edges for c in edge.iter(qn("w:fldChar"))], ["begin", "end"])

    def test_a_bookmark_goes_around_a_simple_field(self):
        source = numbered_source(("Table ", "Caption"))
        caption = next(p for p in source.paragraphs if p.text == "Table ")
        simple = OxmlElement("w:fldSimple")
        simple.set(qn("w:instr"), " SEQ Table \\* ARABIC ")
        simple.append(caption.add_run("9")._r)
        caption._p.append(simple)
        caption.add_run(" - Simple")
        _, out = self.build(numbered_base(), source)
        marks = [m for m in out.element.body.iter(qn("w:bookmarkStart")) if m.get(qn("w:name")).startswith("_Ref_typed_")]
        self.assertEqual(len([m for m in marks if m.getnext().tag == qn("w:fldSimple")]), 1)

    def test_a_name_that_is_already_a_field_stays(self):
        _, out = self.build(numbered_base(), numbered_source())
        shown = self.found(out, "shown in ")
        self.assertEqual((L.text_of(shown), instructions(shown)), ("shown in Table 2", ["REF _Ref_elsewhere \\h"]))

    def test_names_are_taken_after_the_edits(self):
        text = os.path.join(self.dir, "text")
        os.makedirs(text)
        with open(os.path.join(text, "edits.md"), "w") as f:
            f.write("@ 2 | As Table\n- Table 1a and\n+ Table 1a, then\n")
        _, out = self.build(numbered_base(), numbered_source(), text=text)
        self.assertEqual(L.text_of(self.found(out, "As Table")), "As Table 2, then Table 4 show, see Table 2 of [51].")

    def test_a_letter_that_no_caption_has_is_refused(self):
        self.refused("names no", numbered_base(), numbered_source(("See Table 9z.", None)))

    def test_two_captions_with_one_number_are_refused(self):
        self.refused("twice", numbered_base(), numbered_source(("Table 1a - Again", "Caption")))


class Outputs(Case):
    def test_two_builds_give_the_same_file(self):
        self.build()
        first = sha(os.path.join(self.out, "thesis-v14.docx"))
        other = os.path.join(self.dir, "again")
        real = B.zipfile.time.time
        B.zipfile.time.time = lambda: real() + 100000
        try:
            B.build(self.base, self.source, other, TAKE)
        finally:
            B.zipfile.time.time = real
        self.assertEqual(sha(os.path.join(other, "thesis-v14.docx")), first)

    def test_an_edited_output_is_not_overwritten(self):
        self.build()
        path = os.path.join(self.out, "thesis-v14.docx")
        B.build(self.base, self.source, self.out, TAKE)
        doc = Document(path)
        M.para(doc, "typed in Word")
        doc.save(path)
        edited = sha(path)
        with self.assertRaises(B.Refused):
            B.build(self.base, self.source, self.out, TAKE)
        self.assertEqual(sha(path), edited)
        B.build(self.base, self.source, self.out, TAKE, force=True)
        self.assertNotEqual(sha(path), edited)

    def test_an_output_without_a_manifest_is_not_overwritten(self):
        self.build()
        os.remove(os.path.join(self.out, "manifest.json"))
        with self.assertRaises(B.Refused):
            B.build(self.base, self.source, self.out, TAKE)

    def test_the_output_is_never_an_input(self):
        self.make()
        source = os.path.join(self.dir, "thesis-v14.docx")
        shutil.copy(self.source, source)
        before = sha(source)
        with self.assertRaises(B.Refused):
            B.build(self.base, source, self.dir, TAKE, force=True)
        self.assertEqual(sha(source), before)

    def test_the_manifest_has_hashes_and_counts_and_no_names(self):
        manifest, _ = self.build()
        with open(os.path.join(self.out, "manifest.json")) as f:
            text = f.read()
        self.assertEqual(json.loads(text), manifest)
        self.assertEqual(manifest["base"]["sha256"], sha(self.base))
        self.assertEqual(manifest["source"]["sha256"], sha(self.source))
        self.assertEqual(manifest["output"]["sha256"], sha(os.path.join(self.out, "thesis-v14.docx")))
        self.assertEqual(manifest["chapters_taken"], list(TAKE))
        self.assertEqual((manifest["counts"]["base"]["pictures"], manifest["counts"]["output"]["pictures"]), (2, 2))
        self.assertGreater(manifest["counts"]["output"]["paragraphs"], 0)
        for private in ("thesis", "extract.docx", self.dir, "new two", "kept one"):
            self.assertNotIn(private, text)

    def test_the_text_difference(self):
        self.build()
        with open(os.path.join(self.out, "text-diff.txt")) as f:
            lines = f.read().splitlines()
        self.assertIn("-old two", lines)
        self.assertIn("+new two [2]", lines)
        self.assertNotIn("-kept four", lines)

    def fake_word(self, body=SAVES + PDF):
        """A powershell.exe whose "Word" runs `body` in place of word.ps1, and a wslpath that leaves paths as they are."""
        temp = os.path.join(self.dir, "windows-temp")
        os.makedirs(temp, exist_ok=True)
        for name, text in (("powershell.exe", FAKE_POWERSHELL.format(python=sys.executable, temp=temp, body=body)), ("wslpath", '#!/bin/sh\necho "$2"\n')):
            path = os.path.join(self.dir, name)
            with open(path, "w") as f:
                f.write(text)
            os.chmod(path, 0o755)
        if self.dir not in os.environ["PATH"].split(os.pathsep):
            self.addCleanup(os.environ.__setitem__, "PATH", os.environ["PATH"])
            os.environ["PATH"] = self.dir + os.pathsep + os.environ["PATH"]
        return os.path.join(self.dir, "powershell.exe")

    def test_word_makes_the_lists_and_renders_the_pdf(self):
        body = SAVES + PDF + 'd = Document(a["-Updated"])\n[p for p in d.element.body.iter(qn("w:t")) if p.text == "Literature Review 3"][0].text = "Literature Review 9"\nd.save(a["-Updated"])\n'
        manifest, out = self.build(powershell=self.fake_word(body))
        self.assertIn("Literature Review 9", B.texts(out), "the document Word saved is the one delivered")
        self.assertTrue(os.path.isfile(os.path.join(self.out, "thesis-v14.pdf")))
        self.assertEqual(manifest["tool"]["office"], "Microsoft Word 16.0.1")
        self.assertEqual(manifest["output"]["sha256"], sha(os.path.join(self.out, "thesis-v14.docx")))
        alone = B.build(self.base, self.source, os.path.join(self.dir, "alone"), TAKE)
        self.assertEqual(manifest["output"]["sha256_before_word"], alone["output"]["sha256"])
        self.assertEqual(os.listdir(os.path.join(self.dir, "windows-temp")), [], "no copy of the thesis stays in Windows")
        self.assertEqual(sorted(os.listdir(self.out)), ["manifest.json", "text-diff.txt", "thesis-v14.docx", "thesis-v14.pdf"])

    def test_a_word_that_changes_more_than_the_lists_is_refused(self):
        changes = {"text": '[t for t in d.element.body.iter(qn("w:t")) if t.text == "kept four"][0].text = "Error! Reference source not found."',
                   "pictures": 'b = next(d.element.body.iter(qn("a:blip")))\nb.getparent().remove(b)',
                   "section breaks": 's = d.element.body.find(qn("w:p") + "/" + qn("w:pPr") + "/" + qn("w:sectPr"))\ns.getparent().remove(s)',
                   "tables": "d.add_table(1, 1)",
                   "Mendeley citations": 't = OxmlElement("w:tag")\nt.set(qn("w:val"), "MENDELEY_CITATION_v3_x")\nd.element.body[0].append(t)'}
        for what, change in changes.items():
            with self.subTest(what):
                body = SAVES + PDF + 'd = Document(a["-Updated"])\n' + change + '\nd.save(a["-Updated"])\n'
                with self.assertRaisesRegex(B.Refused, what):
                    self.build(powershell=self.fake_word(body))
                self.assertEqual(os.listdir(self.out), [], "nothing of a failed build stays")

    def test_a_render_that_gives_no_pdf_or_no_document_fails(self):
        for body, what in ((SAVES, "pdf"), (PDF, "docx")):
            with self.subTest(what):
                with self.assertRaisesRegex(B.Refused, what):
                    self.build(powershell=self.fake_word(body))
                self.assertEqual(os.listdir(self.out), [], "nothing of a failed build stays")

    def test_a_failed_render_says_why_without_the_windows_directory(self):
        body = SAVES + PDF + 'sys.stderr.write(TEMP + "/x is locked")\nsys.exit(1)\n'
        with self.assertRaisesRegex(B.Refused, "is locked") as caught:
            self.build(powershell=self.fake_word(body))
        self.assertNotIn("windows-temp", str(caught.exception))

    def test_without_word_the_render_is_refused(self):
        with self.assertRaisesRegex(B.Refused, "no-such-powershell"):
            self.build(powershell=os.path.join(self.dir, "no-such-powershell"))

    def test_the_pdf_of_an_earlier_build_does_not_stay(self):
        self.build()
        stale = os.path.join(self.out, "thesis-v14.pdf")
        with open(stale, "w") as f:
            f.write("of an earlier build")
        B.build(self.base, self.source, self.out, TAKE)
        self.assertFalse(os.path.exists(stale))

    def test_the_command_line(self):
        self.make()
        args = ["--base", self.base, "--source", self.source, "--out", self.out, "--take", "2,3,references"]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(B.main(args), 0)
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            self.assertEqual(B.main(args[:-1] + ["7"]), 1)
        self.assertIn("REFUSED", errors.getvalue())

    def test_the_command_line_renders_with_word(self):
        self.make()
        args = ["--base", self.base, "--source", self.source, "--out", self.out, "--take", "2,3,references", "--pdf", "--powershell", self.fake_word()]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(B.main(args), 0)
        self.assertTrue(os.path.isfile(os.path.join(self.out, "thesis-v14.pdf")))


DEFECTS = (
    ("docxlib", "appendices are not chapters", 'r"appendix\\s+([a-z])\\b"', 'r"annex\\s+([a-z])\\b"'),
    ("docxlib", "the last chapter takes the section of the body", "end = len(body) - 1 if body and body[-1].tag == w(\"sectPr\") else len(body)", "end = len(body)"),
    ("docxlib", "a chapter twice passes", "if key in found:", "if False:"),
    ("numbering", "typed captions keep their numbers", "as_field(runs, match.start(2), match.end(2), f\"SEQ {kind} \\\\* ARABIC\"))", "(runs[0], runs[0]))"),
    ("numbering", "typed names keep their numbers", "as_field(runs, start, end, f\"REF {name} \\\\h\")", "pass"),
    ("numbering", "numbers of fields have no names", "mark((kind, shown), *field_edges(run))", "pass"),
    ("numbering", "a bookmark inside a result", "mark((kind, shown), *field_edges(run))", "mark((kind, shown), run, run)"),
    ("numbering", "a bookmark inside a simple field", "return [run.getparent()] * 2", "return [run] * 2"),
    ("numbering", "a field is read as typed text", "if not marks and depth == 0 and edits.plain(child):", "if not marks and edits.plain(child):"),
    ("numbering", "a cited paper's table is renamed", "if re.match(r\"\\s+of\\s+\\[\", text[names.end():]):", "if False:"),
    ("numbering", "only the first of a list of names", "for number in re.finditer(TYPED_LABEL, names.group(2)):", "for number in list(re.finditer(TYPED_LABEL, names.group(2)))[:1]:"),
    ("numbering", "a letter nobody has passes", "elif number.group(0)[-1].isalpha():", "elif False:"),
    ("numbering", "one number for two captions passes", "if label in labels:\n            raise", "if False:\n            raise"),
    ("numbering", "the new number looks plain", "if look is not None:", "if False:"),
    ("build", "no number is computed without a text", "if text or typed:", "if text:"),
    ("build", "the source takes nothing out of the base", "old.getparent().remove(old)", "pass"),
    ("build", "the section break is lost", "        L.move_break(sections, new)", "        pass"),
    ("build", "two section breaks pass", "if len(sections) > 1:", "if len(sections) > 2:"),
    ("build", "a section break of the source is taken", "if any(list(e.iter(w(\"sectPr\"))) for e in moved):", "if False:"),
    ("docxlib", "a table takes the break", "if last.tag != w(\"p\"):", "if False:"),
    ("build", "a picture keeps the number of the source", "element.set(name, new_id)", "pass"),
    ("docxlib", "unused pictures and links stay", "del document.part.rels[rid]", "pass"),
    ("build", "any relationship is copied", 'else:\n                    raise Refused(f"a relationship', 'elif False:\n                    raise Refused(f"a relationship'),
    ("build", "a missing style passes", "if missing:", "if False:"),
    ("build", "another numbering passes", "if differs:", "if False:"),
    ("build", "comments are taken", 'NOTES = ("commentReference", ', 'NOTES = ('),
    ("build", "a bookmark can be there twice", "if twice:", "if False:"),
    ("build", "the time is in the file", "info = zipfile.ZipInfo(item.filename, date_time=(1980, 1, 1, 0, 0, 0))", "info = zipfile.ZipInfo(item.filename, date_time=zipfile.time.localtime(zipfile.time.time())[:6])"),
    ("build", "an edited output is overwritten", "if recorded != digest(target):", "if recorded is None:"),
    ("build", "an input can be the output", "if os.path.realpath(target) in (os.path.realpath(base), os.path.realpath(source)):", "if False:"),
    ("build", "the manifest names the file", '"base": {"sha256": digest(base)}', '"base": {"sha256": digest(base), "file": base}'),
    ("build", "the difference shows nothing", "lineterm=\"\", n=1)", "lineterm=\"\", n=1) if False else []"),
    ("docxlib", "drawing numbers can collide", 'drawing.set("id", str(next_number))', "pass"),
    ("build", "the PDF of an earlier build stays", "os.remove(stale)", "pass"),
    ("build", "a render without its files passes", "if not os.path.isfile(made):", "if False:"),
    ("build", "Word may change the text", "if changed:", "if False:"),
    ("build", "a picture Word loses passes", '"pictures": len(list(body.iter(qn("a:blip")))),\n                "Mendeley', '"pictures": 0,\n                "Mendeley'),
    ("build", "a table Word adds passes", '"tables": len(list(body.iter(w("tbl")))),\n                "pictures"', '"tables": 0,\n                "pictures"'),
    ("build", "a citation Word changes passes", '"Mendeley citations": [t.get(w("val")) for t in body.iter(w("tag")) if (t.get(w("val")) or "").startswith("MENDELEY")],', '"Mendeley citations": [],'),
    ("build", "a section break Word loses passes", '"section breaks": len(list(body.iter(w("sectPr"))))}', '"section breaks": 0}'),
    ("build", "the document of Word is not delivered", "os.replace(updated, built)", "os.remove(updated)"),
    ("build", "the manifest forgets the document before Word", '"sha256_before_word": output["sha256"]}', '"sha256_before_word": digest(built)}'),
    ("build", "the Windows directory is in the message", 'error = error.replace(hide, "<temp>") if hide else error', "pass"),
    ("build", "the copy of the thesis stays in Windows", 'prefix="thesis-render-", ignore_cleanup_errors=True) as work:', 'prefix="thesis-render-", delete=False) as work:'),
    ("build", "a failed render passes", "if result.returncode != 0:", "if False:"),
    ("build", "a refusal is a success", 'print(f"REFUSED: {error}", file=sys.stderr)\n        return 1', 'print(f"REFUSED: {error}", file=sys.stderr)\n        return 0'),
)

if __name__ == "__main__":
    if "--self-test" in sys.argv:
        import selftest
        sys.exit(selftest.self_test("build", __file__, CODE, MODULES, DEFECTS))
    unittest.main()
