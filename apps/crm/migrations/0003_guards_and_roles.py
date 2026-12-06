"""Historique des demandes en ajout seul ; permissions CRM attribuées aux rôles."""

from django.db import migrations

from apps.core.db import append_only
from apps.identity.api import sync_role_permissions


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["crm"])


class Migration(migrations.Migration):
    dependencies = [
        ("crm", "0002_initial"),
        ("core", "0003_extensions_and_guards"),
        ("identity", "0002_roles"),
    ]

    operations = [
        append_only("crm_inquirystatuschange"),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
