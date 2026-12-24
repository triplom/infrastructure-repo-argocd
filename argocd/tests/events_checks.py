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
REAL = "argocd/tests/real-events-run.sh"
TABLES = "argocd/tests/events_tables.py"
EVIDENCE = "argocd/tests/events_evidence.sh"
WORKFLOW_FILE = ".github/workflows/argocd-events.yaml"
TEST_TABLES = "argocd/tests/events_test_tables.py"
FILES = (COLLECTOR, TESTS, "argocd/tests/events_checks.py", DOC, REAL, TABLES, EVIDENCE, TEST_TABLES, WORKFLOW_FILE, "docs/decisions/009-pull-events.md", "scripts/images/update-dev-overlay.sh", ".github/workflows/ci-pipeline.yaml", ".github/workflows/build-images.yaml")
FIELDS = ("status.operationState.startedAt", "status.operationState.finishedAt", "status.operationState.phase", "status.operationState.retryCount", "status.sync.revision", "operation.sync.revision",
          "argocd.argoproj.io/refresh", "status.operationState.message", "status.health.status")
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

    # the chain table of the document is the one the validator uses (spec 013b)
    genc = subprocess.run([sys.executable, os.path.join(root, "scripts/events/events.py"), "chains"], capture_output=True, text=True)
    mc = re.search(r"<!-- chains:start -->\n(.*?)\n<!-- chains:end -->", doc, re.S)
    res.check(genc.returncode == 0 and mc is not None and mc.group(1).strip() == genc.stdout.strip(), "the chain table of docs/events.md is the one events.py generates",
              "the table between the chains markers of docs/events.md differs from `scripts/events/events.py chains`: regenerate it, do not edit it by hand")
    # the promotion of spec 013e: the document says which events it has and why one pair is not ordered in push
    words = ("## Recording a promotion (spec 013e)", "(push only)", "push_events.py promotion", "merged_at", "`PUSHED`", "`TARGET`")
    gone = [w for w in words if w not in doc]
    res.check(not gone, "docs/events.md documents the promotion: its events, the merge as manifest_committed in pull and the pair that is not ordered in push",
              f"docs/events.md must name {gone} (spec 013e)")
    # the collector's commands of spec 013b are documented with their rules
    words = ("argocd_events.py events --created", "argocd_events.py drift", "metadata.creationTimestamp", "Exit 3", "2.5 s")
    gone = [w for w in words if w not in doc]
    res.check(not gone, "docs/events.md documents `events --created`, `drift`, the creation time and exit 3", f"docs/events.md must name {gone}")
    for word in ('add_parser("drift")', '"--created"', "NotDetected", "creationTimestamp"):
        res.check(word in code, f"the collector has {word}", f"argocd_events.py must contain {word}")
    # the commands of spec 013c are documented with their signals, and the collector has them
    words = ("argocd_events.py events --allow-failed", "argocd_events.py fault", "push_events.py github --failed", "push_events.py fault", "operation-failed", "sync-retried", "health-degraded",
             "progressDeadlineSeconds", "outage_started")
    gone = [w for w in words if w not in doc]
    res.check(not gone, "docs/events.md documents `events --allow-failed`, `fault`, the three signals, the progress deadline and the pause", f"docs/events.md must name {gone}")
    for word in ('add_parser("fault")', '"--allow-failed"', "operation-failed", "sync-retried", "health-degraded"):
        res.check(word in code, f"the collector has {word}", f"argocd_events.py must contain {word}")

    check_real_run(root, res)
    ci = read(root, WORKFLOW_FILE) if exists(root, WORKFLOW_FILE) else ""
    res.check(all(w in ci for w in ("scripts/events/tests/argocd_events_test.py\n", "argocd_events_test.py --self-test", "argocd/tests/static-checks.sh\n", "static-checks.sh --self-test")),
              "argocd-events.yaml runs the tests of the collector and the static checks, each with its self-test", f"{WORKFLOW_FILE} must run argocd_events_test.py and argocd/tests/static-checks.sh, each also with --self-test")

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


def check_real_run(root, res):
    t = read(root, REAL) if exists(root, REAL) else ""
    res.check('[ "${GITHUB}" = 1 ] || { echo "REFUSING' in t, "real-events-run.sh refuses to run without --github", f"{REAL} must refuse without --github")
    res.check(all(w in t for w in ("real_sha", "KUBE_BEFORE", "git revert", "validate", "--complete", "--expect-image", "clock-offset", "argocd_events.py", "ARGOEV")),
              "real-events-run.sh asserts ~/.kube/config unchanged, reverts the change and validates the collected sequence", f"{REAL} must assert ~/.kube/config unchanged, revert the change and validate the sequence (--complete, --expect-image, clock-offset)")
    watch, push, stop, events = t.find('watch --kubeconfig'), t.find("gitc push -q origin main\nTS_PUSH"), t.find("\nstop_watch\n"), t.find('"${ARGOEV}" events')
    res.check(0 <= watch < push, "real-events-run.sh starts the watch of the Applications before it pushes the change", f"{REAL} must start argocd_events.py watch before the change is pushed: the first record of the revision cannot be recorded afterwards")
    res.check(0 <= stop < events, "real-events-run.sh stops the watch before it reads it", f"{REAL} must stop the watch (SIGTERM) before argocd_events.py events reads the file")
    pre = t.find("clock_agrees")
    gate = t.find('nothing is pushed" >&2; exit 1; }')
    res.check(t.count("clock_agrees") >= 2 and 0 <= t.find('check "the host\'s clock agrees with GitHub') < t.find("host_row before"), "real-events-run.sh checks the host's clock against GitHub's before it creates anything",
              f"{REAL} must check the clock in the pre-flight (clock_agrees), before the cluster exists")
    res.check(0 <= pre and 0 <= gate < push, "real-events-run.sh pushes nothing when the watch or the clock cannot be used", f"{REAL} must exit before the change is pushed when the watch or the clock-offset check failed")
    res.check(all(w in t for w in ("set-detection.sh\" poll dev", "set-detection.sh\" webhook dev", "set-detection.sh\" --status dev", "--cleanup-hooks --yes", "pull-polling", "pull-webhook")),
              "real-events-run.sh runs either variant (--variant poll|webhook) and records it with set-detection.sh --status", f"{REAL} must switch with set-detection.sh poll or webhook, record --status and name the treatments pull-polling and pull-webhook")
    res.check(t.count("trycloudflare.com") >= 2 and t.count("remove_hooks") >= 3, "real-events-run.sh checks that no webhook of a quick tunnel exists before it starts and after it ended, and removes its own also when it aborts",
              f"{REAL} must check the hooks of the repository (trycloudflare.com) before and after the run and call remove_hooks at the end and in the abort phase")
    bad = [name for name, rx in (("shell=True", r"shell\s*=\s*True"), ("a masked failure", r"\|\|\s*true\b"), ("a context switch", r"use-context|set-context"), ("an approval", r"pending_deployments"), ("a force push", r"push[^\n]*(--force|-f\b)"))
           if re.search(rx, t)]
    res.check(not bad, "real-events-run.sh has no shell=True, masked failure, context switch, approval or force push", f"unsafe constructs in {REAL}: {bad}")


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
        ("the real run approves a deployment", append(REAL, "\ngh api -X POST repos/x/y/actions/runs/1/pending_deployments\n")),
        ("the real run runs without --github", sub(REAL, r'\[ "\$\{GITHUB\}" = 1 \] \|\| \{ echo "REFUSING', '[ "${GITHUB}" = 1 ] || [ 1 = 1 ] || { echo "REFUSING')),
        ("the real run forgets to revert", sub(REAL, r"git revert", "git log", 0)),
        ("the real run does not validate", sub(REAL, r"--complete", "--lenient", 0)),
        ("the real run masks a failure", append(REAL, "\nkind get clusters || true\n")),
        ("the real run force-pushes", append(REAL, "\ngit push --force origin main\n")),
        ("the real run does not start the watch", sub(REAL, r'"\$\{ARGOEV\}" watch --kubeconfig', '"${ARGOEV}" wach --kubeconfig')),
        ("the real run reads the watch before it stops it", sub(REAL, r"^stop_watch$", ":", 1)),
        ("the real run does not check the clock in the pre-flight", sub(REAL, r'^check "the host\'s clock agrees with GitHub.*\n', "")),
        ("the real run pushes although the watch or the clock cannot be used", sub(REAL, r'^\[ "\$\{FAILED\}" -eq 0 \] \|\| \{ echo "the watch or the clock is not usable.*\n', "")),
        ("the real run does not record the variant", sub(REAL, r"--status dev", "--help", 0)),
        ("the real run does not check for webhooks of a quick tunnel", sub(REAL, r"trycloudflare\.com", "example.org", 0)),
        ("the real run leaves its webhook when it aborts", sub(REAL, r"^  remove_hooks\n  cleanup_cluster\n  rm -f", "  cleanup_cluster\n  rm -f")),
        ("the real run does not name the webhook treatment", sub(REAL, r"webhook\) TREATMENT=\"pull-webhook\"", "webhook) TREATMENT=\"pull-polling\"")),
        ("the workflow does not run the self-test of the collector's tests", sub(WORKFLOW_FILE, r"python3 scripts/events/tests/argocd_events_test.py --self-test", "true")),
        ("the workflow does not run the static checks", sub(WORKFLOW_FILE, r"^          argocd/tests/static-checks.sh$", "          true")),
        ("the vocabulary table is edited by hand", sub(DOC, r"ArgoCD's sync operation for the revision starts", "ArgoCD syncs")),
        ("the chain table is edited by hand", sub(DOC, r"`drift_detected` \(optional\), `manual_action` \(optional\)", "`drift_detected`, `manual_action` (optional)")),
        ("the chain table drops the note that the pair of a promotion is for push only", sub(DOC, r" \(push only\)", "", 0)),
        ("the document forgets the promotion", sub(DOC, r"## Recording a promotion \(spec 013e\)", "## Recording", 0)),
        ("the document forgets exit 3 of the drift command", sub(DOC, r"\*\*Exit 3\*\*", "Exit three")),
        ("the document forgets the creation time of the watch", sub(DOC, r"`metadata\.creationTimestamp`", "the creation time", 0)),
        ("the collector loses the drift command", sub(COLLECTOR, r'add_parser\("drift"\)', 'add_parser("drifts")')),
        ("the collector loses the fault command", sub(COLLECTOR, r'add_parser\("fault"\)', 'add_parser("faults")')),
        ("the collector loses the flag that allows a failed operation", sub(COLLECTOR, r'"--allow-failed"', '"--allow-fail"')),
        ("the collector stops telling the three signals", sub(COLLECTOR, r'"sync-retried"', '"sync-retry"', 0)),
        ("the document forgets the progress deadline", sub(DOC, r"`progressDeadlineSeconds`", "the deadline", 0)),
        ("the document forgets the signals", sub(DOC, r"`health-degraded`", "the health signal", 0)),
        ("the document forgets the pause of the node", sub(DOC, r"`outage_started`", "the start", 0)),
        ("the document forgets the push command that reads a failed run", sub(DOC, r"push_events\.py github --failed", "push_events.py github", 0)),
        ("the document forgets the message of the operation", sub(DOC, r"`status\.operationState\.message`", "the message", 0)),
        ("the document forgets the health field", sub(DOC, r"`status\.health\.status`", "the health", 0)),
        ("the document drops the scrape interval argument", sub(DOC, r"scrape interval", "interval", 0)),
    ]
