"""Static checks of the promotion by pull request (spec 007): the workflow, the scripts, CODEOWNERS, the overlays' tags, the documents, the shared files.

Called by static_checks.py (run_checks); `mutations()` gives the deliberate drifts of its self-test. No cluster and no network needed.
"""
import glob
import os
import re
import subprocess

import yaml

WF = ".github/workflows/promote.yaml"
LEGACY = ".github/workflows/promote-apps.yaml"
OPEN_PR = "scripts/promote/open-pr.sh"
PROTECT = "scripts/promote/protect.sh"
PROMOTE = "scripts/promote/promote.py"
FILES = (PROMOTE, "scripts/promote/tests/test_promote.py", OPEN_PR, PROTECT, WF, ".github/CODEOWNERS", "docs/promotion.md", "docs/decisions/007-promotion-pull-request.md",
         "argocd/tests/promotion.sh", "argocd/tests/promotion_evidence_tables.py", ".github/workflows/promotion-checks.yaml", "argocd/tests/promotion_stub_test.py", "argocd/tests/promotion_gate.sh", "argocd/tests/promotion_gate_tables.py", "argocd/tests/promotion_pr_runs.py", "scripts/promote/workflow-prs.sh", "argocd/tests/workflow_prs_test.py")
GATE = "argocd/tests/promotion_gate.sh"
FORBIDDEN = {
    "kubeconfig": r"KUBECONFIG|kubeconfig",
    "kubectl": r"\bkubectl\b",
    "ArgoCD CLI": r"\bargocd\s+(login|app|proj|cluster|repo|admin|version)\b|argocd-linux",
    "context switch": r"use-context|set-context",
    "masked failure": r"\|\|\s*true\b|continue-on-error:\s*true",
    "[skip ci]": r"\[skip ci\]|\[ci skip\]",
    "secret other than the workflow token": r"secrets\.(?!GITHUB_TOKEN\b)\w+",
}


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def exists(root, rel):
    return os.path.exists(os.path.join(root, rel))


def load(root, rel):
    try:
        return yaml.safe_load(read(root, rel))
    except (OSError, yaml.YAMLError):
        return None


def code(text):
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))


def check_promotion(root, res):
    missing = [f for f in FILES if not exists(root, f)]
    res.check(not missing, "the promotion scripts, the workflow, CODEOWNERS, the documents and the tests exist", f"missing: {missing}")
    res.check(not exists(root, LEGACY), f"legacy {LEGACY} is removed (direct commit, latest argocd CLI, kubeconfig secret, use-context, masked failures)", f"legacy {LEGACY} must be removed")

    # the workflow
    wf = load(root, WF) if exists(root, WF) else None
    if isinstance(wf, dict):
        on = wf.get(True, wf.get("on")) or {}
        res.check(set(on) == {"workflow_dispatch"}, f"{WF}: only workflow_dispatch triggers it (a promotion is a deliberate act)", f"{WF}: must be triggered only by workflow_dispatch (got {sorted(on) if isinstance(on, dict) else on})")
        ins = (on.get("workflow_dispatch") or {}).get("inputs") or {}
        res.check({"source", "target", "applications", "base_branch"} <= set(ins) and ins.get("source", {}).get("options") == ["dev", "qa"] and ins.get("target", {}).get("options") == ["qa", "prod"],
                  f"{WF}: inputs source (dev, qa), target (qa, prod), applications, base_branch", f"{WF}: inputs must be source (options dev, qa), target (qa, prod), applications and base_branch")
        job = (wf.get("jobs") or {}).get("promote") or {}
        res.check(job.get("runs-on") == "ubuntu-latest", f"{WF}: a GitHub-hosted runner", f"{WF}: job promote must run on ubuntu-latest")
        res.check((wf.get("permissions") or {}) == {"contents": "read"} and (job.get("permissions") or {}) == {"contents": "write", "pull-requests": "write"},
                  f"{WF}: permissions contents: read, and for the job contents: write and pull-requests: write only", f"{WF}: permissions must be contents: read at the top and contents: write, pull-requests: write for the job and nothing more")
        steps = job.get("steps") or []
        runs = [s.get("run", "") for s in steps if isinstance(s, dict)]
        res.check(not any("${{" in r for r in runs), f"{WF}: no expression inside a run script (inputs reach the script through the environment)", f"{WF}: a run script contains ${{{{ }}}}: pass inputs as environment variables (script injection)")
        res.check(any("scripts/promote/open-pr.sh" in r for r in runs), f"{WF}: it only calls scripts/promote/open-pr.sh", f"{WF}: must call scripts/promote/open-pr.sh")
        env = job.get("env") or {}
        res.check(env.get("GH_TOKEN") == "${{ github.token }}", f"{WF}: the only credential is the workflow's own token", f"{WF}: GH_TOKEN must be ${{{{ github.token }}}}")
    else:
        res.check(False, "", f"{WF} is missing or not YAML")
    text = code(read(root, WF)) if exists(root, WF) else ""
    for what, rx in FORBIDDEN.items():
        res.check(not re.search(rx, text), f"{WF}: no {what}", f"{WF}: contains {what}")
    res.check("git push" not in text, f"{WF}: no git push of its own (the script pushes the promotion branch, never the base)", f"{WF}: must not push by itself")
    unpinned = [m for m in re.findall(r"uses:\s*([^\s@]+)@(\S+)", text) if not re.fullmatch(r"[0-9a-f]{40}", m[1]) and not m[0].startswith("./")]
    res.check(not unpinned, f"{WF}: actions pinned by commit SHA", f"{WF}: unpinned actions {unpinned}")

    # the scripts
    for rel in (OPEN_PR, PROTECT):
        if not exists(root, rel):
            continue
        c = code(read(root, rel))
        res.check(re.search(r"^set -euo pipefail", c, re.M) is not None, f"{rel}: set -euo pipefail", f"{rel}: must start with set -euo pipefail")
        for what, rx in FORBIDDEN.items():
            if what in ("kubeconfig", "kubectl", "ArgoCD CLI", "context switch", "masked failure", "[skip ci]"):
                res.check(not re.search(rx, c), f"{rel}: no {what}", f"{rel}: contains {what}")
    if exists(root, OPEN_PR):
        c = code(read(root, OPEN_PR))
        pushes = re.findall(r"git\s+(?:-c\s+\S+\s+)*push\b[^\n]*", c)
        res.check(len(pushes) == 1 and "refs/heads/${BRANCH}" in pushes[0] and not re.search(r"--force|-f\b|\$\{BASE\}|HEAD:|:main", pushes[0]),
                  f"{OPEN_PR}: pushes the promotion branch only (one explicit refspec, no force, never the base)", f"{OPEN_PR}: must contain exactly one git push of refs/heads/${{BRANCH}}, never forced, never the base (got {pushes})")
        res.check("gh pr create" in c and "--base" in c, f"{OPEN_PR}: opens a pull request against the base", f"{OPEN_PR}: must open the pull request with gh pr create --base")
        res.check("gh label create" in c and "git checkout -q -b" in c and c.index("gh label create") < c.index("git checkout -q -b") and c.count("--label ") >= 2,
                  f"{OPEN_PR}: creates the missing labels before it creates a branch, and labels the pull request", f"{OPEN_PR}: must create the missing labels (gh label create) before the branch and pass --label promotion and --label env:<to> to gh pr create")
        res.check(re.search(r"git\s+(?:-c\s+\S+\s+)*add\s+(?!-A|\.|--all)", c) is not None and not re.search(r"git\s+add\s+(-A|\.|--all)", c), f"{OPEN_PR}: stages explicit paths, never git add -A", f"{OPEN_PR}: must stage explicit paths only")
        for desc, args, word in (("promoting dev straight to prod", ["--from", "dev", "--to", "prod", "--applications", "all"], "prod"), ("a base branch with a space", ["--from", "dev", "--to", "qa", "--applications", "all", "--base", "a b"], "base"),
                                 ("a base branch with shell metacharacters", ["--from", "dev", "--to", "qa", "--applications", "all", "--base", "main;id"], "base"), ("an invalid application list", ["--from", "dev", "--to", "qa", "--applications", "a;b"], "applications"),
                                 ("no target", ["--from", "dev"], "--to")):
            p = subprocess.run(["bash", os.path.join(root, OPEN_PR), *args], cwd=root, capture_output=True, text=True, timeout=60, env=dict(os.environ, GH_TOKEN="x"))
            res.check(p.returncode == 2 and word in p.stderr, f"{OPEN_PR} refuses {desc} with exit 2 before any change", f"{OPEN_PR} must refuse {desc} with exit 2 naming it (exit {p.returncode}: {p.stderr.strip()[:100]!r})")
    if exists(root, PROTECT):
        c = code(read(root, PROTECT))
        res.check("require_code_owner_reviews" in c and "can_approve_pull_request_reviews" in c, f"{PROTECT}: sets code-owner review and the workflow pull-request permission", f"{PROTECT}: must set require_code_owner_reviews and can_approve_pull_request_reviews")
        p = subprocess.run(["bash", os.path.join(root, PROTECT), "--repo", "o/r", "--branch", "main", "--apply"], cwd=root, capture_output=True, text=True, timeout=60)
        res.check(p.returncode == 2 and "--yes" in p.stderr, f"{PROTECT} refuses to apply without --yes (exit 2)", f"{PROTECT} must refuse --apply without --yes with exit 2 (exit {p.returncode}: {p.stderr.strip()[:100]!r})")

    # the live test of the real workflow and the gate: it must be safe to run by mistake and must never use administrator privileges
    if exists(root, GATE):
        g = code(read(root, GATE))
        res.check(re.search(r"^set -euo pipefail", g, re.M) is not None, f"{GATE}: set -euo pipefail", f"{GATE}: must start with set -euo pipefail")
        res.check(not re.search(r"gh\s+pr\s+merge[^\n]*--admin\b", g), f"{GATE}: never merges with administrator privileges (--admin): the gate is shown by what a normal merge is refused", f"{GATE}: must not use --admin")
        res.check(not re.search(r"\bgh\s+pr\s+review\b|\bpulls/\S+/reviews\b|--approve", g), f"{GATE}: never approves anything (the owner approves in the UI)", f"{GATE}: must not approve a pull request")
        for what in ("kubeconfig", "kubectl", "context switch", "masked failure", "[skip ci]"):
            res.check(not re.search(FORBIDDEN[what], g), f"{GATE}: no {what}", f"{GATE}: contains {what}")
        p = subprocess.run(["bash", os.path.join(root, GATE), "--phase", "gate", "--evidence", "/nonexistent-evidence-dir"], cwd=root, capture_output=True, text=True, timeout=60, env=dict(os.environ, GH_TOKEN="x"))
        res.check(p.returncode == 2 and "REFUSING" in p.stderr and not os.path.exists("/nonexistent-evidence-dir"), f"{GATE} refuses to run without --github, before it creates anything (exit 2)", f"{GATE} must refuse without --github with exit 2 and REFUSING (exit {p.returncode}: {p.stderr.strip()[:100]!r})")
        p = subprocess.run(["bash", os.path.join(root, GATE), "--github", "--phase", "gate"], cwd=root, capture_output=True, text=True, timeout=60, env=dict(os.environ, GH_TOKEN="x"))
        res.check(p.returncode == 2 and "--evidence" in p.stderr, f"{GATE} refuses to run without --evidence (exit 2)", f"{GATE} must refuse without --evidence with exit 2 (exit {p.returncode}: {p.stderr.strip()[:100]!r})")

    # the CI job of the checks
    ci = code(read(root, ".github/workflows/promotion-checks.yaml")) if exists(root, ".github/workflows/promotion-checks.yaml") else ""
    res.check(all(w in ci for w in ("argocd/tests/static-checks.sh --self-test", "scripts/promote/tests/test_promote.py --self-test", "argocd/tests/promotion_stub_test.py --self-test", "argocd/tests/workflow_prs_test.py --self-test")) and not re.search(r"\bkind\b.*create|promotion\.sh", ci),
              "promotion-checks.yaml runs the static checks, the unit tests, the stub tests of open-pr.sh and workflow-prs.sh and their self-tests (no cluster, no GitHub side effect)", "promotion-checks.yaml must run the static checks, the unit tests and the stub test with their self-tests, and not the live test")

    # CODEOWNERS
    co = read(root, ".github/CODEOWNERS") if exists(root, ".github/CODEOWNERS") else ""
    res.check(re.search(r"^/apps/\*/overlays/prod/\s+@\S+", co, re.M) is not None, "CODEOWNERS names an owner for the production overlays", "CODEOWNERS must contain `/apps/*/overlays/prod/ @<owner>`")

    # the overlays: every tag immutable
    bad = []
    for f in sorted(glob.glob(os.path.join(root, "apps/*/overlays/*/kustomization.yaml"))):
        for m in re.finditer(r"^\s+newTag:\s*\"?([^\"\s#]+)", open(f, encoding="utf-8").read(), re.M):
            if not re.fullmatch(r"sha-[0-9a-f]{7}", m.group(1)):
                bad.append(f"{os.path.relpath(f, root)}: {m.group(1)}")
    res.check(not bad, "every newTag of every overlay is an immutable sha-<7 hex> tag", f"overlays with a tag that cannot be promoted: {bad[:3]}")

    # the shared files
    pf = read(root, "scripts/parity-files.txt") if exists(root, "scripts/parity-files.txt") else ""
    res.check("scripts/promote/promote.py" in pf and "scripts/promote/tests/" in pf, "promote.py and its tests are listed as shared files (the push scenario promotes the same way)", "scripts/parity-files.txt must list scripts/promote/promote.py and scripts/promote/tests/")

    # documents
    d = read(root, "docs/promotion.md") if exists(root, "docs/promotion.md") else ""
    need = ("promote.py", "open-pr.sh", "CODEOWNERS", "code owner", "approve", "workflow token", "protect.sh", "sha-", "workflow_dispatch")
    res.check(all(w in d for w in need), "docs/promotion.md covers the scripts, the review gate and the trade-off of the workflow token", f"docs/promotion.md must mention {[w for w in need if w not in d]}")


def mutations(sub, append, create):
    """Deliberate drifts of the self-test: (name, function(root))."""
    def drop(rel):
        def f(root):
            os.remove(os.path.join(root, rel))
        return f
    return [
        ("legacy promote-apps.yaml back", create(LEGACY, "name: legacy\n")),
        ("workflow triggered by a push", sub(WF, r"^on:\n", "on:\n  push:\n    branches: [main]\n")),
        ("workflow with a kubeconfig", append(WF, "\n# env: KUBECONFIG: x\n") if False else sub(WF, r"(runs-on: ubuntu-latest)", r"\1\n    env:\n      KUBECONFIG: x")),
        ("workflow masks a failure", sub(WF, r"(open-pr\.sh[^\n]*)", r"\1 || true")),
        ("workflow with [skip ci]", append(WF, "\n      - run: echo '[skip ci]'\n")),
        ("workflow with a personal token", sub(WF, r"GH_TOKEN: \$\{\{ github\.token \}\}", "GH_TOKEN: ${{ secrets.PAT }}")),
        ("workflow with a wider permission", sub(WF, r"pull-requests: write", "pull-requests: write\n      actions: write")),
        ("workflow puts an input in a script", sub(WF, r'--from "\$\{SOURCE\}"', '--from "${{ inputs.source }}"')),
        ("workflow action unpinned", sub(WF, r"(uses: actions/checkout)@[0-9a-f]{40}", r"\1@v4")),
        ("workflow pushes by itself", append(WF, "\n      - run: git push origin HEAD\n")),
        ("CI does not run the unit tests", sub(".github/workflows/promotion-checks.yaml", r"python3 scripts/promote/tests/test_promote\.py --self-test", "echo skipped")),
        ("open-pr.sh pushes the base branch", sub(OPEN_PR, r'git push -q origin "\$\{BRANCH\}:refs/heads/\$\{BRANCH\}"', 'git push -q origin "${BRANCH}:refs/heads/${BASE}"')),
        ("CI does not run the stub test", sub(".github/workflows/promotion-checks.yaml", r"python3 argocd/tests/promotion_stub_test\.py --self-test", "echo skipped")),
        ("CI does not run the stub test of the repository setting", sub(".github/workflows/promotion-checks.yaml", r"python3 argocd/tests/workflow_prs_test\.py --self-test", "echo skipped")),
        ("gate test uses --admin", append(GATE, "\ngh pr merge --admin 1\n")),
        ("gate test approves a pull request", append(GATE, "\ngh pr review 1 --approve\n")),
        ("gate test runs without --github", sub(GATE, r'\[ \"\$\{GITHUB\}\" = 1 \] \|\| \{ echo \"REFUSING to run without --github', '[ \"${GITHUB}\" = 1 ] || [ 1 = 1 ] || { echo \"REFUSING to run without --github')),
        ("open-pr.sh does not create the labels", sub(OPEN_PR, r"gh label create", "gh label list")),
        ("open-pr.sh stages everything", sub(OPEN_PR, r"git (-c \S+ )*add [^\n]*", "git add -A")),
        ("open-pr.sh calls kubectl", append(OPEN_PR, "\nkubectl get nodes\n")),
        ("protect.sh applies without --yes", sub(PROTECT, r"--yes", "--no-such-flag", 0)),
        ("CODEOWNERS without the production overlays", sub(".github/CODEOWNERS", r"^/apps/\*/overlays/prod/", "/apps/*/overlays/dev/")),
        ("an overlay with a mutable tag", sub("apps/app1/overlays/prod/kustomization.yaml", r"newTag: \S+", "newTag: latest")),
        ("promote.py not shared", sub("scripts/parity-files.txt", r"scripts/promote/promote\.py\n", "")),
        ("docs without the trade-off", sub("docs/promotion.md", r"approve", "accept", 0)),
    ]
