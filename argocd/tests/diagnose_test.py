#!/usr/bin/env python3
"""Stub test of argocd/tests/diagnose.sh (issue #101): the function runs for real against a fake `kubectl` that logs every call. No cluster, no network. What it proves: when an install of ArgoCD
fails, the job log gets the reason argocd/bootstrap.sh gave, the nodes, the pods, the events and, for each pod that is not ready, its description and its logs; it asks only the cluster it is told
to, never for a Secret, and it never stops the test that called it.

usage: diagnose_test.py [--self-test]   (--self-test mutates a copy of the script one way at a time and requires the tests to fail for each)
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.environ.get("DIAGNOSE_SCRIPT", os.path.join(HERE, "diagnose.sh"))
REASON = "ERROR: dev-cluster: deployment/argocd-server did not become Ready within 300s"
FAKE_KUBECTL = r'''#!/usr/bin/env bash
echo "$*" >>"${FAKE_KUBECTL_LOG}"
if [ "${FAKE_KUBECTL_FAIL:-}" = 1 ]; then echo "connection refused" >&2; exit 1; fi
case "$*" in
  *"get nodes"*) echo "NODE-TABLE dev-cluster-worker NotReady" ;;
  *"get pods --no-headers"*) printf '%s\n' "argocd-redis-1 1/1 Running 0 1m" "argocd-server-1 0/1 Running 0 1m" "argocd-repo-server-1 0/1 Pending 0 1m" "argocd-dex-1 1/1 Error 0 1m" ;;
  *"get pods -o wide"*) echo "POD-TABLE" ;;
  *"get events"*) echo "EVENT Failed to pull image" ;;
  *"describe pod "*) echo "DESCRIBE ${*: -1}" ;;
  *" logs "*) for a in "$@"; do case "$a" in argocd-*) echo "LOGS $a" ;; esac; done ;;
  *) echo "unexpected kubectl call: $*" >&2; exit 99 ;;
esac
'''
NOT_READY = ("argocd-server-1", "argocd-repo-server-1", "argocd-dex-1")


class Diagnose(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        fake = os.path.join(self.tmp, "kubectl")
        with open(fake, "w") as f:
            f.write(FAKE_KUBECTL)
        os.chmod(fake, 0o755)
        self.calls_file = os.path.join(self.tmp, "calls.log")
        open(self.calls_file, "w").close()
        self.log = os.path.join(self.tmp, "run-1.log")
        with open(self.log, "w") as f:
            f.write("".join(f"line {n}\n" for n in range(1, 60)) + REASON + "\n")
        self.kubeconfig = os.path.join(self.tmp, "dev-cluster.kubeconfig")

    def diagnose(self, log=None, fail=False):
        env = dict(os.environ, PATH=self.tmp + os.pathsep + os.environ["PATH"], FAKE_KUBECTL_LOG=self.calls_file, FAKE_KUBECTL_FAIL="1" if fail else "")
        r = subprocess.run(["bash", "-c", 'set -euo pipefail; . "$1"; diagnose_install dev "$2" "$3"; echo CALLER-CONTINUES', "_", SCRIPT, log or self.log, self.kubeconfig],
                           capture_output=True, text=True, env=env, timeout=60)
        return r, r.stdout + r.stderr

    def calls(self):
        with open(self.calls_file) as f:
            return f.read().splitlines()

    def test_the_reason_that_bootstrap_gave_is_printed(self):
        r, out = self.diagnose()
        self.assertEqual(r.returncode, 0, out)
        self.assertIn(REASON, out)
        self.assertIn("dev-cluster", out)

    def test_nodes_pods_and_events_are_printed(self):
        _, out = self.diagnose()
        for text in ("NODE-TABLE", "POD-TABLE", "EVENT Failed to pull image"):
            self.assertIn(text, out)

    def test_each_pod_that_is_not_ready_is_described_with_its_logs_and_no_other(self):
        _, out = self.diagnose()
        for pod in NOT_READY:
            self.assertIn(f"DESCRIBE {pod}", out)
            self.assertIn(f"LOGS {pod}", out)
        self.assertNotIn("DESCRIBE argocd-redis-1", out)
        self.assertNotIn("LOGS argocd-redis-1", out)

    def test_every_call_names_the_kubeconfig_it_was_given_and_none_asks_for_a_secret(self):
        self.diagnose()
        self.assertTrue(self.calls())
        for call in self.calls():
            self.assertTrue(call.startswith(f"--kubeconfig {self.kubeconfig} "), call)
            self.assertNotIn("secret", call.lower())

    def test_a_cluster_that_cannot_be_asked_does_not_stop_the_caller(self):
        r, out = self.diagnose(fail=True)
        self.assertEqual(r.returncode, 0, out)
        self.assertIn("CALLER-CONTINUES", out)
        self.assertIn(REASON, out)
        self.assertIn("could not be", out)

    def test_a_missing_log_is_said_and_the_cluster_is_still_asked(self):
        r, out = self.diagnose(log=os.path.join(self.tmp, "no-such.log"))
        self.assertEqual(r.returncode, 0, out)
        self.assertIn("there is no log", out)
        self.assertIn("POD-TABLE", out)


def mutations():
    """One defect at a time in a copy of the script: (name, old, new). The self-test requires the tests to fail for each."""
    return [
        ("the log of bootstrap.sh is not printed", 'tail -n 40 "${log}"', ':'),
        ("the nodes are not asked", "get nodes -o wide", "get pods -o wide"),
        ("the events are not asked", "get events --sort-by=.lastTimestamp", "get pods -o wide"),
        ("a pod that is not ready is not described", 'describe pod "${pod}"', 'get pods -o wide'),
        ("the logs of a pod that is not ready are not read", 'logs "${pod}" --all-containers', 'get pods -o wide'),
        ("a pod whose containers run but are not ready is skipped", 'a[1] != a[2] || $3 != "Running"', '$3 != "Running"'),
        ("a pod that is ready but failed is skipped", 'a[1] != a[2] || $3 != "Running"', 'a[1] != a[2]'),
        ("ready pods are described too", 'a[1] != a[2] || $3 != "Running"', '1'),
        ("a call without the kubeconfig", 'kubectl --kubeconfig "${kc}" "$@"', 'kubectl "$@"'),
        ("the secrets are listed", 'echo "--- ${e}-cluster: nodes ---"', 'echo "--- ${e}-cluster: nodes ---"; ask get secrets'),
        ("a cluster that cannot be asked stops the caller", 'ask get nodes -o wide || echo "(the nodes could not be asked)"', 'ask get nodes -o wide'),
        ("a missing log is not said", 'echo "(there is no log at ${log##*/})"', ':'),
    ]


def run_tests(script):
    return subprocess.run([sys.executable, os.path.abspath(__file__)], capture_output=True, text=True, env=dict(os.environ, DIAGNOSE_SCRIPT=script), timeout=600)


def self_test():
    if run_tests(SCRIPT).returncode != 0:
        print("FAIL self-test: the tests must pass on the unmodified script")
        return 1
    print("ok   self-test: the unmodified script passes")
    failures = 0
    for name, old, new in mutations():
        d = tempfile.mkdtemp()
        try:
            with open(SCRIPT) as f:
                text = f.read()
            if old not in text:
                print(f"FAIL self-test: cannot apply the defect '{name}' (pattern not found)")
                failures += 1
                continue
            copy = os.path.join(d, "diagnose.sh")
            with open(copy, "w") as f:
                f.write(text.replace(old, new, 1))
            if run_tests(copy).returncode == 0:
                print(f"FAIL self-test: the tests did not catch '{name}'")
                failures += 1
            else:
                print(f"ok   self-test: '{name}' is caught")
        finally:
            shutil.rmtree(d)
    print(f"diagnose self-test: {'all defects caught' if not failures else str(failures) + ' not caught'}")
    return 1 if failures else 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    unittest.main()
