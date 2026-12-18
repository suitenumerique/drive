"""
Tasks related to items.
"""

import hashlib
import logging
from datetime import timedelta
from os.path import splitext

from django.conf import settings
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone

import boto3
import botocore
from lasuite.malware_detection.models import MalwareDetection

from core.api.utils import sanitize_filename
from core.models import BlobSource, Item, ItemTypeChoices, ItemUploadStateChoices
from core.services import blob_migration, blob_sources, item_storage

from drive.celery_app import app

logger = logging.getLogger(__name__)


@app.task(
    autoretry_for=(blob_migration.MigrationBusy,),
    max_retries=None,
    retry_backoff=30,
    retry_backoff_max=300,
    retry_jitter=False,
)
def migrate_selected_files(item_ids, retry_changed=False):
    """Run one confirmed batch, even when a previous batch still holds the lock."""
    blob_migration.run(item_ids, len(item_ids), retry_changed=retry_changed)


@app.task
def cleanup_selected_sources(source_ids):
    """Recheck only the confirmed sources, preserving the grace period."""
    for source_id in source_ids:
        blob_sources.cleanup(source_id, retry_changed=True)


@app.task
def process_item_purge(item_id):
    """
    Process the purge of an item that was either:
    - hard deleted
    - soft deleted for longer than the trashbin grace period

    This task can be retried without harm:
    - delete file from storage first, then item from database
    - delete children first, then parents
    """
    logger.info("Processing item purge for %s", item_id)

    try:
        root = Item.objects.get(id=item_id)
    except Item.DoesNotExist:
        logger.error("Item %s does not exist", item_id)
        return

    # Compute cutoff only if relevant
    now = timezone.now()

    is_hard_deleted = root.hard_deleted_at is not None
    is_soft_deleted_and_purgeable = root.deleted_at is not None and now >= (
        root.deleted_at + timedelta(days=settings.TRASHBIN_CUTOFF_DAYS + settings.PURGE_GRACE_DAYS)
    )

    if not (is_hard_deleted or is_soft_deleted_and_purgeable):
        if root.deleted_at is None:
            reason = "item is not deleted"
        else:
            reason = f"soft-deleted but not past purge cutoff: {root.deleted_at.isoformat()}"

        logger.info("Item %s is not eligible for purge: %s", item_id, reason)
        return

    # Get descendants, leaf first. Don't burst memory
    for item in Item.objects.filter(path__descendants=root.path).order_by("-path").iterator():
        _purge_item(item)


@transaction.atomic
def _purge_item(item):
    """Serialize removal of the source key with a migration or a rename."""
    try:
        item.refresh_from_db(from_queryset=Item.objects.select_for_update())
    except Item.DoesNotExist:
        # A concurrent purge already removed this descendant.
        return
    if item.type == ItemTypeChoices.FILE:
        if item.blob_id is None:
            try:
                default_storage.delete(item.file_key)
            except FileNotFoundError:
                pass
            MalwareDetection.objects.filter(path=item.file_key).delete()
        else:
            # A purged file can no longer resume its history import.
            pending = BlobSource.objects.filter(item_id=item.pk, delete_after__isnull=True)
            pending.filter(issue=BlobSource.Issue.MISSING).delete()
            # Changed sources still require an explicit identity check after the grace period.
            pending.update(delete_after=blob_sources.deadline())
    item.delete()


@app.task
@transaction.atomic
def rename_file(item_id, new_title):
    """Rename the file of an item. Update the filename and then rename the file on storage."""

    if not new_title:
        logger.error("New title is empty, skipping rename file")
        return

    try:
        item = Item.objects.select_for_update().get(id=item_id)
    except Item.DoesNotExist:
        logger.error("Item %s does not exist", item_id)
        return

    if item.type != ItemTypeChoices.FILE:
        logger.error("Item %s is not a file", item_id)
        return

    if item.upload_state != ItemUploadStateChoices.READY:
        logger.error("Item %s is not ready for renaming", item_id)
        return

    _, extension = splitext(item.filename)

    new_filename = sanitize_filename(f"{new_title}{extension}")
    from_file_key = item.file_key

    if item.filename == new_filename:
        logger.info(
            "Item %s filename has not changed, no need to move it on storage",
            item_id,
        )
        return

    item.filename = new_filename
    item.save(update_fields=["filename", "updated_at"])

    if item.blob_id is None:
        item_storage.rename(item, from_file_key)


@app.task
def update_suspicious_item_file_hash(item_id):
    """
    Update the file hash of a suspicious item.
    This is done in a separate task to avoid blocking the main thread.
    """
    try:
        item = Item.objects.get(id=item_id)
    except Item.DoesNotExist:
        logger.error("updating suspicious item file hash: Item %s does not exist", item_id)
        return
    if item.upload_state != ItemUploadStateChoices.SUSPICIOUS:
        logger.error("updating suspicious item file hash: Item %s is not suspicious", item_id)
        return
    if item.blob_id is not None:
        # The diagnostic of a blob has the hash already. A save here could put back a
        # diagnostic that a later verdict replaced.
        return
    with default_storage.open(item.file_key, "rb") as file:
        file_hash = hashlib.file_digest(file, "sha256").hexdigest()

    # The file can get another verdict or migrate during the read.
    Item.objects.filter(
        pk=item.pk,
        blob__isnull=True,
        upload_state=ItemUploadStateChoices.SUSPICIOUS,
        malware_detection_info=item.malware_detection_info,
    ).update(malware_detection_info={**item.malware_detection_info, "file_hash": file_hash})


@app.task(bind=True, max_retries=10)
def duplicate_file(self, item_to_duplicate_id, duplicated_item_id):
    """Copy a file on the storage."""
    try:
        item_to_duplicate = Item.objects.get(id=item_to_duplicate_id)
    except Item.DoesNotExist:
        logger.exception(
            "duplicating file: item_to_duplicate with id %s does not exist, aborting",
            item_to_duplicate_id,
        )
        return

    try:
        duplicated_item = Item.objects.get(id=duplicated_item_id)
    except Item.DoesNotExist:
        logger.exception(
            "duplicating file: duplicated_item with id %s does not exist, aborting",
            duplicated_item_id,
        )
        return

    if duplicated_item.upload_state != ItemUploadStateChoices.DUPLICATING:
        logger.error(
            "duplicating file: the duplidated file upload_state is not duplicating but %s, "
            "aborting",
            duplicated_item.upload_state,
        )
        return

    s3_client = default_storage.connection.meta.client

    try:
        s3_client.copy_object(
            Bucket=default_storage.bucket_name,
            CopySource={
                "Bucket": default_storage.bucket_name,
                "Key": item_to_duplicate.file_key,
            },
            Key=duplicated_item.file_key,
            MetadataDirective="COPY",
        )
    except (
        boto3.exceptions.Boto3Error,
        botocore.exceptions.BotoCoreError,
        botocore.exceptions.ClientError,
    ) as exc:
        if self.request.retries >= self.max_retries:
            # delete the duplicated item
            logger.error(
                "duplicating file: %d max retries exceeded, the duplicated item %s is deleted",
                self.max_retries,
                duplicated_item.id,
            )
            duplicated_item.soft_delete()
            duplicated_item.delete()

        logger.error(
            "duplicating file: error while copying file (retries %d on %d). Error: %s",
            self.request.retries,
            self.max_retries,
            exc,
        )

        self.retry(exc=exc)

    duplicated_item.upload_state = ItemUploadStateChoices.READY
    duplicated_item.save(update_fields=["upload_state", "updated_at"])
