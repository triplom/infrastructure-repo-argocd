"""Static checks of the change-detection variants (spec 006): pins, the relay manifests, the gate configuration, the switch script, the documents.

Called by static_checks.py (run_checks); `mutations()` gives the deliberate drifts of its self-test. No cluster and no network needed.
"""
import os
import re
import subprocess

import yaml

RELAY = "infrastructure/argocd/detection/relay"
SCRIPT = "argocd/set-detection.sh"
FILES = (SCRIPT, f"{RELAY}/kustomization.yaml", f"{RELAY}/deployment.yaml", f"{RELAY}/gate.conf", "docs/detection.md",
         "docs/decisions/006-webhook-relay-cloudflared.md", "docs/decisions/006-fallback-interval.md", "argocd/tests/detection_probe.py",
         "argocd/tests/detection.sh", "argocd/tests/detection_stub_test.sh", "argocd/tests/detection_evidence_tables.py", ".github/workflows/argocd-detection.yaml")
KEYS = ("WEBHOOK_FALLBACK", "RELAY_TUNNEL_IMAGE", "RELAY_TUNNEL_IMAGE_DIGEST", "RELAY_GATE_IMAGE", "RELAY_GATE_IMAGE_DIGEST")
WEBHOOK_PATH = "/api/webhook"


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


def versions(root):
    out = {}
    if exists(root, "argocd/versions.env"):
        for line in read(root, "argocd/versions.env").splitlines():
            m = re.match(r"^([A-Z0-9_]+)=(\S*)$", line)
            if m:
                out[m.group(1)] = m.group(2)
    return out


def strip_comments(text):
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))


def check_detection(root, res):
    v = versions(root)
    for k in KEYS:
        res.check(bool(v.get(k)), f"versions.env defines {k}", f"versions.env does not define {k}")
    fb = v.get("WEBHOOK_FALLBACK", "")
    res.check(re.fullmatch(r"[0-9]+s", fb) is not None and int(fb[:-1]) >= 600, f"WEBHOOK_FALLBACK {fb} is a long fallback (at least 600s, not 0)",
              f"WEBHOOK_FALLBACK must be a duration of at least 600s (0 would hide a lost webhook for ever; got {fb!r})")
    for k in ("RELAY_TUNNEL_IMAGE_DIGEST", "RELAY_GATE_IMAGE_DIGEST"):
        res.check(re.fullmatch(r"sha256:[0-9a-f]{64}", v.get(k, "")) is not None, f"{k} is a sha256 digest", f"{k} must be sha256:<64 hex>")
    for k in ("RELAY_TUNNEL_IMAGE", "RELAY_GATE_IMAGE"):
        res.check(re.fullmatch(r"[a-z0-9./_-]+:[A-Za-z0-9._-]+", v.get(k, "")) is not None and not v.get(k, "").endswith(":latest"), f"{k} has a version tag, not latest", f"{k} must be <image>:<version> and not latest")

    missing = [f for f in FILES if not exists(root, f)]
    res.check(not missing, "the relay, the script, the probe, the tests, the documents and the workflow exist", f"missing: {missing}")

    # relay: kustomization
    kz = load(root, f"{RELAY}/kustomization.yaml") if exists(root, f"{RELAY}/kustomization.yaml") else None
    if isinstance(kz, dict):
        imgs = {i.get("name"): i.get("digest") for i in kz.get("images", []) if isinstance(i, dict)}
        for key, dk in (("RELAY_TUNNEL_IMAGE", "RELAY_TUNNEL_IMAGE_DIGEST"), ("RELAY_GATE_IMAGE", "RELAY_GATE_IMAGE_DIGEST")):
            name = v.get(key, "?").rsplit(":", 1)[0]
            res.check(imgs.get(name) == v.get(dk) and imgs.get(name) is not None, f"relay image {name}: digest in the kustomization equals versions.env", f"relay image {name}: digest in the kustomization ({imgs.get(name)}) differs from versions.env ({v.get(dk)})")
        res.check(kz.get("namespace") == "argocd" and "deployment.yaml" in (kz.get("resources") or []), "relay kustomization: namespace argocd, deployment.yaml", "relay kustomization must set namespace argocd and list deployment.yaml")
        gens = kz.get("configMapGenerator") or []
        res.check(any("gate.conf" in json_files(g) for g in gens), "relay kustomization generates the gate ConfigMap from gate.conf", "relay kustomization must generate a ConfigMap from gate.conf")
    else:
        res.check(False, "", f"{RELAY}/kustomization.yaml is missing or not YAML")

    # relay: deployment
    dep = load(root, f"{RELAY}/deployment.yaml") if exists(root, f"{RELAY}/deployment.yaml") else None
    if isinstance(dep, dict) and dep.get("kind") == "Deployment":
        spec = dep["spec"]["template"]["spec"]
        cs = {c.get("name"): c for c in spec.get("containers", [])}
        res.check(set(cs) == {"gate", "tunnel"}, "relay pod: containers gate and tunnel only", f"relay pod must have exactly the containers gate and tunnel (got {sorted(cs)})")
        res.check(dep["spec"].get("replicas") == 1, "relay: one replica (one tunnel, one URL)", "relay must run one replica: two tunnels would have two URLs")
        res.check(spec.get("automountServiceAccountToken") is False, "relay pod: no service account token mounted", "relay pod must set automountServiceAccountToken: false")
        bad = []
        for n, c in cs.items():
            sc = c.get("securityContext") or {}
            if sc.get("runAsNonRoot") is not True or sc.get("readOnlyRootFilesystem") is not True or sc.get("allowPrivilegeEscalation") is not False or (sc.get("capabilities") or {}).get("drop") != ["ALL"]:
                bad.append(f"{n}: securityContext")
            r = c.get("resources") or {}
            if not (r.get("limits", {}).get("memory") and r.get("requests", {}).get("memory") and r.get("limits", {}).get("cpu")):
                bad.append(f"{n}: resources")
            if re.search(r":latest\b", c.get("image", "")):
                bad.append(f"{n}: latest")
        res.check(not bad, "relay containers: non-root, read-only root file system, no privilege escalation, capabilities dropped, requests and limits", f"relay containers: {bad}")
        args = " ".join(str(a) for a in (cs.get("tunnel", {}).get("args") or []))
        res.check("--url http://127.0.0.1:8080" in args and "argocd-server" not in args and "--no-autoupdate" in args and "--protocol http2" in args,
                  "tunnel: points at the gate on 127.0.0.1:8080 (never at argocd-server), no autoupdate, HTTP/2 to the edge (QUIC needs UDP, which not every host allows)", f"tunnel args must be '--url http://127.0.0.1:8080', --no-autoupdate and '--protocol http2', never argocd-server (got {args!r})")
        ports = [p.get("containerPort") for p in cs.get("gate", {}).get("ports", [])]
        res.check(ports == [8080], "gate: listens on 8080 only", f"gate must expose only containerPort 8080 (got {ports})")
    else:
        res.check(False, "", f"{RELAY}/deployment.yaml is missing or not a Deployment")

    # relay: gate configuration
    gate = strip_comments(read(root, f"{RELAY}/gate.conf")) if exists(root, f"{RELAY}/gate.conf") else ""
    locs = re.findall(r"location\s+(=\s+)?(\S+)\s*\{(.*?)\n\s*\}", gate, re.S)
    proxied = [(eq, p) for eq, p, body in locs if "proxy_pass" in body]
    res.check(gate.count("proxy_pass") == 1 and len(proxied) == 1 and proxied[0][1] == WEBHOOK_PATH and proxied[0][0].strip() == "=",
              f"gate: exactly one proxied location, the exact path {WEBHOOK_PATH}", f"gate must proxy exactly one location, `location = {WEBHOOK_PATH}` (got {proxied})")
    res.check(re.search(r"limit_except\s+POST\s*\{\s*deny\s+all;", gate) is not None, "gate: only POST is allowed on the webhook path", "gate: the webhook location must allow only POST (limit_except POST { deny all; })")
    res.check(re.search(r"location\s+/\s*\{[^}]*return\s+404;", gate, re.S) is not None, "gate: every other path answers 404", "gate: `location / { return 404; }` is required")
    res.check(re.search(r"proxy_pass\s+http://argocd-server\.argocd\.svc(\.cluster\.local)?(:80)?;", gate) is not None, "gate: forwards to argocd-server in the argocd namespace", "gate: proxy_pass must target http://argocd-server.argocd.svc")
    res.check("server_tokens off" in gate and "client_max_body_size" in gate, "gate: no version banner, bounded body size", "gate: set `server_tokens off` and `client_max_body_size`")

    check_script(root, res)
    check_test_diagnostics(root, res)
    check_workflow_wait(root, res)
    check_stub_captures(root, res)
    check_docs(root, res)


def json_files(gen):
    f = gen.get("files") or []
    return " ".join(str(x) for x in f)


def check_script(root, res):
    if not exists(root, SCRIPT):
        res.check(False, "", f"{SCRIPT} is missing")
        return
    text = read(root, SCRIPT)
    code = strip_comments(text)
    res.check(re.search(r"^set -euo pipefail", code, re.M) is not None, "set-detection.sh: set -euo pipefail", "set-detection.sh must start with set -euo pipefail")
    res.check(not re.search(r"set\s+-[a-z]*x|xtrace", code), "set-detection.sh: no xtrace (it would print the secret)", "set-detection.sh must never enable xtrace")
    res.check(not re.search(r"curl\b[^\n]*(\s-k\b|--insecure)|insecure_ssl[\"']?\s*[:=]\s*[\"']?1", code), "set-detection.sh: TLS is always verified", "set-detection.sh must not disable TLS verification")
    res.check("gh auth status" not in code and "gh api user" in code, "set-detection.sh: the GitHub login is checked with a real API call (gh api user)",
              "set-detection.sh must check the login with `gh api user`: `gh auth status` exits 0 for an invalid token (gh 2.45) and lets a run start and fail half way")
    lines = [l for l in code.splitlines() if re.search(r"\$\{?WEBHOOK_SECRET\}?", l)]
    leaks = [l.strip() for l in lines if not re.search(r"<<<|\|\s*(kctl|kubectl|gh|python3|sed|openssl)\b|\|\s*$|^\s*WEBHOOK_SECRET=|\[\[?\s|\[ -", l) or re.search(r"(echo|log|fail|die|printf)\b[^|]*\$\{?WEBHOOK_SECRET", l) and "|" not in l]
    res.check(not leaks, "set-detection.sh: the secret only feeds standard input (here-string or pipe), never an argument or a message", f"set-detection.sh: the secret appears outside standard input: {leaks[:2]}")
    argv_leaks = re.findall(r"(?:--from-literal|-f|-F|--field|--raw-field|-p|--patch)[ =][^\n|]*\$\{?WEBHOOK_SECRET", code)
    res.check(not argv_leaks, "set-detection.sh: the secret is never part of an argument list", f"set-detection.sh: the secret is part of an argument: {argv_leaks[:1]}")
    res.check("Registered tunnel connection" in code and "never registered a connection" in code and "curl said" in code and "DNS_WAIT" in code,
              "set-detection.sh: the public URL is probed only after the tunnel registered a connection, and a failure says what curl said",
              "set-detection.sh must wait for `Registered tunnel connection` in the tunnel log before it looks the URL up (an earlier lookup caches `no such host` in the runner's resolver) and must put curl's own error in the message")
    naked = [l.strip() for l in code.splitlines() if re.search(r"(^|[;&|(]|\$\()\s*kubectl\s", re.sub(r"\"[^\"]*\"|'[^']*'", '""', l)) and "--kubeconfig" not in l]
    res.check(not naked, "set-detection.sh: every kubectl call names its kubeconfig file", f"set-detection.sh: kubectl without --kubeconfig: {naked[:2]}")
    for desc, args, word in (("an unknown variant", ["bogus"], "bogus"), ("no variant", [], "variant"), ("an invalid fallback", ["--fallback", "12x", "webhook"], "fallback"),
                             ("--fallback with poll", ["--fallback", "900s", "poll"], "fallback"), ("an unknown environment", ["poll", "staging"], "staging")):
        env = dict(os.environ, KIND_KUBECONFIG_DIR=os.path.join(root, ".tools/no-such-dir"))
        p = subprocess.run(["bash", os.path.join(root, SCRIPT), *args], cwd=root, capture_output=True, text=True, env=env, timeout=60)
        res.check(p.returncode == 2 and word in p.stderr, f"set-detection.sh refuses {desc} with exit 2 before any cluster call", f"set-detection.sh must refuse {desc} with exit 2 naming it (exit {p.returncode}: {p.stderr.strip()[:100]!r})")


def check_test_diagnostics(root, res):
    t = read(root, "argocd/tests/detection.sh") if exists(root, "argocd/tests/detection.sh") else ""
    res.check("diagnose()" in t and "logs deployment/webhook-relay --all-containers" in t and "the log of the last run of the script under test" in t and 'then diagnose; fi' in t,
              "detection.sh: a failed run prints the log of the script under test and the pods, events and logs of the relay before the clusters are removed",
              "argocd/tests/detection.sh must call diagnose() when the run fails: the hosted runner is gone afterwards and a quick tunnel without a URL is not in the test's own output")
    res.check('if [ "${RC}" -ne 0 ]; then echo "set-detection.sh ${v}' in t and "; diagnose; fi" in t.split("switch() {", 1)[-1].split("status_all()", 1)[0],
              "detection.sh: a failed switch is diagnosed at once (a later switch overwrites the log and the relay)",
              "argocd/tests/detection.sh switch() must call diagnose() when set-detection.sh fails: at the end of the run only the last switch's log is left and the relay is gone")


def check_stub_captures(root, res):
    t = read(root, "argocd/tests/detection_stub_test.sh") if exists(root, "argocd/tests/detection_stub_test.sh") else ""
    res.check('mktemp "${STUB_LOG}/stdin-' in t and "STUB_LOG}/count" not in t and re.search(r'^check "[^"]*" concurrent_captures$', t, re.M) is not None,
              "detection_stub_test.sh: each call of the stub has its own capture file (no shared counter), and calls that run at once are tested",
              "argocd/tests/detection_stub_test.sh must name each capture with mktemp (a shared counter gives calls that run at once the same name, issue #74) and run the check concurrent_captures")


def check_workflow_wait(root, res):
    w = read(root, ".github/workflows/argocd-detection.yaml") if exists(root, ".github/workflows/argocd-detection.yaml") else ""
    m = re.search(r"DETECTION_DNS_WAIT:\s*'?(\d+)'?", w)
    res.check(m is not None and int(m.group(1)) >= 600,
              "argocd-detection.yaml: the hosted test waits at least 10 minutes for the name of a quick tunnel (cloudflare/cloudflared#1835)",
              "the acceptance step of .github/workflows/argocd-detection.yaml must set DETECTION_DNS_WAIT to 600 or more: Cloudflare publishes the names of new quick tunnels 2 to 22 minutes late (#1835)")


def check_docs(root, res):
    d = read(root, "docs/detection.md") if exists(root, "docs/detection.md") else ""
    need = ("set-detection.sh", "120", "60", "180", "revision cache", "relay", "trycloudflare", "webhook.github.secret", "X-Hub-Signature-256", "smee", "fallback")
    res.check(all(w in d for w in need), "docs/detection.md covers the variants, the relay, the secret, the signature and the alternatives", f"docs/detection.md must mention {[w for w in need if w not in d]}")
    res.check("as installed" in d.lower() or "stock" in d.lower(), "docs/detection.md says that variant A is ArgoCD as installed (the keys unset)", "docs/detection.md must say that variant A leaves timeout.reconciliation unset (ArgoCD as installed)")


def mutations(sub, append, create):
    """Deliberate drifts of the self-test: (name, function(root))."""
    D = f"{RELAY}/deployment.yaml"
    G = f"{RELAY}/gate.conf"
    K = f"{RELAY}/kustomization.yaml"
    return [
        ("fallback 0", sub("argocd/versions.env", r"^WEBHOOK_FALLBACK=\S+", "WEBHOOK_FALLBACK=0s")),
        ("relay tunnel digest differs in the kustomization", sub(K, r"digest: sha256:[0-9a-f]{4}", "digest: sha256:0000")),
        ("relay image latest", sub("argocd/versions.env", r"^RELAY_GATE_IMAGE=\S+", "RELAY_GATE_IMAGE=nginxinc/nginx-unprivileged:latest")),
        ("relay container runs as root", sub(D, r"runAsNonRoot: true", "runAsNonRoot: false")),
        ("relay root file system writable", sub(D, r"readOnlyRootFilesystem: true", "readOnlyRootFilesystem: false")),
        ("relay container without limits", sub(D, r"limits:", "ignored:")),
        ("tunnel points at argocd-server", sub(D, r"http://127\.0\.0\.1:8080", "http://argocd-server.argocd.svc:80")),
        ("tunnel uses QUIC again", sub(D, r'"--protocol", "http2", ', "")),
        ("tunnel autoupdate allowed", sub(D, r"--no-autoupdate", "--loglevel")),
        ("gate proxies every path", sub(G, r"location = /api/webhook", "location /")),
        ("gate allows every method", sub(G, r"limit_except POST \{\s*deny all;\s*\}", "")),
        ("gate has a second proxied location", append(G, "\nlocation = /api/version { proxy_pass http://argocd-server.argocd.svc:80; }\n")),
        ("gate answers 200 for other paths", sub(G, r"return 404;", "return 200;")),
        ("a failed detection run says nothing about the relay", sub("argocd/tests/detection.sh", r'if \[ "\$\{rc\}" -ne 0 \] \|\| \[ "\$\{FAILED\}" -ne 0 \]; then diagnose; fi', "")),
        ("the hosted test waits 300 s for the name of a quick tunnel", sub(".github/workflows/argocd-detection.yaml", r"DETECTION_DNS_WAIT: '720'", "DETECTION_DNS_WAIT: '300'")),
        ("a failed switch is not diagnosed where it happens", sub("argocd/tests/detection.sh", r'  if \[ "\$\{RC\}" -ne 0 \]; then echo "set-detection.sh \$\{v\} \(sequence \$\{SEQ\}\) exited \$\{RC\}" >&2; diagnose; fi\n', "")),
        ("the script probes the tunnel before it registered", sub(SCRIPT, r"Registered tunnel connection", "Your quick Tunnel has been created")),
        ("script prints the secret", append(SCRIPT, '\nlog "secret is ${WEBHOOK_SECRET}"\n')),
        ("script puts the secret in an argument", append(SCRIPT, '\nkubectl --kubeconfig x create secret generic a --from-literal=k=${WEBHOOK_SECRET}\n')),
        ("script disables TLS verification", append(SCRIPT, "\ncurl -k https://example.invalid\n")),
        ("script checks the login with gh auth status", append(SCRIPT, "\ngh auth status\n")),
        ("script turns xtrace on", append(SCRIPT, "\nset -x\n")),
        ("script accepts any variant", sub(SCRIPT, r"\*\) die 2 \"unknown variant[^\n]*;;", "*) ;;")),
        ("docs forget the revision cache", sub("docs/detection.md", r"revision cache", "cache", 0)),
        ("the stub numbers its captures with a shared counter", sub("argocd/tests/detection_stub_test.sh", r'capture=""\n', 'n="$(($(cat "${STUB_LOG}/count" 2>/dev/null || echo 0) + 1))"\ncapture=""\n')),
        ("the stub names its captures without mktemp", sub("argocd/tests/detection_stub_test.sh", r'mktemp "\$\{STUB_LOG\}/stdin-XXXXXXXX-\$\{tool\}\.txt"', 'echo "${STUB_LOG}/stdin-$$-${tool}.txt"')),
        ("the calls that run at once are not tested", sub("argocd/tests/detection_stub_test.sh", r'\ncheck "[^"\n]*" concurrent_captures\n', "\n")),
    ]
