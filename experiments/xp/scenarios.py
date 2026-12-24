"""Scenarios of the validation matrix (spec 013). A scenario is a function of the context, a driver and the work clone; it never names a treatment: what differs is in the driver.

`run` (the scenario `incremental-change`, 013a): one source change of app1 is committed to main, the real pipeline runs, the treatment delivers it, the events of the run are collected and
validated, and then the change is reverted (a second real run: the old image exists, nothing is built) so that main holds the sources and the dev tags it held before.

`rollback` (013b): the same change is delivered and verified without being measured; the stimulus is its `git revert`, measured with the chain of a change.

`first_deploy` (013b): an empty environment with the delivery mechanism and no application; the stimulus is the action of a person that deploys the applications.

`drift` (013b): a person changes the live Deployment of app1 by hand (scale, edit, delete); a sampler reads it every second until it is the baseline again or the window ends; if it is still
different a person corrects it, when the treatment has an action for that. Nothing is committed to Git.

`bad_image` (013c): a release that the pipeline builds and verifies and that ends when LOG_LEVEL is debug, the level of the dev overlay; the treatment delivers it, the new pod never becomes ready
and the old one keeps serving; the Deployment is sampled for a window and the report of the mechanism is read afterwards. `invalid_manifest` (013c): a manifest that the API server refuses; nothing
may change in the cluster. `api_outage` (013c): the control plane of the cluster is paused when the treatment starts to deliver an ordinary change.

`first_deploy` with `synthetic_apps` (013d, the scenarios scale-3, scale-5 and scale-10): the first deploy of 3, 5 or 10 applications; the extra applications are synthetic copies of app1 that the
stimulus commits before the person acts, to main (push: its workflow runs on main only) or to a branch of the run (pull: the root application follows a revision), and that the same run takes away
again: a revert on main, or the deletion of the branch.

`promotion` (013e): the applications of dev are promoted to qa by the promotion workflow of the treatment. A promotion needs something to promote, and main has dev, qa and prod on the same tags, so
the run prepares a lagging baseline first: the qa tag of one application is set one release back by ONE commit of the runner, to main (the workflow of the treatment commits to main) or to a base
branch of the run that main is never touched by (the workflow opens a pull request into it); the environment is built from that state, and the promotion undoes the preparation, so the run ends with the
tree it started with. The stimulus is the workflow, never the script it runs. The environment of this scenario is qa (`ENVIRONMENTS`); every other scenario runs on dev.

The stages (`preflight`, `start`, `record_state`, `observe_start`, `bring_up_prepared`, `finish`) are the only place the scenarios get their environment from.
"""
import csv
import functools
import json
import os
import re
import shutil
import sys
import tempfile

from xp import bootstrap, observe, results, sampler, synthetic
from xp.core import DEFAULT_ENV, E, REPO, NoManualCorrection, Refused, clean_tree, host_quiet, real_kube_sha, wait_until

NAME = "incremental-change"
ROLLBACK = "rollback"
FIRST_DEPLOY = "first-deploy"
BAD_IMAGE = "bad-image"
INVALID_MANIFEST = "invalid-manifest"
API_OUTAGE = "api-outage"
PROMOTION = "promotion"
BOOTSTRAP = "bootstrap"
NO_EVENTS = (BOOTSTRAP,)  # a bootstrap is not the delivery of a change: it has steps and samples, no chain of events (spec 013f, f4)
BASELINE_LIMIT = 600
SCALE_SYNTHETIC = {"scale-3": 0, "scale-5": 2, "scale-10": 7}
SCALE_READY_LIMIT = 900
DRIFT_KINDS = ("scale", "edit", "delete")
DRIFT_WINDOW = 240
DRIFT_LIMIT = 300
BAD_IMAGE_WINDOW = 900
INVALID_MANIFEST_WINDOW = 420
QUIET_SECONDS = 60
OUTAGE_SECONDS = 60
OUTAGE_RECOVERY = 300
POLL_ROWS = 10
APP = "app1"
CHANGE_MESSAGE = "test(013a): a source change of app1 for the timing events of the incremental-change scenario (the same run reverts it)"
BAD_MESSAGE = "test(013c): a bad release of app1 that does not start with LOG_LEVEL=debug (the same run reverts it)"
INVALID_MESSAGE = "test(013c): an invalid imagePullPolicy in the base Deployment of app1 (the same run reverts it)"
SCALE_MESSAGE = "test(013d): {n} synthetic applications, copies of app1, for the first deploy of {total} applications (the same run takes them away again)"
OTHERS = ("app2", "php-web-app")
ALL_APPS = ("app1", "app2", "php-web-app")
PROMOTION_SOURCE = "dev"  # dev: the environment the applications are promoted from (spec 013e: dev to qa)
PROMOTION_LAG_APP = "app2"
PROMOTION_LAG_TAG = "sha-9422a87"
PROMOTION_READY_LIMIT = 900
LAG_MESSAGE = "test(013e): the qa tag of app2 one release behind dev, so that the promotion has something to promote (the promotion undoes it)"  # dev: the message names the environment the promotion promotes from
ENVIRONMENTS = {PROMOTION: "qa"}
PROMOTION_KEPT = ("app1", "php-web-app")
PLAN_CHANGE = re.compile(r"^CHANGE (\S+) (\S+) (\S+) -> (\S+)$", re.M)
NUMBER_WORDS = {1: "one", 2: "two", 3: "three"}


def environment(scenario):
    """The environment a scenario runs on: the one the registry names, dev for every other."""
    return ENVIRONMENTS.get(scenario, DEFAULT_ENV)


def clock_agrees(ctx):
    """The samples of the Date header of GitHub have a common interval: the host's clock has no step and no drift while they are taken."""
    with tempfile.TemporaryDirectory() as d:
        r = ctx.events_py("clock-offset", "--file", os.path.join(d, "x.jsonl"), "--run-id", "preflight", "--scenario", ctx.scenario, "--treatment", ctx.treatment)
    return r.rc == 0


def collect_ci(ctx, drv, gh, run_id, label, images=True, job=None):
    args = [os.path.join(ctx.repo, "scripts", "evidence", "collect-ci-run.sh"), drv.github_repo, str(run_id), label, ctx.path("ci"), "--log", job or drv.log_job]
    if images:
        args.append("--images")
    r = ctx.sh.run(args, timeout=600)
    drv.redact_log(ctx.path("ci", label, "job.log"))
    return r.rc == 0


def image_state(ctx, label, app="app1"):
    with open(ctx.path("ci", label, "images.json")) as f:
        return next(i for i in json.load(f) if i["name"] == app)


def all_images(ctx, label):
    with open(ctx.path("ci", label, "images.json")) as f:
        return json.load(f)


def emit(ctx, event, ts, detail, source="harness", app=None):
    args = ["emit", *ctx.args, "--event", event, "--source", source, "--env", ctx.env, "--ts", ts, "--detail", json.dumps(detail)]
    if app:
        args += ["--app", app]
    r = ctx.events_py(*args)
    ctx.check(f"the {event} event is written", r.rc == 0)


# -- the stages
def preflight(ctx, drv, work):
    """Nothing of ours exists yet, the tree is clean, the host is quiet, its clock is steady, and what the treatment needs is there; returns the checksum of the user's kubeconfig."""
    kube_before = real_kube_sha()
    ctx.save(RID=ctx.run_id, KUBE_BEFORE=kube_before)
    ctx.step("0. pre-flight: nothing of ours exists yet, the tree is clean, the host is quiet, its clock is steady, and what the treatment needs is there")
    drv.preflight(ctx)
    ctx.check("this checkout is clean: the evidence comes from a committed tree", lambda: clean_tree(ctx.sh, ctx.repo))
    ctx.check("the repository whose scripts the treatment runs is clean", lambda: clean_tree(ctx.sh, drv.scripts_repo))
    ctx.check("the host is quiet (5500 MiB available, load below 4): one cluster with the applications needs about 3 GB", lambda: host_quiet(ctx.numbers))
    ctx.check("the host's clock agrees with GitHub's: the samples of the Date header have a common interval (a clock that steps or drifts makes every timing worthless)", lambda: clock_agrees(ctx))
    if ctx.failed:
        raise Refused("pre-flight failed: nothing was changed")
    ctx.host_row("before")
    return kube_before


def start(ctx, drv, work, baseline=True):
    """The work clone, and the environment: the baseline of main running on dev, or (baseline False) the delivery mechanism and no application. Returns the base commit and the baseline tag of app1."""
    work.clone()
    base_sha = work.head()
    ctx.save(BASE_SHA=base_sha)
    if baseline:
        base_tag = drv.up(ctx, work, base_sha)
    else:
        ctx.step(drv.empty_step.format(cluster=ctx.cluster))
        drv.bring_up(ctx, work)
        drv.connect(ctx)
        base_tag = work.overlay_tag("app1", ctx.env)
    if ctx.failed:
        raise Refused("the environment could not be brought up")
    return base_sha, base_tag


def record_state(ctx, drv, work, base_sha, base_tag):
    with open(ctx.path("state.csv"), "w") as f:
        f.write(f"what,value\nbase_commit,{base_sha}\nbase_tag_app1,{base_tag}\nbase_tree_app1,{work.tree('src/app1')}\n")
    if getattr(drv, "variant", None):
        ctx.append_csv("state.csv", f"variant,{drv.variant}")
    ctx.host_row("after-bootstrap")


def observe_start(ctx, drv, what="the change", n=2, **kw):
    """The observation of the treatment is started before the stimulus, and the clocks are measured before it."""
    ctx.step(f"{n}. the observation of the treatment is started BEFORE {what}, and the clocks: GitHub's minus the host's, measured before {what}")
    drv.begin(ctx, **kw)
    r = ctx.events_py("clock-offset", *ctx.args, "--raw", ctx.path("clock.csv"))
    ctx.check("events.py clock-offset: a non-empty interval from the samples of the Date header", r.rc == 0)
    if ctx.failed:
        raise Refused("the observation or the clock is not usable: nothing is changed on main")


def finish(ctx, drv, kube_before, n=7):
    ctx.step(f"{n}. everything the run created is removed (the cluster unless --keep); the user's kubeconfig is unchanged")
    drv.down(ctx)
    drv.post_checks(ctx)
    if not ctx.keep:
        ctx.check(f"no KIND cluster {ctx.cluster} is left", lambda: drv.no_clusters(ctx))
    ctx.check("the user's own kubeconfig file is byte-identical (the cluster used its own kubeconfig file)", real_kube_sha() == kube_before)
    ctx.out(f"== run: {ctx.checks} checks, {ctx.failed} failed")
    return 0 if ctx.failed == 0 else 1


def validate_events(ctx, complete=True, why="the drift was not corrected"):
    r = ctx.events_py("validate", "events.jsonl", *(["--complete"] if complete else []), cwd=ctx.evid)
    with open(ctx.path("validate.txt"), "w") as f:
        f.write(r.out + r.err)
    ctx.out((r.out + r.err).strip())
    if complete:
        ctx.check("events.py validate --complete: every event of the chain, ordered (no event provably before its cause)", r.rc == 0)
    else:
        ctx.check(f"events.py validate: every event well formed and ordered (no event provably before its cause); the chain is not complete because {why}", r.rc == 0)


def tabulate(ctx, rows=None, at_least=1):
    r = ctx.events_py("intervals", ctx.events)
    with open(ctx.path("intervals.csv"), "w") as f:
        f.write(r.out)
    lines = len(r.out.strip().splitlines())
    if rows is None:
        ctx.check("the intervals are tabulated with their uncertainty", r.rc == 0 and lines >= at_least + 1)
    else:
        ctx.check("the intervals are tabulated with their uncertainty (nine rows)", r.rc == 0 and lines == rows + 1)


def pipeline_run(ctx, drv, gh, sha, label, what):
    """The real workflow run that the push of `sha` started: found, awaited, collected; returns (run id, conclusion)."""
    run_id = gh.find_run(drv.workflow, sha)
    ctx.check(f"{what} started a run of {drv.workflow}", run_id is not None)
    if run_id is None:
        raise RuntimeError(f"no workflow run for {what}")
    conclusion = gh.wait_run(run_id)
    collect_ci(ctx, drv, gh, run_id, label)
    return run_id, conclusion


def run(ctx, drv, work, gh):
    """The scenario `incremental-change`; raises Refused before anything is changed, and any other exception after (the caller then aborts)."""
    kube_before = preflight(ctx, drv, work)
    base_sha, base_tag = start(ctx, drv, work)
    uids = {a: observe.pod_uids(ctx, a) for a in OTHERS}
    record_state(ctx, drv, work, base_sha, base_tag)
    observe_start(ctx, drv)

    ctx.step("3. the change: a source change of app1 is committed to main; the runner records the time the transfer returns")
    change_sha = work.commit_change("app1", ctx.run_id, CHANGE_MESSAGE)
    ts_change = ctx.clock.utc_ms()
    ctx.save(CHANGE_SHA=change_sha)
    r = ctx.events_py("emit", *ctx.args, "--event", "change_pushed", "--source", "harness", "--env", ctx.env, "--ts", ts_change, "--detail", json.dumps({"commit": change_sha}))
    ctx.check("the change_pushed event is written", r.rc == 0)
    ctx.out(f"committed to main: {change_sha}")
    files, lines = work.numstat(change_sha)

    ctx.step(f"4. the real {drv.workflow} run: build and verification, the tag commit, the treatment's delivery")
    run_id, conclusion = pipeline_run(ctx, drv, gh, change_sha, "run-change", "the change")
    ctx.host_row("after-run")
    ctx.check("the run ended with the conclusion success", conclusion == "success")
    drv.run_checks(ctx, run_id)
    ctx.check("the build made a new image of app1 (state built, not an existing tag)", lambda: image_state(ctx, "run-change")["state"] == "built")
    new_tag = work.overlay_tag("app1")
    ctx.check(f"main holds a new dev tag for app1 ({base_tag} -> {new_tag}) written by the pipeline", lambda: new_tag != base_tag and new_tag == image_state(ctx, "run-change")["tag"])  # dev: the pipeline of the build writes the dev overlay
    if ctx.failed:
        raise RuntimeError("the change did not go through the pipeline")

    ctx.step("5. the events of the run: the pipeline's records, the treatment's, the pods, the clocks again; the sequence must be complete and ordered")
    failed_before = ctx.failed
    drv.collect(ctx, work, change_sha, run_id, ts_change, new_tag)
    r = ctx.events_py("clock-offset", *ctx.args, "--raw", ctx.path("clock.csv"))
    ctx.check("events.py clock-offset after the run: a non-empty interval", r.rc == 0)
    validate_events(ctx)
    tabulate(ctx, 9)
    after = {a: observe.pod_uids(ctx, a) for a in OTHERS}
    kept = after == uids
    ctx.check("the applications that did not change were not restarted (the pods of app2 and php-web-app are the same)", kept)
    ctx.append_csv("state.csv", f"changed_commit,{change_sha}")
    ctx.append_csv("state.csv", f"new_tag_app1,{new_tag}")
    ctx.host_row("after-sync")
    reached = ctx.failed == failed_before and observe.dep_tag(ctx, "app1") == new_tag
    if ctx.failed:
        raise RuntimeError("the events of the change are not usable")
    result = results.make(ctx.run_id, NAME, ctx.treatment, drv.reported(ctx, conclusion), reached, False, kept, [], files, lines)
    results.write(ctx.path("result.json"), result)
    ctx.check("result.json is written and its class is converged (reached, no manual action)", result["class"] == "converged")

    ctx.step("6. the change is reverted (git revert): the second real run goes back to the old image, which exists, so nothing is built; the treatment follows main back")
    revert_sha = work.revert(change_sha)
    ctx.save(REVERT_SHA=revert_sha)
    ctx.append_csv("state.csv", f"revert_commit,{revert_sha}")
    run_id, conclusion = pipeline_run(ctx, drv, gh, revert_sha, "run-revert", "the revert")
    ctx.check("the run of the revert ended with the conclusion success", conclusion == "success")
    ctx.check("the run of the revert built nothing: the image of app1 is reused (state reused)", lambda: image_state(ctx, "run-revert")["state"] == "reused")
    ctx.check("main holds the sources of the baseline again (git diff of src/ is empty)", lambda: work.sources_equal(base_sha))
    ctx.check(f"main names the baseline dev tag of app1 again ({base_tag})", lambda: work.overlay_tag("app1") == base_tag)  # dev: the pipeline of the build writes the dev overlay
    ctx.check("main moved by exactly four commits: the change, the pipeline's tag commit, the revert, the pipeline's tag commit", lambda: work.commits_since(base_sha) == 4)
    final_sha = work.origin_main()
    drv.settle(ctx, work, final_sha, base_tag)
    ctx.check(f"{ctx.env} runs the baseline image of app1 again", lambda: observe.dep_tag(ctx, "app1") == base_tag)
    ctx.append_csv("state.csv", f"final_tag_app1,{work.overlay_tag('app1')}")
    ctx.append_csv("state.csv", f"final_commit,{final_sha}")
    ctx.host_row("after-revert")
    return finish(ctx, drv, kube_before)


def rollback(ctx, drv, work, gh):
    """The scenario `rollback`: the change is delivered unmeasured, then its revert is the stimulus."""
    kube_before = preflight(ctx, drv, work)
    base_sha, base_tag = start(ctx, drv, work)
    record_state(ctx, drv, work, base_sha, base_tag)

    ctx.step("2. the change that is rolled back: committed to main, built, delivered and verified Ready; nothing of it is measured")
    change_sha = work.commit_change("app1", ctx.run_id, CHANGE_MESSAGE)
    ctx.save(CHANGE_SHA=change_sha)
    ctx.out(f"committed to main: {change_sha}")
    run_id, conclusion = pipeline_run(ctx, drv, gh, change_sha, "run-change", "the change")
    ctx.check("the run ended with the conclusion success", conclusion == "success")
    drv.run_checks(ctx, run_id)
    ctx.check("the build made a new image of app1 (state built, not an existing tag)", lambda: image_state(ctx, "run-change")["state"] == "built")
    new_tag = work.overlay_tag("app1")
    ctx.check(f"main holds a new dev tag for app1 ({base_tag} -> {new_tag}) written by the pipeline", lambda: new_tag != base_tag and new_tag == image_state(ctx, "run-change")["tag"])  # dev: the pipeline of the build writes the dev overlay
    ctx.check("main moved by exactly two commits: the change and the pipeline's tag commit", lambda: work.commits_since(base_sha) == 2)
    ctx.append_csv("state.csv", f"new_tag_app1,{new_tag}")
    drv.await_delivered(ctx, work, work.origin_main(), new_tag)
    ctx.check(f"{ctx.env} runs the changed image of app1 ({new_tag}) with a complete rollout", lambda: wait_until(ctx.clock, 180, lambda: observe.dep_tag(ctx, "app1") == new_tag and sampler.is_complete(sampler.read(ctx, "app1"))))
    if ctx.failed:
        raise RuntimeError("the change was not delivered: there is nothing to roll back")
    uids = {a: observe.pod_uids(ctx, a) for a in OTHERS}
    ctx.host_row("after-change")

    observe_start(ctx, drv, what="the revert", n=3)

    ctx.step("4. the rollback: the change is reverted (git revert), pushed; the runner records the time the transfer returns")
    revert_sha = work.revert(change_sha)
    ts_revert = ctx.clock.utc_ms()
    ctx.save(REVERT_SHA=revert_sha)
    emit(ctx, "change_pushed", ts_revert, {"commit": revert_sha})
    ctx.append_csv("state.csv", f"changed_commit,{change_sha}")
    ctx.append_csv("state.csv", f"revert_commit,{revert_sha}")
    ctx.out(f"reverted on main: {revert_sha}")
    files, lines = work.numstat(revert_sha)

    ctx.step(f"5. the real {drv.workflow} run of the revert: the old image exists, so nothing is built; the tag commit, the treatment's delivery")
    run_id, conclusion = pipeline_run(ctx, drv, gh, revert_sha, "run-revert", "the revert")
    ctx.host_row("after-run")
    ctx.check("the run of the revert ended with the conclusion success", conclusion == "success")
    drv.run_checks(ctx, run_id)
    ctx.check("the run of the revert built nothing: the image of app1 is reused (state reused)", lambda: image_state(ctx, "run-revert")["state"] == "reused")
    ctx.check("main holds the sources of the baseline again (git diff of src/ is empty)", lambda: work.sources_equal(base_sha))
    ctx.check(f"main names the baseline dev tag of app1 again ({base_tag})", lambda: work.overlay_tag("app1") == base_tag)  # dev: the pipeline of the build writes the dev overlay
    ctx.check("main moved by exactly four commits: the change, the pipeline's tag commit, the revert, the pipeline's tag commit", lambda: work.commits_since(base_sha) == 4)
    if ctx.failed:
        raise RuntimeError("the revert did not go through the pipeline")

    ctx.step("6. the events of the revert: the pipeline's records, the treatment's, the pods, the clocks again; the sequence must be complete and ordered")
    failed_before = ctx.failed
    drv.collect(ctx, work, revert_sha, run_id, ts_revert, base_tag)
    r = ctx.events_py("clock-offset", *ctx.args, "--raw", ctx.path("clock.csv"))
    ctx.check("events.py clock-offset after the run: a non-empty interval", r.rc == 0)
    validate_events(ctx)
    tabulate(ctx, 9)
    kept = {a: observe.pod_uids(ctx, a) for a in OTHERS} == uids
    ctx.check("the applications that did not change were not restarted (the pods of app2 and php-web-app are the same)", kept)
    ctx.host_row("after-sync")
    reached = ctx.failed == failed_before and observe.dep_tag(ctx, "app1") == base_tag
    if ctx.failed:
        raise RuntimeError("the events of the revert are not usable")
    result = results.make(ctx.run_id, ROLLBACK, ctx.treatment, drv.reported(ctx, conclusion), reached, False, kept, [], files, lines, ["steps to roll back: 1 (the revert of the change)"])
    results.write(ctx.path("result.json"), result)
    ctx.check("result.json is written and its class is converged (reached, no manual action)", result["class"] == "converged")
    final_sha = work.origin_main()
    drv.settle(ctx, work, final_sha, base_tag)
    ctx.check(f"{ctx.env} runs the baseline image of app1", lambda: observe.dep_tag(ctx, "app1") == base_tag)
    ctx.append_csv("state.csv", f"final_tag_app1,{work.overlay_tag('app1')}")
    ctx.append_csv("state.csv", f"final_commit,{final_sha}")
    return finish(ctx, drv, kube_before, 7)


def first_deploy(ctx, drv, work, gh, scenario=FIRST_DEPLOY, synthetic_apps=0):
    """The scenario `first-deploy`: no application exists; a person deploys them. The class is needs-action by construction: the data are the time and the action.
    With `synthetic_apps` (the scale scenarios of 013d) the stimulus commits that many synthetic applications to main first, and the run reverts them at the end."""
    kube_before = preflight(ctx, drv, work)
    base_sha, base_tag = start(ctx, drv, work, baseline=False)
    record_state(ctx, drv, work, base_sha, base_tag)
    observe_start(ctx, drv, what="the first deploy", existing=False)

    change_sha, branch, files, lines = None, None, 0, 0
    if synthetic_apps:
        change_sha, branch, files, lines = stimulus_synthetic(ctx, drv, work, base_sha, synthetic_apps)
    revision = change_sha or base_sha

    ctx.step("3. the first deploy: a person deploys the applications; the runner records the time before the request is sent")
    ts_action = ctx.clock.utc_ms()
    run_id = drv.first_deploy(ctx, work, revision)
    emit(ctx, "manual_action", ts_action, {"action": drv.manual_action})
    ctx.out(f"the action: {drv.manual_action}")

    conclusion = None
    if run_id is not None:
        ctx.step(f"4. the real {drv.workflow} run of the dispatch: nothing is built and nothing is committed, the treatment's delivery")
        conclusion = gh.wait_run(run_id)
        collect_ci(ctx, drv, gh, run_id, "run-first-deploy")
        ctx.check("the run ended with the conclusion success", conclusion == "success")
        drv.run_checks(ctx, run_id)
        ctx.check("the run built nothing: every image is reused (the images of main exist)", lambda: all(i["state"] == "reused" for i in all_images(ctx, "run-first-deploy")))
    if change_sha is None:
        ctx.check("main is where it was: the first deploy commits nothing", lambda: work.commits_since(base_sha) == 0)
    elif branch is None:
        ctx.check("main moved by exactly one commit: the synthetic applications; the action commits nothing", lambda: work.commits_since(base_sha) == 1)
    else:
        ctx.check("main is where it was and the branch holds exactly the one commit of the synthetic applications; the action commits nothing", lambda: work.commits_since(base_sha) == 0 and work.commits_since(base_sha, branch) == 1)
    if ctx.failed:
        raise RuntimeError("the first deploy did not go as a first deploy must")

    ctx.step("5. the events of the first deploy: the treatment's records, the pods, the clocks again; the sequence must be complete and ordered")
    failed_before = ctx.failed
    drv.collect_first_deploy(ctx, work, revision, run_id, ts_action)
    r = ctx.events_py("clock-offset", *ctx.args, "--raw", ctx.path("clock.csv"))
    ctx.check("events.py clock-offset after the run: a non-empty interval", r.rc == 0)
    validate_events(ctx)
    tabulate(ctx)
    ctx.host_row("after-sync")
    if scenario in SCALE_SYNTHETIC and event_ts(ctx, "all_ready"):
        took = seconds_between(ts_action, event_ts(ctx, "all_ready"))
        ctx.check(f"every application of the scale was Ready {SCALE_READY_LIMIT} s after the request at the latest (it was {took} s)", took <= SCALE_READY_LIMIT)
    reached = ctx.failed == failed_before and observe.dep_tag(ctx, "app1") == base_tag
    if ctx.failed:
        raise RuntimeError("the events of the first deploy are not usable")
    result = results.make(ctx.run_id, scenario, ctx.treatment, drv.reported(ctx, conclusion), reached, False, None, [{"action": drv.manual_action, "ts": ts_action}], files, lines)
    results.write(ctx.path("result.json"), result)
    ctx.check("result.json is written and its class is needs-action (reached after the action of a person)", result["class"] == "needs-action")
    n = 6
    if change_sha is not None and branch is None:
        ctx.step("6. the synthetic applications are reverted (git revert): main holds what it held before; the cluster is removed right after")
        revert_sha = work.revert(change_sha)
        ctx.save(REVERT_SHA=revert_sha)
        ctx.append_csv("state.csv", f"revert_commit,{revert_sha}")
        ctx.check("main moved by exactly two commits: the synthetic applications and their revert", lambda: work.commits_since(base_sha) == 2)
        ctx.check("main holds the manifests of the baseline again (git diff of apps/ and root-app/ is empty)", lambda: work.sources_equal(base_sha, "apps") and work.sources_equal(base_sha, "root-app"))
        n = 7
    elif change_sha is not None:
        ctx.step("6. the branch of the synthetic applications is deleted: main was never touched; the cluster is removed right after")
        work.delete_branch(branch)
        ctx.save(BRANCH_DELETED=1)
        ctx.check("the branch is deleted and main holds the manifests of the baseline", lambda: work.branch_head(branch) is None and work.commits_since(base_sha) == 0 and work.sources_equal(base_sha, "apps") and work.sources_equal(base_sha, "root-app"))
        n = 7
    return finish(ctx, drv, kube_before, n)


def stimulus_synthetic(ctx, drv, work, base_sha, count):
    """The synthetic applications of a scale, as ONE commit on main or on the branch of the run that the driver names; returns (its sha, the branch or None, files touched, lines changed). Nothing
    the push pipeline watches is touched."""
    names = synthetic.names(count)
    branch = drv.stimulus_branch(ctx)
    where = "main" if branch is None else f"the branch {branch}, which no workflow watches and main does not hold"
    ctx.step(f"2b. the stimulus: {count} synthetic applications ({', '.join(names)}), copies of app1, committed to {where} before the person acts")
    extra = drv.scale_files(ctx, work, names)
    source = work.app_source("app1")
    generated = {}
    for name in names:
        generated.update(synthetic.generate(source, name))
    change_sha = work.commit_synthetic({**generated, **extra}, SCALE_MESSAGE.format(n=count, total=count + len(ALL_APPS)), branch)
    ctx.save(CHANGE_SHA=change_sha, CHANGE_RUNS=0, CHANGE_BRANCH=branch or "main")
    ctx.append_csv("state.csv", f"scale_applications,{len(drv.apps)}")
    ctx.append_csv("state.csv", f"stimulus_commit,{change_sha}")
    ctx.append_csv("state.csv", f"stimulus_branch,{branch or 'main'}")
    ctx.out(f"committed to {branch or 'main'}: {change_sha}")
    if branch is None:
        ctx.check("main moved by exactly one commit: the synthetic applications", lambda: work.commits_since(base_sha) == 1)
    else:
        ctx.check("the synthetic applications are one commit on a branch of their own and main did not move", lambda: work.commits_since(base_sha, branch) == 1 and work.commits_since(base_sha) == 0)
    ctx.check(f"the driver deploys {len(ALL_APPS) + count} applications", len(drv.apps) == len(ALL_APPS) + count)
    files, lines = work.numstat(change_sha)
    return change_sha, branch, files, lines


def other_tag(ctx, work, base):
    """The most recent dev tag of app1 in the history of main that differs from the baseline and exists in the registry: an image that ran in dev before."""
    script = os.path.join(ctx.repo, "scripts", "images", "registry-exists.sh")
    for tag in work.dev_tag_history(APP):
        if tag == base["tag"]:
            continue
        r = ctx.sh.run(["bash", script, APP, tag], timeout=120)
        if r.rc == 0:
            return tag
        if r.rc != 1:
            raise RuntimeError(f"the registry could not say whether {APP}:{tag} exists (exit {r.rc}): {r.err.strip()[:200]}")
    raise Refused(f"no dev tag of {APP} other than {base['tag']} in the history of main exists in the registry: `kubectl set image` has no image to set")  # dev: the history of the dev overlay


def injection(ctx, work, kind, base):
    """The command a person types, as the arguments of kubectl, and a description of it."""
    ns = ctx.app_name(APP)
    if kind == "scale":
        return ["-n", ns, "scale", f"deployment/{APP}", "--replicas=5"], "kubectl scale deployment/app1 --replicas=5"
    if kind == "edit":
        tag = other_tag(ctx, work, base)
        return ["-n", ns, "set", "image", f"deployment/{APP}", f"{base['container']}={base['image'].rsplit(':', 1)[0]}:{tag}"], f"kubectl set image deployment/app1 to the tag {tag}"
    return ["-n", ns, "delete", f"deployment/{APP}"], "kubectl delete deployment/app1"


def drift(ctx, drv, work, gh, kind):
    """The scenarios `drift-scale`, `drift-edit` and `drift-delete`. Nothing is committed to Git; the sampler tells when the Deployment is the baseline again."""
    kube_before = preflight(ctx, drv, work)
    base_sha, base_tag = start(ctx, drv, work)
    record_state(ctx, drv, work, base_sha, base_tag)
    for k, v in (("drift_kind", kind), ("drift_window_seconds", DRIFT_WINDOW), ("drift_limit_seconds", DRIFT_LIMIT)):
        ctx.append_csv("state.csv", f"{k},{v}")
    observe_start(ctx, drv, what="the injection")

    ctx.step(f"3. the baseline: the Deployment app1 of {ctx.env} as it is before anything is injected")
    base = sampler.baseline(ctx, APP)
    ctx.out(f"baseline: replicas {base['replicas']}, image tag {base['tag']}, generation {base['generation']}")
    command, text = injection(ctx, work, kind, base)

    ctx.step(f"4. the drift: a person changes the live Deployment by hand ({text}); the runner records the time the command returns")
    r = ctx.kubectl(*command)
    ts_injected, t0 = ctx.clock.utc_ms(), ctx.clock.now()
    ctx.check(f"the command exits 0 ({text})", r.rc == 0)
    if r.rc != 0:
        raise RuntimeError("the injection failed")
    emit(ctx, "drift_injected", ts_injected, {"kind": kind, "object": f"deployment/{APP}", "command": text}, app=APP)

    ctx.step(f"5. one row per second until the Deployment is the baseline again or {DRIFT_WINDOW} s have passed after the injection")
    rows = []
    try:
        corrected = sampler.sample_until(ctx, APP, base, t0, DRIFT_WINDOW, rows)
    except sampler.NotHeld as x:
        ctx.check("the injection took hold: the Deployment differed from the baseline in a sample, or changed before the first", False)
        raise RuntimeError(str(x))
    ctx.check("the injection took hold: the Deployment differed from the baseline in a sample, or changed before the first", lambda: sampler.took_hold(rows, base))
    run_id = conclusion = ts_manual = finding = None
    if corrected is None:
        ctx.step(f"6. the drift is still there after {DRIFT_WINDOW} s: a person corrects it, if the treatment has an action for that")
        ts_manual = ctx.clock.utc_ms()
        try:
            handle = drv.begin_correction(ctx, work)
        except NoManualCorrection as x:
            finding = f"the drift was not corrected within {DRIFT_WINDOW} s and the treatment has no action to correct it by hand: {x}"
            ctx.out(f"finding: {finding}")
            ts_manual = None
        else:
            emit(ctx, "manual_action", ts_manual, {"action": drv.manual_action})
            corrected = sampler.sample_until(ctx, APP, base, t0, (ctx.clock.now() - t0) + DRIFT_LIMIT, rows)
            ctx.check(f"the Deployment is the baseline again after the manual action (within {DRIFT_LIMIT} s)", corrected is not None)
            if corrected is None:
                raise RuntimeError("the manual action did not correct the drift")
            run_id = drv.end_correction(ctx, work, handle)
            conclusion = gh.wait_run(run_id)
            collect_ci(ctx, drv, gh, run_id, "run-manual-action")
            ctx.check("the run of the manual action ended with the conclusion success", conclusion == "success")
            drv.run_checks(ctx, run_id)
            ctx.check("the run built nothing: every image is reused", lambda: all(i["state"] == "reused" for i in all_images(ctx, "run-manual-action")))
            if ctx.failed:
                raise RuntimeError("the manual action did not go through")
    ctx.host_row("after-drift")
    ctx.check(f"the sampler has no gap of more than {sampler.MAX_GAP} s between two rows (the Deployment was looked at the whole time)", lambda: sampler.max_gap(rows) <= sampler.MAX_GAP)
    if corrected is not None:
        emit(ctx, "drift_corrected", corrected["utc"], {"call_ms": corrected["call_ms"], "seconds": corrected["seconds"]}, "kubernetes-api", APP)

    ctx.step("7. the events of the drift: the treatment's own records; the sequence must be ordered, and complete when the drift was corrected")
    reported = drv.collect_drift(ctx, work, APP, ts_injected, run_id, conclusion)
    r = ctx.events_py("clock-offset", *ctx.args, "--raw", ctx.path("clock.csv"))
    ctx.check("events.py clock-offset after the run: a non-empty interval", r.rc == 0)
    validate_events(ctx, complete=corrected is not None)
    tabulate(ctx, at_least=1 if corrected is not None else 0)
    ctx.check("main is where it was: a drift commits nothing to Git", lambda: work.commits_since(base_sha) == 0)
    if ctx.failed:
        raise RuntimeError("the events of the drift are not usable")
    reached = corrected is not None
    manual = [{"action": drv.manual_action, "ts": ts_manual}] if run_id is not None else []
    result = results.make(ctx.run_id, ctx.scenario, ctx.treatment, reported, reached, reached, sampler.service_kept(rows), manual, 0, 0, [finding] if finding else [])
    results.write(ctx.path("result.json"), result)
    ctx.out(f"result: class {result['class']}, reported {reported}, service kept {result['service_kept']}, {len(rows)} samples")
    return finish(ctx, drv, kube_before, 8)


def restore(ctx, drv, work, gh, change_sha, base_sha, base_tag, runs=True):
    """The stimulus is reverted (git revert, never forced) and the treatment follows main back: a stimulus that starts runs (`runs`) gives four commits on main, with the pipeline's tag commits, and
    one run that builds nothing; a manifest-only stimulus gives two, and no run."""
    revert_sha = work.revert(change_sha)
    ctx.save(REVERT_SHA=revert_sha)
    ctx.append_csv("state.csv", f"changed_commit,{change_sha}")
    ctx.append_csv("state.csv", f"revert_commit,{revert_sha}")
    if runs:
        run_id, conclusion = pipeline_run(ctx, drv, gh, revert_sha, "run-revert", "the revert")
        ctx.check("the run of the revert ended with the conclusion success", conclusion == "success")
        ctx.check("the run of the revert built nothing: the image of app1 is reused (state reused)", lambda: image_state(ctx, "run-revert")["state"] == "reused")
        ctx.check("main holds the sources of the baseline again (git diff of src/ is empty)", lambda: work.sources_equal(base_sha))
        ctx.check(f"main names the baseline dev tag of app1 again ({base_tag})", lambda: work.overlay_tag("app1") == base_tag)  # dev: the pipeline of the build writes the dev overlay
        ctx.check("main moved by exactly four commits: the change, the pipeline's tag commit, the revert, the pipeline's tag commit", lambda: work.commits_since(base_sha) == 4)
    else:
        ctx.check("main holds the manifests of the baseline again (git diff of apps/ is empty)", lambda: work.sources_equal(base_sha, "apps"))
        ctx.check("main moved by exactly two commits: the invalid change and its revert", lambda: work.commits_since(base_sha) == 2)
    final_sha = work.origin_main()
    drv.settle(ctx, work, final_sha, base_tag, operation=runs)
    ctx.check(f"{ctx.env} runs the baseline image of app1 with a complete rollout again", lambda: wait_until(ctx.clock, 180, lambda: observe.dep_tag(ctx, "app1") == base_tag and sampler.is_complete(sampler.read(ctx, "app1"))))
    ctx.append_csv("state.csv", f"final_tag_app1,{work.overlay_tag('app1')}")
    ctx.append_csv("state.csv", f"final_commit,{final_sha}")


def seconds_between(a, b):
    return round(E.parse_ts(b) - E.parse_ts(a), 1)


def event_ts(ctx, name):
    """The time of the first event `name` of the run, or None."""
    with open(ctx.events) as f:
        return next((json.loads(line)["ts"] for line in f if line.strip() and json.loads(line)["event"] == name), None)


def reports_note(ctx, since, window, what):
    """The notes of a fault: when the sync or the apply said it had finished and when the first signal of a fault came, in seconds after `since`; or that none came within the window."""
    notes = []
    for name, text in (("apply_finished", "the sync or the apply said it had finished"), ("fault_reported", "the first signal of a fault")):
        ts = event_ts(ctx, name)
        notes.append(f"{name}: {text} {seconds_between(since, ts)} s after {what}" if ts else f"{name}: none within the window of {window} s")
    return notes


def bad_image(ctx, drv, work, gh):
    """The scenario `bad-image`: a release that is built, verified and delivered and never becomes ready; the window is sampled, the report of the mechanism read, the change reverted."""
    kube_before = preflight(ctx, drv, work)
    base_sha, base_tag = start(ctx, drv, work)
    record_state(ctx, drv, work, base_sha, base_tag)
    ctx.append_csv("state.csv", f"bad_image_window_seconds,{BAD_IMAGE_WINDOW}")
    observe_start(ctx, drv)

    ctx.step(f"3. the baseline: the Deployment app1 of {ctx.env} as it is before the change")
    base = sampler.baseline(ctx, APP)

    ctx.step("4. the bad release: a source change of app1 that ends the process when LOG_LEVEL is debug; the pipeline's verification does not set it, the dev overlay does; the runner records the time the transfer returns")  # dev: the overlay the bad release reaches
    change_sha = work.commit_change(APP, ctx.run_id, BAD_MESSAGE, defect=True)
    ts_change = ctx.clock.utc_ms()
    ctx.save(CHANGE_SHA=change_sha)
    emit(ctx, "change_pushed", ts_change, {"commit": change_sha})
    ctx.out(f"committed to main: {change_sha}")
    files, lines = work.numstat(change_sha)

    ctx.step(f"5. the real {drv.workflow} run starts; the delivery moment is when the treatment starts to deliver")
    run_id = gh.find_run(drv.workflow, change_sha)
    ctx.check(f"the bad release started a run of {drv.workflow}", run_id is not None)
    if run_id is None:
        raise RuntimeError("no workflow run for the bad release")
    ts_delivery = drv.delivery_moment(ctx, work, change_sha, run_id)
    ctx.append_csv("state.csv", f"delivery_moment,{ts_delivery}")
    new_tag = work.overlay_tag(APP)
    ctx.check(f"main holds a new dev tag for app1 ({base_tag} -> {new_tag}) written by the pipeline", new_tag != base_tag)  # dev: the pipeline of the build writes the dev overlay

    ctx.step(f"6. one row per second for {BAD_IMAGE_WINDOW} s from the delivery moment; the run is looked at every {POLL_ROWS} rows without waiting for it")
    rows, finished = [], []

    def stop(row):
        if not finished and len(rows) % POLL_ROWS == 0:
            status, conclusion = gh.run_status(run_id)
            if status == "completed":
                finished.append((row["seconds"], conclusion))
        return row["state"] == "present" and row["tag"] == new_tag and sampler.is_complete(row)

    sampler.sample_window(ctx, APP, ctx.clock.now(), BAD_IMAGE_WINDOW, rows, stop)
    ctx.host_row("after-window")
    stuck = ctx.check("the release took hold: the Deployment names the new image and no sample is a complete rollout of it (a release that became ready is no bad release)", lambda: sampler.rollout_stuck(rows, new_tag))
    ctx.check(f"the sampler has no gap of more than {sampler.MAX_GAP} s between two rows (the Deployment was looked at the whole time)", lambda: sampler.max_gap(rows) <= sampler.MAX_GAP)
    if not stuck:
        raise RuntimeError("the bad release did not take hold as a rollout that never completes")
    if finished:
        conclusion = finished[0][1]
        ctx.out(f"the run completed {finished[0][0]:.0f} s into the window: {conclusion}")
    else:
        conclusion = gh.wait_run(run_id)
    collect_ci(ctx, drv, gh, run_id, "run-change")
    drv.run_checks(ctx, run_id)

    ctx.step("7. the events of the fault: the treatment's own records, the first signal of a fault, the clocks again; a chain without a signal is validated as not complete")
    failed_before = ctx.failed
    reported = drv.collect_fault(ctx, work, change_sha, run_id, ts_change, conclusion)
    r = ctx.events_py("clock-offset", *ctx.args, "--raw", ctx.path("clock.csv"))
    ctx.check("events.py clock-offset after the run: a non-empty interval", r.rc == 0)
    signalled = event_ts(ctx, "fault_reported") is not None
    validate_events(ctx, complete=signalled, why="the mechanism gave no signal of a fault within the window")
    tabulate(ctx, at_least=1)
    if ctx.failed != failed_before:
        raise RuntimeError("the events of the bad release are not usable")
    notes = reports_note(ctx, ts_delivery, BAD_IMAGE_WINDOW, "the delivery moment")
    last = rows[-1]
    reached = last["state"] == "present" and last["tag"] == new_tag and sampler.is_complete(last)
    result = results.make(ctx.run_id, BAD_IMAGE, ctx.treatment, reported, reached, False, sampler.service_kept(rows), [], files, lines, notes)
    results.write(ctx.path("result.json"), result)
    ctx.out(f"result: class {result['class']}, reported {reported}, service kept {result['service_kept']}, {len(rows)} samples")
    ctx.append_csv("state.csv", f"new_tag_app1,{new_tag}")

    ctx.step("8. the change is reverted (git revert): a second real run goes back to the old image, which exists; the treatment follows main back")
    restore(ctx, drv, work, gh, change_sha, base_sha, base_tag)
    ctx.host_row("after-revert")
    return finish(ctx, drv, kube_before, 9)


def invalid_manifest(ctx, drv, work, gh):
    """The scenario `invalid-manifest`: a manifest that the API server refuses is committed; nothing may change in the cluster. A treatment that does not start by itself is left alone for
    QUIET_SECONDS (a run that starts then fails the cell), then a person starts it."""
    kube_before = preflight(ctx, drv, work)
    base_sha, base_tag = start(ctx, drv, work)
    record_state(ctx, drv, work, base_sha, base_tag)
    ctx.append_csv("state.csv", f"invalid_manifest_window_seconds,{INVALID_MANIFEST_WINDOW}")
    observe_start(ctx, drv)

    ctx.step(f"3. the baseline: the Deployment app1 of {ctx.env} and the objects of {ctx.app_name('app1')} as they are before the commit")
    base = sampler.baseline(ctx, APP)
    before = observe.snapshot(ctx, APP)
    above = gh.latest_run_id(drv.workflow) if drv.person_starts else None

    ctx.step("4. the invalid commit: an imagePullPolicy that is none of Always, IfNotPresent, Never; it changes no source, no overlay and no workflow; the runner records the time the transfer returns")
    change_sha = work.commit_invalid(APP, ctx.run_id, INVALID_MESSAGE)
    ts_change, t0 = ctx.clock.utc_ms(), ctx.clock.now()
    ctx.save(CHANGE_SHA=change_sha, CHANGE_RUNS=0)
    emit(ctx, "change_pushed", ts_change, {"commit": change_sha})
    ctx.out(f"committed to main: {change_sha}")
    files, lines = work.numstat(change_sha)

    rows, manual, run_id, conclusion = [], [], None, None
    if drv.person_starts:
        ctx.step(f"5. nothing starts by itself: the Deployment is sampled for {QUIET_SECONDS} s, no run may start; then a person starts the delivery and the window of {INVALID_MANIFEST_WINDOW} s begins")
        sampler.sample_window(ctx, APP, t0, QUIET_SECONDS, rows)
        started = gh.latest_run_id(drv.workflow) != above
        ctx.check(f"no run of {drv.workflow} started by itself for a commit that changes no source, no overlay and no workflow", not started)
        if started:
            raise RuntimeError("a run started by itself: the treatment is not as the design assumes")
        ts_manual = ctx.clock.utc_ms()
        handle = drv.begin_correction(ctx, work)
        emit(ctx, "manual_action", ts_manual, {"action": drv.manual_action})
        manual = [{"action": drv.manual_action, "ts": ts_manual}]
        sampler.sample_window(ctx, APP, t0, (ctx.clock.now() - t0) + INVALID_MANIFEST_WINDOW, rows)
        run_id = drv.end_correction(ctx, work, handle)
        conclusion = gh.wait_run(run_id)
        collect_ci(ctx, drv, gh, run_id, "run-dispatch")
        drv.run_checks(ctx, run_id)
        ts_since = ts_manual
    else:
        ctx.step(f"5. the delivery moment is when the treatment notices the commit; then one row per second for {INVALID_MANIFEST_WINDOW} s")
        ts_delivery = drv.delivery_moment(ctx, work, change_sha, None)
        ctx.append_csv("state.csv", f"delivery_moment,{ts_delivery}")
        sampler.sample_window(ctx, APP, ctx.clock.now(), INVALID_MANIFEST_WINDOW, rows)
        ts_since = ts_delivery
    ctx.host_row("after-window")
    ctx.check(f"the sampler has no gap of more than {sampler.MAX_GAP} s between two rows (the Deployment was looked at the whole time)", lambda: sampler.max_gap(rows) <= sampler.MAX_GAP)
    after = observe.snapshot(ctx, APP)
    changed = observe.snapshot_changes(before, after)
    unchanged = not changed and sampler.held_baseline(rows, base)

    ctx.step("6. the events of the fault: the treatment's own records and the report of the refusal; the clocks again")
    failed_before = ctx.failed
    dispatched = {"event": "workflow_dispatch"} if drv.person_starts else {}
    reported = drv.collect_fault(ctx, work, change_sha, run_id, ts_change, conclusion, **dispatched)
    r = ctx.events_py("clock-offset", *ctx.args, "--raw", ctx.path("clock.csv"))
    ctx.check("events.py clock-offset after the run: a non-empty interval", r.rc == 0)
    signalled = event_ts(ctx, "fault_reported") is not None
    validate_events(ctx, complete=signalled, why="the mechanism gave no signal of a fault within the window")
    tabulate(ctx, at_least=1)
    if ctx.failed != failed_before:
        raise RuntimeError("the events of the invalid commit are not usable")
    notes = reports_note(ctx, ts_since, INVALID_MANIFEST_WINDOW, "the start of the window")
    if changed:
        notes.append(f"the cluster changed although the manifest is invalid: {', '.join(changed)}")
    elif not unchanged:
        notes.append("the Deployment of the baseline was not the same in every sample")
    result = results.make(ctx.run_id, INVALID_MANIFEST, ctx.treatment, reported, False, unchanged, sampler.service_kept(rows), manual, files, lines, notes)
    results.write(ctx.path("result.json"), result)
    ctx.out(f"result: class {result['class']}, reported {reported}, unchanged {unchanged}, service kept {result['service_kept']}, {len(rows)} samples")

    ctx.step("7. the commit is reverted (git revert): no run starts; the treatment follows main back")
    restore(ctx, drv, work, gh, change_sha, base_sha, base_tag, runs=False)
    ctx.host_row("after-revert")
    return finish(ctx, drv, kube_before, 8)


def api_outage(ctx, drv, work, gh):
    """The scenario `api-outage`: an ordinary change is delivered and the control plane of the cluster is paused when the treatment starts to deliver it; the worker nodes, and what runs on them, go on."""
    kube_before = preflight(ctx, drv, work)
    base_sha, base_tag = start(ctx, drv, work)
    record_state(ctx, drv, work, base_sha, base_tag)
    for k, v in (("outage_seconds", OUTAGE_SECONDS), ("outage_recovery_seconds", OUTAGE_RECOVERY)):
        ctx.append_csv("state.csv", f"{k},{v}")
    observe_start(ctx, drv)

    ctx.step(f"3. the baseline: the Deployment app1 of {ctx.env} as it is before the change")
    sampler.baseline(ctx, APP)

    ctx.step("4. the change: a source change of app1 is committed to main; the runner records the time the transfer returns")
    change_sha = work.commit_change(APP, ctx.run_id, CHANGE_MESSAGE)
    ts_change = ctx.clock.utc_ms()
    ctx.save(CHANGE_SHA=change_sha)
    emit(ctx, "change_pushed", ts_change, {"commit": change_sha})
    ctx.out(f"committed to main: {change_sha}")
    files, lines = work.numstat(change_sha)

    ctx.step(f"5. the real {drv.workflow} run starts; at the delivery moment the control plane of the cluster is paused for {OUTAGE_SECONDS} s")
    run_id = gh.find_run(drv.workflow, change_sha)
    ctx.check(f"the change started a run of {drv.workflow}", run_id is not None)
    if run_id is None:
        raise RuntimeError("no workflow run for the change")
    ts_delivery = drv.delivery_moment(ctx, work, change_sha, run_id)
    ctx.append_csv("state.csv", f"delivery_moment,{ts_delivery}")
    new_tag = work.overlay_tag(APP)
    ctx.check(f"main holds a new dev tag for app1 ({base_tag} -> {new_tag}) written by the pipeline", new_tag != base_tag)  # dev: the pipeline of the build writes the dev overlay
    ts_paused, container = drv.pause_cluster(ctx)
    ctx.save(PAUSED=container)
    emit(ctx, "outage_started", ts_paused, {"seconds": OUTAGE_SECONDS, "container": container})
    try:
        ctx.clock.sleep(OUTAGE_SECONDS)
    finally:
        ts_resumed = drv.resume_cluster(ctx, container)
        ctx.save(PAUSED="")
    emit(ctx, "outage_ended", ts_resumed, {"seconds": OUTAGE_SECONDS, "container": container})
    t_resume = ctx.clock.now()

    ctx.step(f"6. the API answers again (within {OUTAGE_RECOVERY} s); the run of the change is read; a person dispatches again if it went red")
    ready = wait_until(ctx.clock, OUTAGE_RECOVERY, lambda: drv.api_ready(ctx), interval=2)
    ctx.check(f"the API server answers readyz within {OUTAGE_RECOVERY} s of the resume", ready)
    if not ready:
        raise RuntimeError("the API server did not come back")
    status, conclusion = gh.run_status(run_id)
    if status != "completed":
        conclusion = gh.wait_run(run_id)
    handle = ts_manual = finding = None
    manual = []
    if conclusion != "success":
        ts_manual = ctx.clock.utc_ms()
        try:
            handle = drv.begin_correction(ctx, work)
        except NoManualCorrection as x:
            finding = f"not recovered: the first run of the delivery was {conclusion} during the outage and the treatment has no action to deliver again: {x}"
            ctx.out(f"finding: {finding}")
        else:
            emit(ctx, "manual_action", ts_manual, {"action": drv.manual_action})
            manual = [{"action": drv.manual_action, "ts": ts_manual}]

    ctx.step(f"7. one row per second until the changed image runs with a complete rollout, or {OUTAGE_RECOVERY} s after the resume")
    rows = []
    done = sampler.sample_window(ctx, APP, t_resume, OUTAGE_RECOVERY, rows, lambda row: row["state"] == "present" and row["tag"] == new_tag and sampler.is_complete(row))
    ctx.host_row("after-window")
    ctx.check(f"the sampler has no gap of more than {sampler.MAX_GAP} s between two rows (the Deployment was looked at the whole time)", lambda: sampler.max_gap(rows) <= sampler.MAX_GAP)
    notes = [finding] if finding else []
    if done is None and not finding:
        notes.append(f"not recovered: the changed image did not run with a complete rollout within {OUTAGE_RECOVERY} s of the resume")
    retry_run = None
    if handle is not None:
        retry_run = drv.end_correction(ctx, work, handle)
        retry = gh.wait_run(retry_run)
        collect_ci(ctx, drv, gh, retry_run, "run-retry")
        ctx.check("the run of the new dispatch ended with the conclusion success", retry == "success")
    collect_ci(ctx, drv, gh, run_id, "run-change")

    ctx.step("8. the events of the outage: the treatment's records, the pods, the pause, the clocks again; the sequence must be ordered, and complete when the change was delivered")
    failed_before = ctx.failed
    window = (event_ts(ctx, "outage_started"), event_ts(ctx, "outage_ended"))
    if retry_run is not None:
        reported = drv.collect_retry(ctx, work, change_sha, run_id, retry_run, ts_change, new_tag)
    elif conclusion != "success":
        reported = drv.collect_fault(ctx, work, change_sha, run_id, ts_change, conclusion)
    else:
        drv.collect(ctx, work, change_sha, run_id, ts_change, new_tag, gaps=window)
        reported = drv.reported(ctx, conclusion)
    r = ctx.events_py("clock-offset", *ctx.args, "--raw", ctx.path("clock.csv"))
    ctx.check("events.py clock-offset after the run: a non-empty interval", r.rc == 0)
    validate_events(ctx, complete=done is not None, why="the changed image did not run with a complete rollout")
    tabulate(ctx, at_least=1 if done is not None else 0)
    if ctx.failed != failed_before:
        raise RuntimeError("the events of the outage are not usable")
    result = results.make(ctx.run_id, API_OUTAGE, ctx.treatment, reported, done is not None, False, sampler.service_kept(rows), manual, files, lines, notes)
    results.write(ctx.path("result.json"), result)
    ctx.out(f"result: class {result['class']}, reported {reported}, service kept {result['service_kept']}, {len(rows)} samples")
    ctx.append_csv("state.csv", f"new_tag_app1,{new_tag}")

    ctx.step("9. the change is reverted (git revert): a second real run goes back to the old image, which exists; the treatment follows main back")
    restore(ctx, drv, work, gh, change_sha, base_sha, base_tag)
    ctx.host_row("after-revert")
    return finish(ctx, drv, kube_before, 10)


def bring_up_prepared(ctx, drv, work, prep_sha):
    """The environment, built AFTER the preparation is published: the baseline is the lagging state."""
    ctx.step(f"2. the environment: built from the PREPARED state, so that the baseline is the lagging one ({ctx.cluster} and what the treatment needs of it)")
    drv.bring_up(ctx, work)
    drv.deploy_baseline(ctx, work, prep_sha)
    drv.connect(ctx)
    if ctx.failed:
        raise RuntimeError("the environment could not be brought up from the prepared state")


def promotion_plan(ctx, work, source, target):
    """What the workflow will do to the prepared state: the plan of `promote.py --dry-run` on the clone (it writes nothing); [(application, old tag, new tag)]."""
    script = os.path.join(work.dir, "scripts", "promote", "promote.py")
    r = ctx.sh.run([sys.executable, script, "--from", source, "--to", target, "--all", "--dry-run"], cwd=work.dir, timeout=120)
    if r.rc != 0:
        raise Refused(f"the plan of the promotion could not be made (exit {r.rc}): {r.err.strip()[:200]}")
    return [(m.group(1), m.group(3), m.group(4)) for m in PLAN_CHANGE.finditer(r.out)]


def registry_has(ctx, app, tag):
    """The tag exists in the registry: True or False; any other answer of the registry is an error, never a guess."""
    r = ctx.sh.run(["bash", os.path.join(ctx.repo, "scripts", "images", "registry-exists.sh"), app, tag], timeout=120)
    if r.rc not in (0, 1):
        raise RuntimeError(f"the registry could not say whether {app}:{tag} exists (exit {r.rc}): {r.err.strip()[:200]}")
    return r.rc == 0


def promotion(ctx, drv, work, gh):
    """The scenario `promotion`: raises Refused before anything is published, and any other exception after (the caller then aborts). The class is needs-action by construction: the data are the time
    and the actions of a person (one for the treatment whose workflow commits, two for the one whose workflow opens a pull request)."""
    source, target, app, lag = PROMOTION_SOURCE, ctx.env, PROMOTION_LAG_APP, PROMOTION_LAG_TAG
    kube_before = preflight(ctx, drv, work)
    drv.promotion_preflight(ctx)
    if ctx.failed:
        raise Refused("the pre-flight of the promotion failed: nothing was changed")

    ctx.step(f"1. the lagging baseline: the {target} tag of {app} is set to {lag} by one commit of the runner; what is checked before it is published")
    work.clone()
    base_sha, base_tree = work.head(), work.tree_of("main")
    branch = drv.base_branch(ctx)
    dev_tags = {a: work.overlay_tag(a, source) for a in ALL_APPS}
    for a in ALL_APPS:
        if work.overlay_tag(a, target) != dev_tags[a]:
            raise Refused(f"{a} in {target} is not on the tag of {source} ({work.overlay_tag(a, target)} against {dev_tags[a]}): the promotion would change more than the preparation and the run could not end with "
                          "the tree it began with (the promotion has nothing to undo)")
    if lag == dev_tags[app]:
        raise Refused(f"the lagging tag {lag} is the tag of {source} for {app}: it differs from nothing, the promotion would have nothing to promote")
    for tag, what in ((lag, "the lagging"), (dev_tags[app], "the promoted")):
        if not registry_has(ctx, app, tag):
            raise Refused(f"{what} tag {tag} of {app} does not exist in the registry: the environment could not run it")
    prep_sha = work.commit_lag(PROMOTION_LAG_APP, ctx.env, PROMOTION_LAG_TAG, LAG_MESSAGE, branch)
    overlay = f"apps/{app}/overlays/{target}/kustomization.yaml"
    ctx.check(f"the preparation changes one file ({overlay}) and two lines", lambda: work.changed_files(prep_sha) == [overlay] and work.numstat(prep_sha) == (1, 2))
    plan = promotion_plan(ctx, work, source, target)
    ctx.check(f"the plan of the promotion from the prepared state is exactly one change: {app} {lag} -> {dev_tags[app]}", plan == [(app, lag, dev_tags[app])])
    if ctx.failed:
        raise Refused("the preparation is not what the promotion needs: nothing was published")
    ref = branch or "main"
    ctx.save(BASE_SHA=base_sha, BASE_TREE=base_tree, PREP_SHA=prep_sha, PREP_BRANCH=branch or "")
    work.publish_lag(branch)
    ctx.check(f"the preparation is published ({ref} moved by one commit) and {ref} names {lag} for {app} in {target}", lambda: work.commits_since(base_sha, ref) == 1 and work.overlay_tag(app, target, ref) == lag)
    if ctx.failed:
        raise RuntimeError("the preparation was not published as it was made")

    bring_up_prepared(ctx, drv, work, prep_sha)
    uids = {a: observe.pod_uids(ctx, a) for a in PROMOTION_KEPT}
    record_state(ctx, drv, work, base_sha, work.overlay_tag("app1", target, ref))
    for line in (f"preparation_commit,{prep_sha}", f"lag_app,{app}", f"lag_tag,{lag}", f"promoted_tag,{dev_tags[app]}"):
        ctx.append_csv("state.csv", line)
    if branch:
        ctx.append_csv("state.csv", f"base_branch,{branch}")
    ctx.check(f"{target} runs the lagging tag of {app} ({lag}): the baseline is the prepared state", lambda: observe.dep_tag(ctx, app) == lag)
    if ctx.failed:
        raise RuntimeError("the baseline is not the prepared state")
    observe_start(ctx, drv, what="the promotion", n=3)

    ctx.step(f"4. the promotion: a person dispatches the promotion workflow ({source} to {target}, every application){', and merges its pull request' if drv.promotion_commits == 3 else ''}; the runner records the time before each action")
    action = f"dispatch of {drv.promotion_workflow} on {ref}"
    ts_action = ctx.clock.utc_ms()
    run_id = drv.promote_dispatch(ctx, work, branch, source, target, "all")
    emit(ctx, "manual_action", ts_action, {"action": action})
    ctx.out(f"the action: {action}")
    promo = drv.promote_handoff(ctx, work, branch, run_id)
    actions = [{"action": action, "ts": ts_action}] + ([{"action": promo["action"], "ts": promo["ts"]}] if promo else [])

    ctx.step(f"5. the real {drv.promotion_workflow} run: collected; what the promotion did to Git is checked before anything of it is read")
    conclusion = gh.wait_run(run_id)
    collect_ci(ctx, drv, gh, run_id, "run-promotion", images=False, job=drv.promotion_job)
    ctx.check("the run ended with the conclusion success", conclusion == "success")
    drv.promotion_checks(ctx, run_id)
    commit = drv.promotion_commit(ctx, work, prep_sha, promo)
    n = drv.promotion_commits
    ctx.check(f"{ref} moved by exactly {NUMBER_WORDS[n]} commits above the base: the preparation and what the promotion made", lambda: work.commits_since(base_sha, ref) == n)
    if branch:
        ctx.check("main is where it was: the base branch of the run took everything", lambda: work.commits_since(base_sha) == 0)
    ctx.check(f"{ref} holds the tree it held before the run: the promotion undid the preparation", lambda: work.tree_of(ref) == base_tree)
    ctx.check(f"the commit of the promotion changes the same one file and two lines as the preparation ({overlay})", lambda: work.changed_files(commit) == [overlay] and work.numstat(commit) == (1, 2))
    ctx.check("the commit of the promotion is the bot's, not a person's", lambda: work.author(commit) == "github-actions[bot]")
    if ctx.failed:
        raise RuntimeError("the promotion did not go as a promotion must")

    ctx.step("6. the events of the promotion: the treatment's records, the pods, the clocks again; the sequence must be complete and ordered")
    failed_before = ctx.failed
    drv.collect_promotion(ctx, work, run_id, ts_action, promo, commit, app, dev_tags[app])
    r = ctx.events_py("clock-offset", *ctx.args, "--raw", ctx.path("clock.csv"))
    ctx.check("events.py clock-offset after the run: a non-empty interval", r.rc == 0)
    validate_events(ctx)
    tabulate(ctx)
    ctx.append_csv("state.csv", f"promotion_commit,{commit}")
    if promo:
        ctx.append_csv("state.csv", f"pull_request,{promo['number']}")
        ctx.append_csv("state.csv", f"merge_commit,{promo['commit']}")
    ctx.host_row("after-sync")
    if event_ts(ctx, "all_ready"):
        took = seconds_between(ts_action, event_ts(ctx, "all_ready"))
        ctx.check(f"{app} was Ready {PROMOTION_READY_LIMIT} s after the request at the latest (it was {took} s)", took <= PROMOTION_READY_LIMIT)
    kept = all(observe.pod_uids(ctx, a) == uids[a] for a in PROMOTION_KEPT)
    reached = ctx.failed == failed_before and observe.dep_tag(ctx, app) == dev_tags[app]
    if ctx.failed:
        raise RuntimeError("the events of the promotion are not usable")
    files, lines = work.numstat(commit)
    result = results.make(ctx.run_id, PROMOTION, ctx.treatment, drv.reported(ctx, conclusion), reached, False, kept, actions, files, lines)
    results.write(ctx.path("result.json"), result)
    ctx.check("result.json is written and its class is needs-action (reached after the action of a person)", result["class"] == "needs-action")
    ctx.check(f"{target} runs the tag of {source} for {app} ({dev_tags[app]}): the promotion reached its goal", reached)
    ctx.check(f"the applications that were not promoted were not restarted by the promotion ({' and '.join(PROMOTION_KEPT)}: the pods are the same)", kept)

    ctx.step(f"7. what the run created in the repository is removed: {'the base branch and the branch of the pull request' if branch else 'nothing is left on main: the tree is the one before'}; the cluster is removed right after")
    drv.promotion_cleanup(ctx, work, branch, promo)
    if branch:
        work.delete_promotion_branch(branch)
        ctx.save(PREP_BRANCH_DELETED=1)
        ctx.check("the base branch is deleted and main is where it was", lambda: work.branch_head(branch) is None and work.commits_since(base_sha) == 0)
    ctx.check("main holds the tree it held before the run", lambda: work.tree_of("main") == base_tree)
    return finish(ctx, drv, kube_before, 8)


def abort_promotion(ctx, drv, work, gh):
    """Best effort, after any failure or on request: what the run may have left in the repository is put back (main: the preparation is reverted when the tree is not the one before; the base branch
    of a pull run is deleted), then the treatment removes what it created."""
    st = ctx.load_state()
    cloned = os.path.isdir(os.path.join(work.dir, ".git"))
    failed = False
    if st.get("PREP_SHA") and cloned:
        branch = st.get("PREP_BRANCH")
        if branch:
            if work.branch_head(branch):
                ctx.out(f"abort: the base branch {branch} is deleted (main was never touched)")
                work.delete_promotion_branch(branch)
        elif work.tree_of("main") != st.get("BASE_TREE"):
            ctx.out(f"abort: main does not hold the tree it held before the run: the preparation {st['PREP_SHA']} is reverted")
            try:
                work.revert(st["PREP_SHA"])
            except RuntimeError as x:
                ctx.out(f"abort: the preparation could not be reverted ({x}): main must be put back by hand")
                failed = True
    drv.abort(ctx)
    if os.path.isfile(ctx.state_file):
        os.remove(ctx.state_file)
    ctx.out("abort: the cluster and everything the run created are removed")
    return 1 if failed else 0


def abort(ctx, drv, work, gh):
    """Best effort, after any failure or on request: a paused node is unpaused first, the change is reverted if it is still on main, and what the run created on the host is removed."""
    st = ctx.load_state()
    if st.get("PAUSED"):
        ctx.out(f"abort: the node {st['PAUSED']} is paused: it is unpaused first")
        drv.resume_cluster(ctx, st["PAUSED"])
    branch = st.get("CHANGE_BRANCH", "main")
    if st.get("CHANGE_SHA") and branch != "main" and not st.get("BRANCH_DELETED") and os.path.isdir(os.path.join(work.dir, ".git")):
        if work.branch_head(branch):
            ctx.out(f"abort: the branch {branch} of the synthetic applications is deleted (main was never touched)")
            work.delete_branch(branch)
    elif st.get("CHANGE_SHA") and not st.get("REVERT_SHA") and os.path.isdir(os.path.join(work.dir, ".git")):
        ctx.out(f"abort: the change {st['CHANGE_SHA']} is reverted so that main holds what it held before")
        revert = work.revert(st["CHANGE_SHA"])
        run_id = gh.find_run(drv.workflow, revert) if st.get("CHANGE_RUNS") != "0" else None
        if run_id:
            ctx.out(f"abort: the run of the revert ended: {gh.wait_run(run_id)}")
    drv.abort(ctx)
    if os.path.isfile(ctx.state_file):
        os.remove(ctx.state_file)
    ctx.out("abort: the cluster and everything the run created are removed")
    return 0


# -- bootstrap (spec 013f)
def node_image_cached(ctx):
    """'yes' when Docker already holds the pinned node image of kind (the one image a bootstrap does not have to pull), else 'no'."""
    with open(os.path.join(REPO, "versions.env")) as f:
        image = next(line.partition("=")[2].strip() for line in f if line.startswith("KIND_NODE_IMAGE="))
    return "yes" if ctx.sh.run(["docker", "image", "inspect", image], timeout=60).rc == 0 else "no"


def empty_host(ctx, drv, work):
    """Nothing listens where the cluster will, the learning cluster is stopped, and the run has a fresh directory and an empty HOME of its own. Returns the HOME."""
    ctx.step("1. the host is empty for this run: the ports of the cluster are free, the learning cluster is stopped, a fresh directory for the clone and an empty HOME")
    drv.bootstrap_preflight(ctx)
    ctx.check("no container of the learning cluster `girus` is running", lambda: "girus" not in ctx.sh.run(["docker", "ps", "--format", "{{.Names}}"], timeout=60).out)
    busy = [p for p in bootstrap.PORTS if bootstrap.port_busy(p)]
    ctx.check(f"nothing listens on the ports the cluster publishes on the loopback ({', '.join(map(str, bootstrap.PORTS))}; busy: {', '.join(map(str, busy)) or 'none'})", not busy)
    fresh, home = os.path.join(ctx.work, "fresh"), os.path.join(ctx.work, "home")
    for d in (fresh, home):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    bootstrap.seed_home(home)
    work.dir = os.path.join(fresh, drv.github_repo.rsplit("/", 1)[1])
    ctx.kube_dir = bootstrap.clone_kube_dir(work.dir)
    ctx.kubeconfig = os.path.join(ctx.kube_dir, f"{ctx.cluster}.kubeconfig")
    if ctx.failed:
        raise Refused("the host is not empty: nothing was changed")
    return home


def documented_in(path, treatment):
    if not os.path.isfile(path):
        return None
    with open(path) as f:
        return bootstrap.documented(f.read(), treatment)


def bootstrap_scenario(ctx, drv, work, gh):
    """The scenario `bootstrap` (spec 013f): from a fresh clone, the documented commands of the treatment, timed, until the baseline holds. A person runs every command: the class of a run that
    reaches the baseline is needs-action."""
    kube_before = preflight(ctx, drv, work)
    home = empty_host(ctx, drv, work)
    runs = []
    steps = drv.bootstrap_steps(ctx, work, home, runs)
    cached = node_image_cached(ctx)
    if drv.one_time:
        with open(ctx.path("one-time.csv"), "w", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["command", "when"])
            w.writerows(drv.one_time)

    ctx.step("2. the documented commands of the treatment from a fresh clone, each one timed; the cluster is looked at every 10 s while they run")
    t0 = ctx.clock.now()
    rows = bootstrap.run_steps(ctx, steps[:1], t0, number=1)
    ctx.check(f"`{steps[0].command}` exits 0", rows[0]["exit_code"] == 0)
    if ctx.failed:
        raise Refused("the repository could not be cloned")
    clone_sha = work.head()
    ctx.save(BASE_SHA=clone_sha)
    ctx.check("docs/bootstrap.md of the cloned commit names exactly the commands that are run, in order",
              documented_in(os.path.join(work.dir, "docs", "bootstrap.md"), ctx.treatment) == [s.command for s in steps])
    ctx.check("the fresh clone holds no tool yet", not os.path.exists(os.path.join(work.dir, ".tools", "bin")))
    if ctx.failed:
        raise Refused("the clone does not document what would be run")

    sampler_ = bootstrap.Sampler(ctx, drv.apps, t0)
    sampler_.start()
    try:
        rows += bootstrap.run_steps(ctx, steps[1:], t0, number=2)
    finally:
        sampler_.stop()
    for r in rows[1:]:
        ctx.check(f"`{r['command']}` exits 0 ({r['seconds']} s)", r["exit_code"] == 0)
    ran_all = len(rows) == len(steps) and all(r["exit_code"] == 0 for r in rows)

    ctx.step("3. the baseline: every condition, after the last command")
    if ran_all:
        held = wait_until(ctx.clock, BASELINE_LIMIT, lambda: all(sampler_.take().values()), bootstrap.SAMPLE_INTERVAL)
    else:
        sampler_.take()
        held = False
    ctx.check(f"every condition of the baseline holds after the last command, within {BASELINE_LIMIT} s ({', '.join(bootstrap.CONDITIONS)})", held)
    ttb = bootstrap.time_to_baseline(sampler_.rows) if held else None
    if len(rows) > 1:
        tools = [t for t in ("kind", "kubectl", "kustomize") if not os.path.isfile(os.path.join(work.dir, ".tools", "bin", t))]
        ctx.check(f"kind, kubectl and kustomize are in the .tools/bin of the clone, installed by its command (missing: {', '.join(tools) or 'none'})", not tools)
    ctx.check("main has no new commit: the bootstrap committed nothing", lambda: work.origin_main() == clone_sha)

    ctx.check("the kubeconfig seeded in the empty HOME is unchanged: no command wrote the default one", lambda: bootstrap.seeded_unchanged(home))
    if held:
        def listed():
            found = bootstrap.workloads(ctx)
            with open(ctx.path("workloads.csv"), "w", newline="") as f:
                w = csv.writer(f, lineterminator="\n")
                w.writerow(["namespace", "kind", "name", "images", "desired", "ready"])
                w.writerows(found)
            return found

        ctx.check("the workloads of the cluster are listed with their images", listed)
        ctx.check("the Grafana admin password of the cluster is in no file of the evidence or of the run's directory", lambda: bootstrap.password_absent(ctx, (ctx.evid, ctx.work)))
    for name, workflow, run_id, conclusion in runs:
        job, images = drv.bootstrap_job(ctx, name)
        ctx.check(f"the CI evidence of the run of {workflow} is collected", lambda: collect_ci(ctx, drv, gh, run_id, f"run-{name}", images=images, job=job))
        if images and conclusion == "success":
            ctx.check(f"{workflow} built nothing: every image is reused", lambda: all(i["state"] == "reused" for i in all_images(ctx, f"run-{name}")))
    ctx.host_row("after")

    with open(ctx.path("state.csv"), "w") as f:
        f.write("what,value\n")
        for what, value in (("treatment", ctx.treatment), ("variant", getattr(drv, "variant", "") or ""), ("clone_commit", clone_sha), ("node_image_cached", cached),
                            ("time_to_baseline_s", "" if ttb is None else ttb), ("steps_total_s", round(rows[-1]["start_s"] + rows[-1]["seconds"], 1))):
            f.write(f"{what},{value}\n")
    result = results.make(ctx.run_id, BOOTSTRAP, ctx.treatment, "success" if ran_all else "failure", held, False, None,
                          [{"action": r["command"], "ts": r["start_utc"]} for r in rows], 0, 0)
    results.write(ctx.path("result.json"), result)
    ctx.out(f"result: {result['class']}; time to the baseline: {'not reached' if ttb is None else f'{ttb} s'}")
    return finish(ctx, drv, kube_before, n=4)


SCENARIOS = {BOOTSTRAP: (bootstrap_scenario, abort), NAME: (run, abort), ROLLBACK: (rollback, abort), FIRST_DEPLOY: (first_deploy, abort), BAD_IMAGE: (bad_image, abort), INVALID_MANIFEST: (invalid_manifest, abort), API_OUTAGE: (api_outage, abort), PROMOTION: (promotion, abort_promotion)}
SCENARIOS.update({name: (functools.partial(first_deploy, scenario=name, synthetic_apps=count), abort) for name, count in SCALE_SYNTHETIC.items()})
SCENARIOS.update({f"drift-{k}": (functools.partial(drift, kind=k), abort) for k in DRIFT_KINDS})
