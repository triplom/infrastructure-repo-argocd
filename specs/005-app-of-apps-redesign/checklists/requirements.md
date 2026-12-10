# Checklist: App-of-Apps redesign (spec 005)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned before implementation (plan.md, E1 to E9)
- [x] Scope bounded: platform and monitoring children (008), change-detection variants (006) and promotion (007) are named as out of scope
- [x] Design agreed by the owner (2026-12-10): one root with an environment value, children on the overlays, least-privilege projects, Helm-templated Applications

## Findings during the work
1. **A chart with required values cannot be linted.** The shared gate runner learns the Helm `ci/*-values.yaml` convention (fixtures, self-test; the same change in the push repository, PR #35).
2. **Helm's `default` treats `false` as empty**: `overlays: false` was ignored and rendered `.../overlays/<env>` for the fixtures. Caught because the static check requires every child path to exist.
3. **`helm template` needs about half a second to start**; the checks render in parallel (one run of the checks from 9 s to 1.3 s, the self-test from 7 min to about 1 min).
4. **A drift that the self-test did not detect**: the wave of the platform layer, because the layer list is empty and no rendered child carries it. The check now compares the wave values themselves.
5. **A fixture that could look ordered by luck**: a ConfigMap in the platform layer is Healthy within the 2 s delay between waves, so an unordered run would pass. The platform fixture is a Deployment that needs about 20 s to be Ready.
6. **The upstream docs say a wave does not wait for child Applications unless their health is assessed** (removed in 1.8): the Lua check is added to `argocd-cm`, and the control run removes it again.
7. **The sync operation of a child is not "the layer is done"**: a live run showed `order-platform-dev` with a finished sync operation (1 s) while its Deployment was still starting. The order is measured with `status.health.lastTransitionTime`.
8. **An Ingress is never Healthy on KIND** (no load balancer, no address): `app1-dev` and `app2-dev` stayed Progressing with all pods Running, and the root never converged (first live run, 10 minutes lost to a timeout I should have killed earlier). Hypothesis confirmed live (health customization plus a hard refresh), then written into the `argocd-cm` patch, the static check and its self-test. The threats to validity must say that an Ingress counts as Healthy once it exists.
9. **`root.sh` reported success for a revision that does not exist** (it read the previous comparison): found by running the negative case by hand on the live cluster before the full run. It now requires `comparedTo.source == spec.source`; and `READY` lines are printed only on success.
10. **`metadata.generation` of an Application counts status updates too** (no status subresource), so "nothing changed on re-run" compares the `spec` of every Application, not generations.
11. In ArgoCD 3.x the health of the resources is not persisted in the Application CR (`controller.resource.health.persist`), so per-resource health is not available from `kubectl get application`: only the Application's own health.
12. **Deviation from principle VI**: the static checks were written and seen failing first, but the cluster test was written after a first draft of `root.sh`; the first live run of the test found findings 8 to 10.
13. The locked-down `default` project works as designed: an Application naming it gets `InvalidSpecError` ("application repo ... is not permitted in project 'default'").
14. The constitution-lint rule `I-floating-revision` flags `targetRevision: main` in the CI values files; waived with a reason (the real revision is always a parameter). Five baseline lines became stale (old roots and `HEAD` revisions) and were removed by the ratchet.
