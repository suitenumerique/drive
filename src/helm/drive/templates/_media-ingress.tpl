{{/* Each blob path needs its own rewrite target. Both paths use the same media service. */}}
{{- define "drive.mediaIngress" -}}
{{- $root := .root -}}
{{- $media := .media -}}
{{- $fullName := include "drive.fullname" $root -}}
{{- $kubeVersion := $root.Capabilities.KubeVersion.GitVersion -}}
{{- range $suffix, $path := dict "" $media.path "-blob" $media.blobPath }}
{{- if $path }}
{{- $config := deepCopy $media }}
{{- if and $media.className (not (semverCompare ">=1.18-0" $kubeVersion)) }}
  {{- if not (hasKey $config.annotations "kubernetes.io/ingress.class") }}
  {{- $_ := set $config.annotations "kubernetes.io/ingress.class" $media.className }}
  {{- end }}
{{- end }}
{{- if $suffix }}
  {{- $key := "nginx.ingress.kubernetes.io/rewrite-target" }}
  {{- $target := get $config.annotations $key | default "/$1" }}
  {{- $_ := set $config.annotations $key (replace "$1" "blobs/$1" $target) }}
{{- else }}
  {{/* Legacy objects have their own type. Older backends omit X-Content-Type during upgrades. */}}
  {{- $_ := set $config.securityHeaders "relayContentType" false }}
{{- end }}
---
{{- if semverCompare ">=1.19-0" $kubeVersion }}
apiVersion: networking.k8s.io/v1
{{- else if semverCompare ">=1.14-0" $kubeVersion }}
apiVersion: networking.k8s.io/v1beta1
{{- else }}
apiVersion: extensions/v1beta1
{{- end }}
kind: Ingress
metadata:
  name: {{ $fullName }}-{{ $.name }}{{ $suffix }}
  namespace: {{ $root.Release.Namespace | quote }}
  labels:
    {{- include "drive.labels" $root | nindent 4 }}
  annotations:
    {{- include "drive.mediaIngressAnnotations" $config | nindent 4 }}
spec:
  {{- if and $media.className (semverCompare ">=1.18-0" $kubeVersion) }}
  ingressClassName: {{ $media.className }}
  {{- end }}
  {{- if $media.tls.enabled }}
  tls:
    {{- if $media.host }}
    - secretName: {{ $media.tls.secretName | default (printf "%s-tls" $fullName) | quote }}
      hosts:
        - {{ $media.host | quote }}
    {{- end }}
    {{- range $media.tls.additional }}
    - hosts:
        {{- range .hosts }}
        - {{ . | quote }}
        {{- end }}
      secretName: {{ .secretName }}
    {{- end }}
  {{- end }}
  rules:
    {{- range compact (prepend $media.hosts $media.host) }}
    - host: {{ . | quote }}
      http:
        paths:
          - path: {{ $path | quote }}
            {{- if semverCompare ">=1.18-0" $kubeVersion }}
            pathType: ImplementationSpecific
            {{- end }}
            backend:
              {{- if semverCompare ">=1.19-0" $kubeVersion }}
              service:
                name: {{ $fullName }}-media
                port:
                  number: {{ $root.Values.serviceMedia.port }}
              {{- else }}
              serviceName: {{ $fullName }}-media
              servicePort: {{ $root.Values.serviceMedia.port }}
              {{- end }}
    {{- end }}
{{- end }}
{{- end }}
{{- end }}
