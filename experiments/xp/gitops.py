"""Git and GitHub for the runner (spec 013a): the work clone through which a scenario changes `main` and undoes it, and the calls to `gh` with their retries.

A Git stimulus is undone by `git revert` on top of origin/main, never by a force push; the commit messages never carry the CI-skip marker (the pipelines must run for them).
"""
import json
import os
import re

from xp import synthetic
from xp.core import DEFAULT_ENV, Refused

AUTHOR = ("experiment-runner", "experiment-runner@users.noreply.github.com")
GIT_ENV = {"GIT_TERMINAL_PROMPT": "0"}
DEFECT_ANCHOR = "APP_NAME ="
DEFECT = ('if os.environ.get("LOG_LEVEL") == "debug":\n'  # dev: the deliberate defect of 013c fails in the overlay that sets the level, which is the dev one
          '    logging.critical("spec 013c, deliberate defect: the process ends when LOG_LEVEL is debug, the level the dev overlay sets and neither the smoke test nor the cluster pull of the pipeline sets")\n'
          '    raise SystemExit(3)\n\n')
BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*-scale$")
PROMO_BRANCH_RE = re.compile(r"^promo-[A-Za-z0-9][A-Za-z0-9._-]*$")
LAG_TAG_RE = re.compile(r"^sha-[0-9a-f]{7}$")
SKIP_CI_RE = re.compile(r"(skip[ _-]?ci|ci[ _-]?skip)", re.I)
INVALID_ANCHOR = "        image: ghcr.io/triplom/"
INVALID_LINE = "        imagePullPolicy: Sometimes\n"


class Work:
    def __init__(self, sh, url, directory, git_env=None):
        self.sh, self.url, self.dir = sh, url, directory
        self.env = dict(GIT_ENV)
        if git_env:
            self.env.update(git_env)

    def run(self, *args):
        return self.sh.run(["git", "-C", self.dir, "-c", f"user.name={AUTHOR[0]}", "-c", f"user.email={AUTHOR[1]}", "-c", "commit.gpgsign=false", *args], env=self.env, timeout=300)

    def git(self, *args):
        r = self.run(*args)
        if r.rc != 0:
            raise RuntimeError(f"git {' '.join(args[:3])} failed: {r.err.strip()[:300]}")
        return r.out.strip()

    def clone(self):
        self.sh.run(["rm", "-rf", self.dir])
        r = self.sh.run(["git", "clone", "-q", self.url, self.dir], env=self.env, timeout=300)
        if r.rc != 0:
            raise RuntimeError(f"git clone failed: {r.err.strip()[:300]}")

    def head(self):
        return self.git("rev-parse", "HEAD")

    def origin_main(self):
        self.git("fetch", "-q", "origin", "main")
        return self.git("rev-parse", "origin/main")

    def overlay_tag(self, app, env=DEFAULT_ENV, ref="main"):
        """The newTag the overlay of `app` names on origin/<ref> (main unless a branch of the run is named)."""
        self.git("fetch", "-q", "origin", ref)
        text = self.git("show", f"origin/{ref}:apps/{app}/overlays/{env}/kustomization.yaml")
        m = re.search(r'^\s*newTag:\s*"?([^"\s#]+)', text, re.M)
        if not m:
            raise RuntimeError(f"apps/{app}/overlays/{env}/kustomization.yaml names no newTag")
        return m.group(1)

    def tree(self, path):
        return self.git("rev-parse", f"HEAD:{path}")

    def tree_of(self, ref="main"):
        """The tree of origin/<ref>: two commits with the same tree hold the same files."""
        self.git("fetch", "-q", "origin", ref)
        return self.git("rev-parse", f"origin/{ref}^{{tree}}")

    def commits_after(self, base, ref="main"):
        """The commits of origin/<ref> above `base`, the oldest first."""
        self.git("fetch", "-q", "origin", ref)
        return self.git("rev-list", "--reverse", f"{base}..origin/{ref}").split()

    def author(self, sha):
        """The name of the author of one commit."""
        return self.git("show", "-s", "--format=%an", sha)

    def changed_files(self, sha):
        return self.git("show", "--name-only", "--format=", sha).split()

    def commit_change(self, app, run_id, message, defect=False):
        """A source change of `app` (a comment appended to src/<app>/app.py) committed and pushed to main; returns the sha. The caller records the time `git push` returned.
        With `defect` (spec 013c) the change also inserts the four lines of the deliberate defect (exit code 3 is the one gunicorn's master stops for: any other code and it starts the worker again, the container keeps running and the pod never crash-loops) before the first constant of the module."""
        target = os.path.join(self.dir, "src", app, "app.py")
        if not os.path.isfile(target):
            raise Refused(f"src/{app}/app.py does not exist in the clone")
        with open(target) as f:
            lines = f.readlines()
        if defect:
            at = next((i for i, line in enumerate(lines) if line.startswith(DEFECT_ANCHOR)), None)
            if at is None:
                raise Refused(f"src/{app}/app.py has no line starting with `{DEFECT_ANCHOR}`: the defect has no place")
            lines[at:at] = [DEFECT]
        lines.append(f"\n# spec 013a: the source change of the run {run_id} (reverted by the same run)\n")
        with open(target, "w") as f:
            f.writelines(lines)
        self.git("commit", "-q", "-am", message)
        self.git("push", "-q", "origin", "main")
        return self.head()

    def app_source(self, app):
        """The base and the dev overlay of `app` in the clone, {path: text}, for the synthetic copies (spec 013d)."""
        directory = os.path.join(self.dir, "apps", app)
        if not os.path.isdir(directory):
            raise Refused(f"apps/{app} does not exist in the clone")
        return synthetic.source_files(directory)

    def commit_synthetic(self, files, message, branch=None):
        """The synthetic applications (spec 013d): `files` ({path: text}, every path a synthetic one) written, committed as ONE commit and pushed; returns the sha. It changes nothing the pipelines
        of the push repository watch (no source, no overlay of a real application, no workflow). Without `branch` the commit is on main; with one (`<run id>-scale`, a new branch from origin/main that
        no workflow watches) main is not touched, and a branch that exists is never overwritten (no force)."""
        if branch is not None and (not BRANCH_RE.match(branch) or ".." in branch):
            raise Refused(f"'{branch}' is not the name of the branch of a scale run (<run id>-scale)")
        if not files:
            raise Refused("no synthetic file to commit")
        bad = sorted(p for p in files if not synthetic.is_synthetic_path(p))
        if bad:
            raise Refused(f"a stimulus of the scale scenarios may touch the synthetic applications only: {bad[:3]}")
        if branch:
            self.git("fetch", "-q", "origin", "main")
            self.git("checkout", "-q", "-B", branch, "origin/main")
        try:
            for rel, text in files.items():
                target = os.path.join(self.dir, rel)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "w") as f:
                    f.write(text)
            self.git("add", "--", *files)
            self.git("commit", "-q", "-m", message)
            self.git("push", "-q", "origin", branch or "main")
            return self.head()
        finally:
            if branch:
                self.git("checkout", "-q", "main")

    def commit_lag(self, app, env, tag, message, branch=None):
        """The preparation of the promotion (spec 013e, e2): the overlay `env` of `app` set to the older immutable `tag` in ONE commit of that one file, by the runner. Committed in the clone and not
        published: the caller looks at it first and `publish_lag` pushes it. Without `branch` the commit is on main; with one (`promo-<run id>`, a new branch from origin/main that no workflow watches)
        main is not touched, and a branch that exists on origin is never overwritten. Returns the sha."""
        if env not in ("qa", "prod"):
            raise Refused(f"the lag is set in the overlay of the target, qa or prod, not '{env}': the pipeline of the build writes the dev overlay")  # dev: the pipeline of the build writes the dev overlay
        if not LAG_TAG_RE.match(tag):
            raise Refused(f"'{tag}' is not an immutable tag (sha-<7 lowercase hex>)")
        if SKIP_CI_RE.search(message):
            raise Refused("the message of the preparation must not skip CI: the checks of the repository are part of what the run does to it")
        if branch is not None and (not PROMO_BRANCH_RE.match(branch) or ".." in branch):
            raise Refused(f"'{branch}' is not the name of the promotion branch of a run (promo-<run id>)")
        target = os.path.join(self.dir, "apps", app, "overlays", env, "kustomization.yaml")
        if not os.path.isfile(target):
            raise Refused(f"apps/{app}/overlays/{env}/kustomization.yaml does not exist in the clone")
        if self.git("status", "--porcelain"):
            raise Refused("the clone has changes that are not committed")
        if branch:
            self.git("fetch", "-q", "origin", "main")
            if self.git("ls-remote", "--heads", "origin", branch):
                raise Refused(f"the branch {branch} exists on origin already: it is never overwritten")
            self.git("checkout", "-q", "-B", branch, "origin/main")
        try:
            with open(target) as f:
                text = f.read()
            new, n = re.subn(r"^(\s*newTag:\s*)\"?[^\"\s#]+\"?", lambda m: f"{m.group(1)}{tag}", text, flags=re.M)
            if n != 1:
                raise Refused(f"apps/{app}/overlays/{env}/kustomization.yaml has {n} newTag lines: the lag is for an application with one image")
            if new == text:
                raise Refused(f"apps/{app}/overlays/{env}/kustomization.yaml names {tag} already: nothing would change")
            with open(target, "w") as f:
                f.write(new)
            self.git("add", "--", os.path.relpath(target, self.dir))
            self.git("commit", "-q", "-m", message)
            return self.head()
        except BaseException:
            self.git("reset", "-q", "--hard", "origin/main" if branch else "HEAD")
            self.git("checkout", "-q", "main")
            raise

    def publish_lag(self, branch=None):
        """Push the commit of `commit_lag` (never forced); the clone is on main again. Returns the sha."""
        sha = self.head()
        if branch is not None and (not PROMO_BRANCH_RE.match(branch) or ".." in branch):
            raise Refused(f"'{branch}' is not the name of the promotion branch of a run (promo-<run id>)")
        self.git("push", "-q", "origin", f"{branch or 'main'}:{branch or 'main'}")
        if branch:
            self.git("checkout", "-q", "main")
        return sha

    def delete_promotion_branch(self, branch):
        """The promotion branch of a run is deleted from origin (promo-<run id> only: never main, never a branch of the workflow)."""
        if not PROMO_BRANCH_RE.match(branch) or ".." in branch:
            raise Refused(f"'{branch}' is not the name of the promotion branch of a run (promo-<run id>): it is not deleted")
        self.git("push", "-q", "origin", "--delete", branch)

    def branch_head(self, branch):
        """The commit a scale branch has on origin, or None."""
        return self.git("ls-remote", "--heads", "origin", branch).split("\t")[0] or None

    def delete_branch(self, branch):
        """The branch of a scale run is deleted from origin (a branch of a scale run only: never main)."""
        if not BRANCH_RE.match(branch) or ".." in branch:
            raise Refused(f"'{branch}' is not the name of the branch of a scale run (<run id>-scale): it is not deleted")
        self.git("push", "-q", "origin", "--delete", branch)

    def commit_invalid(self, app, run_id, message):
        """A manifest that the API server refuses (spec 013c): an `imagePullPolicy` that is not one of Always, IfNotPresent or Never, one line below the image of apps/<app>/base/deployment.yaml; committed
        and pushed to main, returns the sha. It changes nothing the pipelines watch (no source, no overlay, no workflow)."""
        target = os.path.join(self.dir, "apps", app, "base", "deployment.yaml")
        if not os.path.isfile(target):
            raise Refused(f"apps/{app}/base/deployment.yaml does not exist in the clone")
        with open(target) as f:
            lines = f.readlines()
        at = next((i for i, line in enumerate(lines) if line.startswith(INVALID_ANCHOR) and line.rstrip("\n").endswith(app)), None)
        if at is None:
            raise Refused(f"apps/{app}/base/deployment.yaml has no line `{INVALID_ANCHOR}{app}`: the invalid line has no place")
        lines.insert(at + 1, INVALID_LINE)
        with open(target, "w") as f:
            f.writelines(lines)
        self.git("commit", "-q", "-am", message)
        self.git("push", "-q", "origin", "main")
        return self.head()

    def revert(self, sha):
        """Revert `sha` on top of origin/main and push (never forced; a rebase and three attempts when main moved); returns the revert's sha."""
        self.git("fetch", "-q", "origin", "main")
        self.git("checkout", "-q", "-B", "main", "origin/main")
        self.git("revert", "--no-edit", sha)
        for attempt in range(1, 4):
            if self.run("push", "-q", "origin", "main").rc == 0:
                break
            if attempt == 3:
                raise RuntimeError("the revert could not be pushed")
            self.git("pull", "-q", "--rebase", "origin", "main")
        return self.head()

    def commits_since(self, base, branch="main"):
        self.git("fetch", "-q", "origin", branch)
        return int(self.git("rev-list", "--count", f"{base}..origin/{branch}"))

    def sources_equal(self, base, path="src"):
        self.git("fetch", "-q", "origin", "main")
        return self.run("diff", "--quiet", base, "origin/main", "--", path).rc == 0

    def dev_tag_history(self, app, env=DEFAULT_ENV):
        """The tags the overlay of `app` in `env` named in the history of origin/main, the newest first, each once."""
        self.git("fetch", "-q", "origin", "main")
        path = f"apps/{app}/overlays/{env}/kustomization.yaml"
        tags = []
        for sha in self.git("log", "--format=%H", "origin/main", "--", path).split():
            m = re.search(r"newTag:\s*(\S+)", self.git("show", f"{sha}:{path}"))
            if m and m.group(1) not in tags:
                tags.append(m.group(1))
        return tags

    def numstat(self, sha):
        """(files touched, lines changed) of one commit."""
        out = self.git("show", "--numstat", "--format=", sha)
        files = lines = 0
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) == 3:
                files += 1
                lines += sum(int(p) for p in parts[:2] if p.isdigit())
        return files, lines


class Gh:
    """`gh` with the retries of the earlier runs (4 attempts, 5 s apart); every call names the repository explicitly."""

    def __init__(self, sh, clock, repo, env=None):
        self.sh, self.clock, self.repo, self.env = sh, clock, repo, env

    def call(self, *args, timeout=120):
        last = None
        for _ in range(4):
            last = self.sh.run(["gh", *args], env=self.env, timeout=timeout)
            if last.rc == 0:
                return last.out
            self.clock.sleep(5)
        raise RuntimeError(f"gh {' '.join(args[:3])} failed: {last.err.strip()[:200]}")

    def api(self, path, jq=None):
        args = ["api", path] + (["--jq", jq] if jq else [])
        return self.call(*args).strip()

    def find_run(self, workflow, sha, tries=60):
        """The run of `workflow` that the push of `sha` started; None when none appears within about five minutes."""
        for _ in range(tries):
            out = self.call("run", "list", "--repo", self.repo, "--workflow", workflow, "--event", "push", "--commit", sha, "--limit", "5", "--json", "databaseId", "--jq", ".[0].databaseId // empty").strip()
            if out:
                return out
            self.clock.sleep(5)
        return None

    def latest_run_id(self, workflow):
        """The highest run id of `workflow` (0 without a run): what a dispatch is compared with."""
        out = self.call("run", "list", "--repo", self.repo, "--workflow", workflow, "--limit", "1", "--json", "databaseId", "--jq", ".[0].databaseId // 0").strip()
        return int(out or 0)

    def dispatch(self, workflow, ref, inputs=None):
        """One `workflow_dispatch` request (with the inputs of the workflow, in the order given), never retried: a request that failed after it was sent would dispatch twice."""
        fields = [x for k, v in (inputs or {}).items() for x in ("-f", f"{k}={v}")]
        r = self.sh.run(["gh", "workflow", "run", workflow, "--repo", self.repo, "--ref", ref, *fields], env=self.env, timeout=120)
        if r.rc != 0:
            raise RuntimeError(f"gh workflow run {workflow} failed: {r.err.strip()[:200]}")

    def find_dispatched(self, workflow, above, tries=60):
        """The run of a dispatch: the lowest run id of `workflow` above `above` (the highest before the dispatch), event workflow_dispatch; None when none appears within about five minutes."""
        for _ in range(tries):
            out = self.call("run", "list", "--repo", self.repo, "--workflow", workflow, "--event", "workflow_dispatch", "--limit", "10", "--json", "databaseId",
                            "--jq", f"[.[] | select(.databaseId > {int(above)}) | .databaseId] | min // empty").strip()
            if out:
                return out
            self.clock.sleep(5)
        return None

    def open_prs(self, base):
        """The open pull requests whose base is `base`: [{number, headRefName, baseRefName, isDraft, headRefOid}]."""
        out = self.call("pr", "list", "--repo", self.repo, "--state", "open", "--base", base, "--json", "number,headRefName,baseRefName,isDraft,headRefOid", "--limit", "30")
        return json.loads(out or "[]")

    def merge_pr(self, number, head_sha):
        """One merge (a merge commit) of the pull request at the commit that was looked at, never retried: a merge that failed after it was sent would be reported as a second merge."""
        r = self.sh.run(["gh", "pr", "merge", str(number), "--repo", self.repo, "--merge", "--match-head-commit", head_sha], env=self.env, timeout=120)
        if r.rc != 0:
            raise RuntimeError(f"gh pr merge {number} failed: {r.err.strip()[:200]}")

    def pr_view(self, number):
        """{state, mergedAt, mergeCommit} of a pull request."""
        return json.loads(self.call("pr", "view", str(number), "--repo", self.repo, "--json", "state,mergedAt,mergeCommit"))

    def delete_ref(self, branch):
        """The branch is deleted from the repository (the caller has checked that it is the run's own)."""
        self.call("api", "-X", "DELETE", f"repos/{self.repo}/git/refs/heads/{branch}")

    def run_status(self, run_id):
        """(status, conclusion) of a run at this moment, without waiting for it: the conclusion is an empty string until the run completes."""
        out = self.call("run", "view", str(run_id), "--repo", self.repo, "--json", "status,conclusion", "--jq", '[.status, .conclusion] | @tsv')
        status, _, conclusion = out.rstrip("\n").partition("\t")
        return status, conclusion

    def wait_run(self, run_id, limit=2700):
        """Until the run completes (`gh run watch`; an error of the watch is not an error of the run); returns its conclusion."""
        self.sh.run(["gh", "run", "watch", str(run_id), "--repo", self.repo, "--interval", "10"], env=self.env, timeout=limit)
        return self.call("run", "view", str(run_id), "--repo", self.repo, "--json", "conclusion", "--jq", ".conclusion").strip()

    def jobs(self, run_id):
        return json.loads(self.api(f"repos/{self.repo}/actions/runs/{run_id}/jobs"))["jobs"]

    def workflows_idle(self, workflow, name_re):
        """(the workflow is active on main, none of its runs is in progress or queued)."""
        wfs = json.loads(self.api(f"repos/{self.repo}/actions/workflows"))["workflows"]
        active = [w for w in wfs if re.search(name_re, w["path"]) and w["state"] == "active"]
        runs = json.loads(self.call("run", "list", "--repo", self.repo, "--workflow", workflow, "--limit", "20", "--json", "status"))
        return len(active) == 1, all(r["status"] == "completed" for r in runs)

    def quick_tunnel_hooks(self):
        return int(self.api(f"repos/{self.repo}/hooks", '[.[] | select(.config.url | test("trycloudflare.com"))] | length'))
