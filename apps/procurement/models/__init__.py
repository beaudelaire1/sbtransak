"""Achats et fournisseurs (SPEC §5.8, §6.9, §7.9, §7.10)."""

from django.conf import settings
from django.db import models

from apps.core.fsm import StatefulModel
from apps.core.models.base import BaseModel, StatusChangeBase, VersionedModel
from apps.core.money import amount_field, unit_cost_field
from apps.procurement.domain.states import ORDER_MACHINE, RECEIPT_MACHINE, OrderStatus, ReceiptStatus

CURRENCIES = [
    ("EUR", "Euro"),
    ("USD", "Dollar américain"),
    ("BRL", "Réal brésilien"),
    ("SRD", "Dollar surinamais"),
    ("GBP", "Livre sterling"),
    ("JPY", "Yen"),
]


class Supplier(VersionedModel):
    class Type(models.TextChoices):
        MANUFACTURER = "MANUFACTURER", "Constructeur"
        DISTRIBUTOR = "DISTRIBUTOR", "Distributeur"
        IMPORTER = "IMPORTER", "Importateur"
        INDIVIDUAL = "INDIVIDUAL", "Particulier"

    party = models.OneToOneField("parties.Party", on_delete=models.PROTECT, related_name="+")
    supplier_type = models.CharField("type", max_length=12, choices=Type.choices, default=Type.DISTRIBUTOR)
    address = models.CharField("adresse", max_length=300, blank=True)
    payment_terms_days = models.PositiveSmallIntegerField("délai de paiement (jours)", default=30)
    currency = models.CharField("devise", max_length=3, choices=CURRENCIES, default="EUR")
    usual_lead_time_days = models.PositiveSmallIntegerField(
        "délai de livraison habituel (jours)", null=True, blank=True
    )
    is_active = models.BooleanField("actif", default=True)
    notes = models.TextField(blank=True)

    class Meta:
        verbose_name = "fournisseur"
        permissions = [
            ("view_procurement", "Consulter les achats"),
            ("manage_suppliers", "Gérer les fournisseurs et leurs offres"),
            ("manage_orders", "Préparer les commandes fournisseurs"),
            ("send_po", "Envoyer ou annuler une commande fournisseur"),
            ("close_po", "Clore une commande fournisseur"),
            ("post_receipt", "Saisir et valider les réceptions"),
            ("manage_landed_costs", "Saisir les frais d'approche"),
            ("record_direct_purchase", "Enregistrer un achat direct"),
            ("manage_returns", "Retours fournisseurs"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    supplier_type__in=["MANUFACTURER", "DISTRIBUTOR", "IMPORTER", "INDIVIDUAL"]
                ),
                name="supplier_type",
            ),
        ]


class SupplierOffer(BaseModel):
    class Availability(models.TextChoices):
        IN_STOCK = "IN_STOCK", "En stock"
        ON_ORDER = "ON_ORDER", "Sur commande"
        UNAVAILABLE = "UNAVAILABLE", "Indisponible"
        UNKNOWN = "UNKNOWN", "Inconnue"

    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="offers")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    supplier_reference = models.CharField("référence fournisseur", max_length=60)
    purchase_price = unit_cost_field(verbose_name="prix d'achat")
    currency = models.CharField(max_length=3, choices=CURRENCIES, default="EUR")
    lead_time_days = models.PositiveSmallIntegerField("délai (jours)", null=True, blank=True)
    availability = models.CharField(max_length=12, choices=Availability.choices, default=Availability.UNKNOWN)
    checked_at = models.DateField("vérifiée le")

    class Meta:
        verbose_name = "offre fournisseur"
        ordering = ["purchase_price"]
        constraints = [
            models.UniqueConstraint(
                fields=["supplier", "product", "supplier_reference"], name="offer_unique"
            ),
            models.CheckConstraint(condition=models.Q(purchase_price__gte=0), name="offer_price_positive"),
            models.CheckConstraint(
                condition=models.Q(availability__in=["IN_STOCK", "ON_ORDER", "UNAVAILABLE", "UNKNOWN"]),
                name="offer_availability",
            ),
        ]


class PurchaseOrder(StatefulModel, VersionedModel):
    STATE_MACHINE = ORDER_MACHINE
    HISTORY_MODEL = "procurement.PurchaseOrderStatusChange"

    number = models.CharField("numéro", max_length=20, unique=True, null=True, blank=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="orders")
    status = models.CharField(max_length=20, choices=OrderStatus.choices, default=OrderStatus.DRAFT)
    currency = models.CharField(max_length=3, choices=CURRENCIES, default="EUR")
    ordered_at = models.DateTimeField("envoyée le", null=True, blank=True)
    expected_at = models.DateField("livraison prévue", null=True, blank=True)
    notes = models.TextField(blank=True)
    close_reason = models.CharField("motif de clôture", max_length=300, blank=True)
    pdf = models.ForeignKey(
        "core.StoredFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )

    class Meta:
        verbose_name = "commande fournisseur"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(status__in=OrderStatus.values), name="po_status"),
            models.CheckConstraint(
                condition=models.Q(status__in=["DRAFT", "CANCELLED"]) | models.Q(number__isnull=False),
                name="po_sent_has_number",
            ),
        ]

    def __str__(self) -> str:
        return self.number or "Brouillon"


class PurchaseOrderStatusChange(StatusChangeBase):
    subject = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="status_changes")

    class Meta(StatusChangeBase.Meta):
        verbose_name = "historique d'une commande fournisseur"


class PurchaseOrderLine(BaseModel):
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    supplier_reference = models.CharField(max_length=60, blank=True)
    quantity_ordered = models.PositiveIntegerField("quantité commandée")
    unit_price = unit_cost_field(verbose_name="prix unitaire")

    class Meta:
        verbose_name = "ligne de commande fournisseur"
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(fields=["purchase_order", "product"], name="po_line_unique_product"),
            models.CheckConstraint(
                condition=models.Q(quantity_ordered__gt=0), name="po_line_quantity_positive"
            ),
            models.CheckConstraint(condition=models.Q(unit_price__gte=0), name="po_line_price_positive"),
        ]


class GoodsReceipt(StatefulModel, VersionedModel):
    STATE_MACHINE = RECEIPT_MACHINE
    HISTORY_MODEL = "procurement.GoodsReceiptStatusChange"

    number = models.CharField("numéro", max_length=20, unique=True, null=True, blank=True)
    purchase_order = models.ForeignKey(
        PurchaseOrder, on_delete=models.PROTECT, null=True, blank=True, related_name="receipts"
    )
    supplier = models.ForeignKey(
        Supplier, on_delete=models.PROTECT, null=True, blank=True, related_name="receipts"
    )
    party = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=6, choices=ReceiptStatus.choices, default=ReceiptStatus.DRAFT)
    received_at = models.DateField("reçue le")
    currency = models.CharField(max_length=3, choices=CURRENCIES, default="EUR")
    exchange_rate = models.DecimalField(
        "taux de change (1 devise = x €)", max_digits=12, decimal_places=6, default=1
    )
    payment_method = models.CharField("mode de règlement", max_length=10, default="TRANSFER")
    supplier_document = models.CharField("bon de livraison ou facture fournisseur", max_length=60, blank=True)
    notes = models.TextField(blank=True)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "réception"
        ordering = ["-received_at", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=ReceiptStatus.values), name="receipt_status"
            ),
            models.CheckConstraint(condition=models.Q(exchange_rate__gt=0), name="receipt_rate_positive"),
            models.CheckConstraint(
                condition=~models.Q(currency="EUR") | models.Q(exchange_rate=1), name="receipt_eur_rate_one"
            ),
            models.CheckConstraint(
                condition=models.Q(status="DRAFT")
                | (models.Q(number__isnull=False) & models.Q(posted_at__isnull=False)),
                name="receipt_posted_numbered",
            ),
        ]

    def __str__(self) -> str:
        return self.number or "Réception en brouillon"


class GoodsReceiptStatusChange(StatusChangeBase):
    subject = models.ForeignKey(GoodsReceipt, on_delete=models.PROTECT, related_name="status_changes")

    class Meta(StatusChangeBase.Meta):
        verbose_name = "historique d'une réception"


class GoodsReceiptLine(BaseModel):
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.PROTECT, related_name="lines")
    purchase_order_line = models.ForeignKey(
        PurchaseOrderLine, on_delete=models.PROTECT, null=True, blank=True, related_name="receipt_lines"
    )
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField("quantité reçue")
    unit_price = unit_cost_field(verbose_name="prix unitaire (devise)")
    identification = models.CharField("VIN ou n° de série", max_length=60, blank=True)
    allocated_landed_cost = amount_field(verbose_name="frais d'approche répartis", default=0)
    unit_cost = unit_cost_field(verbose_name="coût unitaire reçu (€)", null=True, blank=True)
    stock_movement = models.ForeignKey(
        "inventory.StockMovement", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    register_entry_id = models.UUIDField(null=True, blank=True)

    class Meta:
        verbose_name = "ligne de réception"
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="receipt_line_quantity_positive"),
            models.CheckConstraint(condition=models.Q(unit_price__gte=0), name="receipt_line_price_positive"),
            models.CheckConstraint(
                condition=models.Q(allocated_landed_cost__gte=0), name="receipt_line_landed_positive"
            ),
        ]


class LandedCost(BaseModel):
    class Kind(models.TextChoices):
        FREIGHT = "FREIGHT", "Fret"
        FORWARDER = "FORWARDER", "Transitaire"
        OCTROI_DE_MER = "OCTROI_DE_MER", "Octroi de mer"
        OCTROI_DE_MER_REGIONAL = "OCTROI_DE_MER_REGIONAL", "Octroi de mer régional"
        OTHER = "OTHER", "Autre"

    class Method(models.TextChoices):
        BY_VALUE = "BY_VALUE", "Au prorata de la valeur"
        BY_QUANTITY = "BY_QUANTITY", "Au prorata de la quantité"

    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.PROTECT, related_name="landed_costs")
    kind = models.CharField(max_length=24, choices=Kind.choices)
    label = models.CharField(max_length=120, blank=True)
    amount = amount_field(verbose_name="montant (€)")
    allocation_method = models.CharField(max_length=12, choices=Method.choices, default=Method.BY_VALUE)
    supporting_file = models.ForeignKey(
        "core.StoredFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "frais d'approche"
        verbose_name_plural = "frais d'approche"
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="landed_cost_positive"),
            models.CheckConstraint(
                condition=models.Q(
                    kind__in=["FREIGHT", "FORWARDER", "OCTROI_DE_MER", "OCTROI_DE_MER_REGIONAL", "OTHER"]
                ),
                name="landed_cost_kind",
            ),
            models.CheckConstraint(
                condition=models.Q(allocation_method__in=["BY_VALUE", "BY_QUANTITY"]),
                name="landed_cost_method",
            ),
        ]


class DirectPurchase(BaseModel):
    class Kind(models.TextChoices):
        BUYBACK = "BUYBACK", "Rachat à un particulier"
        TRADE_IN = "TRADE_IN", "Reprise"
        ONE_OFF = "ONE_OFF", "Achat ponctuel"

    seller = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    purchased_at = models.DateField("acheté le")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    price = amount_field(verbose_name="prix")
    payment_method = models.CharField(max_length=10)
    receipt = models.OneToOneField(GoodsReceipt, on_delete=models.PROTECT, related_name="direct_purchase")
    register_entry_id = models.UUIDField(null=True, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )

    class Meta:
        verbose_name = "achat direct"
        verbose_name_plural = "achats directs"
        ordering = ["-purchased_at", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(price__gte=0), name="direct_purchase_price_positive"),
            models.CheckConstraint(
                condition=models.Q(kind__in=["BUYBACK", "TRADE_IN", "ONE_OFF"]), name="direct_purchase_kind"
            ),
        ]


class SupplierReturn(BaseModel):
    number = models.CharField(max_length=20, unique=True)
    supplier = models.ForeignKey(
        Supplier, on_delete=models.PROTECT, null=True, blank=True, related_name="returns"
    )
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.PROTECT, related_name="returns")
    status = models.CharField(max_length=6, default="POSTED")
    reason = models.CharField("motif", max_length=300)
    returned_at = models.DateField("retourné le")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )

    class Meta:
        verbose_name = "retour fournisseur"
        ordering = ["-returned_at", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(status="POSTED"), name="supplier_return_status"),
            models.CheckConstraint(condition=~models.Q(reason=""), name="supplier_return_reason"),
        ]


class SupplierReturnLine(BaseModel):
    supplier_return = models.ForeignKey(SupplierReturn, on_delete=models.PROTECT, related_name="lines")
    receipt_line = models.ForeignKey(GoodsReceiptLine, on_delete=models.PROTECT, related_name="return_lines")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField()
    unit_cost = unit_cost_field()
    stock_movement = models.ForeignKey("inventory.StockMovement", on_delete=models.PROTECT, related_name="+")

    class Meta:
        verbose_name = "ligne de retour fournisseur"
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="supplier_return_line_quantity")
        ]


__all__ = [
    "CURRENCIES",
    "DirectPurchase",
    "GoodsReceipt",
    "GoodsReceiptLine",
    "GoodsReceiptStatusChange",
    "LandedCost",
    "PurchaseOrder",
    "PurchaseOrderLine",
    "PurchaseOrderStatusChange",
    "Supplier",
    "SupplierOffer",
    "SupplierReturn",
    "SupplierReturnLine",
]
