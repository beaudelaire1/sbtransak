"""Garde-fous PostgreSQL réutilisables dans les migrations (ARCHITECTURE.md §7.3)."""

from django.db import migrations

FORBID_CHANGE_FUNCTION = """
CREATE OR REPLACE FUNCTION core_forbid_change() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Table % en ajout seul : % interdit', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql;
"""


def append_only(table: str) -> migrations.RunSQL:
    """Interdit UPDATE et DELETE sur `table` (trigger d'ajout seul)."""
    name = f"{table}_append_only"
    return migrations.RunSQL(
        sql=f"CREATE TRIGGER {name} BEFORE UPDATE OR DELETE ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION core_forbid_change();",
        reverse_sql=f"DROP TRIGGER IF EXISTS {name} ON {table};",
    )
