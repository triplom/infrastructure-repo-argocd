#!/usr/bin/env python3
"""Thesis v14 from a copy of v13 (spec 012): the named chapters are replaced by those of another document, everything else stays as it is. The base is only read.

What cannot be carried over is refused, never dropped. The output directory gets the .docx, the difference in text against the base, manifest.json (hashes and
counts, no names and no text). An output edited since it was built is not overwritten without --force.

With --pdf, Microsoft Word on the Windows host (from WSL) makes the contents and the lists of figures and tables again; the document delivered is the one it
saved, and the PDF is its export. Word changes nothing else, or the build is refused.

With --text, each chapter-N.md of that directory replaces the content of chapter N, and edits.md changes paragraphs that stay (see thesis-tools/README.md).

With --mendeley, every citation becomes a citation of Mendeley Cite and the references are numbered in the order of first citation (bibliography.py).

usage: build.py --base V13.docx --source CHAPTERS.docx --out DIR [--take 2,3,references] [--text DIR] [--data DIR ...] [--mendeley ITEMS.docx] [--pdf]
       [--powershell powershell.exe] [--force]
"""
import argparse
import copy
import difflib
import hashlib
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile

import docx
import lxml.etree
from docx import Document
from docx.image.exceptions import UnrecognizedImageError
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml.ns import qn

import bibliography
import chapters
import docxlib as L
import layout
import numbering
from docxlib import Refused, w

HERE = os.path.dirname(os.path.abspath(__file__))
RELATIONSHIP = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
NOTES = ("commentReference", "commentRangeStart", "footnoteReference", "endnoteReference")


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def definitions(document):
    """{numId: what the list looks like} of a document."""
    numbering = document.part.numbering_part.element
    abstract = {a.get(w("abstractNumId")): a for a in numbering.findall(w("abstractNum"))}
    out = {}
    for num in numbering.findall(w("num")):
        of = abstract[num.find(w("abstractNumId")).get(w("val"))]
        out[num.get(w("numId"))] = L.canonical(of) + "".join(L.canonical(o) for o in num.findall(w("lvlOverride")))
    return out


def identifiers(elements):
    """What must be unique in a document: bookmarks and content controls."""
    found = set()
    for e in elements:
        for mark in e.iter(w("bookmarkStart")):
            found |= {("bookmark", mark.get(w("name"))), ("bookmark number", mark.get(w("id")))}
        for properties in e.iter(w("sdtPr")):
            found |= {("content control", i.get(w("val"))) for i in properties.findall(w("id"))}
    return found


def check(base, source, kept, moved):
    if any(list(e.iter(w("sectPr"))) for e in moved):
        raise Refused("the source has a section break in a chapter that is taken: the layout is that of the base")
    if any(list(e.iter(*[w(n) for n in NOTES])) for e in moved):
        raise Refused("the source has a comment or note in a chapter that is taken")
    have = {s.get(w("styleId")) for s in base.styles.element.findall(w("style"))}
    missing = sorted({x.get(w("val")) for e in moved for x in e.iter(w("pStyle"), w("rStyle"), w("tblStyle"))} - have)
    if missing:
        raise Refused(f"styles of the source that the base does not have: {', '.join(missing)}")
    used = {x.get(w("val")) for e in moved for x in e.iter(w("numId"))} - {"0"}
    if used:
        ours, theirs = definitions(base), definitions(source)
        differs = sorted(i for i in used if ours.get(i) != theirs.get(i))
        if differs:
            raise Refused(f"list numbering of the source that the base defines differently: numId {', '.join(differs)}")
    twice = sorted(identifiers(moved) & identifiers(kept))
    if twice:
        raise Refused("the source and the base both have " + ", ".join(f"{kind} {name}" for kind, name in twice[:5]))


def move_relationships(source, moved, target):
    """Pictures and links of the copied elements become those of the target document."""
    for e in moved:
        for element in e.iter():
            for name, rid in list(element.attrib.items()):
                if not name.startswith(RELATIONSHIP):
                    continue
                relation = source.part.rels[rid]
                if relation.reltype == RT.IMAGE and not relation.is_external:
                    try:
                        new_id, _ = target.part.get_or_add_image(io.BytesIO(relation.target_part.blob))
                    except UnrecognizedImageError:
                        raise Refused(f"a picture that cannot be copied: {relation.target_part.partname.ext}")
                elif relation.reltype == RT.HYPERLINK and relation.is_external:
                    new_id = target.part.relate_to(relation.target_ref, RT.HYPERLINK, is_external=True)
                else:
                    raise Refused(f"a relationship of type {relation.reltype.rsplit('/', 1)[1]} is not copied")
                element.set(name, new_id)


def compose(base, source, take):
    """Replaces the chapters `take` of the document `base` by those of `source`."""
    try:
        ours, theirs = L.chapter_map(list(base.element.body)), L.chapter_map(list(source.element.body))
    except ValueError as error:
        raise Refused(str(error))
    for key in take:
        for name, found in (("base", ours), ("source", theirs)):
            if key not in found:
                raise Refused(f"chapter {key} is not in the {name}")
    before, originals = list(base.element.body), list(source.element.body)
    taken = {i for key in take for i in range(*ours[key])}
    kept = [e for i, e in enumerate(before) if i not in taken]
    moved = {key: [copy.deepcopy(e) for e in originals[slice(*theirs[key])]] for key in take}
    everything = [e for key in take for e in moved[key]]
    check(base, source, kept, everything)
    breaks = {key: [s for e in before[slice(*ours[key])] for s in e.iter(w("sectPr"))] for key in take}
    for key, sections in breaks.items():
        if len(sections) > 1:
            raise Refused(f"chapter {key} of the base has {len(sections)} section breaks")
    L.renumber_drawings(kept, everything)
    move_relationships(source, everything, base)
    for key in take:
        replaced, new, sections = before[slice(*ours[key])], moved[key], breaks[key]
        for e in new:
            replaced[0].addprevious(e)
        for old in replaced:
            old.getparent().remove(old)
        L.move_break(sections, new)
    L.drop_unused(base, (RT.IMAGE, RT.HYPERLINK))


def save(document, path):
    """The same content gives the same file: the dates inside the .docx are fixed."""
    buffer = io.BytesIO()
    document.save(buffer)
    with zipfile.ZipFile(buffer) as written, zipfile.ZipFile(path, "w") as out:
        for item in written.infolist():
            info = zipfile.ZipInfo(item.filename, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            out.writestr(info, written.read(item.filename))


def render(built, updated, pdf, powershell):
    """Runs word.ps1 on a copy of `built` in the Windows temporary directory and writes `updated` and `pdf`. Returns the name and version of Word."""
    def said(*command, hide=None):
        program = os.path.basename(command[0])
        try:
            result = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=900)
        except OSError:
            raise Refused(f"no render: {program} cannot be run")
        except subprocess.TimeoutExpired:
            raise Refused(f"no render: {program} did not answer; a hidden Word may still be running")
        if result.returncode != 0:
            error = result.stderr.strip()
            error = error.replace(hide, "<temp>") if hide else error
            raise Refused(f"no render: {program} exit {result.returncode}: {error[-300:]}")
        return result.stdout.strip()

    shell = (powershell, "-NoProfile", "-NonInteractive")
    temp = said(*shell, "-Command", "[IO.Path]::GetTempPath()")
    with tempfile.TemporaryDirectory(dir=said("wslpath", "-u", temp), prefix="thesis-render-", ignore_cleanup_errors=True) as work:
        shutil.copyfile(built, os.path.join(work, "in.docx"))
        shutil.copyfile(os.path.join(HERE, "word.ps1"), os.path.join(work, "word.ps1"))
        names = {name: said("wslpath", "-w", os.path.join(work, name)) for name in ("word.ps1", "in.docx", "out.docx", "out.pdf")}
        version = said(*shell, "-ExecutionPolicy", "Bypass", "-File", names["word.ps1"], "-Source", names["in.docx"], "-Updated", names["out.docx"],
                       "-Pdf", names["out.pdf"], hide=temp)
        for name, target in (("out.docx", updated), ("out.pdf", pdf)):
            made = os.path.join(work, name)
            if not os.path.isfile(made):
                raise Refused(f"no render: Word made no {name.rsplit('.', 1)[1]}")
            shutil.copyfile(made, target)
    return version.splitlines()[-1] if version else None


def beyond_the_lists(built, updated):
    """What differs between the two documents outside the contents and the lists of figures and tables."""
    def kept(path):
        body = Document(path).element.body
        return {"text": [p.text for p in L.paragraphs(body) if not p.contents],
                "tables": len(list(body.iter(w("tbl")))),
                "pictures": len(list(body.iter(qn("a:blip")))),
                "Mendeley citations": [t.get(w("val")) for t in body.iter(w("tag")) if (t.get(w("val")) or "").startswith("MENDELEY")],
                "section breaks": len(list(body.iter(w("sectPr"))))}
    before, after = kept(built), kept(updated)
    return [what for what in before if before[what] != after[what]]


def counts(document):
    body = document.element.body
    return {"paragraphs": len(list(body.iter(w("p")))), "tables": len(list(body.iter(w("tbl")))), "pictures": len(list(body.iter(qn("a:blip")))),
            "mendeley_citations": sum((t.get(w("val")) or "").startswith("MENDELEY_CITATION") for t in body.iter(w("tag")))}


def tool(office):
    commit, modified = revision(HERE)
    return {"commit": commit, "modified": modified, "python": platform.python_version(),
            "python-docx": docx.__version__, "lxml": lxml.etree.__version__, "office": office}


def revision(directory):
    """(commit, are tracked files modified) of the repository a directory is in, or (None, None)."""
    def said(*command):
        result = subprocess.run(["git", "-C", directory, *command], capture_output=True, text=True, timeout=120)
        return result.stdout.strip() if result.returncode == 0 else None
    changes = said("status", "--porcelain", "--untracked-files=no", ".")
    return said("rev-parse", "HEAD"), None if changes is None else bool(changes)


def texts(document):
    return [L.text_of(p) for p in document.element.body.iter(w("p"))]


def build(base, source, out_dir, take, powershell=None, force=False, text=None, data=(), repos=None, mendeley=None):
    """Returns the manifest. Nothing in `out_dir` changes unless the whole build succeeds."""
    name = os.path.basename(base)
    name = name.replace("v13", "v14") if "v13" in name else os.path.splitext(name)[0] + "-v14.docx"
    target, record = os.path.join(out_dir, name), os.path.join(out_dir, "manifest.json")
    if os.path.realpath(target) in (os.path.realpath(base), os.path.realpath(source)):
        raise Refused("the output would be one of the inputs")
    if mendeley and not text:
        raise Refused("--mendeley needs --text, which has the keys of the references")
    if os.path.exists(target) and not force:
        try:
            with open(record) as f:
                recorded = json.load(f)["output"]["sha256"]
        except (OSError, ValueError, KeyError):
            recorded = None
        if recorded != digest(target):
            raise Refused(f"{name} was edited since it was built, or not built by this tool; move it away or use --force")
    document, other = Document(base), Document(source)
    before_counts, before_texts = counts(document), texts(document)
    of_base = set(document.element.body.iter(w("p")))
    controls = [copy.deepcopy(s) for s in document.element.body.iter(w("sdt")) if any((t.get(w("val")) or "").startswith("MENDELEY_CITATION") for t in s.iter(w("tag")))]
    listed = L.references(L.paragraphs(document.element.body))
    compose(document, other, take)
    written, used, numbered = None, {}, None
    if text:
        changed = L.changed_entries(listed, L.references(L.paragraphs(document.element.body)))
        files, used, tags, keys = chapters.apply(document, text, data, controls, changed, repos)
        L.drop_unused(document, (RT.IMAGE, RT.HYPERLINK))
        listing = os.path.join(text, "acronyms.tsv")
        if os.path.isfile(listing):
            layout.acronyms(document, listing)
        layout.headings(document)
        layout.unfloat(document)
        layout.references_first(document)
        layout.page_numbers(document)
        commit, modified = revision(text)
        written = {"commit": commit, "modified": modified, "files": files, "tags": tags}
    # after the edits, which find paragraphs by the words as the source has them
    typed = numbering.typed_numbers(document, [key for key in take if key != "references"])
    if text or typed:
        numbering.number_fields(document)
    record = None
    if mendeley:
        numbered, record = "mendeley", bibliography.apply(document, text, keys, controls, mendeley)
    elif text:
        numbered = numbering.number_citations(document, of_base)
    os.makedirs(out_dir, exist_ok=True)
    stale = os.path.splitext(target)[0] + ".pdf"
    with tempfile.TemporaryDirectory(dir=out_dir) as stage:
        built = os.path.join(stage, name)
        save(document, built)
        output, office, delivered = {"sha256": digest(built)}, None, document
        if powershell:
            updated = os.path.join(stage, "updated.docx")
            office = render(built, updated, os.path.splitext(built)[0] + ".pdf", powershell)
            changed = beyond_the_lists(built, updated)
            if changed:
                raise Refused(f"Word changed more than the contents and the lists: {', '.join(changed)}")
            os.replace(updated, built)
            output, delivered = {"sha256": digest(built), "sha256_before_word": output["sha256"]}, Document(built)
        with open(os.path.join(stage, "text-diff.txt"), "w") as f:
            difference = difflib.unified_diff(before_texts, texts(document), "base", "output", lineterm="", n=1)
            f.write("\n".join(difference) + "\n")
        manifest = {"base": {"sha256": digest(base)}, "source": {"sha256": digest(source)}, "output": output,
                    "chapters_taken": list(take), "text": written, "data": used, "numbering": numbered, "bibliography": record, "tool": tool(office), "counts": {"base": before_counts, "output": counts(delivered)}}
        with open(os.path.join(stage, "manifest.json"), "w") as f:
            json.dump(manifest, f, indent=2)
            f.write("\n")
        if os.path.exists(stale):
            os.remove(stale)
        for made in os.listdir(stage):
            os.replace(os.path.join(stage, made), os.path.join(out_dir, made))
    return manifest


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", required=True, help="thesis v13; only read")
    parser.add_argument("--source", required=True, help="the document the chapters come from")
    parser.add_argument("--out", required=True, help="directory for the built files")
    parser.add_argument("--take", default="2,3,references", help="chapters to take from the source")
    parser.add_argument("--text", help="directory with chapter-N.md and references.tsv; those chapters are written from it")
    parser.add_argument("--data", action="append", default=[], help="where tables and figures are read from, after --text; may be repeated")
    parser.add_argument("--repo", action="append", default=[], help="NAME=DIR: a git repository whose files ::source lists; may be repeated")
    parser.add_argument("--mendeley", help="a .docx whose Mendeley citations hold the sources; the citations of the whole thesis become Mendeley citations")
    parser.add_argument("--pdf", action="store_true", help="make the contents and lists again in Microsoft Word and export a PDF")
    parser.add_argument("--powershell", default="powershell.exe", help="the PowerShell of the Windows host that has Word")
    parser.add_argument("--force", action="store_true", help="overwrite an output that was edited")
    args = parser.parse_args(argv)
    if not all("=" in r for r in args.repo):
        parser.error("--repo is NAME=DIR")
    try:
        manifest = build(args.base, args.source, args.out, tuple(args.take.split(",")), args.powershell if args.pdf else None, args.force, args.text, args.data,
                         dict(r.split("=", 1) for r in args.repo), args.mendeley)
    except Refused as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 1
    print(json.dumps(manifest["counts"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
