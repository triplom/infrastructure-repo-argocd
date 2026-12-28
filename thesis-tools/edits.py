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
    label tab:NAME     the number of the caption in this paragraph gets a name for @tab:NAME; fig:NAME likewise
    like other words   the paragraph gets the look of the paragraph of the same chapter that holds these other words
    column             one or more pairs follow, as above: the words are replaced everywhere in the cells below the header cell that is named
    split columns      a caption paragraph with two figures, below their two pictures: a table without borders, each picture over its own caption
    drop second figure     the same paragraph: the second picture and its caption are removed
    drop reference NAME    the cross-reference to the bookmark NAME and the parentheses around it, "(See …)", are removed
    append WORDS       the words are added at the end of the paragraph, after a citation or a link too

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
LABEL = re.compile(r"label (tab|fig):([A-Za-z][\w-]*)")
LIKE = re.compile(r"like (.+)")
DROP = re.compile(r"drop reference (\S+)")
APPEND = re.compile(r"append (.+)")
CAPTIONS = {"tab": "Table", "fig": "Figure"}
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
    plain_operation = first in ("delete", "delete row", "split columns", "drop second figure") or first.startswith("add row |")
    if plain_operation or LABEL.fullmatch(first) or LIKE.fullmatch(first) or DROP.fullmatch(first) or APPEND.fullmatch(first):
        if rest:
            raise Refused(f"edits.md:{rest[0][0]}: a line after the operation")
        if first.startswith("add row |"):
            return "add row", [c.strip() for c in first.split("|")[1:]]
        if LABEL.fullmatch(first):
            return "label", LABEL.fullmatch(first).groups()
        if LIKE.fullmatch(first):
            return "like", LIKE.fullmatch(first).group(1)
        if DROP.fullmatch(first):
            return "drop reference", DROP.fullmatch(first).group(1)
        if APPEND.fullmatch(first):
            return "append", APPEND.fullmatch(first).group(1)
        return first, None
    if BOOKMARK.fullmatch(first):
        found = []
        for i, line in [(n, first), *rest]:
            match = BOOKMARK.fullmatch(line.rstrip())
            if not match:
                raise Refused(f"edits.md:{i}: not a bookmark line")
            found.append((f"edits.md:{i}", match.group(1), match.group(2)))
        return "bookmark", found
    if first == "column":
        if not rest:
            raise Refused(f"edits.md:{n}: column without the words to replace")
        return "column", pairs_of(rest)
    if first.startswith("-"):
        return "replace", pairs_of([(n, body[0][1]), *rest])
    raise Refused(f"edits.md:{n}: not an operation: {first[:40]!r}")


def pairs_of(lines):
    """[(where, old words, new words)] of the lines "- old" and "+ new"."""
    if len(lines) % 2:
        raise Refused(f"edits.md:{lines[-1][0]}: old words without their new ones")
    pairs = []
    for (i, old), (j, new) in zip(lines[::2], lines[1::2]):
        if not old.startswith("- "):
            raise Refused(f"edits.md:{i}: old words start with '- '")
        if not (new == "+" or new.startswith("+ ")):
            raise Refused(f"edits.md:{j}: new words start with '+ '")
        pairs.append((f"edits.md:{i}", old[2:], new[2:]))
    return pairs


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


def trim_end(runs, characters):
    """Removes that many characters from the end of the text of these runs."""
    for t in reversed([t for r in runs for t in r.findall(w("t"))]):
        cut_off = min(characters, len(t.text or ""))
        t.text = (t.text or "")[:len(t.text or "") - cut_off]
        t.set(qn("xml:space"), "preserve")
        characters -= cut_off


def trim_start(runs, characters):
    for t in [t for r in runs for t in r.findall(w("t"))]:
        cut_off = min(characters, len(t.text or ""))
        t.text = (t.text or "")[cut_off:]
        t.set(qn("xml:space"), "preserve")
        characters -= cut_off


def stretches(paragraph):
    """The runs of plain text that follow each other: what words can be replaced in."""
    out = [[]]
    for child in paragraph:
        if plain(child):
            out[-1].append(child)
        elif child.tag not in BETWEEN:
            out.append([])
    return [s for s in out if s]


def sequences(paragraph, kind):
    """(first run, last run) of every field of the paragraph that counts the captions of `kind`."""
    found, depth, begin, instruction = [], 0, None, ""
    for child in paragraph.findall(w("r")):
        for part in child:
            if part.tag == w("fldChar") and part.get(w("fldCharType")) == "begin":
                depth += 1
                if depth == 1:
                    begin, instruction = child, ""
            elif part.tag == w("fldChar") and part.get(w("fldCharType")) == "end":
                depth -= 1
                if depth == 0 and re.match(rf"\s*SEQ\s+{kind}\b", instruction):
                    found.append((begin, child))
            elif part.tag == w("instrText") and depth == 1:
                instruction += part.text or ""
    return found


def centred(paragraph):
    properties = paragraph.get_or_add_pPr()
    properties._remove_ind()
    properties.get_or_add_jc().set(w("val"), "center")


def node(tag, *children, **attributes):
    e = OxmlElement(f"w:{tag}")
    for name, value in attributes.items():
        e.set(qn(f"w:{name}"), str(value))
    e.extend(children)
    return e


def text_width(paragraph):
    """The width between the margins, in twips, of the section the paragraph is in."""
    body = paragraph.getparent()
    later = [s for e in [paragraph, *paragraph.itersiblings()] for s in e.iter(w("sectPr"))]
    for section in later + body.findall(w("sectPr")):
        page, margins = section.find(w("pgSz")), section.find(w("pgMar"))
        if page is not None and margins is not None:
            return int(page.get(w("w"))) - sum(int(margins.get(w(side), 0)) for side in ("left", "right", "gutter"))
    raise Refused("no section says how wide a page is")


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
        for (where, chapter, _, _, what, argument), paragraph in zip(edits, targets):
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
            elif what == "label":
                self.label(paragraph, *argument, where)
            elif what == "like":
                self.like(paragraph, argument, chapter, where)
            elif what == "split columns":
                self.columns(paragraph, where)
            elif what == "drop second figure":
                self.drop_figure(paragraph, where)
            elif what == "drop reference":
                self.drop_reference(paragraph, argument, where)
            elif what == "append":
                self.append(paragraph, argument, where)
            elif what == "column":
                self.row(paragraph, where)
                for at, old, new in argument:
                    self.column(paragraph, old, new, at)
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

    def label(self, paragraph, kind, name, where):
        found = sequences(paragraph, CAPTIONS[kind])
        if len(found) != 1:
            raise Refused(f"{where}: label {kind}: takes a paragraph with one {CAPTIONS[kind].lower()} caption; this one has {len(found)}")
        (begin, end), (start, stop) = found[0], self.converter.bookmark(kind, name, where, [])
        begin.addprevious(start)
        end.addnext(stop)

    def like(self, paragraph, words, chapter, where):
        paragraphs = L.paragraphs(self.converter.document.element.body)
        models = [p.element for p in paragraphs if p.chapter == chapter and words in p.text and p.element is not paragraph and not p.contents]
        if len(models) != 1:
            raise Refused(f"{where}: {len(models)} other paragraphs of chapter {chapter} hold {words[:40]!r}; 1 must")
        properties = copy.deepcopy(models[0].find(w("pPr")))
        if properties is None:
            properties = node("pPr")
        for section in properties.findall(w("sectPr")):
            properties.remove(section)
        old = paragraph.find(w("pPr"))
        if old is not None:
            properties.extend(old.findall(w("sectPr")))
            paragraph.remove(old)
        paragraph.insert(0, properties)
        look = look_of(models[0].iter(w("r")))
        for run in paragraph.iter(w("r")):
            if run.find(f"{w('rPr')}/{w('rStyle')}") is not None:
                continue
            for mine in run.findall(w("rPr")):
                run.remove(mine)
            if look is not None:
                run.insert(0, copy.deepcopy(look))

    def two_figures(self, paragraph, refused):
        """(paragraph of the two pictures, their runs, the children of the caption paragraph, where its second caption starts)."""
        pictures, captions = paragraph.getprevious(), sequences(paragraph, "Figure")
        if pictures is None or pictures.tag != w("p") or len(captions) != 2 or L.text_of(pictures).strip():
            raise refused
        drawings = [r for r in pictures.findall(w("r")) if holds(r, "drawing")]
        if len(drawings) != 2:
            raise refused
        # the second caption starts with the word before its number, and with the bookmarks that start there
        children = list(paragraph)
        at, words = children.index(captions[1][0]), ""
        while words.strip() != "Figure":
            at -= 1
            words = L.text_of(children[at]) + words
            if not "Figure ".endswith(words.lstrip()) or holds(children[at], "tab"):
                raise refused
        while children[at - 1].tag == w("bookmarkStart"):
            at -= 1
        return pictures, drawings, children, at

    def columns(self, paragraph, where):
        refused = Refused(f"{where}: split columns takes a paragraph with two figure captions, below a paragraph with their two pictures")
        pictures, drawings, children, at = self.two_figures(paragraph, refused)
        second = node("p")
        properties = paragraph.find(w("pPr"))
        if properties is not None:
            second.append(copy.deepcopy(properties))
        second.extend(children[at:])
        started = {m.get(w("id")) for m in second.iter(w("bookmarkStart"))}
        for end in second.findall(w("bookmarkEnd")):
            if end.get(w("id")) not in started:
                paragraph.append(end)
        for tab in list(paragraph.iter(w("tab"))):
            if tab.getparent().tag == w("r"):
                tab.getparent().remove(tab)
        widths = [round(int(d.find(f".//{qn('wp:extent')}").get("cx")) / 635) + 216 for d in drawings]
        spare = text_width(paragraph) - sum(widths)
        if spare < 0:
            raise Refused(f"{where}: the two pictures do not fit side by side")
        widths = [width + spare // 2 for width in widths]
        first_picture = node("p")
        if pictures.find(w("pPr")) is not None:
            first_picture.append(copy.deepcopy(pictures.find(w("pPr"))))
        second_picture = copy.deepcopy(first_picture)
        borders = node("tblBorders", *[node(side, val="nil") for side in ("top", "left", "bottom", "right", "insideH", "insideV")])
        table = node("tbl", node("tblPr", node("tblW", w=0, type="auto"), node("jc", val="center"), borders, node("tblLayout", type="fixed")),
                     node("tblGrid", *[node("gridCol", w=width) for width in widths]))
        paragraph.addprevious(table)
        first_picture.append(drawings[0])
        second_picture.append(drawings[1])
        for cells in ((first_picture, second_picture), (paragraph, second)):
            row = node("tr", node("trPr", node("cantSplit")))
            for cell, width in zip(cells, widths):
                centred(cell)
                row.append(node("tc", node("tcPr", node("tcW", w=width, type="dxa"), node("vAlign", val="bottom")), cell))
            table.append(row)
        for p in (first_picture, second_picture):
            p.get_or_add_pPr().get_or_add_keepNext()
        pictures.getparent().remove(pictures)

    def append(self, paragraph, words, where):
        made = self.converter.inline(words, where)
        dress(made, look_of(paragraph.findall(w("r"))))
        for item in made:
            paragraph.append(item)

    def drop_figure(self, paragraph, where):
        refused = Refused(f"{where}: drop second figure takes a paragraph with two figure captions, below a paragraph with their two pictures")
        pictures, drawings, children, at = self.two_figures(paragraph, refused)
        drawings[1].getparent().remove(drawings[1])
        started = {m.get(w("id")) for m in children[at:] if m.tag == w("bookmarkStart")}
        for child in children[at:]:
            if child.tag != w("bookmarkEnd") or child.get(w("id")) in started:
                paragraph.remove(child)
        for p in (pictures, paragraph):
            for tab in list(p.iter(w("tab"))):
                if tab.getparent().tag == w("r"):
                    tab.getparent().remove(tab)
            centred(p)

    def drop_reference(self, paragraph, name, where):
        children = list(paragraph)
        found, depth, begin, instructions = [], 0, None, []
        for i, child in enumerate(children):
            for part in child if child.tag == w("r") else ():
                kind = part.get(w("fldCharType")) if part.tag == w("fldChar") else None
                if kind == "begin":
                    depth += 1
                    if depth == 1:
                        begin, instructions = i, []
                elif kind == "end":
                    depth -= 1
                    if depth == 0 and any(x.split()[:2] == ["REF", name] for x in instructions):
                        found.append((begin, i))
                elif part.tag == w("instrText"):
                    instructions.append(part.text or "")
        if len(found) != 1:
            raise Refused(f"{where}: the paragraph has {len(found)} cross-references to {name}; 1 must")
        first, last = found[0]
        before, after = [c for c in children[:first] if plain(c)], [c for c in children[last + 1:] if plain(c)]
        opening = re.search(r" ?\((?:[Ss]ee )?$", "".join(L.text_of(r) for r in before))
        closing = "".join(L.text_of(r) for r in after).startswith(")")
        if not opening or not closing:
            raise Refused(f"{where}: the cross-reference to {name} is not in parentheses of its own")
        trim_end(before, len(opening.group(0)))
        trim_start(after, 1)
        for child in children[first:last + 1]:
            paragraph.remove(child)

    def column(self, paragraph, old, new, where):
        row = self.row(paragraph, where)
        at, changed = row.findall(w("tc")).index(paragraph.getparent()), 0
        for below in row.itersiblings(w("tr")):
            for t in below.findall(w("tc"))[at].iter(w("t")):
                if old and old in (t.text or ""):
                    t.text = t.text.replace(old, new)
                    t.set(qn("xml:space"), "preserve")
                    changed += 1
        if not changed:
            raise Refused(f"{where}: no cell of the column holds {old[:40]!r}")
