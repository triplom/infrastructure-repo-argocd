#!/usr/bin/env python3
"""Tests of thesis-tools/audit.py (spec 012): a made-up document with nothing to report, then one defect at a time for every check.

usage: audit_test.py [--self-test]   (--self-test mutates a copy of the code one way at a time and requires the tests to fail for each)
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.environ.get("THESIS_TOOLS_DIR", os.path.dirname(HERE))
sys.path[:0] = [CODE, HERE]

import audit as A  # noqa: E402
import make_docs as M  # noqa: E402

MODULES = ("audit", "docxlib")


def document(extra=None, six=None, entries=("[1] First source", "[2] Second source"), acronyms=("CD – Continuous Delivery",)):
    """A document in order. `six` adds to Chapter 6; `extra` adds chapters before the references."""
    doc = M.new()
    M.para(doc, "List of Acronyms", "02CAPITULOSINICIAISEFINAIS")
    for a in acronyms:
        M.para(doc, a)
    M.chapter(doc, 1, "Introduction")
    M.para(doc, "Delivery (CD) is studied [1].")
    M.chapter(doc, 6, "Evaluation")
    M.para(doc, "Figure 1 shows the run [2].")
    M.caption(doc, "Figure", 1, "The run", "_Ref_fig", 901)
    M.para(doc, "See Table 1.")
    M.caption(doc, "Table", 1, "The cells", "_Ref_tab", 902)
    if six:
        six(doc)
    if extra:
        extra(doc)
    M.heading(doc, "References:")
    for e in entries:
        M.para(doc, e)
    return doc


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def file(self, name, text):
        path = os.path.join(self.dir, name)
        with open(path, "w") as f:
            f.write(text)
        return path

    def found(self, doc, **options):
        return sorted((f.code, f.key) for f in A.audit(doc, **options))


class References(Case):
    def test_a_document_in_order(self):
        self.assertEqual(self.found(document()), [])

    def test_a_figure_and_a_table_nobody_refers_to(self):
        def six(doc):
            M.caption(doc, "Figure", 2, "Alone")
            M.caption(doc, "Table", 2, "Alone")
        self.assertEqual(self.found(document(six=six)), [("F-UNREF", "2"), ("T-UNREF", "2")])

    def test_a_reference_field_is_a_reference(self):
        def six(doc):
            M.caption(doc, "Figure", 2, "By field", "_Ref_two", 903)
            M.field(M.para(doc, "shown in "), "REF _Ref_two \\h", "there")
        self.assertEqual(self.found(document(six=six)), [])

    def test_a_list_and_a_range_of_numbers_are_references(self):
        def six(doc):
            for n in (2, 3, 4):
                M.caption(doc, "Figure", n, "More")
            M.para(doc, "Figures 2 and 4 differ.")
            M.para(doc, "Figures 2–4 show it.")
        self.assertEqual(self.found(document(six=six)), [])

    def test_a_caption_number_typed_by_hand(self):
        def six(doc):
            M.para(doc, "Table 2a - Searches", "Caption")
            M.para(doc, "Figure 2 - Alone (Table 6 of [1])", "Caption")
            M.para(doc, "As Table 2a and Figure 2 show.")
        self.assertEqual(self.found(document(six=six)), [("F-TYPED", "2"), ("T-TYPED", "2a")])

    def test_a_letter_after_a_field_is_typed_too(self):
        def six(doc):
            p = M.para(doc, "Table ", "Caption")
            M.field(p, "SEQ Table \\* ARABIC", "2")
            p.add_run("a - Searches")
            M.para(doc, "As Table 2a shows.")
        self.assertEqual(self.found(document(six=six)), [("T-TYPED", "2a")])

    def test_two_fields_number_two_captions_of_one_paragraph(self):
        def six(doc):
            p = M.caption(doc, "Figure", 2, "Left")
            p.add_run(" Figure ")
            M.field(p, "SEQ Figure \\* ARABIC", "3")
            p.add_run(" - Right")
            M.para(doc, "Figures 2 and 3 show them.")
        self.assertEqual(self.found(document(six=six)), [])

    def test_a_typed_caption_beside_a_numbered_one(self):
        def six(doc):
            p = M.caption(doc, "Figure", 2, "Left")
            p.add_run(" Figure 3 - Right")
            M.para(doc, "Figures 2 and 3 show them.")
        self.assertEqual(self.found(document(six=six)), [("F-TYPED", "3")])

    def test_a_number_that_no_figure_or_table_has(self):
        def six(doc):
            M.para(doc, "Figure 9 and Table 8 show it.")
        self.assertEqual(self.found(document(six=six)), [("F-MISSING", "9"), ("T-MISSING", "8")])

    def test_the_list_of_figures_is_no_reference(self):
        def six(doc):
            M.caption(doc, "Figure", 2, "Alone")
            M.para(doc, "Figure 2 - Alone 7", "TableofFigures")
        self.assertEqual(self.found(document(six=six)), [("F-UNREF", "2")])

    def test_links_without_a_target(self):
        def six(doc):
            M.internal_link(M.para(doc, "see "), "_Nowhere", "here")
            M.field(M.para(doc, "see "), "REF _Gone \\h", "x")
        self.assertEqual(self.found(document(six=six)), [("L-BROKEN", "_Gone"), ("L-BROKEN", "_Nowhere")])

    def test_the_table_of_contents_is_left_to_word(self):
        doc = document()
        M.contents(doc, [("_TocOld", "A heading that is gone 3")])
        self.assertEqual(self.found(doc), [])

    def test_an_appendix_that_does_not_exist(self):
        def extra(doc):
            M.heading(doc, "Appendix A — Scripts")
            M.para(doc, "As Appendix A and Appendix E list.")
        self.assertEqual(self.found(document(extra=extra)), [("X-APPENDIX", "E")])


class Citations(Case):
    def test_a_citation_without_an_entry_and_an_entry_nobody_cites(self):
        def six(doc):
            M.para(doc, "as shown [7].")
        self.assertEqual(self.found(document(six=six)), [("C-NOENTRY", "7")])
        self.assertEqual(self.found(document(entries=("[1] First", "[2] Second", "[3] Third"))), [("C-UNCITED", "3")])

    def test_lists_and_ranges_cite_each_number(self):
        def six(doc):
            M.para(doc, "as shown [1, 2] and [3]–[5].")
        entries = tuple(f"[{n}] Source {n}" for n in range(1, 6))
        self.assertEqual(self.found(document(six=six, entries=entries)), [])
        def range_in_one(doc):
            M.para(doc, "as shown [3-5].")
        self.assertEqual(self.found(document(six=range_in_one, entries=entries)), [])
        def range_in_words(doc):
            M.para(doc, "as shown [3] to [5].")
        self.assertEqual(self.found(document(six=range_in_words, entries=entries)), [])

    def test_code_and_indices_cite_nothing(self):
        def six(doc):
            M.para(doc, "x = rows[7] + [9]", font="Consolas")
            M.para(doc, "run [8]", "FencedCodebash")
            M.para(doc, "the item [0] of the list")
        self.assertEqual(self.found(document(six=six)), [])

    def test_numbers_follow_the_first_citation(self):
        doc = document()
        first = [p for p in doc.paragraphs if p.text.startswith("Delivery")][0]
        first.runs[0].text = "Delivery (CD) is studied [2] and [1]."
        self.assertEqual(self.found(doc), [("C-ORDER", "1")])

    def test_a_kept_sentence_that_now_cites_another_source(self):
        base = document()
        doc = document(entries=("[1] A wholly different work of 2019", "[2] Second source"))
        M.para(doc, "unused")
        self.assertEqual(self.found(doc, base=base), [("C-STALE", "1:1")])
        rewritten = document(entries=("[1] A wholly different work of 2019", "[2] Second source"))
        [p for p in rewritten.paragraphs if p.text.startswith("Delivery")][0].runs[0].text = "Delivery (CD) is new text [1]."
        self.assertEqual(self.found(rewritten, base=base), [])


class Text(Case):
    def test_placeholders(self):
        def six(doc):
            M.para(doc, "Click or tap here to enter text.")
            M.para(doc, "Error! Reference source not found.")
            M.para(doc, "TODO write this")
            M.para(doc, "# TODO in a script", font="Consolas")
        self.assertEqual(self.found(document(six=six)), [("P-HOLDER", "Click or tap here"), ("P-HOLDER", "Error!"), ("P-HOLDER", "TODO")])

    def test_numbers_of_the_evaluation_are_in_a_generated_table(self):
        def six(doc):
            M.para(doc, "It took 12.5 s, 1,200 ms and 40% more, in 3 clusters.")
            table = doc.add_table(rows=1, cols=1)
            table.cell(0, 0).text = "7 MiB"
        doc = document(six=six)
        table = self.file("tables.md", "| a | b |\n|---|---|\n| 12.5 | 1200 |\n| 7.0 | x |\n")
        self.assertEqual(self.found(doc, tables=[table]), [("N-UNTRACED", "40 %")])
        allowed = self.file("allow.tsv", "# number\tsource\n40\tapi.github.com run 1\n")
        self.assertEqual(self.found(doc, tables=[table], allow=allowed), [])
        self.assertEqual(self.found(doc), [], "without tables the numbers are not checked")

    def test_numbers_before_the_evaluation_are_not_checked(self):
        doc = document()
        [p for p in doc.paragraphs if p.text.startswith("Delivery")][0].add_run(" It grew 40% in 3 s.")
        self.assertEqual(self.found(doc, tables=[self.file("t.md", "| 1 |\n")]), [])

    def test_american_spelling(self):
        def six(doc):
            M.para(doc, "The organization optimized the behavior and analyzed its size; it was seized by Kustomize and a kustomization.")
            M.para(doc, "color = 'optimize'", font="Consolas")
        self.assertEqual(self.found(document(six=six, entries=("[1] First", "[2] Containerization of color"))),
                         [("S-SPELLING", w) for w in ("analyzed", "behavior", "optimized", "organization")])

    def test_portuguese_is_not_checked(self):
        doc = document()
        first = doc.paragraphs[0]
        for text, style in (("Resumo", "02CAPITULOSINICIAISEFINAIS"), ("A organization do color.", None), ("Abstract", "02CAPITULOSINICIAISEFINAIS"), ("The color.", None)):
            first._p.addprevious(M.para(doc, text, style)._p)
        self.assertEqual(self.found(doc), [("S-SPELLING", "color")])

    def test_acronyms(self):
        def six(doc):
            M.para(doc, "The APIs of two CDs.")
        self.assertEqual(self.found(document(six=six, acronyms=("CD – Continuous Delivery", "SBOM – Software Bill of Materials"))),
                         [("A-ACRONYM", "API"), ("A-UNUSED", "SBOM")])


class Results(Case):
    def test_accepted_findings_do_not_fail(self):
        def six(doc):
            M.para(doc, "TODO")
        accepted = self.file("accepted.tsv", "# code\tkey\treason\nP-HOLDER\tTODO\tkept on purpose\nF-UNREF\t9\tnever there\n")
        findings = A.audit(document(six=six), accepted=accepted)
        self.assertEqual(sorted((f.code, f.key, f.accepted) for f in findings), [("P-HOLDER", "TODO", True), ("X-ACCEPT", "F-UNREF 9", False)])
        self.assertFalse(A.failed(findings))

    def test_an_acceptance_needs_a_reason(self):
        with self.assertRaises(ValueError):
            A.audit(document(), accepted=self.file("accepted.tsv", "P-HOLDER\tTODO\t \n"))

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return A.main(list(args)), out.getvalue()

    def test_the_command_line(self):
        good = M.save(document(), os.path.join(self.dir, "good.docx"))
        code, _ = self.run_cli(good)
        self.assertEqual(code, 0)

        def six(doc):
            M.para(doc, "as a secret sentence shows [7].")
            M.caption(doc, "Figure", 2, "Alone")
        bad = M.save(document(six=six), os.path.join(self.dir, "bad.docx"))
        report, counts = os.path.join(self.dir, "audit.md"), os.path.join(self.dir, "counts.tsv")
        code, printed = self.run_cli(bad, "--report", report, "--counts", counts)
        self.assertEqual(code, 1)
        with open(report) as f:
            text = f.read()
        self.assertIn("C-NOENTRY", text)
        self.assertIn("secret sentence", text)
        with open(counts) as f:
            table = f.read()
        self.assertEqual(table, "code\tseverity\topen\taccepted\nC-NOENTRY\terror\t1\t0\nF-UNREF\twarning\t1\t0\n")
        self.assertNotIn("secret", printed)

    def test_warnings_alone_do_not_fail(self):
        def six(doc):
            M.caption(doc, "Figure", 2, "Alone")
        path = M.save(document(six=six), os.path.join(self.dir, "warn.docx"))
        code, _ = self.run_cli(path)
        self.assertEqual(code, 0)


DEFECTS = (
    ("docxlib", "code is prose", "return monospaced > len(text) / 2", "return False"),
    ("docxlib", "a list of figures is text", 'style.startswith("TOC") or style == "TableofFigures"', 'style.startswith("TOC")'),
    ("audit", "a typed number passes", "if numbered[kind] > sequence_fields(p.element, kind) or not number.isdigit():", "if not number.isdigit():"),
    ("audit", "a letter after a number passes", "if numbered[kind] > sequence_fields(p.element, kind) or not number.isdigit():", "if numbered[kind] > sequence_fields(p.element, kind):"),
    ("audit", "one field numbers every caption", "numbered[kind] += 1", "numbered[kind] = 1"),
    ("audit", "a figure needs no reference", "if (kind, number) not in used:", "if False:"),
    ("audit", "a reference field counts for nothing", "used.update(labels[t] for t in p.targets if t in labels)", "pass"),
    ("audit", "a range names its ends only", "numbers = expand(numbers)", "pass"),
    ("audit", "a number nobody has passes", "if (kind, number) not in captions:", "if False:"),
    ("audit", "a link may point nowhere", "if target not in marks:", "if False:"),
    ("audit", "any appendix exists", "if letter not in appendices:", "if False:"),
    ("audit", "a citation needs no entry", "if number not in entries:", "if False:"),
    ("audit", "an entry needs no citation", "if number not in cited:", "if False:"),
    ("docxlib", "a range of citations is two", 'r"\\]\\s*(?:[-–]|\\bto\\b)\\s*\\["', 'r"\\]\\s*[~]\\s*\\["'),
    ("docxlib", "item zero is a citation", "if number)", "if number >= 0)"),
    ("audit", "any order of numbers", "if number < highest:", "if False:"),
    ("audit", "a new sentence is stale too", "if p.text in before:", "if True:"),
    ("docxlib", "every entry has changed", "ratio() < 0.6", "ratio() < 1.01"),
    ("audit", "no placeholder is one", "for match in PLACEHOLDERS.finditer(p.text):", "for match in []:"),
    ("audit", "every chapter is checked for numbers", 'EVALUATION = ("6", "7", "8")', 'EVALUATION = ("1", "6", "7", "8")'),
    ("audit", "a thousands separator splits a number", 'value.replace(",", "")', "value"),
    ("audit", "any number is traced", "if value not in known:", "if False:"),
    ("audit", "size is American", "(?![a-z]*(?:siz|seiz|priz|kustom))", ""),
    ("audit", "a product name is American spelling", "|kustom", ""),
    ("audit", "Portuguese is checked", 'PORTUGUESE = ("resumo", "dedicat")', 'PORTUGUESE = ("nothing",)'),
    ("audit", "a plural is another acronym", "[A-Z]{2,6}(?=s?\\b)", "[A-Z]{2,6}(?=\\b)"),
    ("audit", "listed and never used passes", "if not re.search(", "if False and re.search("),
    ("audit", "accepted findings still fail", "and not f.accepted", ""),
    ("audit", "an acceptance for nothing is silent", "for code, key in sorted(set(reasons) - matched):", "for code, key in []:"),
    ("audit", "a reason may be empty", "if len(parts) != 3 or not parts[2].strip():", "if len(parts) != 3:"),
    ("audit", "errors exit with success", "return 1 if failed(findings) else 0", "return 0"),
)

if __name__ == "__main__":
    if "--self-test" in sys.argv:
        import selftest
        sys.exit(selftest.self_test("audit", __file__, CODE, MODULES, DEFECTS))
    unittest.main()
