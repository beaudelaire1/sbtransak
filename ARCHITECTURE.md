# ARCHITECTURE — SB Transak Guyane

**Version :** 1.0 · 3 décembre 2026
**Statut :** proposée, à valider avant le lot 0
**Auteur :** Trait d'Union Studio
**Documents liés :** `SPEC.md` (exigences, modèle de données, règles), `DECISIONS.md` (registre des ADR), `DEPLOYMENT.md` (procédures)

---

## 0. Résumé

La plateforme est un **monolithe modulaire Django** découpé en **contextes métier**. La CI vérifie leurs frontières.

- Chaque module possède ses tables et n'expose qu'une façade (`api.py`).
- Les effets différés passent par des **événements de domaine**, stockés dans une **outbox transactionnelle**.
- PostgreSQL est l'**unique système d'état** : données, file de tâches et cache.
- Les invariants critiques sont garantis **en base**, et pas seulement dans le code Python : stock, réservations, numérotation, immutabilité des documents.

L'architecture repose sur **six mécanismes uniques**, réutilisés par tous les modules. Aucun module ne réinvente le sien.

| # | Mécanisme | Remplace dans le plan v1.0 |
|---|---|---|
| M1 | Cas d'usage transactionnel : une action = une transaction = une trace d'audit = des événements | Logique dispersée entre vues, signaux et services |
| M2 | Grand livre de stock unique, pour les véhicules (suivi sériel) et les pièces (sériel ou vrac) | `Reservation` véhicule et `PartStock` séparés, deux logiques de disponibilité |
| M3 | Moteur de prix et moteur de taxes uniques, valeurs figées sur chaque ligne | Prix et taxes recalculés à plusieurs endroits |
| M4 | Machines à états déclarées et historisées | Statuts libres, jamais énumérés |
| M5 | Documents légaux numérotés sans trou, immuables, scellés (empreinte SHA-256) | Facture modifiable, numérotation non spécifiée |
| M6 | Tiers unique (modèle *Party*) pour clients, fournisseurs et vendeurs d'occasion | Client confondu avec le compte web, fournisseur à part |

Principe directeur : **une information = un propriétaire = un endroit**. Tout statut qui peut se calculer n'est pas stocké : paiement, exécution, disponibilité (ADR-003).

---

## 1. Moteurs d'architecture

### 1.1 Attributs de qualité, par ordre de priorité

| Rang | Attribut | Scénario de validation |
|---|---|---|
| 1 | Intégrité commerciale | Deux vendeurs valident en même temps la dernière pièce : une seule vente aboutit, l'autre obtient un message explicite. Aucune quantité négative n'est possible, ni par l'admin Django ni par un script. |
| 2 | Traçabilité et conformité | Une facture émise se reproduit à l'identique dix ans plus tard (données figées et PDF scellé). Toute modification d'un prix d'achat est attribuable à une personne, une date et une adresse IP. |
| 3 | Sécurité | Un client qui change un identifiant dans l'URL obtient une 404. Un collaborateur sans double authentification n'accède pas à `/gestion/`. |
| 4 | Maintenabilité | Un module qui importe autre chose que la façade d'un module dont il dépend fait échouer la CI. Chaque règle métier est écrite à un seul endroit. |
| 5 | Récupérabilité | Perte de données maximale (RPO) de 15 minutes, remise en service (RTO) en 4 heures, restauration testée chaque mois. |
| 6 | Performance perçue depuis la Guyane | Premier chargement du catalogue sur mobile : moins de 500 Ko transférés. Temps serveur p95 sous 300 ms. Un seul aller-retour réseau par interaction. |
| 7 | Extensibilité | Ajouter un prestataire (paiement, SMS, données automobiles) revient à écrire un adaptateur, sans toucher aux modules métier. |

### 1.2 Contraintes

- Stack imposée : Python, Django, PostgreSQL, gabarits Django, HTMX, Alpine.js, Tailwind CSS 4.
- Équipe de développement réduite : chaque service à exploiter est un coût direct.
- Utilisateurs en Guyane, hébergement probable en France métropolitaine, donc une latence transatlantique sur chaque aller-retour.
- Cadre légal : TVA provisoirement non applicable en Guyane (art. 294 du CGI), octroi de mer, droit de la consommation français, registre des objets mobiliers, RGPD.
- Hors périmètre : gestion d'entrepôt, emplacements physiques, multi-dépôts.

### 1.3 Hypothèses de dimensionnement (à confirmer, D-15)

Un établissement, au plus 15 collaborateurs, 1 000 véhicules par an, 50 000 références de pièces, 50 000 visites par mois, 200 commandes par jour.

Ces volumes tiennent largement sur un seul serveur PostgreSQL et un seul serveur applicatif. Aucune répartition horizontale n'est prévue avant les seuils mesurés du §11.

---

## 2. Contexte

```mermaid
flowchart LR
    V["Visiteur"] --> P
    C["Client particulier ou pro"] --> P
    S["Collaborateur SB Transak"] --> P
    P["Plateforme SB Transak<br/>(monolithe Django)"]
    P --> E["E-mail transactionnel"]
    P --> O["Stockage objet et CDN"]
    P --> B["Sauvegardes hors site"]
    P --> M["Supervision et suivi d'erreurs"]
    P -. "futur, via adaptateur" .-> PSP["Prestataire de paiement"]
    P -. "futur, via adaptateur" .-> AD["Données automobiles, compatibilités OEM"]
    P -. "export" .-> CPTA["Logiciel comptable"]
    P -. "futur, via adaptateur" .-> SMS["SMS, WhatsApp Business"]
```

Le site sert trois surfaces depuis une même application :

| Surface | Préfixe | Utilisateurs | Authentification |
|---|---|---|---|
| Site public | `/` | Visiteurs, clients | Aucune |
| Espace client | `/compte/` | Clients | Session, e-mail vérifié |
| Gestion | `/gestion/` | Collaborateurs | Session et double authentification obligatoire |
| Admin Django | chemin non devinable | `SUPER_ADMIN` | Session et double authentification obligatoire |

---

## 3. Style architectural

### 3.1 Choix et alternatives écartées

| Option | Verdict | Raison |
|---|---|---|
| **Monolithe modulaire, frontières vérifiées** | **Retenu** | Transactions ACID entre stock, ventes et factures. Un seul déploiement. Des frontières aussi nettes que des services, sans le coût réseau. |
| Microservices | Écarté | Transactions distribuées sur le stock et les factures, exploitation hors de portée de l'équipe |
| Monolithe Django classique (applications sans règles) | Écarté | Érosion rapide : imports croisés, logique dans les vues et les signaux, cycles |
| SPA et API JSON | Écarté | Logique dupliquée côté navigateur, contraire au §3.3 du plan |

### 3.2 Contrat de module

| Règle | Énoncé | Vérification |
|---|---|---|
| R1 | Un module possède ses tables. Seul son code y écrit. | Revue, tests d'architecture |
| R2 | Les autres modules n'utilisent que son `api.py` : fonctions et objets de transfert immuables (DTO). Il est interdit d'importer `models`, `services` ou `selectors` d'un autre module. | `import-linter` (contrat *forbidden*) |
| R3 | Les dépendances suivent le graphe du §4.2, sans cycle. Une clé étrangère ne pointe que vers un module dont on dépend, et elle est déclarée par chaîne (`"catalog.Product"`). | `import-linter` (contrat *layers*), test sur les clés étrangères |
| R4 | Une cohérence immédiate passe par un appel de façade dans la même transaction. Un effet qui peut attendre passe par un événement. | Revue |
| R5 | Aucun signal Django ne porte de logique métier. | Test : aucun `receiver` hors de `core` |
| R6 | Les pages qui mêlent plusieurs modules sont assemblées par une application de composition (`storefront`, `account`, `backoffice`), qui lit via les façades. | `import-linter` |
| R7 | Aucun calcul monétaire en `float`, aucun calcul monétaire en JavaScript. | Test d'architecture, revue |

---

## 4. Modules

### 4.1 Carte des contextes

| Module | Responsabilité | Agrégats possédés | Événements publiés |
|---|---|---|---|
| `core` | Fondations techniques : argent, temps, machines à états, audit, outbox, séquences, fichiers, paramètres, verrous de décision | `AuditEntry`, `OutboxEvent`, `NumberSequence`, `StoredFile`, `BusinessSettings`, `DecisionGate` | — |
| `identity` | Comptes, authentification, double authentification, rôles collaborateurs | `User`, `StaffProfile` | `identity.user_registered` |
| `parties` | Tiers (personnes, sociétés), clients, adresses, consentements, justificatifs d'identité | `Party`, `Customer`, `Address`, `Consent`, `IdentityRecord` | `parties.customer_created` |
| `autodata` | Référentiel automobile : constructeurs, modèles, configurations, équipements | `Make`, `VehicleModel`, `VehicleConfiguration`, `Feature` | — |
| `catalog` | Produit vendable, catégories, marques, médias, publication, prix, promotions | `Product`, `Category`, `Brand`, `ProductImage`, `Promotion` | `catalog.product_published`, `catalog.product_unpublished`, `catalog.price_changed` |
| `vehicles` | Fiche technique du véhicule, préparation, frais rattachés | `Vehicle`, `VehicleCostLine` | `vehicles.vehicle_ready` |
| `parts` | Fiche pièce, références OEM et fabricants, compatibilités | `Part`, `PartReference`, `Fitment` | — |
| `inventory` | Grand livre de stock, allocations, inventaires, seuils | `StockItem`, `StockMovement`, `Allocation`, `StockCount` | `inventory.stock_low`, `inventory.allocation_expired` |
| `procurement` | Fournisseurs, offres, commandes fournisseurs, réceptions, frais d'approche, achats directs, retours fournisseurs | `Supplier`, `SupplierOffer`, `PurchaseOrder`, `GoodsReceipt`, `LandedCost`, `DirectPurchase`, `SupplierReturn` | `procurement.goods_received` |
| `registry` | Registre des objets mobiliers d'occasion | `RegisterEntry` | `registry.entry_recorded` |
| `crm` | Demandes entrantes, prospects, interactions, relances | `Inquiry`, `Lead`, `Interaction`, `FollowUp` | `crm.inquiry_received`, `crm.lead_closed` |
| `sales` | Panier, devis, commandes, exécution (retrait ou livraison), retours, rétractation | `Cart`, `Quote`, `Order`, `Fulfillment`, `CustomerReturn` | `sales.quote_sent`, `sales.order_submitted`, `sales.order_confirmed`, `sales.order_cancelled`, `sales.fulfillment_completed` |
| `billing` | Factures, factures d'acompte, avoirs, règlements, remboursements, exports comptables | `Invoice`, `Payment`, `Refund` | `billing.invoice_issued`, `billing.payment_recorded`, `billing.refund_recorded` |
| `content` | Documents légaux versionnés, FAQ, bannières, vitrines | `LegalDocument`, `FaqEntry`, `Banner`, `Showcase` | `content.legal_document_published` |
| `notifications` | Notifications internes, e-mails, journal d'envoi | `Notification`, `EmailMessage` | — |
| `reporting` | Indicateurs, instantanés quotidiens, exports | `KpiSnapshot` | — |
| `storefront` | Composition du site public : accueil, recherche globale, pages statiques | — | — |
| `account` | Composition de l'espace client | — | — |
| `backoffice` | Composition de la gestion : navigation, tableau de bord, recherche interne | — | — |

### 4.2 Graphe de dépendances

Une flèche `A --> B` signifie « A dépend de B ». Le graphe est acyclique et vérifié par `import-linter`.

```mermaid
flowchart BT
    core
    identity --> core
    parties --> identity
    autodata --> core
    content --> core
    catalog --> autodata
    vehicles --> catalog
    parts --> catalog
    inventory --> catalog
    procurement --> inventory
    procurement --> parts
    procurement --> parties
    registry --> parties
    registry --> catalog
    crm --> parties
    crm --> catalog
    sales --> inventory
    sales --> parties
    sales --> vehicles
    sales --> crm
    sales --> content
    billing --> sales
    notifications --> billing
    reporting --> billing
    reporting --> procurement
    storefront --> reporting
    account --> billing
    backoffice --> reporting
    backoffice --> registry
```

Le schéma ne montre que les dépendances directes nécessaires. Les dépendances transitives sont autorisées : `sales` peut lire `catalog`, puisque `inventory` en dépend.

Couches, de la plus basse à la plus haute :

| Couche | Modules |
|---|---|
| 0. Fondations | `core` |
| 1. Référentiels | `identity`, `parties`, `autodata`, `content` |
| 2. Offre | `catalog`, puis `vehicles`, `parts` |
| 3. Disponibilité et approvisionnement | `inventory`, puis `procurement`, `registry` |
| 4. Relation et vente | `crm`, puis `sales` |
| 5. Finance | `billing` |
| 6. Transverse en lecture | `notifications`, `reporting` |
| 7. Composition | `storefront`, `account`, `backoffice` |

Un module ne dépend jamais d'une couche supérieure. Quand une couche basse doit réagir à un fait d'une couche haute, elle s'abonne à un événement. Exemple : `crm` clôt un prospect sur `sales.order_confirmed`, et le gestionnaire d'événements vit dans `crm`, qui ne s'abonne qu'à des noms d'événements, pas à du code de `sales`.

> Exception documentée : un gestionnaire d'événements reçoit un `payload` sérialisé (identifiants et valeurs simples). Il n'importe jamais le code du module émetteur. La dépendance reste donc à sens unique.

### 4.3 Anatomie d'un module

```text
apps/<module>/
├── api.py            # façade publique : fonctions et DTO immuables, seul point d'entrée externe
├── domain/           # règles pures, sans ORM ni requête : objets valeur, calculs, transitions
├── models/           # persistance : champs, contraintes PostgreSQL, propriétés simples
├── services/         # cas d'usage en écriture (M1), un fichier par cas d'usage
├── selectors/        # lectures et requêtes complexes, querysets optimisés
├── events.py         # dataclasses des événements publiés, versionnées
├── handlers.py       # abonnements aux événements d'autres modules
├── policies.py       # autorisations au niveau objet
├── forms/            # validation des entrées
├── web/
│   ├── public.py     # vues du site public (si le module en a)
│   ├── account.py    # vues de l'espace client
│   ├── gestion.py    # vues de la gestion
│   └── urls.py
├── templates/<module>/
├── admin.py          # admin Django : référentiels seulement, flux sensibles en lecture seule
├── tasks.py          # tâches asynchrones
├── migrations/
└── tests/
```

Répartition des responsabilités :

| Couche | Contient | Ne contient jamais |
|---|---|---|
| `domain/` | Règles testables sans base : calcul de prix, transitions autorisées, normalisation d'une référence | Requêtes, accès réseau, `request` |
| `models/` | Champs, `Meta.constraints`, index, propriétés dérivées locales | Logique impliquant plusieurs agrégats, envoi d'e-mail |
| `services/` | Orchestration d'un cas d'usage, verrous, appels de façades, émission d'événements | Rendu HTML, lecture de `request` |
| `selectors/` | Querysets avec `select_related` et `prefetch_related`, annotations | Écritures |
| `web/` | Lecture de la requête, formulaire, appel d'un service ou d'un sélecteur, rendu | Règle métier, requête ORM complexe |

L'ORM Django sert de *data mapper*. Aucune couche de dépôts (*repositories*) n'est ajoutée : elle doublerait l'ORM sans bénéfice à cette échelle.

### 4.4 Exemple de façade

```python
# apps/inventory/api.py
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

@dataclass(frozen=True, slots=True)
class Availability:
    product_id: UUID
    tracking: str          # "SERIAL" ou "BULK"
    on_hand: int
    allocated: int

    @property
    def available(self) -> int:
        return self.on_hand - self.allocated

@dataclass(frozen=True, slots=True)
class AllocationRef:
    id: UUID
    expires_at: datetime | None

def availability_for(product_ids: list[UUID]) -> dict[UUID, Availability]: ...

def allocate(*, product_id: UUID, quantity: int, holder: str,
             expires_at: datetime | None, actor_id: UUID) -> AllocationRef:
    """Réserve du stock. À appeler dans une transaction ouverte.
    Lève StockUnavailable si la quantité disponible est insuffisante."""

def release(*, allocation_id: UUID, reason: str, actor_id: UUID) -> None: ...

def consume(*, allocation_id: UUID, actor_id: UUID) -> UUID:
    """Transforme l'allocation en sortie de stock. Renvoie l'identifiant du mouvement."""
```

---

## 5. Mécanismes transverses

### 5.1 M1 — Cas d'usage transactionnel

Toute écriture métier passe par un cas d'usage décoré par `core.usecase`. Le décorateur :

1. ouvre `transaction.atomic()` ;
2. vérifie la permission déclarée, côté serveur ;
3. fournit un contexte (`actor`, `request_id`, adresse IP) ;
4. collecte les événements émis et les écrit dans `OutboxEvent`, dans la même transaction ;
5. écrit l'entrée d'audit dans la même transaction ;
6. programme les effets locaux après validation (`transaction.on_commit`).

```python
# apps/sales/services/confirm_order.py
from apps.core.usecase import UseCaseContext, use_case
from apps.inventory import api as inventory
from apps.vehicles import api as vehicles

@use_case(permission="sales.confirm_order", audit="order.confirm")
def confirm_order(ctx: UseCaseContext, *, order_id: UUID) -> Order:
    order = Order.objects.select_for_update().get(pk=order_id)
    for line in order.lines.order_by("product_id"):        # ordre de verrouillage fixe
        vehicles.assert_sellable(line.product_id)            # lève si véhicule en préparation
        if line.allocation_id is None:
            ref = inventory.allocate(
                product_id=line.product_id, quantity=line.quantity,
                holder=f"sales.order_line:{line.pk}",
                expires_at=reservation_deadline(ctx, line), actor_id=ctx.actor.id,
            )
            line.allocation_id = ref.id
            line.save(update_fields=["allocation_id"])
    order.transition_to(Order.Status.CONFIRMED, ctx=ctx)    # M4 : contrôle et historique
    ctx.emit(OrderConfirmed(order_id=order.id, customer_id=order.customer_id))
    return order
```

Les vues n'écrivent jamais directement dans un modèle métier. L'admin Django n'expose en écriture que les référentiels. Les agrégats sensibles (stock, ventes, finance, registre) y sont en lecture seule.

### 5.2 Concurrence et verrouillage

| Situation | Mécanisme |
|---|---|
| Ressource rare : dernière pièce, véhicule, numéro de facture | Verrou pessimiste `select_for_update()` dans le cas d'usage, et contrainte PostgreSQL en dernier recours |
| Édition concurrente d'une fiche en gestion | Verrou optimiste : champ `version`, comparé à l'enregistrement. Un conflit renvoie le formulaire avec les deux valeurs. |
| Interblocage | Ordre global de verrouillage : `Order` → `StockItem` par `product_id` croissant → `Invoice` → `NumberSequence` |
| Double soumission (clic répété, rejeu réseau) | Clé d'idempotence unique sur les commandes soumises, les règlements et les mouvements |

### 5.3 Événements de domaine et outbox (ADR-005)

```mermaid
sequenceDiagram
    participant UC as Cas d'usage
    participant DB as PostgreSQL
    participant W as Worker
    participant H as Gestionnaire (autre module)
    UC->>DB: écrit l'agrégat, l'audit et OutboxEvent (une transaction)
    W->>DB: SELECT ... FOR UPDATE SKIP LOCKED sur OutboxEvent non traités
    W->>H: appelle chaque gestionnaire abonné
    H->>DB: traite, puis enregistre (event_id, handler) dans ProcessedEvent
    W->>DB: marque l'événement traité, ou programme un nouvel essai
```

- **Nom versionné** : `sales.order_confirmed.v1`. Un changement incompatible crée une `v2`, émise en parallèle pendant la transition.
- **Payload minimal** : identifiants et valeurs figées utiles. Le gestionnaire relit ce dont il a besoin via les façades.
- **Idempotence** : unicité `(event_id, handler)` dans `ProcessedEvent`. Un gestionnaire peut être rejoué sans effet double.
- **Échecs** : reprise avec délai croissant, mise en quarantaine après 8 essais, alerte (§8.5).
- Aucun e-mail ni aucun appel externe n'est fait dans la transaction métier : tout passe par l'outbox.

### 5.4 M4 — Machines à états

- Chaque agrégat à statut déclare ses transitions dans `domain/states.py` : état de départ, état d'arrivée, permission, garde.
- `core.fsm.StatefulModel.transition_to()` vérifie la transition, exécute la garde et écrit une ligne d'historique (`<Agrégat>StatusChange` : de, vers, acteur, date, motif).
- Une `CheckConstraint` limite la colonne aux valeurs déclarées.
- Un test d'architecture interdit toute affectation directe de `status` hors de `transition_to()`.
- Les états et transitions de chaque agrégat sont spécifiés dans `SPEC.md` §7.

### 5.5 M3 — Argent, taxes, arrondis

- Objet valeur `core.money.Money(amount: Decimal, currency="EUR")`. Opérations interdites entre devises différentes.
- Stockage : `numeric(12,2)` pour les montants, `numeric(14,4)` pour les coûts unitaires et le prix moyen pondéré.
- Arrondi : `ROUND_HALF_UP` au centime, **à la ligne**. Un total est la somme des lignes arrondies, jamais l'arrondi d'une somme.
- Devise de vente unique : l'euro. Un achat en devise étrangère est converti à la réception, avec le taux enregistré sur la réception.
- **Moteur de taxes** (`billing.domain.tax`) : `TaxRule(tax_category, territory, valid_from) → (taux, mention légale)`. Configuration par défaut pour la Guyane : taux 0 et mention d'exonération au titre de l'article 294 du CGI, sous réserve de validation (D-11).
- Le navigateur n'additionne jamais de montants : tout total affiché vient du serveur.

### 5.6 M3 — Moteur de prix

`catalog.domain.pricing` est l'**unique** implémentation du prix de vente :

```text
prix_effectif(produit, instant, client) =
    prix_catalogue
    − meilleure promotion applicable (pas de cumul)
    [ − grille tarifaire professionnelle : point d'extension, désactivé tant que D-19 n'est pas tranchée ]
```

- Il expose `compute()` pour un produit et `annotate(queryset)` pour filtrer et trier en SQL. Un test vérifie que les deux donnent le même résultat sur un jeu de données de référence.
- Le panier, le devis, la commande et le site public l'appellent tous. Le prix est **figé** sur la ligne de devis ou de commande au moment de sa création, avec son origine (promotion appliquée).
- Une dérogation manuelle exige la permission `sales.override_price`. Vendre sous le coût de revient exige `sales.sell_below_cost`.

### 5.7 M2 — Grand livre de stock (ADR-002)

```mermaid
flowchart LR
    R["Réception fournisseur"] -->|"PURCHASE_RECEIPT +n"| L
    DP["Achat direct, rachat"] -->|"PURCHASE_RECEIPT +1"| L
    A["Allocation (devis accepté, commande)"] -->|"ALLOCATE"| L
    F["Remise au client"] -->|"SALE −n"| L
    CR["Retour client"] -->|"CUSTOMER_RETURN +n"| L
    SR["Retour fournisseur"] -->|"SUPPLIER_RETURN −n"| L
    INV["Inventaire"] -->|"ADJUSTMENT ±n"| L
    L["StockMovement<br/>(ajout seul)"] --> P["StockItem<br/>on_hand, allocated, avg_cost<br/>(projection)"]
```

- **Un `StockItem` par produit vendable**, avec un mode de suivi :
  - `SERIAL` : unité individualisée, quantité 0 ou 1 (véhicule, pièce d'occasion unique) ;
  - `BULK` : quantité fongible (pièce neuve).
- **`StockMovement` est la source de vérité.** Chaque mouvement porte deux écarts signés : `delta_on_hand` et `delta_allocated`. Les mouvements sont en ajout seul (trigger).
- **`StockItem` est une projection** mise à jour dans la même transaction que le mouvement. Contraintes en base :
  - `on_hand >= 0` ;
  - `0 <= allocated <= on_hand` ;
  - `tracking = 'SERIAL'` implique `on_hand <= 1`.
- La réservation d'un véhicule est une allocation ordinaire sur un `StockItem` sériel. L'invariant `allocated <= on_hand <= 1` interdit la double réservation, sans index ni logique spécifique.
- **Coût** : prix moyen pondéré pour le suivi `BULK`, coût spécifique (achat et frais rattachés) pour le suivi `SERIAL`. Chaque sortie enregistre le coût unitaire du moment, qui sert au calcul de marge.
- Une tâche nocturne recalcule la projection depuis le grand livre et alerte en cas d'écart. Cet écart ne doit jamais se produire.
- Le statut affiché d'un véhicule (disponible, réservé, vendu) est **dérivé** du stock et de son cycle de préparation. Il n'est pas stocké (ADR-003).

### 5.8 M5 — Documents légaux (ADR-006)

| Étape | Mécanisme |
|---|---|
| Numérotation | `NumberSequence(clé, période, prochaine_valeur)`, verrouillée dans la transaction d'émission. Pas de séquence PostgreSQL, qui laisse des trous après un *rollback*. Format paramétré (D-12). |
| Gel | À l'émission, copies figées du vendeur, du client, des lignes, des taxes et des mentions légales. Une facture émise ne relit jamais le catalogue ni la fiche client. |
| Scellement | PDF généré par WeasyPrint **dans** la transaction d'émission, stocké dans le compartiment privé, empreinte SHA-256 en base. Un échec de stockage annule l'émission. |
| Immutabilité | Trigger PostgreSQL : aucun `UPDATE` des colonnes figées, aucun `DELETE` d'un document émis. |
| Correction | Uniquement par avoir, qui référence la facture et ne peut dépasser le montant restant à créditer. |
| Conservation | Dix ans, compartiment privé avec versionnement et réplication. |

Le même mécanisme couvre les factures, les factures d'acompte, les avoirs, les devis envoyés et les bons de commande fournisseurs.

### 5.9 Audit et traçabilité

- `AuditEntry` : acteur, action, type et identifiant d'entité, avant et après (champs modifiés seulement), adresse IP, agent utilisateur, `request_id`, date.
- Écrite par le décorateur de cas d'usage. Ajout seul, garanti par trigger.
- Champs sensibles masqués dans l'audit : mot de passe, numéro de pièce d'identité.
- **Journal d'accès** pour le registre et les justificatifs d'identité : chaque consultation est tracée (qui, quand, quoi, motif) et conservée un an.

### 5.10 Identité et autorisation

| Niveau | Mécanisme | Rôle |
|---|---|---|
| 1. Authentification | `django-allauth` : e-mail vérifié, limitation des tentatives, double authentification TOTP et codes de secours (WebAuthn en option) | Identifier l'utilisateur |
| 2. Accès à la surface | Middleware : `/gestion/` exige un profil collaborateur actif **et** une double authentification active | Fermer la gestion aux comptes non conformes |
| 3. Permission du cas d'usage | Permission Django déclarée sur le cas d'usage, vérifiée côté serveur. **Source d'autorité.** | Autoriser l'action |
| 4. Politique objet | `policies.py` : un client ne voit que ses objets, un commercial ne voit que ses prospects selon le réglage | Autoriser sur un objet précis |
| 5. Champ | Les DTO et formulaires n'incluent les coûts que si l'utilisateur a `catalog.view_costs` | Éviter les fuites par le rendu |

- Rôles = groupes Django, définis par migration de données (matrice dans `SPEC.md` §11).
- Toute lecture de l'espace client passe par un sélecteur `for_customer(customer)`. Un objet hors périmètre renvoie une 404, pas une 403.
- Les gabarits affichent ou masquent des boutons selon les permissions, mais ne sécurisent rien.

### 5.11 Recherche

- Colonne `search_vector` (tsvector) sur `Product`, maintenue par le service d'enregistrement, avec un index GIN.
- Configuration de recherche plein texte `french_unaccent` (dictionnaire français et extension `unaccent`), créée par migration.
- Références de pièces : `parts.domain.normalize_reference()` (majuscules, caractères non alphanumériques retirés). La même fonction sert à l'indexation et à la requête. Index B-tree pour l'exact, trigrammes (`pg_trgm`) pour le partiel.
- Sélecteur de véhicule : constructeur → modèle → année → configuration. Les pièces compatibles sont obtenues par jointure sur `Fitment`, avec le niveau de confiance affiché.
- Recherche interne en gestion : `backoffice` interroge la façade de recherche de chaque module (référence, VIN, immatriculation, numéro de document, client).

### 5.12 Fichiers et médias

- `core.StoredFile` : compartiment (`public` ou `private`), clé, SHA-256, taille, type MIME, module propriétaire.
- **Téléversement** : type vérifié par signature binaire, taille plafonnée, image réencodée par Pillow, métadonnées EXIF supprimées, limite de pixels contre les bombes de décompression.
- **Variantes d'images** : générées en tâche de fond (AVIF et WebP, largeurs 320, 640, 1 024 et 1 600 px), servies par CDN.
- **Documents privés** (factures, justificatifs, registre) : URL signée de courte durée, délivrée après vérification de la politique objet.

### 5.13 Tâches asynchrones et planifiées (ADR-004)

- API standard des tâches de Django (`django.tasks`, Django 6.0 et plus). Backend stocké dans PostgreSQL (`django-tasks-db` ou équivalent, choisi au lot 0 après essai). **Aucun Redis.**
- Un conteneur `worker` exécute les tâches. Un conteneur `scheduler` enfile les tâches périodiques.
- Toute tâche est idempotente et ne reçoit que des identifiants.

| Tâche | Fréquence |
|---|---|
| Distribuer l'outbox | En continu (boucle du worker) |
| Expirer les allocations échues | Toutes les 5 minutes, plus expiration au moment d'une nouvelle allocation |
| Générer les variantes d'images | À la demande |
| Rappels de relances CRM | Toutes les heures |
| Expirer les devis | Chaque nuit, heure de Cayenne |
| Alertes de seuil de stock | Chaque jour |
| Rapprochement du grand livre et de la projection | Chaque nuit |
| Instantanés d'indicateurs | Chaque nuit |
| Purge selon les durées de conservation | Chaque semaine |
| Vérifier l'âge des sauvegardes | Chaque heure |

### 5.14 Intégrations (ports et adaptateurs)

| Port | Adaptateur initial | Si non configuré |
|---|---|---|
| `EmailSender` | Prestataire transactionnel (SMTP ou API) | Bloque le démarrage en production |
| `ObjectStorage` | Stockage objet compatible S3 (`django-storages`) | Bloque le démarrage en production |
| `PdfRenderer` | WeasyPrint, polices embarquées | Bloque l'émission |
| `PaymentGateway` | Aucun | Paiement en ligne masqué et refusé côté serveur |
| `VehicleDataProvider` | Aucun (saisie manuelle) | Recherche par immatriculation masquée |
| `AccountingExport` | Export CSV du journal des ventes et des encaissements | — |
| `SmsSender`, `WhatsAppSender` | Aucun | Canaux masqués |

Chaque port a une implémentation `Unconfigured` qui lève `IntegrationNotConfigured`. **Aucune intégration n'est simulée.** Les webhooks entrants (paiement futur) vérifient la signature, enregistrent l'événement brut et sont idempotents.

### 5.15 Paramètres et décisions non validées

- `BusinessSettings` : paramètres métier typés et validés (durées, plafonds, formats de numérotation, coordonnées légales). Modifiables par `DIRECTION` et `SUPER_ADMIN`, chaque modification est auditée.
- `DecisionGate` : registre des décisions du `SPEC.md` §4 (D-01 à D-21). Une fonctionnalité qui dépend d'une décision non tranchée appelle `gates.require("D-04")`. Tant que la décision n'est pas enregistrée, la fonctionnalité est **bloquée côté serveur** et l'interface affiche « Fonction non activée ».
- Aucune règle non validée n'est codée en dur (plan §20).

### 5.16 Temps

- `USE_TZ = True`, stockage en UTC, `TIME_ZONE = "America/Cayenne"` (UTC−3, sans heure d'été).
- Les dates métier (date de facture, exercice, jour d'un indicateur, échéance d'un devis) sont calculées par `core.time.business_date()` dans le fuseau de Cayenne.
- Tests figés dans le temps, avec des cas après 21 h locales, quand la date UTC est déjà celle du lendemain.

### 5.17 Erreurs

| Cas | Réponse HTTP | Rendu |
|---|---|---|
| Règle métier violée (`BusinessRuleViolation`, avec un code et un message en français) | 422 | Fragment de formulaire avec le message |
| Validation de formulaire | 422 | Fragment de formulaire |
| Non authentifié ou session expirée (requête HTMX) | 401 | En-tête `HX-Redirect` vers la connexion |
| Permission refusée | 403 | Page ou fragment 403 |
| Objet hors périmètre | 404 | Page 404 |
| Erreur inattendue | 500 | Page 500, envoi au suivi d'erreurs avec `request_id` |

---

## 6. Architecture de l'interface

### 6.1 Rendu

- Rendu serveur. Une même vue sert la page complète ou un fragment, selon l'en-tête `HX-Request`, grâce aux *template partials* de Django 6 (`gabarit.html#fragment`).
- Aucune API JSON pour l'interface. Une API ne sera ajoutée que pour un consommateur externe réel.
- Trois gabarits de base : `public`, `account`, `gestion`.

### 6.2 Composants

- Bibliothèque de composants dans `templates/components/` : bouton, champ, tableau, pagination, filtre, modale, notification, état vide, badge de statut, galerie, fil d'Ariane. Chaque composant documente ses paramètres.
- Rendu des formulaires par un `FORM_RENDERER` maison : libellés, aide, erreurs et attributs ARIA homogènes.

### 6.3 Conventions HTMX

- Jeton CSRF transmis par `hx-headers` sur `<body>`.
- Un seul aller-retour par interaction. Pas de cascade de requêtes.
- Retours visuels (notifications) par l'en-tête `HX-Trigger`, interceptés par un composant unique.
- Indicateur de chargement sur chaque élément déclencheur.
- Filtres de catalogue : formulaire GET, URL mise à jour (`hx-push-url`). La page reste partageable et indexable.
- Aucune expression JavaScript dans les attributs HTMX, pour permettre une CSP stricte.
- Version : htmx 4.0 (sortie le 28 août 2026) ou htmx 2, à trancher au lot 0 (ADR-009).

### 6.4 Alpine.js

- **Build CSP** d'Alpine : composants déclarés par `Alpine.data()` dans des fichiers statiques, aucune expression évaluée.
- Usage limité au comportement local : menus, modales, onglets, galerie, sélecteurs dépendants côté client.

### 6.5 Styles et ressources

- Tailwind CSS 4 compilé par l'exécutable autonome, sans Node.js dans l'image de production. Jetons de design dans `@theme` (palette du plan v1.0, §10).
- Polices Space Grotesk et Inter auto-hébergées, au format WOFF2, avec sous-ensemble latin.
- Budget : JavaScript total sous 60 Ko compressés, CSS sous 40 Ko compressés.
- Animations CSS et View Transitions, en respectant `prefers-reduced-motion`. La bibliothèque Motion est retirée.

### 6.6 Accessibilité

- Cible WCAG 2.1 niveau AA (référentiel RGAA 4.1).
- Après chaque remplacement HTMX, le focus est placé sur le contenu chargé ou sur le premier message d'erreur.
- Région `aria-live` pour les notifications. Modales avec piège de focus et fermeture par Échap.

---

## 7. Données

### 7.1 PostgreSQL

- Version majeure récente, figée au lot 0, identique en local, en CI, en staging et en production.
- Extensions : `pg_trgm`, `unaccent`.
- Rôles distincts : propriétaire du schéma (migrations), application (lecture et écriture, sans DDL), lecture seule (reporting et support).

### 7.2 Conventions

- Clé primaire : UUIDv7 (`uuid.uuid7()` de Python 3.14), triable dans le temps.
- Modèle de base : `id`, `created_at`, `updated_at`. Plus `version` pour les agrégats édités en gestion.
- Aucune suppression physique d'un enregistrement métier. Archivage par `archived_at` ou par statut terminal.
- `on_delete=PROTECT` par défaut. `CASCADE` uniquement pour les enfants d'un brouillon (lignes d'un devis brouillon).
- Toute colonne de statut est bornée par une `CheckConstraint`.
- Montants en `numeric`, jamais en `float` ni en `real`.

### 7.3 Garde-fous en base

| Garde-fou | Exemples |
|---|---|
| `CHECK` | Quantités positives, `allocated <= on_hand`, `SERIAL ⇒ on_hand <= 1`, statut dans la liste, remise inférieure au prix |
| Unicité partielle | VIN unique s'il est renseigné, une seule version courante par devis, un seul compte par e-mail (insensible à la casse) |
| Clé étrangère composite | Exclusivité véhicule ou pièce : `(product_id, kind)` |
| Trigger d'immutabilité | Documents émis, mouvements de stock, entrées du registre, audit |
| Trigger d'ajout seul | `StockMovement`, `AuditEntry`, `RegisterEntry`, historiques de statut |

### 7.4 Migrations

- Stratégie *expand / migrate / contract* : ajouter, migrer les données, puis retirer dans un déploiement ultérieur. Une image précédente reste ainsi compatible avec le schéma courant.
- Migrations de données séparées des migrations de schéma.
- Index sur grosses tables créés sans verrou (`AddIndexConcurrently`).
- CI : `makemigrations --check`, revue du SQL généré pour les contraintes et triggers.
- Sauvegarde vérifiée avant toute migration de production.

### 7.5 Chiffrement applicatif

- Numéros de pièces d'identité et identité des vendeurs du registre : chiffrés au niveau du champ (AES-GCM, bibliothèque `cryptography`), clé fournie par l'environnement, rotation prévue par une table de versions de clé (ADR-011).

### 7.6 Cache

- `DatabaseCache` pour les limites de débit et quelques fragments de pages publiques (accueil, menus), invalidés par événement.
- Paramètres métier en cache mémoire du processus, invalidés à chaque modification.
- Redis n'est ajouté que si une mesure l'exige (§11).

---

## 8. Déploiement et exploitation

### 8.1 Topologie

```mermaid
flowchart TB
    U["Navigateurs (Guyane, mobile en majorité)"] -->|HTTPS| CDN["CDN : statiques et images publiques"]
    U -->|HTTPS| T["Proxy Traefik (Coolify)"]
    subgraph VPS["Serveur OVH piloté par Coolify"]
        T --> WEB["web : Django + Gunicorn"]
        WRK["worker : tâches et outbox"]
        SCH["scheduler : tâches périodiques"]
        PG[("PostgreSQL")]
        WEB --> PG
        WRK --> PG
        SCH --> PG
    end
    CDN --> OBJ[("Stockage objet S3<br/>public et privé")]
    WEB --> OBJ
    WRK --> OBJ
    PG -->|"journaux en continu et sauvegarde quotidienne"| BK[("Sauvegardes chiffrées<br/>autre région")]
    OBJ -->|réplication| BK
    WRK --> MAIL["E-mail transactionnel"]
    WEB --> ERR["Suivi d'erreurs"]
    PROBE["Sonde de disponibilité externe"] --> T
```

Choix de la région d'hébergement : à mesurer depuis Cayenne au lot 0 (ADR-012).

### 8.2 Environnements

| Environnement | Rôle | Données |
|---|---|---|
| Local | Développement, `docker compose` : PostgreSQL et Mailpit | Jeu de démonstration généré |
| CI | Tests et contrôles | Base éphémère |
| Staging | Recette, démonstration client, test mensuel de restauration | Restauration anonymisée de la production |
| Production | Exploitation | Réelles |

### 8.3 Chaîne d'intégration et de livraison

1. Ruff (format et lint), contrôle de types sur `domain/` et `api.py`.
2. `import-linter` et tests d'architecture.
3. pytest sur PostgreSQL, dont les tests de concurrence.
4. `makemigrations --check`, `manage.py check --deploy`.
5. `pip-audit` sur les dépendances.
6. Construction d'une image unique, promue telle quelle de staging en production.
7. Déploiement automatique en staging depuis `main`. Production sur étiquette, avec validation manuelle.
8. Étape de migration avant bascule, puis tests de fumée. Retour arrière : image précédente, compatible grâce au §7.4.

### 8.4 Sauvegardes et restauration

- Archivage continu des journaux PostgreSQL (WAL) et sauvegarde complète quotidienne, vers un stockage objet d'une **autre région**, chiffrés, avec des identifiants en écriture seule depuis la production.
- Rétention : 30 jours de sauvegardes quotidiennes, 12 sauvegardes mensuelles.
- Compartiments de fichiers versionnés et répliqués.
- **Restauration automatisée chaque mois vers staging**, avec contrôles : nombre de lignes par table, dernier numéro de facture, empreinte des derniers PDF. Procédure détaillée dans `DEPLOYMENT.md`.

### 8.5 Observabilité

- Journaux JSON sur la sortie standard, avec `request_id` et utilisateur pseudonymisé.
- Suivi d'erreurs (Sentry ou GlitchTip auto-hébergé).
- Points de santé : `/healthz` (processus vivant) et `/readyz` (base joignable, migrations appliquées).

| Alerte | Seuil |
|---|---|
| Retard de l'outbox | Événement non traité depuis plus de 5 minutes |
| Tâches en échec ou en quarantaine | Au moins 1 |
| Âge de la dernière sauvegarde complète | Plus de 26 heures |
| Retard d'archivage des journaux | Plus de 15 minutes |
| Taux d'erreurs 5xx | Plus de 1 % sur 5 minutes |
| Disque | Plus de 80 % |
| Certificat TLS | Expiration dans moins de 14 jours |
| Écart grand livre et projection | Au moins 1 |

### 8.6 Dimensionnement initial

Un VPS de 4 vCPU, 8 Go de RAM et stockage SSD, à ajuster après les mesures de charge du lot 3.

---

## 9. Sécurité

Cible : OWASP ASVS niveau 2.

| Actif | Menace | Contrôles |
|---|---|---|
| Comptes collaborateurs | Vol d'identifiants | Double authentification obligatoire, limitation des tentatives, sessions de 8 heures avec expiration après 30 minutes d'inactivité |
| Données clients | Accès à l'objet d'autrui (IDOR) | `for_customer()`, réponse 404, tests d'isolation systématiques |
| Coûts et marges | Fuite par l'interface | DTO filtrés par permission, test de non-fuite sur les pages publiques |
| Documents émis | Altération | Triggers d'immutabilité, empreinte SHA-256, compartiment privé versionné |
| Registre et pièces d'identité | Exposition | Chiffrement applicatif, journal d'accès, URL signées courtes |
| Navigateur | XSS, injection de scripts | Échappement des gabarits, CSP stricte (support natif de Django 6), build CSP d'Alpine |
| Formulaires publics | Spam, abus | Limite de débit, champ piège, validation serveur |
| Exports CSV | Injection de formules | Neutralisation des cellules commençant par `=`, `+`, `-`, `@` |
| Fichiers téléversés | Contenu malveillant | Contrôle par signature binaire, réencodage, compartiment séparé, aucune exécution |
| Secrets | Fuite par le dépôt | Variables d'environnement Coolify, analyse de secrets en CI, rotation documentée |

En-têtes : HSTS, CSP, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, `X-Frame-Options: DENY`, cookies `Secure`, `HttpOnly` et `SameSite=Lax`.

Un test d'intrusion externe est fait avant l'ouverture de la vente en ligne (lot 4).

---

## 10. Qualité et tests

| Niveau | Cible | Outils |
|---|---|---|
| Domaine | Règles pures : prix, taxes, arrondis, transitions, normalisation | pytest, sans base |
| Cas d'usage | Chaque service avec ses gardes, sur PostgreSQL | pytest-django, factory_boy |
| Concurrence | Dernière pièce, réservation de véhicule, numérotation, double règlement | `django_db(transaction=True)`, deux connexions en parallèle |
| Architecture | Frontières, clés étrangères, absence de `float` monétaire, statuts modifiés seulement par `transition_to()` | import-linter, tests d'introspection |
| Vues et HTMX | Permissions, isolation, fragments, codes HTTP | Client de test Django |
| Parcours | Commande de pièce, devis puis commande de véhicule, réception partielle, facture puis avoir, isolation entre clients | Playwright |

Couverture visée : 90 % sur `domain/` et `services/`. Aucun objectif de couverture globale.

---

## 11. Évolutivité et seuils de bascule

| Signal mesuré | Action |
|---|---|
| Attente des tâches p95 au-delà d'une minute de façon durable | Backend de tâches dédié (Redis). L'API `django.tasks` ne change pas. |
| CPU PostgreSQL au-delà de 70 % aux heures de pointe | Instance plus grande, puis réplique en lecture pour `reporting` |
| Trafic du catalogue public en forte hausse | Cache de pages publiques au niveau du CDN, invalidé par événement |
| Besoin d'indépendance forte d'un module (place de marché, application mobile) | API dédiée sur sa façade. Extraction possible grâce à `api.py` et à l'outbox, qui forment déjà la couture. |

---

## 12. Registre des décisions

| ADR | Décision | Statut |
|---|---|---|
| ADR-001 | Monolithe modulaire à frontières vérifiées par la CI | Proposée |
| ADR-002 | Grand livre de stock unique, suivi sériel ou vrac | Proposée |
| ADR-003 | Statuts dérivés non stockés : paiement, exécution, disponibilité | Proposée |
| ADR-004 | Tâches avec `django.tasks` et backend PostgreSQL, sans Redis ni Celery | Proposée |
| ADR-005 | Outbox transactionnelle pour tous les effets différés | Proposée |
| ADR-006 | Documents légaux scellés, numérotation sans trou | Proposée |
| ADR-007 | Administration hybride : gestion sur mesure pour les flux, admin Django restreinte aux référentiels | Proposée |
| ADR-008 | Modèle de tiers unique (*Party*) | Proposée |
| ADR-009 | Version de htmx (4 ou 2) | À trancher au lot 0 |
| ADR-010 | Django 6.1 au démarrage, passage à 6.2 LTS en 2027 | Proposée |
| ADR-011 | Chiffrement applicatif des pièces d'identité | Proposée |
| ADR-012 | Hébergement OVH et Coolify, région choisie sur mesure de latence | À trancher au lot 0 |

Chaque ADR est rédigée dans `DECISIONS.md` : contexte, options, décision, conséquences.
