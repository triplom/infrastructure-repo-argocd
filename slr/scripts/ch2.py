# Chapter 2 rewrite; executed from gen_doc.py (shares doc, T, helpers) before doc.save
import sys
sys.path.insert(0, '.')
from ch2_refs import REFS, REF, AUTH

FT2 = json.load(open('fulltext.json'))
FTD = {o['id']: o for o in FT2}

# ------------------------------------------------------------------ locate original elements
i_ch2 = find('CHAPTER 2', 0, '05_CAPÍTULO')
i_ch3 = find('Chapter 3', i_ch2, '05_CAPÍTULO')
i_title = find('Literature Review', i_ch2, '06_TITULO_CAPITULO')
i_h1 = find('GitOps and ArgoCD', i_ch2, '07_SECCAO')


def fnd(prefix, style=None):
    return find(prefix, i_h1, style)


i_rel = fnd('Related Work: Real-world', '07_SECCAO')
i_cs1 = fnd('Case Study: Financial Services', '08_SUBSECÇÃO')
i_cs2 = fnd('Case Study: Laboratory', '08_SUBSECÇÃO')
i_cs3 = fnd('Case Study: Apache Airflow', '08_SUBSECÇÃO')
i_fut = fnd('Future work and research', '07_SECCAO')
i_cmp = fnd('Comparative Overview of GitOps', '07_SECCAO')
i_f5c = fnd('Figure 5 - The introduction', 'Caption')
i_f6c = fnd('Figure 6 - ArgoCD Integration', 'Caption')
i_f7c = fnd('Figure 7 - Visualization', 'Caption')
i_dora1 = fnd('Furthermore, the DORA metrics')
i_dora2 = fnd('Elite-performing organisations')
i_dora3 = fnd('against this benchmark in Chapter 7')
keep = {k: ps[v]._p for k, v in dict(
    rel=i_rel, cs1=i_cs1, cs2=i_cs2, cs3=i_cs3, fut=i_fut, cmp=i_cmp,
    f5p=i_f5c - 1, f5c=i_f5c, f6p=i_f6c - 1, f6c=i_f6c, f7p=i_f7c - 1, f7c=i_f7c,
    dora1=i_dora1, dora2=i_dora2, dora3=i_dora3).items()}
h1_el = ps[i_h1]._p
ch3_el = ps[i_ch3]._p

# templates (deep copies taken before removal)
els = list(body)
a = els.index(h1_el); b = els.index(ch3_el)
for e in els[a + 1:b]:
    body.remove(e)
end_p = ch3_el          # all insert() calls now go before the Chapter 3 heading


# ------------------------------------------------------------------ helpers
def hl_run(num):
    h = OxmlElement('w:hyperlink'); h.set(qn('w:history'), '1'); h.set(qn('w:anchor'), '_ref_%d' % num)
    r = OxmlElement('w:r'); rp = OxmlElement('w:rPr'); rs = OxmlElement('w:rStyle'); rs.set(qn('w:val'), 'Hyperlink'); rp.append(rs); r.append(rp)
    t = OxmlElement('w:t'); t.text = '[%d]' % num; r.append(t); h.append(r)
    return h


TOK = re.compile(r'(\*\*.+?\*\*|//.+?//|##.+?##|\[\d+\])')


def rich(p, text):
    for part in TOK.split(text):
        if not part:
            continue
        if part.startswith('**'):
            add_run(p, part[2:-2], b=True)
        elif part.startswith('//'):
            add_run(p, part[2:-2], i=True)
        elif part.startswith('##'):
            add_run(p, part[2:-2], hl=True)
        elif re.fullmatch(r'\[\d+\]', part):
            p.append(hl_run(int(part[1:-1])))
        else:
            add_run(p, part)


def P(tpl, text):
    p = copy.deepcopy(T[tpl])
    clear_runs(p)
    rich(p, text)
    insert(p)
    return p


def body_(text):
    return P('body', text)


def lead(text):
    return P('h4', text)


def bul(items):
    for it in items:
        P('bul_syn', it)


def retitle(el, text):
    runs = el.findall(qn('w:r'))
    rpr = copy.deepcopy(runs[-1].find(qn('w:rPr'))) if runs else None
    for r in runs:
        el.remove(r)
    for pe in el.findall(qn('w:proofErr')):
        el.remove(pe)
    r = OxmlElement('w:r')
    if rpr is not None:
        r.append(rpr)
    t = OxmlElement('w:t'); t.text = text; t.set(qn('xml:space'), 'preserve'); r.append(t)
    be = el.find(qn('w:bookmarkEnd'))
    if be is not None:
        be.addprevious(r)
    else:
        el.append(r)
    insert(el)


def sub_heading(text):
    return P('h', text)


def rq(refs):
    return ', '.join('[%d]' % n for n in refs)


# ------------------------------------------------------------------ chapter introduction
body_('This chapter reviews the literature on GitOps and ArgoCD that frames the dissertation. It combines established background sources on DevOps, Kubernetes and GitOps with the 25 studies that were assessed in full text in the systematic literature review (SLR) described in Chapter 3. Fifteen of these studies reached the quality threshold and form the synthesis; the other ten are cited as background only and are identified as such. The 25 studies are cited by the reference numbers [18] and [31] to [54], and Table 1a gives the correspondence with the identifiers (S01 to S25) used in Chapter 3. The chapter is organised around the three research questions of the dissertation: RQ1, on the differences between push-based and pull-based delivery in deployment speed and reliability; RQ2, on drift handling, operational effort and scalability; and RQ3, on credential exposure and auditability.')
insert(h1_el)

# ------------------------------------------------------------------ 2.1
body_('DevOps joins development and operations through automation, and continuous integration and continuous delivery (CI/CD) turn every change into a repeatable path from commit to production [22]. The delivery performance of such a path is commonly described by four measures, deployment frequency, lead time for changes, mean time to recovery (MTTR) and change failure rate [23], which Section 2.3 discusses. GitOps extends this practice to the operation of cloud-native systems: Git is the single source of truth for the desired state of infrastructure and applications, and an automated agent keeps the running system aligned with that state [1], [28]. The OpenGitOps principles (version 1.0.0) state that the desired state is declarative, that it is versioned and immutable, that it is pulled automatically by software agents, and that it is continuously reconciled [28]. The declarative API and controller model of Kubernetes [24] make it the natural target platform, and most of the studies reviewed here run on Kubernetes.')
lead('GitOps and Kubernetes: A Synergistic Approach')
body_('Two delivery models are distinguished in the literature. In the push model a CI/CD pipeline builds and tests a change and then applies it to the cluster, so the pipeline holds the cluster credentials and the cluster is corrected only when the pipeline runs. In the pull model an operator running inside the cluster fetches the desired state from Git and applies it, so the credentials stay in the cluster and the operator can also correct drift. Garg et al. [18] review both models for the deployment of machine-learning workloads. Ramadoni et al. [49] adopted the pull model because developers had direct access to the clusters and the rollback of their push-based process was ineffective. Hu and Huo [39] take the pull model to a constrained case, a unidirectional, pull-only synchronisation for aircraft ground servers on isolated networks. Kormaník and Porubän [46] discuss the advantages, disadvantages and limits of combining GitOps with Kubernetes and apply it to build testing pipelines for student assignments.')
lead('ArgoCD: A Key Tool for GitOps Implementation')
body_('ArgoCD runs in the cluster as a set of controllers: an application controller that compares the live state of each application with the state rendered from a Git repository, a repository server that clones and renders the manifests, and an API server for the interface and the command line [3]. A difference is reported as //OutOfSync//; with an automated sync policy the controller applies the Git state and, with self-heal enabled, also reverts out-of-band changes. Every change is recorded in Git with its author, message and timestamp, so the repository is also the audit trail, and a rollback is the selection of a previous revision [3], [49]. The app-of-apps pattern, which this dissertation uses in Chapters 4 and 5, structures several applications and environments from a single root application.')
body_('The way in which ArgoCD notices a change in Git matters for speed. By default it polls each repository every three minutes (120 seconds plus up to 60 seconds of random jitter); the interval can be changed, and a webhook from the Git provider triggers a refresh at once [56]. Flux works in the same way: the source controller fetches each //GitRepository// at the interval declared in the object, and webhook receivers can trigger it earlier [57]. Both tools therefore poll by default and support webhooks, so the detection delay of a pull-based delivery depends on the configuration and not on the tool. This is the reason why the evaluation of this dissertation distinguishes pull-based delivery with the default polling from pull-based delivery with a webhook-triggered refresh.')
body_('In the studies reviewed, ArgoCD is mostly the delivery stage of a longer toolchain. Terraform provisions the infrastructure and ArgoCD reconciles the workloads [33], [38], [52]; Crossplane and OPA Gatekeeper extend the reconciliation to cloud resources and policies [35]; and Jenkins, GitLab CI or GitHub Actions build the artefacts [42], [45], [50].')
lead('Benefits of ArgoCD in Kubernetes Environments')
body_('The benefits attributed to ArgoCD fall into the three areas of the research questions. For RQ1, the empirical studies report faster and less error-prone rollouts than manual or push-based delivery: a new model version is rolled out in 8.9 minutes against 47.5 minutes with manual scripts, with misconfigured deployments falling from 14.2% to 2.5% [52], and a company reports a rise in the deployment success rate from 76% to 94% [51]. For RQ2, drift is reconciled in 1.7 minutes with ArgoCD against 214 minutes under a push pipeline [52], and remediation is faster than with Ansible in two of three drift scenarios [43]. For RQ3, auditability and a smaller exposure of credentials are the benefits most often claimed [18], [35], [39], [49], [51]; in the studies reviewed they are argued from the design and only occasionally measured, for example the median 15 ms that policy admission adds to a request in [35]. The evidence is detailed in the next section.')
lead('Challenges and Best Practices in GitOps Implementation')
body_('The studies also report difficulties. After moving 34 Jenkins controllers to a repository reconciled by ArgoCD, Chirkunov [36] found no statistically detectable change in the support load (6.00 tickets per month before and 4.83 after, p = 0.171), and the intended self-service did not occur because most tickets concerned work outside the configuration layer. Tseradze et al. [51] list legacy infrastructure, the Kubernetes expertise that ArgoCD requires and cultural inertia, and Bobbala [33] reports a high learning curve and governance issues in regulated industries. Ajayi et al. [53] describe the ArgoCD set-up and the definition of role-based access as demanding for novices, and Hu and Huo [39] note that their approach is not validated in heterogeneous multi-machine environments.')
body_('The practices that these studies suggest are gradual adoption and thorough documentation, the pinning of versions (all 204 Jenkins plugins that were previously set to //latest// are now pinned [36]), an independent configuration repository and governance policy per project [51], policy-as-code guardrails [35] and observability of the delivery process [35], [38], [45]. The first of these, the pinning of versions, is also a requirement of the reproducibility of this dissertation\'s experiments.')

# ------------------------------------------------------------------ 2.2
insert(keep['rel'])
body_('Of the 25 studies assessed in full text, 15 passed the quality threshold: eight are empirical studies [34], [35], [36], [39], [40], [41], [43], [52], six are case studies [33], [38], [49], [50], [51], [54] and one is a review [53]. ArgoCD is the GitOps tool of 12 of them. Flux is the tool of [39] and is compared with ArgoCD in [41] and [53], whereas [34] uses its own synchronisation engine and [40] uses scheduled Ansible runs. Table 1a lists all 25 studies, with the reference number, the tool, the type of evidence and how each is used in this chapter.')
rows1a = []
for o in FT2:
    sid = o['id']
    use = {'Included': 'Synthesis', 'Included (flag)': 'Synthesis (flagged)', 'Excluded (quality)': 'Background (quality)', 'Excluded (EC6)': 'Background (scope)', 'Excluded (quality, EC6)': 'Background (quality)'}[o['verdict']]
    rows1a.append([sid, '[%d]' % REF[sid], '%s, %d' % (AUTH[sid], o['year']), o['tool'].replace('Argo CD', 'ArgoCD'), o['eval'], use])
table(['ID', 'Ref.', 'First author, year', 'GitOps tool', 'Evidence', 'Use here'], rows1a, [1.0, 1.0, 3.3, 4.2, 2.8, 3.0], aligns=['center', 'center', 'left', 'left', 'left', 'left'], sz=7)
caption('cap_tab', '1a', 'Studies of the systematic review cited in this chapter and their reference numbers')
body_('Two of the studies were selected as the case studies of this chapter because they are the closest to the research questions of this dissertation. Tseradze et al. [51] document the adoption of ArgoCD in a company, with before and after metrics that cover deployment success, recovery, drift, rollback and effort. Ghosh et al. [41] is the only study that benchmarks ArgoCD against Flux with a reproducible method, and it also measures the overhead of the operators. The other studies follow, grouped by research question.')

# ---- case study 1: S22
retitle(keep['cs1'], 'Case Study: GitOps Adoption with ArgoCD in a Georgian Company')
lead('Context:')
body_('Tseradze et al. [51] study the introduction of GitOps with ArgoCD and pull-based deployment in a company in Georgia, which was completed in October 2024, and complement it with a case of a Georgian technology start-up. Before the change, a rollback required both the inspection of the code and direct intervention in the system. The paper also reviews the operation of GitOps in start-ups, large enterprises and regulated sectors such as banking and healthcare, and compares it conceptually with traditional CI/CD models.')
lead('Method:')
bul([
    '**Design:** a mixed-methods case study that combines quantitative operational metrics with qualitative interviews.',
    '**Data sources:** five interviews with employees in DevOps, development, project management and technical leadership; ArgoCD synchronisation logs, Git commit histories, CI/CD pipeline records, incident archives and GitHub pull request metrics.',
    '**Period:** data were collected between September 2024 and February 2025, which the authors describe as an observation period of about four to five months.',
])
lead('Results:')
rows1b = [['Deployment success rate', '76%', '94%', 'CI/CD logs'],
          ['Mean time to recovery (MTTR)', '2.5 hours', '30 minutes', 'Incident tracking system'],
          ['Configuration drift incidents', '15', '2', 'ArgoCD audit logs'],
          ['Rollback duration', 'about 1 hour', 'about 5 minutes', 'Git commit history'],
          ['Pull request review time', '45 minutes', 'about 1 minute', 'GitHub Insights'],
          ['New-member onboarding time', '2.8 working days', 'about 1 working day', 'Internal metrics']]
table(['Metric', 'Before GitOps', 'After GitOps', 'Data source'], rows1b, [5.0, 3.2, 3.4, 3.8], aligns=['left', 'center', 'center', 'left'], sz=8.5)
caption('cap_tab', '1b', 'Operational metrics before and after the adoption of GitOps with ArgoCD (Table 6 of [51])')
bul([
    '**Predictability:** changes are reviewed in advance and executed only through Git commits, which makes deployments controlled and reproducible.',
    '**Fewer incidents:** configuration drift incidents fell from 15 to 2, which the authors read as better synchronisation between desired and actual state.',
    '**Faster rollback:** the system is restored by reverting to a previous Git commit instead of inspecting code and intervening on the system.',
    '**Governance:** each project keeps an independent configuration and repository-specific policy, which prevents unintended cross-project impact. In the start-up, ArgoCD with Kustomize overlays, secrets encrypted with Mozilla SOPS and GitHub Actions reduced delays and improved the consistency and reliability of deployments, although this second case is reported only qualitatively.',
])
lead('Limitations:')
body_('The authors acknowledge the small interview sample, the short observation period, legacy infrastructure, the Kubernetes expertise needed to manage ArgoCD and the cultural resistance to formal change management. In addition, the metrics are before and after values from one organisation, without a control group or statistical tests, and they are reported by the study team itself. The study scored 4.0 out of 6 in the quality assessment (Table 2f).')
lead('Relevance to this research:')
body_('The case maps onto the research questions: deployment success rate, MTTR and rollback duration relate to RQ1, the drift incidents counted from ArgoCD audit logs, the pull request review time and the onboarding time relate to RQ2, and the use of Git commits as the only path of change relates to the audit trail of RQ3. It compares the pull-based ArgoCD workflow with the previous way of working, but it does not separate push-based GitOps from manual deployment. The controlled side-by-side evaluation of push-based and pull-based delivery on identical clusters carried out in this dissertation complements it.')

# ---- case study 2: S11
retitle(keep['cs2'], 'Case Study: Benchmarking ArgoCD, FluxCD and ConfigSync')
lead('Context:')
body_('Ghosh et al. [41], from Digital Catapult in the United Kingdom, benchmark three GitOps operators, ArgoCD, FluxCD and ConfigSync, in the context of intent-based networking. Their orchestration platform uses Nephio, which captures an intent as Kubernetes configuration and hands it to a GitOps operator for deployment. The authors had met limitations of ConfigSync in earlier work and therefore wanted a quantitative baseline for the choice of operator.')
lead('Method:')
bul([
    '**Test bed:** a GitLab repository as the single source of truth and a K3s cluster (through K3d) on a host with two sockets of four cores at 4.2 GHz and 16 GB of memory, with a lightweight Nginx application as workload.',
    '**Procedure:** a four-phase loop in which the desired state is pushed to Git, reconciler objects are created for the tool under test, the metrics are measured and the cluster is cleaned so that the load does not accumulate. Each experiment is repeated 20 times.',
    '**Test cases:** a single application scaled from 1 to 100 replicas, up to 90 applications deployed concurrently, and the latency of Nephio\'s intent processing.',
    '**Metrics:** time to push to Git, reconciliation time, deployment time, time until the workload is healthy, and CPU and memory use of the reconcilers.',
])
lead('Results:')
rows1c = [['Time to push to Git', 'about 1 s', 'about 1 s', 'about 1 s'],
          ['Reconciliation time, single application (median)', '0.5 to 0.8 s', '0.5 to 5 s', '0.8 to 8 s, fluctuating'],
          ['Deployment time, single application', 'median about 0.2 s up to 50 replicas, then rising to about 10 s', 'converges with ArgoCD at higher replica counts', 'converges with ArgoCD at higher replica counts'],
          ['Concurrent deployment, 50 or more applications', 'equal to the other tools', 'equal to the other tools', 'equal to the other tools'],
          ['Median CPU use, multi-application', '150 to 750 millicore', '1 to 250 millicore', '120 to 1900 millicore'],
          ['Median memory use, multi-application', 'about 520 MB', 'about 120 MB', 'up to 8 GB at 90 applications'],
          ['Consistency of the results', 'consistent', 'consistent', 'less deterministic']]
table(['Measure', 'ArgoCD', 'FluxCD', 'ConfigSync'], rows1c, [4.6, 3.6, 3.4, 3.8], aligns=['left', 'left', 'left', 'left'], sz=8)
caption('cap_tab', '1c', 'Results of the benchmark of three GitOps operators (Section IV of [41])')
bul([
    'ArgoCD and FluxCD are more consistent than ConfigSync, and ArgoCD is slightly faster in reconciliation and in its interface with the cluster. FluxCD is the least resource-intensive: its median memory is about 120 MB against about 520 MB for ArgoCD, whose CPU use is also higher but settles towards the level of FluxCD above about 40 concurrent applications. ConfigSync is the heaviest, up to 8 GB of memory at 90 applications, because it creates a separate root-reconciler object for each application.',
    'The time to push to Git (about 1 s) does not depend on the tool, and Nephio\'s intent processing adds a mean of 17.6 to 23.9 s per intent, which is much larger than the reconciliation times of the operators.',
])
lead('Limitations:')
body_('Only a homogeneous Nginx workload was deployed on a single test bed, so the results do not cover heterogeneous applications, and the paper has no section on threats to validity. The paper is also not fully consistent: Section IV reports ArgoCD as slightly faster and FluxCD as lighter, and the summary of the resource results calls the memory footprints similar although the medians reported are 120 MB and 520 MB, whereas the summary of the findings states that FluxCD is more compute-intensive but faster than ArgoCD. The numbers of Section IV are therefore used here, the difference in latency between ArgoCD and FluxCD should be read as small, and the clear result is the weaker determinism and much higher resource use of ConfigSync. The study scored 4.5 out of 6 in the quality assessment.')
lead('Relevance to this research:')
body_('The study relates to RQ2, because it measures the overhead of the operator as the number of applications grows, and to RQ1, because it decomposes the delivery time into stages (push to Git, reconciliation, deployment, health), as this dissertation decomposes the time from commit to ready workload. It supports the choice of ArgoCD as a pull-based operator on performance grounds: its reconciliation latency is among the lowest, but its overhead is higher than that of FluxCD, with about 520 MB of memory, which is acceptable but not negligible on a 16 GB workstation that also runs three KIND clusters. The evaluation of this dissertation therefore measures the overhead of ArgoCD. The study measures reconciliation after a push to Git and does not examine the delay with which a change is noticed, which depends on polling or webhooks (Section 2.1).')

# ---- other studies
retitle(keep['cs3'], 'Evidence on Speed, Reliability, Drift, Effort and Security from Other Studies')
lead('Deployment speed and reliability (RQ1):')
body_('Thason [52] deploys custom language models on GPU clusters with Terraform and ArgoCD and compares the rollout of a new model version with manual scripting and with a CI push pipeline: ArgoCD took 8.9 ± 2.4 minutes against 47.5 ± 12.4 minutes for manual scripts (81% faster) and was 58% faster than the push pipeline, while misconfigured deployments fell from 14.2% to 2.5%. It is the only study that measures a pull-based rollout against a push-based pipeline. Ahuja [34] reports a deployment time of 12 s instead of 180 s, an error rate of 1% instead of 15% and a consistency of 100% against 75% for manual deployment, but with an own synchronisation engine on local kind clusters and not with ArgoCD or Flux. Senthilkumar et al. [38] and Thota [54] report before and after values for microservice applications (errors per release from 7-9 to 2-3 and rollback from 15-20 minutes to 2-3 minutes in [38]; update deployment time 45% shorter (45 to 25 minutes) and downtime 40% lower in [54], where the comparison is between a monolith and the microservices managed with GitOps, so that the effect of ArgoCD is confounded with the architecture), but without a description of the measurement protocol. Bobbala [33] reports a 50% reduction in provisioning time against a control set-up, in which ArgoCD is one component with Terraform and Helm. Reliability under injected faults is hardly studied: Shrestha and Nur Ali [43] inject a misconfiguration (a replica count of zero) and measure how fast it is found and remedied, but no study measures how often a pipeline reports success while the cluster has not converged.')
body_('The most careful measurement of an ArgoCD migration is the longitudinal study of Chirkunov [36], who combined ticket and merge-request data over two years and shares the dataset. It reports that all 204 plugins moved from //latest// to pinned versions and that the slow tail of change latency moved from months to hours, whereas the median lead time of 34 days (tickets) and 36 s (merge requests) is measured with two incommensurable instruments and is not a ratio. The support load did not change and self-service did not occur, which is a useful counterweight to the positive results of the other studies.')
lead('Drift detection, self-healing and recovery (RQ2):')
body_('Shrestha and Nur Ali [43] compare GitOps with ArgoCD against Ansible in three scenarios on one application. In the misconfiguration scenario the discovery was about 70 s faster and the remedy considerably faster with ArgoCD, because of the automated rollback; in the dependency-update scenario the remedy took 30 s, almost a minute less than with Ansible; and in the network-drift scenario both approaches behaved alike (discovery of about 8 minutes), because both depended on manual intervention. Thason [52] measures how long an out-of-band change persists: 214 ± 96 minutes under the push pipeline against 1.7 ± 0.6 minutes with ArgoCD self-healing. Perumal [35] separates two classes of drift. For Kubernetes resources, ArgoCD\'s self-healing with the default refresh gives a 95th percentile of about 125 s for detection and 260 s for remediation. For cloud resources managed through Crossplane, the polling interval is decisive: with a 10-minute poll only 31% of the drift events are remediated within a five-minute objective, against 98% with a one-minute poll and 97% with an event-assisted adaptive strategy that halves the provider reads. This shows that the configuration of the detection loop matters for efficiency.')
body_('Two studies show that self-healing does not depend on a particular tool. Seshagiri et al. [40] reach a mean time to repair of 2.3 minutes, full compliance restoration and a CPU use below 5% with scheduled Ansible runs against a Git baseline on laboratory virtual machines, which is a polling loop and not a pull-based controller. Hu and Huo [39] use Flux in a pull-only set-up and report 92.3 ± 2.1% manifest alignment under 30% packet loss and a rollback latency of 41.2 ± 4.6 s. Ramadoni et al. [49] test ArgoCD qualitatively on a three-node cluster: a manual change appears as //OutOfSync// and a rollback is made by selecting a Git revision, but no timings are given.')
lead('Operational effort and scalability (RQ2):')
body_('Operational effort is reported mostly as before and after values from single organisations: pull request review time and onboarding time [51], support tickets [36], and errors per release and rollback time [38]. None of the studies counts the manual actions that a scenario requires or the files changed per release. Scalability of the delivery mechanism is measured only by Ghosh et al. [41], up to 90 concurrent applications and for the operators among them, and by Ahuja [34] for multi-cluster deployment with an own engine; the scaling reported in [52] is that of the hosted service (12 replicas, 90% scaling efficiency) and not that of the delivery.')
lead('Credential exposure and auditability (RQ3):')
body_('Security is the motive of several studies but is rarely measured. Ramadoni et al. [49] start from the problem that developers can access and change the clusters directly, and Hu and Huo [39] combine pull-only synchronisation with signatures and software bills of materials on isolated networks. Perumal [35] adds policy-as-code with OPA Gatekeeper and measures its cost (a median of about 15 ms per request). Tseradze et al. [51] argue that Git commit-based control supports auditing and regulatory compliance in banking, and Ajayi et al. [53] note that ArgoCD and Flux both need careful access control and policy set-up. No study inventories the credentials that each delivery model stores outside the cluster or compares the audit evidence of the two models.')
rows1d = [
    ['RQ1', '[52]', 'LLM hosting; ArgoCD against manual scripts and a CI push pipeline', 'Rollout 8.9 ± 2.4 min against 47.5 ± 12.4 min (manual) and 58% faster than push; misconfigured deployments 14.2% to 2.5%'],
    ['RQ1', '[34]', 'Own GitOps sync engine on kind clusters, against manual deployment', 'Deployment time 180 s to 12 s; error rate 15% to 1%; consistency 100% against 75%'],
    ['RQ1', '[38]', 'E-commerce microservices; Terraform, ArgoCD, GitHub Actions', 'Errors per release 7-9 to 2-3; rollback 15-20 min to 2-3 min (narrative)'],
    ['RQ1', '[54]', 'Monolith to microservices on AWS with ArgoCD (before: monolith)', 'Update deployment time 45 to 25 min (-45%); downtime -40%; confounded with the move to microservices'],
    ['RQ1', '[33]', 'Platform engineering model (Terraform, Helm, ArgoCD) against a control set-up', 'Provisioning time -50%; better deployment frequency and recovery time'],
    ['RQ1', '[51]', 'Georgian company, before and after', 'Deployment success 76% to 94%; MTTR 2.5 h to 30 min'],
    ['RQ2', '[43]', 'ArgoCD against Ansible, three drift scenarios', 'Remedy faster with ArgoCD in two scenarios (30 s, almost 1 min faster than Ansible, in the dependency update); equal for network drift'],
    ['RQ2', '[52]', 'Out-of-band change, ArgoCD against a push pipeline', 'Drift persists 1.7 ± 0.6 min against 214 ± 96 min'],
    ['RQ2', '[35]', 'ArgoCD self-healing and Crossplane; 600 drift events on 500 resources', 'Kubernetes drift: p95 detection about 125 s, remediation about 260 s; cloud drift within 5 min: 31% (10-min poll), 98% (1-min poll)'],
    ['RQ2', '[40]', 'Scheduled Ansible runs on lab VMs (not a pull-based controller)', 'MTTR 2.3 min; 100% compliance restoration; CPU below 5%'],
    ['RQ2', '[39]', 'FluxCD, pull-only synchronisation, aircraft ground servers', 'Manifest alignment 92.3 ± 2.1% under 30% packet loss; rollback latency 41.2 ± 4.6 s'],
    ['RQ2', '[51]', 'Georgian company, before and after', 'Drift incidents 15 to 2; rollback about 1 h to about 5 min; PR review 45 min to about 1 min'],
    ['RQ2', '[36]', '34 Jenkins controllers at a fintech company, two years', 'Plugins pinned 204 of 204; support load unchanged (6.00 to 4.83 tickets/month, p = 0.171); change latency measured with two different instruments'],
    ['RQ2', '[41]', 'ArgoCD, FluxCD, ConfigSync on K3s, up to 90 applications', 'Median CPU 150-750 millicore (ArgoCD), 1-250 (FluxCD), 120-1900 (ConfigSync); equal latency from 50 applications'],
    ['RQ3', '[35]', 'Policy-as-code (OPA Gatekeeper) in front of Crossplane claims', 'Median admission overhead about 15 ms per request'],
]
table(['RQ', 'Ref.', 'Setting and baseline', 'Reported result'], rows1d, [1.0, 1.1, 6.0, 7.3], aligns=['center', 'center', 'left', 'left'], sz=7.5)
caption('cap_tab', '1d', 'Quantitative results reported by the empirical and case studies, by research question')
lead('Push-based against pull-based delivery:')
body_('The comparison that is central to this dissertation is rarely studied. Only Thason [52] measures it and does so in one domain (LLM hosting), and Ramadoni et al. [49] test the pull model qualitatively. Garg et al. [18] review the two models conceptually, and Hu and Huo [39] use the pull model because the network design requires it. The evidence from [52] favours the pull model in rollout time and in the persistence of drift, but one study in one domain cannot be generalised, and its pull-based rollout is not separated into the time to notice the change and the time to apply it.')
lead('Evidence below the quality threshold:')
body_('Several studies that mention ArgoCD are useful as background but do not provide evidence, because they scored below 3 out of 6 in the full-text assessment. Suri [31] and Lakhnakiya [32] present reference architectures for financial institutions and multi-cloud environments, with ArgoCD for audit trails and rollback, and report DORA-style gains (for example a 45% lower change failure rate and an 85% lower MTTR in [32]) without describing the set-up or the data. Kurrewar et al. [42], Saikiran Reddy et al. [44] and Shrestha and Ray [45] describe pipelines or installations with ArgoCD, Helm, Jenkins and GitHub Actions, without measurements or with qualitative load tests only, and Gupta et al. [48] is an installation walkthrough for Flux. Kormaník and Porubän [46], Koren et al. [47] and Garg et al. [18] are overviews or domain applications (education, manufacturing and MLOps). Şermet and Adak [37] benchmark a DevOps toolchain that includes ArgoCD across three cloud providers, but ArgoCD is only one component and its efficiency is not isolated.')

# ---- practitioner reports (original three cases, condensed; sources to be verified by the owner)
sub_heading('Practitioner Reports Outside the Systematic Review')
body_('Three further reports were identified outside the systematic search. They are kept as context, because they describe ArgoCD in practice, but they do not provide a measurement protocol. ##The assistant could not verify the three sources (only the abstract of [11] is accessible; [12] was not found in the repository of the university; [13] is on a platform that blocks access). The author must check each against its full text and delete the report that cannot be confirmed, together with its figures.##')
body_('**Financial services company.** Chittibala [11] describes a financial services company that suffered from inconsistent environments, manual and error-prone deployment workflows and little visibility of application state. After adopting GitOps with ArgoCD, which keeps the cluster aligned with the declarative state in Git, the report attributes to the change fewer manual interventions, a higher deployment frequency (Figure 5), better security through pull request review, and less downtime through automated rollback.')
insert(keep['f5p']); insert(keep['f5c'])
body_('**Distributed Systems Laboratory at UFCG.** A bachelor thesis [12] installed ArgoCD on a kubeadm cluster of the Laboratory of Distributed Systems at the Federal University of Campina Grande to keep the desired and actual state of the applications aligned. It reports more consistent updates and fewer errors, but, as the author states, no specific measurements were made. The difficulties were network configuration during the installation and the learning curve of GitOps and ArgoCD.')
body_('**Apache Airflow on AKS.** Mukaj [13] describes a data-engineering team that provisioned an Azure Kubernetes Service cluster with Terraform, deployed Apache Airflow with Helm charts and used ArgoCD to synchronise the changes from Git (Figures 6 and 7). Git served as the source of truth for tracking and reverting changes. The scalability and high availability reported belong to Kubernetes itself and are not effects of ArgoCD.')
insert(keep['f6p']); insert(keep['f6c']); insert(keep['f7p']); insert(keep['f7c'])

sub_heading('Summary of the Related Work')
body_('The two case studies and the other studies lead to four observations, which Figure 7a recaps for the two case studies.')
bul([
    'Where ArgoCD is measured against manual delivery, the improvements are large: rollouts are 81% faster [52], recovery is 80% shorter and rollback about 92% shorter [51]. Against a push-based pipeline, only one study provides a number [52].',
    'Drift is corrected within minutes when a reconciliation loop is active, and the detection time depends on the refresh or polling interval [35], [56]. The benefit over Ansible is clear for rollback and remediation but not for every drift type [43].',
    'ArgoCD and FluxCD are close in latency, and the difference between them is smaller than the difference to ConfigSync [41]. The results are tied to specific workloads (an Nginx application, LLM hosting, a Jenkins estate) and to different metrics, so they cannot be combined quantitatively.',
    'The positive results are not universal. The longitudinal study [36] finds no change in the support load, and most of the favourable figures come from single organisations or from studies of low methodological quality.',
])
picture('fig_ch2_cases.png', 16.0)
caption('cap_fig', '7a', 'Reported results of the two case studies: (a) relative reduction of five operational metrics after adopting GitOps with ArgoCD [51]; (b) and (c) range of the median reconciliation time and of the median CPU use of three GitOps operators [41]')

# ------------------------------------------------------------------ 2.3 comparative overview
insert(keep['cmp'])
body_('Although this dissertation evaluates ArgoCD as the pull-based GitOps operator, the choice has to be placed in the tooling landscape. The literature compares ArgoCD, Flux and, less often, Jenkins X, which is pipeline-centric and a project of the Continuous Delivery Foundation and not of the CNCF [58], and Weaveworks tooling. The direct evidence is small: only Ghosh et al. [41] measure ArgoCD against Flux, and Ajayi et al. [53] compare the tools qualitatively from secondary sources. Table 1e collects what these studies and the documentation of the two tools report.')
rows1e = [
    ['Change detection', 'polls Git every 3 min by default (120 s plus up to 60 s jitter); accepts webhooks', 'polls each GitRepository at the interval set in the object; accepts webhooks through receivers', '[56], [57], documentation'],
    ['Reconciliation time, single application', '0.5 to 0.8 s', '0.5 to 5 s', '[41], measured'],
    ['CPU use, concurrent multi-application deployment', '150 to 750 millicore, settling towards the level of FluxCD above about 40 applications', '1 to 250 millicore (lowest)', '[41], measured'],
    ['Median memory use, concurrent multi-application deployment', 'about 520 MB', 'about 120 MB (lowest)', '[41], measured'],
    ['Consistency', 'consistent', 'consistent', '[41], measured'],
    ['Large and multi-cluster estates', 'reported as suited to large and complex clusters; performance depends on cluster type and configuration', 'performs well in small and medium environments; reported to lag ArgoCD in complex multi-cluster set-ups', '[53], qualitative, from secondary sources'],
    ['Usability and set-up', 'set-up and role-based access are demanding for novices; no advanced monitoring of its own', 'user-friendly, active community; fewer advanced functions', '[53], qualitative'],
    ['Security', 'needs careful definition of access control and policies', 'needs additional measures for access and policy enforcement', '[53], qualitative'],
    ['Constrained environments', 'not examined', 'used with pull-only, unidirectional synchronisation on isolated networks', '[39], empirical'],
    ['Studies of the synthesis that use the tool', '12 of 15', '1 as the only tool [39]; 2 in comparisons [41], [53]', 'Chapter 3'],
]
table(['Aspect', 'ArgoCD', 'FluxCD', 'Source and type'], rows1e, [3.4, 4.7, 4.7, 2.6], aligns=['left', 'left', 'left', 'left'], sz=7.5)
caption('cap_tab', '1e', 'ArgoCD and FluxCD in the literature reviewed')
body_('The measured evidence shows ArgoCD and FluxCD to be close in latency, with ArgoCD slightly faster in reconciliation in the body of [41] and FluxCD lighter in CPU and memory use, while ConfigSync is heavier and less deterministic. The qualitative evidence [53] associates ArgoCD with large, automated and multi-cluster set-ups, at the price of a more demanding set-up, and Flux with simplicity. The remaining Flux studies are either a constrained-network application [39] or an installation walkthrough that did not reach the quality threshold [48], which uses the older //fluxctl// client. The table of tool features used in earlier versions of this section was replaced by this evidence-based comparison, because most of its entries could not be traced to a source and its statement that ArgoCD is event-driven and Flux polling-based is not correct: both poll by default and both accept webhooks.')
body_('ArgoCD was selected for this study for four reasons. First, it is the tool of 12 of the 15 studies of the synthesis, so the claims that this dissertation tests are mostly about ArgoCD. Second, ArgoCD and Flux are both CNCF graduated projects, so the choice does not depend on project maturity. Third, ArgoCD offers native multi-cluster management, which the studies associate with large estates [53]. Fourth, the app-of-apps pattern directly supports the multi-environment governance requirements that are central to this research. Its reconciliation latency is also among the lowest in the one direct benchmark [41].')
body_('The DORA metrics [23], that is deployment frequency, lead time for changes, mean time to recovery (MTTR) and change failure rate, provide the measurement foundation for the efficiency improvements investigated in this study. The 2018 State of DevOps report [55] describes elite performers as organisations that deploy on demand, with a lead time for changes under one hour, a time to restore service under one hour and a change failure rate between 0% and 15%; later editions of the report use a different lead-time threshold, so the thresholds depend on the edition. The results of this dissertation\'s evaluation are interpreted against the 2018 benchmark in Chapter 7. Several of the studies reviewed already use these measures, such as deployment frequency and time to recover [33], change failure rate and MTTR [32], and MTTR and deployment success rate in [51], which supports their use as the common vocabulary of the evaluation.')

# ------------------------------------------------------------------ 2.4 gaps
retitle(keep['fut'], 'Research Gaps and Opportunities')
body_('The synthesis points to gaps in the evidence. The first seven correspond to the objectives of this dissertation and are addressed in Chapters 4 to 6; the eighth concerns the quality of the evidence; the last three are opportunities that lie beyond its scope.')
bul([
    '**Controlled push-based against pull-based comparison (RQ1).** Only one study measures it [52], in one domain, and another tests it qualitatively [49]. This dissertation compares push-based delivery and pull-based delivery with ArgoCD on identical Kubernetes clusters, applications and automation.',
    '**Change detection (RQ1).** ArgoCD polls every three minutes by default and accepts webhooks [56]. Detection depends on the polling interval in the drift study [35] and [41] measures reconciliation after the push, but, as far as the full-text assessment shows, no study compares default polling with webhook-triggered refresh for the end-to-end delivery time. The evaluation therefore reports pull-based delivery with polling and with a webhook-triggered refresh, next to push-based delivery.',
    '**Reliability under faults (RQ1).** Fault injection is limited to a misconfiguration [43] and to drift [35], [40]. No study measures the rate at which a pipeline reports success without the cluster having converged, nor the share of faults that are contained without manual action. The evaluation injects a faulty image, an invalid manifest and a transient API outage.',
    '**Drift detection and recovery (RQ2).** Drift correction is compared with Ansible or manual scripts [43], [40] and with one push pipeline [52], and the detection time depends on the refresh interval [35]. The evaluation measures the detection and recovery time of drift (scale, edit, delete) in each delivery model.',
    '**Operational effort (RQ2).** Effort is reported as before and after values of single organisations [36], [38], [51]. No study counts the manual actions per scenario, the files and lines changed per release or the steps needed to roll back. The evaluation counts them.',
    '**Scalability and overhead of the delivery mechanism (RQ2).** Only [41] measures the overhead of the operators with the number of applications, and it compares tools, not delivery models. The evaluation measures the delivery time and the CPU and memory of the delivery mechanism with 3, 5 and 10 applications.',
    '**Credential exposure and auditability (RQ3).** Security claims are argued from the design [18], [39], [49], [51]; no study inventories the credentials and privileges that each delivery model stores outside the cluster, or compares the audit evidence. The evaluation provides such an inventory.',
    '**Methodological quality and artefacts.** Only one study scores 6 out of 6 [36]; threats to validity are rarely discussed and data are rarely shared. This dissertation reports its threats to validity (Chapter 8), includes the scripts, workflows and manifests in the appendices and releases the raw data.',
])
body_('Beyond these gaps, the literature points to three directions for the evolution of GitOps, which are outside the scope of this dissertation and are discussed again in Chapter 8:')
bul([
    '**GitOps and non-Kubernetes environments:** there is an opportunity to develop an open-source tool that implements GitOps in smaller applications where Kubernetes is not essential, and the use of GitOps in these environments needs more documentation and input from development teams [15].',
    '**Hybrid GitOps models:** it is important to investigate how GitOps and traditional methods can be combined in hybrid environments that contain legacy systems and modern cloud-native infrastructure [14], [16], [17].',
    '**Integration with AI and machine learning:** AI can support predictive analytics and intelligent automation, for example the AI assistant that checks code and suggests tests in [38], the LLM-hosting platform of [52] and the machine-learning deployment pipelines reviewed in [18]. The evidence on Portuguese-language studies is also thin: the only one in the synthesis [50] is a qualitative case study.',
])

# ------------------------------------------------------------------ references [31]-[58]
ref30 = find('[30]', i_ch3, 'Normal')
anchor = ps[ref30]._p
tpl_ref = copy.deepcopy(ps[find('[1]', i_ch3, 'Normal')]._p)
bid = [9500]
for n in sorted(REFS):
    pre, venue, post = REFS[n]
    p = copy.deepcopy(tpl_ref)
    for ch in list(p):
        if ch.tag != qn('w:pPr'):
            p.remove(ch)
    bid[0] += 1
    bs = OxmlElement('w:bookmarkStart'); bs.set(qn('w:id'), str(bid[0])); bs.set(qn('w:name'), '_ref_%d' % n); p.append(bs)
    add_run(p, '[%d]' % n)
    be = OxmlElement('w:bookmarkEnd'); be.set(qn('w:id'), str(bid[0])); p.append(be)
    r = OxmlElement('w:r'); r.append(OxmlElement('w:tab')); p.append(r)
    add_run(p, pre); add_run(p, venue, i=True); add_run(p, post)
    for r in p.findall(qn('w:r')):
        rpr = r.find(qn('w:rPr'))
        if rpr is None:
            rpr = OxmlElement('w:rPr'); r.insert(0, rpr)
        rf = OxmlElement('w:rFonts')
        for k in ('ascii', 'hAnsi', 'eastAsia', 'cs'):
            rf.set(qn('w:' + k), 'Calibri')
        rpr.insert(0, rf)
    anchor.addnext(p)
    anchor = p
print('chapter 2 rebuilt; references added:', len(REFS))
