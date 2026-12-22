# Post-processing of the thesis copy, executed from gen_doc.py after ch2.py and before doc.save.
# 1. the practitioner sources [11], [12], [13] are gone: their citations outside Chapter 2 are replaced by the studies of the SLR
# 2. Figures 5, 6 and 7 (practitioner reports) are deleted and Figure 5 is now the figure of Chapter 2:
#    figure numbers of the later figures move by -2 (cached SEQ results and plain-text references)
W_NS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
root = doc.element.body
all_p = list(root.iter(qn('w:p')))


def ptext(p):
    return ''.join(t.text or '' for t in p.iter(qn('w:t')))


# ------------------------------------------------------------------ 1. citations
def link(num):
    h = OxmlElement('w:hyperlink'); h.set(qn('w:history'), '1'); h.set(qn('w:anchor'), '_ref_%d' % num)
    r = OxmlElement('w:r'); rp = OxmlElement('w:rPr'); rs = OxmlElement('w:rStyle'); rs.set(qn('w:val'), 'Hyperlink'); rp.append(rs)
    lg = OxmlElement('w:lang'); lg.set(qn('w:val'), 'en-GB'); rp.append(lg); r.append(rp)
    t = OxmlElement('w:t'); t.text = '[%d]' % num; r.append(t); h.append(r)
    return h


def txt_run(text, tpl_rpr=None):
    r = OxmlElement('w:r')
    if tpl_rpr is not None:
        r.append(copy.deepcopy(tpl_rpr))
    t = OxmlElement('w:t'); t.set(qn('xml:space'), 'preserve'); t.text = text; r.append(t)
    return r


def cites(*nums):
    out = []
    for k, n in enumerate(nums):
        if k:
            out.append(txt_run(', '))
        out.append(link(n))
    return out


def swap_link(par, old_anchor, nums):
    hs = [h for h in par.iter(qn('w:hyperlink')) if h.get(qn('w:anchor')) == old_anchor]
    assert len(hs) == 1, (old_anchor, len(hs))
    h = hs[0]
    for el in cites(*nums):
        h.addprevious(el)
    h.getparent().remove(h)


def rewrite(par, parts):
    """Replace the content of a paragraph (keeps pPr and the run properties of its first run)."""
    rpr = None
    for r in par.iter(qn('w:r')):
        rpr = r.find(qn('w:rPr'))
        if rpr is not None and rpr.find(qn('w:rStyle')) is None:
            break
    for ch in list(par):
        if ch.tag != qn('w:pPr'):
            par.remove(ch)
    for part in parts:
        if isinstance(part, str):
            par.append(txt_run(part, rpr))
        else:
            for el in cites(*part):
                par.append(el)


def ptext_h(p):
    return ''.join((t.text or '') if t.tag == qn('w:t') else '-' for t in p.iter() if t.tag in (qn('w:t'), qn('w:noBreakHyphen')))


def find_p(prefix):
    hits = [p for p in all_p if ptext_h(p).startswith(prefix)]
    assert len(hits) == 1, (prefix, len(hits))
    return hits[0]


p = find_p('Security and Access Boundary Analysis')
swap_link(p, '_ref_11', (49, 51))
p = find_p('Push-based GitOps required multistep configuration updates')
swap_link(p, '_ref_12', (43, 52))
rewrite(find_p('These findings align with existing literature demonstrating that pull-based'), [
    'These findings are consistent with the literature, in which the security advantage of pull-based GitOps is argued from its design, with no cluster credentials outside the cluster and the Git history as the audit trail, rather than measured ',
    (39, 49, 51), '.'])
rewrite(find_p('ArgoCD significantly reduces these concerns'), [
    'ArgoCD significantly reduces these concerns by internalizing credential management. Since its controllers operate within the Kubernetes cluster, no external agent requires cluster-level permissions, thereby enforcing a strict least-privilege model ',
    (3,), '. The entire deployment history is maintained in Git, providing a transparent and immutable audit trail. These findings are consistent with the argument in the literature that pull-based GitOps enhances security by eliminating the need for external actors to manipulate runtime environments directly ',
    (39, 49), '.'])
rewrite(find_p('The findings of this dissertation align closely with existing empirical studies'), [
    'The findings of this dissertation align closely with existing empirical studies on GitOps and ArgoCD. Prior research reports faster and less error-prone rollouts, shorter recovery times and more consistent environments when GitOps practices are adopted ',
    (34, 51, 52),
    '. This study extends the existing body of knowledge by providing a controlled, side-by-side evaluation using identical Kubernetes clusters, an approach that the reviewed studies rarely document: only one of them measures a push-based pipeline against ArgoCD, and only in one domain ',
    (52,), '.'])

# ------------------------------------------------------------------ 2. list-of-figures entries of the deleted figures
removed = 0
for par in list(all_p):
    if ptext(par).startswith(('Figure 5 - The introduction', 'Figure 6 - ArgoCD Integration', 'Figure 7 - Visualization of Airflow')):
        par.getparent().remove(par); removed += 1
print('list-of-figures entries removed:', removed)

# ------------------------------------------------------------------ 3. figure renumbering
all_p = [p for p in root.iter(qn('w:p'))]
MINE = 'Reported results of the two case studies'
FIELD = re.compile(r'SEQ\s+Figure')


def seq_results(par):
    """cached-result w:t elements of the SEQ Figure fields of a paragraph"""
    out, stack = [], []
    for fs in par.iter(qn('w:fldSimple')):
        if FIELD.search(fs.get(qn('w:instr')) or ''):
            out.append(list(fs.iter(qn('w:t'))))
    for r in par.iter(qn('w:r')):
        fc = r.find(qn('w:fldChar'))
        it = r.find(qn('w:instrText'))
        if fc is not None:
            kind = fc.get(qn('w:fldCharType'))
            if kind == 'begin':
                stack.append({'instr': '', 'sep': False, 'ts': []})
            elif kind == 'separate' and stack:
                stack[-1]['sep'] = True
            elif kind == 'end' and stack:
                f = stack.pop()
                if FIELD.search(f['instr']):
                    out.append(f['ts'])
        elif it is not None and stack:
            stack[-1]['instr'] += it.text or ''
        elif stack and stack[-1]['sep']:
            stack[-1]['ts'].extend(r.findall(qn('w:t')))
    return out


mapping, pos = {}, 0
for par in all_p:
    for res in seq_results(par):
        pos += 1
        if MINE in ptext(par):
            continue
        old = int(''.join(t.text for t in res))
        mapping[old] = pos
print('figure fields:', pos, '| old->new examples:', {k: mapping[k] for k in sorted(mapping)[:8]})
assert pos == 59, pos
assert all(mapping[k] == k for k in (1, 2, 3, 4)) and mapping[8] == 6 and mapping[61] == 59
gone = {5, 6, 7}
assert not (gone & set(mapping)), gone & set(mapping)

NUM = r'\d+(?![\d]|\.\d)'
SEQL = re.compile(r'(Figures?\s+)(' + NUM + r'(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s+to\s+|\s*[–-]\s*)(?:Figures?\s+)?' + NUM + r')*)')
issues = []
changed = 0
for par in all_p:
    if MINE in ptext(par):
        continue
    ts = [t for t in par.iter(qn('w:t'))]
    if not ts:
        continue
    full, spans = '', []
    for t in ts:
        spans.append((len(full), len(full) + len(t.text or ''), t))
        full += t.text or ''
    edits = []
    for m in SEQL.finditer(full):
        for nm in re.finditer(NUM, m.group(2)):
            s = m.start(2) + nm.start(); e = m.start(2) + nm.end()
            n = int(nm.group())
            if n in mapping:
                new = mapping[n]
            else:
                issues.append((n, full[max(0, s - 40):e + 30]))
                continue
            if new != n:
                edits.append((s, e, str(new)))
    for s, e, new in sorted(edits, reverse=True):
        first = True
        for a, b, t in spans:
            lo, hi = max(a, s), min(b, e)
            if lo >= hi:
                continue
            tx = t.text
            if first:
                t.text = tx[:lo - a] + new + tx[hi - a:]
                t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
                first = False
            else:
                t.text = tx[:lo - a] + tx[hi - a:]
        changed += 1
print('figure references renumbered:', changed, '| not in mapping:', issues[:10])
assert not issues, issues

for t in root.iter(qn('w:t')):
    if t.text and '§' in t.text:
        t.text = t.text.replace('§5§', '5')
assert '§' not in ''.join(t.text or '' for t in root.iter(qn('w:t')))

# ------------------------------------------------------------------ 3b. cached table-of-contents entries of Chapter 2 (Word rebuilds them with F9)
def toc_p(anchor):
    hs = [h for h in root.iter(qn('w:hyperlink')) if h.get(qn('w:anchor')) == anchor and h.getparent().tag == qn('w:p')]
    assert len(hs) == 1, (anchor, len(hs))
    return hs[0].getparent()


def toc_set(par, number, title):
    ts = list(par.iter(qn('w:t')))
    ts[0].text = number
    ts[1].text = title


toc_set(toc_p('_Toc227593310'), '2.2.1.', 'Case Study: GitOps Adoption with ArgoCD in a Georgian Company')
toc_set(toc_p('_Toc227593311'), '2.2.2.', 'Case Study: Benchmarking ArgoCD, FluxCD and ConfigSync')
toc_set(toc_p('_Toc227593312'), '2.2.3.', 'Evidence on Speed, Reliability, Drift, Effort and Security from Other Studies')
fut, cmp_ = toc_p('_Toc227593313'), toc_p('_Toc227593314')
fut.addprevious(cmp_)
toc_set(cmp_, '2.3.', 'Comparative Overview of GitOps Tooling')
toc_set(fut, '2.4.', 'Research Gaps and Opportunities')

# ------------------------------------------------------------------ 4. leftovers of the removed sources
left = []
for h in root.iter(qn('w:hyperlink')):
    a = h.get(qn('w:anchor'))
    if a in ('_ref_11', '_ref_12', '_ref_13'):
        par = h.getparent()
        while par is not None and par.tag != qn('w:p'):
            par = par.getparent()
        left.append((a, ptext(par)[:60]))
print('links to _ref_11/12/13:', left)
