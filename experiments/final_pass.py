#!/usr/bin/env python3
"""The final pass (spec 010): every cell of the matrix once, with experiments/run.py, one after another, all from the same code. It stops at the first cell that fails; a cell is run again only with a
named cause, and every attempt has its row in pass.csv.

  experiments/final_pass.py --evidence DIR --push-repo DIR [--keep-last]                      run what is left (--keep-last: the cluster of the last cell stays)
  experiments/final_pass.py --evidence DIR --list                                             where each cell stands
  experiments/final_pass.py --evidence DIR --push-repo DIR --retry CELL --reason "network: ..."
  experiments/final_pass.py --evidence DIR --push-repo DIR --accept CELL --reason "result: ..."
  experiments/final_pass.py --evidence DIR --push-repo DIR --new-code --reason "instrument: ..."

CELL is scenario/treatment. A retry needs a cause: host, network, github or instrument. --accept keeps a failed check that is how the treatment behaved. The data of a failed attempt goes to
DIR/../failed/. --new-code records that both checkouts and both `main` moved on because a fault of the instrument was fixed: the cells that have a result keep it. Exit codes: 0 done | 1 a cell failed or is unanswered | 2 usage, or a cell that could not start (nothing was run for it). Every real run has side effects on GitHub and needs the
owner's go-ahead.
"""
import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import matrix_tables  # noqa: E402
from xp.core import host_numbers, host_quiet  # noqa: E402

SLUGS = {"pull": "triplom/infrastructure-repo-argocd", "push": "triplom/infrastructure-repo"}
CLUSTERS = ("dev-cluster", "qa-cluster", "prod-cluster")
CAUSES = ("host", "network", "github", "instrument")
FIELDS = ("cell", "attempt", "start_utc", "end_utc", "exit_code", "outcome", "reason")
IDLE_WAIT_S, QUIET_WAIT_S, POLL_S = 3600, 1200, 30


class Stop(Exception):
    """A cell cannot start, or a question about the machine or GitHub got no answer."""


class World:
    """What the pass asks of this machine and of GitHub."""

    def __init__(self, repos, slugs=SLUGS):
        self.repos, self.slugs = repos, dict(slugs)
        self.runner_script = os.path.join(HERE, "run.py")

    def ask(self, args):
        env = dict(os.environ, PATH=os.environ.get("PATH", "") + os.pathsep + os.path.join(REPO, ".tools", "bin"))
        r = subprocess.run(args, capture_output=True, text=True, timeout=120, env=env)
        if r.returncode != 0:
            raise Stop(f"`{' '.join(args[:3])}` failed: {r.stderr.strip()[:200]}")
        return r.stdout

    def git(self, name, *args):
        return self.ask(["git", "-C", self.repos[name], *args]).strip()

    def commit(self, name):
        return self.git(name, "rev-parse", "HEAD")

    def tree(self, name):
        return self.git(name, "rev-parse", "HEAD^{tree}")

    def is_clean(self, name):
        return self.git(name, "status", "--porcelain", "--untracked-files=no") == ""

    def main_tree(self, name):
        sha = self.ask(["gh", "api", f"repos/{self.slugs[name]}/git/ref/heads/main", "--jq", ".object.sha"]).strip()
        return self.ask(["gh", "api", f"repos/{self.slugs[name]}/git/commits/{sha}", "--jq", ".tree.sha"]).strip()

    def busy(self, name):
        out = self.ask(["gh", "api", f"repos/{self.slugs[name]}/actions/runs?per_page=50", "--jq", ".workflow_runs[] | [.status, .name] | @tsv"])
        found = []
        for line in out.splitlines():
            status, _, workflow = line.partition("\t")
            if status != "completed":
                found.append(workflow)
        return found

    def runner_online(self):
        count = self.ask(["gh", "api", f"repos/{self.slugs['push']}/actions/runners", "--jq", '[.runners[] | select(.status == "online" and (.labels | map(.name) | index("kind")))] | length'])
        return int(count) >= 1

    def clusters(self):
        return [c for c in self.ask(["kind", "get", "clusters"]).split() if c in CLUSTERS]

    def host(self):
        return host_numbers()

    def now(self):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def clock(self):
        return time.monotonic()

    def sleep(self, seconds):
        time.sleep(seconds)

    def run_cell(self, scenario, treatment, directory, keep):
        cmd = [sys.executable, self.runner_script, "--treatment", treatment, "--scenario", scenario, "--github", "--evidence", directory, "--push-repo", self.repos["push"]]
        if keep:
            cmd.append("--keep")
        process = subprocess.Popen(cmd)
        while True:
            try:
                return process.wait()
            except KeyboardInterrupt:
                print("interrupted: waiting for the runner to remove what it created", flush=True)

    def leaks(self, directory):
        import run
        return run.leak_scan(directory)

    def finish(self, directory, scenario, treatment):
        """What the runner does after a run that passed (tables, terminal screenshot, leak scan, checksums), for an attempt that is kept although a check failed."""
        import run
        args = argparse.Namespace(treatment=treatment, scenario=scenario, push_repo=self.repos["push"])
        return "" if run.evidence(args, directory, run.Sh()) == 0 else "the tables or the leak scan failed (see above)"


def cells():
    data = matrix_tables.load(os.path.join(HERE, "matrix.json"))
    return [f"{s}/{t}" for s, t in matrix_tables.cells(data)]


def read_rows(evidence):
    path = os.path.join(evidence, "pass.csv")
    if not os.path.isfile(path):
        return []
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def write_rows(evidence, rows):
    path = os.path.join(evidence, "pass.csv")
    with open(path + ".new", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    os.replace(path + ".new", path)


def state_of(rows, cell):
    return next((r["outcome"] for r in reversed(rows) if r["cell"] == cell), None)


def directory_of(evidence, cell):
    return os.path.join(evidence, *cell.split("/"))


def set_aside_path(evidence, cell, attempt):
    return os.path.join(os.path.dirname(evidence), "failed", f"{cell.replace('/', '-')}-{attempt}")


def set_aside(evidence, cell, attempt):
    source, target = directory_of(evidence, cell), set_aside_path(evidence, cell, attempt)
    if os.path.isdir(source):
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.move(source, target)


def reason_is(reason, causes):
    cause, _, text = (reason or "").partition(":")
    return cause.strip() in causes and text.strip() != ""


def read_record(evidence):
    path = os.path.join(evidence, "pass.json")
    if not os.path.isfile(path):
        return None
    with open(path) as f:
        return json.load(f)


def check_code(world, repositories):
    """Both checkouts and both `main` hold what they held when the pass began."""
    for name, repo in repositories.items():
        if world.commit(name) != repo["commit"]:
            raise Stop(f"the checkout of the {name} repository is no longer at {repo['commit'][:7]}")
        if not world.is_clean(name):
            raise Stop(f"tracked files of the {name} repository are modified")
        if world.main_tree(name) != repo["tree"]:
            raise Stop(f"main of {repo['slug']} does not hold the same files as the checkout at {repo['commit'][:7]}")


def snapshot(world):
    return {name: {"slug": slug, "commit": world.commit(name), "tree": world.tree(name)} for name, slug in SLUGS.items()}


def current(record):
    """The code the pass runs now: what it began with, or what the last recorded change brought."""
    return record["changes"][-1]["repositories"] if record.get("changes") else record["repositories"]


def write_record(evidence, record):
    with open(os.path.join(evidence, "pass.json"), "w") as f:
        json.dump(record, f, indent=2)
        f.write("\n")


def begin(evidence, world):
    repositories = snapshot(world)
    check_code(world, repositories)
    record = {"started_utc": world.now(), "repositories": repositories}
    os.makedirs(evidence, exist_ok=True)
    write_record(evidence, record)
    write_rows(evidence, [])
    return record


def new_code(args, evidence, world):
    record = read_record(evidence)
    if record is None or not reason_is(args.reason, ("instrument",)):
        print('--new-code needs a pass that has begun and --reason "instrument: what was wrong"')
        return 2
    repositories = snapshot(world)
    if all(repositories[name]["commit"] == current(record)[name]["commit"] for name in repositories):
        print("nothing to record: the checkouts are at the commits the pass already runs")
        return 2
    check_code(world, repositories)  # the new code is what both main hold
    record.setdefault("changes", []).append({"utc": world.now(), "reason": args.reason, "repositories": repositories})
    write_record(evidence, record)
    print("recorded: the next cells run " + ", ".join(f"{name} at {repo['commit'][:7]}" for name, repo in repositories.items()))
    return 0


def wait_for(world, limit, ok, what):
    start = world.clock()
    while not ok():
        if world.clock() - start >= limit:
            raise Stop(f"{what} after {limit} s")
        world.sleep(POLL_S)


def quiet(numbers):
    return host_quiet(lambda: numbers)


def ready(world, record, treatment):
    check_code(world, current(record))
    if world.clusters():
        raise Stop(f"a cluster of the experiment exists: {', '.join(world.clusters())}")
    if treatment == "push" and not world.runner_online():
        raise Stop("no self-hosted runner with the label kind is online")
    wait_for(world, IDLE_WAIT_S, lambda: not any(world.busy(name) for name in SLUGS), "a workflow run is still queued or in progress")
    wait_for(world, QUIET_WAIT_S, lambda: quiet(world.host()), "the host is not quiet")


def complete(directory, repositories):
    """A result and the manifest of the code the pass runs."""
    if not (os.path.isfile(os.path.join(directory, "result.json")) and os.path.isfile(os.path.join(directory, "env-manifest.json"))):
        return False
    with open(os.path.join(directory, "env-manifest.json")) as f:
        env = json.load(f)
    for name, tree in (("pull", env.get("git")), ("push", env.get("git_other_repository"))):
        same = tree is not None and tree["commit"] == repositories[name]["commit"]
        untouched = tree is not None and tree["tracked_files_modified"] is False
        if not (same and untouched):
            return False
    return True


def accept(args, evidence, rows, world):
    cell = args.accept
    if state_of(rows, cell) != "failed" or not reason_is(args.reason, ("result",)):
        print('--accept needs a cell whose last attempt failed and --reason "result: ..."')
        return 2
    source = set_aside_path(evidence, cell, sum(r["cell"] == cell for r in rows))
    record = read_record(evidence)
    if not complete(source, current(record)):
        print(f"{cell}: there is no result.json of this pass's code in {os.path.basename(source)}: the run did not get far enough to record one")
        return 2
    target = directory_of(evidence, cell)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(source, target)
    scenario, treatment = cell.split("/")
    problem = world.finish(target, scenario, treatment)
    if problem:
        shutil.move(target, source)
        print(f"{cell}: not kept: {problem}")
        return 2
    last = next(r for r in reversed(rows) if r["cell"] == cell)
    last.update(outcome="accepted", reason=args.reason)
    write_rows(evidence, rows)
    print(f"{cell}: kept as the result")
    return 0


def run_pass(args, evidence, rows, order, world):
    if args.retry and (args.retry not in order or state_of(rows, args.retry) not in ("failed", "running") or not reason_is(args.reason, CAUSES)):
        print(f'--retry needs the cell that failed and --reason "<cause>: what happened", with one of the causes {", ".join(CAUSES)}')
        return 2
    record = read_record(evidence) or begin(evidence, world)
    for cell in order:
        state = state_of(rows, cell)
        if state in ("done", "accepted"):
            continue
        if state in ("failed", "running") and cell != args.retry:
            print(f"{cell}: its last attempt is '{state}'. Answer it first: --retry {cell} --reason '<{'|'.join(CAUSES)}>: ...', or --accept {cell} --reason 'result: ...' if the failed check is how "
                  "the treatment behaved")
            return 1
        scenario, treatment = cell.split("/")
        ready(world, record, treatment)
        attempt = 1 + sum(r["cell"] == cell for r in rows)
        if state == "running":
            rows[[i for i, r in enumerate(rows) if r["cell"] == cell][-1]]["outcome"] = "interrupted"
            set_aside(evidence, cell, attempt - 1)
        directory = directory_of(evidence, cell)
        row = dict(cell=cell, attempt=str(attempt), start_utc=world.now(), end_utc="", exit_code="", outcome="running", reason=args.reason if cell == args.retry else "")
        rows.append(row)
        write_rows(evidence, rows)
        print(f"=== {order.index(cell) + 1}/{len(order)} {cell}, attempt {attempt}", flush=True)
        keep = args.keep_last and cell == order[-1]
        rc = world.run_cell(scenario, treatment, directory, keep)
        if rc == 2:
            rows.pop()
            write_rows(evidence, rows)
            shutil.rmtree(directory, ignore_errors=True)
            print(f"NOT STARTED: the runner refused {cell} (see above)")
            return 2
        ok = rc == 0 and complete(directory, current(record))
        row.update(end_utc=world.now(), exit_code=str(rc), outcome="done" if ok else "failed")
        write_rows(evidence, rows)
        if not ok:
            set_aside(evidence, cell, attempt)  # out of the results
            kept = set_aside_path(evidence, cell, attempt)
            leaks = world.leaks(kept) if os.path.isdir(kept) else []
            if leaks:
                print(f"WARNING: do not commit {kept}: it names the user or the host in {', '.join(leaks)}")
            print(f"STOPPED: {cell} failed (exit {rc}); its data is in {os.path.relpath(kept, os.path.dirname(evidence))}")
            return 1  # a failed cell stops the pass
    print(f"all {len(order)} cells have a result")
    return 0


def main(argv, world=None):
    p = argparse.ArgumentParser(prog="final_pass.py")
    p.add_argument("--evidence", required=True)
    p.add_argument("--push-repo", default="")
    p.add_argument("--list", action="store_true")
    p.add_argument("--retry", default="")
    p.add_argument("--accept", default="")
    p.add_argument("--new-code", action="store_true")
    p.add_argument("--reason", default="")
    p.add_argument("--keep-last", action="store_true")
    args = p.parse_args(argv)
    evidence = os.path.abspath(args.evidence)
    order, rows = cells(), read_rows(evidence)
    if args.list:
        for cell in order:
            print(cell, state_of(rows, cell) or "-")
        return 0
    if world is None:
        if not os.path.isdir(args.push_repo):
            print("--push-repo DIR (a checkout of the push repository) is needed", file=sys.stderr)
            return 2
        world = World({"pull": REPO, "push": os.path.abspath(args.push_repo)})
    try:
        if args.new_code:
            return new_code(args, evidence, world)
        if args.accept:
            return accept(args, evidence, rows, world)
        return run_pass(args, evidence, rows, order, world)
    except Stop as x:
        print(f"NOT STARTED: {x}")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
