"""Registre en ajout seul (BR-61), traces de consultation jamais modifiées (REG-05), rôles."""

from django.db import migrations

from apps.core.db import append_only
from apps.identity.api import sync_role_permissions


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["registry"])


class Migration(migrations.Migration):
    dependencies = [("registry", "0001_initial"), ("identity", "0003_operations_roles")]

    operations = [
        append_only("registry_registerentry"),
        # Les traces ne sont jamais modifiées ; seule la purge annuelle les supprime.
        migrations.RunSQL(
            "CREATE TRIGGER registry_registeraccess_no_update BEFORE UPDATE ON registry_registeraccess "
            "FOR EACH ROW EXECUTE FUNCTION core_forbid_change();",
            "DROP TRIGGER IF EXISTS registry_registeraccess_no_update ON registry_registeraccess;",
        ),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
