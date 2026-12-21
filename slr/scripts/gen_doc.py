import json, copy, re, collections
from docx import Document
from docx.shared import Cm, Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

SRC = '/home/triplom/Downloads/122279-Marcel-Martins-MSc-2025-v13.docx'
OUT = '/home/triplom/Downloads/122279-Marcel-Martins-MSc-2025-v14-SLR.docx'
DATE = '21.12.2026'
DATE_LONG = '21 December 2026'

M = json.load(open('screened.json'))
F = json.load(open('funnel.json'))
S = json.load(open('strings.json'))
ieee = {x[2]: x[5] for x in json.load(open('ieee_log.json'))}
scop = json.load(open('scopus_counts.json'))
wos = {k: v[1] for k, v in json.load(open('wos_log.json')).items()}
raw = json.load(open('all_records.json'))
SUPP = json.load(open('supp.json'))
SI = json.load(open('supp_included.json'))
QUAL = json.load(open('quality.json'))
sc = collections.Counter(o['stage'] for o in SUPP)
n_total = sum(1 for d in M if d['stage'] == 'included') + len(SI)

alive = [d for d in M if d['stage'] != 'duplicate']
inc = [d for d in alive if d['stage'] == 'included']
A = [d for d in inc if d['tier'] == 'A']
Bt = [d for d in inc if d['tier'] == 'B']
n_ident = len(raw); n_uniq = len(alive); n_dup = n_ident - n_uniq
n_type = sum(1 for d in alive if d['stage'] == 'excluded_type')
n_ec1 = sum(1 for d in alive if d['stage'] == 'excluded_EC1')
n_assess = n_uniq - n_type
themes = collections.Counter(t for d in inc for t in d['themes'])
tools = collections.Counter(d['tool'] for d in inc)
n_inc = len(inc)
pct = lambda k, n=n_inc: round(100 * k / n)
grey = [d for d in alive if d['stage'] == 'excluded_type' and d['m_title']]
pool = [d for d in alive if d.get('pool')]
n_pool = len(pool)
n_ec6 = sum(1 for d in alive if d['stage'] == 'excluded_EC6')
dimc = collections.Counter(t for d in inc for t in d['dims'])
poolth = collections.Counter(t for d in pool for t in d['themes'])
recent_pool = sum(1 for d in pool if d['year'] >= 2025)
y2021_pool = sum(1 for d in pool if d['year'] == 2021)
recent = sum(1 for d in inc if d['year'] >= 2025)

doc = Document(SRC)
ps = doc.paragraphs
body = doc.element.body


def find(prefix, start=0, style=None):
    for i in range(start, len(ps)):
        if ps[i].text.strip().startswith(prefix) and (style is None or ps[i].style.name == style):
            return i
    raise KeyError(prefix)


i_start = find('The process was conducted based on the Research Questions')
i_keep = find('This structured approach enables the review')
i_end = find('Chapter 4', i_start, '05_CAPÍTULO')
i_kw = find('Keywords', i_start, '08_SUBSECÇÃO')
pic_idx = [i for i in range(i_start, i_end) if 'graphic' in ps[i]._p.xml and ps[i].style.name == 'List Paragraph'][0]

T = {
    'body': copy.deepcopy(ps[i_start]._p),
    'body240': copy.deepcopy(ps[find('To ensure comprehensive coverage')]._p),
    'h': copy.deepcopy(ps[i_kw]._p),
    'h4': copy.deepcopy(ps[find('Patterns:', i_start, 'Heading 4')]._p),
    'lab': copy.deepcopy(ps[find('Primary Keywords:')]._p),
    'item_it': copy.deepcopy(ps[find('GitOps, ArgoCD')]._p),
    'bul': copy.deepcopy(ps[find('Google Scholar (https')]._p),
    'bul_in': copy.deepcopy(ps[find('Language: Papers must')]._p),
    'bul_syn': copy.deepcopy(ps[find('Recurring themes include')]._p),
    'concl': copy.deepcopy(ps[find('The systematic literature review provides')]._p),
    'cap_fig': copy.deepcopy(ps[find('Figure 10 - SLR', i_start, 'Caption')]._p),
    'cap_tab': copy.deepcopy(ps[find('Table 2 - SLR', i_start, 'Caption')]._p),
    'pic': copy.deepcopy(ps[pic_idx]._p),
}

# remove the old section content (keep "This structured approach ..." paragraph)
els = list(body)
a = els.index(ps[i_start]._p); b = els.index(ps[i_end]._p)
keep_el = ps[i_keep]._p
for e in els[a:b]:
    if e is not keep_el:
        body.remove(e)
end_p = ps[i_end]._p


def clear_runs(p):
    for ch in list(p):
        if ch.tag != qn('w:pPr'):
            p.remove(ch)


def add_run(p, text, b=False, i=False, hl=False):
    r = OxmlElement('w:r')
    rpr = OxmlElement('w:rPr')
    if b:
        rpr.append(OxmlElement('w:b'))
    if i:
        rpr.append(OxmlElement('w:i'))
    if hl:
        h = OxmlElement('w:highlight'); h.set(qn('w:val'), 'yellow'); rpr.append(h)
    if len(rpr):
        r.append(rpr)
    t = OxmlElement('w:t'); t.text = text; t.set(qn('xml:space'), 'preserve'); r.append(t)
    p.append(r)


def ref_link(num):
    h = OxmlElement('w:hyperlink'); h.set(qn('w:history'), '1'); h.set(qn('w:anchor'), '_ref_%d' % num)
    r = OxmlElement('w:r'); rp = OxmlElement('w:rPr'); rs = OxmlElement('w:rStyle'); rs.set(qn('w:val'), 'Hyperlink'); rp.append(rs); r.append(rp)
    t = OxmlElement('w:t'); t.text = '[%d]' % num; r.append(t); h.append(r)
    return h


def para(tpl, parts, italic=False):
    p = copy.deepcopy(T[tpl])
    clear_runs(p)
    if isinstance(parts, str):
        parts = [(parts, {})]
    for text, fmt in parts:
        fmt = dict(fmt)
        if 'ref' in fmt:
            p.append(ref_link(fmt['ref']))
            continue
        if italic:
            fmt.setdefault('i', True)
        add_run(p, text, **fmt)
    end_p.addprevious(p)
    return p


def insert(el):
    end_p.addprevious(el)


def bullets(tpl, items):
    for it in items:
        para(tpl, it)


_bm = [9000]


def caption(kind, number_text, text, seq=False, bookmark=None):
    p = copy.deepcopy(T[kind])
    clear_runs(p)
    label = 'Figure ' if kind == 'cap_fig' else 'Table '

    def r(txt=None, fld=None, instr=None):
        rr = OxmlElement('w:r'); rp = OxmlElement('w:rPr'); c = OxmlElement('w:color'); c.set(qn('w:val'), 'auto'); rp.append(c); rr.append(rp)
        if fld:
            fc = OxmlElement('w:fldChar'); fc.set(qn('w:fldCharType'), fld); rr.append(fc)
        elif instr:
            it = OxmlElement('w:instrText'); it.set(qn('xml:space'), 'preserve'); it.text = instr; rr.append(it)
        else:
            t = OxmlElement('w:t'); t.set(qn('xml:space'), 'preserve'); t.text = txt; rr.append(t)
        p.append(rr)
    if bookmark:
        bs = OxmlElement('w:bookmarkStart'); _bm[0] += 1
        bs.set(qn('w:id'), str(_bm[0])); bs.set(qn('w:name'), bookmark); p.append(bs)
    r(label)
    if seq:
        r(fld='begin'); r(instr=' SEQ %s \\* ARABIC ' % ('Figure' if kind == 'cap_fig' else 'Table')); r(fld='separate'); r(number_text); r(fld='end')
    else:
        r(number_text)
    r(' - ' + text)
    if bookmark:
        be = OxmlElement('w:bookmarkEnd'); be.set(qn('w:id'), str(_bm[0])); p.append(be)
    insert(p)
    return p


def picture(path, width_cm=15.0):
    p = copy.deepcopy(T['pic'])
    clear_runs(p)
    ppr = p.find(qn('w:pPr'))
    for old in ppr.findall(qn('w:jc')):
        ppr.remove(old)
    jc = OxmlElement('w:jc'); jc.set(qn('w:val'), 'center')
    rpr = ppr.find(qn('w:rPr'))
    if rpr is not None:
        rpr.addprevious(jc)
    else:
        ppr.append(jc)
    insert(p)
    Paragraph(p, doc._body).add_run().add_picture(path, width=Cm(width_cm))
    return p


def set_cell(cell, text, bold=False, sz=8.5, align='left', hl=False):
    cell.text = ''
    p = cell.paragraphs[0]
    pf = p.paragraph_format
    pf.space_before = Pt(2); pf.space_after = Pt(2); pf.line_spacing = 1.0
    p.alignment = {'left': WD_ALIGN_PARAGRAPH.LEFT, 'center': WD_ALIGN_PARAGRAPH.CENTER}[align]
    r = p.add_run(text)
    r.font.size = Pt(sz)
    if bold:
        r.bold = True
    if hl:
        rpr = r._r.get_or_add_rPr(); h = OxmlElement('w:highlight'); h.set(qn('w:val'), 'yellow'); rpr.append(h)


def table(header, rows, widths_cm, aligns=None, sz=8.5, first_col=False, mono_cols=(), hl_cells=(), bold_last=False):
    t = doc.add_table(rows=1 + len(rows), cols=len(header))
    t.style = doc.styles['Grid Table 5 Dark Accent 1']
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    look = t._tbl.tblPr.find(qn('w:tblLook'))
    for k, v in (('firstRow', '1'), ('lastRow', '0'), ('firstColumn', '1' if first_col else '0'), ('lastColumn', '0'), ('noHBand', '0'), ('noVBand', '1')):
        look.set(qn('w:' + k), v)
    look.set(qn('w:val'), '04A0' if first_col else '0420')
    aligns = aligns or ['left'] * len(header)
    for j, h in enumerate(header):
        set_cell(t.rows[0].cells[j], h, bold=True, sz=sz, align='center' if aligns[j] != 'left' else 'left')
    for i, row in enumerate(rows, 1):
        for j, v in enumerate(row):
            c = t.rows[i].cells[j]
            set_cell(c, str(v), sz=sz, align=aligns[j], hl=((i - 1, j) in hl_cells), bold=(bold_last and i == len(rows)))
            if j in mono_cols:
                for r in c.paragraphs[0].runs:
                    r.font.name = 'Consolas'
    for row in t.rows:
        for j, w in enumerate(widths_cm):
            row.cells[j].width = Cm(w)
        row._tr.get_or_add_trPr().append(OxmlElement('w:cantSplit'))
    t.rows[0]._tr.get_or_add_trPr().append(OxmlElement('w:tblHeader'))
    for gc, w in zip(t._tbl.tblGrid.findall(qn('w:gridCol')), widths_cm):
        gc.set(qn('w:w'), str(int(w * 567)))
    tw = t._tbl.tblPr.find(qn('w:tblW'))
    tw.set(qn('w:w'), str(int(sum(widths_cm) * 567))); tw.set(qn('w:type'), 'dxa')
    insert(t._tbl)
    return t


I = lambda t: (t, {'i': True})
Bd = lambda t: (t, {'b': True})
HL = lambda t: (t, {'hl': True})

# =============================== CONTENT ===============================
para('body', [
    ('The process was conducted based on the Research Questions previously defined in Chapter 1, with a focus on English and Portuguese literature to ensure a diverse yet relevant selection of studies. The review was re-run on %s to obtain an up-to-date view of the field. It follows the guidelines for systematic reviews in software engineering ' % DATE_LONG, {}),
    ('[11]', {'ref': 11}),
    (' and the study flow is reported according to the PRISMA 2020 statement ', {}), ('[12]', {'ref': 12}),
    ('. A single date range was adopted for every database, namely publications from 1 January 2019 to 31 December 2026, in order to reflect the recent advancements and trends in GitOps and cloud-native computing. To ensure precision, nine fully parenthesised search strings were formulated (seven in English and two in Portuguese), using Boolean operators with GitOps and Argo CD as central themes and one variant for each research theme: DevOps and continuous deployment, pull-based and push-based delivery, configuration drift, security, scalability and OpenGitOps.', {})])
end_p.addprevious(keep_el)

para('h', 'Keywords')
para('body240', 'To ensure comprehensive coverage of relevant studies in both English and Portuguese, the keywords include specific terms related to GitOps, Argo CD, Kubernetes, and automation. The Portuguese translations are tailored to capture studies written in Portuguese.')
para('lab', 'Primary Keywords:')
para('item_it', 'GitOps, Argo CD / ArgoCD, Flux CD, OpenGitOps')
para('lab', 'Secondary Keywords:')
para('item_it', 'Kubernetes, cloud-native, container orchestration, DevOps, continuous deployment, continuous delivery, CI/CD, pull-based, push-based, configuration drift, self-healing, reconciliation, security, supply chain, scalability, multi-cluster, performance, latency')
para('lab', 'Portuguese Keywords:')
para('item_it', 'entrega contínua, implantação contínua, automação, infraestrutura como código, deriva de configuração, implantação baseada em pull')

para('h', 'Search Strings')
para('body240', [('The search strings combine the keywords using Boolean operators and are fully parenthesised, so that the precedence of ', {}), I('AND'), (' and ', {}), I('OR'), (' is explicit and identical in every database. The formulation used in the previous iteration ("DevOps" OR "GitOps" AND "ArgoCD" AND "Kubernetes") was ambiguous, because ', {}), I('AND'), (' binds more strongly than ', {}), I('OR'), ('; it was therefore replaced by the strings listed in Table 2. The core string (S1) is:', {})])
para('bul', 'S1: ("GitOps" OR "Argo CD" OR "ArgoCD" OR "Argo-CD" OR "Flux CD" OR "FluxCD" OR "OpenGitOps") AND ("Kubernetes" OR "cloud-native" OR "cloud native" OR "container orchestration")')
para('body240', 'The remaining strings keep the first group (the GitOps terms) and vary the second group according to the research theme (Table 2). The strings were adapted to the syntax of each database (TITLE-ABS-KEY in Scopus; "All Metadata" in IEEE Xplore; Title, Abstract and Keywords in the Web of Science Core Collection) and the publication-year filter 2019-2026 was applied in all of them. The ACM Digital Library was the exception: its search interface corrupts queries that combine several groups of terms, so it was searched with the GitOps terms alone (the first group of the strings, as a plain OR list in the Title field and, separately, in the Abstract field). This is a broader search than S1-S7, whose relevance conditions were applied afterwards in the screening stages. The two Portuguese strings (P1, P2) were executed in the same databases. They did not retrieve any Portuguese-language study: P2 returned no results and the hits of P1 are English-language papers matched through the term "Kubernetes", since the Portuguese terms are alternatives in an OR group.')
themes_lbl = {'S1': 'Core (GitOps + Kubernetes / cloud-native)', 'S2': 'DevOps and continuous deployment', 'S3': 'Pull-based vs push-based', 'S4': 'Drift and self-healing', 'S5': 'Security', 'S6': 'Scalability and performance', 'S7': 'OpenGitOps principles', 'P1': 'Portuguese (delivery and automation)', 'P2': 'Portuguese (IaC and drift)'}
table(['ID', 'Theme', 'Search string'], [[k, themes_lbl[k], v] for k, v in S.items()], [1.0, 3.6, 11.4], aligns=['center', 'left', 'left'], sz=7.5, mono_cols=(2,))
caption('cap_tab', '2', 'SLR search strings', seq=True, bookmark='_Toc227593592')

para('h', 'Databases for Search')
para('body240', 'The literature search focused on four reliable databases offering English and Portuguese papers, all accessed through the institutional access of ISCTE-IUL (GlobalProtect VPN):')
bullets('bul', ['Scopus (https://www.scopus.com/)', 'IEEE Xplore Digital Library (https://ieeexplore.ieee.org/Xplore/home.jsp)', 'ACM Digital Library (https://dl.acm.org/)', 'Web of Science Core Collection (https://www.webofscience.com/)'])
para('body240', 'Two further sources could not be searched. SpringerLink and Google Scholar block automated access (a browser challenge is shown), and their terms of use do not allow scripted harvesting, so they were not used as search databases. As a supplement, backward and forward snowballing of the 20 studies and a search of the open OpenAlex index with the GitOps terms (publication years 2019-2026) were performed on 21 December 2026 (Figure 10d). OpenAlex indexes Springer and many journals that Scopus, IEEE Xplore and the Web of Science do not cover. ResearchGate is no longer treated as a database, since it is not a curated index, and is used only as a retrieval source for full texts.')

para('h', 'Inclusion Criteria')
para('body240', 'The following criteria define the properties of studies to be included in the review:')
bullets('bul_in', [
    [Bd('Language: '), ('Papers must be written in English or Portuguese.', {})],
    [Bd('Keywords: '), ('Must match at least one of the search strings in the title, abstract, or keywords section.', {})],
    [Bd('Publication Year: '), ('Only studies published from 2019 to 2026 (one date range for all databases).', {})],
    [Bd('Accessibility: '), ('Papers must be accessible via institutional access or available for free.', {})],
    [Bd('Publication Type: '), ('Only peer-reviewed journal articles and conference or workshop papers.', {})],
    [Bd('Focus: '), ('GitOps, Argo CD or Flux must be the subject of the study (category A) or an explicit component of the proposed or evaluated approach (category B), in Kubernetes or cloud-native contexts.', {})],
    [Bd('Research focus (IC7): '), ('the study must be relevant to the research topic, GitOps efficiency with Argo CD automation. It has to (a) apply GitOps delivery to Kubernetes or cloud-native workloads, with Argo CD or an equivalent pull-based reconciliation approach, and (b) address the efficiency of the delivery process as an objective or reported outcome: deployment speed, performance and latency, scalability and multi-cluster operation, automated reconciliation (drift correction, self-healing, rollback and recovery) or reduction of operational effort. Studies that explicitly compare push-based and pull-based delivery are also retained.', {})],
])
para('h', 'Exclusion Criteria')
para('body240', 'The following criteria describe properties that disqualify studies:')
bullets('bul_in', [
    [Bd('EC1: '), ('GitOps, Argo CD or Flux is only mentioned in passing (for example, in a list of tools) or is not addressed.', {})],
    [Bd('EC2: '), ('Studies not written in English or Portuguese.', {})],
    [Bd('EC3: '), ('Duplicate records, i.e. the same study retrieved from more than one database or in more than one version.', {})],
    [Bd('EC4: '), ('Books, handbooks, courses, proceedings volumes, trade magazines and other non-peer-reviewed material (grey literature).', {})],
    [Bd('EC5: '), ('Papers published before 2019.', {})],
    [Bd('EC6: '), ('GitOps is present but delivery efficiency with Argo CD or pull-based GitOps is not the focus, because the main contribution is a domain application (for example telecom/5G, IoT, machine learning or manufacturing), the focus is security or compliance alone, or the tool is only part of a list of technologies.', {})],
])
para('body240', 'Grey literature is not counted in the peer-reviewed results. The %d GitOps-titled items of this type that were identified (books and one trade magazine article) are listed in Table 2d for context only and are not used as evidence in the synthesis. Studies that are purely conceptual were retained, but are flagged by evaluation type (Table 2c), rather than excluded.' % len(grey))

para('h', 'Screening Stages')
para('body240', 'The criteria were applied step by step as the following stages:')
bullets('bul_in', [
    [Bd('Stage 1: '), ('Identification of records with strings S1-S7 and P1-P2 in each database, with the publication-year filter 2019-2026.', {})],
    [Bd('Stage 2: '), ('Removal of duplicates across databases (matching on DOI and normalised title, followed by a manual check of near-duplicates).', {})],
    [Bd('Stage 3: '), ('Document type: only peer-reviewed research items are kept (EC4).', {})],
    [Bd('Stage 4: '), ('Title and abstract screening against the focus criterion (EC1), classifying the remaining studies as category A or B.', {})],
    [Bd('Stage 5: '), ('Research-focus screening against IC7 and EC6, assigning to each retained study the efficiency dimensions it addresses (Table 2c). The studies excluded at this stage remain in the screening sheet as contextual background.', {})],
    [Bd('Stage 6: '), ('Supplementary methods (snowballing and the OpenAlex search), screened with the same stages: document type, language, IC1 and IC7 (Figure 10d and Table 2e).', {})],
    [Bd('Stage 7: '), ('Full-text assessment of the studies that met IC7: confirmation of IC7 and quality scoring (six criteria Q1 to Q6, each scored 0, 0.5 or 1; threshold of 3 out of 6) (Table 2f). The studies that passed form the synthesis (Table 2h).', {})],
])
para('body240', 'Because a single date range is used, the incremental year filters of the previous iteration (2021, 2022, 2023 and 2024 onwards) were discarded: they reduced the sample without a methodological justification.')

para('h', 'Table for Search Results')
rows_db = {r[0]: r for r in F['rows']}
tot_inc = sum(r[6] for r in F['rows'])
tb2 = []
for db in ['Scopus', 'IEEE Xplore', 'ACM Digital Library', 'Web of Science']:
    r = rows_db[db]
    tb2.append([db + ('*' if db == 'ACM Digital Library' else ''), DATE, r[1], r[3], r[4], r[5], r[6]])
tb2.append(['Total (deduplicated)', '', '%d (%d unique)' % (n_ident, n_uniq), n_assess, n_pool, n_inc, tot_inc])
table(['Database', 'Date of Search', 'Records retrieved (all strings)', 'Peer-reviewed research items', 'GitOps focus (IC1)', 'Research focus (IC7)', 'New after dedup.'],
      tb2, [3.1, 1.9, 2.5, 2.3, 2.0, 2.2, 2.0], aligns=['left', 'center', 'center', 'center', 'center', 'center', 'center'], sz=8, first_col=True,
      bold_last=True)
caption('cap_tab', '2a', 'SLR database searches')
para('body240', 'Table 2a summarises, for each database, the date of the search and the effect of the screening stages. The records retrieved are the union of strings S1-S7 and P1-P2 within each database. For the cross-database deduplication the databases are processed in the order listed (Scopus, IEEE Xplore, ACM Digital Library and Web of Science), so the last column shows how many of the final studies (IC7) were not already found by a previous database; the totals are deduplicated and are therefore smaller than the sum of the rows. * ACM Digital Library: Title and Abstract searches with the GitOps terms only; the Title search returned no record in 2019-2026 and the Abstract search returned %d. Two further records from 2018 were removed by the date filter.' % rows_db['ACM Digital Library'][1])
para('body240', 'Table 2b and Figure 10a show the number of hits for each search string. The core string (S1) and the DevOps variant (S2) are the most productive, while the pull-based/push-based variant (S3) returns only one to four records per database, which is an early indication that explicit comparisons of the two delivery models are scarce. Web of Science returns fewer records than Scopus and IEEE Xplore, since only its Core Collection was searched.')
table(['String', 'Scopus', 'IEEE Xplore', 'ACM DL*', 'Web of Science'], [[k, scop[k], ieee[k], '-', wos[k]] for k in S] + [['GitOps terms only', '-', '-', '0 (Title); %d (Abstract)' % rows_db['ACM Digital Library'][1], '-']],
      [2.9, 2.6, 2.6, 4.0, 3.0], aligns=['center'] * 5, sz=8.5, first_col=True)
caption('cap_tab', '2b', 'Hits per search string and database (publication year 2019-2026). *ACM DL was searched with the GitOps terms only')
picture('fig_hits.png', 15.5)
caption('cap_fig', '10a', 'Hits per search string and database')

para('h', 'Analysis and Synthesis')
para('body240', 'The analysis phase involves identifying trends, gaps, and unresolved challenges in the selected studies. Of the %d GitOps studies that met IC1, %d were retained under the research-focus criterion (IC7): %d where GitOps is the subject (category A) and %d where it is a component of the proposed or evaluated approach (category B). Table 2c lists them together with the efficiency dimensions they address. The dimensions in this table were assigned from the title and abstract; they were revised after the full-text assessment (Table 2h).' % (n_pool, n_inc, len(A), len(Bt)))


def short_venue(d):
    v = re.sub(r'\s+', ' ', (d['venue'] or '')).replace('arrow_drop_down', '').strip()
    v = re.sub(r'^(20\d\d|\d+(st|nd|rd|th))\s+', '', v)
    v = re.sub(r'^(20\d\d|\d+(st|nd|rd|th))\s+', '', v)
    for a_, b_ in (('International', 'Int.'), ('Conference', 'Conf.'), ('Symposium', 'Symp.'), ('Proceedings', 'Proc.'), ('Technology', 'Technol.'), ('Communications', 'Comm.')):
        v = v.replace(a_, b_)
    if len(v) > 58:
        v = v[:58].rsplit(' ', 1)[0] + ' ...'
    return v or '-'


inc_sorted = sorted(inc, key=lambda d: (-int(d['year'] or 0), d['title']))
rows_inc = [['S%02d' % n, d['year'], d['title'], short_venue(d), d['tool'].replace(' (tool not stated)', ' (generic)'), '; '.join(d['dims']), d['eval'].replace('Design / implementation', 'Design').replace('Empirical / measured', 'Empirical').replace('Review / comparison', 'Review')] for n, d in enumerate(inc_sorted, 1)]
table(['ID', 'Year', 'Study', 'Venue', 'GitOps tool', 'Efficiency dimensions', 'Type'], rows_inc, [0.9, 1.0, 4.4, 3.0, 1.6, 3.5, 1.6], aligns=['center', 'center', 'left', 'left', 'left', 'left', 'left'], sz=7)
caption('cap_tab', '2c', 'Studies from the database searches that met IC1 and IC7 (abstract level); dimensions and type inferred from the abstract')
para('body240', 'The decisions for all %d records, including the %d GitOps studies not retained under IC7 (kept as contextual background for Chapter 2), are in the screening sheet of the project repository (folder slr/). The quality scores are reported in Table 2f.' % (n_uniq, n_ec6))

para('h4', 'Studies from supplementary methods:')
para('body240', 'The snowballing and the OpenAlex search produced %d unique records that had not been retrieved from the four databases. After the same screening stages, %d studies were included (Table 2e and Figure 10d): %d records were excluded by document type (theses, preprints, repository uploads, reports and book chapters), %d by language, %d because GitOps, Argo CD or Flux was not addressed beyond a component, %d were not assessable because no abstract was available and %d were excluded by the research-focus criterion. All %d included studies name Argo CD, and none of them was retrieved by the searches in Scopus, IEEE Xplore, the ACM Digital Library or the Web of Science. One of them (S21) is written in Portuguese.' % (len(SUPP), len(SI), sc['excluded_EC4'], sc['excluded_EC2'], sc['excluded_EC1'], sc['not_assessable'], sc['excluded_EC6'], len(SI)))
rows_si = [[o['id'], o['year'], o['title'], short_venue(o), o['tool'], '; '.join(o['dims']), o['eval'], ' + '.join('snowballing' if x == 'Snowballing' else x for x in o['src'])] for o in SI]
table(['ID', 'Year', 'Study', 'Venue', 'GitOps tool', 'Efficiency dimensions', 'Type', 'Found by'], rows_si, [0.9, 1.0, 3.6, 2.4, 1.5, 3.0, 1.8, 1.7], aligns=['center', 'center', 'left', 'left', 'left', 'left', 'left', 'left'], sz=7)
caption('cap_tab', '2e', 'Studies from the supplementary methods that met IC1 and IC7 (abstract level); dimensions and type inferred from the abstract')


FT = json.load(open('fulltext.json'))
fin = [o for o in FT if o['verdict'].startswith('Included')]
ex_q = [o for o in FT if 'quality' in o['verdict']]
ex_6 = [o for o in FT if o['verdict'] == 'Excluded (EC6)']
para('h4', 'Full-text assessment and quality scores:')
def qv(x):
    return '%g' % x
def qshort(t, n=58):
    t = re.sub(r'\s+', ' ', t)
    return t if len(t) <= n else t[:n].rsplit(' ', 1)[0] + ' ...'
def vshort(v):
    return {'Included': 'Included', 'Included (flag)': 'Included (flag)', 'Excluded (quality)': 'Excluded: quality', 'Excluded (EC6)': 'Excluded: EC6', 'Excluded (quality, EC6)': 'Excluded: quality, EC6'}[v]
para('body240', 'The full texts of the %d studies that met IC1 and IC7 were obtained through the institutional access of ISCTE-IUL, or from open repositories, and were assessed against IC7 again and scored on the six quality criteria (Q1 clear objective, Q2 replicable method, Q3 measured data, Q4 threats to validity discussed, Q5 baseline or alternative, Q6 available artefacts; each 0, 0.5 or 1; threshold of 3 out of 6). Table 2f shows the scores. %d studies scored below the threshold and one (S07) was excluded because Argo CD is only one component of a toolchain whose deployment time is compared across cloud providers, so its efficiency is not isolated. S17 also names no GitOps tool. The remaining %d studies form the synthesis. S10 is retained with a flag, because it detects and repairs drift with scheduled Ansible runs and not with a pull-based controller.' % (len(FT), len(ex_q), len(fin)))
rows_q = [[x['id'], qshort(x['title']), qv(x['q'][0]), qv(x['q'][1]), qv(x['q'][2]), qv(x['q'][3]), qv(x['q'][4]), qv(x['q'][5]), qv(x['total']), vshort(x['verdict'])] for x in FT]
table(['ID', 'Study', 'Q1', 'Q2', 'Q3', 'Q4', 'Q5', 'Q6', 'Score', 'Decision'], rows_q, [0.9, 5.6, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 1.2, 2.4], aligns=['center', 'left'] + ['center'] * 7 + ['left'], sz=7)
caption('cap_tab', '2f', 'Full-text assessment: quality scores (Q1-Q6) and decision for the %d studies' % len(FT))
para('body240', 'Table 2h lists the studies of the synthesis with the efficiency dimensions they address and the main result reported in the full text. The scores were assigned by a single assessor and have to be verified. The reference numbers of the 25 studies are listed in Table 1a (Chapter 2).')
fin_sorted = sorted(fin, key=lambda o: (-o['year'], o['title']))
rows_f = [[o['id'], o['year'], qshort(o['title'], 50), o['tool'], '; '.join(o['dims']), o['eval'], o['result']] for o in fin_sorted]
table(['ID', 'Year', 'Study', 'GitOps tool', 'Efficiency dimensions', 'Evidence', 'Main reported result'], rows_f, [0.9, 1.0, 3.0, 1.8, 2.6, 1.5, 5.2], aligns=['center', 'center', 'left', 'left', 'left', 'left', 'left'], sz=6.5)
caption('cap_tab', '2h', 'Studies included in the synthesis after the full-text assessment')

dimf = collections.Counter(t for o in fin for t in o['dims'])
topf = dimf.most_common()
argo_n = sum(1 for o in fin if o['tool'].startswith('Argo CD'))
flux_ids = [o['id'] for o in fin if 'Flux' in o['tool'] and not o['tool'].startswith('Custom')]
evc = collections.Counter(o['eval'] for o in fin)
q4_n = sum(1 for o in fin if o['q'][3] >= 0.5)
q6_n = sum(1 for o in fin if o['q'][5] > 0)
n_fin = len(fin)
pf = lambda k: round(100 * k / n_fin)
para('h4', 'Patterns:')
bullets('bul_syn', [
    'Argo CD is the tool of %d of the %d studies of the synthesis; Flux is used in %d (%s) and, together with Argo CD, is compared in two of them (S11 and S24). The other studies use their own synchronisation engine (S04) or scheduled Ansible runs (S10).' % (argo_n, n_fin, len(flux_ids), ', '.join(flux_ids)),
    'The most frequent efficiency dimensions are %s (%d studies, %d%%) and %s (%d studies, %d%%) (Figure 10c). %s appears in %d studies and %s in %d.' % (topf[0][0].lower(), topf[0][1], pf(topf[0][1]), topf[1][0].lower(), topf[1][1], pf(topf[1][1]), 'Deployment speed', dimf['Deployment speed'], 'scalability or multi-cluster operation', dimf['Scalability / multi-cluster']),
    'The evidence is %d empirical studies, %d case studies and %d review. Quantitative results come mainly from controlled experiments (S04, S05, S06, S09, S10, S11, S13 and S23); the case studies report before and after values or qualitative outcomes.' % (evc['Empirical'], evc['Case study'], evc['Review']),
])
para('h4', 'Trends:')
bullets('bul_syn', [
    'Interest is growing quickly: %d of the %d GitOps studies that met IC1 (%d%%) were published in 2025-2026, against %d in 2021 (Figure 10b).' % (recent_pool, n_pool, round(100 * recent_pool / n_pool), y2021_pool),
    'Much of this growth comes from application domains, notably AI/MLOps and LLM-driven operations (%d of the %d studies) and telecom/5G network automation (%d), where GitOps is a means rather than the object of study. These are the main reason why %d studies were not retained under IC7.' % (poolth['AI / MLOps'], n_pool, poolth['Telecom / 5G'], n_ec6),
])
para('h4', 'Gaps:')
bullets('bul_syn', [
    'Push-based versus pull-based delivery is a focus of only %d of the %d studies (S09, S19 and S23). Only S23 measures it against a CI push pipeline (rollout 58%% faster with Argo CD; an out-of-band change persisted 214 minutes under push against 1.7 minutes with Argo CD self-healing), in a single domain (LLM hosting), and S19 reports qualitative tests only. A controlled comparison on a general workload is missing.' % (dimf['Push vs pull'], n_fin),
    'Measured results for Argo CD exist (S05, S06, S11, S13, S23), but they come from different set-ups and metrics: polling and event-driven drift detection (S05), lead time in one company (S06), latency and overhead against Flux and ConfigSync in a network-intent scenario (S11), rollback and drift time against Ansible (S13). There is no common benchmark, and the sync interval and refresh behaviour of Argo CD are examined only in S05 and S11.',
    'Drift correction and self-healing are addressed in %d studies. Detection time depends on the polling interval (S05, for cloud resources reconciled through Crossplane: mean 306 s with a 10-minute poll against 35 s with a 1-minute poll), which shows that the configuration of the detection loop matters for efficiency.' % dimf['Drift / self-healing'],
    'Security is mentioned in %d of the %d GitOps studies that met IC1 and cost, energy or sustainability in %d, but mostly as pipeline security or in domain applications. They were therefore not retained under IC7, which indicates that the combination of security hardening and efficiency in Argo CD automation, as well as its operational cost, is little explored.' % (poolth['Security'], n_pool, poolth['Cost / sustainability']),
    'Methodological quality is the main weakness: only one study (S06) scores 6 out of 6, %d of the %d discuss threats to validity and only %d makes its data or artefacts available. Nine of the 25 studies assessed in full text did not reach the quality threshold, mostly tutorials, overviews and reference architectures without measurements.' % (q4_n, n_fin, q6_n),
])
bullets('bul_syn', [
    'The studies from the supplementary methods add S23, S24 and S25 to the synthesis, as well as the Portuguese-language case study S21 and the Georgian case study S22. Comparisons between Argo CD and Flux and push-versus-pull measurements outside the peer-reviewed stream are listed in Table 2g.',
])
para('h4', 'Limitations:')
bullets('bul_syn', [
    'Screening, the application of IC7 and the quality scores reflect the judgement of a single assessor; the decisions are kept in the screening sheets of the project repository (folder slr/) so that they can be audited and reversed. The scoring of two or three borderline studies (S01 and S02, which reach 2.5 out of 6, and S10) could change the synthesis.',
    'The ACM Digital Library was searched with the GitOps terms only, because its search interface does not support the combined strings. SpringerLink and Google Scholar could not be searched, because they block automated access; the OpenAlex search and the snowballing are a partial substitute, but they were not run with the strings S1-S7 and rely on abstracts supplied by the index.',
    'Several of the included studies, mainly those from the supplementary methods, are published in journals whose editorial and peer-review practices were not verified; their inclusion rests on the criteria above.',
    'The evidence on Argo CD is heterogeneous (different environments, workloads and metrics), so the results cannot be combined quantitatively; the synthesis is narrative.',
])

para('h', 'Reporting Results:')
para('body240', 'Figure 10 shows the PRISMA 2020 flow of the review. From %d records retrieved, %d remained after the removal of %d cross-database duplicates; %d were excluded by document type (EC4) and %d because GitOps, Argo CD or Flux was not addressed beyond a passing mention (EC1), leaving %d GitOps studies. Applying the research-focus criterion (IC7), %d of them were excluded (EC6), leaving %d studies for the synthesis. The supplementary methods added %d further studies (Figure 10d), which makes %d studies for the full-text assessment. Of these, %d did not reach the quality threshold and one was excluded because Argo CD is only a component, so that %d studies form the synthesis.' % (n_ident, n_uniq, n_dup, n_type, n_ec1, n_pool, n_ec6, n_inc, len(SI), n_total, len(ex_q), n_fin))
picture('fig_prisma.png', 12.0)
caption('cap_fig', '10', 'SLR - Report Results (PRISMA 2020 flow diagram)', seq=True, bookmark='_Toc227593540')
picture('fig_years.png', 12.5)
caption('cap_fig', '10b', 'GitOps studies (IC1) per publication year, split by the research-focus criterion (IC7)')
picture('fig_themes.png', 12.5)
caption('cap_fig', '10c', 'Efficiency dimensions addressed by the included studies')
picture('fig_prisma_supp.png', 12.0)
caption('cap_fig', '10d', 'SLR - Flow of the supplementary methods (snowballing and OpenAlex search)')

gl = []
for d in sorted(grey, key=lambda d: (-int(d['year'] or 0), d['title'])):
    kind = (d['ctype'] or 'Book').replace('Packt Publishing Books', 'Book (Packt)').replace('Manning Books', 'Book (Manning)').replace('Ericsson Magazines', 'Trade magazine (Ericsson)')
    gl.append([d['year'], d['title'], kind])
para('body240', 'Table 2d lists the GitOps-titled grey-literature items that were retrieved but excluded from the peer-reviewed synthesis (EC4).')
table(['Year', 'Title', 'Type'], gl, [1.4, 11.0, 3.6], aligns=['center', 'left', 'left'], sz=8)
caption('cap_tab', '2d', 'Grey literature identified and excluded from the synthesis')

GREY = json.load(open('grey.json'))
gp = []
for gr in GREY:
    o = [x for x in SUPP if gr['key'].lower() in x['title'].lower()][0]
    gp.append((o, gr))
gp.sort(key=lambda t: (t[1]['score'] is None, -(t[1]['score'] or 0), -t[0]['year']))
n_gi = sum(1 for o, gr in gp if gr['decision'].startswith('Included'))
para('body240', 'Table 2g lists the %d non-peer-reviewed items that address delivery efficiency with Argo CD or Flux, push-versus-pull delivery or drift correction, found by the supplementary methods (EC4). They were read in full where an English or Portuguese full text was available and assessed with the four grey-literature criteria of the protocol (identifiable and credible author, described method or data, dated and versioned, not marketing; threshold of 3 out of 4). The language criterion (English or Portuguese) also applies to this stream, which excluded three items. Of the remaining six, %d form the grey stream (an Argo CD versus Flux preprint, a multi-cluster GitOps paper by independent authors and an MSc thesis on Argo CD); the others were excluded because the contribution is a domain application, autoscaling or a setup without Kubernetes. The grey stream is reported separately and is not counted in the %d studies of the synthesis.' % (len(gp), n_gi, n_fin))
table(['Year', 'Title', 'Type', 'Lang.', 'Score', 'Decision'], [[o['year'], o['title'], {'dissertation': 'Thesis', 'preprint': 'Preprint', 'article': 'Repository upload', 'report': 'Web page', 'other': 'Thesis'}.get(o['type'], o['type']), o['lang'], '-' if gr['score'] is None else '%g/4' % gr['score'], gr['decision']] for o, gr in gp], [1.1, 6.0, 1.8, 1.0, 1.2, 4.9], aligns=['center', 'left', 'left', 'center', 'center', 'left'], sz=7.5)
caption('cap_tab', '2g', 'Grey-literature items of high relevance found by the supplementary methods and their assessment')

para('concl', 'The updated systematic literature review retrieved %d records from four databases and a further %d unique records through snowballing and the OpenAlex index. %d studies met the inclusion criteria at title and abstract level and %d of them remained after the full-text assessment and the quality scoring. They provide a foundation for understanding the current state of GitOps efficiency and the role of Argo CD in cloud-native application deployments. Drift correction, rollback and deployment speed are the recurrent themes, whereas controlled push-versus-pull comparisons, benchmarks of Argo CD with a common set of metrics, and the combination of security and operational cost with efficiency are covered only marginally, and the methodological quality of the evidence is uneven.' % (n_ident, len(SUPP), n_total, n_fin))
para('concl', '')
para('concl', "This research aims to address these gaps by proposing innovative solutions, focusing on enhancing Argo CD's security, scalability, and operational efficiency, and validating these improvements through practical implementations. These efforts will contribute to advancing GitOps practices and supporting organisations in achieving more reliable and efficient deployment pipelines.")

exec(compile(open('ch2.py').read(), 'ch2.py', 'exec'))
exec(compile(open('post.py').read(), 'post.py', 'exec'))

doc.save(OUT)
print('saved', OUT, 'A=%d B=%d' % (len(A), len(Bt)))
