"""Scenarios of the validation matrix (spec 013). A scenario is a function of the context, a driver and the work clone; it never names a treatment: what differs is in the driver.

`incremental_change` (013a): one source change of app1 is committed to main, the real pipeline runs, the treatment delivers it, the events of the run are collected and validated, and then the
change is reverted (a second real run: the old image exists, nothing is built) so that main holds the sources and the dev tags it held before.
"""
import json
import os
import tempfile

from xp import observe, results
from xp.core import Refused, clean_tree, host_quiet, real_kube_sha

NAME = "incremental-change"
CHANGE_MESSAGE = "test(013a): a source change of app1 for the timing events of the incremental-change scenario (the same run reverts it)"
OTHERS = ("app2", "php-web-app")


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


def run(ctx, drv, work, gh):
    """The whole scenario; raises Refused before anything is changed, and any other exception after (the caller then aborts)."""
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

    work.clone()
    base_sha = work.head()
    ctx.save(BASE_SHA=base_sha)
    base_tag = drv.up(ctx, work, base_sha)
    if ctx.failed:
        raise Refused("the environment could not be brought up")
    uids = {a: observe.pod_uids(ctx, a) for a in OTHERS}
    with open(ctx.path("state.csv"), "w") as f:
        f.write(f"what,value\nbase_commit,{base_sha}\nbase_tag_app1,{base_tag}\nbase_tree_app1,{work.tree('src/app1')}\n")
    if getattr(drv, "variant", None):
        ctx.append_csv("state.csv", f"variant,{drv.variant}")
    ctx.host_row("after-bootstrap")

    ctx.step("2. the observation of the treatment is started BEFORE the change, and the clocks: GitHub's minus the host's, measured before the change")
    drv.begin(ctx)
    r = ctx.events_py("clock-offset", *ctx.args, "--raw", ctx.path("clock.csv"))
    ctx.check("events.py clock-offset: a non-empty interval from the samples of the Date header", r.rc == 0)
    if ctx.failed:
        raise Refused("the observation or the clock is not usable: nothing is changed on main")

    ctx.step("3. the change: a source change of app1 is committed to main; the runner records the time the transfer returns")
    change_sha = work.commit_change("app1", ctx.run_id, CHANGE_MESSAGE)
    ts_change = ctx.clock.utc_ms()
    ctx.save(CHANGE_SHA=change_sha)
    r = ctx.events_py("emit", *ctx.args, "--event", "change_pushed", "--source", "harness", "--env", "dev", "--ts", ts_change, "--detail", json.dumps({"commit": change_sha}))
    ctx.check("the change_pushed event is written", r.rc == 0)
    ctx.out(f"committed to main: {change_sha}")
    files, lines = work.numstat(change_sha)

    ctx.step(f"4. the real {drv.workflow} run: build and verification, the tag commit, the treatment's delivery")
    run_id = gh.find_run(drv.workflow, change_sha)
    ctx.check(f"the change started a run of {drv.workflow}", run_id is not None)
    if run_id is None:
        raise RuntimeError("no workflow run for the change")
    conclusion = gh.wait_run(run_id)
    collect_ci(ctx, drv, gh, run_id, "run-change")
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
    r = ctx.events_py("validate", "events.jsonl", "--complete", cwd=ctx.evid)
    with open(ctx.path("validate.txt"), "w") as f:
        f.write(r.out + r.err)
    ctx.out((r.out + r.err).strip())
    ctx.check("events.py validate --complete: every event of the chain, ordered (no event provably before its cause)", r.rc == 0)
    r = ctx.events_py("intervals", ctx.events)
    with open(ctx.path("intervals.csv"), "w") as f:
        f.write(r.out)
    ctx.check("the intervals are tabulated with their uncertainty (nine rows)", r.rc == 0 and len(r.out.strip().splitlines()) == 10)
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
    run_id = gh.find_run(drv.workflow, revert_sha)
    ctx.check(f"the revert started a run of {drv.workflow}", run_id is not None)
    if run_id is None:
        raise RuntimeError("no workflow run for the revert")
    conclusion = gh.wait_run(run_id)
    collect_ci(ctx, drv, gh, run_id, "run-revert")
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

    ctx.step("7. everything the run created is removed (the cluster unless --keep); the user's kubeconfig is unchanged")
    drv.down(ctx)
    drv.post_checks(ctx)
    if not ctx.keep:
        ctx.check("no KIND cluster dev-cluster is left", lambda: drv.no_clusters(ctx))
    ctx.check("the user's own kubeconfig file is byte-identical (the cluster used its own kubeconfig file)", real_kube_sha() == kube_before)
    ctx.out(f"== run: {ctx.checks} checks, {ctx.failed} failed")
    return 0 if ctx.failed == 0 else 1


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


SCENARIOS = {NAME: (run, abort)}
