"""Scenarios of the validation matrix (spec 013). A scenario is a function of the context, a driver and the work clone; it never names a treatment: what differs is in the driver.

`run` (the scenario `incremental-change`, 013a): one source change of app1 is committed to main, the real pipeline runs, the treatment delivers it, the events of the run are collected and
validated, and then the change is reverted (a second real run: the old image exists, nothing is built) so that main holds the sources and the dev tags it held before.

`rollback` (013b): the same change is delivered and verified without being measured; the stimulus is its `git revert`, measured with the chain of a change.

`first_deploy` (013b): an empty environment with the delivery mechanism and no application; the stimulus is the action of a person that deploys the applications.

`drift` (013b): a person changes the live Deployment of app1 by hand (scale, edit, delete); a sampler reads it every second until it is the baseline again or the window ends; if it is still
different a person corrects it, when the treatment has an action for that. Nothing is committed to Git.

The stages (`preflight`, `start`, `record_state`, `observe_start`, `finish`) are the only place the scenarios get their environment from.
"""
import functools
import json
import os
import tempfile

from xp import observe, results, sampler
from xp.core import NoManualCorrection, Refused, clean_tree, host_quiet, real_kube_sha, wait_until

NAME = "incremental-change"
ROLLBACK = "rollback"
FIRST_DEPLOY = "first-deploy"
DRIFT_KINDS = ("scale", "edit", "delete")
DRIFT_WINDOW = 240
DRIFT_LIMIT = 300
APP = "app1"
CHANGE_MESSAGE = "test(013a): a source change of app1 for the timing events of the incremental-change scenario (the same run reverts it)"
OTHERS = ("app2", "php-web-app")
ALL_APPS = ("app1", "app2", "php-web-app")


def clock_agrees(ctx):
    """The samples of the Date header of GitHub have a common interval: the host's clock has no step and no drift while they are taken."""
    with tempfile.TemporaryDirectory() as d:
        r = ctx.events_py("clock-offset", "--file", os.path.join(d, "x.jsonl"), "--run-id", "preflight", "--scenario", ctx.scenario, "--treatment", ctx.treatment)
    return r.rc == 0


def collect_ci(ctx, drv, gh, run_id, label, images=True):
    args = [os.path.join(ctx.repo, "scripts", "evidence", "collect-ci-run.sh"), drv.github_repo, str(run_id), label, ctx.path("ci"), "--log", drv.log_job]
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
    args = ["emit", *ctx.args, "--event", event, "--source", source, "--env", "dev", "--ts", ts, "--detail", json.dumps(detail)]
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
        ctx.step(drv.empty_step)
        drv.bring_up(ctx, work)
        drv.connect(ctx)
        base_tag = work.overlay_tag("app1")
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
        ctx.check("no KIND cluster dev-cluster is left", lambda: drv.no_clusters(ctx))
    ctx.check("the user's own kubeconfig file is byte-identical (the cluster used its own kubeconfig file)", real_kube_sha() == kube_before)
    ctx.out(f"== run: {ctx.checks} checks, {ctx.failed} failed")
    return 0 if ctx.failed == 0 else 1


def validate_events(ctx, complete=True):
    r = ctx.events_py("validate", "events.jsonl", *(["--complete"] if complete else []), cwd=ctx.evid)
    with open(ctx.path("validate.txt"), "w") as f:
        f.write(r.out + r.err)
    ctx.out((r.out + r.err).strip())
    if complete:
        ctx.check("events.py validate --complete: every event of the chain, ordered (no event provably before its cause)", r.rc == 0)
    else:
        ctx.check("events.py validate: every event well formed and ordered (no event provably before its cause); the chain is not complete because the drift was not corrected", r.rc == 0)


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
    r = ctx.events_py("emit", *ctx.args, "--event", "change_pushed", "--source", "harness", "--env", "dev", "--ts", ts_change, "--detail", json.dumps({"commit": change_sha}))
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
    ctx.check(f"main holds a new dev tag for app1 ({base_tag} -> {new_tag}) written by the pipeline", lambda: new_tag != base_tag and new_tag == image_state(ctx, "run-change")["tag"])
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
    ctx.check(f"main names the baseline dev tag of app1 again ({base_tag})", lambda: work.overlay_tag("app1") == base_tag)
    ctx.check("main moved by exactly four commits: the change, the pipeline's tag commit, the revert, the pipeline's tag commit", lambda: work.commits_since(base_sha) == 4)
    final_sha = work.origin_main()
    drv.settle(ctx, work, final_sha, base_tag)
    ctx.check("dev runs the baseline image of app1 again", lambda: observe.dep_tag(ctx, "app1") == base_tag)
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
    ctx.check(f"main holds a new dev tag for app1 ({base_tag} -> {new_tag}) written by the pipeline", lambda: new_tag != base_tag and new_tag == image_state(ctx, "run-change")["tag"])
    ctx.check("main moved by exactly two commits: the change and the pipeline's tag commit", lambda: work.commits_since(base_sha) == 2)
    ctx.append_csv("state.csv", f"new_tag_app1,{new_tag}")
    drv.await_delivered(ctx, work, work.origin_main(), new_tag)
    ctx.check(f"dev runs the changed image of app1 ({new_tag}) with a complete rollout", lambda: wait_until(ctx.clock, 180, lambda: observe.dep_tag(ctx, "app1") == new_tag and sampler.is_complete(sampler.read(ctx, "app1"))))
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
    ctx.check(f"main names the baseline dev tag of app1 again ({base_tag})", lambda: work.overlay_tag("app1") == base_tag)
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
    ctx.check("dev runs the baseline image of app1", lambda: observe.dep_tag(ctx, "app1") == base_tag)
    ctx.append_csv("state.csv", f"final_tag_app1,{work.overlay_tag('app1')}")
    ctx.append_csv("state.csv", f"final_commit,{final_sha}")
    return finish(ctx, drv, kube_before, 7)


def first_deploy(ctx, drv, work, gh):
    """The scenario `first-deploy`: no application exists; a person deploys them. The class is needs-action by construction: the data are the time and the action."""
    kube_before = preflight(ctx, drv, work)
    base_sha, base_tag = start(ctx, drv, work, baseline=False)
    record_state(ctx, drv, work, base_sha, base_tag)
    observe_start(ctx, drv, what="the first deploy", existing=False)

    ctx.step("3. the first deploy: a person deploys the applications; the runner records the time before the request is sent")
    ts_action = ctx.clock.utc_ms()
    run_id = drv.first_deploy(ctx, work, base_sha)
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
    ctx.check("main is where it was: the first deploy commits nothing", lambda: work.commits_since(base_sha) == 0)
    if ctx.failed:
        raise RuntimeError("the first deploy did not go as a first deploy must")

    ctx.step("5. the events of the first deploy: the treatment's records, the pods, the clocks again; the sequence must be complete and ordered")
    failed_before = ctx.failed
    drv.collect_first_deploy(ctx, work, base_sha, run_id, ts_action)
    r = ctx.events_py("clock-offset", *ctx.args, "--raw", ctx.path("clock.csv"))
    ctx.check("events.py clock-offset after the run: a non-empty interval", r.rc == 0)
    validate_events(ctx)
    tabulate(ctx)
    ctx.host_row("after-sync")
    reached = ctx.failed == failed_before and observe.dep_tag(ctx, "app1") == base_tag
    if ctx.failed:
        raise RuntimeError("the events of the first deploy are not usable")
    result = results.make(ctx.run_id, FIRST_DEPLOY, ctx.treatment, drv.reported(ctx, conclusion), reached, False, None, [{"action": drv.manual_action, "ts": ts_action}], 0, 0)
    results.write(ctx.path("result.json"), result)
    ctx.check("result.json is written and its class is needs-action (reached after the action of a person)", result["class"] == "needs-action")
    return finish(ctx, drv, kube_before, 6)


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
    raise Refused(f"no dev tag of {APP} other than {base['tag']} in the history of main exists in the registry: `kubectl set image` has no image to set")


def injection(ctx, work, kind, base):
    """The command a person types, as the arguments of kubectl, and a description of it."""
    ns = f"{APP}-dev"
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

    ctx.step("3. the baseline: the Deployment app1 of dev as it is before anything is injected")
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


def abort(ctx, drv, work, gh):
    """Best effort, after any failure or on request: the change is reverted if it is still on main, and what the run created on the host is removed."""
    st = ctx.load_state()
    if st.get("CHANGE_SHA") and not st.get("REVERT_SHA") and os.path.isdir(os.path.join(work.dir, ".git")):
        ctx.out(f"abort: the change {st['CHANGE_SHA']} is reverted so that main holds what it held before")
        revert = work.revert(st["CHANGE_SHA"])
        run_id = gh.find_run(drv.workflow, revert)
        if run_id:
            ctx.out(f"abort: the run of the revert ended: {gh.wait_run(run_id)}")
    drv.abort(ctx)
    if os.path.isfile(ctx.state_file):
        os.remove(ctx.state_file)
    ctx.out("abort: the cluster and everything the run created are removed")
    return 0


SCENARIOS = {NAME: (run, abort), ROLLBACK: (rollback, abort), FIRST_DEPLOY: (first_deploy, abort)}
SCENARIOS.update({f"drift-{k}": (functools.partial(drift, kind=k), abort) for k in DRIFT_KINDS})
