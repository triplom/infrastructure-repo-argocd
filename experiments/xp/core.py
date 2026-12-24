"""Core of the experiment runner (spec 013a): the one object through which every external command goes (so that the tests can replace it), the clock, the context of a run with its
checks, the guards of the real runs (host quiet, kubeconfig, `~/.kube/config` unchanged) and the helpers that wait.

Nothing here knows a treatment or a scenario.
"""
import collections
import hashlib
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(REPO, "scripts", "events"))
import events as E  # noqa: E402  (the shared schema, validator and clock arithmetic)

Out = collections.namedtuple("Out", "rc out err")
MIN_MEM_MIB = 5500
MAX_LOAD = 4
DEFAULT_ENV = "dev"  # dev: the environment of every scenario that does not say otherwise (a scenario of the registry names its own: spec 013e)
ENVIRONMENTS = ("dev", "qa", "prod")  # dev: the environments of the platform, named once


class Refused(Exception):
    """A precondition that the run refuses to start without: nothing has been changed (exit 2 or 1)."""


class NoManualCorrection(Exception):
    """The treatment has nothing a person could do to correct a drift (spec 013b): the scenario records it as a finding, not as a failed check."""


class Sh:
    """The real commands. `run` captures; `spawn` starts a background process whose output goes to files and which `stop` ends."""

    def __init__(self, env=None):
        self.env = env

    def run(self, args, cwd=None, env=None, timeout=None, stdin=None, clean=False):
        e = {} if clean else dict(self.env if self.env is not None else os.environ)  # clean: `env` is the whole environment
        if env:
            e.update(env)
        try:
            r = subprocess.run(args, cwd=cwd, env=e, capture_output=True, text=True, timeout=timeout, input=stdin)
        except subprocess.TimeoutExpired as x:
            return Out(124, (x.stdout or b"").decode() if isinstance(x.stdout, bytes) else (x.stdout or ""), f"timed out after {timeout} s: {' '.join(args[:3])}")
        return Out(r.returncode, r.stdout, r.stderr)

    def spawn(self, args, out_path, err_path, cwd=None, env=None):
        e = dict(self.env if self.env is not None else os.environ)
        if env:
            e.update(env)
        o, er = open(out_path, "ab"), open(err_path, "ab")
        p = subprocess.Popen(args, cwd=cwd, env=e, stdout=o, stderr=er)
        return Proc(p, [o, er])


class Proc:
    def __init__(self, p, files):
        self.p, self.files = p, files

    def stop(self):
        """SIGTERM and wait: the exit status is returned, never raised."""
        if self.p.poll() is None:
            self.p.terminate()
        try:
            rc = self.p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.p.kill()
            rc = self.p.wait()
        for f in self.files:
            f.close()
        return rc


class Clock:
    def now(self):
        return time.time()

    def sleep(self, s):
        time.sleep(s)

    def utc_ms(self):
        return E.now_ts()


def wait_until(clock, limit, fn, interval=5):
    """True when `fn()` is truthy before `limit` seconds have passed; the first call is made at once."""
    t0 = clock.now()
    while True:
        try:
            if fn():
                return True
        except (RuntimeError, ValueError, KeyError, OSError):
            pass
        if clock.now() - t0 >= limit:
            return False
        clock.sleep(interval)


def host_numbers():
    """(MemAvailable in MiB, load average of 1 minute)."""
    with open("/proc/meminfo") as f:
        mem = next(int(line.split()[1]) // 1024 for line in f if line.startswith("MemAvailable:"))
    with open("/proc/loadavg") as f:
        load = float(f.read().split()[0])
    return mem, load


def host_quiet(numbers=host_numbers):
    mem, load = numbers()
    return mem >= MIN_MEM_MIB and int(load) < MAX_LOAD


def real_kube_sha():
    """sha256 of the user's own ~/.kube/config ('absent' without one): the runs never touch it, and prove it."""
    f = os.path.join(os.path.expanduser("~"), ".kube", "config")
    if not os.path.isfile(f):
        return "absent"
    with open(f, "rb") as h:
        return hashlib.sha256(h.read()).hexdigest()


class Ctx:
    """What one run knows: the treatment, the scenario, where the evidence goes, the clock and the commands, and the checks made so far (`checks.tsv`)."""

    def __init__(self, sh, clock, treatment, scenario, evid, work, repo, push_repo, run_id, keep=False, numbers=host_numbers, out=print, env=DEFAULT_ENV):
        if env not in ENVIRONMENTS:
            raise Refused(f"the environment {env!r} is not one of {', '.join(ENVIRONMENTS)}")
        self.env, self.cluster = env, f"{env}-cluster"
        self.sh, self.clock, self.treatment, self.scenario = sh, clock, treatment, scenario
        self.evid, self.work, self.repo, self.push_repo, self.run_id = evid, work, repo, push_repo, run_id
        self.keep, self.numbers, self.out = keep, numbers, out
        self.checks, self.failed, self.step_name = 0, 0, ""
        self.events = os.path.join(evid, "events.jsonl")
        self.base_args = ["--file", self.events, "--run-id", run_id, "--scenario", scenario]
        self.args = self.base_args + ["--treatment", treatment]
        self.kube_dir = os.path.join(work, "kube")
        self.kubeconfig = os.path.join(self.kube_dir, f"{self.cluster}.kubeconfig")
        self.state_file = os.path.join(work, "state.env")
        self.state = {}

    def path(self, *p):
        return os.path.join(self.evid, *p)

    def app_name(self, app):
        """The ArgoCD Application and the namespace of `app` in this run's environment."""
        return f"{app}-{self.env}"

    def step(self, text):
        self.step_name = text
        self.out(f"-- {text}")

    def check(self, desc, ok):
        """`ok` is a value or a callable; an exception is a failed check, with its message printed."""
        self.checks += 1
        try:
            result = bool(ok() if callable(ok) else ok)
        except Exception as x:  # noqa: BLE001  (a check never stops the run by raising: it fails)
            self.out(f"     ({type(x).__name__}: {str(x)[:200]})")
            result = False
        self.out(("ok   " if result else "FAIL ") + desc)
        if not result:
            self.failed += 1
        with open(self.path("checks.tsv"), "a") as f:
            f.write(f"{self.step_name}\t{desc}\t{'ok' if result else 'FAIL'}\n")
        return result

    def host_row(self, phase):
        mem, load = self.numbers()
        with open(self.path("host.csv"), "a") as f:
            f.write(f"{phase},{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(self.clock.now()))},{mem},{load}\n")

    def save(self, **kv):
        """The state the abort phase needs, and the evidence's state.csv, survive a crash: one line per fact."""
        self.state.update(kv)
        with open(self.state_file, "w") as f:
            for k, v in self.state.items():
                f.write(f"{k}={v}\n")

    def load_state(self):
        self.state = {}
        if os.path.isfile(self.state_file):
            with open(self.state_file) as f:
                for line in f:
                    k, _, v = line.rstrip("\n").partition("=")
                    if k:
                        self.state[k] = v
        return self.state

    def kubectl(self, *args, timeout=120):
        return self.sh.run(["kubectl", "--kubeconfig", self.kubeconfig, "--request-timeout=60s", *args], timeout=timeout)

    def kubectl_json(self, *args):
        r = self.kubectl(*args, "-o", "json")
        if r.rc != 0:
            raise RuntimeError(f"kubectl {' '.join(args[:3])} failed: {r.err.strip()[:200]}")
        return json.loads(r.out)

    def events_py(self, *args, timeout=300, cwd=None):
        return self.sh.run([sys.executable, os.path.join(REPO, "scripts", "events", "events.py"), *args], cwd=cwd, timeout=timeout)

    def append_csv(self, name, line):
        with open(self.path(name), "a") as f:
            f.write(line + "\n")


def clean_tree(sh, repo):
    """True when no tracked file of `repo` is modified (the evidence comes from a committed tree, docs/evidence.md rule 2)."""
    r = sh.run(["git", "-C", repo, "status", "--porcelain", "--untracked-files=no"])
    return r.rc == 0 and r.out.strip() == ""


def loopback_kubeconfig(path):
    """The kubeconfig is a file that names a loopback API server only (principle IX); raises Refused otherwise. Read as text: no cluster is asked."""
    if not os.path.isfile(path):
        raise Refused(f"the kubeconfig {path} is not readable")
    with open(path) as f:
        servers = re.findall(r"^\s*server:\s*(\S+)\s*$", f.read(), re.M)
    if not servers:
        raise Refused(f"the kubeconfig {path} names no API server")
    for s in servers:
        if not re.match(r"^https://(127\.0\.0\.1|localhost|\[::1\]):\d+$", s):
            raise Refused(f"the API server '{s}' is not loopback (the experiment clusters listen on loopback only)")
    return servers[0]
