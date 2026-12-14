#!/usr/bin/env python3
"""The pull_request workflow runs that GitHub created for the promotion pull requests of a gate test (spec 007): what happened to the CI of a pull request that the
workflow token opened. Reads the heads of prs/pr-qa.json and prs/pr-prod.json of an evidence directory, asks the GitHub API (through `gh`, read-only) and writes
raw/pr-runs.json. No person's name is kept: only whether a run was started again by a person.

usage: promotion_pr_runs.py EVIDENCE_DIR [OWNER/REPO]
"""
import json
import pathlib
import subprocess
import sys


def gh(*args):
    for _ in range(4):
        p = subprocess.run(["gh", *args], capture_output=True, text=True)
        if p.returncode == 0:
            return json.loads(p.stdout)
    raise SystemExit(f"gh {' '.join(args)} failed: {p.stderr.strip()[:200]}")


def main(d, repo):
    d = pathlib.Path(d)
    heads = {}
    for label in ("qa", "prod"):
        j = json.loads((d / "prs" / f"pr-{label}.json").read_text())
        heads[j["head"]] = {"pull_request": j["number"], "target": label}
    runs = gh("api", f"repos/{repo}/actions/runs?event=pull_request&per_page=100")["workflow_runs"]
    out = []
    for r in sorted(runs, key=lambda r: (r["head_branch"], r["name"])):
        if r["head_branch"] not in heads:
            continue
        jobs = gh("api", f"repos/{repo}/actions/runs/{r['id']}/jobs")["total_count"]
        out.append({**heads[r["head_branch"]], "workflow": r["name"], "event": r["event"], "opened_by_bot": r["actor"]["login"].endswith("[bot]"),
                    "started_again_by_a_person": not r["triggering_actor"]["login"].endswith("[bot]"), "attempts": r["run_attempt"], "status": r["status"],
                    "conclusion": r["conclusion"], "jobs_in_latest_attempt": jobs})
    (d / "raw").mkdir(exist_ok=True)
    (d / "raw" / "pr-runs.json").write_text(json.dumps(out, indent=1))
    print(f"{len(out)} pull_request runs recorded in {d / 'raw' / 'pr-runs.json'}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else "triplom/infrastructure-repo-argocd"))
