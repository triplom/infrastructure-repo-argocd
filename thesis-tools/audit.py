#!/usr/bin/env python3
"""Audit of a thesis .docx (spec 012): figures, tables and appendices referred to and existing, links with a target, citations against the reference list,
placeholders, numbers of the evaluation against the generated tables, spelling and acronyms. It only reads.

The report names places and quotes the text: it stays with the thesis. --counts writes codes and numbers only, which is what goes into the evidence.
Accepted findings are listed in a file of `code<TAB>key<TAB>reason` lines; they are reported and do not fail.

usage: audit.py DOCX [--base V13.docx] [--numbers TABLE ...] [--allow FILE] [--accept FILE] [--report FILE] [--counts FILE]
exit: 1 when an error is not accepted
"""
import argparse
import dataclasses
import difflib
import re
import sys

from docx import Document

import docxlib as L
from docxlib import w

WARNINGS = ("F-UNREF", "T-UNREF", "C-ORDER", "S-SPELLING", "A-ACRONYM", "A-UNUSED", "X-ACCEPT")
CODES = {"Figure": "F", "Table": "T"}
LABEL = r"\d{1,3}[a-z]?(?![\d]|\.\d)"
CAPTION = re.compile(r"(?:^\s*(Figure|Table)\s+(" + LABEL + r"))|(?:(Figure|Table)\s+(" + LABEL + r")\s*[-–—])")
MENTION = re.compile(r"\b(Figure|Table)s?\s+(" + LABEL + r"(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s+to\s+|\s*[–—-]\s*)(?:\1s?\s+)?" + LABEL + r")*)")
CITATION = re.compile(r"\[(\d{1,3}(?:\s*[-–,]\s*\d{1,3})*)\]")
ENTRY = re.compile(r"^\s*\[(\d{1,3})\]\s*(.*)")
PLACEHOLDERS = re.compile(r"Click or tap here|Error!|\bTODO\b|\bTBD\b|\bFIXME\b|\bXXX\b|\[\?\]|Lorem ipsum")
EVALUATION = ("6", "7", "8")
QUANTITY = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?(%|ms\b|s\b|seconds?\b|minutes?\b|min\b|hours?\b|[KMG]i?B\b)")
AMERICAN = re.compile(r"\b(?![a-z]*(?:siz|seiz|priz|kustom))[a-z]+(?:iz(?:e|es|ed|ing|er|ers|ation|ations)|yz(?:e|es|ed|ing|er|ers))\b"
                      r"|\b(?:behavior|color|center|favor|honor|labor|neighbor|catalog|artifact)(?:s|al|ed|ing)?\b", re.I)
PORTUGUESE = ("resumo", "dedicat")
FRONT_HEADING = "02CAPITULOSINICIAISEFINAIS"
ACRONYM = re.compile(r"\b[A-Z]{2,6}(?=s?\b)")
NOT_ACRONYMS = ("AND", "OR", "NOT", "TODO", "TBD", "FIXME", "XXX")
HEADINGS = ("05CAPTULO", "06TITULOCAPITULO")


@dataclasses.dataclass
class Finding:
    code: str
    severity: str
    key: str
    places: list
    accepted: bool = False


class Findings:
    def __init__(self):
        self.found = {}

    def add(self, code, key, place=""):
        finding = self.found.setdefault((code, key), Finding(code, "warning" if code in WARNINGS else "error", key, []))
        finding.places.append(place)


def place(paragraph):
    return f"chapter {paragraph.chapter}: {paragraph.text.strip()[:120]}"


def targets(element):
    """The bookmarks a paragraph links or refers to."""
    instructions = "".join(i.text or "" for i in element.iter(w("instrText"))) + "".join(f.get(w("instr")) or "" for f in element.iter(w("fldSimple")))
    named = re.findall(r"\b(?:PAGE)?REF\s+([^\s\\]+)", instructions)
    return named + [h.get(w("anchor")) for h in element.iter(w("hyperlink")) if h.get(w("anchor"))]


def is_caption(p):
    return p.style == "Caption" or any(re.search(r"SEQ\s+(Figure|Table)", i.text or "") for i in p.element.iter(w("instrText")))


def expand(tokens):
    """The numbers of "2, 4 and 6–8"."""
    out, ranged = [], False
    for token in tokens:
        if token in ("–", "—", "-", "to"):
            ranged = True
            continue
        if ranged and out and out[-1].isdigit() and token.isdigit():
            out.extend(str(n) for n in range(int(out[-1]) + 1, int(token) + 1))
        else:
            out.append(token)
        ranged = False
    return out


def cited_numbers(text):
    text = re.sub(r"\]\s*[-–]\s*\[", "-", text)
    out = []
    for group in CITATION.findall(text):
        for part in group.split(","):
            ends = [int(x) for x in re.split(r"[-–]", part)]
            out.extend(number for number in range(ends[0], ends[-1] + 1) if number)
    return out


def references(body):
    entries = {}
    for p in body:
        entry = ENTRY.match(p.text) if p.chapter == "references" else None
        if entry:
            entries[int(entry.group(1))] = entry.group(2).strip()
    return entries


def prose(body):
    """Paragraphs a reader reads as text: no code, no lists made by Word, not the reference list."""
    return [p for p in body if not (p.code or p.contents or p.chapter == "references")]


def check_figures(body, found):
    captions, labels, used, mentioned = [], {}, set(), []
    for p in body:
        if p.contents or not is_caption(p):
            continue
        for match in CAPTION.finditer(p.text):
            kind, number = match.group(1) or match.group(3), match.group(2) or match.group(4)
            captions.append((kind, number))
            labels.update({m.get(w("name")): (kind, number) for m in p.element.iter(w("bookmarkStart"))})
    for p in prose(body):
        if is_caption(p):
            continue
        used.update(labels[t] for t in p.targets if t in labels)
        for kind, group in MENTION.findall(p.text):
            numbers = re.findall(LABEL + r"|[–—-]|\bto\b", group)
            numbers = expand(numbers)
            used.update((kind, number) for number in numbers)
            mentioned.extend((kind, number, p) for number in numbers)
    for kind, number in captions:
        if (kind, number) not in used:
            found.add(f"{CODES[kind]}-UNREF", number, f"{kind} {number}")
    for kind, number, p in mentioned:
        if (kind, number) not in captions:
            found.add(f"{CODES[kind]}-MISSING", number, place(p))


def check_links(doc, body, chapters, found):
    marks = {m.get(w("name")) for m in doc.element.body.iter(w("bookmarkStart"))}
    appendices = {key.rsplit("-", 1)[1].upper() for key in chapters if key.startswith("appendix-")}
    for p in body:
        if p.contents:
            continue
        for target in p.targets:
            if target not in marks:
                found.add("L-BROKEN", target, place(p))
    for p in prose(body):
        if p.style in HEADINGS:
            continue
        for letter in re.findall(r"\bAppendix\s+([A-Z])\b", p.text):
            if letter not in appendices:
                found.add("X-APPENDIX", letter, place(p))


def check_citations(body, base, found):
    entries, cited, highest = references(body), {}, 0
    for p in prose(body):
        for number in cited_numbers(p.text):
            cited.setdefault(number, p)
    for number, p in cited.items():
        if number not in entries:
            found.add("C-NOENTRY", str(number), place(p))
    for number in entries:
        if number not in cited:
            found.add("C-UNCITED", str(number), f"[{number}] {entries[number][:120]}")
    for number, p in cited.items():
        if number < highest:
            found.add("C-ORDER", str(number), place(p))
        highest = max(highest, number)
    if base is None:
        return
    old = list(L.paragraphs(base.element.body))
    old_entries = references(old)
    changed = {n for n in entries if n in old_entries and difflib.SequenceMatcher(None, old_entries[n], entries[n]).ratio() < 0.6}
    before = {p.text for p in prose(old)}
    for p in prose(body):
        if p.text in before:
            for number in cited_numbers(p.text):
                if number in changed:
                    found.add("C-STALE", f"{p.chapter}:{number}", place(p))


def check_text(body, found):
    portuguese = False
    for p in prose(body):
        for match in PLACEHOLDERS.finditer(p.text):
            found.add("P-HOLDER", match.group(0), place(p))
        if p.style == FRONT_HEADING:
            portuguese = p.text.strip().lower().startswith(PORTUGUESE)
        if portuguese and p.chapter == "front":
            continue
        for match in AMERICAN.finditer(p.text):
            found.add("S-SPELLING", match.group(0).lower(), place(p))


def read_numbers(tables, allow):
    known = set()
    for path in tables:
        with open(path) as f:
            known.update(float(n) for n in re.findall(r"\d+(?:\.\d+)?", f.read()))
    if allow:
        with open(allow) as f:
            known.update(float(line.split("\t")[0]) for line in f if line.strip() and not line.startswith("#"))
    return known


def check_numbers(body, tables, allow, found):
    if not tables:
        return
    known = read_numbers(tables, allow)
    for p in body:
        if p.chapter not in EVALUATION or p.code or p.contents:
            continue
        for match in QUANTITY.finditer(p.text):
            value, unit = match.group(1), match.group(2)
            value = float(value.replace(",", ""))
            if value not in known:
                found.add("N-UNTRACED", f"{match.group(1)} {unit}", place(p))


def check_acronyms(body, found):
    listed, listing, rest = [], False, []
    for p in body:
        if p.contents:
            continue
        if p.style in (FRONT_HEADING, "Heading1") or p.chapter != "front":
            listing = p.chapter == "front" and p.text.strip().lower() == "list of acronyms"
        entry = re.match(r"\s*([A-Za-z][\w/]*)\s*[-–—]", p.text) if listing else None
        if entry:
            listed.append(entry.group(1))
        else:
            rest.append(p)
    if not listed:
        return
    known = {part for name in listed for part in (name, *name.split("/"))}
    for p in prose(rest):
        if p.chapter.isdigit() and p.style not in HEADINGS:
            for name in ACRONYM.findall(p.text):
                if name not in known and name not in NOT_ACRONYMS:
                    found.add("A-ACRONYM", name, place(p))
    everything = "\n".join(p.text for p in rest)
    for name in listed:
        if not re.search(r"(?<![A-Za-z])" + re.escape(name) + r"s?(?![A-Za-z])", everything):
            found.add("A-UNUSED", name, name)


def read_accepted(path):
    reasons = {}
    with open(path) as f:
        for line in f:
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) != 3 or not parts[2].strip():
                raise ValueError(f"{path}: an accepted finding is code, key and reason, separated by tabs: {line.strip()!r}")
            reasons[(parts[0], parts[1])] = parts[2]
    return reasons


def audit(doc, base=None, tables=(), allow=None, accepted=None):
    body = list(L.paragraphs(doc.element.body))
    for p in body:
        p.targets = targets(p.element)
    found = Findings()
    check_figures(body, found)
    check_links(doc, body, L.chapter_map(list(doc.element.body)), found)
    check_citations(body, base, found)
    check_text(body, found)
    check_numbers(body, tables, allow, found)
    check_acronyms(body, found)
    reasons, matched = read_accepted(accepted) if accepted else {}, set()
    for identity, finding in found.found.items():
        if identity in reasons:
            finding.accepted = True
            matched.add(identity)
    for code, key in sorted(set(reasons) - matched):
        found.add("X-ACCEPT", f"{code} {key}", "accepted, but not found any more")
    return sorted(found.found.values(), key=lambda f: (f.code, f.key))


def failed(findings):
    return any(f.severity == "error" and not f.accepted for f in findings)


def count_table(findings):
    rows = ["code\tseverity\topen\taccepted"]
    for code in sorted({f.code for f in findings}):
        mine = [f for f in findings if f.code == code]
        rows.append(f"{code}\t{mine[0].severity}\t{sum(not f.accepted for f in mine)}\t{sum(f.accepted for f in mine)}")
    return "\n".join(rows) + "\n"


def report(findings):
    lines = ["# Audit", "", "```", count_table(findings).rstrip("\n"), "```", ""]
    for f in findings:
        more = f" (and {len(f.places) - 3} more)" if len(f.places) > 3 else ""
        lines.append(f"- **{f.code}** `{f.key}`{' (accepted)' if f.accepted else ''}: " + " | ".join(f.places[:3]) + more)
    return "\n".join(lines) + "\n"


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("document")
    parser.add_argument("--base", help="thesis v13, to find kept sentences whose citation now means another source")
    parser.add_argument("--numbers", nargs="*", default=[], help="generated tables; with them the numbers of Chapters 6 to 8 are checked")
    parser.add_argument("--allow", help="numbers from elsewhere: number<TAB>source")
    parser.add_argument("--accept", help="accepted findings: code<TAB>key<TAB>reason")
    parser.add_argument("--report", help="full report, with quotes of the text")
    parser.add_argument("--counts", help="codes and counts only")
    args = parser.parse_args(argv)
    findings = audit(Document(args.document), Document(args.base) if args.base else None, args.numbers, args.allow, args.accept)
    if args.report:
        with open(args.report, "w") as f:
            f.write(report(findings))
    if args.counts:
        with open(args.counts, "w") as f:
            f.write(count_table(findings))
    print(count_table(findings), end="")
    return 1 if failed(findings) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
