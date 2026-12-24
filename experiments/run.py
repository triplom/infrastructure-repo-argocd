#!/usr/bin/env python3
"""The experiment runner (spec 013a, scenarios of 013b): one scenario of the validation matrix against one treatment, on a throw-away cluster, with evidence.

  experiments/run.py --treatment push|pull-polling|pull-webhook --scenario incremental-change|rollback|first-deploy|drift-scale|drift-edit|drift-delete --github --evidence DIR [--push-repo DIR] [--keep]
  experiments/run.py --treatment T --scenario S --github --evidence DIR --phase abort [--push-repo DIR]       best effort: revert the change if it is still on main, remove what the run created

Every real run changes a public repository (a source change and its revert, and the tag commits of the pipeline's bot) and the host (one cluster), so it refuses without --github and needs
the owner's go-ahead. Safety (principle IX): explicit kubeconfig files in a directory of this checkout, loopback clusters only, the user's own kubeconfig asserted unchanged, no change of the current context, main
restored by git revert, never a force push. The parent writes the evidence (manifest, transcript, tables, screenshots, leak scan, checksums); the child runs the scenario.
Exit codes: 0 every check passed | 1 a check failed or the run failed | 2 usage or a refused precondition.
"""
import argparse
import getpass
import hashlib
import os
import shutil
import signal
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from xp import scenarios  # noqa: E402
from xp.core import REPO, Clock, Ctx, Refused, Sh, clean_tree  # noqa: E402
from xp.drivers import DRIVERS  # noqa: E402
from xp.gitops import Gh, Work  # noqa: E402

TOOLS = ("gh", "git", "python3", "jq", "kind", "kubectl", "kustomize", "helm")
STALE = ("real.log", "checks.tsv", "events.jsonl", "watch.jsonl", "watch.err", "intervals.csv", "clock.csv", "validate.txt", "state.csv", "host.csv", "detection-status.json", "applications-before.json",
         "applications-after.json", "settings-before.json", "settings-after.json", "samples.csv", "steps.csv", "baseline.csv", "workloads.csv", "one-time.csv", "result.json", "result.md", "tables.md", "SHA256SUMS", "ci")


def parse(argv):
    p = argparse.ArgumentParser(prog="run.py", add_help=True)
    p.add_argument("--treatment", required=True, choices=sorted(DRIVERS))
    p.add_argument("--scenario", required=True)
    p.add_argument("--github", action="store_true")
    p.add_argument("--evidence", required=True)
    p.add_argument("--push-repo", default="")
    p.add_argument("--keep", action="store_true")
    p.add_argument("--phase", default="run", choices=("run", "abort"))
    p.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    return p.parse_args(argv)


def refuse(msg):
    print(f"REFUSING: {msg}", file=sys.stderr)
    return 2


def check_args(a):
    if not a.github:
        return refuse("to run without --github: this run commits to the repository of the treatment and runs its workflow (the owner's go-ahead is needed)")
    if a.scenario not in scenarios.SCENARIOS:
        return refuse(f"the scenario '{a.scenario}' is not implemented (known: {', '.join(sorted(scenarios.SCENARIOS))})")
    if a.treatment == "push" and not (a.push_repo and os.path.isdir(a.push_repo)):
        return refuse("the treatment push needs --push-repo DIR (a checkout of the push repository)")
    return 0


def redactions(push_repo):
    pairs = [(REPO, "<repo>"), (os.path.expanduser("~"), "~")]
    if push_repo:
        pairs.insert(0, (os.path.abspath(push_repo), "<push-repo>"))
    return pairs


def remove(path):
    if os.path.isdir(path):
        shutil.rmtree(path)
    elif os.path.exists(path):
        os.remove(path)


def parent(a):
    evid = os.path.abspath(a.evidence)
    os.makedirs(evid, exist_ok=True)
    sh = Sh()
    if a.phase == "run":
        if not clean_tree(sh, REPO):
            return refuse("to write evidence: tracked files of this repository are modified. Commit first (docs/evidence.md, rule 2).")
        if a.push_repo and not clean_tree(sh, a.push_repo):
            return refuse("to write evidence: tracked files of the push repository are modified.")
        manifest = [sys.executable, os.path.join(REPO, "scripts", "evidence", "env_manifest.py"), "--out", os.path.join(evid, "env-manifest.json")]
        if a.push_repo:
            manifest += ["--other", a.push_repo]
        if subprocess.run(manifest).returncode != 0:
            return refuse("the environment manifest could not be written")
        for n in STALE:
            remove(os.path.join(evid, n))
        shots = os.path.join(evid, "screenshots")
        for n in os.listdir(shots) if os.path.isdir(shots) else []:
            if n.startswith("real-"):
                remove(os.path.join(shots, n))
        os.makedirs(os.path.join(evid, "ci"), exist_ok=True)
    log = os.path.join(evid, "real.log" if a.phase == "run" else "real-abort.log")
    cmd = [sys.executable, os.path.abspath(__file__), "--child", "--github", "--treatment", a.treatment, "--scenario", a.scenario, "--evidence", evid, "--phase", a.phase]
    if a.push_repo:
        cmd += ["--push-repo", os.path.abspath(a.push_repo)]
    if a.keep:
        cmd.append("--keep")
    pairs = redactions(a.push_repo)
    child_proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    with open(log, "w") as f:
        for line in child_proc.stdout:
            for old, new in pairs:
                line = line.replace(old, new)
            sys.stdout.write(line)
            sys.stdout.flush()
            f.write(line)
    rc = child_proc.wait()
    if a.phase == "run" and rc == 0:
        rc = evidence(a, evid, sh)
    return rc


def evidence(a, evid, sh):
    drv = DRIVERS[a.treatment](None, REPO, os.path.abspath(a.push_repo) if a.push_repo else "")
    ctx = Ctx(sh, Clock(), a.treatment, a.scenario, evid, "", REPO, a.push_repo, "tables")
    if a.scenario not in scenarios.NO_EVENTS:
        t = drv.tables(ctx, evid)
        sys.stdout.write(t.out)
        if t.rc != 0:
            print(t.err, file=sys.stderr)
            return 1
    r = sh.run([sys.executable, os.path.join(HERE, "cell_tables.py"), "run", evid])
    sys.stdout.write(r.out)
    if r.rc != 0:
        print(r.err, file=sys.stderr)
        return 1
    try:
        import PIL  # noqa: F401
    except ImportError:
        print("note: PIL is not installed: no terminal screenshots")
    else:
        os.makedirs(os.path.join(evid, "screenshots"), exist_ok=True)
        subprocess.run([sys.executable, os.path.join(REPO, "scripts", "evidence", "term_shot.py"), os.path.join(evid, "real.log"), os.path.join(evid, "screenshots", "real"),
                        "--title", f"experiments/run.py {a.treatment} {a.scenario}"], check=False)
    leaks = leak_scan(evid)
    if leaks:
        print(f"ERROR: the evidence names the user or the host: {', '.join(leaks)}", file=sys.stderr)
        return 1
    write_sums(evid)
    return 0


def leak_scan(evid):
    needles = [getpass.getuser(), socket.gethostname()]
    found = []
    for root, _, files in os.walk(evid):
        for n in files:
            p = os.path.join(root, n)
            with open(p, "rb") as h:
                data = h.read()
            if b"\0" in data:
                continue
            if any(x.encode() in data for x in needles if x):
                found.append(os.path.relpath(p, evid))
    return found


def write_sums(evid):
    rows = []
    for root, _, files in os.walk(evid):
        for n in files:
            p = os.path.join(root, n)
            if n != "SHA256SUMS":
                with open(p, "rb") as h:
                    rows.append(("./" + os.path.relpath(p, evid), hashlib.sha256(h.read()).hexdigest()))
    with open(os.path.join(evid, "SHA256SUMS"), "w") as f:
        for rel, digest in sorted(rows):
            f.write(f"{digest}  {rel}\n")


def child(a):
    missing = [t for t in TOOLS if not shutil.which(t) and not os.path.exists(os.path.join(REPO, ".tools", "bin", t))]
    if missing:
        return refuse(f"tool(s) not found: {', '.join(missing)}")
    tok = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True)
    if tok.returncode != 0 or not tok.stdout.strip():
        return refuse("gh is not logged in (gh auth login)")
    env = dict(os.environ, GH_TOKEN=tok.stdout.strip(), GIT_TERMINAL_PROMPT="0", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="credential.helper",
               GIT_CONFIG_VALUE_0="!gh auth git-credential", PATH=f"{REPO}/.tools/bin:{os.environ.get('PATH', '')}")
    sh, clock = Sh(env), Clock()
    if subprocess.run(["gh", "api", "user", "--jq", ".login"], capture_output=True, env=env).returncode != 0:
        return refuse("the GitHub token of gh does not work")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(1))
    push_repo = os.path.abspath(a.push_repo) if a.push_repo else ""
    work_root = os.path.join(REPO, ".tools", "experiments", a.treatment)
    os.makedirs(os.path.join(work_root, "kube"), exist_ok=True)
    drv_cls = DRIVERS[a.treatment]
    gh = Gh(sh, clock, drv_cls.github_repo, env)
    drv = drv_cls(gh, REPO, push_repo)
    work = Work(sh, drv.url, os.path.join(work_root, "clone"))
    run_id = f"xp-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    ctx = Ctx(sh, clock, a.treatment, a.scenario, os.path.abspath(a.evidence), work_root, REPO, push_repo, run_id, keep=a.keep, env=scenarios.environment(a.scenario))
    run_fn, abort_fn = scenarios.SCENARIOS[a.scenario]
    if a.phase == "abort":
        return abort_fn(ctx, drv, work, gh)
    if os.path.isfile(ctx.state_file):
        return refuse(f"a previous run left its state ({ctx.state_file}): run with --phase abort first")
    with open(ctx.path("checks.tsv"), "w") as f:
        f.write("step\tcheck\tresult\n")
    with open(ctx.path("host.csv"), "w") as f:
        f.write("phase,time_utc,mem_available_mib,load1\n")
    rc = 1
    try:
        rc = run_fn(ctx, drv, work, gh)
    except Refused as x:
        print(f"REFUSED: {x}", file=sys.stderr)
        rc = 1
    except BaseException as x:  # noqa: BLE001  (any failure, a signal included, ends in the abort phase)
        print(f"ERROR: {type(x).__name__}: {str(x)[:300]}", file=sys.stderr)
        rc = 1
    if rc != 0 or ctx.failed:
        if ctx.load_state().get("BASE_SHA"):
            print("the run failed: reverting the change, removing the cluster", file=sys.stderr)
            abort_fn(ctx, drv, work, gh)
        else:
            print("the run failed before anything of ours was created: nothing to remove", file=sys.stderr)
            if os.path.isfile(ctx.state_file):
                os.remove(ctx.state_file)
        rc = 1
    elif os.path.isfile(ctx.state_file):
        os.remove(ctx.state_file)
    return rc


def main(argv):
    a = parse(argv)
    bad = check_args(a)
    if bad:
        return bad
    return child(a) if a.child else parent(a)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
