"""Réception validée figée (PRC-07), historiques en ajout seul, permissions des achats attribuées aux rôles."""

from django.db import migrations

from apps.core.db import append_only
from apps.identity.api import sync_role_permissions

FROZEN_RECEIPT = """
CREATE OR REPLACE FUNCTION procurement_forbid_posted_receipt() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'POSTED' THEN
        RAISE EXCEPTION 'Réception validée : modification interdite (PRC-07).' USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION procurement_forbid_posted_child() RETURNS trigger AS $$
DECLARE rid uuid;
BEGIN
    IF TG_OP = 'DELETE' THEN rid := OLD.receipt_id; ELSE rid := NEW.receipt_id; END IF;
    IF EXISTS (SELECT 1 FROM procurement_goodsreceipt WHERE id = rid AND status = 'POSTED') THEN
        RAISE EXCEPTION 'Réception validée : modification interdite (PRC-07).' USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER procurement_goodsreceipt_frozen BEFORE UPDATE OR DELETE ON procurement_goodsreceipt
    FOR EACH ROW EXECUTE FUNCTION procurement_forbid_posted_receipt();
CREATE TRIGGER procurement_goodsreceiptline_frozen BEFORE INSERT OR UPDATE OR DELETE ON procurement_goodsreceiptline
    FOR EACH ROW EXECUTE FUNCTION procurement_forbid_posted_child();
CREATE TRIGGER procurement_landedcost_frozen BEFORE INSERT OR UPDATE OR DELETE ON procurement_landedcost
    FOR EACH ROW EXECUTE FUNCTION procurement_forbid_posted_child();
"""

UNFREEZE = """
DROP TRIGGER IF EXISTS procurement_goodsreceipt_frozen ON procurement_goodsreceipt;
DROP TRIGGER IF EXISTS procurement_goodsreceiptline_frozen ON procurement_goodsreceiptline;
DROP TRIGGER IF EXISTS procurement_landedcost_frozen ON procurement_landedcost;
DROP FUNCTION IF EXISTS procurement_forbid_posted_receipt();
DROP FUNCTION IF EXISTS procurement_forbid_posted_child();
"""


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["procurement"])


class Migration(migrations.Migration):
    dependencies = [("procurement", "0001_initial"), ("identity", "0003_operations_roles")]

    operations = [
        migrations.RunSQL(FROZEN_RECEIPT, UNFREEZE),
        append_only("procurement_purchaseorderstatuschange"),
        append_only("procurement_goodsreceiptstatuschange"),
        append_only("procurement_supplierreturn"),
        append_only("procurement_supplierreturnline"),
        append_only("procurement_directpurchase"),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
