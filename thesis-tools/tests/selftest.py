"""The proof that a test file fails when the code is defective: each defect is one replacement in a copy of the code, and the tests have to fail for it."""
import concurrent.futures
import glob
import os
import shutil
import subprocess
import sys
import tempfile

BROKEN = ("NameError", "ImportError", "ModuleNotFoundError", "SyntaxError")


def _run(test_file, directory):
    env = dict(os.environ, THESIS_TOOLS_DIR=directory, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, os.path.abspath(test_file), "-f"], capture_output=True, text=True, env=env, timeout=600)


def _copy(code, modules):
    d = tempfile.mkdtemp()
    for m in modules:
        shutil.copy(os.path.join(code, m + ".py"), d)
    for script in glob.glob(os.path.join(code, "*.ps1")):
        shutil.copy(script, d)
    return d


def _try(test_file, code, modules, case):
    module, name, old, new = case
    d = _copy(code, modules)
    try:
        path = os.path.join(d, module + ".py")
        with open(path) as f:
            text = f.read()
        if text.count(old) != 1:
            return f"FAIL self-test: cannot apply the defect '{name}' (pattern found {text.count(old)} times)", False
        with open(path, "w") as f:
            f.write(text.replace(old, new))
        r = _run(test_file, d)
        if r.returncode == 0:
            return f"FAIL self-test: the tests did not catch '{name}'", False
        if any(x in r.stderr for x in BROKEN):
            return f"FAIL self-test: the defect '{name}' breaks the code instead of failing a test", False
        return f"ok   self-test: '{name}' is caught", True
    finally:
        shutil.rmtree(d)


def self_test(label, test_file, code, modules, defects):
    d = _copy(code, modules)
    try:
        control = _run(test_file, d)
    finally:
        shutil.rmtree(d)
    if control.returncode != 0:
        print("FAIL self-test: the tests fail in an unmodified copy of the code\n" + control.stderr[-1500:])
        return 1
    print("ok   self-test: an unmodified copy passes")
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(4, os.cpu_count() or 1))) as pool:
        outcomes = list(pool.map(lambda c: _try(test_file, code, modules, c), defects))
    for line, _ in outcomes:
        print(line)
    missed = sum(not ok for _, ok in outcomes)
    print(f"{label} self-test: {len(outcomes)} defects, " + ("all caught" if not missed else f"{missed} not caught"))
    return 1 if missed else 0
