#!/usr/bin/env python3
"""Thesis-ready tables (tables.md) for the platform and monitoring layers (spec 008), generated from the raw files of an evidence directory.

Inputs: checks.tsv, applications.csv, charts.csv, order (raw/<env>-final-applications.json + raw/<env>-samples.tsv), converge.csv, gateway.csv, https.csv, observe.csv, footprint.csv,
host.csv, routes.csv, httproutes.csv, negative.csv, idempotence.csv, raw/<env>-final-appprojects.json, raw/{static-checks,static-selftest,verify-charts*,quality-gates,parity}.log, raw/changed-files.tsv, raw/known-failures-*.txt, env-manifest.json. Nothing is typed by hand (constitution principle VII). Tables whose input is
absent are skipped.

usage: platform_evidence_tables.py EVIDENCE_DIR
"""
import csv
import json
import pathlib
import re
import statistics
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import platform_probe  # noqa: E402

ENVS = ("dev", "qa", "prod")


def read_csv(path):
    p = pathlib.Path(path)
    if not p.exists():
        return []
    with p.open(newline="") as f:
        return list(csv.DictReader(f))


def table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def kinds(lst):
    return len(lst or [])


def lines_of(path):
    p = pathlib.Path(path)
    return p.read_text(errors="replace").splitlines() if p.exists() else []


def last(path):
    ls = [x for x in lines_of(path) if x.strip()]
    return ls[-1].strip() if ls else "-"


def group_of(path):
    """The part of the repository a changed file belongs to (the first path element, two for apps/ and infrastructure/)."""
    parts = path.split("/")
    return "/".join(parts[:2]) if parts[0] in ("apps", "infrastructure", "docs", "specs") and len(parts) > 2 else parts[0]


def static_tables(raw, add):
    """The offline evidence: static checks and their self-test (E10), chart digests and parity (E2), what was removed and the ratchet (E8). Inputs: raw/*.log, changed-files.tsv, known-failures-*.txt."""
    sc, st = lines_of(raw / "static-checks.log"), lines_of(raw / "static-selftest.log")
    if sc and st:
        detected = sum(1 for x in st if x.startswith("ok") and x.endswith("is detected"))
        failed_st = sum(1 for x in st if x.startswith("FAIL"))
        vt, vs = lines_of(raw / "verify-charts-test.log"), lines_of(raw / "verify-charts-selftest.log")
        add("The offline checks, run on the committed tree before any cluster was created (their output is in `raw/`): the static checks of the repository, the deliberate drifts (mutations) of their self-test that were detected, the tests of `argocd/verify-charts.sh` and the drifts of those tests.",
            table(["Check", "Result"], [["static checks (`static-checks.sh`)", f"{sum(1 for x in sc if x.startswith('ok'))} ok, {sum(1 for x in sc if x.startswith('FAIL'))} failed; {last(raw / 'static-checks.log')}"],
                                        ["self-test of the static checks", f"{detected} drifts detected, {failed_st} failed"],
                                        ["tests of the chart verification (`verify_charts_test.py`)", (next((x for x in vt if x.startswith("Ran ")), "-") + ", " + last(raw / "verify-charts-test.log")) if vt else "-"],
                                        ["self-test of those tests", f"{sum(1 for x in vs if x.startswith('ok') and 'is caught' in x)} drifts caught, {sum(1 for x in vs if x.startswith('FAIL'))} failed" if vs else "-"],
                                        ["quality gates (`scripts/ci/quality_gates.py`)", re.sub(r"; report: .*$", "", last(raw / "quality-gates.log"))]]),
            "`raw/static-checks.log`, `raw/static-selftest.log`, `raw/verify-charts-test.log`, `raw/verify-charts-selftest.log`, `raw/quality-gates.log`")
    vc = [x for x in lines_of(raw / "verify-charts.log") if x.startswith("CHART ")]
    if vc:
        rows = []
        for x in vc:
            p = x.split()
            rows.append([p[1], p[2], p[3].replace("sha256=", "")[:16] + "...", " ".join(p[4:]).strip("()")])
        add("The pinned charts downloaded and compared with the SHA-256 of `versions.env` (`argocd/verify-charts.sh`; ArgoCD itself cannot verify a digest, decision D2).",
            table(["Chart", "Version", "SHA-256 (first 16)", "Result"], rows) + f"\n\n{last(raw / 'verify-charts.log')}", "`raw/verify-charts.log`")
    if lines_of(raw / "parity.log"):
        add("Parity with the push repository: every file listed in `scripts/parity-files.txt` is byte-identical in both repositories.", table(["Result"], [[last(raw / "parity.log")]]), "`raw/parity.log`")
    changed = [x.split("\t", 1) for x in lines_of(raw / "changed-files.tsv") if "\t" in x]
    if changed:
        base = last(raw / "base-commit.txt")[:9]
        groups = {}
        for status, path in changed:
            g = groups.setdefault(group_of(path), {"A": 0, "M": 0, "D": 0})
            g[status[0]] = g.get(status[0], 0) + 1
        rows = [[g, c["A"], c["M"], c["D"]] for g, c in sorted(groups.items(), key=lambda kv: (-kv[1]["D"], kv[0]))]
        total = [sum(r[i] for r in rows) for i in (1, 2, 3)]
        before = [x for x in lines_of(raw / "known-failures-before.txt") if x.strip() and not x.startswith("#")]
        after = [x for x in lines_of(raw / "known-failures-after.txt") if x.strip() and not x.startswith("#")]
        add(f"What this change added, modified and removed, by part of the repository, against the merge base `{base}` (`git diff --name-status`): the legacy parts that duplicated the platform and the monitoring (decision D9) are gone.",
            table(["Part", "Added", "Modified", "Removed"], rows + [["**total**", *total]]), "`raw/changed-files.tsv`")
        add("The ratchet of the quality gates (`.quality-gates/known-failures.txt`): the known failures of the baseline before and after, by gate. It never grows.",
            table(["Gate", "Before", "After"], [[g, sum(1 for x in before if x.split("\t")[0] == g), sum(1 for x in after if x.split("\t")[0] == g)] for g in sorted({x.split("\t")[0] for x in before + after})] + [["**total**", len(before), len(after)]]),
            "`raw/known-failures-before.txt`, `raw/known-failures-after.txt`")


def main(d):
    d = pathlib.Path(d)
    raw = d / "raw"
    parts = ["# Evidence tables: platform and monitoring through ArgoCD", "",
             "Generated by `argocd/tests/platform_evidence_tables.py` from the raw files in this directory. Do not edit by hand.", ""]
    n = 0

    def add(caption, body, source):
        nonlocal n
        n += 1
        parts.extend([f"**Table {n}.** {caption}", "", body, "", f"_Source: {source}._", ""])

    checks = [r for r in (line.rstrip("\n").split("\t") for line in (d / "checks.tsv").read_text().splitlines()[1:]) if len(r) == 3] if (d / "checks.tsv").exists() else []
    envs = [e for e in ENVS if (raw / f"{e}-final-applications.json").exists()]

    apps = read_csv(d / "applications.csv")
    if apps:
        add("Platform and monitoring Applications of each cluster, installed from Git by `argocd/root.sh` and nothing else: layer, wave (order), kind of source, chart and version, namespace, final state and the seconds from the start of `root.sh` to the creation of the child and to its first Synced and Healthy sample (sampled every 2 s).",
            table(["Cluster", "Application", "Layer", "Wave", "Source", "Chart or path", "Version", "Namespace", "Sync", "Health", "Created (s)", "Synced and Healthy (s)"],
                  [[r["environment"], r["application"], r["layer"], r["wave"], r["source"], r["chart"] if r["source"] == "chart" else r["version"], r["version"] if r["source"] == "chart" else "-", r["namespace"], r["sync"], r["health"], r["seconds_to_created"], r["seconds_to_ready"]] for r in apps if r["layer"] in ("platform", "monitoring")]),
            "`applications.csv` (built from `raw/<env>-final-applications.json` and `raw/<env>-samples.tsv`)")
        add("The applications that follow the platform: they become Healthy only after the layers before them (wave 10), with the route accepted by the Gateway.",
            table(["Cluster", "Application", "Wave", "Namespace", "Sync", "Health", "Created (s)", "Synced and Healthy (s)"],
                  [[r["environment"], r["application"], r["wave"], r["namespace"], r["sync"], r["health"], r["seconds_to_created"], r["seconds_to_ready"]] for r in apps if r["layer"] == "apps"]),
            "`applications.csv`")
    charts = read_csv(d / "charts.csv")
    if charts:
        add("The chart children against the pins of `versions.env` (the same pins the push scenario installs and verifies): chart, version, repository, release name, values files of this repository; `equal` is yes when all agree and no inline values exist.",
            table(["Cluster", "Application", "Chart", "Live version", "Pinned version", "Release", "Values files", "Equal"],
                  [[r["environment"], r["application"], r["chart"], r["live_version"], r["pinned_version"], r["release"], r["values_files"], r["equal"]] for r in charts]),
            "`charts.csv` (`platform_probe.py charts`)")
    if envs:
        rows = []
        for e in envs:
            msg = platform_probe.order_problems(str(raw / f"{e}-final-applications.json"), str(raw / f"{e}-samples.tsv"))
            rows.append([e, "yes" if not msg else "NO", "; ".join(msg) or "none"])
        add("The order of the waves: whether any child was created more than 3 seconds before a child of a lower wave was first seen Synced and Healthy (platform_probe.py order-ok).",
            table(["Cluster", "Order held", "Violations"], rows), "`raw/<env>-final-applications.json`, `raw/<env>-samples.tsv`")
    conv = read_csv(d / "converge.csv")
    host = read_csv(d / "host.csv")
    if conv:
        rows = []
        for r in conv:
            e = r["environment"]
            samples = [h for h in host if h["environment"] == e]
            avail = [int(h["mem_available_mib"]) for h in samples] or [0]
            load = [float(h["load1"]) for h in samples] or [0.0]
            swap = [int(h["swap_used_mib"]) for h in samples] or [0]
            rows.append([e, r["seconds"], r["children"], min(avail), f"{max(load):.2f}", max(swap), len(samples)])
        add("Seconds from the start of `argocd/root.sh` until the root and every child are Synced and Healthy, with the host during that time (one cluster at a time on the 4 CPU, 16 GB host): lowest available memory (MiB), highest one-minute load, highest swap in use (MiB), samples (every 15 s).",
            table(["Cluster", "Seconds to converge", "Children", "Lowest MemAvailable (MiB)", "Highest load1", "Highest swap (MiB)", "Host samples"], rows), "`converge.csv`, `host.csv`")
    gw = read_csv(d / "gateway.csv")
    if gw:
        add("The platform works: the objects that the platform children created, their condition and status.",
            table(["Cluster", "Kind", "Object", "Condition", "Status"], [[r["environment"], r["component"], r["object"], r["condition"], r["status"]] for r in gw]), "`gateway.csv`")
    https = read_csv(d / "https.csv")
    if https:
        add("HTTPS through the Gateway to each application, with the local CA only (certificate verified, issuer), and the redirect of the plain port.",
            table(["Cluster", "Application", "Host", "HTTPS port", "Status", "Verify result", "Issuer", "HTTP status", "Redirects to"],
                  [[r["environment"], r["app"], r["host"], r["https_port"], r["status"], r["tls_verify_result"], r["issuer"], r["redirect_status"], r["redirect_location"]] for r in https]), "`https.csv`")
    obs = read_csv(d / "observe.csv")
    if obs:
        add("The monitoring works: targets up (applications), application metrics, rules of the group `gitops-apps` that are healthy, Grafana health, login with the generated Secret and with another password, dashboards and datasources loaded from Git, `kubectl top`.",
            table(["Cluster", "Targets expected", "Targets up", "Series", "Requests", "Rules ok", "Grafana health", "Login (Secret)", "Login (wrong)", "Dashboards", "Datasources", "kubectl top"],
                  [[r["environment"], r["targets_expected"], r["targets_up"], r["app_series"], r["requests_total"], r["rules_ok"], r["grafana_health"], r["grafana_login"], r["grafana_wrong_login"], r["dashboards"], r["datasources"], r["top_nodes"]] for r in obs]), "`observe.csv`")
    fp = read_csv(d / "footprint.csv")
    if fp:
        rows = []
        for e in envs:
            mine = [r for r in fp if r["environment"] == e]
            for ns in ("argocd", "cert-manager", "traefik", "monitoring"):
                sel = [r for r in mine if r["pod"].startswith(ns + "/")]
                rows.append([e, ns, len(sel), sum(int(r["cpu_millicores"]) for r in sel), sum(int(r["memory_mib"]) for r in sel)])
        add("Footprint of each namespace at the end of the run (`kubectl top`): pods, CPU (millicores) and memory (MiB).", table(["Cluster", "Namespace", "Pods", "CPU (m)", "Memory (MiB)"], rows), "`footprint.csv`")
    hr = read_csv(d / "httproutes.csv")
    if hr:
        add("Every HTTPRoute of the cluster: the answer of the Gateway (Accepted, ResolvedRefs) and the health of the Application that holds it. There is no override of the HTTPRoute health: the Application is Healthy because the health check of the pinned ArgoCD found the route accepted.",
            table(["Cluster", "Namespace", "Route", "Accepted", "ResolvedRefs", "Application", "Application health"], [[r["environment"], r["namespace"], r["route"], r["accepted"], r["resolved_refs"], r["application"], r["application_health"]] for r in hr]), "`httproutes.csv`")
    rts = read_csv(d / "routes.csv")
    if rts:
        add("HTTPRoute health (decision D7): an HTTPRoute whose Gateway does not exist, with the health check of the pinned ArgoCD, with the old override of `argocd-cm` and with the override removed again.",
            table(["Cluster", "Case", "Route", "Health of the Application"], [[r["environment"], r["case"], r["route"], r["application_state"]] for r in rts]), "`routes.csv`")
    neg = read_csv(d / "negative.csv")
    if neg:
        add("The projects refuse what they do not list: the case, what is expected and what ArgoCD reported (the status of the Application).",
            table(["Cluster", "Case", "Expected", "Observed"], [[r["environment"], r["case"], r["expected"], r["observed"][:200]] for r in neg]), "`negative.csv`")
    rows = []
    for e in envs:
        p = raw / f"{e}-final-appprojects.json"
        for pr in json.loads(p.read_text())["items"]:
            s = pr.get("spec", {})
            rows.append([e, pr["metadata"]["name"], len(s.get("sourceRepos") or []), len(s.get("destinations") or []), kinds(s.get("clusterResourceWhitelist")), kinds(s.get("namespaceResourceWhitelist"))])
        wc = platform_probe.stars
        rows.append([e, "wildcards in all projects", "", "", "", sum(wc(pr.get("spec", {})) for pr in json.loads(p.read_text())["items"])])
    if rows:
        add("The AppProjects in the cluster: source repositories, destinations, cluster-scoped and namespaced kinds each may create (the static checks prove these equal the kinds that the pinned charts and paths render).",
            table(["Cluster", "Project", "Source repositories", "Destinations", "Cluster kinds", "Namespaced kinds"], rows), "`raw/<env>-final-appprojects.json`")
    idem = read_csv(d / "idempotence.csv")
    if idem:
        add("A second `argocd/root.sh` changes nothing: fingerprint of the pods of cert-manager, traefik and monitoring and of the Grafana Secret before and after (first 12 characters), and the seconds of the repeat.",
            table(["Cluster", "Before", "After", "Seconds"], [[r["environment"], r["state_before"], r["state_after"], r["seconds"]] for r in idem]), "`idempotence.csv`")
    static_tables(raw, add)
    if checks:
        failed = [c for c in checks if c[2] != "ok"]
        add("Checks of the run.", table(["Checks", "Passed", "Failed"], [[len(checks), len(checks) - len(failed), len(failed)]]), "`checks.tsv`")
        by_step = {}
        for s, _, r in checks:
            by_step.setdefault(s, [0, 0])
            by_step[s][0] += 1
            by_step[s][1] += 1 if r == "ok" else 0
        add("Checks per step.", table(["Step", "Checks", "Passed"], [[s, a, b] for s, (a, b) in by_step.items()]), "`checks.tsv`")
    (d / "tables.md").write_text("\n".join(parts) + "\n")
    print(f"tables.md: {n} tables")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
