"""Tests for the blobs service."""

import hashlib
import secrets
from datetime import timedelta
from io import BytesIO
from unittest import mock

from django.core.files.storage import default_storage
from django.utils import timezone

import pytest

from core import factories, models
from core.services import blobs

pytestmark = pytest.mark.django_db


def _content():
    """Return a content that no other test uses: the workers share the storage."""
    return secrets.token_bytes(32)


def _read(blob):
    """Return the content of the object of a blob."""
    with default_storage.open(blob.file_key, "rb") as file:
        return file.read()


def test_services_blobs_stored_blob_creates_the_row_and_the_object():
    """A new content should get a blob and an object under its hash."""
    content = _content()

    with blobs.stored_blob(content) as blob:
        assert blob.hash == hashlib.sha256(content).hexdigest()
        assert blob.size == len(content)
        assert blob.unreferenced_at is None
        assert _read(blob) == content


def test_services_blobs_stored_blob_reuses_an_existing_blob():
    """A content already stored should keep its blob, and its object should not be written."""
    content = _content()
    existing = factories.BlobFactory(hash=hashlib.sha256(content).hexdigest(), size=len(content))
    default_storage.save(existing.file_key, BytesIO(content))

    with mock.patch.object(default_storage, "save") as mock_save:
        with blobs.stored_blob(content) as blob:
            assert blob.pk == existing.pk

    mock_save.assert_not_called()
    assert models.Blob.objects.filter(hash=existing.hash).count() == 1


def test_services_blobs_stored_blob_unmarks_the_blob():
    """A marked blob that a content takes again should be unmarked."""
    content = _content()
    existing = factories.BlobFactory(
        hash=hashlib.sha256(content).hexdigest(),
        size=len(content),
        unreferenced_at=timezone.now() - timedelta(days=30),
    )
    default_storage.save(existing.file_key, BytesIO(content))

    with blobs.stored_blob(content) as blob:
        assert blob.unreferenced_at is None

    existing.refresh_from_db()
    assert existing.unreferenced_at is None


def test_services_blobs_stored_blob_writes_a_missing_object():
    """A blob without its object should get the object again."""
    content = _content()
    existing = factories.BlobFactory(hash=hashlib.sha256(content).hexdigest(), size=len(content))
    assert not default_storage.exists(existing.file_key)

    with blobs.stored_blob(content) as blob:
        assert blob.pk == existing.pk

    assert _read(existing) == content


def test_services_blobs_stored_blob_keeps_the_row_when_the_object_write_fails():
    """A failed write should leave the blob: the garbage collector finds it."""
    content = _content()

    with (
        mock.patch.object(default_storage, "save", side_effect=RuntimeError("storage down")),
        pytest.raises(RuntimeError),
    ):
        with blobs.stored_blob(content):
            pass

    assert models.Blob.objects.filter(hash=hashlib.sha256(content).hexdigest()).exists()


def test_services_blobs_write_item_content():
    """A new content should move the item to a new blob and keep the two contents as versions."""
    initial = _content()
    with blobs.stored_blob(initial) as initial_blob:
        item = factories.ItemFactory(
            type=models.ItemTypeChoices.FILE,
            filename="file.txt",
            mimetype="text/plain",
            blob=initial_blob,
            size=len(initial),
        )
    author = factories.UserFactory()
    content = _content() + b"more"

    blobs.write_item_content(item, content, author)

    assert item.blob.hash == hashlib.sha256(content).hexdigest()
    assert item.size == len(content)
    item.refresh_from_db()
    assert item.blob.hash == hashlib.sha256(content).hexdigest()
    assert item.size == len(content)
    assert _read(item.blob) == content
    # The first content stays in the storage.
    assert _read(initial_blob) == initial

    initial_version, version = item.versions.order_by("created_at")
    assert initial_version.blob == initial_blob
    assert initial_version.author == item.creator
    assert initial_version.filename == "file.txt"
    assert initial_version.mimetype == "text/plain"
    assert version.blob == item.blob
    assert version.author == author
    assert version.filename == "file.txt"
    assert version.mimetype == "text/plain"


def test_services_blobs_write_item_content_with_versions():
    """A new content of an item that has versions should add one version only."""
    with blobs.stored_blob(_content()) as blob:
        item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, blob=blob)
    blobs.write_item_content(item, _content())
    assert item.versions.count() == 2

    blobs.write_item_content(item, _content())

    assert item.versions.count() == 3
    assert item.versions.order_by("created_at").last().blob == item.blob


def test_services_blobs_write_item_content_same_content():
    """The content that the item has already should change nothing."""
    content = _content()
    with blobs.stored_blob(content) as blob:
        item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, blob=blob)
    updated_at = item.updated_at

    blobs.write_item_content(item, content)

    item.refresh_from_db()
    assert item.blob == blob
    assert item.updated_at == updated_at
    assert not item.versions.exists()
