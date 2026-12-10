#!/usr/bin/env python3
"""Probes of the root application test (spec 005): small questions about raw `kubectl get -o json` files, so that the shell test stays readable.

usage: root_probe.py COMMAND ARGS...
  expected ENV REVISION VALUESFILE   names of the children the chart renders for ENV (helm template), sorted, one per line
  live FILE                          names of the Applications in FILE except root, sorted
  states FILE                        name, project, sync, health, revision, path, namespace of every Application (TSV)
  not-ready FILE                     names of the Applications that are not Synced and Healthy
  projects-used FILE                 project names used by the Applications, sorted, unique
  wildcards FILE                     number of strings that contain '*' in the specs of the AppProjects in FILE
  floating FILE                      number of Applications whose targetRevision is HEAD or empty
  order FILE                         CSV of layer, name, created, started, healthy (epoch seconds) of the children
  order-ok FILE                      "ok" when every child was created at or after the previous layer was Healthy, else a message
  order-violated FILE                "yes" when some child was created before the previous layer was Healthy, else "no"

A layer is complete when its children are Healthy (status.health.lastTransitionTime). The sync operation of a child is NOT that moment:
it finishes as soon as the resources are applied, while a Deployment may still be starting.
  namespaces FILE                    namespace names in FILE, sorted
"""
import json
import subprocess
import sys
from datetime import datetime

LAYER_LABEL = "gitops.thesis/layer"
ORDER = ("platform", "monitoring", "apps")


def items(path):
    return json.load(open(path))["items"]


def epoch(s):
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").timestamp()) if s else 0


def children(path):
    return [a for a in items(path) if a["metadata"]["name"] != "root"]


def layers(path):
    out = {}
    for a in children(path):
        layer = (a["metadata"].get("labels") or {}).get(LAYER_LABEL, "?")
        st = a.get("status", {})
        healthy = epoch(st.get("health", {}).get("lastTransitionTime")) if st.get("health", {}).get("status") == "Healthy" else 0
        out.setdefault(layer, []).append((a["metadata"]["name"], epoch(a["metadata"]["creationTimestamp"]), epoch(st.get("operationState", {}).get("startedAt")), healthy))
    return out


def order_problems(path):
    ly = layers(path)
    msgs = []
    for prev, nxt in zip(ORDER, ORDER[1:]):
        if not ly.get(prev) or not ly.get(nxt):
            msgs.append(f"layer {prev} or {nxt} has no child")
            continue
        if not all(h for _, _, _, h in ly[prev]):
            msgs.append(f"a {prev} child is not Healthy")
            continue
        end = max(h for _, _, _, h in ly[prev])
        for name, created, _, _ in ly[nxt]:
            if created < end:
                msgs.append(f"{name} was created {end - created}s before the {prev} layer was Healthy")
    return msgs


def main(argv):
    cmd = argv[1]
    if cmd == "expected":
        env, rev, vf = argv[2:5]
        out = subprocess.run(["helm", "template", "root", "root-app", "-f", f"root-app/{vf}", "--set-string", f"environment={env}", "--set-string", f"targetRevision={rev}"], capture_output=True, text=True, check=True).stdout
        import yaml
        print("\n".join(sorted(d["metadata"]["name"] for d in yaml.safe_load_all(out) if d and d.get("kind") == "Application")))
    elif cmd == "live":
        print("\n".join(sorted(a["metadata"]["name"] for a in children(argv[2]))))
    elif cmd == "states":
        for a in items(argv[2]):
            s, st = a["spec"], a.get("status", {})
            print("\t".join([a["metadata"]["name"], s["project"], st.get("sync", {}).get("status", "-"), st.get("health", {}).get("status", "-"), s["source"].get("targetRevision", ""), s["source"].get("path", ""), s["destination"].get("namespace", "")]))
    elif cmd == "not-ready":
        print("\n".join(a["metadata"]["name"] for a in items(argv[2]) if (a.get("status", {}).get("sync", {}).get("status"), a.get("status", {}).get("health", {}).get("status")) != ("Synced", "Healthy")))
    elif cmd == "projects-used":
        print("\n".join(sorted({a["spec"]["project"] for a in items(argv[2])})))
    elif cmd == "wildcards":
        def stars(o):
            if isinstance(o, dict):
                return sum(stars(k) + stars(v) for k, v in o.items())
            if isinstance(o, list):
                return sum(stars(v) for v in o)
            return 1 if isinstance(o, str) and "*" in o else 0
        print(sum(stars(p.get("spec", {})) for p in items(argv[2])))
    elif cmd == "floating":
        print(sum(1 for a in items(argv[2]) if a["spec"]["source"].get("targetRevision", "") in ("HEAD", "")))
    elif cmd == "order":
        print("layer,name,created,started,healthy")
        for layer in ORDER:
            for name, c, s, h in sorted(layers(argv[2]).get(layer, []), key=lambda x: x[0]):
                print(f"{layer},{name},{c},{s},{h}")
    elif cmd == "order-ok":
        msgs = order_problems(argv[2])
        print("ok" if not msgs else "; ".join(msgs))
    elif cmd == "order-violated":
        print("yes" if order_problems(argv[2]) else "no")
    elif cmd == "namespaces":
        print("\n".join(sorted(n["metadata"]["name"] for n in items(argv[2]))))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
