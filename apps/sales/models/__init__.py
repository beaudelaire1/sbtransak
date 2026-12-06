"""Ventes (SPEC §5.11, §6.12) : devis versionnés, commandes, exécutions, retours clients."""

from django.conf import settings
from django.db import models

from apps.core.fsm import StatefulModel
from apps.core.models.base import BaseModel, StatusChangeBase, VersionedModel
from apps.core.money import amount_field, unit_cost_field
from apps.sales.domain.states import (
    FULFILLMENT_MACHINE,
    ORDER_MACHINE,
    QUOTE_MACHINE,
    RETURN_MACHINE,
    FulfillmentStatus,
    OrderStatus,
    QuoteStatus,
    ReturnStatus,
)

DISCOUNT_KINDS = [("", "Aucune"), ("PERCENT", "Pourcentage"), ("AMOUNT", "Montant")]


class PricedLine(BaseModel):
    """Champs figés d'une ligne (SAL-02, BR-02) : désignation, référence, prix, remise, taxe."""

    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    kind_snapshot = models.CharField(max_length=10)
    description_snapshot = models.CharField("désignation", max_length=300)
    sku_snapshot = models.CharField("référence", max_length=40)
    quantity = models.PositiveIntegerField("quantité")
    unit_price = amount_field(verbose_name="prix unitaire")
    discount_kind = models.CharField(max_length=7, choices=DISCOUNT_KINDS, blank=True)
    discount_value = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_amount = amount_field(default=0)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    line_net = amount_field()
    line_tax = amount_field(default=0)
    line_total = amount_field()
    price_origin = models.JSONField(default=dict, blank=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        abstract = True
        ordering = ["position", "created_at"]


class Quote(StatefulModel, VersionedModel):
    STATE_MACHINE = QUOTE_MACHINE
    HISTORY_MODEL = "sales.QuoteStatusChange"

    number = models.CharField("numéro", max_length=20, unique=True)
    customer = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="+")
    lead_id = models.UUIDField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=QuoteStatus.choices, default=QuoteStatus.DRAFT)
    current_version = models.ForeignKey(
        "sales.QuoteVersion", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    accepted_at = models.DateTimeField(null=True, blank=True)
    acceptance_proof = models.ForeignKey(
        "core.StoredFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    acceptance_note = models.CharField(max_length=300, blank=True)
    decline_reason = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )

    class Meta:
        verbose_name = "devis"
        verbose_name_plural = "devis"
        ordering = ["-created_at"]
        permissions = [
            ("view_sales", "Consulter les ventes"),
            ("manage_quotes", "Préparer les devis"),
            ("send_quote", "Envoyer ou réviser un devis"),
            ("record_acceptance", "Enregistrer l'acceptation d'un devis"),
            ("discount_above_limit", "Remise au-delà du plafond"),
            ("sell_below_cost", "Vendre sous le coût de revient"),
            ("create_order", "Créer une commande"),
            ("confirm_order", "Confirmer ou rejeter une commande"),
            ("cancel_order", "Annuler une commande non confirmée"),
            ("cancel_confirmed_order", "Annuler une commande confirmée"),
            ("prepare_fulfillment", "Préparer une exécution"),
            ("hand_over", "Remettre au client"),
            ("override_vehicle_handover", "Remettre un véhicule non soldé (dérogation)"),
            ("manage_returns", "Gérer les retours clients"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(status__in=QuoteStatus.values), name="quote_status")
        ]

    def __str__(self) -> str:
        return self.number


class QuoteStatusChange(StatusChangeBase):
    subject = models.ForeignKey(Quote, on_delete=models.PROTECT, related_name="status_changes")


class QuoteVersion(BaseModel):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Brouillon"
        FROZEN = "FROZEN", "Figée"

    quote = models.ForeignKey(Quote, on_delete=models.PROTECT, related_name="versions")
    version_no = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.DRAFT)
    issued_at = models.DateTimeField(null=True, blank=True)
    valid_until = models.DateField("valable jusqu'au")
    subtotal = amount_field(default=0)
    discount_total = amount_field(default=0)
    tax_total = amount_field(default=0)
    total = amount_field(default=0)
    terms = models.TextField("conditions", blank=True)
    pdf = models.ForeignKey(
        "core.StoredFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "version de devis"
        ordering = ["quote", "version_no"]
        constraints = [
            models.UniqueConstraint(fields=["quote", "version_no"], name="quote_version_unique"),
            models.CheckConstraint(
                condition=models.Q(status__in=["DRAFT", "FROZEN"]), name="quote_version_status"
            ),
        ]


class QuoteLine(PricedLine):
    version = models.ForeignKey(QuoteVersion, on_delete=models.CASCADE, related_name="lines")

    class Meta(PricedLine.Meta):
        verbose_name = "ligne de devis"
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(kind_snapshot="VEHICLE") | models.Q(quantity=1),
                name="quote_line_vehicle_one",
            ),
            models.CheckConstraint(condition=models.Q(line_net__gte=0), name="quote_line_not_negative"),
        ]


class Order(StatefulModel, VersionedModel):
    STATE_MACHINE = ORDER_MACHINE
    HISTORY_MODEL = "sales.OrderStatusChange"

    class Source(models.TextChoices):
        WEB = "WEB", "Site web"
        COUNTER = "COUNTER", "Comptoir"
        PHONE = "PHONE", "Téléphone"
        QUOTE = "QUOTE", "Devis"

    class Method(models.TextChoices):
        PICKUP = "PICKUP", "Retrait"
        LOCAL_DELIVERY = "LOCAL_DELIVERY", "Livraison locale"

    number = models.CharField("numéro", max_length=20, unique=True)
    customer = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="+")
    source = models.CharField(max_length=8, choices=Source.choices, default=Source.COUNTER)
    source_quote_version = models.ForeignKey(
        QuoteVersion, on_delete=models.PROTECT, null=True, blank=True, related_name="orders"
    )
    status = models.CharField(max_length=10, choices=OrderStatus.choices, default=OrderStatus.DRAFT)
    billing_address_snapshot = models.JSONField(default=dict, blank=True)
    delivery_address_snapshot = models.JSONField(default=dict, blank=True)
    fulfillment_method = models.CharField(max_length=15, choices=Method.choices, default=Method.PICKUP)
    subtotal = amount_field(default=0)
    discount_total = amount_field(default=0)
    tax_total = amount_field(default=0)
    total = amount_field(default=0)
    notes = models.TextField(blank=True)
    cgv_version_id = models.UUIDField(null=True, blank=True)
    accepted_ip = models.GenericIPAddressField(null=True, blank=True)
    idempotency_key = models.CharField(max_length=64, unique=True, null=True, blank=True)
    cancel_reason = models.CharField(max_length=300, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )

    class Meta:
        verbose_name = "commande"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(status__in=OrderStatus.values), name="order_status"),
            models.CheckConstraint(
                condition=models.Q(source__in=["WEB", "COUNTER", "PHONE", "QUOTE"]), name="order_source"
            ),
            models.CheckConstraint(condition=models.Q(total__gte=0), name="order_total_positive"),
        ]

    def __str__(self) -> str:
        return self.number


class OrderStatusChange(StatusChangeBase):
    subject = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="status_changes")


class OrderLine(PricedLine):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    allocation_id = models.UUIDField(null=True, blank=True)
    unit_cost_snapshot = unit_cost_field(null=True, blank=True)

    class Meta(PricedLine.Meta):
        verbose_name = "ligne de commande"
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(kind_snapshot="VEHICLE") | models.Q(quantity=1),
                name="order_line_vehicle_one",
            ),
            models.CheckConstraint(condition=models.Q(line_net__gte=0), name="order_line_not_negative"),
        ]


class Fulfillment(StatefulModel, BaseModel):
    STATE_MACHINE = FULFILLMENT_MACHINE
    HISTORY_MODEL = "sales.FulfillmentStatusChange"

    number = models.CharField(max_length=24, unique=True)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="fulfillments")
    method = models.CharField(max_length=15, choices=Order.Method.choices, default=Order.Method.PICKUP)
    status = models.CharField(
        max_length=12, choices=FulfillmentStatus.choices, default=FulfillmentStatus.PLANNED
    )
    planned_at = models.DateTimeField(null=True, blank=True)
    handed_over_at = models.DateTimeField(null=True, blank=True)
    handed_over_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    recipient_name = models.CharField(max_length=160, blank=True)
    override_reason = models.CharField("dérogation (véhicule non soldé)", max_length=300, blank=True)
    proof_file = models.ForeignKey(
        "core.StoredFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "exécution"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=FulfillmentStatus.values), name="fulfillment_status"
            )
        ]


class FulfillmentStatusChange(StatusChangeBase):
    subject = models.ForeignKey(Fulfillment, on_delete=models.PROTECT, related_name="status_changes")


class FulfillmentLine(BaseModel):
    fulfillment = models.ForeignKey(Fulfillment, on_delete=models.CASCADE, related_name="lines")
    order_line = models.ForeignKey(OrderLine, on_delete=models.PROTECT, related_name="fulfillment_lines")
    quantity = models.PositiveIntegerField()
    stock_movement_id = models.UUIDField(null=True, blank=True)
    unit_cost = unit_cost_field(null=True, blank=True)

    class Meta:
        verbose_name = "ligne d'exécution"
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="fulfillment_line_positive")
        ]


class CustomerReturn(StatefulModel, BaseModel):
    STATE_MACHINE = RETURN_MACHINE
    HISTORY_MODEL = "sales.CustomerReturnStatusChange"

    class Reason(models.TextChoices):
        WITHDRAWAL = "WITHDRAWAL", "Rétractation"
        DEFECT = "DEFECT", "Défaut"
        NON_CONFORMITY = "NON_CONFORMITY", "Non-conformité"
        GOODWILL = "GOODWILL", "Geste commercial"

    number = models.CharField(max_length=24, unique=True)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="returns")
    reason = models.CharField(max_length=15, choices=Reason.choices)
    status = models.CharField(max_length=10, choices=ReturnStatus.choices, default=ReturnStatus.REQUESTED)
    requested_at = models.DateTimeField()
    withdrawal_deadline = models.DateField(null=True, blank=True)
    comment = models.TextField(blank=True)
    refusal_reason = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )

    class Meta:
        verbose_name = "retour client"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(status__in=ReturnStatus.values), name="return_status")
        ]


class CustomerReturnStatusChange(StatusChangeBase):
    subject = models.ForeignKey(CustomerReturn, on_delete=models.PROTECT, related_name="status_changes")


class CustomerReturnLine(BaseModel):
    class Disposition(models.TextChoices):
        RESTOCK = "RESTOCK", "Remise en vente"
        SCRAP = "SCRAP", "Rebut"

    customer_return = models.ForeignKey(CustomerReturn, on_delete=models.CASCADE, related_name="lines")
    order_line = models.ForeignKey(OrderLine, on_delete=models.PROTECT, related_name="return_lines")
    quantity = models.PositiveIntegerField()
    disposition = models.CharField(max_length=7, choices=Disposition.choices, default=Disposition.RESTOCK)
    stock_movement_id = models.UUIDField(null=True, blank=True)

    class Meta:
        verbose_name = "ligne de retour"
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="return_line_positive")
        ]


class Cart(BaseModel):
    """Panier (SAL-01) : lié à la session du visiteur ou au client connecté. Il ne fige aucun prix."""

    session_key = models.CharField(max_length=64, null=True, blank=True, unique=True)
    customer = models.OneToOneField(
        "parties.Party", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    expires_at = models.DateTimeField()

    class Meta:
        verbose_name = "panier"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(session_key__isnull=False) | models.Q(customer__isnull=False),
                name="cart_has_owner",
            )
        ]


class CartLine(BaseModel):
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="+")
    quantity = models.PositiveIntegerField("quantité")

    class Meta:
        verbose_name = "ligne de panier"
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(fields=["cart", "product"], name="cart_line_unique_product"),
            models.CheckConstraint(condition=models.Q(quantity__gte=1), name="cart_line_quantity_positive"),
        ]
