"""
Tests for items API endpoint in drive's core app: create
"""

from concurrent.futures import ThreadPoolExecutor
from unittest import mock
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from django.test import override_settings
from django.utils import timezone

import pytest
from freezegun import freeze_time
from rest_framework.test import APIClient

from core import factories
from core.models import Item, ItemTypeChoices

pytestmark = pytest.mark.django_db


def test_api_items_create_anonymous():
    """Anonymous users should not be allowed to create items."""
    response = APIClient().post(
        "/api/v1.0/items/",
        {
            "title": "my item",
            "type": ItemTypeChoices.FOLDER,
        },
    )

    assert response.status_code == 401
    assert not Item.objects.exists()


def test_api_items_create_authenticated_success():
    """
    Authenticated users should be able to create items and should automatically be declared
    as the owner of the newly created item.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.post(
        "/api/v1.0/items/",
        {
            "title": "my item",
            "type": ItemTypeChoices.FOLDER,
        },
        format="json",
    )
    assert response.status_code == 201
    item = Item.objects.get()
    assert item.title == "my item"
    assert item.link_reach == "restricted"
    assert item.accesses.filter(role="owner", user=user).exists()
    assert item.type == ItemTypeChoices.FOLDER


@override_settings(
    EXTERNAL_API_AUD_ITEM_ATTRIBUTES={"some_service_provider": {"quota_excluded": True}}
)
def test_api_items_create_authenticated_ignores_aud_item_attributes():
    """Per-audience attributes only apply to the external API, never to the regular API."""
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.post(
        "/api/v1.0/items/",
        {
            "title": "my item",
            "type": ItemTypeChoices.FOLDER,
        },
        format="json",
    )
    assert response.status_code == 201
    item = Item.objects.get()
    assert item.quota_excluded is False


def test_api_items_create_file_authenticated_no_filename():
    """
    Creating a file item without providing a filename should fail.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.post(
        "/api/v1.0/items/",
        {
            "type": ItemTypeChoices.FILE,
        },
        format="json",
    )
    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "attr": "filename",
                "code": "item_create_file_filename_required",
                "detail": "This field is required for files.",
            },
        ],
        "type": "validation_error",
    }


def test_api_items_create_file_authenticated_success():
    """
    Authenticated users should be able to create a file item and must provide a filename.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    now = timezone.now()
    with freeze_time(now):
        response = client.post(
            "/api/v1.0/items/",
            {
                "size": 8,
                "type": ItemTypeChoices.FILE,
                "filename": "file.txt",
            },
            format="json",
        )
    assert response.status_code == 201
    item = Item.objects.get()
    assert item.title == "file.txt"
    assert item.link_reach == "restricted"
    assert item.accesses.filter(role="owner", user=user).exists()
    assert item.type == ItemTypeChoices.FILE
    assert item.filename == "file.txt"

    assert response.json().get("policy") is not None

    policy = response.json()["policy"]
    policy_parsed = urlparse(policy)

    assert policy_parsed.scheme == "http"
    assert policy_parsed.netloc == "localhost:9000"
    assert policy_parsed.path == f"/drive-media-storage/item/{item.id!s}/file.txt"

    query_params = parse_qs(policy_parsed.query)

    assert query_params.pop("X-Amz-Algorithm") == ["AWS4-HMAC-SHA256"]
    assert query_params.pop("X-Amz-Credential") == [
        f"drive/{now.strftime('%Y%m%d')}/eu-east-1/s3/aws4_request"
    ]
    assert query_params.pop("X-Amz-Date") == [now.strftime("%Y%m%dT%H%M%SZ")]
    assert query_params.pop("X-Amz-Expires") == ["60"]
    assert query_params.pop("X-Amz-SignedHeaders") == ["content-length;host;x-amz-acl"]
    assert query_params.pop("X-Amz-Signature") is not None

    assert len(query_params) == 0


@override_settings(AWS_S3_UPLOAD_ACL="default")
def test_api_items_create_file_authenticated_success_without_upload_acl():
    """The upload policy should not sign an ACL when AWS_S3_UPLOAD_ACL is "default"."""
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.post(
        "/api/v1.0/items/",
        {
            "size": 8,
            "type": ItemTypeChoices.FILE,
            "filename": "file.txt",
        },
        format="json",
    )
    assert response.status_code == 201

    policy_parsed = urlparse(response.json()["policy"])
    query_params = parse_qs(policy_parsed.query)

    assert query_params["X-Amz-SignedHeaders"] == ["content-length;host"]


def test_api_items_create_file_authenticated_extension_not_allowed():
    """
    Creating a file item with an extension not allowed should fail.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    response = client.post(
        "/api/v1.0/items/",
        {
            "size": 8,
            "type": ItemTypeChoices.FILE,
            "filename": "file.notallowed",
        },
        format="json",
    )
    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "attr": "filename",
                "code": "item_create_file_extension_not_allowed",
                "detail": "This file extension is not allowed.",
            },
        ],
        "type": "validation_error",
    }


def test_api_items_create_file_authenticated_extension_case_insensitive():
    """
    Creating a file item with an extension, no matter the case used, should be allowed.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    response = client.post(
        "/api/v1.0/items/",
        {
            "size": 8,
            "type": ItemTypeChoices.FILE,
            "filename": "file.JPG",
        },
        format="json",
    )
    assert response.status_code == 201
    item = Item.objects.get()
    assert item.title == "file.JPG"


def test_api_items_create_file_authenticated_allowed_extension_with_uppercase():
    """
    Creating a file item with an allowed extension declared with uppercase letters should work.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    response = client.post(
        "/api/v1.0/items/",
        {
            "size": 8,
            "type": ItemTypeChoices.FILE,
            "filename": "model.step",
        },
        format="json",
    )
    assert response.status_code == 201
    item = Item.objects.get()
    assert item.title == "model.step"


def test_api_items_create_file_authenticated_not_checking_extension(settings):
    """
    Creating a file item with an extension not allowed should fail.
    """
    settings.RESTRICT_UPLOAD_FILE_TYPE = "off"
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    response = client.post(
        "/api/v1.0/items/",
        {
            "size": 8,
            "type": ItemTypeChoices.FILE,
            "filename": "file.notallowed",
        },
        format="json",
    )
    assert response.status_code == 201
    item = Item.objects.get()
    assert item.title == "file.notallowed"


def test_api_items_create_file_authenticated_no_extension_but_checking_it_should_fail(
    settings,
):
    """
    Creating a file without an extension but checking the extension should fail.
    """
    settings.RESTRICT_UPLOAD_FILE_TYPE = "allowlist"
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    response = client.post(
        "/api/v1.0/items/",
        {
            "size": 8,
            "type": ItemTypeChoices.FILE,
            "filename": "file",
        },
        format="json",
    )
    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "attr": "filename",
                "code": "item_create_file_extension_not_allowed",
                "detail": "This file extension is not allowed.",
            },
        ],
        "type": "validation_error",
    }


def test_api_items_create_file_authenticated_hidden_file_but_checking_extension_should_fail(
    settings,
):
    """
    Creating a hidden file (starting with a dot) but checking the extension should fail.
    """
    settings.RESTRICT_UPLOAD_FILE_TYPE = "allowlist"
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    response = client.post(
        "/api/v1.0/items/",
        {
            "size": 8,
            "type": ItemTypeChoices.FILE,
            "filename": ".file",
        },
    )

    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "attr": "filename",
                "code": "item_create_file_extension_not_allowed",
                "detail": "This file extension is not allowed.",
            },
        ],
        "type": "validation_error",
    }


@pytest.mark.parametrize(
    "filename", ["file.exe", "file.EXE", "file.exe ", "file.exe.", ".exe", "file.exé."]
)
def test_api_items_create_file_authenticated_denied_extension_should_fail(settings, filename):
    """
    Creating a file with a denied extension should fail in denylist mode.
    """
    settings.RESTRICT_UPLOAD_FILE_TYPE = "denylist"
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    response = client.post(
        "/api/v1.0/items/",
        {
            "size": 8,
            "type": ItemTypeChoices.FILE,
            "filename": filename,
        },
        format="json",
    )

    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "attr": "filename",
                "code": "item_create_file_extension_not_allowed",
                "detail": "This file extension is not allowed.",
            },
        ],
        "type": "validation_error",
    }


@pytest.mark.parametrize("filename", ["file.notallowed", "file.pdf", "file"])
def test_api_items_create_file_authenticated_not_denied_extension(settings, filename):
    """
    Creating a file with an extension that is not denied should work in denylist mode.
    """
    settings.RESTRICT_UPLOAD_FILE_TYPE = "denylist"
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    response = client.post(
        "/api/v1.0/items/",
        {
            "size": 8,
            "type": ItemTypeChoices.FILE,
            "filename": filename,
        },
        format="json",
    )

    assert response.status_code == 201
    item = Item.objects.get()
    assert item.title == filename


def test_api_items_create_authenticated_title_null():
    """It should not be possible to create several items with a null title."""
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.post("/api/v1.0/items/", {"type": ItemTypeChoices.FOLDER}, format="json")

    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "attr": "title",
                "code": "item_create_folder_title_required",
                "detail": "This field is required for folders.",
            },
        ],
        "type": "validation_error",
    }


def test_api_items_create_force_id_success():
    """It should be possible to force the item ID when creating a   item."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    forced_id = uuid4()

    response = client.post(
        "/api/v1.0/items/",
        {
            "id": str(forced_id),
            "title": "my item",
            "type": ItemTypeChoices.FOLDER,
        },
        format="json",
    )

    assert response.status_code == 201
    items = Item.objects.all()
    assert len(items) == 1
    assert items[0].id == forced_id


def test_api_items_create_force_id_existing():
    """
    It should not be possible to use the ID of an existing item when forcing ID on creation.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory()

    response = client.post(
        "/api/v1.0/items/",
        {
            "id": str(item.id),
            "title": "my item",
            "type": ItemTypeChoices.FOLDER,
        },
        format="json",
    )

    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "attr": "id",
                "code": "item_create_existing_id",
                "detail": "An item with this ID already exists. You cannot override it.",
            },
        ],
        "type": "validation_error",
    }


@pytest.mark.django_db(transaction=True)
def test_api_items_create_item_race_condition():
    """
    It should be possible to create several items at the same time
    without causing any race conditions or data integrity issues.
    """

    def create_item(title):
        user = factories.UserFactory()
        client = APIClient()
        client.force_login(user)
        return client.post(
            "/api/v1.0/items/",
            {
                "title": title,
                "type": ItemTypeChoices.FOLDER,
            },
            format="json",
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        future1 = executor.submit(create_item, "my item 1")
        future2 = executor.submit(create_item, "my item 2")

        response1 = future1.result()
        response2 = future2.result()

        assert response1.status_code == 201
        assert response2.status_code == 201


def test_api_items_create_file_authenticated_success_invalid_filename():
    """
    Authenticated users should be able to create a file item and must provide a filename.
    When the filename is invalid it should be sanitize in order to be used with a filesystem.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    now = timezone.now()
    with freeze_time(now):
        response = client.post(
            "/api/v1.0/items/",
            {
                "size": 8,
                "type": ItemTypeChoices.FILE,
                "filename": "><img src=x onerror=alert()>␊.txt",
            },
            format="json",
        )
    assert response.status_code == 201
    item = Item.objects.get()
    assert item.title == "><img src=x onerror=alert()>␊.txt"
    assert item.link_reach == "restricted"
    assert item.accesses.filter(role="owner", user=user).exists()
    assert item.type == ItemTypeChoices.FILE
    assert item.filename == "img_srcx_onerroralert.txt"

    assert response.json().get("policy") is not None

    policy = response.json()["policy"]
    policy_parsed = urlparse(policy)

    assert policy_parsed.scheme == "http"
    assert policy_parsed.netloc == "localhost:9000"
    assert policy_parsed.path == f"/drive-media-storage/item/{item.id!s}/img_srcx_onerroralert.txt"

    query_params = parse_qs(policy_parsed.query)

    assert query_params.pop("X-Amz-Algorithm") == ["AWS4-HMAC-SHA256"]
    assert query_params.pop("X-Amz-Credential") == [
        f"drive/{now.strftime('%Y%m%d')}/eu-east-1/s3/aws4_request"
    ]
    assert query_params.pop("X-Amz-Date") == [now.strftime("%Y%m%dT%H%M%SZ")]
    assert query_params.pop("X-Amz-Expires") == ["60"]
    assert query_params.pop("X-Amz-SignedHeaders") == ["content-length;host;x-amz-acl"]
    assert query_params.pop("X-Amz-Signature") is not None

    assert len(query_params) == 0


@pytest.mark.parametrize("reason", [None, "user_quota_exceeded"])
@pytest.mark.parametrize("message", [None, "Hello World"])
@mock.patch("core.api.viewsets.get_entitlements_backend")
def test_api_items_create_file_entitlements_backend_returns_falsy(
    mock_get_entitlements_backend, message, reason
):
    """
    Creating a file at the root is gated on the upload entitlement, just like
    creating one in a folder: an over quota user must not grow their storage
    from anywhere in the tree.
    """
    mock_entitlement_backend = mock.Mock()
    return_value = {"result": False}
    if message:
        return_value["message"] = message
    if reason:
        return_value["reason"] = reason
    mock_entitlement_backend.can_upload.return_value = return_value
    mock_get_entitlements_backend.return_value = mock_entitlement_backend

    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    response = client.post(
        "/api/v1.0/items/",
        {
            "type": ItemTypeChoices.FILE,
            "filename": "file.txt",
            "size": 8,
        },
    )

    assert response.status_code == 403
    assert response.json() == {
        "type": "client_error",
        "errors": [
            {
                "code": reason or "permission_denied",
                "detail": message or "You do not have permission to upload files.",
                "attr": None,
            }
        ],
    }
    assert not Item.objects.exists()


@mock.patch("core.api.viewsets.get_entitlements_backend")
def test_api_items_create_file_from_template_entitlements_backend_returns_falsy(
    mock_get_entitlements_backend,
):
    """
    Template based creation finalizes the item itself, so it never goes through
    the upload-ended gate: the entitlement must be checked upfront or the file
    is created and its bytes stored for free.
    """
    mock_entitlement_backend = mock.Mock()
    mock_entitlement_backend.can_upload.return_value = {
        "result": False,
        "reason": "user_quota_exceeded",
    }
    mock_get_entitlements_backend.return_value = mock_entitlement_backend

    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    response = client.post(
        "/api/v1.0/items/",
        {
            "type": ItemTypeChoices.FILE,
            "title": "my document",
            "extension": "odt",
        },
    )

    assert response.status_code == 403
    assert response.json()["errors"][0]["code"] == "user_quota_exceeded"
    assert not Item.objects.exists()


@mock.patch("core.api.viewsets.get_entitlements_backend")
def test_api_items_create_folder_entitlements_backend_returns_falsy(
    mock_get_entitlements_backend,
):
    """Folders hold no bytes: they stay creatable when the upload entitlement is falsy."""
    mock_entitlement_backend = mock.Mock()
    mock_entitlement_backend.can_upload.return_value = {
        "result": False,
        "reason": "user_quota_exceeded",
    }
    mock_get_entitlements_backend.return_value = mock_entitlement_backend

    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    response = client.post(
        "/api/v1.0/items/",
        {
            "type": ItemTypeChoices.FOLDER,
            "title": "my folder",
        },
    )

    assert response.status_code == 201
    assert Item.objects.get().type == ItemTypeChoices.FOLDER


def test_api_items_create_file_from_template_posthog_event(posthog_capture_mock):
    """Creating a file from a template should send an 'item_created_from_template' event."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    response = client.post(
        "/api/v1.0/items/",
        {
            "type": ItemTypeChoices.FILE,
            "title": "my document",
            "extension": "odt",
        },
    )

    assert response.status_code == 201
    item = Item.objects.get(id=response.json()["id"])
    posthog_capture_mock.assert_called_once_with(
        "item_created_from_template", distinct_id=user.email, properties=mock.ANY
    )
    properties = posthog_capture_mock.call_args.kwargs["properties"]
    assert properties.items() >= {"extension": "odt", "item_id": item.id}.items()


def test_api_items_create_file_with_upload_hash(settings):
    """With the blob storage enabled, the policy should sign the hash that the client sends."""
    settings.BLOB_STORAGE_ENABLED = True
    client = APIClient()
    client.force_login(factories.UserFactory())
    upload_hash = "0123456789abcdef" * 4

    response = client.post(
        "/api/v1.0/items/",
        {
            "size": 8,
            "type": ItemTypeChoices.FILE,
            "filename": "file.txt",
            "upload_hash": upload_hash,
        },
        format="json",
    )

    assert response.status_code == 201
    assert "upload_hash" not in response.json()
    item = Item.objects.get()
    assert item.upload_hash == upload_hash
    assert item.blob is None

    policy_parsed = urlparse(response.json()["policy"])
    assert item.file_key == f"blob-uploads/{item.id}"
    assert policy_parsed.path == f"/drive-media-storage/{item.file_key}"
    signed_headers = parse_qs(policy_parsed.query)["X-Amz-SignedHeaders"][0]
    assert "x-amz-checksum-sha256" in signed_headers.split(";")


def test_api_items_create_file_with_upload_hash_blob_storage_disabled():
    """With the blob storage disabled, the hash that the client sends should be ignored."""
    client = APIClient()
    client.force_login(factories.UserFactory())

    response = client.post(
        "/api/v1.0/items/",
        {
            "size": 8,
            "type": ItemTypeChoices.FILE,
            "filename": "file.txt",
            "upload_hash": "0123456789abcdef" * 4,
        },
        format="json",
    )

    assert response.status_code == 201
    item = Item.objects.get()
    assert item.upload_hash is None
    policy_parsed = urlparse(response.json()["policy"])
    assert policy_parsed.path == f"/drive-media-storage/item/{item.id}/file.txt"
    signed_headers = parse_qs(policy_parsed.query)["X-Amz-SignedHeaders"][0]
    assert "x-amz-checksum-sha256" not in signed_headers.split(";")


@pytest.mark.parametrize(
    "upload_hash",
    ["0123456789ABCDEF" * 4, "0123456789abcdef" * 3, "0123456789abcdeg" * 4],
)
def test_api_items_create_file_with_invalid_upload_hash(upload_hash, settings):
    """A hash that is not a SHA-256 in lowercase hexadecimal should be refused."""
    settings.BLOB_STORAGE_ENABLED = True
    client = APIClient()
    client.force_login(factories.UserFactory())

    response = client.post(
        "/api/v1.0/items/",
        {
            "size": 8,
            "type": ItemTypeChoices.FILE,
            "filename": "file.txt",
            "upload_hash": upload_hash,
        },
        format="json",
    )

    assert response.status_code == 400
    assert not Item.objects.exists()
