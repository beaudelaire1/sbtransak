"""Rôles collaborateurs (groupes) et permissions des modules core et identity."""

from django.db import migrations

from apps.identity.roles import sync_role_permissions


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["core", "identity"])


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0001_initial"),
        ("core", "0004_seed_gates_and_settings"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
