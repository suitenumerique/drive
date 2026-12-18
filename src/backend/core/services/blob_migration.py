"""Migrate files in short transactions and resume historical imports by source."""

import logging
from contextlib import contextmanager

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.db import IntegrityError, connection, transaction
from django.db.models import Count, Exists, OuterRef, Q

from botocore.exceptions import BotoCoreError, ClientError

from core import models
from core.api import utils
from core.services import blob_sources, blobs, item_analyses
from core.tasks.search import file_indexer_task
from wopi.services.lock import LockService

logger = logging.getLogger(__name__)
Status = models.BlobMigration.Status
VERSIONS_PER_ITEM = 100


class MigrationBusy(Exception):
    """Indicate that another batch is running."""


@contextmanager
def _batch_lock():
    """Exclude overlapping runs without keeping a transaction open during storage I/O."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(hashtext('drive.migrate_items_to_blobs'))")
        if not cursor.fetchone()[0]:
            raise MigrationBusy()
        try:
            yield
        finally:
            cursor.execute("SELECT pg_advisory_unlock(hashtext('drive.migrate_items_to_blobs'))")


def enabled(targeted):
    """Allow pilot mode only for explicitly selected files."""
    return settings.BLOB_STORAGE_ENABLED or (targeted and settings.BLOB_MIGRATION_PILOT_ENABLED)


def candidates(*, include_gaps=False):
    """Include unfinished imports even if Drive already has newer versions."""
    pending = models.BlobSource.objects.filter(delete_after__isnull=True)
    if not include_gaps:
        pending = pending.filter(issue="")
    return models.Item.objects.filter(
        Q(blob__isnull=True, upload_state__in=blobs.USABLE_STATES, filename__isnull=False)
        | Q(blob__isnull=False, pk__in=pending.values("item_id")),
        type=models.ItemTypeChoices.FILE,
        hard_deleted_at__isnull=True,
    )


def _check(item, key):
    """Check all the conditions that can change during a copy."""
    if item.type != models.ItemTypeChoices.FILE or not item.filename:
        raise blobs.ContentMismatch("Not a file.")
    if (
        item.blob_id
        or item.hard_deleted_at
        or item.upload_state not in blobs.USABLE_STATES
        or item.file_key != key
    ):
        raise blobs.ContentMismatch("File changed or no longer eligible.")
    if LockService(item).is_locked():
        raise blobs.ContentMismatch("Open in an editor.")
    if models.ItemAnalysis.objects.filter(item=item).exists() or item_analyses.in_progress(key):
        raise blobs.ContentMismatch("Waiting for a scan result.")


def move_item_to_blob(item):
    """Capture the inventory and attach the current object before importing older versions."""
    key = item.file_key
    _check(item, key)
    client = default_storage.connection.meta.client
    params = {"Bucket": default_storage.bucket_name, "Key": key}
    head = client.head_object(**params)
    sources = blob_sources.inventory(item, head)
    current = sources[0]
    with blobs.uploaded_blob(key, head) as blob:
        item.refresh_from_db(from_queryset=models.Item.objects.select_for_update(skip_locked=True))
        _check(item, key)
        if not blob_sources.matches(current, client.head_object(**params)):
            raise blobs.ContentMismatch("The object changed during the copy.")

        # A WOPI file can stay ready after an inconclusive scan. Only trust a blob verdict.
        previous_state = item.upload_state
        blobs.attach(item, blob, keep_timestamp=True, size=blob.size)
        if settings.SEARCH_INDEXER_CLASS and item.upload_state != previous_state:
            transaction.on_commit(lambda: file_indexer_task.delay(item.pk), robust=True)
        # The creator may not have made the last edit.
        item.versions.filter(rank=0).update(created_at=current.modified_at, author=None)
        current.delete_after = blob_sources.deadline()
        models.BlobSource.objects.bulk_create(sources)


def _import_version(item, source):
    """Import one immutable revision and checkpoint its rank in the same transaction."""
    head = blob_sources.check_source(source)
    if head is None:
        return
    client = default_storage.connection.meta.client
    filename = source.key.rsplit("/", 1)[1]
    with blobs.uploaded_blob(source.key, head, version_id=source.version_id) as blob:
        # Legacy metadata can come from an upload client.
        sample = b""
        if blob.size:
            sample = client.get_object(
                Bucket=default_storage.bucket_name, Key=blob.file_key, Range="bytes=0-2047"
            )["Body"].read()
        mimetype = utils.detect_mimetype(sample, filename=filename)
        item.refresh_from_db(from_queryset=models.Item.objects.select_for_update(skip_locked=True))
        if item.hard_deleted_at or not item.blob_id:
            raise blobs.ContentMismatch("Item no longer available.")
        version = models.ItemVersion.objects.create(
            item=item, blob=blob, rank=source.rank, filename=filename, mimetype=mimetype
        )
        models.ItemVersion.objects.filter(pk=version.pk).update(created_at=source.modified_at)
        source.issue = ""
        source.delete_after = blob_sources.deadline()
        source.save(update_fields=["issue", "delete_after", "updated_at"])


def _import_history(item, versions_per_item, retry_changed):
    """Bound historical copies and report any gaps, including those from previous runs."""
    pending = blob_sources.available(retry_changed=retry_changed).filter(
        item_id=item.pk, delete_after__isnull=True
    )
    for source in pending.order_by("issue", "-rank")[:versions_per_item]:
        _import_version(item, source)

    remaining = models.BlobSource.objects.filter(item_id=item.pk, delete_after__isnull=True)
    counts = remaining.values("issue").annotate(total=Count("pk")).order_by("issue")
    return ", ".join(f"{row['total']} {row['issue'] or 'pending'}" for row in counts)


def _attempt(item_id, versions_per_item, retry_changed):
    """Try a single file, leaving incomplete history in the inventory for the next run."""
    attempt, _ = models.BlobMigration.objects.update_or_create(
        item_id=item_id, defaults={"status": Status.RUNNING, "detail": ""}
    )
    try:
        # An explicit retry should still show gaps that require manual intervention.
        item = candidates(include_gaps=True).get(pk=item_id)
        if not item.blob_id:
            move_item_to_blob(item)
        attempt.detail = _import_history(item, versions_per_item, retry_changed)
        attempt.status = Status.PARTIAL if attempt.detail else Status.MOVED
    except (blobs.ContentMismatch, models.Item.DoesNotExist) as error:
        attempt.status = Status.DEFERRED
        attempt.detail = (
            str(error)
            if isinstance(error, blobs.ContentMismatch) and str(error)
            else "Busy, changed or ineligible."
        )
    except (
        BotoCoreError,
        ClientError,
        ValidationError,
        OSError,
        IntegrityError,
        models.Blob.DoesNotExist,
    ) as error:
        logger.warning("Cannot migrate item %s: %r", item_id, error)
        attempt.status = Status.FAILED
        attempt.detail = (
            error.response["Error"]["Code"]
            if isinstance(error, ClientError)
            else type(error).__name__
        )
    attempt.save()
    return attempt


def _batch_ids(limit):
    """Select new files by primary key, then retry the oldest attempts first."""
    items = candidates()
    attempts = models.BlobMigration.objects.all()
    new = items.filter(~Exists(attempts.filter(item_id=OuterRef("pk")))).order_by("pk")
    ids = list(new.values_list("pk", flat=True)[:limit])
    if len(ids) < limit:
        retries = attempts.filter(item_id__in=items.values("pk")).order_by("updated_at", "item_id")
        ids.extend(retries.values_list("item_id", flat=True)[: limit - len(ids)])
    return ids


def run(item_ids, limit, *, versions_per_item=VERSIONS_PER_ITEM, retry_changed=False):
    """Bound attempted files and rotate failures behind untried files."""
    if not enabled(item_ids is not None):
        raise PermissionError("Migration is disabled.")
    with _batch_lock():
        if item_ids is None:
            item_ids = _batch_ids(limit)
        return [
            _attempt(item_id, versions_per_item, retry_changed)
            for item_id in list(dict.fromkeys(item_ids))[:limit]
        ]
