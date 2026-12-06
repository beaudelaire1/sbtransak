"""Version de devis envoyée figée (SAL-03), prix d'une commande confirmée figés (BR-02, BR-03),
historiques en ajout seul, permissions des ventes attribuées aux rôles."""

from django.db import migrations

from apps.core.db import append_only
from apps.identity.api import sync_role_permissions

GUARDS = """
CREATE OR REPLACE FUNCTION sales_forbid_frozen_version() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'FROZEN' THEN
        RAISE EXCEPTION 'Version de devis envoyée : modification interdite (SAL-03).' USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION sales_forbid_frozen_quote_line() RETURNS trigger AS $$
DECLARE vid uuid;
BEGIN
    IF TG_OP = 'DELETE' THEN vid := OLD.version_id; ELSE vid := NEW.version_id; END IF;
    IF EXISTS (SELECT 1 FROM sales_quoteversion WHERE id = vid AND status = 'FROZEN') THEN
        RAISE EXCEPTION 'Version de devis envoyée : modification interdite (SAL-03).' USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION sales_forbid_locked_order_line() RETURNS trigger AS $$
DECLARE oid uuid; st text;
BEGIN
    IF TG_OP = 'DELETE' THEN oid := OLD.order_id; ELSE oid := NEW.order_id; END IF;
    SELECT status INTO st FROM sales_order WHERE id = oid;
    IF st IS NULL OR st = 'DRAFT' THEN
        IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END IF;
    IF TG_OP <> 'UPDATE' OR NEW.product_id <> OLD.product_id OR NEW.quantity <> OLD.quantity
       OR NEW.unit_price <> OLD.unit_price OR NEW.discount_amount <> OLD.discount_amount
       OR NEW.tax_rate <> OLD.tax_rate OR NEW.line_total <> OLD.line_total THEN
        RAISE EXCEPTION 'Commande confirmée : lignes et prix figés (BR-03).' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER sales_quoteversion_frozen BEFORE UPDATE OR DELETE ON sales_quoteversion
    FOR EACH ROW EXECUTE FUNCTION sales_forbid_frozen_version();
CREATE TRIGGER sales_quoteline_frozen BEFORE INSERT OR UPDATE OR DELETE ON sales_quoteline
    FOR EACH ROW EXECUTE FUNCTION sales_forbid_frozen_quote_line();
CREATE TRIGGER sales_orderline_locked BEFORE INSERT OR UPDATE OR DELETE ON sales_orderline
    FOR EACH ROW EXECUTE FUNCTION sales_forbid_locked_order_line();
"""

UNGUARD = """
DROP TRIGGER IF EXISTS sales_quoteversion_frozen ON sales_quoteversion;
DROP TRIGGER IF EXISTS sales_quoteline_frozen ON sales_quoteline;
DROP TRIGGER IF EXISTS sales_orderline_locked ON sales_orderline;
DROP FUNCTION IF EXISTS sales_forbid_frozen_version();
DROP FUNCTION IF EXISTS sales_forbid_frozen_quote_line();
DROP FUNCTION IF EXISTS sales_forbid_locked_order_line();
"""


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["sales"])


class Migration(migrations.Migration):
    dependencies = [("sales", "0001_initial"), ("identity", "0003_operations_roles")]

    operations = [
        migrations.RunSQL(GUARDS, UNGUARD),
        append_only("sales_quotestatuschange"),
        append_only("sales_orderstatuschange"),
        append_only("sales_fulfillmentstatuschange"),
        append_only("sales_customerreturnstatuschange"),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
