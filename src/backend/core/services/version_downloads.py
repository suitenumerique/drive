"""Authorize a file version download from the Django admin."""

from time import time

from core.services import blobs

SESSION_KEY = "admin_version_download"


def grant_download(request, version):
    """Keep the permission in the admin session during the redirect to the media proxy."""
    request.session[SESSION_KEY] = {
        "version": str(version.pk),
        "item": str(version.item_id),
        "hash": version.blob.hash,
        "expires": time() + 60,
    }


def allows_download(request, item, blob_hash):
    """Check the superuser and the selected version again at the media proxy."""
    if not (blob_hash and request.user.is_staff and request.user.is_superuser):
        return False
    if item.ancestors_deleted_at or item.hard_deleted_at:
        return False
    grant = request.session.get(SESSION_KEY)
    if (
        not grant
        or grant["expires"] <= time()
        or grant["item"] != str(item.pk)
        or grant["hash"] != blob_hash
    ):
        return False
    return item.versions.filter(
        pk=grant["version"], blob__hash=blob_hash, blob__upload_state__in=blobs.USABLE_STATES
    ).exists()
