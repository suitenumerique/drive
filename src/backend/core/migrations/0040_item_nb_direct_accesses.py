"""
Count the accesses set directly on each item, in a field kept up to date by the database.

The number of accesses of an item, its own and its ancestors', is the sum of this field
over the ids in its path (see ItemQuerySet.annotate_nb_accesses): a few primary key
lookups whatever the number of accesses, where counting the accesses themselves costs
as many index entries as there are accesses, for each item listed.

The triggers are declared on the models (see core.triggers): one on the accesses keeps
the field up to date in the transaction changing them, whatever changes them, and one on
the items ignores what the application writes to it.

This migration only adds the field and the triggers, which takes no time whatever the
size of the tables: adding a column with a constant default does not rewrite the table.
The next one fills the field in batches, without holding a lock on the items: done here,
the lock of ALTER TABLE on the items would block every query reading them until the
whole table is filled.
"""

from django.db import migrations, models

import core.triggers


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0039_item_created_at_idx"),
    ]

    operations = [
        # Give up rather than queue every query on the items behind the lock of ALTER
        # TABLE while long running ones finish: the migration can be run again
        migrations.RunSQL("SET LOCAL lock_timeout = '10s'", migrations.RunSQL.noop),
        migrations.AddField(
            model_name="item",
            name="nb_direct_accesses",
            field=models.IntegerField(default=0, editable=False),
        ),
        migrations.AddConstraint(
            model_name="item",
            constraint=core.triggers.ReadOnlyField(
                field="nb_direct_accesses", name="item_nb_direct_accesses_read_only"
            ),
        ),
        migrations.AddConstraint(
            model_name="itemaccess",
            constraint=core.triggers.CountRelatedRows(
                count_field="nb_direct_accesses", foreign_key="item", name="item_access_count"
            ),
        ),
    ]
