"""The synthetic applications of the scale scenarios (spec 013d, d2): deterministic copies of `apps/app1`, as pure functions (text in, text out).

A copy is the base and the dev overlay of `app1` with every word `app1` replaced by the new name, except in the image reference `ghcr.io/triplom/app1` (the image is published already: the copies
build nothing). They are generated at scenario time and committed by the stimulus; they never stay in `apps/` (the push apply takes every application directory that has a dev overlay).
"""
import os
import re

PREFIX = "synth-"
SOURCE_DIRS = ("base", os.path.join("overlays", "dev"))  # dev: the synthetic copies are made from the dev overlay of app1
NAME_RE = re.compile(r"^synth-\d{2}$")
WORD = re.compile(r"(?<!ghcr\.io/triplom/)\bapp1\b")
APP_PATH = re.compile(r"^apps/synth-\d{2}/(?:base|overlays/dev)/[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*$")
APPS_LIST = "root-app/values.yaml"


def names(count):
    """The names of the first `count` synthetic applications: synth-01, synth-02, ..."""
    if not isinstance(count, int) or count < 0 or count > 99:
        raise ValueError(f"{count!r} synthetic applications: a number from 0 to 99")
    return [f"{PREFIX}{i:02d}" for i in range(1, count + 1)]


def source_files(app_dir):
    """{path relative to the application: text} of the base and of the dev overlay of the application in `app_dir`."""
    out = {}
    for sub in SOURCE_DIRS:
        top = os.path.join(app_dir, sub)
        for here, _, files in os.walk(top):
            for f in files:
                with open(os.path.join(here, f)) as fh:
                    out[os.path.relpath(os.path.join(here, f), app_dir)] = fh.read()
    return out


def generate(source, name):
    """{path in the repository: text} of the synthetic application `name`, from `source_files`; the same input gives the same bytes."""
    if not NAME_RE.match(name):
        raise ValueError(f"'{name}' is not the name of a synthetic application (synth-NN)")
    return {f"apps/{name}/{rel}": WORD.sub(name, text) for rel, text in sorted(source.items())}


def add_apps(values_text, names):
    """`values.yaml` of the root chart with `names` appended to its list `apps:` (the entries `  - name: X`), nothing else changed: in the pull repository an application is a directory and one entry of this list."""
    bad = [n for n in names if not NAME_RE.match(n)]
    if bad or len(set(names)) != len(names):
        raise ValueError(f"the names must be distinct synthetic names (synth-NN): {names}")
    found = list(re.finditer(r"^apps:[ \t]*\n", values_text, re.M))
    if len(found) != 1:
        raise ValueError(f"the values must hold exactly one top-level list `apps:`, they hold {len(found)}")
    entries = re.compile(r"(?:  - name: ([A-Za-z0-9-]+)\n)+")
    block = entries.match(values_text, found[0].end())
    if not block:
        raise ValueError("the list `apps:` is empty or not written as `  - name: X` lines")
    listed = re.findall(r"  - name: ([A-Za-z0-9-]+)\n", block.group(0))
    again = [n for n in names if n in listed]
    if again:
        raise ValueError(f"already listed: {again}")
    return values_text[:block.end()] + "".join(f"  - name: {n}\n" for n in names) + values_text[block.end():]


def is_synthetic_path(path):
    """The only paths a stimulus of the scale scenarios may touch: a file of a synthetic application, or the list of applications of the root chart."""
    return ".." not in path.split("/") and bool(APP_PATH.match(path) or path == APPS_LIST)
