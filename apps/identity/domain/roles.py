"""Rôles collaborateurs (SPEC §2) et permissions du lot 0 (SPEC §11).

Les rôles sont des groupes Django créés par migration de données. Chaque lot
ajoute ses permissions à `ROLE_PERMISSIONS` et une migration qui appelle
`sync_roles`. La correspondance complète est tenue dans PERMISSIONS.md.
"""

from django.db import models


class Role(models.TextChoices):
    SUPER_ADMIN = "SUPER_ADMIN", "Super administrateur"
    DIRECTION = "DIRECTION", "Direction"
    RESPONSABLE_COMMERCIAL = "RESPONSABLE_COMMERCIAL", "Responsable commercial"
    COMMERCIAL = "COMMERCIAL", "Commercial"
    GESTIONNAIRE_STOCK = "GESTIONNAIRE_STOCK", "Gestionnaire de stock"
    GESTIONNAIRE_CATALOGUE = "GESTIONNAIRE_CATALOGUE", "Gestionnaire de catalogue"
    COMPTABILITE = "COMPTABILITE", "Comptabilité"
    PREPARATEUR = "PREPARATEUR", "Préparateur"


R = Role

# Lot 1 : catalogue, véhicules, pièces, stock (SPEC §11).
CATALOG_EDIT = {"catalog.view_product", "catalog.change_product", "autodata.manage_reference"}
PUBLISH = {"catalog.publish_product", "catalog.archive_product"}
PRICES = {"catalog.manage_prices"}
COSTS_VIEW = {"catalog.view_costs"}
COSTS_EDIT = {"catalog.manage_costs"}
VEHICLE_CYCLE = {"vehicles.mark_ready", "vehicles.withdraw"}
FITMENTS = {"parts.manage_fitments"}
STOCK_VIEW = {"inventory.view_stock"}
STOCK_EDIT = {"inventory.adjust_stock"}
LOT1_ALL = (
    CATALOG_EDIT
    | PUBLISH
    | PRICES
    | COSTS_VIEW
    | COSTS_EDIT
    | VEHICLE_CYCLE
    | FITMENTS
    | STOCK_VIEW
    | STOCK_EDIT
)
LOT1: dict[str, set[str]] = {
    R.SUPER_ADMIN: LOT1_ALL,
    R.DIRECTION: LOT1_ALL,
    R.RESPONSABLE_COMMERCIAL: CATALOG_EDIT | PUBLISH | PRICES | COSTS_VIEW | VEHICLE_CYCLE | STOCK_VIEW,
    R.COMMERCIAL: {"catalog.view_product"} | STOCK_VIEW,
    R.GESTIONNAIRE_STOCK: {"catalog.view_product"}
    | COSTS_VIEW
    | COSTS_EDIT
    | VEHICLE_CYCLE
    | STOCK_VIEW
    | STOCK_EDIT,
    R.GESTIONNAIRE_CATALOGUE: CATALOG_EDIT | PUBLISH | FITMENTS | STOCK_VIEW,
    R.COMPTABILITE: {"catalog.view_product"} | COSTS_VIEW | COSTS_EDIT | STOCK_VIEW,
    R.PREPARATEUR: {"catalog.view_product"} | VEHICLE_CYCLE | STOCK_VIEW,
}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    R.SUPER_ADMIN: {
        "core.decide_gate",
        "core.manage_settings",
        "core.view_audit_log",
        "identity.manage_users",
        "identity.view_users",
        "core.view_operations",
        "core.requeue_event",
        "notifications.resend_email",
        "crm.view_inquiry",
        "crm.view_all_inquiries",
        "crm.change_inquiry",
    },
    R.DIRECTION: {
        "core.decide_gate",
        "core.manage_settings",
        "core.view_audit_log",
        "identity.view_users",
        "crm.view_inquiry",
        "crm.view_all_inquiries",
        "crm.change_inquiry",
    },
    R.RESPONSABLE_COMMERCIAL: {"crm.view_inquiry", "crm.view_all_inquiries", "crm.change_inquiry"},
    R.COMMERCIAL: {"crm.view_inquiry", "crm.change_inquiry"},
    R.GESTIONNAIRE_STOCK: set(),
    R.GESTIONNAIRE_CATALOGUE: set(),
    R.COMPTABILITE: {"core.view_audit_log"},
    R.PREPARATEUR: set(),
}

# CRM (SPEC §11 « Demandes et prospects ») : le commercial voit les siens et les non attribués.
CRM_LEADS = {"crm.manage_leads", "crm.view_lead"}
for _role in (R.SUPER_ADMIN, R.DIRECTION, R.RESPONSABLE_COMMERCIAL, R.COMMERCIAL):
    LOT1[_role] = LOT1[_role] | CRM_LEADS

# Contenus et pages légales (SPEC §11) : SA, DIR, CAT.
for _role in (R.SUPER_ADMIN, R.DIRECTION, R.GESTIONNAIRE_CATALOGUE):
    LOT1[_role] = LOT1[_role] | {"content.manage_content"}

for _role, _perms in LOT1.items():
    ROLE_PERMISSIONS[_role] = ROLE_PERMISSIONS[_role] | _perms

# Lot 2 : achats et registre (SPEC §11).
#   Commandes fournisseurs : SA DIR STK ✔, RC CPT lecture. Réceptions : SA DIR STK PRE ✔, CPT lecture.
#   Saisir coûts, frais d'approche : SA DIR STK CPT. Achats directs, registre (saisie) : SA DIR RC COM STK.
#   Registre (consultation, export) : SA DIR STK CPT.
PRC_VIEW = {"procurement.view_procurement"}
PRC_ORDERS = {
    "procurement.manage_suppliers",
    "procurement.manage_orders",
    "procurement.send_po",
    "procurement.close_po",
    "procurement.manage_returns",
}
PRC_RECEIPTS = {"procurement.post_receipt"}
PRC_LANDED = {"procurement.manage_landed_costs"}
PRC_DIRECT = {"procurement.record_direct_purchase", "registry.record_entry"}
REG_VIEW = {"registry.view_register"}
LOT2: dict[str, set[str]] = {
    R.SUPER_ADMIN: PRC_VIEW | PRC_ORDERS | PRC_RECEIPTS | PRC_LANDED | PRC_DIRECT | REG_VIEW,
    R.DIRECTION: PRC_VIEW | PRC_ORDERS | PRC_RECEIPTS | PRC_LANDED | PRC_DIRECT | REG_VIEW,
    R.RESPONSABLE_COMMERCIAL: PRC_VIEW | PRC_DIRECT,
    R.COMMERCIAL: PRC_DIRECT,
    R.GESTIONNAIRE_STOCK: PRC_VIEW | PRC_ORDERS | PRC_RECEIPTS | PRC_LANDED | PRC_DIRECT | REG_VIEW,
    R.GESTIONNAIRE_CATALOGUE: set(),
    R.COMPTABILITE: PRC_VIEW | PRC_LANDED | REG_VIEW,
    R.PREPARATEUR: PRC_VIEW | PRC_RECEIPTS,
}
for _role, _perms in LOT2.items():
    ROLE_PERMISSIONS[_role] = ROLE_PERMISSIONS[_role] | _perms


# Lot 3 : vente au comptoir et facturation (SPEC §11).
#   Clients : SA DIR RC COM CPT ; fusion de doublons : DIR seule (PTY-05).
#   Devis : SA DIR RC COM ✔, CPT lecture. Remise au-delà du plafond : SA DIR RC. Vente sous le coût : SA DIR.
#   Commandes (créer, confirmer) : SA DIR RC COM ✔, CPT PRE lecture.
#   Annuler une commande confirmée : SA DIR RC.
#   Préparer, remettre : SA DIR RC COM STK PRE. Dérogation véhicule non soldé : DIR seule.
#   Factures (préparer) : SA DIR RC COM CPT ; émettre : SA DIR CPT. Encaisser : SA DIR RC COM CPT.
#   Contre-passation, remboursement, exports comptables : SA DIR CPT.
PTY_VIEW = {"parties.view_customers"}
PTY_EDIT = {"parties.manage_customers"}
SAL_VIEW = {"sales.view_sales"}
SAL_QUOTES = {"sales.manage_quotes", "sales.send_quote", "sales.record_acceptance"}
SAL_ORDERS = {"sales.create_order", "sales.confirm_order", "sales.cancel_order"}
SAL_CANCEL_CONFIRMED = {"sales.cancel_confirmed_order"}
SAL_DISCOUNT = {"sales.discount_above_limit"}
SAL_BELOW_COST = {"sales.sell_below_cost"}
SAL_FULFIL = {"sales.prepare_fulfillment", "sales.hand_over"}
SAL_RETURNS = {"sales.manage_returns"}
BIL_VIEW = {"billing.view_billing"}
BIL_PREPARE = {"billing.prepare_invoice"}
BIL_ISSUE = {"billing.issue_invoice"}
BIL_PAY = {"billing.record_payment"}
BIL_FIX = {"billing.reverse_payment", "billing.refund_payment"}
BIL_EXPORT = {"billing.export_accounting"}
_LOT3_FULL = (
    PTY_VIEW | PTY_EDIT | SAL_VIEW | SAL_QUOTES | SAL_ORDERS | SAL_CANCEL_CONFIRMED
    | SAL_DISCOUNT | SAL_BELOW_COST
    | SAL_FULFIL | SAL_RETURNS | BIL_VIEW | BIL_PREPARE | BIL_ISSUE | BIL_PAY | BIL_FIX | BIL_EXPORT
)  # fmt: skip
LOT3: dict[str, set[str]] = {
    R.SUPER_ADMIN: _LOT3_FULL,
    R.DIRECTION: _LOT3_FULL | {"parties.merge_parties", "sales.override_vehicle_handover"},
    R.RESPONSABLE_COMMERCIAL: (
        PTY_VIEW
        | PTY_EDIT
        | SAL_VIEW
        | SAL_QUOTES
        | SAL_ORDERS
        | SAL_CANCEL_CONFIRMED
        | SAL_DISCOUNT
        | SAL_FULFIL
        | SAL_RETURNS
        | BIL_VIEW
        | BIL_PREPARE
        | BIL_PAY
    ),  # fmt: skip
    R.COMMERCIAL: PTY_VIEW
    | PTY_EDIT
    | SAL_VIEW
    | SAL_QUOTES
    | SAL_ORDERS
    | SAL_FULFIL
    | BIL_VIEW
    | BIL_PREPARE
    | BIL_PAY,
    R.GESTIONNAIRE_STOCK: SAL_VIEW | SAL_FULFIL | SAL_RETURNS,
    R.GESTIONNAIRE_CATALOGUE: set(),
    R.COMPTABILITE: PTY_VIEW
    | PTY_EDIT
    | SAL_VIEW
    | BIL_VIEW
    | BIL_PREPARE
    | BIL_ISSUE
    | BIL_PAY
    | BIL_FIX
    | BIL_EXPORT,
    R.PREPARATEUR: SAL_VIEW | SAL_FULFIL,
}
for _role, _perms in LOT3.items():
    ROLE_PERMISSIONS[_role] = ROLE_PERMISSIONS[_role] | _perms

# Lot 5 : pilotage (SPEC §5.18, §11 « Indicateurs financiers »). Les indicateurs d'activité
# (stock, devis, commandes, délais) sont ouverts à tous les rôles ; les indicateurs financiers
# (CA, marge, encaissements, valeur du stock, paiements en attente) à SA, DIR, RC et CPT.
RPT_VIEW = {"reporting.view_reports"}
RPT_FIN = {"reporting.view_financials"}
LOT5: dict[str, set[str]] = {
    R.SUPER_ADMIN: RPT_VIEW | RPT_FIN,
    R.DIRECTION: RPT_VIEW | RPT_FIN,
    R.RESPONSABLE_COMMERCIAL: RPT_VIEW | RPT_FIN,
    R.COMMERCIAL: RPT_VIEW,
    R.GESTIONNAIRE_STOCK: RPT_VIEW,
    R.GESTIONNAIRE_CATALOGUE: RPT_VIEW,
    R.COMPTABILITE: RPT_VIEW | RPT_FIN,
    R.PREPARATEUR: RPT_VIEW,
}
for _role, _perms in LOT5.items():
    ROLE_PERMISSIONS[_role] = ROLE_PERMISSIONS[_role] | _perms
