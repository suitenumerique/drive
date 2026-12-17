"""Move the files that have their own object to blobs."""

import uuid
from collections import Counter

from django.core.management.base import BaseCommand, CommandError

from core.services import blob_migration


class Command(BaseCommand):
    """Move existing files to blobs and import their S3 versions."""

    def add_arguments(self, parser):
        """Limit attempts or select a pilot set."""
        parser.add_argument("--limit", type=int, default=1000, help="Maximum files to attempt")
        parser.add_argument(
            "--versions-per-item",
            type=int,
            default=blob_migration.VERSIONS_PER_ITEM,
            help="Maximum historical versions to attempt per file in this run",
        )
        parser.add_argument(
            "--retry-changed", action="store_true", help="Recheck changed sources on selected files"
        )
        parser.add_argument(
            "--item-id", type=uuid.UUID, action="append", help="Repeat to select files"
        )

    def handle(self, *args, **options):
        """Report an outcome for each file and a batch summary."""
        if options["limit"] < 1:
            raise CommandError("--limit must be positive.")
        if options["versions_per_item"] < 1:
            raise CommandError("--versions-per-item must be positive.")
        if options["retry_changed"] and not options["item_id"]:
            raise CommandError("--retry-changed requires --item-id.")
        if len(set(options["item_id"] or [])) > options["limit"]:
            raise CommandError("The selection exceeds --limit.")
        try:
            results = blob_migration.run(
                options["item_id"],
                options["limit"],
                versions_per_item=options["versions_per_item"],
                retry_changed=options["retry_changed"],
            )
        except PermissionError as error:
            raise CommandError(
                "Set BLOB_STORAGE_ENABLED, or BLOB_MIGRATION_PILOT_ENABLED with --item-id."
            ) from error
        except blob_migration.MigrationBusy as error:
            raise CommandError("A migration is already running.") from error
        for result in results:
            self.stdout.write(f"{result.pk} {result.status} {result.detail}".rstrip())
        counts = Counter(result.status for result in results)
        self.stdout.write(
            f"Moved {counts['moved']} file(s) to blobs, {counts['failed']} failed, "
            f"{counts['deferred']} deferred, {counts['partial']} incomplete."
        )
