"""Static checks of the experiment runner (spec 013a): the safety rules of the real runs (explicit kubeconfig, no use-context, no forced push, no `|| true`, no shell strings, the user's
kubeconfig never named, `--github` required), the contract with the pipelines and scripts the drivers call, no treatment name in the scenarios, the matrix and its document in agreement,
every expectation sourced, the fields of the result documented.

Spec 013b adds: the scenario module and the sampler name no treatment, the stages are the only place a scenario gets its environment from, the drifts commit nothing, the window and the limit of
the drifts are one value in the runner, the matrix and its document, and the cells that are not run say why (a hypothesis).

Spec 013c adds: the parameters of the faults are one value in the runner and in the matrix; the fault scenarios commit only their stimulus and undo it through the one helper; the only docker
commands are the three of the pause of the node (`port`, `pause`, `unpause`), `pause` is behind the port check, the node is never named by a literal, every pause is resumed in a `finally` and
in the abort.

Spec 013d adds: the scale parameters are one value in the runner and in the matrix; the scale scenarios commit their one stimulus through `commit_synthetic` only and revert it once; the scales
are in the registry; the cell of the scales that is not run says why.

Called by static_checks.py (run_checks); `mutations()` gives the deliberate drifts of its self-test. No cluster and no network needed.
"""
import ast
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "experiments")))

RUN = "experiments/run.py"
XP = ("experiments/xp/core.py", "experiments/xp/gitops.py", "experiments/xp/observe.py", "experiments/xp/results.py", "experiments/xp/sampler.py", "experiments/xp/drivers.py", "experiments/xp/scenarios.py",
      "experiments/xp/synthetic.py", "experiments/xp/bootstrap.py")
PLOT = "experiments/plot_samples.py"
PLOT_SCALE = "experiments/plot_scale.py"
IMPLEMENTED = ("013a", "013b", "013c", "013d", "013e", "013f")
FAULTS = ("bad_image", "invalid_manifest", "api_outage")
SCENARIO_FUNCTIONS = ("run", "rollback", "first_deploy", "stimulus_synthetic", "drift", *FAULTS, "promotion", "bootstrap_scenario")
PROMOTION_PARAMETERS = {"PROMOTION_SOURCE": "source", "PROMOTION_LAG_APP": "lag_app", "PROMOTION_LAG_TAG": "lag_tag", "PROMOTION_READY_LIMIT": "ready_limit_seconds"}
PARAMETERS = {"DRIFT_WINDOW": "drift_window_seconds", "DRIFT_LIMIT": "drift_limit_seconds", "BAD_IMAGE_WINDOW": "bad_image_window_seconds", "INVALID_MANIFEST_WINDOW": "invalid_manifest_window_seconds",
              "QUIET_SECONDS": "quiet_seconds", "OUTAGE_SECONDS": "outage_seconds", "OUTAGE_RECOVERY": "outage_recovery_seconds", "SCALE_READY_LIMIT": "scale_ready_limit_seconds"}
COMMITS_BY_HAND = re.compile(r"commit_change|commit_invalid|work\.git\(|work\.run\(|\"push\"|\"commit\"")
STIMULUS = re.compile(r"\bwork\.commit_(?:change|invalid)\(")
GIT_BY_HAND = re.compile(r"work\.(?:git|run)\(|\.revert\(")
DOCKER_COMMANDS = {"port", "pause", "unpause", "ps", "image"}  # ps and image (inspect only) read: the empty host of a bootstrap
ENVIRONMENT_CALLS = re.compile(r"\bdrv\.(up|bring_up|deploy_baseline|connect|down|post_checks|preflight|begin)\(")
COMMITS = re.compile(r"commit_change|\.revert\(|work\.git\(|\"push\"|\"commit\"")
MATRIX = "experiments/matrix.json"
TABLES = "experiments/matrix_tables.py"
DOC = "docs/validation-matrix.md"
TEST = "experiments/tests/runner_test.py"
WORKFLOW_FILE = ".github/workflows/experiments-checks.yaml"
FILES = (RUN, *XP, PLOT, PLOT_SCALE, MATRIX, TABLES, TEST, DOC, WORKFLOW_FILE, "experiments/README.md", "experiments/analysis.py", "experiments/analysis_figures.py", "experiments/tests/analysis_test.py", "specs/013a-runner-core/spec.md", "specs/013a-runner-core/plan.md",
         "specs/013b-scenarios-drift-rollback-first-deploy/spec.md", "specs/013b-scenarios-drift-rollback-first-deploy/plan.md", "validation/expected.json", "validation/findings.json", "experiments/defects_check.py", "specs/013-validation-matrix-and-parity/defects.md")
PULL_SCRIPTS = ("kind/setup-kind.sh", "kind/teardown-kind.sh", "argocd/bootstrap.sh", "argocd/tests/fixtures/no-platform.sh", "argocd/root.sh", "argocd/set-detection.sh", "root-app/ci/order-values.yaml",
                "scripts/events/argocd_events.py", "scripts/events/events.py", "scripts/evidence/collect-ci-run.sh", "scripts/evidence/term_shot.py", "scripts/evidence/env_manifest.py",
                "argocd/tests/events_tables.py")
PUSH_SCRIPTS = ("kind/setup-kind.sh", "kind/teardown-kind.sh", "scripts/cd/apply-env.sh", "runner/publish-kubeconfigs.sh", "scripts/platform/gateway-api-crds.sh", "scripts/cd/tests/fixtures/servicemonitor-crd.yaml",
                "scripts/cd/tests/events_tables.py", "scripts/events/push_events.py")
FORBIDDEN = (
    (r"use-context|set-context", "changes the current kubectl context"),
    (r"\|\|\s*true", "masks a failure with `|| true`"),
    (r"--force|--force-with-lease|\"-f\",\s*\"origin\"", "forces a push"),
    (r"\[skip ci\]", "carries the CI-skip marker in a message"),
    (r"shell\s*=\s*True", "runs a command string through a shell"),
    (r"(?<![A-Z_])KUBECONFIG\b", "sets or reads the KUBECONFIG environment variable (the kubeconfig is always an explicit file)"),
    (r"pending_deployments", "approves a deployment"),
)
TREATMENT_NAMES = re.compile(r"\b(PushDriver|PullDriver|PullPollDriver|PullHookDriver)\b|ctx\.treatment\s*[=!]=|[\"'](push|pull-polling|pull-webhook|argocd|deploy-apps|ci-pipeline)[\"']")
SOURCE = re.compile(r"`([\w./-]+\.(?:md|tpl|sh|yaml|py|json)|[\w./-]+/)`")


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def exists(root, rel):
    return os.path.exists(os.path.join(root, rel))


def push_repo(root):
    env = os.environ.get("PUSH_REPO")
    cand = [env] if env else []
    cand.append(os.path.abspath(os.path.join(root, "..", "..", "push-based", "infrastructure-repo")))
    return next((c for c in cand if c and os.path.isdir(c) and not os.path.islink(root)), None)


def constant(code, name):
    m = re.search(rf'^\s*{name}\s*=\s*(.+)$', code, re.M)
    return re.sub(r"\s+#\s.*$", "", m.group(1)).strip() if m else ""


def strip_comment_lines(text):
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def code_only(text):
    return re.sub(r'''""".*?"""''', "", strip_comment_lines(text), flags=re.S)


def function_source(code, name):
    """The source of the top-level function `name` up to the next top-level definition."""
    m = re.search(rf"^def {name}\(.*?(?=^def |^[A-Z_]+ = |\Z)", code, re.M | re.S)
    return m.group(0) if m else ""


def method_source(code, name):
    """The source of the method `name` of a class, up to the next method, class or top-level definition."""
    m = re.search(rf"^    def {name}\(.*?(?=^    def |^class |^def |\Z)", code, re.M | re.S)
    return m.group(0) if m else ""


def implemented_scenarios(code):
    """The scenarios the registry of scenarios.py names, read from its text: the constants, the kinds of drift and the registry lines."""
    names = {v for _, v in re.findall(r'^(NAME|ROLLBACK|FIRST_DEPLOY|BAD_IMAGE|INVALID_MANIFEST|API_OUTAGE|PROMOTION|BOOTSTRAP) = "([^"]+)"', code, re.M)}
    kinds = re.search(r"^DRIFT_KINDS = \(([^)]*)\)", code, re.M)
    names |= {f"drift-{k}" for k in re.findall(r'"([^"]+)"', kinds.group(1))} if kinds else set()
    scales = scale_synthetic(code)
    names |= set(scales)
    registry = all(x in code for x in ("SCENARIOS = {BOOTSTRAP: (bootstrap_scenario, abort), NAME: (run, abort), ROLLBACK: (rollback, abort), FIRST_DEPLOY: (first_deploy, abort), BAD_IMAGE: (bad_image, abort), INVALID_MANIFEST: (invalid_manifest, abort), API_OUTAGE: (api_outage, abort), PROMOTION: (promotion, abort_promotion)}", 'SCENARIOS.update({f"drift-{k}": (functools.partial(drift, kind=k), abort)',
                                   "SCENARIOS.update({name: (functools.partial(first_deploy, scenario=name, synthetic_apps=count), abort) for name, count in SCALE_SYNTHETIC.items()})")) and bool(scales)
    return names, registry


def scale_synthetic(code):
    """The dict SCALE_SYNTHETIC of scenarios.py, read as a literal ({} when it is missing or is not one)."""
    m = re.search(r"^SCALE_SYNTHETIC = (\{[^}]*\})$", code, re.M)
    try:
        value = ast.literal_eval(m.group(1)) if m else {}
    except (ValueError, SyntaxError):
        value = {}
    return value if isinstance(value, dict) else {}


DEV_WORD = re.compile(r"(?<![A-Za-z/])dev(?![A-Za-z])")
DEV_MARK = re.compile(r"#\s*dev:\s*\S.{8,}")


def dev_literals(text):
    """The string constants of the code of `text` that name `dev` as a word, outside docstrings, and whose statement has no `# dev: <reason>` comment (spec 013e, e1): [(line, start of the
    string)]. The reason says why the place is bound to the environment dev (the pipeline it calls applies to dev only, the default of the environment, a name of a published fixture)."""
    tree = ast.parse(text)
    lines = text.splitlines()
    parent = {}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            parent[c] = n
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr)
            and isinstance(n.body[0].value, ast.Constant) and isinstance(n.body[0].value.value, str)}
    out = set()
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs and DEV_WORD.search(n.value)):
            continue
        if re.search(r"(?<![A-Za-z])qa(?![A-Za-z])", n.value) and re.search(r"(?<![A-Za-z])prod(?![A-Za-z])", n.value):
            continue  # a list of every environment names no one of them
        stmt = n
        while stmt in parent and not isinstance(stmt, ast.stmt):
            stmt = parent[stmt]
        first, last = (stmt.lineno, stmt.end_lineno) if isinstance(stmt, ast.stmt) else (n.lineno, n.end_lineno)
        if isinstance(stmt, (ast.If, ast.For, ast.While, ast.With, ast.Try, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and stmt.body:
            last = max(first, stmt.body[0].lineno - 1)
        if not any(DEV_MARK.search(line) for line in lines[min(first, n.lineno) - 1:max(last, n.end_lineno)]):
            out.add((n.lineno, n.value.strip()[:50]))
    return sorted(out)


def check_environment(code, res):
    bad = []
    for f in sorted(code):
        try:
            bad += [f"{f}:{line} {text!r}" for line, text in dev_literals(code[f])]
        except SyntaxError as x:
            bad.append(f"{f}:{x.lineno} does not parse ({x.msg})")
    res.check(not bad, "no module of the runner names `dev` in a string except where a `# dev: <reason>` comment says why the place is bound to dev (the environment is the context's: spec 013e, e1)",
              f"{len(bad)} place(s) name dev without a reason, the first: {bad[:4]}")


def check_promotion(code, data, res):
    """The scenario `promotion` (spec 013e): its parameters are the matrix's, it prepares with one commit of the one overlay of the lagging application, the stimulus is the workflow (the script is run only
    to plan), the one merge of the runner is the guarded one of the pull driver, and nothing is deleted that the run did not create."""
    scen, gitw, drv, run = code["experiments/xp/scenarios.py"], code["experiments/xp/gitops.py"], code["experiments/xp/drivers.py"], code[RUN]
    params = data.get("parameters", {}).get("promotion", {})
    wrong = {c: (constant(scen, c).strip('"'), params.get(k)) for c, k in PROMOTION_PARAMETERS.items() if constant(scen, c).strip('"') != str(params.get(k))}
    target = re.search(r'^ENVIRONMENTS = \{PROMOTION: "([^"]+)"\}$', scen, re.M)
    res.check(not wrong and bool(params) and bool(target) and target.group(1) == params.get("target"), "the source, the lagging application and tag, the limit and the target environment of the promotion are the values of matrix.json (one value, in the runner and in the matrix)",
              f"(runner, matrix): {wrong}; ENVIRONMENTS {target.group(1) if target else None}, matrix target {params.get('target')}")
    src, plan = code_only(function_source(scen, "promotion")), code_only(function_source(scen, "promotion_plan"))
    one_commit = src.count("work.commit_lag(PROMOTION_LAG_APP,") == 1 and src.count("work.publish_lag(") == 1 and src.count("commit_lag(") == 1 and not COMMITS_BY_HAND.search(src)
    res.check(bool(src) and one_commit, "the promotion scenario commits one thing, through commit_lag, on the overlay of the lagging application, and publishes it once (no commit or push by hand)",
              f"commit_lag calls {src.count('commit_lag(')}; publish_lag {src.count('work.publish_lag(')}; by hand {COMMITS_BY_HAND.findall(src)}")
    script = code_only(scen).count("promote.py")
    res.check(script == 1 and bool(plan) and "promote.py" in plan and '"--dry-run"' in plan and "ctx.sh.run" in plan and "promotion_plan(" in src,
              "the stimulus of the promotion is the workflow of the treatment: promote.py is run once by the runner, with --dry-run, to plan", f"promote.py named {script} times; in promotion_plan with --dry-run {'--dry-run' in plan}")
    lag = method_source(gitw, "commit_lag")
    guards = [lag.find(x) for x in ("Refused", "LAG_TAG_RE", "SKIP_CI_RE", "PROMO_BRANCH_RE")]
    res.check(bool(lag) and all(i >= 0 for i in guards) and max(guards) < lag.find('"commit"') and "--force" not in lag, "commit_lag refuses a tag that is not immutable, a message that skips CI and a branch that is not a promotion branch of a run before it commits",
              f"commit_lag guards at {guards}")
    delete = method_source(gitw, "delete_promotion_branch")
    res.check(bool(delete) and "PROMO_BRANCH_RE.match(branch)" in delete and "Refused" in delete and '"--delete"' in delete, "only a promotion branch of a run (promo-<run id>) can be deleted from the repository, never main", "gitops.py delete_promotion_branch")
    pull = drv.split("class PullDriver", 1)[1] if "class PullDriver" in drv else ""
    gh = gitw.split("class Gh", 1)[1] if "class Gh" in gitw else ""
    handoff, find, cleanup = method_source(pull, "promote_handoff"), method_source(pull, "find_promotion_pr"), method_source(pull, "promotion_cleanup")
    merge, delete_ref = method_source(gh, "merge_pr"), method_source(gh, "delete_ref")
    merges = code_only(gitw).count('"merge"') + code_only(drv).count('"merge"')
    looked_at = all(x in find for x in ("headRefName", "baseRefName", "isDraft", "self.promotion_head")) and "find_promotion_pr(" in handoff and "headRefOid" in handoff and "merge_pr(" in handoff
    ok = merges == 1 and '"--match-head-commit"' in merge and '"merge"' in merge and looked_at
    res.check(ok and not re.search(r'"pr",\s*"(close|edit|review|ready|reopen)"', code_only(gitw) + code_only(drv)), "the one merge of the runner is `Gh.merge_pr`, called by the pull driver for the one pull request whose head is the branch of the run's own dispatch and whose base is the base branch of the run, not a draft, at the commit that was looked at",
              f"merge appears {merges} times; --match-head-commit in merge_pr {'--match-head-commit' in merge}; the pull request is looked at {looked_at}")
    deletes = code_only(gitw).count('"DELETE"') + code_only(drv).count('"DELETE"')
    res.check(bool(cleanup) and "Refused" in cleanup and 'startswith("promote/")' in cleanup and "delete_ref(" in cleanup and deletes == 1 and '"DELETE"' in delete_ref,
              "the pull driver deletes only the promotion branch of the run (a branch named promote/...), through the one DELETE of the API", f"drivers.py promotion_cleanup; DELETE appears {deletes} times")
    msg = constant(scen, "LAG_MESSAGE")
    res.check(bool(msg) and not re.search(r"(?i)skip[ -]?ci", msg) and "update dev image tags" not in msg, "the message of the preparation neither skips CI nor imitates the tag commit of the pipeline's bot", f"LAG_MESSAGE {msg!r}")
    res.check("env=scenarios.environment(a.scenario)" in run and "def environment(" in scen and 'ENVIRONMENTS = {PROMOTION: "qa"}' in scen, "the context of a run takes the environment from the registry of the scenario (promotion runs on qa, every other scenario on dev)", "run.py must build the Ctx with env=scenarios.environment(a.scenario)")


def check_sources(root, res, data):
    push = push_repo(root)
    ids = {i for s in data["scenarios"] for i in s["ids"]}
    bad = []
    for s in data["scenarios"]:
        for column, repo in (("push", push), ("pull", root)):
            cell = s[column]
            same = re.match(r"^same as `([\w-]+)`", cell)
            if same:
                if same.group(1) not in ids:
                    bad.append(f"{s['ids'][0]}/{column}: 'same as {same.group(1)}' names no scenario")
                continue
            sources = SOURCE.findall(cell)
            if not sources and "hypothesis" not in cell:
                bad.append(f"{s['ids'][0]}/{column}: no source and not marked a hypothesis")
            for p in sources:
                if repo is not None and not os.path.exists(os.path.join(repo, p)):
                    bad.append(f"{s['ids'][0]}/{column}: `{p}` does not exist in the {'push' if column == 'push' else 'pull'} repository")
    res.check(not bad, "every expectation of the matrix cites a document, a script or an evidence directory that exists, is marked a hypothesis, or says 'same as' another scenario"
              + ("" if push else " (the push repository is not next to this checkout: its sources are not checked)"), "; ".join(bad))


def check_experiments(root, res):
    missing = [f for f in FILES if not exists(root, f)]
    res.check(not missing, "the runner, its tests, the matrix, its document, its workflow and the spec exist", f"missing: {missing}")
    if missing:
        return
    code = {f: read(root, f) for f in (RUN, *XP)}
    check_environment(code, res)
    # 1. the safety rules, on every line of code and comment of the runner (not of its tests, which name the rules)
    problems = []
    for f, text in code.items():
        for rx, why in FORBIDDEN:
            if re.search(rx, text):
                problems.append(f"{f}: {why}")
    res.check(not problems, "the runner never changes a context, masks a failure, forces a push, skips CI, uses a shell string, reads KUBECONFIG or approves a deployment", "; ".join(problems))
    bad = []
    for f, text in code.items():
        for m in re.finditer(r"\[\"kubectl\"([^\]]*)\]", text):
            if f != "experiments/xp/core.py" or '"--kubeconfig"' not in m.group(1):
                bad.append(f)
        if re.search(r"(?<!\w)\.kube(?!\w)", text) and f not in ("experiments/xp/core.py", "experiments/xp/bootstrap.py"):
            bad.append(f"{f} names a kube directory")
    res.check(not bad, "kubectl is called only through Ctx.kubectl with the explicit kubeconfig; only core.py names the user's ~/.kube (to read its checksum) and bootstrap.py the .kube of its clone and empty HOME", f"{sorted(set(bad))}")
    boot = code_only(code["experiments/xp/bootstrap.py"])
    res.check("expanduser" not in boot and 'environ["HOME"]' not in boot and 'environ.get("HOME"' not in boot, "the bootstrap module never builds a path from the user's HOME: its .kube paths are below the clone and the empty HOME of the run",
              "experiments/xp/bootstrap.py reads the user's HOME (its kube paths must come from the clone or from the HOME the run made)")
    core = code["experiments/xp/core.py"]
    res.check(bool(re.search(r"def real_kube_sha\(\):.*?open\(f, \"rb\"\)", core, re.S)) and not re.search(r"\.kube[^\n]*\"[wa]b?\"", core), "the user's kubeconfig is only read (its checksum), never written", "core.py must open ~/.kube/config for reading only")
    check_args = re.search(r"def check_args\(a\):\s*\n\s*if not a\.github:", code[RUN])
    res.check(bool(check_args) and "--github" in code[RUN], "the runner refuses without --github before it does anything", "run.py check_args must refuse when --github is absent, as its first test")
    res.check("loopback_kubeconfig" in code["experiments/xp/core.py"] and re.search(r"127\\.0\\.0\\.1", code["experiments/xp/core.py"]) is not None, "the loopback rule of principle IX is in the runner", "core.py must hold loopback_kubeconfig")

    # 2. the scenarios do not know the treatments
    names = {f: TREATMENT_NAMES.findall(code_only(code[f])) for f in ("experiments/xp/scenarios.py", "experiments/xp/sampler.py")}
    res.check(not any(names.values()), "the scenario module and the sampler name no treatment (the differences are in the drivers)", f"found {names}")
    scen_code = code["experiments/xp/scenarios.py"]
    stray = [f"{fn} calls {m.group(0)}" for fn in SCENARIO_FUNCTIONS for m in ENVIRONMENT_CALLS.finditer(function_source(scen_code, fn))]
    res.check(not stray and all(function_source(scen_code, fn) for fn in SCENARIO_FUNCTIONS), "the stages are the only place a scenario gets its environment from: no scenario calls the driver's up, bring_up, deploy_baseline, connect, down, post_checks, preflight or begin itself",
              f"{stray or 'a scenario function is missing'}")
    drift_src = function_source(scen_code, "drift")
    res.check(bool(drift_src) and not COMMITS.search(drift_src), "the drifts commit nothing: the drift scenario never commits, reverts or pushes (FR-005)", f"drift() has {COMMITS.findall(drift_src)}")
    msgs = {n: constant(code["experiments/xp/scenarios.py"], n) for n in ("CHANGE_MESSAGE", "BAD_MESSAGE", "INVALID_MESSAGE", "SCALE_MESSAGE")}
    res.check(all(msgs.values()) and all("skip ci" not in m and "update dev image tags" not in m for m in msgs.values()), "the messages of the changes (the change, the bad release, the invalid commit, the synthetic applications) neither skip CI nor imitate the tag commit of the pipeline's bot", f"messages {msgs}")

    # 2a. the scale scenarios (013d): one stimulus, through the one method, reverted once
    first, stimulus = function_source(scen_code, "first_deploy"), function_source(scen_code, "stimulus_synthetic")
    by_hand = [name for name, src in (("first_deploy", first), ("stimulus_synthetic", stimulus)) if COMMITS_BY_HAND.search(src)]
    only_one = code_only(scen_code).count("commit_synthetic(") == 1 and stimulus.count("commit_synthetic(") == 1 and first.count("stimulus_synthetic(") == 1
    reverted = first.count(".revert(") == 1 and "REVERT_SHA" in first and first.index("stimulus_synthetic(") < first.index(".revert(")
    res.check(bool(first and stimulus) and only_one and reverted and not by_hand, "a scale scenario commits its one stimulus through commit_synthetic only (no commit or push by hand) and reverts it once, after the events are collected",
              f"one commit_synthetic {only_one}; one revert after the stimulus {reverted}; by hand: {by_hand}")
    guard = method_source(code["experiments/xp/gitops.py"], "commit_synthetic")
    refuses = bool(guard) and "Refused" in guard and "is_synthetic_path" in guard and 'open(target, "w")' in guard and guard.index("is_synthetic_path") < guard.index('open(target, "w")')
    res.check(refuses, "commit_synthetic refuses a path that is not a synthetic one before it writes anything", "gitops.py commit_synthetic must call is_synthetic_path and raise Refused before it writes")
    delete = method_source(code["experiments/xp/gitops.py"], "delete_branch")
    drivers_text = code["experiments/xp/drivers.py"]
    push_part = drivers_text.split("class PushDriver", 1)[1].split("class PullDriver", 1)[0] if "class PushDriver" in drivers_text else ""
    pull_branch = method_source(drivers_text.split("class PullDriver", 1)[1] if "class PullDriver" in drivers_text else "", "stimulus_branch")
    branch_ok = ("BRANCH_RE.match(branch)" in delete and "Refused" in delete and '"--delete"' in delete and first.count("work.delete_branch(") == 1
                 and "def stimulus_branch" not in push_part and 'f"{ctx.run_id}-scale"' in pull_branch and "return None" in method_source(drivers_text, "stimulus_branch"))
    res.check(branch_ok, "the stimulus of pull goes to a branch of the run (<run id>-scale) that the run deletes (only such a branch can be deleted, never main), the stimulus of push to main",
              f"delete_branch {bool(delete)}; deletes once in first_deploy {first.count('work.delete_branch(')}; push overrides {'def stimulus_branch' in push_part}; pull {pull_branch.strip()[:60]!r}")

    fault_src = {fn: function_source(scen_code, fn) for fn in FAULTS}
    bad = [f"{fn}: {len(STIMULUS.findall(src))} stimulus commits" for fn, src in fault_src.items() if len(STIMULUS.findall(src)) != 1]
    bad += [f"{fn} commits, pushes or reverts by hand" for fn, src in fault_src.items() if GIT_BY_HAND.search(src)]
    bad += [f"{fn} does not undo its stimulus through restore()" for fn, src in fault_src.items() if "restore(" not in src]
    res.check(all(fault_src.values()) and not bad, "a fault scenario commits its one stimulus and nothing else: no commit, push or revert by hand, and the stimulus is undone through restore()", "; ".join(bad) or "a fault scenario is missing")
    restore = function_source(scen_code, "restore")
    res.check(restore.count(".revert(") >= 1 and restore.count("commits_since") == 2 and "sources_equal" in restore, "restore() reverts the stimulus and proves that main holds what it held (commits counted, sources equal)", "restore() must revert, count the commits and compare the sources")

    # 2b. the pause of the node: the only docker commands of the runner, behind the port check, never by a literal name, always resumed
    drv = code["experiments/xp/drivers.py"]
    docker = sorted({m for f in code for m in re.findall(r'\["docker",\s*"(\w+)"', code[f])})
    pause, resume = method_source(drv, "pause_cluster"), method_source(drv, "resume_cluster")
    port_first = "published_port(" in pause and '"pause"' in pause and pause.index("published_port(") < pause.index('"pause"') and '"port"' in method_source(drv, "published_port")
    images = {m for f in code for m in re.findall(r'\["docker",\s*"image",\s*"(\w+)"', code[f])}
    res.check(set(docker) <= DOCKER_COMMANDS and images <= {"inspect"} and drv.count('"pause"') == 1 and drv.count('"unpause"') == 1 and port_first and '"unpause"' in resume,
              "the only docker commands of the runner are port, pause and unpause (each once) and the read-only ps and image inspect; the pause comes after the check of the published port", f"docker commands {docker}, of image {sorted(images)}; pause after port {port_first}")
    named = [f for f, text in code.items() if re.search(r"(?:dev|qa|prod)-cluster-control-plane", code_only(text))]
    res.check(not named and "node_container" in drv, "no runner code names the node container: it is derived from the kubeconfig of the run", f"names the node: {named}")
    outage = fault_src["api_outage"]
    abort_src = function_source(scen_code, "abort")
    resumed = re.search(r"pause_cluster\(.*?try:.*?finally:.*?resume_cluster\(", outage, re.S) is not None
    in_abort = "PAUSED" in abort_src and "resume_cluster(" in abort_src and abort_src.index("resume_cluster(") < abort_src.index("drv.abort(")
    res.check(resumed and in_abort and len(re.findall(r"pause_cluster\(", code_only(scen_code))) == 1,
              "the node is paused in one place and resumed in a finally, and the abort resumes a paused node before it removes anything", f"finally {resumed}; abort {in_abort}")

    # 3. the contract with the pipelines and the scripts
    wf_pull = constant(drv.split("class PullDriver", 1)[1] if "class PullDriver" in drv else "", "workflow")
    res.check(wf_pull == '"ci-pipeline.yaml"' and exists(root, ".github/workflows/ci-pipeline.yaml"), "the pull driver reads the runs of .github/workflows/ci-pipeline.yaml", "drivers.py PullDriver.workflow must name an existing workflow file: ci-pipeline.yaml")
    pull_log = constant(drv.split("class PullDriver", 1)[1] if "class PullDriver" in drv else "", "log_job")
    collector = read(root, "scripts/events/argocd_events.py") if exists(root, "scripts/events/argocd_events.py") else ""
    build_job = re.search(r'^BUILD_JOB, BUILD_STEP = "([^"]+)"', collector, re.M)
    res.check(bool(build_job) and pull_log == f'"{build_job.group(1)}"', "the job whose log the pull driver keeps is the build job the collector reads", f"drivers.py PullDriver.log_job {pull_log} is not argocd_events.py BUILD_JOB")
    alltext = "\n".join(code.values())
    missing = [p for p in PULL_SCRIPTS if not exists(root, p)]
    unused = [p for p in PULL_SCRIPTS if os.path.basename(p) not in alltext]
    res.check(not missing and not unused, "every script and fixture the pull driver calls exists, and the driver names it", f"missing {missing}; not named in drivers.py {unused}")
    push = push_repo(root)
    push_wf = constant(drv.split("class PushDriver", 1)[1].split("class PullDriver", 1)[0] if "class PushDriver" in drv else "", "workflow")
    push_log = constant(drv.split("class PushDriver", 1)[1].split("class PullDriver", 1)[0] if "class PushDriver" in drv else "", "log_job")
    res.check(push_wf == '"deploy-apps.yaml"' and push_log == '"Apply to dev"', "the push driver reads the runs of deploy-apps.yaml and keeps the log of 'Apply to dev'", f"drivers.py PushDriver has workflow {push_wf} and log_job {push_log}")
    unused = [p for p in PUSH_SCRIPTS if os.path.basename(p) not in alltext]
    res.check(not unused, "the driver of the push treatment names every script of the push repository it calls", f"not named in the drivers: {unused}")
    if push:
        missing = [p for p in PUSH_SCRIPTS if not os.path.exists(os.path.join(push, p))]
        wf = os.path.join(push, ".github", "workflows", "deploy-apps.yaml")
        job_ok = False
        if os.path.isfile(wf):
            with open(wf, encoding="utf-8") as f:
                job_ok = re.search(r"^\s+name: Apply to dev\s*$", f.read(), re.M) is not None
        res.check(not missing and job_ok, "every script the push driver calls exists in the push repository, and deploy-apps.yaml has the job 'Apply to dev'", f"missing {missing}; job {job_ok}")
    treatments = re.findall(r'^\s+treatment = "([^"]+)"', drv, re.M)
    sys.path.insert(0, os.path.join(root, "scripts", "events"))
    try:
        import events as E
        known = set(E.TREATMENTS)
    except ImportError:
        known = set()
    finally:
        sys.path.pop(0)
    res.check(sorted(treatments) == ["pull-polling", "pull-webhook", "push"] and set(treatments) <= known, "the drivers are the three treatments of the shared schema", f"drivers.py treatments {treatments}; schema {sorted(known)}")

    # 4. the matrix, its document and its sources
    try:
        data = json.loads(read(root, MATRIX))
    except ValueError as e:
        res.check(False, "", f"{MATRIX} is not JSON: {e}")
        return
    import matrix_tables as M
    doc = read(root, DOC)
    try:
        in_doc = M.document_table(doc)
    except ValueError as e:
        in_doc = str(e)
    res.check(in_doc == M.table(data), "the table of docs/validation-matrix.md is the table generated from experiments/matrix.json", "docs/validation-matrix.md differs from experiments/matrix.json: run experiments/matrix_tables.py --write")
    try:
        gate = M.gate_problems(root)
    except (ValueError, KeyError, OSError) as e:
        gate = [f"it cannot be read: {e!r}"]
    res.check(not gate, "validation/: every result of the final pass is a cell of the matrix, once, from a clean tree at commits that pass.json names, recorded in pass.csv and judged; matrix.md is what is generated, and is there once every cell has a result", "; ".join(gate[:5]))
    import analysis as A
    try:
        stale = A.problems(root)
    except (ValueError, KeyError, OSError) as e:
        stale = [f"it cannot be read: {e!r}"]
    res.check(not stale, "specs/011-analysis-and-figures: every table is what the committed data and judgements give, and every figure is there", "; ".join(stale[:5]) + " (run experiments/analysis.py --write)")
    import defects_check as D
    try:
        lost = D.problems(root, push_repo(root))
    except (ValueError, OSError) as e:
        lost = [f"it cannot be read: {e!r}"]
    res.check(not lost, "the defects register has every finding of both baselines once, with evidence that is there, a threat for what is accepted and a target for what is carried", "; ".join(lost[:5]))
    ids = {i for s in data["scenarios"] for i in s["ids"]}
    implemented, registry = implemented_scenarios(code["experiments/xp/scenarios.py"])
    rows = {i for s in data["scenarios"] if s["sub_spec"] in IMPLEMENTED for i in s["ids"]}
    res.check(registry and implemented == rows and implemented <= ids, "the scenarios the runner implements are exactly the rows of the matrix of the implemented sub-specs (013a to 013f), each in the registry",
              f"registry {registry}; implemented {sorted(implemented)}; rows of {IMPLEMENTED}: {sorted(rows)}")
    params = data.get("parameters", {})
    window, limit = constant(code["experiments/xp/scenarios.py"], "DRIFT_WINDOW"), constant(code["experiments/xp/scenarios.py"], "DRIFT_LIMIT")
    res.check(window == str(params.get("drift_window_seconds")) and limit == str(params.get("drift_limit_seconds")), "the window and the limit of the drifts are the values of matrix.json (one value, in the runner and in the matrix)",
              f"scenarios.py DRIFT_WINDOW {window}, DRIFT_LIMIT {limit}; matrix.json {params}")
    wrong = {c: (constant(code["experiments/xp/scenarios.py"], c), params.get(k)) for c, k in PARAMETERS.items() if constant(code["experiments/xp/scenarios.py"], c) != str(params.get(k))}
    res.check(not wrong, "every window, quiet time and outage time of the runner is the value of matrix.json (one value, in the runner and in the matrix)", f"(runner, matrix): {wrong}")
    scales = scale_synthetic(code["experiments/xp/scenarios.py"])
    res.check(bool(scales) and scales == params.get("scale_synthetic"), "the synthetic applications of each scale are the values of matrix.json (one value, in the runner and in the matrix)", f"scenarios.py SCALE_SYNTHETIC {scales}; matrix.json {params.get('scale_synthetic')}")
    try:
        params_in_doc = M.document_parameters(doc)
    except ValueError as e:
        params_in_doc = str(e)
    res.check(params_in_doc == M.parameters_table(data), "the parameters table of docs/validation-matrix.md is the table generated from experiments/matrix.json", "docs/validation-matrix.md differs from experiments/matrix.json: run experiments/matrix_tables.py --write")
    unexplained = [s["ids"][0] for s in data["scenarios"] if s.get("not_run") and (not set(s["not_run"]) <= {"push", "pull-polling", "pull-webhook"} or "hypothesis" not in s.get("not_run_reason", ""))]
    res.check(not unexplained and any(s.get("not_run") for s in data["scenarios"]), "a cell that is not run names a treatment and says why, as a hypothesis that no run tests", f"scenarios with a bad or unexplained not_run: {unexplained}")
    scale_rows = [s for s in data["scenarios"] if "scale-3" in s["ids"]]
    res.check(len(scale_rows) == 1 and scale_rows[0].get("not_run") == ["pull-webhook"] and "detects nothing" in scale_rows[0].get("not_run_reason", ""),
              "the cell of the scales that is not run is pull-webhook, and the reason is that the first deploy of N applications detects nothing", f"scale rows {[(s['ids'], s.get('not_run')) for s in scale_rows]}")
    push_cls, pull_cls = drv.split("class PushDriver", 1)[1].split("class PullDriver", 1)[0], drv.split("class PullDriver", 1)[1]
    pull_scale = method_source(pull_cls, "scale_files")
    res.check("def scale_files" not in push_cls and "synthetic.add_apps(" in pull_scale and "synthetic.APPS_LIST" in pull_scale and "def scale_files" in drv.split("class PushDriver", 1)[0],
              "a driver gets the applications of a scale from the scenario: the base class sets them, push needs no more (it discovers a directory), pull adds them to the list `apps:` of root-app/values.yaml", "drivers.py scale_files")
    readme = read(root, "experiments/README.md")
    unnamed = [os.path.basename(f) for f in (*XP, PLOT, PLOT_SCALE) if os.path.basename(f) not in readme]
    res.check(not unnamed, "experiments/README.md names every module of the runner and the figure generator", f"not named: {unnamed}")
    check_sources(root, res, data)
    check_promotion(code, data, res)
    from xp import results as R
    undocumented = [k for k in R.FIELDS if f"`{k}`" not in doc]
    res.check(not undocumented, "every field of result.json is described in docs/validation-matrix.md", f"undocumented: {undocumented}")
    res.check(all(f"`{c}`" in doc for c in R.CLASSES) or all(c in doc for c in R.CLASSES), "every outcome class is defined in docs/validation-matrix.md", f"classes {R.CLASSES}")

    # 5. the workflow runs the tests
    wf = strip_comment_lines(read(root, WORKFLOW_FILE))
    res.check(re.search(r"pip\" install [^\n]*\"Pillow==\d+\.\d+\.\d+\"", wf) is not None, "the workflow experiments-checks.yaml installs a pinned Pillow (the tests that draw the figures are skipped without it, and their defects are not caught)", f"{WORKFLOW_FILE} must install Pillow==<version> before the tests")
    res.check("experiments/tests/runner_test.py" in wf and "--self-test" in wf and "argocd/tests/static-checks.sh" in wf, "the workflow experiments-checks.yaml runs the runner's tests, their self-test and the static checks", f"{WORKFLOW_FILE} must run runner_test.py, --self-test and static-checks.sh")

    res.check(re.search(r"^\s*python3 experiments/tests/final_pass_test\.py$", wf, re.M) is not None and re.search(r"^\s*python3 experiments/tests/final_pass_test\.py --self-test$", wf, re.M) is not None,
              "the workflow experiments-checks.yaml runs the tests of the final pass and their self-test", f"{WORKFLOW_FILE} must run experiments/tests/final_pass_test.py and experiments/tests/final_pass_test.py --self-test")
    res.check(re.search(r"^\s*python3 experiments/tests/analysis_test\.py$", wf, re.M) is not None and re.search(r"^\s*python3 experiments/tests/analysis_test\.py --self-test$", wf, re.M) is not None,
              "the workflow experiments-checks.yaml runs the tests of the analysis and their self-test", f"{WORKFLOW_FILE} must run experiments/tests/analysis_test.py and experiments/tests/analysis_test.py --self-test")


def mutations(sub, append, create):
    """Deliberate drifts of the self-test: (name, function(root))."""
    return [
        ("the workflow does not test the analysis", sub(".github/workflows/experiments-checks.yaml", r"^\s*python3 experiments/tests/analysis_test\.py\n", "")),
        ("the workflow does not prove the tests of the analysis", sub(".github/workflows/experiments-checks.yaml", r"^\s*python3 experiments/tests/analysis_test\.py --self-test\n", "")),
        ("a number of a table of the thesis is typed by hand", sub("specs/011-analysis-and-figures/evidence/results/T7-scale.csv", r"^3,push,", "3,push,1")),
        ("a judgement of a hypothesis changes and its table does not", sub("validation/hypotheses.json", r'"outcome": "consistent"', '"outcome": "partly"')),
        ("the workflow does not test the driver of the final pass", sub(".github/workflows/experiments-checks.yaml", r"^\s*python3 experiments/tests/final_pass_test\.py\n", "")),
        ("the workflow does not prove the tests of the driver", sub(".github/workflows/experiments-checks.yaml", r"^\s*python3 experiments/tests/final_pass_test\.py --self-test\n", "")),
        ("a finding is lost from the register", sub("specs/013-validation-matrix-and-parity/defects.md", r"^\| L-07 \|.*\n", "")),
        ("a closed finding cites evidence that is not there", sub("specs/013-validation-matrix-and-parity/defects.md", r"`versions\.env`", "`versions.none`")),
        ("an accepted finding names no threat", sub("specs/013-validation-matrix-and-parity/defects.md", r"^(\| L-18 \|.*\|) The gates do not validate[^|]*\|$", r"\1 |")),
        ("a judgement is not one of the three words", sub("validation/findings.json", r'"agrees"', '"mostly"')),
        ("a cell with a result has no judgement", sub("validation/findings.json", r'^    \{"scenario": "rollback", "treatment": "push".*\n', "")),
        ("a result of a modified tree counts", sub("specs/010-final-pass/evidence/real/scale-3/push/env-manifest.json", r'"tracked_files_modified": false', '"tracked_files_modified": true')),
        ("a result of code that the pass does not name counts", sub("specs/010-final-pass/evidence/real/scale-3/push/env-manifest.json", r'"commit": "[0-9a-f]{7}', '"commit": "0000000')),
        ("a result that the pass does not record counts", sub("specs/010-final-pass/evidence/real/pass.csv", r"^rollback/push,.*\n", "")),
        ("the matrix document is written by hand", create("validation/matrix.md", "# by hand\n")),
        ("a driver names dev in a command", sub("experiments/xp/drivers.py", r'"argocd/bootstrap\.sh", ctx\.env\]', '"argocd/bootstrap.sh", "dev"]')),
        ("a place bound to dev gives no reason", sub("experiments/xp/drivers.py", r"# dev: the job of deploy-apps, which applies to dev only", "# dev:")),
        ("a scenario names the namespace of dev", sub("experiments/xp/scenarios.py", r"ns = ctx\.app_name\(APP\)", 'ns = f"{APP}-dev"')),
        ("the context names the kubeconfig of dev", sub("experiments/xp/core.py", r'f"\{self\.cluster\}\.kubeconfig"', '"dev-cluster.kubeconfig"')),
        ("a check names the cluster of dev", sub("experiments/xp/scenarios.py", r'f"no KIND cluster \{ctx\.cluster\} is left"', '"no KIND cluster dev-cluster is left"')),
        ("the runner forces a push", append("experiments/xp/gitops.py", '\nFORCED = ["git", "push", "--force"]\n')),
        ("the runner changes the kubectl context", append("experiments/xp/drivers.py", "\n# kubectl config use-context kind-dev-cluster\n")),
        ("the runner masks a failure", append("experiments/run.py", '\nMASK = "kind get clusters || true"\n')),
        ("the runner skips CI in a message", append("experiments/xp/gitops.py", '\nSKIP = "chore: x [skip ci]"\n')),
        ("the runner runs a string through a shell", append("experiments/xp/core.py", '\nimport subprocess as _s\n_s.run("ls", shell=True)\n')),
        ("the runner reads KUBECONFIG", append("experiments/xp/core.py", '\nK = os.environ.get("KUBECONFIG")\n')),
        ("the runner calls kubectl without a kubeconfig", append("experiments/xp/drivers.py", '\nBARE = ["kubectl", "get", "pods"]\n')),
        ("the runner names the user's kube directory", append("experiments/xp/drivers.py", '\nHOME_KUBE = "~/.kube/config"\n')),
        ("the user's kubeconfig is opened for writing", sub("experiments/xp/core.py", r'with open\(f, "rb"\) as h:', 'with open(f, "wb") as h:')),
        ("the runner approves a deployment", append("experiments/xp/gitops.py", '\nAPPROVE = "repos/x/y/actions/runs/1/pending_deployments"\n')),
        ("the runner runs without --github", sub(RUN, r"    if not a\.github:", "    if False:")),
        ("the scenario names a treatment", append("experiments/xp/scenarios.py", '\nT = "pull-polling"\n')),
        ("the scenario names a driver", append("experiments/xp/scenarios.py", "\nD = PushDriver\n")),
        ("the message of the change skips CI", sub("experiments/xp/scenarios.py", r"\(the same run reverts it\)", "(the same run reverts it) [skip ci]")),
        ("the message of the bad release skips CI", sub("experiments/xp/scenarios.py", r'^BAD_MESSAGE = "test\(013c\): a bad release', 'BAD_MESSAGE = "chore: x [skip ci] a bad release')),
        ("the message of the invalid commit imitates the bot's", sub("experiments/xp/scenarios.py", r'^INVALID_MESSAGE = "test\(013c\)', 'INVALID_MESSAGE = "chore: update dev image tags to x test(013c)')),
        ("the message of the change imitates the bot's", sub("experiments/xp/scenarios.py", r'^CHANGE_MESSAGE = "test\(013a\)', 'CHANGE_MESSAGE = "chore: update dev image tags to x test(013a)')),
        ("the pull driver reads another workflow", sub("experiments/xp/drivers.py", r'    workflow = "ci-pipeline.yaml"', '    workflow = "ci.yaml"')),
        ("the pull driver keeps the log of another job", sub("experiments/xp/drivers.py", r'    log_job = "Build images / build-images"', '    log_job = "Build"')),
        ("the push driver reads another workflow", sub("experiments/xp/drivers.py", r'    workflow = "deploy-apps.yaml"', '    workflow = "deploy.yaml"')),
        ("the push driver keeps the log of another job", sub("experiments/xp/drivers.py", r'    log_job = "Apply to dev"', '    log_job = "Apply"')),
        ("the pull driver calls a script that does not exist", sub("experiments/xp/drivers.py", r"argocd/set-detection\.sh", "argocd/detect.sh", 0)),
        ("the push driver calls a script that does not exist", sub("experiments/xp/drivers.py", r"runner/publish-kubeconfigs\.sh", "runner/publish.sh", 0)),
        ("a treatment is not in the shared schema", sub("experiments/xp/drivers.py", r'    treatment = "pull-webhook"', '    treatment = "pull-hook"')),
        ("the document's table differs from the matrix", sub(DOC, r"^\| `first-deploy` \| 013b", "| `first-deployment` | 013b", 1)),
        ("a scenario of the runner is not in the matrix", sub("experiments/xp/scenarios.py", r'^NAME = "incremental-change"', 'NAME = "incremental-changes"')),
        ("an expectation cites a document that does not exist", sub(MATRIX, r"docs/argocd\.md", "docs/nope.md", 1)),
        ("an expectation has no source", sub(MATRIX, r"stays missing until the next apply \(`docs/cd.md`, push\)", "stays missing until the next apply")),
        ("a field of the result is not described", sub(DOC, r"`lines_changed`", "`lines`", 0)),
        ("an outcome class is not defined", sub(DOC, r"false-success", "false-win", 0)),
        ("the workflow does not run the self-test", sub(WORKFLOW_FILE, r"--self-test", "--list", 0)),
        ("the workflow does not install Pillow", sub(WORKFLOW_FILE, r"\"Pillow==12\.1\.1\"", "tqdm")),
        ("the workflow installs an unpinned Pillow", sub(WORKFLOW_FILE, r"Pillow==12\.1\.1", "Pillow")),
        ("the workflow does not run the static checks", sub(WORKFLOW_FILE, r"argocd/tests/static-checks\.sh", "argocd/tests/none.sh", 0)),
        ("the sampler names a treatment", append("experiments/xp/sampler.py", '\nT = "push"\n')),
        ("the sampler calls kubectl without a kubeconfig", append("experiments/xp/sampler.py", '\nBARE = ["kubectl", "get", "pods"]\n')),
        ("a scenario brings the environment up itself", sub("experiments/xp/scenarios.py", r'^    ctx\.step\("2\. the change that is rolled back', '    drv.up(ctx, work, base_sha)\n    ctx.step("2. the change that is rolled back')),
        ("the drift scenario commits", sub("experiments/xp/scenarios.py", r'^    ctx\.host_row\("after-drift"\)', '    work.commit_change(APP, ctx.run_id, CHANGE_MESSAGE)\n    ctx.host_row("after-drift")')),
        ("the window of the runner differs from the matrix", sub("experiments/xp/scenarios.py", r"^DRIFT_WINDOW = 240", "DRIFT_WINDOW = 241")),
        ("the limit of the runner differs from the matrix", sub("experiments/xp/scenarios.py", r"^DRIFT_LIMIT = 300", "DRIFT_LIMIT = 301")),
        ("the window of the matrix differs from the runner", sub(MATRIX, r'"drift_window_seconds": 240', '"drift_window_seconds": 250')),
        ("the parameters table of the document differs", sub(DOC, r"drift_window_seconds", "drift_window", 1)),
        ("a cell that is not run has no reason", sub(MATRIX, r'"not_run_reason": "[^"]*hypothesis[^"]*"', '"not_run_reason": "the relay is a Git hook"')),
        ("a cell that is not run names no treatment", sub(MATRIX, r'"not_run": \[\s*"pull-webhook"\s*\]', '"not_run": ["pull-hook"]')),
        ("the readme does not name the sampler", sub("experiments/README.md", r"sampler\.py", "sampling.py", 0)),
        ("the registry lacks a drift", sub("experiments/xp/scenarios.py", r'^DRIFT_KINDS = \("scale", "edit", "delete"\)', 'DRIFT_KINDS = ("scale", "edit")')),
        ("the rollback is not in the registry", sub("experiments/xp/scenarios.py", r"ROLLBACK: \(rollback, abort\), ", "")),
        ("the outage is not in the registry", sub("experiments/xp/scenarios.py", r", API_OUTAGE: \(api_outage, abort\)", "")),
        ("a fault of the runner is not in the matrix", sub("experiments/xp/scenarios.py", r'^BAD_IMAGE = "bad-image"', 'BAD_IMAGE = "bad-images"')),
        ("the window of the bad image differs from the matrix", sub("experiments/xp/scenarios.py", r"^BAD_IMAGE_WINDOW = 900", "BAD_IMAGE_WINDOW = 901")),
        ("the window of the invalid manifest differs from the matrix", sub("experiments/xp/scenarios.py", r"^INVALID_MANIFEST_WINDOW = 420", "INVALID_MANIFEST_WINDOW = 421")),
        ("the quiet time differs from the matrix", sub("experiments/xp/scenarios.py", r"^QUIET_SECONDS = 60", "QUIET_SECONDS = 61")),
        ("the outage of the runner differs from the matrix", sub("experiments/xp/scenarios.py", r"^OUTAGE_SECONDS = 60", "OUTAGE_SECONDS = 61")),
        ("the recovery limit of the matrix differs from the runner", sub(MATRIX, r'"outage_recovery_seconds": 300', '"outage_recovery_seconds": 310')),
        ("the parameters table of the document lacks the outage", sub(DOC, r"outage_seconds", "outage", 1)),
        ("a fault scenario commits a second time", sub("experiments/xp/scenarios.py", r"(?s)(def bad_image\(.*?kube_before = preflight\(ctx, drv, work\)\n)", r"\1    work.commit_change(APP, ctx.run_id, CHANGE_MESSAGE)\n")),
        ("a fault scenario pushes by itself", sub("experiments/xp/scenarios.py", r"(?s)(def invalid_manifest\(.*?kube_before = preflight\(ctx, drv, work\)\n)", r'\1    work.git("push", "origin", "main")\n')),
        ("a fault scenario brings the environment up itself", sub("experiments/xp/scenarios.py", r"(?s)(def api_outage\(.*?kube_before = preflight\(ctx, drv, work\)\n)", r"\1    drv.up(ctx, work, None)\n")),
        ("a fault scenario does not restore through the helper", sub("experiments/xp/scenarios.py", r"(?s)(def invalid_manifest\(.*?)restore\(", r"\1restored(")),
        ("the restore does not count the commits of a change that starts runs", sub("experiments/xp/scenarios.py", r"(?s)(def restore\(.*?)commits_since", r"\1commit_count")),
        ("the restore does not count the commits of a manifest-only change", sub("experiments/xp/scenarios.py", r"(?s)(def restore\(.*?commits_since.*?)commits_since", r"\1commit_count")),
        ("the scale limit of the runner differs from the matrix", sub("experiments/xp/scenarios.py", r"^SCALE_READY_LIMIT = 900", "SCALE_READY_LIMIT = 901")),
        ("the scale limit of the matrix differs from the runner", sub(MATRIX, r'"scale_ready_limit_seconds": 900', '"scale_ready_limit_seconds": 800')),
        ("the synthetic applications of a scale differ from the matrix", sub("experiments/xp/scenarios.py", r'"scale-5": 2', '"scale-5": 3')),
        ("the scales are not in the registry", sub("experiments/xp/scenarios.py", r"^SCENARIOS\.update\(\{name: \(functools\.partial\(first_deploy, scenario=name, synthetic_apps=count\), abort\) for name, count in SCALE_SYNTHETIC\.items\(\)\}\)\n", "")),
        ("a scale scenario commits a source change", sub("experiments/xp/scenarios.py", r"(?s)(def first_deploy\(.*?kube_before = preflight\(ctx, drv, work\)\n)", r"\1    work.commit_change(APP, ctx.run_id, CHANGE_MESSAGE)\n")),
        ("the stimulus of a scale pushes by itself", sub("experiments/xp/scenarios.py", r"(?s)(def stimulus_synthetic\(.*?names = synthetic\.names\(count\)\n)", r'\1    work.git("push", "origin", "main")\n')),
        ("a scale scenario does not revert its stimulus", sub("experiments/xp/scenarios.py", r"^        revert_sha = work\.revert\(change_sha\)", "        revert_sha = change_sha")),
        ("a scale scenario reverts twice", sub("experiments/xp/scenarios.py", r"(        revert_sha = work\.revert\(change_sha\)\n)", r"\1        work.revert(revert_sha)\n")),
        ("the message of the synthetic applications skips CI", sub("experiments/xp/scenarios.py", r'^SCALE_MESSAGE = "test\(013d\)', 'SCALE_MESSAGE = "chore: x [skip ci] test(013d)')),
        ("the message of the synthetic applications imitates the bot's", sub("experiments/xp/scenarios.py", r'^SCALE_MESSAGE = "test\(013d\)', 'SCALE_MESSAGE = "chore: update dev image tags to x test(013d)')),
        ("the stimulus writes before it checks the paths", sub("experiments/xp/gitops.py", r"bad = sorted\(p for p in files if not synthetic\.is_synthetic_path\(p\)\)", "bad = []")),
        ("the cell of the scales that is not run is lost", sub(MATRIX, r'("recorded": "the request to the last[^\n]*"),\s*"not_run": \[\s*"pull-webhook"\s*\],\s*"not_run_reason": "[^"]*"', r"\1")),
        ("the pull driver does not add the synthetic applications to the list", sub("experiments/xp/drivers.py", r"return \{synthetic\.APPS_LIST: synthetic\.add_apps\(", "return {synthetic.APPS_LIST: (")),
        ("the stimulus of push goes to a branch", sub("experiments/xp/drivers.py", r"(class PushDriver\(Driver\):\n)", r"\1    def stimulus_branch(self, ctx):\n        return f'{ctx.run_id}-scale'\n\n")),
        ("the stimulus of pull goes to main", sub("experiments/xp/drivers.py", r'self\.root_revision = f"\{ctx\.run_id\}-scale"', 'self.root_revision = "main"')),
        ("a scale scenario does not delete its branch", sub("experiments/xp/scenarios.py", r"        work\.delete_branch\(branch\)\n", "")),
        ("any branch can be deleted", sub("experiments/xp/gitops.py", r"(def delete_branch\(self, branch\):\n.*?\n)        if not BRANCH_RE\.match\(branch\) or \"\.\.\" in branch:", r"\1        if False:")),
        ("the readme does not name the generator", sub("experiments/README.md", r"synthetic\.py", "synth.py", 0)),
        ("the readme does not name the figure of the scales", sub("experiments/README.md", r"plot_scale\.py", "plot_scales.py", 0)),
        ("the runner stops a container", append("experiments/xp/drivers.py", '\nSTOP = ["docker", "stop", "x"]\n')),
        ("the runner pauses a container a second time", append("experiments/xp/drivers.py", '\nPAUSE_AGAIN = ["docker", "pause", "x"]\n')),
        ("the runner names the node container", append("experiments/xp/drivers.py", '\nNODE = "dev-cluster-control-plane"\n')),
        ("the node is paused without the port being checked", sub("experiments/xp/drivers.py", r"^        self\.published_port\(ctx, container\)\n", "")),
        ("the port of the node is not asked from docker", sub("experiments/xp/drivers.py", r'\["docker", "port", ', '["docker", "inspect", ')),
        ("the outage is resumed outside a finally", sub("experiments/xp/scenarios.py", r"(?s)(pause_cluster\(ctx\).*?)finally:", r"\1except RuntimeError:")),
        ("the abort does not resume a paused node", sub("experiments/xp/scenarios.py", r'drv\.resume_cluster\(ctx, st\["PAUSED"\]\)', "pass")),
        ("the outage is paused twice", append("experiments/xp/scenarios.py", "\n# drv.pause_cluster(ctx)\nTWICE = lambda ctx, drv: drv.pause_cluster(ctx)\n")),
        # spec 013e: the promotion
        ("the lagging tag of the runner differs from the matrix", sub("experiments/xp/scenarios.py", r'^PROMOTION_LAG_TAG = "sha-9422a87"', 'PROMOTION_LAG_TAG = "sha-0000000"')),
        ("the lagging tag of the matrix differs from the runner", sub(MATRIX, r'"lag_tag": "sha-9422a87"', '"lag_tag": "sha-0000000"')),
        ("the target of the promotion in the registry differs from the matrix", sub("experiments/xp/scenarios.py", r'^ENVIRONMENTS = \{PROMOTION: "qa"\}', 'ENVIRONMENTS = {PROMOTION: "prod"}')),
        ("the promotion is not in the registry", sub("experiments/xp/scenarios.py", r", PROMOTION: \(promotion, abort_promotion\)\}", "}")),
        ("the bootstrap is a row of a sub-spec that is not implemented", sub(MATRIX, r'"sub_spec": "013f"', '"sub_spec": "013g"')),
        ("the bootstrap is not in the registry", sub("experiments/xp/scenarios.py", r"BOOTSTRAP: \(bootstrap_scenario, abort\), ", "")),
        ("the bootstrap reads the user's HOME", append("experiments/xp/bootstrap.py", '\nHOME = os.path.expanduser("~")\n')),
        ("the runner removes an image", append("experiments/xp/drivers.py", '\nRM = ["docker", "image", "rm", "x"]\n')),
        ("the promotion scenario commits by hand", sub("experiments/xp/scenarios.py", r"(?s)(def promotion\(.*?kube_before = preflight\(ctx, drv, work\)\n)", r'\1    work.git("commit", "-q", "-am", "x")\n')),
        ("the promotion scenario prepares twice", sub("experiments/xp/scenarios.py", r"(    prep_sha = work\.commit_lag\(PROMOTION_LAG_APP, ctx\.env, PROMOTION_LAG_TAG, LAG_MESSAGE, branch\)\n)", r"\1    work.commit_lag(PROMOTION_LAG_APP, ctx.env, PROMOTION_LAG_TAG, LAG_MESSAGE, branch)\n")),
        ("the promotion scenario publishes twice", sub("experiments/xp/scenarios.py", r"(    work\.publish_lag\(branch\)\n)", r"\1    work.publish_lag(branch)\n")),
        ("the promotion script is run for real by the runner", sub("experiments/xp/scenarios.py", r'"--all", "--dry-run"\]', '"--all"]')),
        ("the promotion script is named in a second place", append("experiments/xp/scenarios.py", "\nSECOND = 'scripts/promote/promote.py'\n")),
        ("commit_lag accepts a tag that is not immutable", sub("experiments/xp/gitops.py", r"        if not LAG_TAG_RE\.match\(tag\):\n            raise Refused\(f\"'\{tag\}' is not an immutable tag \(sha-<7 lowercase hex>\)\"\)\n", "")),
        ("any branch can be deleted as a promotion branch", sub("experiments/xp/gitops.py", r"(def delete_promotion_branch\(self, branch\):\n.*?\n)        if not PROMO_BRANCH_RE\.match\(branch\) or \"\.\.\" in branch:", r"\1        if False:")),
        ("the merge is not bound to the commit that was looked at", sub("experiments/xp/gitops.py", r'"--merge", "--match-head-commit", head_sha\]', '"--merge"]')),
        ("a second merge is added", append("experiments/xp/drivers.py", '\nSECOND_MERGE = ["gh", "pr", "merge"]\n')),
        ("the pull driver merges a draft", sub("experiments/xp/drivers.py", r' and not p\["isDraft"\]\]', "]")),
        ("the promotion branch is deleted without a guard", sub("experiments/xp/drivers.py", r'if not head\.startswith\("promote/"\) or not re\.fullmatch\(r"promote/\[A-Za-z0-9\]\[A-Za-z0-9\._-\]\*", head\):', "if False:")),
        ("a second DELETE is added", append("experiments/xp/drivers.py", '\nSECOND_DELETE = ["gh", "api", "-X", "DELETE"]\n')),
        ("the message of the preparation skips CI", sub("experiments/xp/scenarios.py", r'^LAG_MESSAGE = "test\(013e\)', 'LAG_MESSAGE = "chore: skip-ci test(013e)')),
        ("the message of the preparation imitates the bot's", sub("experiments/xp/scenarios.py", r'^LAG_MESSAGE = "test\(013e\)', 'LAG_MESSAGE = "chore: update dev image tags to x test(013e)')),
        ("run.py builds the context without the environment of the scenario", sub("experiments/run.py", r", env=scenarios\.environment\(a\.scenario\)\)", ")")),
        ("a module of the runner does not parse", append("experiments/xp/drivers.py", "\ndef (:\n")),
    ]
