"""
Tests for the asynchronous folder export endpoints.
"""

import io
import uuid
import zipfile
from unittest import mock

from django.conf import settings
from django.core.files.storage import default_storage

import pytest
from rest_framework.test import APIClient

from core import factories, models
from core.services.item_exports import export_storage_key
from core.tests.conftest import TEAM, USER, VIA

pytestmark = pytest.mark.django_db


def _read_archive(file_key):
    """Open the ZIP archive stored at file_key."""
    with default_storage.open(file_key, "rb") as fh:
        payload = fh.read()
    return zipfile.ZipFile(io.BytesIO(payload))


def test_api_items_export_get_method_not_allowed():
    """The export endpoint only accepts POST: the archive is built in the background."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, models.RoleChoices.OWNER)],
    )

    response = client.get(f"/api/v1.0/items/{folder.pk}/export/")

    assert response.status_code == 405


def test_api_items_export_anonymous_public():
    """Anonymous users can export a public folder."""
    folder = factories.ItemFactory(
        link_reach="public",
        type=models.ItemTypeChoices.FOLDER,
        title="public-folder",
    )
    factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"hello",
        upload_bytes__filename="hello.txt",
    )

    response = APIClient().post(f"/api/v1.0/items/{folder.pk}/export/")

    assert response.status_code == 201
    data = response.json()
    # Celery runs eagerly in tests, so the archive is already built
    assert data["state"] == models.ItemExportStateChoices.READY
    assert data["item"] == str(folder.pk)
    assert data["download_url"].endswith(
        f"/api/v1.0/items/{folder.pk}/export/{data['id']}/download/"
    )

    export = models.ItemExport.objects.get(pk=data["id"])
    assert export.file_key == export_storage_key(folder.pk, export.pk)
    with _read_archive(export.file_key) as archive:
        assert archive.namelist() == ["hello.txt"]
        assert archive.read("hello.txt") == b"hello"


@pytest.mark.parametrize("reach", ["authenticated", "restricted"])
def test_api_items_export_anonymous_authenticated_or_restricted(reach):
    """Anonymous users cannot export folders that are not public."""
    folder = factories.ItemFactory(link_reach=reach, type=models.ItemTypeChoices.FOLDER)

    response = APIClient().post(f"/api/v1.0/items/{folder.pk}/export/")

    assert response.status_code == 401


def test_api_items_export_authenticated_restricted():
    """Authenticated users without access cannot export a restricted folder."""
    folder = factories.ItemFactory(link_reach="restricted", type=models.ItemTypeChoices.FOLDER)
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{folder.pk}/export/")

    assert response.status_code == 403


@pytest.mark.parametrize("via", VIA)
def test_api_items_export_related(via, mock_user_teams):
    """Users with direct or team access can export a folder."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    folder = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, title="my-folder")
    factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"# readme",
        upload_bytes__filename="readme.md",
    )

    if via == USER:
        factories.UserItemAccessFactory(item=folder, user=user)
    elif via == TEAM:
        mock_user_teams.return_value = ["lasuite", "unknown"]
        factories.TeamItemAccessFactory(item=folder, team="lasuite")

    response = client.post(f"/api/v1.0/items/{folder.pk}/export/")

    assert response.status_code == 201
    export = models.ItemExport.objects.get(pk=response.json()["id"])
    with _read_archive(export.file_key) as archive:
        assert archive.read("readme.md") == b"# readme"


def test_api_items_export_item_not_a_folder():
    """Files cannot be exported through the folder export endpoint."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        users=[(user, models.RoleChoices.OWNER)],
    )

    response = client.post(f"/api/v1.0/items/{item.pk}/export/")

    assert response.status_code == 403


def test_api_items_export_preserves_hierarchy():
    """Files keep their relative paths in the exported zip."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    root = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        title="root",
        users=[(user, models.RoleChoices.OWNER)],
    )
    sub = factories.ItemFactory(parent=root, type=models.ItemTypeChoices.FOLDER, title="sub")
    factories.ItemFactory(
        parent=root,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"top",
        upload_bytes__filename="top.txt",
    )
    factories.ItemFactory(
        parent=sub,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"nested",
        upload_bytes__filename="nested.txt",
    )

    response = client.post(f"/api/v1.0/items/{root.pk}/export/")

    assert response.status_code == 201
    export = models.ItemExport.objects.get(pk=response.json()["id"])
    with _read_archive(export.file_key) as archive:
        assert sorted(archive.namelist()) == ["sub/", "sub/nested.txt", "top.txt"]


def test_api_items_export_skips_soft_deleted_descendants():
    """Soft-deleted descendants must not appear in the exported zip."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, models.RoleChoices.OWNER)],
    )
    keep = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"keep",
        upload_bytes__filename="keep.txt",
    )
    drop = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"drop",
        upload_bytes__filename="drop.txt",
    )
    drop.soft_delete()

    response = client.post(f"/api/v1.0/items/{folder.pk}/export/")

    assert response.status_code == 201
    export = models.ItemExport.objects.get(pk=response.json()["id"])
    with _read_archive(export.file_key) as archive:
        assert archive.namelist() == [keep.filename]


@pytest.mark.parametrize(
    "upload_state",
    [
        state
        for state in models.ItemUploadStateChoices.values
        if state != models.ItemUploadStateChoices.READY
    ],
)
def test_api_items_export_skips_non_uploaded_files(upload_state):
    """Files that are not ready are excluded from the exported zip."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, models.RoleChoices.OWNER)],
    )
    factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"ready",
        upload_bytes__filename="ready.txt",
    )
    factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="busy.txt",
        upload_state=upload_state,
    )

    response = client.post(f"/api/v1.0/items/{folder.pk}/export/")

    assert response.status_code == 201
    export = models.ItemExport.objects.get(pk=response.json()["id"])
    with _read_archive(export.file_key) as archive:
        assert archive.namelist() == ["ready.txt"]


def test_api_items_export_file_missing_from_storage():
    """A file whose object is missing from storage becomes an empty entry."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, models.RoleChoices.OWNER)],
    )
    factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"kept",
        upload_bytes__filename="kept.txt",
    )
    orphan = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"gone",
        upload_bytes__filename="gone.txt",
    )
    default_storage.delete(orphan.file_key)

    response = client.post(f"/api/v1.0/items/{folder.pk}/export/")

    assert response.status_code == 201
    export = models.ItemExport.objects.get(pk=response.json()["id"])
    with _read_archive(export.file_key) as archive:
        assert sorted(archive.namelist()) == ["gone.txt", "kept.txt"]
        assert archive.read("kept.txt") == b"kept"
        assert archive.read("gone.txt") == b""


def test_api_items_export_skips_restrictions():
    """Restrictions leave no entry in the exported archive."""
    user = factories.UserFactory()
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, models.RoleChoices.OWNER)],
    )
    factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"kept",
        upload_bytes__filename="kept.txt",
    )
    restricted = factories.ItemFactory(parent=folder, type=models.ItemTypeChoices.FOLDER)
    restricted.restrict(user)

    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{folder.pk}/export/")

    assert response.status_code == 201
    export = models.ItemExport.objects.get(pk=response.json()["id"])
    with _read_archive(export.file_key) as archive:
        assert archive.namelist() == ["kept.txt"]


def test_api_items_export_empty_folder():
    """Exporting an empty folder returns an empty zip archive."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, models.RoleChoices.OWNER)],
    )

    response = client.post(f"/api/v1.0/items/{folder.pk}/export/")

    assert response.status_code == 201
    export = models.ItemExport.objects.get(pk=response.json()["id"])
    with _read_archive(export.file_key) as archive:
        assert archive.namelist() == []


def test_api_items_export_includes_empty_subfolders():
    """Subfolders must appear as directory entries in the zip."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    root = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        title="root",
        users=[(user, models.RoleChoices.OWNER)],
    )
    sub = factories.ItemFactory(parent=root, type=models.ItemTypeChoices.FOLDER, title="sub")
    factories.ItemFactory(parent=sub, type=models.ItemTypeChoices.FOLDER, title="nested")

    response = client.post(f"/api/v1.0/items/{root.pk}/export/")

    assert response.status_code == 201
    export = models.ItemExport.objects.get(pk=response.json()["id"])
    with _read_archive(export.file_key) as archive:
        assert sorted(archive.namelist()) == ["sub/", "sub/nested/"]


def test_api_items_export_detail():
    """The export detail endpoint returns the export state and download url."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, models.RoleChoices.OWNER)],
    )
    export = factories.ItemExportFactory(item=folder, created_by=user)

    response = client.get(f"/api/v1.0/items/{folder.pk}/export/{export.pk}/")

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == str(export.pk)
    assert data["state"] == models.ItemExportStateChoices.PENDING
    assert data["download_url"] is None


def test_api_items_export_detail_not_found():
    """An unknown export id or an export of another item returns a 404."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, models.RoleChoices.OWNER)],
    )
    other = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, models.RoleChoices.OWNER)],
    )
    export = factories.ItemExportFactory(item=other)

    response = client.get(f"/api/v1.0/items/{folder.pk}/export/{export.pk}/")
    assert response.status_code == 404

    response = client.get(f"/api/v1.0/items/{folder.pk}/export/{uuid.uuid4()}/")
    assert response.status_code == 404


def test_api_items_export_download_redirects_to_media_url():
    """A ready export redirects to the media URL of its archive."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, models.RoleChoices.OWNER)],
    )

    response = client.post(f"/api/v1.0/items/{folder.pk}/export/")
    assert response.status_code == 201
    export = models.ItemExport.objects.get(pk=response.json()["id"])

    response = client.get(f"/api/v1.0/items/{folder.pk}/export/{export.pk}/download/")

    assert response.status_code == 302
    expected = f"{settings.MEDIA_BASE_URL}{settings.MEDIA_URL}{export.file_key}"
    assert response["Location"] == expected


def test_api_items_export_download_not_ready():
    """Downloading an export that is not ready returns a 409."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, models.RoleChoices.OWNER)],
    )
    export = factories.ItemExportFactory(item=folder, state=models.ItemExportStateChoices.BUILDING)

    response = client.get(f"/api/v1.0/items/{folder.pk}/export/{export.pk}/download/")

    assert response.status_code == 409


def test_api_items_export_posthog_event(posthog_capture_mock):
    """Exporting a folder should send an 'item_exported' event."""
    user = factories.UserFactory()
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, models.RoleChoices.OWNER)],
    )

    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{folder.pk}/export/")

    assert response.status_code == 201
    posthog_capture_mock.assert_called_once_with(
        "item_exported", distinct_id=user.email, properties=mock.ANY
    )
    properties = posthog_capture_mock.call_args.kwargs["properties"]
    assert properties.items() >= {"item_id": folder.id}.items()


def test_api_items_export_posthog_event_anonymous(posthog_capture_mock):
    """Exporting a public folder anonymously should send an event without distinct id."""
    folder = factories.ItemFactory(link_reach="public", type=models.ItemTypeChoices.FOLDER)

    response = APIClient().post(f"/api/v1.0/items/{folder.pk}/export/")

    assert response.status_code == 201
    posthog_capture_mock.assert_called_once()
    assert posthog_capture_mock.call_args.kwargs["distinct_id"] is None
