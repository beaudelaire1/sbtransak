"""Extensions PostgreSQL, configuration de recherche et triggers d'ajout seul."""

from django.contrib.postgres.operations import TrigramExtension, UnaccentExtension
from django.db import migrations

from apps.core.db import FORBID_CHANGE_FUNCTION, append_only


class Migration(migrations.Migration):
    dependencies = [("core", "0002_initial")]

    operations = [
        TrigramExtension(),
        UnaccentExtension(),
        migrations.RunSQL(
            sql="""
            CREATE TEXT SEARCH CONFIGURATION french_unaccent (COPY = french);
            ALTER TEXT SEARCH CONFIGURATION french_unaccent
                ALTER MAPPING FOR hword, hword_part, word WITH unaccent, french_stem;
            """,
            reverse_sql="DROP TEXT SEARCH CONFIGURATION IF EXISTS french_unaccent;",
        ),
        migrations.RunSQL(sql=FORBID_CHANGE_FUNCTION, reverse_sql="DROP FUNCTION IF EXISTS core_forbid_change();"),
        append_only("core_auditentry"),
        append_only("core_accesslogentry"),
        append_only("core_decisiongatestatuschange"),
    ]
