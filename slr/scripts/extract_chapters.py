#!/usr/bin/env python3
"""Extract Chapters 2 and 3 and the reference list from the thesis .docx (v14-SLR) into a smaller reference document.

    python3 extract_chapters.py SOURCE.docx OUTPUT.docx

Keeps, in this order: the title paragraph of Chapter 1 (so that the automatic heading numbers of Chapters 2 and 3 stay 2 and 3),
Chapters 2 and 3, and the reference list. Needs python-docx.
"""
import sys
import copy
from docx import Document
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

src, out = sys.argv[1], sys.argv[2]
doc = Document(src)
body = doc.element.body
ps = doc.paragraphs


def idx(pred, start=0):
    return next(i for i in range(start, len(ps)) if pred(ps[i]))


i_ch1 = idx(lambda p: p.text.strip() == 'CHAPTER 1' and p.style.name == '05_CAPÍTULO')
i_ch1_title = idx(lambda p: p.style.name == '06_TITULO_CAPITULO', i_ch1)
i_ch2 = idx(lambda p: p.text.strip() == 'CHAPTER 2' and p.style.name == '05_CAPÍTULO', i_ch1)
i_ch4 = idx(lambda p: p.text.strip() == 'Chapter 4' and p.style.name == '05_CAPÍTULO', i_ch2)
i_ref = idx(lambda p: p.text.strip() == 'References:' and p.style.name == '06_TITULO_CAPITULO', i_ch4)
last_ref = max(i for i, p in enumerate(ps) if p.text.startswith('[') and i > i_ref and p.text[1:3].rstrip(']').isdigit())
keep_ranges = [(i_ch1, i_ch1_title), (i_ch2, i_ch4 - 1), (i_ref, last_ref)]
keep = set()
for a, b in keep_ranges:
    els = list(body)
    ea, eb = els.index(ps[a]._p), els.index(ps[b]._p)
    keep.update(id(e) for e in els[ea:eb + 1])
for e in list(body):
    if e.tag == qn('w:sectPr'):
        continue
    if id(e) not in keep:
        body.remove(e)

# note after the title of Chapter 1
title = ps[i_ch1_title]._p
note = copy.deepcopy(ps[i_ch2 + 3]._p) if False else OxmlElement('w:p')
r = OxmlElement('w:r'); t = OxmlElement('w:t')
t.text = ('Reference extract of the thesis "122279-Marcel-Martins-MSc-2025-v14-SLR": Chapters 2 and 3 and the reference list only. '
          'The other chapters are those of v13 and are not part of this document. Open in Word and press Ctrl+A, F9 to update the fields.')
t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve'); r.append(t); note.append(r)
title.addnext(note)
# drop section breaks of the removed parts that point to missing content is not needed: parts are kept in the package
# drop the pictures of the removed chapters (parts that are no longer referenced are not written)
xml = doc.element.xml
for rid, rel in list(doc.part.rels.items()):
    if rel.reltype.endswith('/image') and ('"%s"' % rid) not in xml:
        doc.part.drop_rel(rid)
doc.save(out)
print('saved', out)
