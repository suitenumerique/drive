"""Track scans of mutable files until their result is applied."""

from django.db import transaction

from lasuite.malware_detection import malware_detection
from lasuite.malware_detection.backends.dummy import DummyBackend
from lasuite.malware_detection.models import MalwareDetection, MalwareDetectionStatus

from core import models


def in_progress(key):
    """Check for a scan already queued by the detection backend."""
    return MalwareDetection.objects.filter(
        path=key,
        status__in=[MalwareDetectionStatus.PENDING, MalwareDetectionStatus.PROCESSING],
    ).exists()


def _schedule(item, intent):
    """Submit only the scan still expected after the transaction commits."""
    key, filename = item.file_key, item.filename

    def publish():
        """Discard a request superseded before publication."""
        if models.ItemAnalysis.objects.filter(
            pk=intent.pk,
            item__filename=filename,
            item__blob__isnull=True,
            item__hard_deleted_at__isnull=True,
        ).exists():
            malware_detection.analyse_file(key, item_id=item.pk, analysis_id=str(intent.pk))

    transaction.on_commit(publish, robust=True)


def start(item, attempts=1):
    """Record a scan of a locked item before releasing its storage key."""
    models.ItemAnalysis.objects.filter(item=item).delete()
    intent = models.ItemAnalysis.objects.create(item=item, attempts=attempts)
    _schedule(item, intent)


def reanalyse(item):
    """Record an admin request unless the active detection already has a request."""
    if in_progress(item.file_key) and models.ItemAnalysis.objects.filter(item=item).exists():
        return False
    start(item)
    return True


def resume(item, intent):
    """Submit the latest write when a previous scan releases the same key."""
    # Direct mode and dummy backends bypass the queue and already received each write.
    if not malware_detection.max_processing_files or isinstance(malware_detection, DummyBackend):
        return
    if not in_progress(item.file_key):
        _schedule(item, intent)


def renamed(item):
    """Replace a pending scan when its key changes under the item lock."""
    if models.ItemAnalysis.objects.filter(item=item).exists():
        start(item)


def retry(cutoff, max_attempts):
    """Republish lost scans and invalidate late results of the previous attempts."""
    waiting = models.ItemAnalysis.objects.filter(updated_at__lte=cutoff, attempts__lt=max_attempts)
    count = 0
    for item_id in waiting.values_list("item_id", flat=True).iterator():
        with transaction.atomic():
            item = (
                models.Item.objects.select_for_update(skip_locked=True)
                .filter(pk=item_id, blob__isnull=True, hard_deleted_at__isnull=True)
                .first()
            )
            if item is None:
                continue
            intent = waiting.filter(item=item).first()
            if intent and not in_progress(item.file_key):
                start(item, intent.attempts + 1)
                count += 1
    return count
