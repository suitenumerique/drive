"""Tests for the versions of an item in the API."""

from datetime import timedelta
from unittest import mock

from django.conf import settings
from django.utils import timezone

import pytest
from rest_framework.test import APIClient

from core import factories, models
from core.api.viewsets import ItemVersionViewSet
from core.services import blobs
from wopi.services.lock import LockService

pytestmark = pytest.mark.django_db


def _file_with_versions(**kwargs):
    """Create a ready file attached to a blob, with its first content and its current one."""
    first_blob = factories.BlobFactory(size=11, upload_state=models.ItemUploadStateChoices.READY)
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="report.txt",
        mimetype="text/plain",
        blob=factories.BlobFactory(size=22),
        size=22,
        update_upload_state=models.ItemUploadStateChoices.READY,
        **kwargs,
    )
    first = factories.ItemVersionFactory(item=item, blob=first_blob, mimetype="text/markdown")
    current = factories.ItemVersionFactory(item=item, blob=item.blob)
    return item, first, current


def _client(user):
    """Return an API client logged in as the user."""
    client = APIClient()
    client.force_login(user)
    return client


# List


def test_api_item_versions_list_anonymous():
    """Anonymous users should not list the versions of a public item."""
    item, _first, _current = _file_with_versions(link_reach="public")

    response = APIClient().get(f"/api/v1.0/items/{item.id!s}/versions/")

    assert response.status_code == 401


@pytest.mark.parametrize("link_role", ["reader", "editor"])
def test_api_item_versions_list_link_only(link_role):
    """A share link alone should not give the versions of an item."""
    item, _first, _current = _file_with_versions(link_reach="authenticated", link_role=link_role)

    response = _client(factories.UserFactory()).get(f"/api/v1.0/items/{item.id!s}/versions/")

    assert response.status_code == 403


@pytest.mark.parametrize("role", ["reader", "editor", "administrator", "owner"])
def test_api_item_versions_list(role, django_assert_num_queries):
    """A user with a role on the item should list its versions, the most recent first."""
    user = factories.UserFactory()
    item, first, current = _file_with_versions(users=[(user, role)])
    client = _client(user)

    # The user, the item, its accesses, the count and the page with its current version.
    with django_assert_num_queries(5):
        response = client.get(f"/api/v1.0/items/{item.id!s}/versions/")

    assert response.status_code == 200
    media_url = f"{settings.MEDIA_BASE_URL}{settings.MEDIA_URL}"
    assert response.json()["results"] == [
        {
            "id": str(current.id),
            "created_at": current.created_at.isoformat().replace("+00:00", "Z"),
            "filename": "report.txt",
            "mimetype": "text/plain",
            "size": 22,
            "blob_upload_state": None,
            "author": {
                "id": str(current.author.id),
                "full_name": current.author.full_name,
                "short_name": current.author.short_name,
            },
            "is_current": True,
            "restored_from": None,
            "url": f"{media_url}item/{item.id!s}/blob/{current.blob.hash}/report.txt",
        },
        {
            "id": str(first.id),
            "created_at": first.created_at.isoformat().replace("+00:00", "Z"),
            "filename": "report.txt",
            "mimetype": "text/markdown",
            "size": 11,
            "blob_upload_state": "ready",
            "author": {
                "id": str(first.author.id),
                "full_name": first.author.full_name,
                "short_name": first.author.short_name,
            },
            "is_current": False,
            "restored_from": None,
            "url": f"{media_url}item/{item.id!s}/blob/{first.blob.hash}/report.txt",
        },
    ]


@pytest.mark.parametrize(
    "state",
    [
        models.ItemUploadStateChoices.ANALYZING,
        models.ItemUploadStateChoices.SUSPICIOUS,
        models.ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE,
    ],
)
def test_api_item_versions_list_blob_upload_state(state, django_assert_num_queries):
    """Each version should report its own blob state even when the file is ready."""
    user = factories.UserFactory()
    item, first, current = _file_with_versions(users=[(user, "reader")])
    models.Blob.objects.filter(pk=first.blob_id).update(upload_state=state)
    models.Blob.objects.filter(pk=current.blob_id).update(
        upload_state=models.ItemUploadStateChoices.ANALYZING
    )
    client = _client(user)

    with django_assert_num_queries(5):
        response = client.get(f"/api/v1.0/items/{item.pk}/versions/")

    assert response.status_code == 200
    assert [v["blob_upload_state"] for v in response.json()["results"]] == ["analyzing", state]


def test_api_item_versions_list_concurrent_save(monkeypatch):
    """The first page keeps its current version if a save follows the page query."""
    reader = factories.UserFactory()
    item, _, current = _file_with_versions(users=[(reader, "reader")])
    get_context = ItemVersionViewSet.get_serializer_context

    def save_before_serialization(view):
        factories.ItemVersionFactory(item=item)
        return get_context(view)

    monkeypatch.setattr(ItemVersionViewSet, "get_serializer_context", save_before_serialization)
    response = _client(reader).get(f"/api/v1.0/items/{item.pk}/versions/")
    assert response.status_code == 200
    latest, previous = response.json()["results"]
    assert latest["id"] == str(current.pk)
    assert latest["is_current"]
    assert not previous["is_current"]


def test_api_item_versions_list_second_page(monkeypatch):
    """The first entry of a later page is not the current version."""
    reader = factories.UserFactory()
    item, first, _ = _file_with_versions(users=[(reader, "reader")])
    monkeypatch.setattr(ItemVersionViewSet.pagination_class, "page_size", 1)

    response = _client(reader).get(f"/api/v1.0/items/{item.pk}/versions/?page=2")
    assert response.status_code == 200
    (version,) = response.json()["results"]
    assert version["id"] == str(first.pk)
    assert not version["is_current"]


def test_api_item_versions_list_anonymous_author():
    """A save by an anonymous office editor has no author."""
    reader = factories.UserFactory()
    item, _, current = _file_with_versions(users=[(reader, "reader")])
    current.author = None
    current.save(update_fields=["author"])

    response = _client(reader).get(f"/api/v1.0/items/{item.pk}/versions/")

    assert response.status_code == 200
    assert response.json()["results"][0]["author"] is None


def test_api_item_versions_list_first_content():
    """A file that has its first content only should have one version, the current one."""
    user = factories.UserFactory()
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE, filename="report.txt", users=[(user, "reader")]
    )
    blob = factories.BlobFactory(upload_state=models.ItemUploadStateChoices.READY)
    blobs.attach(item, blob, mimetype="text/plain")

    response = _client(user).get(f"/api/v1.0/items/{item.id!s}/versions/")

    assert response.status_code == 200
    (version,) = response.json()["results"]
    assert version["is_current"] is True
    assert version["filename"] == "report.txt"
    assert version["size"] == blob.size


def test_api_item_versions_list_order_does_not_follow_the_date():
    """The last version added should be the current one, whatever the dates."""
    user = factories.UserFactory()
    item, first, current = _file_with_versions(users=[(user, "owner")])
    # The first version gets the latest date: the date must not give the order.
    models.ItemVersion.objects.filter(pk=first.pk).update(
        created_at=current.created_at + timedelta(days=1)
    )
    client = _client(user)

    response = client.get(f"/api/v1.0/items/{item.id!s}/versions/")

    assert [version["id"] for version in response.json()["results"]] == [
        str(current.pk),
        str(first.pk),
    ]
    assert [version["is_current"] for version in response.json()["results"]] == [True, False]
    # The current version stays protected.
    response = client.delete(f"/api/v1.0/items/{item.id!s}/versions/{current.pk!s}/")
    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "version_is_current"


def test_api_item_versions_list_inherited_role():
    """A role on a parent folder should give the versions of a file."""
    user = factories.UserFactory()
    folder = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, users=[(user, "reader")])
    item, _first, _current = _file_with_versions(parent=folder)

    response = _client(user).get(f"/api/v1.0/items/{item.id!s}/versions/")

    assert response.status_code == 200
    assert response.json()["count"] == 2


def test_api_item_versions_list_other_item():
    """The versions of another item should not be listed."""
    user = factories.UserFactory()
    item, _first, _current = _file_with_versions(users=[(user, "owner")])
    factories.ItemVersionFactory()

    response = _client(user).get(f"/api/v1.0/items/{item.id!s}/versions/")

    assert response.json()["count"] == 2


# Restore


@pytest.mark.parametrize("role", ["editor", "administrator", "owner"])
def test_api_item_versions_restore(role):
    """A user who can edit the item should restore a version, as a new version."""
    user = factories.UserFactory()
    item, first, _current = _file_with_versions(users=[(user, role)])
    models.ItemFavorite.objects.create(item=item, user=user)

    response = _client(user).post(f"/api/v1.0/items/{item.id!s}/versions/{first.id!s}/restore/")

    assert response.status_code == 200
    item.refresh_from_db()
    assert item.blob == first.blob
    assert item.size == 11
    assert item.mimetype == "text/markdown"
    assert item.filename == "report.txt"
    assert item.upload_state == models.ItemUploadStateChoices.READY
    assert response.json()["id"] == str(item.id)
    assert response.json()["size"] == 11
    assert response.json()["is_favorite"] is True
    assert response.json()["numchild"] == response.json()["numchild_folder"] == 0

    # No version is lost: the restored content is a new version.
    assert item.versions.count() == 3
    restored = item.versions.first()
    assert restored.blob == first.blob
    assert restored.author == user
    assert restored.mimetype == "text/markdown"
    assert restored.filename == "report.txt"
    # The new version tells which version it restored.
    assert restored.restored_from == first
    response = _client(user).get(f"/api/v1.0/items/{item.id!s}/versions/")
    assert [version["restored_from"] for version in response.json()["results"]] == [
        str(first.id),
        None,
        None,
    ]


def test_api_item_versions_restore_reader():
    """A reader should not restore a version."""
    user = factories.UserFactory()
    item, first, current = _file_with_versions(users=[(user, "reader")])

    response = _client(user).post(f"/api/v1.0/items/{item.id!s}/versions/{first.id!s}/restore/")

    assert response.status_code == 403
    item.refresh_from_db()
    assert item.blob == current.blob


def test_api_item_versions_restore_reader_with_an_editor_link():
    """The role of a share link should not let a reader restore a version."""
    user = factories.UserFactory()
    item, first, current = _file_with_versions(
        users=[(user, "reader")], link_reach="authenticated", link_role="editor"
    )

    response = _client(user).post(f"/api/v1.0/items/{item.id!s}/versions/{first.id!s}/restore/")

    assert response.status_code == 403
    item.refresh_from_db()
    assert item.blob == current.blob


def test_api_item_versions_restore_deleted_source(monkeypatch):
    """A delete after the lookup should give a 404 and leave the file alone."""
    user = factories.UserFactory()
    item, first, current = _file_with_versions(users=[(user, "owner")])
    restore = blobs.restore_version

    def delete_before_restore(file, version, author):
        models.ItemVersion.objects.filter(pk=version.pk).delete()
        restore(file, version, author)

    monkeypatch.setattr(blobs, "restore_version", delete_before_restore)
    response = _client(user).post(f"/api/v1.0/items/{item.pk}/versions/{first.pk}/restore/")
    assert response.status_code == 404
    item.refresh_from_db()
    assert item.blob == current.blob
    assert list(item.versions.all()) == [current]


def test_api_item_versions_restore_locked_item():
    """A version should not be restored while an editor has the item open."""
    user = factories.UserFactory()
    item, first, current = _file_with_versions(users=[(user, "owner")])
    LockService(item).lock("1234567890")

    response = _client(user).post(f"/api/v1.0/items/{item.id!s}/versions/{first.id!s}/restore/")

    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "item_locked"
    item.refresh_from_db()
    assert item.blob == current.blob
    assert item.versions.count() == 2


def test_api_item_versions_restore_suspicious_content():
    """A version with a suspicious content should not be restored."""
    user = factories.UserFactory()
    item, first, current = _file_with_versions(users=[(user, "owner")])
    models.Blob.objects.filter(pk=first.blob_id).update(
        upload_state=models.ItemUploadStateChoices.SUSPICIOUS
    )

    response = _client(user).post(f"/api/v1.0/items/{item.id!s}/versions/{first.id!s}/restore/")

    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "version_suspicious"
    item.refresh_from_db()
    assert item.blob == current.blob


@pytest.mark.parametrize("state", [None, models.ItemUploadStateChoices.ANALYZING])
def test_api_item_versions_restore_without_verdict(state):
    """The current content should stay in place when the older version has no verdict."""
    user = factories.UserFactory()
    item, first, current = _file_with_versions(users=[(user, "editor")])
    models.Blob.objects.filter(pk=first.blob_id).update(upload_state=state)

    response = _client(user).post(f"/api/v1.0/items/{item.id!s}/versions/{first.id!s}/restore/")

    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "version_not_ready"
    item.refresh_from_db()
    assert item.blob == current.blob
    assert list(item.versions.all()) == [current, first]


@pytest.mark.parametrize("was_ready", [True, False])
def test_api_item_versions_restore_too_large(was_ready, monkeypatch):
    """Editors should keep WOPI access only if the file was ready before restoration."""
    monkeypatch.setattr(
        "wopi.utils.get_wopi_configuration",
        lambda: {"extensions": {"txt": {"client": "vendorA"}}, "mimetypes": {}},
    )
    user = factories.UserFactory()
    item, first, _current = _file_with_versions(users=[(user, "editor")])
    assert item.creator != user
    too_large = models.ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE
    models.Blob.objects.filter(pk=first.blob_id).update(upload_state=too_large)
    shared = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE, blob=first.blob, update_upload_state=too_large
    )
    models.Item.objects.filter(pk=item.pk).update(
        upload_state=models.ItemUploadStateChoices.READY if was_ready else too_large,
        malware_detection_info={"error": "previous content"},
    )

    response = _client(user).post(f"/api/v1.0/items/{item.id!s}/versions/{first.id!s}/restore/")

    assert response.status_code == 200
    assert response.json()["is_wopi_supported"] is was_ready
    item.refresh_from_db()
    assert item.blob == first.blob
    assert item.upload_state == (models.ItemUploadStateChoices.READY if was_ready else too_large)
    assert item.malware_detection_info == {}
    assert item.blob.upload_state == too_large
    assert item.versions.first().restored_from == first
    shared.refresh_from_db()
    assert shared.upload_state == too_large


def test_api_item_versions_restore_current_version():
    """The restore of the current version should change nothing."""
    user = factories.UserFactory()
    item, _first, current = _file_with_versions(users=[(user, "owner")])

    response = _client(user).post(f"/api/v1.0/items/{item.id!s}/versions/{current.id!s}/restore/")

    assert response.status_code == 200
    assert response.json()["is_favorite"] is False
    assert response.json()["numchild"] == response.json()["numchild_folder"] == 0
    assert item.versions.count() == 2


def test_api_item_versions_restore_version_of_another_item():
    """A version of another item should not be restored on the item."""
    user = factories.UserFactory()
    item, _first, _current = _file_with_versions(users=[(user, "owner")])
    other_version = factories.ItemVersionFactory()

    response = _client(user).post(
        f"/api/v1.0/items/{item.id!s}/versions/{other_version.id!s}/restore/"
    )

    assert response.status_code == 404


@pytest.mark.parametrize("action", ["restore", "delete"])
def test_api_item_versions_trashed_after_lookup(action, monkeypatch):
    """A file that enters the trash after authorization should keep its history intact."""
    user = factories.UserFactory()
    item, first, current = _file_with_versions(users=[(user, "owner")])
    get_object = ItemVersionViewSet.get_object

    def trash_after_lookup(view):
        version = get_object(view)
        item.soft_delete()
        return version

    monkeypatch.setattr(ItemVersionViewSet, "get_object", trash_after_lookup)
    client = _client(user)
    url = f"/api/v1.0/items/{item.pk}/versions/{first.pk}/"
    response = client.post(f"{url}restore/") if action == "restore" else client.delete(url)

    assert response.status_code == 404
    item.refresh_from_db()
    assert item.blob == current.blob
    assert list(item.versions.all()) == [current, first]


# Delete


@pytest.mark.parametrize("role", ["administrator", "owner"])
def test_api_item_versions_delete(role):
    """Administrators and owners can delete a version and leave its blob for collection."""
    user = factories.UserFactory()
    item, first, current = _file_with_versions(users=[(user, role)])

    response = _client(user).delete(f"/api/v1.0/items/{item.id!s}/versions/{first.id!s}/")

    assert response.status_code == 204
    assert list(item.versions.all()) == [current]
    assert models.Blob.objects.filter(pk=first.blob_id).exists()


@pytest.mark.parametrize("role", ["reader", "editor"])
def test_api_item_versions_delete_forbidden(role):
    """Readers and editors cannot delete a version."""
    user = factories.UserFactory()
    item, first, _current = _file_with_versions(users=[(user, role)])

    response = _client(user).delete(f"/api/v1.0/items/{item.id!s}/versions/{first.id!s}/")

    assert response.status_code == 403
    assert item.versions.count() == 2


@pytest.mark.parametrize("reach", ["public", "authenticated"])
@pytest.mark.parametrize("role", [None, "reader"])
def test_api_item_versions_delete_editor_link(reach, role):
    """An editor link cannot give permission to delete a version."""
    user = factories.UserFactory()
    item, first, _current = _file_with_versions(
        users=[(user, role)] if role else [], link_reach=reach, link_role="editor"
    )
    url = f"/api/v1.0/items/{item.id!s}/versions/{first.id!s}/"

    assert APIClient().delete(url).status_code == 401
    assert _client(user).delete(url).status_code == 403
    assert item.versions.count() == 2


@pytest.mark.parametrize("role, expected", [("editor", 403), ("administrator", 204)])
def test_api_item_versions_delete_inherited_role(role, expected):
    """The higher role on a parent folder applies to version deletion."""
    user = factories.UserFactory()
    folder = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, users=[(user, role)])
    item, first, _current = _file_with_versions(parent=folder, users=[(user, "reader")])

    response = _client(user).delete(f"/api/v1.0/items/{item.id!s}/versions/{first.id!s}/")

    assert response.status_code == expected
    assert item.versions.filter(pk=first.pk).exists() == (expected == 403)


def test_api_item_versions_delete_current_version():
    """The current version should not be deleted."""
    user = factories.UserFactory()
    item, _first, current = _file_with_versions(users=[(user, "owner")])

    response = _client(user).delete(f"/api/v1.0/items/{item.id!s}/versions/{current.id!s}/")

    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "version_is_current"
    assert item.versions.count() == 2


def test_api_item_versions_retrieve_and_update_not_allowed():
    """A version has no detail endpoint, and it cannot change."""
    user = factories.UserFactory()
    item, first, _current = _file_with_versions(users=[(user, "owner")])
    client = _client(user)
    url = f"/api/v1.0/items/{item.id!s}/versions/{first.id!s}/"

    assert client.get(url).status_code == 405
    assert client.put(url, {}).status_code == 405
    assert client.patch(url, {}).status_code == 405
    assert client.post(f"/api/v1.0/items/{item.id!s}/versions/", {}).status_code == 405


@pytest.mark.parametrize("attempts", [0, 5])
def test_api_item_versions_analyse(attempts, django_capture_on_commit_callbacks):
    """A reader should be able to request one scan after automatic attempts run out."""
    user = factories.UserFactory()
    item, first, _ = _file_with_versions(users=[(user, "reader")])
    models.Blob.objects.filter(pk=first.blob_id).update(
        upload_state=None, analysis_attempts=attempts
    )
    client = _client(user)
    path = f"/api/v1.0/items/{item.pk}/versions/{first.pk}/analyse/"
    with (
        mock.patch.object(blobs.malware_detection, "analyse_file") as scan,
        django_capture_on_commit_callbacks(execute=True),
    ):
        assert client.get(path).status_code == 405
        assert client.post(path).status_code == 202
        assert client.post(path).status_code == 202
    first.blob.refresh_from_db()
    scan.assert_called_once_with(first.blob.file_key, analysis_id=str(first.blob.analysis_id))
    assert first.blob.analysis_attempts == 1
    assert first.blob.upload_state == models.ItemUploadStateChoices.ANALYZING


def test_api_item_versions_analyse_cooldown():
    """Readers should wait a minute between inconclusive scans of the same blob."""
    user = factories.UserFactory()
    item, first, _ = _file_with_versions(users=[(user, "reader")])
    client = _client(user)
    path = f"/api/v1.0/items/{item.pk}/versions/{first.pk}/analyse/"
    blob = models.Blob.objects.filter(pk=first.blob_id)
    blob.update(upload_state=None, analysis_started_at=timezone.now())
    response = client.post(path)
    assert response.status_code == 429
    assert response.json()["type"] == "client_error"
    assert response.json()["errors"][0]["code"] == "throttled"
    assert 0 < int(response["Retry-After"]) <= 60
    assert blob.get().analysis_id is None
    blob.update(analysis_started_at=timezone.now() - timedelta(minutes=1))
    assert client.post(path).status_code == 202
    assert blob.get().analysis_id is not None


def test_api_item_versions_analyse_permissions():
    """The API should check the role and the version before returning the verdict."""
    user = factories.UserFactory()
    item, first, _ = _file_with_versions(users=[(user, "reader")])
    other, another, _ = _file_with_versions(link_reach="authenticated", link_role="editor")
    client = _client(user)
    assert (
        client.post(f"/api/v1.0/items/{other.pk}/versions/{another.pk}/analyse/").status_code == 403
    )
    assert (
        client.post(f"/api/v1.0/items/{item.pk}/versions/{another.pk}/analyse/").status_code == 404
    )
    assert client.post(f"/api/v1.0/items/{item.pk}/versions/{first.pk}/analyse/").status_code == 200
    first.blob.refresh_from_db()
    assert first.blob.analysis_id is None
