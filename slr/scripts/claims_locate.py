import re, subprocess, glob, csv, os, json
D = os.path.expanduser('~/Downloads/SLR-20-papers/')
pdf = {os.path.basename(f)[:3]: f for f in glob.glob(D + 'S*.pdf')}
pages = {}
def get_pages(sid):
    if sid not in pages:
        out = subprocess.run(['pdftotext', pdf[sid], '-'], capture_output=True, text=True).stdout
        pages[sid] = [re.sub(r'\s+', ' ', p) for p in out.split('\f')]
    return pages[sid]
# (id, study, ref, location in chapter 2, claim, regex)
C = [
('Q22a','S22',51,'2.2.1 Method','Five interviews (DevOps, development, project management, technical leadership)','five employees representing key roles'),
('Q22b','S22',51,'2.2.1 Method','Data collected Sept 2024 - Feb 2025; implementation completed Oct 2024','between September 2024 and February 2025'),
('Q22c','S22',51,'2.2.1 Limitations','Limitations: small interview sample, 4-5 months observation','small interview sample size and a relatively short observation period of approximately 4'),
('Q22d','S22',51,'2.2.1 Context','Rollback needed code inspection and direct system intervention','rollback procedures required both code inspection and direct system intervention'),
('Q22e','S22',51,'2.2.1 Results','Table 6 values: deployment success 76% to 94%; MTTR 2.5 hours to 30 min; drift incidents 15 to 2; rollback about 1 h to about 5 min; PR review 45 min to about 1 min; onboarding 2.8 to about 1 working day (the table is an IMAGE on page 14, read at 170 dpi)','Comparative Analysis of Key Operational Metrics Before and After GitOps Adoption'),
('Q22f','S22',51,'2.2.1 Results','Start-up case: Argo CD, Kustomize, SOPS, GitHub Actions','Mozilla SOPS'),
('Q11a','S11',41,'2.2.2 Method','20 repetitions; single app 1:100:10 replicas; multi-app 1:90:10','r = 20'),
('Q11b','S11',41,'2.2.2 Results','Reconciliation, single app: Argo CD 0.5 to 0.8 s, Flux 0.5 to 5 s, ConfigSync 0.8 to 8 s','Argo CD being the fastest \\(0\\.5.0\\.8 s\\)'),
('Q11c','S11',41,'2.2.2 Results','tdeploy median about 200 ms up to r = 50, then up to 10 s, converging','median latency around 200 ms'),
('Q11d','S11',41,'2.2.2 Results','Median CPU 1-250 (Flux), 150-750 (Argo CD), 120-1900 millicore (ConfigSync)','150.750 millicore for Argo CD'),
('Q11e','S11',41,'2.2.2 Results','Flux least resource-intensive; Argo CD similar memory, higher CPU settling after r = 40','Flux CD is the least resource-intensive'),
('Q11f','S11',41,'2.2.2 Results','ConfigSync root-reconciler object per application','individual root-reconciler objects'),
('Q11g','S11',41,'2.2.2 Results','Nephio intent processing 17.62-23.85 s per intent','17\\.62.23\\.85 s'),
('Q11j','S11',41,'2.2.2 Results','Median memory 120 MB (Flux CD) and 520 MB (Argo CD); ConfigSync up to 8 GB at r = 90','120 MB and 520 MB'),
('Q11h','S11',41,'2.2.2 Limitations','Summary states Flux CD more compute-intensive but faster than Argo CD (inconsistent with Section IV)','Flux CD is more compute-intensive but faster than Argo CD'),
('Q11i','S11',41,'2.2.2 Limitations','Homogeneous Nginx workload only','homogeneous intent deployment model'),
('Q23a','S23',52,'2.1, 2.2.3','Rollout 8.9 +/- 2.4 min vs 47.5 +/- 12.4 min (manual), 81% faster; misconfigured 14.2% to 2.5%','8\\.9 ± 2\\.4 minutes versus 47\\.5 ± 12\\.4 minutes'),
('Q23b','S23',52,'2.2.3','58% faster than the CI push pipeline','58%'),
('Q23c','S23',52,'2.1, 2.2.3','Drift persists 214 +/- 96 min under push vs 1.7 +/- 0.6 min with Argo CD','214'),
('Q23d','S23',52,'2.2.3','12 replicas, 90% scaling efficiency (hosted service)','90% scaling efficiency'),
('Q04a','S04',34,'2.2.3','Deployment time 180 s to 12 s; error 15% to 1%; consistency 100% vs 75%','180'),
('Q05a','S05',35,'2.2.3','Table I: poll 10 min MTTD 306 s, MTTR 412 s, 31% within 5 min; poll 1 min 35/144, 98%; event+adaptive 60/250, 97%','S0: Poll 10 min 306 / 567 412 / 687 31'),
('Q05b','S05',35,'2.2.3','Provider reads 72k/day to about 36k/day','72k/day'),
('Q05c','S05',35,'2.2.3','Kubernetes drift p95 detection about 125 s, remediation about 260 s (default refresh)','p95 detection time of ~125 s'),
('Q05d','S05',35,'2.1, 2.2.3','Policy admission adds a median of about 15 ms per request','median of ~15 ms'),
('Q05e','S05',35,'2.2.3','600 drift events across 500 managed resources','600 cloud resource drift events across 500 managed resources'),
('Q36a','S06',36,'2.1, 2.2.3','34 Jenkins controllers moved to a Git repository reconciled by Argo CD; 204 plugins previously latest','34 team-owned Jenkins controllers'),
('Q36b','S06',36,'2.1, 2.2.3','Support load 6.00 to 4.83 tickets/month, p = 0.171; self-service did not occur','p = 0\\.171'),
('Q36c','S06',36,'2.2.3','Slow tail moved from months to hours, not a ratio between medians','slow tail moving from months to hours'),
('Q36d','S06',36,'2.2.3','Median lead time 34 days (tickets) and 36 s (merge requests), two incommensurable instruments','36 s'),
('Q08a','S08',38,'2.2.3','Errors per release 7-9 to 2-3; rollback 15-20 min to 2-3 min','Seven to nine things would usually go wrong'),
('Q25a','S25',54,'2.2.3','Update deployment time 45 to 25 min (-45%); downtime -40%; table compares a monolith with microservices managed with GitOps and ArgoCD','45'),
('Q03a','S03',33,'2.1, 2.2.3','Provisioning time reduced by 50%; high learning curve and governance issues','high learning curve'),
('Q13a','S13',43,'2.2.3','Discovery about 70 s faster with GitOps (misconfiguration scenario)','approximately 70 seconds faster'),
('Q13b','S13',43,'2.2.3','Dependency update: induction 29 s vs 1 min 35 s; remedy 30 s, nearly 1 minute faster','addressing the issue in 30 seconds, nearly 1 minute faster'),
('Q13c','S13',43,'2.2.3','Network drift: both about 8 minutes discovery','around 8 minutes'),
('Q10a','S10',40,'2.2.3','MTTR 2.3 minutes; 100% compliance restoration; CPU below 5%','mean time to repair \\(MTTR\\) of 2\\.3 minutes'),
('Q09a','S09',39,'2.2.3','Manifest alignment 92.3 +/- 2.1% under 30% packet loss; rollback latency 41.2 +/- 4.6 s','92\\.3'),
('Q09b','S09',39,'2.1','Unvalidated multi-machine heterogeneous environments (limitation)','unvalidated multi-machine heterogeneous'),
('Q02a','S02',32,'2.2.3','Abstract: 45% decrease in change failure rate; about 85% decrease in MTTR','45% decrease in Change Failure Rate'),
('Q19a','S19',49,'2.1, 2.2.3','Motivation: direct cluster access and ineffective rollback; pull-based with Argo CD','ineffective rollback process'),
('Q24a','S24',53,'2.3','Argo CD best for large projects, ease of scaling; Flux effective in smaller settings','works best for large projects'),
('Q24b','S24',53,'2.3','Argo CD set-up challenging for novices; RBAC challenging; no advanced monitoring','setup process for Argo CD is quite challenging'),
('Q24c','S24',53,'2.3','Flux user-friendly; lags Argo CD in complex multi-cluster structures','lag behind tools like Argo CD'),
('Q18a','S18',48,'2.3','Flux installed with fluxctl','fluxctl install'),
('Q22g','S22',51,'2.2.3 (RQ3)','Git commit-based control supports auditing and compliance in banking','Git commit.based control mechanisms ensure transparency'),
]
rows=[]
for cid,sid,ref,loc,claim,rx in C:
    ps = get_pages(sid); hit=None
    for i,p in enumerate(ps):
        m = re.search(rx, p)
        if m: hit=(i+1, p[max(0,m.start()-70):m.end()+120]); break
    rows.append([cid,sid,ref,os.path.basename(pdf[sid]),loc,claim,hit[0] if hit else '',hit[1] if hit else 'NOT FOUND AS TEXT',('auto' if hit else 'manual')])
json.dump(rows,open('claims.json','w'),ensure_ascii=False)
print(sum(1 for r in rows if r[8]=='manual'),'manual of',len(rows)); print([r[0] for r in rows if r[8]=='manual'])
