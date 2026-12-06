"""Grand livre de stock (SPEC §6.8, ARCHITECTURE §5.7, ADR-002)."""

from django.conf import settings
from django.db import models

from apps.core.fsm import StatefulModel
from apps.core.models.base import BaseModel, StatusChangeBase, VersionedModel
from apps.core.money import unit_cost_field
from apps.inventory.domain.states import (
    ALLOCATION_MACHINE,
    COUNT_MACHINE,
    AdjustmentReason,
    AllocationStatus,
    CountStatus,
)


class StockItem(VersionedModel):
    """Projection du grand livre, mise à jour dans la transaction du mouvement."""

    class Tracking(models.TextChoices):
        SERIAL = "SERIAL", "Sériel"
        BULK = "BULK", "Vrac"

    product = models.OneToOneField("catalog.Product", on_delete=models.PROTECT, related_name="stock_item")
    tracking = models.CharField(max_length=6, choices=Tracking.choices)
    on_hand = models.IntegerField("stock physique", default=0)
    allocated = models.IntegerField("alloué", default=0)
    minimum_quantity = models.PositiveIntegerField("seuil minimal", default=0)
    average_cost = unit_cost_field(default=0)

    class Meta:
        verbose_name = "article de stock"
        permissions = [
            ("adjust_stock", "Ajuster le stock et valider les inventaires"),
            ("view_stock", "Consulter le stock et les mouvements"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(on_hand__gte=0), name="stock_on_hand_positive"),
            models.CheckConstraint(
                condition=models.Q(allocated__gte=0, allocated__lte=models.F("on_hand")),
                name="stock_allocated_bounds",
            ),
            models.CheckConstraint(
                condition=~models.Q(tracking="SERIAL") | models.Q(on_hand__lte=1), name="stock_serial_max_one"
            ),
            models.CheckConstraint(
                condition=models.Q(tracking__in=["SERIAL", "BULK"]), name="stock_tracking"
            ),
        ]

    @property
    def available(self) -> int:
        return self.on_hand - self.allocated


class StockMovement(BaseModel):
    """Mouvement en ajout seul (trigger). Source de vérité du stock (STK-01, STK-02)."""

    class Kind(models.TextChoices):
        PURCHASE_RECEIPT = "PURCHASE_RECEIPT", "Entrée (réception, achat)"
        SALE = "SALE", "Sortie (vente)"
        ALLOCATE = "ALLOCATE", "Allocation"
        RELEASE = "RELEASE", "Libération"
        CUSTOMER_RETURN = "CUSTOMER_RETURN", "Retour client"
        SUPPLIER_RETURN = "SUPPLIER_RETURN", "Retour fournisseur"
        ADJUSTMENT = "ADJUSTMENT", "Ajustement"
        CORRECTION = "CORRECTION", "Correction"

    stock_item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="movements")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    delta_on_hand = models.IntegerField(default=0)
    delta_allocated = models.IntegerField(default=0)
    unit_cost = unit_cost_field(null=True, blank=True)
    average_cost_after = unit_cost_field()
    reason = models.CharField(max_length=20, choices=AdjustmentReason.choices, blank=True)
    comment = models.CharField(max_length=300, blank=True)
    reference = models.CharField(
        max_length=80, blank=True, help_text="Document d'origine (réception, commande…)"
    )
    corrects = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="corrections"
    )
    idempotency_key = models.CharField(max_length=120, unique=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    occurred_at = models.DateTimeField()

    class Meta:
        verbose_name = "mouvement de stock"
        ordering = ["-occurred_at"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(delta_on_hand=0) | ~models.Q(delta_allocated=0), name="movement_not_empty"
            ),
            models.CheckConstraint(
                condition=~models.Q(kind="ADJUSTMENT") | (~models.Q(reason="") & ~models.Q(comment="")),
                name="movement_adjustment_justified",
            ),
            models.CheckConstraint(
                condition=~models.Q(kind="CORRECTION") | models.Q(corrects__isnull=False),
                name="movement_correction_linked",
            ),
        ]
        indexes = [models.Index(fields=["stock_item", "occurred_at"])]


class Allocation(StatefulModel, BaseModel):
    """Quantité retenue pour une ligne (STK-04). `holder` : « sales.order_line:<id> »."""

    STATE_MACHINE = ALLOCATION_MACHINE
    HISTORY_MODEL = "inventory.AllocationStatusChange"

    stock_item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="allocations")
    quantity = models.PositiveIntegerField()
    holder = models.CharField(max_length=80)
    status = models.CharField(
        max_length=10, choices=AllocationStatus.choices, default=AllocationStatus.ACTIVE
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    released_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name = "allocation"
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="allocation_quantity_positive"),
            models.CheckConstraint(
                condition=models.Q(status__in=AllocationStatus.values), name="allocation_status"
            ),
        ]
        indexes = [
            models.Index(
                fields=["expires_at"], name="allocation_active_exp_idx", condition=models.Q(status="ACTIVE")
            ),
            models.Index(fields=["holder"]),
        ]


class AllocationStatusChange(StatusChangeBase):
    subject = models.ForeignKey(Allocation, on_delete=models.PROTECT, related_name="status_changes")

    class Meta(StatusChangeBase.Meta):
        verbose_name = "historique d'allocation"


class StockCount(StatefulModel, BaseModel):
    """Inventaire par sélection (STK-06)."""

    STATE_MACHINE = COUNT_MACHINE
    HISTORY_MODEL = "inventory.StockCountStatusChange"

    scope = models.JSONField(default=dict)
    label = models.CharField(max_length=120)
    status = models.CharField(max_length=10, choices=CountStatus.choices, default=CountStatus.OPEN)
    opened_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    validated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    validated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "inventaire"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=CountStatus.values), name="stock_count_status"
            )
        ]


class StockCountStatusChange(StatusChangeBase):
    subject = models.ForeignKey(StockCount, on_delete=models.PROTECT, related_name="status_changes")

    class Meta(StatusChangeBase.Meta):
        verbose_name = "historique d'inventaire"


class StockCountLine(BaseModel):
    count = models.ForeignKey(StockCount, on_delete=models.CASCADE, related_name="lines")
    stock_item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="+")
    expected = models.IntegerField()
    counted = models.IntegerField(null=True, blank=True)

    class Meta:
        verbose_name = "ligne d'inventaire"
        constraints = [
            models.UniqueConstraint(fields=["count", "stock_item"], name="stock_count_line_unique"),
            models.CheckConstraint(
                condition=models.Q(counted__isnull=True) | models.Q(counted__gte=0),
                name="stock_count_line_positive",
            ),
        ]
