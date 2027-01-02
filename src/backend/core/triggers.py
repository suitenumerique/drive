"""
Postgres triggers declared on the models, like their constraints.

Declared in Meta.constraints, they are created and dropped by the migrations that
makemigrations writes for them (AddConstraint, RemoveConstraint), and every table or
column name they use is read from the models.
"""

from django.db import DEFAULT_DB_ALIAS, models


class Trigger(models.BaseConstraint):
    """
    Base class of the triggers: sql_create and sql_remove, filled with the quoted names
    _names() reads from the models, create and drop them. The database applies them to
    every write: there is nothing to check in model validation.
    """

    sql_create = sql_remove = None

    def _names(self, model, schema_editor):
        raise NotImplementedError("This method must be implemented by a subclass.")

    def create_sql(self, model, schema_editor):
        return self.sql_create.format(**self._names(model, schema_editor))

    def remove_sql(self, model, schema_editor):
        return self.sql_remove.format(**self._names(model, schema_editor))

    def __eq__(self, other):
        if isinstance(other, Trigger):
            return self.deconstruct() == other.deconstruct()
        return super().__eq__(other)

    def __hash__(self):
        return hash(repr(self.deconstruct()))

    def constraint_sql(self, model, schema_editor):
        # A trigger cannot be part of the CREATE TABLE statement: create it after
        schema_editor.deferred_sql.append(self.create_sql(model, schema_editor))

    def validate(self, model, instance, exclude=None, using=DEFAULT_DB_ALIAS):
        """Nothing to check in Python, see the class."""


class CountRelatedRows(Trigger):
    """
    Keep on the rows a foreign key points to the number of rows pointing to each: the
    `count_field` of the model of `foreign_key` counts the rows of the model declaring this
    trigger.

    Statement level triggers update each counted row once per statement, whatever the
    number of rows the statement inserts, deletes or moves to another row, in the
    transaction of that statement. They cover every way of writing the rows: saves, bulk
    creates, bulk deletes, cascades, QuerySet.update() or raw SQL.
    """

    # Transition tables cannot be used by a trigger on several events: one each. Each
    # locks the rows it counts in the order of their keys before updating them, so that
    # concurrent statements counting on the same rows wait for each other, never deadlock
    sql_create = """
        CREATE FUNCTION {insert}() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM FROM {counted}
            WHERE {counted_key} IN (SELECT {foreign_key} FROM new_rows)
            ORDER BY {counted_key} FOR NO KEY UPDATE;
            UPDATE {counted} SET {count} = {counted}.{count} + added.total
            FROM (
                SELECT {foreign_key}, count(*) AS total FROM new_rows GROUP BY {foreign_key}
            ) AS added
            WHERE {counted}.{counted_key} = added.{foreign_key};
            RETURN NULL;
        END;
        $$;
        CREATE TRIGGER {insert} AFTER INSERT ON {rows}
        REFERENCING NEW TABLE AS new_rows
        FOR EACH STATEMENT EXECUTE FUNCTION {insert}();

        CREATE FUNCTION {delete}() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM FROM {counted}
            WHERE {counted_key} IN (SELECT {foreign_key} FROM old_rows)
            ORDER BY {counted_key} FOR NO KEY UPDATE;
            UPDATE {counted} SET {count} = {counted}.{count} - removed.total
            FROM (
                SELECT {foreign_key}, count(*) AS total FROM old_rows GROUP BY {foreign_key}
            ) AS removed
            WHERE {counted}.{counted_key} = removed.{foreign_key};
            RETURN NULL;
        END;
        $$;
        CREATE TRIGGER {delete} AFTER DELETE ON {rows}
        REFERENCING OLD TABLE AS old_rows
        FOR EACH STATEMENT EXECUTE FUNCTION {delete}();

        CREATE FUNCTION {update}() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM FROM {counted}
            WHERE {counted_key} IN (
                SELECT old_rows.{foreign_key} FROM old_rows
                JOIN new_rows ON new_rows.{row_pk} = old_rows.{row_pk}
                WHERE new_rows.{foreign_key} IS DISTINCT FROM old_rows.{foreign_key}
                UNION
                SELECT new_rows.{foreign_key} FROM old_rows
                JOIN new_rows ON new_rows.{row_pk} = old_rows.{row_pk}
                WHERE new_rows.{foreign_key} IS DISTINCT FROM old_rows.{foreign_key}
            )
            ORDER BY {counted_key} FOR NO KEY UPDATE;
            UPDATE {counted} SET {count} = {counted}.{count} + moved.total
            FROM (
                SELECT key, sum(delta) AS total
                FROM old_rows JOIN new_rows ON new_rows.{row_pk} = old_rows.{row_pk},
                LATERAL (
                    VALUES (old_rows.{foreign_key}, -1), (new_rows.{foreign_key}, 1)
                ) AS changes (key, delta)
                WHERE new_rows.{foreign_key} IS DISTINCT FROM old_rows.{foreign_key}
                GROUP BY key
            ) AS moved
            WHERE {counted}.{counted_key} = moved.key;
            RETURN NULL;
        END;
        $$;
        CREATE TRIGGER {update} AFTER UPDATE ON {rows}
        REFERENCING OLD TABLE AS old_rows NEW TABLE AS new_rows
        FOR EACH STATEMENT EXECUTE FUNCTION {update}();
        """

    sql_remove = """
        DROP TRIGGER {insert} ON {rows};
        DROP TRIGGER {delete} ON {rows};
        DROP TRIGGER {update} ON {rows};
        DROP FUNCTION {insert}();
        DROP FUNCTION {delete}();
        DROP FUNCTION {update}();
        """

    def __init__(self, *, name, foreign_key, count_field):
        super().__init__(name=name)
        self.foreign_key = foreign_key
        self.count_field = count_field

    def _names(self, model, schema_editor):
        """The quoted names of the tables and columns involved, read from the models."""
        quote = schema_editor.quote_name
        rows = model._meta  # noqa: SLF001
        foreign_key = rows.get_field(self.foreign_key)
        counted = foreign_key.related_model._meta  # noqa: SLF001
        return {
            "rows": quote(rows.db_table),
            "row_pk": quote(rows.pk.column),
            "foreign_key": quote(foreign_key.column),
            "counted": quote(counted.db_table),
            "counted_key": quote(foreign_key.target_field.column),
            "count": quote(counted.get_field(self.count_field).column),
            "insert": quote(f"{self.name}_insert"),
            "delete": quote(f"{self.name}_delete"),
            "update": quote(f"{self.name}_update"),
        }

    def deconstruct(self):
        path, args, kwargs = super().deconstruct()
        kwargs["foreign_key"] = self.foreign_key
        kwargs["count_field"] = self.count_field
        return path, args, kwargs


class ReadOnlyField(Trigger):
    """
    Make a field read only for the application: whatever the application writes to it is
    ignored, as if the field were left out, and a new row gets its default.

    Only other triggers, such as CountRelatedRows, change it, and the transactions that
    opt in with allow_writes(), to fill it for instance. Model.save() writes every field
    and would otherwise overwrite the value with the one loaded before it changed.
    """

    # Writes from other triggers are made from within them: at a depth of 2 here
    sql_create = """
        CREATE FUNCTION {trigger}() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF pg_trigger_depth() < 2
                AND current_setting({setting}, true) IS DISTINCT FROM 'on'
            THEN
                IF TG_OP = 'INSERT' THEN
                    NEW.{column} := {default};
                ELSE
                    NEW.{column} := OLD.{column};
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER {trigger} BEFORE INSERT OR UPDATE OF {column} ON {table}
        FOR EACH ROW EXECUTE FUNCTION {trigger}();
        """

    sql_remove = """
        DROP TRIGGER {trigger} ON {table};
        DROP FUNCTION {trigger}();
        """

    def __init__(self, *, name, field):
        super().__init__(name=name)
        self.field = field

    @staticmethod
    def setting(model, field):
        """The setting that lets a transaction write the field, see allow_writes."""
        opts = model._meta  # noqa: SLF001
        return f"drive.{opts.db_table}_{opts.get_field(field).column}_writable"

    @classmethod
    def allow_writes(cls, cursor, model, field):
        """Let the current transaction write the field."""
        cursor.execute("SELECT set_config(%s, 'on', true)", [cls.setting(model, field)])

    def _names(self, model, schema_editor):
        opts = model._meta  # noqa: SLF001
        field = opts.get_field(self.field)
        return {
            "table": schema_editor.quote_name(opts.db_table),
            "column": schema_editor.quote_name(field.column),
            "default": schema_editor.quote_value(field.get_default()),
            "setting": schema_editor.quote_value(self.setting(model, self.field)),
            "trigger": schema_editor.quote_name(self.name),
        }

    def deconstruct(self):
        path, args, kwargs = super().deconstruct()
        kwargs["field"] = self.field
        return path, args, kwargs
