"""Identité du vendeur figée au registre (REG-02). La liste exacte des mentions reste à valider (§15.2)."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from apps.core.errors import BusinessRuleViolation

DOCUMENT_TYPES = {
    "ID_CARD": "Carte nationale d'identité",
    "PASSPORT": "Passeport",
    "RESIDENCE_PERMIT": "Titre de séjour",
    "DRIVING_LICENCE": "Permis de conduire",
}


@dataclass(frozen=True, slots=True)
class SellerIdentity:
    kind: str  # PERSON | ORGANIZATION
    name: str
    address: str = ""
    birth_date: str = ""
    birth_place: str = ""
    document_type: str = ""
    document_number: str = ""
    document_issued_at: str = ""
    document_issued_by: str = ""
    siret: str = ""

    @property
    def document_label(self) -> str:
        return DOCUMENT_TYPES.get(self.document_type, self.document_type)

    def as_dict(self) -> dict:
        return asdict(self)


def validate(identity: SellerIdentity) -> SellerIdentity:
    """Particulier : pièce d'identité. Société : nom, plus SIRET ou adresse."""
    if not identity.name.strip():
        raise BusinessRuleViolation("seller_name", "Le nom du vendeur est obligatoire.", field="seller_name")
    if identity.kind == "PERSON":
        missing = [
            label
            for label, value in (
                ("adresse", identity.address),
                ("type de pièce d'identité", identity.document_type),
                ("numéro de pièce d'identité", identity.document_number),
            )
            if not value.strip()
        ]
        if identity.document_type and identity.document_type not in DOCUMENT_TYPES:
            raise BusinessRuleViolation(
                "document_type", "Type de pièce d'identité inconnu.", field="document_type"
            )
        if missing:
            raise BusinessRuleViolation(
                "seller_identity",
                f"Registre : {', '.join(missing)} du vendeur obligatoire(s).",
                field="document_number",
            )
    elif identity.kind == "ORGANIZATION":
        if not (identity.siret.strip() or identity.address.strip()):
            raise BusinessRuleViolation(
                "seller_identity", "Registre : SIRET ou adresse du fournisseur obligatoire."
            )
    else:
        raise BusinessRuleViolation("seller_kind", "Type de vendeur inconnu.")
    return identity
