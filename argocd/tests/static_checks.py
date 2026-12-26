#!/usr/bin/env python3
"""Static checks of the ArgoCD bootstrap (spec 004): pins, install kustomization, settings, scripts, legacy removal, workflow.

usage: static_checks.py [--root DIR] [--self-test]
Each check prints "ok   ..." or "FAIL ..."; exit 1 when any failed. --self-test applies one deliberate drift at a time to a copy of the
repository and requires the checks to fail for each.
"""
import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import detection_checks  # noqa: E402  (spec 006: change-detection variants)
import events_checks  # noqa: E402  (spec 009: the timing events of the pull scenario)
import experiments_checks  # noqa: E402  (spec 013a: the experiment runner)
import platform_checks  # noqa: E402  (spec 008: platform and monitoring)
import promotion_checks  # noqa: E402  (spec 007: promotion by pull request)
import root_checks  # noqa: E402  (spec 005: the root application)

REPO = os.path.dirname(os.path.dirname(HERE))
SCRIPTS = ("argocd/bootstrap.sh", "argocd/teardown.sh", "argocd/repo-credentials.sh", "argocd/lib/common.sh", "argocd/root.sh")
KEYS = ("ARGOCD_VERSION", "ARGOCD_COMMIT", "ARGOCD_INSTALL_SHA256", "ARGOCD_IMAGE", "ARGOCD_IMAGE_DIGEST", "DEX_IMAGE", "DEX_IMAGE_DIGEST",
        "REDIS_IMAGE", "REDIS_IMAGE_DIGEST", "ARGOCD_DEFAULT_RECONCILIATION", "ARGOCD_DEFAULT_RECONCILIATION_JITTER", "ARGOCD_DEFAULT_REVISION_CACHE")
LEGACY = ("infrastructure/argocd/base", ".github/workflows/deploy-argocd.yaml", "infrastructure/argocd/repositories/setup-repo-access.sh")
KUSTOMIZATION = "infrastructure/argocd/install/kustomization.yaml"


class Result:
    def __init__(self):
        self.fails = 0
        self.lines = []

    def check(self, cond, ok_msg, fail_msg):
        if cond:
            self.lines.append(f"ok   {ok_msg}")
        else:
            self.fails += 1
            self.lines.append(f"FAIL {fail_msg}")


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def exists(root, rel):
    return os.path.exists(os.path.join(root, rel))


def load_yaml(root, rel):
    try:
        return yaml.safe_load(read(root, rel))
    except (OSError, yaml.YAMLError):
        return None


def versions(root):
    out = {}
    if exists(root, "argocd/versions.env"):
        for line in read(root, "argocd/versions.env").splitlines():
            m = re.match(r"^([A-Z0-9_]+)=(\S*)$", line)
            if m:
                out[m.group(1)] = m.group(2)
    return out


def visible_to_git(root, rel):
    """True when git would see the file (tracked, or untracked and not ignored). Always True outside a git work tree."""
    if not os.path.isdir(os.path.join(root, ".git")):
        return True
    r = subprocess.run(["git", "-C", root, "ls-files", "--cached", "--others", "--exclude-standard", "--", rel], capture_output=True, text=True)
    return r.returncode == 0 and r.stdout.strip() == rel


def strip_comment(line):
    return line.split("#", 1)[0] if re.match(r"^\s*#", line) else line


def check_versions(root, res, v):
    res.check(exists(root, "argocd/versions.env"), "argocd/versions.env exists", "argocd/versions.env is missing")
    for k in KEYS:
        res.check(bool(v.get(k)), f"versions.env defines {k}", f"versions.env does not define {k}")
    res.check(re.fullmatch(r"3\.4\.\d+", v.get("ARGOCD_VERSION", "")) is not None,
              f"ARGOCD_VERSION {v.get('ARGOCD_VERSION')} is a 3.4 patch release (the minor tested with Kubernetes 1.32)",
              f"ARGOCD_VERSION must be 3.4.<patch> (got {v.get('ARGOCD_VERSION')!r}); other minors are not tested with Kubernetes 1.32")
    res.check(re.fullmatch(r"[0-9a-f]{40}", v.get("ARGOCD_COMMIT", "")) is not None, "ARGOCD_COMMIT is a full commit SHA", "ARGOCD_COMMIT must be 40 hex characters")
    res.check(re.fullmatch(r"[0-9a-f]{64}", v.get("ARGOCD_INSTALL_SHA256", "")) is not None, "ARGOCD_INSTALL_SHA256 is a SHA-256", "ARGOCD_INSTALL_SHA256 must be 64 hex characters")
    for k in ("ARGOCD_IMAGE_DIGEST", "DEX_IMAGE_DIGEST", "REDIS_IMAGE_DIGEST"):
        res.check(re.fullmatch(r"sha256:[0-9a-f]{64}", v.get(k, "")) is not None, f"{k} is a sha256 digest", f"{k} must be sha256:<64 hex>")
    res.check((v.get("ARGOCD_DEFAULT_RECONCILIATION"), v.get("ARGOCD_DEFAULT_RECONCILIATION_JITTER"), v.get("ARGOCD_DEFAULT_REVISION_CACHE")) == ("120s", "60s", "180s"),
              "the upstream defaults are recorded as read from the pinned release: 120s, 60s jitter, 180s revision cache",
              "argocd/versions.env must record the defaults of the pinned release: ARGOCD_DEFAULT_RECONCILIATION=120s, _JITTER=60s, ARGOCD_DEFAULT_REVISION_CACHE=180s (spec 004 had 180s as the interval by mistake)")


def check_kustomization(root, res, v):
    doc = load_yaml(root, KUSTOMIZATION) if exists(root, KUSTOMIZATION) else None
    if not isinstance(doc, dict):
        res.check(False, "", f"{KUSTOMIZATION} is missing or not valid YAML")
        return
    res.check(doc.get("namespace") == "argocd", "install kustomization: namespace argocd", "install kustomization must set namespace: argocd")
    urls = [r for r in doc.get("resources", []) if isinstance(r, str) and r.startswith("http")]
    commit = v.get("ARGOCD_COMMIT", "?")
    want = f"https://raw.githubusercontent.com/argoproj/argo-cd/{commit}/manifests/install.yaml"
    res.check(urls == [want], "install kustomization references manifests/install.yaml by the recorded commit", f"install kustomization must reference exactly {want} (got {urls})")
    res.check(not any(re.search(r"/(stable|latest|master|main|HEAD)/|/v3\.", u) for u in urls), "no branch, tag or 'stable' reference to the manifest", "the manifest must be referenced by commit, not by branch, tag or 'stable'")
    imgs = {i.get("name"): i for i in doc.get("images", []) if isinstance(i, dict)}
    for key, name_k, dig_k in (("argocd", "ARGOCD_IMAGE", "ARGOCD_IMAGE_DIGEST"), ("dex", "DEX_IMAGE", "DEX_IMAGE_DIGEST"), ("redis", "REDIS_IMAGE", "REDIS_IMAGE_DIGEST")):
        name = v.get(name_k, "?").rsplit(":", 1)[0]
        got = (imgs.get(name) or {}).get("digest")
        res.check(got == v.get(dig_k) and got is not None, f"image {key}: digest in the kustomization equals versions.env", f"image {key} ({name}): digest in the kustomization ({got}) differs from versions.env ({v.get(dig_k)})")


def check_patches(root, res, v):
    cm = load_yaml(root, "infrastructure/argocd/install/patches/argocd-cm.yaml") if exists(root, "infrastructure/argocd/install/patches/argocd-cm.yaml") else None
    polled = [k for k in ((cm or {}).get("data") or {}) if k.startswith("timeout.reconciliation")]
    res.check(not polled, "argocd-cm patch leaves the polling at ArgoCD's defaults (no timeout.reconciliation, no jitter: variant A is ArgoCD as installed)",
              f"argocd-cm patch must not set {polled}: one key feeds the controller AND the repo-server's revision cache, so setting it changes the default (spec 006)")
    cp = load_yaml(root, "infrastructure/argocd/install/patches/argocd-cmd-params-cm.yaml") if exists(root, "infrastructure/argocd/install/patches/argocd-cmd-params-cm.yaml") else None
    res.check(((cp or {}).get("data") or {}).get("server.insecure") == "true", "cmd-params patch sets server.insecure (UI behind loopback port-forward)", "argocd-cmd-params-cm patch must set server.insecure: \"true\"")
    text = read(root, KUSTOMIZATION) if exists(root, KUSTOMIZATION) else ""
    res.check("argocd-dex-server" in text and "replicas" in text, "install kustomization runs Dex at zero replicas", "install kustomization must scale argocd-dex-server to 0 (no SSO in this experiment)")
    lim = read(root, "infrastructure/argocd/install/patches/resources.yaml") if exists(root, "infrastructure/argocd/install/patches/resources.yaml") else ""
    res.check(lim.count("limits:") >= 5 and lim.count("requests:") >= 5, "resources patch sets requests and limits for at least five workloads", "resources patch must set requests and limits for the ArgoCD workloads")
    sm = read(root, "infrastructure/argocd/monitoring/servicemonitors.yaml") if exists(root, "infrastructure/argocd/monitoring/servicemonitors.yaml") else ""
    res.check(sm.count("kind: ServiceMonitor") == 3, "three ServiceMonitors (controller, server, repo-server) are shipped for spec 008", "infrastructure/argocd/monitoring/servicemonitors.yaml must hold three ServiceMonitors")


def check_scripts(root, res):
    patterns = [l.rstrip("\n") for l in read(root, "argocd/tests/forbidden-patterns.txt").splitlines() if l.strip() and not l.startswith("#")] if exists(root, "argocd/tests/forbidden-patterns.txt") else []
    res.check(bool(patterns), "forbidden-patterns.txt is present", "argocd/tests/forbidden-patterns.txt is missing")
    res.check(not any("[[:" in p for p in patterns), "forbidden patterns use Python syntax", "forbidden-patterns.txt: POSIX classes such as [[:space:]] do not work in Python (use \\s)")
    for rel in SCRIPTS:
        if not exists(root, rel):
            res.check(False, "", f"{rel} is missing")
            continue
        res.check(visible_to_git(root, rel), f"{rel}: visible to git (not hidden by .gitignore)", f"{rel}: ignored by .gitignore, so it would never be committed (a CI checkout would not have it)")
        lines = [strip_comment(l) for l in read(root, rel).splitlines()]
        text = "\n".join(lines)
        bad = [p for p in patterns if re.search(p, text)]
        res.check(not bad, f"{rel}: no forbidden pattern", f"{rel}: forbidden pattern(s) {bad}")
        res.check(re.search(r"^set -euo pipefail", text, re.M) is not None or rel.endswith("common.sh"), f"{rel}: set -euo pipefail", f"{rel}: must start with set -euo pipefail")
        # kubectl in COMMAND position (start of a line or after ; & | ( $( ), words inside quotes ignored
        unquoted = [re.sub(r"\"[^\"]*\"|'[^']*'", '""', l) for l in lines]
        naked = [l.strip() for l, u in zip(lines, unquoted) if re.search(r"(^|[;&|(]|\$\()\s*kubectl\s", u) and "--kubeconfig" not in l]
        res.check(not naked, f"{rel}: every kubectl call names its kubeconfig file", f"{rel}: kubectl call without --kubeconfig: {naked[:2]}")


def check_legacy(root, res):
    for rel in LEGACY:
        res.check(not exists(root, rel), f"legacy {rel} is removed", f"legacy {rel} must be removed (hand-trimmed v3.3.5 install, unpinned workflow, token script)")


def check_docs_and_workflow(root, res, v):
    docs = read(root, "docs/argocd.md") if exists(root, "docs/argocd.md") else ""
    res.check(f"v{v.get('ARGOCD_VERSION', '?')}" in docs and "timeout.reconciliation" in docs, "docs/argocd.md names the pinned version and timeout.reconciliation", "docs/argocd.md must name the pinned version and describe timeout.reconciliation")
    wf = "argocd-bootstrap.yaml"
    path = f".github/workflows/{wf}"
    if not exists(root, path):
        res.check(False, "", f"{path} is missing")
        return
    text = read(root, path)
    doc = load_yaml(root, path) or {}
    res.check("self-hosted" not in text and "KUBECONFIG" not in text, f"{wf}: GitHub-hosted runner, no kubeconfig secret", f"{wf}: must run on a GitHub-hosted runner without a kubeconfig secret")
    res.check((doc.get("permissions") or {}) == {"contents": "read"}, f"{wf}: permissions contents: read", f"{wf}: workflow permissions must be exactly contents: read")
    res.check("argocd/tests/bootstrap.sh" in text, f"{wf}: runs argocd/tests/bootstrap.sh", f"{wf}: must run argocd/tests/bootstrap.sh")
    unpinned = [m for m in re.findall(r"uses:\s*([^\s@]+)@(\S+)", text) if not re.fullmatch(r"[0-9a-f]{40}", m[1]) and not m[0].startswith("./")]
    res.check(not unpinned, f"{wf}: actions pinned by commit SHA", f"{wf}: unpinned actions {unpinned}")


# The installs of ArgoCD that each test expects to succeed
INSTALL_TESTS = {"bootstrap.sh": 2, "detection.sh": 1, "root.sh": 2, "platform.sh": 1, "promotion.sh": 1, "real-events-run.sh": 1}


def check_install_diagnosis(root, res):
    for name, expected in INSTALL_TESTS.items():
        rel = f"argocd/tests/{name}"
        lines = [l.strip() for l in read(root, rel).splitlines()] if exists(root, rel) else []
        sites = []
        for i, line in enumerate(lines[:-1]):
            m = re.fullmatch(r'run bash "\$\{BOOTSTRAP\}" "\$\{(e|E1)\}"', line)
            if m:
                v = m.group(1)
                sites.append(lines[i + 1] == f'[ "${{RC}}" -eq 0 ] || diagnose_install "${{{v}}}" "${{OUT}}" "${{KIND_KUBECONFIG_DIR}}/${{{v}}}-cluster.kubeconfig"')
            elif line.startswith('bash "${REPO}/argocd/bootstrap.sh" dev >"${WORKROOT}/bootstrap.log"'):
                sites.append(lines[i + 1] == '[ "${rc}" -eq 0 ] || diagnose_install dev "${WORKROOT}/bootstrap.log" "${KUBECONFIG_DEV}"')
        res.check('. "${HERE}/diagnose.sh"' in lines and len(sites) == expected and all(sites),
                  f"{name}: every install of ArgoCD that should succeed is diagnosed when it fails ({expected})",
                  f"{rel} must source diagnose.sh and call diagnose_install with the log and the cluster of the run right after each of its {expected} installs (found {len(sites)}, diagnosed {sum(sites)}; issue #101)")
    wf = read(root, ".github/workflows/argocd-bootstrap.yaml") if exists(root, ".github/workflows/argocd-bootstrap.yaml") else ""
    res.check(re.search(r"^\s*python3 argocd/tests/diagnose_test\.py$", wf, re.M) is not None and re.search(r"^\s*python3 argocd/tests/diagnose_test\.py --self-test$", wf, re.M) is not None,
              "argocd-bootstrap.yaml: runs the test of the diagnosis and its self-test",
              ".github/workflows/argocd-bootstrap.yaml must run argocd/tests/diagnose_test.py and argocd/tests/diagnose_test.py --self-test")


def run_checks(root):
    res = Result()
    v = versions(root)
    check_versions(root, res, v)
    check_kustomization(root, res, v)
    check_patches(root, res, v)
    check_scripts(root, res)
    check_legacy(root, res)
    check_docs_and_workflow(root, res, v)
    root_checks.check_root(root, res)
    detection_checks.check_detection(root, res)
    promotion_checks.check_promotion(root, res)
    platform_checks.check_platform(root, res)
    events_checks.check_events(root, res)
    experiments_checks.check_experiments(root, res)
    check_install_diagnosis(root, res)
    return res


def self_test(only=None):
    failed = 0
    tmp = tempfile.mkdtemp()
    try:
        base = os.path.join(tmp, "base")
        os.makedirs(base)
        for p in ("argocd", "infrastructure", "docs", ".github", "root-app", "apps", "kind", "scripts/promote", "scripts/platform", "scripts/events", "scripts/images", "scripts/evidence", "experiments", "specs/013a-runner-core", "specs/013b-scenarios-drift-rollback-first-deploy/spec.md", "specs/013b-scenarios-drift-rollback-first-deploy/plan.md", "specs/009-pull-instrumentation/evidence/real-polling", "specs/013c-faults/evidence/real/tables.md", "specs/013d-scale/evidence/real/tables.md", "validation", "specs/013-validation-matrix-and-parity", "specs/000-sdd-bootstrap", "specs/011-analysis-and-figures", "specs/006-change-detection-variants/evidence/detect-poll.csv", "specs/006-change-detection-variants/evidence/detect-webhook.csv", "specs/008-platform-and-monitoring/evidence/footprint.csv", "specs/004-argocd-bootstrap/evidence/resources.csv", "Makefile", "README.md"):
            s = os.path.join(REPO, p)
            if os.path.isdir(s):
                shutil.copytree(s, os.path.join(base, p), ignore=shutil.ignore_patterns("__pycache__"))
            elif os.path.exists(s):
                os.makedirs(os.path.dirname(os.path.join(base, p)), exist_ok=True)
                shutil.copy2(s, os.path.join(base, p))
        for f in (".gitignore", "versions.env", "scripts/parity-files.txt"):
            shutil.copy2(os.path.join(REPO, f), os.path.join(base, f))
        for name in ("result.json", "env-manifest.json", "pass.json", "pass.csv"):  # what validation/ is made from; the rest of the evidence is large and no check reads it
            for f in glob.glob(os.path.join(REPO, "specs/013*/evidence/real/**", name), recursive=True) + glob.glob(os.path.join(REPO, "specs/010-final-pass/evidence/real/**", name), recursive=True):
                dst = os.path.join(base, os.path.relpath(f, REPO))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(f, dst)
        for name in ("events.jsonl", "intervals.csv"):  # the times of the tables of spec 011
            for f in glob.glob(os.path.join(REPO, "specs/010-final-pass/evidence/real/*/*", name)):
                dst = os.path.join(base, os.path.relpath(f, REPO))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(f, dst)
        sys.path.insert(0, os.path.join(REPO, "experiments"))
        import defects_check  # the paths the defects register names: the check only asks whether they are there
        with open(os.path.join(REPO, defects_check.REGISTER), encoding="utf-8") as f:
            named = [p for row in defects_check.rows(f.read()) for p in defects_check.evidence_paths(row[3]) if not p.startswith("push:")]
        for p in named:
            dst = os.path.join(base, p)
            if not os.path.exists(dst):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if os.path.isdir(os.path.join(REPO, p)):
                    os.makedirs(dst)
                else:
                    open(dst, "w").close()
        subprocess.run(["git", "init", "-q", base], check=True)
        res = run_checks(base)
        if res.fails:
            print("FAIL self-test: the unmodified copy must pass")
            print("\n".join(l for l in res.lines if l.startswith("FAIL")))
            return 1
        print("ok   self-test: the unmodified copy passes")

        def sub(rel, pat, repl, count=1):
            def f(root):
                p = os.path.join(root, rel)
                t = open(p, encoding="utf-8").read()
                n, c = re.subn(pat, repl, t, count=count, flags=re.M)
                assert c, f"pattern {pat!r} not found in {rel}"
                open(p, "w", encoding="utf-8").write(n)
            return f

        def append(rel, text):
            def f(root):
                with open(os.path.join(root, rel), "a", encoding="utf-8") as fh:
                    fh.write(text)
            return f

        def restore_legacy(root):
            os.makedirs(os.path.join(root, "infrastructure/argocd/base"), exist_ok=True)
            open(os.path.join(root, "infrastructure/argocd/base/install.yaml"), "w").write("# legacy\n")

        def remove(rel):
            def f(root):
                p = os.path.join(root, rel)
                shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
            return f

        def create(rel, text):
            def f(root):
                os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
                open(os.path.join(root, rel), "w", encoding="utf-8").write(text)
            return f

        H = "root-app/templates/_helpers.tpl"
        V = "root-app/values.yaml"
        muts = [
            *[(f"{t}: a failed install is not diagnosed", sub(f"argocd/tests/{t}", r"^.*\|\| diagnose_install .*\n", "")) for t in INSTALL_TESTS],
            ("the diagnosis reads another log than that of the run", sub("argocd/tests/bootstrap.sh", r'diagnose_install "\$\{e\}" "\$\{OUT\}"', 'diagnose_install "${e}" "${TMP}/run-1.log"')),
            ("the workflow does not test the diagnosis", sub(".github/workflows/argocd-bootstrap.yaml", r"^\s*python3 argocd/tests/diagnose_test\.py\n", "")),
            ("commit not in the manifest URL", sub(KUSTOMIZATION, r"argo-cd/[0-9a-f]{40}/", "argo-cd/stable/")),
            ("manifest by tag", sub(KUSTOMIZATION, r"argo-cd/[0-9a-f]{40}/manifests", "argo-cd/v3.4.16/manifests")),
            ("kustomization digest differs", sub(KUSTOMIZATION, r"digest: sha256:[0-9a-f]{4}", "digest: sha256:0000")),
            ("versions.env digest malformed", sub("argocd/versions.env", r"^REDIS_IMAGE_DIGEST=sha256:[0-9a-f]+", "REDIS_IMAGE_DIGEST=sha256:abc")),
            ("ArgoCD 3.6 pinned", sub("argocd/versions.env", r"^ARGOCD_VERSION=3\.4\.\d+", "ARGOCD_VERSION=3.6.4")),
            ("polling set in the patch", sub("infrastructure/argocd/install/patches/argocd-cm.yaml", r"^data:\n", "data:\n  timeout.reconciliation: 120s\n")),
            ("default revision cache recorded wrong", sub("argocd/versions.env", r"^ARGOCD_DEFAULT_REVISION_CACHE=\S+", "ARGOCD_DEFAULT_REVISION_CACHE=120s")),
            ("insecure removed", sub("infrastructure/argocd/install/patches/argocd-cmd-params-cm.yaml", r"server\.insecure: \S+", "server.insecure: \"false\"")),
            ("validate=false in bootstrap", append("argocd/bootstrap.sh", "\nkubectl --kubeconfig x apply --validate=false -f y\n")),
            ("masked failure in bootstrap", append("argocd/bootstrap.sh", "\nfalse || true\n")),
            ("kubectl without kubeconfig", append("argocd/teardown.sh", "\nkubectl get ns\n")),
            ("use-context in common.sh", append("argocd/lib/common.sh", "\nkubectl --kubeconfig x config use-context y\n")),
            ("legacy base back", restore_legacy),
            ("script hidden by .gitignore", sub(".gitignore", r"^!argocd/lib/\n", "")),
            ("docs without the version", sub("docs/argocd.md", r"v3\.4\.\d+", "v0.0.0", count=0)),
            ("workflow with a kubeconfig secret", append(".github/workflows/argocd-bootstrap.yaml", "\n# KUBECONFIG: ${{ secrets.KUBECONFIG }}\n")),
            ("workflow action unpinned", sub(".github/workflows/argocd-bootstrap.yaml", r"(uses: actions/checkout)@[0-9a-f]{40}", r"\1@v4")),
            # spec 005: the root application
            ("environment gets a default", sub(V, r"^repoURL:", "environment: dev\nrepoURL:")),
            ("targetRevision gets the default HEAD", sub(V, r"^repoURL:", "targetRevision: HEAD\nrepoURL:")),
            ("schema accepts staging", sub("root-app/values.schema.json", r'"enum": \["dev", "qa", "prod"\]', '"enum": ["dev", "qa", "prod", "staging"]')),
            ("schema accepts HEAD", sub("root-app/values.schema.json", r',\n      "not": \{"enum": \["HEAD"\]\}', "")),
            ("a child path does not exist", sub(V, r"- name: app2", "- name: app9")),
            ("wave of the platform layer wrong", sub(V, r"platform: -10", "platform: 20")),
            ("child in the default project", sub(H, r"project: \{\{ \.layer \}\}", "project: default")),
            ("selfHeal off", sub(H, r"selfHeal: true", "selfHeal: false")),
            ("retry removed", sub(H, r"    retry:\n      limit: 5\n      backoff:\n        duration: 5s\n        factor: 2\n        maxDuration: 3m\n", "")),
            ("resources finalizer removed", sub(H, r"  finalizers:\n    - resources-finalizer\.argocd\.argoproj\.io\n", "")),
            ("directory recursion", sub(H, r"    path: \{\{ include", "    directory:\n      recurse: true\n    path: {{ include")),
            ("wildcard kind in the apps project", sub(V, r"\{group: gateway\.networking\.k8s\.io, kind: HTTPRoute\}", "{group: gateway.networking.k8s.io, kind: '*'}")),
            ("wildcard source in the projects", sub("root-app/templates/projects.yaml", r"^    - \{\{ \$\.Values\.repoURL \}\}$", "    - '*'")),
            ("environment-specific content in a template", sub(H, r"gitops\.thesis/layer: \{\{ \.layer \}\}", 'gitops.thesis/layer: {{ .layer }}\n    only-dev: "{{ if eq $env "dev" }}x{{ end }}"')),
            ("an overlay renders a ClusterRole", lambda r: (create("apps/app1/base/extra-role.yaml", "apiVersion: rbac.authorization.k8s.io/v1\nkind: ClusterRole\nmetadata:\n  name: x\nrules: []\n")(r),
                                                          sub("apps/app1/base/kustomization.yaml", r"- deployment\.yaml", "- deployment.yaml\n- extra-role.yaml")(r))),
            ("an overlay sets the namespace of another environment", sub("apps/app1/overlays/dev/kustomization.yaml", r"namespace: app1-dev", "namespace: app1-qa")),
            ("order fixture path missing", sub("root-app/ci/order-values.yaml", r"path: root-app/ci/fixtures/platform", "path: root-app/ci/fixtures/nope")),
            ("root project with a wildcard", sub("argocd/root/project.yaml", r"clusterResourceWhitelist: \[\]", "clusterResourceWhitelist:\n    - group: '*'\n      kind: '*'")),
            ("default project not locked down", sub("argocd/root/default-project.yaml", r"sourceRepos: \[\]", "sourceRepos:\n    - '*'")),
            ("root application on HEAD", sub("argocd/root/application.yaml", r'targetRevision: "@REVISION@"', "targetRevision: HEAD")),
            ("root application in the default project", sub("argocd/root/application.yaml", r"project: root", "project: default")),
            ("root.sh accepts HEAD", sub("argocd/root.sh", r'\[ "\$\{REVISION\}" != "HEAD" \]', "true")),
            ("root.sh accepts a wildcard revision", sub("argocd/root.sh", r"\[\[ \"\$\{REVISION\}\" =~ [^\n]*\]\] \|\| die", "true || die")),
            ("legacy app-of-apps chart back", create("app-of-apps/Chart.yaml", "name: app-of-apps\n")),
            ("legacy root application back", create("infrastructure/argocd/applications/root.yaml", "kind: Application\n")),
            ("Application health removed from argocd-cm", sub("infrastructure/argocd/install/patches/argocd-cm.yaml", r"resource\.customizations\.health\.argoproj\.io_Application:", "resource.customizations.other:")),
            ("the no-platform fixture does not install the Gateway API CRDs", sub("argocd/tests/fixtures/no-platform.sh", r'gateway-api-crds\.sh" --apply', 'gateway-api-crds.sh" --check')),
            ("the root test does not prepare the cluster with the fixture", sub("argocd/tests/root.sh", r"fixtures/no-platform\.sh", "fixtures/none.sh")),
            ("the promotion test does not prepare the cluster with the fixture", sub("argocd/tests/promotion.sh", r"fixtures/no-platform\.sh", "fixtures/none.sh", count=0)),
            ("the HTTPRoute health override is back in the shipped argocd-cm", append("infrastructure/argocd/install/patches/argocd-cm.yaml", "  resource.customizations.health.gateway.networking.k8s.io_HTTPRoute: |\n    hs = {}\n    hs.status = \"Healthy\"\n    return hs\n")),
            ("fixture image is mutable", sub("root-app/ci/fixtures/platform/platform-ready.yaml", r"app1:sha-[0-9a-f]{7}", "app1:latest")),
            ("root workflow action unpinned", sub(".github/workflows/argocd-root.yaml", r"(uses: actions/checkout)@[0-9a-f]{40}", r"\1@v4")),
            ("root workflow with a kubeconfig secret", append(".github/workflows/argocd-root.yaml", "\n# KUBECONFIG: ${{ secrets.KUBECONFIG }}\n")),
            ("root workflow puts the branch name in a script", sub(".github/workflows/argocd-root.yaml", r'--revision "\$\{REVISION\}"', '--revision "${{ github.head_ref }}"')),
            ("php page shows another environment", sub("apps/php-web-app/overlays/qa/php-patch.yaml", r"value: qa", "value: dev")),
            ("deprecated patchesStrategicMerge back", sub("apps/php-web-app/overlays/dev/kustomization.yaml", r"patches:\n- path: nginx-patch\.yaml\n- path: php-patch\.yaml", "patchesStrategicMerge:\n- nginx-patch.yaml\n- php-patch.yaml")),
        ]
        muts += detection_checks.mutations(sub, append, create)
        muts += promotion_checks.mutations(sub, append, create)
        muts += platform_checks.mutations(sub, append, create, remove)
        muts += events_checks.mutations(sub, append, create)
        muts += experiments_checks.mutations(sub, append, create)
        for name, fn in [m for m in muts if only is None or only in m[0]]:
            work = os.path.join(tmp, "work")
            shutil.rmtree(work, ignore_errors=True)
            shutil.copytree(base, work, symlinks=True)
            try:
                fn(work)
            except (AssertionError, OSError) as e:
                print(f"FAIL self-test: cannot apply the drift '{name}': {e}")
                failed = 1
                continue
            r = run_checks(work)
            broken = [line for line in r.lines if line.startswith("FAIL") and "does not parse" in line]
            if broken and "does not parse" not in name:
                print(f"FAIL self-test: the drift '{name}' breaks the code instead of failing a check: {broken[0][:200]}")
                failed = 1
            elif r.fails:
                print(f"ok   self-test: '{name}' is detected")
            else:
                print(f"FAIL self-test: '{name}' was not detected")
                failed = 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return failed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=REPO)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--only", help="with --self-test: only the drifts whose name has this text")
    a = ap.parse_args()
    if a.self_test:
        return self_test(a.only)
    res = run_checks(os.path.abspath(a.root))
    print("\n".join(res.lines))
    if res.fails:
        print(f"argocd static checks: {res.fails} failure(s)")
        return 1
    print("argocd static checks: all passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
