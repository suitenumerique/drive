"""Delete the blobs that no item or version references."""

from datetime import timedelta

from django.conf import settings
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import ProtectedError, Q
from django.utils import timezone

from lasuite.malware_detection.models import MalwareDetection

from core.models import Blob


class Command(BaseCommand):
    """Mark the blobs without a reference, then delete them after the grace period."""

    help = "Delete the blobs that no item or version references"

    def _delete(self, blob_id, cutoff):
        """Delete a blob and its object. Return False when the blob stays."""
        with transaction.atomic():
            # The lock makes a concurrent attachment wait for the end of the deletion.
            blob = (
                Blob.objects.select_for_update()
                .filter(pk=blob_id, unreferenced_at__lte=cutoff)
                .first()
            )
            if blob is None:
                return False

            try:
                blob.delete()
            except ProtectedError:
                # An item or a version references the blob again.
                blob.unreferenced_at = None
                blob.save(update_fields=["unreferenced_at", "updated_at"])
                return False

            # The purge of an item keeps the malware detections of a blob: they go with it.
            MalwareDetection.objects.filter(path=blob.file_key).delete()
            # The object goes last: a failure cancels the deletion of the row.
            default_storage.delete(blob.file_key)
        return True

    def handle(self, *args, **options):
        """Mark the blobs without a reference and delete the expired ones."""
        now = timezone.now()
        # The references are counted here, not where an item or a version takes or leaves a blob.
        Blob.objects.filter(unreferenced_at__isnull=False).filter(
            Q(items__isnull=False) | Q(versions__isnull=False)
        ).update(unreferenced_at=None)
        Blob.objects.filter(
            unreferenced_at__isnull=True, items__isnull=True, versions__isnull=True
        ).update(unreferenced_at=now)

        cutoff = now - timedelta(hours=settings.BLOB_GC_GRACE_HOURS)
        expired = Blob.objects.filter(unreferenced_at__lte=cutoff).values_list("id", flat=True)
        # One blob at a time. Use tasks if the backlog needs workers.
        count = sum(self._delete(blob_id, cutoff) for blob_id in expired)

        self.stdout.write(f"Deleted {count} unreferenced blob(s).")
