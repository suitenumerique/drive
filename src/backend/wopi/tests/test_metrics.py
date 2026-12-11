"""Test the Prometheus metrics of the WOPI protocol."""

from copy import deepcopy
from io import BytesIO

from django.core.cache import cache
from django.core.files.storage import default_storage
from django.urls import get_resolver

import pytest
from prometheus_client import REGISTRY
from rest_framework.test import APIClient

from core import factories, models
from wopi.exceptions import WopiRequestSignatureError
from wopi.services.access import AccessUserItemService
from wopi.services.lock import LockService
from wopi.tasks.configure_wopi import WOPI_CONFIGURATION_CACHE_KEY, WOPI_DEFAULT_CONFIGURATION

pytestmark = pytest.mark.django_db

REQUESTS = "drive_wopi_requests_total"
SESSIONS = "drive_wopi_sessions_opened_total"


@pytest.fixture(autouse=True)
def metrics_enabled(settings):
    """Record the WOPI metrics, with a configuration whose client verifies nothing."""
    # Load the URLs first: loaded with the metrics enabled, they would serve /metrics
    # to every test run after this one by the same worker.
    assert get_resolver().url_patterns
    settings.PROMETHEUS_METRICS_ENABLED = True
    configuration = deepcopy(WOPI_DEFAULT_CONFIGURATION)
    configuration["clients"]["vendorA"] = {"proof_keys": {}, "extensions": {}, "mimetypes": {}}
    cache.set(WOPI_CONFIGURATION_CACHE_KEY, configuration)


def _value(name, **labels):
    return REGISTRY.get_sample_value(name, labels) or 0


def _requests(operation, client="vendorA", status="200"):
    """The requests counted for an operation."""
    return _value(REQUESTS, operation=operation, client=client, status=status)


def _session(wopi_client="vendorA", content=b"my prose"):
    """An item an editor can edit, with an access token for it, and its content saved."""
    item = factories.ItemFactory(
        parent=factories.ItemFactory(type=models.ItemTypeChoices.FOLDER),
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        size=len(content),
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)
    default_storage.save(item.file_key, BytesIO(content))
    access_token, _ = AccessUserItemService().insert_new_access(item, user, wopi_client=wopi_client)
    return item, access_token


def test_metrics_check_file_info():
    """A CheckFileInfo should be counted with the client of its session."""
    item, access_token = _session()
    before = _requests("CHECK_FILE_INFO")

    response = APIClient().get(
        f"/api/v1.0/wopi/files/{item.id}/", HTTP_AUTHORIZATION=f"Bearer {access_token}"
    )

    assert response.status_code == 200
    assert _requests("CHECK_FILE_INFO") == before + 1


@pytest.mark.parametrize(
    ("override", "headers", "operation", "status"),
    [
        ("LOCK", {"HTTP_X_WOPI_LOCK": "lock"}, "LOCK", "200"),
        # UnlockAndRelock is a LOCK with an old lock
        ("LOCK", {"HTTP_X_WOPI_LOCK": "new", "HTTP_X_WOPI_OLDLOCK": "lock"}, "LOCK", "200"),
        ("GET_LOCK", {}, "GET_LOCK", "200"),
        ("REFRESH_LOCK", {"HTTP_X_WOPI_LOCK": "lock"}, "REFRESH_LOCK", "200"),
        ("UNLOCK", {"HTTP_X_WOPI_LOCK": "lock"}, "UNLOCK", "200"),
        ("RENAME_FILE", {}, "RENAME_FILE", "400"),
        ("PUT_RELATIVE", {}, "UNSUPPORTED", "404"),
    ],
)
def test_metrics_operations_by_override(override, headers, operation, status):
    """The POST requests on a file should be told apart by their X-WOPI-Override header."""
    item, access_token = _session()
    LockService(item).lock("lock")
    before = _requests(operation, status=status)

    response = APIClient().post(
        f"/api/v1.0/wopi/files/{item.id}/",
        HTTP_AUTHORIZATION=f"Bearer {access_token}",
        HTTP_X_WOPI_OVERRIDE=override,
        **headers,
    )

    assert str(response.status_code) == status
    assert _requests(operation, status=status) == before + 1


def test_metrics_get_and_put_file():
    """GetFile and PutFile should be counted."""
    item, access_token = _session(content=b"")
    client = APIClient()
    put_before = _requests("PUT")
    get_before = _requests("GET_FILE")

    response = client.post(
        f"/api/v1.0/wopi/files/{item.id}/contents/",
        data=b"new content",
        content_type="text/plain",
        HTTP_AUTHORIZATION=f"Bearer {access_token}",
        HTTP_X_WOPI_OVERRIDE="PUT",
    )
    assert response.status_code == 200
    response = client.get(
        f"/api/v1.0/wopi/files/{item.id}/contents/", HTTP_AUTHORIZATION=f"Bearer {access_token}"
    )
    assert response.status_code == 200

    assert _requests("PUT") == put_before + 1
    assert _requests("GET_FILE") == get_before + 1


def test_metrics_put_file_lock_conflict():
    """A save refused for a lock held by another session should be counted as a 409."""
    item, access_token = _session()
    LockService(item).lock("lock")
    before = _requests("PUT", status="409")

    response = APIClient().post(
        f"/api/v1.0/wopi/files/{item.id}/contents/",
        data=b"new content",
        content_type="text/plain",
        HTTP_AUTHORIZATION=f"Bearer {access_token}",
        HTTP_X_WOPI_OVERRIDE="PUT",
        HTTP_X_WOPI_LOCK="other",
    )

    assert response.status_code == 409
    assert _requests("PUT", status="409") == before + 1


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        # the token is unknown
        ({"HTTP_AUTHORIZATION": "Bearer unknown"}, "403"),
        # no token at all
        ({"HTTP_AUTHORIZATION": ""}, "403"),
        # rejected before the authentication
        ({"HTTP_ACCEPT": "application/xml"}, "406"),
    ],
)
def test_metrics_unknown_session(headers, status):
    """A request whose session is not known should be counted with an unknown client."""
    item, access_token = _session()
    before = _requests("CHECK_FILE_INFO", client="unknown", status=status)

    response = APIClient().get(
        f"/api/v1.0/wopi/files/{item.id}/",
        **{"HTTP_AUTHORIZATION": f"Bearer {access_token}", **headers},
    )

    assert str(response.status_code) == status
    assert _requests("CHECK_FILE_INFO", client="unknown", status=status) == before + 1


def test_metrics_session_without_client():
    """A token issued before the sessions kept their client should be counted as unknown."""
    item, access_token = _session(wopi_client=None)
    before = _requests("CHECK_FILE_INFO", client="unknown")

    response = APIClient().get(
        f"/api/v1.0/wopi/files/{item.id}/", HTTP_AUTHORIZATION=f"Bearer {access_token}"
    )

    assert response.status_code == 200
    assert _requests("CHECK_FILE_INFO", client="unknown") == before + 1


def test_metrics_unhandled_error():
    """A request failing on an unhandled error, a rejected proof among others, is a 500."""
    item, access_token = _session()
    before = _requests("CHECK_FILE_INFO", status="500")
    cache.delete(WOPI_CONFIGURATION_CACHE_KEY)

    with pytest.raises(WopiRequestSignatureError):
        APIClient().get(
            f"/api/v1.0/wopi/files/{item.id}/", HTTP_AUTHORIZATION=f"Bearer {access_token}"
        )

    assert _requests("CHECK_FILE_INFO", status="500") == before + 1


def test_metrics_disabled(settings):
    """Nothing should be recorded when the metrics are disabled."""
    settings.PROMETHEUS_METRICS_ENABLED = False
    item, access_token = _session()
    before = _requests("CHECK_FILE_INFO")

    response = APIClient().get(
        f"/api/v1.0/wopi/files/{item.id}/", HTTP_AUTHORIZATION=f"Bearer {access_token}"
    )

    assert response.status_code == 200
    assert _requests("CHECK_FILE_INFO") == before


def test_metrics_session_opened():
    """Opening an item in an editor should count a session of its client."""
    configuration = cache.get(WOPI_CONFIGURATION_CACHE_KEY)
    entry = {"launch_url": "https://vendorA.com/launch_url", "client": "vendorA"}
    configuration["default"]["extensions"]["txt"] = entry
    configuration["clients"]["vendorA"]["extensions"]["txt"] = entry
    cache.set(WOPI_CONFIGURATION_CACHE_KEY, configuration)
    item, _ = _session()
    client = APIClient()
    client.force_login(item.accesses.get().user)
    before = _value(SESSIONS, client="vendorA")

    response = client.get(f"/api/v1.0/items/{item.id}/wopi/")

    assert response.status_code == 200
    assert _value(SESSIONS, client="vendorA") == before + 1
