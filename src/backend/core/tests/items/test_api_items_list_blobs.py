"""Tests for the number of queries of the item lists with files attached to blobs."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

import pytest
from rest_framework.test import APIClient

from core import factories, models

pytestmark = pytest.mark.django_db


def _count_list_queries(url, with_blobs, deleted):
    """Return the number of queries of a list of three files, attached to blobs or not."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    folder = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, users=[(user, "owner")])
    for _ in range(3):
        item = factories.ItemFactory(
            parent=folder,
            type=models.ItemTypeChoices.FILE,
            title="report",
            blob=factories.BlobFactory() if with_blobs else None,
            update_upload_state=models.ItemUploadStateChoices.READY,
            favorited_by=[user],
        )
        if deleted:
            item.soft_delete()

    with CaptureQueriesContext(connection) as queries:
        response = client.get(url.format(folder_id=folder.id))

    assert response.status_code == 200
    results = response.json()["results"]
    assert len([item for item in results if item["type"] == "file"]) == 3
    return len(queries)


@pytest.mark.parametrize(
    "url,deleted",
    [
        ("/api/v1.0/items/{folder_id}/children/", False),
        ("/api/v1.0/items/recents/", False),
        ("/api/v1.0/items/favorites/", False),
        ("/api/v1.0/items/search/?title=report", False),
        ("/api/v1.0/items/trashbin/", True),
    ],
)
def test_api_items_list_blobs_queries(url, deleted):
    """A list should not do more queries for files attached to blobs than for other files."""
    assert _count_list_queries(url, True, deleted) == _count_list_queries(url, False, deleted)
