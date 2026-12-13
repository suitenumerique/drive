"""
Tests for items API endpoint in drive's core app: create children from template
"""

import hashlib
from unittest import mock

from django.core.files.storage import default_storage

import pytest
from rest_framework.test import APIClient

from core import factories
from core.models import Blob, Item, ItemTypeChoices, ItemUploadStateChoices

pytestmark = pytest.mark.django_db


def test_api_items_children_from_template_anonymous():
    """Anonymous users should not be allowed to create items from template."""
    item = factories.ItemFactory(type=ItemTypeChoices.FOLDER)

    items_created = Item.objects.count()

    response = APIClient().post(
        f"/api/v1.0/items/{item.id!s}/children/",
        {
            "title": "my document",
            "extension": "odt",
            "type": "file",
        },
    )

    assert response.status_code == 401
    assert Item.objects.count() == items_created
    assert response.json() == {
        "type": "client_error",
        "errors": [
            {
                "code": "not_authenticated",
                "detail": "Authentication credentials were not provided.",
                "attr": None,
            }
        ],
    }


def test_api_items_children_from_template_authenticated_forbidden():
    """
    Authenticated users with no access on an item should not be allowed
    to create items from template.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(link_reach="restricted", type=ItemTypeChoices.FOLDER)

    items_created = Item.objects.count()

    response = client.post(
        f"/api/v1.0/items/{item.id!s}/children/",
        {
            "title": "my document",
            "extension": "odt",
            "type": "file",
        },
    )

    assert response.status_code == 403
    assert Item.objects.count() == items_created


@pytest.mark.parametrize("role", ["editor", "administrator", "owner"])
def test_api_items_children_from_template_authenticated_success(role):
    """
    Authenticated users with write access on an item should be able
    to create items from template.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(link_reach="restricted", type=ItemTypeChoices.FOLDER)
    factories.UserItemAccessFactory(user=user, item=item, role=role)

    response = client.post(
        f"/api/v1.0/items/{item.id!s}/children/",
        {
            "title": "my document",
            "extension": "odt",
            "type": "file",
        },
    )

    assert response.status_code == 201

    child = Item.objects.get(id=response.json()["id"])
    assert child.title == "my document"
    assert child.filename == "my document.odt"
    assert child.type == ItemTypeChoices.FILE
    assert child.parent() == item
    assert child.creator == user
    assert child.upload_state == ItemUploadStateChoices.READY
    assert child.size > 0
    assert child.mimetype is not None


def test_api_items_children_from_template_blob_storage_enabled(settings):
    """With the blob storage enabled, the files of one template should share one blob."""
    settings.BLOB_STORAGE_ENABLED = True
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    item = factories.ItemFactory(users=[(user, "owner")], type=ItemTypeChoices.FOLDER)

    children = []
    for title in ("first", "second"):
        response = client.post(
            f"/api/v1.0/items/{item.id!s}/children/",
            {"title": title, "extension": "odt", "type": "file"},
        )
        assert response.status_code == 201
        children.append(Item.objects.get(id=response.json()["id"]))

    first, second = children[0], children[1]
    assert first.blob is not None
    assert first.blob == second.blob
    assert first.blob.size == first.size
    # The content of a template needs no analysis.
    assert first.blob.upload_state == ItemUploadStateChoices.READY
    assert first.upload_state == ItemUploadStateChoices.READY
    assert first.file_key == f"blobs/{first.blob.hash}"
    with default_storage.open(first.file_key, "rb") as file:
        assert hashlib.sha256(file.read()).hexdigest() == first.blob.hash
    assert not default_storage.exists(f"{first.key_base}/{first.filename}")
    # The content of the template is the first version of each file.
    for child in children:
        (version,) = child.versions.all()
        assert (version.rank, version.blob, version.author) == (0, child.blob, user)


def test_api_items_children_from_template_blob_storage_enabled_suspicious_content(settings):
    """A file from a template should take the verdict that the content of the template has."""
    settings.BLOB_STORAGE_ENABLED = True
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    item = factories.ItemFactory(users=[(user, "owner")], type=ItemTypeChoices.FOLDER)
    data = {"extension": "odt", "type": "file"}
    response = client.post(f"/api/v1.0/items/{item.id!s}/children/", {"title": "first", **data})
    blob = Item.objects.get(id=response.json()["id"]).blob
    Blob.objects.filter(pk=blob.pk).update(
        upload_state=ItemUploadStateChoices.SUSPICIOUS, malware_detection_info={"error": "virus"}
    )

    response = client.post(f"/api/v1.0/items/{item.id!s}/children/", {"title": "second", **data})

    assert response.status_code == 201
    # The file has its content: the response gives no policy to upload one.
    assert response.json()["policy"] is None
    child = Item.objects.get(id=response.json()["id"])
    assert child.blob == blob
    assert child.upload_state == ItemUploadStateChoices.SUSPICIOUS
    assert child.malware_detection_info == {"error": "virus"}


@pytest.mark.parametrize("extension", ["odt", "ods", "odp"])
def test_api_items_children_from_template_valid_extensions(extension):
    """
    It should be possible to create items from template with all valid extensions.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    access = factories.UserItemAccessFactory(
        user=user, role="owner", item__type=ItemTypeChoices.FOLDER
    )

    response = client.post(
        f"/api/v1.0/items/{access.item.id!s}/children/",
        {
            "title": "my document",
            "extension": extension,
            "type": "file",
        },
    )

    assert response.status_code == 201

    child = Item.objects.get(id=response.json()["id"])
    assert child.title == "my document"
    assert child.filename == f"my document.{extension}"
    assert child.upload_state == ItemUploadStateChoices.READY


def test_api_items_children_from_template_invalid_extension():
    """
    Creating an item from template with an invalid extension should fail.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    access = factories.UserItemAccessFactory(
        user=user, role="owner", item__type=ItemTypeChoices.FOLDER
    )

    items_created = Item.objects.count()

    response = client.post(
        f"/api/v1.0/items/{access.item.id!s}/children/",
        {
            "title": "my document",
            "extension": "docx",
            "type": "file",
        },
    )

    assert response.status_code == 400
    assert Item.objects.count() == items_created
    assert response.json() == {
        "type": "validation_error",
        "errors": [
            {
                "attr": "extension",
                "code": "invalid_choice",
                "detail": '"docx" is not a valid choice.',
            }
        ],
    }


def test_api_items_children_from_template_missing_title():
    """
    Creating an item from template without a title should fail.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    access = factories.UserItemAccessFactory(
        user=user, role="owner", item__type=ItemTypeChoices.FOLDER
    )

    items_created = Item.objects.count()

    response = client.post(
        f"/api/v1.0/items/{access.item.id!s}/children/",
        {
            "extension": "odt",
            "type": "file",
        },
    )

    assert response.status_code == 400
    assert Item.objects.count() == items_created
    assert response.json() == {
        "type": "validation_error",
        "errors": [
            {
                "attr": "title",
                "code": "invalid",
                "detail": "This field is required.",
            }
        ],
    }


def test_api_items_children_from_template_empty_title():
    """
    Creating an item from template with an empty title should fail.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    access = factories.UserItemAccessFactory(
        user=user, role="owner", item__type=ItemTypeChoices.FOLDER
    )

    items_created = Item.objects.count()

    response = client.post(
        f"/api/v1.0/items/{access.item.id!s}/children/",
        {
            "title": "",
            "extension": "odt",
            "type": "file",
        },
    )

    assert response.status_code == 400
    assert Item.objects.count() == items_created
    assert response.json() == {
        "type": "validation_error",
        "errors": [
            {
                "attr": "title",
                "code": "blank",
                "detail": "This field may not be blank.",
            }
        ],
    }


@mock.patch("core.api.viewsets.default_storage")
def test_api_items_children_from_template_storage_error(mock_storage):
    """
    Test that storage errors are handled properly and the item is cleaned up.
    """
    mock_storage.save.side_effect = Exception("Storage unavailable")

    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    access = factories.UserItemAccessFactory(
        user=user, role="owner", item__type=ItemTypeChoices.FOLDER
    )

    items_created = Item.objects.count()

    response = client.post(
        f"/api/v1.0/items/{access.item.id!s}/children/",
        {
            "title": "my document",
            "extension": "odt",
            "type": "file",
        },
    )

    assert response.status_code == 400
    assert Item.objects.count() == items_created
    assert response.json() == {
        "type": "validation_error",
        "errors": [
            {
                "attr": "detail",
                "code": "storage_upload_error",
                "detail": "Error uploading file to storage.",
            }
        ],
    }


def test_api_items_children_from_template_title_already_existing():
    """
    Creating an item from template with a title that already exists at the same level
    should automatically add a number to the title.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    access = factories.UserItemAccessFactory(
        user=user, role="owner", item__type=ItemTypeChoices.FOLDER
    )
    factories.ItemFactory(parent=access.item, title="my document", type=ItemTypeChoices.FILE)

    response = client.post(
        f"/api/v1.0/items/{access.item.id!s}/children/",
        {
            "title": "my document",
            "extension": "odt",
            "type": "file",
        },
    )

    assert response.status_code == 201
    assert response.json()["title"] == "my document_01"


@pytest.mark.parametrize(
    "extension,expected_mimetype",
    [
        ("odt", "application/vnd.oasis.opendocument.text"),
        ("ods", "application/vnd.oasis.opendocument.spreadsheet"),
        ("odp", "application/vnd.oasis.opendocument.presentation"),
    ],
)
def test_api_items_children_from_template_correct_mimetype(extension, expected_mimetype):
    """
    Items created from template should have the correct MIME type set.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    access = factories.UserItemAccessFactory(
        user=user, role="owner", item__type=ItemTypeChoices.FOLDER
    )

    response = client.post(
        f"/api/v1.0/items/{access.item.id!s}/children/",
        {
            "title": "my document",
            "extension": extension,
            "type": "file",
        },
    )

    assert response.status_code == 201

    child = Item.objects.get(id=response.json()["id"])
    assert child.mimetype == expected_mimetype


def test_api_items_children_from_template_title_with_slash_is_sanitized():
    """
    Creating a file from template with a slash in the title should
    produce a sanitized filename (no slash in the stored filename).
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    access = factories.UserItemAccessFactory(
        user=user, role="owner", item__type=ItemTypeChoices.FOLDER
    )

    response = client.post(
        f"/api/v1.0/items/{access.item.id!s}/children/",
        {
            "title": "30/03/30 - liste à faire",
            "extension": "odt",
            "type": "file",
        },
    )

    assert response.status_code == 201

    child = Item.objects.get(id=response.json()["id"])
    assert child.filename == "30-03-30 - liste à faire.odt"


@mock.patch("core.api.viewsets.get_entitlements_backend")
def test_api_items_children_from_template_entitlements_backend_returns_falsy(
    mock_get_entitlements_backend,
):
    """
    We should not be able to create items from template if the quota is exceeded.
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

    access = factories.UserItemAccessFactory(
        user=user, role="owner", item__type=ItemTypeChoices.FOLDER
    )

    response = client.post(
        f"/api/v1.0/items/{access.item.id!s}/children/",
        {
            "title": "my document",
            "extension": "odt",
            "type": "file",
        },
    )

    assert response.status_code == 403
    assert response.json()["errors"][0]["code"] == "user_quota_exceeded"
    assert not Item.objects.filter(title="my document").exists()
