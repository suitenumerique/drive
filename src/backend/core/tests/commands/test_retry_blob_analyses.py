"""Tests for the retry_blob_analyses management command."""

import secrets
import uuid
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.utils import timezone

import pytest
from lasuite.malware_detection.enums import ReportStatus
from lasuite.malware_detection.models import MalwareDetection, MalwareDetectionStatus
from rest_framework.test import APIClient

from core import factories, models
from core.malware_detection import malware_detection_callback
from core.services import blobs

pytestmark = pytest.mark.django_db


def _blob(state, attempts=1, minutes=90, expects_analysis=False, files=1):
    """Create a blob whose last analysis started some minutes ago, and its files."""
    blob = factories.BlobFactory(
        upload_state=state,
        analysis_id=uuid.uuid4() if expects_analysis else None,
        analysis_attempts=attempts,
        analysis_started_at=timezone.now() - timedelta(minutes=minutes),
    )
    for _ in range(files):
        factories.ItemFactory(
            type=models.ItemTypeChoices.FILE,
            blob=blob,
            update_upload_state=state or models.ItemUploadStateChoices.SUSPICIOUS,
        )
    return blob


@pytest.fixture(name="retry")
def retry_fixture(django_capture_on_commit_callbacks):
    """Run the command, return its output and the calls to the analysis."""

    def retry(*args, error=None):
        output = StringIO()
        with mock.patch.object(
            blobs.malware_detection, "analyse_file", side_effect=error
        ) as mock_analyse_file:
            with django_capture_on_commit_callbacks(execute=True):
                call_command("retry_blob_analyses", *args, stdout=output)
        return output.getvalue(), mock_analyse_file

    return retry


def test_retry_blob_analyses_submission_failure(retry):
    """A failed submission should count as an attempt and leave the blob eligible for retry."""
    blob = _blob(None)
    output, submit = retry(error=OSError("Broker unavailable"))

    blob.refresh_from_db()
    submit.assert_called_once_with(blob.file_key, analysis_id=str(blob.analysis_id))
    assert "Scan retry attempts: 1" in output
    assert blob.analysis_attempts == 2
    previous = blob.analysis_id

    _, submit = retry("--minutes=0")
    blob.refresh_from_db()
    assert blob.analysis_id != previous
    submit.assert_called_once_with(blob.file_key, analysis_id=str(blob.analysis_id))


def test_retry_blob_analyses_blob_without_a_result(retry):
    """A blob whose analysis gave no result should start a new analysis after the delay.
    A safe result then makes its file ready without another upload."""
    blob = _blob(None)
    (item,) = blob.items.all()

    output, mock_analyse_file = retry()

    blob.refresh_from_db()
    assert blob.upload_state == models.ItemUploadStateChoices.ANALYZING
    assert blob.analysis_attempts == 2
    mock_analyse_file.assert_called_once_with(blob.file_key, analysis_id=str(blob.analysis_id))
    assert "Scan retry attempts: 1" in output

    malware_detection_callback(
        blob.file_key, ReportStatus.SAFE, {}, analysis_id=str(blob.analysis_id)
    )

    item.refresh_from_db()
    assert item.upload_state == models.ItemUploadStateChoices.READY
    assert item.malware_detection_info == {}


@pytest.mark.parametrize("lost_result", [False, True])
def test_retry_blob_analyses_previous_version(retry, lost_result):
    """A previous version should become readable and restorable after a successful retry."""
    user = factories.UserFactory()
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        users=[(user, "editor")],
        filename="report.txt",
        mimetype="text/plain",
        update_upload_state=models.ItemUploadStateChoices.READY,
        blob=factories.BlobFactory(upload_state=models.ItemUploadStateChoices.READY),
    )
    models.ItemVersion.add(item, item.blob, item.creator)
    blobs.write_item_content(item, secrets.token_bytes(32), user)
    previous = item.versions.first()
    blob = previous.blob
    blobs.write_item_content(item, secrets.token_bytes(32), user)
    current = item.blob
    assert not blob.items.exists()
    if lost_result:
        MalwareDetection.objects.create(path=blob.file_key, status=MalwareDetectionStatus.FAILED)
    malware_detection_callback(
        blob.file_key,
        ReportStatus.UNKNOWN,
        {},
        analysis_id=None if lost_result else str(blob.analysis_id),
    )
    models.Blob.objects.filter(pk=blob.pk).update(
        analysis_started_at=timezone.now() - timedelta(minutes=90)
    )
    client = APIClient()
    client.force_login(user)
    versions = f"/api/v1.0/items/{item.pk}/versions/"
    restore = f"{versions}{previous.pk}/restore/"
    url = client.get(versions).json()["results"][1]["url"]
    media = "/api/v1.0/items/media-auth/"
    assert client.get(media, HTTP_X_ORIGINAL_URL=url).status_code == 403
    assert client.post(restore).status_code == 400

    _output, analyse_file = retry()

    first_id = blob.analysis_id
    blob.refresh_from_db()
    assert blob.analysis_id not in (None, first_id)
    analyse_file.assert_called_once_with(blob.file_key, analysis_id=str(blob.analysis_id))
    malware_detection_callback(
        blob.file_key, ReportStatus.SAFE, {}, analysis_id=str(blob.analysis_id)
    )
    assert client.get(media, HTTP_X_ORIGINAL_URL=url).status_code == 200
    item.refresh_from_db()
    assert item.blob == current
    assert client.post(restore).status_code == 200
    item.refresh_from_db()
    assert item.blob == blob


@pytest.mark.parametrize("attempts", [0, 5])
def test_retry_blob_analyses_previous_version_outside_limits(retry, attempts):
    """An unscanned version or one at the retry limit should not start an analysis."""
    blob = _blob(None, attempts=attempts, files=0)
    factories.ItemVersionFactory(blob=blob)

    _output, analyse_file = retry()

    analyse_file.assert_not_called()
    blob.refresh_from_db()
    assert blob.analysis_id is None
    assert blob.analysis_attempts == attempts


def test_retry_blob_analyses_lost_result(retry):
    """A blob whose analysis ended without a result for Drive should start a new analysis,
    with another identifier."""
    blob = _blob(models.ItemUploadStateChoices.ANALYZING, expects_analysis=True)
    former_analysis_id = blob.analysis_id
    # The library reports the end of its retries without the identifier of the analysis.
    MalwareDetection.objects.create(path=blob.file_key, status=MalwareDetectionStatus.FAILED)

    _output, mock_analyse_file = retry()

    blob.refresh_from_db()
    assert blob.upload_state == models.ItemUploadStateChoices.ANALYZING
    assert blob.analysis_id not in (None, former_analysis_id)
    assert blob.analysis_attempts == 2
    mock_analyse_file.assert_called_once_with(blob.file_key, analysis_id=str(blob.analysis_id))


def test_retry_blob_analyses_lost_result_last_attempt(retry):
    """A blob that used all its attempts should end its lost analysis.
    Its files that wait become suspicious, with a diagnostic that tells the cause."""
    blob = _blob(models.ItemUploadStateChoices.ANALYZING, attempts=5, expects_analysis=True)
    (item,) = blob.items.all()

    output, mock_analyse_file = retry()

    blob.refresh_from_db()
    item.refresh_from_db()
    assert blob.upload_state is None
    assert blob.analysis_id is None
    assert item.upload_state == models.ItemUploadStateChoices.SUSPICIOUS
    assert item.malware_detection_info == {
        "error": "The analysis gave no result.",
        "file_hash": blob.hash,
        "status": ReportStatus.UNKNOWN,
    }
    mock_analyse_file.assert_not_called()
    assert "Scan retry attempts: 0" in output


def test_retry_blob_analyses_too_large_after_a_result_without_a_verdict(retry):
    """A file blocked by an analysis without a result should take the too large state that
    the next analysis gives. A later file with the same content takes it too."""
    blob = factories.BlobFactory(
        upload_state=models.ItemUploadStateChoices.ANALYZING,
        analysis_id=uuid.uuid4(),
        analysis_attempts=1,
    )
    waiting, of_an_editor = (
        factories.ItemFactory(
            type=models.ItemTypeChoices.FILE, blob=blob, update_upload_state=state
        )
        for state in (
            models.ItemUploadStateChoices.ANALYZING,
            models.ItemUploadStateChoices.READY,
        )
    )
    malware_detection_callback(
        blob.file_key,
        ReportStatus.UNKNOWN,
        {"error": "Max retries exceeded"},
        analysis_id=str(blob.analysis_id),
    )
    waiting.refresh_from_db()
    assert waiting.upload_state == models.ItemUploadStateChoices.SUSPICIOUS
    models.Blob.objects.filter(pk=blob.pk).update(
        analysis_started_at=timezone.now() - timedelta(minutes=90)
    )

    retry()
    # Another file takes the same content during the new analysis.
    later = factories.ItemFactory(type=models.ItemTypeChoices.FILE)
    with blobs.locked(models.Blob.objects.filter(pk=blob.pk)) as locked_blob:
        blobs.attach(later, locked_blob)
    blob.refresh_from_db()
    malware_detection_callback(
        blob.file_key,
        ReportStatus.UNKNOWN,
        {"error": "too large", "error_code": 413},
        analysis_id=str(blob.analysis_id),
    )

    for item in (waiting, later):
        item.refresh_from_db()
        assert item.upload_state == models.ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE
        assert item.malware_detection_info == {}
    of_an_editor.refresh_from_db()
    assert of_an_editor.upload_state == models.ItemUploadStateChoices.READY


@pytest.mark.parametrize(
    "verdict",
    [models.ItemUploadStateChoices.READY, models.ItemUploadStateChoices.SUSPICIOUS],
)
def test_retry_blob_analyses_lost_result_blob_with_a_verdict(verdict, retry):
    """A new analysis of a blob that has a verdict should start again when its result did
    not come. The blob and its files keep the verdict."""
    blob = _blob(verdict, expects_analysis=True)
    (item,) = blob.items.all()
    former_analysis_id = blob.analysis_id
    # The library reports the end of its retries without the identifier of the analysis.
    MalwareDetection.objects.create(path=blob.file_key, status=MalwareDetectionStatus.FAILED)

    _output, mock_analyse_file = retry()

    blob.refresh_from_db()
    item.refresh_from_db()
    assert blob.upload_state == verdict
    assert item.upload_state == verdict
    assert blob.analysis_id not in (None, former_analysis_id)
    assert blob.analysis_attempts == 2
    mock_analyse_file.assert_called_once_with(blob.file_key, analysis_id=str(blob.analysis_id))


def test_retry_blob_analyses_lost_result_blob_with_a_verdict_last_attempt(retry):
    """A blob with a verdict that used all its attempts should end its lost analysis and
    keep its verdict."""
    blob = _blob(models.ItemUploadStateChoices.READY, attempts=5, expects_analysis=True)

    output, mock_analyse_file = retry()

    blob.refresh_from_db()
    assert blob.upload_state == models.ItemUploadStateChoices.READY
    assert blob.analysis_id is None
    assert blob.analysis_attempts == 5
    mock_analyse_file.assert_not_called()
    assert "Scan retry attempts: 0" in output


@pytest.mark.parametrize(
    "kwargs",
    [
        # The delay is not over.
        {"state": None, "minutes": 30},
        # The attempts are used.
        {"state": None, "attempts": 5},
        # The blob never had an analysis: a content waits for a demand.
        {"state": None, "attempts": 0},
        # The blob has a verdict.
        {"state": models.ItemUploadStateChoices.READY},
        {"state": models.ItemUploadStateChoices.SUSPICIOUS},
        {"state": models.ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE},
        # Neither an item nor a version refers to this blob.
        {"state": None, "files": 0},
    ],
)
def test_retry_blob_analyses_keeps_other_blobs(kwargs, retry):
    """The command should skip unreferenced blobs and respect verdicts and retry limits."""
    blob = _blob(**kwargs)

    _output, mock_analyse_file = retry()

    blob.refresh_from_db()
    assert blob.upload_state == kwargs["state"]
    assert blob.analysis_attempts == kwargs.get("attempts", 1)
    mock_analyse_file.assert_not_called()


@pytest.mark.parametrize(
    "status", [MalwareDetectionStatus.PENDING, MalwareDetectionStatus.PROCESSING]
)
def test_retry_blob_analyses_analysis_in_progress(status, retry):
    """A blob whose analysis is in progress in the library should wait for its result."""
    blob = _blob(models.ItemUploadStateChoices.ANALYZING, expects_analysis=True)
    analysis_id = blob.analysis_id
    MalwareDetection.objects.create(path=blob.file_key, status=status)

    _output, mock_analyse_file = retry()

    blob.refresh_from_db()
    assert blob.analysis_id == analysis_id
    assert blob.analysis_attempts == 1
    mock_analyse_file.assert_not_called()


def test_retry_blob_analyses_arguments(retry):
    """The delay and the number of attempts should come from the arguments."""
    recent = _blob(None, minutes=20)
    many_attempts = _blob(None, attempts=7)

    _output, mock_analyse_file = retry("--minutes=10", "--attempts=8")

    assert mock_analyse_file.call_count == 2
    for blob in (recent, many_attempts):
        blob.refresh_from_db()
        assert blob.upload_state == models.ItemUploadStateChoices.ANALYZING
