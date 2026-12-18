"""Test the update_suspicious_item_file_hash task"""

from io import BytesIO
from unittest import mock

from django.core.files.storage import default_storage

import pytest

from core.factories import BlobFactory, ItemFactory
from core.models import Item, ItemTypeChoices, ItemUploadStateChoices
from core.tasks.item import update_suspicious_item_file_hash

pytestmark = pytest.mark.django_db


def test_update_suspicious_item_file_hash_item_does_not_exist(caplog):
    """Test the update_suspicious_item_file_hash task when the item does not exist"""
    with caplog.at_level("ERROR", logger="core.tasks.item"):
        update_suspicious_item_file_hash(1)
        assert "updating suspicious item file hash: Item 1 does not exist" in caplog.text


def test_update_suspicious_item_file_hash_item_not_suspicious(caplog):
    """Test the update_suspicious_item_file_hash task when the item is not suspicious"""
    item = ItemFactory(update_upload_state=ItemUploadStateChoices.READY)
    with caplog.at_level("ERROR", logger="core.tasks.item"):
        update_suspicious_item_file_hash(item.id)
        assert (
            f"updating suspicious item file hash: Item {item.id} is not suspicious" in caplog.text
        )


def test_update_suspicious_item_file_hash_item_suspicious():
    """Test the update_suspicious_item_file_hash task when the item is suspicious"""
    item = ItemFactory(
        update_upload_state=ItemUploadStateChoices.SUSPICIOUS,
        type=ItemTypeChoices.FILE,
        filename="test.txt",
    )
    default_storage.save(item.file_key, BytesIO(b"my prose"))

    assert "file_hash" not in item.malware_detection_info

    update_suspicious_item_file_hash(item.id)
    item.refresh_from_db()
    assert item.malware_detection_info["file_hash"] is not None


def test_update_suspicious_item_file_hash_item_with_blob():
    """The task should not change the diagnostic of a file on a blob: the blob gives it."""
    item = ItemFactory(
        update_upload_state=ItemUploadStateChoices.SUSPICIOUS,
        type=ItemTypeChoices.FILE,
        blob=BlobFactory(upload_state=ItemUploadStateChoices.SUSPICIOUS),
    )

    # The blob has no object: a read of the content would fail.
    update_suspicious_item_file_hash(item.id)

    item.refresh_from_db()
    assert item.malware_detection_info == {}


def test_update_suspicious_item_file_hash_during_migration():
    """A task already reading an item key must leave the new blob diagnostic intact."""
    item = ItemFactory(type="file", filename="old.txt", update_upload_state="suspicious")
    default_storage.save(item.file_key, BytesIO(b"old"))

    def migrate(*_args):
        Item.objects.filter(pk=item.pk).update(blob=BlobFactory(), malware_detection_info={})
        return mock.Mock(hexdigest=lambda: "old")

    with mock.patch("core.tasks.item.hashlib.file_digest", side_effect=migrate):
        update_suspicious_item_file_hash(item.pk)
    item.refresh_from_db()
    assert item.blob_id
    assert item.malware_detection_info == {}
