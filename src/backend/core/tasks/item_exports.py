"""
Tasks related to folder exports.
"""

import logging

from core import models
from core.services.item_exports import build_export_archive

from drive.celery_app import app

logger = logging.getLogger(__name__)


@app.task
def build_item_export(export_id):
    """
    Build a folder export archive in object storage.

    This task can be run again without harm: an export that is no longer
    pending is left untouched, and a failed build is recorded on the export.
    """
    try:
        export = models.ItemExport.objects.select_related("item").get(id=export_id)
    except models.ItemExport.DoesNotExist:
        logger.error("Building item export: export %s does not exist", export_id)
        return

    if export.state != models.ItemExportStateChoices.PENDING:
        logger.info(
            "Building item export %s: state is %s, skipping",
            export_id,
            export.state,
        )
        return

    export.state = models.ItemExportStateChoices.BUILDING
    export.save(update_fields=["state", "updated_at"])

    try:
        export.file_key = build_export_archive(export.item, export.id)
        export.state = models.ItemExportStateChoices.READY
        export.error = None
    except Exception as exc:  # pylint: disable=broad-exception-caught
        logger.exception("Building item export %s failed", export_id)
        export.state = models.ItemExportStateChoices.FAILED
        export.error = str(exc)

    export.save(update_fields=["state", "file_key", "error", "updated_at"])
