#!/usr/bin/env python3
"""Stub test of scripts/promote/workflow-prs.sh (spec 013e, e4): the script runs for real against a fake `gh` that keeps the one repository setting in a file and logs every call. No network, no
GitHub. What it proves: it reads and sets ONE field (can_approve_pull_request_reviews) and nothing else, changes nothing without --yes, does not set what is set already, checks what it set and puts
the setting back OFF when it cannot check it, and refuses every malformed call before it calls `gh`.

usage: workflow_prs_test.py [--self-test]   (--self-test mutates a copy of the script one way at a time and requires the tests to fail for each)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.environ.get("WORKFLOW_PRS_SCRIPT", os.path.join(REPO, "scripts", "promote", "workflow-prs.sh"))
SLUG = "o/r"
FAKE_GH = r'''#!/usr/bin/env bash
echo "$*" >>"${FAKE_GH_LOG}"
[ "$1" = api ] || { echo "unexpected gh call: $*" >&2; exit 99; }
shift
method=GET
fields=()
path=""
while [ $# -gt 0 ]; do
  case "$1" in
    -X) method="$2"; shift 2 ;;
    -F | -f) fields+=("$2"); shift 2 ;;
    *) path="$1"; shift ;;
  esac
done
[ "${path}" = "repos/o/r/actions/permissions/workflow" ] || { echo "unexpected path: ${path}" >&2; exit 99; }
state="$(cat "${FAKE_GH_STATE}")"
if [ "${method}" = GET ]; then
  [ "${FAKE_GH_FAIL:-}" = get ] && { echo "HTTP 403: Resource not accessible" >&2; exit 1; }
  printf '{"default_workflow_permissions":"read","can_approve_pull_request_reviews":%s}\n' "${state}"
  exit 0
fi
[ "${method}" = PUT ] || { echo "unexpected method ${method}" >&2; exit 99; }
[ "${FAKE_GH_FAIL:-}" = put ] && { echo "HTTP 422" >&2; exit 1; }
if [ "${FAKE_GH_FAIL:-}" = stuck ] && [ "${fields[0]}" = "can_approve_pull_request_reviews=true" ]; then exit 0; fi
case "${fields[0]}" in
  can_approve_pull_request_reviews=true) echo true >"${FAKE_GH_STATE}" ;;
  can_approve_pull_request_reviews=false) echo false >"${FAKE_GH_STATE}" ;;
esac
'''


def read(path):
    with open(path) as f:
        return f.read()


class WorkflowPrs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "bin"))
        gh = os.path.join(self.tmp, "bin", "gh")
        with open(gh, "w") as f:
            f.write(FAKE_GH)
        os.chmod(gh, 0o755)
        self.log, self.state = os.path.join(self.tmp, "gh.log"), os.path.join(self.tmp, "state")
        for p in (self.log,):
            open(p, "w").close()
        self.set_state("false")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def set_state(self, value):
        with open(self.state, "w") as f:
            f.write(value + "\n")

    def run_script(self, *args, fail=""):
        env = dict(os.environ, PATH=f"{self.tmp}/bin:{os.environ['PATH']}", FAKE_GH_LOG=self.log, FAKE_GH_STATE=self.state, FAKE_GH_FAIL=fail)
        return subprocess.run(["bash", SCRIPT, *args], capture_output=True, text=True, env=env, timeout=60)

    def calls(self):
        return [l for l in read(self.log).splitlines() if l]

    def puts(self):
        return [l for l in self.calls() if "-X PUT" in l]

    def test_status_prints_the_one_field_and_makes_one_read_and_no_change(self):
        r = self.run_script("--repo", SLUG, "--status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), {"repository": SLUG, "can_approve_pull_request_reviews": False})
        self.assertEqual(self.calls(), ["api repos/o/r/actions/permissions/workflow"])
        self.set_state("true")
        self.assertEqual(json.loads(self.run_script("--repo", SLUG, "--status").stdout)["can_approve_pull_request_reviews"], True)

    def test_on_sets_only_that_field_checks_it_and_prints_the_state_after(self):
        r = self.run_script("--repo", SLUG, "--on", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), {"repository": SLUG, "can_approve_pull_request_reviews": True})
        self.assertEqual(self.puts(), ["api -X PUT repos/o/r/actions/permissions/workflow -F can_approve_pull_request_reviews=true"])
        self.assertEqual(read(self.state).strip(), "true")
        self.assertEqual(self.calls()[-1], "api repos/o/r/actions/permissions/workflow", "the state is read again after the change")

    def test_off_sets_only_that_field(self):
        self.set_state("true")
        r = self.run_script("--repo", SLUG, "--off", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["can_approve_pull_request_reviews"], False)
        self.assertEqual(self.puts(), ["api -X PUT repos/o/r/actions/permissions/workflow -F can_approve_pull_request_reviews=false"])

    def test_a_setting_that_is_as_wanted_is_not_set_again(self):
        self.assertEqual(self.run_script("--repo", SLUG, "--off", "--yes").returncode, 0)
        self.set_state("true")
        self.assertEqual(self.run_script("--repo", SLUG, "--on", "--yes").returncode, 0)
        self.assertEqual(self.puts(), [])

    def test_a_change_needs_yes_and_nothing_is_called_without_it(self):
        for mode in ("--on", "--off"):
            r = self.run_script("--repo", SLUG, mode)
            self.assertEqual(r.returncode, 2, mode)
            self.assertIn("--yes", r.stderr)
        self.assertEqual(self.calls(), [])
        self.assertEqual(read(self.state).strip(), "false")

    def test_a_malformed_call_is_refused_before_gh_is_called(self):
        for args in ((), ("--status",), ("--repo", SLUG), ("--repo", "nonsense", "--status"), ("--repo", "o/r; rm -rf x", "--status"), ("--repo", SLUG, "--status", "--on", "--yes"), ("--repo", SLUG, "--on", "--off", "--yes"),
                     ("--repo", SLUG, "--status", "--bogus"), ("--repo", SLUG, "--status", "--out")):
            r = self.run_script(*args)
            self.assertEqual(r.returncode, 2, args)
        self.assertEqual(self.calls(), [])

    def test_the_state_is_written_to_the_file_that_out_names(self):
        out = os.path.join(self.tmp, "state.json")
        r = self.run_script("--repo", SLUG, "--on", "--yes", "--out", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(read(out), r.stdout)
        self.assertEqual(json.loads(read(out))["can_approve_pull_request_reviews"], True)

    def test_a_read_that_fails_is_an_error_and_changes_nothing(self):
        r = self.run_script("--repo", SLUG, "--on", "--yes", fail="get")
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not be read", r.stderr)
        self.assertEqual(self.puts(), [])

    def test_a_change_that_is_refused_is_an_error_and_the_setting_is_as_it_was(self):
        r = self.run_script("--repo", SLUG, "--on", "--yes", fail="put")
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not be changed", r.stderr)
        self.assertEqual(read(self.state).strip(), "false")

    def test_a_change_that_cannot_be_confirmed_is_not_left_on(self):
        r = self.run_script("--repo", SLUG, "--on", "--yes", fail="stuck")
        self.assertEqual(r.returncode, 1)
        self.assertIn("did not take effect", r.stderr)
        self.assertEqual(read(self.state).strip(), "false")
        self.assertEqual(self.puts()[-1], "api -X PUT repos/o/r/actions/permissions/workflow -F can_approve_pull_request_reviews=false", "the last word is OFF")

    def test_every_call_names_the_repository_and_touches_no_other_endpoint_or_field(self):
        for args in (("--status",), ("--on", "--yes"), ("--off", "--yes")):
            self.run_script("--repo", SLUG, *args)
        for call in self.calls():
            self.assertRegex(call, r"^api( -X PUT)? repos/o/r/actions/permissions/workflow( -F can_approve_pull_request_reviews=(true|false))?$")
        code = "\n".join(l for l in read(SCRIPT).splitlines() if not l.lstrip().startswith("#"))
        self.assertNotIn("default_workflow_permissions", code)
        for word in ("branches/", "protection", "--force", "git push"):
            self.assertNotIn(word, code)


def mutations():
    """One defect at a time in a copy of the script: (name, old, new). The self-test requires the tests to fail for each."""
    return [
        ("the script changes without --yes", 'if [ "${MODE}" != status ] && [ "${YES}" != 1 ]; then die', 'if false; then die'),
        ("the script sets a field it must not", '-F "can_approve_pull_request_reviews=$1" >/dev/null', '-F "can_approve_pull_request_reviews=$1" -F default_workflow_permissions=write >/dev/null'),
        ("the script sets the setting again when it is as wanted", 'if [ "${NOW}" != "${WANT}" ]; then', 'if true; then'),
        ("the script does not read the state after the change", '    AFTER="$(read_state || echo unknown)"\n', '    AFTER="${WANT}"\n'),
        ("the script leaves the setting on when it cannot confirm it", 'if [ "${WANT}" = true ]; then put false || echo "WARNING: the setting of ${REPO} may be ON: switch it off with --off --yes" >&2; fi\n      die 1 "the change', 'die 1 "the change'),
        ("the script accepts a repository that is not OWNER/NAME", '[[ "${REPO}" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]] || die 2 "--repo must be OWNER/NAME"', 'true'),
        ("the script ignores a failed read", 'NOW="$(read_state)" || die 1 "the setting of ${REPO} could not be read"', 'NOW="$(read_state)" || NOW=false'),
        ("the script does not name the repository", 'json="$(gh api "repos/${REPO}/actions/permissions/workflow")"', 'json="$(gh api "repos/{owner}/{repo}/actions/permissions/workflow")"'),
        ("the script accepts two modes", '      [ -z "${MODE}" ] || die 2 "choose one of --status, --on and --off"\n', ''),
        ("the file of --out holds something else", 'printf \'%s\\n\' "${LINE}" >"${OUT}"', ': >"${OUT}"'),
        ("a status changes the setting", 'if [ "${MODE}" != status ]; then\n  WANT=false', 'if true; then\n  WANT=false'),
    ]


def self_test():
    failures = 0
    for name, old, new in mutations():
        d = tempfile.mkdtemp()
        try:
            text = read(SCRIPT)
            if old not in text:
                print(f"FAIL self-test: cannot apply the defect '{name}' (pattern not found)")
                failures += 1
                continue
            copy = os.path.join(d, "workflow-prs.sh")
            with open(copy, "w") as f:
                f.write(text.replace(old, new, 1))
            r = subprocess.run([sys.executable, os.path.abspath(__file__)], capture_output=True, text=True, env=dict(os.environ, WORKFLOW_PRS_SCRIPT=copy), timeout=600)
            if r.returncode == 0:
                print(f"FAIL self-test: the tests did not catch '{name}'")
                failures += 1
            else:
                print(f"ok   self-test: '{name}' is caught")
        finally:
            shutil.rmtree(d)
    print(f"workflow-prs self-test: {'all defects caught' if not failures else str(failures) + ' not caught'}")
    return 1 if failures else 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    unittest.main()
