"""Calcul des indicateurs du SPEC §9.6 à partir des données réelles (RPT-01 à RPT-03).

Chaque indicateur est lu par les façades des modules concernés : aucune saisie, aucun cache
métier. Les indicateurs « au jour » (stock, devis en attente…) sont comparés à l'instantané
quotidien de la fin de la période précédente (RPT-04).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from statistics import median

from django.db import transaction

from apps.billing import api as billing
from apps.catalog import api as catalog
from apps.core import time
from apps.core.templatetags.sbt import euros
from apps.crm import api as crm
from apps.inventory import api as inventory
from apps.reporting.domain.periods import Period
from apps.reporting.models import KpiSnapshot
from apps.sales import api as sales
from apps.vehicles import api as vehicles

PERIOD, INSTANT = "period", "instant"
POPULAR_DAYS = 90


@dataclass(frozen=True, slots=True)
class MetricDef:
    key: str
    label: str
    unit: str  # money, count, percent, hours, days
    scope: str
    financial: bool = False
    help: str = ""
    lower_is_better: bool = False


METRICS: tuple[MetricDef, ...] = (
    MetricDef("ordered_revenue", "CA commandé HT", "money", PERIOD, True,
              "Commandes confirmées dans la période, moins celles annulées après confirmation."),
    MetricDef("invoiced_revenue", "CA facturé HT", "money", PERIOD, True,
              "Factures émises moins avoirs émis, acomptes exclus."),
    MetricDef("cash_in", "CA encaissé", "money", PERIOD, True,
              "Règlements reçus (contre-passations comprises) moins remboursements."),
    MetricDef("gross_margin", "Marge brute", "money", PERIOD, True,
              "CA facturé moins le coût des lignes facturées, figé à la remise."),
    MetricDef("margin_rate", "Taux de marge", "percent", PERIOD, True, "Marge brute / CA facturé."),
    MetricDef("sales_vehicle", "Ventes de véhicules", "count", PERIOD, False, "Commandes terminées."),
    MetricDef("sales_part", "Ventes de pièces", "count", PERIOD, False, "Commandes terminées."),
    MetricDef("sales_mixed", "Ventes mixtes", "count", PERIOD, False, "Commandes terminées."),
    MetricDef("quote_conversion", "Transformation des devis", "percent", PERIOD, False,
              "Devis acceptés / devis envoyés, cohorte de la date du premier envoi."),
    MetricDef("inquiry_conversion", "Conversion des demandes", "percent", PERIOD, False,
              "Demandes converties en vente gagnée / demandes reçues (hors indésirables), par cohorte."),
    MetricDef("first_response_hours", "Délai de première réponse", "hours", PERIOD, False,
              "Médiane entre la réception d'une demande et la première interaction.", True),
    MetricDef("vehicle_sale_days", "Durée de vente d'un véhicule", "days", PERIOD, False,
              "Médiane entre la mise en vente et la remise au client.", True),
    MetricDef("vehicles_available", "Véhicules disponibles", "count", INSTANT, False, "Prêts, non réservés."),
    MetricDef("vehicles_reserved", "Véhicules réservés", "count", INSTANT, False, "Allocation active."),
    MetricDef("parts_available", "Pièces disponibles", "count", INSTANT, False,
              "Articles publiés avec un disponible positif."),
    MetricDef("parts_out_of_stock", "Pièces en rupture", "count", INSTANT, False,
              "Articles en vrac publiés avec un disponible nul.", True),
    MetricDef("parts_below_minimum", "Pièces sous le seuil", "count", INSTANT, False,
              "Disponible inférieur ou égal au seuil minimal.", True),
    MetricDef("stock_value", "Valeur du stock", "money", INSTANT, True,
              "Stock physique × PMP (vrac) + coût de revient des véhicules en stock."),
    MetricDef("pending_quotes", "Devis en attente", "count", INSTANT, False, "Devis envoyés non échus."),
    MetricDef("open_orders", "Commandes en cours", "count", INSTANT, False, "À confirmer ou confirmées."),
    MetricDef("outstanding_payments", "Paiements en attente", "money", INSTANT, True,
              "Reste à payer des commandes confirmées et terminées.", True),
)  # fmt: skip
BY_KEY = {m.key: m for m in METRICS}
HUNDRED = Decimal("100")


@dataclass(frozen=True, slots=True)
class MetricValue:
    metric: MetricDef
    value: Decimal | None
    previous: Decimal | None

    @property
    def change(self) -> Decimal | None:
        """Variation en % par rapport à la période précédente ; None si la base est nulle ou absente."""
        if self.value is None or not self.previous:
            return None
        return ((self.value - self.previous) / abs(self.previous) * HUNDRED).quantize(Decimal("0.1"))

    @property
    def trend(self) -> str:
        """« up » si l'évolution est favorable, « down » sinon, « » si stable ou inconnue."""
        if self.change is None or self.change == 0:
            return ""
        better = (self.change < 0) if self.metric.lower_is_better else (self.change > 0)
        return "up" if better else "down"

    @property
    def display(self) -> str:
        return format_value(self.metric.unit, self.value)

    @property
    def previous_display(self) -> str:
        return format_value(self.metric.unit, self.previous)


@dataclass(frozen=True, slots=True)
class PopularPart:
    product_id: object
    sku: str
    title: str
    quantity: int


def format_value(unit: str, value: Decimal | None) -> str:
    if value is None:
        return "—"
    if unit == "money":
        return euros(value, "0")
    if unit == "percent":
        return f"{value.quantize(Decimal('0.1'), ROUND_HALF_UP)} %".replace(".", ",")
    if unit == "hours":
        return f"{value.quantize(Decimal('0.1'), ROUND_HALF_UP)} h".replace(".", ",")
    if unit == "days":
        return f"{value.quantize(Decimal('0.1'), ROUND_HALF_UP)} j".replace(".", ",")
    return f"{int(value):,}".replace(",", " ")


def _ratio(part: int, whole: int) -> Decimal | None:
    if not whole:
        return None
    return (Decimal(part) / Decimal(whole) * HUNDRED).quantize(Decimal("0.01"))


def _median(values: list[float]) -> Decimal | None:
    if not values:
        return None
    return Decimal(str(median(values))).quantize(Decimal("0.01"))


def period_values(period: Period, *, financials: bool) -> dict[str, Decimal | None]:
    since, until = period.bounds()
    out: dict[str, Decimal | None] = {}
    if financials:
        out["ordered_revenue"] = sales.ordered_revenue(since, until)
        figures = billing.invoiced_figures(period.start, period.end)
        out["invoiced_revenue"] = figures["invoiced"]
        out["gross_margin"] = figures["margin"]
        out["margin_rate"] = (
            (figures["margin"] / figures["invoiced"] * HUNDRED).quantize(Decimal("0.01"))
            if figures["invoiced"]
            else None
        )
        out["cash_in"] = billing.cash_in(since, until)
    by_type = sales.completed_orders_by_type(since, until)
    out["sales_vehicle"] = Decimal(by_type["VEHICLE"])
    out["sales_part"] = Decimal(by_type["PART"])
    out["sales_mixed"] = Decimal(by_type["MIXED"])
    out["quote_conversion"] = _ratio(*reversed(sales.quote_funnel(since, until)))
    out["inquiry_conversion"] = _ratio(*reversed(crm.inquiry_funnel(since, until)))
    out["first_response_hours"] = _median(crm.first_response_delays(since, until))
    handovers = sales.vehicle_handovers(since, until)
    ready = vehicles.ready_dates([pid for pid, _ in handovers])
    out["vehicle_sale_days"] = _median(
        [(at - ready[pid]).total_seconds() / 86400 for pid, at in handovers if pid in ready]
    )
    return out


def instant_values(*, financials: bool, today: date | None = None) -> dict[str, Decimal | None]:
    today = today or time.business_date()
    out: dict[str, Decimal | None] = {}
    ready = inventory.availability_for(vehicles.product_ids_in_lifecycle("READY"))
    out["vehicles_available"] = Decimal(sum(1 for a in ready.values() if a.on_hand >= 1 and a.allocated == 0))
    out["vehicles_reserved"] = Decimal(sum(1 for a in ready.values() if a.allocated >= 1))
    published = catalog.published_product_ids("PART")
    stock = inventory.availability_for(published)
    out["parts_available"] = Decimal(sum(1 for pid in published if pid in stock and stock[pid].available > 0))
    out["parts_out_of_stock"] = Decimal(
        sum(
            1
            for pid in published
            if pid not in stock or (stock[pid].tracking == "BULK" and stock[pid].available <= 0)
        )
    )
    out["parts_below_minimum"] = Decimal(inventory.low_stock_count())
    out["pending_quotes"] = Decimal(sales.pending_quotes_count(today))
    out["open_orders"] = Decimal(sales.open_orders_count())
    if financials:
        out["stock_value"] = inventory.stock_value()
        out["outstanding_payments"] = billing.outstanding_total()
    return out


def _snapshot_instants(day: date) -> dict[str, Decimal]:
    """Indicateurs « au jour » figés à la clôture de `day`."""
    rows = KpiSnapshot.objects.filter(date=day, dimension={}).values_list("metric", "value")
    return {k: v for k, v in rows if k in BY_KEY and BY_KEY[k].scope == INSTANT}


def dashboard(current: Period, previous: Period, *, financials: bool) -> list[MetricValue]:
    """Indicateurs de la période et comparaison. Les financiers ne sont calculés qu'avec la permission."""
    now_values = period_values(current, financials=financials)
    before = period_values(previous, financials=financials) | _snapshot_instants(previous.end)
    today = time.business_date()
    if current.end >= today:
        now_values |= instant_values(financials=financials, today=today)
    else:
        now_values |= _snapshot_instants(current.end)
    return [
        MetricValue(m, now_values.get(m.key), before.get(m.key))
        for m in METRICS
        if financials or not m.financial
    ]


def popular_parts(limit: int = 10) -> list[PopularPart]:
    """Quantités de pièces remises sur 90 jours glissants, retours déduits."""
    until = time.now()
    rows = sales.sold_quantities(until - timedelta(days=POPULAR_DAYS), until, kind="PART", limit=limit)
    products = catalog.products_by_ids([pid for pid, _ in rows], with_images=False)
    return [
        PopularPart(pid, products[pid].sku, products[pid].title, qty) for pid, qty in rows if pid in products
    ]


@transaction.atomic
def take_snapshot(day: date, *, with_instant: bool = True) -> int:
    """RPT-04 : fige les indicateurs du jour `day`. Idempotent (une ligne par indicateur et par jour).

    Les indicateurs « au jour » ne sont figés que lorsque l'instantané est pris à la clôture du jour
    (tâche de la nuit) ; un rattrapage d'un jour ancien ne fige que les indicateurs de période.
    """
    values = period_values(Period(day, day), financials=True)
    if with_instant:
        values |= instant_values(financials=True, today=day)
    written = 0
    for key, value in values.items():
        if value is None:
            KpiSnapshot.objects.filter(date=day, metric=key, dimension={}).delete()
            continue
        KpiSnapshot.objects.update_or_create(date=day, metric=key, dimension={}, defaults={"value": value})
        written += 1
    return written


def history(metrics: list[str], start: date, end: date) -> list[tuple[date, dict[str, Decimal]]]:
    """Instantanés par jour, du plus récent au plus ancien."""
    by_day: dict[date, dict[str, Decimal]] = {}
    for day, metric, value in KpiSnapshot.objects.filter(
        date__gte=start, date__lte=end, metric__in=metrics, dimension={}
    ).values_list("date", "metric", "value"):
        by_day.setdefault(day, {})[metric] = value
    return sorted(by_day.items(), reverse=True)
