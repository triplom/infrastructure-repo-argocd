#!/usr/bin/env python3
"""Probes of the platform test (spec 008): small questions about raw `kubectl get -o json` files and the samples of the run, so that the shell test stays readable.

usage: platform_probe.py COMMAND ARGS...
  children ENV APPS_JSON SAMPLES_TSV T0   CSV of every child but root: layer, wave, kind of source, chart, version, namespace, sync, health, seconds from T0 to its creation and to its first Synced and Healthy sample
  charts ENV APPS_JSON VERSIONS_ENV       CSV of the chart children: live chart, version, repository, release and values files against the pins of versions.env (equal: yes|no)
  order-ok APPS_JSON SAMPLES_TSV          "ok", or the children that were created more than SLACK seconds before a child of a lower wave was first seen Synced and Healthy
  not-ready APPS_JSON                     names of the Applications that are not Synced and Healthy
  routes ENV APPS_JSON HTTPROUTES_JSON    CSV of the HTTPRoute objects of the cluster: the Gateway's answer (Accepted, ResolvedRefs of the parents) and the health of the Application that holds the route
  app-state APPS_JSON NAME                sync/health of one Application, and its first condition or operation message (one line)
  wildcards APPPROJECTS_JSON              number of strings with '*' in the specs of the AppProjects

SAMPLES_TSV has one line per Application and sample: epoch seconds, name, sync status, health status (the test samples every 2 seconds). A child counts as Healthy from the first sample that
says Healthy (the resolution is the sampling interval). The creation time is metadata.creationTimestamp (resolution one second).
"""
import json
import re
import sys
from datetime import datetime

LAYER_LABEL = "gitops.thesis/layer"
WAVE = "argocd.argoproj.io/sync-wave"
SLACK = 3
PINS = {"cert-manager": "CERT_MANAGER", "traefik": "TRAEFIK", "kube-prometheus-stack": "KUBE_PROMETHEUS_STACK", "metrics-server": "METRICS_SERVER"}


def items(path):
    return json.load(open(path))["items"]


def epoch(s):
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").timestamp()) if s else 0


def children(path):
    return [a for a in items(path) if a["metadata"]["name"] != "root"]


def first_ready(samples):
    """Per Application, the epoch second of the first sample that says Synced AND Healthy (a child whose first resources are Healthy while its sync is still running is not ready)."""
    first = {}
    for line in open(samples):
        parts = line.rstrip("\n").split("\t")
        if len(parts) == 4 and parts[2] == "Synced" and parts[3] == "Healthy" and parts[1] not in first:
            first[parts[1]] = int(parts[0])
    return first


def wave_of(a):
    return int((a["metadata"].get("annotations") or {}).get(WAVE, "0"))


def versions(path):
    out = {}
    for line in open(path):
        m = re.match(r"^([A-Z0-9_]+)=(\S+)$", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def order_problems(apps, samples):
    fh = first_ready(samples)
    msgs = []
    kids = children(apps)
    for a in kids:
        n = a["metadata"]["name"]
        created = epoch(a["metadata"]["creationTimestamp"])
        for b in kids:
            if wave_of(b) < wave_of(a):
                h = fh.get(b["metadata"]["name"])
                if h is None:
                    msgs.append(f"{b['metadata']['name']} was never seen Synced and Healthy")
                elif created + SLACK < h:
                    msgs.append(f"{n} (wave {wave_of(a)}) was created {h - created}s before {b['metadata']['name']} (wave {wave_of(b)}) was first Synced and Healthy")
    return sorted(set(msgs))


def stars(o):
    if isinstance(o, dict):
        return sum(stars(k) + stars(v) for k, v in o.items())
    if isinstance(o, list):
        return sum(stars(v) for v in o)
    return 1 if isinstance(o, str) and "*" in o else 0


def main(argv):
    cmd = argv[1]
    if cmd == "children":
        env, apps, samples, t0 = argv[2], argv[3], argv[4], int(argv[5])
        fh = first_ready(samples)
        print("environment,application,layer,wave,source,chart,version,namespace,sync,health,seconds_to_created,seconds_to_ready")
        for a in sorted(children(apps), key=lambda x: (wave_of(x) + 0, x["metadata"]["name"])):
            spec, st, md = a["spec"], a.get("status", {}), a["metadata"]
            chart = (spec.get("sources") or [{}])[0] if "sources" in spec else {}
            n = md["name"]
            print(",".join([env, n, (md.get("labels") or {}).get(LAYER_LABEL, "?"), str(wave_of(a)), "chart" if "sources" in spec else "path", chart.get("chart", "-"),
                            chart.get("targetRevision", spec.get("source", {}).get("path", "-")) if chart else spec.get("source", {}).get("path", "-"),
                            spec["destination"]["namespace"], st.get("sync", {}).get("status", "-"), st.get("health", {}).get("status", "-"),
                            str(epoch(md["creationTimestamp"]) - t0), str(fh[n] - t0) if n in fh else "-"]))
    elif cmd == "charts":
        env, apps, venv = argv[2], argv[3], versions(argv[4])
        print("environment,application,chart,live_version,pinned_version,live_repository,pinned_repository,release,values_files,equal")
        for a in sorted(children(apps), key=lambda x: x["metadata"]["name"]):
            src = a["spec"].get("sources")
            if not src:
                continue
            c, v = src[0], src[1] if len(src) > 1 else {}
            p = PINS.get(c.get("chart"), "")
            pv, pr = venv.get(p + "_CHART_VERSION", "?"), venv.get(p + "_CHART_REPO", "?")
            helm = c.get("helm") or {}
            ok = c.get("targetRevision") == pv and c.get("repoURL") == pr and helm.get("releaseName") == c.get("chart") and v.get("ref") == "values" and all(f.startswith("$values/") for f in helm.get("valueFiles", [])) and "values" not in helm
            print(",".join([env, a["metadata"]["name"], c.get("chart", "-"), c.get("targetRevision", "-"), pv, c.get("repoURL", "-"), pr, helm.get("releaseName", "-"), "+".join(helm.get("valueFiles", [])), "yes" if ok else "no"]))
    elif cmd == "order-ok":
        msgs = order_problems(argv[2], argv[3])
        print("ok" if not msgs else "; ".join(msgs))
    elif cmd == "not-ready":
        print("\n".join(a["metadata"]["name"] for a in items(argv[2]) if (a.get("status", {}).get("sync", {}).get("status"), a.get("status", {}).get("health", {}).get("status")) != ("Synced", "Healthy")))
    elif cmd == "routes":
        env, apps, routes = argv[2], argv[3], argv[4]
        holder = {}
        for a in items(apps):
            for r in a.get("status", {}).get("resources", []):
                if r.get("kind") == "HTTPRoute":
                    holder[(r.get("namespace"), r.get("name"))] = (a["metadata"]["name"], a.get("status", {}).get("health", {}).get("status", "-"))
        print("environment,namespace,route,accepted,resolved_refs,application,application_health")
        for r in sorted(items(routes), key=lambda x: (x["metadata"]["namespace"], x["metadata"]["name"])):
            conds = [c for p in r.get("status", {}).get("parents", []) for c in p.get("conditions", [])]
            acc = ",".join(sorted({c["status"] for c in conds if c["type"] == "Accepted"})) or "-"
            res = ",".join(sorted({c["status"] for c in conds if c["type"] == "ResolvedRefs"})) or "-"
            app, health = holder.get((r["metadata"]["namespace"], r["metadata"]["name"]), ("-", "-"))
            print(",".join([env, r["metadata"]["namespace"], r["metadata"]["name"], acc, res, app, health]))
    elif cmd == "app-state":
        for a in items(argv[2]):
            if a["metadata"]["name"] == argv[3]:
                st = a.get("status", {})
                msg = ""
                for c in st.get("conditions") or []:
                    msg = f"{c.get('type')}: {c.get('message', '')}"
                    break
                if not msg:
                    msg = (st.get("operationState") or {}).get("message", "")
                print(f"{st.get('sync', {}).get('status', '-')}/{st.get('health', {}).get('status', '-')} {msg}".replace("\n", " ")[:400])
                return 0
        print("absent")
    elif cmd == "wildcards":
        print(sum(stars(p.get("spec", {})) for p in items(argv[2])))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
