# Prometheus metrics

Drive ships **opt-in** Prometheus metrics, following the same contract as
[Docs](https://github.com/suitenumerique/docs/blob/main/documentation/metrics.md):
same environment variables, same `/metrics` endpoint, same bearer token and
same Helm values. They are **disabled by default**: when
`PROMETHEUS_METRICS_ENABLED` is unset, nothing is installed and `/metrics` is
a 404.

This is not the [usage metrics route](metrics.md)
(`/external_api/v1.0/metrics/usage/`), which exports per user or per
organization storage to external tools as JSON.

## Enabling it

```bash
PROMETHEUS_METRICS_ENABLED=True
PROMETHEUS_API_KEY=<a long random secret>   # or PROMETHEUS_API_KEY_FILE
```

The application **refuses to start** with the metrics enabled and no key.

Then scrape `GET /metrics` with the key as a bearer token:

```yaml
scrape_configs:
  - job_name: drive-backend
    metrics_path: /metrics
    authorization:
      type: Bearer
      credentials_file: /etc/prometheus/drive-api-key
    static_configs:
      - targets: ["drive-backend:8000"]
```

| Variable | Description | Default |
|---|---|---|
| `PROMETHEUS_METRICS_ENABLED` | Serve the metrics on `/metrics` | `False` |
| `PROMETHEUS_API_KEY` | Bearer token required on `/metrics` | `None` |
| `PROMETHEUS_METRICS_SSL_REDIRECT_EXEMPT` | Take `/metrics` out of the redirect to https, for a Prometheus scraping the pods over plain http | `False` |
| `PROMETHEUS_DB_METRICS_ENABLED` | Count and time the SQL queries | `True` |
| `PROMETHEUS_CELERY_QUEUE_METRICS_ENABLED` | Report the length of the Celery queue | `True` |
| `PROMETHEUS_BUSINESS_METRICS_ENABLED` | Report the business metrics | `True` |
| `PROMETHEUS_BUSINESS_METRICS_CACHE_TTL` | Seconds after which the business metrics are computed again | `300` |
| `PROMETHEUS_MALWARE_DETECTION_METRICS_CACHE_TTL` | Seconds after which the malware detection queue is computed again | `60` |
| `PROMETHEUS_BUSINESS_METRICS_STATEMENT_TIMEOUT` | Seconds after which Postgres cancels a business metrics query | `10` |
| `PROMETHEUS_MULTIPROC_DIR` | Directory the gunicorn workers share their metrics through | `<tmp>/drive-prometheus-<uid>` |

## What is measured

### Requests and SQL (django-prometheus)

- HTTP requests: counts and latency histograms, labelled by **view name**,
  method and status (`django_http_requests_latency_seconds_by_view_method`,
  `django_http_responses_total_by_status_view_method_total`, ...).
- SQL, unless `PROMETHEUS_DB_METRICS_ENABLED=False`: queries, errors and query
  duration (`django_db_execute_total`, `django_db_query_duration_seconds`, ...).
  The database engine is swapped for django-prometheus' instrumented subclass
  of it, only when it is the stock `django.db.backends.postgresql`.

### Database pool

With `DB_PSYCOPG_POOL_ENABLED`: `drive_db_pool_size`, `drive_db_pool_available`,
`drive_db_pool_requests_waiting`, and the counters
`drive_db_pool_requests_total`, `drive_db_pool_requests_queued_total`,
`drive_db_pool_requests_wait_seconds_total`, `drive_db_pool_requests_errors_total`,
`drive_db_pool_connections_total`, `drive_db_pool_connections_errors_total`.

### Celery queue

`drive_celery_queue_length{queue}`: tasks waiting on the default Celery queue,
asked to the broker at scrape time (Redis brokers only).

### Business metrics

Computed from the database and kept in the shared cache.

- Once the values are older than `PROMETHEUS_BUSINESS_METRICS_CACHE_TTL`
  (`PROMETHEUS_MALWARE_DETECTION_METRICS_CACHE_TTL` for the malware detection
  queue), the scrape that takes a refresh lock in the cache computes them
  again, for every replica. All the other scrapes answer right away with the
  values they have, however old: a slow computation never runs twice at once.
- Postgres cancels any of these queries after
  `PROMETHEUS_BUSINESS_METRICS_STATEMENT_TIMEOUT` seconds. The family keeps its
  previous values, and is tried again after the cache ttl.
- Items are not counted: counting a large item table at every refresh cannot
  stay fast, and the index it would need slows down every change of upload
  state. The user count is answered from a small index on `is_active`.
- The values lag behind the database by up to the cache ttl, plus the
  computation time. Before the first computation, the families are absent.

| Metric | Description |
|---|---|
| `drive_users_count{is_active}` | Users, active or not |
| `drive_invitations_count` | Invitations to items |
| `drive_accesses_count` | Accesses granted on items |
| `drive_malware_detections{status}` | Files in the malware detection queue: `pending` (waiting for a processing slot), `processing` (sent to the scanner), `failed` (analysis failed or file unsafe) |
| `drive_malware_detection_oldest_age_seconds{status}` | Time since the oldest `pending` or `processing` detection entered the queue, `0` when none waits. For `processing`, it includes the time the file waited in `pending` |
| `drive_business_metrics_age_seconds{family}` | Time since a family (`users`, `invitations`, `accesses`, `malware_detections`) was computed |
| `drive_business_metrics_duration_seconds{family}` | Time its last computation took |

### Malware detection queue

django-lasuite keeps a detection for every file sent to analysis: `pending`
until a processing slot is free, then `processing` until the scanner answers.
It deletes the detection when the file is safe, and marks it `failed`
otherwise, until an admin abandons the analysis or the item is purged.

Watch how long the oldest detections have waited rather than how many there
are: a burst of uploads fills the queue while the scanner keeps up, and a
scanner that stopped answering can hold a few files in `processing` while
nothing is `pending`.

Both ages count from the moment the file entered the queue: django-lasuite
records no time when a detection moves to `processing`. After a large import,
the files reach `processing` already old while the scanner answers, so the age
of `processing` only tells something once nothing is `pending` any more.

```promql
# the scanner does not take the files: the oldest one waits for 15 minutes
max(drive_malware_detection_oldest_age_seconds{status="pending"}) > 900

# the scanner takes the files but does not answer: nothing is pending, and a
# file queued 30 minutes ago is still processing. Hold it for a few minutes
# (for: 5m): the last files of an import are still processing for a moment
# once the pending queue is empty.
max(drive_malware_detection_oldest_age_seconds{status="processing"}) > 1800
  and on() max(drive_malware_detections{status="pending"}) == 0

# analyses failing, or unsafe files, above the usual rate: new failures over
# the last hour, from the lowest count of the hour so that abandoned analyses
# do not hide them
max(drive_malware_detections{status="failed"})
  - min_over_time(max(drive_malware_detections{status="failed"})[1h:1m]) > 10
```

The values lag behind by up to `PROMETHEUS_MALWARE_DETECTION_METRICS_CACHE_TTL`
seconds. With the dummy backend of the development environment, nothing is
queued: every count stays at 0.

### WOPI

django-prometheus labels the requests by view, and every POST of a WOPI client
on a file goes to the same view, whatever lock operation it asks for. These
metrics name the WOPI operation instead, and the client the session was opened
with, so that the clients can be compared with each other, e.g. while a new
editor is tried on some items.

| Metric | Description |
|---|---|
| `drive_wopi_requests_total{operation,client,status}` | WOPI requests. `operation` is the `X-WOPI-Override` header (`PUT`, `LOCK`, `GET_LOCK`, `REFRESH_LOCK`, `UNLOCK`, `RENAME_FILE`; an UnlockAndRelock is a `LOCK`), `CHECK_FILE_INFO` or `GET_FILE` for the requests without one, and `UNSUPPORTED` for an operation Drive does not implement. An error Django does not handle, an invalid proof among others, is counted as a `500` |
| `drive_wopi_sessions_opened_total{client}` | Sessions opened by the users: an access token was issued, and the editor is expected to call CheckFileInfo |

`client` is a name of `WOPI_CLIENTS`, or `unknown` when the request was not
authenticated (no token, an invalid one, or a request rejected before) or its
token was issued before the sessions kept their client. The logs of a WOPI
session carry the client too, as `wopi_client`, and the reason of a rejected
proof is reported to Sentry.

The latencies are django-prometheus' own, the operations that take time having
a view each: CheckFileInfo is `files-detail` with `GET`, GetFile
`files-file-content` with `GET` (until its body starts streaming) and PutFile
`files-file-content` with `POST`. The lock operations, all on `files-detail`
with `POST`, only read and write the cache.

Some error statuses belong to the protocol: a `409` on a lock operation tells
the client that another session holds the lock. A `409` on a `PUT`, though, is
a save refused, and the edits of the user are not stored.

```promql
# share of the requests failing, by client and operation
sum by (client, operation) (rate(drive_wopi_requests_total{status=~"5.."}[5m]))
  / sum by (client, operation) (rate(drive_wopi_requests_total[5m]))

# saves refused, by client and status
sum by (client, status) (increase(drive_wopi_requests_total{operation="PUT",status!="200"}[1h]))

# operations a client asks for that Drive does not implement, leaving out the
# requests without a valid token, which anyone can send
sum by (client) (increase(drive_wopi_requests_total{operation="UNSUPPORTED",client!="unknown"}[1h])) > 0

# CheckFileInfo answered per session opened: an editor calls it at least once
# per session, more when it reconnects. A ratio dropping below its usual value
# tells sessions where the editor never loaded the file, 0 when none did
(
  sum by (client) (increase(drive_wopi_requests_total{operation="CHECK_FILE_INFO",status="200"}[1h]))
    or 0 * sum by (client) (increase(drive_wopi_sessions_opened_total[1h]))
)
  / sum by (client) (increase(drive_wopi_sessions_opened_total[1h]))

# 95th percentile of PutFile, all clients together
histogram_quantile(0.95, sum by (le) (rate(
  django_http_requests_latency_seconds_by_view_method_bucket{view="files-file-content",method="POST"}[5m]
)))
```

A discovery failing does not show here. When it fails on a refresh, the
configuration cached before is kept, `WOPI_CONFIGURATION_CACHE_EXPIRATION`
seconds at most, and the sessions go on. Only a client whose discovery never
succeeded opens no session, its items opening with the default client, and
without any configuration cached no item opens in an editor. The failure of
the `configure_wopi_clients` task is reported to Sentry.

The conversion of legacy files runs in Celery, whose workers serve no metrics:
it is not measured here. What happens inside the editor (a document failing to
render, a co-editing session dropped) never reaches Drive either.

No label ever carries a path, a user or an item identifier. Every sample
carries a `hostname` label (the pod name in Kubernetes).

## Several workers, several replicas

gunicorn runs several worker processes, and a scrape is answered by one of
them. The workers write their numbers to `PROMETHEUS_MULTIPROC_DIR`, local to
the pod, and whichever answers adds them up. The gunicorn configuration
empties it when gunicorn starts and drops the gauges of the workers that are
gone.

Nothing is shared between replicas: Prometheus scrapes each pod and the
queries add them up, e.g.
`sum(rate(django_http_requests_total_by_view_transport_method_total[5m]))`.

The Celery queue and the business metrics describe the whole deployment:
every replica reports the same values. Read them with `max`, never `sum`:

```promql
max(drive_users_count)
max(drive_malware_detections{status="pending"})
max(drive_celery_queue_length)
```

## Kubernetes (Helm chart)

```yaml
backend:
  metrics:
    enabled: true              # PROMETHEUS_METRICS_ENABLED on the web pods, not on celery
  envVars:
    PROMETHEUS_API_KEY:
      secretKeyRef:
        name: backend
        key: PROMETHEUS_API_KEY
```

`backend.metrics.enabled` also sets `PROMETHEUS_METRICS_SSL_REDIRECT_EXEMPT`,
a pod being scraped over plain http. A value given in `backend.envVars` wins.

### Prometheus Operator, inside the cluster

```yaml
serviceMonitor:              # or podMonitor
  enabled: true
  labels:
    release: kube-prometheus-stack
```

Each backend pod is a target of its own, scraped with the bearer token read
from the Secret `PROMETHEUS_API_KEY` comes from (or the one named in
`backend.metrics.apiKeySecret`). A token that is not in a Secret is refused
at render time.

### A Prometheus outside of the cluster

```yaml
ingressMetrics:
  enabled: true
  host: metrics.drive.example.com
  annotations:
    nginx.ingress.kubernetes.io/whitelist-source-range: "203.0.113.10/32"
```

The host has to be in `ALLOWED_HOSTS`. Each scrape then lands on one replica
at random, the `hostname` label keeping their series apart: prefer the
monitors whenever the Prometheus can reach the pods.
