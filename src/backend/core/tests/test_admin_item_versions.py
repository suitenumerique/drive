"""Test file versions in the Django admin."""

from datetime import timedelta
from unittest import mock

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission
from django.test import Client
from django.utils import timezone

import pytest
from freezegun import freeze_time

from core import factories, models
from core.services import blobs
from core.tests.items.version_helpers import file_with_versions
from wopi.services.lock import LockService

pytestmark = pytest.mark.django_db


@pytest.fixture(name="operator")
def fixture_operator(client, settings):
    """Log a superuser in without a Drive role."""
    settings.STORAGES = {
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
    settings.MEDIA_BASE_URL = "http://localhost:8083"
    user = factories.UserFactory(is_staff=True, is_superuser=True)
    client.force_login(user)
    return user


def _url(item):
    """Return the version history URL."""
    return f"/admin/core/item/{item.pk}/versions/"


def _media_status(client, url):
    """Ask the media proxy to authorize a download."""
    return client.get("/api/v1.0/items/media-auth/", HTTP_X_ORIGINAL_URL=url).status_code


def test_admin_versions_history(client, operator):
    """Show the current version once, even when it shares its blob and date with an older one."""
    item, first, current = file_with_versions()
    item.versions.filter(pk=first.pk).update(rank=-1, author=None, created_at=current.created_at)
    item.versions.filter(pk=current.pk).update(rank=0)
    blobs.restore_version(item, first, operator)
    restored = item.versions.first()
    item.versions.filter(pk=restored.pk).update(created_at=current.created_at)
    change = client.get(f"/admin/core/item/{item.pk}/change/")
    assert _url(item) in change.content.decode()
    assert _url(item) in client.get("/admin/core/item/").content.decode()

    response = client.get(_url(item))
    assert response.status_code == 200
    html = response.content.decode()
    assert html.index(str(restored.pk)) < html.index(str(current.pk))
    assert html.count(">Current<") == 1
    assert html.count(first.blob.hash) == 2
    identical = "Same content as the current version"
    assert html.count(identical) == 1
    assert any(identical in row and "Unknown author" in row for row in html.split("</tr>"))
    for text in ("3 versions", "Unknown author", "Restored from", operator.email, "11.0 B"):
        assert text in html
    assert 'value="restore"' not in html


def test_admin_versions_pagination(client, operator):
    """Keep the current marker on the first page."""
    item, first, current = file_with_versions()
    factories.ItemVersionFactory.create_batch(24, item=item, blob=current.blob, author=operator)
    response = client.get(_url(item), {"page": 2})
    html = response.content.decode()
    assert str(first.pk) in html
    assert ">Current<" not in html
    assert str(current.pk) not in html


@pytest.mark.parametrize("kind", ["file", "folder"])
def test_admin_versions_without_blob(client, operator, kind):
    """Hide the link and deny the history of items without a blob."""
    item = factories.ItemFactory(type=kind, creator=operator)
    change = client.get(f"/admin/core/item/{item.pk}/change/")
    assert _url(item) not in change.content.decode()
    assert client.get(_url(item)).status_code == 404


def test_admin_versions_permissions(client, operator):
    """Require admin permissions and keep Drive roles for staff without superuser rights."""
    item, first, _ = file_with_versions(link_reach="public", link_role="editor")
    operator.is_superuser = False
    operator.save()
    assert client.get(_url(item)).status_code == 403
    operator.user_permissions.add(Permission.objects.get(codename="view_item"))
    assert client.get(_url(item)).status_code == 200
    for action in ("scan", "download", "restore"):
        assert client.post(_url(item), {"action": action, "version": first.pk}).status_code == 403
    operator.user_permissions.add(Permission.objects.get(codename="change_item"))
    for action in ("download", "restore"):
        assert client.post(_url(item), {"action": action, "version": first.pk}).status_code == 403
    access = factories.UserItemAccessFactory(item=item, user=operator, role="reader")
    data = {"action": "download", "version": first.pk}
    assert client.post(_url(item), data).status_code == 302
    data["action"] = "restore"
    assert client.post(_url(item), data).status_code == 403
    access.role = "editor"
    access.save()
    assert client.post(_url(item), data).status_code == 302
    assert item.versions.first().restored_from == first


@pytest.mark.parametrize("action", ["scan", "download", "restore"])
def test_admin_versions_scope(client, operator, action):
    """Reject versions of another file and actions on a deleted file."""
    item, first, _ = file_with_versions(creator=operator)
    other, _, _ = file_with_versions()
    data = {"action": action, "version": first.pk}
    assert client.post(_url(other), data).status_code == 404
    models.Item.objects.filter(pk=item.pk).update(ancestors_deleted_at=timezone.now())
    assert client.post(_url(item), data).status_code == 403


def test_admin_versions_scan(client, operator, django_capture_on_commit_callbacks):
    """Respect the cooldown and start only one scan for the selected content."""
    item, first, _ = file_with_versions()
    blob = models.Blob.objects.filter(pk=first.blob_id)
    blob.update(upload_state=None, analysis_started_at=timezone.now())
    data = {"action": "scan", "version": first.pk}
    response = client.post(_url(item), data, follow=True)
    assert "Wait one minute" in response.content.decode()
    assert blob.get().analysis_id is None
    blob.update(analysis_started_at=timezone.now() - timedelta(minutes=1))
    with (
        mock.patch.object(blobs.malware_detection, "analyse_file") as scan,
        django_capture_on_commit_callbacks(execute=True),
    ):
        for _ in range(2):
            assert client.post(_url(item), data).status_code == 302
    scan.assert_called_once_with(first.blob.file_key, analysis_id=str(blob.get().analysis_id))
    assert LogEntry.objects.filter(user=operator, object_id=str(item.pk)).exists()


def test_admin_versions_post_only(operator):
    """Require a POST with a CSRF token to grant a download."""
    client = Client(enforce_csrf_checks=True)
    client.force_login(operator)
    item, first, _ = file_with_versions()
    data = {"action": "download", "version": first.pk}
    assert client.get(_url(item), data).status_code == 200
    assert client.post(_url(item), data).status_code == 403
    assert _media_status(client, item.get_version_url(first)) == 403


def test_admin_versions_download(client, operator):
    """Limit the download to this session, file, content and minute."""
    item, first, current = file_with_versions()
    first.filename = "first report.txt"
    first.save(update_fields=["filename"])
    url = f"http://localhost:8083/media/item/{item.pk}/blob/{first.blob.hash}/first%20report.txt"
    other = factories.ItemFactory(type="file", blob=first.blob, update_upload_state="ready")
    factories.ItemVersionFactory(item=other, blob=first.blob)
    assert _media_status(client, url) == 403
    with freeze_time(timezone.now()) as clock:
        response = client.post(_url(item), {"action": "download", "version": first.pk})
        assert response.url == url
        assert _media_status(client, url) == 200
        assert _media_status(client, url.replace(str(item.pk), str(other.pk))) == 403
        assert _media_status(client, item.get_version_url(current)) == 403
        assert _media_status(client, url.replace("/media/", "/media/preview/")) == 403
        other_client = Client()
        other_client.force_login(operator)
        assert _media_status(other_client, url) == 403
        clock.tick(61)
        assert _media_status(client, url) == 403
    assert str(first.pk) in LogEntry.objects.get(user=operator).change_message


def test_admin_versions_download_deleted_version(client, operator):
    """Revoke access when the version disappears, even if another version shares its blob."""
    item, first, _ = file_with_versions()
    factories.ItemVersionFactory(item=item, blob=first.blob, author=operator, rank=-1)
    response = client.post(_url(item), {"action": "download", "version": first.pk})
    first.delete()
    assert _media_status(client, response.url) == 403


@pytest.mark.parametrize("state", [None, "suspicious", "analyzing"])
def test_admin_versions_unusable_content(client, operator, state):
    """Check the verdict again on download and restore."""
    item, first, current = file_with_versions()
    data = {"action": "download", "version": first.pk}
    response = client.post(_url(item), data)
    models.Blob.objects.filter(pk=first.blob_id).update(upload_state=state)
    assert _media_status(client, response.url) == 403
    assert client.post(_url(item), data).status_code == 403
    data["action"] = "restore"
    assert client.post(_url(item), data).status_code == 302
    assert item.versions.first() == current
    assert LogEntry.objects.filter(user=operator).count() == 1


def test_admin_versions_restore(client, operator):
    """Keep the editor lock, create one version and record its author and source."""
    item, first, current = file_with_versions()
    data = {"action": "restore", "version": first.pk}
    assert 'value="restore"' in client.get(_url(item)).content.decode()
    lock = LockService(item)
    lock.lock("doc")
    response = client.post(_url(item), data, follow=True)
    assert "An editor has the item open." in response.content.decode()
    assert item.versions.first() == current
    lock.unlock()
    for _ in range(2):
        assert client.post(_url(item), data).status_code == 302
    restored = item.versions.first()
    assert item.versions.count() == 3
    assert restored.author == operator
    assert restored.restored_from == first
    assert str(first.pk) in LogEntry.objects.get(user=operator).change_message
