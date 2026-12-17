"""Tests for access to file versions through the resource server."""

import hashlib
import secrets
from io import BytesIO

from django.core.files.storage import default_storage

import pytest
from rest_framework.test import APIClient

from core import factories, models
from core.tests.utils.urls import reload_urls

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("resource_server_backend")]


@pytest.fixture(scope="module", autouse=True)
def restore_routes():
    """Reload routes after pytest restores the original resource server settings."""
    yield
    reload_urls()


@pytest.fixture(name="version_api")
def fixture_version_api(settings, user_token):
    """Enable version routes independently of the items resource."""
    settings.BLOB_STORAGE_ENABLED = True
    actions = []
    settings.EXTERNAL_API = {"item_version": {"enabled": True, "actions": actions}}
    reload_urls()
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {user_token}")
    return client, actions


def _file(user, role):
    """Give the token user a role on a file with two versions."""
    item = factories.ItemFactory(
        type="file",
        filename="report.txt",
        blob=factories.BlobFactory(upload_state="ready"),
        update_upload_state="ready",
        users=[(user, role)] if role else [],
        link_reach="authenticated",
        link_role="editor",
    )
    old = factories.ItemVersionFactory(item=item, blob=factories.BlobFactory(upload_state="ready"))
    factories.ItemVersionFactory(item=item, blob=item.blob)
    return item, old


def _url(item):
    """Return the external collection URL for a file."""
    return f"/external_api/v1.0/items/{item.pk}/versions/"


def test_external_api_item_versions_disabled(user_specific_sub, user_token):
    """The default resource server configuration should expose no version routes."""
    item, _ = _file(user_specific_sub, "owner")
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {user_token}")
    assert client.get(f"/external_api/v1.0/items/{item.pk}/").status_code == 200
    assert client.get(_url(item)).status_code == 404


@pytest.mark.parametrize(
    ("action", "method", "suffix"),
    [
        ("list", "get", ""),
        ("create", "post", ""),
        ("upload_ended", "post", "upload-ended/"),
        ("analyse", "post", "{pk}/analyse/"),
        ("restore", "post", "{pk}/restore/"),
        ("destroy", "delete", "{pk}/"),
    ],
)
def test_external_api_item_versions_denied(version_api, user_specific_sub, action, method, suffix):
    """Each action should require both an explicit grant and a role on the file."""
    client, actions = version_api
    request = getattr(client, method)
    item, old = _file(user_specific_sub, "owner")
    assert request(_url(item) + suffix.format(pk=old.pk)).status_code == 403
    actions.append(action)
    linked, other = _file(user_specific_sub, None)
    assert request(_url(linked) + suffix.format(pk=other.pk)).status_code == 403


def test_external_api_item_versions_list(version_api, user_specific_sub, settings):
    """An authorized reader should get the history with a bearer token alone."""
    client, actions = version_api
    actions.append("list")
    item, old = _file(user_specific_sub, "reader")
    session = APIClient()
    session.force_login(user_specific_sub)
    assert session.get(_url(item)).status_code == 401
    response = client.get(_url(item))
    assert response.status_code == 200
    versions = response.json()["results"]
    assert len(versions) == 2
    assert versions[1]["id"] == str(old.pk)
    # The media proxy uses the internal API, which requires a session for this version.
    media = client.get("/api/v1.0/items/media-auth/", HTTP_X_ORIGINAL_URL=versions[1]["url"])
    assert media.status_code == 403
    assert "Authorization" not in media
    assert (
        session.get(
            "/api/v1.0/items/media-auth/", HTTP_X_ORIGINAL_URL=versions[1]["url"]
        ).status_code
        == 200
    )
    settings.OIDC_RS_ALLOWED_AUDIENCES = ["another_client"]
    assert client.get(_url(item)).status_code == 403


@pytest.mark.parametrize(
    ("action", "role", "expected"),
    [("analyse", "reader", 200), ("restore", "editor", 200), ("destroy", "administrator", 204)],
)
def test_external_api_item_versions_detail(version_api, user_specific_sub, action, role, expected):
    """A client should be able to use each detail action independently."""
    client, actions = version_api
    actions.append(action)
    item, old = _file(user_specific_sub, role)
    url = f"{_url(item)}{old.pk}/"
    if action == "destroy":
        response = client.delete(url)
        assert not item.versions.filter(pk=old.pk).exists()
    else:
        response = client.post(f"{url}{action}/")
    assert response.status_code == expected
    if action == "restore":
        assert item.versions.first().restored_from_id == old.pk


def test_external_api_item_versions_cancel_upload(version_api, user_specific_sub, settings):
    """The client needs its own cancellation grant and an allowed audience."""
    client, actions = version_api
    actions.append("create")
    item, _ = _file(user_specific_sub, "editor")
    response = client.post(_url(item), {"size": 1, "upload_hash": "0" * 64}, format="json")
    assert response.status_code == 201
    token = {"upload_token": response.json()["upload_token"]}
    url = f"{_url(item)}cancel-upload/"
    pending = models.Item.objects.filter(creator=item.creator, upload_state="pending")
    assert client.post(url, token, format="json").status_code == 403
    actions[:] = ["cancel_upload"]
    settings.OIDC_RS_ALLOWED_AUDIENCES = ["another_client"]
    assert client.post(url, token, format="json").status_code == 403
    assert pending.filter(hard_deleted_at__isnull=True).exists()

    settings.OIDC_RS_ALLOWED_AUDIENCES = ["some_service_provider"]
    assert client.post(url, token, format="json").status_code == 204
    assert not pending.filter(hard_deleted_at__isnull=True).exists()
    assert item.versions.count() == 2


@pytest.mark.parametrize("refusal", ["action", "audience"])
def test_external_api_item_versions_upload(version_api, user_specific_sub, settings, refusal):
    """A denied client should not consume a token that the uploader can still use."""
    client, actions = version_api
    actions.append("create")
    item, _ = _file(user_specific_sub, "editor")
    url = _url(item)
    content = secrets.token_hex(16).encode()
    response = client.post(
        url,
        {"size": len(content), "upload_hash": hashlib.sha256(content).hexdigest()},
        format="json",
    )
    assert response.status_code == 201
    token = {"upload_token": response.json()["upload_token"]}
    pending = models.Item.objects.get(creator=item.creator, upload_state="pending")
    default_storage.save(pending.file_key, BytesIO(content))
    confirm_url = f"{url}upload-ended/"
    if refusal == "audience":
        actions.append("upload_ended")
        settings.OIDC_RS_ALLOWED_AUDIENCES = ["another_client"]
    assert client.post(confirm_url, token, format="json").status_code == 403
    assert item.versions.count() == 2

    settings.OIDC_RS_ALLOWED_AUDIENCES = ["some_service_provider"]
    actions[:] = ["upload_ended"]
    response = client.post(confirm_url, token, format="json")
    assert response.status_code == 201
    item.refresh_from_db()
    assert item.versions.count() == 3
    assert item.versions.first().author_id == user_specific_sub.pk
    assert item.blob.hash == hashlib.sha256(content).hexdigest()
    assert item.get_role(user_specific_sub) == "editor"


@pytest.mark.parametrize("scope", ["item_create_burst", "item_create_sustained"])
def test_external_api_item_versions_throttling(
    version_api, user_specific_sub, settings, monkeypatch, scope
):
    """An audience exemption for item creation should not exempt version reservations."""
    monkeypatch.setitem(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], scope, "1/minute")
    settings.EXTERNAL_API_AUD_SETTINGS = {
        "some_service_provider": {"settings": {"throttle_excluded": True}}
    }
    client, actions = version_api
    actions.extend(["create", "upload_ended"])
    item, _ = _file(user_specific_sub, "editor")
    url = _url(item)
    content = secrets.token_hex(16).encode()
    payload = {"size": len(content), "upload_hash": hashlib.sha256(content).hexdigest()}
    response = client.post(url, payload, format="json")
    assert response.status_code == 201
    token = {"upload_token": response.json()["upload_token"]}
    assert client.post(url, payload, format="json").status_code == 429

    session = APIClient()
    session.force_login(user_specific_sub)
    assert (
        session.post(f"/api/v1.0/items/{item.pk}/versions/", payload, format="json").status_code
        == 429
    )
    pending = models.Item.objects.get(creator=item.creator, upload_state="pending")
    default_storage.save(pending.file_key, BytesIO(content))
    assert client.post(f"{url}upload-ended/", token, format="json").status_code == 201


def test_external_api_item_versions_revoked(version_api, user_specific_sub):
    """An authorized client should release the reservation if the user lost the editor role."""
    client, actions = version_api
    actions.extend(["create", "upload_ended"])
    item, _ = _file(user_specific_sub, "editor")
    url = _url(item)
    response = client.post(url, {"size": 1, "upload_hash": "0" * 64}, format="json")
    assert response.status_code == 201
    token = {"upload_token": response.json()["upload_token"]}
    models.ItemAccess.objects.filter(user=user_specific_sub, item=item).delete()
    assert client.post(f"{url}upload-ended/", token, format="json").status_code == 403
    assert not models.Item.objects.filter(
        creator=item.creator, upload_state="pending", hard_deleted_at__isnull=True
    ).exists()
