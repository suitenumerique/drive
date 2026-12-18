"""Tests for the upload challenge of an item in the API."""

import base64
import hashlib
import secrets
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier
from unittest import mock

from django.core.cache import cache
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

import pytest
import requests
from botocore.exceptions import ClientError
from lasuite.malware_detection import malware_detection
from rest_framework.test import APIClient

from core import factories, models
from core.models import ItemTypeChoices, ItemUploadStateChoices
from core.services import blobs

pytestmark = pytest.mark.django_db

SIZE = blobs.UPLOAD_CHALLENGE_MIN_SIZE


@pytest.fixture(autouse=True)
def _enable_the_challenge(settings):
    """Enable the blob storage and the upload challenge."""
    settings.BLOB_STORAGE_ENABLED = True
    settings.BLOB_UPLOAD_CHALLENGE_ENABLED = True


def _client(user):
    """Return an API client logged in as the user."""
    client = APIClient()
    client.force_login(user)
    return client


def _known_content(state=ItemUploadStateChoices.READY):
    """Store a content that no other test uses as a blob, and return the two."""
    # Keep MIME detection deterministic and give each test a distinct storage key.
    content = bytes(2048) + secrets.token_bytes(SIZE - 2048)
    blob = factories.BlobFactory(
        hash=hashlib.sha256(content).hexdigest(), size=len(content), upload_state=state
    )
    default_storage.save(blob.file_key, BytesIO(content))
    return content, blob


def _create_file(client, content, **data):
    """Create a file for a content through the API, and return the response body."""
    response = client.post(
        "/api/v1.0/items/",
        {
            "type": ItemTypeChoices.FILE,
            "filename": "file.bin",
            "size": len(content),
            "upload_hash": hashlib.sha256(content).hexdigest(),
            **data,
        },
        format="json",
    )
    assert response.status_code == 201
    return response.json()


def _proof(content, challenge):
    """Return the digest that proves the possession of the content for a challenge."""
    start = challenge["offset"]
    return hashlib.sha256(content[start : start + challenge["length"]]).hexdigest()


# The challenge in the response to the creation


@pytest.mark.parametrize("known", [True, False])
def test_api_items_create_upload_challenge(known):
    """A large file with a hash should get a challenge and a policy, for a known content
    and for an unknown one."""
    content = _known_content()[0] if known else secrets.token_bytes(SIZE)

    item = _create_file(_client(factories.UserFactory()), content)

    challenge = item["upload_challenge"]
    assert challenge["length"] == blobs.UPLOAD_CHALLENGE_RANGE_SIZE
    assert 0 <= challenge["offset"] <= SIZE - challenge["length"]
    assert item["policy"] is not None
    assert item["upload_state"] == ItemUploadStateChoices.PENDING


def test_api_items_create_upload_challenge_small_file():
    """A file under the minimum size should get no challenge."""
    content = secrets.token_bytes(blobs.UPLOAD_CHALLENGE_MIN_SIZE - 1)

    item = _create_file(_client(factories.UserFactory()), content)

    assert item["upload_challenge"] is None


def test_api_items_create_upload_challenge_without_hash():
    """A file without a hash should get no challenge."""
    item = _create_file(
        _client(factories.UserFactory()), secrets.token_bytes(8), size=SIZE, upload_hash=None
    )

    assert item["upload_challenge"] is None


def test_api_items_create_upload_challenge_disabled(settings):
    """Without the challenge setting, a large file with a hash should get no challenge."""
    settings.BLOB_UPLOAD_CHALLENGE_ENABLED = False
    content, _blob = _known_content()

    item = _create_file(_client(factories.UserFactory()), content)

    assert item["upload_challenge"] is None


# The answer to the challenge


def test_api_item_upload_challenge_anonymous():
    """Anonymous users should not answer a challenge."""
    item = factories.ItemFactory(type=ItemTypeChoices.FILE)

    response = APIClient().post(
        f"/api/v1.0/items/{item.id!s}/upload-challenge/", {"digest": "0" * 64}
    )

    assert response.status_code == 401


def test_api_item_upload_challenge_reader():
    """A reader should not answer the challenge of an item."""
    user = factories.UserFactory()
    item = factories.ItemFactory(type=ItemTypeChoices.FILE, users=[(user, "reader")])

    response = _client(user).post(
        f"/api/v1.0/items/{item.id!s}/upload-challenge/", {"digest": "0" * 64}
    )

    assert response.status_code == 403


def test_api_item_upload_challenge_success(
    posthog_capture_mock, django_capture_on_commit_callbacks, settings
):
    """The right proof for a known content should attach the file to the blob: the file is
    ready, without an upload and without an analysis."""
    content, blob = _known_content()
    settings.BLOB_GC_GRACE_HOURS = 0
    models.Blob.objects.filter(pk=blob.pk).update(unreferenced_at=timezone.now())
    user = factories.UserFactory()
    client = _client(user)
    created = _create_file(client, content)
    posthog_capture_mock.reset_mock()

    with (
        mock.patch.object(malware_detection, "analyse_file") as mock_analyse_file,
        django_capture_on_commit_callbacks(execute=True),
    ):
        response = client.post(
            f"/api/v1.0/items/{created['id']}/upload-challenge/",
            {"digest": _proof(content, created["upload_challenge"])},
        )

    assert response.status_code == 200
    assert response.json()["upload_state"] == ItemUploadStateChoices.READY
    item = models.Item.objects.get(pk=created["id"])
    assert item.blob == blob
    assert item.upload_state == ItemUploadStateChoices.READY
    assert item.size == SIZE
    assert item.mimetype == "application/octet-stream"
    assert response.json()["url"].endswith(f"/media/item/{item.id}/blob/{blob.hash}/file.bin")
    version = item.versions.get()
    assert version.rank == 0
    assert version.blob == blob
    assert version.author == user
    blob.refresh_from_db()
    assert blob.unreferenced_at is None
    assert blob.upload_state == ItemUploadStateChoices.READY
    call_command("gc_unreferenced_blobs")
    assert default_storage.exists(blob.file_key)
    mock_analyse_file.assert_not_called()
    posthog_capture_mock.assert_called_once_with(
        "item_uploaded",
        distinct_id=user.email,
        properties={
            "id": item.id,
            "title": item.title,
            "size": SIZE,
            "mimetype": "application/octet-stream",
            "source": "drive_upload",
            "quota_excluded": False,
        },
    )


def _failure(client, item_id, digest):
    """Answer a challenge and return the body of the refusal."""
    response = client.post(f"/api/v1.0/items/{item_id}/upload-challenge/", {"digest": digest})
    assert response.status_code == 400
    item = models.Item.objects.get(pk=item_id)
    assert item.blob is None
    assert item.upload_state == ItemUploadStateChoices.PENDING
    return response.json()


def test_api_item_upload_challenge_failures_are_the_same():
    """A wrong proof and an unknown content should give the same answer: the answer must
    not tell if the storage has the content."""
    client = _client(factories.UserFactory())
    known_content, _blob = _known_content()
    known = _create_file(client, known_content)
    unknown_content = secrets.token_bytes(SIZE)
    unknown = _create_file(client, unknown_content)

    wrong_proof = _failure(client, known["id"], "0" * 64)
    unknown_blob = _failure(
        client, unknown["id"], _proof(unknown_content, unknown["upload_challenge"])
    )

    assert wrong_proof == unknown_blob
    assert wrong_proof["errors"][0]["code"] == "upload_challenge_failed"


def test_api_item_upload_challenge_single_use():
    """A challenge should accept one answer only."""
    client = _client(factories.UserFactory())
    content, _blob = _known_content()
    created = _create_file(client, content)

    _failure(client, created["id"], "0" * 64)

    _failure(client, created["id"], _proof(content, created["upload_challenge"]))


def test_api_item_upload_challenge_expired():
    """An answer after the end of the challenge should be refused."""
    client = _client(factories.UserFactory())
    content, _blob = _known_content()
    created = _create_file(client, content)
    # The cache drops the challenge at the end of its lifetime.
    cache.delete(f"upload-challenge:{created['id']}")

    _failure(client, created["id"], _proof(content, created["upload_challenge"]))


def test_api_item_upload_challenge_expired_after_read():
    """Expiry between reading and deleting a challenge should prevent its use."""
    client = _client(factories.UserFactory())
    content, _blob = _known_content()
    created = _create_file(client, content)
    with mock.patch.object(blobs, "cache", wraps=cache) as challenge_cache:
        challenge_cache.delete.return_value = False
        result = _failure(client, created["id"], _proof(content, created["upload_challenge"]))
    assert result["errors"][0]["code"] == "upload_challenge_failed"


@pytest.mark.django_db(transaction=True)
def test_api_item_upload_challenge_concurrent_answers():
    """Only one of two clients that read the same challenge should reach the blob."""
    user = factories.UserFactory()
    content, _blob = _known_content()
    created = _create_file(_client(user), content)
    digest = _proof(content, created["upload_challenge"])
    readers = Barrier(2, timeout=10)

    def read_challenge(key):
        challenge = cache.get(key)
        assert challenge is not None
        readers.wait()
        return challenge

    def answer():
        try:
            client = APIClient()
            client.force_authenticate(user)
            return client.post(
                f"/api/v1.0/items/{created['id']}/upload-challenge/", {"digest": digest}
            )
        finally:
            connection.close()

    with (
        mock.patch.object(blobs, "cache", wraps=cache) as challenge_cache,
        mock.patch.object(blobs, "read_challenge_range", wraps=blobs.read_challenge_range) as read,
        ThreadPoolExecutor(max_workers=2) as executor,
    ):
        challenge_cache.get.side_effect = read_challenge
        answers = [executor.submit(answer) for _ in range(2)]
        responses = sorted((a.result(timeout=20) for a in answers), key=lambda r: r.status_code)

    assert [r.status_code for r in responses] == [200, 400]
    assert responses[1].json()["errors"][0]["code"] == "upload_challenge_failed"
    assert read.call_count == 2  # One proof and one MIME check.
    assert models.ItemVersion.objects.filter(item_id=created["id"]).count() == 1


@pytest.mark.parametrize(
    "state",
    [
        None,
        ItemUploadStateChoices.ANALYZING,
        ItemUploadStateChoices.SUSPICIOUS,
        ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE,
    ],
)
def test_api_item_upload_challenge_blob_not_ready(state):
    """Only a blob that an analysis found safe should be attached without an upload."""
    client = _client(factories.UserFactory())
    content, _blob = _known_content(state)
    created = _create_file(client, content)

    _failure(client, created["id"], _proof(content, created["upload_challenge"]))


def test_api_item_upload_challenge_other_size():
    """A file that announces another size than the one of the blob should be refused."""
    client = _client(factories.UserFactory())
    content, _blob = _known_content()
    created = _create_file(client, content, size=SIZE + 1)

    _failure(client, created["id"], _proof(content, created["upload_challenge"]))


def test_api_item_upload_challenge_without_challenge(settings):
    """A file that got no challenge should be refused."""
    settings.BLOB_UPLOAD_CHALLENGE_ENABLED = False
    client = _client(factories.UserFactory())
    content, _blob = _known_content()
    created = _create_file(client, content)

    _failure(client, created["id"], "0" * 64)


@pytest.mark.parametrize("digest", ["", "0" * 63, "G" * 64, None])
def test_api_item_upload_challenge_invalid_digest(digest):
    """A digest that is not a SHA-256 in lowercase hexadecimal should be refused, and the
    challenge kept."""
    client = _client(factories.UserFactory())
    content, _blob = _known_content()
    created = _create_file(client, content)
    url = f"/api/v1.0/items/{created['id']}/upload-challenge/"

    response = client.post(url, {"digest": digest}, format="json")

    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] != "upload_challenge_failed"
    response = client.post(url, {"digest": _proof(content, created["upload_challenge"])})
    assert response.status_code == 200


def test_api_item_upload_challenge_item_not_pending():
    """Only a file that waits for its upload should accept an answer."""
    user = factories.UserFactory()
    item = factories.ItemFactory(
        type=ItemTypeChoices.FILE,
        users=[(user, "owner")],
        update_upload_state=ItemUploadStateChoices.READY,
    )

    response = _client(user).post(
        f"/api/v1.0/items/{item.id!s}/upload-challenge/", {"digest": "0" * 64}
    )

    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "item_upload_state_not_pending"


def test_api_item_upload_challenge_mimetype_not_allowed(settings, posthog_capture_mock):
    """A file type that is not allowed should be refused and the item deleted, as for an
    upload."""
    settings.RESTRICT_UPLOAD_FILE_TYPE = "allowlist"
    settings.FILE_MIMETYPE_ALLOWED = ["application/pdf"]
    client = _client(factories.UserFactory())
    content, _blob = _known_content()
    created = _create_file(client, content)
    posthog_capture_mock.reset_mock()

    response = client.post(
        f"/api/v1.0/items/{created['id']}/upload-challenge/",
        {"digest": _proof(content, created["upload_challenge"])},
    )

    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "file_type_not_allowed"
    assert not models.Item.objects.filter(pk=created["id"]).exists()
    assert posthog_capture_mock.call_args.args[0] == "item_upload_rejected"


@pytest.mark.parametrize("collect_after", ["proof", "mime"])
def test_api_item_upload_challenge_blob_deleted_after_the_proof(
    settings, django_capture_on_commit_callbacks, collect_after
):
    """If the collector wins, the original signed PUT should still complete the upload."""
    settings.BLOB_GC_GRACE_HOURS = 0
    settings.AWS_S3_DOMAIN_REPLACE = None
    settings.AWS_S3_UPLOAD_ACL = "default"
    client = _client(factories.UserFactory())
    content, blob = _known_content()
    created = _create_file(client, content)
    read_range = blobs.read_challenge_range

    def read_then_collect(blob, offset, length):
        data = read_range(blob, offset, length)
        step = "proof" if length == blobs.UPLOAD_CHALLENGE_RANGE_SIZE else "mime"
        if step == collect_after:
            call_command("gc_unreferenced_blobs")
            assert not default_storage.exists(blob.file_key)
        return data

    with mock.patch.object(blobs, "read_challenge_range", side_effect=read_then_collect):
        result = _failure(client, created["id"], _proof(content, created["upload_challenge"]))
    assert result["errors"][0]["code"] == "upload_challenge_failed"
    assert not models.Blob.objects.filter(hash=blob.hash).exists()
    item = models.Item.objects.get(pk=created["id"])
    upload_key = item.file_key
    checksum = base64.b64encode(hashlib.sha256(content).digest()).decode()
    put = requests.put(
        created["policy"], data=content, headers={"x-amz-checksum-sha256": checksum}, timeout=10
    )
    assert put.status_code == 200
    with (
        mock.patch.object(malware_detection, "analyse_file") as analyse_file,
        django_capture_on_commit_callbacks(execute=True),
    ):
        response = client.post(f"/api/v1.0/items/{item.pk}/upload-ended/")
    assert response.status_code == 200
    item.refresh_from_db()
    assert item.blob.hash == blob.hash
    assert item.versions.get().blob == item.blob
    assert not default_storage.exists(upload_key)
    analyse_file.assert_called_once()


def test_api_item_upload_challenge_verdict_changed():
    """A new verdict after the proof should prevent attachment."""
    client = _client(factories.UserFactory())
    content, blob = _known_content()
    created = _create_file(client, content)
    prove_possession = blobs.prove_possession

    def prove_then_block(*args):
        proved = prove_possession(*args)
        models.Blob.objects.filter(pk=blob.pk).update(
            upload_state=ItemUploadStateChoices.SUSPICIOUS
        )
        return proved

    with mock.patch.object(blobs, "prove_possession", side_effect=prove_then_block):
        result = _failure(client, created["id"], _proof(content, created["upload_challenge"]))
    assert result["errors"][0]["code"] == "upload_challenge_failed"


@pytest.mark.parametrize("step", ["proof", "mime"])
def test_api_item_upload_challenge_storage_error(step):
    """A storage outage during either read should not trigger another upload."""
    client = _client(factories.UserFactory())
    content, _blob = _known_content()
    created = _create_file(client, content)
    storage = default_storage.connection.meta.client
    error = ClientError({"Error": {"Code": "ServiceUnavailable"}}, "GetObject")
    get_object = storage.get_object

    def fail_read(**kwargs):
        current_step = "mime" if kwargs["Range"] == "bytes=0-2047" else "proof"
        if current_step == step:
            raise error
        return get_object(**kwargs)

    with (
        mock.patch.object(storage, "get_object", side_effect=fail_read),
        pytest.raises(ClientError),
    ):
        client.post(
            f"/api/v1.0/items/{created['id']}/upload-challenge/",
            {"digest": _proof(content, created["upload_challenge"])},
        )
