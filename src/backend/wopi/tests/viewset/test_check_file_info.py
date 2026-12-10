"""Testing the check file info endpoint"""

import logging
from datetime import timedelta
from io import BytesIO
from unittest import mock

from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.core.files.storage import default_storage
from django.utils.timezone import now

import pytest
from rest_framework.test import APIClient

from core import factories, models
from wopi.exceptions import WopiRequestSignatureError
from wopi.services.access import AccessUserItemNotAllowed, AccessUserItemService
from wopi.tasks.configure_wopi import WOPI_CONFIGURATION_CACHE_KEY
from wopi.utils import signature as signature_utils

from drive.settings import Base

pytestmark = pytest.mark.django_db


def test_check_file_info_connected_user_with_access():
    """User having access to the item can get the file info with write permissions."""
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

    default_storage.save(item.file_key, BytesIO(b"my prose"))
    head_response = default_storage.connection.meta.client.head_object(
        Bucket=default_storage.bucket_name, Key=item.file_key
    )

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    client = APIClient()
    response = client.get(
        f"/api/v1.0/wopi/files/{item.id}/", HTTP_AUTHORIZATION=f"Bearer {access_token}"
    )

    assert response.status_code == 200
    assert response.json() == {
        "BaseFileName": item.filename,
        "OwnerId": str(item.creator.id),
        "IsAnonymousUser": False,
        "UserFriendlyName": user.full_name,
        "Size": 8,
        "UserId": str(user.id),
        "Version": head_response["ETag"].strip('"'),
        "UserCanWrite": True,
        "UserCanRename": True,
        "UserCanPresent": False,
        "UserCanAttend": False,
        "UserCanNotWriteRelative": True,
        "ReadOnly": False,
        "SupportsRename": True,
        "SupportsUpdate": True,
        "SupportsDeleteFile": True,
        "SupportsCobalt": False,
        "SupportsContainers": False,
        "SupportsEcosystem": False,
        "SupportsGetFileWopiSrc": False,
        "SupportsGetLock": True,
        "SupportsLocks": True,
        "SupportsUserInfo": False,
        "DownloadUrl": f"/media/{item.file_key}",
    }


def test_check_file_info_connected_user_reader_access():
    """User with reader access to the item can get the file info with read permissions."""
    user = factories.UserFactory()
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
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.READER)

    default_storage.save(item.file_key, BytesIO(b"my prose"))
    head_response = default_storage.connection.meta.client.head_object(
        Bucket=default_storage.bucket_name, Key=item.file_key
    )

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    client = APIClient()
    response = client.get(
        f"/api/v1.0/wopi/files/{item.id}/", HTTP_AUTHORIZATION=f"Bearer {access_token}"
    )

    assert response.status_code == 200
    assert response.json() == {
        "BaseFileName": item.filename,
        "OwnerId": str(item.creator.id),
        "IsAnonymousUser": False,
        "UserFriendlyName": user.full_name,
        "Size": 8,
        "UserId": str(user.id),
        "Version": head_response["ETag"].strip('"'),
        "UserCanWrite": False,
        "UserCanRename": False,
        "UserCanPresent": False,
        "UserCanAttend": False,
        "UserCanNotWriteRelative": True,
        "ReadOnly": True,
        "SupportsRename": True,
        "SupportsUpdate": True,
        "SupportsDeleteFile": True,
        "SupportsCobalt": False,
        "SupportsContainers": False,
        "SupportsEcosystem": False,
        "SupportsGetFileWopiSrc": False,
        "SupportsGetLock": True,
        "SupportsLocks": True,
        "SupportsUserInfo": False,
        "DownloadUrl": f"/media/{item.file_key}",
    }


def test_check_file_info_connected_user_reader_access_deleted_item():
    """Item is deleted, user with reader access to the item can't get the file info."""
    user = factories.UserFactory()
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
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.READER)

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    item.soft_delete()

    client = APIClient()
    response = client.get(
        f"/api/v1.0/wopi/files/{item.id}/", HTTP_AUTHORIZATION=f"Bearer {access_token}"
    )

    assert response.status_code == 403


def test_check_file_info_anonymous_user_with_access():
    """Anonymous user having access to the item can get the file info with read permissions."""
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        link_reach=models.LinkReachChoices.PUBLIC,
        link_role=models.LinkRoleChoices.READER,
    )
    item = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.PUBLIC,
        link_role=models.LinkRoleChoices.READER,
    )
    user = AnonymousUser()

    default_storage.save(item.file_key, BytesIO(b"my prose"))
    head_response = default_storage.connection.meta.client.head_object(
        Bucket=default_storage.bucket_name, Key=item.file_key
    )

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    client = APIClient()
    response = client.get(
        f"/api/v1.0/wopi/files/{item.id}/", HTTP_AUTHORIZATION=f"Bearer {access_token}"
    )

    assert response.status_code == 200
    assert response.json() == {
        "BaseFileName": item.filename,
        "OwnerId": str(item.creator.id),
        "IsAnonymousUser": True,
        "UserFriendlyName": None,
        "Size": 8,
        "UserId": str(user.id),
        "Version": head_response["ETag"].strip('"'),
        "UserCanWrite": False,
        "UserCanRename": False,
        "UserCanPresent": False,
        "UserCanAttend": False,
        "UserCanNotWriteRelative": True,
        "ReadOnly": True,
        "SupportsRename": True,
        "SupportsUpdate": True,
        "SupportsDeleteFile": True,
        "SupportsCobalt": False,
        "SupportsContainers": False,
        "SupportsEcosystem": False,
        "SupportsGetFileWopiSrc": False,
        "SupportsGetLock": True,
        "SupportsLocks": True,
        "SupportsUserInfo": False,
        "DownloadUrl": f"/media/{item.file_key}",
    }


def test_check_file_info_supports_rename_override(settings, monkeypatch):
    """
    CheckFileInfo uses optionnal option SupportsRename override
    loaded from the WOPI_<CLIENT>_OPTIONS environment variable.
    """
    monkeypatch.setenv(
        "WOPI_COLLABORA_DISCOVERY_URL",
        "https://collabora.example.com/hosting/discovery",
    )
    monkeypatch.setenv(
        "WOPI_COLLABORA_OPTIONS",
        '{"SupportsRename": False}',
    )
    monkeypatch.setattr(Base, "WOPI_CLIENTS", ["collabora"])
    monkeypatch.setattr(Base, "WOPI_CLIENTS_CONFIGURATION", {})

    Base.post_setup()

    settings.WOPI_CLIENTS = Base.WOPI_CLIENTS
    settings.WOPI_CLIENTS_CONFIGURATION = Base.WOPI_CLIENTS_CONFIGURATION

    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
    )
    item = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.docx",
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.RESTRICTED,
        link_role=models.LinkRoleChoices.EDITOR,
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)

    default_storage.connection.meta.client.put_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
        Body=BytesIO(b"my prose"),
        ContentType="text/plain",
    )

    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {},
                "extensions": {
                    "docx": {
                        "url": "https://collabora.example.com/cool.html?",
                        "client": "collabora",
                    },
                },
            },
            "clients": {
                "collabora": {"proof_keys": {}},
            },
        },
    )

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    client = APIClient()
    response = client.get(
        f"/api/v1.0/wopi/files/{item.id}/",
        HTTP_AUTHORIZATION=f"Bearer {access_token}",
    )

    assert response.status_code == 200
    data = response.json()
    assert data["SupportsRename"] is False


def test_check_file_info_non_existing_access_token():
    """Non existing access token should return 401."""
    item = factories.ItemFactory()
    client = APIClient()
    response = client.get(
        f"/api/v1.0/wopi/files/{item.id}/",
        HTTP_AUTHORIZATION="Bearer not_existing_token",
    )
    assert response.status_code == 403


def test_check_file_info_rejected_request_logged_as_warning(caplog):
    """A rejected CheckFileInfo request should be logged as a warning."""
    item = factories.ItemFactory()
    client = APIClient()
    with caplog.at_level("WARNING", logger="wopi.viewsets"):
        response = client.get(
            f"/api/v1.0/wopi/files/{item.id}/",
            HTTP_AUTHORIZATION="Bearer not_existing_token",
        )
    assert response.status_code == 403
    assert (
        "wopi.viewsets",
        logging.WARNING,
        f"WOPI request rejected: method=GET override=None item={item.id} user=None "
        "status=403 lock_held=False detail={'type': 'client_error', 'errors': "
        "[{'code': 'authentication_failed', 'detail': 'Invalid access token', 'attr': None}]}",
    ) in caplog.record_tuples


def test_check_file_info_connected_user_with_access_with_valid_signature(
    configure_wopi_clients,
):
    """Check signature validation for a connected user with access."""
    wopi_configuration = configure_wopi_clients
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
        mimetype="text/plain",
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)

    default_storage.connection.meta.client.put_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
        Body=BytesIO(b"my prose"),
        ContentType="text/plain",
    )

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    wopi_timestamp = (
        signature_utils.DOTNET_EPOCH_TICKS + now().timestamp() * signature_utils.TICKS_PER_SECOND
    )

    client = APIClient()
    with mock.patch.object(signature_utils, "verify_wopi_proof") as mock_verify_wopi_proof:
        mock_verify_wopi_proof.return_value = True
        response = client.get(
            f"/api/v1.0/wopi/files/{item.id}/",
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
            HTTP_X_WOPI_PROOF="valid_signature",
            HTTP_X_WOPI_TIMESTAMP=wopi_timestamp,
        )

    assert response.status_code == 200

    mock_verify_wopi_proof.assert_called_once_with(
        wopi_configuration["clients"]["vendorA"]["proof_keys"],
        "valid_signature",
        None,
        mock.ANY,
    )


def test_check_file_info_connected_user_with_access_with_invalid_signature(
    configure_wopi_clients,
):
    """Check signature validation for a connected user with access."""
    wopi_configuration = configure_wopi_clients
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
        mimetype="text/plain",
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)

    default_storage.connection.meta.client.put_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
        Body=BytesIO(b"my prose"),
        ContentType="text/plain",
    )

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    wopi_timestamp = (
        signature_utils.DOTNET_EPOCH_TICKS + now().timestamp() * signature_utils.TICKS_PER_SECOND
    )

    client = APIClient()
    with mock.patch.object(signature_utils, "verify_wopi_proof") as mock_verify_wopi_proof:
        mock_verify_wopi_proof.return_value = False
        with pytest.raises(WopiRequestSignatureError, match="Invalid request signature"):
            client.get(
                f"/api/v1.0/wopi/files/{item.id}/",
                HTTP_AUTHORIZATION=f"Bearer {access_token}",
                HTTP_X_WOPI_PROOF="invalid_signature",
                HTTP_X_WOPI_TIMESTAMP=wopi_timestamp,
            )

    mock_verify_wopi_proof.assert_called_once_with(
        wopi_configuration["clients"]["vendorA"]["proof_keys"],
        "invalid_signature",
        None,
        mock.ANY,
    )


@pytest.mark.parametrize("upload_state", models.ItemUploadStateChoices.values)
def test_check_file_info_invalid_signature_whatever_the_upload_state(
    configure_wopi_clients,
    upload_state,
):
    """The request signature should be checked whatever the item upload state."""
    wopi_configuration = configure_wopi_clients
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=upload_state,
        link_reach=models.LinkReachChoices.RESTRICTED,
        mimetype="text/plain",
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    wopi_timestamp = (
        signature_utils.DOTNET_EPOCH_TICKS + now().timestamp() * signature_utils.TICKS_PER_SECOND
    )

    client = APIClient()
    with mock.patch.object(signature_utils, "verify_wopi_proof") as mock_verify_wopi_proof:
        mock_verify_wopi_proof.return_value = False
        with pytest.raises(WopiRequestSignatureError, match="Invalid request signature"):
            client.get(
                f"/api/v1.0/wopi/files/{item.id}/",
                HTTP_AUTHORIZATION=f"Bearer {access_token}",
                HTTP_X_WOPI_PROOF="invalid_signature",
                HTTP_X_WOPI_TIMESTAMP=wopi_timestamp,
            )

    mock_verify_wopi_proof.assert_called_once_with(
        wopi_configuration["clients"]["vendorA"]["proof_keys"],
        "invalid_signature",
        None,
        mock.ANY,
    )


def test_check_file_info_connected_user_with_access_with_expired_wopi_timestamp(
    configure_wopi_clients,  # pylint: disable=unused-argument
):
    """Check signature validation for a connected user with access with expired wopi timestamp."""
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
        mimetype="text/plain",
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)

    default_storage.connection.meta.client.put_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
        Body=BytesIO(b"my prose"),
        ContentType="text/plain",
    )

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    wopi_timestamp = (
        signature_utils.DOTNET_EPOCH_TICKS
        + (now() - timedelta(minutes=20)).timestamp() * signature_utils.TICKS_PER_SECOND
    )

    client = APIClient()
    with mock.patch.object(signature_utils, "verify_wopi_proof") as mock_verify_wopi_proof:
        with pytest.raises(
            WopiRequestSignatureError, match="Timestamp is too old, request rejected"
        ):
            client.get(
                f"/api/v1.0/wopi/files/{item.id}/",
                HTTP_AUTHORIZATION=f"Bearer {access_token}",
                HTTP_X_WOPI_PROOF="invalid_signature",
                HTTP_X_WOPI_TIMESTAMP=wopi_timestamp,
            )

    mock_verify_wopi_proof.assert_not_called()


def test_check_file_info_connected_user_with_access_proof_keys_configured_but_no_signature_provided(
    configure_wopi_clients,  # pylint: disable=unused-argument
):
    """Check signature validation for a connected user with access with no signature provided."""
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
        mimetype="text/plain",
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)

    default_storage.connection.meta.client.put_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
        Body=BytesIO(b"my prose"),
        ContentType="text/plain",
    )

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    client = APIClient()
    with mock.patch.object(signature_utils, "verify_wopi_proof") as mock_verify_wopi_proof:
        with pytest.raises(
            WopiRequestSignatureError, match="No signature provided, request rejected"
        ):
            client.get(
                f"/api/v1.0/wopi/files/{item.id}/",
                HTTP_AUTHORIZATION=f"Bearer {access_token}",
            )

    mock_verify_wopi_proof.assert_not_called()


def test_check_file_info_connected_user_with_access_proof_keys_configured_but_no_timestamp_provided(
    configure_wopi_clients,  # pylint: disable=unused-argument
):
    """Check signature validation for a connected user with access with no timestamp provided."""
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
        mimetype="text/plain",
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)

    default_storage.connection.meta.client.put_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
        Body=BytesIO(b"my prose"),
        ContentType="text/plain",
    )

    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, user)

    client = APIClient()
    with mock.patch.object(signature_utils, "verify_wopi_proof") as mock_verify_wopi_proof:
        with pytest.raises(
            WopiRequestSignatureError, match="No timestamp provided, request rejected"
        ):
            client.get(
                f"/api/v1.0/wopi/files/{item.id}/",
                HTTP_AUTHORIZATION=f"Bearer {access_token}",
                HTTP_X_WOPI_PROOF="invalid_signature",
            )

    mock_verify_wopi_proof.assert_not_called()


def test_check_file_info_anonymous_user_link_password():
    """The link unlocked when the token was issued should still grant access to the WOPI client."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.PUBLIC,
        link_role=models.LinkRoleChoices.READER,
    )
    item.set_link_password("s3cret")
    item.save()
    default_storage.save(item.file_key, BytesIO(b"my prose"))

    service = AccessUserItemService()
    user = AnonymousUser()
    with pytest.raises(AccessUserItemNotAllowed):
        service.insert_new_access(item, user)

    user.unlocked_link_items = {item.link_unlock_key}
    access_token, _ = service.insert_new_access(item, user)

    response = APIClient().get(
        f"/api/v1.0/wopi/files/{item.id}/", HTTP_AUTHORIZATION=f"Bearer {access_token}"
    )

    assert response.status_code == 200
    assert response.json()["UserCanWrite"] is False


@pytest.mark.parametrize("is_authenticated", [False, True])
def test_check_file_info_password_change_revokes_token(is_authenticated):
    """Changing a link password must revoke WOPI access granted by the old password."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.PUBLIC,
        link_role=models.LinkRoleChoices.READER,
    )
    item.set_link_password("old-password")
    item.save()
    default_storage.save(item.file_key, BytesIO(b"my prose"))

    client = APIClient()
    if is_authenticated:
        client.force_login(factories.UserFactory())
    response = client.post(
        f"/api/v1.0/items/{item.id}/unlock/", {"password": "old-password"}, format="json"
    )
    assert response.status_code == 200
    service = AccessUserItemService()
    access_token, _ = service.insert_new_access(item, response.wsgi_request.user)
    wopi_client = APIClient()
    response = wopi_client.get(
        f"/api/v1.0/wopi/files/{item.id}/", HTTP_AUTHORIZATION=f"Bearer {access_token}"
    )
    assert response.status_code == 200

    item.set_link_password("new-password")
    item.save()

    response = wopi_client.get(
        f"/api/v1.0/wopi/files/{item.id}/", HTTP_AUTHORIZATION=f"Bearer {access_token}"
    )
    assert response.status_code == 403


def test_check_file_info_no_wopi_configuration():
    """The requests are rejected when WOPI is not configured, as they cannot be verified."""
    cache.delete(WOPI_CONFIGURATION_CACHE_KEY)
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        mimetype="text/plain",
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)
    access_token, _ = AccessUserItemService().insert_new_access(item, user)

    client = APIClient()
    with pytest.raises(WopiRequestSignatureError, match="WOPI is not configured"):
        client.get(
            f"/api/v1.0/wopi/files/{item.id}/",
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
        )


def _create_text_item_with_editor():
    """Create a ready text file and an editor of it."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="wopi_test.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.RESTRICTED,
        mimetype="text/plain",
    )
    user = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=user, role=models.RoleChoices.EDITOR)
    default_storage.connection.meta.client.put_object(
        Bucket=default_storage.bucket_name,
        Key=item.file_key,
        Body=BytesIO(b"my prose"),
        ContentType="text/plain",
    )
    return item, user


def test_check_file_info_keeps_the_session_wopi_client(configure_wopi_clients):
    """
    When another client handles the item while a session is open, the proof keys
    verifying the requests of that session do not change.
    """
    wopi_configuration = configure_wopi_clients
    item, user = _create_text_item_with_editor()
    access_token, _ = AccessUserItemService().insert_new_access(item, user, wopi_client="vendorA")

    # vendorB becomes the default client of text files, e.g. after a configuration change.
    vendor_b_entry = {"launch_url": "https://vendorB.com/edit?", "client": "vendorB"}
    wopi_configuration["default"]["mimetypes"]["text/plain"] = vendor_b_entry
    wopi_configuration["default"]["extensions"]["txt"] = vendor_b_entry
    wopi_configuration["clients"]["vendorB"] = {
        "proof_keys": {"public_key": b"vendorB_proof_key\n"},
        "mimetypes": {"text/plain": vendor_b_entry},
        "extensions": {"txt": vendor_b_entry},
    }
    cache.set(WOPI_CONFIGURATION_CACHE_KEY, wopi_configuration)

    wopi_timestamp = (
        signature_utils.DOTNET_EPOCH_TICKS + now().timestamp() * signature_utils.TICKS_PER_SECOND
    )
    client = APIClient()
    with mock.patch.object(signature_utils, "verify_wopi_proof", return_value=True) as verify:
        response = client.get(
            f"/api/v1.0/wopi/files/{item.id}/",
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
            HTTP_X_WOPI_PROOF="valid_signature",
            HTTP_X_WOPI_TIMESTAMP=wopi_timestamp,
        )

    assert response.status_code == 200
    verify.assert_called_once_with(
        wopi_configuration["clients"]["vendorA"]["proof_keys"],
        "valid_signature",
        None,
        mock.ANY,
    )


def test_check_file_info_session_wopi_client_not_configured(
    configure_wopi_clients,  # pylint: disable=unused-argument
):
    """The requests of a session whose client is not configured anymore are rejected."""
    item, user = _create_text_item_with_editor()
    access_token, _ = AccessUserItemService().insert_new_access(item, user, wopi_client="vendorC")

    client = APIClient()
    with mock.patch.object(signature_utils, "verify_wopi_proof") as verify:
        with pytest.raises(
            WopiRequestSignatureError,
            match="WOPI client vendorC of the session is not configured, request rejected",
        ):
            client.get(
                f"/api/v1.0/wopi/files/{item.id}/",
                HTTP_AUTHORIZATION=f"Bearer {access_token}",
                HTTP_X_WOPI_PROOF="valid_signature",
            )

    verify.assert_not_called()


def test_check_file_info_options_of_the_session_wopi_client(settings, configure_wopi_clients):
    """
    The client options returned are the ones of the client the session was opened
    with, even when another client handles the item since.
    """
    settings.WOPI_CLIENTS_CONFIGURATION = {
        "vendorA": {"options": {"SupportsRename": False}},
        "vendorB": {"options": {}},
    }
    wopi_configuration = configure_wopi_clients
    item, user = _create_text_item_with_editor()
    access_token, _ = AccessUserItemService().insert_new_access(item, user, wopi_client="vendorA")

    # vendorB becomes the default client of text files, e.g. after a configuration change.
    vendor_b_entry = {"launch_url": "https://vendorB.com/edit?", "client": "vendorB"}
    wopi_configuration["default"]["mimetypes"]["text/plain"] = vendor_b_entry
    wopi_configuration["default"]["extensions"]["txt"] = vendor_b_entry
    wopi_configuration["clients"]["vendorB"] = {
        "proof_keys": {},
        "mimetypes": {"text/plain": vendor_b_entry},
        "extensions": {"txt": vendor_b_entry},
    }
    cache.set(WOPI_CONFIGURATION_CACHE_KEY, wopi_configuration)

    client = APIClient()
    with mock.patch.object(signature_utils, "verify_wopi_proof", return_value=True):
        response = client.get(
            f"/api/v1.0/wopi/files/{item.id}/",
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
            HTTP_X_WOPI_PROOF="valid_signature",
            HTTP_X_WOPI_TIMESTAMP=(
                signature_utils.DOTNET_EPOCH_TICKS
                + now().timestamp() * signature_utils.TICKS_PER_SECOND
            ),
        )

    assert response.status_code == 200
    assert response.json()["SupportsRename"] is False


def test_check_file_info_keeps_the_session_wopi_client_item_bound(configure_wopi_clients):
    """
    Binding the item to another client while a session is open does not change the
    proof keys verifying the requests of that session.
    """
    wopi_configuration = configure_wopi_clients
    wopi_configuration["clients"]["vendorB"] = {
        "proof_keys": {"public_key": b"vendorB_proof_key\n"},
        "mimetypes": {
            "text/plain": {"launch_url": "https://vendorB.com/edit?", "client": "vendorB"},
        },
        "extensions": {},
    }
    cache.set(WOPI_CONFIGURATION_CACHE_KEY, wopi_configuration)
    item, user = _create_text_item_with_editor()
    access_token, _ = AccessUserItemService().insert_new_access(item, user, wopi_client="vendorA")

    item.wopi_client = "vendorB"
    item.save(update_fields=["wopi_client"])

    wopi_timestamp = (
        signature_utils.DOTNET_EPOCH_TICKS + now().timestamp() * signature_utils.TICKS_PER_SECOND
    )
    client = APIClient()
    with mock.patch.object(signature_utils, "verify_wopi_proof", return_value=True) as verify:
        response = client.get(
            f"/api/v1.0/wopi/files/{item.id}/",
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
            HTTP_X_WOPI_PROOF="valid_signature",
            HTTP_X_WOPI_TIMESTAMP=wopi_timestamp,
        )

    assert response.status_code == 200
    verify.assert_called_once_with(
        wopi_configuration["clients"]["vendorA"]["proof_keys"],
        "valid_signature",
        None,
        mock.ANY,
    )
