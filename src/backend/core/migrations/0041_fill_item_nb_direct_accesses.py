"""
Fill the nb_direct_accesses field added by the previous migration, in batches of items.

Each batch is a short transaction, so that the items stay readable and writable while the
field is filled, whatever the size of the table: reads are never blocked, changes of
accesses wait for one batch at most.

Since the previous migration, the trigger has applied every change of accesses to the
field, starting from 0. A batch locks the accesses against writes, then writes the exact
count of each of its items: it replaces what the trigger applied before, and the trigger
keeps the count from there. Every item of the batch is compared, not only those holding
accesses, so that an item whose accesses were all removed meanwhile is fixed too.
"""

import time

from django.db import OperationalError, migrations, models, transaction
from django.db.models.functions import Coalesce

from core.triggers import ReadOnlyField

BATCH_SIZE = 10_000
ATTEMPTS = 5


def fill_batch(apps, schema_editor, after, last):
    """Write the exact count of the items after `after` (excluded) up to `last`."""
    item_model = apps.get_model("core", "Item")
    access_model = apps.get_model("core", "ItemAccess")
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '10s'")
        # Changes of accesses wait for the batch, reading them does not
        cursor.execute(
            f"LOCK TABLE {schema_editor.quote_name(access_model._meta.db_table)} IN SHARE MODE"
        )
        # Let the read only trigger of the field accept this filling
        ReadOnlyField.allow_writes(cursor, item_model, "nb_direct_accesses")

    nb_accesses = Coalesce(
        models.Subquery(
            access_model.objects.filter(item=models.OuterRef("pk"))
            .order_by()
            .values("item")
            .annotate(count=models.Count("pk"))
            .values("count")
        ),
        0,
    )
    batch = item_model.objects.filter(pk__lte=last)
    if after is not None:
        batch = batch.filter(pk__gt=after)
    batch.annotate(actual=nb_accesses).exclude(nb_direct_accesses=models.F("actual")).update(
        nb_direct_accesses=nb_accesses
    )


def fill_nb_direct_accesses(apps, schema_editor):
    """Fill the field batch by batch, each in its own short transaction."""
    item_model = apps.get_model("core", "Item")
    after = None
    while True:
        items = item_model.objects.order_by("pk")
        if after is not None:
            items = items.filter(pk__gt=after)
        batch = list(items.values_list("pk", flat=True)[:BATCH_SIZE])
        if not batch:
            return
        for attempt in range(ATTEMPTS):
            try:
                with transaction.atomic(using=schema_editor.connection.alias):
                    fill_batch(apps, schema_editor, after, batch[-1])
                break
            except OperationalError:
                # The lock on the accesses could not be taken in time: try again
                if attempt == ATTEMPTS - 1:
                    raise
                time.sleep(1)
        after = batch[-1]


class Migration(migrations.Migration):
    # Each batch commits on its own, see fill_nb_direct_accesses
    atomic = False

    dependencies = [
        ("core", "0040_item_nb_direct_accesses"),
    ]

    operations = [
        migrations.RunPython(fill_nb_direct_accesses, migrations.RunPython.noop),
    ]
