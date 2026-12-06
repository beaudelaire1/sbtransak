"""Consentements et justificatifs en ajout seul ; permissions des clients attribuées aux rôles."""

from django.db import migrations

from apps.core.db import append_only
from apps.identity.api import sync_role_permissions


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["parties"])


class Migration(migrations.Migration):
    dependencies = [("parties", "0002_customers"), ("identity", "0003_operations_roles")]

    operations = [
        append_only("parties_consent"),
        append_only("parties_identityrecord"),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
