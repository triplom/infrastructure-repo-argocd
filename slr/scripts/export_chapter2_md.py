#!/usr/bin/env python3
"""Export Chapter 2 of the thesis .docx to Markdown (for review on GitHub). Needs python-docx."""
import sys
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

src = sys.argv[1]
out = sys.argv[2]
doc = Document(src)
body = doc.element.body
els = list(body)
paras = [e for e in els if e.tag.endswith('}p')]
txt = lambda e: ''.join(Paragraph(e, doc._body).text for _ in [0])
i0 = next(e for e in paras if txt(e).strip() == 'CHAPTER 2')
i1 = next(e for e in paras if txt(e).strip() == 'Chapter 3' and els.index(e) > els.index(i0))
lines = []
for e in els[els.index(i0):els.index(i1)]:
    if e.tag.endswith('}tbl'):
        t = Table(e, doc._body)
        rows = [[c.text.replace('\n', ' ').replace('|', '/') for c in r.cells] for r in t.rows]
        lines.append('| ' + ' | '.join(rows[0]) + ' |')
        lines.append('|' + '---|' * len(rows[0]))
        lines += ['| ' + ' | '.join(r) + ' |' for r in rows[1:]]
        lines.append('')
    elif e.tag.endswith('}p'):
        p = Paragraph(e, doc._body)
        t = p.text.strip()
        if not t and not ('<w:drawing' in e.xml):
            continue
        st = p.style.name
        if st.startswith('05_'):
            lines.append('# ' + t)
        elif st.startswith('06_'):
            lines.append('## ' + t)
        elif st.startswith('07_'):
            lines.append('### ' + t)
        elif st.startswith('08_'):
            lines.append('#### ' + t)
        elif st == 'Heading 4':
            lines.append('**' + t + '**')
        elif st == 'Caption':
            lines.append('*' + t + '*')
        elif '<w:drawing' in e.xml and not t:
            lines.append('[figure]')
        elif e.find('.//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}numPr') is not None:
            lines.append('- ' + t)
        else:
            lines.append(t)
        lines.append('')
open(out, 'w', encoding='utf-8').write('\n'.join(lines))
print('wrote', out, len(lines), 'lines')
