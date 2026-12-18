#!/usr/bin/env python3
"""Stub test of argocd/verify-charts.sh (spec 008): the script runs for real against a fake `helm` that writes a deterministic chart file. No network, no cluster. What it proves: a chart
whose SHA-256 equals the pin of versions.env is kept and reported, one that differs (or cannot be downloaded) fails the run naming the chart and both digests while the other charts are
still checked, a missing pin is refused before any download, Helm keeps its state in a private directory (never the home directory), and nothing is installed (only `helm pull`).

usage: verify_charts_test.py [--self-test]   (--self-test mutates a copy of the script one way at a time and requires the tests to fail for each)
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.environ.get("VERIFY_CHARTS_SCRIPT", os.path.join(REPO, "argocd", "verify-charts.sh"))
CHARTS = [("cert-manager", "v1.20.5"), ("traefik", "42.4.3"), ("kube-prometheus-stack", "92.22.0"), ("metrics-server", "3.14.0")]
FAKE_HELM = r'''#!/usr/bin/env bash
echo "$*" >>"${FAKE_HELM_LOG}"
echo "HELM_CACHE_HOME=${HELM_CACHE_HOME:-unset}" >>"${FAKE_HELM_LOG}"
[ "$1" = pull ] || { echo "unexpected helm call: $*" >&2; exit 99; }
name="$2"; shift 2
repo="" version="" dest=""
while [ $# -gt 0 ]; do case "$1" in --repo) repo="$2"; shift 2 ;; --version) version="$2"; shift 2 ;; --destination) dest="$2"; shift 2 ;; *) shift ;; esac; done
[ "${FAKE_HELM_FAIL:-}" = "${name}" ] && { echo "Error: chart ${name} not found in ${repo}" >&2; exit 1; }
body="fake chart ${name} ${version}"
[ "${FAKE_HELM_TAMPER:-}" = "${name}" ] && body="${body} (tampered)"
mkdir -p "${dest}"
printf '%s\n' "${body}" >"${dest}/${name}-${version}.tgz"
'''


def digest(name, version):
    return hashlib.sha256(f"fake chart {name} {version}\n".encode()).hexdigest()


def versions(skip=None):
    lines = []
    for name, version in CHARTS:
        p = name.upper().replace("-", "_")
        if name == skip:
            continue
        lines += [f"{p}_CHART_VERSION={version}", f"{p}_CHART_REPO=https://charts.example.invalid/{name}", f"{p}_CHART_SHA256={digest(name, version)}"]
    return "\n".join(lines) + "\n"


class VerifyChartsTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.bin = os.path.join(self.d, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "helm"), "w") as f:
            f.write(FAKE_HELM)
        os.chmod(os.path.join(self.bin, "helm"), 0o755)
        self.log = os.path.join(self.d, "helm.log")
        self.home = os.path.join(self.d, "home")
        os.makedirs(self.home)
        self.versions = os.path.join(self.d, "versions.env")
        self.dest = os.path.join(self.d, "charts")

    def tearDown(self):
        shutil.rmtree(self.d)

    def run_script(self, text=None, env=None, extra=()):
        with open(self.versions, "w") as f:
            f.write(text if text is not None else versions())
        e = dict(os.environ, PATH=self.bin + ":" + os.environ["PATH"], HOME=self.home, FAKE_HELM_LOG=self.log, **(env or {}))
        return subprocess.run(["bash", SCRIPT, "--versions", self.versions, "--dest", self.dest, *extra], capture_output=True, text=True, env=e)

    def helm_log(self):
        if not os.path.exists(self.log):
            return ""
        with open(self.log) as f:
            return f.read()

    def test_charts_that_match_their_pins_are_kept_and_reported(self):
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        for name, version in CHARTS:
            self.assertIn(f"CHART {name} {version} sha256={digest(name, version)} (matches the pin)", r.stdout)
            self.assertTrue(os.path.exists(os.path.join(self.dest, f"{name}-{version}.tgz")))
        self.assertIn("RESULT ok charts=4", r.stdout)

    def test_a_chart_that_differs_from_its_pin_fails_and_the_others_are_still_checked(self):
        r = self.run_script(env={"FAKE_HELM_TAMPER": "traefik"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("traefik 42.4.3", r.stderr)
        self.assertIn(digest("traefik", "42.4.3"), r.stderr, "the pin is named")
        self.assertIn(hashlib.sha256(b"fake chart traefik 42.4.3 (tampered)\n").hexdigest(), r.stderr, "the actual digest is named")
        self.assertIn("CHART metrics-server 3.14.0", r.stdout, "the charts after the failing one are checked too")
        self.assertNotIn("RESULT ok", r.stdout)

    def test_a_chart_that_cannot_be_downloaded_fails(self):
        r = self.run_script(env={"FAKE_HELM_FAIL": "cert-manager"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("cert-manager v1.20.5 cannot be downloaded", r.stderr)
        self.assertIn("CHART traefik 42.4.3", r.stdout)

    def test_a_missing_pin_is_refused_before_any_download(self):
        r = self.run_script(text=versions(skip="metrics-server"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("METRICS_SERVER_CHART_VERSION", r.stderr)
        self.assertEqual(self.helm_log(), "", "nothing was downloaded")

    def test_an_unreadable_versions_file_is_refused(self):
        r = subprocess.run(["bash", SCRIPT, "--versions", os.path.join(self.d, "nope.env"), "--dest", self.dest], capture_output=True, text=True,
                           env=dict(os.environ, PATH=self.bin + ":" + os.environ["PATH"], HOME=self.home, FAKE_HELM_LOG=self.log))
        self.assertEqual(r.returncode, 2)

    def test_helm_keeps_its_state_in_a_private_directory_and_only_pulls(self):
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        log = self.helm_log()
        self.assertNotIn("HELM_CACHE_HOME=unset", log)
        self.assertNotIn(self.home, log, "Helm's state is not in the home directory")
        self.assertEqual(log.count("pull "), 4)
        for word in ("install", "upgrade", "repo add"):
            self.assertNotIn(word, log)
        self.assertEqual(os.listdir(self.home), [], "nothing was written to the home directory")

    def test_an_unknown_option_is_refused(self):
        r = self.run_script(extra=("--nonsense",))
        self.assertEqual(r.returncode, 2)


DEFECTS = [
    ("a chart that differs from its pin is accepted", 'if [ "${ACTUAL}" != "${EXPECTED}" ]; then', "if false; then"),
    ("only the first chart is verified", "for NAME in cert-manager traefik kube-prometheus-stack metrics-server; do", "for NAME in cert-manager; do"),
    ("the first failure stops the run", "FAILED=$((FAILED + 1))", "exit 1"),
    ("a missing pin is ignored", '[ -n "${!var:-}" ] || die 2', "true || die 2"),
    ("helm keeps its state in the home directory", 'export HELM_CACHE_HOME="${WORK}/helm/cache"', 'export HELM_CACHE_HOME="${HOME}/.cache/helm"'),
    ("a download failure is not reported", "cannot be downloaded from", "was fetched from"),
    ("the result is printed although a chart failed", 'if [ "${FAILED}" -ne 0 ]; then', "if false; then"),
]


def self_test():
    ok = True
    base = subprocess.run([sys.executable, os.path.abspath(__file__)], capture_output=True, text=True)
    if base.returncode != 0:
        print("FAIL self-test: the tests fail on the unmodified script\n" + base.stderr[-600:])
        return 1
    src = open(SCRIPT).read()
    for name, old, new in DEFECTS:
        if src.count(old) < 1:
            print(f"FAIL self-test: cannot apply the defect '{name}' (pattern not found)")
            ok = False
            continue
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "verify-charts.sh")
            with open(p, "w") as f:
                f.write(src.replace(old, new, 1))
            r = subprocess.run([sys.executable, os.path.abspath(__file__)], capture_output=True, text=True, env=dict(os.environ, VERIFY_CHARTS_SCRIPT=p))
            if r.returncode == 0:
                print(f"FAIL self-test: the tests did not catch '{name}'")
                ok = False
            else:
                print(f"ok   self-test: '{name}' is caught")
        finally:
            shutil.rmtree(d)
    return 0 if ok else 1


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    unittest.main(verbosity=1)
