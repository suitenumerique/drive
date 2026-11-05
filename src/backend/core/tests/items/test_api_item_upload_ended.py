"""Test related to item upload ended API."""

import hashlib
import logging
import uuid
from io import BytesIO
from unittest import mock

from django.core.files.storage import default_storage

import pytest
from rest_framework.test import APIClient

from core import factories, models
from core.api.viewsets import malware_detection
from core.models import ItemTypeChoices, ItemUploadStateChoices, LinkRoleChoices

pytestmark = pytest.mark.django_db


def test_api_item_upload_ended_anonymous():
    """Anonymous users should not be allowed to end an upload."""
    item = factories.ItemFactory()
    response = APIClient().post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 401


@pytest.mark.parametrize("role", [None, "reader"])
def test_api_item_upload_ended_no_permissions(role):
    """Users without write permissions should not be allowed to end an upload."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    if role:
        item = factories.ItemFactory(users=[(user, role)], link_role=LinkRoleChoices.READER)
    else:
        item = factories.ItemFactory(link_role=LinkRoleChoices.READER)

    response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 403


@pytest.mark.parametrize(
    "item_type", [t[0] for t in ItemTypeChoices.choices if t[0] != ItemTypeChoices.FILE]
)
def test_api_item_upload_ended_on_none_file_item(item_type):
    """Users should not be allowed to end an upload on items that are not files."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    if item_type == ItemTypeChoices.RESTRICTION:
        item = factories.RestrictionFactory()
    else:
        item = factories.ItemFactory(type=item_type)
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")
    assert response.status_code == 400
    assert response.json() == {
        "type": "validation_error",
        "errors": [
            {
                "code": "item_upload_type_unavailable",
                "detail": "This action is only available for items of type FILE.",
                "attr": "item",
            }
        ],
    }


@pytest.mark.parametrize("size", [None, 0, 8])
@pytest.mark.parametrize("state", [ItemUploadStateChoices.ANALYZING, ItemUploadStateChoices.READY])
def test_api_item_upload_ended_on_wrong_upload_state(size, state):
    """
    Users should not be allowed to end an upload on items that are not in the PENDING upload state.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(type=ItemTypeChoices.FILE, size=size)
    item.upload_state = state
    item.save()
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 400
    assert response.json() == {
        "type": "validation_error",
        "errors": [
            {
                "code": "item_upload_state_not_pending",
                "detail": "This action is only available for items in PENDING state.",
                "attr": "item",
            }
        ],
    }


def test_api_item_upload_ended_success_grist_file(django_capture_on_commit_callbacks):
    """Upload a .grist file (SQLite format) should succeed."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(type=ItemTypeChoices.FILE, filename="my_table.grist")
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    # Minimal valid SQLite database header (100 bytes).
    sqlite_header = b"SQLite format 3\x00\x10\x00\x01\x01\x00\x40\x20\x20" + b"\x00" * 76
    default_storage.save(item.file_key, BytesIO(sqlite_header))

    with mock.patch.object(malware_detection, "analyse_file") as mock_analyse_file:
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    mock_analyse_file.assert_called_once_with(item.file_key, item_id=item.id)
    assert response.status_code == 200

    item.refresh_from_db()
    assert item.upload_state == ItemUploadStateChoices.ANALYZING
    assert item.mimetype == "application/vnd.sqlite3"


def test_api_item_upload_ended_success(django_capture_on_commit_callbacks):
    """
    Users should be able to end an upload on items that are files and in the UPLOADING upload state.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(type=ItemTypeChoices.FILE, filename="my_file.txt")
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    default_storage.save(
        item.file_key,
        BytesIO(b"my prose"),
    )

    with (
        mock.patch.object(malware_detection, "analyse_file") as mock_analyse_file,
    ):
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    mock_analyse_file.assert_called_once_with(item.file_key, item_id=item.id)
    assert response.status_code == 200

    item.refresh_from_db()
    assert item.upload_state == ItemUploadStateChoices.ANALYZING
    assert item.mimetype == "text/plain"
    assert item.size == 8

    assert response.json()["mimetype"] == "text/plain"


def test_api_item_upload_ended_posthog_event(posthog_capture_mock):
    """Ending an upload should send an 'item_uploaded' event."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=ItemTypeChoices.FILE, filename="my_file.txt", source=models.ItemSourceChoices.UPLOAD
    )
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    default_storage.save(
        item.file_key,
        BytesIO(b"my prose"),
    )

    response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 200
    posthog_capture_mock.assert_called_once_with(
        "item_uploaded",
        distinct_id=user.email,
        properties={
            "id": item.id,
            "title": item.title,
            "size": 8,
            "mimetype": "text/plain",
            "source": "drive_upload",
            "quota_excluded": False,
        },
    )


def test_api_item_upload_ended_empty_file(django_capture_on_commit_callbacks):
    """Upload an empty file should not raise an error."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(type=ItemTypeChoices.FILE, filename="my_file.txt")
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    default_storage.save(item.file_key, BytesIO(b""))

    with (
        mock.patch.object(malware_detection, "analyse_file") as mock_analyse_file,
    ):
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    mock_analyse_file.assert_called_once_with(item.file_key, item_id=item.id)
    assert response.status_code == 200

    item.refresh_from_db()
    assert item.upload_state == ItemUploadStateChoices.ANALYZING
    assert item.mimetype == "application/x-empty"
    assert item.size == 0

    assert response.json()["mimetype"] == "application/x-empty"


@pytest.mark.parametrize("reason", [None, "user_quota_exceeded"])
@mock.patch("core.api.viewsets.get_entitlements_backend")
def test_api_item_upload_ended_entitlements_backend_returns_falsy(
    mock_get_entitlements_backend, reason
):
    """
    Test that the API returns a 403 when the entitlements backend returns a falsy result.
    It should hard delete the item. When the backend gives a reason, it is exposed as
    the error code so the frontend can show a specific, translatable message.
    """
    # Mock the entitlement backend to return a falsy result
    mock_entitlement_backend = mock.Mock()
    return_value = {"result": False}
    if reason:
        return_value["reason"] = reason
    mock_entitlement_backend.can_upload.return_value = return_value
    mock_get_entitlements_backend.return_value = mock_entitlement_backend

    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(type=ItemTypeChoices.FILE, filename="my_file.txt")
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    default_storage.save(
        item.file_key,
        BytesIO(b"my prose"),
    )

    response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 403
    assert response.json() == {
        "type": "client_error",
        "errors": [
            {
                "code": reason or "permission_denied",
                "detail": "You do not have permission to upload files.",
                "attr": None,
            }
        ],
    }

    assert not models.Item.objects.filter(id=item.id).exists()


@mock.patch("core.api.viewsets.get_entitlements_backend")
def test_api_item_upload_ended_entitlements_backend_returns_falsy_custom_message(
    mock_get_entitlements_backend,
):
    """
    Test that the API returns a 403 when the entitlements backend returns a falsy result
    with a custom message. It should hard delete the item.
    """
    # Mock the entitlement backend to return a falsy result
    mock_entitlement_backend = mock.Mock()
    mock_entitlement_backend.can_upload.return_value = {
        "result": False,
        "message": "Hello World",
    }
    mock_get_entitlements_backend.return_value = mock_entitlement_backend

    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(type=ItemTypeChoices.FILE, filename="my_file.txt")
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    default_storage.save(
        item.file_key,
        BytesIO(b"my prose"),
    )

    response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 403
    assert response.json() == {
        "type": "client_error",
        "errors": [
            {
                "code": "permission_denied",
                "detail": "Hello World",
                "attr": None,
            }
        ],
    }

    assert not models.Item.objects.filter(id=item.id).exists()


def test_api_item_upload_ended_mimetype_not_allowed(settings, caplog):
    """
    Test that the API returns a 400 when the mimetype is not allowed.
    Item should be deleted and the file should be deleted from the storage.
    """
    settings.RESTRICT_UPLOAD_FILE_TYPE = "allowlist"
    settings.FILE_MIMETYPE_ALLOWED = ["application/pdf"]
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(type=ItemTypeChoices.FILE, filename="my_file.txt")
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    default_storage.save(
        item.file_key,
        BytesIO(b"my prose"),
    )

    with caplog.at_level(logging.INFO):
        response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 400
    assert "upload_ended: mimetype not allowed text/plain for filename my_file.txt" in caplog.text

    assert not models.Item.objects.filter(id=item.id).exists()
    assert not default_storage.exists(item.file_key)


def test_api_item_upload_ended_mimetype_not_allowed_posthog_event(settings, posthog_capture_mock):
    """Refusing a file type should send an 'item_upload_rejected' event."""
    settings.RESTRICT_UPLOAD_FILE_TYPE = "allowlist"
    settings.FILE_MIMETYPE_ALLOWED = ["application/pdf"]
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=ItemTypeChoices.FILE, filename="my_file.txt", source=models.ItemSourceChoices.UPLOAD
    )
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    default_storage.save(
        item.file_key,
        BytesIO(b"my prose"),
    )

    response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 400
    posthog_capture_mock.assert_called_once_with(
        "item_upload_rejected",
        distinct_id=user.email,
        properties={
            "item_id": item.id,
            "reason": "file_type_not_allowed",
            "source": "drive_upload",
            "mimetype": "text/plain",
            "size": 8,
        },
    )


@pytest.mark.parametrize("reason", [None, "user_quota_exceeded"])
@mock.patch("core.api.viewsets.get_entitlements_backend")
def test_api_item_upload_ended_entitlements_backend_returns_falsy_posthog_event(
    mock_get_entitlements_backend, reason, posthog_capture_mock
):
    """Refusing an upload on entitlements should send an 'item_upload_rejected' event."""
    return_value = {"result": False}
    if reason:
        return_value["reason"] = reason
    mock_get_entitlements_backend.return_value.can_upload.return_value = return_value

    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=ItemTypeChoices.FILE, filename="my_file.txt", source=models.ItemSourceChoices.UPLOAD
    )
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 403
    posthog_capture_mock.assert_called_once_with(
        "item_upload_rejected",
        distinct_id=user.email,
        properties={
            "item_id": item.id,
            "reason": reason or "permission_denied",
            "source": "drive_upload",
            "mimetype": None,
            "size": None,
        },
    )


def test_api_item_upload_ended_mimetype_not_allowed_not_checking_mimetype(
    settings, django_capture_on_commit_callbacks
):
    """
    Test that the API returns a 200 when the mimetype is not allowed but not checking the mimetype.
    """
    settings.RESTRICT_UPLOAD_FILE_TYPE = "off"
    settings.FILE_MIMETYPE_ALLOWED = ["application/pdf"]
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(type=ItemTypeChoices.FILE, filename="my_file.txt")
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    default_storage.save(
        item.file_key,
        BytesIO(b"my prose"),
    )

    with mock.patch.object(malware_detection, "analyse_file") as mock_analyse_file:
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    mock_analyse_file.assert_called_once_with(item.file_key, item_id=item.id)
    assert response.status_code == 200

    item.refresh_from_db()
    assert item.upload_state == ItemUploadStateChoices.ANALYZING
    assert item.mimetype == "text/plain"
    assert item.size == 8

    assert response.json()["mimetype"] == "text/plain"


def test_api_item_upload_ended_mimetype_denied(settings, caplog):
    """
    Test that the API returns a 400 when the mimetype is denied in denylist mode.
    Item should be deleted and the file should be deleted from the storage.
    """
    settings.RESTRICT_UPLOAD_FILE_TYPE = "denylist"
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(type=ItemTypeChoices.FILE, filename="my_file.pdf")
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    default_storage.save(
        item.file_key,
        BytesIO(b"<!DOCTYPE html><html><body><script>alert(1)</script></body></html>"),
    )

    with caplog.at_level(logging.INFO):
        response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 400
    assert "upload_ended: mimetype not allowed text/html for filename my_file.pdf" in caplog.text

    assert not models.Item.objects.filter(id=item.id).exists()
    assert not default_storage.exists(item.file_key)


def test_api_item_upload_ended_mimetype_not_denied(settings, django_capture_on_commit_callbacks):
    """
    Test that the API returns a 200 when the mimetype is not denied in denylist mode,
    even if it is missing from the allowlist.
    """
    settings.RESTRICT_UPLOAD_FILE_TYPE = "denylist"
    settings.FILE_MIMETYPE_ALLOWED = ["application/pdf"]
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(type=ItemTypeChoices.FILE, filename="my_file.txt")
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    default_storage.save(item.file_key, BytesIO(b"my prose"))

    with mock.patch.object(malware_detection, "analyse_file"):
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 200
    assert response.json()["mimetype"] == "text/plain"


def test_api_upload_ended_mismatch_mimetype_with_object_storage(caplog):
    """
    Object on storage should have the same mimetype than the one saved in the
    Item object.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=ItemTypeChoices.FILE,
        filename="my_file.pdf",
        title="my_file.pdf",
        users=[(user, "owner")],
    )

    s3_client = default_storage.connection.meta.client

    s3_client.put_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
        ContentType="text/html",
        Body=BytesIO(
            b'<meta http-equiv="refresh" content="0; url=https://fichiers.numerique.gouv.fr">'
        ),
        Metadata={
            "foo": "bar",
        },
    )

    head_object = s3_client.head_object(Bucket=default_storage.bucket_name, Key=item.file_key)

    assert head_object["ContentType"] == "text/html"
    with caplog.at_level(logging.INFO, logger="core.api.viewsets"):
        response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")
    assert (
        "upload_ended: content type mismatch between object storage and item, "
        "updating from text/html to application/pdf" in caplog.text
    )
    assert response.status_code == 200

    item.refresh_from_db()

    assert item.mimetype == "application/pdf"

    head_object = s3_client.head_object(Bucket=default_storage.bucket_name, Key=item.file_key)
    assert head_object["ContentType"] == "application/pdf"
    assert head_object["Metadata"] == {"foo": "bar"}


def test_api_upload_ended_file_size_exceeded(settings, caplog):
    """
    Test when the file size exceed the allowed max upload file size
    should return a 400 and delete the file.
    """

    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = 0

    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(type=ItemTypeChoices.FILE, filename="my_file.txt")
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    default_storage.save(
        item.file_key,
        BytesIO(b"my prose"),
    )

    with caplog.at_level(logging.INFO, logger="core.api.viewsets"):
        response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")
    assert (
        f"upload_ended: file size (8) for file {item.file_key} higher than the allowed max size"
        in caplog.text
    )
    assert response.status_code == 400


def test_api_upload_ended_file_size_exceeded_posthog_event(settings, posthog_capture_mock):
    """Refusing a file too big should send an 'item_upload_rejected' event."""
    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = 0

    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=ItemTypeChoices.FILE, filename="my_file.txt", source=models.ItemSourceChoices.UPLOAD
    )
    factories.UserItemAccessFactory(item=item, user=user, role="owner")

    default_storage.save(
        item.file_key,
        BytesIO(b"my prose"),
    )

    response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 400
    posthog_capture_mock.assert_called_once_with(
        "item_upload_rejected",
        distinct_id=user.email,
        properties={
            "item_id": item.id,
            "reason": "file_size_exceeded",
            "source": "drive_upload",
            "mimetype": None,
            "size": 8,
        },
    )


def test_api_item_upload_ended_content_addressed(django_capture_on_commit_callbacks):
    """An upload with an announced hash is verified, copied under blobs/<hash> and
    attached to a blob."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    content = b"my prose"
    announced_hash = hashlib.sha256(content).hexdigest()
    item = factories.ItemFactory(
        type=ItemTypeChoices.FILE,
        filename="my_file.txt",
        size=len(content),
        upload_hash=announced_hash,
        upload_tmp_key=f"tmp/{uuid.uuid4()!s}",
    )
    factories.UserItemAccessFactory(item=item, user=user, role="owner")
    default_storage.save(item.upload_tmp_key, BytesIO(content))

    with mock.patch.object(malware_detection, "analyse_file") as mock_analyse_file:
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 200
    item.refresh_from_db()
    assert item.blob is not None
    assert item.blob.hash == announced_hash
    assert item.blob.size == len(content)
    assert item.upload_state == ItemUploadStateChoices.ANALYZING
    assert item.mimetype == "text/plain"
    assert item.size == len(content)
    assert default_storage.exists(f"blobs/{announced_hash}")
    assert not default_storage.exists(item.upload_tmp_key)
    mock_analyse_file.assert_called_once_with(f"blobs/{announced_hash}", item_id=item.id)


def test_api_item_upload_ended_content_addressed_hash_mismatch():
    """A temporary object whose hash does not match the announced one is rejected."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    content = b"my prose"
    wrong_hash = hashlib.sha256(b"other content").hexdigest()
    item = factories.ItemFactory(
        type=ItemTypeChoices.FILE,
        filename="my_file.txt",
        size=len(content),
        upload_hash=wrong_hash,
        upload_tmp_key=f"tmp/{uuid.uuid4()!s}",
    )
    factories.UserItemAccessFactory(item=item, user=user, role="owner")
    default_storage.save(item.upload_tmp_key, BytesIO(content))

    response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "file_hash_mismatch"
    assert not models.Item.objects.filter(id=item.id).exists()
    assert not models.Blob.objects.filter(hash=wrong_hash).exists()


def test_api_item_upload_ended_content_addressed_existing_ready_blob(
    django_capture_on_commit_callbacks,
):
    """When a ready blob already exists for the hash, the item attaches to it and goes
    READY directly, without a new antivirus analysis."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    content = b"my prose"
    announced_hash = hashlib.sha256(content).hexdigest()
    factories.BlobFactory(
        hash=announced_hash,
        size=len(content),
        upload_state=ItemUploadStateChoices.READY,
    )
    default_storage.save(f"blobs/{announced_hash}", BytesIO(content))

    item = factories.ItemFactory(
        type=ItemTypeChoices.FILE,
        filename="my_file.txt",
        size=len(content),
        upload_hash=announced_hash,
        upload_tmp_key=f"tmp/{uuid.uuid4()!s}",
    )
    factories.UserItemAccessFactory(item=item, user=user, role="owner")
    default_storage.save(item.upload_tmp_key, BytesIO(content))

    with mock.patch.object(malware_detection, "analyse_file") as mock_analyse_file:
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 200
    item.refresh_from_db()
    assert item.upload_state == ItemUploadStateChoices.READY
    assert item.blob is not None
    assert item.blob.hash == announced_hash
    assert not default_storage.exists(item.upload_tmp_key)
    mock_analyse_file.assert_not_called()
