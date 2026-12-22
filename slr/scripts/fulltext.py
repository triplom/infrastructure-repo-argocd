import json
F={f['id']:f for f in json.load(open('final20.json'))}; S={o['id']:o for o in json.load(open('supp_included.json'))}
T={**{k:dict(title=v['title'],year=v['year'],venue=v['venue'],doi=v['doi']) for k,v in F.items()},**{k:dict(title=v['title'],year=v['year'],venue=v['venue'],doi=v['doi']) for k,v in S.items()}}
# id: (tool, dims, type, key result, Q1,Q2,Q3,Q4,Q5,Q6, verdict, note)
D={
'S01':('Argo CD',[],'Reference architecture','Maturity table claims recovery time 3.9 h to 7.3 min; method not described',1,.5,.5,0,.5,0,'Excluded (quality)','Reference architecture; figures given without method or setup; no limitations'),
'S02':('Argo CD',[],'Reference architecture','DORA metrics before/after (MTTR 180 to 10-30 min, change failure rate -45%); setup not described',1,.5,.5,0,.5,0,'Excluded (quality)','Empirical claim without setup, data or limitations'),
'S03':('Argo CD',['Deployment speed','Rollback / recovery','Operational effort'],'Case study','Provisioning time -50%; deployment frequency and recovery time against a traditional pipeline',1,.5,.5,1,1,0,'Included','Argo CD is one component (with Terraform and Helm); setup only partly described'),
'S04':('Custom GitOps engine (Argo CD / Flux discussed)',['Deployment speed','Scalability / multi-cluster','Drift / self-healing'],'Empirical','Deployment time 180 s to 12 s; error rate 15% to 1%; consistency 100% vs 75% (manual); kind clusters',1,1,1,0,1,0,'Included','Own Node.js sync engine, not Argo CD; local kind clusters; no limitations section'),
'S05':('Argo CD + Crossplane',['Drift / self-healing','Performance / latency','Scalability / multi-cluster'],'Empirical','MTTD/MTTR by strategy: poll 10 min 306/412 s; poll 1 min 35/144 s; event + adaptive 60/250 s',1,.5,1,1,1,0,'Included','Environment not fully specified; limitations section present'),
'S06':('Argo CD',['Operational effort','Deployment speed'],'Empirical','Median lead time 34 days (tickets) to 36 s (merge requests); 204/204 plugins unpinned to pinned',1,1,1,1,1,1,'Included','One company, author is the implementer (declared); dataset on Zenodo'),
'S07':('Argo CD (component only)',[],'Empirical','Deployment time of the toolchain on AKS/EKS/GKE: 227 s / 295 s / 309 s',1,1,1,1,1,0,'Excluded (EC6)','Benchmark compares cloud providers; Argo CD is only one component of the toolchain and its efficiency is not isolated'),
'S08':('Argo CD',['Deployment speed','Rollback / recovery','Operational effort'],'Case study','Errors per release 7-9 to 2-3; rollback 15-20 min to 2-3 min (narrative, no measurement protocol)',1,.5,.5,1,.5,0,'Included','Narrative results; AI assistant is a large part of the contribution'),
'S09':('Flux CD',['Push vs pull','Rollback / recovery','Drift / self-healing'],'Empirical','Manifest alignment 92.3 +/- 2.1% under 30% packet loss; rollback latency 41.2 +/- 4.6 s; canary success 87.6%',1,1,1,.5,.5,0,'Included','Aviation ground servers; pull-first design; multi-machine environments not validated'),
'S10':('Ansible + Git (scheduled)',['Drift / self-healing'],'Empirical','MTTR 2-3 min with a 2-minute cron cycle; all drift cases remediated in one cycle',1,1,1,.5,1,0,'Included (flag)','Borderline for IC7: scheduled Ansible runs, not a pull-based controller; lab VMs'),
'S11':('Argo CD, Flux CD, ConfigSync',['Performance / latency','Scalability / multi-cluster'],'Empirical','Latency and CPU/memory overhead of three operators in single- and multi-intent scenarios',1,1,1,.5,1,0,'Included','Reproducible benchmark; no threats section; Nephio/network-intent context'),
'S12':('Argo CD',[],'Demonstration','Deployment of Grafana through Argo CD; no measurements',1,.5,0,0,0,0,'Excluded (quality)','Qualitative demonstration only'),
'S13':('Argo CD',['Drift / self-healing','Rollback / recovery'],'Empirical','Discovery about 70 s faster and remedy faster than Ansible (misconfiguration); equal for network drift (about 8 min)',1,1,1,.5,1,0,'Included','Three scenarios on one case-study application'),
'S14':('Argo CD (installation walkthrough; Flux listed)',[],'Tutorial','Installation steps; no measurements',.5,.5,0,0,0,0,'Excluded (quality)','Installation walkthrough; claims of speed are not evidenced'),
'S15':('Argo CD',[],'Design','Jenkins + Argo CD pipeline; qualitative load-test results',1,.5,.5,0,0,0,'Excluded (quality)','Three-page paper; results qualitative'),
'S16':('GitOps (generic)',[],'Overview','No measurements; positive anecdotal feedback from a teaching use case',1,0,0,0,.5,0,'Excluded (quality)','Overview of benefits and push/pull models'),
'S17':('None named',[],'Case study','No measurements; manufacturing (CPPS) use case',1,.5,0,.5,0,0,'Excluded (quality, EC6)','No GitOps tool or pull-based controller named; domain application'),
'S18':('Flux',[],'Tutorial','Flux installation walkthrough; no measurements',1,.5,0,.5,0,0,'Excluded (quality)','Installation walkthrough'),
'S19':('Argo CD',['Push vs pull','Drift / self-healing','Rollback / recovery'],'Case study','Functional tests on a 3-node cluster (v1.20): drift shown as OutOfSync; rollback by selecting a Git revision',1,1,.5,0,1,0,'Included','Qualitative results; no timings; no limitations'),
'S20':('GitOps (generic)',[],'Survey','Survey; a demonstration is announced as future work',1,0,0,0,.5,0,'Excluded (quality)','Conceptual survey of push and pull deployment'),
'S21':('Argo CD',['Operational effort'],'Case study','Fewer manual interventions, version control and environment separation; availability, failure rate and recovery time left to future monitoring',1,1,.5,.5,.5,0,'Included','Qualitative case study; Portuguese'),
'S22':('Argo CD',['Rollback / recovery','Drift / self-healing','Operational effort'],'Case study','Before/after metrics in a Georgian company (failure rate, MTTR, rollback); 5 interviews, 4-5 months',1,.5,1,1,.5,0,'Included','Small sample, short observation period (declared)'),
'S23':('Argo CD',['Push vs pull','Deployment speed','Drift / self-healing','Scalability / multi-cluster'],'Empirical','Rollout 8.9 +/- 2.4 min, 58% faster than a CI push pipeline and 81% faster than manual; drift 214 +/- 96 min (push) vs 1.7 +/- 0.6 min (Argo CD)',1,1,1,1,1,0,'Included','LLM-hosting domain; journal with limited visibility'),
'S24':('Argo CD, Flux, Jenkins X',['Performance / latency','Scalability / multi-cluster'],'Review','Comparison of Argo CD, Flux, Jenkins X and Weaveworks; benchmark statements drawn from the literature',1,.5,.5,0,1,0,'Included','Review, not own measurements; method not described'),
'S25':('Argo CD',['Deployment speed','Rollback / recovery'],'Case study','Update deployment time -45%; downtime -40% (before/after table)',1,.5,.5,.5,1,0,'Included','Setup behind the table not described'),
}
out=[]
for k,v in D.items():
    tool,dims,ev,res,q1,q2,q3,q4,q5,q6,ver,note=v
    out.append(dict(id=k,**T[k],tool=tool,dims=dims,eval=ev,result=res,q=[q1,q2,q3,q4,q5,q6],total=sum([q1,q2,q3,q4,q5,q6]),verdict=ver,note=note))
json.dump(out,open('fulltext.json','w'),ensure_ascii=False,indent=1)
inc=[o for o in out if o['verdict'].startswith('Included')]
print(len(out),'assessed;',len(inc),'included;',[o['id'] for o in inc])
print('excluded quality',[o['id'] for o in out if o['verdict'].startswith('Excluded (quality')],'EC6',[o['id'] for o in out if 'EC6' in o['verdict'] and 'quality' not in o['verdict']])
print('check: included scores >=3',all(o['total']>=3 for o in inc),'| excluded-quality <3',all(o['total']<3 for o in out if 'quality' in o['verdict']))
import collections; print(collections.Counter(d for o in inc for d in o['dims']).most_common()); print(collections.Counter(o['eval'] for o in inc)); print('argo named in',sum('Argo CD' in o['tool'] for o in inc),'flux',sum('Flux' in o['tool'] for o in inc))
