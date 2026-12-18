"""Tests for the migrate_items_to_blobs management command."""

import hashlib
import secrets
from datetime import timedelta
from io import BytesIO, StringIO
from unittest import mock

from django.contrib.auth.models import Permission
from django.core.files.storage import default_storage
from django.core.management import CommandError, call_command
from django.utils import timezone

import pytest
from lasuite.malware_detection.enums import ReportStatus

from core import factories, models
from core.malware_detection import malware_detection_callback
from core.services import blob_migration, blob_sources, blobs, item_analyses
from core.tasks.item import cleanup_selected_sources, migrate_selected_files, process_item_purge
from wopi.services.lock import LockService

pytestmark = pytest.mark.django_db


def _file(state=models.ItemUploadStateChoices.READY, **kwargs):
    """Create a file with a content that no other test uses, under its own key."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="file.txt",
        update_upload_state=state,
        **kwargs,
    )
    default_storage.save(item.file_key, BytesIO(secrets.token_bytes(32)))
    return item


def test_migrate_items_to_blobs_blob_storage_disabled():
    """The command should refuse to create blobs while the blob storage is disabled."""
    item = _file()

    with pytest.raises(CommandError, match="BLOB_STORAGE_ENABLED"):
        call_command("migrate_items_to_blobs")

    item.refresh_from_db()
    assert item.blob is None


def test_migrate_items_to_blobs(settings):
    """The command should move the ready files to blobs, and only them."""
    settings.BLOB_STORAGE_ENABLED = True
    ready = _file()
    ready_key = ready.file_key
    trashed = _file()
    trashed.soft_delete()
    too_large = _file(models.ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE)
    blob = factories.BlobFactory()
    with_blob = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        blob=blob,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    others = [
        _file(models.ItemUploadStateChoices.PENDING),
        _file(models.ItemUploadStateChoices.ANALYZING),
        _file(models.ItemUploadStateChoices.SUSPICIOUS),
        factories.ItemFactory(type=models.ItemTypeChoices.FOLDER),
    ]
    hard_deleted = _file()
    hard_deleted.soft_delete()
    hard_deleted.hard_delete()
    others.append(hard_deleted)
    out = StringIO()

    call_command("migrate_items_to_blobs", stdout=out)

    for item in (ready, trashed, too_large):
        item.refresh_from_db()
        assert item.blob is not None
    assert default_storage.exists(ready_key)
    assert models.BlobSource.objects.count() == 3
    with_blob.refresh_from_db()
    assert with_blob.blob == blob
    for item in others:
        item.refresh_from_db()
        assert item.blob is None
    assert "Moved 3 file(s) to blobs, 0 failed, 0 deferred, 0 incomplete." in out.getvalue()


@pytest.mark.parametrize("verdict", ["ready", "suspicious"])
@pytest.mark.usefixtures("indexer_settings")
def test_migration_index_verdict(verdict, django_capture_on_commit_callbacks):
    """Only a changed verdict should refresh the index, regardless of the file timestamp."""
    item = _file()
    modified = item.updated_at
    with default_storage.open(item.file_key, "rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    factories.BlobFactory(hash=digest, size=32, upload_state=verdict)
    with (
        mock.patch("core.tasks.search.file_indexer_task.delay") as refresh,
        mock.patch("core.tasks.search.batch_file_indexer_task.apply_async") as batch,
        django_capture_on_commit_callbacks(execute=True),
    ):
        blob_migration.move_item_to_blob(item)
        refresh.assert_not_called()

    item.refresh_from_db()
    assert item.updated_at == modified
    assert item.upload_state == verdict
    batch.assert_not_called()
    if verdict == "suspicious":
        refresh.assert_called_once_with(item.pk)
    else:
        refresh.assert_not_called()


def test_migrate_items_to_blobs_limit(settings):
    """The limit should stop the command after this number of attempted files."""
    settings.BLOB_STORAGE_ENABLED = True
    for _ in range(3):
        _file()
    out = StringIO()

    call_command("migrate_items_to_blobs", "--limit=2", stdout=out)

    assert models.Item.objects.filter(blob__isnull=False).count() == 2
    assert "Moved 2 file(s) to blobs, 0 failed, 0 deferred, 0 incomplete." in out.getvalue()


def test_migrate_items_to_blobs_failure(settings):
    """A file that fails should not stop the other files."""
    settings.BLOB_STORAGE_ENABLED = True
    # The object of this file is not in the storage.
    broken = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="missing.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    files = [_file(), _file()]
    out = StringIO()

    call_command("migrate_items_to_blobs", stdout=out)

    broken.refresh_from_db()
    assert broken.blob is None
    for item in files:
        item.refresh_from_db()
        assert item.blob is not None
    assert "Moved 2 file(s) to blobs, 1 failed, 0 deferred, 0 incomplete." in out.getvalue()


def test_migration_pilot(settings):
    """A pilot should process only explicitly selected files."""
    settings.BLOB_MIGRATION_PILOT_ENABLED = True
    first, second, other = _file(), _file(), _file()
    with pytest.raises(CommandError, match="BLOB_STORAGE_ENABLED"):
        call_command("migrate_items_to_blobs")
    call_command("migrate_items_to_blobs", f"--item-id={first.pk}", f"--item-id={second.pk}")
    assert set(models.BlobMigration.objects.values_list("pk", flat=True)) == {first.pk, second.pk}
    other.refresh_from_db()
    assert not other.blob_id


def test_migration_limit_and_rotation(settings):
    """A missing file should not starve other files in small batches."""
    settings.BLOB_STORAGE_ENABLED = True
    first, second = sorted([_file(), _file()], key=lambda item: item.pk)
    default_storage.delete(first.file_key)
    call_command("migrate_items_to_blobs", "--limit=1")
    assert models.BlobMigration.objects.get().status == "failed"
    call_command("migrate_items_to_blobs", "--limit=1")
    second.refresh_from_db()
    assert second.blob_id


def test_migration_defers_locked_files(settings):
    """A file open in WOPI should keep its own key."""
    settings.BLOB_STORAGE_ENABLED = True
    item = _file()
    lock = LockService(item)
    lock.lock("open")
    try:
        call_command("migrate_items_to_blobs")
        assert models.BlobMigration.objects.get().status == "deferred"
        assert not models.BlobSource.objects.exists()
    finally:
        lock.unlock()


def test_migration_analysis_between_copy_and_lock():
    """A concurrent scan should defer migration even before it enters the queue."""
    item = _file()
    inventory = blob_sources.inventory

    def start_scan(instance, head):
        sources = inventory(instance, head)
        item_analyses.start(instance)
        return sources

    with mock.patch.object(blob_sources, "inventory", start_scan):
        with pytest.raises(blobs.ContentMismatch, match="Waiting"):
            blob_migration.move_item_to_blob(item)
    first = item.analysis.pk
    models.ItemAnalysis.objects.update(updated_at=timezone.now() - timedelta(hours=2))
    call_command("retry_blob_analyses")
    second = models.ItemAnalysis.objects.get().pk
    assert second != first
    malware_detection_callback(
        item.file_key, ReportStatus.UNSAFE, {}, item_id=item.pk, analysis_id=str(first)
    )
    item.refresh_from_db()
    assert item.upload_state == models.ItemUploadStateChoices.READY
    with pytest.raises(blobs.ContentMismatch, match="Waiting"):
        blob_migration.move_item_to_blob(item)
    malware_detection_callback(
        item.file_key, ReportStatus.SAFE, {}, item_id=item.pk, analysis_id=str(second)
    )
    blob_migration.move_item_to_blob(item)
    assert item.blob_id
    assert not models.ItemAnalysis.objects.exists()


def test_migration_cleanup(settings):
    """Cleanup should wait a week and retry transient failures."""
    settings.BLOB_STORAGE_ENABLED = True
    item = _file()
    key = item.file_key
    start = timezone.now()
    call_command("migrate_items_to_blobs")
    source = models.BlobSource.objects.get()
    assert source.delete_after >= start + timedelta(hours=168)
    call_command("cleanup_blob_sources")
    assert default_storage.exists(key)
    models.BlobSource.objects.update(delete_after=start)
    with mock.patch.object(
        default_storage.connection.meta.client,
        "delete_object",
        side_effect=blob_sources.BotoCoreError(),
    ):
        call_command("cleanup_blob_sources")
    assert models.BlobSource.objects.exists()
    call_command("cleanup_blob_sources")
    assert not default_storage.exists(key)
    assert not models.BlobSource.objects.exists()
    item.refresh_from_db()
    assert default_storage.exists(item.file_key)


def test_migration_cleanup_reused_key(settings):
    """Cleanup should preserve a replacement and accept an absent object."""
    settings.BLOB_MIGRATION_GRACE_HOURS = 0
    item = _file()
    key = item.file_key
    blob_migration.move_item_to_blob(item)
    client = default_storage.connection.meta.client
    client.put_object(Bucket=default_storage.bucket_name, Key=key, Body=b"replacement")
    previous = models.BlobSource.objects.get()
    call_command("cleanup_blob_sources")
    assert (
        client.get_object(Bucket=default_storage.bucket_name, Key=key)["Body"].read()
        == b"replacement"
    )
    if previous.version_id not in ("", "null"):
        assert not models.BlobSource.objects.exists()
        return
    assert models.BlobSource.objects.exists()
    default_storage.delete(key)
    call_command("cleanup_blob_sources")
    assert models.BlobSource.objects.get().issue == "changed"
    call_command("cleanup_blob_sources", "--retry-changed")
    assert not models.BlobSource.objects.exists()


@pytest.fixture(name="storage_bucket")
def fixture_storage_bucket(request):
    """Isolate S3 versioning from the bucket shared by the test workers."""
    client = default_storage.connection.meta.client
    bucket = f"drive-versions-{secrets.token_hex(10)}"
    client.create_bucket(Bucket=bucket)
    try:
        if getattr(request, "param", True):
            client.put_bucket_versioning(
                Bucket=bucket, VersioningConfiguration={"Status": "Enabled"}
            )
        with (
            mock.patch.object(default_storage, "bucket_name", bucket),
            mock.patch.object(default_storage, "_bucket", None),
        ):
            yield bucket
    finally:
        versions = client.list_object_versions(Bucket=bucket)
        for obj in versions.get("Versions", []) + versions.get("DeleteMarkers", []):
            client.delete_object(Bucket=bucket, Key=obj["Key"], VersionId=obj["VersionId"])
        client.delete_bucket(Bucket=bucket)


def test_migration_history_resume(settings, storage_bucket):
    """History should keep A, B, A across a rename, interruption and new save."""
    settings.BLOB_STORAGE_ENABLED = True
    settings.BLOB_MIGRATION_GRACE_HOURS = 0
    item = factories.ItemFactory(type="file", filename="now.txt", update_upload_state="ready")
    client = default_storage.connection.meta.client
    old = {"Bucket": storage_bucket, "Key": f"{item.key_base}/before.txt"}
    current = {"Bucket": storage_bucket, "Key": item.file_key}
    first, second = secrets.token_bytes(32), secrets.token_bytes(32)
    a = client.put_object(**old, Body=first)
    b = client.put_object(**old, Body=second)
    client.delete_object(**old)
    client.put_object(**current, Body=first)
    objects = client.list_object_versions(Bucket=storage_bucket)["Versions"]
    original = next(obj for obj in objects if obj["VersionId"] == a["VersionId"])
    head = client.head_object

    def interrupt(**params):
        if params.get("VersionId") == a["VersionId"]:
            raise OSError("Storage interrupted")
        return head(**params)

    with mock.patch.object(client, "head_object", side_effect=interrupt):
        call_command("migrate_items_to_blobs")
    item.refresh_from_db()
    assert models.BlobMigration.objects.get().status == "failed"
    assert list(item.versions.values_list("rank", flat=True)) == [0, -1]
    imported = item.versions.get(rank=-1)
    assert imported.blob.upload_state is None
    assert imported.blob.hash == hashlib.sha256(second).hexdigest()
    assert models.BlobSource.objects.get(rank=-1).version_id == b["VersionId"]
    blobs.write_item_content(item, secrets.token_bytes(32))
    call_command("migrate_items_to_blobs")
    call_command("migrate_items_to_blobs")
    assert models.BlobMigration.objects.get().status == "moved"
    assert list(item.versions.values_list("rank", flat=True)) == [1, 0, -1, -2]
    assert item.versions.first().blob_id == item.blob_id
    assert item.versions.get(rank=-1).pk == imported.pk
    oldest = item.versions.get(rank=-2)
    assert oldest.blob_id == item.versions.get(rank=0).blob_id
    assert oldest.filename == "before.txt"
    assert oldest.created_at == original["LastModified"]
    assert oldest.author_id is None
    call_command("cleanup_blob_sources")
    assert not models.BlobSource.objects.exists()
    assert not client.list_object_versions(Bucket=storage_bucket, Prefix=item.key_base).get(
        "Versions"
    )


@pytest.fixture(name="pilot")
def fixture_pilot(client, settings):
    """Provide an authenticated superuser and static assets for the confirmation page."""
    settings.STORAGES = {
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
    client.force_login(factories.UserFactory(is_staff=True, is_superuser=True))
    return client


def _confirm(preview):
    """Submit the action with the same fields as the confirmation form."""
    context = preview.context_data
    return {
        "action": context["action"],
        "_selected_action": context["selected"],
        "select_across": "1" if context["across"] else "0",
        "selection": context["selection"],
        "apply": "1",
    }


def test_migration_admin_confirmation(pilot, settings):
    """The pilot should migrate only confirmed eligible files."""
    settings.BLOB_STORAGE_ENABLED = False
    settings.BLOB_MIGRATION_PILOT_ENABLED = False
    client = pilot
    selected, other = _file(size=32), _file(size=32)
    folder = factories.ItemFactory(type="folder")
    data = {"action": "migrate_to_blobs", "_selected_action": [selected.pk, folder.pk]}
    url = "/admin/core/item/"
    assert client.post(url, data).status_code == 302
    assert not models.BlobMigration.objects.exists()
    settings.BLOB_MIGRATION_PILOT_ENABLED = True
    preview = client.post(url, data)
    assert preview.status_code == 200
    assert str(selected.pk) in preview.content.decode()
    assert "32.0 B" in preview.content.decode()
    assert "Pilot mode" not in preview.content.decode()
    assert str(folder.pk) not in preview.content.decode()
    assert not models.BlobMigration.objects.exists()
    assert client.post(url, _confirm(preview)).status_code == 302
    assert models.BlobMigration.objects.get().item_id == selected.pk
    page = client.get(url + "?storage=blob").content.decode()
    assert f"/admin/core/item/{selected.pk}/versions/" in page
    assert "Moved" in page
    assert str(other.pk) not in page
    page = client.get(url + "?storage=item").content.decode()
    assert str(other.pk) in page
    assert f"/admin/core/item/{other.pk}/versions/" not in page
    assert str(selected.pk) not in page


def test_migration_inventory_ties_across_pages():
    """The inventory should keep the S3 order across page boundaries."""
    item = _file()
    client = default_storage.connection.meta.client
    head = client.head_object(Bucket=default_storage.bucket_name, Key=item.file_key)
    current = {
        "Key": item.file_key,
        "VersionId": head.get("VersionId", "null"),
        "ETag": head["ETag"],
        "LastModified": head["LastModified"],
        "IsLatest": True,
    }
    with mock.patch.object(client, "get_paginator") as paginator:
        paginator.return_value.paginate.return_value = [
            {"Versions": [current, {**current, "VersionId": "a"}]},
            {"DeleteMarkers": [current]},
            {"Versions": [{**current, "VersionId": "z"}]},
        ]
        sources = blob_sources.inventory(item, head)
    assert [(s.version_id, s.rank) for s in sources[1:]] == [("a", -1), ("z", -2)]


def test_temporary_upload_cleanup_after_restart():
    """Cleanup should resume if the uploader stops before its commit hook runs."""
    item = _file()
    key = item.file_key
    client = default_storage.connection.meta.client
    head = client.head_object(Bucket=default_storage.bucket_name, Key=key)
    with blobs.uploaded_blob(key, head) as blob:
        blobs.attach(item, blob)
        blob_sources.discard_upload(item, key, head)
    assert default_storage.exists(key)
    call_command("cleanup_blob_sources")
    assert not default_storage.exists(key)
    assert default_storage.exists(item.file_key)


def test_migration_refuses_replaced_unversioned_source():
    """Cleanup should preserve a replacement under an unversioned key."""
    item = _file()
    client = default_storage.connection.meta.client
    source = models.BlobSource.objects.create(
        item_id=item.pk,
        key=item.file_key,
        version_id="",
        etag="before",
        modified_at=timezone.now(),
        rank=0,
        delete_after=timezone.now(),
    )
    with (
        mock.patch.object(client, "head_object", return_value={"ETag": "after"}),
        mock.patch.object(client, "delete_object") as delete,
    ):
        assert blob_sources.cleanup(source.pk) == "changed"
    delete.assert_not_called()
    assert models.BlobSource.objects.exists()


def test_migration_partial_history(settings, storage_bucket):
    """Missing and changed versions should leave gaps without blocking older versions."""
    settings.BLOB_STORAGE_ENABLED = True
    item = _file()
    client = default_storage.connection.meta.client
    key = {"Bucket": storage_bucket, "Key": item.file_key}
    for _ in range(4):
        client.put_object(**key, Body=secrets.token_bytes(32))
    call_command("migrate_items_to_blobs", "--versions-per-item", "1")
    assert models.BlobMigration.objects.get().detail == "3 pending"
    assert item.versions.get(rank=0).author_id is None
    expired = models.BlobSource.objects.get(rank=-2)
    changed = models.BlobSource.objects.get(rank=-3)
    client.delete_object(**blob_sources.location(expired))
    head = client.head_object

    def mismatch(**params):
        actual = head(**params)
        if params.get("VersionId") == changed.version_id:
            return {**actual, "ETag": "replacement"}
        return actual

    out = StringIO()
    with mock.patch.object(client, "head_object", side_effect=mismatch):
        call_command("migrate_items_to_blobs", stdout=out)
    assert "1 changed, 1 missing" in out.getvalue()
    assert "1 incomplete" in out.getvalue()
    assert list(item.versions.values_list("rank", flat=True)) == [0, -1, -4]
    assert not blob_migration.candidates().exists()
    assert blob_migration.run(None, 1) == []
    with pytest.raises(CommandError, match="requires --item-id"):
        call_command("migrate_items_to_blobs", "--retry-changed")
    call_command("migrate_items_to_blobs", "--retry-changed", "--item-id", str(item.pk))
    assert list(item.versions.values_list("rank", flat=True)) == [0, -1, -3, -4]
    assert models.BlobMigration.objects.get().detail == "1 missing"
    assert not blob_migration.candidates().exists()
    call_command("migrate_items_to_blobs", "--item-id", str(item.pk))
    assert models.BlobMigration.objects.get().status == "partial"
    expired.refresh_from_db()
    assert expired.issue == "missing"
    assert expired.delete_after is None


@pytest.mark.parametrize("storage_bucket", [False, True], indirect=True)
def test_migration_delete_condition(storage_bucket, settings):
    """Only mutable sources should require a conditional DELETE."""
    settings.BLOB_MIGRATION_GRACE_HOURS = 0
    item = _file()
    blob_migration.move_item_to_blob(item)
    source = models.BlobSource.objects.get()
    client = default_storage.connection.meta.client
    expected = blob_sources.location(source)
    if source.version_id in ("", "null"):
        expected["IfMatch"] = source.etag
    with mock.patch.object(client, "delete_object", wraps=client.delete_object) as delete:
        call_command("cleanup_blob_sources")
    delete.assert_called_once_with(**expected)
    assert not models.BlobSource.objects.exists()
    assert not client.list_object_versions(Bucket=storage_bucket, Prefix=source.key).get("Versions")


@pytest.mark.parametrize("code", ["InvalidRequest", "PreconditionFailed"])
@pytest.mark.parametrize("version_id", ["", "null"])
def test_migration_refused_delete(code, version_id, settings):
    """A refused deletion should be reported and never retried without its precondition."""
    item = _file()
    client = default_storage.connection.meta.client
    head = client.head_object(Bucket=default_storage.bucket_name, Key=item.file_key)
    head["VersionId"] = version_id
    source = blob_sources.source_for(item, item.file_key, head)
    source.delete_after = timezone.now()
    source.save()
    out = StringIO()
    error = blob_sources.ClientError({"Error": {"Code": code}}, "DeleteObject")
    with (
        mock.patch.object(client, "head_object", return_value=head),
        mock.patch.object(client, "delete_object", side_effect=error) as delete,
    ):
        call_command("cleanup_blob_sources", stdout=out)
        delete.assert_called_once_with(**blob_sources.location(source), IfMatch=source.etag)
        source.refresh_from_db()
        settings.BLOB_SOURCE_CONDITIONAL_DELETE = False
        delete.reset_mock(side_effect=True)
        call_command("cleanup_blob_sources")
        if code == "InvalidRequest":
            assert "1 failed (InvalidRequest)" in out.getvalue()
            delete.assert_called_once_with(**blob_sources.location(source))
        else:
            assert "1 changed" in out.getvalue()
            assert source.issue == "changed"
            delete.assert_not_called()


def test_migration_busy_pilot(settings):
    """The worker should retain the selected files through a long batch."""
    settings.BLOB_MIGRATION_PILOT_ENABLED = True
    selected = [str(_file().pk)]
    with mock.patch.object(
        blob_migration, "run", side_effect=[blob_migration.MigrationBusy()] * 4 + [None]
    ) as run:
        migrate_selected_files.delay(selected).get()
    assert run.call_args_list == [mock.call(selected, 1, retry_changed=False)] * 5


@pytest.mark.parametrize("failure", [blob_migration.IntegrityError, models.Blob.DoesNotExist])
def test_migration_isolated_failure(settings, failure):
    """A failed attachment should leave the next file eligible in the same batch."""
    settings.BLOB_STORAGE_ENABLED = True
    first, second = _file(), _file()
    with mock.patch.object(blob_migration, "move_item_to_blob", side_effect=[failure(), None]):
        results = blob_migration.run([first.pk, second.pk], 2)
    assert [result.status for result in results] == ["failed", "moved"]


def test_migration_admin_batches(pilot, settings):
    """Selecting all matching files should queue each confirmed UUID once in bounded tasks."""
    settings.BLOB_MIGRATION_PILOT_ENABLED = True
    owner = factories.UserFactory()
    items = factories.ItemFactory.create_batch(
        201, creator=owner, type="file", update_upload_state="ready"
    )
    factories.ItemFactory(type="file", update_upload_state="ready", link_reach="public")
    url = "/admin/core/item/?link_reach__exact=restricted"
    data = {"action": "migrate_to_blobs", "_selected_action": items[0].pk, "select_across": "1"}
    with mock.patch.object(migrate_selected_files, "delay") as queue:
        preview = pilot.post(url, data)
        assert "Pilot mode" in preview.content.decode()
        assert preview.context_data["count"] == 201
        assert len(preview.context_data["preview"]) == 100
        assert len(preview.context_data["selected"]) == 1
        queue.assert_not_called()
        assert pilot.post(url, _confirm(preview)).status_code == 302
    batches = [call.args[0] for call in queue.call_args_list]
    assert [len(batch) for batch in batches] == [100, 100, 1]
    assert [pk for batch in batches for pk in batch] == sorted(str(item.pk) for item in items)


def test_migration_admin_bulk_confirmation(pilot, settings):
    """The pilot warning should disappear when bulk migration is enabled."""
    settings.BLOB_MIGRATION_PILOT_ENABLED = True
    settings.BLOB_STORAGE_ENABLED = True
    item = _file()
    preview = pilot.post(
        "/admin/core/item/",
        {"action": "migrate_to_blobs", "_selected_action": item.pk, "select_across": "1"},
    )
    assert preview.context_data["count"] == 1
    assert "Pilot mode" not in preview.content.decode()


def test_migration_admin_stale_confirmation(pilot, settings):
    """An eligible file added between preview and confirmation should require a new review."""
    settings.BLOB_MIGRATION_PILOT_ENABLED = True
    first = _file()
    url = "/admin/core/item/"
    preview = pilot.post(
        url, {"action": "migrate_to_blobs", "_selected_action": first.pk, "select_across": "1"}
    )
    _file()
    with mock.patch.object(migrate_selected_files, "delay") as queue:
        changed = pilot.post(url, _confirm(preview))
        assert changed.context_data["count"] == 2
        assert changed.context_data["selection"] != preview.context_data["selection"]
        queue.assert_not_called()


def test_migration_admin_retry_history(pilot, settings, storage_bucket):
    """A staff member with change rights should be able to resume only selected histories."""
    settings.BLOB_MIGRATION_PILOT_ENABLED = True
    item = _file()
    client = default_storage.connection.meta.client
    client.put_object(Bucket=storage_bucket, Key=item.file_key, Body=secrets.token_bytes(32))
    blob_migration.move_item_to_blob(item)
    models.BlobSource.objects.filter(rank=-1).update(issue="changed")
    models.BlobMigration.objects.create(item_id=item.pk, status="partial")
    staff = factories.UserFactory(is_staff=True)
    staff.user_permissions.add(
        Permission.objects.get(codename="change_item", content_type__app_label="core")
    )
    pilot.force_login(staff)
    url = "/admin/core/item/?migration=partial"
    data = {"action": "retry_blob_import", "_selected_action": [item.pk, _file().pk]}
    preview = pilot.post(url, data)
    assert preview.context_data["selected"] == [item.pk]
    assert pilot.post(url, _confirm(preview)).status_code == 302
    assert item.versions.filter(rank=-1).exists()
    assert models.BlobMigration.objects.get().status == "moved"


def test_migration_missing_during_purge(settings):
    """Purge should keep a source eligible for cleanup if an import later reports it missing."""
    settings.BLOB_MIGRATION_GRACE_HOURS = 0
    settings.BLOB_STORAGE_ENABLED = True
    item = _file()
    blob_migration.move_item_to_blob(item)
    source = models.BlobSource.objects.create(
        item_id=item.pk,
        key=f"{item.key_base}/gone",
        rank=-1,
        etag="gone",
        modified_at=timezone.now(),
    )
    client = default_storage.connection.meta.client
    head = client.head_object

    def purge_before_response(**params):
        item.soft_delete()
        item.hard_delete()
        process_item_purge(item.pk)
        return head(**params)

    with mock.patch.object(client, "head_object", side_effect=purge_before_response):
        blob_migration.run([item.pk], 1)

    source.refresh_from_db()
    assert source.delete_after is not None
    assert not source.issue
    assert blob_sources.cleanup(source.pk) == "absent"


def test_migration_admin_cleanup_after_purge(pilot, settings):
    """A purged item should leave a changed source for explicit cleanup after the grace period."""
    item = _file()
    key = item.file_key
    blob_migration.move_item_to_blob(item)
    source = models.BlobSource.objects.get()
    source.issue = "changed"
    source.delete_after = None
    source.save()
    models.BlobSource.objects.create(
        item_id=item.pk,
        key=f"{item.key_base}/expired",
        rank=-1,
        etag="expired",
        issue="missing",
        modified_at=timezone.now(),
    )
    settings.BLOB_MIGRATION_GRACE_HOURS = 24
    item.soft_delete()
    item.hard_delete()
    start = timezone.now()
    process_item_purge(item.pk)
    assert not models.Item.objects.filter(pk=item.pk).exists()
    assert models.BlobSource.objects.get().delete_after >= start + timedelta(days=1)
    url = "/admin/core/blobsource/"
    data = {"action": "retry_cleanup", "_selected_action": source.pk}
    assert pilot.post(url, data).status_code == 302
    models.BlobSource.objects.update(delete_after=start)
    call_command("cleanup_blob_sources")
    assert default_storage.exists(key)
    preview = pilot.post(url, data)
    assert key in preview.content.decode()
    assert "Refresh the source list" in preview.content.decode()
    assert "Pilot mode" not in preview.content.decode()
    assert pilot.post(url, _confirm(preview)).status_code == 302
    assert not default_storage.exists(key)
    assert not models.BlobSource.objects.exists()


def test_migration_admin_cleanup_permissions(pilot):
    """An admin with model rights alone should not see or clean source objects."""
    staff = factories.UserFactory(is_staff=True)
    staff.user_permissions.add(*Permission.objects.filter(content_type__model="blobsource"))
    pilot.force_login(staff)
    url = "/admin/core/blobsource/"
    with mock.patch.object(cleanup_selected_sources, "delay") as queue:
        assert pilot.get(url).status_code == 403
        assert pilot.post(url, {"action": "retry_cleanup", "select_across": "1"}).status_code == 403
        queue.assert_not_called()


def test_migration_cleanup_transient_error_after_recheck(settings):
    """A matching source should rejoin automatic cleanup after a transient DELETE failure."""
    settings.BLOB_MIGRATION_GRACE_HOURS = 0
    item = _file()
    blob_migration.move_item_to_blob(item)
    models.BlobSource.objects.update(issue="changed")
    client = default_storage.connection.meta.client
    error = blob_sources.ClientError({"Error": {"Code": "503"}}, "DeleteObject")
    with mock.patch.object(client, "delete_object", side_effect=error):
        call_command("cleanup_blob_sources", "--retry-changed")
    assert models.BlobSource.objects.get().issue == ""
    call_command("cleanup_blob_sources")
    assert not models.BlobSource.objects.exists()


@pytest.mark.parametrize("storage_bucket", [False], indirect=True)
@pytest.mark.parametrize("temporary", [True, False])
def test_migration_versioning_before_cleanup(storage_bucket, temporary, settings):
    """Cleanup should delete the original revision if versioning starts after the copy."""
    settings.BLOB_MIGRATION_GRACE_HOURS = 0
    item = _file()
    client = default_storage.connection.meta.client
    key = item.file_key
    if temporary:
        head = client.head_object(Bucket=storage_bucket, Key=key)
        head.pop("VersionId", None)
        blob_sources.discard_upload(item, key, head)
    else:
        blob_migration.move_item_to_blob(item)
    source = models.BlobSource.objects.get()
    client.put_bucket_versioning(
        Bucket=storage_bucket, VersioningConfiguration={"Status": "Enabled"}
    )
    assert blob_sources.cleanup(source.pk) == "deleted"
    remaining = client.list_object_versions(Bucket=storage_bucket, Prefix=key)
    assert not remaining.get("Versions")
    assert not remaining.get("DeleteMarkers")


@pytest.mark.parametrize("storage_bucket", [False], indirect=True)
@pytest.mark.parametrize("enable_versioning", [False, True])
def test_migration_null_version(settings, storage_bucket, enable_versioning):
    """History should recover an old name or an object that predates bucket versioning."""
    settings.BLOB_STORAGE_ENABLED = True
    settings.BLOB_MIGRATION_GRACE_HOURS = 0
    item = _file()
    client = default_storage.connection.meta.client
    old_key = item.file_key
    old = client.get_object(Bucket=storage_bucket, Key=old_key)["Body"].read()
    if enable_versioning:
        client.put_bucket_versioning(
            Bucket=storage_bucket, VersioningConfiguration={"Status": "Enabled"}
        )
    else:
        item.filename = "renamed.txt"
        item.save(update_fields=["filename"])
    client.put_object(Bucket=storage_bucket, Key=item.file_key, Body=secrets.token_bytes(32))
    call_command("migrate_items_to_blobs")
    source = models.BlobSource.objects.get(rank=-1)
    assert source.version_id == "null"
    assert item.versions.get(rank=-1).blob.hash == hashlib.sha256(old).hexdigest()
    assert blob_sources.cleanup(source.pk) == "deleted"
    assert default_storage.exists(item.versions.get(rank=-1).blob.file_key)
    if enable_versioning:
        assert default_storage.exists(item.file_key)
