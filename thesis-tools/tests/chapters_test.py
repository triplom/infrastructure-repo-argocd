#!/usr/bin/env python3
"""Tests of the chapters written in Markdown (spec 012b) on made-up documents: what each mark becomes, how figures, tables, sections and citations are
numbered and referred to, and that what is not understood is refused.

usage: chapters_test.py [--self-test]   (--self-test mutates a copy of the code one way at a time and requires the tests to fail for each)
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.environ.get("THESIS_TOOLS_DIR", os.path.dirname(HERE))
sys.path[:0] = [CODE, HERE]

from docx import Document  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402

import audit as A  # noqa: E402
import build as B  # noqa: E402
import chapters  # noqa: E402
import docxlib as L  # noqa: E402
import make_docs as M  # noqa: E402

MODULES = ("build", "docxlib", "chapters", "numbering", "audit", "edits", "layout", "bibliography")
TAKE = ("2", "3", "references")
REFERENCES = "# keys of the made-up list\nalpha\t=1\nbeta\t=2\ngamma\t=3\nnew2026\tC. New, *A new source*, 2026.\n"


def base_document(cites=False):
    """A v13: chapters 1 to 4 with one old figure in chapter 1 and in chapter 4; chapter 4 cites only when asked."""
    doc = M.new()
    M.para(doc, "Acknowledgements", "02CAPITULOSINICIAISEFINAIS")
    M.chapter(doc, 1, "Introduction")
    M.para(doc, "old one")
    M.chapter(doc, 2, "Literature Review")
    M.para(doc, "old two")
    M.chapter(doc, 3, "Methodology")
    M.section_break(M.para(doc, "old three"), start=1)
    M.chapter(doc, 4, "Proposed Solution")
    M.para(doc, "kept four [2]" if cites else "kept four")
    M.caption(doc, "Figure", 9, "A kept figure", "_Ref_kept", 77)
    M.heading(doc, "References:")
    M.para(doc, "[1] First source")
    M.para(doc, "[2] Second source")
    M.para(doc, "[3] Third source")
    return doc


def source_document():
    doc = M.new()
    M.chapter(doc, 2, "Literature Review")
    p = M.para(doc, "The studies ")
    M.internal_link(p, "_ref_3", "[3]")
    p.add_run(" and ")
    M.internal_link(p, "_ref_1", "[1]")
    p.add_run(" agree.")
    M.chapter(doc, 3, "Methodology")
    M.para(doc, "new three")
    M.heading(doc, "References:")
    for n, text in enumerate(("First source", "Second source", "Third source"), 1):
        M.bookmark(M.para(doc, f"[{n}] {text}"), f"_ref_{n}", 500 + n)
    return doc


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.text = os.path.join(self.dir, "text")
        self.data = os.path.join(self.dir, "data")
        self.out = os.path.join(self.dir, "out")
        os.makedirs(self.text)
        os.makedirs(os.path.join(self.data, "figures"))
        self.write("references.tsv", REFERENCES)

    def write(self, name, content, root=None):
        path = os.path.join(root or self.text, name)
        with open(path, "wb" if isinstance(content, bytes) else "w") as f:
            f.write(content)
        return path

    def build(self, chapters, base=None, source=None):
        for name, content in chapters.items():
            self.write(f"chapter-{name}.md", content)
        v13, extract = os.path.join(self.dir, "thesis-v13.docx"), os.path.join(self.dir, "extract.docx")
        M.save(base or base_document(), v13)
        M.save(source or source_document(), extract)
        self.manifest = B.build(v13, extract, self.out, TAKE, text=self.text, data=(self.data,))
        return Document(os.path.join(self.out, "thesis-v14.docx"))

    def chapter(self, doc, key):
        """The paragraphs of a chapter after its two heading paragraphs."""
        body = list(doc.element.body)
        start, end = L.chapter_map(body)[key]
        return body[start + 2:end]

    def refused(self, words, markdown, key="1"):
        with self.assertRaises(L.Refused) as r:
            self.build({key: markdown})
        self.assertIn(words, str(r.exception))


def styles(elements):
    return [L.style_of(e) if e.tag == qn("w:p") else "table" for e in elements]


def runs(paragraph):
    """(text, bold, italic, monospaced) of every run."""
    out = []
    for r in paragraph.iter(qn("w:r")):
        rpr = r.find(qn("w:rPr"))
        fonts = None if rpr is None else rpr.find(qn("w:rFonts"))
        out.append((L.text_of(r), rpr is not None and rpr.find(qn("w:b")) is not None, rpr is not None and rpr.find(qn("w:i")) is not None,
                    fonts is not None and fonts.get(qn("w:ascii")) == "Consolas"))
    return [x for x in out if x[0]]


def base_with_appendices():
    """A v13 with the divider and two appendices before the reference list; a heading of an appendix has no automatic number."""
    doc = base_document()
    references = next(p for p in doc.paragraphs if p.text == "References:")
    add = references.insert_paragraph_before
    add("Appendices", "02CAPITULOSINICIAISEFINAIS")
    add("Appendix A — Scripts", "06TITULOCAPITULO")
    numbering = add("A.1 old script", "07SECCAO")._p.get_or_add_pPr().get_or_add_numPr()
    numbering.get_or_add_ilvl().val = 0
    numbering.get_or_add_numId().val = 0
    add("old listing")
    add("Appendix B — Workflows", "06TITULOCAPITULO")
    add("old workflow")
    return doc


class Appendices(Case):
    def repository(self, files, tag):
        """A git repository with `files` committed and tagged; returns its directory."""
        root = os.path.join(self.dir, "repo")
        os.makedirs(root, exist_ok=True)
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.invalid",
               "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.invalid"}
        git = lambda *args: subprocess.run(["git", "-C", root, *args], env=env, check=True, capture_output=True, text=True).stdout.strip()
        if not os.path.isdir(os.path.join(root, ".git")):
            git("init", "-q")
        for name, content in files.items():
            self.write(name, content, root)
        git("add", "-A")
        git("commit", "-q", "-m", "files")
        if tag:
            git("tag", "-a", tag, "-m", tag)
        self.commit = git("rev-parse", "HEAD")
        return root

    def write_appendices(self, appendices, repos=None):
        for letter, content in appendices.items():
            self.write(f"appendix-{letter}.md", content)
        v13, extract = os.path.join(self.dir, "thesis-v13.docx"), os.path.join(self.dir, "extract.docx")
        M.save(base_with_appendices(), v13)
        M.save(source_document(), extract)
        self.manifest = B.build(v13, extract, self.out, TAKE, text=self.text, data=(self.data,), repos=repos or {})
        return Document(os.path.join(self.out, "thesis-v14.docx"))

    def after(self, doc, title):
        """The texts of the body from the paragraph `title` on."""
        texts = [L.text_of(e) for e in doc.element.body]
        return texts[texts.index(title):]

    def paragraph_of(self, doc, text):
        return next(e for e in doc.element.body if L.text_of(e) == text)

    def test_an_appendix_is_written_and_its_headings_are_not_numbered(self):
        doc = self.write_appendices({"a": "# Appendix A — Tools\n\n## A.1 setup\n\nText.\n"})
        texts = [L.text_of(e) for e in doc.element.body]
        at = texts.index("Appendix A — Tools")
        self.assertEqual(texts[at - 1:at + 4], ["Appendices", "Appendix A — Tools", "A.1 setup", "Text.", "Appendix B — Workflows"])
        number = self.paragraph_of(doc, "A.1 setup").find(f"{qn('w:pPr')}/{qn('w:numPr')}/{qn('w:numId')}")
        self.assertEqual(None if number is None else number.get(qn("w:val")), "0")
        self.assertIsNone(self.paragraph_of(doc, "Appendix A — Tools").find(f"{qn('w:pPr')}/{qn('w:pageBreakBefore')}"))

    def test_a_new_appendix_is_placed_before_the_reference_list(self):
        body = list(base_with_appendices().element.body)
        title = chapters.new_appendix(body, "appendix-e.md")
        self.assertEqual(L.chapter_start(title.getnext()), "references")

    def test_a_later_appendix_starts_a_page_and_a_new_one_goes_after_the_others(self):
        doc = self.write_appendices({"b": "# Appendix B — Flows\n\nFlows.\n", "e": "# Appendix E — Data\n\nData.\n"})
        self.assertEqual(self.after(doc, "Appendix B — Flows")[:4], ["Appendix B — Flows", "Flows.", "Appendix E — Data", "Data."])
        texts = [L.text_of(e) for e in doc.element.body]
        self.assertLess(texts.index("References"), texts.index("Appendices"))
        for title in ("Appendix B — Flows", "Appendix E — Data"):
            self.assertIsNotNone(self.paragraph_of(doc, title).find(f"{qn('w:pPr')}/{qn('w:pageBreakBefore')}"), title)
        self.assertIn("appendix-e", L.chapter_map(list(doc.element.body)))

    def test_a_heading_that_an_edit_inserts_after_the_appendices_stays_numbered(self):
        self.write("edits.md", "@ 4 | kept four\n\ninsert\n## A new section\n")
        doc = self.write_appendices({"a": "# Appendix A — T\n\nText.\n"})
        self.assertIsNone(self.paragraph_of(doc, "A new section").find(f"{qn('w:pPr')}/{qn('w:numPr')}"))

    def test_a_heading_of_an_appendix_cannot_be_referred_to(self):
        with self.assertRaises(L.Refused) as r:
            self.write_appendices({"a": "# Appendix A — T\n\n## A.1 setup {#sec:setup}\n\nSee @sec:setup.\n"})
        self.assertIn("appendix-a.md:3", str(r.exception))
        self.assertIn("type its number", str(r.exception))

    def test_an_appendix_with_another_title_is_refused(self):
        with self.assertRaises(L.Refused) as r:
            self.write_appendices({"a": "# Tools\n\nText.\n"})
        self.assertIn("starts with 'Appendix A'", str(r.exception))

    def test_a_listing_is_the_file_at_the_tag(self):
        code = '#!/bin/sh\necho "[1] Table 9"\n\techo two\n'
        root = self.repository({"run.sh": code}, "v1")
        commit = self.commit
        self.repository({"run.sh": "changed after the tag\n"}, None)
        doc = self.write_appendices({"a": "# Appendix A — T\n\n::source push@v1:run.sh\n"}, {"push": root})
        lines = self.after(doc, "Appendix A — T")[1:5]
        self.assertEqual(lines, ["  run.sh", "#!/bin/sh", 'echo "[1] Table 9"', "    echo two"])
        listed = self.paragraph_of(doc, 'echo "[1] Table 9"')
        self.assertTrue(runs(listed)[0][3], "the code font")
        self.assertIsNone(listed.find(f".//{qn('w:fldChar')}"))
        self.assertEqual(self.manifest["data"]["push@v1:run.sh"], hashlib.sha256(code.encode()).hexdigest())
        self.assertEqual(self.manifest["text"]["tags"], {"push@v1": commit})

    def test_a_listing_that_cannot_be_made_is_refused(self):
        root = self.repository({"run.sh": "x\n", "picture.png": M.png(7)}, "v1")
        for line, words in (("other@v1:run.sh", "no repository other"), ("push@v2:run.sh", "no tag v2"), ("push@v1:nothing.sh", "no file nothing.sh"),
                            ("push@v1:picture.png", "not text")):
            with self.subTest(line), self.assertRaises(L.Refused) as r:
                self.write_appendices({"a": f"# Appendix A — T\n\n::source {line}\n"}, {"push": root})
            self.assertIn(words, str(r.exception))


class Blocks(Case):
    def test_the_text_replaces_the_chapter_and_keeps_its_heading(self):
        doc = self.build({"1": "# A new title\n\nFirst line\nof one paragraph.\n\nSecond paragraph.\n"})
        texts = M.body_texts(doc)
        self.assertNotIn("old one", texts)
        self.assertIn("CHAPTER 1", texts)
        self.assertIn("A new title", texts)
        self.assertNotIn("Introduction", texts)
        self.assertEqual([L.text_of(p) for p in self.chapter(doc, "1")], ["First line of one paragraph.", "Second paragraph."])
        self.assertEqual(styles(self.chapter(doc, "1")), ["03NORMAL", "03NORMAL"])
        self.assertIn("kept four", texts)

    def test_the_divider_before_the_appendices_stays(self):
        base = base_document()
        references = next(p for p in base.paragraphs if p.text == "References:")
        references.insert_paragraph_before("Appendices", "02CAPITULOSINICIAISEFINAIS")
        references.insert_paragraph_before("Appendix A — Scripts", "06TITULOCAPITULO")
        out = self.build({"4": "# T\n\nBody.\n"}, base=base)
        texts = [L.text_of(e) for e in out.element.body]
        at = texts.index("Appendices")
        self.assertEqual(texts[at:at + 2], ["Appendices", "Appendix A — Scripts"])
        self.assertLess(texts.index("Body."), at)

    def test_the_section_break_of_a_written_chapter_stays(self):
        doc = self.build({"3": "# Methodology\n\nWritten three.\n"})
        last = self.chapter(doc, "3")[-1]
        self.assertEqual(L.text_of(last), "Written three.")
        self.assertIsNotNone(last.find(f"{qn('w:pPr')}/{qn('w:sectPr')}"))

    def test_headings_and_inline_marks(self):
        doc = self.build({"1": "# T\n\n## Two\n\n### Three\n\n#### Four\n\nA **bold** word, an *italic* one, `kubectl get [1]` and a\\* star.\n"})
        parts = self.chapter(doc, "1")
        self.assertEqual(styles(parts), ["07SECCAO", "08SUBSECO", "Heading4", "03NORMAL"])
        self.assertEqual(L.text_of(parts[3]), "A bold word, an italic one, kubectl get [1] and a* star.")
        marked = {text: (bold, italic, mono) for text, bold, italic, mono in runs(parts[3])}
        self.assertEqual(marked["bold"], (True, False, False))
        self.assertEqual(marked["italic"], (False, True, False))
        self.assertEqual(marked["kubectl get [1]"], (False, False, True))
        self.assertEqual([x[1:] for x in runs(parts[3]) if "star" in x[0]], [(False, False, False)])

    def test_a_web_link(self):
        doc = self.build({"1": "# T\n\nSee [the site](https://example.org/a_b) now.\n"})
        link = self.chapter(doc, "1")[0].find(qn("w:hyperlink"))
        self.assertEqual(doc.part.rels[link.get(qn("r:id"))].target_ref, "https://example.org/a_b")
        self.assertEqual(L.text_of(link), "the site")

    def lists(self, doc):
        out = []
        for p in self.chapter(doc, "1"):
            num = p.find(f"{qn('w:pPr')}/{qn('w:numPr')}")
            out.append((L.text_of(p), None if num is None else (num.find(qn("w:ilvl")).get(qn("w:val")), num.find(qn("w:numId")).get(qn("w:val")))))
        return out

    def test_lists(self):
        doc = self.build({"1": "# T\n\n- one\n  and more\n  - below\n- two\n\nText.\n\n1. first\n2. second\n\nText.\n\n1. again\n"})
        found = self.lists(doc)
        self.assertEqual([t for t, _ in found], ["one and more", "below", "two", "Text.", "first", "second", "Text.", "again"])
        bullet, below, first, second, again = found[0][1], found[1][1], found[4][1], found[5][1], found[7][1]
        self.assertEqual((bullet[0], below[0], below[1]), ("0", "1", bullet[1]))
        self.assertEqual(first, second)
        self.assertNotEqual(first[1], bullet[1])
        self.assertNotEqual(again[1], first[1], "a new numbered list starts at 1 again")
        numbering = doc.part.numbering_part.element
        formats = {}
        for num in numbering.findall(qn("w:num")):
            of = num.find(qn("w:abstractNumId")).get(qn("w:val"))
            abstract = [a for a in numbering.findall(qn("w:abstractNum")) if a.get(qn("w:abstractNumId")) == of][0]
            formats[num.get(qn("w:numId"))] = (abstract.find(f"{qn('w:lvl')}/{qn('w:numFmt')}").get(qn("w:val")), num.find(qn("w:lvlOverride")) is not None)
        self.assertEqual(formats[bullet[1]][0], "bullet")
        self.assertEqual(formats[again[1]], ("decimal", True))

    def test_a_code_block(self):
        doc = self.build({"1": "# T\n\n```\nkind: Deployment\n  replicas: 3   # [1] *x*\n```\n"})
        parts = self.chapter(doc, "1")
        self.assertEqual([L.text_of(p) for p in parts], ["kind: Deployment", "  replicas: 3   # [1] *x*"])
        self.assertTrue(all(mono for p in parts for _, _, _, mono in runs(p)))
        self.assertTrue(all(p.find(f"{qn('w:pPr')}/{qn('w:shd')}") is not None for p in parts))

    def test_a_code_block_of_a_language_takes_the_style_of_v13(self):
        doc = self.build({"1": "# T\n\n```bash\nrepo/\n  apps/  # [1] *x*\n```\n\n```yaml\nkind: Service\n```\n"})
        parts = self.chapter(doc, "1")
        self.assertEqual([L.style_of(p) for p in parts], ["FencedCodebash", "FencedCodeyaml"])
        first = parts[0]
        self.assertEqual(len(first.findall(f"{qn('w:r')}/{qn('w:br')}")), 1)
        self.assertEqual([t.text for t in first.iter(qn("w:t"))], ["repo/", "  apps/  # [1] *x*"])
        sizes = [r.find(f"{qn('w:rPr')}/{qn('w:sz')}") for r in first.findall(qn("w:r")) if r.find(qn("w:t")) is not None]
        self.assertEqual([s.get(qn("w:val")) for s in sizes], ["16", "16"])
        self.assertEqual(first.find(f"{qn('w:pPr')}/{qn('w:spacing')}").get(qn("w:after")), "0")

    def test_what_introduces_something_stays_with_it(self):
        doc = self.build({"1": "# T\n\n## Section\n\n### Sub\n\n**A label**\n\nPlain text.\n\n**Bold** at the start, **and end**\n\nThe tree:\n\n```bash\na\n```\n\nLast.\n"})
        kept = {L.text_of(p): p.find(f"{qn('w:pPr')}/{qn('w:keepNext')}") is not None for p in self.chapter(doc, "1")}
        self.assertEqual(kept, {"Section": True, "Sub": True, "A label": True, "Plain text.": False, "Bold at the start, and end": False,
                                "The tree:": True, "a": False, "Last.": False})

    def test_comments_are_left_out(self):
        doc = self.build({"1": "# T\n\n<!-- a note\nover two lines -->\n\nText.\n"})
        self.assertEqual([L.text_of(p) for p in self.chapter(doc, "1")], ["Text."])


def cells(table):
    return [[L.text_of(c) for c in row.findall(qn("w:tc"))] for row in table.findall(qn("w:tr"))]


class TablesAndFigures(Case):
    def test_a_written_table(self):
        doc = self.build({"1": "# T\n\n| Name | Value |\n|------|-------|\n| **a** | 1 |\n| b \\| c | 2 [@alpha] |\nTable: Two rows {#tab:two}\n\nSee Table @tab:two.\n"})
        table, caption, text = self.chapter(doc, "1")
        self.assertEqual(cells(table), [["Name", "Value"], ["a", "1"], ["b | c", "2 [1]"]])
        self.assertEqual(table.find(f"{qn('w:tblPr')}/{qn('w:tblStyle')}").get(qn("w:val")), "GridTable5Dark-Accent1")
        self.assertIsNotNone(table.findall(qn("w:tr"))[0].find(f"{qn('w:trPr')}/{qn('w:tblHeader')}"))
        self.assertEqual((L.style_of(caption), L.text_of(caption), L.text_of(text)), ("Caption", "Table 1 - Two rows", "See Table 1."))

    def test_code_in_a_cell_is_as_small_as_the_cell(self):
        table, _, body = self.chapter(self.build({"1": "# T\n\n| A | B |\n|---|---|\n| `x` | y |\nTable: One\n\nBody `z`.\n"}), "1")
        size = {L.text_of(r): [s.get(qn("w:val")) for s in r.iter(qn("w:sz"))] for r in list(table.iter(qn("w:r"))) + list(body.iter(qn("w:r")))}
        self.assertEqual((size["x"], size["y"], size["z"]), (["17"], ["17"], []))

    def test_references_in_a_cell_are_as_small_as_the_cell(self):
        text = "# T\n\n## S {#sec:s}\n\n| A | B |\n|---|---|\n| Table @tab:one | Section @sec:s [@alpha; @beta] |\nTable: One {#tab:one}\n\nBody Table @tab:one [@alpha].\n"
        _, table, _, body = self.chapter(self.build({"1": text}), "1")
        sizes = lambda e: {tuple(s.get(qn("w:val")) for s in r.iter(qn("w:sz"))) for r in e.iter(qn("w:r"))}
        self.assertEqual((sizes(table), sizes(body)), ({("17",)}, {()}))
        # a reference to a caption copies the look of the caption when Word updates it, unless the field asks for the look of its code
        asked = lambda e: {"\\* CHARFORMAT" in i.text for i in e.iter(qn("w:instrText"))}
        self.assertEqual((asked(table), asked(body)), ({True}, {False}))

    def test_a_generated_table_with_chosen_columns(self):
        self.write("cells.csv", 'Scenario,"Commit to Ready (s)",Other\nincremental,206.4,x\n"drift, live",12.0,y\n', self.data)
        doc = self.build({"1": "# T\n\nTable @tab:cells.\n\n::table cells.csv {#tab:cells}\nColumns: Commit to Ready (s); Scenario\nTable: The cells\n"})
        self.assertEqual(cells(self.chapter(doc, "1")[1]), [["Commit to Ready (s)", "Scenario"], ["206.4", "incremental"], ["12.0", "drift, live"]])
        self.assertEqual(list(self.manifest["data"]), ["cells.csv"])

    def widths(self, header, row):
        self.write("w.csv", ",".join(header) + "\n" + ",".join(row) + "\n", self.data)
        table = self.chapter(self.build({"1": "# T\n\n::table w.csv {#tab:w}\nTable: W\n"}), "1")[0]
        sizes = {s.get(qn("w:val")) for s in table.iter(qn("w:sz"))}
        return [int(c.get(qn("w:w"))) for c in table.find(qn("w:tblGrid"))], sizes

    def test_a_narrow_column_keeps_room_for_its_longest_word(self):
        long = "many words that wrap " * 5
        widths, sizes = self.widths(("Treatment", "A", "B", "C"), ("push", long, long, long))
        self.assertGreaterEqual(widths[0], 9 * 85 + 216)
        self.assertLessEqual(sum(widths), 9070)
        self.assertGreater(widths[1], widths[0])
        self.assertEqual(sizes, {"17"})

    def test_the_address_of_a_link_does_not_widen_its_column(self):
        def widths(cell):
            text = "# T\n\n| File | Purpose |\n|---|---|\n| " + cell + " | " + "many words that wrap " * 3 + "|\nTable: W {#tab:w}\n\nSee @tab:w.\n"
            table = self.chapter(self.build({"1": text}), "1")[0]
            return [int(c.get(qn("w:w"))) for c in table.find(qn("w:tblGrid"))]

        address = "https://github.com/owner/repository/blob/v1/scripts/a_directory_with_a_long_name/run.sh"
        self.assertEqual(widths(f"[run.sh]({address}), **`teardown.sh`**"), widths("run.sh, teardown.sh"))

    def test_a_wide_table_has_smaller_letters_and_fits(self):
        widths, sizes = self.widths(["incremental-change"] * 11, ["1"] * 11)
        self.assertLessEqual(sum(widths), 9070)
        self.assertEqual(sizes, {"14"})

    def test_figures_are_numbered_over_the_whole_document(self):
        self.write("figures/plot.png", M.png(40), self.data)
        self.write("own.png", M.png(50))
        doc = self.build({"1": "# T\n\nFigures @fig:plot and @fig:own.\n\n![A plot](figures/plot.png){#fig:plot}\n\n![Mine](own.png){#fig:own width=8cm}\n"})
        text, picture, caption, second, second_caption = self.chapter(doc, "1")
        self.assertEqual((L.text_of(text), L.text_of(caption), L.text_of(second_caption)), ("Figures 1 and 2.", "Figure 1 - A plot", "Figure 2 - Mine"))
        blob = lambda p: doc.part.rels[next(p.iter(qn("a:blip"))).get(qn("r:embed"))].target_part.blob
        self.assertEqual((blob(picture), blob(second)), (M.png(40), M.png(50)))
        width = lambda p: int(next(p.iter(qn("wp:extent"))).get("cx"))
        self.assertEqual((width(second), width(picture) <= 16 * 360000), (8 * 360000, True))
        kept = [L.text_of(p) for p in self.chapter(doc, "4")]
        self.assertIn("Figure 3 - A kept figure", kept, "a figure of a kept chapter is renumbered as Word would")
        instructions = [i.text for p in (text,) for i in p.iter(qn("w:instrText"))]
        self.assertEqual(len(instructions), 2)
        self.assertTrue(all(i.strip().startswith("REF _Ref_fig_") for i in instructions))

    def test_sections_are_referred_to_by_number(self):
        doc = self.build({"1": "# T\n\nSee Section @sec:deep.\n\n## One\n\n## Two\n\n### Deep {#sec:deep}\n"})
        self.assertEqual(L.text_of(self.chapter(doc, "1")[0]), "See Section 1.2.1.")

    def test_the_built_references_satisfy_the_audit(self):
        self.write("figures/plot.png", M.png(40), self.data)
        doc = self.build({"1": "# T\n\nFigure @fig:plot shows Table @tab:t.\n\n![A plot](figures/plot.png){#fig:plot}\n\n| a |\n|---|\n| 1 |\nTable: T {#tab:t}\n"})
        codes = {(f.code, f.key) for f in A.audit(doc) if f.code.startswith(("F-", "T-", "L-"))}
        self.assertEqual(codes, {("F-UNREF", "2")}, "only the kept figure of chapter 4 is never referred to")


def references(doc):
    return [L.text_of(p) for p in Chapters.paragraphs(doc, "references")]


class Chapters:
    @staticmethod
    def paragraphs(doc, key):
        body = list(doc.element.body)
        start, end = L.chapter_map(body)[key]
        return [e for e in body[start + 1:end] if e.tag == qn("w:p") and L.text_of(e)]


def anchors(paragraph):
    return [(h.get(qn("w:anchor")), L.text_of(h)) for h in paragraph.findall(qn("w:hyperlink"))]


class Citations(Case):
    def test_by_key_with_the_numbers_of_the_list_while_a_kept_chapter_cites(self):
        doc = self.build({"1": "# T\n\nAs [@new2026; @beta] say.\n"}, base=base_document(cites=True))
        paragraph = self.chapter(doc, "1")[0]
        self.assertEqual(L.text_of(paragraph), "As [4], [2] say.")
        self.assertEqual(anchors(paragraph), [("_ref_4", "[4]"), ("_ref_2", "[2]")])
        self.assertEqual(references(doc), ["[1] First source", "[2] Second source", "[3] Third source", "[4]C. New, A new source, 2026."])
        marks = [m.get(qn("w:name")) for p in Chapters.paragraphs(doc, "references") for m in p.iter(qn("w:bookmarkStart"))]
        self.assertEqual(marks, ["_ref_1", "_ref_2", "_ref_3", "_ref_4"])
        self.assertEqual(self.manifest["numbering"], "as-extract")

    def test_numbered_by_first_appearance_when_no_kept_chapter_cites(self):
        doc = self.build({"1": "# T\n\nFirst [@new2026], then [@gamma].\n"})
        self.assertEqual(L.text_of(self.chapter(doc, "1")[0]), "First [1], then [2].")
        two = self.chapter(doc, "2")[0]
        self.assertEqual(L.text_of(two), "The studies [2] and [3] agree.")
        self.assertEqual(anchors(two), [("_ref_2", "[2]"), ("_ref_3", "[3]")])
        self.assertEqual(references(doc), ["[1]C. New, A new source, 2026.", "[2] Third source", "[3] First source"], "what nobody cites is not listed")
        marks = [m.get(qn("w:name")) for p in Chapters.paragraphs(doc, "references") for m in p.iter(qn("w:bookmarkStart"))]
        self.assertEqual(marks, ["_ref_1", "_ref_2", "_ref_3"])
        self.assertEqual(self.manifest["numbering"], "first-appearance")
        self.assertEqual([f.code for f in A.audit(doc) if f.code.startswith("C-")], [])

    def ranges(self, first):
        source = source_document()
        [p for p in source.paragraphs if p.text == "new three"][0].add_run(" See [1] to [3] and [1–2].")
        doc = self.build({"1": f"# T\n\n{first}\n"}, source=source)
        return L.text_of(self.chapter(doc, "3")[0])

    def test_a_range_that_no_longer_runs_is_listed(self):
        self.assertEqual(self.ranges("[@beta] first, [@new2026] second."), "new three See [1], [3], [4] and [1], [4].")

    def test_a_range_that_still_runs_stays_a_range(self):
        self.assertEqual(self.ranges("[@gamma] first."), "new three See [1]–[3] and [2], [3].")

    def test_a_citation_control_of_the_base_is_carried(self):
        base = base_document()
        [p for p in base.paragraphs if p.text == "old one"][0]._p.append(M.control("MENDELEY_CITATION_v3_x", "[2]", 4242))
        doc = self.build({"1": "# T\n\nAs [@mendeley:1] says, twice [@mendeley:1].\n"}, base=base)
        paragraph = self.chapter(doc, "1")[0]
        controls = paragraph.findall(qn("w:sdt"))
        self.assertEqual([c.find(f"{qn('w:sdtPr')}/{qn('w:tag')}").get(qn("w:val")) for c in controls], ["MENDELEY_CITATION_v3_x"] * 2)
        self.assertEqual(len({c.find(f"{qn('w:sdtPr')}/{qn('w:id')}").get(qn("w:val")) for c in controls}), 2)
        self.assertEqual(L.text_of(paragraph), "As [1] says, twice [1].")

    def test_a_control_of_a_source_that_changed_is_refused(self):
        base = base_document()
        [p for p in base.paragraphs if p.text == "old one"][0]._p.append(M.control("MENDELEY_CITATION_v3_x", "[2]", 4242))
        [p for p in base.paragraphs if p.text == "[2] Second source"][0].runs[0].text = "[2] A wholly different work of 2019"
        with self.assertRaises(L.Refused) as r:
            self.build({"1": "# T\n\n[@mendeley:1]\n"}, base=base)
        self.assertIn("mendeley:1", str(r.exception))


class Refusals(Case):
    def test_what_is_not_understood(self):
        for markdown, words in (
                ("Text first.\n", "chapter-1.md:1"), ("# T\n\n# Another\n", "one title"), ("# T\n\n##### Five\n", ":3"), ("# T\n\n> quoted\n", ":3"),
                ("# T\n\n* star list\n", ":3"), ("# T\n\n---\n", ":3"), ("# T\n\n```\nnever closed\n", "not closed"), ("# T\n\n```json\n{}\n```\n", "json"),
                ("# T\n\n<!-- open\n", "not closed"),
                ("# T\n\n| a |\n| b |\n", "separator"), ("# T\n\n| a |\n|---|\n| 1 |\n\nText.\n", "caption"), ("# T\n\n| a | b |\n|---|---|\n| 1 |\nTable: x\n", "cells"),
                ("# T\n\nTable: stray\n", ":3"), ("# T\n\n![x](missing.png){#fig:x}\n", "missing.png"), ("# T\n\n![x](a.png)\n", ":3"),
                ("# T\n\nA [3] typed.\n", "by key"), ("# T\n\nSome <br> html.\n", "HTML"), ("# T\n\nA note[^1].\n", "footnote"),
                ("# T\n\n**open\n", "not closed"), ("# T\n\n`open\n", "`"), ("# T\n\nSee @fig:nowhere.\n", "fig:nowhere"), ("# T\n\n[@unknown]\n", "unknown"),
                ("# T\n\n[@alpha, p. 3]\n", "citation"), ("# T\n\n[@mendeley:9]\n", "mendeley:9"),
                ("# T\n\n![x](../a.png){#fig:x}\n", "outside"), ("# T\n\n::table missing.csv {#tab:m}\nTable: x\n", "missing.csv")):
            with self.subTest(markdown=markdown):
                self.refused(words, markdown)

    def test_a_column_that_the_table_does_not_have(self):
        self.write("c.csv", "a,b\n1,2\n", self.data)
        self.refused("Column", "# T\n\n::table c.csv {#tab:c}\nColumns: z\nTable: x\n")

    def test_an_identifier_twice(self):
        self.write("figures/p.png", M.png(1), self.data)
        self.refused("twice", "# T\n\n![a](figures/p.png){#fig:a}\n\n![b](figures/p.png){#fig:a}\n")

    def test_references_that_cannot_be_read(self):
        for content, words in (("alpha\n", "references.tsv:1"), ("a\t=1\na\t=2\n", "twice"), ("a\t=9\n", "=9"), ("mendeley:1\tx\n", "key")):
            with self.subTest(content=content):
                self.write("references.tsv", content)
                self.refused(words, "# T\n\nText.\n")

    def test_a_chapter_the_thesis_does_not_have(self):
        self.refused("chapter 7", "# T\n\nText.\n", key="7")

    def test_a_text_directory_without_chapters(self):
        with self.assertRaises(L.Refused) as r:
            self.build({})
        self.assertIn("no chapter", str(r.exception))


class Manifest(Case):
    def test_the_manifest_records_the_text_without_its_words(self):
        self.build({"1": "# T\n\nA secret sentence.\n"})
        with open(os.path.join(self.out, "manifest.json")) as f:
            text = f.read()
        self.assertEqual(sorted(json.loads(text)["text"]["files"]), ["chapter-1.md", "references.tsv"])
        self.assertTrue(all(re.fullmatch(r"[0-9a-f]{64}", h) for h in json.loads(text)["text"]["files"].values()))
        self.assertNotIn("secret", text)


DEFECTS = (
    ("chapters", "the heading paragraphs are replaced too", "replaced = body[body.index(title) + 1:end]", "replaced = body[start:end]"),
    ("chapters", "the old title stays", "retitle(title, heading)", "pass"),
    ("chapters", "lines are separate paragraphs", '" ".join(buffer)', "buffer[0]"),
    ("chapters", "every heading is a section", 'HEADINGS = {2: "07SECCAO", 3: "08SUBSECO", 4: "Heading4"}', 'HEADINGS = {2: "07SECCAO", 3: "07SECCAO", 4: "07SECCAO"}'),
    ("chapters", "bold is plain", "bold = not bold", "pass"),
    ("chapters", "inline code is prose", 'run(token[1:-1], mono=True, size=size)', 'run(token[1:-1], size=size)'),
    ("chapters", "code in a cell is as large as prose", 'run(token[1:-1], mono=True, size=size)', 'run(token[1:-1], mono=True)'),
    ("chapters", "a numbered list goes on", "self.numbered = None  # the next list starts again", "pass"),
    ("chapters", "second level is first", 'level = 1 if item.group(1) else 0', 'level = 0'),
    ("chapters", "a language is ignored", "if language:", "if False:"),
    ("chapters", "every language is bash", "CODE_STYLES[language]", 'CODE_STYLES["bash"]'),
    ("chapters", "an unknown language passes", "if language and language not in CODE_STYLES:", "if False:"),
    ("chapters", "lines of code run together", 'runs.append(element("r", element("br")))', "pass"),
    ("chapters", "a label may end a page", "if LABEL.fullmatch(text) or", "if"),
    ("chapters", "a line that introduces may end a page", 'or text.endswith(":") else', "else"),
    ("chapters", "every paragraph is kept with the next", 'if LABEL.fullmatch(text) or text.endswith(":") else []', "if True else []"),
    ("chapters", "a comment is text", 'if line.startswith("<!--"):', 'if line.startswith("<!--x"):'),
    ("chapters", "a table needs no caption", '    if not match:\n        raise Refused(f"{where}: a table', '    if not match:\n        match = re.match(CAPTION, "Table: x")\n    if False:\n        raise Refused(f"{where}: a table'),
    ("chapters", "rows may be short", "if any(len(r) != len(rows[0]) for r in rows):", "if False:"),
    ("chapters", "a cross-reference that Word updates in a cell is as large as prose", 'return element("r", *look, child)', 'return element("r", child)'),
    ("chapters", "a reference to a caption takes the size of the caption", 'look = " \\\\* CHARFORMAT" if size else ""', 'look = ""'),
    ("chapters", "a citation in a cell is as large as prose", "out.extend(self.cite(token, where, size))", "out.extend(self.cite(token, where))"),
    ("chapters", "appendices are not written", 'for kind in ("chapter", "appendix") for p', 'for kind in ("chapter",) for p'),
    ("chapters", "headings of an appendix are numbered", "made.replace(made.pPr, copy.deepcopy(self.looks[HEADINGS[level]]))", "pass"),
    ("chapters", "what an edit inserts looks like an appendix", "converter.appendix, converter.looks = False, {}", "pass"),
    ("chapters", "a heading of an appendix can be referred to", "if heading.group(3) and self.appendix:", "if False:"),
    ("chapters", "a later appendix shares the page", "title.pPr.get_or_add_pageBreakBefore()", "pass"),
    ("chapters", "a new appendix goes after the reference list", 'body[found["references"][0]].addprevious(title)', "body[-1].addprevious(title)"),
    ("chapters", "an appendix may have any title", "if letter and not re.match(", "if False and not re.match("),
    ("chapters", "a listing is not the file at the tag", 'found = self.git(name, "cat-file", "blob", f"{commit}:{path}")', 'found = self.git(name, "cat-file", "blob", f"HEAD:{path}")'),
    ("chapters", "the commit of a listing is not recorded", 'self.tags[f"{name}@{tag}"] = commit', "pass"),
    ("chapters", "a file that is not text is listed", 'raise Refused(f"{where}: {path} is not text")', "pass"),
    ("chapters", "a tab in a listing stays", "line.expandtabs(4)", "line"),
    ("chapters", "columns are as wide as their text", "least = [x * size * 6 + CELL_MARGINS for x in words]", "least = [0 for x in words]"),
    ("chapters", "the address of a link widens its column", "[[visible(cell) for cell in row] for row in rows]", "rows"),
    ("chapters", "every table has the same letters", "size = CELL_SIZE if columns <= 6 else 15 if columns <= 8 else 14", "size = CELL_SIZE"),
    ("chapters", "a table is wider than the page", "return [TABLE_WIDTH * x // sum(least) for x in least]", "return least"),
    ("chapters", "columns are as in the file", "picked = [header.index(c) for c in columns]", "picked = list(range(len(columns)))"),
    ("chapters", "a path may leave the directories", 'if os.path.isabs(name) or ".." in name.split("/"):', "if False:"),
    ("chapters", "a typed citation passes", "if re.search(TYPED, literal):", "if False:"),
    ("chapters", "html passes", "if re.search(HTML, literal):", "if False:"),
    ("chapters", "an open mark passes", "if bold or italic:", "if False:"),
    ("chapters", "a missing target passes", "if target not in self.defined:", "if False:"),
    ("chapters", "an identifier twice passes", "if mark in self.defined:", "if False:"),
    ("chapters", "a key twice passes", "if key in keys or key in new:", "if False:"),
    ("chapters", "a carried control keeps its identifier", 'identity.set(w("val"), str(self.control_id()))', "pass"),
    ("chapters", "a control of a changed source is carried", "if set(L.cited_numbers(L.text_of(control))) & self.changed:", "if False:"),
    ("numbering", "kept figures keep their numbers", "if match and not p.contents:", "if match and not p.contents and p.chapter != \"4\":"),
    ("numbering", "figures and tables share a count", "counters[kind] += 1", 'kind = "Figure"; counters[kind] += 1'),
    ("numbering", "sections count without their chapter", 'value = ".".join([chapter] + [str(n) for n in depth[: level + 1]])', 'value = ".".join([str(n) for n in depth[: level + 1]])'),
    ("numbering", "kept citations do not stop the numbering", "if kept_cites:", "if False:"),
    ("numbering", "what nobody cites is listed", "for entry in unused:\n        entry.getparent().remove(entry)", "for entry in unused:\n        pass"),
    ("numbering", "links keep their old target", 'h.set(w("anchor"), f"_ref_{mapping[int(match.group(1))]}")', "pass"),
    ("numbering", "a range keeps its ends", "if ranged:", "if False:"),
    ("numbering", "the list is not sorted", "for entry in sorted(used, key=lambda e: mapping[number_of[e]]):", "for entry in used:"),
    ("docxlib", "the chapter before the appendices takes their divider", 'return "appendices"', "return None"),
    ("docxlib", "a range with words is two numbers", r'r"\]\s*(?:[-–]|\bto\b)\s*\["', r'r"\]\s*[-–]\s*\["'),
    ("build", "the text is not recorded", '"text": written,', '"text": None,'),
)

if __name__ == "__main__":
    if "--self-test" in sys.argv:
        import selftest
        sys.exit(selftest.self_test("chapters", __file__, CODE, MODULES, DEFECTS))
    unittest.main()
