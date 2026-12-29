"""The citations of the document as citations of Mendeley Cite, numbered in the order of first citation (IEEE), and the reference list in that order (spec 012j).

DIR/bibliography.tsv, one change per line; the keys are those of references.tsv:
    key<TAB>drop                  the entry and every citation of it are removed
    key<TAB>as<TAB>other-key      what cites this entry cites the other one instead
    key<TAB>entry<TAB>text        the words of the entry (inline Markdown)
    key<TAB>item<TAB>{json}       fields of its Mendeley item that are replaced
The data of a source comes from the citations of v13 and of the --mendeley document, which wins. An entry that nothing cites, or that has no item, is refused.
"""
import base64
import collections
import copy
import hashlib
import json
import os
import re
import unicodedata
import uuid

from docx import Document
from lxml import etree

import chapters
import docxlib as L
import edits
import numbering
from chapters import element, run
from docxlib import Refused, w

CITE = "MENDELEY_CITATION_v3_"
LIST = "MENDELEY_BIBLIOGRAPHY"
ONE = r"\[\d{1,3}(?:\s*[-–,]\s*\d{1,3})*\]"
GROUP = re.compile(ONE + r"(?:(?:\s*[,;]\s*|\s*[-–]\s*|\s+to\s+)" + ONE + r")*")
RANGE = re.compile(r"\]\s*([-–]|to)\s*\[")
MARKS = (w("bookmarkStart"), w("bookmarkEnd"), w("proofErr"))
SPACE = uuid.uuid5(uuid.NAMESPACE_URL, "thesis-tools/bibliography")
# shorter titles ("Deployments") are words that other entries have too: their source is found by its address
TITLE = 15

Changes = collections.namedtuple("Changes", "dropped instead texts patches")
Citation = collections.namedtuple("Citation", "numbers word place look")


def read(path, keys):
    """The changes of bibliography.tsv, by number of the entry."""
    changes = Changes(set(), {}, {}, {})
    if not os.path.isfile(path):
        return changes
    with open(path) as f:
        for n, line in enumerate(f, 1):
            if not line.strip() or line.startswith("#"):
                continue
            where, parts = f"bibliography.tsv:{n}", line.rstrip("\n").split("\t", 2)
            key, what, value = [*parts, "", ""][:3]
            for name in [key, *([value] if what == "as" else [])]:
                if name not in keys:
                    raise Refused(f"{where}: unknown reference {name} (not in references.tsv, or new and cited nowhere)")
            if what == "drop" and not value:
                changes.dropped.add(keys[key])
            elif what == "as":
                changes.instead[keys[key]] = keys[value]
            elif what == "entry" and value:
                changes.texts[keys[key]] = (where, value)
            elif what == "item" and value.startswith("{"):
                changes.patches[keys[key]] = json.loads(value)
            else:
                raise Refused(f"{where}: a line is a key, a tab and drop, as, entry or item with what it takes")
    return changes


def items_in(elements):
    """The data of the sources that the Mendeley citations among these elements cite."""
    for e in elements:
        for tag in e.iter(w("tag")):
            value = tag.get(w("val")) or ""
            if value.startswith(CITE):
                data = value[len(CITE):]
                yield from (i["itemData"] for i in json.loads(base64.b64decode(data + "=" * (-len(data) % 4)))["citationItems"])


def library(controls, path):
    """The data of every source; a later item of a title replaces an earlier one, so the document at `path` wins over v13."""
    older, newer = items_in(controls), items_in([Document(path).element.body])
    found = {}
    for item in [*older, *newer]:
        key = simple(item.get("title", ""))
        found.pop(key, None)
        found[key] = item
    return list(found.values())


def simple(text):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", text.lower()))


def item_of(entry, items):
    """The item an entry is of: by its DOI, else by its address, else by its title and first author. None if there is none."""
    low, words = entry.lower(), simple(entry)
    for of in (lambda i: i.get("DOI"), lambda i: (i.get("URL") or "").rstrip("/")):
        hits = [i for i in items if of(i) and re.search(re.escape(of(i).lower()) + r"/?(?![\w/-])", low)]
        if hits:
            return hits[-1]

    def titled(item):
        title, author = simple(item.get("title", "")), (item.get("author") or [{}])[0]
        return len(title) >= TITLE and title in words and simple(author.get("family") or author.get("literal") or "") in words
    hits = [i for i in items if titled(i)]
    return max(hits, key=lambda i: len(simple(i["title"]))) if hits else None


def runs_of(node):
    return [r for r in node.iter(w("r")) if L.text_of(r)]


def monospaced(r):
    fonts = r.find(f"{w('rPr')}/{w('rFonts')}")
    return fonts is not None and fonts.get(w("ascii")) in L.MONOSPACE


def cut(paragraph, at):
    """Splits the run that holds character `at` of the paragraph, so that a run starts there."""
    seen = 0
    for r in runs_of(paragraph):
        length = len(L.text_of(r))
        if seen < at < seen + length:
            if not edits.plain(r):
                raise Refused(f"a citation starts or ends inside a run that cannot be split: {L.text_of(paragraph)[:80]!r}")
            edits.split(r, at - seen)
            return
        seen += length


def is_citation(sdt):
    """Whether a content control is a citation of Mendeley."""
    tag = sdt.find(f"{w('sdtPr')}/{w('tag')}")
    return tag is not None and (tag.get(w("val")) or "").startswith(CITE)


def unwrap(paragraph):
    """The words of the citation controls of a paragraph become its own: v13 has controls that hold a full stop too, or only a part of the citation."""
    for sdt in [s for s in paragraph.iter(w("sdt")) if is_citation(s)]:
        for child in list(sdt.find(w("sdtContent"))):
            sdt.addprevious(child)
        sdt.getparent().remove(sdt)


def take(paragraph):
    """The citations of a paragraph in reading order, each replaced by an empty content control."""
    unwrap(paragraph)
    out = []
    text = "".join(L.text_of(r) for r in runs_of(paragraph))
    for match in reversed(list(GROUP.finditer(text))):
        start, end = match.span()
        cut(paragraph, end)
        cut(paragraph, start)
        at, inside = 0, []
        for r in runs_of(paragraph):
            length = len(L.text_of(r))
            if start <= at and at + length <= end:
                inside.append(r)
            at += length
        if any(monospaced(r) for r in inside):
            continue
        nodes = []
        for r in inside:
            node = r
            while node.getparent() is not paragraph:
                node = node.getparent()
            if node not in nodes:
                nodes.append(node)
        children = list(paragraph)
        span = children[children.index(nodes[0]):children.index(nodes[-1]) + 1]
        whole = all(r in inside for node in nodes for r in runs_of(node))
        between = all(c in nodes or c.tag in MARKS or (edits.plain(c) and not L.text_of(c)) for c in span)
        if not (whole and between):
            raise Refused(f"a citation runs into a link, a field or other words: {match.group(0)} in {text[:80]!r}")
        look = inside[0].find(w("rPr"))
        look = element("rPr") if look is None else copy.deepcopy(look)
        for style in look.findall(w("rStyle")):
            look.remove(style)
        place = element("sdt")
        nodes[0].addprevious(place)
        for child in span:
            if child.tag not in (w("bookmarkStart"), w("bookmarkEnd")):
                paragraph.remove(child)
        word = RANGE.search(match.group(0))
        out.append(Citation(L.cited_numbers(match.group(0)), word.group(1) if word else None, place, look))
    return out[::-1]


def trim_before(place):
    """The space before a citation that is removed goes with it, unless words follow."""
    def texts(siblings):
        return (t for node in siblings for t in reversed(list(node.iter(w("t")))) if t.text)
    before = next(texts(place.itersiblings(preceding=True)), None)
    after = next((L.text_of(n) for n in place.itersiblings() if L.text_of(n)), "")
    if before is not None and before.text.endswith(" ") and (not after or after[0] in " .,;:)"):
        before.text = before.text[:-1]


def shown(numbers, word, where):
    ordered = sorted(numbers)
    if word and len(ordered) > 1:
        if ordered != list(range(ordered[0], ordered[-1] + 1)):
            raise Refused(f"a range of references no longer runs: {', '.join(map(str, ordered))} {where}")
        return f"[{ordered[0]}]{' to ' if word == 'to' else '–'}[{ordered[-1]}]"
    return ", ".join(f"[{n}]" for n in ordered)


def fill(citation, items, visible, processed, index, identity):
    """The control of a citation as Mendeley Cite makes it; returns what Mendeley Cite lists for it. Words other than the processed ones, those of a range, are
    recorded as edited by hand: a refresh would otherwise write the range number by number."""
    edited = visible != processed
    data = {"citationID": f"MENDELEY_CITATION_{uuid.uuid5(SPACE, str(index) + ''.join(str(i['id']) for i in items))}", "properties": {"noteIndex": 0},
            "isEdited": False, "manualOverride": {"isManuallyOverridden": edited, "citeprocText": processed, "manualOverrideText": visible if edited else ""},
            "citationItems": [{"id": i["id"], "itemData": i, "isTemporary": False} for i in items]}
    tag = CITE + base64.b64encode(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()).decode()
    made = run(visible)
    made.remove(made.find(w("rPr")))
    made.insert(0, copy.deepcopy(citation.look))
    citation.place.extend([element("sdtPr", copy.deepcopy(citation.look), element("tag", val=tag), element("id", val=identity)),
                           element("sdtContent", made)])
    return {**{k: data[k] for k in ("citationID", "properties", "isEdited", "manualOverride")}, "citationTag": tag, "citationItems": data["citationItems"]}


def tell_mendeley(document, listed):
    for part in document.part.package.iter_parts():
        if "/webextensions/webextension" not in str(part.partname):
            continue
        root = etree.fromstring(part.blob)
        properties = {p.get("name"): p for p in root.iter("{*}property")}
        if "MENDELEY_CITATIONS" not in properties:
            continue
        properties["MENDELEY_CITATIONS"].set("value", json.dumps(listed, ensure_ascii=False, separators=(",", ":")))
        if "MENDELEY_BIBLIOGRAPHY_IS_DIRTY" in properties:
            properties["MENDELEY_BIBLIOGRAPHY_IS_DIRTY"].set("value", "true")
        part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        return
    raise Refused("the base has no data of Mendeley Cite to list the citations in")


def entry_again(paragraph, number, text, where, converter, identity):
    """An entry written anew: its label, then `text`."""
    look = edits.look_of(paragraph.findall(w("r"))[2:])
    for mark in [m for m in ([] if look is None else look) if m.tag in (w("i"), w("iCs"))]:
        look.remove(mark)  # the title of the old entry is often most of its words: italics come from the new text only
    made = converter.inline(text, where)
    edits.dress(made, look)
    for child in list(paragraph):
        if child.tag != w("pPr"):
            paragraph.remove(child)
    for child in (element("bookmarkStart", id=identity, name=f"_ref_{number}"), run(f"[{number}]"), element("bookmarkEnd", id=identity),
                  element("r", element("tab")), *made):
        paragraph.append(child)


def write_list(document, entries, new, changes, converter, identity):
    """The entries in the order of their new numbers, inside the bibliography control of Mendeley Cite."""
    body = document.element.body
    in_order = sorted(entries.values(), key=body.index)
    first, last = body.index(in_order[0]), body.index(in_order[-1])
    if any(e not in in_order and L.text_of(e).strip() for e in body[first:last + 1]):
        raise Refused("the reference list has something else than entries between its first and its last entry")
    sections = [s for e in in_order for s in e.iter(w("sectPr"))]
    content = element("sdtContent")
    control = element("sdt", element("sdtPr", element("tag", val=LIST), element("id", val=identity)), content)
    in_order[0].addprevious(control)
    order = sorted(new, key=new.get)
    for old in order:
        paragraph = entries[old]
        content.append(paragraph)
        marks = max((int(m.get(w("id"))) for m in body.iter(w("bookmarkStart"))), default=0) + 1
        if old in changes.texts:
            entry_again(paragraph, new[old], changes.texts[old][1], changes.texts[old][0], converter, marks)
            continue
        label = L.ENTRY.match(L.text_of(paragraph))
        numbering.edit(list(paragraph.iter(w("t"))), [(label.start(1), label.end(1), str(new[old]))])
        for mark in paragraph.iter(w("bookmarkStart")):
            if mark.get(w("name")) == f"_ref_{old}":
                mark.set(w("name"), f"_ref_{new[old]}")
    for old, paragraph in entries.items():
        if old not in new:
            paragraph.getparent().remove(paragraph)
    if sections:  # a section that ends with the list still ends after it
        control.addnext(element("p", element("pPr", sections[0])))


def apply(document, text_dir, keys, controls, items_path):
    """Returns what the manifest records."""
    changes = read(os.path.join(text_dir, "bibliography.tsv"), keys)
    paragraphs = list(L.paragraphs(document.element.body))
    entries = {}
    for p in paragraphs:
        match = L.ENTRY.match(p.text) if p.chapter == "references" else None
        if match:
            entries[int(match.group(1))] = p.element
    if not entries:
        raise Refused("there is no reference list")

    found = []
    for p in paragraphs:
        if not (p.code or p.contents or p.chapter == "references"):
            found.extend(take(p.element))

    new, cites = {}, []
    for citation in found:
        numbers = [changes.instead.get(n, n) for n in citation.numbers]
        left = [n for n in numbers if n not in changes.dropped]
        left = list(dict.fromkeys(left))
        for n in left:
            if n not in entries:
                raise Refused(f"[{n}] is cited and is not in the reference list")
            new.setdefault(n, len(new) + 1)
        cites.append((citation, left))
    unused = sorted(set(entries) - set(new) - changes.dropped - set(changes.instead))
    if unused:
        raise Refused("nothing cites " + ", ".join(f"[{n}]" for n in unused) + ": drop it in bibliography.tsv or cite it")

    items, sources, missing = library(controls, items_path), {}, []
    for n in new:
        item = item_of(L.text_of(entries[n]), items)
        if item is None:
            missing.append(n)
            continue
        data = copy.deepcopy(item)
        data.update(changes.patches.get(n, {}))
        sources[n] = data
    if missing:
        raise Refused("no Mendeley item for " + ", ".join(f"[{n}]" for n in sorted(missing)) + " of the reference list: cite it in the --mendeley document")

    identity = max((abs(int(i.get(w("val")))) for i in document.element.body.iter(w("id"))), default=0)
    listed = []
    for citation, left in cites:
        if not left:
            trim_before(citation.place)
            citation.place.getparent().remove(citation.place)
            continue
        identity += 1
        ordered = sorted(left, key=new.get)
        numbers = [new[n] for n in left]
        visible = shown(numbers, citation.word, f"(was {', '.join(f'[{n}]' for n in left)})")
        listed.append(fill(citation, [sources[n] for n in ordered], visible, shown(numbers, None, ""), len(listed), identity))
    if sum(is_citation(s) for s in document.element.body.iter(w("sdt"))) - sum(is_citation(s) for p in paragraphs if p.contents for s in p.element.iter(w("sdt"))) != len(listed):
        raise Refused("a citation of Mendeley is around whole paragraphs or in a code block")
    converter = chapters.Converter(document, text_dir, [], [], set())
    write_list(document, entries, new, changes, converter, identity + 1)
    tell_mendeley(document, listed)
    with open(items_path, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    return {"references": len(new), "citations": len(listed), "dropped": sorted(set(entries) - set(new)), "items_sha256": digest}
