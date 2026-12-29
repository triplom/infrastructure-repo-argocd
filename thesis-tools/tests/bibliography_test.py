#!/usr/bin/env python3
"""Tests of thesis-tools/bibliography.py (spec 012j) on made-up documents: every citation becomes a Mendeley Cite citation, the references are numbered in the order
of first citation, and what bibliography.tsv says is done.

usage: bibliography_test.py [--self-test]
"""
import base64
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.environ.get("THESIS_TOOLS_DIR", os.path.dirname(HERE))
sys.path[:0] = [CODE, HERE]

from docx import Document  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402
from lxml import etree  # noqa: E402

import build as B  # noqa: E402
import docxlib as L  # noqa: E402
import make_docs as M  # noqa: E402

MODULES = ("build", "docxlib", "chapters", "numbering", "audit", "edits", "layout", "bibliography")
TAKE = ("2", "3", "references")
CITE = "MENDELEY_CITATION_v3_"


def item(key, title, family, **more):
    return {"id": key, "type": "report", "title": title, "author": [{"family": family}], **more}


ALPHA = item("a", "Alpha study of delivery", "Alpha", DOI="10.1/alpha")
BETA = item("b", "Beta", "Beta", URL="https://beta.example/report/")
GAMMA = item("g", "Gamma handbook of operations", "Gamma")
DELTA = item("d", "Delta blog about nothing", "Delta")
EPSILON = item("e", "Epsilon new work of the year", "New")
ENTRIES = ("A. Alpha, 'Alpha study of delivery', 2020, doi: 10.1/alpha.",
           "B. Beta, 'A report under another title'. Available: https://beta.example/report.",
           "C. Gamma, 'Gamma handbook of operations', 2010.",
           "D. Delta, 'Delta blog about nothing', 2024.")
REFERENCES = "alpha\t=1\nbeta\t=2\ngamma\t=3\ndelta\t=4\nepsilon\tE. New, 'Epsilon new work of the year', 2026.\n"


def base_document():
    doc = M.new()
    M.webextension(doc)
    M.para(doc, "Abstract", "02CAPITULOSINICIAISEFINAIS")
    M.chapter(doc, 1, "Introduction")
    p = M.para(doc, "DevOps is used [", "03NORMAL")
    p._p.append(M.control(M.mendeley_tag(GAMMA), "3]", 11))
    p = M.para(doc, "Named before ", "03NORMAL")
    p._p.append(M.control(M.mendeley_tag(dict(ALPHA, issued={"date-parts": [[1999]]})), "[1]", 12))
    p.add_run(".")
    M.para(doc, "Typed [2], [1] here", "03NORMAL")
    M.para(doc, "The index array[2] of a script", "03NORMAL", font="Consolas")
    p = M.para(doc, "Inline code ", "03NORMAL")
    p.add_run("x[3]").font.name = "Consolas"
    p.add_run(" stays, as the words around it do")
    M.chapter(doc, 2, "Literature Review")
    M.para(doc, "old two")
    M.chapter(doc, 3, "Methodology")
    M.section_break(M.para(doc, "old three"), start=1)
    M.heading(doc, "References:")
    M.para(doc, "[1] old entry")
    return doc


def source_document(entries=ENTRIES, two=("two ", 2, ", ", 4, "."), three=("three ", 3)):
    doc = M.new()
    M.chapter(doc, 2, "Literature Review")
    for parts in (two, ("claim ", 4, "."), three):
        p = M.para(doc, "", "03NORMAL")
        for part in parts:
            if isinstance(part, int):
                M.internal_link(p, f"_ref_{part}", f"[{part}]")
            else:
                p.add_run(part)
    table = doc.add_table(rows=1, cols=1)
    table.cell(0, 0).paragraphs[0].add_run("[2]")
    M.chapter(doc, 3, "Methodology")
    M.para(doc, "nothing cited")
    M.heading(doc, "References:")
    for n, entry in enumerate(entries, 1):
        M.bookmark(M.para(doc, f"[{n}] {entry}"), f"_ref_{n}", 500 + n)
    return doc


def controls(doc):
    """(visible text, decoded data) of every Mendeley citation control of the body, in order."""
    out = []
    for sdt in doc.element.body.iter(qn("w:sdt")):
        tag = sdt.find(f"{qn('w:sdtPr')}/{qn('w:tag')}")
        if tag is not None and tag.get(qn("w:val")).startswith(CITE):
            data = json.loads(base64.b64decode(tag.get(qn("w:val"))[len(CITE):]))
            out.append((L.text_of(sdt), data))
    return out


def titles(data):
    return [i["itemData"]["title"].split()[0] for i in data["citationItems"]]


def prose(doc):
    return [p.text for p in L.paragraphs(doc.element.body) if p.chapter != "references" and p.text]


def entry_texts(doc):
    return [p.text for p in L.paragraphs(doc.element.body) if p.chapter == "references" and L.ENTRY.match(p.text)]


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.text = os.path.join(self.dir, "text")
        self.out = os.path.join(self.dir, "out")
        self.items = os.path.join(self.dir, "items.docx")
        os.makedirs(self.text)
        self.write("references.tsv", REFERENCES)
        self.write("edits.md", "")

    def write(self, name, content):
        with open(os.path.join(self.text, name), "w") as f:
            f.write(content)

    def build(self, changes="", items=(ALPHA, BETA, GAMMA, DELTA), base=None, source=None, chapters=None, mendeley=True):
        self.write("bibliography.tsv", changes)
        for name, content in (chapters or {}).items():
            self.write(f"chapter-{name}.md", content)
        doc = M.new()
        M.para(doc, "items ")._p.append(M.control(M.mendeley_tag(*items), "[1]", 1))
        M.save(doc, self.items)
        v13, extract = os.path.join(self.dir, "thesis-v13.docx"), os.path.join(self.dir, "extract.docx")
        M.save(base or base_document(), v13)
        M.save(source or source_document(), extract)
        self.manifest = B.build(v13, extract, self.out, TAKE, force=True, text=self.text, data=(), mendeley=self.items if mendeley else None)
        return Document(os.path.join(self.out, "thesis-v14.docx"))

    def refused(self, words, changes="", **more):
        with self.assertRaises(L.Refused) as r:
            self.build(changes, **more)
        self.assertIn(words, str(r.exception))


class Citations(Case):
    def test_references_are_numbered_in_the_order_of_first_citation(self):
        doc = self.build()
        for text in ("DevOps is used [1]", "Named before [2].", "Typed [2], [3] here", "two [3], [4].", "claim [4].", "three [1]", "[3]"):
            self.assertIn(text, prose(doc))
        self.assertEqual(self.manifest["numbering"], "mendeley")

    def test_each_citation_is_a_mendeley_citation_of_its_sources(self):
        doc = self.build()
        found = controls(doc)
        self.assertEqual([(text, titles(data)) for text, data in found],
                         [("[1]", ["Gamma"]), ("[2]", ["Alpha"]), ("[2], [3]", ["Alpha", "Beta"]), ("[3], [4]", ["Beta", "Delta"]), ("[4]", ["Delta"]),
                          ("[1]", ["Gamma"]), ("[3]", ["Beta"])])
        for text, data in found:
            self.assertEqual(data["manualOverride"], {"isManuallyOverridden": False, "citeprocText": text, "manualOverrideText": ""})
            self.assertRegex(data["citationID"], r"^MENDELEY_CITATION_[0-9a-f-]{36}$")
        self.assertEqual(len({data["citationID"] for _, data in found}), len(found))
        ids = [i.get(qn("w:val")) for i in doc.element.body.iter(qn("w:id"))]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual([h for h in doc.element.body.iter(qn("w:hyperlink")) if (h.get(qn("w:anchor")) or "").startswith("_ref_")], [])

    def test_code_is_not_a_citation(self):
        doc = self.build()
        self.assertIn("The index array[2] of a script", prose(doc))
        self.assertIn("Inline code x[3] stays, as the words around it do", prose(doc))

    def test_words_inside_a_control_of_v13_stay(self):
        base = base_document()
        next(x for x in base.paragraphs if x.text.startswith("Typed"))._p.addnext(wrapped(base))
        doc = self.build(base=base)
        self.assertIn("Held together [2].", prose(doc))
        self.assertIn(("[2]", ["Alpha"]), [(t, titles(d)) for t, d in controls(doc)])

    def test_a_control_around_a_whole_paragraph_is_refused(self):
        base = base_document()
        sdt = M.control(M.mendeley_tag(ALPHA), "", 13)
        held = M.para(base, "nothing [1]", "03NORMAL")
        sdt.find(qn("w:sdtContent")).clear()
        sdt.find(qn("w:sdtContent")).append(held._p)
        next(x for x in base.paragraphs if x.text.startswith("Typed"))._p.addnext(sdt)
        self.refused("Mendeley", base=base)

    def test_the_document_wins_over_the_citations_of_v13(self):
        doc = self.build(items=(dict(ALPHA, issued={"date-parts": [[2020]]}), BETA, GAMMA, DELTA))
        self.assertEqual(controls(doc)[1][1]["citationItems"][0]["itemData"]["issued"], {"date-parts": [[2020]]})

    def test_a_citation_of_v13_brings_its_item(self):
        doc = self.build(items=(BETA, DELTA))
        self.assertEqual(titles(controls(doc)[0][1]), ["Gamma"])

    def test_a_range_stays_a_range(self):
        source = source_document(two=("studies ", 3, " to ", 4, "."))
        doc = self.build("alpha\tdrop\n", source=source, base=without_typed())
        self.assertIn("studies [1] to [2].", prose(doc))
        self.assertEqual(titles(next(d for t, d in controls(doc) if t == "[1] to [2]")), ["Gamma", "Delta"])

    def test_a_range_is_kept_as_a_range_by_a_refresh(self):
        # Mendeley Cite writes a citation of several sources number by number, unless it was edited by hand
        source = source_document(two=("studies ", 3, " to ", 4, "."))
        doc = self.build("alpha\tdrop\n", source=source, base=without_typed())
        data = next(d for t, d in controls(doc) if t == "[1] to [2]")
        self.assertEqual(data["manualOverride"], {"isManuallyOverridden": True, "citeprocText": "[1], [2]", "manualOverrideText": "[1] to [2]"})

    def test_a_range_that_no_longer_runs_is_refused(self):
        self.refused("range", source=source_document(two=("studies ", 3, " to ", 4, ".")))

    def test_mendeley_cite_lists_the_same_citations(self):
        doc = self.build()
        part = next(p for p in doc.part.package.iter_parts() if "webextension" in str(p.partname))
        properties = {p.get("name"): p.get("value") for p in etree.fromstring(part.blob).iter("{*}property")}
        listed = json.loads(properties["MENDELEY_CITATIONS"])
        tags = [s.find(f"{qn('w:sdtPr')}/{qn('w:tag')}").get(qn("w:val")) for s in doc.element.body.iter(qn("w:sdt"))]
        self.assertEqual([c["citationTag"] for c in listed], [t for t in tags if t.startswith(CITE)])
        self.assertEqual([c["citationID"] for c in listed], [d["citationID"] for _, d in controls(doc)])
        self.assertEqual(properties["MENDELEY_BIBLIOGRAPHY_IS_DIRTY"], "true")


def wrapped(doc):
    """A paragraph whose citation control holds the full stop too, as v13 has some."""
    p = M.para(doc, "Held together ", "03NORMAL")
    p._p.append(M.control(M.mendeley_tag(ALPHA), "[1].", 14))
    return p._p


def without_typed():
    """The base that cites Gamma first and nothing else."""
    doc = base_document()
    for p in list(doc.paragraphs):
        if p.text.startswith(("Named before", "Typed")):
            p._p.getparent().remove(p._p)
    return doc


class List(Case):
    def test_the_list_follows_the_numbers_inside_the_bibliography_of_mendeley(self):
        doc = self.build()
        self.assertEqual([re.match(r"\[(\d)\]\s*(\w)", e).groups() for e in entry_texts(doc)], [("1", "C"), ("2", "A"), ("3", "B"), ("4", "D")])
        marks = {L.text_of(p.element).strip()[:3]: [m.get(qn("w:name")) for m in p.element.iter(qn("w:bookmarkStart"))]
                 for p in L.paragraphs(doc.element.body) if p.chapter == "references" and L.ENTRY.match(p.text)}
        self.assertEqual(marks, {"[1]": ["_ref_1"], "[2]": ["_ref_2"], "[3]": ["_ref_3"], "[4]": ["_ref_4"]})
        lists = [s for s in doc.element.body.iter(qn("w:sdt")) if s.find(f"{qn('w:sdtPr')}/{qn('w:tag')}").get(qn("w:val")) == "MENDELEY_BIBLIOGRAPHY"]
        self.assertEqual(len(lists), 1)
        self.assertEqual(len(lists[0].find(qn("w:sdtContent")).findall(qn("w:p"))), 4)
        self.assertIn("references", L.chapter_map(list(doc.element.body)))

    def test_a_dropped_reference_leaves_the_list_and_its_citations(self):
        doc = self.build("delta\tdrop\n")
        self.assertIn("two [3].", prose(doc))
        self.assertIn("claim.", prose(doc))
        self.assertEqual([titles(d) for _, d in controls(doc)].count(["Delta"]), 0)
        self.assertEqual(len(entry_texts(doc)), 3)
        self.assertNotIn("Delta", " ".join(entry_texts(doc)))

    def test_one_reference_can_stand_for_another(self):
        doc = self.build("delta\tas\tgamma\n")
        self.assertIn("claim [1].", prose(doc))
        self.assertIn("two [1], [3].", prose(doc))
        self.assertEqual(len(entry_texts(doc)), 3)

    def test_an_entry_and_its_item_are_corrected(self):
        doc = self.build("gamma\tentry\tC. Right and D. Also, *Gamma handbook*, [https://gamma.example](https://gamma.example).\n"
                         'gamma\titem\t{"author": [{"family": "Right"}]}\n')
        self.assertIn("C. Right and D. Also, Gamma handbook, https://gamma.example.", entry_texts(doc)[0])
        self.assertTrue(entry_texts(doc)[0].startswith("[1]"))
        self.assertEqual(controls(doc)[0][1]["citationItems"][0]["itemData"]["author"], [{"family": "Right"}])
        self.assertTrue(any(r.target_ref == "https://gamma.example" for r in doc.part.rels.values() if r.is_external))

    def test_an_entry_written_again_is_italic_only_where_its_text_says(self):
        source = source_document()
        p = next(p for p in source.paragraphs if p.text.startswith("[3]"))
        p.runs[0].text = "[3]"
        p.add_run().add_tab()
        p.add_run("C. Gamma, ")
        p.add_run("Gamma handbook of operations, an old title in italics that is longer than the rest of the entry").italic = True
        doc = self.build("gamma\tentry\tC. Right, *Gamma handbook of operations*, a publisher, 2010.\n", source=source)
        entry = next(p.element for p in L.paragraphs(doc.element.body) if "Right" in p.text and p.chapter == "references")
        self.assertEqual([L.text_of(r) for r in entry.iter(qn("w:r")) if r.find(f"{qn('w:rPr')}/{qn('w:i')}") is not None], ["Gamma handbook of operations"])

    def test_a_new_source_of_a_chapter_is_numbered_where_it_is_cited(self):
        doc = self.build(items=(ALPHA, BETA, GAMMA, DELTA, EPSILON), chapters={"3": "# Methodology\n\nNew work [@epsilon; @gamma].\n"})
        self.assertIn("New work [1], [5].", prose(doc))
        self.assertIn("Epsilon", entry_texts(doc)[4])

    def test_what_cannot_be_done_is_refused(self):
        self.refused("zeta", "zeta\tdrop\n")
        self.refused("bibliography.tsv:1", "delta\tremove\n")
        self.refused("[2]", items=(ALPHA, GAMMA, DELTA))
        uncited = source_document(ENTRIES + ("F. Uncited, 'A source that nothing cites', 2001.",))
        self.refused("[5]", source=uncited)

    def test_the_references_need_the_text_directory(self):
        self.build()
        with self.assertRaises(L.Refused) as r:
            B.build(os.path.join(self.dir, "thesis-v13.docx"), os.path.join(self.dir, "extract.docx"), self.out, TAKE, force=True, mendeley=self.items)
        self.assertIn("--text", str(r.exception))

    def test_an_uncited_reference_can_be_dropped(self):
        uncited = source_document(ENTRIES + ("F. Uncited, 'A source that nothing cites', 2001.",))
        self.write("references.tsv", REFERENCES + "uncited\t=5\n")
        doc = self.build("uncited\tdrop\n", source=uncited)
        self.assertEqual(len(entry_texts(doc)), 4)

    def test_the_manifest_says_what_was_done(self):
        self.build("delta\tdrop\n")
        record = self.manifest["bibliography"]
        self.assertEqual((record["references"], record["citations"], record["dropped"]), (3, 6, [4]))
        self.assertEqual(len(record["items_sha256"]), 64)
        self.assertIn("bibliography.tsv", self.manifest["text"]["files"])


DEFECTS = (
    ("bibliography", "the controls of v13 are not opened", "    unwrap(paragraph)\n", "    pass\n"),
    ("bibliography", "a control that is left passes", "!= len(listed):", "== -1:"),
    ("bibliography", "the italics of the old entry stay", "        look.remove(mark)  #", "        pass  #"),
    ("bibliography", "numbers stay as they are", "new.setdefault(n, len(new) + 1)", "new.setdefault(n, n)"),
    ("bibliography", "code is converted", "if any(monospaced(r) for r in inside):", "if False:"),
    ("bibliography", "a split bracket is left outside", "cut(paragraph, start)", "pass"),
    ("bibliography", "the items of v13 win", "for item in [*older, *newer]:", "for item in [*newer, *older]:"),
    ("bibliography", "a range is written out at a refresh", "edited = visible != processed", "edited = False"),
    ("bibliography", "a range that does not run passes", "if ordered != list(range(ordered[0], ordered[-1] + 1)):", "if False:"),
    ("bibliography", "a dropped source stays cited", "left = [n for n in numbers if n not in changes.dropped]", "left = numbers"),
    ("bibliography", "the space before a removed citation stays", "            trim_before(citation.place)\n", "            pass\n"),
    ("bibliography", "an uncited entry passes", "if unused:", "if False:"),
    ("bibliography", "the list is not reordered", "order = sorted(new, key=new.get)", "order = sorted(new)"),
    ("bibliography", "the item is not corrected", "data.update(changes.patches.get(n, {}))", "pass"),
    ("bibliography", "Mendeley Cite keeps the old list", 'properties["MENDELEY_CITATIONS"].set("value",', 'properties["MENDELEY_CITATIONS"].get("value",'),
)

if __name__ == "__main__":
    if "--self-test" in sys.argv:
        import selftest
        sys.exit(selftest.self_test("bibliography", __file__, CODE, MODULES, DEFECTS))
    unittest.main()
