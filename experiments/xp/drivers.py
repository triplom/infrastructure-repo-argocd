"""The treatment drivers (spec 013a): what differs between push, pull-polling and pull-webhook, and nothing else.

A driver brings the environment of its treatment up from the scripts its repository has (the order the real runs of push spec 008 and pull spec 009 used), supplies the records of the
treatment (the workflow's, the watch's) and tears everything down. A scenario calls the methods below and never names a treatment.
"""
import json
import os
import re
import sys

from xp import bootstrap, observe, synthetic
from xp.core import REPO, NoManualCorrection, Refused, loopback_kubeconfig, wait_until

import argocd_events  # noqa: E402  (scripts/events is on the path through xp.core)
import events as E  # noqa: E402

PUBLISHED = "/srv/gh-runner/kubeconfig"
APPS = ("app1", "app2", "php-web-app")
BUILD_STEP_NOTE = "ci/<run>/job.log"
DELIVERY_LIMIT = 1800
GAP_ALLOWANCE = 60
NODE = re.compile(r"^(dev|qa|prod)-cluster-control-plane$")


def read_text(path):
    with open(path) as f:
        return f.read()


def read_jsonl(path):
    return [json.loads(line) for line in read_text(path).splitlines() if line.strip()] if os.path.isfile(path) else []


def gaps_outside(rows, window):
    """The gap records of the watch that are not inside the pause of the node (spec 013c, c20): from its start to a minute after its end, the time the watch needs to start again. Without a
    window every gap is outside. `window` is (outage_started, outage_ended) as timestamps of events."""
    gaps = [r for r in rows if r.get("gap")]
    if window is None:
        return gaps
    lo, hi = E.parse_ts(window[0]), E.parse_ts(window[1]) + GAP_ALLOWANCE
    return [g for g in gaps if not lo <= E.parse_ts(g["arrived"]) <= hi]


def tools_env(repo, ctx):
    """The environment of a script of `repo`: its own pinned tools first and the explicit kubeconfig directory (never the user's)."""
    return {"PATH": f"{repo}/.tools/bin:{os.environ.get('PATH', '')}", "KIND_KUBECONFIG_DIR": ctx.kube_dir}


class Driver:
    treatment = ""
    github_repo = ""
    workflow = ""
    log_job = ""
    workflow_re = ""
    manual_action = ""
    empty_step = ""
    apps = APPS
    scripts_repo = ""
    tables_script = ""
    person_starts = False
    one_time = ()  # (command, when) of the setup that a bootstrap does not run again (spec 013f)

    def __init__(self, gh, repo=REPO, push_repo=""):
        self.gh, self.repo, self.push_repo = gh, repo, push_repo
        self.url = f"https://github.com/{self.github_repo}.git"

    # -- the bootstrap (spec 013f): the documented commands, from a fresh clone
    def bootstrap_preflight(self, ctx):
        pass

    def bootstrap_steps(self, ctx, work, home, runs):
        def command(name, line, cwd=lambda: work.dir, **kw):
            return bootstrap.command_step(name, line, cwd, home, **kw)

        first = [command("clone", f"git clone {self.url}", cwd=lambda: os.path.dirname(work.dir), timeout=300),
                 command("install-tools", "scripts/ci/install-tools.sh smoke"),
                 command("cluster", f"kind/setup-kind.sh {ctx.env}")]
        return first + self.delivery_steps(ctx, command, runs)

    def delivery_steps(self, ctx, command, runs):
        raise NotImplementedError

    # -- helpers
    def logged(self, ctx, name, args, cwd=None, timeout=900, env=None):
        """Run a script, keep its output in the work directory (not in the evidence) and return its exit code."""
        e = tools_env(self.scripts_repo, ctx)
        if env:
            e.update(env)
        r = ctx.sh.run(args, cwd=cwd or self.scripts_repo, env=e, timeout=timeout)
        with open(os.path.join(ctx.work, f"{name}.log"), "w") as f:
            f.write(r.out + r.err)
        return r.rc

    def no_clusters(self, ctx):
        r = ctx.sh.run(["kind", "get", "clusters"], env=tools_env(self.scripts_repo, ctx))
        return not re.search(r"^(dev|qa|prod)-cluster$", r.out, re.M)

    def teardown_cluster(self, ctx):
        rc = self.logged(ctx, "teardown", ["bash", os.path.join(self.scripts_repo, "kind", "teardown-kind.sh"), ctx.env])
        ctx.sh.run(["rm", "-rf", ctx.kube_dir])
        if rc != 0:
            ctx.out(f"WARNING: could not remove {ctx.cluster}")
        return rc == 0

    # -- the interface of the scenarios
    def preflight(self, ctx):
        raise NotImplementedError

    def up(self, ctx, work, base_sha):
        """The environment of the baseline: bring_up, deploy_baseline and connect, in the order of 013a; returns the baseline tag of app1."""
        raise NotImplementedError

    def bring_up(self, ctx, work):
        """The cluster and the delivery mechanism, and no application (spec 013b)."""
        raise NotImplementedError

    def deploy_baseline(self, ctx, work, base_sha):
        """What puts the applications of main on dev; returns the baseline tag of app1."""
        raise NotImplementedError

    def connect(self, ctx):
        """Make the cluster reachable by the delivery mechanism when it is outside it (push: the kubeconfig is published to the runner)."""

    def begin(self, ctx, existing=True):
        pass

    def run_checks(self, ctx, run_id):
        pass

    def collect(self, ctx, work, change_sha, run_id, ts_push, new_tag, gaps=None):
        raise NotImplementedError

    def settle(self, ctx, work, final_sha, base_tag, operation=True):
        pass

    # -- the faults (spec 013c)
    def node_container(self, ctx):
        """The node container of the throw-away cluster of this run, named by its kubeconfig (`kind-dev-cluster` is `dev-cluster-control-plane`); Refused unless the API server is loopback."""
        loopback_kubeconfig(ctx.kubeconfig)
        with open(ctx.kubeconfig) as f:
            m = re.search(r"^current-context:\s*kind-((?:dev|qa|prod)-cluster)\s*$", f.read(), re.M)
        if not m or m.group(1) != ctx.cluster:
            raise Refused(f"the kubeconfig {ctx.kubeconfig} is not the one of the cluster of this run: its current context is not kind-{ctx.cluster}")
        return f"{m.group(1)}-control-plane"

    def published_port(self, ctx, container):
        """The loopback port Docker publishes for the API server of `container`, or Refused when it is none or not the port of the kubeconfig (principle IX)."""
        port = re.search(r":(\d+)$", loopback_kubeconfig(ctx.kubeconfig)).group(1)
        r = ctx.sh.run(["docker", "port", container, "6443/tcp"], timeout=60)
        lines = r.out.split() if r.rc == 0 else []
        if not lines or any(l not in (f"127.0.0.1:{port}", f"[::1]:{port}") for l in lines):
            raise Refused(f"the container {container} does not publish its API server on the loopback port {port} of the kubeconfig (docker port: {r.out.strip() or r.err.strip() or 'nothing'}): it is not the node of this run")
        return port

    def pause_cluster(self, ctx):
        """`docker pause` of the node of this run, and only of it; returns (the time the command returned, the container)."""
        container = self.node_container(ctx)
        self.published_port(ctx, container)
        r = ctx.sh.run(["docker", "pause", container], timeout=60)
        if r.rc != 0:
            raise RuntimeError(f"docker pause {container} failed: {r.err.strip()[:200]}")
        return ctx.clock.utc_ms(), container

    def resume_cluster(self, ctx, container=None):
        """`docker unpause` of the node; a node that is not paused is no error, so that the abort can always call it; returns the time the command returned."""
        container = container or self.node_container(ctx)
        if not NODE.match(container) or (os.path.isfile(ctx.kubeconfig) and container != self.node_container(ctx)):
            raise Refused(f"'{container}' is not the node container of this run's experiment cluster: it is not unpaused")
        r = ctx.sh.run(["docker", "unpause", container], timeout=60)
        if r.rc != 0 and "is not paused" not in r.err:
            raise RuntimeError(f"docker unpause {container} failed: {r.err.strip()[:200]}")
        return ctx.clock.utc_ms()

    def unpause_node(self, ctx):
        """The abort of a driver: a node that may have been paused is unpaused before the cluster is removed, whatever the state says (a crash between the pause and its record). A cluster that
        has no kubeconfig any more is gone with its node; a refusal or a failure is a warning, the abort goes on."""
        if not os.path.isfile(ctx.kubeconfig):
            return
        try:
            self.resume_cluster(ctx)
        except (Refused, RuntimeError) as x:
            ctx.out(f"WARNING: the node could not be unpaused: {x}")

    def api_ready(self, ctx):
        return ctx.kubectl("get", "--raw", "/readyz", timeout=60).rc == 0

    def delivery_moment(self, ctx, work, change_sha, run_id):
        """The moment the treatment starts to deliver the change (returns its time on the host clock); RuntimeError when it does not within DELIVERY_LIMIT seconds."""
        raise NotImplementedError

    def collect_fault(self, ctx, work, change_sha, run_id, ts_push, conclusion, event="push", gaps=None):
        """The events of a change the cluster did not accept: what the treatment's own records give, the report included when there is one; returns what the mechanism said (success, failure or none)."""
        raise NotImplementedError

    def collect_retry(self, ctx, work, change_sha, run_id, retry_run_id, ts_push, new_tag):
        raise NotImplementedError

    def await_delivered(self, ctx, work, revision, new_tag):
        """Until the treatment has delivered `revision` (pull: the Application follows it; push: the run that applied it has ended)."""

    def first_deploy(self, ctx, work, base_sha):
        """The action of a person that deploys the applications on an empty environment; returns the id of the workflow run it started, or None."""
        raise NotImplementedError

    def stimulus_branch(self, ctx):
        """Where the stimulus of a scale is committed (spec 013d): None is main, which a treatment whose workflow runs on main only needs; a name is the branch of the run that the treatment follows."""
        return None

    def scale_files(self, ctx, work, names):
        """The synthetic applications `names` are deployed too (spec 013d): the applications of the driver are the three real ones and these. Returns the files, besides the applications' own, that
        the stimulus commit changes for this treatment ({path: text}); push discovers an application by its directory, so it needs none."""
        self.apps = APPS + tuple(names)
        return {}

    def begin_correction(self, ctx, work):
        """What a person does to correct a drift, started and not waited for (the sampler goes on looking at the Deployment meanwhile); returns what `end_correction` needs. NoManualCorrection when
        the treatment has no such action."""
        raise NoManualCorrection(f"the treatment {self.treatment} has no action that corrects a drift by hand")

    def end_correction(self, ctx, work, handle):
        """The id of the workflow run that the action of `begin_correction` started."""
        raise NotImplementedError

    def collect_first_deploy(self, ctx, work, revision, run_id, ts_action):
        raise NotImplementedError

    def collect_drift(self, ctx, work, app, ts_injected, run_id, conclusion):
        """The events the treatment's own records give for a drift; returns what the mechanism reported: success, failure or none."""
        raise NotImplementedError

    def reported(self, ctx, conclusion):
        """What the delivery mechanism said about the change: success, failure or none."""
        raise NotImplementedError

    def post_checks(self, ctx):
        pass

    # -- the promotion (spec 013e)
    promotion_workflow = ""
    promotion_commits = 0
    promotion_job = ""
    promotion_inputs = None

    def promotion_preflight(self, ctx):
        """What the promotion needs besides the environment: its workflow is active and idle."""
        raise NotImplementedError

    def base_branch(self, ctx):
        """The branch the preparation and the promotion go to: None is main (a treatment whose workflow commits to main), a name is a throw-away base branch of the run that main is never touched by."""
        return None

    def dispatch_promotion(self, ctx, ref, source, target, applications, extra=None):
        """The action of a person: the promotion workflow is dispatched on `ref` with its inputs, once. Returns the id of the run the dispatch started; what is kept is the highest run id before it."""
        above = self.gh.latest_run_id(self.promotion_workflow)
        self.gh.dispatch(self.promotion_workflow, ref, {"source": source, "target": target, "applications": applications, **(extra or {})})
        run_id = self.gh.find_dispatched(self.promotion_workflow, above)
        ctx.check(f"the dispatch of {self.promotion_workflow} on {ref} started a run", run_id is not None)
        if run_id is None:
            raise RuntimeError("the dispatch started no run")
        self.promotion_inputs = {"source": source, "target": target, "applications": applications}
        self.promotion_job = f"Promote {applications} {source} to {target}"
        ctx.save(PROMO_RUN=run_id)
        return run_id

    def promote_dispatch(self, ctx, work, branch, source, target, applications):
        raise NotImplementedError

    def promote_handoff(self, ctx, work, branch, run_id):
        """What a person does after the dispatch, if anything (pull: the merge of the pull request); returns what the scenario records of it, {} when there is nothing."""
        return {}

    def promotion_checks(self, ctx, run_id):
        pass

    def promotion_commit(self, ctx, work, prep_sha, promo):
        raise NotImplementedError

    def collect_promotion(self, ctx, work, run_id, ts_action, promo, commit, app, tag):
        raise NotImplementedError

    def promotion_cleanup(self, ctx, work, branch, promo):
        pass

    def down(self, ctx):
        raise NotImplementedError

    def abort(self, ctx):
        raise NotImplementedError

    def redact_log(self, path):
        pass

    def tables(self, ctx, evid):
        return ctx.sh.run([sys.executable, self.tables_script, evid])


class PushDriver(Driver):
    treatment = "push"
    github_repo = "triplom/infrastructure-repo"
    workflow = "deploy-apps.yaml"
    log_job = "Apply to dev"  # dev: the job of deploy-apps, which applies to dev only
    workflow_re = "deploy-apps"
    manual_action = "dispatch of deploy-apps on main"
    person_starts = True
    empty_step = "1. a throw-away {cluster} (spec 002) with the Gateway API CRDs (spec 006a) and the stub of the ServiceMonitor CRD, its kubeconfig published to the runner; no application is deployed"
    one_time = (('sudo --preserve-env=RUNNER_REGISTRATION_TOKEN runner/setup-runner.sh --owner "$USER"', "once per host: the self-hosted runner, with a registration token (spec 004)"),
                ("runner/environments.sh", "once per repository: the GitHub Environments dev, qa and prod"),
                ("runner/settings.sh", "once per repository: the token of the workflows reads only; approval for external contributors"))
    platform_workflows = (("platform", "deploy-infrastructure.yaml"), ("monitoring", "deploy-monitoring.yaml"))

    def __init__(self, gh, repo=REPO, push_repo=""):
        super().__init__(gh, repo, push_repo)
        self.scripts_repo = push_repo
        self.tables_script = os.path.join(push_repo, "scripts", "cd", "tests", "events_tables.py")

    def settings(self):
        return self.gh.api(f"repos/{self.github_repo}/environments",
                           '[.environments[] | {name, reviewers: ([.protection_rules[]? | select(.type=="required_reviewers")] | length), branch_policy: (.deployment_branch_policy // null)}] | sort_by(.name)')

    def published_empty(self):
        return not os.path.isdir(PUBLISHED) or not os.listdir(PUBLISHED)

    def preflight(self, ctx):
        runners = int(self.gh.api(f"repos/{self.github_repo}/actions/runners", '[.runners[] | select(.status == "online" and (.labels | map(.name) | index("kind") != null))] | length'))
        ctx.check("a self-hosted runner with the label kind is online", runners == 1)
        ctx.check("the runner is idle", lambda: self.gh.api(f"repos/{self.github_repo}/actions/runners", '[.runners[] | select(.busy)] | length') == "0")
        settings = self.settings()
        with open(ctx.path("settings-before.json"), "w") as f:
            f.write(settings + "\n")
        ctx.check(f"the Environment {ctx.env} exists and has no required reviewer (the job needs nobody's approval)", lambda: [e for e in json.loads(settings) if e["name"] == ctx.env][0]["reviewers"] == 0)
        active, idle = self.gh.workflows_idle(self.workflow, self.workflow_re)
        ctx.check("the workflow deploy-apps is active on main and none of its runs is in progress or queued", active and idle)
        ctx.check("no kubeconfig is published for the runner yet", self.published_empty())
        ctx.check("no KIND cluster dev-cluster, qa-cluster or prod-cluster exists", lambda: self.no_clusters(ctx))

    def up(self, ctx, work, base_sha):
        ctx.step(f"1. a throw-away {ctx.cluster} (spec 002) with the Gateway API CRDs (spec 006a) and the stub of the ServiceMonitor CRD; the current release of main runs in it; its kubeconfig is published to the runner")
        self.bring_up(ctx, work)
        base_tag = self.deploy_baseline(ctx, work, base_sha)
        self.connect(ctx)
        return base_tag

    def bring_up(self, ctx, work):
        rc = self.logged(ctx, f"setup-{ctx.env}", ["kind/setup-kind.sh", "--timeout", "420", ctx.env])
        ctx.check("kind/setup-kind.sh creates the cluster (exit 0)", rc == 0)
        if rc != 0:
            raise Refused("the cluster could not be created")
        r = ctx.kubectl("apply", "-f", os.path.join(self.push_repo, "scripts", "cd", "tests", "fixtures", "servicemonitor-crd.yaml"))
        ctx.check("the stub of the ServiceMonitor CRD is applied", r.rc == 0)
        rc = self.logged(ctx, "gateway-api-crds", ["bash", "scripts/platform/gateway-api-crds.sh", "--apply", ctx.kubeconfig])
        ctx.check("the pinned Gateway API CRDs are applied", rc == 0)

    def deploy_baseline(self, ctx, work, base_sha):
        rc = self.logged(ctx, "apply-baseline", ["bash", os.path.join(self.push_repo, "scripts", "cd", "apply-env.sh"), "--env", ctx.env, "--all", "--kubeconfig", ctx.kubeconfig, "--rollout-timeout", "240", "--verify-registry"],
                         cwd=work.dir, timeout=900)
        ctx.check(f"apply-env.sh applies the baseline (main as it is) to {ctx.env}: exit 0", rc == 0)
        base_tag = work.overlay_tag("app1", ctx.env)
        ctx.check(f"{ctx.env} runs the tag the overlay of main names: app1 {base_tag}", lambda: observe.dep_tag(ctx, "app1") == base_tag)
        return base_tag

    def connect(self, ctx):
        rc = self.logged(ctx, "publish", ["bash", "runner/publish-kubeconfigs.sh", "--src-dir", ctx.kube_dir, ctx.env])
        ctx.check("runner/publish-kubeconfigs.sh publishes the kubeconfig (loopback only, mode 640)", lambda: rc == 0 and oct(os.stat(os.path.join(PUBLISHED, f"{ctx.cluster}.kubeconfig")).st_mode & 0o777) == "0o640")

    def begin_correction(self, ctx, work):
        """The action of a person: `deploy-apps` is run on main by hand, once. What is kept is the highest run id before the request."""
        above = self.gh.latest_run_id(self.workflow)
        self.gh.dispatch(self.workflow, "main")
        return above

    def end_correction(self, ctx, work, above):
        """The run the dispatch started is the first one above the highest id before it (the workflow was idle: the pre-flight checked)."""
        run_id = self.gh.find_dispatched(self.workflow, above)
        ctx.check(f"the dispatch of {self.workflow} on main started a run", run_id is not None)
        if run_id is None:
            raise RuntimeError("the dispatch started no run")
        return run_id

    def dispatch(self, ctx):
        return self.end_correction(ctx, None, self.begin_correction(ctx, None))

    def first_deploy(self, ctx, work, base_sha):
        return self.dispatch(ctx)

    def collect_first_deploy(self, ctx, work, revision, run_id, ts_action):
        pe = os.path.join(self.scripts_repo, "scripts", "events", "push_events.py")
        apps = [x for a in self.apps for x in ("--app", a)]
        r = ctx.sh.run([sys.executable, pe, "github", "--repo", self.github_repo, "--commit", revision, *ctx.base_args, "--env", ctx.env, *apps, "--workflow-run", str(run_id), "--event", "workflow_dispatch"], timeout=300)
        ctx.out(r.out.strip())
        ctx.check("push_events.py reads build_started, image_pushed, manifest_committed, change_detected, apply_started and apply_finished of every application from the dispatched run", r.rc == 0)
        r = ctx.events_py("cluster", *ctx.args, "--kubeconfig", ctx.kubeconfig, "--env", ctx.env, *apps, "--expect-image", f"ghcr.io/triplom/app1:{work.overlay_tag('app1', ctx.env)}")
        ctx.check("events.py cluster: every rollout is complete and app1 runs the baseline image, ready and all_ready are written", r.rc == 0)

    promotion_workflow = "promote-apps.yaml"
    promotion_commits = 2

    def promotion_preflight(self, ctx):
        active, idle = self.gh.workflows_idle(self.promotion_workflow, r"promote-apps\.yaml$")
        ctx.check("the workflow promote-apps is active on main and none of its runs is in progress or queued", active and idle)

    def promote_dispatch(self, ctx, work, branch, source, target, applications):
        """One manual action: the workflow on main; the Environment of the target is its gate (qa: main only, no reviewer)."""
        return self.dispatch_promotion(ctx, "main", source, target, applications)

    def promotion_checks(self, ctx, run_id):
        jobs = self.gh.jobs(run_id)
        ctx.check("the promotion job ran on the self-hosted runner", any(j["name"] == self.promotion_job and "self-hosted" in j.get("labels", []) for j in jobs))

    def promotion_commit(self, ctx, work, prep_sha, promo):
        """The one commit the job made on main above the preparation (the bot's)."""
        shas = work.commits_after(prep_sha)
        if len(shas) != 1:
            raise RuntimeError(f"main holds {len(shas)} commits above the preparation, the promotion is one")
        return shas[0]

    def collect_promotion(self, ctx, work, run_id, ts_action, promo, commit, app, tag):
        pe = os.path.join(self.scripts_repo, "scripts", "events", "push_events.py")
        given = self.promotion_inputs
        head = ctx.state.get("PREP_SHA")
        if not head:
            raise Refused("the state has no preparation commit: the run of the promotion cannot be looked up (a dispatched run has the head of main at the dispatch, which is the preparation)")
        r = ctx.sh.run([sys.executable, pe, "promotion", "--repo", self.github_repo, "--commit", head, *ctx.base_args, "--source", given["source"], "--env", ctx.env, "--app", app, "--applications", given["applications"],
                        "--workflow-run", str(run_id)], timeout=300)
        ctx.out((r.out + r.err).strip())
        ctx.check("push_events.py promotion reads change_detected (the job starts), manifest_committed (PUSHED), apply_started (TARGET) and apply_finished (APPLIED) from the run", r.rc == 0)
        if r.rc == 0:
            pushed = [x.get("detail", {}).get("commit") for x in read_jsonl(ctx.events) if x.get("event") == "manifest_committed"]
            ctx.check(f"the PUSHED line names the commit the job added to main ({commit[:7]})", pushed == [commit])
        r = ctx.events_py("cluster", *ctx.args, "--kubeconfig", ctx.kubeconfig, "--env", ctx.env, "--app", app, "--expect-image", f"ghcr.io/triplom/{app}:{tag}")
        ctx.check(f"events.py cluster: the rollout of {app} is complete and its pods run the promoted image, ready and all_ready are written", r.rc == 0)

    def collect_drift(self, ctx, work, app, ts_injected, run_id, conclusion):
        if run_id is None:
            return "none"
        pe = os.path.join(self.scripts_repo, "scripts", "events", "push_events.py")
        r = ctx.sh.run([sys.executable, pe, "github", "--repo", self.github_repo, "--commit", work.origin_main(), *ctx.base_args, "--env", ctx.env, "--app", app, "--workflow-run", str(run_id), "--event", "workflow_dispatch"],
                       timeout=300)
        ctx.out(r.out.strip())
        ctx.check("push_events.py reads the events of the run that corrected the drift", r.rc == 0)
        return "success" if conclusion == "success" else "failure"

    def run_checks(self, ctx, run_id):
        jobs = self.gh.jobs(run_id)
        ctx.check("the apply job ran on the self-hosted runner", any(j["name"] == self.log_job and "self-hosted" in j.get("labels", []) for j in jobs))

    def delivery_moment(self, ctx, work, change_sha, run_id):
        """The job that applies is in progress (or already over): the runner has taken it. Polled every two seconds from the jobs of the run."""
        t0 = ctx.clock.now()
        while True:
            job = next((j for j in self.gh.jobs(run_id) if j["name"] == self.log_job), None)
            if job is not None and job["status"] in ("in_progress", "completed"):
                if job["status"] == "completed" and job.get("conclusion") in ("skipped", "cancelled"):
                    raise RuntimeError(f"the job '{self.log_job}' of the run {run_id} was {job['conclusion']}: nothing was delivered")
                return ctx.clock.utc_ms()
            if ctx.clock.now() - t0 >= DELIVERY_LIMIT:
                raise RuntimeError(f"the job '{self.log_job}' of the run {run_id} did not start within {DELIVERY_LIMIT} s")
            ctx.clock.sleep(2)

    def pe_call(self, ctx, what, commit, run_id, event, *more):
        pe = os.path.join(self.scripts_repo, "scripts", "events", "push_events.py")
        if what == "github":
            args = ["github", "--repo", self.github_repo, "--commit", commit, *ctx.base_args, "--env", ctx.env, "--app", "app1", "--workflow-run", str(run_id), "--event", event, *more]
        else:
            args = ["fault", "--repo", self.github_repo, "--commit", commit, *ctx.base_args, "--env", ctx.env, "--workflow-run", str(run_id), "--event", event]
        r = ctx.sh.run([sys.executable, pe, *args], timeout=300)
        ctx.out((r.out + r.err).strip())
        return r

    def collect_fault(self, ctx, work, change_sha, run_id, ts_push, conclusion, event="push", gaps=None):
        failed = conclusion == "failure"
        r = self.pe_call(ctx, "github", change_sha, run_id, event, *(["--failed"] if failed else []))
        ctx.check("push_events.py reads the events the run has" + (" (the run failed: an apply that was refused has no apply_finished)" if failed else ""), r.rc == 0)
        r = self.pe_call(ctx, "fault", change_sha, run_id, event)
        if failed:
            ctx.check("push_events.py fault reads the end of the first step that failed: fault_reported", r.rc == 0)
        elif r.rc == 3:
            ctx.out("note: the run did not fail: the workflow reports no fault")
        else:
            ctx.check("push_events.py fault finds nothing to report in a run that did not fail (exit 3)", False)
        return self.reported(ctx, conclusion)

    def collect_retry(self, ctx, work, change_sha, run_id, retry_run_id, ts_push, new_tag):
        """The first run failed during the outage and a person dispatched the workflow again: the events of the first run, and from the dispatched run the end of the apply and the pods."""
        self.collect_fault(ctx, work, change_sha, run_id, ts_push, "failure")
        r = self.pe_call(ctx, "github", work.origin_main(), retry_run_id, "workflow_dispatch", "--events", "apply_finished")
        ctx.check("push_events.py reads apply_finished from the dispatched run", r.rc == 0)
        r = ctx.events_py("cluster", *ctx.args, "--kubeconfig", ctx.kubeconfig, "--env", ctx.env, "--app", "app1", "--expect-image", f"ghcr.io/triplom/app1:{new_tag}")
        ctx.check("events.py cluster: the rollout of app1 is complete, its pods run the new image, ready and all_ready are written", r.rc == 0)
        return "failure"

    def collect(self, ctx, work, change_sha, run_id, ts_push, new_tag, gaps=None):
        pe = os.path.join(self.scripts_repo, "scripts", "events", "push_events.py")
        r = ctx.sh.run([sys.executable, pe, "github", "--repo", self.github_repo, "--commit", change_sha, *ctx.base_args, "--env", ctx.env, "--app", "app1", "--workflow-run", str(run_id)], timeout=300)
        ctx.out(r.out.strip())
        ctx.check("push_events.py reads build_started, image_pushed, manifest_committed, change_detected, apply_started and apply_finished from the run", r.rc == 0)
        r = ctx.events_py("cluster", *ctx.args, "--kubeconfig", ctx.kubeconfig, "--env", ctx.env, "--app", "app1", "--expect-image", f"ghcr.io/triplom/app1:{new_tag}")
        ctx.check("events.py cluster: the rollout of app1 is complete, its pods run the new image (--expect-image), ready and all_ready are written", r.rc == 0)
        return None

    def reported(self, ctx, conclusion):
        if conclusion is None:
            return "none"
        return "success" if conclusion == "success" else "failure"

    def redact_log(self, path):
        if os.path.isfile(path):
            with open(path) as f:
                text = f.read()
            with open(path, "w") as f:
                f.write(re.sub(r"(Runner name: ')[^']*(')", r"\1<redacted>\2", text))

    def post_checks(self, ctx):
        ctx.check("the kubeconfig is no longer published", self.published_empty())
        after = self.settings()
        with open(ctx.path("settings-after.json"), "w") as f:
            f.write(after + "\n")
        ctx.check("the Environments are exactly as before the run", read_text(ctx.path("settings-before.json")) == read_text(ctx.path("settings-after.json")))

    def unpublish(self, ctx):
        if os.path.isdir(PUBLISHED):
            if self.logged(ctx, "unpublish", ["bash", "runner/publish-kubeconfigs.sh", "--remove", ctx.env]) != 0:
                ctx.out(f"WARNING: could not unpublish the kubeconfig of {ctx.env} (runner/publish-kubeconfigs.sh --remove {ctx.env})")

    def bootstrap_job(self, ctx, step):
        """(the job whose log is kept, whether its run has images) for the run of a step of a bootstrap."""
        return {"platform": (f"Apply the platform ({ctx.env})", False), "monitoring": (f"Apply the monitoring ({ctx.env})", False), "apps": (self.log_job, True)}[step]

    def bootstrap_preflight(self, ctx):
        for _, workflow in self.platform_workflows:
            active, idle = self.gh.workflows_idle(workflow, workflow.replace(".", r"\.") + "$")
            ctx.check(f"the workflow {workflow} is active on main and none of its runs is in progress or queued", active and idle)

    def delivery_steps(self, ctx, command, runs):
        return ([command("publish", f"runner/publish-kubeconfigs.sh {ctx.env}", timeout=120)]
                + [bootstrap.dispatch_step(name, workflow, self.gh, runs) for name, workflow in (*self.platform_workflows, ("apps", self.workflow))])

    def down(self, ctx):
        self.unpublish(ctx)
        self.teardown_cluster(ctx)

    def abort(self, ctx):
        self.unpause_node(ctx)
        self.unpublish(ctx)
        self.teardown_cluster(ctx)


class PullDriver(Driver):
    github_repo = "triplom/infrastructure-repo-argocd"
    workflow = "ci-pipeline.yaml"
    log_job = "Build images / build-images"
    workflow_re = "ci-pipeline"
    variant = "poll"
    manual_action = "argocd/root.sh (the root application is started by hand)"
    empty_step = "1. a throw-away {cluster} (spec 002), ArgoCD (spec 004) and the Gateway API CRDs (spec 008, no platform); no root application is started, so ArgoCD follows nothing"

    def __init__(self, gh, repo=REPO, push_repo=""):
        super().__init__(gh, repo, push_repo)
        self.scripts_repo = repo
        self.tables_script = os.path.join(repo, "argocd", "tests", "events_tables.py")
        self.watch = None
        self.watchf = ""

    @property
    def argoev(self):
        return os.path.join(self.repo, "scripts", "events", "argocd_events.py")

    def delivery_steps(self, ctx, command, runs):
        return [command("argocd", f"argocd/bootstrap.sh {ctx.env}"), command("root", f"argocd/root.sh --revision main {ctx.env}", timeout=1500)]

    def preflight(self, ctx):
        active, idle = self.gh.workflows_idle(self.workflow, self.workflow_re)
        ctx.check("the workflow ci-pipeline is active on main and none of its runs is in progress or queued", active and idle)
        ctx.check("no webhook of the repository points at a quick tunnel yet (the polling variant needs none, the webhook variant creates its own)", lambda: self.gh.quick_tunnel_hooks() == 0)
        ctx.check("no KIND cluster dev-cluster, qa-cluster or prod-cluster exists", lambda: self.no_clusters(ctx))

    def up(self, ctx, work, base_sha):
        ctx.step(f"1. a throw-away {ctx.cluster} (spec 002), ArgoCD (spec 004), the Gateway API CRDs (spec 008, no platform) and the root application (spec 005); ArgoCD follows main as it is")
        self.bring_up(ctx, work)
        return self.deploy_baseline(ctx, work, base_sha)

    def bring_up(self, ctx, work):
        rc = self.logged(ctx, f"setup-{ctx.env}", ["kind/setup-kind.sh", "--timeout", "420", ctx.env])
        ctx.check("kind/setup-kind.sh creates the cluster (exit 0)", rc == 0)
        rc = self.logged(ctx, "bootstrap", ["bash", "argocd/bootstrap.sh", ctx.env]) if rc == 0 else 1
        ctx.check("argocd/bootstrap.sh installs ArgoCD (exit 0)", rc == 0)
        rc = self.logged(ctx, "no-platform", ["bash", "argocd/tests/fixtures/no-platform.sh", "--kubeconfig", ctx.kubeconfig]) if rc == 0 else 1
        ctx.check("the no-platform fixture installs the pinned Gateway API CRDs and the test-only HTTPRoute health (exit 0)", rc == 0)
        if rc != 0:
            raise Refused("the cluster, ArgoCD or the fixture failed")

    root_revision = "main"

    def stimulus_branch(self, ctx):
        """Pull follows a revision, so the synthetic applications go to a branch of the run (`<run id>-scale`): no workflow of the repository watches it (the checks of main would fail on a list that
        names applications without a qa and a prod overlay) and main is never touched. The root application is started on that branch."""
        self.root_revision = f"{ctx.run_id}-scale"
        return self.root_revision

    def root(self, ctx):
        rc = self.logged(ctx, "root", ["bash", "argocd/root.sh", "--revision", self.root_revision, "--values", "ci/order-values.yaml", "--no-grafana-secret", "--timeout", "900", ctx.env], timeout=1500)
        ctx.check("argocd/root.sh starts the root application and every child is Synced and Healthy (exit 0)", rc == 0)
        return rc

    def deploy_baseline(self, ctx, work, base_sha):
        if self.root(ctx) != 0:
            raise Refused("the root application did not converge")
        self.detection(ctx)
        for a in self.apps:
            ctx.check(f"{ctx.app_name(a)} follows {base_sha[:7]} (main as it is): Synced, Healthy, operation Succeeded", lambda a=a: observe.converged(observe.application(ctx, ctx.app_name(a)), base_sha))
        base_tag = work.overlay_tag("app1", ctx.env)
        ctx.check(f"{ctx.env} runs the tag the overlay of main names: app1 {base_tag}", lambda: observe.dep_tag(ctx, "app1") == base_tag)
        with open(ctx.path("applications-before.json"), "w") as f:
            json.dump(self._without_managed(observe.application(ctx, ctx.app_name("app1"))), f, indent=2)
        return base_tag

    def detection(self, ctx):
        if self.variant == "webhook":
            rc = self.logged(ctx, "set-detection", ["bash", "argocd/set-detection.sh", "webhook", ctx.env], env={"DETECTION_DNS_WAIT": "720"}, timeout=1500)
            ctx.check("argocd/set-detection.sh webhook deploys the relay and creates the GitHub webhook of its quick tunnel (exit 0)", rc == 0)
        else:
            rc = self.logged(ctx, "set-detection", ["bash", "argocd/set-detection.sh", "poll", ctx.env])
            ctx.check("argocd/set-detection.sh poll records the variant: ArgoCD as installed, no webhook (exit 0)", rc == 0)
        if rc != 0:
            raise Refused("the detection variant could not be set")
        r = ctx.sh.run(["bash", "argocd/set-detection.sh", "--status", ctx.env], cwd=self.repo, env=tools_env(self.repo, ctx), timeout=300)
        with open(ctx.path("detection-status.json"), "w") as f:
            f.write(r.out)
        status = json.loads(r.out) if r.out.strip() else {}
        ctx.check(f"the recorded variant is {self.variant} and agrees with the live settings (--status exit 0)", status.get("recorded_variant") == self.variant and status.get("consistent") is True)
        if self.variant == "webhook":
            ctx.check("the GitHub webhook of the relay is active and points at the tunnel of this cluster", str(status.get("github_hook_state", "")).startswith("active=true url_matches=true"))

    def first_deploy(self, ctx, work, base_sha):
        if self.root(ctx) != 0:
            raise RuntimeError("the root application did not converge")
        self.detection(ctx)
        return None

    def scale_files(self, ctx, work, names):
        """In the pull repository an application is a directory and one entry of the list `apps:` of root-app/values.yaml (the fixture of the measurement environment, which has no list of its own,
        leaves it as it is); the root application is started from main after the stimulus commit, so it deploys the synthetic applications too."""
        super().scale_files(ctx, work, names)
        return {synthetic.APPS_LIST: synthetic.add_apps(read_text(os.path.join(work.dir, synthetic.APPS_LIST)), list(names))}

    @staticmethod
    def _without_managed(app):
        app = dict(app)
        meta = dict(app.get("metadata", {}))
        meta.pop("managedFields", None)
        app["metadata"] = meta
        return app

    def begin(self, ctx, existing=True):
        self.watchf = ctx.path("watch.jsonl")
        self.watch = ctx.sh.spawn([sys.executable, self.argoev, "watch", "--kubeconfig", ctx.kubeconfig, "--env", ctx.env, "--out", self.watchf], ctx.path("watch.err"), ctx.path("watch.err"), env=tools_env(self.repo, ctx))
        if not existing:
            ctx.clock.sleep(5)
            return

        def watched():
            rows = read_jsonl(self.watchf)
            return all(any(r.get("app") == ctx.app_name(a) for r in rows) for a in self.apps)
        ctx.check("the watch has a first record of every application before anything is changed", lambda: wait_until(ctx.clock, 60, watched))

    def stop_watch(self):
        if self.watch is not None:
            self.watch.stop()
            self.watch = None

    def delivery_moment(self, ctx, work, change_sha, run_id):
        """The first record of the watch, of the Application app1-dev (the change_detected of the collector; the root application and the platform's follow main too), that names the revision ArgoCD must follow: the tag commit of the pipeline's bot (found at the head of main by its message), or, when no pipeline runs for
        the change, the commit itself."""
        t0, revision = ctx.clock.now(), change_sha
        if run_id is not None:
            message = f"chore: update dev image tags to {change_sha} sources"  # dev: the commit message of the pipeline that tags the dev overlay
            revision = None
            while revision is None:
                head = work.origin_main()
                if work.git("log", "-1", "--format=%s", head).startswith(message):
                    revision = head
                elif ctx.clock.now() - t0 >= DELIVERY_LIMIT:
                    raise RuntimeError(f"no tag commit for {change_sha[:7]} on main within {DELIVERY_LIMIT} s: ArgoCD has nothing to follow")
                else:
                    ctx.clock.sleep(2)
        while not any(r.get("app") == ctx.app_name("app1") and argocd_events.names(r, revision) for r in read_jsonl(self.watchf)):
            if ctx.clock.now() - t0 >= DELIVERY_LIMIT:
                raise RuntimeError(f"no record of the watch names {revision[:7]} within {DELIVERY_LIMIT} s: ArgoCD did not notice the change")
            ctx.clock.sleep(0.25)
        return ctx.clock.utc_ms()

    def collect_fault(self, ctx, work, change_sha, run_id, ts_push, conclusion, event="push", gaps=None):
        revision = change_sha
        if run_id is not None:
            r = ctx.sh.run([sys.executable, self.argoev, "github", "--repo", self.github_repo, "--commit", change_sha, *ctx.args, "--env", ctx.env, "--workflow-run", str(run_id)], timeout=300)
            ctx.out(r.out.strip())
            ctx.check("argocd_events.py github reads build_started, image_pushed and manifest_committed from the run and finds the tag commit", r.rc == 0)
            m = re.search(r"tag_commit=([0-9a-f]{40})", r.out)
            revision = m.group(1) if m else ""
            ctx.append_csv("state.csv", f"tag_commit,{revision}")
            ctx.check("the tag commit is a 40-character sha and the head of main", bool(revision) and work.origin_main() == revision)
            if not revision:
                raise Refused("no tag commit: ArgoCD has nothing to follow")
        else:
            ctx.check("the head of main is the commit itself: no pipeline ran for it", work.origin_main() == change_sha)
        ctx.clock.sleep(5)
        self.stop_watch()
        with open(ctx.path("applications-after.json"), "w") as f:
            json.dump(self._without_managed(observe.application(ctx, ctx.app_name("app1"))), f, indent=2)
        r = ctx.sh.run([sys.executable, self.argoev, "events", "--watch", self.watchf, "--revision", revision, "--since", ts_push, *ctx.args, "--env", ctx.env, "--app", "app1", "--allow-failed"], timeout=300)
        ctx.out(r.out.strip())
        ctx.check("argocd_events.py events --allow-failed: change_detected and apply_started, and apply_finished when the operation succeeded", r.rc == 0)
        r = ctx.sh.run([sys.executable, self.argoev, "fault", "--watch", self.watchf, "--revision", revision, "--since", ts_push, *ctx.args, "--env", ctx.env, "--app", "app1"], timeout=300)
        ctx.out((r.out + r.err).strip())
        ctx.check("the watch has no gap outside the pause of the node", lambda: not gaps_outside(read_jsonl(self.watchf), gaps))
        if r.rc == 0:
            return "failure"
        if r.rc != 3:
            ctx.check("argocd_events.py fault: fault_reported, or a finding that the watch shows no sign of a fault (exit 3)", False)
            return "none"
        ctx.out("note: the watch shows no failed operation, no retry and no Degraded health: the treatment reports no fault")
        return self.reported(ctx, conclusion)

    def collect(self, ctx, work, change_sha, run_id, ts_push, new_tag, gaps=None):
        r = ctx.sh.run([sys.executable, self.argoev, "github", "--repo", self.github_repo, "--commit", change_sha, *ctx.args, "--env", ctx.env, "--workflow-run", str(run_id)], timeout=300)
        ctx.out(r.out.strip())
        ctx.check("argocd_events.py github reads build_started, image_pushed and manifest_committed from the run and finds the tag commit", r.rc == 0)
        m = re.search(r"tag_commit=([0-9a-f]{40})", r.out)
        c2 = m.group(1) if m else ""
        ctx.append_csv("state.csv", f"tag_commit,{c2}")
        ctx.check("the tag commit is a 40-character sha and the head of main", bool(c2) and work.origin_main() == c2)
        if not c2:
            raise Refused("no tag commit: ArgoCD has nothing to follow")
        ctx.check(f"{ctx.app_name('app1')} follows the tag commit {c2[:7]}: Synced, Healthy, operation Succeeded (within 15 minutes)", lambda: wait_until(ctx.clock, 900, lambda: observe.converged(observe.application(ctx, ctx.app_name("app1")), c2)))

        def cluster():
            return ctx.events_py("cluster", *ctx.args, "--kubeconfig", ctx.kubeconfig, "--env", ctx.env, "--app", "app1", "--expect-image", f"ghcr.io/triplom/app1:{new_tag}").rc == 0
        ctx.check("the pods of app1 run the new image and the rollout is complete: ready and all_ready are written (events.py cluster, within 2 minutes)", lambda: wait_until(ctx.clock, 120, cluster))
        ctx.clock.sleep(5)
        self.stop_watch()
        with open(ctx.path("applications-after.json"), "w") as f:
            json.dump(self._without_managed(observe.application(ctx, ctx.app_name("app1"))), f, indent=2)
        r = ctx.sh.run([sys.executable, self.argoev, "events", "--watch", self.watchf, "--revision", c2, "--since", ts_push, *ctx.args, "--env", ctx.env, "--app", "app1"], timeout=300)
        ctx.out(r.out.strip())
        ctx.check("argocd_events.py events: change_detected (the first record that names the revision), apply_started and apply_finished", r.rc == 0)
        ctx.check("the watch has no gap" + (" outside the pause of the node" if gaps else ""), lambda: not gaps_outside(read_jsonl(self.watchf), gaps))
        return c2

    def await_delivered(self, ctx, work, revision, new_tag):
        ctx.check(f"{ctx.app_name('app1')} follows {revision[:7]}: Synced, Healthy, operation Succeeded (within 15 minutes)",
                  lambda: wait_until(ctx.clock, 900, lambda: observe.converged(observe.application(ctx, ctx.app_name("app1")), revision)))

    def collect_first_deploy(self, ctx, work, revision, run_id, ts_action):
        ctx.check(f"every Application follows {revision[:7]}: Synced, Healthy, operation Succeeded (within 15 minutes)",
                  lambda: wait_until(ctx.clock, 900, lambda: all(observe.converged(observe.application(ctx, ctx.app_name(a)), revision) for a in self.apps)))
        apps = [x for a in self.apps for x in ("--app", a)]

        def cluster():
            return ctx.events_py("cluster", *ctx.args, "--kubeconfig", ctx.kubeconfig, "--env", ctx.env, *apps, "--expect-image", f"ghcr.io/triplom/app1:{work.overlay_tag('app1', ctx.env)}").rc == 0
        ctx.check("every rollout is complete and app1 runs the baseline image: ready and all_ready are written (events.py cluster, within 2 minutes)", lambda: wait_until(ctx.clock, 120, cluster))
        ctx.clock.sleep(5)
        self.stop_watch()
        with open(ctx.path("applications-after.json"), "w") as f:
            json.dump(self._without_managed(observe.application(ctx, ctx.app_name("app1"))), f, indent=2)
        r = ctx.sh.run([sys.executable, self.argoev, "events", "--watch", self.watchf, "--revision", revision, "--since", ts_action, "--created", *ctx.args, "--env", ctx.env, *apps], timeout=300)
        ctx.out(r.out.strip())
        ctx.check("argocd_events.py events --created: the Applications were created after the action and watched from their creation; change_detected, apply_started and apply_finished", r.rc == 0)
        ctx.check("the watch has no gap", lambda: not any(r.get("gap") is True for r in read_jsonl(self.watchf)))

    # -- the promotion (spec 013e): a pull request that the workflow opens and the runner merges
    promotion_workflow = "promote.yaml"
    promotion_commits = 3
    promotion_head = ""
    setting_before = None

    def workflow_prs(self, ctx, *flags):
        """The one repository setting a workflow needs to open a pull request, through scripts/promote/workflow-prs.sh."""
        return ctx.sh.run(["bash", os.path.join(self.repo, "scripts", "promote", "workflow-prs.sh"), "--repo", self.github_repo, *flags], cwd=self.repo, env=tools_env(self.repo, ctx), timeout=120)

    def promotion_preflight(self, ctx):
        active, idle = self.gh.workflows_idle(self.promotion_workflow, r"promote\.yaml$")
        ctx.check("the workflow promote is active on main and none of its runs is in progress or queued", active and idle)
        r = self.workflow_prs(ctx, "--status")
        with open(ctx.path("settings-before.json"), "w") as f:
            f.write(r.out)
        try:
            state = json.loads(r.out)["can_approve_pull_request_reviews"] if r.rc == 0 else None
        except (ValueError, KeyError):
            state = None
        ctx.check("the repository setting 'workflows may create pull requests' can be read (the run switches it ON for the dispatch only, and back to what it was)", isinstance(state, bool))
        self.setting_before = state if isinstance(state, bool) else None

    def base_branch(self, ctx):
        """A throw-away branch of the run, `promo-<run id>`, a copy of main that carries the preparation; the root application of the cluster follows it, main is never touched."""
        self.root_revision = f"promo-{ctx.run_id}"
        return self.root_revision

    def restore_setting(self, ctx):
        """The setting is what it was before the run: switched back as soon as it is not needed (and by the abort). A setting that was ON already was never changed, so it is left as it is."""
        state = ctx.state
        if not state.get("SETTING_CHANGED"):
            return True
        r = self.workflow_prs(ctx, "--on" if state.get("SETTING_BEFORE") == "true" else "--off", "--yes")
        if r.rc != 0:
            ctx.out("WARNING: the repository setting could not be put back: run scripts/promote/workflow-prs.sh --repo " + self.github_repo + " --off --yes")
            return False
        ctx.save(SETTING_CHANGED="")
        seconds = ctx.clock.now() - float(state.get("SETTING_ON_AT") or ctx.clock.now())
        try:
            back = json.loads(r.out)["can_approve_pull_request_reviews"] == (state.get("SETTING_BEFORE") == "true")
        except (ValueError, KeyError):
            back = False
        ctx.append_csv("state.csv", f"setting_on_seconds,{seconds:.1f}")
        ctx.check(f"the setting is back to what it was (it was on for {seconds:.1f} s)", back)
        return True

    def promote_dispatch(self, ctx, work, branch, source, target, applications):
        """The first manual action: the setting is switched ON, the workflow is dispatched on the base branch of the run (a copy of main) with that branch as the one its pull request targets."""
        if self.setting_before is None:
            raise Refused("the pre-flight did not read the repository setting")
        if self.setting_before is False:
            r = self.workflow_prs(ctx, "--on", "--yes")
            ctx.check("scripts/promote/workflow-prs.sh --on switches the setting ON (it is switched back as soon as the pull request exists)", r.rc == 0)
            if r.rc != 0:
                raise RuntimeError("the repository setting could not be switched on")
            ctx.save(SETTING_BEFORE="false", SETTING_CHANGED="1", SETTING_ON_AT=repr(ctx.clock.now()))
        run_id = self.dispatch_promotion(ctx, branch, source, target, applications, {"base_branch": branch})
        slug = "all" if applications == "all" else applications.replace(",", "-")
        self.promotion_head = f"promote/{target}-{slug}-{run_id}"
        ctx.save(PROMO_HEAD=self.promotion_head)
        return run_id

    PR_LIMIT = 300
    MERGE_LIMIT = 120

    def find_promotion_pr(self, branch):
        matches = [p for p in self.gh.open_prs(branch) if p["headRefName"] == self.promotion_head and p["baseRefName"] == branch and not p["isDraft"]]
        if len(matches) > 1:
            raise RuntimeError(f"{len(matches)} open pull requests have the head {self.promotion_head} and the base {branch}")
        return matches[0] if matches else None

    def promote_handoff(self, ctx, work, branch, run_id):
        """The second manual action: the pull request that the run opened (its head is the branch of THIS dispatch, its base the base branch of the run, not a draft) is merged, once, at the commit that was
        looked at, as soon as it exists; nothing else is merged. The setting is back to what it was before the merge."""
        t0 = ctx.clock.now()
        pr = self.find_promotion_pr(branch)
        while pr is None:
            status, conclusion = self.gh.run_status(run_id)
            if status == "completed":
                pr = self.find_promotion_pr(branch)
                if pr is None:
                    raise RuntimeError(f"the run {run_id} ended ({conclusion or 'no conclusion'}) and opened no pull request {self.promotion_head} into {branch}")
            elif ctx.clock.now() - t0 >= self.PR_LIMIT:
                raise RuntimeError(f"no pull request {self.promotion_head} into {branch} appeared within {self.PR_LIMIT} s")
            else:
                ctx.clock.sleep(2)
                pr = self.find_promotion_pr(branch)
        ctx.save(PROMO_PR=pr["number"])
        self.restore_setting(ctx)
        ts = ctx.clock.utc_ms()
        self.gh.merge_pr(pr["number"], pr["headRefOid"])
        t1 = ctx.clock.now()
        view = self.gh.pr_view(pr["number"])
        while view.get("state") != "MERGED":
            if ctx.clock.now() - t1 >= self.MERGE_LIMIT:
                raise RuntimeError(f"the pull request {pr['number']} is {view.get('state')} {self.MERGE_LIMIT} s after the merge was requested")
            ctx.clock.sleep(2)
            view = self.gh.pr_view(pr["number"])
        return {"number": pr["number"], "head": pr["headRefName"], "head_sha": pr["headRefOid"], "commit": view["mergeCommit"]["oid"], "merged_at": E.from_github_ts(view["mergedAt"]),
                "action": f"the merge of the pull request {pr['headRefName']} into {branch}", "ts": ts}

    def promotion_commit(self, ctx, work, prep_sha, promo):
        """The commit of the promotion is the head of the pull request (the merge is a commit of its own)."""
        return promo["head_sha"]

    def collect_promotion(self, ctx, work, run_id, ts_action, promo, commit, app, tag):
        merge = promo["commit"]
        r = ctx.events_py("emit", *ctx.args, "--event", "manifest_committed", "--source", "github-api", "--env", ctx.env, "--ts", promo["merged_at"],
                          "--detail", json.dumps({"pull_request": promo["number"], "merge_commit": merge, "promotion_commit": commit}))
        ctx.check("the manifest_committed event is written: the merge of the pull request (merged_at, whole seconds)", r.rc == 0)
        ctx.check(f"{ctx.app_name(app)} follows the merge commit {merge[:7]}: Synced, Healthy, operation Succeeded (within 15 minutes)",
                  lambda: wait_until(ctx.clock, 900, lambda: observe.converged(observe.application(ctx, ctx.app_name(app)), merge)))

        def cluster():
            return ctx.events_py("cluster", *ctx.args, "--kubeconfig", ctx.kubeconfig, "--env", ctx.env, "--app", app, "--expect-image", f"ghcr.io/triplom/{app}:{tag}").rc == 0
        ctx.check(f"the pods of {app} run the promoted image and the rollout is complete: ready and all_ready are written (events.py cluster, within 2 minutes)", lambda: wait_until(ctx.clock, 120, cluster))
        ctx.clock.sleep(5)
        self.stop_watch()
        with open(ctx.path("applications-after.json"), "w") as f:
            json.dump(self._without_managed(observe.application(ctx, ctx.app_name(app))), f, indent=2)
        r = ctx.sh.run([sys.executable, self.argoev, "events", "--watch", self.watchf, "--revision", merge, "--since", ts_action, *ctx.args, "--env", ctx.env, "--app", app], timeout=300)
        ctx.out(r.out.strip())
        ctx.check("argocd_events.py events: change_detected (the first record that names the merge commit), apply_started and apply_finished", r.rc == 0)
        ctx.check("the watch has no gap", lambda: not any(x.get("gap") is True for x in read_jsonl(self.watchf)))

    def promotion_cleanup(self, ctx, work, branch, promo):
        """The promotion branch of this run's dispatch (promote/...) is deleted; nothing else, and only through the API of the repository."""
        head = self.promotion_head
        if not head.startswith("promote/") or not re.fullmatch(r"promote/[A-Za-z0-9][A-Za-z0-9._-]*", head):
            raise Refused(f"'{head}' is not the promotion branch of a run (promote/...): it is not deleted")
        self.gh.delete_ref(head)
        ctx.save(PROMO_HEAD="")

    def collect_drift(self, ctx, work, app, ts_injected, run_id, conclusion):
        ctx.clock.sleep(5)
        self.stop_watch()
        with open(ctx.path("applications-after.json"), "w") as f:
            json.dump(self._without_managed(observe.application(ctx, ctx.app_name(app))), f, indent=2)
        r = ctx.sh.run([sys.executable, self.argoev, "drift", "--watch", self.watchf, "--since", ts_injected, "--app", app, *ctx.args, "--env", ctx.env], timeout=300)
        ctx.out((r.out + r.err).strip())
        if r.rc == 3:
            ctx.out("note: the watch reports no sign of the drift: ArgoCD did not notice it")
            return "none"
        ctx.check("argocd_events.py drift: the first record that reports the drift, and the operation that corrected it", r.rc == 0)
        ctx.check("the watch has no gap", lambda: not any(x.get("gap") is True for x in read_jsonl(self.watchf)))
        return "none" if r.rc != 0 or "no sync operation" in r.out else "success"

    def reported(self, ctx, conclusion):
        with open(ctx.path("applications-after.json")) as f:
            phase = json.load(f).get("status", {}).get("operationState", {}).get("phase")
        return {"Succeeded": "success", "Failed": "failure", "Error": "failure"}.get(phase, "none")

    def settle(self, ctx, work, final_sha, base_tag, operation=True):
        what = "operation Succeeded" if operation else "no operation pending (the change was never applied, so its revert needs none)"
        ctx.check(f"{ctx.app_name('app1')} follows the head of main again ({final_sha[:7]}): Synced, Healthy, {what} (within 15 minutes)",
                  lambda: wait_until(ctx.clock, 900, lambda: observe.converged(observe.application(ctx, ctx.app_name("app1")), final_sha, operation)))
        with open(ctx.path("applications-settled.json"), "w") as f:
            json.dump(self._without_managed(observe.application(ctx, ctx.app_name("app1"))), f, indent=2)

    def remove_hooks(self, ctx):
        rc = self.logged(ctx, "cleanup-hooks", ["bash", "argocd/set-detection.sh", "--cleanup-hooks", "--yes"])
        if rc != 0:
            ctx.out("WARNING: could not remove the webhook of the quick tunnel (argocd/set-detection.sh --cleanup-hooks --yes)")

    def post_checks(self, ctx):
        if self.variant == "webhook":
            self.remove_hooks(ctx)
            ctx.check("no webhook of the repository points at a quick tunnel any more", lambda: self.gh.quick_tunnel_hooks() == 0)
        if self.setting_before is not None:
            r = self.workflow_prs(ctx, "--status")
            with open(ctx.path("settings-after.json"), "w") as f:
                f.write(r.out)
            ctx.check("the repository setting 'workflows may create pull requests' is as it was before the run", lambda: read_text(ctx.path("settings-before.json")) == read_text(ctx.path("settings-after.json")))

    def down(self, ctx):
        self.stop_watch()
        if ctx.keep:
            ctx.out("note: --keep: the cluster stays for the screenshots; remove it with run.py --phase abort")
            return
        self.teardown_cluster(ctx)

    def abort_promotion(self, ctx):
        """What a promotion run may have left on GitHub: the repository setting (put back to the state the run recorded) and the promotion branch of its dispatch."""
        state = ctx.load_state()
        self.restore_setting(ctx)
        if state.get("PROMO_HEAD"):
            self.promotion_head = state["PROMO_HEAD"]
            try:
                self.promotion_cleanup(ctx, None, None, None)
                ctx.out(f"abort: the promotion branch {state['PROMO_HEAD']} is deleted")
            except (RuntimeError, Refused) as x:
                ctx.out(f"abort: the promotion branch {state['PROMO_HEAD']} could not be deleted (perhaps it is gone): {x}")

    def abort(self, ctx):
        self.unpause_node(ctx)
        self.stop_watch()
        self.abort_promotion(ctx)
        self.remove_hooks(ctx)
        self.teardown_cluster(ctx)


class PullPollDriver(PullDriver):
    treatment = "pull-polling"
    variant = "poll"


class PullHookDriver(PullDriver):
    treatment = "pull-webhook"
    variant = "webhook"

    def delivery_steps(self, ctx, command, runs):
        hook = command("webhook", f"DETECTION_DNS_WAIT=720 argocd/set-detection.sh webhook {ctx.env}", credential="gh", timeout=1500)
        return super().delivery_steps(ctx, command, runs) + [hook]


DRIVERS = {"push": PushDriver, "pull-polling": PullPollDriver, "pull-webhook": PullHookDriver}
