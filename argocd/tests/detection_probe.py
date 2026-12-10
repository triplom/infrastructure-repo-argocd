#!/usr/bin/env python3
"""Measurement of T_detect for the change-detection variants (spec 006) and the webhook requests of the exposure tests.

T_detect = the time from the return of `git push` to the first Kubernetes watch event that shows the new commit in the status of an Application.
The same code runs under both variants: COUNT Applications `detect-probe-NN` (manual sync, project `detection-probe`, path `detection/probe`) follow COUNT
branches `detect/probe-NN`; ONE `git push` updates all of them (a webhook delivers one event per branch); every cluster given is watched at the same time.

  detection_probe.py setup    --repo-dir DIR --repo OWNER/NAME --count N --cluster ENV=KUBECONFIG...
  detection_probe.py round    --repo-dir DIR --count N --cluster ENV=KUBECONFIG... --variant V --round R --out CSV [--timeout S]
  detection_probe.py teardown --repo-dir DIR --repo OWNER/NAME --count N --cluster ENV=KUBECONFIG...
  detection_probe.py send     --url URL --path /api/webhook --method POST --signature good|bad|none [--ref refs/heads/main] [--repo OWNER/NAME]

git authenticates through the credential helper `gh auth git-credential` (GH_TOKEN in the environment); `send` reads the webhook secret from the
environment variable DETECTION_WEBHOOK_SECRET, never from an argument. Nothing secret is printed.
"""
import argparse
import csv
import hashlib
import hmac
import json
import os
import random
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

LABEL = "gitops.thesis/probe=detection"
NS = "argocd"
PROJECT = "detection-probe"
BRANCH = "detect/probe-{:02d}"
APP = "detect-probe-{:02d}"
PATH = "detection/probe"
IDENT = ["-c", "user.name=detection-probe", "-c", "user.email=detection-probe@users.noreply.github.com", "-c", "commit.gpgsign=false"]
CRED = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"]


def run(args, cwd=None, inp=None, check=True):
    p = subprocess.run(args, cwd=cwd, input=inp, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise SystemExit(f"FAIL {' '.join(args[:4])}...: {p.stderr.strip()[:300]}")
    return p


def git(repo_dir, *args, check=True):
    return run(["git", *IDENT, *CRED, "-C", repo_dir, *args], check=check)


def kubectl(kc, *args, inp=None, check=True):
    return run(["kubectl", "--kubeconfig", kc, *args], inp=inp, check=check)


def clusters(items):
    out = {}
    for it in items:
        env, kc = it.split("=", 1)
        out[env] = kc
    return out


def manifest(repo, i, count):
    url = f"https://github.com/{repo}.git"
    return f"""apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: {APP.format(i)}
  namespace: {NS}
  labels:
    gitops.thesis/probe: detection
spec:
  project: {PROJECT}
  source:
    repoURL: {url}
    targetRevision: {BRANCH.format(i)}
    path: {PATH}
  destination:
    server: https://kubernetes.default.svc
    namespace: detection-probe
"""


def project_manifest(repo):
    return f"""apiVersion: argoproj.io/v1alpha1
kind: AppProject
metadata:
  name: {PROJECT}
  namespace: {NS}
spec:
  description: Probe Applications of spec 006 (never synced)
  sourceRepos:
    - https://github.com/{repo}.git
  destinations:
    - server: https://kubernetes.default.svc
      namespace: detection-probe
  clusterResourceWhitelist: []
  namespaceResourceWhitelist:
    - group: ""
      kind: ConfigMap
"""


def probe_file(repo_dir, marker):
    d = os.path.join(repo_dir, PATH)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "probe.yaml"), "w") as f:
        f.write(f"apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: probe\ndata:\n  marker: \"{marker}\"\n")


def sync_clone(repo_dir, repo):
    if not os.path.isdir(os.path.join(repo_dir, ".git")):
        run(["git", "clone", "--quiet", "--depth", "1", f"https://github.com/{repo}.git", repo_dir])
    git(repo_dir, "fetch", "--quiet", "origin", "main")


def cmd_setup(a):
    cl = clusters(a.cluster)
    sync_clone(a.repo_dir, a.repo)
    refspecs = []
    for i in range(1, a.count + 1):
        b = BRANCH.format(i)
        git(a.repo_dir, "checkout", "--quiet", "-B", b, "origin/main")
        probe_file(a.repo_dir, f"setup-{i}-{int(time.time())}")
        git(a.repo_dir, "add", PATH)
        git(a.repo_dir, "commit", "--quiet", "-m", f"detection probe {i}: initial")
        refspecs.append(f"{b}:refs/heads/{b}")
    git(a.repo_dir, "push", "--quiet", "--force", "origin", *refspecs)
    for env, kc in cl.items():
        kubectl(kc, "apply", "-f", "-", inp=project_manifest(a.repo))
        for i in range(1, a.count + 1):
            kubectl(kc, "apply", "-f", "-", inp=manifest(a.repo, i, a.count))
    # the first comparison happens at once: wait until every Application reports its branch tip
    tips = {i: git(a.repo_dir, "rev-parse", BRANCH.format(i)).stdout.strip() for i in range(1, a.count + 1)}
    deadline = time.time() + 180
    for env, kc in cl.items():
        while True:
            got = kubectl(kc, "-n", NS, "get", "applications.argoproj.io", "-l", LABEL, "-o", "jsonpath={range .items[*]}{.metadata.name} {.status.sync.revision}{\"\\n\"}{end}").stdout.split("\n")
            have = dict(x.split(" ", 1) for x in got if " " in x)
            if all(have.get(APP.format(i)) == tips[i] for i in tips):
                break
            if time.time() > deadline:
                raise SystemExit(f"FAIL {env}: the probe Applications did not report their branch tips within 180 s")
            time.sleep(2)
    print(f"setup ok: {a.count} branches and {a.count} Applications in {','.join(cl)}")


class Watcher(threading.Thread):
    """kubectl get --watch on the probe Applications of one cluster; every event is stamped when it is read."""

    def __init__(self, env, kc):
        super().__init__(daemon=True)
        self.env = env
        self.events = []
        self.proc = subprocess.Popen(["kubectl", "--kubeconfig", kc, "-n", NS, "get", "applications.argoproj.io", "-l", LABEL, "--watch",
                                      "-o", "jsonpath={.metadata.name} {.status.sync.revision}{\"\\n\"}"], stdout=subprocess.PIPE, text=True, bufsize=1)

    def run(self):
        for line in self.proc.stdout:
            now = time.time()
            parts = line.split()
            if len(parts) == 2:
                self.events.append((now, parts[0], parts[1]))

    def stop(self):
        self.proc.terminate()


def cmd_round(a):
    cl = clusters(a.cluster)
    watchers = {env: Watcher(env, kc) for env, kc in cl.items()}
    for w in watchers.values():
        w.start()
    time.sleep(2)  # the initial list of events
    refspecs, shas = [], {}
    for i in range(1, a.count + 1):
        b = BRANCH.format(i)
        git(a.repo_dir, "checkout", "--quiet", b)
        probe_file(a.repo_dir, f"{a.variant}-r{a.round}-{i}-{random.randrange(10**9)}")
        git(a.repo_dir, "add", PATH)
        git(a.repo_dir, "commit", "--quiet", "-m", f"detection probe {i}: round {a.round} ({a.variant})")
        shas[APP.format(i)] = git(a.repo_dir, "rev-parse", "HEAD").stdout.strip()
        refspecs.append(f"{b}:refs/heads/{b}")
    t_start = time.time()
    git(a.repo_dir, "push", "--quiet", "origin", *refspecs)
    t_push = time.time()
    found = {}
    deadline = t_push + a.timeout
    while time.time() < deadline and len(found) < len(shas) * len(cl):
        time.sleep(0.2)
        for env, w in watchers.items():
            for ts, name, rev in list(w.events):
                if (env, name) not in found and shas.get(name) == rev and ts >= t_start:
                    found[(env, name)] = ts
    for w in watchers.values():
        w.stop()
    new = not os.path.exists(a.out)
    with open(a.out, "a", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        if new:
            w.writerow(["variant", "round", "environment", "application", "revision", "push_start_epoch", "push_end_epoch", "detect_epoch", "seconds", "detected"])
        for env in cl:
            for name, sha in shas.items():
                ts = found.get((env, name))
                w.writerow([a.variant, a.round, env, name, sha[:12], f"{t_start:.3f}", f"{t_push:.3f}", f"{ts:.3f}" if ts else "", f"{ts - t_push:.3f}" if ts else "", "yes" if ts else "no"])
    n = len(found)
    if a.diag and n < len(shas) * len(cl):
        diag = []
        for env, kc in cl.items():
            for name in shas:
                if (env, name) in found:
                    continue
                o = json.loads(kubectl(kc, "-n", NS, "get", "application", name, "-o", "json", check=False).stdout or "{}")
                st = o.get("status", {})
                diag.append({"environment": env, "application": name, "expected_revision": shas[name][:12], "reported_revision": (st.get("sync", {}).get("revision") or "")[:12],
                             "reconciledAt": st.get("reconciledAt"), "sync": st.get("sync", {}).get("status"), "conditions": [{"type": c.get("type"), "message": (c.get("message") or "")[:300]} for c in st.get("conditions", [])],
                             "refresh_annotation": (o.get("metadata", {}).get("annotations") or {}).get("argocd.argoproj.io/refresh")})
        with open(a.diag, "w") as f:
            json.dump(diag, f, indent=1)
    print(f"round {a.round} ({a.variant}): {n} of {len(shas) * len(cl)} detected; push took {t_push - t_start:.1f}s; "
          f"first {min((t - t_push for t in found.values()), default=float('nan')):.2f}s, last {max((t - t_push for t in found.values()), default=float('nan')):.2f}s")
    if n < len(shas) * len(cl):
        raise SystemExit(f"FAIL {len(shas) * len(cl) - n} probe Application(s) did not see the new commit within {a.timeout} s")


def cmd_teardown(a):
    for env, kc in clusters(a.cluster).items():
        kubectl(kc, "-n", NS, "delete", "applications.argoproj.io", "-l", LABEL, "--ignore-not-found", "--wait=true", "--timeout=120s", check=False)
        kubectl(kc, "-n", NS, "delete", "appproject", PROJECT, "--ignore-not-found", check=False)
    if os.path.isdir(os.path.join(a.repo_dir, ".git")):
        git(a.repo_dir, "push", "--quiet", "origin", "--delete", *[BRANCH.format(i) for i in range(1, a.count + 1)], check=False)
    left = run(["git", "ls-remote", "--heads", f"https://github.com/{a.repo}.git", "detect/*"]).stdout.strip()
    print(f"teardown: {len(left.splitlines()) if left else 0} detect/* branch(es) left on GitHub")
    if left:
        raise SystemExit("FAIL detect/* branches remain on GitHub")


def cmd_send(a):
    secret = os.environ.get("DETECTION_WEBHOOK_SECRET", "")
    body = json.dumps({"ref": a.ref, "before": "0" * 40, "after": "1" * 40, "created": False, "deleted": False, "forced": False,
                       "repository": {"name": a.repo.split("/")[1], "full_name": a.repo, "html_url": f"https://github.com/{a.repo}", "clone_url": f"https://github.com/{a.repo}.git",
                                      "ssh_url": f"git@github.com:{a.repo}.git", "default_branch": "main"},
                       "commits": [], "head_commit": None}).encode()
    headers = {"Content-Type": "application/json", "X-GitHub-Event": "push", "X-GitHub-Delivery": "00000000-0000-0000-0000-000000000000", "User-Agent": "GitHub-Hookshot/probe"}
    if a.signature == "good":
        headers["X-Hub-Signature-256"] = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    elif a.signature == "bad":
        headers["X-Hub-Signature-256"] = "sha256=" + "0" * 64
    req = urllib.request.Request(a.url.rstrip("/") + a.path, data=body if a.method == "POST" else None, method=a.method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            print(r.status)
    except urllib.error.HTTPError as e:
        print(e.code)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("setup", "round", "teardown"):
        s = sub.add_parser(name)
        s.add_argument("--repo-dir", required=True)
        s.add_argument("--repo", default="triplom/infrastructure-repo-argocd")
        s.add_argument("--count", type=int, default=10)
        s.add_argument("--cluster", action="append", required=True)
        if name == "round":
            s.add_argument("--variant", required=True)
            s.add_argument("--round", type=int, required=True)
            s.add_argument("--out", required=True)
            s.add_argument("--timeout", type=int, default=420)
            s.add_argument("--diag", help="write the status of every Application that did not see the new commit (JSON)")
    s = sub.add_parser("send")
    s.add_argument("--url", required=True)
    s.add_argument("--path", default="/api/webhook")
    s.add_argument("--method", default="POST")
    s.add_argument("--signature", choices=("good", "bad", "none"), default="good")
    s.add_argument("--ref", default="refs/heads/main")
    s.add_argument("--repo", default="triplom/infrastructure-repo-argocd")
    a = ap.parse_args()
    {"setup": cmd_setup, "round": cmd_round, "teardown": cmd_teardown, "send": cmd_send}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
