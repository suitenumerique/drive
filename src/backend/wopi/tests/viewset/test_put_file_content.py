"""Test the PUT file content viewset."""

import hashlib
import logging
import secrets
from io import BytesIO
from unittest import mock

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

import pytest
from botocore.exceptions import ClientError
from lasuite.malware_detection import malware_detection
from rest_framework.test import APIClient

from core import factories, models
from core.services import blobs
from wopi.services.access import AccessUserItemService
from wopi.services.lock import LockService
from wopi.viewsets import WopiViewSet

pytestmark = pytest.mark.django_db


def test_put_file_content_connected_user_with_access(django_capture_on_commit_callbacks):
    """User having access to the item can put file content."""
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
    )
    item = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.RESTRICTED,
        link_role=models.LinkRoleChoices.EDITOR,
        size=0,
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    lock_service = LockService(item)
    lock_service.lock("1234567890")

    client = APIClient()
    assert item.size == 0
    updated_at = item.updated_at
    with (
        mock.patch.object(malware_detection, "analyse_file") as mock_analyse_file,
        django_capture_on_commit_callbacks(execute=True),
    ):
        response = client.post(
            f"/api/v1.0/wopi/files/{item.id}/contents/",
            data=b"new content",
            content_type="text/plain",
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
            headers={
                "X-WOPI-Override": "PUT",
                "X-WOPI-Lock": "1234567890",
            },
        )

    mock_analyse_file.assert_called_once_with(
        item.file_key, item_id=item.pk, analysis_id=str(item.analysis.pk)
    )
    assert response.status_code == 200
    assert "X-WOPI-ItemVersion" in response.headers

    # Verify the content was actually updated
    s3_client = default_storage.connection.meta.client
    file = s3_client.get_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
    )
    assert file["Body"].read() == b"new content"
    assert response.headers.get("X-WOPI-ItemVersion") == file["ETag"].strip('"')
    item.refresh_from_db()
    assert item.size == 11  # the size should have been updated
    assert item.upload_state == models.ItemUploadStateChoices.READY
    assert item.updated_at > updated_at


def test_put_file_content_connected_user_with_access_delete_item_during_edition():
    """User should not be able to put file content if the item is deleted during the edition."""
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
    )
    item = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.RESTRICTED,
        link_role=models.LinkRoleChoices.EDITOR,
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    lock_service = LockService(item)
    lock_service.lock("1234567890")

    client = APIClient()
    response = client.post(
        f"/api/v1.0/wopi/files/{item.id}/contents/",
        data=b"new content",
        content_type="text/plain",
        HTTP_AUTHORIZATION=f"Bearer {access_token}",
        headers={
            "X-WOPI-Override": "PUT",
            "X-WOPI-Lock": "1234567890",
        },
    )
    assert response.status_code == 200
    assert "X-WOPI-ItemVersion" in response.headers

    # Verify the content was actually updated
    s3_client = default_storage.connection.meta.client
    file = s3_client.get_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
    )
    assert file["Body"].read() == b"new content"
    assert response.headers.get("X-WOPI-ItemVersion") == file["ETag"].strip('"')

    item.soft_delete()

    client = APIClient()
    response = client.post(
        f"/api/v1.0/wopi/files/{item.id}/contents/",
        data=b"rejected content",
        content_type="text/plain",
        HTTP_AUTHORIZATION=f"Bearer {access_token}",
        headers={
            "X-WOPI-Override": "PUT",
            "X-WOPI-Lock": "1234567890",
        },
    )
    assert response.status_code == 403

    # Verify the content was not updated
    s3_client = default_storage.connection.meta.client
    file = s3_client.get_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
    )
    assert file["Body"].read() == b"new content"  # the content should not have been updated


def test_put_file_content_connected_user_with_access_access_removed_during_edition():
    """
    User should not be able to put file content if the user loses access to the item during the
    edition.
    """
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        link_reach=models.LinkReachChoices.RESTRICTED,
        link_role=models.LinkRoleChoices.EDITOR,
    )
    item = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.RESTRICTED,
        link_role=models.LinkRoleChoices.EDITOR,
    )
    user = factories.UserFactory()
    access = factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    lock_service = LockService(item)
    lock_service.lock("1234567890")

    client = APIClient()
    response = client.post(
        f"/api/v1.0/wopi/files/{item.id}/contents/",
        data=b"new content",
        content_type="text/plain",
        HTTP_AUTHORIZATION=f"Bearer {access_token}",
        headers={
            "X-WOPI-Override": "PUT",
            "X-WOPI-Lock": "1234567890",
        },
    )
    assert response.status_code == 200
    assert "X-WOPI-ItemVersion" in response.headers

    # Verify the content was actually updated
    s3_client = default_storage.connection.meta.client
    file = s3_client.get_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
    )
    assert file["Body"].read() == b"new content"
    assert response.headers.get("X-WOPI-ItemVersion") == file["ETag"].strip('"')

    access.delete()

    client = APIClient()
    response = client.post(
        f"/api/v1.0/wopi/files/{item.id}/contents/",
        data=b"rejected content",
        content_type="text/plain",
        HTTP_AUTHORIZATION=f"Bearer {access_token}",
        headers={
            "X-WOPI-Override": "PUT",
            "X-WOPI-Lock": "1234567890",
        },
    )
    assert response.status_code == 403

    # Verify the content was not updated
    s3_client = default_storage.connection.meta.client
    file = s3_client.get_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
    )
    assert file["Body"].read() == b"new content"  # the content should not have been updated


def test_put_file_content_connected_user_not_linked_to_item():
    """
    User trying to put file content of an item not linked to the access token should get a 403.
    """
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
    )
    item = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.RESTRICTED,
        link_role=models.LinkRoleChoices.EDITOR,
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)

    other_item = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="other_wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.RESTRICTED,
        link_role=models.LinkRoleChoices.EDITOR,
    )
    factories.UserItemAccessFactory(item=other_item, user=user, role=models.RoleChoices.EDITOR)

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    client = APIClient()
    response = client.post(
        f"/api/v1.0/wopi/files/{other_item.id}/contents/",
        data=b"new content",
        content_type="text/plain",
        HTTP_AUTHORIZATION=f"Bearer {access_token}",
        headers={
            "X-WOPI-Override": "PUT",
        },
    )
    assert response.status_code == 403


def test_put_file_content_without_override_header():
    """Request without X-WOPI-OVERRIDE header should return 404."""
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
    )
    item = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.RESTRICTED,
        link_role=models.LinkRoleChoices.EDITOR,
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    client = APIClient()
    response = client.post(
        f"/api/v1.0/wopi/files/{item.id}/contents/",
        data=b"new content",
        content_type="text/plain",
        HTTP_AUTHORIZATION=f"Bearer {access_token}",
    )
    assert response.status_code == 404


def test_put_file_content_with_invalid_lock():
    """User cannot put file content when providing an invalid lock."""
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
    )
    item = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.RESTRICTED,
        link_role=models.LinkRoleChoices.EDITOR,
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    lock_service = LockService(item)
    lock_service.lock("1234567890")

    client = APIClient()

    # try to put content with an invalid lock
    response = client.post(
        f"/api/v1.0/wopi/files/{item.id}/contents/",
        data=b"new content",
        content_type="text/plain",
        HTTP_AUTHORIZATION=f"Bearer {access_token}",
        headers={
            "X-WOPI-Override": "PUT",
            "X-WOPI-Lock": "invalid-lock",
        },
    )
    assert response.status_code == 409
    assert response.headers.get("X-WOPI-Lock") == "1234567890"


def test_put_file_content_with_invalid_lock_logged_as_error(caplog):
    """A save rejected for an invalid lock should be logged as an error."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)
    access_token, _ = AccessUserItemService().insert_new_access(item, user)
    LockService(item).lock("1234567890")

    client = APIClient()
    with caplog.at_level("WARNING", logger="wopi.viewsets"):
        response = client.post(
            f"/api/v1.0/wopi/files/{item.id}/contents/",
            data=b"new content",
            content_type="text/plain",
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
            headers={
                "X-WOPI-Override": "PUT",
                "X-WOPI-Lock": "invalid-lock",
            },
        )
    assert response.status_code == 409
    assert (
        "wopi.viewsets",
        logging.ERROR,
        f"WOPI request rejected: method=POST override=PUT item={item.id} user={user.id} "
        "status=409 lock_held=True detail=None",
    ) in caplog.record_tuples


def test_put_file_content_with_unknown_access_token_logged_as_error(caplog):
    """A save rejected for an unknown access token should be logged as an error."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    client = APIClient()
    with caplog.at_level("WARNING", logger="wopi.viewsets"):
        response = client.post(
            f"/api/v1.0/wopi/files/{item.id}/contents/",
            data=b"new content",
            content_type="text/plain",
            HTTP_AUTHORIZATION="Bearer not_existing_token",
            headers={
                "X-WOPI-Override": "PUT",
                "X-WOPI-Lock": "1234567890",
            },
        )
    assert response.status_code == 403
    assert (
        "wopi.viewsets",
        logging.ERROR,
        f"WOPI request rejected: method=POST override=PUT item={item.id} user=None "
        "status=403 lock_held=False detail={'type': 'client_error', 'errors': "
        "[{'code': 'authentication_failed', 'detail': 'Invalid access token', 'attr': None}]}",
    ) in caplog.record_tuples


def test_put_file_content_with_no_lock_header_and_body_size_greater_than_0():
    """
    User cannot put file content when not providing a lock header and the body size
    is greater than 0.
    """
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
    )
    item = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.RESTRICTED,
        link_role=models.LinkRoleChoices.EDITOR,
        size=100,
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)
    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    client = APIClient()
    response = client.post(
        f"/api/v1.0/wopi/files/{item.id}/contents/",
        data=b"new content",
        content_type="text/plain",
        HTTP_AUTHORIZATION=f"Bearer {access_token}",
        headers={
            "X-WOPI-Override": "PUT",
        },
    )
    assert response.status_code == 409
    assert response.headers.get("X-WOPI-Lock") == ""


@pytest.mark.parametrize("data", [b"", b"new content"])
def test_put_file_content_with_no_lock_header_and_body_size_0(data):
    """User can put file content when not providing a lock header and the body size is 0."""
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
    )
    item = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.RESTRICTED,
        link_role=models.LinkRoleChoices.EDITOR,
        size=0,
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)
    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    client = APIClient()
    response = client.post(
        f"/api/v1.0/wopi/files/{item.id}/contents/",
        data=data,
        content_type="text/plain",
        HTTP_AUTHORIZATION=f"Bearer {access_token}",
        headers={
            "X-WOPI-Override": "PUT",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("X-WOPI-ItemVersion") is not None

    # Verify the content was actually updated
    s3_client = default_storage.connection.meta.client
    file = s3_client.get_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
    )
    assert file["Body"].read() == data
    assert response.headers.get("X-WOPI-ItemVersion") == file["ETag"].strip('"')


@pytest.mark.usefixtures("configure_wopi_clients")
def test_put_file_content_posthog_event(settings):
    """Putting file content should send an 'item_edited' event."""
    settings.POSTHOG_KEY = "fake-key"
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        size=0,
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)
    access_token, _ = AccessUserItemService().insert_new_access(item, user)
    LockService(item).lock("1234567890")

    client = APIClient()
    with (
        mock.patch.object(malware_detection, "analyse_file"),
        mock.patch("wopi.viewsets.WopiViewSet._verify_request_signature"),
        mock.patch("wopi.viewsets.posthog_capture") as mock_capture,
    ):
        response = client.post(
            f"/api/v1.0/wopi/files/{item.id}/contents/",
            data=b"new content",
            content_type="text/plain",
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
            headers={
                "X-WOPI-Override": "PUT",
                "X-WOPI-Lock": "1234567890",
            },
        )

    assert response.status_code == 200
    mock_capture.assert_called_once_with("item_edited", user, {"wopi_client": "vendorA"}, item=item)


@pytest.mark.usefixtures("configure_wopi_clients")
def test_put_file_content_known_too_large_blob(django_capture_on_commit_callbacks):
    """An editor should retain access after saving a previous content too large to scan."""
    content = secrets.token_bytes(32)
    too_large = models.ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE
    previous = factories.BlobFactory(
        hash=hashlib.sha256(content).hexdigest(), size=len(content), upload_state=too_large
    )
    default_storage.save(previous.file_key, BytesIO(content))
    user = factories.UserFactory()
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="report.txt",
        mimetype="text/plain",
        blob=factories.BlobFactory(upload_state=models.ItemUploadStateChoices.READY),
        update_upload_state=models.ItemUploadStateChoices.READY,
        users=[(user, "editor")],
    )
    models.ItemVersion.add(item, previous, item.creator)
    models.ItemVersion.add(item, item.blob, user)
    token, _ = AccessUserItemService().insert_new_access(item, user)
    LockService(item).lock("edit")

    with (
        mock.patch.object(malware_detection, "analyse_file") as analyse_file,
        mock.patch("wopi.viewsets.WopiViewSet._verify_request_signature"),
        django_capture_on_commit_callbacks(execute=True),
    ):
        response = APIClient().post(
            f"/api/v1.0/wopi/files/{item.pk}/contents/",
            data=content,
            content_type="text/plain",
            HTTP_AUTHORIZATION=f"Bearer {token}",
            headers={"X-WOPI-Override": "PUT", "X-WOPI-Lock": "edit"},
        )

    assert response.status_code == 200
    analyse_file.assert_not_called()
    item.refresh_from_db()
    assert item.blob == previous
    assert item.blob.upload_state == too_large
    assert item.upload_state == models.ItemUploadStateChoices.READY
    assert item.versions.first().rank == 2
    client = APIClient()
    client.force_login(user)
    assert client.get(f"/api/v1.0/items/{item.pk}/wopi/").status_code == 200


@pytest.mark.parametrize(
    "initial_lock, current_lock", [("old", "new"), ("old", ""), ("", ""), ("", "new")]
)
def test_put_file_content_stale_blob_write(initial_lock, current_lock, monkeypatch):
    """A save must still be valid after the request reads the body."""
    user = factories.UserFactory()
    item = factories.ItemFactory(
        type="file",
        filename="report.txt",
        update_upload_state="ready",
        users=[(user, "editor")],
        blob=factories.BlobFactory(size=0),
        size=0,
    )
    first = models.ItemVersion.add(item, item.blob, user)
    token, _ = AccessUserItemService().insert_new_access(item, user)
    lock = LockService(item)
    headers = {"X-WOPI-Override": "PUT"}
    if initial_lock:
        lock.lock(initial_lock)
        headers["X-WOPI-Lock"] = initial_lock
    write = blobs.write_item_content

    def change_before_write(*args, **kwargs):
        if current_lock:
            lock.lock(current_lock)
        elif initial_lock:
            lock.unlock()
        else:
            models.Item.objects.filter(pk=item.pk).update(size=10)
        return write(*args, **kwargs)

    monkeypatch.setattr(blobs, "write_item_content", change_before_write)
    response = APIClient().post(
        f"/api/v1.0/wopi/files/{item.id}/contents/",
        data=secrets.token_bytes(32),
        content_type="text/plain",
        HTTP_AUTHORIZATION=f"Bearer {token}",
        headers=headers,
    )

    assert response.status_code == 409
    assert response["X-WOPI-Lock"] == current_lock
    item.refresh_from_db()
    assert item.blob == first.blob
    assert list(item.versions.all()) == [first]


def test_put_file_content_item_with_blob(django_capture_on_commit_callbacks):
    """Putting the content of a file attached to a blob should write a new blob."""
    # The workers share the storage: no other test must use these contents.
    initial_content = secrets.token_bytes(32)
    new_content = secrets.token_bytes(32)
    blob = factories.BlobFactory(size=len(initial_content))
    default_storage.save(blob.file_key, BytesIO(initial_content))
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        blob=blob,
        size=len(initial_content),
    )
    other_item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, blob=blob)
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)
    access_token, _ = AccessUserItemService().insert_new_access(item, user)
    LockService(item).lock("1234567890")

    with mock.patch.object(malware_detection, "analyse_file") as mock_analyse_file:
        with django_capture_on_commit_callbacks(execute=True):
            response = APIClient().post(
                f"/api/v1.0/wopi/files/{item.id}/contents/",
                data=new_content,
                content_type="text/plain",
                HTTP_AUTHORIZATION=f"Bearer {access_token}",
                headers={
                    "X-WOPI-Override": "PUT",
                    "X-WOPI-Lock": "1234567890",
                },
            )

    assert response.status_code == 200
    item.refresh_from_db()
    assert item.blob.hash == hashlib.sha256(new_content).hexdigest()
    assert item.size == len(new_content)
    assert item.upload_state == models.ItemUploadStateChoices.READY
    # The result of the analysis belongs to the blob, not to the item.
    mock_analyse_file.assert_called_once_with(item.file_key, analysis_id=str(item.blob.analysis_id))
    assert item.blob.upload_state == models.ItemUploadStateChoices.ANALYZING

    s3_client = default_storage.connection.meta.client
    file = s3_client.get_object(Bucket=default_storage.bucket_name, Key=item.file_key)
    assert file["Body"].read() == new_content
    assert response.headers.get("X-WOPI-ItemVersion") == file["ETag"].strip('"')

    # The other item keeps its content.
    other_item.refresh_from_db()
    assert other_item.blob == blob
    with default_storage.open(blob.file_key, "rb") as initial_file:
        assert initial_file.read() == initial_content

    initial_version, version = item.versions.order_by("rank")
    assert initial_version.blob == blob
    assert version.blob == item.blob
    assert version.author == user


def test_put_file_content_item_moved_to_a_blob_during_the_request():
    """A content should go to a new blob when the migration moved the file after the start
    of the request."""
    new_content = secrets.token_bytes(32)
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    item_key = item.file_key
    default_storage.save(item_key, BytesIO(b"my prose"))
    blob = factories.BlobFactory()
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)
    access_token, _ = AccessUserItemService().insert_new_access(item, user)
    LockService(item).lock("1234567890")

    def move_then_get_lock(*args, **kwargs):
        """Attach the file to a blob, as the migration does, then return the lock."""
        models.Item.objects.filter(pk=item.pk).update(blob=blob)
        return "1234567890"

    with (
        mock.patch.object(malware_detection, "analyse_file"),
        mock.patch.object(LockService, "get_lock", side_effect=move_then_get_lock),
    ):
        response = APIClient().post(
            f"/api/v1.0/wopi/files/{item.id}/contents/",
            data=new_content,
            content_type="text/plain",
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
            headers={
                "X-WOPI-Override": "PUT",
                "X-WOPI-Lock": "1234567890",
            },
        )

    assert response.status_code == 200
    item.refresh_from_db()
    assert item.blob.hash == hashlib.sha256(new_content).hexdigest()
    # The object under the key of the item keeps its content: nothing uses it anymore.
    with default_storage.open(item_key, "rb") as file:
        assert file.read() == b"my prose"


def test_put_file_content_preserves_scan_after_metadata_failure():
    """A failed HEAD must not roll back the scan of the bytes already saved."""
    item = factories.ItemFactory(type="file", filename="save.txt", update_upload_state="ready")
    error = ClientError({"Error": {"Code": "Timeout"}}, "HeadObject")
    with (
        mock.patch("wopi.viewsets.get_item_file_head_object", side_effect=error),
        pytest.raises(ClientError),
    ):
        WopiViewSet._save_under_item_key(item, ContentFile(b"new"))  # pylint: disable=protected-access
    item.refresh_from_db()
    assert item.size == 3
    assert models.ItemAnalysis.objects.filter(item=item).exists()
