"""Tests for the blobs service."""

import hashlib
import secrets
import uuid
from datetime import timedelta
from io import BytesIO
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

import pytest
from lasuite.malware_detection.models import MalwareDetection, MalwareDetectionStatus

from core import factories, models
from core.services import blob_migration, blobs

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


def test_services_blobs_stored_blob_created_by_another_request():
    """A blob that another request creates at the same time should be used, not refused."""
    content = _content()
    blob_hash = hashlib.sha256(content).hexdigest()
    update_or_create = models.Blob.objects.update_or_create
    other_blobs = []

    def lose_the_race(**kwargs):
        """Fail as the model validation does when the other request creates the blob first."""
        if not other_blobs:
            other_blobs.append(factories.BlobFactory(hash=blob_hash, size=len(content)))
            raise ValidationError({"hash": ["Blob with this Hash already exists."]})
        return update_or_create(**kwargs)

    with mock.patch.object(models.Blob.objects, "update_or_create", side_effect=lose_the_race):
        with blobs.stored_blob(content) as blob:
            assert blob == other_blobs[0]
            assert _read(blob) == content


def test_services_blobs_stored_blob_lock_allows_foreign_key_checks():
    """The lock of a blob should let another request reference this blob: two files that
    exchange their contents at the same time must not wait for each other."""
    with CaptureQueriesContext(connection) as queries:
        with blobs.stored_blob(_content()):
            pass

    # The lock that the block keeps: the read of the row by its id.
    locks = [
        query["sql"]
        for query in queries
        if '"drive_blob"."id" = ' in query["sql"] and " FOR " in query["sql"]
    ]
    assert len(locks) == 1
    assert locks[0].endswith("FOR NO KEY UPDATE")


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

    initial_version, version = item.versions.order_by("rank")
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
    assert item.versions.first().blob == item.blob


def test_services_blobs_write_item_content_starts_the_analysis(django_capture_on_commit_callbacks):
    """A new content should start the analysis of its blob."""
    with blobs.stored_blob(_content()) as blob:
        item = factories.ItemFactory(
            type=models.ItemTypeChoices.FILE,
            blob=blob,
            update_upload_state=models.ItemUploadStateChoices.READY,
        )

    with mock.patch.object(blobs.malware_detection, "analyse_file") as mock_analyse_file:
        with django_capture_on_commit_callbacks(execute=True):
            blobs.write_item_content(item, _content())

    assert item.blob.upload_state == models.ItemUploadStateChoices.ANALYZING
    mock_analyse_file.assert_called_once_with(
        item.blob.file_key, analysis_id=str(item.blob.analysis_id)
    )
    # An editor keeps its file usable during the analysis of the content that it saved.
    item.refresh_from_db()
    assert item.upload_state == models.ItemUploadStateChoices.READY


def test_services_blobs_write_item_content_suspicious_content():
    """A content that the analysis refused already should make the item suspicious."""
    content = _content()
    with blobs.stored_blob(content) as suspicious_blob:
        blobs.set_verdict(
            suspicious_blob, models.ItemUploadStateChoices.SUSPICIOUS, {"error": "virus"}
        )
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        blob=factories.BlobFactory(upload_state=models.ItemUploadStateChoices.READY),
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    blobs.write_item_content(item, content)

    item.refresh_from_db()
    assert item.blob == suspicious_blob
    assert item.upload_state == models.ItemUploadStateChoices.SUSPICIOUS
    assert item.malware_detection_info == {"error": "virus"}


def test_services_blobs_analyse(django_capture_on_commit_callbacks):
    """A blob without a result should start its analysis one time only."""
    blob = factories.BlobFactory()

    with mock.patch.object(blobs.malware_detection, "analyse_file") as mock_analyse_file:
        with django_capture_on_commit_callbacks(execute=True):
            blobs.analyse(blob)
            blobs.analyse(blob)

    blob.refresh_from_db()
    assert blob.upload_state == models.ItemUploadStateChoices.ANALYZING
    assert blob.analysis_attempts == 1
    assert blob.analysis_started_at is not None
    mock_analyse_file.assert_called_once_with(blob.file_key, analysis_id=str(blob.analysis_id))


@pytest.mark.parametrize(
    "state",
    [models.ItemUploadStateChoices.READY, models.ItemUploadStateChoices.SUSPICIOUS],
)
def test_services_blobs_analyse_blob_with_a_result(state, django_capture_on_commit_callbacks):
    """A blob that has a result should keep it."""
    blob = factories.BlobFactory(upload_state=state)

    with mock.patch.object(blobs.malware_detection, "analyse_file") as mock_analyse_file:
        with django_capture_on_commit_callbacks(execute=True):
            blobs.analyse(blob)

    blob.refresh_from_db()
    assert blob.upload_state == state
    mock_analyse_file.assert_not_called()


def test_services_blobs_write_item_content_same_content():
    """The content that the item has already should change nothing."""
    content = _content()
    with blobs.stored_blob(content) as blob:
        item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, blob=blob)
    version = models.ItemVersion.add(item, blob, None)
    updated_at = item.updated_at

    blobs.write_item_content(item, content)

    item.refresh_from_db()
    assert item.blob == blob
    assert item.updated_at == updated_at
    assert list(item.versions.all()) == [version]


def test_services_blobs_write_item_content_item_without_a_version(caplog):
    """A write on a file that has no version should first keep its content as a version,
    and log it. Each file gets its first version with its first content."""
    content = _content()
    with blobs.stored_blob(content) as blob:
        item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, blob=blob)

    with caplog.at_level("WARNING", logger="core.services.blobs"):
        # The same content: the file keeps its blob, and gets the version that it lacks.
        blobs.write_item_content(item, content)

    (version,) = item.versions.all()
    assert (version.rank, version.blob, version.author) == (0, blob, item.creator)
    assert f"Item {item.pk} had no version" in caplog.text


@pytest.mark.parametrize(
    "verdict,info",
    [
        (models.ItemUploadStateChoices.READY, {}),
        (models.ItemUploadStateChoices.SUSPICIOUS, {"error": "virus"}),
        (models.ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE, {}),
    ],
)
@pytest.mark.parametrize(
    "item_state",
    [
        models.ItemUploadStateChoices.PENDING,
        models.ItemUploadStateChoices.READY,
        models.ItemUploadStateChoices.SUSPICIOUS,
    ],
)
def test_services_blobs_attach_blob_with_a_verdict(
    verdict, info, item_state, django_capture_on_commit_callbacks
):
    """Files should take the blob verdict unless a size limit would close a ready file."""
    blob = factories.BlobFactory(upload_state=verdict, malware_detection_info=info)
    item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, update_upload_state=item_state)
    models.Item.objects.filter(pk=item.pk).update(malware_detection_info={"error": "former"})
    item.refresh_from_db()

    with mock.patch.object(blobs.malware_detection, "analyse_file") as mock_analyse_file:
        with django_capture_on_commit_callbacks(execute=True):
            blobs.attach(item, blob, size=12)

    item.refresh_from_db()
    assert item.blob == blob
    assert item.size == 12
    if (
        item_state == models.ItemUploadStateChoices.READY
        and verdict == models.ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE
    ):
        assert item.upload_state == models.ItemUploadStateChoices.READY
    else:
        assert item.upload_state == verdict
    assert item.malware_detection_info == info
    mock_analyse_file.assert_not_called()


@pytest.mark.parametrize(
    "item_state,expected_state",
    [
        (models.ItemUploadStateChoices.PENDING, models.ItemUploadStateChoices.ANALYZING),
        (models.ItemUploadStateChoices.DUPLICATING, models.ItemUploadStateChoices.ANALYZING),
        (models.ItemUploadStateChoices.SUSPICIOUS, models.ItemUploadStateChoices.ANALYZING),
        (models.ItemUploadStateChoices.READY, models.ItemUploadStateChoices.READY),
        (
            models.ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE,
            models.ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE,
        ),
    ],
)
@pytest.mark.parametrize("blob_state", [None, models.ItemUploadStateChoices.ANALYZING])
def test_services_blobs_attach_blob_without_a_verdict(
    blob_state, item_state, expected_state, django_capture_on_commit_callbacks
):
    """A file that attaches to a blob without a verdict should wait for the analysis, but a
    usable file stays usable."""
    blob = factories.BlobFactory(
        upload_state=blob_state, analysis_id=uuid.uuid4() if blob_state else None
    )
    item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, update_upload_state=item_state)
    models.Item.objects.filter(pk=item.pk).update(malware_detection_info={"error": "former"})
    item.refresh_from_db()

    with mock.patch.object(blobs.malware_detection, "analyse_file") as mock_analyse_file:
        with django_capture_on_commit_callbacks(execute=True):
            blobs.attach(item, blob)

    item.refresh_from_db()
    blob.refresh_from_db()
    assert item.blob == blob
    assert item.upload_state == expected_state
    assert item.malware_detection_info == {}
    assert blob.upload_state == models.ItemUploadStateChoices.ANALYZING
    # The blob that has an analysis in progress does not start another one.
    assert mock_analyse_file.call_count == (0 if blob_state else 1)


def test_services_blobs_attach_adds_the_first_version():
    """The first content of a file should be its first version.
    This version has the name, the type and the creator that the file has at this time."""
    blob = factories.BlobFactory(upload_state=models.ItemUploadStateChoices.READY)
    item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, filename="first.txt")

    blobs.attach(item, blob, mimetype="text/plain")

    (version,) = item.versions.all()
    assert (version.rank, version.blob, version.author) == (0, blob, item.creator)
    assert (version.filename, version.mimetype) == ("first.txt", "text/plain")


def test_services_blobs_first_version_after_a_rename_and_a_transfer():
    """A rename and a transfer of a file should not change its first version.
    A later content should add a version with the new name."""
    blob = factories.BlobFactory(upload_state=models.ItemUploadStateChoices.READY)
    item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, filename="first.txt")
    blobs.attach(item, blob, mimetype="text/plain")
    first_creator = item.creator
    first_date = item.versions.get().created_at
    item.filename = "renamed.txt"
    item.creator = factories.UserFactory()
    item.save(update_fields=["filename", "creator"])
    author = factories.UserFactory()

    with mock.patch.object(blobs.malware_detection, "analyse_file"):
        blobs.write_item_content(item, _content(), author)

    first, current = item.versions.order_by("rank")
    assert (first.blob, first.filename, first.author) == (blob, "first.txt", first_creator)
    assert first.created_at == first_date
    assert (current.rank, current.blob, current.filename) == (1, item.blob, "renamed.txt")
    assert current.author == author
    assert list(item.versions.all()) == [current, first]


def test_services_blobs_set_verdict():
    """A verdict should go to the blob and to all its files, and end the analysis."""
    blob = factories.BlobFactory(
        upload_state=models.ItemUploadStateChoices.ANALYZING,
        analysis_id=uuid.uuid4(),
        analysis_attempts=3,
    )
    files = [
        factories.ItemFactory(
            type=models.ItemTypeChoices.FILE, blob=blob, update_upload_state=state
        )
        for state in (
            models.ItemUploadStateChoices.ANALYZING,
            models.ItemUploadStateChoices.READY,
            models.ItemUploadStateChoices.SUSPICIOUS,
        )
    ]
    other = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        blob=factories.BlobFactory(),
        update_upload_state=models.ItemUploadStateChoices.ANALYZING,
    )

    with blobs.locked(models.Blob.objects.filter(pk=blob.pk)) as locked_blob:
        blobs.set_verdict(locked_blob, models.ItemUploadStateChoices.SUSPICIOUS, {"error": "virus"})

    blob.refresh_from_db()
    assert blob.upload_state == models.ItemUploadStateChoices.SUSPICIOUS
    assert blob.malware_detection_info == {"error": "virus"}
    assert blob.analysis_id is None
    assert blob.analysis_attempts == 0
    for item in files:
        item.refresh_from_db()
        assert item.upload_state == models.ItemUploadStateChoices.SUSPICIOUS
        assert item.malware_detection_info == {"error": "virus"}
    other.refresh_from_db()
    assert other.upload_state == models.ItemUploadStateChoices.ANALYZING


def test_services_blobs_reanalyse(django_capture_on_commit_callbacks):
    """A new analysis of a blob should keep its verdict and give the attempts again."""
    blob = factories.BlobFactory(
        upload_state=models.ItemUploadStateChoices.SUSPICIOUS, analysis_attempts=5
    )

    with mock.patch.object(blobs.malware_detection, "analyse_file") as mock_analyse_file:
        with django_capture_on_commit_callbacks(execute=True):
            assert blobs.reanalyse(blob) is True

    blob.refresh_from_db()
    assert blob.upload_state == models.ItemUploadStateChoices.SUSPICIOUS
    assert blob.analysis_attempts == 1
    mock_analyse_file.assert_called_once_with(blob.file_key, analysis_id=str(blob.analysis_id))


def test_services_blobs_reanalyse_before_submission(django_capture_on_commit_callbacks):
    """Two requests before scanner submission should share the same analysis."""
    blob = factories.BlobFactory(upload_state=models.ItemUploadStateChoices.READY)
    with (
        mock.patch.object(blobs.malware_detection, "analyse_file") as submit,
        django_capture_on_commit_callbacks(execute=True),
    ):
        with blobs.locked(models.Blob.objects.filter(pk=blob.pk)) as first:
            assert blobs.reanalyse(first)
            analysis_id = first.analysis_id
        with blobs.locked(models.Blob.objects.filter(pk=blob.pk)) as second:
            assert not blobs.reanalyse(second)
            assert second.analysis_id == analysis_id

    submit.assert_called_once_with(blob.file_key, analysis_id=str(analysis_id))


def test_services_blobs_reanalyse_superseded_before_commit(django_capture_on_commit_callbacks):
    """A manual verdict should prevent submission of an obsolete analysis."""
    blob = factories.BlobFactory(upload_state=models.ItemUploadStateChoices.READY)
    with (
        mock.patch.object(blobs.malware_detection, "analyse_file") as submit,
        django_capture_on_commit_callbacks(execute=True),
    ):
        with blobs.locked(models.Blob.objects.filter(pk=blob.pk)) as locked_blob:
            assert blobs.reanalyse(locked_blob)
            blobs.set_verdict(locked_blob, models.ItemUploadStateChoices.READY)

    submit.assert_not_called()


def test_services_blobs_reanalyse_analysis_in_progress(django_capture_on_commit_callbacks):
    """A blob should join the analysis that the library has in progress for it."""
    analysis_id = uuid.uuid4()
    blob = factories.BlobFactory(upload_state=models.ItemUploadStateChoices.ANALYZING)
    MalwareDetection.objects.create(
        path=blob.file_key,
        status=MalwareDetectionStatus.PROCESSING,
        parameters={"analysis_id": str(analysis_id)},
    )

    with mock.patch.object(blobs.malware_detection, "analyse_file") as mock_analyse_file:
        with django_capture_on_commit_callbacks(execute=True):
            assert blobs.reanalyse(blob) is False

    blob.refresh_from_db()
    assert blob.analysis_id is None
    mock_analyse_file.assert_not_called()


def test_services_blobs_attach_generated_content():
    """A trusted content should make its file ready without an analysis."""
    item = factories.ItemFactory(type=models.ItemTypeChoices.FILE)
    content = _content()

    with mock.patch.object(blobs.malware_detection, "analyse_file") as mock_analyse_file:
        blobs.attach_generated_content(item, content, from_template=True, mimetype="text/plain")

    item.refresh_from_db()
    assert item.blob.hash == hashlib.sha256(content).hexdigest()
    assert item.blob.upload_state == models.ItemUploadStateChoices.READY
    assert item.upload_state == models.ItemUploadStateChoices.READY
    assert item.size == len(content)
    assert item.mimetype == "text/plain"
    mock_analyse_file.assert_not_called()


def test_services_blobs_attach_generated_content_two_executions():
    """A second execution of a task that gives its content to a file should change nothing.
    The file keeps the first content, and its first version has this content."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.CONVERTING,
    )
    # Each execution read the file before the other one gave it a content.
    first_execution = models.Item.objects.get(pk=item.pk)
    second_execution = models.Item.objects.get(pk=item.pk)
    first_content, second_content = _content(), _content()

    blobs.attach_generated_content(first_execution, first_content)
    blobs.attach_generated_content(second_execution, second_content)

    item.refresh_from_db()
    assert item.blob.hash == hashlib.sha256(first_content).hexdigest()
    assert item.size == len(first_content)
    assert item.upload_state == models.ItemUploadStateChoices.ANALYZING
    (version,) = item.versions.all()
    assert (version.rank, version.blob) == (0, item.blob)


def test_services_blobs_attach_generated_content_suspicious_content():
    """A trusted content that the analysis refused already should make its file suspicious."""
    content = _content()
    with blobs.stored_blob(content) as blob:
        blobs.set_verdict(blob, models.ItemUploadStateChoices.SUSPICIOUS, {"error": "virus"})
    item = factories.ItemFactory(type=models.ItemTypeChoices.FILE)

    blobs.attach_generated_content(item, content, from_template=True)

    item.refresh_from_db()
    assert item.blob == blob
    assert item.upload_state == models.ItemUploadStateChoices.SUSPICIOUS
    assert item.malware_detection_info == {"error": "virus"}


def test_services_blobs_restore_version_takes_the_verdict_of_the_content():
    """A suspicious file should be ready again with the safe content of a former version."""
    safe_blob = factories.BlobFactory(upload_state=models.ItemUploadStateChoices.READY)
    suspicious_blob = factories.BlobFactory(
        upload_state=models.ItemUploadStateChoices.SUSPICIOUS,
        malware_detection_info={"error": "virus"},
    )
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        blob=suspicious_blob,
        update_upload_state=models.ItemUploadStateChoices.SUSPICIOUS,
    )
    models.Item.objects.filter(pk=item.pk).update(malware_detection_info={"error": "virus"})
    version = models.ItemVersion.add(item, safe_blob, None, mimetype="text/plain")

    blobs.restore_version(item, version, None)

    item.refresh_from_db()
    assert item.blob == safe_blob
    assert item.size == safe_blob.size
    assert item.upload_state == models.ItemUploadStateChoices.READY
    assert item.malware_detection_info == {}


def test_services_blobs_restore_version_keeps_its_origin():
    """A restoration should add a version that tells which version it restored. This
    version stays, without its origin, when the restored version is deleted."""
    ready = models.ItemUploadStateChoices.READY
    item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, update_upload_state=ready)
    for _ in range(3):
        with blobs.locked(
            models.Blob.objects.filter(pk=factories.BlobFactory(upload_state=ready).pk)
        ) as blob:
            models.ItemVersion.add(item, blob, None)
            blobs.attach(item, blob)
    first = item.versions.get(rank=0)
    author = factories.UserFactory()

    blobs.restore_version(item, first, author)

    restored = item.versions.first()
    assert (restored.rank, restored.blob, restored.author) == (3, first.blob, author)
    assert restored.restored_from == first
    assert item.versions.count() == 4

    first.delete()

    restored.refresh_from_db()
    assert restored.restored_from is None
    assert item.versions.first() == restored


def test_services_blobs_restore_version_suspicious_content():
    """The content of a version that became suspicious should not be restored."""
    blob = factories.BlobFactory(upload_state=models.ItemUploadStateChoices.READY)
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        blob=blob,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    version = models.ItemVersion.add(
        item, factories.BlobFactory(upload_state=models.ItemUploadStateChoices.SUSPICIOUS), None
    )

    with pytest.raises(blobs.SuspiciousContent):
        blobs.restore_version(item, version, None)

    item.refresh_from_db()
    assert item.blob == blob
    assert item.versions.count() == 1


def _ready_file(content, **kwargs):
    """Create a ready file with its content under its own key."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="file.txt",
        update_upload_state=models.ItemUploadStateChoices.READY,
        **kwargs,
    )
    default_storage.save(item.file_key, BytesIO(content))
    return item


def test_services_blobs_move_item_to_blob(django_capture_on_commit_callbacks):
    """A file should move from its own key to the blob of its content."""
    content = _content()
    item = _ready_file(content)
    item_key = item.file_key
    updated_at = item.updated_at

    with (
        mock.patch.object(blobs.malware_detection, "analyse_file") as scan,
        django_capture_on_commit_callbacks(execute=True),
    ):
        blob_migration.move_item_to_blob(item)

    item.refresh_from_db()
    assert item.blob.hash == hashlib.sha256(content).hexdigest()
    assert item.blob.size == len(content)
    assert item.blob.upload_state == models.ItemUploadStateChoices.ANALYZING
    scan.assert_called_once_with(item.file_key, analysis_id=str(item.blob.analysis_id))
    assert item.upload_state == models.ItemUploadStateChoices.READY
    assert item.updated_at == updated_at
    assert item.versions.get().rank == 0
    assert _read(item.blob) == content
    assert default_storage.exists(item_key)


def test_services_blobs_move_item_to_blob_known_content(django_capture_on_commit_callbacks):
    """Two files with the same content should share one blob, with its analysis result."""
    content = _content()
    first = _ready_file(content)
    second = _ready_file(content)
    second_key = second.file_key

    with (
        mock.patch.object(blobs.malware_detection, "analyse_file"),
        django_capture_on_commit_callbacks(execute=True),
    ):
        blob_migration.move_item_to_blob(first)
        models.Blob.objects.update(upload_state=models.ItemUploadStateChoices.SUSPICIOUS)
        blob_migration.move_item_to_blob(second)

    first.refresh_from_db()
    second.refresh_from_db()
    assert second.blob == first.blob
    assert second.upload_state == models.ItemUploadStateChoices.SUSPICIOUS
    assert default_storage.exists(second_key)


def test_services_blobs_move_item_to_blob_object_changed_after_the_hash():
    """A save during the move should keep the file under its own key, with the new content."""
    content = _content()
    item = _ready_file(content)
    item_key = item.file_key
    object_hash = blobs._object_hash  # pylint: disable=protected-access

    def hash_then_rewrite(*args):
        """Return the hash of the object, then replace its content."""
        result = object_hash(*args)
        default_storage.connection.meta.client.put_object(
            Bucket=default_storage.bucket_name, Key=item_key, Body=b"new content"
        )
        return result

    with mock.patch.object(blobs, "_object_hash", side_effect=hash_then_rewrite):
        with pytest.raises(blobs.ContentMismatch):
            blob_migration.move_item_to_blob(item)

    item.refresh_from_db()
    assert item.blob is None
    with default_storage.open(item_key, "rb") as file:
        assert file.read() == b"new content"
    # The new content must not go under the hash of the first one.
    assert not default_storage.exists(f"blobs/{hashlib.sha256(content).hexdigest()}")


def test_services_blobs_move_item_to_blob_object_changed_after_the_copy():
    """A save between the copy and the lock on the file should cancel the move."""
    item = _ready_file(_content())
    item_key = item.file_key
    refresh_from_db = models.Item.refresh_from_db

    def rewrite_then_refresh(instance, *args, **kwargs):
        """Replace the content of the object, then lock the file."""
        default_storage.connection.meta.client.put_object(
            Bucket=default_storage.bucket_name, Key=item_key, Body=b"new content"
        )
        return refresh_from_db(instance, *args, **kwargs)

    with mock.patch.object(models.Item, "refresh_from_db", rewrite_then_refresh):
        with pytest.raises(blobs.ContentMismatch):
            blob_migration.move_item_to_blob(item)

    item.refresh_from_db()
    assert item.blob is None
    with default_storage.open(item_key, "rb") as file:
        assert file.read() == b"new content"


def test_services_blobs_move_item_to_blob_renamed_file():
    """A rename during the move should cancel the move."""
    item = _ready_file(_content())
    # The instance still has the name that the file had before the rename.
    models.Item.objects.filter(pk=item.pk).update(filename="renamed.txt")

    with pytest.raises(blobs.ContentMismatch):
        blob_migration.move_item_to_blob(item)

    item.refresh_from_db()
    assert item.blob is None


def test_services_blobs_move_item_to_blob_analysis_in_progress():
    """A file that waits for an analysis result should not move."""
    item = _ready_file(_content())
    MalwareDetection.objects.create(path=item.file_key, status=MalwareDetectionStatus.PENDING)

    with pytest.raises(blobs.ContentMismatch):
        blob_migration.move_item_to_blob(item)

    item.refresh_from_db()
    assert item.blob is None
    assert default_storage.exists(item.file_key)
