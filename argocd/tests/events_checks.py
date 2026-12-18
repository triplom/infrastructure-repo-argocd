"""Static checks of the timing events of the pull scenario (spec 009): the contract between the collector and the pipeline it reads (workflow, job and step names, the message of the tag commit),
the fields of the Application objects it reads against the document, the legacy metrics that nothing produces, the names of ArgoCD's metrics in the documents, the observation-only rule.

Called by static_checks.py (run_checks); `mutations()` gives the deliberate drifts of its self-test. No cluster and no network needed.
"""
import os
import re
import subprocess
import sys

import yaml

COLLECTOR = "scripts/events/argocd_events.py"
TESTS = "scripts/events/tests/argocd_events_test.py"
DOC = "docs/events.md"
FILES = (COLLECTOR, TESTS, "argocd/tests/events_checks.py", DOC, "docs/decisions/009-pull-events.md", "scripts/images/update-dev-overlay.sh", ".github/workflows/ci-pipeline.yaml", ".github/workflows/build-images.yaml")
FIELDS = ("status.operationState.startedAt", "status.operationState.finishedAt", "status.operationState.phase", "status.operationState.retryCount", "status.sync.revision", "operation.sync.revision",
          "argocd.argoproj.io/refresh")
LEGACY = ("thesis-chapter6", "offset 1d", "deployment_duration_seconds", "pipeline_duration_seconds", "recovery_duration_seconds", "deployment_status_total", "argocd_app_synchronisation_total", "deployment_method")
LEGACY_ALLOWED = ("docs/events.md", "docs/decisions/", "specs/", "argocd/tests/events_checks.py", "scripts/events/tests/", "scripts/ci/", ".specify/")
REAL_METRICS = {"argocd_app_info", "argocd_app_sync_total", "argocd_app_reconcile", "argocd_app_reconcile_bucket", "argocd_app_reconcile_sum", "argocd_app_reconcile_count",
                "argocd_app_k8s_request_total", "argocd_git_request_total", "argocd_git_request_duration_seconds", "argocd_cluster_api_resource_objects", "argocd_cluster_events_total",
                "argocd_redis_request_total", "argocd_kubectl_exec_total", "argocd_login_request_total"}
SKIP_DIRS = {".git", ".tools", ".kube", "node_modules", "__pycache__", ".playwright-mcp"}
TEXT = (".md", ".yaml", ".yml", ".json", ".py", ".sh", ".txt", ".toml", ".env", ".tpl")
WRITES = re.compile(r"\bkubectl\b[^\n]*\b(apply|patch|delete|create|annotate|label|scale|replace|edit|rollout|drain|cordon|taint)\b|\[\"kubectl\"[^\]]*\"(apply|patch|delete|create|annotate|label|scale|replace|edit|rollout)\"")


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


def constant(code, name):
    m = re.search(rf'^{name}(?:, [A-Z_]+)? = (.+)$', code, re.M)
    return m.group(1) if m else ""


def text_files(root):
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in names:
            if n.endswith(TEXT):
                yield os.path.relpath(os.path.join(base, n), root)


def check_events(root, res):
    missing = [f for f in FILES if not exists(root, f)]
    res.check(not missing, "the collector, its tests, its checks, the shared document, the decision record and the files it reads exist", f"missing: {missing}")
    if not exists(root, COLLECTOR) or not exists(root, DOC):
        return
    code, doc = read(root, COLLECTOR), read(root, DOC)

    # 1. the contract with the pipeline
    wf = load(root, ".github/workflows/ci-pipeline.yaml") or {}
    build = load(root, ".github/workflows/build-images.yaml") or {}
    jobs = (wf.get("jobs") or {})
    caller = next((j for j in jobs.values() if isinstance(j, dict) and str(j.get("uses", "")).endswith("build-images.yaml")), {})
    called = ((build.get("jobs") or {}).get("build") or {})
    want_build = f"{caller.get('name')} / {called.get('name')}"
    res.check(constant(code, "WORKFLOW") == '"ci-pipeline.yaml"' and exists(root, ".github/workflows/ci-pipeline.yaml"),
              "the collector reads the run of .github/workflows/ci-pipeline.yaml", "argocd_events.py WORKFLOW must name an existing workflow file: ci-pipeline.yaml")
    res.check(f'"{want_build}"' in constant(code, "BUILD_JOB"),
              f"the build job the collector reads is '{want_build}' (the caller's name and the reusable workflow's job)", f"argocd_events.py BUILD_JOB must be '{want_build}' as the API names a reusable workflow's job")
    steps = [s.get("name", "") for s in (called.get("steps") or [])]
    res.check(any(s == "Build, smoke-test and publish" for s in steps) and '"Build, smoke-test and publish"' in constant(code, "BUILD_JOB"),
              "the build step the collector reads exists in build-images.yaml", "build-images.yaml must have the step 'Build, smoke-test and publish' that argocd_events.py reads")
    tag = next((j for j in jobs.values() if isinstance(j, dict) and j.get("name") == "Update dev overlays"), {})
    tag_steps = [s.get("name", "") for s in (tag.get("steps") or [])]
    res.check(bool(tag) and '"Update dev overlays"' in constant(code, "TAG_JOB") and any(s.startswith("Commit the dev tags") for s in tag_steps) and '"Commit the dev tags"' in constant(code, "TAG_JOB"),
              "the tag job and step the collector reads exist in ci-pipeline.yaml", "ci-pipeline.yaml must have the job 'Update dev overlays' with a step starting 'Commit the dev tags', as argocd_events.py reads")

    # 2. the message of the tag commit is how the revision to follow is found
    script = read(root, "scripts/images/update-dev-overlay.sh") if exists(root, "scripts/images/update-dev-overlay.sh") else ""
    msg_script = re.search(r'git commit -q -am "(chore: update dev image tags to )\$\{GITHUB_SHA[^}]*\}[^}]*\}? ?(sources \[skip ci\])"', script)
    msg_code = re.search(r'tag_message = f"(chore: update dev image tags to )\{commit\} (sources \[skip ci\])"', code)
    res.check(bool(msg_script) and bool(msg_code) and msg_script.groups() == msg_code.groups(),
              "the message of the tag commit that update-dev-overlay.sh writes is the one the collector searches for",
              "update-dev-overlay.sh and argocd_events.py must agree on the message 'chore: update dev image tags to <sha of the triggering commit> sources [skip ci]': the collector finds the revision to follow by it")

    # 3. the Application fields read are the fields the document names
    gone = [f for f in FIELDS if f not in doc]
    res.check(not gone, "docs/events.md names every Application field the collector reads", f"docs/events.md must name {gone}: the collector reads them and a change of ArgoCD's status must be visible in the document")
    for key in ("startedAt", "finishedAt", "retryCount", "syncResult", "argocd.argoproj.io/refresh", "operationState"):
        res.check(key in code or key.startswith("argocd.") and "REFRESH" in code, f"the collector reads {key}", f"argocd_events.py does not read {key}")

    # 4. observation only: no write to the cluster, explicit kubeconfig, no shell
    writes = [m.group(0) for m in WRITES.finditer(code)]
    res.check(not writes, "the collector never writes to the cluster (observation from outside)", f"argocd_events.py must not call kubectl with a verb that writes: {writes[:2]}")
    calls = [i for i in re.findall(r"\[\"kubectl\"[^\]]*\]", code)]
    res.check(bool(calls) and all('"--kubeconfig"' in c for c in calls), "every kubectl call of the collector names its kubeconfig file", f"argocd_events.py: a kubectl call without --kubeconfig: {[c for c in calls if '--kubeconfig' not in c][:1]}")
    res.check("shell=True" not in code and "|| true" not in code and "os.system" not in code, "the collector uses no shell string, no `|| true`", "argocd_events.py must not use shell=True, os.system or `|| true`")
    res.check("check_kubeconfig" in code, "the collector refuses a cluster that is not loopback (events.py check_kubeconfig)", "argocd_events.py must call E.check_kubeconfig before it watches a cluster")

    # the vocabulary table of the document is the one the code generates (what the thesis quotes is what is implemented)
    gen = subprocess.run([sys.executable, os.path.join(root, "scripts/events/events.py"), "vocabulary"], capture_output=True, text=True)
    m = re.search(r"<!-- vocabulary:start -->\n(.*?)\n<!-- vocabulary:end -->", doc, re.S)
    res.check(gen.returncode == 0 and m is not None and m.group(1).strip() == gen.stdout.strip(), "the vocabulary table of docs/events.md is the one events.py generates",
              "the table between the vocabulary markers of docs/events.md differs from `scripts/events/events.py vocabulary`: regenerate it, do not edit it by hand")

    # 5. no metric that nothing produces; ArgoCD's real metric names
    bad = []
    for rel in text_files(root):
        if any(rel == a or rel.startswith(a) for a in LEGACY_ALLOWED):
            continue
        t = read(root, rel)
        bad += [f"{rel}: {w}" for w in LEGACY if w in t]
    res.check(not bad, "no legacy metric of the thesis v13 (thesis-chapter6 rules, offset 1d, the six names nothing produces) outside the table that replaces them", f"legacy metrics are back: {bad[:3]}")
    wrong = []
    for rel in text_files(root):
        if not (rel.startswith("docs/") or rel.startswith("infrastructure/monitoring/") or rel == "README.md") or rel.startswith("docs/decisions/"):
            continue
        for ln in read(root, rel).splitlines():
            for name in re.findall(r"\bargocd_[a-z0-9_]+\b", ln):
                if name in REAL_METRICS or name.startswith("argocd_events"):
                    continue
                if rel == DOC and "does not exist" in ln:
                    continue
                wrong.append(f"{rel}: {name}")
    res.check(not wrong, "every ArgoCD metric a document or a rule names is one that ArgoCD exports", f"a name that ArgoCD does not export: {wrong[:3]}")
    res.check("argocd_app_sync_total" in doc and "scrape interval" in doc.lower(), "docs/events.md names ArgoCD's real sync metric and why no metric is the instrument",
              "docs/events.md must name argocd_app_sync_total and say that the scrape interval is coarser than the intervals measured")


def mutations(sub, append, create):
    """Deliberate drifts of the self-test: (name, function(root))."""
    return [
        ("the collector searches another tag-commit message", sub(COLLECTOR, r"update dev image tags to \{commit\}", "update image tags to {commit}")),
        ("update-dev-overlay.sh writes another message", sub("scripts/images/update-dev-overlay.sh", r"chore: update dev image tags to", "chore: update dev tags to")),
        ("the caller job of the build is renamed", sub(".github/workflows/ci-pipeline.yaml", r"name: Build images\n", "name: Images\n")),
        ("the tag step is renamed", sub(".github/workflows/ci-pipeline.yaml", r"- name: Commit the dev tags", "- name: Commit tags")),
        ("the tag job is renamed", sub(".github/workflows/ci-pipeline.yaml", r"name: Update dev overlays", "name: Dev overlays")),
        ("the build step is renamed", sub(".github/workflows/build-images.yaml", r"- name: Build, smoke-test and publish", "- name: Build and publish")),
        ("the collector reads the run of another workflow", sub(COLLECTOR, r'^WORKFLOW = "ci-pipeline.yaml"', 'WORKFLOW = "deploy-apps.yaml"')),
        ("the document forgets the end of the operation", sub(DOC, r"status\.operationState\.finishedAt", "the end of the operation", 0)),
        ("the document forgets the refresh annotation", sub(DOC, r"argocd\.argoproj\.io/refresh", "the refresh annotation", 0)),
        ("a legacy recording rule returns", create("infrastructure/monitoring/manifests/legacy.yaml", "groups:\n- name: thesis-chapter6-metrics\n  rules:\n  - record: x\n    expr: a offset 1d\n")),
        ("a document names a metric that ArgoCD does not export", append("docs/detection.md", "\nThe metric `argocd_app_synchronisation_total` shows the syncs.\n")),
        ("the collector patches an Application", append(COLLECTOR, '\nsubprocess.run(["kubectl", "--kubeconfig", "k", "patch", "application", "x"])\n')),
        ("the collector calls kubectl without a kubeconfig", append(COLLECTOR, '\nsubprocess.run(["kubectl", "get", "applications"])\n')),
        ("the collector uses a shell", append(COLLECTOR, '\nsubprocess.run("kubectl get applications", shell=True)\n')),
        ("the collector does not refuse a non-loopback cluster", sub(COLLECTOR, r"E\.check_kubeconfig\(a\.kubeconfig, a\.env\)", "pass")),
        ("the vocabulary table is edited by hand", sub(DOC, r"ArgoCD's sync operation for the revision starts", "ArgoCD syncs")),
        ("the document drops the scrape interval argument", sub(DOC, r"scrape interval", "interval", 0)),
    ]
