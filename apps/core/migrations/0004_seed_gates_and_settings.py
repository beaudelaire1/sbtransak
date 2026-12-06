"""Données initiales : verrous D-01 à D-21 (SPEC §4) et paramètres métier."""

from django.db import migrations

from apps.core.domain.gates import GATES


def seed(apps, schema_editor):
    DecisionGate = apps.get_model("core", "DecisionGate")
    BusinessSettings = apps.get_model("core", "BusinessSettings")
    for code, subject, question, default in GATES:
        DecisionGate.objects.get_or_create(
            code=code, defaults={"subject": subject, "question": question, "default_behaviour": default}
        )
    BusinessSettings.objects.get_or_create(singleton=True)


class Migration(migrations.Migration):
    dependencies = [("core", "0003_extensions_and_guards")]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
