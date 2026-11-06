"""Tests for the item_exports service."""

import uuid
import zipfile
from io import BytesIO
from unittest import mock

from django.core.files.storage import default_storage

import pytest

from core import factories, models
from core.services.item_exports import (
    IteratorReader,
    build_export_archive,
    export_descendants,
    export_storage_key,
    iter_storage_chunks,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(name="stored_blob")
def fixture_stored_blob():
    """Save a blob in object storage and yield its key, cleaning up after."""
    key = f"test/iter_storage_chunks-{uuid.uuid4()}.bin"
    payload = b"abcdefghij" * 10
    default_storage.save(key, BytesIO(payload))
    try:
        yield key, payload
    finally:
        default_storage.delete(key)


def test_services_item_exports_iter_storage_chunks_returns_full_content(stored_blob):
    """Concatenated chunks rebuild the original payload."""
    key, payload = stored_blob

    assert b"".join(iter_storage_chunks(key)) == payload


def test_services_item_exports_iter_storage_chunks_respects_chunk_size(stored_blob):
    """A small chunk_size yields several chunks bounded by that size."""
    key, payload = stored_blob

    chunks = list(iter_storage_chunks(key, chunk_size=8))

    assert len(chunks) > 1
    assert all(len(chunk) <= 8 for chunk in chunks)
    assert b"".join(chunks) == payload


def test_services_item_exports_iter_storage_chunks_streams_without_full_download(stored_blob):
    """Chunks come from a streamed S3 response, not a full in-memory download."""
    key, payload = stored_blob

    with mock.patch(
        "storages.backends.s3.S3File.file",
        new_callable=mock.PropertyMock,
        side_effect=AssertionError("default_storage buffered the whole file in memory"),
    ):
        assert b"".join(iter_storage_chunks(key)) == payload


def test_services_item_exports_iter_storage_chunks_missing_object():
    """A key missing from object storage yields no chunks instead of raising."""
    key = f"test/iter_storage_chunks-missing-{uuid.uuid4()}.bin"

    assert not list(iter_storage_chunks(key))


def test_services_item_exports_iter_storage_chunks_empty_file():
    """An empty stored file yields no chunks."""
    key = f"test/iter_storage_chunks-empty-{uuid.uuid4()}.bin"
    default_storage.save(key, BytesIO(b""))

    try:
        chunks = list(iter_storage_chunks(key))
        assert not chunks
    finally:
        default_storage.delete(key)


def test_services_item_exports_export_descendants_yields_file_key_and_relative_archive_path():
    """A single ready file is emitted as one (file_key, archive_path) tuple."""
    folder = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    file_item = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="hello.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    descendants = list(export_descendants(folder))

    assert descendants == [(file_item.file_key, "hello.txt")]


def test_services_item_exports_export_descendants_builds_hierarchical_archive_path():
    """Files nested in subfolders carry their folder path in archive_path."""
    root = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    sub = factories.ItemFactory(parent=root, type=models.ItemTypeChoices.FOLDER, title="sub")
    top_file = factories.ItemFactory(
        parent=root,
        type=models.ItemTypeChoices.FILE,
        filename="top.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    nested_file = factories.ItemFactory(
        parent=sub,
        type=models.ItemTypeChoices.FILE,
        filename="nested.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    by_archive_path = {
        archive_path: file_key for file_key, archive_path in export_descendants(root)
    }

    assert by_archive_path == {
        "top.txt": top_file.file_key,
        "sub/": None,
        "sub/nested.txt": nested_file.file_key,
    }


@pytest.mark.parametrize(
    "upload_state",
    [
        models.ItemUploadStateChoices.PENDING,
        models.ItemUploadStateChoices.DUPLICATING,
    ],
)
def test_services_item_exports_export_descendants_skips_non_ready_files(upload_state):
    """Only files in the READY upload state are yielded."""
    folder = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="busy.txt",
        upload_state=upload_state,
    )
    ready = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="ready.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    descendants = list(export_descendants(folder))

    assert [file_key for file_key, _ in descendants] == [ready.file_key]


def test_services_item_exports_export_descendants_skips_soft_deleted_descendants():
    """Descendants under a soft-deleted ancestor are excluded."""
    folder = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        filename="keep.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    deleted_sub = factories.ItemFactory(parent=folder, type=models.ItemTypeChoices.FOLDER)
    factories.ItemFactory(
        parent=deleted_sub,
        type=models.ItemTypeChoices.FILE,
        filename="drop.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    deleted_sub.soft_delete()

    descendants = list(export_descendants(folder))

    assert [archive_path for _, archive_path in descendants] == ["keep.txt"]


def test_services_item_exports_export_storage_key():
    """The archive key embeds the item and export ids."""
    item_id = uuid.uuid4()
    export_id = uuid.uuid4()

    assert export_storage_key(item_id, export_id) == f"export/{item_id!s}/{export_id!s}.zip"


def test_services_item_exports_iterator_reader_reads_across_chunks():
    """read() serves bytes spanning several chunks of the wrapped iterator."""
    reader = IteratorReader(iter([b"ab", b"cde", b"f"]))

    assert reader.read(3) == b"abc"
    assert reader.read(2) == b"de"
    assert reader.read() == b"f"
    assert reader.read(1) == b""


def test_services_item_exports_build_export_archive_uploads_zip():
    """The archive is uploaded under the export key and holds the folder content."""
    folder = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"hello",
        upload_bytes__filename="hello.txt",
    )
    export_id = uuid.uuid4()

    file_key = build_export_archive(folder, export_id)

    try:
        assert file_key == export_storage_key(folder.id, export_id)
        with default_storage.open(file_key, "rb") as fh:
            payload = fh.read()
        with zipfile.ZipFile(BytesIO(payload)) as archive:
            assert archive.namelist() == ["hello.txt"]
            assert archive.read("hello.txt") == b"hello"
    finally:
        default_storage.delete(file_key)


def test_services_item_exports_build_export_archive_missing_object():
    """A file missing from storage becomes an empty entry in the uploaded archive."""
    folder = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    orphan = factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"gone",
        upload_bytes__filename="gone.txt",
    )
    default_storage.delete(orphan.file_key)
    export_id = uuid.uuid4()

    file_key = build_export_archive(folder, export_id)

    try:
        with default_storage.open(file_key, "rb") as fh:
            payload = fh.read()
        with zipfile.ZipFile(BytesIO(payload)) as archive:
            assert archive.namelist() == ["gone.txt"]
            assert archive.read("gone.txt") == b""
    finally:
        default_storage.delete(file_key)
