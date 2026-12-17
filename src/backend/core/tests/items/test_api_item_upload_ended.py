"""Test related to item upload ended API."""

import base64
import hashlib
import logging
import secrets
from io import BytesIO
from unittest import mock

from django.core.files.storage import default_storage

import pytest
from lasuite.malware_detection import malware_detection
from rest_framework.test import APIClient

from core import factories, models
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

    mock_analyse_file.assert_called_once_with(
        item.file_key, item_id=item.pk, analysis_id=str(item.analysis.pk)
    )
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

    mock_analyse_file.assert_called_once_with(
        item.file_key, item_id=item.pk, analysis_id=str(item.analysis.pk)
    )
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

    mock_analyse_file.assert_called_once_with(
        item.file_key, item_id=item.pk, analysis_id=str(item.analysis.pk)
    )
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

    mock_analyse_file.assert_called_once_with(
        item.file_key, item_id=item.pk, analysis_id=str(item.analysis.pk)
    )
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


def _upload_with_hash(user, content, upload_hash=None, checksum=True):
    """Create a file with a hash and put its content in the storage, as a client does."""
    digest = hashlib.sha256(content).digest()
    item = factories.ItemFactory(
        type=ItemTypeChoices.FILE,
        filename="my_file.txt",
        size=len(content),
        upload_hash=upload_hash or digest.hex(),
        source=models.ItemSourceChoices.UPLOAD,
    )
    factories.UserItemAccessFactory(item=item, user=user, role="owner")
    default_storage.connection.meta.client.put_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
        Body=content,
        **({"ChecksumSHA256": base64.b64encode(digest).decode()} if checksum else {}),
    )
    return item


def _unique_content():
    """Return a text that no other test uses: the workers share the storage."""
    return secrets.token_hex(16).encode()


@pytest.mark.parametrize("checksum", [True, False])
def test_api_item_upload_ended_with_hash(checksum, django_capture_on_commit_callbacks):
    """A file uploaded with its hash should move to a new blob, with or without a checksum
    from the storage."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    content = _unique_content()
    item = _upload_with_hash(user, content, checksum=checksum)
    upload_key = item.file_key

    with mock.patch.object(malware_detection, "analyse_file") as mock_analyse_file:
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 200
    item.refresh_from_db()
    assert item.blob.hash == hashlib.sha256(content).hexdigest()
    assert item.blob.size == len(content)
    assert item.blob.upload_state == ItemUploadStateChoices.ANALYZING
    assert item.upload_state == ItemUploadStateChoices.ANALYZING
    assert item.mimetype == "text/plain"
    assert item.size == len(content)
    # The result of the analysis belongs to the blob, not to the item.
    mock_analyse_file.assert_called_once_with(
        item.blob.file_key, analysis_id=str(item.blob.analysis_id)
    )

    with default_storage.open(item.blob.file_key, "rb") as file:
        assert file.read() == content
    assert not default_storage.exists(upload_key)
    # The uploaded content is the first version of the file.
    (version,) = item.versions.all()
    assert (version.rank, version.blob, version.author) == (0, item.blob, item.creator)
    assert (version.filename, version.mimetype) == (item.filename, "text/plain")


def test_api_item_upload_ended_scan_dispatch_failure(django_capture_on_commit_callbacks):
    """A failed scan request must not stop cleanup of the committed upload."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    item = _upload_with_hash(user, _unique_content())
    upload_key = item.file_key

    with (
        mock.patch.object(malware_detection, "analyse_file", side_effect=OSError("offline")),
        django_capture_on_commit_callbacks(execute=True),
    ):
        response = client.post(f"/api/v1.0/items/{item.pk}/upload-ended/")

    assert response.status_code == 200
    item.refresh_from_db()
    assert item.blob.analysis_id is not None
    assert item.blob.analysis_attempts == 1
    assert not default_storage.exists(upload_key)
    assert default_storage.exists(item.blob.file_key)


def test_api_item_upload_ended_with_hash_reads_the_checksum_of_the_storage():
    """The checksum of the storage should make a second read of the object unnecessary."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    item = _upload_with_hash(user, _unique_content())

    with mock.patch("core.services.blobs.hashlib.file_digest") as mock_file_digest:
        response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 200
    mock_file_digest.assert_not_called()


@pytest.mark.parametrize(
    "state",
    [
        ItemUploadStateChoices.READY,
        ItemUploadStateChoices.SUSPICIOUS,
        ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE,
    ],
)
def test_api_item_upload_ended_with_hash_known_blob(state, django_capture_on_commit_callbacks):
    """A file with the content of a known blob should take the blob and its analysis result."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    content = _unique_content()
    blob = factories.BlobFactory(
        hash=hashlib.sha256(content).hexdigest(),
        size=len(content),
        upload_state=state,
        malware_detection_info={"error": "diagnostic"},
    )
    default_storage.save(blob.file_key, BytesIO(content))
    item = _upload_with_hash(user, content)
    upload_key = item.file_key

    with mock.patch.object(malware_detection, "analyse_file") as mock_analyse_file:
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 200
    assert response.json()["upload_state"] == state
    item.refresh_from_db()
    assert item.blob == blob
    assert item.upload_state == state
    assert item.malware_detection_info == {"error": "diagnostic"}
    mock_analyse_file.assert_not_called()
    assert not default_storage.exists(upload_key)


@pytest.mark.parametrize("checksum", [True, False])
def test_api_item_upload_ended_with_hash_mismatch(checksum, posthog_capture_mock):
    """A content that does not have the announced hash should be refused and deleted."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    content = _unique_content()
    announced_hash = hashlib.sha256(_unique_content()).hexdigest()
    item = _upload_with_hash(user, content, upload_hash=announced_hash, checksum=checksum)

    response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "file_hash_mismatch"
    assert not models.Item.objects.filter(id=item.id).exists()
    assert not default_storage.exists(item.file_key)
    assert not models.Blob.objects.filter(hash=announced_hash).exists()
    assert not default_storage.exists(f"blobs/{announced_hash}")
    posthog_capture_mock.assert_called_once_with(
        "item_upload_rejected",
        distinct_id=user.email,
        properties={
            "item_id": item.id,
            "reason": "file_hash_mismatch",
            "source": "drive_upload",
            "mimetype": "text/plain",
            "size": len(content),
        },
    )


def test_api_item_upload_ended_with_hash_object_changed_after_the_head():
    """A content that changes between its check and its copy should be refused."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    content = _unique_content()
    item = _upload_with_hash(user, content)
    s3_client = default_storage.connection.meta.client
    head_object = s3_client.head_object

    def head_then_rewrite(**kwargs):
        """Return the head of the object, then replace its content."""
        head = head_object(**kwargs)
        s3_client.put_object(Bucket=kwargs["Bucket"], Key=kwargs["Key"], Body=b"other content")
        return head

    with mock.patch.object(s3_client, "head_object", side_effect=head_then_rewrite):
        response = client.post(f"/api/v1.0/items/{item.id!s}/upload-ended/")

    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "file_hash_mismatch"
    assert not models.Item.objects.filter(id=item.id).exists()
    assert not default_storage.exists(f"blobs/{hashlib.sha256(content).hexdigest()}")
