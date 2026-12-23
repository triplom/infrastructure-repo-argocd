"""What the runner reads from the cluster, the same way in every treatment (spec 013, FR-003): the image a Deployment runs, the pods' identity, the ArgoCD Application's state.

The reading functions take the context (its kubeconfig is an explicit file of the checkout); the judging functions are pure, so that they can be tested with canned JSON.
"""
import json


def namespace(ctx, app, env=None):
    """The namespace (and the Application) of `app`: in the environment of the run unless another is named."""
    return f"{app}-{env or ctx.env}"


def dep_tag(ctx, app, env=None):
    """The tag of the first container's image of the Deployment `app` in `<app>-<env>`."""
    d = ctx.kubectl_json("-n", namespace(ctx, app, env), "get", "deployment", app)
    return d["spec"]["template"]["spec"]["containers"][0]["image"].rsplit(":", 1)[-1]


def pod_uids(ctx, app, env=None):
    """The sorted UIDs of the pods of `<app>-<env>`, as one string: equal before and after means the application was not restarted."""
    items = ctx.kubectl_json("-n", namespace(ctx, app, env), "get", "pods")["items"]
    return ",".join(sorted(p["metadata"]["uid"] for p in items))


def application(ctx, name):
    return ctx.kubectl_json("-n", "argocd", "get", "application", name)


def converged(app, revision, operation=True):
    """The Application is Synced and Healthy at `revision`, its operation Succeeded and no operation pending. `operation` False: no sync was needed (the revert of a change that was never applied),
    so the last operation, a Failed one of the refused change, is not read."""
    s = app.get("status", {})
    return (s.get("sync", {}).get("status") == "Synced" and s.get("health", {}).get("status") == "Healthy" and s.get("sync", {}).get("revision") == revision
            and (not operation or s.get("operationState", {}).get("phase") == "Succeeded") and app.get("operation") is None)


def conditions(app):
    return sorted(c.get("type", "") for c in app.get("status", {}).get("conditions", []) or [])


KINDS = ("deployment", "service", "configmap", "httproute", "servicemonitor")
NO_KIND = "the server doesn't have a resource type"


def snapshot(ctx, app, env=None):
    """The objects of `<app>-<env>` that a change of the manifests would touch, as {"kind/name": {"uid", "version"}}: the version is the generation where the kind has one and the resourceVersion
    where not (a status write moves the resourceVersion of a Deployment and is no change). A kind the server does not have is left out; any other failure of kubectl is an error."""
    out = {}
    for kind in KINDS:
        r = ctx.kubectl("-n", namespace(ctx, app, env), "get", kind, "-o", "json")
        if r.rc != 0:
            if NO_KIND in r.err:
                continue
            raise RuntimeError(f"kubectl get {kind} of {namespace(ctx, app, env)} failed: {r.err.strip()[:200]}")
        for item in json.loads(r.out)["items"]:
            meta = item["metadata"]
            version = f"generation {meta['generation']}" if "generation" in meta else f"resourceVersion {meta['resourceVersion']}"
            out[f"{kind}/{meta['name']}"] = {"uid": meta["uid"], "version": version}
    return out


def snapshot_changes(before, after):
    """The sorted names of the objects that are not the same in both snapshots: another uid or version, one that appeared, one that is gone."""
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
