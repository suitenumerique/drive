"""
Test the item duplicate action API endpoint in drive's core app.
"""

import secrets
from unittest import mock

from django.test import override_settings

import pytest
from rest_framework.test import APIClient

from core import entitlements, factories, models
from core.services import blobs
from core.tests.conftest import TEAM, USER, VIA

pytestmark = pytest.mark.django_db


@override_settings(
    ENTITLEMENTS_BACKEND="core.entitlements.backends.local.LocalEntitlementsBackend",
    ENTITLEMENTS_BACKEND_PARAMETERS={"default_storage_limit": 1000},
)
def test_api_items_duplicate_over_quota():
    """
    An over-quota user should not be able to grow their storage usage by
    duplicating a file (the duplicator becomes creator of the sized copy).
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    # The user already exceeds their storage limit with their own files.
    factories.ItemFactory(type=models.ItemTypeChoices.FILE, creator=user, size=2000)

    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        mimetype="text/plain",
        filename="myfile.txt",
        size=100,
        users=[(user, models.RoleChoices.EDITOR)],
    )

    response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 403
    # The can_upload reason is exposed as the error code so the frontend can
    # show a specific, translatable message.
    assert response.json()["errors"][0]["code"] == "user_quota_exceeded"
    assert not models.Item.objects.filter(
        upload_state=models.ItemUploadStateChoices.DUPLICATING
    ).exists()


def test_api_items_duplicate_anonymous_user():
    """Anonymous users should not be able to duplicate items."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach="public",
        link_role="editor",
    )

    response = APIClient().post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 401
    assert response.json() == {
        "errors": [
            {
                "attr": None,
                "code": "not_authenticated",
                "detail": "Authentication credentials were not provided.",
            },
        ],
        "type": "client_error",
    }


def test_api_items_duplicate_authenticated_no_access():
    """Authenticated users without any access to an item should not be able to duplicate it."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.RESTRICTED,
    )

    response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 403


@pytest.mark.parametrize("role", models.RoleChoices.values)
def test_api_items_duplicate_authenticated_sufficient_role(role):
    """
    Authenticated users with editor, administrator or owner role should be able
    to duplicate a ready file item.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        mimetype="text/plain",
        filename="myfile.txt",
        description="A description",
        users=[(user, role)],
    )

    with mock.patch("core.tasks.item.duplicate_file.delay") as mock_delay:
        response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 201
    response_data = response.json()

    # The task should have been triggered
    mock_delay.assert_called_once()

    # The duplicated item should be a different object
    assert response_data["id"] != str(item.id)

    # The duplicated item should have the same title, mimetype, filename, description
    assert response_data["title"] == f"Copy of {item.title}"
    assert response_data["mimetype"] == item.mimetype
    assert response_data["filename"] == item.filename
    assert response_data["description"] == item.description
    assert response_data["type"] == models.ItemTypeChoices.FILE

    # A new item should exist in the database
    duplicated_item = models.Item.objects.get(id=response_data["id"])
    assert duplicated_item.creator == user


@pytest.mark.parametrize("role", models.RoleChoices.values)
def test_api_items_duplicate_authenticated_sufficient_role_in_french(role):
    """
    Authenticated users with editor, administrator or owner role should be able
    to duplicate a ready file item with a translated duplicata name.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    # set drive cookie language to fr-FR
    client.cookies["drive_language"] = "fr-FR"
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        mimetype="text/plain",
        filename="myfile.txt",
        description="A description",
        users=[(user, role)],
    )

    with mock.patch("core.tasks.item.duplicate_file.delay") as mock_delay:
        response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 201
    response_data = response.json()

    # The task should have been triggered
    mock_delay.assert_called_once()

    # The duplicated item should be a different object
    assert response_data["id"] != str(item.id)

    # The duplicated item should have the same title, mimetype, filename, description
    assert response_data["title"] == f"Copie de {item.title}"
    assert response_data["mimetype"] == item.mimetype
    assert response_data["filename"] == item.filename
    assert response_data["description"] == item.description
    assert response_data["type"] == models.ItemTypeChoices.FILE

    # A new item should exist in the database
    duplicated_item = models.Item.objects.get(id=response_data["id"])
    assert duplicated_item.creator == user


@pytest.mark.parametrize("via", VIA)
def test_api_items_duplicate_via_user_or_team(via, mock_user_teams):
    """Users with access via a user or team role should be able to duplicate items."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        link_reach=models.LinkReachChoices.RESTRICTED,
    )

    if via == USER:
        factories.UserItemAccessFactory(item=item, user=user, role="editor")
    elif via == TEAM:
        mock_user_teams.return_value = ["lasuite"]
        factories.TeamItemAccessFactory(item=item, team="lasuite", role="editor")

    with mock.patch("core.tasks.item.duplicate_file.delay") as mock_delay:
        response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 201
    mock_delay.assert_called_once()


def test_api_items_duplicate_folder_not_allowed():
    """Folders cannot be duplicated."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )

    response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 403


@pytest.mark.parametrize(
    "upload_state",
    [
        *(
            state
            for state in models.ItemUploadStateChoices.values
            if state
            not in [
                models.ItemUploadStateChoices.READY,
                models.ItemUploadStateChoices.SUSPICIOUS,
            ]
        ),
    ],
)
def test_api_items_duplicate_non_ready_file_not_allowed(upload_state):
    """Only files with upload_state=READY can be duplicated."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        users=[(user, "owner")],
        update_upload_state=upload_state,
    )

    response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 403


def test_api_items_duplicate_suspicious_file_not_allowed():
    """
    Files with SUSPICIOUS upload_state cannot be duplicated.
    Suspicious items are only visible to their creator, so a non-creator owner
    gets a 404.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    # The user is the creator so the item is accessible, but SUSPICIOUS means
    # the duplicate ability is not granted (upload_state != READY).
    item = factories.ItemFactory(
        creator=user,
        type=models.ItemTypeChoices.FILE,
        users=[(user, "owner")],
        update_upload_state=models.ItemUploadStateChoices.SUSPICIOUS,
    )

    response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 403


def test_api_items_duplicate_in_folder():
    """
    Duplicating a file that lives inside a folder should place the duplicate
    in the same folder.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    parent_folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        users=[(user, "owner")],
        parent=parent_folder,
    )

    with mock.patch("core.tasks.item.duplicate_file.delay") as mock_delay:
        response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 201
    mock_delay.assert_called_once()

    duplicated_item = models.Item.objects.get(id=response.json()["id"])

    # The duplicate should be in the same folder as the original
    assert duplicated_item.parent() == parent_folder


def test_api_items_duplicate_in_folder_reader():
    """
    Duplicating a file that lives inside a folder where the user has reader role
    should place the duplicate item at the root's user.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    parent_folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, models.RoleChoices.READER)],
    )
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        parent=parent_folder,
    )

    assert parent_folder.get_role(user) == models.RoleChoices.READER
    assert item.get_role(user) == models.RoleChoices.READER

    with mock.patch("core.tasks.item.duplicate_file.delay") as mock_delay:
        response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 201
    mock_delay.assert_called_once()

    duplicated_item = models.Item.objects.get(id=response.json()["id"])

    # The duplicate should be in at root's user
    assert duplicated_item.parent() is None
    assert duplicated_item.get_role(user) == models.RoleChoices.OWNER
    assert duplicated_item.creator == user
    assert duplicated_item.upload_state == models.ItemUploadStateChoices.DUPLICATING


@pytest.mark.parametrize(
    "link_role, expected_in_folder",
    [(models.LinkRoleChoices.READER, False), (models.LinkRoleChoices.EDITOR, True)],
)
def test_api_items_duplicate_in_folder_through_link(link_role, expected_in_folder):
    """
    Duplicating a file reached through a public link should place the duplicate in
    its folder only if the link lets the user create files there.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    parent_folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        link_reach=models.LinkReachChoices.PUBLIC,
        link_role=link_role,
    )
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        parent=parent_folder,
        link_reach=None,
    )

    with mock.patch("core.tasks.item.duplicate_file.delay"):
        response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 201
    duplicated_item = models.Item.objects.get(id=response.json()["id"])

    if expected_in_folder:
        assert duplicated_item.parent() == parent_folder
    else:
        assert duplicated_item.parent() is None
        assert duplicated_item.get_role(user) == models.RoleChoices.OWNER


def test_api_items_duplicate_at_root():
    """
    Duplicating a file at root level should place the duplicate at root level
    with link_reach set to RESTRICTED.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        users=[(user, "owner")],
    )

    with mock.patch("core.tasks.item.duplicate_file.delay") as mock_delay:
        response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 201
    mock_delay.assert_called_once()

    duplicated_item = models.Item.objects.get(id=response.json()["id"])

    # The duplicate should be at root level (no parent)
    assert duplicated_item.parent() is None
    assert duplicated_item.link_reach == models.LinkReachChoices.RESTRICTED
    assert duplicated_item.get_role(user) == models.RoleChoices.OWNER
    assert duplicated_item.creator == user
    assert duplicated_item.upload_state == models.ItemUploadStateChoices.DUPLICATING


def test_api_items_duplicate_celery_task_called_with_correct_args():
    """
    The duplicate_file celery task should be called with the correct item ids.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        users=[(user, "owner")],
    )

    with mock.patch("core.tasks.item.duplicate_file.delay") as mock_delay:
        response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 201

    duplicated_item_id = response.json()["id"]
    mock_delay.assert_called_once_with(
        item_to_duplicate_id=item.id,
        duplicated_item_id=models.Item.objects.get(id=duplicated_item_id).id,
    )


def test_api_items_duplicate_creator_is_requester():
    """
    The user who triggers the duplicate action should become the creator
    of the duplicated item, regardless of the original item's creator.
    """
    original_creator = factories.UserFactory()
    duplicator = factories.UserFactory()
    client = APIClient()
    client.force_login(duplicator)

    item = factories.ItemFactory(
        creator=original_creator,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        users=[(original_creator, "owner"), (duplicator, "editor")],
    )

    with mock.patch("core.tasks.item.duplicate_file.delay"):
        response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 201

    duplicated_item = models.Item.objects.get(id=response.json()["id"])
    assert duplicated_item.creator == duplicator
    assert duplicated_item.upload_state == models.ItemUploadStateChoices.DUPLICATING


def test_api_items_duplicate_deleted_item():
    """Deleted items should not be duplicable."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        users=[(user, "owner")],
    )
    item.soft_delete()

    response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 403


# Posthog events


def test_api_items_duplicate_posthog_event(posthog_capture_mock):
    """Duplicating an item should send an 'item_duplicate' event."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        mimetype="text/plain",
        filename="myfile.txt",
        users=[(user, "owner")],
    )

    with mock.patch("core.tasks.item.duplicate_file.delay"):
        response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 201

    duplicated_item = models.Item.objects.get(id=response.json()["id"])
    posthog_capture_mock.assert_called_once_with(
        "item_duplicate", distinct_id=user.email, properties=mock.ANY
    )
    properties = posthog_capture_mock.call_args.kwargs["properties"]
    assert properties.items() >= {"item_id": duplicated_item.id}.items()


def _file_with_blob(user, blob_state=models.ItemUploadStateChoices.READY):
    """Create a ready file attached to a blob."""
    blob = factories.BlobFactory(upload_state=blob_state)
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        mimetype="text/plain",
        filename="myfile.txt",
        size=blob.size,
        blob=blob,
        users=[(user, "owner")],
    )
    return item, blob


def test_api_items_duplicate_item_with_blob():
    """The duplicate of a file attached to a blob should take this blob in the request,
    without a task and without a copy."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    item, blob = _file_with_blob(user)

    with mock.patch("core.tasks.item.duplicate_file.delay") as mock_delay:
        response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 201
    mock_delay.assert_not_called()
    assert response.json()["upload_state"] == models.ItemUploadStateChoices.READY
    duplicated_item = models.Item.objects.get(id=response.json()["id"])
    assert duplicated_item.blob == blob
    assert duplicated_item.size == blob.size
    assert duplicated_item.mimetype == "text/plain"
    assert duplicated_item.filename == "myfile.txt"
    assert duplicated_item.upload_state == models.ItemUploadStateChoices.READY
    # The copy starts with its own history: the content that it took is its first version.
    (version,) = duplicated_item.versions.all()
    assert (version.rank, version.blob, version.author) == (0, blob, user)
    assert not item.versions.exists()


def test_api_items_duplicate_item_with_blob_in_analysis():
    """The duplicate of a ready file whose blob has no verdict should wait for the analysis."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    # An editor keeps its file ready during the analysis of the content that it saved.
    item, blob = _file_with_blob(user, blob_state=models.ItemUploadStateChoices.ANALYZING)

    with mock.patch("core.tasks.item.duplicate_file.delay") as mock_delay:
        response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 201
    mock_delay.assert_not_called()
    duplicated_item = models.Item.objects.get(id=response.json()["id"])
    assert duplicated_item.blob == blob
    assert duplicated_item.upload_state == models.ItemUploadStateChoices.ANALYZING


def test_api_items_duplicate_item_with_blob_content_saved_during_the_request():
    """The duplicate should have the content and the size that the request read.
    An editor that saves another content during the request does not change them."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    item, blob = _file_with_blob(user)
    # The workers share the storage: no other test must use this content.
    new_content = secrets.token_bytes(48)
    can_upload = entitlements.get_entitlements_backend().can_upload

    def save_content_then_check(*args, **kwargs):
        """Save a new content, as an editor does, after the request read the file."""
        with mock.patch.object(blobs.malware_detection, "analyse_file"):
            blobs.write_item_content(models.Item.objects.get(pk=item.pk), new_content)
        return can_upload(*args, **kwargs)

    with mock.patch.object(
        type(entitlements.get_entitlements_backend()),
        "can_upload",
        side_effect=save_content_then_check,
    ):
        response = client.post(f"/api/v1.0/items/{item.id!s}/duplicate/")

    assert response.status_code == 201
    item.refresh_from_db()
    assert item.blob != blob
    assert item.size == len(new_content)
    duplicated_item = models.Item.objects.get(id=response.json()["id"])
    assert duplicated_item.blob == blob
    assert duplicated_item.size == blob.size
    assert duplicated_item.upload_state == models.ItemUploadStateChoices.READY
