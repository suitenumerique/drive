"""Tests for the upload challenge of an item in the API."""

import hashlib
import secrets
from io import BytesIO

from django.core.files.storage import default_storage

import pytest
from rest_framework.test import APIClient

from core import factories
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
