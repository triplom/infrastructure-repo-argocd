"""Figure, table, section and citation numbers of a composed document (spec 012b): the cached values Word's F9 would give, and the reference list in the order
of first citation (IEEE)."""
import re

from docx.oxml import OxmlElement
from docx.oxml.ns import qn

import docxlib as L
from docxlib import w

LEVELS = {"07SECCAO": 0, "08SUBSECO": 1, "Heading4": 2}
SPAN = re.compile(r"\[\d{1,3}(?:\s*[-–,]\s*\d{1,3})*\](?:(?:\s*[-–]\s*|\s+to\s+)\[\d{1,3}\])?")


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
