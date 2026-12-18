"""Test the build item export task."""

import io
import uuid
import zipfile
from unittest import mock

from django.core.files.storage import default_storage

import pytest

from core import factories, models
from core.services.item_exports import export_storage_key
from core.tasks.item_exports import build_item_export

pytestmark = pytest.mark.django_db


def test_build_item_export_marks_export_ready():
    """A pending export is built in storage and marked ready."""
    folder = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    factories.ItemFactory(
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"hello",
        upload_bytes__filename="hello.txt",
    )
    export = factories.ItemExportFactory(item=folder)

    build_item_export(str(export.id))

    export.refresh_from_db()
    assert export.state == models.ItemExportStateChoices.READY
    assert export.error is None
    assert export.file_key == export_storage_key(folder.id, export.id)
    try:
        with default_storage.open(export.file_key, "rb") as fh:
            payload = fh.read()
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            assert archive.namelist() == ["hello.txt"]
            assert archive.read("hello.txt") == b"hello"
    finally:
        default_storage.delete(export.file_key)


def test_build_item_export_skips_non_pending_export():
    """An export that is no longer pending is left untouched."""
    export = factories.ItemExportFactory(
        state=models.ItemExportStateChoices.READY,
        file_key="export/some-item/some-export.zip",
    )

    build_item_export(str(export.id))

    export.refresh_from_db()
    assert export.state == models.ItemExportStateChoices.READY
    assert export.file_key == "export/some-item/some-export.zip"


def test_build_item_export_missing_export():
    """An unknown export id is logged and ignored."""
    build_item_export(str(uuid.uuid4()))


def test_build_item_export_marks_export_failed():
    """A build failure is recorded on the export instead of raising."""
    folder = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    export = factories.ItemExportFactory(item=folder)

    with mock.patch(
        "core.tasks.item_exports.build_export_archive",
        side_effect=OSError("boom"),
    ):
        build_item_export(str(export.id))

    export.refresh_from_db()
    assert export.state == models.ItemExportStateChoices.FAILED
    assert export.error == "boom"
    assert export.file_key is None
