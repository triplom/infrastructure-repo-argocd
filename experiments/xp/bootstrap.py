"""The scenario `bootstrap` (spec 013f): the documented commands of a treatment, run one by one from a fresh clone, and the one baseline check of all treatments.

Nothing here knows a treatment: the steps come from the driver. A condition that cannot be asked (no cluster yet, a kind the server does not have yet) is simply not met.
"""
import base64
import collections
import csv
import json
import os
import re
import socket
import threading
import urllib.parse

from xp.core import Refused, loopback_kubeconfig

SYSTEM_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"  # not /usr/local: a tool the host happens to have there must not stand in for the one the clone installs
PORTS = (6443, 8080, 8443, 30000, 30001, 30002)  # what kind/clusters/dev-cluster-config.yaml publishes on the loopback
HTTPS_PORT = 8443
SAMPLE_INTERVAL = 10
CONDITIONS = ("nodes", "workloads", "gateway", "routes", "https", "metrics", "top")
STEP_FIELDS = ["n", "step", "command", "credential", "start_utc", "end_utc", "start_s", "seconds", "exit_code"]
PROMETHEUS = "/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:http-web/proxy/api/v1/query?query="
SCRAPED = ("app1", "app2")  # the applications that expose metrics through a ServiceMonitor
# what a command would find in the default place of its empty HOME: a cluster that does not exist (TEST-NET-1), so that a command that used it fails, and one that wrote it is noticed
SEEDED = ("apiVersion: v1\nkind: Config\ncurrent-context: seeded\nclusters:\n- name: seeded\n  cluster:\n    server: https://192.0.2.1:6443\n"
          "contexts:\n- name: seeded\n  context:\n    cluster: seeded\n    user: seeded\nusers:\n- name: seeded\n  user: {}\n")

Step = collections.namedtuple("Step", "name command credential run")  # run(ctx) -> exit code; command: the documented line


def seed_home(home):
    """An empty HOME of the run's own, holding only the seeded kubeconfig."""
    os.makedirs(os.path.join(home, ".kube"))
    with open(os.path.join(home, ".kube", "config"), "w") as f:
        f.write(SEEDED)


def seeded_unchanged(home):
    with open(os.path.join(home, ".kube", "config")) as f:
        return f.read() == SEEDED


def clone_kube_dir(clone):
    """Where kind/setup-kind.sh of the clone writes the kubeconfigs when nothing says otherwise."""
    return os.path.join(clone, ".kube")


def documented(text, treatment):
    """The command lines of the bash block that follows `<!-- bootstrap:TREATMENT -->` (no comments, blank lines or `cd`), or None without it."""
    m = re.search(rf"^<!-- bootstrap:{re.escape(treatment)} -->\n(?:(?!<!-- bootstrap:).)*?^```bash\n(.*?)^```", text, re.M | re.S)
    if not m:
        return None
    lines = (line.strip() for line in m.group(1).splitlines())
    return [line for line in lines if line and not line.startswith(("#", "cd "))]


def step_env(home, token=""):
    """The whole environment of a command: the system's tools, an empty HOME, no kubeconfig variable, and the GitHub token only for a command that says it needs one."""
    env = {"PATH": SYSTEM_PATH, "HOME": home, "LANG": "C.UTF-8", "USER": os.environ.get("USER", ""), "LOGNAME": os.environ.get("LOGNAME", "")}
    if token:
        env["GH_TOKEN"] = token
    return env


def command_step(name, command, cwd, home, credential="none", timeout=900):
    """A documented command line, run by bash as it is written, in the directory `cwd()` names when it runs."""
    def run(ctx):
        token = (getattr(ctx.sh, "env", None) or os.environ).get("GH_TOKEN", "") if credential == "gh" else ""
        r = ctx.sh.run(["bash", "-c", command], cwd=cwd(), env=step_env(home, token), timeout=timeout, clean=True)
        with open(os.path.join(ctx.work, f"step-{name}.log"), "w") as f:
            f.write(r.out + r.err)
        if r.rc != 0:
            ctx.out((r.out + r.err)[-2000:])
        return r.rc

    return Step(name, command, credential, run)


def dispatch_step(name, workflow, gh, runs):
    """`gh workflow run` on main and the wait for its run, as a person waits; the run is added to `runs` as (step, workflow, run id, conclusion)."""
    def run(ctx):
        above = gh.latest_run_id(workflow)
        gh.dispatch(workflow, "main")
        run_id = gh.find_dispatched(workflow, above)
        if run_id is None:
            ctx.out(f"the dispatch of {workflow} started no run")
            return 1
        conclusion = gh.wait_run(run_id)
        runs.append((name, workflow, run_id, conclusion))
        return 0 if conclusion == "success" else 1

    return Step(name, f"gh workflow run {workflow} --ref main", "gh", run)


def run_steps(ctx, steps, t0, number):
    """The steps in order, each timed from `t0` and added to steps.csv; the first that fails ends them."""
    rows = []
    for offset, step in enumerate(steps):
        ctx.out(f"$ {step.command}")
        start, start_utc = ctx.clock.now(), ctx.clock.utc_ms()
        try:
            rc = step.run(ctx)
        except RuntimeError as x:
            ctx.out(f"     ({str(x)[:200]})")
            rc = 1
        seconds = round(ctx.clock.now() - start, 1)
        row = dict(zip(STEP_FIELDS, [number + offset, step.name, step.command, step.credential, start_utc, ctx.clock.utc_ms(), round(start - t0, 1), seconds, rc]))
        path = ctx.path("steps.csv")
        new = not os.path.isfile(path)
        with open(path, "a", newline="") as f:
            w = csv.DictWriter(f, STEP_FIELDS, lineterminator="\n")
            if new:
                w.writeheader()
            w.writerow(row)
        ctx.out(f"     exit {rc} after {seconds} s")
        rows.append(row)
        if rc != 0:
            break
    return rows


# -- the baseline
def _is(obj, kind):
    return any(c.get("type") == kind and c.get("status") == "True" for c in obj.get("status", {}).get("conditions", []) or [])


def _counts(item):
    """(wanted, ready) of a Deployment, a StatefulSet or a DaemonSet."""
    spec, status = item.get("spec", {}), item.get("status", {})
    if item["kind"] == "DaemonSet":
        return status.get("desiredNumberScheduled", 0), status.get("numberReady", 0)
    return spec.get("replicas", 1), status.get("readyReplicas", 0)


def _ready(item):
    status = item.get("status", {})
    want, ready = _counts(item)
    if status.get("observedGeneration", 0) < item["metadata"].get("generation", 0) or ready != want:
        return False
    if item["kind"] == "DaemonSet":
        return want > 0
    return item["kind"] != "Deployment" or status.get("updatedReplicas", 0) == want


def _items(ctx, *args):
    return ctx.kubectl_json(*args)["items"]


def _workload_items(ctx):
    return _items(ctx, "get", "deploy,sts,ds", "-A")


def sample(ctx, apps):
    """({condition: met}, why the unmet ones could not be asked). Without a kubeconfig of a loopback cluster nothing is asked."""
    result, why = dict.fromkeys(CONDITIONS, False), []
    try:
        loopback_kubeconfig(ctx.kubeconfig)
    except (Refused, OSError) as x:
        return result, str(x)
    namespaces = {a: f"{a}-{ctx.env}" for a in apps}

    def nodes():
        items = _items(ctx, "get", "nodes")
        return items and all(_is(n, "Ready") for n in items)

    def workloads_ready():
        items = _workload_items(ctx)
        deployed = {i["metadata"]["namespace"] for i in items if i["kind"] == "Deployment"}
        return items and set(namespaces.values()) <= deployed and all(_ready(i) for i in items)

    def gateway():
        certificates = _items(ctx, "get", "certificates.cert-manager.io", "-A")
        issuers = _items(ctx, "get", "clusterissuers.cert-manager.io")
        return (_is(ctx.kubectl_json("get", "gatewayclass", "traefik"), "Accepted") and _is(ctx.kubectl_json("-n", "traefik", "get", "gateway", "gitops-gateway"), "Programmed")
                and certificates and all(_is(c, "Ready") for c in certificates) and issuers and all(_is(i, "Ready") for i in issuers))

    def routes():
        items = _items(ctx, "get", "httproutes.gateway.networking.k8s.io", "-A")
        parents = [p for r in items for p in r.get("status", {}).get("parents", [])]
        return (set(namespaces.values()) | {"monitoring"} <= {r["metadata"]["namespace"] for r in items} and all(r.get("status", {}).get("parents") for r in items)
                and all(_is({"status": p}, "Accepted") and _is({"status": p}, "ResolvedRefs") for p in parents))

    def https():
        r = ctx.kubectl("-n", "traefik", "get", "secret", "gitops-gateway-tls", "-o", r"jsonpath={.data.ca\.crt}")
        if r.rc != 0 or not r.out.strip():
            return False
        ca = os.path.join(ctx.work, "ca.crt")
        with open(ca, "wb") as f:
            f.write(base64.b64decode(r.out.strip()))
        for app, namespace in namespaces.items():
            host = f"{namespace}.gitops.local"
            answer = ctx.sh.run(["curl", "-sS", "--max-time", "10", "--resolve", f"{host}:{HTTPS_PORT}:127.0.0.1", "--cacert", ca, "-w", "\n%{http_code}", f"https://{host}:{HTTPS_PORT}/health"], timeout=30)
            body, _, code = answer.out.rpartition("\n")
            if answer.rc != 0 or code.strip() != "200" or "ok" not in body:
                return False
        return True

    def metrics():
        want = sum(_counts(i)[0] for i in _workload_items(ctx) if i["kind"] == "Deployment" and i["metadata"]["namespace"] in [namespaces[a] for a in SCRAPED if a in namespaces])
        query = urllib.parse.quote('count(up{job=~"' + "|".join(SCRAPED) + '"} == 1)')
        r = ctx.kubectl("get", "--raw", PROMETHEUS + query)
        if r.rc != 0:
            return False
        found = json.loads(r.out)["data"]["result"]
        return want > 0 and bool(found) and int(float(found[0]["value"][1])) == want

    def top():
        return ctx.kubectl("top", "nodes").rc == 0

    for name, ask in zip(CONDITIONS, (nodes, workloads_ready, gateway, routes, https, metrics, top)):
        try:
            result[name] = bool(ask())
        except (RuntimeError, ValueError, KeyError, IndexError, TypeError, OSError) as x:
            why.append(f"{name}: {str(x)[:120]}")
    return result, "; ".join(why)


def time_to_baseline(rows):
    """The seconds of the first sample in which every condition held, or None."""
    return next((r["seconds"] for r in rows if all(r[k] for k in CONDITIONS)), None)


class Sampler:
    """Looks at the cluster every `interval` seconds, in a thread of its own while the commands run; each look is a row of baseline.csv."""

    def __init__(self, ctx, apps, t0, interval=SAMPLE_INTERVAL):
        self.ctx, self.apps, self.t0, self.interval = ctx, apps, t0, interval
        self.rows, self.thread, self.ended = [], None, threading.Event()

    def take(self):
        start, utc = self.ctx.clock.now(), self.ctx.clock.utc_ms()
        conditions, _ = sample(self.ctx, self.apps)
        row = {"seconds": round(start - self.t0, 1), "utc": utc, "took_s": round(self.ctx.clock.now() - start, 1), **{k: int(v) for k, v in conditions.items()}}
        self.rows.append(row)
        path = self.ctx.path("baseline.csv")
        new = not os.path.isfile(path)
        with open(path, "a", newline="") as f:
            w = csv.DictWriter(f, list(row), lineterminator="\n")
            if new:
                w.writeheader()
            w.writerow(row)
        return conditions

    def start(self):
        def look():
            while True:
                self.take()
                if self.ended.wait(self.interval):
                    return

        self.thread = threading.Thread(target=look, daemon=True)
        self.thread.start()

    def stop(self):
        self.ended.set()
        if self.thread:
            self.thread.join()


def workloads(ctx):
    """[(namespace, kind, name, images, wanted, ready)] of every Deployment, StatefulSet and DaemonSet, sorted."""
    return sorted((i["metadata"]["namespace"], i["kind"], i["metadata"]["name"], " ".join(c["image"] for c in i["spec"]["template"]["spec"]["containers"]), *_counts(i))
                  for i in _workload_items(ctx))


def password_absent(ctx, directories):
    """True when the Grafana admin password of the cluster is in no file below `directories` (.git and .tools apart). The password is read to search for it and is never written or printed."""
    r = ctx.kubectl("-n", "monitoring", "get", "secret", "grafana-admin", "-o", "jsonpath={.data.admin-password}")
    password = base64.b64decode(r.out.strip()) if r.rc == 0 else b""
    if not password:
        return False
    for directory in directories:
        for root, inner, files in os.walk(directory):
            inner[:] = [d for d in inner if d not in (".git", ".tools")]
            for name in files:
                path = os.path.join(root, name)
                if os.path.isfile(path):
                    with open(path, "rb") as f:
                        if password in f.read():
                            return False
    return True


def port_busy(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0
