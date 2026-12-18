"""Move files stored under item keys."""

from django.core.files.storage import default_storage
from django.db import transaction

from core import models
from core.services import item_analyses


def rename(item, old_key):
    """Copy the object of a locked file before retiring the old name after commit."""
    client = default_storage.connection.meta.client
    source = {"Bucket": default_storage.bucket_name, "Key": old_key}
    head = client.head_object(**source)
    client.copy_object(
        Bucket=default_storage.bucket_name,
        CopySource=source,
        CopySourceIfMatch=head["ETag"],
        Key=item.file_key,
        MetadataDirective="COPY",
    )

    @transaction.atomic
    def retire_key():
        """Protect a key taken back by another rename or captured by a migration."""
        current = models.Item.objects.select_for_update().filter(pk=item.pk).first()
        if current and not current.blob_id and current.file_key != old_key:
            # Leave a delete marker on versioned storage so the history stays available.
            client.delete_object(**source)

    transaction.on_commit(retire_key, robust=True)
    item_analyses.renamed(item)
