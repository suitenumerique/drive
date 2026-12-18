from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    # CREATE INDEX CONCURRENTLY cannot run inside a transaction. It avoids locking
    # writes on the item table while it is read to build the index.
    atomic = False

    dependencies = [
        ("core", "0040_blob_item_blob"),
    ]

    operations = [
        AddIndexConcurrently(
            model_name="item",
            index=models.Index(
                fields=["blob"],
                condition=models.Q(blob__isnull=False),
                name="item_blob_idx",
            ),
        ),
    ]
