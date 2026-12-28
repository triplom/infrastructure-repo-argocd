#!/usr/bin/env python3
"""Checks the appendices against the repositories they list (spec 012h): every script, workflow, manifest and application source that the tag holds is listed
(`::source`) or linked, and every link of theirs to a repository leads to a file or a directory that the tag has.

usage: appendix_check.py --text DIR --tag TAG --repo NAME=DIR=OWNER/REPOSITORY [--repo ...]
A file that the repositories have with the same content counts once, whichever of them is named. Exit 1 when anything is missing or leads nowhere.
"""
import argparse
import glob
import os
import re
import subprocess
import sys

SCOPE = re.compile(r"\.(sh|py|php|ya?ml|tpl|json|conf|template|tmpl|env|tsv)$|(^|/)(Makefile|Dockerfile|CODEOWNERS|requirements\.txt)$")
# specifications, evidence, documents and the tooling of the thesis are not parts of the system; neither are test fixtures and the settings of editors
EXCLUDED = re.compile(r"^(\.specify|\.opencode|slr|specs|thesis-tools|validation|docs)/|(^|/)fixtures/|^\.github/(ISSUE_TEMPLATE|PULL_REQUEST_TEMPLATE)"
                      r"|^\.(pre-commit-config|yamllint)\.ya?ml$")
LINK = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+?)/(blob|tree)/([^\s)\]]+)")
SOURCE = re.compile(r"^::source\s+([\w-]+)@[\w./-]+:(\S+)\s*$", re.M)


def tree(directory, tag):
    """{path: blob} of the files the tag has."""
    listed = subprocess.run(["git", "-C", directory, "ls-tree", "-r", "-z", f"refs/tags/{tag}"], capture_output=True, text=True, check=True).stdout
    return {path: meta.split()[2] for meta, path in (entry.split("\t", 1) for entry in listed.split("\0") if entry)}


def folders(files):
    return {"/".join(path.split("/")[:i]) for path in files for i in range(1, path.count("/") + 1)}


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--text", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--repo", action="append", required=True)
    args = parser.parse_args(argv)
    repos = [r.split("=", 2) for r in args.repo]
    files = {name: tree(directory, args.tag) for name, directory, _ in repos}
    of_slug = {slug: name for name, _, slug in repos}
    texts = []
    for path in sorted(glob.glob(os.path.join(glob.escape(args.text), "appendix-*.md"))):
        with open(path, encoding="utf-8") as f:
            texts.append(f.read())
    if not texts:
        print(f"no appendix-X.md in {args.text}")
        return 1
    named, wrong = set(), []
    for text in texts:
        for name, path in SOURCE.findall(text):
            named.add((name, path))  # listed
        for match in LINK.finditer(text):
            slug, kind, rest = match.groups()
            name = of_slug.get(slug)
            found = name and (rest.startswith(args.tag + "/") or kind == "tree" and rest == args.tag)  # the root of the repository
            if not found:
                wrong.append(f"NOT THE TAG {match.group(0)}")
                continue
            path = rest[len(args.tag) + 1:].rstrip("/")
            if path and path not in (files[name] if kind == "blob" else folders(files[name])):
                wrong.append(f"NOWHERE {name}:{path}")
            elif kind == "blob":  # a file
                named.add((name, path))  # linked
    wanted = {}
    for name, _, _ in repos:
        for path in files[name]:
            if SCOPE.search(path) and not EXCLUDED.search(path):
                key = (path, files[name][path])
                wanted.setdefault(key, []).append(name)
    missing = []
    for (path, _), holders in sorted(wanted.items()):
        if not any((name, path) in named for name in holders):
            missing.append(f"NOT NAMED {holders[0]}:{path}")
    for line in wrong + missing:
        print(line)
    print(f"appendices: {len(wanted)} files at {args.tag} to name, {len(missing)} not named, {len(wrong)} links wrong")
    return 1 if missing or wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
