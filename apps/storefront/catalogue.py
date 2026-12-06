"""Composition du catalogue public : véhicules, pièces, disponibilités, recherche (SPEC §5.13).

`storefront` assemble les façades : il lit `vehicles`, `parts`, `catalog` et `inventory`
sans qu'aucun de ces modules ne dépende des autres (ARCHITECTURE §4.2).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from uuid import UUID

from django.http import QueryDict

from apps.autodata import api as autodata
from apps.catalog import api as catalog
from apps.content import api as content
from apps.inventory import api as inventory
from apps.parts import api as parts
from apps.vehicles import api as vehicles

SESSION_VEHICLE = "storefront.vehicle_configuration"  # PRT-07 : sélecteur mémorisé pour la session


def _int(value: str | None, *, low: int = 0, high: int = 10_000_000) -> int | None:
    try:
        n = int(str(value).replace(" ", ""))
    except TypeError, ValueError:
        return None
    return n if low <= n <= high else None


def _money(value: str | None) -> Decimal | None:
    try:
        d = Decimal(str(value).replace(" ", "").replace(",", "."))
    except InvalidOperation, TypeError, ValueError:
        return None
    return d if Decimal("0") <= d <= Decimal("10000000") else None


def _uuid(value: str | None) -> UUID | None:
    try:
        return UUID(str(value))
    except TypeError, ValueError:
        return None


def _choices(params: QueryDict, key: str, allowed) -> list[str]:
    allowed = set(allowed)
    return [v for v in params.getlist(key) if v in allowed]


def vehicle_filters(params: QueryDict) -> vehicles.VehicleFilters:
    """Filtres lus dans l'URL (PUB-04). Toute valeur invalide est ignorée."""
    choices = vehicles.choices()
    return vehicles.VehicleFilters(
        make=params.get("marque", "")[:80],
        model=params.get("modele", "")[:80],
        price_min=_money(params.get("prix_min")),
        price_max=_money(params.get("prix_max")),
        year_min=_int(params.get("annee_min"), low=1950, high=2100),
        year_max=_int(params.get("annee_max"), low=1950, high=2100),
        km_max=_int(params.get("km_max"), high=2_000_000),
        fuel=_choices(params, "carburant", choices["fuel"]),
        gearbox=_choices(params, "boite", choices["gearbox"]),
        transmission=_choices(params, "transmission", choices["transmission"]),
        body=_choices(params, "carrosserie", choices["body"]),
        color=params.get("couleur", "")[:40],
        condition=params.get("etat", "") if params.get("etat") in choices["condition"] else "",
        power_min=_int(params.get("puissance_min"), high=2000),
        doors=_int(params.get("portes"), low=1, high=9),
        seats=_int(params.get("places"), low=1, high=12),
        warranty=params.get("garantie") == "1",
        features=[s[:80] for s in params.getlist("equipement")][:20],
        sort=params.get("tri", "pertinence") if params.get("tri") in vehicles.SORTS else "pertinence",
    )


def part_filters(params: QueryDict, configuration_id: UUID | None) -> parts.PartFilters:
    f = parts.PartFilters(
        category=params.get("categorie", "")[:80],
        brand=params.get("marque", "")[:80],
        oem=params.get("oem", "")[:60],
        manufacturer_ref=params.get("ref", "")[:60],
        price_min=_money(params.get("prix_min")),
        price_max=_money(params.get("prix_max")),
        condition=_choices(params, "etat", parts.conditions()),
        configuration_id=configuration_id,
        promotion=params.get("promotion") == "1",
        sort=params.get("tri", "pertinence") if params.get("tri") in parts.SORTS else "pertinence",
    )
    if params.get("dispo") == "1":
        f.ids = inventory.available_product_ids()
    return f


@dataclass(frozen=True, slots=True)
class PublicStatus:
    code: str  # AVAILABLE, RESERVED, SOLD, ON_REQUEST
    label: str

    @property
    def tone(self) -> str:
        return {"AVAILABLE": "ok", "RESERVED": "warn", "SOLD": "muted"}.get(self.code, "muted")


def vehicle_statuses(product_ids) -> dict[UUID, PublicStatus]:
    """Statut affiché d'un véhicule, calculé à partir du cycle et du stock (VEH-04)."""
    ids = list(product_ids)
    stock = inventory.availability_for(ids)
    lifecycle = vehicles.lifecycle_of(ids)
    out = {}
    for pid in ids:
        a = stock.get(pid)
        status = vehicles.display_status(
            lifecycle.get(pid, "PREPARATION"),
            on_hand=a.on_hand if a else 0,
            allocated=a.allocated if a else 0,
            sold=a.sold if a else False,
        )
        out[pid] = PublicStatus(status.value, status.label)
    return out


def part_statuses(product_ids) -> dict[UUID, PublicStatus]:
    """« En stock », « Plus que N », « Sur demande » (§9.5). Jamais la quantité exacte au-delà du seuil."""
    stock = inventory.availability_for(list(product_ids))
    out = {}
    for pid in product_ids:
        a = stock.get(pid)
        label = a.public_label if a else "Sur demande"
        out[pid] = PublicStatus("AVAILABLE" if a and a.available > 0 else "ON_REQUEST", label)
    return out


@dataclass(frozen=True, slots=True)
class VehicleTile:
    card: vehicles.VehicleCard
    status: PublicStatus


@dataclass(frozen=True, slots=True)
class PartTile:
    card: parts.PartCard
    status: PublicStatus
    fitment: str = ""  # statut de compatibilité avec le véhicule choisi
    fitment_label: str = ""


def vehicle_tiles(cards) -> list[VehicleTile]:
    cards = list(cards)
    statuses = vehicle_statuses([c.product_id for c in cards])
    return [VehicleTile(c, statuses[c.product_id]) for c in cards if statuses[c.product_id].code != "HIDDEN"]


def part_tiles(cards, configuration_id: UUID | None = None) -> list[PartTile]:
    cards = list(cards)
    ids = [c.product_id for c in cards]
    statuses = part_statuses(ids)
    fitments = parts.fitment_status_for(ids, configuration_id) if configuration_id else {}
    return [
        PartTile(
            c,
            statuses[c.product_id],
            fitments.get(c.product_id, ""),
            parts.FITMENT_LABELS.get(fitments.get(c.product_id, ""), ""),
        )
        for c in cards
    ]


def selected_configuration(session) -> autodata.ConfigurationView | None:
    conf_id = _uuid(session.get(SESSION_VEHICLE))
    if conf_id is None:
        return None
    try:
        return autodata.get_configuration(conf_id)
    except Exception:  # noqa: BLE001  configuration supprimée du référentiel
        session.pop(SESSION_VEHICLE, None)
        return None


def remember_configuration(session, value: str | None) -> None:
    conf_id = _uuid(value)
    if conf_id and autodata.configurations_by_ids([conf_id]):
        session[SESSION_VEHICLE] = str(conf_id)
    else:
        session.pop(SESSION_VEHICLE, None)


@dataclass(frozen=True, slots=True)
class SearchResults:
    query: str
    vehicles: list[VehicleTile]
    parts: list[PartTile]

    @property
    def total(self) -> int:
        return len(self.vehicles) + len(self.parts)


def global_search(query: str, *, limit: int = 48) -> SearchResults:
    """Recherche globale (PUB-08) : plein texte et références normalisées."""
    query = query.strip()[:100]
    if len(query) < 2:
        return SearchResults(query, [], [])
    ids = list(
        dict.fromkeys(
            parts.product_ids_by_reference(query) + catalog.search_product_ids(query, limit=limit * 2)
        )
    )
    v_cards = vehicles.cards_for_products(ids)
    p_cards = parts.cards_for_products(ids)
    v_list = [v_cards[i] for i in ids if i in v_cards][:limit]
    p_list = [p_cards[i] for i in ids if i in p_cards][:limit]
    return SearchResults(query, vehicle_tiles(v_list), part_tiles(p_list))


def promoted(limit: int = 48) -> tuple[list[VehicleTile], list[PartTile]]:
    v_cards = vehicles.cards_for_products(catalog.discounted_product_ids("VEHICLE"))
    p_cards = parts.cards_for_products(catalog.discounted_product_ids("PART"))
    return vehicle_tiles(list(v_cards.values())[:limit]), part_tiles(list(p_cards.values())[:limit])


def featured_vehicles(limit: int = 6) -> list[VehicleTile]:
    """Vitrine « véhicules mis en avant » : choix manuel, sinon les plus récents (CNT-03)."""
    showcase = content.showcase("FEATURED_VEHICLES")
    if showcase.mode == "MANUAL" and showcase.product_ids:
        cards = vehicles.cards_for_products(showcase.product_ids)
        return vehicle_tiles([cards[i] for i in showcase.product_ids if i in cards][:limit])
    return vehicle_tiles(vehicles.latest(limit))


def popular_parts(limit: int = 8) -> list[PartTile]:
    """Vitrine « pièces populaires » : choix manuel, sinon calculée (§9.6, ventes sur 90 jours au lot 3)."""
    showcase = content.showcase("POPULAR_PARTS")
    if showcase.mode == "MANUAL" and showcase.product_ids:
        cards = parts.cards_for_products(showcase.product_ids)
        return part_tiles([cards[i] for i in showcase.product_ids if i in cards][:limit])
    return part_tiles(parts.popular_fallback(limit))
