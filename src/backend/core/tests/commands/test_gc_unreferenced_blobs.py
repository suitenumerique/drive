"""Tests for the gc_unreferenced_blobs management command."""

from datetime import timedelta
from io import BytesIO
from unittest import mock

from django.core.files.storage import default_storage
from django.core.management import call_command
from django.utils import timezone

import pytest
from celery.app.task import Task
from lasuite.malware_detection.models import MalwareDetection, MalwareDetectionStatus

from core import factories, models
from core.management.commands.gc_unreferenced_blobs import Command

pytestmark = pytest.mark.django_db


def test_gc_unreferenced_blobs_marks_blobs_without_reference():
    """A blob without a reference should be marked, and its object kept."""
    unreferenced = factories.BlobFactory()
    default_storage.save(unreferenced.file_key, BytesIO(b"data"))
    referenced = factories.BlobFactory()
    factories.ItemFactory(type=models.ItemTypeChoices.FILE, blob=referenced)

    call_command("gc_unreferenced_blobs")

    unreferenced.refresh_from_db()
    assert unreferenced.unreferenced_at is not None
    assert default_storage.exists(unreferenced.file_key)
    referenced.refresh_from_db()
    assert referenced.unreferenced_at is None


def test_gc_unreferenced_blobs_deletes_after_grace_period(settings):
    """A blob should be deleted with its object when the grace period is over."""
    settings.BLOB_GC_GRACE_HOURS = 24
    now = timezone.now()
    expired = factories.BlobFactory(unreferenced_at=now - timedelta(hours=25))
    default_storage.save(expired.file_key, BytesIO(b"data"))
    recent = factories.BlobFactory(unreferenced_at=now - timedelta(hours=23))
    default_storage.save(recent.file_key, BytesIO(b"data"))

    # The command must not need a worker: a cron job runs it in its own process.
    with mock.patch.object(Task, "apply_async", side_effect=AssertionError):
        call_command("gc_unreferenced_blobs")

    assert not models.Blob.objects.filter(id=expired.id).exists()
    assert not default_storage.exists(expired.file_key)
    assert models.Blob.objects.filter(id=recent.id).exists()
    assert default_storage.exists(recent.file_key)


def test_gc_unreferenced_blobs_deletes_the_malware_detections():
    """The malware detections of a deleted blob should go with it, and only them."""
    now = timezone.now()
    expired = factories.BlobFactory(unreferenced_at=now - timedelta(days=30))
    recent = factories.BlobFactory(unreferenced_at=now)
    for blob in (expired, recent):
        MalwareDetection.objects.create(path=blob.file_key, status=MalwareDetectionStatus.FAILED)

    call_command("gc_unreferenced_blobs")

    assert not MalwareDetection.objects.filter(path=expired.file_key).exists()
    assert MalwareDetection.objects.filter(path=recent.file_key).exists()


def test_gc_unreferenced_blobs_unmarks_blob_referenced_again():
    """A marked blob that an item uses again should be unmarked before the grace period ends."""
    blob = factories.BlobFactory(unreferenced_at=timezone.now() - timedelta(hours=1))
    factories.ItemFactory(type=models.ItemTypeChoices.FILE, blob=blob)

    call_command("gc_unreferenced_blobs")

    blob.refresh_from_db()
    assert blob.unreferenced_at is None


def test_gc_unreferenced_blobs_keeps_blob_of_a_version():
    """A blob that only a version references should not be marked."""
    blob = factories.BlobFactory()
    item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, blob=factories.BlobFactory())
    models.ItemVersion.add(item, blob, None)

    call_command("gc_unreferenced_blobs")

    blob.refresh_from_db()
    assert blob.unreferenced_at is None


def test_gc_unreferenced_blobs_unmarks_blob_of_a_version():
    """A marked blob that a version uses again should be unmarked."""
    blob = factories.BlobFactory(unreferenced_at=timezone.now() - timedelta(hours=1))
    item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, blob=factories.BlobFactory())
    models.ItemVersion.add(item, blob, None)

    call_command("gc_unreferenced_blobs")

    blob.refresh_from_db()
    assert blob.unreferenced_at is None


def test_gc_unreferenced_blobs_keeps_blob_referenced_during_the_run():
    """An expired blob that an item takes during the run should be kept and unmarked."""
    now = timezone.now()
    blob = factories.BlobFactory(unreferenced_at=now - timedelta(days=30))
    default_storage.save(blob.file_key, BytesIO(b"data"))
    factories.ItemFactory(type=models.ItemTypeChoices.FILE, blob=blob)

    # The item arrives after the command counted the references.
    deleted = Command()._delete(blob.id, now)  # pylint: disable=protected-access

    assert deleted is False
    blob.refresh_from_db()
    assert blob.unreferenced_at is None
    assert default_storage.exists(blob.file_key)
