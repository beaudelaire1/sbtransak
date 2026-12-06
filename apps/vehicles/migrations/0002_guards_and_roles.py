"""Garde-fous en base et permissions des rôles (SPEC §11, ARCHITECTURE §7.3)."""

from django.db import migrations

from apps.core.db import append_only
from apps.identity.api import sync_role_permissions


def COMPOSITE(table: str, kind: str) -> migrations.RunSQL:  # noqa: N802
    """Clé composite (product_id, product_kind) → catalog_product(id, kind) : impose le type (CAT-02)."""
    name = f"{table}_product_kind_fk"
    return migrations.RunSQL(
        sql=f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY (product_id, product_kind) "
        "REFERENCES catalog_product (id, kind) DEFERRABLE INITIALLY DEFERRED;",
        reverse_sql=f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name};",
    )


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["vehicles"])


class Migration(migrations.Migration):
    dependencies = [("vehicles", "0001_initial"), ("catalog", "0002_guards_and_roles"), ("core", "0003_extensions_and_guards")]

    operations = [
        append_only("vehicles_vehiclestatuschange"),
        COMPOSITE("vehicles_vehicle", "VEHICLE"),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
