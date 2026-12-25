#!/usr/bin/env python3
"""The tables and figures of Chapter 6 (spec 011), from the committed data: the final pass (spec 010), the repeated change-detection samples (spec 006), the resource measurements (specs 004 and 008) and the
author's judgements of the hypotheses (validation/hypotheses.json). Nothing is typed by hand (constitution principle VII). There is one run per cell: nothing is averaged or tested across
treatments.

  analysis.py --write   the tables (CSV, and tables.md with captions and sources) and the figures (analysis_figures.py, Pillow) under specs/011-analysis-and-figures/evidence/results/
  analysis.py --check   exit 1 when a committed table differs from what the data gives, or a figure is not there

Times are those of each cell's intervals.csv, which is corrected for the offsets between the clocks; timestamps of different clocks are never subtracted here.
"""
import collections
import csv
import glob
import io
import json
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
sys.path.append(HERE)
import analysis_figures  # noqa: E402
import matrix_tables  # noqa: E402
import plot_scale  # noqa: E402

RESULTS = "specs/011-analysis-and-figures/evidence/results"
DETECT = "specs/006-change-detection-variants/evidence/detect-{}.csv"
FOOTPRINT = "specs/008-platform-and-monitoring/evidence/footprint.csv"
INSTALL = "specs/004-argocd-bootstrap/evidence/resources.csv"
DESIGN = "docs/research-design.md"
HYPOTHESES = "validation/hypotheses.json"
OUTCOMES = ("consistent", "partly", "not consistent")
VARIANTS = ("poll", "webhook")
DELIVERY = ("incremental-change", "rollback")
DRIFTS = ("drift-scale", "drift-edit", "drift-delete")
FAULTS = ("bad-image", "invalid-manifest", "api-outage")

Table = collections.namedtuple("Table", "name title header rows source")

PASS = "`specs/010-final-pass/evidence/real/<scenario>/<treatment>/`"


def seconds(value):
    return f"{value:.1f}"


def yes_no(value):
    return "yes" if value else "no"


def cell_name(cell):
    return f"{cell['scenario']} {cell['treatment']}"


def read_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def read_text(path):
    with open(path, newline="") as f:
        return f.read()


def intervals(cell):
    return plot_scale.read_intervals(os.path.join(cell["dir"], "intervals.csv"))


def need(found, name, cell):
    if name not in found:
        raise ValueError(f"{cell_name(cell)}: no interval {name}")
    return found[name]


def events(cell):
    """The events of a cell, or None for a cell that records none (the bootstrap)."""
    path = os.path.join(cell["dir"], "events.jsonl")
    return plot_scale.read_events(path) if os.path.isfile(path) else None


def actions(cell):
    return str(len(cell["result"]["manual_actions"]))


def load(root):
    """The cells of the final pass in the order of the matrix; refused when the gate of the matrix finds anything wrong or missing."""
    g = matrix_tables.gate(root)
    if g["problems"] or g["missing"]:
        raise ValueError("\n".join(g["problems"] + g["missing"]))
    cells = []
    for s, t in matrix_tables.cells(g["data"]):
        directory, result, _ = g["found"][(s, t)][0]
        cells.append({"scenario": s, "treatment": t, "dir": os.path.join(root, directory), "result": result, "judgement": g["judged"][(s, t)][0]["judgement"]})
    return cells


def outcomes(cells):
    return Table("T1-outcomes", "Outcome of every cell of the matrix: the class the runner measured, and the author's judgement against the expectation written before the runs. One run per cell.",
                 ["Scenario", "Treatment", "Class", "Judgement"], [[c["scenario"], c["treatment"], c["result"]["class"], c["judgement"]] for c in cells], f"{PASS}, `validation/findings.json`")


def deployment(cells):
    rows = []
    for c in cells:
        if c["scenario"] not in DELIVERY:
            continue
        found = intervals(c)
        total, total_pm = need(found, "change_pushed->all_ready", c)
        pickup, _ = need(found, "manifest_committed->change_detected", c)
        desired, desired_pm = need(found, "manifest_committed->all_ready", c)
        rows.append([c["scenario"], c["treatment"], seconds(total), seconds(total_pm), seconds(total - desired), seconds(pickup), seconds(desired - pickup), seconds(desired), seconds(desired_pm)])
    return Table("T2-deployment-time", "Time of a delivered change and its stages. Build and tag: from the commit of the change to the commit of the desired state (the same code in every treatment). "
                 "Pick-up: to the moment the mechanism noticed it. One run per cell.",
                 ["Scenario", "Treatment", "Commit to Ready (s)", "Commit to Ready ± (s)", "Build and tag (s)", "Pick-up (s)", "Detected to Ready (s)", "Desired state to Ready (s)",
                  "Desired state to Ready ± (s)"], rows, f"{PASS}`intervals.csv`")


def samples(root, variant):
    """(the rows of a variant of the repeated detection, the seconds of those that were detected, sorted)."""
    found = read_csv(os.path.join(root, DETECT.format(variant)))
    detected = sorted(float(r["seconds"]) for r in found if r["detected"] == "yes")
    if not detected:
        raise ValueError(f"{variant}: no detected sample in {DETECT.format(variant)}")
    return found, detected


def all_samples(root):
    return {variant: samples(root, variant)[1] for variant in VARIANTS}


def detection(root):
    rows = []
    for variant in VARIANTS:
        found, detected = samples(root, variant)
        quartiles = statistics.quantiles(detected, n=4, method="inclusive")
        rows.append([variant, str(len(found)), str(len(found) - len(detected)), *map(seconds, [detected[0], *quartiles, detected[-1]])])
    return Table("T3-change-detection", "Time from the push of a commit until ArgoCD noticed it, repeated measurement: polling at the default interval and a webhook through the relay.",
                 ["Variant", "Samples", "Not detected", "Minimum (s)", "Q1 (s)", "Median (s)", "Q3 (s)", "Maximum (s)"], rows, f"`{DETECT.format('poll')}`, `{DETECT.format('webhook')}`")


def drift(cells):
    rows = []
    for c in cells:
        if c["scenario"] not in DRIFTS:
            continue
        found = intervals(c)
        noticed, after = found.get("drift_injected->drift_detected"), found.get("manual_action->drift_corrected")
        rows.append([c["scenario"], c["treatment"], seconds(noticed[0]) if noticed else "not noticed", seconds(need(found, "drift_injected->drift_corrected", c)[0]),
                     seconds(after[0]) if after else "-", actions(c), yes_no(c["result"]["service_kept"])])
    return Table("T4-drift", "Drift injected into the cluster: when the mechanism noticed it, when it was corrected, and what a person had to do. A person acted only after the window in which "
                 "the mechanism had corrected nothing. One run per cell.",
                 ["Scenario", "Treatment", "Noticed after (s)", "Corrected after the injection (s)", "Corrected after the person acted (s)", "Manual actions", "Service kept"], rows,
                 f"{PASS}`intervals.csv`, `result.json`")


def first_report(cell, found, rows):
    """(word, seconds after the change was detected) of the first thing the mechanism reported: the success of a sync, or the first signal of a fault. The end of an apply inside a job of the push
    pipeline is not a report: the job reports when it ends."""
    said = []
    for e in rows:
        if e["event"] == "apply_finished" and e.get("detail", {}).get("phase") == "Succeeded":
            said.append((e["ts"], "success"))
        elif e["event"] == "fault_reported":
            said.append((e["ts"], "failure"))
    if not said:
        raise ValueError(f"{cell_name(cell)}: no report of the mechanism in its events")
    word = min(said)[1]
    if word == "success":
        return word, need(found, "change_detected->apply_started", cell)[0] + need(found, "apply_started->apply_finished", cell)[0]
    return word, need(found, "change_detected->fault_reported", cell)[0]


def faults(cells):
    rows = []
    for c in cells:
        if c["scenario"] not in FAULTS:
            continue
        found, happened, r = intervals(c), events(c), c["result"]
        word, after = first_report(c, found, happened)
        failed = any(e["event"] == "fault_reported" for e in happened)
        rows.append([c["scenario"], c["treatment"], word, seconds(after), seconds(need(found, "change_detected->fault_reported", c)[0]) if failed else "-", r["reported"], yes_no(r["reached"]),
                     yes_no(r["unchanged"]), yes_no(r["service_kept"]), actions(c), yes_no(word == "success" and not r["reached"])])
    return Table("T5-faults", "Injected faults: what the mechanism reported first and last, what became of the cluster and what a person had to do. A false success is a first report of success while "
                 "the desired state was not reached. Times are after the change was detected. One run per cell.",
                 ["Scenario", "Treatment", "First report", "First report after (s)", "Failure reported after (s)", "Last report", "Desired state reached", "Objects unchanged", "Service kept",
                  "Manual actions", "False success"], rows, f"{PASS}`events.jsonl`, `intervals.csv`, `result.json`")


def effort(cells):
    rows = []
    for c in cells:
        happened = events(c)
        commits = "-" if happened is None else str(sum(e["event"] == "change_pushed" for e in happened))
        rows.append([c["scenario"], c["treatment"], actions(c), commits, str(c["result"]["files_touched"]), str(c["result"]["lines_changed"])])
    return Table("T6-effort", "Effort of every cell: the manual actions, the commits of the person (the request itself, not counted as an action) and the size of the change. A rollback is one "
                 "commit. For the bootstrap the manual actions are the commands typed.",
                 ["Scenario", "Treatment", "Manual actions", "Commits by the person", "Files changed", "Lines changed"], rows, f"{PASS}`result.json`, `events.jsonl`")


def scale(cells):
    rows = []
    for c in cells:
        m = re.fullmatch(r"scale-(\d+)", c["scenario"])
        if not m:
            continue
        found = intervals(c)
        total, pm = need(found, "manual_action->all_ready", c)
        applying = need(found, "apply_started->apply_finished", c)[0] + need(found, "apply_finished->all_ready", c)[0]
        spread = plot_scale.numbers(events(c))
        rows.append([m.group(1), c["treatment"], seconds(total), seconds(pm), seconds(applying), seconds(spread["apply_spread"][0]), seconds(spread["ready_spread"][0])])
    return Table("T7-scale", "Deployment of 3, 5 and 10 applications. From the request: push includes the jobs that run before its apply; pull starts from the command that creates the root "
                 "application and includes the platform waves. From the start of the apply is the like-with-like part. One run per cell.",
                 ["Applications", "Treatment", "Request to all Ready (s)", "Request to all Ready ± (s)", "Apply start to all Ready (s)", "Spread of apply finished (s)", "Spread of Ready (s)"],
                 sorted(rows, key=lambda r: int(r[0])), f"{PASS}`intervals.csv`, `events.jsonl`")


def overhead_loaded(root):
    per = collections.OrderedDict()
    for r in read_csv(os.path.join(root, FOOTPRINT)):
        if r["pod"].startswith("argocd/"):
            row = per.setdefault(r["environment"], [0, 0, 0])
            row[0] += 1
            row[1] += int(r["cpu_millicores"])
            row[2] += int(r["memory_mib"])
    return Table("T8a-argocd-loaded", "ArgoCD in each cluster with the platform and the applications deployed (`kubectl top`). The push runner was not measured.",
                 ["Cluster", "ArgoCD pods", "CPU (millicores)", "Memory (MiB)"], [[env, *map(str, v)] for env, v in per.items()], f"`{FOOTPRINT}`")


def overhead_install(root):
    per = collections.OrderedDict()
    for r in read_csv(os.path.join(root, INSTALL)):
        row = per.setdefault(r["environment"], {"before": [0, 0.0], "after": [0, 0.0]})[r["sample"]]
        row[0] += int(r["mem_mib"])
        row[1] += float(r["cpu_percent"])
    rows = [[env, str(v["before"][0]), str(v["after"][0]), str(v["after"][0] - v["before"][0]), seconds(v["before"][1]), seconds(v["after"][1])] for env, v in per.items()]
    return Table("T8b-argocd-install", "Node containers of each cluster before and after ArgoCD was installed (`docker stats`, sum of the nodes). The difference is ArgoCD and the images it pulled.",
                 ["Cluster", "Memory before (MiB)", "Memory after (MiB)", "Difference (MiB)", "CPU before (%)", "CPU after (%)"], rows, f"`{INSTALL}`")


def records(table):
    return [dict(zip(table.header, row)) for row in table.rows]


def unique(values):
    return list(dict.fromkeys(values))


def per_treatment(rows, column):
    """'push a, b s; pull-polling c, d s': the values of `column` of each treatment, in the order of the rows."""
    return "; ".join(f"{t} {', '.join(r[column] for r in rows if r['Treatment'] == t)} s" for t in unique(r["Treatment"] for r in rows))


def span(values):
    values = sorted(set(values), key=float)
    return values[0] if len(values) == 1 else f"{values[0]} to {values[-1]}"


def observed_speed(t):
    rows = records(t["T2-deployment-time"])
    medians = ", ".join(f"{r['Variant']} {r['Median (s)']} s" for r in records(t["T3-change-detection"]))
    return (f"Desired state to Ready ({', '.join(unique(r['Scenario'] for r in rows))}): {per_treatment(rows, 'Desired state to Ready (s)')}. "
            f"Commit to Ready: {per_treatment(rows, 'Commit to Ready (s)')}. Change detection repeated, median: {medians}.")


def observed_reliability(t):
    rows = records(t["T5-faults"])
    by = {name: [r for r in rows if r["Treatment"] == name] for name in unique(r["Treatment"] for r in rows)}
    first = ", ".join(f"{n} {sum(r['False success'] == 'yes' for r in v)} of {len(v)}" for n, v in by.items())
    last = ", ".join(f"{n} {sum(r['Last report'] == 'success' and r['Desired state reached'] == 'no' for r in v)}" for n, v in by.items())
    alone = ", ".join(f"{n} {sum(r['Manual actions'] == '0' for r in v)} of {len(v)}" for n, v in by.items())
    return f"False successes in the fault scenarios: {first}; by the last report: {last}. Faults that needed no manual action: {alone}."


def observed_drift(t):
    rows = records(t["T4-drift"])
    corrected = []
    for name in unique(r["Treatment"] for r in rows):
        mine = [r for r in rows if r["Treatment"] == name]
        alone = all(r["Manual actions"] == "0" for r in mine)
        column = "Corrected after the injection (s)" if alone else "Corrected after the person acted (s)"
        corrected.append(f"{name} {', '.join(r[column] for r in mine)} s " + ("after the injection, without a person" if alone else "after a person acted"))
    done = {(r["Scenario"], r["Treatment"]): int(r["Manual actions"]) for r in records(t["T6-effort"])}
    groups = {"fewer": [], "the same": [], "more": []}
    for scenario in unique(s for s, _ in done):
        if (scenario, "push") in done and (scenario, "pull-polling") in done:
            push, pull = done[(scenario, "push")], done[(scenario, "pull-polling")]
            groups["fewer" if pull < push else "more" if pull > push else "the same"].append(scenario)
    compared = "; ".join(f"{word} in {', '.join(found) or 'none'}" for word, found in groups.items())
    return (f"Drift corrected ({', '.join(unique(r['Scenario'] for r in rows))}): {'; '.join(corrected)}. "
            f"Manual actions of pull-polling against push, scenarios run with both: {compared}.")


def observed_scale(t):
    rows, loaded = records(t["T7-scale"]), records(t["T8a-argocd-loaded"])
    return (f"Request to all Ready with {', '.join(unique(r['Applications'] for r in rows))} applications: {per_treatment(rows, 'Request to all Ready (s)')}. "
            f"From the start of the apply: {per_treatment(rows, 'Apply start to all Ready (s)')}. ArgoCD under load, per cluster: {span(r['ArgoCD pods'] for r in loaded)} pods, "
            f"{span(r['CPU (millicores)'] for r in loaded)} millicores, {span(r['Memory (MiB)'] for r in loaded)} MiB; the push runner was not measured.")


def observed(t):
    return {"RQ1_H1": observed_speed(t), "RQ1_H2": observed_reliability(t), "RQ2_H1": observed_drift(t), "RQ2_H2": observed_scale(t)}


def hypotheses(t, design, judged):
    claims = re.findall(r"^- (RQ\d_H\d) \(([^)]*)\):", design, re.M)
    for j in judged:
        if j.get("hypothesis") not in [i for i, _ in claims]:
            raise ValueError(f"{j.get('hypothesis')}: not a hypothesis of {DESIGN}")
    seen, rows = observed(t), []
    for i, label in claims:
        mine = [j for j in judged if j["hypothesis"] == i]
        if len(mine) != 1:
            raise ValueError(f"{i}: {len(mine)} judgements in {HYPOTHESES}")
        if mine[0].get("outcome") not in OUTCOMES:
            raise ValueError(f"{i}: the outcome is not one of {', '.join(OUTCOMES)}")
        if not str(mine[0].get("reason", "")).strip():
            raise ValueError(f"{i}: no reason")
        rows.append([f"{i} ({label})", seen[i], mine[0]["outcome"], mine[0]["reason"]])
    return Table("T9-hypotheses", "The hypotheses of the research design beside what was observed. The outcome and the reason are the author's; consistent or not with one run, never accepted or "
                 "rejected by a test.", ["Hypothesis", "Observed", "Outcome", "Reason (author)"], rows, f"tables above, `{DESIGN}`, `{HYPOTHESES}`")


def tables(root):
    cells = load(root)
    made = [outcomes(cells), deployment(cells), detection(root), drift(cells), faults(cells), effort(cells), scale(cells), overhead_loaded(root), overhead_install(root)]
    judged = json.loads(read_text(os.path.join(root, HYPOTHESES)))["judgements"]
    return made + [hypotheses({t.name: t for t in made}, read_text(os.path.join(root, DESIGN)), judged)]


def csv_text(table):
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(table.header)
    writer.writerows(table.rows)
    return out.getvalue()


def markdown(made):
    lines = ["# Tables of Chapter 6 (spec 011)", "", "Generated by `experiments/analysis.py --write` from the committed data. Do not edit by hand.", ""]
    for n, t in enumerate(made, 1):
        lines += [f"**Table {n}.** {t.title}", "", *matrix_tables.markdown_table(t.header, t.rows), "", f"Source: {t.source}.", ""]
    return "\n".join(lines)


def texts(made):
    """{file name: content} of every table file."""
    return {**{t.name + ".csv": csv_text(t) for t in made}, "tables.md": markdown(made)}


def figure_path(out, name):
    return os.path.join(out, "figures", name + ".png")


def problems(root):
    want, out = texts(tables(root)), os.path.join(root, RESULTS)
    have = {os.path.basename(p) for pattern in ("*.csv", "*.md") for p in glob.glob(os.path.join(out, pattern))}
    bad = [f"{n} is missing" for n in sorted(set(want) - have)]
    bad += [f"{n} is not generated" for n in sorted(have - set(want))]
    bad += [f"{n} differs from what the data gives" for n in sorted(set(want) & have) if read_text(os.path.join(out, n)) != want[n]]
    return bad + [f"figures/{n}.png is missing" for n in analysis_figures.NAMES if not os.path.isfile(figure_path(out, n))]


def write(root):
    out = os.path.join(root, RESULTS)
    made = tables(root)
    figures = analysis_figures.figures({t.name: t for t in made}, all_samples(root))
    os.makedirs(os.path.join(out, "figures"), exist_ok=True)
    for name, text in texts(made).items():
        with open(os.path.join(out, name), "w", newline="") as f:
            f.write(text)
    for name, figure in figures.items():
        analysis_figures.render(figure, figure_path(out, name))


def main(argv, root=REPO):
    if argv not in (["--write"], ["--check"]):
        print("usage: analysis.py --write|--check", file=sys.stderr)
        return 2
    try:
        if argv == ["--write"]:
            write(root)
            return 0
        bad = problems(root)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    if bad:
        print("\n".join(bad) + "\n(run experiments/analysis.py --write)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
