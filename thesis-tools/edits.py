"""Targeted edits of paragraphs that stay (spec 012d): edits.md names a paragraph by its chapter and words that only it holds there, and says what changes
in it. The rest of the document keeps its formatting. What cannot be done exactly is refused, with its file and line.

    @ 1 | words of the paragraph
    - old words        }  one or more pairs; "+" alone removes the old words
    + new words        }

    set                the lines that follow are the new text of the paragraph
    delete             the paragraph
    delete row         the row of a table that holds it
    add row | a | b    a row after it, one cell for each column
    insert             the Markdown that follows, after the paragraph
    bookmark NAME Figure 1     puts a lost bookmark back around these words

Where several paragraphs hold the same words, "@ 1 | words | 2 of 2" means the second of the two.
"""
import copy
import re

from docx.oxml import OxmlElement
from docx.oxml.ns import qn

import docxlib as L
from docxlib import Refused, w

HEAD = re.compile(r"@ (\S+) \| (.+?)(?: \| (\d+) of (\d+))?")
BOOKMARK = re.compile(r"bookmark (\S+) (.+)")
# what may stand between two runs of one sentence without ending it
BETWEEN = (w("pPr"), w("proofErr"), w("bookmarkStart"), w("bookmarkEnd"))


def read(path):
    """[(where, chapter, words, operation, argument)] of edits.md."""
    with open(path) as f:
        lines = f.read().split("\n")
    blocks, comment, inserted = [], False, False
    for n, line in enumerate(lines, 1):
        if line.startswith("@ "):
            head = HEAD.fullmatch(line.rstrip())
            if not head:
                raise Refused(f"edits.md:{n}: an edit starts with: @ chapter | words of the paragraph")
            chapter, words, place, count = head.groups()
            if count and not 1 <= int(place) <= int(count):
                raise Refused(f"edits.md:{n}: there is no {place} of {count}")
            blocks.append([f"edits.md:{n}", chapter, words, (int(place or 1), int(count or 1)), []])
            inserted = False
            continue
        if not inserted:  # the converter takes the comments of what is inserted
            comment = comment or line.startswith("<!--")
            if comment:
                comment = "-->" not in line
                continue
        if not blocks:
            if line.strip():
                raise Refused(f"edits.md:{n}: an edit starts with: @ chapter | words of the paragraph")
            continue
        blocks[-1][4].append((n, line))
        inserted = inserted or line.rstrip() == "insert"
    return [(where, chapter, words, place, *operation(where, body)) for where, chapter, words, place, body in blocks]


def operation(where, body):
    """(operation, argument) of the lines of one edit."""
    while body and not body[0][1].strip():
        body = body[1:]
    if not body:
        raise Refused(f"{where}: an edit that says nothing")
    n, first = body[0][0], body[0][1].rstrip()
    rest = [(i, line) for i, line in body[1:] if line.strip()]
    if first == "insert":
        return "insert", body[1:]
    if first == "set":
        if not rest:
            raise Refused(f"{where}: set without the new text")
        return "set", " ".join(line.strip() for _, line in rest)
    if first in ("delete", "delete row") or first.startswith("add row |"):
        if rest:
            raise Refused(f"edits.md:{rest[0][0]}: a line after the operation")
        if first.startswith("add row |"):
            return "add row", [c.strip() for c in first.split("|")[1:]]
        return first, None
    if BOOKMARK.fullmatch(first):
        found = []
        for i, line in [(n, first), *rest]:
            match = BOOKMARK.fullmatch(line.rstrip())
            if not match:
                raise Refused(f"edits.md:{i}: not a bookmark line")
            found.append((f"edits.md:{i}", match.group(1), match.group(2)))
        return "bookmark", found
    if first.startswith("-"):
        lines, pairs = [(n, body[0][1]), *rest], []
        if len(lines) % 2:
            raise Refused(f"edits.md:{lines[-1][0]}: old words without their new ones")
        for (i, old), (j, new) in zip(lines[::2], lines[1::2]):
            if not old.startswith("- "):
                raise Refused(f"edits.md:{i}: old words start with '- '")
            if not (new == "+" or new.startswith("+ ")):
                raise Refused(f"edits.md:{j}: new words start with '+ '")
            pairs.append((f"edits.md:{i}", old[2:], new[2:]))
        return "replace", pairs
    raise Refused(f"edits.md:{n}: not an operation: {first[:40]!r}")


def holds(paragraph, *tags):
    return next(paragraph.iter(*[w(tag) for tag in tags]), None) is not None


def plain(run):
    return run.tag == w("r") and all(child.tag in (w("rPr"), w("t"), w("lastRenderedPageBreak")) for child in run)


def split(run, at):
    """Cuts a run of text in two, after `at` characters."""
    text = L.text_of(run)
    second = copy.deepcopy(run)
    for part, words in ((run, text[:at]), (second, text[at:])):
        for child in part.findall(w("t")) + part.findall(w("lastRenderedPageBreak")):
            part.remove(child)
        part.append(element_text(words))
    run.addnext(second)
    return second


def element_text(words):
    t = OxmlElement("w:t")
    t.text = words
    t.set(qn("xml:space"), "preserve")
    return t


def stretches(paragraph):
    """The runs of plain text that follow each other: what words can be replaced in."""
    out = [[]]
    for child in paragraph:
        if plain(child):
            out[-1].append(child)
        elif child.tag not in BETWEEN:
            out.append([])
    return [s for s in out if s]


def look_of(runs):
    """A copy of the formatting that most of the words of these runs have (not that of a bold label they start with), or None."""
    words, found = {}, {}
    for run in runs:
        properties = run.find(w("rPr"))
        if L.text_of(run):
            key = "" if properties is None else L.canonical(properties)
            words[key] = words.get(key, 0) + len(L.text_of(run))
            found.setdefault(key, properties)
    return copy.deepcopy(found[max(words, key=words.get)]) if words else None


def dress(made, look):
    """The new plain runs take the formatting of the old words; bold, italic and the code font of the new ones stay."""
    for item in made:
        if item.tag != w("r") or item.find(f"{w('rPr')}/{w('rStyle')}") is not None or look is None:
            continue
        properties = item.find(w("rPr"))
        marks = [] if properties is None else [c for c in properties if c.tag in (w("b"), w("i"), w("rFonts"))]
        if properties is not None:
            item.remove(properties)
        new = copy.deepcopy(look)
        for mark in marks:
            for old in new.findall(mark.tag):
                new.remove(old)
            new.insert(0, copy.deepcopy(mark))
        item.insert(0, new)


class Editor:
    def __init__(self, converter, written):
        self.converter, self.written = converter, written
        self.marks = set()

    def apply(self, path):
        """The elements that the edits put into the document."""
        edits = read(path)
        paragraphs = list(L.paragraphs(self.converter.document.element.body))
        targets = [self.target(paragraphs, *edit[:4]) for edit in edits]  # all of them before the first change
        made, gone = [], set()
        for (where, _, _, _, what, argument), paragraph in zip(edits, targets):
            if paragraph in gone:
                raise Refused(f"{where}: an edit above deleted this paragraph")
            if what == "replace":
                for at, old, new in argument:
                    made += self.replace(paragraph, old, new, at)
            elif what == "set":
                made += self.set(paragraph, argument, where)
            elif what == "delete":
                self.delete(paragraph, where)
                gone.add(paragraph)
            elif what == "delete row":
                row = self.row(paragraph, where)
                gone.update(row.iter(w("p")))
                row.getparent().remove(row)
            elif what == "add row":
                made.append(self.add_row(paragraph, argument, where))
            elif what == "insert":
                made += self.insert(paragraph, argument, where)
            else:
                for at, name, words in argument:
                    self.bookmark(paragraph, name, words, at)
        return made

    def target(self, paragraphs, where, chapter, words, place):
        if chapter == "references":
            raise Refused(f"{where}: the reference list is changed in references.tsv")
        if chapter in self.written:
            name = f"{chapter}.md" if chapter.startswith("appendix") else f"chapter-{chapter}.md"
            raise Refused(f"{where}: {chapter if chapter.startswith('appendix') else 'chapter ' + chapter} is written from {name}; change it there")
        matches = [p.element for p in paragraphs if p.chapter == chapter and not p.contents and words in p.text]
        number, count = place
        if len(matches) != count:
            raise Refused(f"{where}: {len(matches)} paragraphs of chapter {chapter} hold {words[:40]!r}; {count} must")
        return matches[number - 1]

    def replace(self, paragraph, old, new, where):
        total = L.text_of(paragraph).count(old) if old else 0
        if total != 1:
            raise Refused(f"{where}: the words are {total} times in the paragraph, not once: {old[:40]!r}")
        found = next((s for s in stretches(paragraph) if old in "".join(L.text_of(r) for r in s)), None)
        if found is None:
            raise Refused(f"{where}: these words run into a link, a citation, a field or a picture: {old[:40]!r}")
        start = "".join(L.text_of(r) for r in found).index(old)
        end, at, inside = start + len(old), 0, []
        for run in found:
            length = len(L.text_of(run))
            low, high = max(start - at, 0), min(end - at, length)
            at += length
            if low >= high:
                continue
            if high < length:
                split(run, high)
            if low:
                run = split(run, low)
            inside.append(run)
        look = look_of(inside)
        made = self.converter.inline(new, where)
        dress(made, look)
        for item in made:
            inside[0].addprevious(item)
        for run in inside:
            paragraph.remove(run)
        return made

    def set(self, paragraph, text, where):
        if holds(paragraph, "drawing", "pict", "object"):
            raise Refused(f"{where}: the paragraph holds a picture; replace its words instead")
        if holds(paragraph, "fldChar", "fldSimple"):
            raise Refused(f"{where}: the paragraph holds a field; replace its words instead")
        look = look_of(paragraph.iter(w("r")))
        cited = set(L.cited_numbers(L.text_of(paragraph)))
        made = self.converter.inline(text, where)
        lost = sorted(cited - {n for item in made for n in L.cited_numbers(L.text_of(item))})
        if lost:
            raise Refused(f"{where}: the new text no longer cites {', '.join(f'[{n}]' for n in lost)}")
        dress(made, look)
        ends = paragraph.findall(w("bookmarkEnd"))
        for child in list(paragraph):
            if child.tag not in (w("pPr"), w("bookmarkStart"), w("bookmarkEnd")):
                paragraph.remove(child)
        for item in made + ends:  # the bookmarks of the paragraph hold the new text
            paragraph.append(item)
        return made

    def delete(self, paragraph, where):
        if holds(paragraph, "drawing", "pict", "object"):
            raise Refused(f"{where}: the paragraph holds a picture and is not deleted")
        if holds(paragraph, "sectPr"):
            raise Refused(f"{where}: the paragraph ends a section (a section break) and is not deleted")
        if paragraph.getparent().tag == w("tc"):
            raise Refused(f"{where}: the paragraph is in a table; use delete row")
        paragraph.getparent().remove(paragraph)

    def row(self, paragraph, where):
        cell = paragraph.getparent()
        if cell is None or cell.tag != w("tc"):
            raise Refused(f"{where}: the paragraph is not in a table")
        return cell.getparent()

    def add_row(self, paragraph, cells, where):
        row = self.row(paragraph, where)
        new = copy.deepcopy(row)
        columns = new.findall(w("tc"))
        if len(cells) != len(columns):
            raise Refused(f"{where}: the table has {len(columns)} cells in a row, not {len(cells)}")
        for cell, text in zip(columns, cells):
            first, *others = cell.findall(w("p"))
            for other in others:
                cell.remove(other)
            look = look_of(first.iter(w("r")))
            for child in list(first):
                if child.tag != w("pPr"):
                    first.remove(child)
            made = self.converter.inline(text, where)
            dress(made, look)
            for item in made:
                first.append(item)
        row.addnext(new)
        return new

    def insert(self, paragraph, lines, where):
        if paragraph.getparent().tag == w("tc"):
            raise Refused(f"{where}: nothing is inserted inside a table")
        if holds(paragraph, "sectPr"):
            raise Refused(f"{where}: nothing is inserted after a section break")
        before = [""] * (lines[0][0] - 1) if lines else []  # the lines keep their numbers of the file
        made = self.converter.blocks(before + [line for _, line in lines], "edits.md")[1]
        if not made:
            raise Refused(f"{where}: insert without anything to insert")
        last = paragraph
        for item in made:
            last.addnext(item)
            last = item
        return made

    def bookmark(self, paragraph, name, words, where):
        marks = {m.get(w("name")) for m in self.converter.document.element.body.iter(w("bookmarkStart"))}
        if name in marks:
            raise Refused(f"{where}: the bookmark {name} is there twice")
        children = [c for c in paragraph if c.tag != w("pPr")]
        for first, child in enumerate(children):
            if child.tag != w("r") or not L.text_of(child):
                continue
            text = ""
            for last in range(first, len(children)):
                text += L.text_of(children[last])
                if not words.startswith(text):
                    break
                if text == words:
                    # a field that ends here ends inside the bookmark
                    while last + 1 < len(children) and children[last + 1].find(f"{w('fldChar')}[@{w('fldCharType')}='end']") is not None:
                        last += 1
                    self.converter.marks += 1
                    start = OxmlElement("w:bookmarkStart")
                    start.set(w("id"), str(self.converter.marks))
                    start.set(w("name"), name)
                    end = OxmlElement("w:bookmarkEnd")
                    end.set(w("id"), str(self.converter.marks))
                    children[first].addprevious(start)
                    children[last].addnext(end)
                    return
        raise Refused(f"{where}: the paragraph has no words {words!r} to bookmark")
