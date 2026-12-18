"""E2E fixture blob."""

import base64
import hashlib
from io import BytesIO

from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand

from core import factories, models

from e2e.utils import get_or_create_e2e_user

# An image of one pixel.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJ"
    "AAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


class Command(BaseCommand):
    """E2E fixture blob."""

    help = "Generates an E2E file attached to a blob."

    def handle(self, *args, **options):
        """Create an image attached to a blob."""
        user = get_or_create_e2e_user("drive@example.com")
        blob = factories.BlobFactory(hash=hashlib.sha256(PNG).hexdigest(), size=len(PNG))
        # The key has no extension: the storage does not give an image type to the object.
        default_storage.save(blob.file_key, BytesIO(PNG))
        factories.ItemFactory(
            title="Blob image",
            type=models.ItemTypeChoices.FILE,
            creator=user,
            filename="blob-image.png",
            mimetype="image/png",
            size=len(PNG),
            blob=blob,
            update_upload_state=models.ItemUploadStateChoices.READY,
            users=[(user, models.RoleChoices.OWNER)],
        )

        self.stdout.write("Blob fixtures created")
