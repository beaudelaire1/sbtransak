# Permissions

Matrice cible : SPEC.md §11. Source dans le code : `apps/identity/domain/roles.py`.
Les permissions sont vérifiées côté serveur par le cas d'usage (`@use_case(permission=…)`)
et par les vues. Les gabarits masquent des boutons mais ne sécurisent rien.

## Accès aux surfaces

| Surface | Condition |
|---|---|
| Site public | Aucune |
| `/compte/` | Compte connecté |
| `/gestion/` | Compte actif, profil collaborateur actif, double authentification active. Session de 8 h, expiration après 30 min d'inactivité. |
| Admin Django | `SUPER_ADMIN` (superutilisateur) avec double authentification |

## Permissions du lot 0

| Permission | Capacité (SPEC §11) | SA | DIR | RC | COM | STK | CAT | CPT | PRE |
|---|---|---|---|---|---|---|---|---|---|
| `core.decide_gate` | Verrous de décision | ✔ | ✔ | — | — | — | — | — | — |
| `core.manage_settings` | Paramètres métier | ✔ | ✔ | — | — | — | — | — | — |
| `core.view_audit_log` | Journal d'audit | ✔ | ✔ | — | — | — | — | L | — |
| `identity.manage_users` | Utilisateurs et rôles | ✔ | — | — | — | — | — | — | — |
| `identity.view_users` | Utilisateurs et rôles (lecture) | ✔ | L | — | — | — | — | — | — |
| `crm.view_inquiry` | Demandes | ✔ | ✔ | ✔ | ✔ | — | — | — | — |
| `crm.view_all_inquiries` | Toutes les demandes (sinon : les siennes et les non attribuées) | ✔ | ✔ | ✔ | — | — | — | — | — |
| `crm.change_inquiry` | Traiter une demande | ✔ | ✔ | ✔ | ✔ | — | — | — | — |
| `core.view_operations` | Supervision technique (outbox, tâches, e-mails) | ✔ | — | — | — | — | — | — | — |
| `core.requeue_event` | Relancer un événement en quarantaine | ✔ | — | — | — | — | — | — | — |
| `notifications.resend_email` | Renvoyer un e-mail en échec | ✔ | — | — | — | — | — | — | — |

Règles de gestion des collaborateurs (`identity.manage_users`) : personne ne retire ses propres droits
ni ne désactive son propre compte ; le dernier `SUPER_ADMIN` actif ne peut être ni rétrogradé ni désactivé ;
seul un superutilisateur attribue le rôle `SUPER_ADMIN`. Une désactivation ferme immédiatement les sessions ouvertes.
Un collaborateur invité reçoit un lien pour choisir son mot de passe ; ce lien est calculé à l'envoi et n'est jamais stocké.

Chaque lot ajoute ses permissions à `ROLE_PERMISSIONS` et une migration de données qui appelle
`sync_role_permissions(apps, ["<module>"])`. Une permission pas encore créée est ignorée par la synchronisation
et rattachée par la migration de rôles de son module. Les permissions de `core` sont rattachées par une migration
d'`identity` (`0003_operations_roles`), `core` ne pouvant importer aucun autre module.

## Permissions du lot 1

Tableau généré depuis `ROLE_PERMISSIONS` (apps/identity/domain/roles.py), qui fait foi.

| Permission | SA | DIR | RC | COM | STK | CAT | CPT | PRE |
|---|---|---|---|---|---|---|---|---|
| `autodata.manage_reference` | ✔ | ✔ | ✔ | — | — | ✔ | — | — |
| `catalog.archive_product` | ✔ | ✔ | ✔ | — | — | ✔ | — | — |
| `catalog.change_product` | ✔ | ✔ | ✔ | — | — | ✔ | — | — |
| `catalog.manage_costs` | ✔ | ✔ | — | — | ✔ | — | ✔ | — |
| `catalog.manage_prices` | ✔ | ✔ | ✔ | — | — | — | — | — |
| `catalog.publish_product` | ✔ | ✔ | ✔ | — | — | ✔ | — | — |
| `catalog.view_costs` | ✔ | ✔ | ✔ | — | ✔ | — | ✔ | — |
| `catalog.view_product` | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| `content.manage_content` | ✔ | ✔ | — | — | — | ✔ | — | — |
| `crm.manage_leads` | ✔ | ✔ | ✔ | ✔ | — | — | — | — |
| `crm.view_lead` | ✔ | ✔ | ✔ | ✔ | — | — | — | — |
| `inventory.adjust_stock` | ✔ | ✔ | — | — | ✔ | — | — | — |
| `inventory.view_stock` | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| `parts.manage_fitments` | ✔ | ✔ | — | — | — | ✔ | — | — |
| `vehicles.mark_ready` | ✔ | ✔ | ✔ | — | ✔ | — | — | ✔ |
| `vehicles.withdraw` | ✔ | ✔ | ✔ | — | ✔ | — | — | ✔ |

Règles : un commercial ne voit que ses demandes, ses prospects et ses relances, plus les demandes non attribuées (CRM-09, objet hors périmètre = 404) et ne peut s'attribuer une demande qu'à lui-même. Les coûts et la marge d'un véhicule ne s'affichent qu'avec `catalog.manage_costs`. L'import (Excel ou CSV) des pièces exige `catalog.change_product` (et `inventory.adjust_stock` pour un stock initial), celui des prix en masse `catalog.manage_prices`, celui des clients `crm.manage_leads`. Les exports Excel des listes suivent la permission de l'écran ; coûts et PMP n'y figurent qu'avec `catalog.view_costs`, les montants encaissés qu'avec `billing.view_billing`. L'export des tiers (données personnelles) est tracé dans le journal d'accès (`export.clients`).

## Permissions du lot 2

| Permission | SA | DIR | RC | COM | STK | CAT | CPT | PRE |
|---|---|---|---|---|---|---|---|---|
| `procurement.close_po` | ✔ | ✔ | — | — | ✔ | — | — | — |
| `procurement.manage_landed_costs` | ✔ | ✔ | — | — | ✔ | — | ✔ | — |
| `procurement.manage_orders` | ✔ | ✔ | — | — | ✔ | — | — | — |
| `procurement.manage_returns` | ✔ | ✔ | — | — | ✔ | — | — | — |
| `procurement.manage_suppliers` | ✔ | ✔ | — | — | ✔ | — | — | — |
| `procurement.post_receipt` | ✔ | ✔ | — | — | ✔ | — | — | ✔ |
| `procurement.record_direct_purchase` | ✔ | ✔ | ✔ | ✔ | ✔ | — | — | — |
| `procurement.send_po` | ✔ | ✔ | — | — | ✔ | — | — | — |
| `procurement.view_procurement` | ✔ | ✔ | ✔ | — | ✔ | — | ✔ | ✔ |
| `registry.record_entry` | ✔ | ✔ | ✔ | ✔ | ✔ | — | — | — |
| `registry.view_register` | ✔ | ✔ | — | — | ✔ | — | ✔ | — |

Règles : les prix d'achat, frais répartis et coûts unitaires ne s'affichent qu'avec `catalog.view_costs` (un
préparateur réceptionne les quantités sans voir les prix). Le registre ne s'affiche qu'avec
`registry.view_register` et toujours après saisie d'un motif ; liste, identité d'un vendeur et export PDF sont
tracés (REG-05, conservés un an). Une rectification exige `registry.record_entry` et `registry.view_register`.

## Permissions du lot 3

| Permission | SA | DIR | RC | COM | STK | CAT | CPT | PRE |
|---|---|---|---|---|---|---|---|---|
| `billing.export_accounting` | ✔ | ✔ | — | — | — | — | ✔ | — |
| `billing.issue_invoice` | ✔ | ✔ | — | — | — | — | ✔ | — |
| `billing.prepare_invoice` | ✔ | ✔ | ✔ | ✔ | — | — | ✔ | — |
| `billing.record_payment` | ✔ | ✔ | ✔ | ✔ | — | — | ✔ | — |
| `billing.refund_payment` | ✔ | ✔ | — | — | — | — | ✔ | — |
| `billing.reverse_payment` | ✔ | ✔ | — | — | — | — | ✔ | — |
| `billing.view_billing` | ✔ | ✔ | ✔ | ✔ | — | — | ✔ | — |
| `parties.manage_customers` | ✔ | ✔ | ✔ | ✔ | — | — | ✔ | — |
| `parties.merge_parties` | — | ✔ | — | — | — | — | — | — |
| `parties.view_customers` | ✔ | ✔ | ✔ | ✔ | — | — | ✔ | — |
| `sales.cancel_confirmed_order` | ✔ | ✔ | ✔ | — | — | — | — | — |
| `sales.cancel_order` | ✔ | ✔ | ✔ | ✔ | — | — | — | — |
| `sales.confirm_order` | ✔ | ✔ | ✔ | ✔ | — | — | — | — |
| `sales.create_order` | ✔ | ✔ | ✔ | ✔ | — | — | — | — |
| `sales.discount_above_limit` | ✔ | ✔ | ✔ | — | — | — | — | — |
| `sales.hand_over` | ✔ | ✔ | ✔ | ✔ | ✔ | — | — | ✔ |
| `sales.manage_quotes` | ✔ | ✔ | ✔ | ✔ | — | — | — | — |
| `sales.manage_returns` | ✔ | ✔ | ✔ | — | ✔ | — | — | — |
| `sales.override_vehicle_handover` | — | ✔ | — | — | — | — | — | — |
| `sales.prepare_fulfillment` | ✔ | ✔ | ✔ | ✔ | ✔ | — | — | ✔ |
| `sales.record_acceptance` | ✔ | ✔ | ✔ | ✔ | — | — | — | — |
| `sales.sell_below_cost` | ✔ | ✔ | — | — | — | — | — | — |
| `sales.send_quote` | ✔ | ✔ | ✔ | ✔ | — | — | — | — |
| `sales.view_sales` | ✔ | ✔ | ✔ | ✔ | ✔ | — | ✔ | ✔ |

Règles : la remise au-delà du plafond (paramètre, 10 % par défaut) exige `sales.discount_above_limit`, la vente
sous le coût de revient `sales.sell_below_cost` ; chaque dérogation est tracée dans l'audit. La remise d'une
commande non soldée, véhicule ou pièces, exige `sales.override_vehicle_handover` et un motif (BR-14 étendue
le 2026-12-11, voir DECISIONS.md). L'annulation d'une commande
réglée ou facturée exige d'abord le remboursement et les avoirs (BR-32). Les marges ne s'affichent qu'avec
`catalog.view_costs`. Un justificatif d'identité est enregistré chiffré et n'est jamais réaffiché.

## Espace client (lot 4)

Le client n'a aucune permission Django : chaque cas d'usage du client (`attach_web_account`,
`update_my_profile`, `save_my_address`, `set_my_consent`, `add_favorite`, `submit_online_order`,
`cancel_my_order`, `accept_my_quote`, `request_withdrawal`, `close_own_account`) déduit le client de
l'utilisateur connecté et refuse tout objet d'un autre client (404 dans les écrans). Un compte collaborateur
ne commande pas en ligne. Le rejet d'une commande en ligne exige `sales.confirm_order`.

## Pilotage (lot 5)

| Permission | SA | DIR | RC | COM | STK | CAT | CPT | PRE |
|---|---|---|---|---|---|---|---|---|
| `reporting.view_reports` | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| `reporting.view_financials` | ✔ | ✔ | ✔ | — | — | — | ✔ | — |

`view_reports` ouvre `/gestion/indicateurs/` avec les indicateurs d'activité (stock, devis, commandes,
transformation, délais, pièces populaires). `view_financials` (RPT-06, SPEC §11 « Indicateurs financiers »)
ajoute CA commandé, facturé, encaissé, marge brute et taux de marge, valeur du stock et paiements en attente :
sans elle, ces indicateurs ne sont ni calculés, ni affichés, ni exportés.

## Créer un collaborateur

```powershell
python manage.py create_staff prenom.nom@exemple.fr --role COMMERCIAL --ref COM-002 --first-name Prénom --last-name Nom
```

La double authentification est exigée à la première ouverture de `/gestion/`.
