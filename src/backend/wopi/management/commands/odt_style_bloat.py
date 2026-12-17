"""
Report the ODT files hit by the OnlyOffice / Euro-Office style multiplication bug.

These editors copy the named styles of an ODT file on each editing session,
until the file no longer opens. This command reads styles.xml of every stored
ODT file and lists those whose most copied style reaches the threshold.
It does not change any file. A styles.xml over 100 MB is not read and is
reported as an error: it is most likely an extreme case of the bug.
"""

import tempfile

from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError

from botocore.exceptions import BotoCoreError, ClientError

from core.models import Item, ItemTypeChoices, ItemUploadStateChoices
from wopi.services.lock import LockService
from wopi.utils.odt_styles import ODT_MIMETYPES, OdtStylesError, analyse_odt_styles

MEGABYTE = 1024 * 1024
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

    def handle(self, *args, **options):
        threshold = options["threshold"]
        if threshold < 1:
            raise CommandError("--threshold must be at least 1")
        scanned = flagged = errors = 0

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
        ).order_by("created_at")

        for item in items.iterator():
            name = printable(item.filename)
            try:
                report = self._analyse(item)
            except (OdtStylesError, ClientError, BotoCoreError, OSError) as exc:
                errors += 1
                self.stderr.write(f"ERROR    {item.id} {name}: {printable(exc)}")
                continue

            scanned += 1
            if report.copies < threshold:
                continue
            flagged += 1
            locked = " (being edited)" if LockService(item).is_locked() else ""
            self.stdout.write(
                f"BLOATED  {item.id} {name}{locked}: "
                f"{report.named_styles} named styles, "
                f"styles.xml {report.styles_xml_bytes / MEGABYTE:.1f} MB, "
                f"{report.copies} copies of {printable(report.most_copied)}"
            )

        self.stdout.write(
            f"{scanned} ODT files scanned, {flagged} flagged (threshold {threshold}), "
            f"{errors} errors"
        )

    @staticmethod
    def _analyse(item):
        """
        Analyse the styles of a stored file.

        The file is downloaded to disk, not memory, whatever its size: only its
        styles.xml is then read, as a stream.
        """
        s3_client = default_storage.connection.meta.client
        with tempfile.TemporaryFile() as file:
            s3_client.download_fileobj(default_storage.bucket_name, item.file_key, file)
            file.seek(0)
            return analyse_odt_styles(file)
