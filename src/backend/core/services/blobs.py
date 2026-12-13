"""Store contents as blobs and attach them to items."""

import hashlib
from contextlib import contextmanager

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction

from lasuite.malware_detection import malware_detection

from core import models


@contextmanager
def stored_blob(content):
    """Give the blob of a content, locked until the end of the block."""
    # The row comes first: if a later step fails, the garbage collector finds the blob.
    blob, _ = models.Blob.objects.update_or_create(
        hash=hashlib.sha256(content).hexdigest(),
        defaults={"unreferenced_at": None},
        create_defaults={"size": len(content)},
    )

    with transaction.atomic():
        # The garbage collector takes the same lock before it deletes a blob.
        # With a grace period of 0, it can delete the row before this lock: the caller fails.
        blob = models.Blob.objects.select_for_update().get(pk=blob.pk)
        if not default_storage.exists(blob.file_key):
            default_storage.save(blob.file_key, ContentFile(content))
        yield blob


def analyse(blob):
    """Start the analysis of a locked blob that has no result."""
    if blob.upload_state is not None:
        return

    blob.upload_state = models.ItemUploadStateChoices.ANALYZING
    blob.save(update_fields=["upload_state"])
    transaction.on_commit(lambda: malware_detection.analyse_file(blob.file_key))


def write_item_content(item, content, author=None):
    """Attach an item to the blob of a new content and keep its versions."""
    with stored_blob(content) as blob:
        item.refresh_from_db(from_queryset=models.Item.objects.select_for_update())
        if item.blob_id == blob.pk:
            return

        if not item.versions.exists():
            # The content that the item had before its first write.
            models.ItemVersion.objects.create(
                item=item,
                blob_id=item.blob_id,
                filename=item.filename,
                mimetype=item.mimetype,
                author=item.creator,
            )
        models.ItemVersion.objects.create(
            item=item,
            blob=blob,
            filename=item.filename,
            mimetype=item.mimetype,
            author=author,
        )

        item.blob = blob
        item.size = len(content)
        item.save(update_fields=["blob", "size", "updated_at"])
        analyse(blob)
