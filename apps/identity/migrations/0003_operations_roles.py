"""Rattache aux rôles les permissions d'exploitation du noyau (supervision, relance d'événements).

La migration vit dans identity : core est la couche la plus basse et n'importe aucun module.
"""

from django.db import migrations

from apps.identity.roles import sync_role_permissions


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["core"])


class Migration(migrations.Migration):
    dependencies = [("identity", "0002_roles"), ("core", "0005_alter_outboxevent_options")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
