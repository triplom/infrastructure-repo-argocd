{{/* Path a child renders: the entry's path (apps default to apps/<name>), below overlays/<environment> unless overlays is false. */}}
{{- define "root.path" -}}
{{- $base := .entry.path | default (ternary (printf "apps/%s" .entry.name) "" (eq .layer "apps")) | required (printf "%s entry %s needs a path" .layer .entry.name) -}}
{{- $overlays := true -}}
{{- if hasKey .entry "overlays" -}}{{- $overlays = .entry.overlays -}}{{- end -}}
{{- if $overlays -}}{{ $base }}/overlays/{{ .env }}{{- else -}}{{ $base }}{{- end -}}
{{- end -}}

{{/* Namespace a child deploys into. */}}
{{- define "root.namespace" -}}
{{- .entry.namespace | default (printf "%s-%s" .entry.name .env) -}}
{{- end -}}

{{/* Sync wave of a child: the wave of its layer plus the wave offset of its entry (the order inside the layer). */}}
{{- define "root.wave" -}}
{{- add (get .root.Values.waves .layer) (.entry.wave | default 0) -}}
{{- end -}}

{{/* One child Application. Context: root (the chart context $), layer, entry. A chart entry has two sources: the pinned chart and the values file(s) of this repository (spec 008, D1); any other entry has one, a path of this repository. */}}
{{- define "root.application" -}}
{{- $env := .root.Values.environment -}}
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: {{ .entry.name }}-{{ $env }}
  namespace: argocd
  labels:
    app.kubernetes.io/part-of: root-app
    gitops.thesis/layer: {{ .layer }}
    gitops.thesis/environment: {{ $env }}
  annotations:
    argocd.argoproj.io/sync-wave: {{ include "root.wave" (dict "root" .root "layer" .layer "entry" .entry) | quote }}
  finalizers:
    - resources-finalizer.argocd.argoproj.io
spec:
  project: {{ .layer }}
{{- if .entry.chart }}
  sources:
    - repoURL: {{ .entry.chart.repo }}
      chart: {{ .entry.chart.name }}
      targetRevision: {{ .entry.chart.version | quote }}
      helm:
        releaseName: {{ .entry.chart.releaseName }}
        valueFiles:
{{- range .entry.chart.values }}
          - $values/{{ . }}
{{- end }}
    - repoURL: {{ .root.Values.repoURL }}
      targetRevision: {{ .root.Values.targetRevision }}
      ref: values
{{- else }}
  source:
    repoURL: {{ .root.Values.repoURL }}
    targetRevision: {{ .root.Values.targetRevision }}
    path: {{ include "root.path" (dict "layer" .layer "entry" .entry "env" $env) }}
{{- end }}
  destination:
    server: {{ .root.Values.server }}
    namespace: {{ include "root.namespace" (dict "entry" .entry "env" $env) }}
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
    syncOptions:
      - CreateNamespace=true
{{- if .entry.serverSideApply }}
      - ServerSideApply=true
{{- end }}
    retry:
      limit: 5
      backoff:
        duration: 5s
        factor: 2
        maxDuration: 3m
{{- end -}}
