"""Tests for the locks of the blob service, with two database connections."""

import hashlib
import secrets
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import connection, transaction

import pytest
from lasuite.malware_detection.enums import ReportStatus
from rest_framework.test import APIClient

from core import factories, models
from core.malware_detection import malware_detection_callback
from core.services import blob_migration, blobs, item_analyses, version_uploads
from core.tasks.item import rename_file
from wopi.services.access import AccessUserItemService
from wopi.services.lock import LockService
from wopi.viewsets import WopiViewSet

# Each thread has its connection: the data must be committed for the other one to read it.
pytestmark = pytest.mark.django_db(transaction=True)


def _run(executor, function):
    """Start a function in a thread that has its own database connection."""

    def target():
        try:
            function()
        finally:
            connection.close()

    return executor.submit(target)


def _wait_for_a_blocked_connection():
    """Wait until a connection waits for a lock that another connection holds."""
    for _ in range(200):
        with connection.cursor() as cursor:
            # PostgreSQL keeps one activity snapshot per transaction.
            cursor.execute("SELECT pg_stat_clear_snapshot()")
            cursor.execute(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )
            if cursor.fetchone()[0]:
                return
        time.sleep(0.05)
    raise AssertionError("No connection waits for a lock.")


def _blob_with_files(state, count):
    """Create a blob that expects an analysis and ready files attached to it."""
    blob = factories.BlobFactory(upload_state=state, analysis_id=uuid.uuid4())
    files = [
        factories.ItemFactory(
            type=models.ItemTypeChoices.FILE,
            blob=blob,
            update_upload_state=models.ItemUploadStateChoices.READY,
        )
        for _ in range(count)
    ]
    return blob, files


def test_services_blobs_locks_editor_during_restore():
    """A WOPI lock cannot become visible before the restoration commits."""
    _, (item,) = _blob_with_files("ready", 1)
    version = factories.ItemVersionFactory(item=item, blob__upload_state="ready")
    editor = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=editor, role=models.RoleChoices.EDITOR)
    token, _ = AccessUserItemService().insert_new_access(item, editor)
    lock = LockService(item)

    def acquire():
        response = APIClient().post(
            f"/api/v1.0/wopi/files/{item.id}/",
            HTTP_AUTHORIZATION=f"Bearer {token}",
            headers={"X-WOPI-Override": "LOCK", "X-WOPI-Lock": "editor"},
        )
        assert response.status_code == 200

    with ThreadPoolExecutor(max_workers=1) as executor:
        with transaction.atomic():
            blobs.restore_version(item, version, editor)
            future = _run(executor, acquire)
            _wait_for_a_blocked_connection()
            assert not lock.is_locked()
        future.result(timeout=10)
    assert lock.is_lock_valid("editor")
    lock.unlock()


def test_services_blobs_locks_delete_during_restore():
    """A delete must see the restoration before clearing its source reference."""
    original, (item,) = _blob_with_files("ready", 1)
    source = factories.ItemVersionFactory(item=item, blob__upload_state="ready")
    models.ItemVersion.add(item, original, item.creator)
    owner = factories.UserFactory()
    factories.UserItemAccessFactory(item=item, user=owner, role=models.RoleChoices.OWNER)

    def delete():
        client = APIClient()
        client.force_login(owner)
        response = client.delete(f"/api/v1.0/items/{item.pk}/versions/{source.pk}/")
        assert response.status_code == 204

    with ThreadPoolExecutor(max_workers=1) as executor:
        with transaction.atomic():
            blobs.restore_version(item, source, owner)
            future = _run(executor, delete)
            _wait_for_a_blocked_connection()
        future.result(timeout=10)

    restored = item.versions.first()
    assert restored.blob_id == source.blob_id
    assert restored.restored_from_id is None
    assert not item.versions.filter(pk=source.pk).exists()


def test_services_blobs_locks_restore_waiting_for_blob():
    """An editor can acquire the file while a restoration waits for its target blob."""
    original, (item,) = _blob_with_files("ready", 1)
    version = factories.ItemVersionFactory(item=item, blob__upload_state="ready")
    lock = LockService(item)

    with ThreadPoolExecutor(max_workers=1) as executor:
        with transaction.atomic():
            models.Blob.objects.select_for_update().get(pk=version.blob_id)
            future = _run(executor, lambda: blobs.restore_version(item, version, None))
            _wait_for_a_blocked_connection()
            lock.lock("editor")
        with pytest.raises(blobs.ItemLocked):
            future.result(timeout=10)
    lock.unlock()
    item.refresh_from_db()
    assert item.blob == original


def test_services_blobs_locks_result_during_the_move_of_a_file_to_another_content():
    """The result of a content should not go to a file that another request moves to another
    content at the same time."""
    blob, (moved, other) = _blob_with_files(models.ItemUploadStateChoices.READY, 2)
    content = secrets.token_bytes(32)
    is_moved, can_commit = threading.Event(), threading.Event()

    def move():
        """Save a new content, as an editor does, and wait before the commit."""
        with transaction.atomic():
            blobs.write_item_content(models.Item.objects.get(pk=moved.pk), content)
            is_moved.set()
            can_commit.wait(timeout=10)

    def give_result():
        malware_detection_callback(
            blob.file_key,
            ReportStatus.UNSAFE,
            {"error": "virus"},
            analysis_id=str(blob.analysis_id),
        )

    with (
        mock.patch.object(blobs.malware_detection, "analyse_file"),
        ThreadPoolExecutor(max_workers=2) as executor,
    ):
        move_future = _run(executor, move)
        assert is_moved.wait(timeout=10)
        result_future = _run(executor, give_result)
        # The result waits for the row of the file that moves.
        _wait_for_a_blocked_connection()
        can_commit.set()
        assert move_future.exception(timeout=10) is None
        assert result_future.exception(timeout=10) is None

    moved.refresh_from_db()
    other.refresh_from_db()
    assert moved.blob != blob
    assert moved.upload_state == models.ItemUploadStateChoices.READY
    assert moved.malware_detection_info == {}
    assert other.upload_state == models.ItemUploadStateChoices.SUSPICIOUS


def test_services_blobs_locks_restore_during_the_result_of_the_content():
    """The restoration of a content should wait for the verdict that another request saves at
    the same time, and apply it."""
    current_blob, (item,) = _blob_with_files(models.ItemUploadStateChoices.READY, 1)
    blob, _files = _blob_with_files(models.ItemUploadStateChoices.ANALYZING, 0)
    version = models.ItemVersion.add(item, blob, None)
    has_verdict, can_commit = threading.Event(), threading.Event()
    save_analysis_result = blobs.save_analysis_result

    def save_result_then_wait(*args):
        """Save the verdict, and wait before the commit."""
        save_analysis_result(*args)
        has_verdict.set()
        can_commit.wait(timeout=10)

    def give_result():
        malware_detection_callback(
            blob.file_key,
            ReportStatus.UNSAFE,
            {"error": "virus"},
            analysis_id=str(blob.analysis_id),
        )

    def restore():
        blobs.restore_version(models.Item.objects.get(pk=item.pk), version, None)

    with (
        mock.patch.object(blobs, "save_analysis_result", side_effect=save_result_then_wait),
        ThreadPoolExecutor(max_workers=2) as executor,
    ):
        result_future = _run(executor, give_result)
        assert has_verdict.wait(timeout=10)
        restore_future = _run(executor, restore)
        # The restoration waits for the row of the blob.
        _wait_for_a_blocked_connection()
        can_commit.set()
        assert result_future.exception(timeout=10) is None
        assert isinstance(restore_future.exception(timeout=10), blobs.SuspiciousContent)

    item.refresh_from_db()
    assert item.blob == current_blob
    assert item.upload_state == models.ItemUploadStateChoices.READY


def _legacy_file():
    """Give a ready file a unique object in the shared bucket."""
    item = factories.ItemFactory(type="file", filename="old.txt", update_upload_state="ready")
    default_storage.save(item.file_key, ContentFile(secrets.token_bytes(32)))
    return item


def test_migration_skips_locked_item_and_overlapping_batch(settings):
    """An uncommitted write should defer migration."""
    settings.BLOB_STORAGE_ENABLED = True
    item = _legacy_file()
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        mock.patch.object(blobs.malware_detection, "analyse_file"),
    ):
        with transaction.atomic():
            locked = models.Item.objects.select_for_update().get(pk=item.pk)
            item_analyses.start(locked)
            _run(executor, lambda: blob_migration.run(None, 1)).result(timeout=10)
            assert models.BlobMigration.objects.get().status == "deferred"
        with blob_migration._batch_lock():  # pylint: disable=protected-access
            with pytest.raises(blob_migration.MigrationBusy):
                _run(executor, lambda: blob_migration.run(None, 1)).result(timeout=10)


@pytest.mark.parametrize("operation", ["wopi", "celery"])
def test_migration_rename_waits_for_attachment(operation):
    """A rename should use the latest storage reference after migration."""
    item = _legacy_file()
    key = item.file_key

    def rename():
        if operation == "wopi":
            WopiViewSet._save_new_filename(item, "new.txt", "new")  # pylint: disable=protected-access
        else:
            rename_file(item.pk, "new")

    attached, release = threading.Event(), threading.Event()

    def migrate():
        with transaction.atomic():
            blob_migration.move_item_to_blob(models.Item.objects.get(pk=item.pk))
            attached.set()
            release.wait(timeout=15)

    with (
        ThreadPoolExecutor(max_workers=2) as executor,
        mock.patch.object(blobs.malware_detection, "analyse_file"),
    ):
        migration = _run(executor, migrate)
        assert attached.wait(timeout=10)
        result = _run(executor, rename)
        try:
            _wait_for_a_blocked_connection()
        finally:
            release.set()
        migration.result(timeout=10)
        result.result(timeout=10)
    item.refresh_from_db()
    assert item.blob_id
    assert item.filename == "new.txt"
    assert default_storage.exists(key)
    assert not default_storage.exists(f"{item.key_base}/new.txt")


def test_services_blobs_locks_version_upload_waits_for_concurrent_write(settings):
    """A save that commits while a version upload waits should prevent the replacement."""
    settings.BLOB_STORAGE_ENABLED = True
    user = factories.UserFactory()
    item = factories.ItemFactory(
        type="file",
        filename="report.txt",
        blob=factories.BlobFactory(),
        update_upload_state="ready",
        users=[(user, "editor")],
    )
    models.ItemVersion.add(item, item.blob, item.creator)
    content = secrets.token_hex(16).encode()
    reservation = version_uploads.reserve(
        item, user, len(content), hashlib.sha256(content).hexdigest()
    )
    pending = models.Item.objects.get(upload_state="pending", creator=item.creator)
    default_storage.save(pending.file_key, ContentFile(content))

    written, release = threading.Event(), threading.Event()
    saved = models.Item.objects.get(pk=item.pk)

    def write():
        """Keep the editor's version uncommitted until confirmation waits for its lock."""
        with transaction.atomic():
            blobs.write_item_content(saved, secrets.token_bytes(32), author=user)
            written.set()
            release.wait(timeout=15)

    def confirm():
        """Confirm the upload from a different connection."""
        version_uploads.confirm(item, user, reservation["upload_token"])

    with (
        mock.patch.object(blobs.malware_detection, "analyse_file"),
        ThreadPoolExecutor(max_workers=2) as executor,
    ):
        writer = _run(executor, write)
        assert written.wait(timeout=10)
        attempt = _run(executor, confirm)
        try:
            _wait_for_a_blocked_connection()
        finally:
            release.set()
        writer.result(timeout=10)
        assert isinstance(attempt.exception(timeout=10), version_uploads.VersionConflict)

    item.refresh_from_db()
    assert item.blob_id == saved.blob_id
    assert item.versions.count() == 2
