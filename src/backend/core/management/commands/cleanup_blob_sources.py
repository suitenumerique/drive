"""Replay the deletion of imported files and temporary uploads."""

from collections import Counter

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.services import blob_sources


class Command(BaseCommand):
    """Delete source objects that have passed their grace period."""

    def add_arguments(self, parser):
        """Limit attempts, including failed deletions."""
        parser.add_argument("--limit", type=int, default=1000)
        parser.add_argument("--retry-changed", action="store_true", help="Recheck changed sources")

    def handle(self, *args, **options):
        """Try the oldest outstanding operations first."""
        if options["limit"] < 1:
            raise CommandError("--limit must be positive.")
        retry_changed = options["retry_changed"]
        due = (
            blob_sources.available(retry_changed=retry_changed)
            .filter(delete_after__lte=timezone.now())
            .order_by("updated_at", "pk")
        )
        ids = list(due.values_list("pk", flat=True)[: options["limit"]])
        counts = Counter()
        for pk in ids:
            result = blob_sources.cleanup(pk, retry_changed=retry_changed)
            counts[result] += 1
            if result.startswith("failed") or result == "changed":
                self.stdout.write(f"{pk} {result}")
        summary = ", ".join(f"{count} {result}" for result, count in sorted(counts.items()))
        self.stdout.write(f"Checked {len(ids)} source(s). {summary}".rstrip())
