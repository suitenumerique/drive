"""Management command to queue thumbnail generation for existing files."""

from django.core.management.base import BaseCommand, CommandError

from core import models
from wopi.conversion.thumbnails import thumbnail_clients
from wopi.tasks.configure_wopi import DISCOVERY_ERRORS, configure_wopi_clients
from wopi.tasks.thumbnails import generate_item_thumbnail


class Command(BaseCommand):
    """Queue thumbnail generation for every ready file."""

    def handle(self, *args, **options):
        """Handle the command."""
        if not any(thumbnail_clients()):
            raise CommandError("No WOPI client defines a ThumbnailServiceUrl option.")

        # The renders need the formats each client lists, which a configuration cached
        # by an earlier version does not record.
        try:
            configure_wopi_clients()
        except DISCOVERY_ERRORS as error:  # pylint: disable=catching-non-exception
            # The other clients are configured, the renders of this one retry.
            self.stderr.write(f"A WOPI client discovery failed: {error}")

        items = models.Item.objects.filter(
            type=models.ItemTypeChoices.FILE,
            upload_state=models.ItemUploadStateChoices.READY,
            deleted_at__isnull=True,
        ).values_list("id", flat=True)

        for item_id in items.iterator():
            generate_item_thumbnail.delay(str(item_id))
