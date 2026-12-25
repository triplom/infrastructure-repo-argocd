#!/usr/bin/env python3
"""Tests of experiments/analysis.py (spec 011): every table and figure of Chapter 6 from the committed data. What each column takes is tested on made-up cells in which every value differs, so
that a column that takes another value is seen; what is refused (a missing cell, interval or sample, a hypothesis without a judgement) is tested too. No cluster, no network.

usage: analysis_test.py [--self-test]   (--self-test mutates a copy of the code one way at a time and requires the tests to fail for each)
"""
import concurrent.futures
import contextlib
import csv
import datetime
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
EXPERIMENTS = os.path.dirname(HERE)
REPO = os.path.dirname(EXPERIMENTS)
CODE = os.environ.get("ANALYSIS_DIR", EXPERIMENTS)
MODULES = ("analysis.py", "analysis_figures.py")
sys.path[:0] = [CODE, EXPERIMENTS]


def load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(CODE, name + ".py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


A = load("analysis")
F = load("analysis_figures")
HAS_PIL = importlib.util.find_spec("PIL") is not None


def read(path):
    with open(path) as f:
        return f.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def event(name, second, app=None, **detail):
    ts = datetime.datetime(2026, 1, 1, 10, 0, 0) + datetime.timedelta(seconds=second)
    row = {"event": name, "ts": ts.strftime("%Y-%m-%dT%H:%M:%S.000Z"), "clock": "local", "source": "argocd-api", "detail": detail}
    return dict(row, app=app) if app else row


def table(name, header, rows):
    return A.Table(name, name, header, rows, "made up")


def records(t):
    return [dict(zip(t.header, row)) for row in t.rows]


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def cell(self, scenario, treatment, intervals=None, events=None, judgement="agrees", **result):
        d = os.path.join(self.tmp, "cells", scenario, treatment)
        os.makedirs(d)
        r = {"scenario": scenario, "treatment": treatment, "class": "converged", "reported": "success", "reached": True, "unchanged": False, "service_kept": True, "manual_actions": [],
             "files_touched": 0, "lines_changed": 0}
        r.update(result)
        rows = ["interval,seconds,plus_minus_seconds"]
        for name, value in (intervals or {}).items():
            seconds, pm = value if isinstance(value, tuple) else (value, 1.0)
            rows.append(f"{name},{seconds},{pm}")
        write(os.path.join(d, "intervals.csv"), "\n".join(rows) + "\n")
        if events is not None:
            write(os.path.join(d, "events.jsonl"), "".join(json.dumps(e) + "\n" for e in events))
        return {"scenario": scenario, "treatment": treatment, "dir": d, "result": r, "judgement": judgement}


class Tables(Fixture):
    def test_outcomes_have_one_row_per_cell_in_order(self):
        cells = [self.cell("rollback", "push", judgement="partly", **{"class": "degraded"}), self.cell("rollback", "pull-polling", judgement="differs", **{"class": "contained"}),
                 self.cell("bootstrap", "push", **{"class": "needs-action"})]
        self.assertEqual(A.outcomes(cells).rows, [["rollback", "push", "degraded", "partly"], ["rollback", "pull-polling", "contained", "differs"], ["bootstrap", "push", "needs-action", "agrees"]])

    def test_the_deployment_time_is_split_into_its_stages(self):
        cells = [self.cell("incremental-change", "push", {"change_pushed->all_ready": (206.4, 0.5), "manifest_committed->change_detected": (5.0, 0.7), "manifest_committed->all_ready": (32.4, 1.4)})]
        row = records(A.deployment(cells))[0]
        self.assertEqual(row, {"Scenario": "incremental-change", "Treatment": "push", "Commit to Ready (s)": "206.4", "Commit to Ready ± (s)": "0.5", "Build and tag (s)": "174.0",
                               "Pick-up (s)": "5.0", "Detected to Ready (s)": "27.4", "Desired state to Ready (s)": "32.4", "Desired state to Ready ± (s)": "1.4"})

    def test_only_the_scenarios_that_deliver_a_change_are_timed(self):
        timing = {"change_pushed->all_ready": 100, "manifest_committed->change_detected": 1, "manifest_committed->all_ready": 10}
        cells = [self.cell("drift-scale", "push"), self.cell("rollback", "pull-webhook", timing), self.cell("scale-3", "push")]
        self.assertEqual([r[:2] for r in A.deployment(cells).rows], [["rollback", "pull-webhook"]])

    def test_a_missing_interval_is_refused_and_named(self):
        cells = [self.cell("rollback", "push", {"change_pushed->all_ready": 100, "manifest_committed->all_ready": 10})]
        with self.assertRaisesRegex(ValueError, "rollback push: no interval manifest_committed->change_detected"):
            A.deployment(cells)

    def samples(self, variant, seconds, missed=0):
        rows = ["variant,seconds,detected"] + [f"{variant},{s},yes" for s in seconds] + [f"{variant},900,no"] * missed
        write(os.path.join(self.tmp, A.DETECT.format(variant)), "\n".join(rows) + "\n")

    def test_change_detection_gives_the_quartiles_and_counts_what_was_missed(self):
        self.samples("poll", [50, 10, 30, 20, 40], missed=2)
        self.samples("webhook", [3, 1, 2])
        self.assertEqual(A.detection(self.tmp).rows, [["poll", "7", "2", "10.0", "20.0", "30.0", "40.0", "50.0"], ["webhook", "3", "0", "1.0", "1.5", "2.0", "2.5", "3.0"]])

    def test_change_detection_without_a_detected_sample_is_refused(self):
        self.samples("poll", [], missed=1)
        self.samples("webhook", [1])
        with self.assertRaisesRegex(ValueError, "poll: no detected sample"):
            A.detection(self.tmp)

    def test_drift_says_who_noticed_and_who_corrected(self):
        cells = [self.cell("drift-scale", "push", {"manual_action->drift_corrected": 162.3, "drift_injected->drift_corrected": 402.6}, manual_actions=[{"action": "dispatch"}], service_kept=False),
                 self.cell("drift-scale", "pull-polling", {"drift_injected->drift_detected": 0.7, "drift_injected->drift_corrected": 1.9}),
                 self.cell("rollback", "push")]
        self.assertEqual(A.drift(cells).rows, [["drift-scale", "push", "not noticed", "402.6", "162.3", "1", "no"], ["drift-scale", "pull-polling", "0.7", "1.9", "-", "0", "yes"]])

    SYNC = {"change_detected->apply_started": -0.7, "apply_started->apply_finished": 1.0, "change_detected->fault_reported": 601.4}

    def fault(self, treatment, events, intervals=None, scenario="bad-image", **result):
        return self.cell(scenario, treatment, self.SYNC if intervals is None else intervals, events, **result)

    def test_a_sync_that_succeeded_and_degraded_later_is_a_false_success(self):
        cells = [self.fault("pull-polling", [event("apply_finished", 1, phase="Succeeded"), event("fault_reported", 601)], reported="failure", reached=False, service_kept=True)]
        self.assertEqual(records(A.faults(cells))[0], {
            "Scenario": "bad-image", "Treatment": "pull-polling", "First report": "success", "First report after (s)": "0.3", "Failure reported after (s)": "601.4", "Last report": "failure",
            "Desired state reached": "no", "Objects unchanged": "no", "Service kept": "yes", "Manual actions": "0", "False success": "yes"})

    def test_the_end_of_a_push_apply_is_not_a_report(self):
        cells = [self.fault("push", [event("apply_finished", 1), event("fault_reported", 5)], {"change_detected->fault_reported": 316.0}, reported="failure", reached=False)]
        row = records(A.faults(cells))[0]
        self.assertEqual((row["First report"], row["First report after (s)"], row["False success"]), ("failure", "316.0", "no"))

    def test_a_sync_that_failed_is_not_a_success_report(self):
        cells = [self.fault("pull-polling", [event("apply_finished", 1, phase="Failed"), event("fault_reported", 5)], reported="failure", reached=False)]
        self.assertEqual(records(A.faults(cells))[0]["First report"], "failure")

    def test_the_earlier_report_is_the_first_one(self):
        cells = [self.fault("pull-webhook", [event("apply_finished", 9, phase="Succeeded"), event("fault_reported", 2)], {"change_detected->fault_reported": 2.0}, reported="failure",
                            reached=False, scenario="invalid-manifest")]
        row = records(A.faults(cells))[0]
        self.assertEqual((row["First report"], row["First report after (s)"], row["False success"]), ("failure", "2.0", "no"))

    def test_a_success_that_was_reached_is_not_a_false_success(self):
        cells = [self.fault("pull-webhook", [event("apply_finished", 1, phase="Succeeded")], scenario="api-outage", manual_actions=[{"action": "x"}], unchanged=True)]
        row = records(A.faults(cells))[0]
        self.assertEqual((row["First report"], row["Failure reported after (s)"], row["False success"], row["Manual actions"], row["Objects unchanged"]), ("success", "-", "no", "1", "yes"))

    def test_a_fault_without_any_report_is_refused(self):
        cells = [self.fault("push", [event("apply_finished", 1)], reported="failure", reached=False)]
        with self.assertRaisesRegex(ValueError, "bad-image push: no report"):
            A.faults(cells)

    def test_effort_counts_what_the_person_did_and_changed(self):
        cells = [self.cell("promotion", "pull-polling", events=[event("apply_started", 1)], manual_actions=[{"action": "a"}, {"action": "b"}], files_touched=3, lines_changed=7),
                 self.cell("rollback", "push", events=[event("change_pushed", 1), event("apply_started", 2)], files_touched=1, lines_changed=2),
                 self.cell("bootstrap", "push", manual_actions=[{"action": "c"}])]
        self.assertEqual(A.effort(cells).rows, [["promotion", "pull-polling", "2", "0", "3", "7"], ["rollback", "push", "0", "1", "1", "2"], ["bootstrap", "push", "1", "-", "0", "0"]])

    def scaled(self, n, treatment, total, apply_part):
        events = [event("apply_started", 10), event("apply_finished", 11, app="a"), event("apply_finished", 14, app="b"), event("ready", 20, app="a"), event("ready", 27, app="b")]
        return self.cell(f"scale-{n}", treatment, {"manual_action->all_ready": (total, 0.5), "apply_started->apply_finished": apply_part[0], "apply_finished->all_ready": apply_part[1]}, events)

    def test_scale_is_ordered_by_the_number_of_applications(self):
        cells = [self.scaled(10, "push", 195.0, (10.0, 31.0)), self.cell("rollback", "push"), self.scaled(3, "pull-polling", 69.8, (2.0, 23.0))]
        self.assertEqual(A.scale(cells).rows, [["3", "pull-polling", "69.8", "0.5", "25.0", "3.0", "7.0"], ["10", "push", "195.0", "0.5", "41.0", "3.0", "7.0"]])

    def test_the_loaded_footprint_is_the_argocd_namespace_only(self):
        write(os.path.join(self.tmp, A.FOOTPRINT), "environment,pod,cpu_millicores,memory_mib\ndev,argocd/a,5,250\ndev,argocd/b,1,20\ndev,monitoring/c,100,999\nqa,argocd/a,7,300\n")
        self.assertEqual(A.overhead_loaded(self.tmp).rows, [["dev", "2", "6", "270"], ["qa", "1", "7", "300"]])

    def test_the_install_footprint_sums_the_nodes_of_a_cluster(self):
        write(os.path.join(self.tmp, A.INSTALL), "sample,environment,node,cpu_percent,mem_mib,pids\nbefore,dev,control-plane,8.0,600,1\nbefore,dev,worker,2.0,100,1\n"
                                                 "after,dev,control-plane,11.0,1000,1\nafter,dev,worker,1.5,400,1\n")
        self.assertEqual(A.overhead_install(self.tmp).rows, [["dev", "700", "1400", "700", "10.0", "12.5"]])


DESIGN = """## 3. Research questions and hypotheses
- RQ1_H1 (speed): first text
  continued.
- RQ1_H2 (reliability): second text
- RQ2_H1 (drift / human error): third
- RQ2_H2 (scalability / overhead): fourth
"""
IDS = ("RQ1_H1", "RQ1_H2", "RQ2_H1", "RQ2_H2")


def judgements(**outcomes):
    return [{"hypothesis": i, "outcome": outcomes.get(i, "consistent"), "reason": f"because {i}"} for i in IDS]


def observed_tables():
    deployment = [[s, t, total, "0.5", "0.0", "0.0", "0.0", desired, "1.0"] for s, t, total, desired in [
        ("incremental-change", "push", "206.4", "32.4"), ("incremental-change", "pull-polling", "384.2", "229.6"), ("incremental-change", "pull-webhook", "177.1", "19.5"),
        ("rollback", "push", "189.8", "27.6"), ("rollback", "pull-polling", "309.1", "169.6"), ("rollback", "pull-webhook", "155.9", "10.7")]]
    detection = [["poll", "90", "0", "5.1", "86.3", "188.9", "247.3", "408.9"], ["webhook", "240", "0", "1.8", "2.2", "2.4", "2.8", "10.5"]]
    drift = [["drift-scale", "push", "not noticed", "402.6", "162.3", "1", "yes"], ["drift-scale", "pull-polling", "0.7", "1.9", "-", "0", "yes"],
             ["drift-edit", "push", "not noticed", "401.0", "160.0", "1", "yes"], ["drift-edit", "pull-polling", "0.6", "1.8", "-", "0", "yes"]]
    faults = [["bad-image", "push", "failure", "316.0", "316.0", "failure", "no", "no", "yes", "0", "no"],
              ["bad-image", "pull-polling", "success", "0.3", "601.4", "failure", "no", "no", "yes", "0", "yes"],
              ["api-outage", "push", "failure", "24.0", "24.0", "failure", "yes", "no", "yes", "1", "no"],
              ["api-outage", "pull-polling", "success", "0.3", "-", "success", "yes", "no", "yes", "0", "no"],
              ["invalid-manifest", "pull-polling", "success", "0.3", "9.0", "failure", "no", "yes", "yes", "0", "yes"]]
    effort = [[s, t, a, "0", "0", "0"] for s, t, a in [
        ("drift-scale", "push", "1"), ("drift-scale", "pull-polling", "0"), ("rollback", "push", "0"), ("rollback", "pull-polling", "0"), ("rollback", "pull-webhook", "9"),
        ("promotion", "push", "1"), ("promotion", "pull-polling", "2"), ("bootstrap", "push", "7")]]
    scale = [["3", "push", "192.3", "0.5", "29.9", "1.0", "1.0"], ["3", "pull-polling", "69.8", "0.5", "25.0", "1.0", "1.0"],
             ["5", "push", "182.0", "0.5", "32.9", "1.0", "1.0"], ["5", "pull-polling", "65.8", "0.5", "18.0", "1.0", "1.0"]]
    loaded = [["dev", "6", "48", "428"], ["qa", "6", "9", "420"], ["prod", "6", "20", "425"]]
    made = {"T2-deployment-time": (["Scenario", "Treatment", "Commit to Ready (s)", "Commit to Ready ± (s)", "Build and tag (s)", "Pick-up (s)", "Detected to Ready (s)",
                                    "Desired state to Ready (s)", "Desired state to Ready ± (s)"], deployment),
            "T3-change-detection": (["Variant", "Samples", "Not detected", "Minimum (s)", "Q1 (s)", "Median (s)", "Q3 (s)", "Maximum (s)"], detection),
            "T4-drift": (["Scenario", "Treatment", "Noticed after (s)", "Corrected after the injection (s)", "Corrected after the person acted (s)", "Manual actions", "Service kept"], drift),
            "T5-faults": (["Scenario", "Treatment", "First report", "First report after (s)", "Failure reported after (s)", "Last report", "Desired state reached", "Objects unchanged",
                           "Service kept", "Manual actions", "False success"], faults),
            "T6-effort": (["Scenario", "Treatment", "Manual actions", "Commits by the person", "Files changed", "Lines changed"], effort),
            "T7-scale": (["Applications", "Treatment", "Request to all Ready (s)", "Request to all Ready ± (s)", "Apply start to all Ready (s)", "Spread of apply finished (s)",
                          "Spread of Ready (s)"], scale),
            "T8a-argocd-loaded": (["Cluster", "ArgoCD pods", "CPU (millicores)", "Memory (MiB)"], loaded)}
    return {name: table(name, header, rows) for name, (header, rows) in made.items()}


class Hypotheses(unittest.TestCase):
    def observed(self, hypothesis):
        return A.observed(observed_tables())[hypothesis]

    def test_speed_is_shown_with_both_measures_and_the_repeated_one(self):
        self.assertEqual(self.observed("RQ1_H1"),
                         "Desired state to Ready (incremental-change, rollback): push 32.4, 27.6 s; pull-polling 229.6, 169.6 s; pull-webhook 19.5, 10.7 s. "
                         "Commit to Ready: push 206.4, 189.8 s; pull-polling 384.2, 309.1 s; pull-webhook 177.1, 155.9 s. "
                         "Change detection repeated, median: poll 188.9 s, webhook 2.4 s.")

    def test_reliability_counts_false_successes_and_faults_without_a_person(self):
        self.assertEqual(self.observed("RQ1_H2"),
                         "False successes in the fault scenarios: push 0 of 2, pull-polling 2 of 3; by the last report: push 0, pull-polling 0. "
                         "Faults that needed no manual action: push 1 of 2, pull-polling 3 of 3.")

    def test_drift_and_effort_compare_the_manual_actions_scenario_by_scenario(self):
        self.assertEqual(self.observed("RQ2_H1"),
                         "Drift corrected (drift-scale, drift-edit): push 162.3, 160.0 s after a person acted; pull-polling 1.9, 1.8 s after the injection, without a person. "
                         "Manual actions of pull-polling against push, scenarios run with both: fewer in drift-scale; the same in rollback; more in promotion.")

    def test_scale_is_shown_from_the_request_and_from_the_apply(self):
        self.assertEqual(self.observed("RQ2_H2"),
                         "Request to all Ready with 3, 5 applications: push 192.3, 182.0 s; pull-polling 69.8, 65.8 s. "
                         "From the start of the apply: push 29.9, 32.9 s; pull-polling 25.0, 18.0 s. "
                         "ArgoCD under load, per cluster: 6 pods, 9 to 48 millicores, 420 to 428 MiB; the push runner was not measured.")

    def test_every_hypothesis_has_its_outcome_and_reason(self):
        t = A.hypotheses(observed_tables(), DESIGN, judgements(RQ1_H2="partly", RQ2_H2="not consistent"))
        self.assertEqual([[r[0], r[2], r[3]] for r in t.rows], [["RQ1_H1 (speed)", "consistent", "because RQ1_H1"], ["RQ1_H2 (reliability)", "partly", "because RQ1_H2"],
                                                               ["RQ2_H1 (drift / human error)", "consistent", "because RQ2_H1"], ["RQ2_H2 (scalability / overhead)", "not consistent", "because RQ2_H2"]])
        self.assertTrue(t.rows[0][1].startswith("Desired state to Ready"))

    def refused(self, given, message):
        with self.assertRaisesRegex(ValueError, message):
            A.hypotheses(observed_tables(), DESIGN, given)

    def test_a_hypothesis_without_a_judgement_is_refused(self):
        self.refused(judgements()[:3], "RQ2_H2: 0 judgements")

    def test_a_second_judgement_is_refused(self):
        self.refused(judgements() + judgements()[:1], "RQ1_H1: 2 judgements")

    def test_a_judgement_of_no_hypothesis_is_refused(self):
        self.refused(judgements() + [{"hypothesis": "RQ3_H1", "outcome": "consistent", "reason": "x"}], "RQ3_H1: not a hypothesis")

    def test_an_outcome_is_one_of_three_words(self):
        self.refused(judgements(RQ1_H1="confirmed"), "RQ1_H1: the outcome is not one of")

    def test_a_judgement_needs_a_reason(self):
        self.refused([dict(j, reason=" ") if j["hypothesis"] == "RQ2_H1" else j for j in judgements()], "RQ2_H1: no reason")


def of(figure, kind):
    return [shape for shape in figure.shapes if shape[0] == kind]


def texts(figure):
    return [shape[2] for shape in of(figure, "text")]


def width(rect):
    return rect[1][2] - rect[1][0]


class Figures(unittest.TestCase):
    BARS = [("first", [("one", 100.0), ("two", 50.0)], "150.0"), ("second", [("one", 30.0)], "30.0")]

    def bars(self):
        figure = F.bars_figure("a title", self.BARS, "a note")
        area = [r for r in of(figure, "rect") if r[1][0] >= F.LEFT]
        rows = sorted({r[1][1] for r in area if width(r) > 12})
        return figure, [[r for r in area if r[1][1] == y] for y in rows]

    def test_a_bar_is_as_long_as_its_seconds_and_its_segments_follow_each_other(self):
        figure, (first, second) = self.bars()
        self.assertAlmostEqual(width(first[0]), 2 * width(first[1]))
        self.assertAlmostEqual(first[1][1][0], first[0][1][2])
        self.assertAlmostEqual(width(second[0]), 0.3 * width(first[0]))
        self.assertEqual(first[0][2], second[0][2])
        self.assertNotEqual(first[0][2], first[1][2])
        self.assertLessEqual(first[1][1][2], figure.width)
        for word in ("a title", "a note", "first", "second", "150.0 s", "30.0 s", "one", "two"):
            self.assertIn(word, texts(figure))

    def test_the_time_bars_are_the_stages_of_the_table(self):
        row = ["rollback", "push", "189.8", "0.5", "162.2", "4.0", "23.6", "27.6", "1.3"]
        made = table("T2-deployment-time", observed_tables()["T2-deployment-time"].header, [row])
        self.assertEqual(F.time_bars(made), [("rollback, push", [("build and tag", 162.2), ("pick-up", 4.0), ("detected to Ready", 23.6)], "189.8")])

    def test_the_drift_bars_part_the_wait_for_a_person_from_the_correction(self):
        made = F.drift_bars(table("T4-drift", observed_tables()["T4-drift"].header, [["drift-scale", "push", "not noticed", "402.6", "162.3", "1", "yes"],
                                                                                     ["drift-scale", "pull-polling", "0.7", "1.9", "-", "0", "yes"]]))
        self.assertEqual([(label, [(n, round(v, 1)) for n, v in parts], end) for label, parts, end in made],
                         [("drift-scale, push", [("waiting for a person", 240.3), ("after the person acted", 162.3)], "402.6"),
                          ("drift-scale, pull-polling", [("without a person", 1.9)], "1.9")])

    def test_every_sample_is_a_dot_and_the_median_is_where_its_value_is(self):
        figure = F.strips_figure("t", [("poll", [10.0, 20.0, 40.0], "20.0"), ("webhook", [2.0], "2.0")], "n")
        dots = of(figure, "dot")
        rows = sorted({round(d[1][1], -1) for d in dots})
        first = [d[1][0] for d in dots if d[1][1] < (rows[0] + rows[-1]) / 2]
        self.assertEqual(len(dots), 4)
        self.assertEqual(len(first), 3)
        self.assertAlmostEqual(first[2] - first[0], 3 * (first[1] - first[0]))
        marks = [line for line in of(figure, "line") if line[2] == F.MEDIAN]
        self.assertAlmostEqual(marks[0][1][0], first[1])
        self.assertEqual(len(marks), 2)
        self.assertIn("poll: 3 samples, median 20.0 s", texts(figure))

    def test_the_scale_figure_shows_both_measures_for_each_treatment(self):
        figure = F.scale_figure("t", observed_tables()["T7-scale"])
        self.assertIn("from the request to all Ready", texts(figure))
        self.assertIn("from the start of the apply to all Ready", texts(figure))
        dots = of(figure, "dot")
        self.assertEqual(len(dots), 8)
        self.assertEqual({d[3] for d in dots}, {F.COLOURS["push"], F.COLOURS["pull-polling"]})
        top = [d for d in dots if d[1][1] < figure.height / 2]
        push = sorted((d for d in top if d[3] == F.COLOURS["push"]), key=lambda d: d[1][0])
        pull = sorted((d for d in top if d[3] == F.COLOURS["pull-polling"]), key=lambda d: d[1][0])
        self.assertLess(push[0][1][1], pull[0][1][1], "a longer time is drawn higher")
        self.assertLess(push[0][1][1], push[1][1][1], "192.3 s for 3 applications is higher than 182.0 s for 5")
        for value in ("192.3", "182.0", "29.9", "25.0"):
            self.assertIn(value, texts(figure))
        zero = max(line[1][1] for line in of(figure, "line") if line[1][1] == line[1][3] and line[1][1] < figure.height / 2)
        self.assertAlmostEqual((zero - push[0][1][1]) / (zero - pull[0][1][1]), 192.3 / 69.8, msg="the panel starts at zero")
        self.assertEqual(texts(figure).count("0"), 2, "each panel has its scale")

    def test_the_grid_colours_every_cell_by_its_class_and_says_what_was_not_run(self):
        rows = [["rollback", "push", "converged", "agrees"], ["rollback", "pull-webhook", "degraded", "partly"], ["drift-scale", "push", "needs-action", "agrees"]]
        figure = F.grid_figure("t", table("T1-outcomes", ["Scenario", "Treatment", "Class", "Judgement"], rows))
        coloured = [r[2] for r in of(figure, "rect")]
        self.assertEqual([coloured.count(F.CLASS_COLOURS[c]) for c in ("converged", "degraded", "needs-action")], [2, 2, 2])
        self.assertEqual(len(set(F.CLASS_COLOURS.values())), 5)
        self.assertEqual(texts(figure).count("not run"), 3)
        for word in ("rollback", "drift-scale", "push", "pull-polling", "pull-webhook", "degraded, partly"):
            self.assertIn(word, texts(figure))
        self.assertIn("by the last report", " ".join(texts(figure)))

    @unittest.skipUnless(HAS_PIL, "Pillow is not installed")
    def test_the_shapes_are_drawn_where_they_are_said_to_be(self):
        from PIL import Image
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        figure = F.Figure(100, 60, [("rect", (10, 10, 40, 30), (200, 0, 0)), ("dot", (70, 20), 4, (0, 200, 0)), ("line", (0, 50, 99, 50), (0, 0, 200), 2)])
        for name in ("a.png", "b.png"):
            F.render(figure, os.path.join(d, name))
        with Image.open(os.path.join(d, "a.png")) as img:
            self.assertEqual(img.size, (100, 60))
            self.assertEqual([img.getpixel(xy) for xy in ((25, 20), (70, 20), (50, 50), (90, 5))], [(200, 0, 0), (0, 200, 0), (0, 0, 200), (255, 255, 255)])
        with open(os.path.join(d, "a.png"), "rb") as a, open(os.path.join(d, "b.png"), "rb") as b:
            self.assertEqual(a.read(), b.read())


INPUTS = ("experiments/matrix.json", "validation", "specs/010-final-pass/evidence/real", "specs/006-change-detection-variants/evidence/detect-poll.csv",
          "specs/006-change-detection-variants/evidence/detect-webhook.csv", "specs/008-platform-and-monitoring/evidence/footprint.csv", "specs/004-argocd-bootstrap/evidence/resources.csv",
          "docs/research-design.md")


class CommittedData(unittest.TestCase):
    """The data of the repository, copied: the judgements of the hypotheses are replaced by made-up ones, except in the one test of the committed ones."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        for rel in INPUTS:
            source, target = os.path.join(REPO, rel), os.path.join(self.tmp, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if os.path.isdir(source):
                shutil.copytree(source, target, ignore=shutil.ignore_patterns("*.png", "*.log"))
            else:
                shutil.copy(source, target)
        write(os.path.join(self.tmp, A.HYPOTHESES), json.dumps({"judgements": judgements()}))

    def run_main(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            rc = A.main(list(argv), root=self.tmp)
        return rc, err.getvalue()

    def test_every_figure_says_what_it_rests_on(self):
        made = F.figures({t.name: t for t in A.tables(self.tmp)}, A.all_samples(self.tmp))
        self.assertEqual(list(made), list(F.NAMES))
        for name, figure in made.items():
            words = " ".join(texts(figure))
            self.assertIn("samples" if name == "F2-change-detection" else "one run per cell", words, name)
        self.assertEqual(len(of(made["F2-change-detection"], "dot")), 330)

    def test_every_table_has_the_cells_of_the_final_pass(self):
        tables = {t.name: t for t in A.tables(self.tmp)}
        self.assertEqual({name: len(t.rows) for name, t in tables.items()},
                         {"T1-outcomes": 35, "T2-deployment-time": 6, "T3-change-detection": 2, "T4-drift": 6, "T5-faults": 9, "T6-effort": 35, "T7-scale": 6, "T8a-argocd-loaded": 3,
                          "T8b-argocd-install": 3, "T9-hypotheses": 4})
        self.assertTrue(all(os.path.join("specs", "010-final-pass") in c["dir"] for c in A.load(self.tmp)))

    def test_a_cell_that_is_missing_is_refused(self):
        os.remove(os.path.join(self.tmp, "specs/010-final-pass/evidence/real/rollback/push/result.json"))
        with self.assertRaisesRegex(ValueError, "rollback push: no result"):
            A.load(self.tmp)

    @unittest.skipUnless(HAS_PIL, "Pillow is not installed")
    def test_a_figure_that_is_missing_is_named(self):
        self.run_main("--write")
        os.remove(os.path.join(self.tmp, A.RESULTS, "figures", "F5-outcomes.png"))
        rc, err = self.run_main("--check")
        self.assertEqual(rc, 1)
        self.assertIn("figures/F5-outcomes.png is missing", err)

    @unittest.skipUnless(HAS_PIL, "Pillow is not installed")
    def test_what_is_written_passes_the_check_and_a_changed_number_does_not(self):
        self.assertEqual(self.run_main("--write")[0], 0)
        self.assertEqual(self.run_main("--check")[0], 0)
        path = os.path.join(self.tmp, A.RESULTS, "T7-scale.csv")
        write(path, read(path).replace("push", "pull", 1))
        rc, err = self.run_main("--check")
        self.assertEqual(rc, 1)
        self.assertIn("T7-scale.csv differs", err)

    @unittest.skipUnless(HAS_PIL, "Pillow is not installed")
    def test_the_check_names_a_table_that_is_missing_and_one_that_should_not_be_there(self):
        self.run_main("--write")
        os.remove(os.path.join(self.tmp, A.RESULTS, "T1-outcomes.csv"))
        write(os.path.join(self.tmp, A.RESULTS, "T10-old.csv"), "x\n")
        rc, err = self.run_main("--check")
        self.assertEqual(rc, 1)
        self.assertIn("T1-outcomes.csv is missing", err)
        self.assertIn("T10-old.csv is not generated", err)

    def test_the_check_fails_when_nothing_was_written(self):
        self.assertEqual(self.run_main("--check")[0], 1)

    @unittest.skipUnless(HAS_PIL, "Pillow is not installed")
    def test_the_markdown_has_a_caption_and_a_source_for_every_table(self):
        self.run_main("--write")
        text = read(os.path.join(self.tmp, A.RESULTS, "tables.md"))
        tables = A.tables(self.tmp)
        for n, t in enumerate(tables, 1):
            self.assertIn(f"**Table {n}.** {t.title}", text)
        self.assertEqual(text.count("\nSource: "), len(tables))
        with open(os.path.join(self.tmp, A.RESULTS, "T5-faults.csv"), newline="") as f:
            self.assertEqual(list(csv.reader(f))[0], tables[4].header)

    def test_an_unknown_command_is_refused(self):
        self.assertEqual(self.run_main("--wrte")[0], 2)

    def test_the_committed_judgements_cover_every_hypothesis(self):
        shutil.copy(os.path.join(REPO, A.HYPOTHESES), os.path.join(self.tmp, A.HYPOTHESES))
        self.assertEqual(len(A.tables(self.tmp)[-1].rows), 4)


DEFECTS = (
    ('analysis', 'a cell without a result is accepted', 'if g["problems"] or g["missing"]:', 'if g["problems"]:'),
    ('analysis', 'the class and the judgement are swapped', 'c["result"]["class"], c["judgement"]]', 'c["judgement"], c["result"]["class"]]'),
    ('analysis', 'every scenario is timed', 'if c["scenario"] not in DELIVERY:', 'if c["scenario"] in ():'),
    ('analysis', 'commit to Ready is the desired state', 'seconds(total), seconds(total_pm)', 'seconds(desired), seconds(total_pm)'),
    ('analysis', 'the build stage is the whole time', 'seconds(total - desired)', 'seconds(total)'),
    ('analysis', 'detected to Ready includes the pick-up', 'seconds(desired - pickup)', 'seconds(desired)'),
    ('analysis', 'a missing interval reads as zero', 'raise ValueError(f"{cell_name(cell)}: no interval {name}")', 'return (0.0, 0.0)'),
    ('analysis', 'a sample that was not detected counts', 'if r["detected"] == "yes")', 'if r["seconds"])'),
    ('analysis', 'the quartiles are the exclusive ones', 'method="inclusive"', 'method="exclusive"'),
    ('analysis', 'a drift that nothing noticed reads as noticed at once', 'if noticed else "not noticed"', 'if noticed else "0.0"'),
    ('analysis', 'a drift without a person has a time after the person', 'if after else "-"', 'if after else "0.0"'),
    ('analysis', 'the end of any apply is a success report', 'and e.get("detail", {}).get("phase") == "Succeeded":', ':'),
    ('analysis', 'the later report is the first', 'word = min(said)[1]', 'word = max(said)[1]'),
    ('analysis', 'a success is timed like a failure', 'if word == "success":', 'if word == "never":'),
    ('analysis', 'a success that was reached is false', 'word == "success" and not r["reached"]', 'word == "success"'),
    ('analysis', 'a false success goes by the last report', 'word == "success" and not r["reached"]', 'r["reported"] == "success" and not r["reached"]'),
    ('analysis', 'a failure time is shown when nothing failed', 'if failed else "-"', 'if True else "-"'),
    ('analysis', 'a fault without a report is accepted', 'if not said:', 'if said is None:'),
    ('analysis', 'every event is a commit of the person', 'sum(e["event"] == "change_pushed" for e in happened)', 'len(happened)'),
    ('analysis', 'a cell without events made no commit', 'commits = "-" if happened is None', 'commits = "0" if happened is None'),
    ('analysis', 'files and lines are swapped', 'str(c["result"]["files_touched"]), str(c["result"]["lines_changed"])', 'str(c["result"]["lines_changed"]), str(c["result"]["files_touched"])'),
    ('analysis', 'ten applications come before three', 'sorted(rows, key=lambda r: int(r[0]))', 'sorted(rows, key=lambda r: r[0])'),
    ('analysis', 'the apply itself is left out of the apply', 'applying = need(found, "apply_started->apply_finished", c)[0] + ', 'applying = '),
    ('analysis', 'the spread of Ready is the spread of the applies', 'seconds(spread["ready_spread"][0])', 'seconds(spread["apply_spread"][0])'),
    ('analysis', 'every pod is ArgoCD', 'if r["pod"].startswith("argocd/"):', 'if r["pod"]:'),
    ('analysis', 'the difference of the install is the memory after', 'str(v["after"][0] - v["before"][0])', 'str(v["after"][0])'),
    ('analysis', 'false successes are counted by the last report', "sum(r['False success'] == 'yes' for r in v)", "sum(r['Last report'] == 'success' for r in v)"),
    ('analysis', 'a fault with a person needed none', "r['Manual actions'] == '0' for r in v", "r['Manual actions'] != '' for r in v"),
    ('analysis', 'push is said to correct by itself', 'column = "Corrected after the injection (s)" if alone else "Corrected after the person acted (s)"', 'column = "Corrected after the injection (s)"'),
    ('analysis', 'as many actions are fewer', '"fewer" if pull < push', '"fewer" if pull <= push'),
    ('analysis', 'the webhook is compared instead of polling', 'done[(scenario, "pull-polling")]', 'done.get((scenario, "pull-webhook"), done[(scenario, "pull-polling")])'),
    ('analysis', 'a range is ordered as text', 'values = sorted(set(values), key=float)', 'values = sorted(set(values))'),
    ('analysis', 'a hypothesis needs no judgement', 'if len(mine) != 1:', 'if len(mine) > 1:'),
    ('analysis', 'a judgement of no hypothesis is ignored', 'if j.get("hypothesis") not in [i for i, _ in claims]:', 'if False:'),
    ('analysis', 'any word is an outcome', 'if mine[0].get("outcome") not in OUTCOMES:', 'if mine[0].get("outcome") is None:'),
    ('analysis', 'a blank reason is a reason', 'if not str(mine[0].get("reason", "")).strip():', 'if not str(mine[0].get("reason", "")):'),
    ('analysis', 'a table that should not be there passes', 'for n in sorted(have - set(want))]', 'for n in []]'),
    ('analysis', 'a changed table passes', 'if read_text(os.path.join(out, n)) != want[n]]', 'if False]'),
    ('analysis', 'a missing figure passes', 'if not os.path.isfile(figure_path(out, n))]', 'if False]'),
    ('analysis', 'the check writes', 'if argv == ["--write"]:', 'if argv:'),
    ('analysis', 'the check succeeds with problems', '(run experiments/analysis.py --write)", file=sys.stderr)\n        return 1', '(run experiments/analysis.py --write)", file=sys.stderr)\n        return 0'),
    ('analysis', 'an unknown command is a check', 'if argv not in (["--write"], ["--check"]):', 'if not argv:'),
    ('analysis_figures', 'segments are drawn on top of each other', 'x = end\n', 'x = x\n'),
    ('analysis_figures', 'a segment is not as long as its seconds', 'end = x + scale(value, top) - scale(0.0, top)', 'end = x + 60'),
    ('analysis_figures', 'every segment has one colour', '(x, y, end, y + 20), colours[name]))', '(x, y, end, y + 20), GREY))'),
    ('analysis_figures', 'the pick-up bar is another stage', '("pick-up", "Pick-up (s)")', '("pick-up", "Detected to Ready (s)")'),
    ('analysis_figures', 'the wait for a person is the whole time', 'total - float(acted)', 'total'),
    ('analysis_figures', 'a sample is not drawn', 'for i, v in enumerate(samples)]', 'for i, v in enumerate(samples[:-1])]'),
    ('analysis_figures', 'the median is drawn at the maximum', '(scale(float(median), top), y + 12, scale(float(median), top), y + 68)', '(scale(max(samples), top), y + 12, scale(max(samples), top), y + 68)'),
    ('analysis_figures', 'a panel does not start at zero', 'base - (base - high) * float(r[column]) / top', 'base - (base - high) * (float(r[column]) - 10) / top'),
    ('analysis_figures', 'both panels show the same measure', '("Apply start to all Ready (s)", "from', '("Request to all Ready (s)", "from'),
    ('analysis_figures', 'every class has one colour', '(x, y, x + 232, y + 28), CLASS_COLOURS[r["Class"]])', '(x, y, x + 232, y + 28), CLASS_COLOURS["converged"])'),
    ('analysis_figures', 'a cell that was not run is blank', 'y + 6, "not run", 13, GREY)', 'y + 6, "", 13, GREY)'),
    ('analysis_figures', 'a figure does not say what it rests on', 'all Ready; one run per cell."', 'all Ready."'),
    ('analysis_figures', 'a rectangle is not filled', 'd.rectangle(list(at), fill=rest[0])', 'd.rectangle(list(at), outline=rest[0])'),
    ('analysis_figures', 'a dot is not filled', 'at[1] + radius], fill=colour)', 'at[1] + radius], outline=colour)'),
)


def run_tests(directory):
    return subprocess.run([sys.executable, os.path.abspath(__file__), "-f"], capture_output=True, text=True, env=dict(os.environ, ANALYSIS_DIR=directory, PYTHONDONTWRITEBYTECODE="1"), timeout=600)


def try_defect(case):
    """One defect in its own copy of the code: (the line to print, whether the tests caught it)."""
    module, name, old, new = case
    d = tempfile.mkdtemp()
    try:
        for m in MODULES:
            shutil.copy(os.path.join(CODE, m), d)
        path = os.path.join(d, module + ".py")
        text = read(path)
        if text.count(old) != 1:
            return f"FAIL self-test: cannot apply the defect '{name}' (pattern found {text.count(old)} times)", False
        write(path, text.replace(old, new))
        try:
            compile(text.replace(old, new), path, "exec")
        except SyntaxError:
            return f"FAIL self-test: the defect '{name}' does not leave a program", False
        r = run_tests(d)
        if r.returncode == 0:
            return f"FAIL self-test: the tests did not catch '{name}'", False
        if any(x in r.stderr for x in ("NameError", "ImportError", "ModuleNotFoundError")):
            return f"FAIL self-test: the defect '{name}' breaks the code instead of failing a test", False
        return f"ok   self-test: '{name}' is caught", True
    finally:
        shutil.rmtree(d)


def self_test():
    if not HAS_PIL:
        print("FAIL self-test: Pillow is not installed, so the figures would not be tested")
        return 1
    d = tempfile.mkdtemp()
    try:
        for m in MODULES:
            shutil.copy(os.path.join(CODE, m), d)
        control = run_tests(d)
    finally:
        shutil.rmtree(d)
    if control.returncode != 0:
        print("FAIL self-test: the tests fail in an unmodified copy of the code\n" + control.stderr[-800:])
        return 1
    print("ok   self-test: an unmodified copy passes")
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(4, os.cpu_count() or 1))) as pool:
        outcomes = list(pool.map(try_defect, DEFECTS))
    for line, _ in outcomes:
        print(line)
    missed = sum(not ok for _, ok in outcomes)
    print(f"analysis self-test: {len(outcomes)} defects, " + ("all caught" if not missed else f"{missed} not caught"))
    return 1 if missed else 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    unittest.main()
