"""Tests for uploads of new versions through the internal API."""

import base64
import hashlib
import secrets
from unittest import mock
from urllib.parse import parse_qs, unquote, urlparse

from django.core.files.storage import default_storage

import pytest
import requests
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from core import factories, models
from core.entitlements import get_entitlements_backend
from core.services import blobs, version_uploads
from core.storage import get_storage_compute_backend
from core.tests.items.version_helpers import file_with_versions as _file_with_versions
from core.tests.items.version_helpers import logged_in_client as _client
from wopi.services.lock import LockService

pytestmark = pytest.mark.django_db


@pytest.fixture(name="version_upload")
def fixture_version_upload(settings):
    """Prepare a new upload by an editor on a shared file."""
    settings.BLOB_STORAGE_ENABLED = True
    editor = factories.UserFactory()
    item, _, _ = _file_with_versions(
        users=[(editor, "editor")], link_reach="authenticated", link_role="reader"
    )
    return item, editor, secrets.token_hex(16).encode()


def _request_upload(client, item, content):
    """Ask to reserve the bytes of a version on the target file."""
    return client.post(
        f"/api/v1.0/items/{item.pk}/versions/",
        {"size": len(content), "upload_hash": hashlib.sha256(content).hexdigest()},
        format="json",
    )


def _reserve(client, item, content):
    """Get the policy and token for an accepted upload."""
    response = _request_upload(client, item, content)
    assert response.status_code == 201
    return response.json()


def _put(reservation, content):
    """Write to the exact key that the policy authorizes."""
    url = urlparse(reservation["policy"])
    headers = parse_qs(url.query)["X-Amz-SignedHeaders"][0].split(";")
    assert {"content-length", "x-amz-checksum-sha256"} <= set(headers)
    key = unquote(url.path).removeprefix(f"/{default_storage.bucket_name}/")
    assert key.startswith("blob-uploads/")
    default_storage.connection.meta.client.put_object(
        Bucket=default_storage.bucket_name, Key=key, Body=content
    )
    return key


def _finish(client, item, reservation):
    """Confirm a version after the direct upload to storage."""
    return client.post(
        f"/api/v1.0/items/{item.pk}/versions/upload-ended/",
        {"upload_token": reservation["upload_token"]},
        format="json",
    )


def test_api_item_versions_upload(version_upload, django_capture_on_commit_callbacks, settings):
    """A new version should preserve the link, accesses and previous contents."""
    item, editor, content = version_upload
    client = _client(editor)
    # The test client runs on the storage network, outside the browser.
    settings.AWS_S3_DOMAIN_REPLACE = None
    original = item.blob_id
    versions = list(item.versions.values_list("pk", flat=True))
    owner = item.creator
    usage = get_storage_compute_backend().compute_storage_used
    before = usage([owner])
    reservation = _reserve(client, item, content)
    assert usage([owner]) == before + len(content)
    assert usage([editor]) == 0
    pending = models.Item.objects.get(creator=owner, upload_state="pending")
    key = pending.file_key
    assert key == f"blob-uploads/{pending.pk}"
    headers = {"x-amz-checksum-sha256": base64.b64encode(hashlib.sha256(content).digest()).decode()}
    if settings.AWS_S3_UPLOAD_ACL and settings.AWS_S3_UPLOAD_ACL != "default":
        headers["x-amz-acl"] = settings.AWS_S3_UPLOAD_ACL
    upload = requests.put(reservation["policy"], data=content, headers=headers, timeout=10)
    upload.raise_for_status()
    item.refresh_from_db()
    assert item.blob_id == original
    assert item.versions.count() == 2

    with (
        mock.patch.object(blobs.malware_detection, "analyse_file") as scan,
        django_capture_on_commit_callbacks(execute=True),
    ):
        response = _finish(client, item, reservation)
    assert response.status_code == 201
    item.refresh_from_db()
    latest = item.versions.first()
    assert response.json()["id"] == str(latest.pk)
    assert response.json()["is_current"] is True
    assert latest.author == editor
    assert latest.filename == item.filename == "report.txt"
    assert latest.mimetype == item.mimetype == "text/plain"
    assert latest.blob_id == item.blob_id
    assert latest.blob.hash == hashlib.sha256(content).hexdigest()
    assert item.size == len(content)
    assert item.creator == owner
    assert item.link_reach == "authenticated"
    assert item.link_role == "reader"
    assert item.get_role(editor) == "editor"
    assert list(item.versions.values_list("pk", flat=True)) == [latest.pk, *versions]
    assert item.upload_state == models.ItemUploadStateChoices.ANALYZING
    scan.assert_called_once_with(item.file_key, analysis_id=str(latest.blob.analysis_id))
    assert usage([owner]) == before + len(content)
    assert not default_storage.exists(key)
    assert _finish(client, item, reservation).status_code == 400
    assert item.versions.count() == 3


@pytest.mark.parametrize("role", [None, "reader"])
def test_api_item_versions_upload_denied(role, settings):
    """A link or a reader role should not allow uploads to a shared file."""
    settings.BLOB_STORAGE_ENABLED = True
    user = factories.UserFactory()
    item, _, _ = _file_with_versions(
        users=[(user, role)] if role else [], link_reach="authenticated", link_role="editor"
    )
    path = f"/api/v1.0/items/{item.pk}/versions/"
    for suffix in ("", "upload-ended/"):
        assert APIClient().post(path + suffix, {}).status_code == 401
        assert _client(user).post(path + suffix, {}).status_code == 403
    assert models.Item.objects.count() == 1


def test_api_item_versions_upload_disabled_or_legacy(version_upload, settings):
    """A disabled feature or an item without a blob should reject a version upload."""
    item, editor, _ = version_upload
    client = _client(editor)
    for kind in ["file", "folder"]:
        legacy = factories.ItemFactory(type=kind, users=[(editor, "owner")])
        assert client.post(f"/api/v1.0/items/{legacy.pk}/versions/", {}).status_code == 403
    settings.BLOB_STORAGE_ENABLED = False
    assert client.post(f"/api/v1.0/items/{item.pk}/versions/", {}).status_code == 403


@pytest.mark.parametrize("content_type", ["application/json", "text/plain"])
def test_api_item_versions_upload_denied_invalid_body(version_upload, content_type):
    """A malformed or unsupported body should not mask the denial of access."""
    item, editor, content = version_upload
    client = _client(editor)
    reservation = _reserve(client, item, content)
    _put(reservation, content)
    response = _client(factories.UserFactory()).post(
        f"/api/v1.0/items/{item.pk}/versions/upload-ended/", b"{", content_type=content_type
    )
    assert response.status_code == 403
    assert _finish(client, item, reservation).status_code == 201


@pytest.mark.parametrize("scope", ["item_create_burst", "item_create_sustained"])
def test_api_item_versions_upload_throttling(version_upload, settings, monkeypatch, scope):
    """Item creation limits should apply to reservations but allow confirmation."""
    monkeypatch.setitem(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], scope, "2/minute")
    item, editor, content = version_upload
    client = _client(editor)
    reservation = _reserve(client, item, content)
    folder = {"title": "folder", "type": "folder"}
    assert client.post("/api/v1.0/items/", folder, format="json").status_code == 201

    response = _request_upload(client, item, b"")
    assert response.status_code == 429
    assert response.json()["errors"][0]["code"] == "throttled"
    assert int(response["Retry-After"]) > 0
    assert client.post("/api/v1.0/items/", folder, format="json").status_code == 429
    assert models.Item.objects.filter(creator=item.creator, upload_state="pending").count() == 1
    assert client.get(f"/api/v1.0/items/{item.pk}/versions/").status_code == 200
    _put(reservation, content)
    assert _finish(client, item, reservation).status_code == 201


def _cancel(client, item, reservation):
    """Cancel the editor's reservation for this file."""
    return client.post(
        f"/api/v1.0/items/{item.pk}/versions/cancel-upload/",
        {"upload_token": reservation["upload_token"]},
        format="json",
    )


def test_api_item_versions_cancel_upload(version_upload):
    """Only the account with the matching token can release the creator's quota."""
    item, editor, content = version_upload
    client = _client(editor)
    other, _, _ = _file_with_versions(users=[(editor, "editor")])
    usage = get_storage_compute_backend().compute_storage_used
    before = usage([item.creator])
    reservation = _reserve(client, item, content)
    url = f"/api/v1.0/items/{item.pk}/versions/cancel-upload/"
    assert _cancel(APIClient(), item, reservation).status_code == 401
    assert client.post(url, {}, format="json").status_code == 400
    assert _cancel(_client(item.creator), item, reservation).status_code == 204
    assert _cancel(client, other, reservation).status_code == 204
    assert _cancel(client, item, {"upload_token": "invalid"}).status_code == 204
    assert usage([item.creator]) == before + len(content)

    models.ItemAccess.objects.filter(user=editor, item=item).delete()
    assert _cancel(client, item, reservation).status_code == 204
    assert usage([item.creator]) == before
    assert _cancel(client, item, reservation).status_code == 204
    assert item.versions.count() == 2


def test_api_item_versions_cancel_upload_compact_uuid(version_upload):
    """The same UUID with or without hyphens should identify the same reservation."""
    item, editor, content = version_upload
    client = _client(editor)
    usage = get_storage_compute_backend().compute_storage_used
    before = usage([item.creator])
    reservation = _reserve(client, item, content)
    token = {"upload_token": reservation["upload_token"]}
    invalid = "/api/v1.0/items/invalid/versions/cancel-upload/"
    assert client.post(invalid, token, format="json").status_code == 204
    assert usage([item.creator]) == before + len(content)
    compact = f"/api/v1.0/items/{item.pk.hex}/versions/cancel-upload/"
    assert client.post(compact, token, format="json").status_code == 204
    assert usage([item.creator]) == before


def test_api_item_versions_cancel_upload_before_confirmation(version_upload):
    """Cancellation after the PUT should prevent a late confirmation."""
    item, editor, content = version_upload
    client = _client(editor)
    reservation = _reserve(client, item, content)
    _put(reservation, content)
    assert _cancel(client, item, reservation).status_code == 204
    assert _finish(client, item, reservation).status_code == 400
    assert item.versions.count() == 2


def test_api_item_versions_cancel_upload_after_confirmation(version_upload):
    """A late cancellation should preserve the new version and its quota."""
    item, editor, content = version_upload
    client = _client(editor)
    reservation = _reserve(client, item, content)
    _put(reservation, content)
    assert _finish(client, item, reservation).status_code == 201
    usage = get_storage_compute_backend().compute_storage_used
    after = usage([item.creator])
    assert _cancel(client, item, reservation).status_code == 204
    item.refresh_from_db()
    assert usage([item.creator]) == after
    assert item.versions.count() == 3
    assert item.blob.hash == hashlib.sha256(content).hexdigest()


def test_api_item_versions_upload_scope(version_upload):
    """Only the initiating editor can finish the upload on the chosen file."""
    item, editor, content = version_upload
    client = _client(editor)
    other = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=other, role="owner")
    another, _, _ = _file_with_versions(users=[(editor, "owner")])
    reservation = _reserve(client, item, content)
    _put(reservation, content)
    assert _finish(client, another, reservation).status_code == 400
    assert _finish(_client(other), item, reservation).status_code == 400
    assert _finish(_client(factories.UserFactory()), item, reservation).status_code == 403
    assert _finish(client, item, reservation).status_code == 201
    assert another.versions.count() == 2


@pytest.mark.parametrize("under_lock", [False, True])
def test_api_item_versions_upload_revoked(version_upload, under_lock):
    """A refusal before or after the API permission check should release the creator's quota."""
    item, editor, content = version_upload
    client = _client(editor)
    usage = get_storage_compute_backend().compute_storage_used
    before = usage([item.creator])
    reservation = _reserve(client, item, content)
    _put(reservation, content)
    assert usage([item.creator]) == before + len(content)
    models.ItemAccess.objects.filter(user=editor, item=item).delete()
    if under_lock:
        # The API granted access before the editor lost the role.
        with pytest.raises(PermissionDenied):
            version_uploads.confirm(item, editor, reservation["upload_token"])
    else:
        assert _finish(client, item, reservation).status_code == 403
    assert usage([item.creator]) == before
    assert item.versions.count() == 2


def test_api_item_versions_upload_conflict(version_upload):
    """A new save between reservation and confirmation should win."""
    item, editor, content = version_upload
    client = _client(editor)
    reservation = _reserve(client, item, content)
    _put(reservation, content)
    blobs.restore_version(item, item.versions.last(), editor)
    saved = item.blob_id
    usage = get_storage_compute_backend().compute_storage_used
    before = usage([item.creator])
    assert _finish(client, item, reservation).status_code == 409
    assert usage([item.creator]) == before - len(content)
    item.refresh_from_db()
    assert item.blob_id == saved
    assert item.versions.count() == 3


def test_api_item_versions_upload_locked(version_upload):
    """Opening the file for editing should also block confirmation."""
    item, editor, content = version_upload
    client = _client(editor)
    reservation = _reserve(client, item, content)
    _put(reservation, content)
    LockService(item).lock("editor-lock")
    response = _request_upload(client, item, content)
    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "item_locked"
    response = _finish(client, item, reservation)
    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "item_locked"
    assert item.versions.count() == 2


def test_api_item_versions_upload_extension(version_upload, settings):
    """A denied extension should block both reservation and confirmation."""
    item, editor, content = version_upload
    client = _client(editor)
    reservation = _reserve(client, item, content)
    _put(reservation, content)
    settings.RESTRICT_UPLOAD_FILE_TYPE = "denylist"
    settings.FILE_EXTENSIONS_DENIED = [".txt"]
    for response in (_request_upload(client, item, content), _finish(client, item, reservation)):
        assert response.status_code == 400
        assert response.json()["errors"][0]["code"] == "file_type_not_allowed"
    assert item.versions.count() == 2
    assert models.Item.objects.filter(hard_deleted_at__isnull=True).count() == 1


def test_api_item_versions_upload_unchanged(version_upload):
    """Uploading the current bytes should consume the token without changing the file."""
    item, editor, content = version_upload
    client = _client(editor)
    models.Blob.objects.filter(pk=item.blob_id).update(
        hash=hashlib.sha256(content).hexdigest(), size=len(content), upload_state="ready"
    )
    item.refresh_from_db()
    current = item.versions.first()
    timestamp = item.updated_at
    usage = get_storage_compute_backend().compute_storage_used
    before = usage([item.creator])
    reservation = _reserve(client, item, content)
    _put(reservation, content)
    response = _finish(client, item, reservation)
    assert response.status_code == 200
    assert response.json()["id"] == str(current.pk)
    assert response.json()["is_current"] is True
    assert item.versions.count() == 2
    item.refresh_from_db()
    assert item.updated_at == timestamp
    assert usage([item.creator]) == before
    assert _finish(client, item, reservation).status_code == 400


@pytest.mark.parametrize("failure", ["size", "hash", "mime", "suspicious"])
def test_api_item_versions_upload_rejected(version_upload, failure):
    """A refused upload should leave the target intact and release its reservation."""
    item, editor, content = version_upload
    client = _client(editor)
    original = item.blob_id
    reservation = _reserve(client, item, content)
    if failure == "size":
        content += b"!"
    elif failure == "hash":
        content = b"x" * len(content)
    elif failure == "suspicious":
        factories.BlobFactory(
            hash=hashlib.sha256(content).hexdigest(), size=len(content), upload_state="suspicious"
        )
    _put(reservation, content)
    with mock.patch("core.api.utils.is_mimetype_allowed", return_value=failure != "mime"):
        assert _finish(client, item, reservation).status_code == 400
    item.refresh_from_db()
    assert item.blob_id == original
    assert item.versions.count() == 2
    assert item.upload_state == "ready"
    assert models.Item.objects.filter(hard_deleted_at__isnull=True).count() == 1


@pytest.mark.parametrize(
    ("reason", "message"),
    [
        ("user_quota_exceeded", "The file creator has reached their storage limit."),
        ("user_override_quota_exceeded", "The file creator has reached their storage limit."),
        (
            "organization_quota_exceeded",
            "The file creator's organization has reached its storage limit.",
        ),
        ("no_organization", "The file creator has no organization."),
        ("not_activated", "Uploads are not enabled for the file creator's organization."),
    ],
)
def test_api_item_versions_upload_entitlements(version_upload, reason, message):
    """An editor should see which restriction applies to the file creator."""
    item, editor, _ = version_upload
    with mock.patch.object(
        get_entitlements_backend(),
        "can_upload",
        return_value={"result": False, "reason": reason, "message": "Your quota is full."},
    ) as check:
        response = _client(editor).post(
            f"/api/v1.0/items/{item.pk}/versions/",
            {"size": 1, "upload_hash": "0" * 64},
            format="json",
        )
    assert response.status_code == 403
    assert response.json()["errors"][0]["code"] == reason
    assert response.json()["errors"][0]["detail"] == message
    check.assert_called_once_with(item.creator)
    assert models.Item.objects.count() == 1


@pytest.mark.parametrize("role", ["owner", "administrator", "editor"])
def test_api_item_versions_upload_known_content(role, settings):
    """An inherited role should allow reuse of a scanned content after a verified PUT."""
    settings.BLOB_STORAGE_ENABLED = True
    user = factories.UserFactory()
    parent = factories.ItemFactory(type="folder", users=[(user, role)])
    item, first, _ = _file_with_versions(parent=parent)
    content = secrets.token_hex(16).encode()
    models.Blob.objects.filter(pk=first.blob_id).update(
        hash=hashlib.sha256(content).hexdigest(), size=len(content)
    )
    client = _client(user)
    assert item.get_abilities(user)["versions_create"]
    before = get_storage_compute_backend().compute_storage_used([item.creator])
    reservation = _reserve(client, item, content)
    assert _finish(client, item, reservation).status_code == 400
    key = _put(reservation, content)
    temporary_id = key.split("/")[1]
    assert client.get(f"/api/v1.0/items/{temporary_id}/").status_code == 403
    response = _finish(client, item, reservation)
    assert response.status_code == 201
    item.refresh_from_db()
    assert item.blob_id == first.blob_id
    assert item.upload_state == "ready"
    assert item.versions.first().restored_from_id is None
    assert get_storage_compute_backend().compute_storage_used([item.creator]) == before


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"size": -1, "upload_hash": "0" * 64},
        {"size": 101, "upload_hash": "0" * 64},
        {"size": 1, "upload_hash": "invalid"},
        {"size": 1},
    ],
)
def test_api_item_versions_upload_validation(version_upload, settings, data):
    """The API should validate the size and hash before reserving any space."""
    item, editor, _ = version_upload
    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = 100
    response = _client(editor).post(f"/api/v1.0/items/{item.pk}/versions/", data, format="json")
    assert response.status_code == 400
    assert models.Item.objects.count() == 1


def test_api_item_versions_upload_deleted(version_upload):
    """Trashing a file should revoke permission to confirm its pending upload."""
    item, editor, content = version_upload
    client = _client(editor)
    reservation = _reserve(client, item, content)
    _put(reservation, content)
    item.soft_delete()
    assert _finish(client, item, reservation).status_code == 403
    assert item.versions.count() == 2
