#!/usr/bin/env python3
"""Acceptance checks of spec 018 (Chapter 2 rewrite). Standard library only.

    python3 check_chapter2.py [--docx PATH] [--claims PATH] [--refs PATH] [--self-test]

Reads the thesis .docx (zip + XML), takes the paragraphs between the heading "CHAPTER 2" and the
heading "Chapter 3", and checks citations, references, captions, bookmarks and the link between the
numbers in the text and the claims map. Exit status 0 only if every check passes.
"""
import argparse
import csv
import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
HERE = os.path.dirname(os.path.abspath(__file__))
EVID = os.path.join(HERE, '..', 'evidence')
BASELINE = {'SEQ Figure': 59, 'SEQ Table': 12}   # 61 figures in v13, minus Figures 5-7 (removed), plus Figure 5 of Chapter 2
NEW_REFS = list(range(31, 58)) + [11, 12, 13]      # references added by this spec ([11]-[13] take the places of the removed practitioner sources)
REMOVED = ['Chittibala', 'Mukaj', 'UFCG', 'Campina Grande', 'Airflow']
CAPTIONS = ['Table 1a', 'Table 1b', 'Table 1c', 'Table 1d', 'Table 1e', 'Figure 5']
# numbers that carry a claim: when one appears in Chapter 2 it must appear in a claim of the map
KEY_NUMBERS = ['8.9', '47.5', '14.2%', '214', '1.7', '306', '31%', '98%', '76%', '94%', '0.5 to 0.8', '520 MB', '120 MB',
               '17.6', '92.3', '41.2', '2.3 minutes', '4.83', '0.171', '125 s', '260 s', '15 ms', '180 s', '45 to 25',
               '204', '70 s', '30 s', '8 GB', '58%', '81%', '600 drift', '2.5 hours', '15 to 2']


def load_docx(path):
    with zipfile.ZipFile(path) as z:
        return ET.fromstring(z.read('word/document.xml'))


def para_text(p):
    return ''.join(t.text or '' for t in p.iter(W + 't'))


def chapter2(root):
    body = root.find(W + 'body')
    paras = [e for e in body if e.tag == W + 'p']
    texts = [para_text(p) for p in paras]
    i0 = next(i for i, t in enumerate(texts) if t.strip() == 'CHAPTER 2')
    i1 = next(i for i, t in enumerate(texts) if t.strip() == 'Chapter 3' and i > i0)
    elems = list(body)
    a = elems.index(paras[i0]); b = elems.index(paras[i1])
    sel = elems[a:b]
    text = '\n'.join(para_text(e) for e in sel if e.tag == W + 'p')
    for e in sel:
        if e.tag == W + 'tbl':
            text += '\n' + '\n'.join(para_text(p) for p in e.iter(W + 'p'))
    anchors = [h.get(W + 'anchor') for e in sel for h in e.iter(W + 'hyperlink')]
    return text, anchors


def references(root):
    refs = {}
    for p in root.iter(W + 'p'):
        t = para_text(p)
        m = re.match(r'\[(\d+)\]', t)
        if m and any(b.get(W + 'name') == '_ref_' + m.group(1) for b in p.iter(W + 'bookmarkStart')):
            refs[int(m.group(1))] = t
    return refs


def checks(text, anchors, refs, root_xml_text, claims, refmap, seq, bookmark_names, seqnums=None):
    res = []
    def add(name, ok, detail=''):
        res.append((name, ok, detail))
    cited = {int(n) for n in re.findall(r'\[(\d+)\]', text)}
    # C1 every citation resolves to a reference entry
    missing = sorted(n for n in cited if n not in refs)
    add('C1 every citation in Chapter 2 resolves to a reference entry', not missing, 'missing: %s' % missing)
    # C2 every new reference is cited in Chapter 2
    # [11] and [12] (Kitchenham and Charters; Page et al.) are cited by the SLR method in Chapter 3, so they are looked up in the whole document
    uncited = sorted(n for n in NEW_REFS if n not in cited and not (n in (11, 12) and '[%d]' % n in root_xml_text))
    add('C2 every new reference ([13], [31]-[57] in Chapter 2; [11], [12] in the document) is cited', not uncited, 'uncited: %s' % uncited)
    # C3 hyperlinks point to existing bookmarks
    bad = sorted({a for a in anchors if a not in bookmark_names})
    add('C3 every citation link in Chapter 2 points to an existing bookmark', not bad, 'dangling: %s' % bad)
    # C4 claims map complete
    bad = [r['claim_id'] for r in claims if not r['page'].strip() or r['verified'] not in ('auto', 'manual-image', 'web')]
    add('C4 every claim of the map has a page and a verification mode', not bad and len(claims) > 0, 'incomplete: %s' % bad)
    # C5 numbers of the text are in the map
    ctext = ' '.join(r['claim'] for r in claims)
    gaps = [n for n in KEY_NUMBERS if n in text and n not in ctext]
    add('C5 every key number in Chapter 2 appears in a claim of the map', not gaps, 'not in map: %s' % gaps)
    # C6 captions present once
    bad = [c for c in CAPTIONS if text.count(c + ' - ') != 1]
    add('C6 captions Table 1a-1e and Figure 5 appear exactly once', not bad, 'wrong count: %s' % bad)
    # C7 SEQ fields unchanged
    bad = {k: (seq.get(k, 0), v) for k, v in BASELINE.items() if seq.get(k, 0) != v}
    add('C7 SEQ Figure / SEQ Table counts equal the baseline (no renumbering)', not bad, 'found,expected: %s' % bad)
    # C8 no duplicate bookmark names
    dup = sorted({n for n in bookmark_names if bookmark_names.count(n) > 1}) if isinstance(bookmark_names, list) else []
    add('C8 no duplicate bookmark names', not dup, 'duplicates: %s' % dup)
    # C9 the 25 studies are mapped to references and each reference exists
    bad = [r['study'] for r in refmap if int(r['ref']) not in refs]
    add('C9 every study of the reference map has its reference entry', not bad and len(refmap) == 25, 'without entry: %s' % bad)
    # C10 the practitioner sources are gone from the whole document
    left = [w for w in REMOVED if w in root_xml_text]
    add('C10 the removed practitioner sources (Chittibala, UFCG, Mukaj, Airflow case) appear nowhere in the document', not left, 'found: %s' % left)
    # C11 SEQ figure numbers are consecutive
    ok = seqnums == list(range(1, len(seqnums) + 1)) if seqnums else False
    add('C11 the cached numbers of the SEQ Figure fields run 1..n without gap', ok, 'first break: %s' % next((i + 1 for i, v in enumerate(seqnums or []) if v != i + 1), 'no fields'))
    # C12 plain-text mentions of a figure point to an existing figure
    n = len(seqnums or [])
    mentions = sorted({int(m) for m in re.findall(r'Figures? (\d+)(?![\d.]|\.\d)', root_xml_text)})
    bad = [m for m in mentions if m > n]
    add('C12 every plain-text mention of Figure N has N <= number of figures', not bad and n > 0, 'beyond the last figure: %s' % bad)
    return res


def gather(docx, claims_path, refs_path, extra_text=''):
    root = load_docx(docx)
    text, anchors = chapter2(root)
    text += extra_text
    refs = references(root)
    xml_text = ''.join(root.itertext())
    seq = {k: len(re.findall(k, ET.tostring(root, encoding='unicode'))) for k in BASELINE}
    names = [b.get(W + 'name') for b in root.iter(W + 'bookmarkStart')]
    with open(claims_path, newline='', encoding='utf-8') as f:
        claims = list(csv.DictReader(f))
    with open(refs_path, newline='', encoding='utf-8') as f:
        refmap = list(csv.DictReader(f))
    raw = ET.tostring(root, encoding='unicode')
    seqnums = [int(x) for x in re.findall(r'SEQ Figure[^<]*</ns0:instrText>.*?<ns0:t[^>]*>(\d+)</ns0:t>', raw, re.S)] or [int(x) for x in re.findall(r'SEQ Figure[^<]*</w:instrText>.*?<w:t[^>]*>(\d+)</w:t>', raw, re.S)]
    return text, anchors, refs, xml_text, claims, refmap, seq, names, seqnums


def run(args, self_test=False):
    text, anchors, refs, xml_text, claims, refmap, seq, names, seqnums = gather(args.docx, args.claims, args.refs)
    base = checks(text, anchors, refs, xml_text, claims, refmap, seq, names, seqnums)
    if not self_test:
        return base
    # deliberate defects: each must make exactly the intended check fail
    defects = [
        ('C1', dict(text=text + ' [99]')),
        ('C2', dict(text=re.sub(r'\[57\]', '', text))),
        ('C3', dict(anchors=anchors + ['_ref_999'])),
        ('C4', dict(claims=claims + [{'claim_id': 'QX', 'claim': 'x', 'page': '', 'verified': 'auto'}])),
        ('C5', dict(text=text + ' 99.9 s'), ),
        ('C6', dict(text=text + ' Table 1a - copy')),
        ('C7', dict(seq={'SEQ Figure': 60, 'SEQ Table': 12})),
        ('C10', dict(root_xml_text=xml_text + ' Chittibala')),
        ('C11', dict(seqnums=seqnums[:10] + [99] + seqnums[11:])),
        ('C12', dict(root_xml_text=xml_text + ' see Figure 77')),
        ('C8', dict(names=names + [names[0]])),
        ('C9', dict(refmap=refmap[:-1])),
    ]
    out = []
    for cid, over in defects:
        kw = dict(text=text, anchors=anchors, refs=refs, root_xml_text=xml_text, claims=claims, refmap=refmap, seq=seq, bookmark_names=names, seqnums=seqnums)
        kw.update({('bookmark_names' if k == 'names' else k): v for k, v in over.items()})
        if cid == 'C5':
            kw['claims'] = [dict(r, claim=r['claim'].replace('8.9', 'X')) for r in claims]
            kw['text'] = text
        r = checks(**kw)
        failed = [n.split()[0] for n, ok, _ in r if not ok]
        out.append((cid, failed == [cid], 'failed: %s' % failed))
    return base, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--docx', default=os.path.expanduser('~/Downloads/122279-Marcel-Martins-MSc-2025-v14-SLR.docx'))
    ap.add_argument('--claims', default=os.path.join(EVID, 'claims-map.csv'))
    ap.add_argument('--refs', default=os.path.join(EVID, 'reference-map.csv'))
    ap.add_argument('--self-test', action='store_true')
    args = ap.parse_args()
    if args.self_test:
        base, defects = run(args, True)
    else:
        base, defects = run(args), []
    bad = 0
    for name, ok, detail in base:
        print('%s  %s%s' % ('PASS' if ok else 'FAIL', name, '' if ok else '  -> ' + detail))
        bad += 0 if ok else 1
    for cid, ok, detail in defects:
        print('%s  deliberate defect of %s is caught only by %s (%s)' % ('PASS' if ok else 'FAIL', cid, cid, detail))
        bad += 0 if ok else 1
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
