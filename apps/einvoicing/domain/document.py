"""Document figé transmis par la facturation : tout ce qu'il faut pour le XML, rien de plus.

`billing` construit un `EInvoice` à partir de la facture et de ses instantanés au moment de l'émission ;
`einvoicing` n'importe jamais les modèles de facturation (couche inférieure, ARCHITECTURE §4.2).
Montants en `Decimal`, au centime. Les montants d'un avoir sont positifs (le type 381 porte le sens).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from uuid import UUID

_POSTCODE_CITY = re.compile(r"^(?P<postcode>\d{5})\s+(?P<city>.+)$")
_COUNTRIES = {
    "france": "FR",
    "guyane": "FR",
    "guyane française": "FR",
    "martinique": "FR",
    "guadeloupe": "FR",
    "la réunion": "FR",
    "mayotte": "FR",
    "belgique": "BE",
    "suisse": "CH",
    "brésil": "BR",
    "suriname": "SR",
}


@dataclass(frozen=True, slots=True)
class PostalAddress:
    line_one: str = ""
    line_two: str = ""
    postcode: str = ""
    city: str = ""
    country_code: str = "FR"

    @classmethod
    def from_lines(cls, lines: list[str] | tuple[str, ...]) -> PostalAddress:
        """Adresse structurée à partir des lignes figées (« 97300 Cayenne », pays éventuel)."""
        free: list[str] = []
        postcode = city = ""
        country = "FR"
        for raw in lines or ():
            line = (raw or "").strip()
            if not line:
                continue
            match = _POSTCODE_CITY.match(line)
            if match and not postcode:
                postcode, city = match["postcode"], match["city"].strip()
            elif line.lower() in _COUNTRIES:
                country = _COUNTRIES[line.lower()]
            else:
                free.append(line)
        return cls(
            line_one=free[0] if free else "",
            line_two=", ".join(free[1:]),
            postcode=postcode,
            city=city,
            country_code=country,
        )


@dataclass(frozen=True, slots=True)
class TradeParty:
    name: str
    address: PostalAddress
    siret: str = ""
    vat_number: str = ""
    email: str = ""
    trade_name: str = ""

    @property
    def siren(self) -> str:
        digits = re.sub(r"\D", "", self.siret or "")
        return digits[:9] if len(digits) >= 9 else ""


@dataclass(frozen=True, slots=True)
class EInvoiceLine:
    description: str
    quantity: Decimal
    unit_price: Decimal  # BT-146, prix unitaire HT avant remise
    net_amount: Decimal  # BT-131, quantité × prix − remise
    tax_rate: Decimal  # BT-152, en %
    tax_amount: Decimal
    discount_amount: Decimal = Decimal("0")  # BT-136, remise de ligne
    seller_reference: str = ""  # BT-155
    unit_code: str = "C62"


@dataclass(frozen=True, slots=True)
class EInvoice:
    invoice_id: UUID
    number: str  # BT-1
    type_code: str  # BT-3 : 380, 381, 386
    issue_date: date  # BT-2
    seller: TradeParty
    buyer: TradeParty
    lines: tuple[EInvoiceLine, ...]
    tax_total: Decimal  # BT-110
    grand_total: Decimal  # BT-112
    prepaid_amount: Decimal = Decimal("0")  # BT-113 (acomptes déduits)
    due_date: date | None = None  # BT-9
    payment_terms: str = ""  # BT-20
    tax_exemption_text: str = ""  # mention réglée en Paramètres, pour BT-120
    notes: tuple[str, ...] = field(default_factory=tuple)  # BT-22
    order_reference: str = ""  # BT-14
    preceding_invoice_number: str = ""  # BT-25 (avoir)
    preceding_invoice_date: date | None = None  # BT-26
    currency: str = "EUR"  # BT-5
