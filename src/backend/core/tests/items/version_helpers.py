"""Helpers for file history and version uploads."""

from rest_framework.test import APIClient

from core import factories, models


def file_with_versions(**kwargs):
    """Create a ready file attached to a blob, with its first content and its current one."""
    first_blob = factories.BlobFactory(size=11, upload_state=models.ItemUploadStateChoices.READY)
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="report.txt",
        mimetype="text/plain",
        blob=factories.BlobFactory(size=22),
        size=22,
        update_upload_state=models.ItemUploadStateChoices.READY,
        **kwargs,
    )
    first = factories.ItemVersionFactory(item=item, blob=first_blob, mimetype="text/markdown")
    current = factories.ItemVersionFactory(item=item, blob=item.blob)
    return item, first, current


def logged_in_client(user):
    """Return an API client logged in as the user."""
    client = APIClient()
    client.force_login(user)
    return client
