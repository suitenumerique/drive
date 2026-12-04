"""Test the Prometheus metrics endpoint."""

import re
import socket
import threading
import time
from unittest import mock

from django.core.cache import cache
from django.urls import resolve

import pytest
from prometheus_client import REGISTRY, Counter, values
from rest_framework.test import APIClient

from core.metrics.collectors import CELERY_BROKER_TIMEOUT, CeleryQueueCollector
from core.tests.utils.urls import reload_urls

from drive.celery_app import app as celery_app
from drive.settings import Production

pytestmark = pytest.mark.django_db

API_KEY = "test-prometheus-api-key"
AUTH_MIDDLEWARE = "core.middleware.PrometheusAuthMiddleware"
BEFORE_MIDDLEWARE = "django_prometheus.middleware.PrometheusBeforeMiddleware"
AFTER_MIDDLEWARE = "django_prometheus.middleware.PrometheusAfterMiddleware"


@pytest.fixture(name="metrics_enabled")
def metrics_enabled_fixture(settings, monkeypatch, tmp_path):
    """Configure the application the way PROMETHEUS_METRICS_ENABLED does at startup."""
    settings.PROMETHEUS_METRICS_ENABLED = True
    settings.PROMETHEUS_API_KEY = API_KEY
    settings.MIDDLEWARE = [
        AUTH_MIDDLEWARE,
        BEFORE_MIDDLEWARE,
        *settings.MIDDLEWARE,
        AFTER_MIDDLEWARE,
    ]
    # what a worker started with PROMETHEUS_MULTIPROC_DIR does on its own:
    # write the values to that directory instead of keeping them in memory
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(tmp_path))
    monkeypatch.setattr(values, "ValueClass", values.MultiProcessValue())
    # the route only exists when the metrics are enabled at import time
    reload_urls()
    yield
    settings.PROMETHEUS_METRICS_ENABLED = False
    reload_urls()


def _get_metrics(**headers):
    return APIClient().get("/metrics", **headers)


@pytest.mark.parametrize("path", ["/metrics", "/metrics/", "/prometheus/metrics"])
def test_api_metrics_disabled_by_default(path):
    """Nothing should be served unless the metrics are enabled, key or not."""
    response = APIClient().get(path, HTTP_AUTHORIZATION=f"Bearer {API_KEY}")

    assert response.status_code == 404


@pytest.mark.usefixtures("metrics_enabled")
@pytest.mark.parametrize(
    "authorization",
    [
        None,
        "",
        "Bearer",
        "Bearer ",
        "Bearer wrong-key",
        f"Bearer {API_KEY} ",
        f"bearer {API_KEY}",
        f"Token {API_KEY}",
        f"Api-Key {API_KEY}",
        API_KEY,
        "Bearer clé-non-ascii",
    ],
)
def test_api_metrics_requires_the_api_key(authorization):
    """Anything but the exact bearer token should be refused, before any other work."""
    headers = {} if authorization is None else {"HTTP_AUTHORIZATION": authorization}

    response = _get_metrics(**headers)

    assert response.status_code == 401
    assert response["WWW-Authenticate"] == 'Bearer realm="metrics"'
    assert response.content == b"Unauthorized"
    assert not response.cookies


@pytest.mark.usefixtures("metrics_enabled")
@pytest.mark.parametrize("api_key", [None, ""])
@pytest.mark.parametrize("authorization", ["Bearer ", "Bearer None", "Bearer"])
def test_api_metrics_fails_closed_without_api_key(settings, api_key, authorization):
    """With no key configured nothing should be served, whatever is presented."""
    settings.PROMETHEUS_API_KEY = api_key

    response = _get_metrics(HTTP_AUTHORIZATION=authorization)

    assert response.status_code == 401


@pytest.mark.usefixtures("metrics_enabled")
def test_api_metrics_served_with_the_api_key():
    """
    The right key should get what every worker wrote to the shared directory, labelled
    with the name of the host, and the call should not create a session.
    """
    counter = Counter("drive_metrics_test", "A counter written by a worker.", registry=None)
    counter.inc(3)

    response = _get_metrics(HTTP_AUTHORIZATION=f"Bearer {API_KEY}")

    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/plain")
    assert (
        f'drive_metrics_test_total{{hostname="{socket.gethostname()}"}} 3.0'
        in response.content.decode()
    )
    assert not response.cookies


@pytest.mark.usefixtures("metrics_enabled")
def test_api_metrics_redirected_to_https_by_default(settings):
    """
    Where the application is reached directly, a scrape over plain http should be sent
    to https like everything else: the bearer token must not travel in clear.
    """
    settings.SECURE_SSL_REDIRECT = True
    settings.SECURE_REDIRECT_EXEMPT = Production.SECURE_REDIRECT_EXEMPT

    response = _get_metrics(HTTP_AUTHORIZATION=f"Bearer {API_KEY}")

    assert response.status_code == 301
    assert response["Location"] == "https://testserver/metrics"


@pytest.mark.usefixtures("metrics_enabled")
def test_api_metrics_exempt_from_the_ssl_redirect(settings):
    """
    With PROMETHEUS_METRICS_SSL_REDIRECT_EXEMPT, a Prometheus reaching the pods over
    plain http should be served, and every other path still sent to https.
    """
    settings.SECURE_SSL_REDIRECT = True
    settings.SECURE_REDIRECT_EXEMPT = [*Production.SECURE_REDIRECT_EXEMPT, "^metrics$"]

    response = _get_metrics(HTTP_AUTHORIZATION=f"Bearer {API_KEY}")
    assert response.status_code == 200

    response = APIClient().get("/api/v1.0/config/")
    assert response.status_code == 301


@pytest.mark.usefixtures("metrics_enabled")
def test_api_metrics_is_read_only():
    """Only GET and HEAD should be answered."""
    response = APIClient().post("/metrics", HTTP_AUTHORIZATION=f"Bearer {API_KEY}")

    assert response.status_code == 405


@pytest.mark.usefixtures("metrics_enabled")
@pytest.mark.parametrize(
    "path",
    ["/api/v1.0/metrics", "/api/v1.0/metrics/", "/api/v1.0/prometheus/metrics"],
)
def test_api_metrics_not_served_under_the_api(path):
    """The ingress publishes /api/: the metrics should not be found under it."""
    response = APIClient().get(path, HTTP_AUTHORIZATION=f"Bearer {API_KEY}")

    assert response.status_code == 404


@pytest.mark.usefixtures("metrics_enabled")
def test_api_metrics_other_routes_need_no_api_key():
    """The key should only be asked for on the metrics endpoint."""
    assert APIClient().get("/api/v1.0/config/").status_code == 200


def test_api_metrics_requests_are_labelled_by_view(settings):
    """A request should be counted under the name of its view, never under its path."""
    settings.MIDDLEWARE = [BEFORE_MIDDLEWARE, AFTER_MIDDLEWARE]
    path = "/api/v1.0/config/"
    labels = {"status": "200", "view": resolve(path).view_name, "method": "GET"}
    metric = "django_http_responses_total_by_status_view_method_total"
    before = REGISTRY.get_sample_value(metric, labels) or 0

    response = APIClient().get(path)

    assert response.status_code == 200
    assert REGISTRY.get_sample_value(metric, labels) == before + 1
    assert not any(
        path in value
        for family in REGISTRY.collect()
        for sample in family.samples
        for value in sample.labels.values()
    )


@pytest.mark.usefixtures("metrics_enabled")
def test_api_metrics_celery_queue_length(settings):
    """The length of the Celery queue is asked at scrape time, unless it is turned off."""
    path = "core.metrics.collectors.CeleryQueueCollector.queue_length"

    with mock.patch(path, return_value=7) as mock_queue_length:
        response = _get_metrics(HTTP_AUTHORIZATION=f"Bearer {API_KEY}")
    assert response.status_code == 200
    assert re.search(
        # the text format sorts the labels
        rf'drive_celery_queue_length{{hostname="{socket.gethostname()}",queue="celery"}} 7\.0',
        response.content.decode(),
    )
    mock_queue_length.assert_called_once()

    settings.PROMETHEUS_CELERY_QUEUE_METRICS_ENABLED = False
    with mock.patch(path, return_value=7) as mock_queue_length:
        response = _get_metrics(HTTP_AUTHORIZATION=f"Bearer {API_KEY}")
    assert response.status_code == 200
    assert "drive_celery_queue_length" not in response.content.decode()
    mock_queue_length.assert_not_called()


@pytest.mark.usefixtures("metrics_enabled")
def test_api_metrics_celery_queue_unreachable_broker():
    """A broker that cannot be asked should leave the gauge out, not fail the scrape."""
    with mock.patch(
        "core.metrics.collectors.celery_app.connection_for_read",
        side_effect=ConnectionError("broker down"),
    ):
        response = _get_metrics(HTTP_AUTHORIZATION=f"Bearer {API_KEY}")

    assert response.status_code == 200
    assert "drive_celery_queue_length" not in response.content.decode()


@pytest.fixture(name="silent_broker")
def silent_broker_fixture():
    """A broker that accepts connections and never answers, like a stuck Redis."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()
    accepted = []
    stop = threading.Event()

    def accept():
        server.settimeout(0.2)
        while not stop.is_set():
            try:
                accepted.append(server.accept()[0])
            except OSError:
                continue

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    yield f"redis://127.0.0.1:{server.getsockname()[1]}/0"
    stop.set()
    thread.join()
    for connection in accepted:
        connection.close()
    server.close()


def test_api_metrics_celery_queue_silent_broker(silent_broker):
    """
    A broker that accepts the connection and never answers should not hold the
    scrape: the queue length gives up after the socket timeout.
    """
    collector = CeleryQueueCollector()
    result = {}

    def ask():
        result["length"] = collector.queue_length()

    connection_for_read = celery_app.connection_for_read
    with mock.patch.object(
        celery_app,
        "connection_for_read",
        # the options the collector passes, towards the silent broker
        lambda **kwargs: connection_for_read(silent_broker, **kwargs),
    ):
        thread = threading.Thread(target=ask, daemon=True)
        started = time.monotonic()
        thread.start()
        # a regression would hang forever: do not let it hang the test suite
        thread.join(timeout=30)
        elapsed = time.monotonic() - started

    assert not thread.is_alive(), "the queue length hung on a silent broker"
    assert result["length"] is None
    assert elapsed < 4 * CELERY_BROKER_TIMEOUT


@pytest.mark.usefixtures("metrics_enabled")
def test_api_metrics_business(settings):
    """The business metrics should be served, unless they are turned off."""
    settings.PROMETHEUS_CELERY_QUEUE_METRICS_ENABLED = False
    cache.clear()

    response = _get_metrics(HTTP_AUTHORIZATION=f"Bearer {API_KEY}")
    assert response.status_code == 200
    assert f'drive_invitations_count{{hostname="{socket.gethostname()}"}} 0.0' in (
        response.content.decode()
    )

    settings.PROMETHEUS_BUSINESS_METRICS_ENABLED = False
    response = _get_metrics(HTTP_AUTHORIZATION=f"Bearer {API_KEY}")
    assert response.status_code == 200
    assert "drive_invitations_count" not in response.content.decode()
