"""What the runner reads from the cluster, the same way in every treatment (spec 013, FR-003): the image a Deployment runs, the pods' identity, the ArgoCD Application's state.

The reading functions take the context (its kubeconfig is an explicit file of the checkout); the judging functions are pure, so that they can be tested with canned JSON.
"""


def dep_tag(ctx, app, env="dev"):
    """The tag of the first container's image of the Deployment `app` in `<app>-<env>`."""
    d = ctx.kubectl_json("-n", f"{app}-{env}", "get", "deployment", app)
    return d["spec"]["template"]["spec"]["containers"][0]["image"].rsplit(":", 1)[-1]


def pod_uids(ctx, app, env="dev"):
    """The sorted UIDs of the pods of `<app>-<env>`, as one string: equal before and after means the application was not restarted."""
    items = ctx.kubectl_json("-n", f"{app}-{env}", "get", "pods")["items"]
    return ",".join(sorted(p["metadata"]["uid"] for p in items))


def application(ctx, name):
    return ctx.kubectl_json("-n", "argocd", "get", "application", name)


def converged(app, revision):
    """The Application is Synced and Healthy at `revision`, its operation Succeeded and no operation pending."""
    s = app.get("status", {})
    return (s.get("sync", {}).get("status") == "Synced" and s.get("health", {}).get("status") == "Healthy" and s.get("sync", {}).get("revision") == revision
            and s.get("operationState", {}).get("phase") == "Succeeded" and app.get("operation") is None)


def conditions(app):
    return sorted(c.get("type", "") for c in app.get("status", {}).get("conditions", []) or [])
