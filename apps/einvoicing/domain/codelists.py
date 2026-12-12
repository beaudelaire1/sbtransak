"""Listes de codes réglementaires de la facture électronique (seule source de ces chaînes).

- `VATCategory` : UNTDID 5305, catégories de TVA EN 16931.
- `VATEX_REASON_CODES` : motifs d'exonération (liste CEF eInvoicing, extrait utile).
- `UN_UNIT_CODES` : unités UN/ECE Recommandation 20 (extrait utile).
- `InvoiceTypeCode` : UNTDID 1001 (extrait utile).
- `LifecycleState` : états du cycle de vie côté plateforme agréée.

Reprises du studio, sans les listes propres à sa clientèle (formes juridiques).
"""

from __future__ import annotations

from django.db import models


class VATCategory(models.TextChoices):
    STANDARD = "S", "Taux normal"
    ZERO = "Z", "Taux zéro"
    EXEMPT = "E", "Exonéré"
    REVERSE_CHARGE = "AE", "Autoliquidation"
    INTRA_EU = "K", "Livraison intracommunautaire exonérée"
    EXPORT_OUTSIDE_EU = "G", "Exportation hors UE"
    OUT_OF_SCOPE = "O", "Hors champ de la TVA"
    CANARY_ISLANDS = "L", "IGIC (îles Canaries)"
    CEUTA_MELILLA = "M", "IPSI (Ceuta et Melilla)"


VATEX_REASON_CODES: dict[str, str] = {
    "VATEX-EU-79-C": "Franchise en base de TVA (art. 293 B du CGI)",
    "VATEX-EU-AE": "Autoliquidation par le preneur",
    "VATEX-EU-IC": "Livraison intracommunautaire (art. 138 de la directive 2006/112/CE)",
    "VATEX-EU-G": "Exportation hors UE (art. 146 de la directive 2006/112/CE)",
    "VATEX-EU-132": "Exonération (art. 132 de la directive 2006/112/CE)",
    "VATEX-EU-143": "Importation exonérée (art. 143 de la directive 2006/112/CE)",
    "VATEX-EU-O": "Hors champ d'application de la TVA",
}

UN_UNIT_CODES: dict[str, str] = {
    "C62": "Unité",
    "H87": "Pièce",
    "SET": "Jeu",
    "LS": "Forfait",
    "HUR": "Heure",
    "DAY": "Jour",
    "KGM": "Kilogramme",
    "LTR": "Litre",
    "MTR": "Mètre",
}


class InvoiceTypeCode(models.TextChoices):
    COMMERCIAL_INVOICE = "380", "Facture"
    CREDIT_NOTE = "381", "Avoir"
    CORRECTED_INVOICE = "384", "Facture rectificative"
    PREPAYMENT_INVOICE = "386", "Facture d'acompte"


class LifecycleState(models.TextChoices):
    ISSUED = "ISSUED", "Émise"
    NOT_TRANSMITTED = "NOT_TRANSMITTED", "Non transmise (aucune plateforme)"
    SUBMITTED = "SUBMITTED", "Déposée sur la plateforme"
    QUEUED = "QUEUED", "En file d'attente"
    SENT = "SENT", "Transmise au destinataire"
    DELIVERED = "DELIVERED", "Reçue par le destinataire"
    APPROVED = "APPROVED", "Approuvée"
    REJECTED = "REJECTED", "Refusée"
    DISPUTED = "DISPUTED", "En litige"
    PAID = "PAID", "Encaissée"
    CANCELLED = "CANCELLED", "Annulée"
    FAILED = "FAILED", "Échec de dépôt"


# États DGFiP (CDAR) et états des plateformes ramenés aux états internes.
PDP_STATE_MAP: dict[str, str] = {
    "DEPOSEE": "SUBMITTED",
    "DEPOSITED": "SUBMITTED",
    "SUBMITTED": "SUBMITTED",
    "QUEUED": "QUEUED",
    "SENT": "SENT",
    "RECUE": "DELIVERED",
    "RECEIVED": "DELIVERED",
    "DELIVERED": "DELIVERED",
    "APPROUVEE": "APPROVED",
    "APPROVED": "APPROVED",
    "REFUSEE": "REJECTED",
    "REJECTED": "REJECTED",
    "DISPUTED": "DISPUTED",
    "ENCAISSEE": "PAID",
    "PAID": "PAID",
    "CANCELLED": "CANCELLED",
}


def normalize_pdp_state(state: str) -> str:
    """État de plateforme → `LifecycleState`, ou "" s'il est inconnu."""
    return PDP_STATE_MAP.get((state or "").strip().upper(), "")
