"""Chapters written in Markdown become paragraphs, tables and figures in the styles of v13 (spec 012b). What is not understood is refused, with its file and
line, never dropped.

Blocks: `# Title` (first, once), `##`/`###`/`####` headings ({#sec:id}), paragraphs, `- ` and `1. ` lists (two levels), ``` code (```bash and ```yaml in the code styles of v13), <!-- comments -->,
`![caption](file){#fig:id width=12cm}`, pipe tables and `::table file.csv {#tab:id}` (with `Columns: a; b`), each followed by `Table: caption`, and
`::source name@tag:path`, the listing of a file as the tag of a repository has it.
Inline: **bold**, *italic*, `code`, [text](https://…), [@key; @key], [@mendeley:N] (the Nth citation control of v13), @fig:id, @tab:id, @sec:id.
"""
import copy
import csv
import glob
import hashlib
import os
import re
import subprocess

from docx.image.image import Image
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Emu

import docxlib as L
import edits
from docxlib import Refused, w

HEADINGS = {2: "07SECCAO", 3: "08SUBSECO", 4: "Heading4"}
BODY = "03NORMAL"
TABLE_STYLE = "GridTable5Dark-Accent1"
TABLE_WIDTH = 9070  # twips: A4 with the margins of v13
PICTURE_WIDTH = Cm(16)
CODE_STYLES = {"bash": "FencedCodebash", "yaml": "FencedCodeyaml"}  # the code blocks of v13
CELL_SIZE, CODE_SIZE, STYLED_CODE_SIZE, BAR_SIZE = 17, 18, 16, 20  # half points
CELL_MARGINS = 216  # twips, left and right of a cell
TYPED = r"\[\d{1,3}(?:\s*[-–,]\s*\d{1,3})*\]"
HTML = r"<[A-Za-z/!]"
INLINE = re.compile(r"(?P<escape>\\[\\`*\[\]@_|#<>.\-])|(?P<code>`[^`]+`)|(?P<cite>\[@[^\]]*\])|(?P<link>\[[^\[\]]+\]\(https?://[^()\s]+\))"
                    r"|(?P<bold>\*\*)|(?P<italic>\*)|(?P<ref>@(?:fig|tab|sec):[\w-]+)")
HEADING = re.compile(r"(#{1,6}) +(.*?)(?:\s+\{#sec:([\w-]+)\})?\s*$")
FIGURE = re.compile(r"!\[(.+)\]\(([^()\s]+)\)\{#fig:([\w-]+)(?:\s+width=(\d+(?:\.\d+)?)cm)?\}\s*$")
DATA = re.compile(r"::table\s+(\S+)\s+\{#tab:([\w-]+)\}\s*$")
SOURCE = re.compile(r"::source\s+([\w-]+)@([\w./-]+):(\S+)\s*$")
CAPTION = r"Table:\s+(.+?)(?:\s+\{#tab:([\w-]+)\})?\s*$"
ITEM = re.compile(r"(  )?(-|\d+\.) +(\S.*)$")
LABEL = re.compile(r"\*\*(?:(?!\*\*).)+\*\*")  # a paragraph that is bold as a whole
BLOCK_START = re.compile(r"#|```|<!--|!\[|::|\||Table:|Columns:|>|[*+]\s|---|\*\*\*|___|(?:  )?(?:-|\d+\.) ")


def element(tag, *children, **attributes):
    made = OxmlElement("w:" + tag)
    for name, value in attributes.items():
        made.set(w(name), str(value))
    for child in children:
        made.append(child)
    return made


def run(text, bold=False, italic=False, mono=False, style=None, size=None):
    properties = [element("rStyle", val=style)] if style else []
    if mono:
        properties.append(element("rFonts", ascii="Consolas", hAnsi="Consolas", cs="Consolas"))
    properties += [element(tag) for tag, wanted in (("b", bold), ("i", italic)) if wanted]
    if size:
        properties += [element("sz", val=size), element("szCs", val=size)]
    if not mono:
        properties.append(element("lang", val="en-GB"))
    t = element("t")
    t.text = text
    t.set(qn("xml:space"), "preserve")
    return element("r", element("rPr", *properties), t)


def paragraph(style, runs, *properties):
    """`properties` in the order of the schema: keepNext, numPr, shd, spacing, ind, jc."""
    first = [element("pStyle", val=style)] if style else []
    return element("p", element("pPr", *first, *properties), *runs)


def field(instruction, size=None):
    """A field with "?" as its result. Its code has the size of the result: Word gives a result that it updates the look of the code."""
    instr = element("instrText")
    instr.text = f" {instruction} "
    instr.set(qn("xml:space"), "preserve")

    def code(child):
        look = [element("rPr", element("sz", val=size), element("szCs", val=size))] if size else []
        return element("r", *look, child)

    return [code(element("fldChar", fldCharType="begin")), code(instr), code(element("fldChar", fldCharType="separate")),
            run("?", size=size), code(element("fldChar", fldCharType="end"))]


def retitle(heading, title):
    if L.text_of(heading).strip() == title:
        return
    old = heading.findall(w("r")) + heading.findall(w("hyperlink"))
    new = run(title)
    if old:
        old[0].addprevious(new)
    else:
        heading.append(new)
    for child in old:
        heading.remove(child)


def visible(cell):
    """A cell as it reads: without the address of a link and the marks of code and bold."""
    return re.sub(r"\[([^\[\]]+)\]\(https?://[^()\s]+\)", r"\1", cell).replace("`", "").replace("**", "")


def column_widths(rows, size):
    """Every column holds its longest word (Word breaks after a hyphen or a slash); what is left goes to the columns with more text."""
    columns = range(len(rows[0]))
    words = [max((len(x) for r in rows for x in re.split(r"\s+|(?<=[-/])", r[c]) if x), default=1) for c in columns]
    least = [x * size * 6 + CELL_MARGINS for x in words]
    if sum(least) >= TABLE_WIDTH:
        return [TABLE_WIDTH * x // sum(least) for x in least]
    more = [min(max(len(r[c]) for r in rows), 60) - min(words[c], 60) + 1 for c in columns]
    return [least[c] + (TABLE_WIDTH - sum(least)) * more[c] // sum(more) for c in columns]


def read_keys(path, listed):
    """({key: number in the list}, {key: entry not in the list}) of references.tsv."""
    keys, new = {}, {}
    if not os.path.isfile(path):
        return keys, new
    with open(path) as f:
        for number, line in enumerate(f, 1):
            if not line.strip() or line.startswith("#"):
                continue
            where, parts = f"references.tsv:{number}", line.rstrip("\n").split("\t", 1)
            if len(parts) != 2 or not parts[1].strip():
                raise Refused(f"{where}: a line is a key, a tab and =N or the entry")
            key, value = parts[0].strip(), parts[1].strip()
            if not re.fullmatch(r"[A-Za-z][\w.-]*", key):
                raise Refused(f"{where}: not a key: {key}")
            if key in keys or key in new:
                raise Refused(f"{where}: the key {key} is there twice")
            if not value.startswith("="):
                new[key] = value
            elif value[1:].isdigit() and int(value[1:]) in listed:
                keys[key] = int(value[1:])
            else:
                raise Refused(f"{where}: {value} is not in the reference list")
    return keys, new


def table_caption(lines, i, where):
    match = re.match(CAPTION, lines[i]) if i < len(lines) else None
    if not match:
        raise Refused(f"{where}: a table needs a caption line (Table: ...) right after it")
    return match.group(1), match.group(2)


class Converter:
    def __init__(self, document, text_dir, data_dirs, controls, changed, repos=None):
        self.document, self.dirs, self.controls, self.changed = document, (text_dir, *data_dirs), controls, changed
        self.listed = L.references(L.paragraphs(document.element.body))
        self.keys, self.new = read_keys(os.path.join(text_dir, "references.tsv"), self.listed)
        self.appended, self.used, self.defined, self.wanted = {}, {}, set(), []
        body = document.element.body
        self.marks = max((int(m.get(w("id"))) for m in body.iter(w("bookmarkStart"))), default=0)
        self.identity = max((abs(int(i.get(w("val")))) for p in body.iter(w("sdtPr")) for i in p.findall(w("id"))), default=0)
        self.lists, self.numbered = {}, None
        self.repos, self.tags = repos or {}, {}
        self.appendix, self.looks = False, {}  # set while an appendix is written: its headings look like those of the appendices of the base

    def control_id(self):
        self.identity += 1
        return self.identity

    def bookmark(self, kind, name, where, inside):
        """The elements `inside` between the two ends of a bookmark."""
        mark = f"_Ref_{kind}_{name.replace('-', '_')}"
        if len(mark) > 40:
            raise Refused(f"{where}: the identifier {name} is too long for Word")
        if mark in self.defined:
            raise Refused(f"{where}: {kind}:{name} is there twice")
        self.defined.add(mark)
        self.marks += 1
        return [element("bookmarkStart", id=self.marks, name=mark), *inside, element("bookmarkEnd", id=self.marks)]

    def number(self, key, where):
        if key in self.keys:
            return self.keys[key]
        if key not in self.new:
            raise Refused(f"{where}: unknown reference {key} (not in references.tsv)")
        return self.appended.setdefault(key, max(self.listed, default=0) + len(self.appended) + 1)

    def carry(self, number, where):
        if not 1 <= number <= len(self.controls):
            raise Refused(f"{where}: v13 has no citation control mendeley:{number}")
        control = copy.deepcopy(self.controls[number - 1])
        if set(L.cited_numbers(L.text_of(control))) & self.changed:
            raise Refused(f"{where}: mendeley:{number} cites a source that the new reference list replaced")
        for identity in control.find(w("sdtPr")).findall(w("id")):
            identity.set(w("val"), str(self.control_id()))
        return control

    def cite(self, token, where, size=None):
        out = []
        for n, item in enumerate(token[1:-1].split(";")):
            key = re.fullmatch(r"\s*@(mendeley:\d+|[A-Za-z][\w.-]*)\s*", item)
            if not key:
                raise Refused(f"{where}: not a citation: {token}")
            if n:
                out.append(run(", ", size=size))
            if key.group(1).startswith("mendeley:"):
                out.append(self.carry(int(key.group(1).split(":")[1]), where))
            else:
                number = self.number(key.group(1), where)
                out.append(element("hyperlink", run(f"[{number}]", style="Hyperlink", size=size), anchor=f"_ref_{number}", history=1))
        return out

    def inline(self, text, where, header=False, size=None):
        out, bold, italic, literal, at = [], False, False, "", 0

        def plain(chunk):
            for wrong, what in (("[^", "a footnote"), ("![", "a picture inside a line"), ("[@", "a citation that is not closed"), ("`", "a ` that is not closed")):
                if wrong in chunk:
                    raise Refused(f"{where}: {what}")
            return chunk

        def flush():
            nonlocal literal
            if re.search(TYPED, literal):
                raise Refused(f"{where}: a number typed as a citation; cite by key, [@key]")
            if re.search(HTML, literal):
                raise Refused(f"{where}: HTML is not understood")
            if literal:
                out.append(run(literal, header or bold, italic, size=size))
            literal = ""

        for match in INLINE.finditer(text):
            literal += plain(text[at:match.start()])
            at, token, kind = match.end(), match.group(0), match.lastgroup
            if kind == "escape":
                flush()
                out.append(run(token[1], header or bold, italic, size=size))
                continue
            flush()
            if kind == "bold":
                bold = not bold
            elif kind == "italic":
                italic = not italic
            elif kind == "code":
                out.append(run(token[1:-1], mono=True, size=size))
            elif kind == "cite":
                out.extend(self.cite(token, where, size))
            elif kind == "ref":
                of, name = token[1:].split(":")
                target = f"_Ref_{of}_{name.replace('-', '_')}"
                self.wanted.append((token[1:], target, where))
                # in a cell: a reference to a caption takes the look of the caption when Word updates it, unless it is told to take that of its code
                look = " \\* CHARFORMAT" if size else ""
                out.extend(field((f"REF {target} \\w \\h" if of == "sec" else f"REF {target} \\h") + look, size=size))
            else:
                words, url = token[1:-1].split("](")
                link = element("hyperlink", run(words, header or bold, italic, style="Hyperlink", size=size))
                link.set(qn("r:id"), self.document.part.relate_to(url, RT.HYPERLINK, is_external=True))
                out.append(link)
        literal += plain(text[at:])
        flush()
        if bold or italic:
            raise Refused(f"{where}: a * or ** that is not closed")
        return out

    def find(self, name, where):
        if os.path.isabs(name) or ".." in name.split("/"):
            raise Refused(f"{where}: {name} is outside the text and data directories")
        for root in self.dirs:
            path = os.path.join(root, name)
            if os.path.isfile(path):
                with open(path, "rb") as f:
                    self.used[name] = hashlib.sha256(f.read()).hexdigest()
                return path
        raise Refused(f"{where}: there is no file {name} in the text or data directories")

    def numbering(self, ordered):
        """A new list of the numbering part: bullets share one, every numbered list starts at 1."""
        if not ordered and ordered in self.lists:
            return self.lists[ordered]
        numbering = self.document.part.numbering_part.element
        of = 1 + max((int(a.get(w("abstractNumId"))) for a in numbering.findall(w("abstractNum"))), default=0)
        levels = (("decimal", "%1."), ("lowerLetter", "%2.")) if ordered else (("bullet", "•"), ("bullet", "o"))
        abstract = element("abstractNum", element("multiLevelType", val="hybridMultilevel"), abstractNumId=of)
        for level, (kind, text) in enumerate(levels):
            abstract.append(element("lvl", element("start", val=1), element("numFmt", val=kind), element("lvlText", val=text), element("lvlJc", val="left"),
                                    element("pPr", element("ind", left=720 * (level + 1), hanging=360)), ilvl=level))
        first = numbering.find(w("num"))
        if first is None:
            numbering.append(abstract)
        else:
            first.addprevious(abstract)
        number = 1 + max((int(n.get(w("numId"))) for n in numbering.findall(w("num"))), default=0)
        num = element("num", element("abstractNumId", val=of), numId=number)
        if ordered:
            for level in (0, 1):
                num.append(element("lvlOverride", element("startOverride", val=1), ilvl=level))
        numbering.append(num)
        self.lists[ordered] = number
        return number

    def items(self, lines, i, name):
        """The list that starts at line i: (paragraphs, the line after it)."""
        found = []
        while i < len(lines):
            item = ITEM.match(lines[i])
            if item:
                level = 1 if item.group(1) else 0
                found.append([level, item.group(2) != "-", item.group(3).strip(), f"{name}:{i + 1}"])
            elif found and lines[i].startswith("  ") and lines[i].strip():
                found[-1][2] += " " + lines[i].strip()
            else:
                break
            i += 1
        out = []
        for level, ordered, text, where in found:
            if ordered and self.numbered is None:
                self.numbered = self.numbering(True)
            number = self.numbered if ordered else self.numbering(False)
            out.append(paragraph(BODY, self.inline(text, where), element("numPr", element("ilvl", val=level), element("numId", val=number))))
        self.numbered = None  # the next list starts again
        return out, i

    def table(self, rows, caption, mark, where, written):
        columns = len(rows[0])
        size = CELL_SIZE if columns <= 6 else 15 if columns <= 8 else 14
        widths = column_widths([[visible(cell) for cell in row] for row in rows], size)
        numeric = [all(re.fullmatch(r"-?\d+(?:\.\d+)?|-", r[c].strip()) for r in rows[1:]) for c in range(len(rows[0]))]
        properties = element("tblPr", element("tblStyle", val=TABLE_STYLE), element("tblW", w=sum(widths), type="dxa"), element("jc", val="center"),
                             element("tblLayout", type="fixed"),
                             element("tblLook", val="0420", firstRow=1, lastRow=0, firstColumn=0, lastColumn=0, noHBand=0, noVBand=1))
        table = element("tbl", properties, element("tblGrid", *[element("gridCol", w=x) for x in widths]))
        for n, row in enumerate(rows):
            line = element("tr", element("trPr", element("cantSplit"), *([] if n else [element("tblHeader")])))
            for c, cell in enumerate(row):
                runs = self.inline(cell, where, header=not n, size=size) if written else [run(cell, bold=not n, size=size)]
                line.append(element("tc", element("tcPr", element("tcW", w=widths[c], type="dxa")),
                                    paragraph(None, runs, element("spacing", before=40, after=40, line=240, lineRule="auto"),
                                              element("jc", val="center" if numeric[c] else "left"))))
            table.append(line)
        number = [run("Table "), *field("SEQ Table \\* ARABIC")]
        if mark:
            number = [number[0], *self.bookmark("tab", mark, where, number[1:])]
        return [table, paragraph("Caption", [*number, run(" - "), *self.inline(caption, where)])]

    def figure(self, match, where):
        caption, name, mark, width = match.groups()
        path = self.find(name, where)
        width = Cm(float(width)) if width else min(Emu(Image.from_file(path).width), PICTURE_WIDTH)
        drawing = element("drawing")
        drawing.append(self.document.part.new_pic_inline(path, Emu(width), None))
        number = [run("Figure "), *self.bookmark("fig", mark, where, field("SEQ Figure \\* ARABIC"))]
        return [paragraph(None, [element("r", drawing)], element("keepNext"), element("jc", val="center")),
                paragraph("Caption", [*number, run(" - "), *self.inline(caption, where)])]

    def data_table(self, match, lines, i, where):
        name, mark = match.groups()
        with open(self.find(name, where), newline="") as f:
            rows = list(csv.reader(f))
        columns = None
        if i < len(lines) and lines[i].startswith("Columns:"):
            columns, i = [c.strip() for c in lines[i][len("Columns:"):].split(";")], i + 1
        caption, second = table_caption(lines, i, where)
        if second:
            raise Refused(f"{where}: the identifier of a ::table is on its first line")
        if columns:
            header = rows[0]
            for column in columns:
                if column not in header:
                    raise Refused(f"{where}: Columns: {name} has no column {column!r}")
            picked = [header.index(c) for c in columns]
            rows = [[row[c] for c in picked] for row in rows]
        return self.table(rows, caption, mark, where, written=False), i + 1

    def pipe_table(self, lines, i, name):
        where, rows = f"{name}:{i + 1}", []
        while i < len(lines) and lines[i].startswith("|"):
            line = lines[i].strip()
            if not line.endswith("|"):
                raise Refused(f"{name}:{i + 1}: a row of a table ends with |")
            rows.append([c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line[1:-1])])
            i += 1
        if len(rows) < 2 or not all(re.fullmatch(r":?-+:?", c) for c in rows[1]):
            raise Refused(f"{where}: the second row of a table is its separator (|---|)")
        rows = rows[:1] + rows[2:]
        if any(len(r) != len(rows[0]) for r in rows):
            raise Refused(f"{where}: the rows of this table do not have the same number of cells")
        caption, mark = table_caption(lines, i, where)
        return self.table(rows, caption, mark, where, written=True), i + 1

    def git(self, name, *command):
        return subprocess.run(["git", "-C", self.repos[name], *command], capture_output=True)

    def listing(self, match, where):
        """A file as a tag has it, the way v13 lists code: a bar with the path, then one shaded line for each line of the file."""
        name, tag, path = match.groups()
        if name not in self.repos:
            raise Refused(f"{where}: no repository {name}; give it with --repo {name}=DIR")
        commit = self.git(name, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}")
        if commit.returncode:
            raise Refused(f"{where}: repository {name} has no tag {tag}")
        commit = commit.stdout.decode().strip()
        found = self.git(name, "cat-file", "blob", f"{commit}:{path}")
        if found.returncode:
            raise Refused(f"{where}: {name} has no file {path} at {tag}")
        try:
            text = found.stdout.decode("utf-8")
        except UnicodeDecodeError:
            text = "\0"
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
            raise Refused(f"{where}: {path} is not text")
        self.tags[f"{name}@{tag}"] = commit
        self.used[f"{name}@{tag}:{path}"] = hashlib.sha256(found.stdout).hexdigest()
        bar = paragraph(None, [run("  " + path, bold=True, size=BAR_SIZE)], element("keepNext"), element("shd", val="clear", color="auto", fill="1A5276"),
                        element("spacing", before=160, after=0))
        lines = text.replace("\r\n", "\n").removesuffix("\n").split("\n")
        return [bar, *[self.code_line(line.expandtabs(4)) for line in lines]]

    def code_line(self, code):
        return paragraph(None, [run(code, mono=True, size=CODE_SIZE)], element("shd", val="clear", color="auto", fill="F4F6F7"),
                         element("spacing", after=0), element("ind", left=227))

    def chapter(self, path):
        """(title, elements) of one Markdown file."""
        with open(path) as f:
            lines = f.read().split("\n")
        return self.blocks(lines, os.path.basename(path), titled=True)

    def blocks(self, lines, name, titled=False):
        """(title, elements) of lines of Markdown; with `titled` the first block is the title."""
        title, out, i = None, [], 0
        while i < len(lines):
            line, where = lines[i], f"{name}:{i + 1}"
            if not line.strip():
                i += 1
                continue
            if line.startswith("<!--"):
                while i < len(lines) and "-->" not in lines[i]:
                    i += 1
                if i == len(lines) or lines[i].split("-->", 1)[1].strip():
                    raise Refused(f"{where}: a comment that is not closed, or with text after it")
                i += 1
                continue
            heading = HEADING.match(line)
            if titled and title is None:
                if not heading or len(heading.group(1)) != 1:
                    raise Refused(f"{where}: a chapter starts with its title (# Title)")
                title, i = heading.group(2), i + 1
                continue
            if line.startswith("```"):
                end = next((n for n in range(i + 1, len(lines)) if lines[n].startswith("```")), None)
                if end is None:
                    raise Refused(f"{where}: a code block that is not closed")
                language = line[3:].strip()
                if language and language not in CODE_STYLES:
                    raise Refused(f"{where}: v13 has no code style for {language!r}")
                if language:
                    runs = []
                    for code in lines[i + 1:end]:
                        if runs:
                            runs.append(element("r", element("br")))
                        runs.append(run(code, size=STYLED_CODE_SIZE))
                    out.append(paragraph(CODE_STYLES[language], runs, element("spacing", after=0)))
                else:
                    out.extend(self.code_line(code) for code in lines[i + 1:end])
                i = end + 1
            elif heading:
                level = len(heading.group(1))
                if level not in HEADINGS:
                    raise Refused(f"{where}: " + ("a chapter has one title" if level == 1 else "headings go to four levels"))
                runs = self.inline(heading.group(2), where)
                if heading.group(3) and self.appendix:
                    raise Refused(f"{where}: a heading of an appendix has no automatic number, so Word would show 0 for @sec; type its number instead")
                if heading.group(3):
                    runs = self.bookmark("sec", heading.group(3), where, runs)
                made = paragraph(HEADINGS[level], runs)
                if HEADINGS[level] in self.looks:  # an appendix: as v13 has them, without an automatic number
                    made.replace(made.pPr, copy.deepcopy(self.looks[HEADINGS[level]]))
                out.append(made)
                i += 1
            elif FIGURE.match(line):
                out.extend(self.figure(FIGURE.match(line), where))
                i += 1
            elif SOURCE.match(line):
                out.extend(self.listing(SOURCE.match(line), where))
                i += 1
            elif DATA.match(line):
                made, i = self.data_table(DATA.match(line), lines, i + 1, where)
                out.extend(made)
            elif line.startswith("|"):
                made, i = self.pipe_table(lines, i, name)
                out.extend(made)
            elif ITEM.match(line):
                made, i = self.items(lines, i, name)
                out.extend(made)
            elif BLOCK_START.match(line):
                raise Refused(f"{where}: not understood: {line[:40]!r}")
            else:
                buffer = []
                while i < len(lines) and lines[i].strip() and not BLOCK_START.match(lines[i]):
                    buffer.append(lines[i].strip())
                    i += 1
                text = " ".join(buffer)
                # a label, and a line that introduces what follows, do not end a page
                keep = [element("keepNext")] if LABEL.fullmatch(text) or text.endswith(":") else []
                out.append(paragraph(BODY, self.inline(text, where), *keep))
        if titled and title is None:
            raise Refused(f"{name}:1: a chapter starts with its title (# Title)")
        return title, out

    def finish(self):
        """Every reference has a target, and the entries that are new go to the end of the reference list."""
        for token, target, where in self.wanted:
            if target not in self.defined:
                raise Refused(f"{where}: nothing is called {token}")
        if not self.appended:
            return
        entries = [p.element for p in L.paragraphs(self.document.element.body) if p.chapter == "references" and L.ENTRY.match(p.text)]
        if not entries:
            raise Refused("there is no reference list to add entries to")
        last = entries[-1]
        for key, number in self.appended.items():
            self.marks += 1
            properties = last.find(w("pPr"))
            entry = element("p", *([] if properties is None else [copy.deepcopy(properties)]))
            for child in (element("bookmarkStart", id=self.marks, name=f"_ref_{number}"), run(f"[{number}]"), element("bookmarkEnd", id=self.marks),
                          element("r", element("tab")), *self.inline(self.new[key], f"references.tsv: {key}")):
                entry.append(child)
            last.addnext(entry)
            last = entry


def heading_looks(body):
    """{style: paragraph properties} of the headings the appendices of the base have."""
    looks = {}
    for key, (start, end) in L.chapter_map(body).items():
        if key.startswith("appendix-"):
            for e in body[start:end]:
                if e.tag == w("p") and L.style_of(e) in HEADINGS.values() and L.text_of(e).strip():
                    looks.setdefault(L.style_of(e), copy.deepcopy(e.pPr))
    return looks


def new_appendix(body, name):
    """The empty title paragraph of an appendix the base does not have, placed before the reference list."""
    found = L.chapter_map(body)
    earlier = [start for key, (start, _) in found.items() if key.startswith("appendix-")]
    if not earlier or "references" not in found:
        raise Refused(f"{name}: the thesis has no appendix to add one after, or no reference list to add one before")
    title = element("p", copy.deepcopy(body[max(earlier)].pPr))
    for section in title.pPr.findall(w("sectPr")):
        title.pPr.remove(section)
    body[found["references"][0]].addprevious(title)
    return title


def apply(document, text_dir, data_dirs, controls, changed, repos=None):
    """Writes every chapter that has a file chapter-N.md or appendix-X.md and makes the edits of edits.md.
    Returns ({file of the text: SHA-256}, {table, picture or listed file read: SHA-256}, {repository@tag: commit}, {key of a reference: its number})."""
    paths = [p for kind in ("chapter", "appendix") for p in sorted(glob.glob(os.path.join(glob.escape(text_dir), f"{kind}-*.md")))]
    targeted = os.path.join(text_dir, "edits.md")
    if not paths and not os.path.isfile(targeted):
        raise Refused(f"no chapter-N.md, appendix-X.md or edits.md in the text directory {text_dir}")
    converter = Converter(document, text_dir, data_dirs, controls, changed, repos)
    looks = heading_looks(list(document.element.body))
    generated, written = [], set()
    for path in paths:
        name = os.path.basename(path)
        match = re.fullmatch(r"chapter-(\d+)\.md|appendix-([a-z])\.md", name)
        if not match:
            raise Refused(f"{name}: not the name of a chapter or an appendix")
        number, letter = match.groups()
        key = number or f"appendix-{letter}"
        converter.appendix, converter.looks = bool(letter), looks if letter else {}
        body = list(document.element.body)
        found = L.chapter_map(body)
        if key in found:
            start, end = found[key]
            title = next((e for e in body[start:end] if L.style_of(e) == "06TITULOCAPITULO" and L.text_of(e).strip()), None)
            if title is None:
                raise Refused(f"{name}: {key} has no title paragraph")
            replaced = body[body.index(title) + 1:end]
        elif letter:
            title, replaced = new_appendix(body, name), []
        else:
            raise Refused(f"{name}: the thesis has no chapter {number}")
        heading, elements = converter.chapter(path)
        if letter and not re.match(rf"appendix\s+{letter}\b", heading, re.I):
            raise Refused(f"{name}: the title of this appendix starts with 'Appendix {letter.upper()}'")
        retitle(title, heading)
        if letter and letter != "a" and not any(b.get(w("type")) == "page" for b in title.getprevious().iter(w("br"))):
            title.pPr.get_or_add_pageBreakBefore()
        sections = [s for e in replaced for s in e.iter(w("sectPr"))]
        if len(sections) > 1:
            raise Refused(f"{key} of the base has {len(sections)} section breaks")
        last = title
        for made in elements:
            last.addnext(made)
            last = made
        for old in replaced:
            old.getparent().remove(old)
        L.move_break(sections, elements or [title])
        generated += elements
        written.add(key)
    converter.appendix, converter.looks = False, {}  # what the edits insert goes into chapters
    if os.path.isfile(targeted):
        generated += edits.Editor(converter, written).apply(targeted)
    converter.finish()
    mine = set(generated)
    L.renumber_drawings([e for e in document.element.body if e not in mine], generated)
    have = {s.get(w("styleId")) for s in document.styles.element.findall(w("style"))}
    missing = sorted({x.get(w("val")) for e in generated for x in e.iter(w("pStyle"), w("rStyle"), w("tblStyle"))} - have)
    if missing:
        raise Refused(f"styles that the base does not have: {', '.join(missing)}")
    files = {}
    for path in paths + [p for p in (os.path.join(text_dir, n) for n in ("references.tsv", "edits.md", "acronyms.tsv", "bibliography.tsv")) if os.path.isfile(p)]:
        with open(path, "rb") as f:
            files[os.path.basename(path)] = hashlib.sha256(f.read()).hexdigest()
    return files, converter.used, converter.tags, {**converter.keys, **converter.appended}
