#!/usr/bin/env python3
"""The defects register of the gate (spec 013f): every finding of both baselines once, with what became of it.

  defects_check.py [--push DIR]   exit 1 and say why when the register is incomplete or claims what is not there

The findings L- are those of the baseline of this repository, P-01 to P-26 those of the push repository. An evidence path that starts with `push:` is one of the push repository; it is
looked at only when that repository is here (--push, PUSH_REPO, or next to this checkout).
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
REGISTER = "specs/013-validation-matrix-and-parity/defects.md"
BASELINE = "specs/000-sdd-bootstrap/baseline.md"
P_IDS = [f"P-{n:02d}" for n in range(1, 27)]
STATUSES = ("closed", "accepted", "carried")


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def baseline_ids(root):
    return re.findall(r"^\| ([LP]-\d\d) \|", read(root, BASELINE), re.M)


def rows(text):
    """[(id, status, why, evidence, threat or target)] of the register."""
    found = []
    for line in text.splitlines():
        if re.match(r"\| [LP]-\d\d \|", line):
            cells = [c.strip() for c in line.strip()[1:-1].split("|")]
            found.append(tuple(cells + [""] * (5 - len(cells)))[:5])
    return found


def evidence_paths(cell):
    return re.findall(r"`([^`]+)`", cell)


def problems(root=REPO, push=None):
    wanted = baseline_ids(root) + P_IDS
    found = rows(read(root, REGISTER))
    ids = [r[0] for r in found]
    bad = [f"{i}: not in the register" for i in wanted if i not in ids]
    bad += [f"{i}: {ids.count(i)} rows" for i in sorted(set(ids)) if ids.count(i) > 1]
    bad += [f"{i}: not a finding of the baselines" for i in sorted(set(ids) - set(wanted))]
    if push:
        bad += [f"{i}: in the baseline of the push repository, not among the findings the register expects" for i in baseline_ids(push) if i not in P_IDS]
    for i, status, why, evidence, target in found:
        if status not in STATUSES:
            bad.append(f"{i}: the status is not one of {', '.join(STATUSES)}")
        if not why:
            bad.append(f"{i}: no reason")
        paths = evidence_paths(evidence)
        if status == "closed" and not paths:
            bad.append(f"{i}: closed without evidence")
        for p in paths:
            base, rel = (push, p[5:]) if p.startswith("push:") else (root, p)
            if base and not os.path.exists(os.path.join(base, rel)):
                bad.append(f"{i}: the evidence {p} is not there")
        if status == "accepted" and not target:
            bad.append(f"{i}: accepted without a threat to the thesis")
        if status == "carried" and not re.search(r"#\d+|spec \d{3}", target):
            bad.append(f"{i}: carried without a spec or an issue")
    return bad


def find_push(root):
    cand = os.environ.get("PUSH_REPO") or os.path.abspath(os.path.join(root, "..", "..", "push-based", "infrastructure-repo"))
    return cand if os.path.isfile(os.path.join(cand, BASELINE)) else None


def main(argv, root=REPO):
    push = argv[argv.index("--push") + 1] if "--push" in argv else find_push(root)
    bad = problems(root, push)
    if bad:
        print("\n".join(bad), file=sys.stderr)
        return 1
    found = rows(read(root, REGISTER))
    counts = ", ".join(f"{sum(r[1] == s for r in found)} {s}" for s in STATUSES)
    unchecked = 0 if push else sum(p.startswith("push:") for r in found for p in evidence_paths(r[3]))
    print(f"{len(found)} findings: {counts}" + (f"; {unchecked} paths of the push repository were not checked (it is not here)" if unchecked else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
