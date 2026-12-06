"""Facture émise immuable (BR-51), lignes figées, règlements et affectations en ajout seul (BIL-08),
permissions de la facturation attribuées aux rôles."""

from django.db import migrations

from apps.core.db import append_only
from apps.identity.api import sync_role_permissions

GUARDS = """
CREATE OR REPLACE FUNCTION billing_forbid_issued_invoice() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'DRAFT' THEN RETURN OLD; END IF;
        RAISE EXCEPTION 'Facture émise ou abandonnée : suppression interdite (BR-51).' USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status = 'ISSUED' OR OLD.status = 'DISCARDED' THEN
        RAISE EXCEPTION 'Facture émise : modification interdite, passez par un avoir (BR-51).'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION billing_forbid_issued_invoice_line() RETURNS trigger AS $$
DECLARE iid uuid;
BEGIN
    IF TG_OP = 'DELETE' THEN iid := OLD.invoice_id; ELSE iid := NEW.invoice_id; END IF;
    IF EXISTS (SELECT 1 FROM billing_invoice WHERE id = iid AND status <> 'DRAFT') THEN
        RAISE EXCEPTION 'Facture émise : lignes figées (BR-51).' USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER billing_invoice_sealed BEFORE UPDATE OR DELETE ON billing_invoice
    FOR EACH ROW EXECUTE FUNCTION billing_forbid_issued_invoice();
CREATE TRIGGER billing_invoiceline_sealed BEFORE INSERT OR UPDATE OR DELETE ON billing_invoiceline
    FOR EACH ROW EXECUTE FUNCTION billing_forbid_issued_invoice_line();
"""

UNGUARD = """
DROP TRIGGER IF EXISTS billing_invoice_sealed ON billing_invoice;
DROP TRIGGER IF EXISTS billing_invoiceline_sealed ON billing_invoiceline;
DROP FUNCTION IF EXISTS billing_forbid_issued_invoice();
DROP FUNCTION IF EXISTS billing_forbid_issued_invoice_line();
"""


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["billing"])


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_initial"), ("sales", "0002_guards_and_roles")]

    operations = [
        migrations.RunSQL(GUARDS, UNGUARD),
        append_only("billing_invoicestatuschange"),
        append_only("billing_payment"),
        append_only("billing_paymentallocation"),
        append_only("billing_refund"),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
