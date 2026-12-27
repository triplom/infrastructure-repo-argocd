"""Figure, table, section and citation numbers of a composed document (spec 012b): the cached values Word's F9 would give, and the reference list in the order
of first citation (IEEE)."""
import copy
import re

from docx.oxml import OxmlElement
from docx.oxml.ns import qn

import docxlib as L
import edits
from docxlib import Refused, w

LEVELS = {"07SECCAO": 0, "08SUBSECO": 1, "Heading4": 2}
SPAN = re.compile(r"\[\d{1,3}(?:\s*[-–,]\s*\d{1,3})*\](?:(?:\s*[-–]\s*|\s+to\s+)\[\d{1,3}\])?")
TYPED_LABEL = r"\d{1,3}(?!\d)[a-z]?(?![a-z\d])"
TYPED_CAPTION = re.compile(r"\s*(Figure|Table)\s+(" + TYPED_LABEL + r")(?=\s*[-–—:])")
TYPED_NAMES = re.compile(r"\b(Figure|Table)s?\s+(" + TYPED_LABEL + r"(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s+to\s+|\s*[–—-]\s*)" + TYPED_LABEL + r")*)")


def fields(paragraph):
    """(instruction, the text elements of the cached result) of every field of a paragraph."""
    out, stack = [], []
    for item in paragraph.iter(w("fldSimple"), w("r")):
        if item.tag == w("fldSimple"):
            out.append((item.get(w("instr")) or "", list(item.iter(w("t")))))
            continue
        for child in item:
            if child.tag == w("fldChar"):
                kind = child.get(w("fldCharType"))
                if kind == "begin":
                    stack.append(["", False, []])
                elif kind == "separate" and stack:
                    stack[-1][1] = True
                elif kind == "end" and stack:
                    instruction, _, results = stack.pop()
                    out.append((instruction, results))
            elif child.tag == w("instrText") and stack:
                stack[-1][0] += child.text or ""
            elif child.tag == w("t") and stack and stack[-1][1]:
                stack[-1][2].append(child)
    return out


def show(results, value):
    """Puts a number into a cached result, keeping the words around it ("Figure 8" stays a figure)."""
    if not results:
        return
    text = "".join(t.text or "" for t in results)
    number = re.search(r"\d+(?:\.\d+)*(?=\D*$)", text)
    results[0].text = text[:number.start()] + value + text[number.end():] if number else value
    results[0].set(qn("xml:space"), "preserve")
    for t in results[1:]:
        t.text = ""


def around(paragraph, results):
    """The names of the bookmarks of a paragraph that are open where the cached result of a field starts."""
    open_marks = {}
    for item in paragraph.iter():
        if results and item is results[0]:
            return list(open_marks.values())
        if item.tag == w("bookmarkStart"):
            open_marks[item.get(w("id"))] = item.get(w("name"))
        elif item.tag == w("bookmarkEnd"):
            open_marks.pop(item.get(w("id")), None)
    return []


def typed_stretches(paragraph):
    """The runs of typed text that follow each other: the cached result of a field is not typed."""
    out, depth = [[]], 0
    for child in paragraph:
        marks = [c.get(w("fldCharType")) for c in child.findall(w("fldChar"))] if child.tag == w("r") else []
        depth += marks.count("begin") - marks.count("end")
        if not marks and depth == 0 and edits.plain(child):
            out[-1].append(child)
        elif marks or child.tag not in edits.BETWEEN:
            out.append([])
    return [s for s in out if s]


def as_field(runs, start, end, instruction):
    """Replaces the characters `start` to `end` of these runs by a field that looks like them; its first and last run."""
    at, inside = 0, []
    for run in runs:
        length = len(L.text_of(run))
        low, high = max(start - at, 0), min(end - at, length)
        at += length
        if low >= high:
            continue
        if high < length:
            edits.split(run, high)
        if low:
            run = edits.split(run, low)
        inside.append(run)
    look = inside[0].find(w("rPr"))

    def piece(tag, text=None, **attributes):
        child = OxmlElement("w:" + tag)
        for name, value in attributes.items():
            child.set(w(name), value)
        if text is not None:
            child.text = text
            child.set(qn("xml:space"), "preserve")
        run = OxmlElement("w:r")
        if look is not None:
            run.append(copy.deepcopy(look))
        run.append(child)
        return run

    made = [piece("fldChar", fldCharType="begin"), piece("instrText", f" {instruction} "), piece("fldChar", fldCharType="separate"), piece("t", "0"),
            piece("fldChar", fldCharType="end")]
    for item in made:
        inside[0].addprevious(item)
    for run in inside:
        run.getparent().remove(run)
    return made[0], made[-1]


def field_edges(run):
    """The first and last run of the field whose cached result is in this run. A bookmark goes around all of it: Word replaces the result when it makes
    the field again, and a bookmark inside is then lost."""
    if run.getparent().tag == w("fldSimple"):
        return [run.getparent()] * 2
    edges = []
    for preceding, sought, nesting in ((True, "begin", "end"), (False, "end", "begin")):
        depth = 0
        for sibling in run.itersiblings(w("r"), preceding=preceding):
            marks = [c.get(w("fldCharType")) for c in sibling.findall(w("fldChar"))]
            depth += marks.count(nesting)
            if sought in marks:
                if not depth:
                    edges.append(sibling)
                    break
                depth -= 1
    return edges


def typed_numbers(document, chapters):
    """In the chapters taken from the source, some figures and tables are numbered by hand, with letters. Each such caption gets a sequence field and each
    typed name of a caption a cross-reference, so that all are numbered in the order of the document. Returns how many captions were typed."""
    body = [p for p in L.paragraphs(document.element.body) if p.chapter in chapters and not p.contents]
    last = max((int(m.get(w("id"))) for m in document.element.body.iter(w("bookmarkStart"))), default=0)
    labels, typed = {}, 0

    def mark(label, first, end):
        nonlocal last
        if label in labels:
            raise Refused(f"two captions are {label[0]} {label[1]}: a number is given twice")
        last += 1
        labels[label] = f"_Ref_typed_{last}"
        start, stop = OxmlElement("w:bookmarkStart"), OxmlElement("w:bookmarkEnd")
        start.set(w("id"), str(last))
        start.set(w("name"), labels[label])
        stop.set(w("id"), str(last))
        first.addprevious(start)
        end.addnext(stop)

    captions = [p for p in body if p.style == "Caption"]
    for p in captions:
        sequences = [(re.match(r"\s*SEQ\s+(Figure|Table)\b", instruction), results) for instruction, results in fields(p.element)]
        sequences = [(match.group(1), results) for match, results in sequences if match]
        for kind, results in sequences:
            shown = "".join(t.text or "" for t in results).strip()
            run = results[0].getparent() if results else None
            if shown and run is not None and run.tag == w("r"):
                mark((kind, shown), *field_edges(run))
        if sequences:
            continue
        for runs in typed_stretches(p.element):
            match = TYPED_CAPTION.match("".join(L.text_of(r) for r in runs))
            if match:
                kind, number = match.group(1), match.group(2)
                mark((kind, number), *as_field(runs, match.start(2), match.end(2), f"SEQ {kind} \\* ARABIC"))
                typed += 1
            break
    if not typed:
        return 0
    for p in body:
        if p.style == "Caption":
            continue
        for runs in typed_stretches(p.element):
            text = "".join(L.text_of(r) for r in runs)
            found = []
            for names in TYPED_NAMES.finditer(text):
                if re.match(r"\s+of\s+\[", text[names.end():]):  # a table or figure of a cited paper
                    continue
                for number in re.finditer(TYPED_LABEL, names.group(2)):
                    label = (names.group(1), number.group(0))
                    if label in labels:
                        found.append((names.start(2) + number.start(), names.start(2) + number.end(), labels[label]))
                    elif number.group(0)[-1].isalpha():
                        raise Refused(f"{p.text[:80]!r} names no caption: {label[0]} {label[1]}")
            for start, end, name in reversed(found):  # from the end, so that the places before stay
                as_field(runs, start, end, f"REF {name} \\h")
    return typed


def number_fields(document):
    """Figures and tables are numbered in the order of the document; cross-references follow them."""
    body = list(L.paragraphs(document.element.body))
    counters, marked, captions = {"Figure": 0, "Table": 0}, {}, set()
    chapter, depth = None, [0, 0, 0]
    for p in body:
        last = None
        for instruction, results in fields(p.element):
            match = re.match(r"\s*SEQ\s+(Figure|Table)\b", instruction)
            if match and not p.contents:
                kind = match.group(1)
                counters[kind] += 1
                last = str(counters[kind])
                show(results, last)
                enclosing = around(p.element, results)
                for mark in enclosing:
                    marked[mark] = last
                    captions.add(mark)
        if last:  # a bookmark beside the numbers of a caption means that caption too
            for mark in p.element.iter(w("bookmarkStart")):
                marked.setdefault(mark.get(w("name")), last)
                captions.add(mark.get(w("name")))
        if p.chapter != chapter:
            chapter, depth = p.chapter, [0, 0, 0]
        level = LEVELS.get(p.style)
        if level is None or not chapter.isdigit():
            continue
        depth[level] += 1
        depth[level + 1:] = [0] * (2 - level)
        value = ".".join([chapter] + [str(n) for n in depth[: level + 1]])
        for mark in p.element.iter(w("bookmarkStart")):
            marked.setdefault(mark.get(w("name")), value)
    for p in body:
        if p.contents:
            continue
        for instruction, results in fields(p.element):
            match = re.match(r"\s*REF\s+(\S+)", instruction)
            # a REF to a heading shows its words unless it asks for the number (\w)
            if match and match.group(1) in marked and (match.group(1) in captions or "\\w" in instruction):
                show(results, marked[match.group(1)])


def compact(numbers):
    """The IEEE form of a set of numbers: [1], [3]–[5]."""
    runs = []
    for n in sorted(set(numbers)):
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    out = []
    for first, last in runs:
        out.extend([f"[{first}]–[{last}]"] if last - first >= 2 else [f"[{n}]" for n in range(first, last + 1)])
    return ", ".join(out)


def edit(elements, changes):
    """Replaces spans (start, end, new) of the text that runs over the text elements."""
    spans, at = [], 0
    for t in elements:
        spans.append((at, at + len(t.text or ""), t))
        at += len(t.text or "")
    for start, end, new in sorted(changes, reverse=True):
        for first, last, t in spans:
            low, high = max(first, start), min(last, end)
            if low >= high:
                continue
            t.text = t.text[:low - first] + new + t.text[high - first:]
            t.set(qn("xml:space"), "preserve")
            new = ""


def rewrite(paragraph, mapping):
    """The citations of a paragraph get their new numbers; a range that no longer runs becomes a list."""
    elements = list(paragraph.iter(w("t")))
    changes = []
    for span in SPAN.finditer("".join(t.text or "" for t in elements)):
        group = span.group(0)
        ranged = re.search(r"\d\]?\s*(?:[-–]|\bto\b)\s*\[?\d", group)
        if ranged:
            changes.append((span.start(), span.end(), compact([mapping.get(n, n) for n in L.cited_numbers(group)])))
        else:
            for n in re.finditer(r"\d+", group):
                if int(n.group()) in mapping:
                    changes.append((span.start() + n.start(), span.start() + n.end(), str(mapping[int(n.group())])))
    edit(elements, changes)


def number_citations(document, of_base):
    """The reference list in the order of first citation. While a paragraph kept from v13 cites (`of_base`: its paragraphs), numbers stay as they are:
    kept text is not edited. Returns "first-appearance" or "as-extract"."""
    body = list(L.paragraphs(document.element.body))
    reading = [p for p in body if not (p.code or p.contents or p.chapter == "references")]
    kept_cites = any(p.element in of_base and L.cited_numbers(p.text) for p in reading)
    if kept_cites:
        return "as-extract"
    entries = {}
    for p in body:
        entry = L.ENTRY.match(p.text) if p.chapter == "references" else None
        if entry:
            entries[int(entry.group(1))] = p.element
    mapping = {}
    for p in reading:
        for n in L.cited_numbers(p.text):
            if n in entries:
                mapping.setdefault(n, len(mapping) + 1)
    for p in reading:
        for h in p.element.iter(w("hyperlink")):
            match = re.fullmatch(r"_ref_(\d+)", h.get(w("anchor")) or "")
            if match and int(match.group(1)) in mapping:
                h.set(w("anchor"), f"_ref_{mapping[int(match.group(1))]}")
        rewrite(p.element, mapping)
    number_of = {e: n for n, e in entries.items()}
    used = [e for n, e in entries.items() if n in mapping]
    unused = [e for n, e in entries.items() if n not in mapping]
    if entries:
        place = OxmlElement("w:p")
        next(iter(entries.values())).addprevious(place)
        for entry in sorted(used, key=lambda e: mapping[number_of[e]]):
            place.addprevious(entry)
            old, new = number_of[entry], mapping[number_of[entry]]
            first = next(t for t in entry.iter(w("t")) if t.text)
            first.text = first.text.replace(f"[{old}]", f"[{new}]", 1)
            for mark in entry.iter(w("bookmarkStart")):
                if mark.get(w("name")) == f"_ref_{old}":
                    mark.set(w("name"), f"_ref_{new}")
        place.getparent().remove(place)
    for entry in unused:
        entry.getparent().remove(entry)
    return "first-appearance"
