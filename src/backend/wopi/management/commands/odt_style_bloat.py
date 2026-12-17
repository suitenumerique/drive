"""
Report the ODT files hit by the OnlyOffice / Euro-Office style multiplication bug.

These editors copy the named styles of an ODT file on each editing session,
until the file no longer opens. This command reads styles.xml of every stored
ODT file and lists those whose most copied style reaches the threshold.
It does not change any file. A styles.xml over 100 MB is not read and is
reported as an error: it is most likely an extreme case of the bug.
"""

import collections
import uuid

from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError

from botocore.exceptions import BotoCoreError, ClientError

from core.models import Item, ItemTypeChoices, ItemUploadStateChoices
from wopi.services.lock import LockService
from wopi.utils.odt_styles import ODT_MIMETYPES, OdtStylesError, analyse_odt_styles
from wopi.utils.s3_range_file import open_s3_range_file

MEGABYTE = 1024 * 1024
# Files read per database query.
BATCH_SIZE = 1000
MAX_PRINTED_LENGTH = 120


def printable(text):
    """Quote user data and escape its control characters, before writing it to a terminal."""
    return repr(str(text)[:MAX_PRINTED_LENGTH])


class Command(BaseCommand):
    """Report the ODT files hit by the style multiplication bug."""

    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument(
            "--threshold",
            type=int,
            default=10,
            help=(
                "Flag a file when one style has at least this many copies "
                "(about one copy per editing session). Default: 10."
            ),
        )
        parser.add_argument(
            "--after",
            type=uuid.UUID,
            help=(
                "Start after the file with this id, to resume an interrupted run: "
                "the command writes the id to resume from after each batch of files."
            ),
        )

    def handle(self, *args, **options):
        threshold = options["threshold"]
        if threshold < 1:
            raise CommandError("--threshold must be at least 1")
        counts = collections.Counter()

        # Stored ODT files that can be opened again: soft deleted ones can still be
        # restored from the trash, but suspicious or unfinished uploads are not read.
        items = Item.objects.filter(
            type=ItemTypeChoices.FILE,
            mimetype__in=ODT_MIMETYPES,
            upload_state__in=[
                ItemUploadStateChoices.READY,
                ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE,
            ],
            hard_deleted_at__isnull=True,
        ).order_by("id")

        for batch in self._batches(items, options["after"]):
            for item in batch:
                counts[self._scan(item, threshold)] += 1
            self.stdout.write(f"RESUME   --after {batch[-1].id}")
            # Written at once, so that the id to resume from is not lost in a buffer.
            self.stdout.flush()

        self.stdout.write(
            f"{counts['ok'] + counts['flagged']} ODT files scanned, "
            f"{counts['flagged']} flagged (threshold {threshold}), {counts['error']} errors"
        )

    @staticmethod
    def _batches(items, after):
        """
        Yield the items in batches, after the given id. Each batch is a short query
        (id greater than the last one seen), so that no database cursor stays open
        during a run of several hours.
        """
        while True:
            page = items if after is None else items.filter(id__gt=after)
            batch = list(page[:BATCH_SIZE])
            if not batch:
                return
            yield batch
            if len(batch) < BATCH_SIZE:
                return
            after = batch[-1].id

    def _scan(self, item, threshold):
        """Analyse a file and report it if flagged. Return "ok", "flagged" or "error"."""
        name = printable(item.filename)
        try:
            report = self._analyse(item)
        except (OdtStylesError, ClientError, BotoCoreError, OSError) as exc:
            self.stderr.write(f"ERROR    {item.id} {name}: {printable(exc)}")
            return "error"

        if report.copies < threshold:
            return "ok"
        locked = " (being edited)" if LockService(item).is_locked() else ""
        self.stdout.write(
            f"BLOATED  {item.id} {name}{locked}: "
            f"{report.named_styles} named styles, "
            f"styles.xml {report.styles_xml_bytes / MEGABYTE:.1f} MB, "
            f"{report.copies} copies of {printable(report.most_copied)}"
        )
        return "flagged"

    @staticmethod
    def _analyse(item):
        """
        Analyse the styles of a stored file.

        Only the parts of the zip archive that are read are fetched, with ranged
        requests: its central directory and styles.xml, not the whole file.
        """
        with open_s3_range_file(
            default_storage.connection.meta.client, default_storage.bucket_name, item.file_key
        ) as file:
            return analyse_odt_styles(file)
