#!/usr/bin/env python3
"""Stub test of scripts/promote/open-pr.sh (spec 007): the script runs for real against a LOCAL bare repository as `origin`, a fake registry and a fake `gh`
that logs every call. No network, no GitHub, no cluster; what it proves: the branch and the commit (only the target overlay), the order of the calls (labels
before the branch, then the pull request with its labels), nothing left behind when a step fails, and every pre-flight refusal.

usage: promotion_stub_test.py [--self-test]   (--self-test mutates a copy of the script one way at a time and requires the tests to fail for each)
"""
import http.server
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE if os.path.basename(HERE) != "tests" else os.path.dirname(HERE))
SCRIPTS = os.path.join(REPO, "scripts", "promote")
OPEN_PR = os.environ.get("OPEN_PR_SCRIPT", os.path.join(SCRIPTS, "open-pr.sh"))
ENVS = {"dev": "sha-1111111", "qa": "sha-2222222", "prod": "sha-2222222"}
KUSTOMIZATION = "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nnamespace: app1-{env}\nimages:\n- name: ghcr.io/triplom/app1\n  newTag: {tag}\n"
FAKE_GH = r'''#!/usr/bin/env bash
echo "$*" >>"${FAKE_GH_LOG}"
case "$1 $2" in
  "label list") cat "${FAKE_GH_LABELS}" ;;
  "label create") if [ "${FAKE_GH_FAIL:-}" = label-create ]; then echo "label refused" >&2; exit 1; fi; echo "$3" >>"${FAKE_GH_LABELS}" ;;
  "pr create")
    if [ "${FAKE_GH_FAIL:-}" = pr-create ]; then echo "GraphQL: Resource not accessible by integration" >&2; exit 1; fi
    while [ $# -gt 0 ]; do if [ "$1" = --body-file ]; then cp "$2" "${FAKE_GH_LOG}.body"; fi; shift; done
    echo "https://github.com/o/r/pull/7" ;;
  "api -X") git --git-dir "${FAKE_ORIGIN}" update-ref -d "refs/heads/${4#*git/refs/heads/}" ;;
  *) echo "unexpected gh call: $*" >&2; exit 99 ;;
esac
'''


class Registry(http.server.BaseHTTPRequestHandler):
    missing = set()  # tags the fake registry does not have
    heads = 0  # requests answered so far
    fail_from = None  # from this request on every tag is missing (a registry that changes its mind between the dry run and the real run)

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = b'{"token": "t"}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):
        Registry.heads += 1
        gone = self.path.rsplit("/", 1)[-1] in Registry.missing or (Registry.fail_from is not None and Registry.heads >= Registry.fail_from)
        self.send_response(404 if gone else 200)
        self.end_headers()


def read_text(path):
    with open(path) as f:
        return f.read()


def write_text(path, text):
    with open(path, "w") as f:
        f.write(text)


def git(cwd, *args, check=True):
    p = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main", *args], cwd=cwd, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise RuntimeError(f"git {args}: {p.stderr}")
    return p.stdout.strip()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.HTTPServer(("127.0.0.1", 0), Registry)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.origin, self.clone, self.bin = (os.path.join(t, d) for d in ("origin.git", "clone", "bin"))
        self.log, self.labels = os.path.join(t, "gh.log"), os.path.join(t, "labels.txt")
        for p in (self.log, self.labels):
            write_text(p, "")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "gh"), "w") as f:
            f.write(FAKE_GH)
        os.chmod(os.path.join(self.bin, "gh"), 0o755)
        # the script under test sits next to promote.py in a scripts/promote directory of its own (the copy can be a mutant)
        self.scripts = os.path.join(t, "tool", "scripts", "promote")
        os.makedirs(self.scripts)
        shutil.copy(os.path.join(SCRIPTS, "promote.py"), self.scripts)
        shutil.copy(OPEN_PR, os.path.join(self.scripts, "open-pr.sh"))
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        os.makedirs(self.clone)
        git(self.clone, "init", "-q", "-b", "main")
        for env, tag in ENVS.items():
            d = os.path.join(self.clone, "apps", "app1", "overlays", env)
            os.makedirs(d)
            with open(os.path.join(d, "kustomization.yaml"), "w") as f:
                f.write(KUSTOMIZATION.format(env=env, tag=tag))
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-q", "-m", "base")
        git(self.clone, "remote", "add", "origin", self.origin)
        git(self.clone, "push", "-q", "origin", "main")
        self.head = git(self.clone, "rev-parse", "HEAD")

    def tearDown(self):
        Registry.missing.clear()
        Registry.heads, Registry.fail_from = 0, None
        self.tmp.cleanup()

    def run_script(self, *args, fail=None, env=None):
        e = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], GH_TOKEN="x", HOME=self.tmp.name, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
                 FAKE_GH_LOG=self.log, FAKE_GH_LABELS=self.labels, FAKE_ORIGIN=self.origin, GITHUB_RUN_ID="123", PROMOTE_REGISTRY_URL=f"http://127.0.0.1:{self.srv.server_port}")
        if fail:
            e["FAKE_GH_FAIL"] = fail
        e.update(env or {})
        p = subprocess.run(["bash", os.path.join(self.scripts, "open-pr.sh"), *args], cwd=self.clone, capture_output=True, text=True, env=e)
        return p.returncode, p.stdout, p.stderr

    def gh_calls(self):
        return read_text(self.log).splitlines()

    def branches(self):
        return git(self.origin, "for-each-ref", "--format=%(refname:short)", "refs/heads/").split()

    def promote_qa(self, **kw):
        return self.run_script("--from", "dev", "--to", "qa", "--applications", "all", **kw)


class Success(Base):
    def test_a_branch_with_only_the_target_overlay_and_a_labelled_pull_request(self):
        rc, out, err = self.promote_qa()
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.branches(), ["main", "promote/qa-all-123"])
        self.assertEqual(git(self.origin, "rev-parse", "main"), self.head, "the base branch must not move")
        files = git(self.origin, "diff", "--name-only", "main", "promote/qa-all-123").split()
        self.assertEqual(files, ["apps/app1/overlays/qa/kustomization.yaml"])
        diff = git(self.origin, "diff", "-U0", "main", "promote/qa-all-123")
        self.assertIn("-  newTag: sha-2222222", diff)
        self.assertIn("+  newTag: sha-1111111", diff)
        self.assertNotIn("[skip ci]", git(self.origin, "log", "-1", "--format=%B", "promote/qa-all-123"))
        self.assertIn("RESULT opened https://github.com/o/r/pull/7", out)
        self.assertEqual(git(self.clone, "symbolic-ref", "--short", "HEAD"), "main", "the checkout is back on its branch")
        self.assertEqual(git(self.clone, "rev-parse", "HEAD"), self.head)

    def test_the_labels_are_created_before_the_pull_request_and_attached_to_it(self):
        self.promote_qa()
        calls = self.gh_calls()
        creates = [i for i, c in enumerate(calls) if c.startswith("label create")]
        pr = [i for i, c in enumerate(calls) if c.startswith("pr create")]
        self.assertEqual([calls[i].split()[2] for i in creates], ["promotion", "env:qa"])
        self.assertEqual(len(pr), 1)
        self.assertLess(max(creates), pr[0])
        for w in ("--base main", "--head promote/qa-all-123", "--label promotion", "--label env:qa"):
            self.assertIn(w, calls[pr[0]])

    def test_existing_labels_are_not_created_again(self):
        write_text(self.labels, "promotion\nenv:qa\nbug\n")
        self.promote_qa()
        self.assertEqual([c for c in self.gh_calls() if c.startswith("label create")], [])

    def test_qa_and_prod_with_the_same_tag_have_nothing_to_promote(self):
        rc, out, err = self.run_script("--from", "qa", "--to", "prod", "--applications", "app1")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("nothing to promote", out)
        self.assertEqual(self.gh_calls(), [])

    def test_the_body_of_a_production_pull_request_states_the_review_rule(self):
        p = os.path.join(self.clone, "apps", "app1", "overlays", "qa", "kustomization.yaml")
        write_text(p, KUSTOMIZATION.format(env="qa", tag="sha-1111111"))
        git(self.clone, "commit", "-q", "-am", "qa ahead")
        git(self.clone, "push", "-q", "origin", "main")
        rc, out, err = self.run_script("--from", "qa", "--to", "prod", "--applications", "app1")
        self.assertEqual(rc, 0, out + err)
        body = read_text(self.log + ".body")
        self.assertIn("CODEOWNERS", body)
        self.assertIn("cannot be merged without the owner's approval", body)

    def test_nothing_to_promote_creates_nothing(self):
        p = os.path.join(self.clone, "apps", "app1", "overlays", "qa", "kustomization.yaml")
        write_text(p, KUSTOMIZATION.format(env="qa", tag="sha-1111111"))
        git(self.clone, "commit", "-q", "-am", "qa equals dev")
        git(self.clone, "push", "-q", "origin", "main")
        rc, out, _ = self.promote_qa()
        self.assertEqual(rc, 0)
        self.assertIn("nothing to promote", out)
        self.assertEqual(self.branches(), ["main"])
        self.assertEqual(self.gh_calls(), [], "no label and no pull request when there is nothing to promote")


class Failures(Base):
    def test_a_refused_pull_request_removes_the_pushed_branch(self):
        rc, out, err = self.promote_qa(fail="pr-create")
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(self.branches(), ["main"], "nothing is left behind")
        self.assertIn("promote/qa-all-123", err)
        self.assertIn("removed again", err)

    def test_a_label_that_cannot_be_created_stops_before_any_branch(self):
        rc, out, err = self.promote_qa(fail="label-create")
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(self.branches(), ["main"])
        self.assertFalse([c for c in self.gh_calls() if c.startswith("pr create")])


class Refusals(Base):
    def refuse(self, *args, word, env=None):
        rc, out, err = self.run_script(*args, env=env)
        self.assertEqual(rc, 2, out + err)
        self.assertIn(word, out + err)
        self.assertEqual(self.branches(), ["main"])
        self.assertEqual(self.gh_calls(), [])

    def test_a_dirty_checkout(self):
        with open(os.path.join(self.clone, "apps", "app1", "overlays", "dev", "kustomization.yaml"), "a") as f:
            f.write("# dirty\n")
        self.refuse("--from", "dev", "--to", "qa", "--applications", "all", word="not clean")

    def test_a_checkout_that_is_not_the_tip_of_the_base(self):
        other = os.path.join(self.tmp.name, "other")
        subprocess.run(["git", "clone", "-q", self.origin, other], check=True)
        write_text(os.path.join(other, "x.txt"), "x")
        git(other, "add", "x.txt")
        git(other, "commit", "-q", "-m", "ahead")
        git(other, "push", "-q", "origin", "main")
        self.refuse("--from", "dev", "--to", "qa", "--applications", "all", word="not the tip")

    def test_a_base_branch_that_does_not_exist(self):
        self.refuse("--from", "dev", "--to", "qa", "--applications", "all", "--base", "nope", word="does not exist")

    def test_a_mutable_source_tag(self):
        p = os.path.join(self.clone, "apps", "app1", "overlays", "dev", "kustomization.yaml")
        write_text(p, KUSTOMIZATION.format(env="dev", tag="latest"))
        git(self.clone, "commit", "-q", "-am", "mutable")
        git(self.clone, "push", "-q", "origin", "main")
        self.refuse("--from", "dev", "--to", "qa", "--applications", "all", word="latest")

    def test_a_promotion_branch_that_exists_already(self):
        git(self.clone, "push", "-q", "origin", "main:refs/heads/promote/qa-all-123")
        rc, out, err = self.promote_qa()
        self.assertEqual(rc, 2, out + err)
        self.assertIn("exists already", err)
        self.assertEqual(self.gh_calls(), [])

    def test_a_tag_that_is_not_in_the_registry_creates_nothing(self):
        Registry.missing.add("sha-1111111")
        rc, out, err = self.promote_qa()
        self.assertEqual(rc, 1, out + err)
        self.assertIn("does not exist in the registry", err)
        self.assertEqual(self.branches(), ["main"])
        self.assertEqual(self.gh_calls(), [], "not even a label is created before the tags are checked")
        self.assertEqual(git(self.clone, "branch", "--format=%(refname:short)").split(), ["main"], "no local branch is left behind either")

    def test_a_failure_after_the_branch_was_created_leaves_no_local_branch(self):
        Registry.fail_from = 2  # the dry run passes, the real run does not
        rc, out, err = self.promote_qa()
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(self.branches(), ["main"])
        self.assertEqual(git(self.clone, "branch", "--format=%(refname:short)").split(), ["main"])
        self.assertEqual(git(self.clone, "symbolic-ref", "--short", "HEAD"), "main", "the checkout is back on its branch")
        self.assertFalse([c for c in self.gh_calls() if c.startswith("pr create")])

    def test_no_token(self):
        rc, _, err = self.run_script("--from", "dev", "--to", "qa", "--applications", "all", env={"GH_TOKEN": ""})
        self.assertEqual(rc, 2)
        self.assertIn("GH_TOKEN", err)


MUTATIONS = (
    ("the pushed branch stays when the pull request is refused", 'if ! gh api -X DELETE "repos/{owner}/{repo}/git/refs/heads/${BRANCH}" >/dev/null 2>&1; then', "if false; then"),
    ("the pull request is created without its labels", '--label promotion --label "env:${DST}")"; then', ')"; then'),
    ("a dirty checkout is accepted", '[ -z "$(git status --porcelain --untracked-files=no)" ] ||', "true ||"),
    ("a checkout behind the base is accepted", '[ "${LOCAL}" = "${REMOTE}" ] ||', "true ||"),
    ("an existing promotion branch is accepted", '[ -z "$(git ls-remote --heads origin "refs/heads/${BRANCH}")" ] ||', "true ||"),
    ("the labels are not created", 'gh label create "${label}"', 'gh label list "${label}"'),
    ("the tags are not checked before anything is created", "--verify-registry --dry-run)", "--dry-run)"),
    ("a local branch is left behind when the promotion fails", 'git branch -q -D "${BRANCH}"; ', ""),
)


def self_test():
    failed = 0
    with open(OPEN_PR, encoding="utf-8") as f:
        original = f.read()
    for name, old, new in MUTATIONS:
        if original.count(old) < 1:
            print(f"FAIL self-test: cannot apply the mutation '{name}' (pattern not found)")
            failed = 1
            continue
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "open-pr.sh")
            with open(p, "w", encoding="utf-8") as f:
                f.write(original.replace(old, new))
            r = subprocess.run([sys.executable, __file__], capture_output=True, text=True, env=dict(os.environ, OPEN_PR_SCRIPT=p))
        if r.returncode == 0:
            print(f"FAIL self-test: the tests did not catch '{name}'")
            failed = 1
        else:
            print(f"ok   self-test: '{name}' is caught")
    return failed


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    unittest.main(verbosity=2)
