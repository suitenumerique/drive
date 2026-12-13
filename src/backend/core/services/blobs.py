"""Store contents as blobs and attach them to items."""

import base64
import hashlib
from contextlib import contextmanager

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction

from botocore.exceptions import ClientError
from lasuite.malware_detection import malware_detection

from core import models


class ContentMismatch(Exception):
    """An uploaded object does not have the content that its hash announces."""


@contextmanager
def _locked_blob(blob_hash, size):
    """Give the blob of a hash, locked until the end of the block."""
    # The row comes first: if a later step fails, the garbage collector finds the blob.
    blob, _ = models.Blob.objects.update_or_create(
        hash=blob_hash,
        defaults={"unreferenced_at": None},
        create_defaults={"size": size},
    )

    with transaction.atomic():
        # The garbage collector takes the same lock before it deletes a blob.
        # With a grace period of 0, it can delete the row before this lock: the caller fails.
        yield models.Blob.objects.select_for_update().get(pk=blob.pk)


@contextmanager
def stored_blob(content):
    """Give the blob of a content, locked until the end of the block."""
    with _locked_blob(hashlib.sha256(content).hexdigest(), len(content)) as blob:
        if not default_storage.exists(blob.file_key):
            default_storage.save(blob.file_key, ContentFile(content))
        yield blob


def _object_hash(s3_client, source, head):
    """Return the SHA-256 hash of an object, from the storage when it keeps one."""
    checksum = head.get("ChecksumSHA256", "")
    # The checksum of a multipart upload is not the hash of the content.
    if checksum and "-" not in checksum:
        return base64.b64decode(checksum).hex()

    body = s3_client.get_object(**source, IfMatch=head["ETag"])["Body"]
    return hashlib.file_digest(body, "sha256").hexdigest()


@contextmanager
def uploaded_blob(key, blob_hash, head):
    """Give the blob of an uploaded object, locked until the end of the block."""
    s3_client = default_storage.connection.meta.client
    source = {"Bucket": default_storage.bucket_name, "Key": key}
    try:
        if _object_hash(s3_client, source, head) != blob_hash:
            raise ContentMismatch()

        with _locked_blob(blob_hash, head["ContentLength"]) as blob:
            if not default_storage.exists(blob.file_key):
                s3_client.copy_object(
                    Bucket=default_storage.bucket_name,
                    Key=blob.file_key,
                    CopySource=source,
                    CopySourceIfMatch=head["ETag"],
                )
            yield blob
    except ClientError as error:
        # The object changed after the head that gave its hash and its ETag.
        if error.response["Error"]["Code"] != "PreconditionFailed":
            raise
        raise ContentMismatch() from error


def attach_trusted_content(item, content):
    """Attach a new item to the blob of a content that needs no analysis."""
    with stored_blob(content) as blob:
        if blob.upload_state is None:
            blob.upload_state = models.ItemUploadStateChoices.READY
            blob.save(update_fields=["upload_state"])
        item.blob = blob
        item.save(update_fields=["blob"])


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
