"""Tests for scans of files stored under item keys."""

from datetime import timedelta
from unittest import mock

from django.contrib import admin
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.test import RequestFactory
from django.utils import timezone

import pytest
from lasuite.malware_detection.backends.dummy import DummyBackend
from lasuite.malware_detection.backends.icap import ICAPBackend
from lasuite.malware_detection.enums import ReportStatus
from lasuite.malware_detection.models import MalwareDetection, MalwareDetectionStatus

from core import factories, models
from core.admin import ItemAdmin
from core.malware_detection import malware_detection_callback
from core.services import item_analyses
from wopi.viewsets import WopiViewSet

pytestmark = pytest.mark.django_db


@pytest.fixture(name="scanner")
def fixture_scanner(monkeypatch):
    """Use the library queue without contacting a scanner."""
    backend = ICAPBackend(
        server_address="localhost",
        callback_path="core.malware_detection.malware_detection_callback",
    )
    monkeypatch.setattr(item_analyses, "malware_detection", backend)
    with mock.patch.object(backend.get_analysis_task(), "delay") as send:
        yield backend, send


@pytest.fixture(name="item")
def fixture_item():
    """Give each test a ready file under its own key."""
    return factories.ItemFactory(type="file", filename="report.txt", update_upload_state="ready")


def _save(item, content):
    """Write under the item lock, as WOPI does."""
    WopiViewSet._save_under_item_key(item, ContentFile(content))  # pylint: disable=protected-access


def _admin_scan(item):
    """Request a scan from the item admin."""
    with mock.patch.object(ItemAdmin, "message_user") as message:
        ItemAdmin(models.Item, admin.site).trigger_file_analysis(
            RequestFactory().post("/"), models.Item.objects.filter(pk=item.pk)
        )
    return str(message.call_args.args[1])


@pytest.mark.parametrize("first_result", ["safe", "unsafe"])
def test_item_scan_latest_write(item, scanner, first_result, django_capture_on_commit_callbacks):
    """The latest write should get its own verdict after the first scan finishes."""
    backend, send = scanner
    with django_capture_on_commit_callbacks(execute=True):
        _save(item, b"A")
    first = send.call_args.kwargs
    for content in (b"B", b"C"):
        with django_capture_on_commit_callbacks(execute=True):
            _save(item, content)
    latest = models.ItemAnalysis.objects.get(item=item)
    assert send.call_count == 1
    assert first["analysis_id"] != str(latest.pk)

    with django_capture_on_commit_callbacks(execute=True):
        if first_result == "safe":
            backend.succeed_analysis(item.file_key, **first)
        else:
            backend.failed_analysis(
                item.file_key, None, 4001, "unsafe", ReportStatus.UNSAFE, **first
            )
        assert send.call_count == 1
    item.refresh_from_db()
    assert item.upload_state == models.ItemUploadStateChoices.READY
    assert send.call_count == 2
    assert send.call_args.kwargs["analysis_id"] == str(latest.pk)
    assert item.analysis.attempts == 1

    with django_capture_on_commit_callbacks(execute=True):
        malware_detection_callback(item.file_key, ReportStatus.SAFE, {}, **first)
    assert send.call_count == 2
    backend.failed_analysis(
        item.file_key, None, 4001, "unsafe", ReportStatus.UNSAFE, **send.call_args.kwargs
    )
    item.refresh_from_db()
    assert item.upload_state == models.ItemUploadStateChoices.SUSPICIOUS
    assert not models.ItemAnalysis.objects.filter(item=item).exists()


def test_item_scan_admin_keeps_active_scan(item, scanner, django_capture_on_commit_callbacks):
    """An admin request for unchanged bytes should preserve the active scan identifier."""
    backend, send = scanner
    default_storage.save(item.file_key, ContentFile(b"upload"))
    models.Item.objects.filter(pk=item.pk).update(
        upload_state=models.ItemUploadStateChoices.ANALYZING
    )
    with django_capture_on_commit_callbacks(execute=True):
        assert _admin_scan(item) == "New scan requests: 1. Scans already active: 0."
    first = send.call_args.kwargs
    with django_capture_on_commit_callbacks(execute=True):
        assert _admin_scan(item) == "New scan requests: 0. Scans already active: 1."
    assert str(models.ItemAnalysis.objects.get(item=item).pk) == first["analysis_id"]
    assert send.call_count == 1
    backend.succeed_analysis(item.file_key, **first)
    item.refresh_from_db()
    assert item.upload_state == models.ItemUploadStateChoices.READY


def test_item_scan_admin_during_legacy_scan(item, scanner, django_capture_on_commit_callbacks):
    """A scan from an older worker should release the key for the admin request."""
    backend, send = scanner
    default_storage.save(item.file_key, ContentFile(b"upload"))
    backend.analyse_file(item.file_key, item_id=item.pk)
    with django_capture_on_commit_callbacks(execute=True):
        _admin_scan(item)
    assert send.call_count == 1
    with django_capture_on_commit_callbacks(execute=True):
        backend.succeed_analysis(item.file_key, item_id=item.pk)
    assert send.call_count == 2
    assert send.call_args.kwargs["analysis_id"] == str(item.analysis.pk)


def test_item_scan_missing_arguments(item, scanner, django_capture_on_commit_callbacks):
    """Retry should recover the latest write after the library loses its callback arguments."""
    backend, send = scanner
    for content in (b"A", b"B"):
        with django_capture_on_commit_callbacks(execute=True):
            _save(item, content)
    backend.failed_analysis(item.file_key, None, 9200, "Max retries scanning exceeded")
    assert send.call_count == 1
    assert MalwareDetection.objects.get(path=item.file_key).status == MalwareDetectionStatus.FAILED
    models.ItemAnalysis.objects.filter(item=item).update(
        updated_at=timezone.now() - timedelta(hours=2)
    )
    with django_capture_on_commit_callbacks(execute=True):
        call_command("retry_blob_analyses")
    assert send.call_count == 2
    item.refresh_from_db()
    assert item.analysis.attempts == 2
    backend.succeed_analysis(item.file_key, **send.call_args.kwargs)
    assert not models.ItemAnalysis.objects.filter(item=item).exists()


def test_item_scan_direct_mode(item, scanner, django_capture_on_commit_callbacks):
    """Direct mode should already have dispatched each write once."""
    backend, send = scanner
    backend.max_processing_files = 0
    for content in (b"A", b"B"):
        with django_capture_on_commit_callbacks(execute=True):
            _save(item, content)
    assert send.call_count == 2
    with django_capture_on_commit_callbacks(execute=True):
        backend.succeed_analysis(item.file_key, **send.call_args_list[0].kwargs)
    assert send.call_count == 2
    assert str(item.analysis.pk) == send.call_args.kwargs["analysis_id"]


def test_item_scan_request_during_publication(item, scanner, django_capture_on_commit_callbacks):
    """The last request should survive a preceding task still checking storage."""
    backend, send = scanner
    exists = default_storage.exists

    def request_before_detection(key):
        """Start the second request while the first has no detection row yet."""
        with django_capture_on_commit_callbacks() as waiting:
            _admin_scan(item)
        pending.extend(waiting)
        return exists(key)

    with django_capture_on_commit_callbacks() as initial:
        _save(item, b"A")
    pending = []
    with mock.patch.object(default_storage, "exists", side_effect=request_before_detection):
        for callback in initial:
            callback()
    for callback in pending:
        callback()

    latest = str(models.ItemAnalysis.objects.get(item=item).pk)
    assert send.call_count == 1
    assert send.call_args.kwargs["analysis_id"] != latest
    with django_capture_on_commit_callbacks(execute=True):
        backend.succeed_analysis(item.file_key, **send.call_args.kwargs)
    assert send.call_count == 2
    assert send.call_args.kwargs["analysis_id"] == latest


def test_item_scan_admin_verdict_before_publication(
    item, scanner, django_capture_on_commit_callbacks
):
    """An admin verdict should cancel a replacement scan awaiting publication."""
    backend, send = scanner
    for content in (b"A", b"B"):
        with django_capture_on_commit_callbacks(execute=True):
            _save(item, content)
    with django_capture_on_commit_callbacks() as pending:
        backend.succeed_analysis(item.file_key, **send.call_args.kwargs)
    assert pending
    with mock.patch.object(ItemAdmin, "message_user"):
        ItemAdmin(models.Item, admin.site).mark_items_ready(
            RequestFactory().post("/"), models.Item.objects.filter(pk=item.pk)
        )
    for callback in pending:
        callback()
    assert send.call_count == 1
    assert not models.ItemAnalysis.objects.filter(item=item).exists()


def test_item_scan_pending(item, scanner, django_capture_on_commit_callbacks):
    """A pending detection should release its key for the new write once processed."""
    backend, send = scanner
    backend.max_processing_files = 1
    other = MalwareDetection.objects.create(path="busy", status=MalwareDetectionStatus.PROCESSING)
    for content in (b"A", b"B"):
        with django_capture_on_commit_callbacks(execute=True):
            _save(item, content)
    assert MalwareDetection.objects.get(path=item.file_key).status == MalwareDetectionStatus.PENDING
    send.assert_not_called()
    other.delete()
    backend.launch_next_analyses()
    assert send.call_count == 1
    with django_capture_on_commit_callbacks(execute=True):
        backend.succeed_analysis(item.file_key, **send.call_args.kwargs)
    assert send.call_count == 2
    assert send.call_args.kwargs["analysis_id"] == str(item.analysis.pk)


def test_item_scan_delayed_dummy(item, monkeypatch, django_capture_on_commit_callbacks):
    """Delayed dummy callbacks should not schedule a duplicate scan of the latest write."""
    backend = DummyBackend(callback_path="core.malware_detection.malware_detection_callback")
    monkeypatch.setattr(item_analyses, "malware_detection", backend)
    with mock.patch.object(backend, "analyse_file") as send:
        for content in (b"A", b"B"):
            with django_capture_on_commit_callbacks(execute=True):
                _save(item, content)
        with django_capture_on_commit_callbacks(execute=True):
            malware_detection_callback(
                item.file_key, ReportStatus.SAFE, {}, **send.call_args_list[0].kwargs
            )
        assert send.call_count == 2
