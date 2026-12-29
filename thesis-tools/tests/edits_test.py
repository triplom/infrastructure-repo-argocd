#!/usr/bin/env python3
"""Tests of the targeted edits (spec 012d) on made-up documents: what each operation changes, what it keeps, and what is refused.

usage: edits_test.py [--self-test]   (--self-test mutates a copy of the code one way at a time and requires the tests to fail for each)
"""
import copy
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
from docx.oxml.ns import qn  # noqa: E402
from docx.shared import Inches, Pt  # noqa: E402

import build as B  # noqa: E402
import docxlib as L  # noqa: E402
import make_docs as M  # noqa: E402
import numbering  # noqa: E402

MODULES = ("build", "docxlib", "chapters", "numbering", "audit", "edits", "layout", "bibliography")
TAKE = ("2", "3", "references")
REFERENCES = "alpha\t=1\nbeta\t=2\ngamma\t=3\nnew2026\tC. New, *A new source*, 2026.\n"


def base_document():
    """Front matter, a chapter 1 with one of everything an edit meets, chapters 2 and 3, and the reference list."""
    doc = M.new()
    M.para(doc, "Abstract", "02CAPITULOSINICIAISEFINAIS")
    M.para(doc, "We study speed, security and consistency.", "03NORMAL")
    M.chapter(doc, 1, "Introduction")
    p = M.para(doc, "", "03NORMAL")
    for text, bold in (("It bolsters secu", False), ("rity and speed of ", False), ("delivery", True), (" [1].", False)):
        run = p.add_run(text)
        run.bold = bold
        run.font.size = Pt(9)
    p = M.para(doc, "A claim with a source ", "03NORMAL")
    M.internal_link(p, "_ref_2", "[2]")
    p.add_run(" and words after it.")
    p = M.para(doc, "Cited by the manager ", "03NORMAL")
    p._p.append(M.control("MENDELEY_CITATION_v3_one", "[3]", 11))
    p.add_run(" here.")
    M.numbered(doc, "Old question", 3)
    M.para(doc, "To be removed")
    M.section_break(M.para(doc, "With a break"), start=1)
    M.image(doc, 7).add_run("beside a picture")
    M.para(doc, "Twice here, twice here")
    M.para(doc, "The same words")
    M.para(doc, "The same words")
    two = M.para(doc, "Figure ", "Caption")
    M.field(two, "SEQ Figure \\* ARABIC", "1")
    two.add_run(" - First\t")
    two.add_run("Figure ")
    M.field(two, "SEQ Figure \\* ARABIC", "2")
    two.add_run(" - Second")
    p = M.para(doc, "See ")
    M.field(p, "REF _Ref_first \\h", "Figure 0")
    p.add_run(" and ")
    M.field(p, "REF _Ref_second \\h", "Figure 0")
    table = doc.add_table(rows=3, cols=2)
    for row, texts in zip(table.rows, (("Chapter", "Outcome"), ("One: Methodologies", "Context"), ("Two", "Gaps"))):
        for cell, text in zip(row.cells, texts):
            run = cell.paragraphs[0].add_run(text)
            run.italic = text == "Gaps"
    M.contents(doc, (("_Toc1", "To be removed"),))
    M.chapter(doc, 2, "Literature Review")
    M.para(doc, "old two")
    M.chapter(doc, 3, "Methodology")
    M.section_break(M.para(doc, "old three"), start=1)
    M.heading(doc, "References:")
    for n in (1, 2, 3):
        M.para(doc, f"[{n}] Source {n}")
    return doc


def source_document():
    doc = M.new()
    M.chapter(doc, 2, "Literature Review")
    M.para(doc, "new two")
    M.chapter(doc, 3, "Methodology")
    M.para(doc, "new three, with user feedback")
    M.heading(doc, "References:")
    for n in (1, 2, 3):
        M.bookmark(M.para(doc, f"[{n}] Source {n}"), f"_ref_{n}", 500 + n)
    return doc


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.text = os.path.join(self.dir, "text")
        self.out = os.path.join(self.dir, "out")
        os.makedirs(self.text)
        self.write("references.tsv", REFERENCES)

    def write(self, name, content):
        with open(os.path.join(self.text, name), "w") as f:
            f.write(content)

    def build(self, edits, chapters=None, base=None):
        if edits is not None:
            self.write("edits.md", edits)
        for name, content in (chapters or {}).items():
            self.write(f"chapter-{name}.md", content)
        v13, extract = os.path.join(self.dir, "thesis-v13.docx"), os.path.join(self.dir, "extract.docx")
        M.save(base or base_document(), v13)
        M.save(source_document(), extract)
        self.manifest = B.build(v13, extract, self.out, TAKE, text=self.text, data=())
        return Document(os.path.join(self.out, "thesis-v14.docx"))

    def refused(self, words, edits, **more):
        with self.assertRaises(L.Refused) as r:
            self.build(edits, **more)
        self.assertIn(words, str(r.exception))


def found(doc, words):
    """The one paragraph of the document that holds these words."""
    matches = [p.element for p in L.paragraphs(doc.element.body) if words in p.text and not p.contents]
    assert len(matches) == 1, (words, len(matches))
    return matches[0]


def formats(paragraph):
    """(text, bold, size in half points) of every run with text."""
    out = []
    for r in paragraph.iter(qn("w:r")):
        rpr = r.find(qn("w:rPr"))
        size = None if rpr is None else rpr.find(qn("w:sz"))
        b = None if rpr is None else rpr.find(qn("w:b"))
        if L.text_of(r):
            out.append((L.text_of(r), b is not None and b.get(qn("w:val")) != "0", None if size is None else size.get(qn("w:val"))))
    return out


def texts(doc):
    return [p.text for p in L.paragraphs(doc.element.body)]


class Replace(Case):
    def test_words_are_replaced_over_split_runs_and_the_formatting_stays(self):
        doc = self.build("@ 1 | bolsters\n- security and speed of\n+ the speed of\n")
        p = found(doc, "bolsters")
        self.assertEqual(L.text_of(p), "It bolsters the speed of delivery [1].")
        self.assertEqual(formats(p), [("It bolsters ", False, "18"), ("the speed of", False, "18"), (" ", False, "18"), ("delivery", True, "18"), (" [1].", False, "18")])

    def test_several_pairs_and_an_empty_replacement(self):
        doc = self.build("@ front | We study\n- , security\n+\n- consistency\n+ reliability\n")
        self.assertIn("We study speed and reliability.", texts(doc))

    def test_the_new_words_take_marks_and_citations(self):
        doc = self.build("@ 1 | bolsters\n- speed\n+ **speed** [@new2026]\n")
        p = found(doc, "bolsters")
        self.assertEqual(L.text_of(p), "It bolsters security and speed [4] of delivery [1].")
        self.assertIn(("speed", True, "18"), formats(p))
        self.assertTrue(any(t.startswith("[4]") and t.endswith("A new source, 2026.") for t in texts(doc)))

    def test_words_that_are_not_there_or_are_there_twice_are_refused(self):
        self.refused("edits.md:2", "@ 1 | bolsters\n- no such words\n+ x\n")
        self.refused("2 times", "@ 1 | Twice here\n- wice\n+ x\n")

    def test_words_that_run_into_a_link_a_citation_or_a_field_are_refused(self):
        self.refused("link", "@ 1 | A claim\n- source [2] and\n+ x\n")
        self.refused("link", "@ 1 | Cited by\n- manager [3]\n+ x\n")
        self.refused("link", "@ 1 | See\n- See Figure\n+ x\n")

    def test_words_beside_a_link_can_be_replaced(self):
        doc = self.build("@ 1 | A claim\n- and words after it\n+ with nothing after it\n@ 1 | A claim\n- A claim\n+ One claim\n")
        self.assertIn("One claim with a source [2] with nothing after it.", texts(doc))


class Paragraphs(Case):
    def test_an_anchor_must_be_in_one_paragraph_of_its_chapter(self):
        self.refused("edits.md:1", "@ 1 | The same words\ndelete\n")
        self.refused("0 paragraphs", "@ 2 | To be removed\ndelete\n")

    def test_one_of_two_paragraphs_with_the_same_words_is_named_by_its_place(self):
        doc = self.build("@ 1 | The same words | 2 of 2\nset\nThe second.\n")
        self.assertEqual([t for t in texts(doc) if t.startswith("The ")][:2], ["The same words", "The second."])

    def test_words_are_appended_after_everything_in_the_paragraph(self):
        base = base_document()
        p = found(base, "Cited by the manager")
        p.remove(p.findall(qn("w:r"))[-1])
        doc = self.build("@ 1 | Cited by the manager\nappend .\n@ 1 | bolsters\nappend  Done.\n", base=base)
        self.assertEqual(L.text_of(found(doc, "Cited by the manager")), "Cited by the manager [3].")
        self.assertEqual(formats(found(doc, "bolsters"))[-1], (" Done.", False, "18"))

    def test_append_needs_its_words(self):
        self.refused("edits.md:2", "@ 1 | bolsters\nappend\n")
        self.refused("edits.md:3", "@ 1 | bolsters\nappend .\nand more\n")

    def test_the_place_is_refused_unless_the_count_is_right(self):
        self.refused("2 paragraphs", "@ 1 | The same words | 1 of 3\ndelete\n")
        self.refused("edits.md:1", "@ 1 | The same words | 3 of 2\ndelete\n")
        self.refused("edits.md:1", "@ 1 | The same words | 0 of 2\ndelete\n")

    def test_entries_of_the_contents_are_not_edited(self):
        doc = self.build("@ 1 | To be removed\ndelete\n")
        self.assertEqual([p.text for p in L.paragraphs(doc.element.body) if "To be removed" in p.text and not p.contents], [])

    def test_every_paragraph_is_found_before_the_first_change(self):
        doc = self.build("@ 1 | bolsters\n- bolsters\n+ helps\n@ 1 | bolsters\n- delivery\n+ release\n")
        self.assertIn("It helps security and speed of release [1].", texts(doc))

    def test_set_keeps_the_paragraph_and_the_look_of_its_words(self):
        doc = self.build("@ 1 | Old question\nset\nNew\nquestion\n@ 1 | bolsters\nset\nIt is faster [@alpha].\n")
        p = found(doc, "New question")
        self.assertEqual(p.find(f"{qn('w:pPr')}/{qn('w:numPr')}/{qn('w:numId')}").get(qn("w:val")), "3")
        self.assertEqual(L.text_of(p), "New question")
        self.assertEqual(formats(found(doc, "It is faster"))[0], ("It is faster ", False, "18"))

    def test_set_takes_the_look_of_most_of_the_words_not_of_a_bold_label(self):
        base = base_document()
        p = found(base, "Old question")
        label = p.find(qn("w:r"))
        label.find(qn("w:t")).text = " and the words of the old question"
        bold = copy.deepcopy(label)
        bold.find(qn("w:t")).text = "Label:"
        bold.insert(0, bold.makeelement(qn("w:rPr"), {}))
        bold[0].append(bold.makeelement(qn("w:b"), {}))
        label.addprevious(bold)
        doc = self.build("@ 1 | Label:\nset\n**Label:** new words\n", base=base)
        self.assertEqual([x[:2] for x in formats(found(doc, "Label:"))], [("Label:", True), (" new words", False)])

    def test_set_does_not_lose_a_citation(self):
        self.refused("[3]", "@ 1 | Cited by\nset\nNo source now.\n")
        doc = self.build("@ 1 | Cited by\nset\nStill cited [@mendeley:1].\n")
        p = found(doc, "Still cited")
        self.assertEqual(L.text_of(p), "Still cited [3].")
        self.assertEqual(len(list(p.iter(qn("w:sdt")))), 1)

    def test_set_and_delete_refuse_what_they_would_lose(self):
        self.refused("picture", "@ 1 | beside a picture\nset\nx\n")
        self.refused("picture", "@ 1 | beside a picture\ndelete\n")
        self.refused("field", "@ 1 | See\nset\nx\n")
        self.refused("section break", "@ 1 | With a break\ndelete\n")
        self.refused("row", "@ 1 | Gaps\ndelete\n")

    def test_delete_removes_the_paragraph(self):
        doc = self.build("@ 1 | Old question\ndelete\n")
        self.assertNotIn("Old question", texts(doc))

    def test_a_paragraph_deleted_above_cannot_be_edited(self):
        self.refused("deleted", "@ 1 | Old question\ndelete\n@ 1 | Old question\nset\nx\n")

    def test_insert_adds_markdown_after_the_paragraph(self):
        doc = self.build("@ 1 | Old question\ninsert\nA new paragraph [@beta].\n\n- one\n- two\n\n| A |\n|---|\n| b |\nTable: Made {#tab:made}\n\nSee Table @tab:made.\n@ 1 | To be removed\ndelete\n")
        body = list(doc.element.body)
        at = body.index(found(doc, "Old question"))
        self.assertEqual([L.text_of(e) for e in body[at + 1:at + 4]], ["A new paragraph [2].", "one", "two"])
        self.assertEqual(body[at + 4].tag, qn("w:tbl"))
        self.assertIn("See Table 1.", texts(doc))
        self.assertNotIn("To be removed", [p.text for p in L.paragraphs(doc.element.body) if not p.contents])

    def test_insert_refuses_a_table_cell_and_the_end_of_a_section(self):
        self.refused("table", "@ 1 | Gaps\ninsert\nx\n")
        self.refused("section break", "@ 1 | With a break\ninsert\nx\n")


class Tables(Case):
    def test_a_row_is_deleted_and_added_with_the_look_of_its_neighbour(self):
        doc = self.build("@ 1 | Gaps\nadd row | Appendices | Reproduction\n@ 1 | Methodologies\ndelete row\n@ 1 | Gaps\n- Gaps\n+ Gap\n")
        table = doc.tables[0]
        self.assertEqual([[c.text for c in row.cells] for row in table.rows], [["Chapter", "Outcome"], ["Two", "Gap"], ["Appendices", "Reproduction"]])
        self.assertEqual([r.italic for r in table.rows[2].cells[1].paragraphs[0].runs], [True])

    def test_a_row_needs_as_many_cells_and_a_table(self):
        self.refused("2 cells", "@ 1 | Gaps\nadd row | only one\n")
        self.refused("table", "@ 1 | Old question\ndelete row\n")


class Column(Case):
    def test_words_are_replaced_in_every_cell_below_a_header_and_only_there(self):
        doc = self.build("@ 1 | Chapter\ncolumn\n- o\n+ 0\n- Meth\n+ Way\n")
        table = doc.tables[0]
        self.assertEqual([[c.text for c in row.cells] for row in table.rows], [["Chapter", "Outcome"], ["One: Way0d0l0gies", "Context"], ["Tw0", "Gaps"]])

    def test_a_column_needs_a_cell_and_words_that_are_in_it(self):
        self.refused("edits.md:1", "@ 1 | bolsters\ncolumn\n- speed\n+ pace\n")
        self.refused("edits.md:3", "@ 1 | Chapter\ncolumn\n- Context\n+ x\n")
        self.refused("edits.md:2", "@ 1 | Chapter\ncolumn\n")


class Bookmarks(Case):
    def test_each_figure_of_one_caption_is_referred_to_by_its_own_number(self):
        doc = self.build("@ 1 | First\nbookmark _Ref_first Figure 1\nbookmark _Ref_second Figure 2\n")
        cached = ["".join(t.text or "" for t in result) for _, result in numbering.fields(found(doc, "See "))]
        self.assertEqual(cached, ["Figure 1", "Figure 2"])

    def test_words_that_are_not_there_are_refused(self):
        self.refused("Figure 3", "@ 1 | First\nbookmark _Ref_third Figure 3\n")

    def test_a_bookmark_twice_is_refused(self):
        self.refused("twice", "@ 1 | First\nbookmark _Ref_x Figure 1\nbookmark _Ref_x Figure 2\n")


def with_captions():
    """The base with one table caption in chapter 1, and the two pictures of the two figures above their caption."""
    doc = base_document()
    one = M.caption(doc, "Table", 1, "Roadmap")
    anchor = next(p for p in doc.paragraphs if p.text == "Twice here, twice here")
    anchor._p.addnext(one._p)
    pictures = M.image(doc, 11)
    pictures.add_run().add_picture(io.BytesIO(M.png(12)), width=Inches(2))
    next(p for p in doc.paragraphs if " - First" in p.text)._p.addprevious(pictures._p)
    return doc


def with_mention(before="GitOps (See ", after=") introduces an approach."):
    """with_captions() and a paragraph that refers to the second figure in parentheses."""
    doc = with_captions()
    p = M.para(doc, before, "03NORMAL")
    M.field(p, "REF _Ref_second \\h", "Figure 2")
    p.add_run(after)
    next(p for p in doc.paragraphs if p.text == "Twice here, twice here")._p.addprevious(p._p)
    return doc


class Drops(Case):
    def test_the_second_figure_and_its_caption_are_removed(self):
        doc = self.build("@ 1 | First\ndrop second figure\n", base=with_captions())
        self.assertIn("Figure 1 - First", texts(doc))
        self.assertNotIn("Second", " ".join(texts(doc)))
        self.assertEqual(len(list(doc.element.body.iter(qn("a:blip")))), 2)
        caption = found(doc, "First")
        self.assertEqual(list(caption.iter(qn("w:tab"))), [])
        for p in (caption, caption.getprevious()):
            self.assertEqual(p.find(f"{qn('w:pPr')}/{qn('w:jc')}").get(qn("w:val")), "center")
        self.assertEqual(len(list(caption.getprevious().iter(qn("a:blip")))), 1)

    def test_a_reference_in_parentheses_is_removed_with_them(self):
        doc = self.build("@ 1 | GitOps (See\ndrop reference _Ref_second\n", base=with_mention())
        p = found(doc, "introduces")
        self.assertEqual(L.text_of(p), "GitOps introduces an approach.")
        self.assertEqual(list(p.iter(qn("w:fldChar"))), [])

    def test_what_cannot_be_dropped_is_refused(self):
        self.refused("edits.md:1", "@ 1 | Roadmap\ndrop second figure\n", base=with_captions())
        self.refused("edits.md:1", "@ 1 | Twice here\ndrop reference _Ref_second\n")
        self.refused("edits.md:1", "@ 1 | GitOps (See\ndrop reference _Ref_first\n", base=with_mention())
        self.refused("edits.md:1", "@ 1 | GitOps and\ndrop reference _Ref_second\n", base=with_mention(before="GitOps and "))
        self.refused("edits.md:1", "@ 1 | GitOps (See\ndrop reference _Ref_second\n", base=with_mention(after=", which introduces."))


class Labels(Case):
    def test_a_caption_of_v13_is_referred_to_by_its_number(self):
        doc = self.build("@ 1 | Roadmap\nlabel tab:roadmap\n@ 1 | Twice here\ninsert\nTable @tab:roadmap outlines it.\n", base=with_captions())
        self.assertIn("Table 1 outlines it.", texts(doc))
        caption = found(doc, "Roadmap")
        start = next(m for m in caption.iter(qn("w:bookmarkStart")) if m.get(qn("w:name")) == "_Ref_tab_roadmap")
        inside, e = "", start.getnext()
        while e.tag != qn("w:bookmarkEnd"):
            inside, e = inside + L.text_of(e), e.getnext()
        self.assertEqual(inside, "1")

    def test_a_label_takes_a_paragraph_with_one_caption_of_its_kind(self):
        self.refused("edits.md:1", "@ 1 | Roadmap\nlabel fig:roadmap\n", base=with_captions())
        self.refused("edits.md:1", "@ 1 | First\nlabel fig:first\n", base=with_captions())
        self.refused("twice", "@ 1 | Roadmap\nlabel tab:x\n@ 1 | Roadmap\nlabel tab:x\n", base=with_captions())


class Like(Case):
    def test_a_paragraph_gets_the_look_of_another(self):
        doc = self.build("@ 1 | Twice here\nlike bolsters\n")
        p = found(doc, "Twice here")
        self.assertEqual((L.style_of(p), L.text_of(p)), ("03NORMAL", "Twice here, twice here"))
        self.assertEqual(formats(p), [("Twice here, twice here", False, "18")])

    def test_the_section_break_stays_where_it_is(self):
        doc = self.build("@ 1 | Twice here\nlike With a break\n@ 1 | With a break\nlike bolsters\n")
        self.assertIsNone(found(doc, "Twice here").find(f"{qn('w:pPr')}/{qn('w:sectPr')}"))
        self.assertIsNotNone(found(doc, "With a break").find(f"{qn('w:pPr')}/{qn('w:sectPr')}"))

    def test_the_other_paragraph_must_be_one(self):
        self.refused("edits.md:1", "@ 1 | Twice here\nlike no such words\n")
        self.refused("edits.md:1", "@ 1 | Twice here\nlike The same words\n")


class Columns(Case):
    def test_two_figures_of_one_caption_each_go_over_their_own(self):
        edits = "@ 1 | First\nbookmark _Ref_first Figure 1\nbookmark _Ref_second Figure 2\n@ 1 | First\nsplit columns\n"
        doc = self.build(edits, base=with_captions())
        table = next(t for t in doc.tables if next(t._tbl.iter(qn("w:drawing")), None) is not None)
        rows = [[cell._tc for cell in row.cells] for row in table.rows]
        self.assertEqual([[len(list(c.iter(qn("w:drawing")))) for c in row] for row in rows], [[1, 1], [0, 0]])
        self.assertEqual([L.text_of(c) for c in rows[1]], ["Figure 1 - First", "Figure 2 - Second"])
        self.assertEqual(list(table._tbl.iter(qn("w:tab"))), [])
        for cell in rows[1]:
            p = cell.find(qn("w:p"))
            self.assertEqual((L.style_of(p), p.find(f"{qn('w:pPr')}/{qn('w:jc')}").get(qn("w:val"))), ("Caption", "center"))
        borders = table._tbl.tblPr.find(qn("w:tblBorders"))
        self.assertEqual({b.get(qn("w:val")) for b in borders}, {"nil"})
        widths = [int(c.get(qn("w:w"))) for c in table._tbl.tblGrid.findall(qn("w:gridCol"))]
        section = doc.sections[-1]
        self.assertLessEqual(sum(widths), (section.page_width - section.left_margin - section.right_margin) // 635)
        self.assertTrue(widths[0] >= 1440 + 216 and widths[1] >= 2880 + 216, widths)
        self.assertEqual(widths[1] - widths[0], 1440, "each column is as wide as its picture, with the same room to spare")
        cached = ["".join(t.text or "" for t in result) for _, result in numbering.fields(found(doc, "See "))]
        self.assertEqual(cached, ["Figure 1", "Figure 2"])
        self.assertEqual(len(list(doc.element.body.iter(qn("a:blip")))), 3)

    def test_it_takes_two_captions_below_their_two_pictures(self):
        self.refused("edits.md:1", "@ 1 | Roadmap\nsplit columns\n", base=with_captions())
        self.refused("edits.md:1", "@ 1 | First\nsplit columns\n")
        one_picture = with_captions()
        pictures = next(p for p in one_picture.paragraphs if " - First" in p.text)._p.getprevious()
        pictures.remove(pictures.findall(qn("w:r"))[-1])
        self.refused("edits.md:1", "@ 1 | First\nsplit columns\n", base=one_picture)
        one_caption = with_captions()
        alone = M.caption(one_caption, "Figure", 3, "Alone")
        next(p for p in one_caption.paragraphs if " - First" in p.text)._p.addprevious(alone._p)
        self.refused("edits.md:1", "@ 1 | Alone\nsplit columns\n", base=one_caption)


class File(Case):
    def test_a_build_with_edits_only_records_them(self):
        self.build("<!-- why -->\n\n@ 3 | user feedback\n- , with user feedback\n+\n")
        self.assertIn("edits.md", self.manifest["text"]["files"])

    def test_a_chapter_written_from_markdown_is_not_edited(self):
        self.refused("chapter-1.md", "@ 1 | Twice\ndelete\n", chapters={"1": "# New\n\nTwice here.\n"})

    def test_the_reference_list_is_not_edited(self):
        self.refused("references.tsv", "@ references | Source 1\ndelete\n")

    def test_what_is_not_understood_is_refused_with_its_line(self):
        self.refused("edits.md:1", "delete\n")
        self.refused("edits.md:2", "@ 1 | Old question\nremove\n")
        self.refused("edits.md:1", "@ 1 | Old question\n")
        self.refused("edits.md:3", "@ 1 | Old question\ndelete\nand this\n")
        self.refused("edits.md:3", "@ 1 | bolsters\n- speed\nspeed\n")
        self.refused("edits.md:1", "@ 1 Old question\ndelete\n")


DEFECTS = (
    ("edits", "a paragraph is taken though two hold the words", "if len(matches) != count:", "if not matches:"),
    ("edits", "the first is taken whatever the place", "return matches[number - 1]", "return matches[0]"),
    ("edits", "a place beyond the count passes", "if count and not 1 <= int(place) <= int(count):", "if False:"),
    ("edits", "contents entries are found", "and not p.contents and", "and"),
    ("edits", "words twice are taken", "if total != 1:", "if total == 0:"),
    ("edits", "words may run into a link", "if found is None:", "if found is None and False:"),
    ("edits", "the new words lose the look of the old", "dress(made, look)\n        for item in made:\n            inside[0]", "for item in made:\n            inside[0]"),
    ("edits", "a paragraph is set with a citation lost", "if lost:", "if False:"),
    ("edits", "the new words look like the first word", "found[max(words, key=words.get)]", "next(iter(found.values()))"),
    ("edits", "a paragraph with a picture is set", 'raise Refused(f"{where}: the paragraph holds a picture; replace', 'str(f"{where}: the paragraph holds a picture; replace'),
    ("edits", "a paragraph with a picture is deleted", 'raise Refused(f"{where}: the paragraph holds a picture and', 'str(f"{where}: the paragraph holds a picture and'),
    ("edits", "a paragraph with a field is set", 'raise Refused(f"{where}: the paragraph holds a field', 'str(f"{where}: the paragraph holds a field'),
    ("edits", "a section break is deleted", 'raise Refused(f"{where}: the paragraph ends a section', 'str(f"{where}: the paragraph ends a section'),
    ("edits", "the only paragraph of a cell is deleted", 'raise Refused(f"{where}: the paragraph is in a table; use', 'str(f"{where}: the paragraph is in a table; use'),
    ("edits", "something is inserted in a table", 'raise Refused(f"{where}: nothing is inserted inside', 'str(f"{where}: nothing is inserted inside'),
    ("edits", "something is inserted after a section break", 'raise Refused(f"{where}: nothing is inserted after', 'str(f"{where}: nothing is inserted after'),
    ("edits", "a deleted paragraph is edited", "if paragraph in gone:", "if False:"),
    ("edits", "a row may be short", "if len(cells) != len(columns):", "if False:"),
    ("edits", "a chapter from Markdown is edited", "if chapter in self.written:", "if False:"),
    ("edits", "the reference list is edited", 'if chapter == "references":', "if False:"),
    ("edits", "a line after the operation is ignored", "        if rest:\n            raise Refused(f\"edits.md", "        if False:\n            raise Refused(f\"edits.md"),
    ("edits", "a bookmark twice passes", "if name in marks:", "if False:"),
    ("edits", "a comment is a line", "if comment:", "if False:"),
    ("edits", "a caption of another kind is labelled", "if depth == 0 and re.match(rf\"\\s*SEQ\\s+{kind}\\b\", instruction):", "if depth == 0:"),
    ("edits", "one of two captions is labelled", 'if len(found) != 1:\n            raise Refused(f"{where}: label', 'if not found:\n            raise Refused(f"{where}: label'),
    ("edits", "the label holds the word too", "begin.addprevious(start)", "paragraph.insert(1, start)"),
    ("edits", "like takes the first of several", "if len(models) != 1:", "if not models:"),
    ("edits", "like drops the section break", 'properties.extend(old.findall(w("sectPr")))', "pass"),
    ("edits", "like takes the section break of the other", 'for section in properties.findall(w("sectPr")):\n            properties.remove(section)', 'pass'),
    ("edits", "like leaves the runs", "                run.insert(0, copy.deepcopy(look))", "                pass"),
    ("edits", "one caption is split", "or len(captions) != 2 or", "or not captions or"),
    ("edits", "one picture is split", "if len(drawings) != 2:", "if not drawings:"),
    ("edits", "the tabs stay", "tab.getparent().remove(tab)\n        widths", "pass\n        widths"),
    ("edits", "the columns are equal", 'round(int(d.find(f".//{qn(\'wp:extent\')}").get("cx")) / 635) + 216', "4000"),
    ("edits", "the table has borders", 'node("tblW", w=0, type="auto"), node("jc", val="center"), borders,', 'node("tblW", w=0, type="auto"), node("jc", val="center"),'),
    ("edits", "the captions are not centred", "                centred(cell)", "                pass"),
    ("edits", "another column is changed", 'for t in below.findall(w("tc"))[at].iter(w("t")):', 'for t in below.iter(w("t")):'),
    ("edits", "nothing to replace passes", "if not changed:", "if False:"),
    ("chapters", "edits are not recorded", '("references.tsv", "edits.md", "acronyms.tsv", "bibliography.tsv")', '("references.tsv", "acronyms.tsv")'),
    ("edits", "appended words lose the look", '        dress(made, look_of(paragraph.findall(w("r"))))\n        for item in made:\n            paragraph.append(item)', "        for item in made:\n            paragraph.append(item)"),
    ("edits", "appended words go first", "            paragraph.append(item)\n\n    def drop_figure", "            paragraph.insert(1, item)\n\n    def drop_figure"),
    ("edits", "the second picture stays", "drawings[1].getparent().remove(drawings[1])", "pass"),
    ("edits", "the second caption stays", "                paragraph.remove(child)\n        for p in (pictures, paragraph):", "                pass\n        for p in (pictures, paragraph):"),
    ("edits", "the words before the reference stay", "trim_end(before, len(opening.group(0)))", "pass"),
    ("edits", "a reference without parentheses is dropped", "if not opening or not closing:", "if False:"),
    ("numbering", "two figures of a caption share a number", "for mark in enclosing:", 'for mark in [m.get(w("name")) for m in p.element.iter(w("bookmarkStart"))]:'),
)

if __name__ == "__main__":
    if "--self-test" in sys.argv:
        import selftest
        sys.exit(selftest.self_test("edits", __file__, CODE, MODULES, DEFECTS))
    unittest.main()
