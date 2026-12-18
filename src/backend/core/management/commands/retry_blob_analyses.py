"""Start again the analyses of the blobs that got no result."""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Exists, OuterRef, Q, Value
from django.db.models.functions import Concat
from django.utils import timezone

from lasuite.malware_detection.models import MalwareDetection, MalwareDetectionStatus

from core.models import Blob, Item, ItemVersion
from core.services import blobs


class Command(BaseCommand):
    """Start a new analysis of the blobs whose last analysis gave no verdict."""

    help = "Start again the analyses of the blobs that got no result"

    def add_arguments(self, parser):
        """Add the delay and the number of attempts."""
        parser.add_argument(
            "--minutes",
            type=int,
            default=60,
            help="Minutes between the start of an analysis without a result and the next one",
        )
        parser.add_argument(
            "--attempts",
            type=int,
            default=5,
            help="Number of analyses of a blob before the command stops",
        )

    def handle(self, *args, **options):
        """Start a new analysis of each blob that waits for one."""
        cutoff = timezone.now() - timedelta(minutes=options["minutes"])
        analyses_in_progress = MalwareDetection.objects.filter(
            path=Concat(Value("blobs/"), OuterRef("hash")),
            status__in=[MalwareDetectionStatus.PENDING, MalwareDetectionStatus.PROCESSING],
        )
        waiting = (
            Blob.objects.filter(
                # A blob without a verdict, or a blob whose new analysis gave no result.
                Q(upload_state__isnull=True) | Q(analysis_id__isnull=False),
                # A blob without an attempt never had an analysis.
                analysis_attempts__gte=1,
                analysis_started_at__lte=cutoff,
            )
            # An editor may save another version before the analysis ends.
            .filter(
                Exists(Item.objects.filter(blob=OuterRef("pk")))
                | Exists(ItemVersion.objects.filter(blob=OuterRef("pk")))
            )
            # The library gives the result of an analysis that it has in progress.
            .exclude(Exists(analyses_in_progress))
        )

        count = 0
        for blob_id in list(waiting.values_list("pk", flat=True)):
            # Another process can give a result to the blob before the lock.
            with blobs.locked(waiting.filter(pk=blob_id)) as blob:
                if blob is not None:
                    count += blobs.retry_analysis(blob, options["attempts"])

        self.stdout.write(f"Scan retry attempts: {count}")
