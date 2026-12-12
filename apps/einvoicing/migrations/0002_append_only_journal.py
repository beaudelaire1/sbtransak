"""Journal de cycle de vie en ajout seul : UPDATE et DELETE refusés par PostgreSQL."""

from django.db import migrations

from apps.core.db import append_only


class Migration(migrations.Migration):
    dependencies = [("einvoicing", "0001_initial")]

    operations = [append_only("einvoicing_lifecycleevent")]
