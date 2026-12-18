"""Test the storage section of the Django admin."""

from django.contrib.auth.models import Permission
from django.utils import timezone

import pytest

from core import factories, models
from core.tests.items.version_helpers import file_with_versions

pytestmark = pytest.mark.django_db


@pytest.fixture(name="operator")
def fixture_operator(client, settings):
    """Log a superuser in and load admin assets without a manifest."""
    settings.STORAGES = {
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
    user = factories.UserFactory(is_staff=True, is_superuser=True)
    client.force_login(user)
    return user


def _file(blob, author):
    """Attach a file and its first version to the same blob."""
    item = factories.ItemFactory(type="file", blob=blob, creator=author)
    factories.ItemVersionFactory(item=item, blob=blob, author=author)
    return item


def _source(version):
    """Record the original object of an imported version."""
    return models.BlobSource.objects.create(
        item_id=version.item_id,
        rank=version.rank,
        key=f"item/{version.item_id}/file.txt",
        version_id=str(version.pk),
        etag="etag",
        modified_at=version.created_at,
        delete_after=timezone.now(),
    )


@pytest.mark.usefixtures("operator")
def test_admin_storage_navigation(client):
    """Group sources and blobs on the index, in the sidebar and on the storage page."""
    for path in ("/admin/", "/admin/storage/", "/admin/core/blob/"):
        response = client.get(path)
        assert response.status_code == 200
        apps = response.context_data["available_apps"]
        storage = next(app for app in apps if app["app_label"] == "storage")
        assert storage["app_url"] == "/admin/storage/"
        assert [model["admin_url"] for model in storage["models"]] == [
            "/admin/core/blobsource/",
            "/admin/core/blob/",
        ]
        if path == "/admin/storage/":
            assert response.context_data["app_list"] == [storage]
    core = client.get("/admin/core/").context_data["app_list"]
    assert all(model["object_name"] not in ("Blob", "BlobSource") for model in core[0]["models"])


def test_admin_storage_permissions(client, operator):
    """Keep global content and source links private even for staff with model permissions."""
    item, first, _ = file_with_versions()
    source = _source(first)
    operator.is_superuser = False
    operator.save()
    operator.user_permissions.add(
        *Permission.objects.filter(content_type__model__in=("blob", "blobsource", "item"))
    )
    assert "/admin/storage/" not in client.get("/admin/").content.decode()
    assert client.get("/admin/storage/").status_code == 404
    for path in (
        "/admin/core/blob/",
        f"/admin/core/blob/{first.blob_id}/change/",
        "/admin/core/blobsource/",
        f"/admin/core/blobsource/{source.pk}/change/",
    ):
        assert client.get(path).status_code == 403
    history = client.get(f"/admin/core/item/{item.pk}/versions/")
    assert history.status_code == 200
    assert "/admin/core/blob/" not in history.content.decode()


def test_admin_storage_read_only(client, operator):
    """Reject direct writes to the blob even for superusers."""
    blob = factories.BlobFactory(size=42)
    _file(blob, operator)
    assert client.post("/admin/core/blob/add/").status_code == 403
    assert client.post(f"/admin/core/blob/{blob.pk}/change/", {"size": 0}).status_code == 403
    assert client.post(f"/admin/core/blob/{blob.pk}/delete/").status_code == 403
    blob.refresh_from_db()
    assert blob.size == 42


def test_admin_storage_counts_and_filters(client, operator):
    """Count each version once, including a repeated content in the same file."""
    shared = factories.BlobFactory(size=512, upload_state="ready")
    first = _file(shared, operator)
    _file(shared, operator)
    factories.ItemVersionFactory(item=first, blob=shared, rank=-1)
    unused = factories.BlobFactory()
    _, past, _ = file_with_versions()
    url = "/admin/core/blob/"
    response = client.get(url, {"q": shared.hash[:16]})
    (result,) = response.context_data["cl"].result_list
    assert result.pk == shared.pk
    assert result.file_count == 2
    assert result.version_count == 3
    assert "1.02 KB" in response.content.decode()
    for params, expected in (
        ({"usage": "files"}, shared.pk),
        ({"usage": "versions"}, shared.pk),
        ({"usage": "history"}, past.blob_id),
        ({"usage": "unused"}, unused.pk),
        ({"upload_state__exact": "ready", "usage": "files"}, shared.pk),
    ):
        (result,) = client.get(url, params).context_data["cl"].result_list
        assert result.pk == expected
    assert "0.00 B" in client.get(f"{url}{unused.pk}/change/").content.decode()


def test_admin_storage_links(client, operator):
    """Match a source by file and rank and drop the links after cleanup or deletion."""
    item, first, current = file_with_versions(creator=operator)
    source = _source(first)
    other_source = _source(current)
    blob_url = f"/admin/core/blob/{first.blob_id}/change/"
    source_url = f"/admin/core/blobsource/{source.pk}/change/"
    history_url = f"/admin/core/item/{item.pk}/versions/"
    assert blob_url in client.get(history_url).content.decode()
    assert blob_url in client.get(source_url).content.decode()
    assert blob_url in client.get("/admin/core/blobsource/").content.decode()
    html = client.get(blob_url).content.decode()
    assert source_url in html
    assert str(other_source.pk) not in html
    assert history_url in html
    assert first.author.email in html
    assert "No current file uses this blob." in html
    current_url = f"/admin/core/blob/{current.blob_id}/change/"
    assert f"/admin/core/item/{item.pk}/change/" in client.get(current_url).content.decode()
    other_source.delete()
    assert "View source" not in client.get(current_url).content.decode()
    first.delete()
    assert blob_url not in client.get(source_url).content.decode()


def test_admin_storage_pagination(client, operator):
    """Page files and versions independently and preserve the other page number."""
    blob = factories.BlobFactory()
    for _ in range(26):
        _file(blob, operator)
    url = f"/admin/core/blob/{blob.pk}/change/"
    response = client.get(url, {"files": 2, "versions": 1})
    assert len(response.context_data["files"]) == 1
    assert len(response.context_data["versions"]) == 25
    assert "?files=2&amp;versions=2" in response.content.decode()
