{{/*
_helpers.tpl — Standard-Helm-Namenshelfer PLUS die generischen
Bausteine, über die templates/deployment.yaml, templates/service.yaml,
templates/hpa.yaml und templates/pdb.yaml jeweils per `range` über
.Values.services iterieren (Phase 26, P26-S1 — "ein Chart, keine
34+ Einzeltemplates").
*/}}

{{/* Chart-Basisname. */}}
{{- define "dms.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/* Voll qualifizierter Release-Name, Standard-Helm-Muster (`helm create`). */}}
{{- define "dms.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "dms.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "dms.labels" -}}
helm.sh/chart: {{ include "dms.chart" . }}
{{ include "dms.selectorLabels" . }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{- define "dms.selectorLabels" -}}
app.kubernetes.io/name: {{ include "dms.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{/*
Per-Service-Namenshelfer: <fullname>-<service-name>, z. B.
"myrelease-dms-registry-service". Erwartet dict "root" $ "name" $serviceName.
*/}}
{{- define "dms.serviceFullname" -}}
{{- printf "%s-%s" (include "dms.fullname" .root) .name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/* Wie dms.labels, plus app.kubernetes.io/component: <service-name>. */}}
{{- define "dms.serviceLabels" -}}
{{ include "dms.labels" .root }}
app.kubernetes.io/component: {{ .name }}
{{- end -}}

{{/* Wie dms.selectorLabels, plus app.kubernetes.io/component: <service-name>. */}}
{{- define "dms.serviceSelectorLabels" -}}
{{ include "dms.selectorLabels" .root }}
app.kubernetes.io/component: {{ .name }}
{{- end -}}

{{/*
NB: das resources.baseline+Override-Merging (Requirement: ein Service ohne
eigenen resources-Block fällt komplett auf die Baseline zurück, ein Service
MIT eigenem Block überschreibt nur die angegebenen Felder) passiert direkt in
templates/deployment.yaml als `$resources := mergeOverwrite (deepCopy
$.Values.resources.baseline) (default dict $svc.resources)` — bewusst NICHT
als eigenes named template hier, weil `include` in Go-Templates nur Strings
zurückgeben kann, ein zurückgegebenes dict also über `fromYaml` wieder
zurückkonvertiert werden müsste (unnötiger Umweg für einen einzeiligen
Merge-Aufruf).
*/}}

{{/*
Postgres-Verbindungsfelder (Host/Port/Database/Username), respektieren
postgresql.enabled (bundled, Service-DNS "<fullname>-postgresql", siehe
templates/postgresql.yaml) vs. external (postgresql.external.*). Aufgeteilt
in einzelne Helfer statt nur einem fertigen DSN-String, weil
templates/keycloak.yaml dieselben Felder für KC_DB_URL/KC_DB_USERNAME
braucht (Keycloak nutzt dieselbe Postgres-Instanz, siehe
infra/docker-compose.yml-Kommentar dort) — DRY statt zweimal denselben
bundled/external-Branch zu duplizieren.
*/}}
{{/*
P105-S60 (ADR 0289 Decision 4): where PostgreSQL comes from -
`postgresql.mode` bundled (one instance, templates/postgresql.yaml),
cloudnativepg (a CloudNativePG `Cluster`, templates/cloudnativepg.yaml) or
external. Empty = from `postgresql.enabled` as before (true: bundled).
*/}}
{{- define "dms.postgresMode" -}}
{{- $mode := .Values.postgresql.mode | default (ternary "bundled" "external" .Values.postgresql.enabled) -}}
{{- if not (has $mode (list "bundled" "cloudnativepg" "external")) -}}
{{- fail (printf "postgresql.mode must be bundled, cloudnativepg or external, not %q" $mode) -}}
{{- end -}}
{{- $mode -}}
{{- end -}}

{{/* "true" when the chart runs PostgreSQL (bundled or CloudNativePG). */}}
{{- define "dms.postgresInCluster" -}}
{{- if ne (include "dms.postgresMode" .) "external" -}}true{{- end -}}
{{- end -}}

{{/* The CloudNativePG cluster's name; its primary is "<name>-rw". */}}
{{- define "dms.cnpgClusterName" -}}
{{ include "dms.fullname" . }}-pg
{{- end -}}

{{- define "dms.postgresHost" -}}
{{- if eq (include "dms.postgresMode" .) "cloudnativepg" -}}
{{ include "dms.cnpgClusterName" . }}-rw
{{- else if eq (include "dms.postgresMode" .) "bundled" -}}
{{ include "dms.fullname" . }}-postgresql
{{- else -}}
{{ .Values.postgresql.external.host }}
{{- end -}}
{{- end -}}

{{- define "dms.postgresPort" -}}
{{- if include "dms.postgresInCluster" . -}}
5432
{{- else -}}
{{ .Values.postgresql.external.port }}
{{- end -}}
{{- end -}}

{{- define "dms.postgresDatabase" -}}
{{- if include "dms.postgresInCluster" . -}}
{{ .Values.postgresql.auth.database }}
{{- else -}}
{{ .Values.postgresql.external.database }}
{{- end -}}
{{- end -}}

{{- define "dms.postgresUsername" -}}
{{- if include "dms.postgresInCluster" . -}}
{{ .Values.postgresql.auth.username }}
{{- else -}}
{{ .Values.postgresql.external.username }}
{{- end -}}
{{- end -}}

{{/*
Name/Key des Kubernetes-Secret, das das Postgres-Passwort liefert (P26-S3,
siehe ADR 0100 "existingSecret-if-set-else-generate"). Bundled: entweder
postgresql.existingSecret (bereits vorhandenes Secret, Produktionspfad) oder
das von templates/secrets.yaml aus postgresql.auth.password generierte
"<fullname>-postgresql-secret" (Dev-Default). External: MUSS
postgresql.external.existingSecret gesetzt sein — dieses Chart kennt das
Passwort einer externen Instanz nicht und generiert dafür nichts (siehe
values.yaml-Kommentar).
*/}}
{{- define "dms.postgresSecretName" -}}
{{- if eq (include "dms.postgresMode" .) "cloudnativepg" -}}
{{- /* P105-S60: a basic-auth secret (CloudNativePG's bootstrap owner) that
also carries `postgres-password` for the services. */ -}}
{{- .Values.postgresql.existingSecret | default (printf "%s-pg-app" (include "dms.fullname" .)) -}}
{{- else if include "dms.postgresInCluster" . -}}
{{- .Values.postgresql.existingSecret | default (printf "%s-postgresql-secret" (include "dms.fullname" .)) -}}
{{- else -}}
{{- .Values.postgresql.external.existingSecret -}}
{{- end -}}
{{- end -}}

{{/* Fester Key-Name im Postgres-Secret — ein von diesem Chart generiertes
UND ein per existingSecret referenziertes Secret müssen diesen Key liefern. */}}
{{- define "dms.postgresSecretKey" -}}postgres-password{{- end -}}

{{/* Keycloak's database login (P105-S41, ADR 0288): its own role on a shared
platform Postgres when postgresql.external.keycloakUsername is set, else the
single user above. */}}
{{- define "dms.keycloakDbUsername" -}}
{{- if and (not (include "dms.postgresInCluster" .)) .Values.postgresql.external.keycloakUsername -}}
{{ .Values.postgresql.external.keycloakUsername }}
{{- else -}}
{{ include "dms.postgresUsername" . }}
{{- end -}}
{{- end -}}
{{- define "dms.keycloakDbSecretName" -}}
{{- if and (not (include "dms.postgresInCluster" .)) .Values.postgresql.external.keycloakUsername -}}
{{ required "postgresql.external.keycloakExistingSecret is required with keycloakUsername" .Values.postgresql.external.keycloakExistingSecret }}
{{- else -}}
{{ include "dms.postgresSecretName" . }}
{{- end -}}
{{- end -}}

{{/*
Service-Name -> Schema-Name (Konzept 3.1, P68-S1) - Pendant zur Python-
Mapping-Tabelle, die infra/postgres-init/002-service-roles.sh erzeugt hat;
MUSS mit der dort/in infra/docker-compose.yml verwendeten Zuordnung
übereinstimmen. Erwartet den Service-Namen als String (z. B. "document-
service"), liefert den reinen Schema-Namen (z. B. "document") oder "" für
jeden Dienst ohne eigenes Schema (z. B. "cmis-connector",
"config-service", "gateway-service", "webdav-connector" - die einzigen vier
Dienste in services/ ohne Postgres-Nutzung).
*/}}
{{- define "dms.postgresServiceSchema" -}}
{{- $map := dict
  "archival-service" "archival"
  "audit-service" "audit"
  "auth-service" "auth"
  "case-service" "case"
  "contact-service" "contact"
  "document-service" "document"
  "favorite-service" "favorite"
  "federation-hub-service" "federation"
  "fleet-management-service" "fleet"
  "import-service" "import"
  "integration-service" "integration"
  "folder-service" "folder"
  "license-service" "license"
  "mail-connector" "mail_connector"
  "migration-service" "migration"
  "monitoring-service" "monitoring"
  "notification-service" "notification"
  "object-type-service" "object_type"
  "ocr-service" "ocr"
  "permission-service" "permission"
  "plugin-orchestration-service" "orchestration"
  "query-service" "query"
  "registry-service" "registry"
  "reorg-service" "reorg"
  "rendering-service" "rendering"
  "reporting-service" "reporting"
  "search-service" "search"
  "signature-service" "signature"
  "storage-service" "storage"
  "teamspace-service" "teamspace"
  "virus-scan-service" "virus_scan"
  "workflow-service" "workflow"
-}}
{{- get $map . | default "" -}}
{{- end -}}

{{/* <rolePrefix>svc_<schema> - the role name infra/postgres-init/002-service-
roles.sh created for this schema (prefix since P105-S41, ADR 0288). Expects
dict "root" $ "name" $serviceName. */}}
{{- define "dms.postgresServiceRole" -}}
{{- if not (regexMatch "^[a-z0-9_]*$" .root.Values.postgresql.rolePrefix) -}}
{{- fail "postgresql.rolePrefix may only contain a-z, 0-9 and _" -}}
{{- end -}}
{{ .root.Values.postgresql.rolePrefix }}svc_{{ include "dms.postgresServiceSchema" .name }}
{{- end -}}

{{/* P105-S41 (ADR 0288): whether services use their own roles - always with
the bundled Postgres, with an external one when postgresql.external.serviceRoles
is set (a tenant on a shared platform Postgres). */}}
{{- define "dms.postgresServiceRoles" -}}
{{- if or (include "dms.postgresInCluster" .) .Values.postgresql.external.serviceRoles -}}true{{- end -}}
{{- end -}}

{{/*
Name of the Kubernetes secret with the password of ONE per-service Postgres
role (Konzept 3.1, P68-S1) - the per-schema counterpart of
dms.postgresSecretName. Used with the bundled Postgres and, since P105-S41
(ADR 0288), with an external one when postgresql.external.serviceRoles is set:
there the roles come from scripts/platform/tenant-postgres.sh with the same
passwords. Without serviceRoles an external Postgres keeps the single global
dms.postgresSecretName/dms.postgresUsername login. Expects dict "root" $
"schema" $schemaName (the schema name, not the service name - see
dms.postgresServiceSchema).
*/}}
{{- define "dms.postgresServiceSecretName" -}}
{{- $existing := index .root.Values.postgresql.serviceExistingSecrets .schema -}}
{{- if eq (include "dms.postgresMode" .root) "cloudnativepg" -}}
{{- /* P105-S60: basic-auth (CloudNativePG's managed role) plus `postgres-password`. */ -}}
{{- $existing | default (printf "%s-pg-role-%s" (include "dms.fullname" .root) (.schema | replace "_" "-")) -}}
{{- else -}}
{{- $existing | default (printf "%s-postgresql-%s-secret" (include "dms.fullname" .root) (.schema | replace "_" "-")) -}}
{{- end -}}
{{- end -}}
{{- define "dms.postgresServiceSecretKey" -}}postgres-password{{- end -}}

{{/*
DMS_POSTGRES_DSN — das Passwort selbst kommt NICHT mehr als Klartext in
diesen String (anders als vor P26-S3), sondern über die Kubernetes-eigene
"$(VAR_NAME)"-Referenzsubstitution auf eine zuvor im selben Container-env
definierte DMS_POSTGRES_PASSWORD (siehe dms.baseEnv unten, quellt per
valueFrom.secretKeyRef aus dms.postgresSecretName) — Kubernetes löst
$(VAR_NAME) zur Podstart-Zeit auf, wenn die referenzierte Variable vorher im
selben env-Array steht (offizielles, dokumentiertes k8s-Muster für genau
diesen Fall: einen zusammengesetzten Verbindungsstring aus einem
Secret-Fragment bauen, ohne den ganzen String selbst als Secret pflegen zu
müssen). Ersetzt den vorherigen "${DMS_POSTGRES_PASSWORD}"-Platzhalter aus
P26-S1 (mit geschweiften Klammern von Helm nie aufgelöst UND von Kubernetes
nicht als Referenz erkannt — reine Doku-Attrappe) durch einen tatsächlich
funktionierenden Mechanismus.

Seit P68-S1: erwartet dict "root" $ "name" $serviceName (statt nur "."), da
der Benutzername jetzt vom konkreten Service abhängt (dessen eigene Rolle,
Konzept 3.1) statt global identisch zu sein - für gebündeltes Postgres mit
bekanntem Schema (dms.postgresServiceSchema liefert nicht ""); für externes
Postgres oder einen der vier Dienste ohne eigenes Schema bleibt die alte,
globale dms.postgresUsername-Logik unverändert bestehen.
*/}}
{{- define "dms.postgresDsn" -}}
{{- $schema := include "dms.postgresServiceSchema" .name -}}
{{- if and (include "dms.postgresServiceRoles" .root) $schema -}}
postgresql+asyncpg://{{ include "dms.postgresServiceRole" (dict "root" .root "name" .name) }}:$(DMS_POSTGRES_PASSWORD)@{{ include "dms.postgresHost" .root }}:{{ include "dms.postgresPort" .root }}/{{ include "dms.postgresDatabase" .root }}
{{- else -}}
postgresql+asyncpg://{{ include "dms.postgresUsername" .root }}:$(DMS_POSTGRES_PASSWORD)@{{ include "dms.postgresHost" .root }}:{{ include "dms.postgresPort" .root }}/{{ include "dms.postgresDatabase" .root }}
{{- end -}}
{{- /* P105-S57: verify-full against PGSSLROOTCERT (dms.tlsClientEnv). */}}
{{- if .root.Values.tls.postgres.enabled }}?ssl=verify-full{{ end -}}
{{- end -}}

{{/* DMS_NATS_URL of the bundled NATS; an external one comes from a secret (dms.baseEnv, P105-S42). */}}
{{/* P106-S5c: the routes of a NATS cluster - every server's stable name. */}}
{{- define "dms.natsRoutes" -}}
{{- $name := include "dms.serviceFullname" (dict "root" . "name" "nats") -}}
{{- $routes := list -}}
{{- range $i := until (int .Values.nats.cluster.replicas) -}}
{{- $routes = append $routes (printf "nats://%s-%d.%s-cluster:%v" $name $i $name $.Values.nats.cluster.routePort) -}}
{{- end -}}
{{- join "," $routes -}}
{{- end -}}

{{- define "dms.natsUrl" -}}
{{ if .Values.tls.nats.enabled }}tls{{ else }}nats{{ end }}://{{ include "dms.fullname" . }}-nats:{{ .Values.nats.port }}
{{- end -}}

{{/* DMS_KEYCLOAK_BASE_URL — respektiert keycloak.enabled (bundled) vs. external. */}}
{{- define "dms.keycloakBaseUrl" -}}
{{- if and .Values.keycloak.enabled .Values.tls.keycloak.enabled -}}
https://{{ include "dms.fullname" . }}-keycloak:8443
{{- else if .Values.keycloak.enabled -}}
http://{{ include "dms.fullname" . }}-keycloak:8080
{{- else -}}
{{ .Values.keycloak.external.baseUrl }}
{{- end -}}
{{- end -}}

{{/*
Realm, client and tenant for the services with usesKeycloak (P105-S43,
ADR 0288). auth-service also gets the client secret from a secret when given,
and on a shared realm its tenant service account instead of the master admin.
Expects dict "root" $ "name" $serviceName.
*/}}
{{- define "dms.keycloakTenantEnv" -}}
{{- $kc := .root.Values.keycloak -}}
- name: DMS_KEYCLOAK_REALM
  value: {{ (ternary "dms" $kc.external.realm $kc.enabled) | quote }}
- name: DMS_KEYCLOAK_CLIENT_ID
  value: {{ $kc.clientId | quote }}
{{- if $kc.tenant }}
{{- if $kc.enabled }}
{{- fail "keycloak.tenant needs the platform's shared Keycloak (keycloak.enabled=false)" }}
{{- end }}
{{- if not (regexMatch "^[a-z0-9-]+$" $kc.tenant) }}
{{- fail "keycloak.tenant may only contain a-z, 0-9 and -" }}
{{- end }}
- name: DMS_KEYCLOAK_TENANT
  value: {{ $kc.tenant | quote }}
{{- end }}
{{- if eq .name "auth-service" }}
{{- if $kc.clientSecretExistingSecret }}
- name: DMS_KEYCLOAK_CLIENT_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ $kc.clientSecretExistingSecret }}
      key: client-secret
{{- end }}
{{- if $kc.tenant }}
- name: DMS_KEYCLOAK_ADMIN_CLIENT_ID
  value: {{ printf "%s-auth-admin" $kc.tenant | quote }}
- name: DMS_KEYCLOAK_ADMIN_CLIENT_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ required "keycloak.tenantAdminExistingSecret is required with keycloak.tenant" $kc.tenantAdminExistingSecret }}
      key: client-secret
{{/* P105-S44: the key the platform presents to fetch the tenant's directory
and SAML settings for applying them (same secret, key "platform-key"). */}}
- name: DMS_FLEET_AGENT_API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ $kc.tenantAdminExistingSecret }}
      key: platform-key
{{- end }}
{{- end }}
{{- end -}}

{{/* Name/Key des Kubernetes-Secret mit dem Keycloak-Admin-Passwort (nur für
die bundled Instanz relevant, siehe templates/keycloak.yaml — ein externes
Keycloak verwaltet seine Admin-Zugangsdaten selbst, dieses Chart braucht sie
dafür nicht). Gleiches existingSecret-Muster wie bei Postgres oben. */}}
{{- define "dms.keycloakSecretName" -}}
{{- .Values.keycloak.existingSecret | default (printf "%s-keycloak-secret" (include "dms.fullname" .)) -}}
{{- end -}}
{{- define "dms.keycloakSecretKey" -}}admin-password{{- end -}}

{{/* DMS_MINIO_ENDPOINT / Platzhalter-Ziel für storageService.targets (P26-S3, neu) —
respektiert minio.enabled (bundled) vs. external. */}}
{{- define "dms.minioEndpoint" -}}
{{- if .Values.minio.enabled -}}
{{ if .Values.tls.minio.enabled }}https{{ else }}http{{ end }}://{{ include "dms.fullname" . }}-minio:9000
{{- else -}}
{{ .Values.minio.external.endpoint }}
{{- end -}}
{{- end -}}

{{/* Name/Key des Kubernetes-Secret mit dem MinIO-Root-Passwort. Gleiches
existingSecret-Muster wie bei Postgres oben (bundled: generiert oder
existingSecret; external: MUSS minio.external.existingSecret gesetzt sein). */}}
{{- define "dms.minioSecretName" -}}
{{- if .Values.minio.enabled -}}
{{- .Values.minio.existingSecret | default (printf "%s-minio-secret" (include "dms.fullname" .)) -}}
{{- else -}}
{{- .Values.minio.external.existingSecret -}}
{{- end -}}
{{- end -}}
{{- define "dms.minioSecretKey" -}}root-password{{- end -}}

{{/* DMS_REDIS_URL (P26-S3, neu) — bundled-only, kein external-Escape-Hatch
(siehe values.yaml, gleiche Begründung wie bei NATS). Kein Passwort/Secret
nötig, Redis läuft hier ohne Auth (analog infra/docker-compose.yml). */}}
{{- define "dms.redisUrl" -}}
redis://{{ include "dms.fullname" . }}-redis:{{ .Values.redis.port }}/0
{{- end -}}

{{/*
Baseline-Env-Set, das JEDER Service bekommt (Pendant zu den in praktisch
jedem infra/docker-compose.yml-Service wiederholten DMS_INSTALLATION_ID/
DMS_POSTGRES_DSN/DMS_NATS_URL/DMS_REGISTRY_SERVICE_BASE_URL/DMS_SELF_ADDRESS-
Zeilen). Erwartet dict "root" $ "name" $serviceName.
*/}}
{{- define "dms.baseEnv" -}}
- name: DMS_INSTALLATION_ID
  value: {{ .root.Values.global.installationId | quote }}
- name: DMS_INSTALLATION_DISPLAY_NAME
  value: {{ .root.Values.global.installationDisplayName | quote }}
{{/* Seit P26-S3: das Passwort selbst kommt über secretKeyRef, DMS_POSTGRES_DSN
baut es per k8s-"$(VAR)"-Substitution ein statt es literal einzubetten (siehe
dms.postgresDsn/dms.postgresSecretName-Kommentar oben). Seit P68-S1: für
einen Dienst mit eigenem Schema (dms.postgresServiceSchema liefert nicht "")
kommt das Passwort aus DESSEN EIGENEM per-Service-Secret statt dem
einzelnen, globalen Postgres-Secret (Konzept 3.1) - die vier Dienste ohne
eigenes Schema (cmis-connector/config-service/gateway-service/
webdav-connector) und jeder Dienst unter externem Postgres bleiben
unverändert beim globalen Secret. */}}
{{- $schema := include "dms.postgresServiceSchema" .name }}
- name: DMS_POSTGRES_PASSWORD
  valueFrom:
    secretKeyRef:
{{- if and (include "dms.postgresServiceRoles" .root) $schema }}
      name: {{ include "dms.postgresServiceSecretName" (dict "root" .root "schema" $schema) }}
      key: {{ include "dms.postgresServiceSecretKey" .root }}
{{- else }}
      name: {{ include "dms.postgresSecretName" .root }}
      key: {{ include "dms.postgresSecretKey" .root }}
{{- end }}
- name: DMS_POSTGRES_DSN
  value: {{ include "dms.postgresDsn" (dict "root" .root "name" .name) | quote }}
{{- if .root.Values.nats.enabled }}
- name: DMS_NATS_URL
  value: {{ include "dms.natsUrl" .root | quote }}
{{- if .root.Values.nats.cluster.enabled }}
{{/* P106-S5c (ADR 0290): every stream kept by as many NATS servers. */}}
- name: DMS_NATS_STREAM_REPLICAS
  value: {{ .root.Values.nats.cluster.streamReplicas | quote }}
{{- end }}
{{- else }}
{{/* P105-S42 (ADR 0288): external NATS - the URL carries the account's
credentials, so it comes from a secret. */}}
- name: DMS_NATS_URL
  valueFrom:
    secretKeyRef:
      name: {{ required "nats.external.existingSecret is required with nats.enabled=false" .root.Values.nats.external.existingSecret }}
      key: url
{{- end }}
- name: DMS_REGISTRY_SERVICE_BASE_URL
  value: {{ printf "http://%s-registry-service:8000" (include "dms.fullname" .root) | quote }}
{{/* P105-S56 (first real install): every service in infra/docker-compose.yml
reads its sensor configuration from monitoring-service; the chart never set
the URL, so each pod polled localhost and logged sensor_config_refresh_failed. */}}
{{- if and (index .root.Values.services "monitoring-service").enabled (ne .name "monitoring-service") }}
- name: DMS_MONITORING_SERVICE_BASE_URL
  value: {{ printf "http://%s-monitoring-service:8000" (include "dms.fullname" .root) | quote }}
{{- end }}
{{/* P95-S2b: each pod registers under its own IP, not the Service name -
with several replicas (autoscaling, a rolling update's surge pod) monitoring
must scrape every pod, and the gateway route to each, instead of whichever
pod the Service hands out. */}}
- name: DMS_POD_IP
  valueFrom:
    fieldRef:
      fieldPath: status.podIP
- name: DMS_SELF_ADDRESS
  value: "http://$(DMS_POD_IP):8000"
{{- if .root.Values.tracing.enabled }}
{{/* Distributed tracing (P94-S1, ADR 0250): the bundled collector or an
external one; the ratio is the start value until monitoring-service's
configuration arrives. */}}
- name: DMS_OTEL_EXPORTER_ENDPOINT
  value: {{ include "dms.otelEndpoint" .root | quote }}
- name: DMS_OTEL_SAMPLING_RATIO
  value: {{ .root.Values.tracing.samplingRatio | quote }}
{{- end }}
{{- end -}}

{{/*
OTLP/HTTP endpoint for the services (P94-S1): the bundled collector's
Service, or tracing.external.endpoint.
*/}}
{{- define "dms.otelEndpoint" -}}
{{- if .Values.tracing.bundled.enabled -}}
{{- printf "http://%s:4318" (include "dms.serviceFullname" (dict "root" . "name" "otel-collector")) -}}
{{- else -}}
{{- required "tracing.external.endpoint ist Pflicht, wenn tracing.enabled und tracing.bundled.enabled=false" .Values.tracing.external.endpoint -}}
{{- end -}}
{{- end -}}

{{/*
Env-Vars für jeden Eintrag in services.<name>.dependsOnServices — pro
Eintrag "foo-service" wird DMS_FOO_SERVICE_BASE_URL=http://<fullname>-foo-service:8000
gesetzt (Pendant zu den einzeln in infra/docker-compose.yml gepflegten
DMS_<X>_SERVICE_BASE_URL-Zeilen). Erwartet dict "root" $ "deps" $svc.dependsOnServices.

Seit P26-S2: ein Eintrag darf statt eines bloßen String auch ein Dict
{name: <service-key>, envVar: <ENV_VAR_NAME>} sein, für die kleine
Minderheit an Services, deren infra/docker-compose.yml-Env-Var-Name NICHT
dem Standardmuster DMS_<KEY>_BASE_URL folgt (historisch gewachsene
Compose-Namen, z. B. auth-service/workflow-service ->
DMS_INSTALLATION_GATEWAY_BASE_URL statt DMS_GATEWAY_SERVICE_BASE_URL für
gateway-service, oder DMS_FEDERATION_HUB_BASE_URL statt
DMS_FEDERATION_HUB_SERVICE_BASE_URL für federation-hub-service) - siehe
services.auth-service/workflow-service in values.yaml für reale Beispiele.
Der berechnete URL-Wert (http://<fullname>-<service-key>:8000) ist in beiden
Formen identisch, nur der emittierte Env-Var-NAME unterscheidet sich.
*/}}
{{- define "dms.dependsOnServicesEnv" -}}
{{- range .deps }}
{{- if kindIs "map" . }}
- name: {{ .envVar }}
  value: {{ printf "http://%s-%s:8000" (include "dms.fullname" $.root) .name | quote }}
{{- else }}
- name: {{ printf "DMS_%s_BASE_URL" (. | replace "-" "_" | upper) }}
  value: {{ printf "http://%s-%s:8000" (include "dms.fullname" $.root) . | quote }}
{{- end }}
{{- end -}}
{{- end -}}

{{/*
storage-service-spezifisch: serialisiert storageService.targets (natives
YAML) zurück in DMS_TARGETS (siehe values.yaml-Kommentar zur Namensklärung
DMS_TARGETS vs. STORAGE_SERVICE_TARGETS), plus DMS_WRITE_STRATEGY/
DMS_QUORUM_COUNT. Nur eingebunden, wenn services.<name>.storageTargetsEnv
true ist. Erwartet den Chart-Root ($).
*/}}
{{/* Envelope encryption (P105-S58): the master-key secret and current key. */}}
{{- define "dms.storageEncryptionSecretName" -}}
{{- .Values.storageService.encryption.existingSecret | default (printf "%s-storage-encryption" (include "dms.fullname" .)) -}}
{{- end -}}

{{- define "dms.storageEncryptionCurrentKey" -}}
{{- if .Values.storageService.encryption.existingSecret -}}
{{- required "storageService.encryption.currentKey is required with an existingSecret" .Values.storageService.encryption.currentKey -}}
{{- else -}}
{{- .Values.storageService.encryption.currentKey | default "chart-1" -}}
{{- end -}}
{{- end -}}

{{- define "dms.storageTargetsSecretName" -}}
{{- .Values.storageService.targetsExistingSecret | default (printf "%s-storage-targets" (include "dms.fullname" .)) -}}
{{- end -}}

{{- define "dms.storageServiceTargetsEnv" -}}
{{/*
Seit P26-S3: storageService.targets[].endpoint_url darf den Platzhalter
"__DMS_MINIO_ENDPOINT__" enthalten (siehe secondary-s3-Ziel in values.yaml) -
wird hier per Text-Replace durch dms.minioEndpoint ersetzt (respektiert
minio.enabled bundled/external), statt wie vor dieser Session den reinen
Compose-Hostnamen "minio" fest einzubrennen (der im Chart nicht existiert -
echter Bug, den erst der reale templates/minio.yaml-Service in dieser Session
sichtbar gemacht hat). toJson liefert den kompletten JSON-String, der
Platzhalter steht darin wie jeder andere Feldwert als Text - kein
JSON-Escaping-Sonderfall, da dms.minioEndpoint selbst kein JSON-Sonderzeichen
enthält.
*/}}
{{/* Since P105-S42 (ADR 0288) from a secret - the targets carry S3/Azure
credentials (open since P26-S3). The generated secret is in templates/secrets.yaml. */}}
{{/* P105-S56: a `local` target without a persistent volume loses its data
with every restart - refused at render time (inline targets only; a target
list from targetsExistingSecret is the operator's own). */}}
{{- if not .Values.storageService.targetsExistingSecret }}
{{- range .Values.storageService.targets }}
{{- if and (eq .type "local") (not $.Values.storageService.localVolume.existingClaim) }}
{{- fail (printf "storageService.targets: the local target %q needs storageService.localVolume.existingClaim - without a volume its data is gone after every restart" .id) }}
{{- end }}
{{- end }}
{{- end }}
- name: DMS_TARGETS
  valueFrom:
    secretKeyRef:
      name: {{ include "dms.storageTargetsSecretName" . }}
      key: targets
- name: DMS_WRITE_STRATEGY
  value: {{ .Values.storageService.writeStrategy | quote }}
{{- if .Values.storageService.encryption.enabled }}
{{/* P105-S58: master keys from a mounted secret (see deployment.yaml). */}}
- name: DMS_ENCRYPTION_KEYS_FILE
  value: /etc/og-doc/encryption/keys.json
- name: DMS_ENCRYPTION_CURRENT_KEY
  value: {{ include "dms.storageEncryptionCurrentKey" . | quote }}
{{- end }}
- name: DMS_QUORUM_COUNT
  value: {{ .Values.storageService.quorumCount | quote }}
{{- end -}}

{{/*
storage-service-Basis-URL für templates/storage-cronjob.yaml (P26-S4) —
exakt dieselbe Formel wie dms.dependsOnServicesEnv
(http://<fullname>-<service-key>:8000), hier als eigener Helfer, weil der
CronJob (anders als ein services:-Eintrag) nicht über dependsOnServices
eingebunden ist, sondern seine Ziel-URL direkt braucht. storage-service läuft
in diesem Chart immer auf Port 8000 (siehe services.storage-service.port in
values.yaml, wie jeder andere FastAPI-Service).
*/}}
{{- define "dms.storageServiceBaseUrl" -}}
http://{{ include "dms.fullname" . }}-storage-service:8000
{{- end -}}

{{/*
Expected replicas per service type (P87-S2, ADR 0241 Decision 3), rendered
as DMS_EXPECTED_REPLICAS_DEFAULTS into registry-service: for every enabled
service that registers itself, `autoscaling.minReplicas..maxReplicas` when
autoscaling is on, else `replicas..replicas`. Left out: the static
frontends and services marked `registersWithRegistry: false` (they never
appear in the registry, so an expectation would read as "vanished"). An
admin override in registry-service wins over these defaults.
*/}}
{{- define "dms.expectedReplicasDefaults" -}}
{{- $defaults := dict -}}
{{- range $name, $svc := .Values.services -}}
{{- if and $svc.enabled (not $svc.staticFrontend) (ne (toString $svc.registersWithRegistry) "false") -}}
{{- $replicas := int (default 1 $svc.replicas) -}}
{{- if and $svc.autoscaling $svc.autoscaling.enabled -}}
{{- $_ := set $defaults $name (dict "min" (int $svc.autoscaling.minReplicas) "max" (int $svc.autoscaling.maxReplicas)) -}}
{{- else -}}
{{- $_ := set $defaults $name (dict "min" $replicas "max" $replicas) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- toJson $defaults -}}
{{- end -}}

{{/*
DMS_FRONTEND_COMPONENT_URLS for monitoring-service (P100-S3, ADR 0272): every
enabled static frontend's internal components port, as JSON.
*/}}
{{- define "dms.frontendComponentUrls" -}}
{{- $urls := dict -}}
{{- range $name, $svc := .Values.services -}}
{{- if and $svc.enabled $svc.staticFrontend -}}
{{- $_ := set $urls $name (printf "http://%s:8081/META-INF/components.cdx.json" (include "dms.serviceFullname" (dict "root" $ "name" $name))) -}}
{{- end -}}
{{- end -}}
{{- toJson $urls -}}
{{- end -}}

{{/*
Service mesh (P105-S57, ADR 0289 Decision 2): the pod annotations that ask
the mesh to inject its proxy. Empty when the mesh is off. Expects the root.
*/}}
{{- define "dms.meshPodAnnotations" -}}
{{- if .Values.mesh.enabled }}
{{- if eq .Values.mesh.provider "linkerd" }}
linkerd.io/inject: enabled
{{- /* NATS speaks first (its INFO line); Linkerd's protocol detection waits
for the client's first bytes and times out, so the NATS port bypasses the
proxy - NATS has its own TLS (tls.nats) and stays outside the mesh. */}}
config.linkerd.io/skip-outbound-ports: {{ .Values.nats.port | quote }}
{{- else if eq .Values.mesh.provider "istio" }}
sidecar.istio.io/inject: "true"
{{- else }}
{{- fail (printf "mesh.provider must be linkerd or istio, not %q" .Values.mesh.provider) }}
{{- end }}
{{- end }}
{{- end -}}

{{/*
TLS to the shared components (P105-S57, ADR 0289 Decision 2).
dms.tlsAny: "true" when any component has TLS on.
*/}}
{{- define "dms.tlsAny" -}}
{{- $t := .Values.tls -}}
{{- if or $t.postgres.enabled $t.nats.enabled $t.minio.enabled $t.keycloak.enabled -}}true{{- end -}}
{{- end -}}

{{- define "dms.tlsCaSecretName" -}}
{{- if eq .Values.tls.certificates "generate" -}}
{{ include "dms.fullname" . }}-tls-ca
{{- else -}}
{{ required "tls.ca.existingSecret is required with tls.certificates=existing" .Values.tls.ca.existingSecret }}
{{- end -}}
{{- end -}}

{{/* Server certificate of a bundled component; dict "root" $ "component" <postgres|nats|minio|keycloak>. */}}
{{- define "dms.tlsServerSecretName" -}}
{{- $c := index .root.Values.tls .component -}}
{{- if $c.serverExistingSecret -}}
{{ $c.serverExistingSecret }}
{{- else if eq .root.Values.tls.certificates "generate" -}}
{{ include "dms.fullname" .root }}-tls-{{ .component }}
{{- else -}}
{{- fail (printf "tls.%s.serverExistingSecret is required with tls.certificates=existing" .component) -}}
{{- end -}}
{{- end -}}

{{/*
The client side, for every service pod (and the migration Jobs): the CA is
appended to the image's system bundle by an init container, so outgoing
internet calls (mail, webhooks, timestamps) keep their public CAs; Python's
ssl/httpx (SSL_CERT_FILE), requests (REQUESTS_CA_BUNDLE), botocore
(AWS_CA_BUNDLE) and asyncpg (PGSSLROOTCERT) read it. Expects the root and
the pod's image: dict "root" $ "image" <image>.
*/}}
{{- define "dms.tlsClientInitContainer" -}}
{{- if include "dms.tlsAny" .root }}
- name: ca-bundle
  image: {{ .image | quote }}
  imagePullPolicy: {{ .root.Values.global.image.pullPolicy }}
  command: ["sh", "-c", "cat /etc/ssl/certs/ca-certificates.crt /og-doc-ca/ca.crt > /og-doc-tls/ca-bundle.crt"]
  volumeMounts:
    - name: og-doc-ca
      mountPath: /og-doc-ca
      readOnly: true
    - name: og-doc-tls
      mountPath: /og-doc-tls
{{- end }}
{{- end -}}

{{- define "dms.tlsClientEnv" -}}
{{- if include "dms.tlsAny" . }}
- name: SSL_CERT_FILE
  value: /og-doc-tls/ca-bundle.crt
- name: REQUESTS_CA_BUNDLE
  value: /og-doc-tls/ca-bundle.crt
- name: AWS_CA_BUNDLE
  value: /og-doc-tls/ca-bundle.crt
- name: PGSSLROOTCERT
  value: {{ include "dms.postgresCaFile" . }}
{{- end }}
{{- end -}}

{{- define "dms.tlsClientVolumeMounts" -}}
{{- if include "dms.tlsAny" . }}
- name: og-doc-ca
  mountPath: /og-doc-ca
  readOnly: true
{{- if include "dms.postgresCnpgCa" . }}
- name: og-doc-pg-ca
  mountPath: /og-doc-pg-ca
  readOnly: true
{{- end }}
- name: og-doc-tls
  mountPath: /og-doc-tls
  readOnly: true
{{- end }}
{{- end -}}

{{- define "dms.tlsClientVolumes" -}}
{{- if include "dms.tlsAny" . }}
- name: og-doc-ca
  secret:
    secretName: {{ include "dms.tlsCaSecretName" . }}
    items:
      - key: ca.crt
        path: ca.crt
- name: og-doc-tls
  emptyDir: {}
{{- if include "dms.postgresCnpgCa" . }}
- name: og-doc-pg-ca
  secret:
    secretName: {{ include "dms.cnpgClusterName" . }}-ca
    items:
      - key: ca.crt
        path: ca.crt
{{- end }}
{{- end }}
{{- end -}}

{{/*
P105-S60: with CloudNativePG the database's server certificate comes from
the operator's own CA (secret "<cluster>-ca"), not from `tls.*`; clients
verify against that one. "true" when TLS to PostgreSQL is on there.
*/}}
{{- define "dms.postgresCnpgCa" -}}
{{- if and .Values.tls.postgres.enabled (eq (include "dms.postgresMode" .) "cloudnativepg") -}}true{{- end -}}
{{- end -}}

{{- define "dms.postgresCaFile" -}}
{{- if include "dms.postgresCnpgCa" . -}}/og-doc-pg-ca/ca.crt{{- else -}}/og-doc-ca/ca.crt{{- end -}}
{{- end -}}

{{/* The schema names of every service with its own (the values of
dms.postgresServiceSchema), for the CloudNativePG bootstrap and roles. */}}
{{- define "dms.postgresAllSchemas" -}}
archival audit auth case contact document favorite federation fleet import integration folder license mail_connector migration monitoring notification object_type ocr permission orchestration query registry reorg rendering reporting search signature storage teamspace virus_scan workflow
{{- end -}}
