#!/usr/bin/env python3
"""Tests of appendix_check.py (spec 012h) on made-up repositories: a file that no appendix names, a link that leads nowhere and a link to another
revision are found, and a file that both repositories have alike counts once.

usage: appendix_check_test.py [--self-test]
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.environ.get("THESIS_TOOLS_DIR", os.path.dirname(HERE))
sys.path[:0] = [CODE, HERE]

import appendix_check as C  # noqa: E402

MODULES = ("appendix_check",)
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.invalid",
       "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.invalid"}


def link(repo, path, kind="blob", revision="v1"):
    return f"[x](https://github.com/me/{repo}/{kind}/{revision}/{path})"


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.text = os.path.join(self.dir, "text")
        os.makedirs(self.text)
        self.repos = []

    def tearDown(self):
        self.tmp.cleanup()

    def repository(self, name, files):
        root = os.path.join(self.dir, name)
        for path, content in files.items():
            os.makedirs(os.path.dirname(os.path.join(root, path)), exist_ok=True)
            with open(os.path.join(root, path), "w") as f:
                f.write(content)
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "files"], ["tag", "-a", "v1", "-m", "v1"]):
            subprocess.run(["git", "-C", root, *args], env=ENV, check=True, capture_output=True)
        self.repos.append(f"{name}={root}=me/{name}")

    def run_check(self, *lines):
        with open(os.path.join(self.text, "appendix-a.md"), "w") as f:
            f.write("# Appendix A\n\n" + "\n\n".join(lines) + "\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = C.main(["--text", self.text, "--tag", "v1", *[x for r in self.repos for x in ("--repo", r)]])
        return code, out.getvalue()

    def test_a_file_that_nothing_names_is_reported(self):
        self.repository("one", {"run.sh": "a\n", "apps/x.yaml": "b\n", "Makefile": "c\n"})
        code, out = self.run_check(link("one", "run.sh"), "::source one@v1:apps/x.yaml")
        self.assertEqual(code, 1)
        self.assertIn("NOT NAMED one:Makefile", out)
        self.assertNotIn("run.sh", out)
        self.assertNotIn("x.yaml", out)

    def test_everything_named_passes(self):
        self.repository("one", {"run.sh": "a\n"})
        self.assertEqual(self.run_check(link("one", "run.sh"))[0], 0)

    def test_a_link_that_leads_nowhere_is_reported(self):
        self.repository("one", {"run.sh": "a\n", "d/e.md": "x\n"})
        code, out = self.run_check(link("one", "run.sh"), link("one", "gone.sh"), link("one", "d", "tree"), link("one", "none", "tree"))
        self.assertEqual(code, 1)
        self.assertIn("NOWHERE one:gone.sh", out)
        self.assertIn("NOWHERE one:none", out)
        self.assertNotIn("NOWHERE one:d\n", out)

    def test_a_link_to_the_root_of_a_repository_at_the_tag_is_fine(self):
        self.repository("one", {"run.sh": "a\n"})
        code, out = self.run_check(link("one", "run.sh"), "[repository](https://github.com/me/one/tree/v1)")
        self.assertEqual(code, 0, out)

    def test_a_link_to_another_revision_or_repository_is_reported(self):
        self.repository("one", {"run.sh": "a\n"})
        code, out = self.run_check(link("one", "run.sh"), link("one", "run.sh", revision="main"), link("two", "run.sh"))
        self.assertEqual(code, 1)
        self.assertIn("NOT THE TAG https://github.com/me/one/blob/main/run.sh", out)
        self.assertIn("NOT THE TAG https://github.com/me/two/blob/v1/run.sh", out)

    def test_a_file_that_both_have_alike_counts_once(self):
        self.repository("one", {"same.sh": "a\n", "other.sh": "b\n"})
        self.repository("two", {"same.sh": "a\n", "other.sh": "c\n"})
        code, out = self.run_check(link("two", "same.sh"), link("one", "other.sh"))
        self.assertEqual(code, 1)
        self.assertIn("NOT NAMED two:other.sh", out)
        self.assertNotIn("same.sh", out)

    def test_a_directory_link_names_no_file(self):
        self.repository("one", {"d/run.sh": "a\n"})
        code, out = self.run_check(link("one", "d", "tree"))
        self.assertEqual(code, 1)
        self.assertIn("NOT NAMED one:d/run.sh", out)

    def test_what_the_appendices_do_not_list_is_not_asked_for(self):
        self.repository("one", {p: "a\n" for p in ("specs/1/x.sh", "docs/y.yaml", "thesis-tools/z.py", "tests/fixtures/bad.sh", "README.md",
                                                  ".github/PULL_REQUEST_TEMPLATE.md", ".yamllint.yaml", "run.sh")})
        self.assertEqual(self.run_check(link("one", "run.sh"))[0], 0)

    def test_no_appendix_is_refused(self):
        self.repository("one", {"run.sh": "a\n"})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(C.main(["--text", self.text, "--tag", "v1", "--repo", self.repos[0]]), 1)
        self.assertIn("no appendix", out.getvalue())


DEFECTS = (
    ("appendix_check", "nothing is asked for", "missing.append(", "missing.count("),
    ("appendix_check", "a listing does not name its file", "named.add((name, path))  # listed", "pass"),
    ("appendix_check", "a link does not name its file", "named.add((name, path))  # linked", "pass"),
    ("appendix_check", "a link may lead nowhere", "if path and path not in (files[name] if kind == \"blob\" else folders(files[name])):", "if False:"),
    ("appendix_check", "a directory names its files", "elif kind == \"blob\":  # a file", "for path in [p for p in files[name] if p.startswith(path)]:"),
    ("appendix_check", "the root of a repository is refused", 'or kind == "tree" and rest == args.tag', ""),
    ("appendix_check", "any revision will do", "if not found:", "if False:"),
    ("appendix_check", "files alike count twice", "key = (path, files[name][path])", "key = (name, path, files[name][path])"),
    ("appendix_check", "everything is asked for", "if SCOPE.search(path) and not EXCLUDED.search(path):", "if True:"),
    ("appendix_check", "no appendix passes", "if not texts:", "if False:"),
)

if __name__ == "__main__":
    if "--self-test" in sys.argv:
        import selftest
        sys.exit(selftest.self_test("appendix check", __file__, CODE, MODULES, DEFECTS))
    unittest.main()
