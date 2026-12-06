"""Versions légales figées après publication (CNT-01), documents et vitrines initiaux, rôles."""

from django.db import migrations

from apps.identity.api import sync_role_permissions

FREEZE = """
CREATE OR REPLACE FUNCTION content_freeze_published_version() RETURNS trigger AS $$
BEGIN
    IF OLD.published_at IS NOT NULL THEN
        RAISE EXCEPTION 'Version publiée figée : % interdit', TG_OP
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER content_legal_version_frozen BEFORE UPDATE OR DELETE ON content_legaldocumentversion
FOR EACH ROW EXECUTE FUNCTION content_freeze_published_version();
"""
UNFREEZE = """
DROP TRIGGER IF EXISTS content_legal_version_frozen ON content_legaldocumentversion;
DROP FUNCTION IF EXISTS content_freeze_published_version();
"""

TODO = "[à compléter]"
DRAFTS = {
    "LEGAL_NOTICE": f"""## Éditeur du site
SB Transak Guyane, {TODO} (forme juridique), au capital de {TODO} euros.
SIREN : {TODO}. Siège : {TODO}, Guyane.
Directeur de la publication : {TODO}.
Contact : voir la page Contact.

## Hébergement
Netcup GmbH, Daimlerstraße 25, 76185 Karlsruhe, Allemagne.

## Propriété intellectuelle
Les textes, photographies et marques présents sur ce site sont protégés. Toute reproduction sans autorisation est interdite.

## Document à valider
Ce texte est un modèle. Il doit être complété et validé par SB Transak et son conseil avant publication.""",
    "PRIVACY": f"""## Responsable du traitement
SB Transak Guyane, {TODO}.

## Données collectées
- Formulaires de demande : nom, prénom, téléphone, e-mail, message.
- Compte client : identité, adresses, historique des commandes et factures.
- Journaux techniques de sécurité.

## Finalités et bases légales
- Répondre à vos demandes : mesures précontractuelles.
- Gérer vos commandes et factures : contrat et obligations légales.
- Prospection : uniquement avec votre consentement.

## Durées de conservation
{TODO} (à valider par un juriste, voir SPEC §13.5).

## Vos droits
Accès, rectification, effacement, opposition, limitation et portabilité. Réclamation possible auprès de la CNIL.

## Document à valider
Ce texte est un modèle à faire valider par un juriste avant publication.""",
    "CGV": f"""## Objet
Les présentes conditions régissent les ventes de véhicules et de pièces détachées conclues par SB Transak Guyane.

## Prix
Les prix sont indiqués en euros, toutes taxes comprises, selon la fiscalité applicable en Guyane.

## Commande et paiement
{TODO}

## Retrait et livraison
{TODO}

## Garanties légales
Garantie légale de conformité et garantie des vices cachés, dans les conditions prévues par la loi.

## Droit de rétractation
{TODO}

## Document à valider
Ce texte est un modèle. Il doit être validé juridiquement avant publication (verrou D-01).""",
    "COOKIES": """## Cookies utilisés
Ce site n'utilise que les cookies nécessaires à son fonctionnement : session, sécurité (CSRF) et préférences de consentement.

## Mesure d'audience
Aucun outil de mesure d'audience ou de publicité n'est installé.

## Document à valider
Ce texte doit être relu avant publication.""",
}


def seed(apps, schema_editor):
    LegalDocument = apps.get_model("content", "LegalDocument")
    Version = apps.get_model("content", "LegalDocumentVersion")
    Showcase = apps.get_model("content", "Showcase")
    for kind, body in DRAFTS.items():
        doc, created = LegalDocument.objects.get_or_create(kind=kind)
        if created:
            Version.objects.create(document=doc, version_no=1, body=body, change_summary="Modèle initial")
    for slot in ("FEATURED_VEHICLES", "POPULAR_PARTS"):
        Showcase.objects.get_or_create(slot=slot, defaults={"mode": "COMPUTED"})
    sync_role_permissions(apps, ["content"])


class Migration(migrations.Migration):
    dependencies = [("content", "0001_initial"), ("identity", "0003_operations_roles")]

    operations = [
        migrations.RunSQL(FREEZE, UNFREEZE),
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
