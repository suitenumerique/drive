"""Keep a durable inventory of the objects that Drive moves to blobs."""

import logging
from datetime import timedelta

from django.conf import settings
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone

from botocore.exceptions import BotoCoreError, ClientError

from core import models
from core.services import blobs

logger = logging.getLogger(__name__)


def deadline():
    """Give each imported object its own grace period."""
    return timezone.now() + timedelta(hours=settings.BLOB_MIGRATION_GRACE_HOURS)


def source_for(item, key, head):
    """Record the precise object read at attachment."""
    return models.BlobSource(
        item_id=item.pk,
        key=key,
        etag=head["ETag"],
        version_id=head.get("VersionId", ""),
        modified_at=head["LastModified"],
        rank=0,
    )


def discard_upload(item, key, head):
    """Retry the immediate cleanup of a temporary upload if the worker stops."""
    source = source_for(item, key, head)
    source.delete_after = timezone.now()
    source.save()
    transaction.on_commit(lambda: cleanup(source.pk), robust=True)


def inventory(item, head):
    """List historical objects in reverse time order, keeping S3 order for ties on a key."""
    current = source_for(item, item.file_key, head)
    client = default_storage.connection.meta.client
    prefix = f"{item.key_base}/"
    pages = client.get_paginator("list_object_versions").paginate(
        Bucket=default_storage.bucket_name, Prefix=prefix
    )
    history = []
    found = False
    for page in pages:
        # Delete markers have no content. Only direct children are former filenames.
        for entry in page.get("Versions", []):
            key = entry["Key"]
            filename = key.removeprefix(prefix)
            if not filename or "/" in filename or len(filename) > 255:
                continue
            if key == current.key and entry["VersionId"] == (current.version_id or "null"):
                found = entry["IsLatest"] and entry["ETag"] == current.etag
                current.modified_at = entry["LastModified"]
                continue
            history.append(
                models.BlobSource(
                    item_id=item.pk,
                    key=key,
                    version_id=entry["VersionId"],
                    etag=entry["ETag"],
                    modified_at=entry["LastModified"],
                )
            )
    if not found:
        raise blobs.ContentMismatch("The current object changed during the inventory.")
    history.sort(key=lambda source: (source.modified_at, source.key), reverse=True)
    for rank, source in enumerate(history, start=1):
        source.rank = -rank
    return [current, *history]


def location(source):
    """Address exactly one version when versioning is enabled."""
    params = {"Bucket": default_storage.bucket_name, "Key": source.key}
    if source.version_id:
        params["VersionId"] = source.version_id
    return params


def matches(source, head):
    """Reject replacement objects, including a new version with the same ETag."""
    # The inventory can include milliseconds. HEAD returns whole seconds.
    return (
        head["ETag"] == source.etag
        and head["LastModified"] == source.modified_at.replace(microsecond=0)
        and (head.get("VersionId") or "null") == (source.version_id or "null")
    )


def available(*, retry_changed=False):
    """Select sources for automatic work or an explicit identity check."""
    issues = ["", models.BlobSource.Issue.CHANGED] if retry_changed else [""]
    return models.BlobSource.objects.filter(issue__in=issues)


def _missing(error):
    """Check for a missing object or revision."""
    return error.response["Error"]["Code"] in ("404", "NoSuchKey", "NoSuchVersion")


@transaction.atomic
def _flag(source, issue):
    """Record an unavailable source until an operator checks the inventory."""
    if source.delete_after is None:
        # Purge locks the item before it hands pending sources to cleanup.
        if not models.Item.objects.select_for_update().filter(pk=source.item_id).exists():
            return
        if not models.BlobSource.objects.filter(pk=source.pk, delete_after__isnull=True).exists():
            return
    logger.warning("Source %s of item %s: %s", source.pk, source.item_id, issue)
    source.issue = issue
    source.save(update_fields=["issue", "updated_at"])


def check_source(source):
    """Verify a source before import or deletion and record any discrepancy."""
    try:
        head = default_storage.connection.meta.client.head_object(**location(source))
    except ClientError as error:
        if not _missing(error):
            raise
        _flag(source, models.BlobSource.Issue.MISSING)
        return None
    if not matches(source, head):
        _flag(source, models.BlobSource.Issue.CHANGED)
        return None
    return head


@transaction.atomic
def cleanup(source_id, *, retry_changed=False):
    """Delete the recorded revision or conditionally remove a mutable object."""
    source = (
        available(retry_changed=retry_changed)
        .select_for_update(skip_locked=True)
        .filter(pk=source_id, delete_after__lte=timezone.now())
        .first()
    )
    if source is None:
        return "skipped"
    return _delete_source(source)


def _delete_source(source):
    """Report the storage response while the inventory row is locked."""
    params = location(source)
    if settings.BLOB_SOURCE_CONDITIONAL_DELETE and source.version_id in ("", "null"):
        params["IfMatch"] = source.etag
    try:
        head = check_source(source)
        if head is None:
            if source.issue == models.BlobSource.Issue.MISSING:
                source.delete()
                return "absent"
            return "changed"
        # Versioning can start during the grace period. A plain DELETE would hide the object.
        if not source.version_id and head.get("VersionId") == "null":
            params["VersionId"] = "null"
        # A transient failure after a successful check can be retried automatically.
        source.issue = ""
        default_storage.connection.meta.client.delete_object(**params)
    except (BotoCoreError, ClientError, OSError) as error:
        if isinstance(error, ClientError):
            code = error.response["Error"]["Code"]
            if _missing(error):
                source.delete()
                return "absent"
            if code in ("412", "PreconditionFailed"):
                _flag(source, models.BlobSource.Issue.CHANGED)
                return "changed"
        else:
            code = type(error).__name__
        logger.warning("Failed to delete source %s: %r", source.pk, error)
        source.save(update_fields=["issue", "updated_at"])
        return f"failed ({code})"
    source.delete()
    return "deleted"
