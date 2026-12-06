"""Historique des prospects en ajout seul ; permission `crm.manage_leads` attribuée aux rôles."""

from django.db import migrations

from apps.core.db import append_only
from apps.identity.api import sync_role_permissions


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["crm"])


class Migration(migrations.Migration):
    dependencies = [("crm", "0004_leads_followups"), ("identity", "0003_operations_roles")]

    operations = [
        append_only("crm_leadstatuschange"),
        append_only("crm_followupstatuschange"),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
