"""The treatment drivers (spec 013a): what differs between push, pull-polling and pull-webhook, and nothing else.

A driver brings the environment of its treatment up from the scripts its repository has (the order the real runs of push spec 008 and pull spec 009 used), supplies the records of the
treatment (the workflow's, the watch's) and tears everything down. A scenario calls the methods below and never names a treatment.
"""
import json
import os
import re
import sys

from xp import observe
from xp.core import REPO, NoManualCorrection, Refused, wait_until

PUBLISHED = "/srv/gh-runner/kubeconfig"
APPS = ("app1", "app2", "php-web-app")
BUILD_STEP_NOTE = "ci/<run>/job.log"


def read_text(path):
    with open(path) as f:
        return f.read()


def read_jsonl(path):
    return [json.loads(line) for line in read_text(path).splitlines() if line.strip()] if os.path.isfile(path) else []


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

    def __init__(self, gh, repo=REPO, push_repo=""):
        self.gh, self.repo, self.push_repo = gh, repo, push_repo
        self.url = f"https://github.com/{self.github_repo}.git"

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
        rc = self.logged(ctx, "teardown", ["bash", os.path.join(self.scripts_repo, "kind", "teardown-kind.sh"), "dev"])
        ctx.sh.run(["rm", "-rf", ctx.kube_dir])
        if rc != 0:
            ctx.out("WARNING: could not remove dev-cluster", )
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

    def collect(self, ctx, work, change_sha, run_id, ts_push, new_tag):
        raise NotImplementedError

    def settle(self, ctx, work, final_sha, base_tag):
        pass

    def await_delivered(self, ctx, work, revision, new_tag):
        """Until the treatment has delivered `revision` (pull: the Application follows it; push: the run that applied it has ended)."""

    def first_deploy(self, ctx, work, base_sha):
        """The action of a person that deploys the applications on an empty environment; returns the id of the workflow run it started, or None."""
        raise NotImplementedError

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
    log_job = "Apply to dev"
    workflow_re = "deploy-apps"
    manual_action = "dispatch of deploy-apps on main"
    empty_step = "1. a throw-away dev-cluster (spec 002) with the Gateway API CRDs (spec 006a) and the stub of the ServiceMonitor CRD, its kubeconfig published to the runner; no application is deployed"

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
        ctx.check("the Environment dev exists and has no required reviewer (the job needs nobody's approval)", lambda: [e for e in json.loads(settings) if e["name"] == "dev"][0]["reviewers"] == 0)
        active, idle = self.gh.workflows_idle(self.workflow, self.workflow_re)
        ctx.check("the workflow deploy-apps is active on main and none of its runs is in progress or queued", active and idle)
        ctx.check("no kubeconfig is published for the runner yet", self.published_empty())
        ctx.check("no KIND cluster dev-cluster, qa-cluster or prod-cluster exists", lambda: self.no_clusters(ctx))

    def up(self, ctx, work, base_sha):
        ctx.step("1. a throw-away dev-cluster (spec 002) with the Gateway API CRDs (spec 006a) and the stub of the ServiceMonitor CRD; the current release of main runs in it; its kubeconfig is published to the runner")
        self.bring_up(ctx, work)
        base_tag = self.deploy_baseline(ctx, work, base_sha)
        self.connect(ctx)
        return base_tag

    def bring_up(self, ctx, work):
        rc = self.logged(ctx, "setup-dev", ["kind/setup-kind.sh", "--timeout", "420", "dev"])
        ctx.check("kind/setup-kind.sh creates the cluster (exit 0)", rc == 0)
        if rc != 0:
            raise Refused("the cluster could not be created")
        r = ctx.kubectl("apply", "-f", os.path.join(self.push_repo, "scripts", "cd", "tests", "fixtures", "servicemonitor-crd.yaml"))
        ctx.check("the stub of the ServiceMonitor CRD is applied", r.rc == 0)
        rc = self.logged(ctx, "gateway-api-crds", ["bash", "scripts/platform/gateway-api-crds.sh", "--apply", ctx.kubeconfig])
        ctx.check("the pinned Gateway API CRDs are applied", rc == 0)

    def deploy_baseline(self, ctx, work, base_sha):
        rc = self.logged(ctx, "apply-baseline", ["bash", os.path.join(self.push_repo, "scripts", "cd", "apply-env.sh"), "--env", "dev", "--all", "--kubeconfig", ctx.kubeconfig, "--rollout-timeout", "240", "--verify-registry"],
                         cwd=work.dir, timeout=900)
        ctx.check("apply-env.sh applies the baseline (main as it is) to dev: exit 0", rc == 0)
        base_tag = work.overlay_tag("app1")
        ctx.check(f"dev runs the tag the overlay of main names: app1 {base_tag}", lambda: observe.dep_tag(ctx, "app1") == base_tag)
        return base_tag

    def connect(self, ctx):
        rc = self.logged(ctx, "publish", ["bash", "runner/publish-kubeconfigs.sh", "--src-dir", ctx.kube_dir, "dev"])
        ctx.check("runner/publish-kubeconfigs.sh publishes the kubeconfig (loopback only, mode 640)", lambda: rc == 0 and oct(os.stat(os.path.join(PUBLISHED, "dev-cluster.kubeconfig")).st_mode & 0o777) == "0o640")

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
        r = ctx.sh.run([sys.executable, pe, "github", "--repo", self.github_repo, "--commit", revision, *ctx.base_args, *apps, "--workflow-run", str(run_id), "--event", "workflow_dispatch"], timeout=300)
        ctx.out(r.out.strip())
        ctx.check("push_events.py reads build_started, image_pushed, manifest_committed, change_detected, apply_started and apply_finished of every application from the dispatched run", r.rc == 0)
        r = ctx.events_py("cluster", *ctx.args, "--kubeconfig", ctx.kubeconfig, "--env", "dev", *apps, "--expect-image", f"ghcr.io/triplom/app1:{work.overlay_tag('app1')}")
        ctx.check("events.py cluster: every rollout is complete and app1 runs the baseline image, ready and all_ready are written", r.rc == 0)

    def collect_drift(self, ctx, work, app, ts_injected, run_id, conclusion):
        if run_id is None:
            return "none"
        pe = os.path.join(self.scripts_repo, "scripts", "events", "push_events.py")
        r = ctx.sh.run([sys.executable, pe, "github", "--repo", self.github_repo, "--commit", work.origin_main(), *ctx.base_args, "--app", app, "--workflow-run", str(run_id), "--event", "workflow_dispatch"],
                       timeout=300)
        ctx.out(r.out.strip())
        ctx.check("push_events.py reads the events of the run that corrected the drift", r.rc == 0)
        return "success" if conclusion == "success" else "failure"

    def run_checks(self, ctx, run_id):
        jobs = self.gh.jobs(run_id)
        ctx.check("the apply job ran on the self-hosted runner", any(j["name"] == self.log_job and "self-hosted" in j.get("labels", []) for j in jobs))

    def collect(self, ctx, work, change_sha, run_id, ts_push, new_tag):
        pe = os.path.join(self.scripts_repo, "scripts", "events", "push_events.py")
        r = ctx.sh.run([sys.executable, pe, "github", "--repo", self.github_repo, "--commit", change_sha, *ctx.base_args, "--app", "app1", "--workflow-run", str(run_id)], timeout=300)
        ctx.out(r.out.strip())
        ctx.check("push_events.py reads build_started, image_pushed, manifest_committed, change_detected, apply_started and apply_finished from the run", r.rc == 0)
        r = ctx.events_py("cluster", *ctx.args, "--kubeconfig", ctx.kubeconfig, "--env", "dev", "--app", "app1", "--expect-image", f"ghcr.io/triplom/app1:{new_tag}")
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
            if self.logged(ctx, "unpublish", ["bash", "runner/publish-kubeconfigs.sh", "--remove", "dev"]) != 0:
                ctx.out("WARNING: could not unpublish the kubeconfig of dev (runner/publish-kubeconfigs.sh --remove dev)")

    def down(self, ctx):
        self.unpublish(ctx)
        self.teardown_cluster(ctx)

    def abort(self, ctx):
        self.unpublish(ctx)
        self.teardown_cluster(ctx)


class PullDriver(Driver):
    github_repo = "triplom/infrastructure-repo-argocd"
    workflow = "ci-pipeline.yaml"
    log_job = "Build images / build-images"
    workflow_re = "ci-pipeline"
    variant = "poll"
    manual_action = "argocd/root.sh (the root application is started by hand)"
    empty_step = "1. a throw-away dev-cluster (spec 002), ArgoCD (spec 004) and the Gateway API CRDs (spec 008, no platform); no root application is started, so ArgoCD follows nothing"

    def __init__(self, gh, repo=REPO, push_repo=""):
        super().__init__(gh, repo, push_repo)
        self.scripts_repo = repo
        self.tables_script = os.path.join(repo, "argocd", "tests", "events_tables.py")
        self.watch = None
        self.watchf = ""

    @property
    def argoev(self):
        return os.path.join(self.repo, "scripts", "events", "argocd_events.py")

    def preflight(self, ctx):
        active, idle = self.gh.workflows_idle(self.workflow, self.workflow_re)
        ctx.check("the workflow ci-pipeline is active on main and none of its runs is in progress or queued", active and idle)
        ctx.check("no webhook of the repository points at a quick tunnel yet (the polling variant needs none, the webhook variant creates its own)", lambda: self.gh.quick_tunnel_hooks() == 0)
        ctx.check("no KIND cluster dev-cluster, qa-cluster or prod-cluster exists", lambda: self.no_clusters(ctx))

    def up(self, ctx, work, base_sha):
        ctx.step("1. a throw-away dev-cluster (spec 002), ArgoCD (spec 004), the Gateway API CRDs (spec 008, no platform) and the root application (spec 005); ArgoCD follows main as it is")
        self.bring_up(ctx, work)
        return self.deploy_baseline(ctx, work, base_sha)

    def bring_up(self, ctx, work):
        rc = self.logged(ctx, "setup-dev", ["kind/setup-kind.sh", "--timeout", "420", "dev"])
        ctx.check("kind/setup-kind.sh creates the cluster (exit 0)", rc == 0)
        rc = self.logged(ctx, "bootstrap", ["bash", "argocd/bootstrap.sh", "dev"]) if rc == 0 else 1
        ctx.check("argocd/bootstrap.sh installs ArgoCD (exit 0)", rc == 0)
        rc = self.logged(ctx, "no-platform", ["bash", "argocd/tests/fixtures/no-platform.sh", "--kubeconfig", ctx.kubeconfig]) if rc == 0 else 1
        ctx.check("the no-platform fixture installs the pinned Gateway API CRDs and the test-only HTTPRoute health (exit 0)", rc == 0)
        if rc != 0:
            raise Refused("the cluster, ArgoCD or the fixture failed")

    def root(self, ctx):
        rc = self.logged(ctx, "root", ["bash", "argocd/root.sh", "--revision", "main", "--values", "ci/order-values.yaml", "--no-grafana-secret", "--timeout", "900", "dev"], timeout=1500)
        ctx.check("argocd/root.sh starts the root application and every child is Synced and Healthy (exit 0)", rc == 0)
        return rc

    def deploy_baseline(self, ctx, work, base_sha):
        if self.root(ctx) != 0:
            raise Refused("the root application did not converge")
        self.detection(ctx)
        for a in self.apps:
            ctx.check(f"{a}-dev follows {base_sha[:7]} (main as it is): Synced, Healthy, operation Succeeded", lambda a=a: observe.converged(observe.application(ctx, f"{a}-dev"), base_sha))
        base_tag = work.overlay_tag("app1")
        ctx.check(f"dev runs the tag the overlay of main names: app1 {base_tag}", lambda: observe.dep_tag(ctx, "app1") == base_tag)
        with open(ctx.path("applications-before.json"), "w") as f:
            json.dump(self._without_managed(observe.application(ctx, "app1-dev")), f, indent=2)
        return base_tag

    def detection(self, ctx):
        if self.variant == "webhook":
            rc = self.logged(ctx, "set-detection", ["bash", "argocd/set-detection.sh", "webhook", "dev"], env={"DETECTION_DNS_WAIT": "720"}, timeout=1500)
            ctx.check("argocd/set-detection.sh webhook deploys the relay and creates the GitHub webhook of its quick tunnel (exit 0)", rc == 0)
        else:
            rc = self.logged(ctx, "set-detection", ["bash", "argocd/set-detection.sh", "poll", "dev"])
            ctx.check("argocd/set-detection.sh poll records the variant: ArgoCD as installed, no webhook (exit 0)", rc == 0)
        if rc != 0:
            raise Refused("the detection variant could not be set")
        r = ctx.sh.run(["bash", "argocd/set-detection.sh", "--status", "dev"], cwd=self.repo, env=tools_env(self.repo, ctx), timeout=300)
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

    @staticmethod
    def _without_managed(app):
        app = dict(app)
        meta = dict(app.get("metadata", {}))
        meta.pop("managedFields", None)
        app["metadata"] = meta
        return app

    def begin(self, ctx, existing=True):
        self.watchf = ctx.path("watch.jsonl")
        self.watch = ctx.sh.spawn([sys.executable, self.argoev, "watch", "--kubeconfig", ctx.kubeconfig, "--env", "dev", "--out", self.watchf], ctx.path("watch.err"), ctx.path("watch.err"), env=tools_env(self.repo, ctx))
        if not existing:
            ctx.clock.sleep(5)
            return

        def watched():
            rows = read_jsonl(self.watchf)
            return all(any(r.get("app") == f"{a}-dev" for r in rows) for a in self.apps)
        ctx.check("the watch has a first record of every application before anything is changed", lambda: wait_until(ctx.clock, 60, watched))

    def stop_watch(self):
        if self.watch is not None:
            self.watch.stop()
            self.watch = None

    def collect(self, ctx, work, change_sha, run_id, ts_push, new_tag):
        r = ctx.sh.run([sys.executable, self.argoev, "github", "--repo", self.github_repo, "--commit", change_sha, *ctx.args, "--workflow-run", str(run_id)], timeout=300)
        ctx.out(r.out.strip())
        ctx.check("argocd_events.py github reads build_started, image_pushed and manifest_committed from the run and finds the tag commit", r.rc == 0)
        m = re.search(r"tag_commit=([0-9a-f]{40})", r.out)
        c2 = m.group(1) if m else ""
        ctx.append_csv("state.csv", f"tag_commit,{c2}")
        ctx.check("the tag commit is a 40-character sha and the head of main", bool(c2) and work.origin_main() == c2)
        if not c2:
            raise Refused("no tag commit: ArgoCD has nothing to follow")
        ctx.check(f"app1-dev follows the tag commit {c2[:7]}: Synced, Healthy, operation Succeeded (within 15 minutes)", lambda: wait_until(ctx.clock, 900, lambda: observe.converged(observe.application(ctx, "app1-dev"), c2)))

        def cluster():
            return ctx.events_py("cluster", *ctx.args, "--kubeconfig", ctx.kubeconfig, "--env", "dev", "--app", "app1", "--expect-image", f"ghcr.io/triplom/app1:{new_tag}").rc == 0
        ctx.check("the pods of app1 run the new image and the rollout is complete: ready and all_ready are written (events.py cluster, within 2 minutes)", lambda: wait_until(ctx.clock, 120, cluster))
        ctx.clock.sleep(5)
        self.stop_watch()
        with open(ctx.path("applications-after.json"), "w") as f:
            json.dump(self._without_managed(observe.application(ctx, "app1-dev")), f, indent=2)
        r = ctx.sh.run([sys.executable, self.argoev, "events", "--watch", self.watchf, "--revision", c2, "--since", ts_push, *ctx.args, "--app", "app1"], timeout=300)
        ctx.out(r.out.strip())
        ctx.check("argocd_events.py events: change_detected (the first record that names the revision), apply_started and apply_finished", r.rc == 0)
        ctx.check("the watch has no gap", lambda: not any(r.get("gap") is True for r in read_jsonl(self.watchf)))
        return c2

    def await_delivered(self, ctx, work, revision, new_tag):
        ctx.check(f"app1-dev follows {revision[:7]}: Synced, Healthy, operation Succeeded (within 15 minutes)",
                  lambda: wait_until(ctx.clock, 900, lambda: observe.converged(observe.application(ctx, "app1-dev"), revision)))

    def collect_first_deploy(self, ctx, work, revision, run_id, ts_action):
        ctx.check(f"every Application follows {revision[:7]}: Synced, Healthy, operation Succeeded (within 15 minutes)",
                  lambda: wait_until(ctx.clock, 900, lambda: all(observe.converged(observe.application(ctx, f"{a}-dev"), revision) for a in self.apps)))
        apps = [x for a in self.apps for x in ("--app", a)]

        def cluster():
            return ctx.events_py("cluster", *ctx.args, "--kubeconfig", ctx.kubeconfig, "--env", "dev", *apps, "--expect-image", f"ghcr.io/triplom/app1:{work.overlay_tag('app1')}").rc == 0
        ctx.check("every rollout is complete and app1 runs the baseline image: ready and all_ready are written (events.py cluster, within 2 minutes)", lambda: wait_until(ctx.clock, 120, cluster))
        ctx.clock.sleep(5)
        self.stop_watch()
        with open(ctx.path("applications-after.json"), "w") as f:
            json.dump(self._without_managed(observe.application(ctx, "app1-dev")), f, indent=2)
        r = ctx.sh.run([sys.executable, self.argoev, "events", "--watch", self.watchf, "--revision", revision, "--since", ts_action, "--created", *ctx.args, *apps], timeout=300)
        ctx.out(r.out.strip())
        ctx.check("argocd_events.py events --created: the Applications were created after the action and watched from their creation; change_detected, apply_started and apply_finished", r.rc == 0)
        ctx.check("the watch has no gap", lambda: not any(r.get("gap") is True for r in read_jsonl(self.watchf)))

    def collect_drift(self, ctx, work, app, ts_injected, run_id, conclusion):
        ctx.clock.sleep(5)
        self.stop_watch()
        with open(ctx.path("applications-after.json"), "w") as f:
            json.dump(self._without_managed(observe.application(ctx, f"{app}-dev")), f, indent=2)
        r = ctx.sh.run([sys.executable, self.argoev, "drift", "--watch", self.watchf, "--since", ts_injected, "--app", app, *ctx.args], timeout=300)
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

    def settle(self, ctx, work, final_sha, base_tag):
        ctx.check(f"app1-dev follows the head of main again ({final_sha[:7]}): Synced, Healthy, operation Succeeded (within 15 minutes)",
                  lambda: wait_until(ctx.clock, 900, lambda: observe.converged(observe.application(ctx, "app1-dev"), final_sha)))

    def remove_hooks(self, ctx):
        rc = self.logged(ctx, "cleanup-hooks", ["bash", "argocd/set-detection.sh", "--cleanup-hooks", "--yes"])
        if rc != 0:
            ctx.out("WARNING: could not remove the webhook of the quick tunnel (argocd/set-detection.sh --cleanup-hooks --yes)")

    def post_checks(self, ctx):
        if self.variant == "webhook":
            self.remove_hooks(ctx)
            ctx.check("no webhook of the repository points at a quick tunnel any more", lambda: self.gh.quick_tunnel_hooks() == 0)

    def down(self, ctx):
        self.stop_watch()
        if ctx.keep:
            ctx.out("note: --keep: the cluster stays for the screenshots; remove it with run.py --phase abort")
            return
        self.teardown_cluster(ctx)

    def abort(self, ctx):
        self.stop_watch()
        self.remove_hooks(ctx)
        self.teardown_cluster(ctx)


class PullPollDriver(PullDriver):
    treatment = "pull-polling"
    variant = "poll"


class PullHookDriver(PullDriver):
    treatment = "pull-webhook"
    variant = "webhook"


DRIVERS = {"push": PushDriver, "pull-polling": PullPollDriver, "pull-webhook": PullHookDriver}
