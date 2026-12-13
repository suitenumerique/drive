"""Tests for the locks of the blob service, with two database connections."""

import secrets
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from django.db import connection, transaction

import pytest
from lasuite.malware_detection.enums import ReportStatus

from core import factories, models
from core.malware_detection import malware_detection_callback
from core.services import blobs

# Each thread has its connection: the data must be committed for the other one to read it.
pytestmark = pytest.mark.django_db(transaction=True)


def _run(executor, function):
    """Start a function in a thread that has its own database connection."""

    def target():
        try:
            function()
        finally:
            connection.close()

    return executor.submit(target)


def _wait_for_a_blocked_connection():
    """Wait until a connection waits for a lock that another connection holds."""
    for _ in range(200):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )
            if cursor.fetchone()[0]:
                return
        time.sleep(0.05)
    raise AssertionError("No connection waits for a lock.")


def _blob_with_files(state, count):
    """Create a blob that expects an analysis and ready files attached to it."""
    blob = factories.BlobFactory(upload_state=state, analysis_id=uuid.uuid4())
    files = [
        factories.ItemFactory(
            type=models.ItemTypeChoices.FILE,
            blob=blob,
            update_upload_state=models.ItemUploadStateChoices.READY,
        )
        for _ in range(count)
    ]
    return blob, files


def test_services_blobs_locks_result_during_the_move_of_a_file_to_another_content():
    """The result of a content should not go to a file that another request moves to another
    content at the same time."""
    blob, (moved, other) = _blob_with_files(models.ItemUploadStateChoices.READY, 2)
    content = secrets.token_bytes(32)
    is_moved, can_commit = threading.Event(), threading.Event()

    def move():
        """Save a new content, as an editor does, and wait before the commit."""
        with transaction.atomic():
            blobs.write_item_content(models.Item.objects.get(pk=moved.pk), content)
            is_moved.set()
            can_commit.wait(timeout=10)

    def give_result():
        malware_detection_callback(
            blob.file_key,
            ReportStatus.UNSAFE,
            {"error": "virus"},
            analysis_id=str(blob.analysis_id),
        )

    with (
        mock.patch.object(blobs.malware_detection, "analyse_file"),
        ThreadPoolExecutor(max_workers=2) as executor,
    ):
        move_future = _run(executor, move)
        assert is_moved.wait(timeout=10)
        result_future = _run(executor, give_result)
        # The result waits for the row of the file that moves.
        _wait_for_a_blocked_connection()
        can_commit.set()
        assert move_future.exception(timeout=10) is None
        assert result_future.exception(timeout=10) is None

    moved.refresh_from_db()
    other.refresh_from_db()
    assert moved.blob != blob
    assert moved.upload_state == models.ItemUploadStateChoices.READY
    assert moved.malware_detection_info == {}
    assert other.upload_state == models.ItemUploadStateChoices.SUSPICIOUS
