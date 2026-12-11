"""
Prometheus metrics of the WOPI protocol, by operation and client of the session, to
compare the WOPI clients with each other. See docs/prometheus.md.
"""

from django.conf import settings

from prometheus_client import Counter

# The client label of a request whose session is unknown: the authentication failed,
# or the token was issued before the sessions kept their client.
UNKNOWN_CLIENT = "unknown"

# The operations of the requests without X-WOPI-Override, and of those Drive does not
# implement.
CHECK_FILE_INFO = "CHECK_FILE_INFO"
GET_FILE = "GET_FILE"
UNSUPPORTED = "UNSUPPORTED"

WOPI_REQUESTS = Counter(
    "drive_wopi_requests_total",
    "WOPI requests by operation, client of the session and status",
    ["operation", "client", "status"],
)
WOPI_SESSIONS_OPENED = Counter(
    "drive_wopi_sessions_opened_total",
    "WOPI sessions opened by the users, by client: an access token was issued and "
    "the editor is expected to call CheckFileInfo",
    ["client"],
)


def record_request(operation, client, status):
    """Count a WOPI request."""
    if settings.PROMETHEUS_METRICS_ENABLED:
        WOPI_REQUESTS.labels(operation=operation, client=client, status=str(status)).inc()


def record_session_opened(client):
    """Count a WOPI session opened by a user, before the client calls back."""
    if settings.PROMETHEUS_METRICS_ENABLED:
        WOPI_SESSIONS_OPENED.labels(client=client).inc()
