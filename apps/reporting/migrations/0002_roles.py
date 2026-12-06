"""Permissions du pilotage attribuées aux rôles (SPEC §11, PERMISSIONS.md)."""

from django.db import migrations

from apps.identity.api import sync_role_permissions


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["reporting"])


class Migration(migrations.Migration):
    dependencies = [("reporting", "0001_kpi_snapshots"), ("identity", "0003_operations_roles")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
