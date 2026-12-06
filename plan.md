# SB TRANSAK GUYANE
# SPECIFICATIONS TECHNIQUES ET PLAN COMPLET D'IMPLÉMENTATION

**Version :** 1.0  
**Type de projet :** Plateforme commerciale automobile et pièces détachées  
**Architecture :** Monolithe modulaire  
**Backend :** Django  
**Frontend :** Django Templates + HTMX + Alpine.js  
**Base de données :** PostgreSQL  
**CSS :** Tailwind CSS 4  
**Langue principale :** Français  
**Zone commerciale :** Guyane française

---

# 1. OBJECTIF DU PROJET

Développer une plateforme web complète pour SB Transak Guyane permettant de commercialiser des véhicules neufs et d'occasion ainsi que des pièces détachées neuves, d'occasion et reconditionnées.

La plateforme doit centraliser :

- La présentation commerciale des véhicules.
- La présentation et la vente des pièces détachées.
- La gestion des disponibilités.
- La recherche avancée et les filtres.
- La gestion des clients particuliers et professionnels.
- La gestion des prospects et des demandes commerciales.
- La création et le suivi des devis.
- Les commandes en ligne.
- Le paiement sur place.
- La gestion des ventes.
- La facturation et les règlements.
- La gestion des fournisseurs.
- Le suivi des approvisionnements.
- L'administration complète.
- Les statistiques et le pilotage commercial.
- La gestion des collaborateurs et de leurs permissions.

Le projet ne doit pas être développé comme un simple site vitrine ou un catalogue e-commerce standard.

Il doit constituer un véritable outil métier centralisé.

## 1.1. Principes fondamentaux

1. Une seule base de données pour toutes les fonctionnalités.
2. Une seule source de vérité pour les informations commerciales.
3. Une architecture modulaire Django.
4. Une séparation stricte entre les données publiques et internes.
5. Une gestion rigoureuse des transactions commerciales.
6. Une historisation des opérations sensibles.
7. Une interface responsive et accessible.
8. Une architecture évolutive sans complexité technique inutile.
9. Aucune gestion d'entrepôt ou d'emplacement physique.
10. Aucun développement de fonctionnalités fictives ou non opérationnelles.

# 2. PÉRIMÈTRE FONCTIONNEL

## 2.1. Activités prises en charge

### Véhicules
- Véhicules neufs.
- Véhicules d'occasion.
- Vente à l'unité.
- Gestion individuelle de chaque véhicule.
- Réservation.
- Demande de devis.
- Commande.
- Vente et facturation.

### Pièces détachées
- Pièces neuves.
- Pièces d'occasion.
- Pièces reconditionnées.
- Gestion des références.
- Gestion des compatibilités.
- Gestion des quantités.
- Gestion des fournisseurs.
- Approvisionnement.
- Vente à l'unité ou en quantité.

### Clientèle
- Particuliers.
- Professionnels.

### Fonctionnement commercial
- Demande de renseignements.
- Demande de devis.
- Commande en ligne.
- Paiement sur place.
- Suivi des commandes.
- Retrait ou livraison selon les modalités proposées.

## 2.2. Hors périmètre

Ne pas développer :

- Gestion d'entrepôt.
- Gestion de rayonnages.
- Gestion d'emplacements physiques.
- Gestion de plusieurs dépôts.
- Transferts inter-entrepôts.
- Gestion logistique industrielle.
- Application mobile native.
- Architecture microservices.
- Frontend React indépendant.

La plateforme gère les disponibilités commerciales et les quantités, pas la localisation physique des marchandises.

# 3. STACK TECHNIQUE

## 3.1. Technologies obligatoires

| Technologie | Utilisation |
|---|---|
| Python | Langage backend |
| Django | Framework principal |
| PostgreSQL | Base de données |
| Django ORM | Gestion des données |
| Django Templates | Rendu HTML |
| HTMX | Interactions dynamiques |
| Alpine.js | Interactions locales |
| Tailwind CSS 4 | Styles |
| JavaScript | Fonctionnalités complémentaires |
| Pillow | Traitement des images |

## 3.2. Technologies complémentaires

| Technologie | Utilisation |
|---|---|
| Redis | Cache et broker de tâches |
| Celery | Tâches asynchrones |
| Chart.js | Graphiques administratifs |
| WeasyPrint | Génération PDF |
| Motion | Animations légères |
| django-filter | Gestion des filtres |
| django-storages | Stockage externe des médias |
| pytest-django | Tests |
| Ruff | Qualité du code |

Les dépendances supplémentaires doivent être justifiées par un besoin réel.

Ne pas installer de bibliothèque simplement pour remplacer une fonctionnalité déjà disponible dans Django ou HTMX.

## 3.3. Principes frontend

- Rendu côté serveur avec Django.
- Utilisation de HTMX pour les interactions dynamiques.
- Alpine.js uniquement pour les interactions locales.
- JavaScript natif pour les besoins complémentaires.
- Pas de SPA.
- Pas de duplication de logique métier côté navigateur.
- Les validations importantes restent toujours effectuées côté serveur.

# 4. ARCHITECTURE DU PROJET

## 4.1. Structure des applications Django

Créer les applications suivantes :

```text
apps/
├── accounts/
├── catalog/
├── vehicles/
├── parts/
├── compatibility/
├── inventory/
├── suppliers/
├── crm/
├── sales/
├── billing/
├── payments/
├── marketing/
├── notifications/
├── dashboard/
└── core/
```

Responsabilités :

**accounts**
- Authentification.
- Utilisateurs.
- Profils clients.
- Profils collaborateurs.
- Adresses.
- Groupes et permissions.

**catalog**
- Catalogue commun.
- Catégories.
- Marques.
- Références commerciales.
- Images.
- Publication.

**vehicles**
- Véhicules.
- Caractéristiques techniques.
- Modèles.
- Finitions.
- Équipements.
- États commerciaux.

**parts**
- Pièces détachées.
- Références OEM.
- Références fabricants.
- État des pièces.
- Informations techniques.

**compatibility**
- Configurations automobiles.
- Compatibilités pièces-véhicules.
- Sources de compatibilité.

**inventory**
- Stock des pièces.
- Quantités disponibles.
- Réservations.
- Mouvements.
- Alertes.

Aucun modèle Warehouse ou StorageLocation.

**suppliers**
- Fournisseurs.
- Offres fournisseurs.
- Commandes fournisseurs.
- Réceptions.
- Écarts de réception.

**crm**
- Prospects.
- Clients.
- Interactions.
- Relances.
- Historique commercial.

**sales**
- Devis.
- Commandes.
- Lignes de commande.
- Réservations de véhicules.
- Gestion des statuts commerciaux.

**billing**
- Factures.
- Lignes de facturation.
- Avoirs.
- Documents comptables.

**payments**
- Paiements.
- Remboursements.
- Moyens de paiement.
- Références de transaction.

**marketing**
- Promotions.
- Bannières.
- Produits mis en avant.

**notifications**
- Notifications internes.
- E-mails.
- Historique des envois.

**dashboard**
- Tableaux de bord.
- Indicateurs.
- Reporting.

**core**
- Paramètres généraux.
- Documents.
- Journal d'audit.
- Fonctions communes.

## 4.2. Organisation interne des applications

Pour chaque application métier, privilégier :

```text
application/
├── models/
│   ├── __init__.py
│   └── ...
├── services/
│   ├── __init__.py
│   └── ...
├── selectors/
│   ├── __init__.py
│   └── ...
├── forms/
├── views/
├── urls.py
├── admin.py
├── permissions.py
├── tasks.py
├── tests/
└── apps.py
```

Utiliser cette organisation lorsque la taille de l'application le justifie.

- Models : structures et contraintes de données.
- Services : opérations métier et transactions.
- Selectors : requêtes de lecture complexes.
- Views : traitement HTTP et réponses.
- Forms : validation des entrées.
- Permissions : contrôle des accès.
- Tasks : traitements asynchrones.
- Tests : vérification des comportements.

Ne pas concentrer toute la logique dans `views.py`.

# 5. MODÈLE DE DONNÉES

## 5.1. Catalogue commun

Créer un modèle `CatalogItem` qui représente tout produit commercialisable.

Champs :

- id : UUID.
- reference : identifiant unique.
- item_type : VEHICLE ou PART.
- name.
- slug.
- description.
- brand.
- category.
- sale_price.
- tax_category.
- is_published.
- published_at.
- created_at.
- updated_at.
- archived_at.

Relations :

- Un CatalogItem peut être associé à un Vehicle.
- Un CatalogItem peut être associé à une Part.
- Un CatalogItem possède plusieurs ProductImage.

Garantir qu'un produit ne peut pas être simultanément un véhicule et une pièce.

## 5.2. Modèle Vehicle

Relation OneToOne avec CatalogItem.

Champs :

- vehicle_model.
- version.
- finish.
- vin.
- registration_number.
- year.
- first_registration_date.
- mileage.
- fuel_type.
- engine_capacity.
- engine_reference.
- power_din.
- fiscal_power.
- gearbox.
- transmission.
- body_type.
- exterior_color.
- interior_color.
- doors.
- seats.
- vehicle_condition.
- warranty_duration.
- warranty_description.
- purchase_price.
- associated_costs.
- cost_price.
- commercial_status.

Un véhicule représente une unité physique individualisée.

## 5.3. Modèle Part

Relation OneToOne avec CatalogItem.

Champs :

- manufacturer_brand.
- condition : NEW, USED, REFURBISHED.
- manufacturer_reference.
- technical_description.
- warranty_duration.
- warranty_conditions.

Créer un modèle `PartReference` pour gérer plusieurs références OEM ou fabricants.

## 5.4. Modèles automobiles

Créer :

**VehicleBrand**
- name.
- slug.

**VehicleModel**
- brand.
- name.
- slug.

**VehicleConfiguration**
- vehicle_model.
- year.
- engine.
- engine_reference.
- fuel_type.
- engine_capacity.
- power.
- version.

Cette structure sert au référencement et à la compatibilité des pièces.

## 5.5. Compatibilité

Modèle `PartCompatibility` :

- part.
- vehicle_configuration.
- compatibility_status.
- source.
- notes.
- verified_at.

Statuts :
- CONFIRMED.
- INDICATIVE.
- UNVERIFIED.

Empêcher les doublons d'association.

Ne jamais présenter une compatibilité non vérifiée comme une compatibilité confirmée.

## 5.6. Stock des pièces

Modèle `PartStock` :

- part.
- physical_quantity.
- reserved_quantity.
- minimum_quantity.
- updated_at.

Quantité disponible :

```python
available_quantity = physical_quantity - reserved_quantity
```

Ne pas stocker séparément une quantité disponible qui pourrait devenir incohérente.

Créer `StockMovement` :

- part_stock.
- movement_type.
- quantity.
- unit_cost.
- reference_type.
- reference_id.
- reason.
- created_by.
- created_at.

Types :
- PURCHASE_RECEIPT.
- SALE.
- RESERVATION.
- RESERVATION_RELEASE.
- CUSTOMER_RETURN.
- SUPPLIER_RETURN.
- ADJUSTMENT.
- CORRECTION.

Créer `StockReservation` :

- part_stock.
- order_line.
- quantity.
- status.
- expires_at.
- created_at.

Les mouvements validés ne doivent pas être supprimés arbitrairement.

## 5.7. Fournisseurs

Supplier :

- name.
- supplier_type.
- contact_name.
- email.
- phone.
- address.
- siret.
- payment_terms.
- is_active.

SupplierOffer :

- supplier.
- part.
- supplier_reference.
- purchase_price.
- currency.
- lead_time.
- availability_status.
- last_checked_at.

PurchaseOrder :

- reference.
- supplier.
- status.
- order_date.
- expected_date.
- total_amount.

PurchaseOrderLine :

- purchase_order.
- part.
- quantity_ordered.
- quantity_received.
- unit_price.

GoodsReceipt :

- purchase_order.
- receipt_date.
- reference.
- received_by.

GoodsReceiptLine :

- goods_receipt.
- purchase_order_line.
- quantity_received.
- unit_cost.

Une réception partielle est autorisée.

Seules les quantités réellement reçues peuvent augmenter le stock propre.

## 5.8. Comptes et clients

User :
- UUID.
- email unique.
- password.
- first_name.
- last_name.
- phone.
- is_active.
- is_staff.
- date_joined.

CustomerProfile :
- user.
- customer_type.
- company_name.
- siret.
- vat_number.
- billing_information.

EmployeeProfile :
- user.
- employee_reference.
- department.
- is_active.

Address :
- customer.
- address_type.
- street.
- additional_address.
- postal_code.
- city.
- country.
- is_default.

Prévoir plusieurs adresses par client.

## 5.9. CRM

Lead :
- customer.
- source.
- status.
- assigned_to.
- subject.
- description.
- created_at.

Interaction :
- lead.
- customer.
- employee.
- interaction_type.
- content.
- created_at.

FollowUp :
- lead.
- assigned_to.
- due_date.
- status.
- notes.

## 5.10. Devis

Quote :
- reference.
- customer.
- created_by.
- status.
- issued_at.
- valid_until.
- subtotal.
- discount_total.
- tax_total.
- total.
- version.

QuoteLine :
- quote.
- catalog_item.
- description_snapshot.
- reference_snapshot.
- quantity.
- unit_price.
- discount.
- tax_rate.
- line_total.

Conserver les versions des devis envoyés.

## 5.11. Commandes

Order :
- reference.
- customer.
- source.
- created_by.
- commercial_status.
- payment_status.
- fulfillment_status.
- billing_address_snapshot.
- delivery_address_snapshot.
- subtotal.
- discount_total.
- tax_total.
- total.
- created_at.

OrderLine :
- order.
- catalog_item.
- description_snapshot.
- reference_snapshot.
- quantity.
- unit_price.
- discount.
- tax_rate.
- line_total.

Une commande peut contenir plusieurs véhicules et pièces.

Pour les véhicules, quantity doit être égale à 1 par ligne.

## 5.12. Réservations de véhicules

Reservation :
- order.
- vehicle.
- status.
- reserved_at.
- expires_at.
- released_at.

Une seule réservation active par véhicule.

Appliquer une contrainte PostgreSQL adaptée.

## 5.13. Facturation et paiements

Invoice :
- reference.
- order.
- customer.
- status.
- issue_date.
- due_date.
- subtotal.
- tax_total.
- total.
- pdf_document.

InvoiceLine :
- invoice.
- description_snapshot.
- quantity.
- unit_price.
- tax_rate.
- line_total.

Payment :
- order.
- amount.
- payment_method.
- payment_status.
- provider_reference.
- paid_at.
- created_by.

Refund :
- payment.
- amount.
- reason.
- status.
- processed_at.

CreditNote :
- reference.
- invoice.
- issue_date.
- amount.
- reason.

Les paiements multiples et les règlements partiels doivent être pris en charge.

## 5.14. Administration et historique

AuditLog :
- user.
- action.
- entity_type.
- entity_id.
- before_data.
- after_data.
- ip_address.
- created_at.

Document :
- document_type.
- file.
- owner.
- visibility.
- created_at.

BusinessSettings :
- company_name.
- legal_information.
- address.
- phone.
- email.
- logo.
- commercial_conditions.
- invoice_settings.

# 6. RÈGLES MÉTIER OBLIGATOIRES

## 6.1. Prix

- Tous les montants utilisent DecimalField.
- Aucun prix ne doit être calculé avec des nombres flottants.
- Le prix d'achat est interne.
- Le prix de vente est public selon la publication.
- Le coût de revient intègre les frais associés.
- Les prix sont figés au moment de la commande.
- Les modifications du catalogue ne modifient jamais l'historique commercial.

Formule :

Coût de revient = Prix d'achat + Frais associés.

Marge prévisionnelle = Prix de vente HT - Coût de revient HT.

## 6.2. Véhicules

- VIN unique lorsqu'il est renseigné.
- Une unité par véhicule.
- Pas de double réservation active.
- Pas de vente d'un véhicule déjà vendu.
- Un véhicule en préparation n'est pas publiable.
- Une vente finalisée conserve la fiche historique.
- Une annulation doit libérer la réservation lorsque cela est autorisé.

## 6.3. Pièces

- Une référence interne unique.
- Une quantité physique non négative.
- Une quantité réservée non négative.
- Quantité réservée inférieure ou égale à la quantité physique.
- Pas de commande dépassant le stock disponible, sauf politique explicite de vente sur commande.
- Les retours doivent générer des mouvements.
- Les réceptions fournisseurs doivent être traçables.

## 6.4. Commandes

- Identifiant unique.
- Client associé.
- Lignes de produits.
- Prix historiques.
- Statuts distincts pour le commercial, le paiement et la livraison.
- Historique des transitions.
- Pas de suppression physique d'une commande validée.

## 6.5. Paiements

- Plusieurs paiements par commande.
- Paiement partiel.
- Paiement sur place.
- Paiement en ligne uniquement après intégration d'un prestataire validé.
- Remboursements traçables.
- Vérification serveur des confirmations.
- Protection contre les doubles paiements.

## 6.6. Factures

- Numérotation contrôlée.
- Conservation des documents émis.
- Pas de modification silencieuse.
- Rectification par document approprié.
- Gestion des taxes configurable.
- Export PDF.

# 7. INTERFACES PUBLIQUES

Créer les pages suivantes :

```text
/
├── /vehicules/
├── /vehicules/<slug>/
├── /pieces/
├── /pieces/<slug>/
├── /promotions/
├── /a-propos/
├── /contact/
├── /faq/
├── /recherche/
├── /panier/
├── /commande/
├── /connexion/
├── /inscription/
├── /mot-de-passe-oublie/
├── /mentions-legales/
├── /confidentialite/
└── /cgv/
```

## 7.1. Accueil

Sections :
- En-tête.
- Présentation principale.
- Recherche véhicules.
- Recherche pièces.
- Véhicules récents.
- Véhicules mis en avant.
- Pièces populaires.
- Promotions.
- Présentation de l'entreprise.
- Contact.
- Pied de page.

## 7.2. Catalogue automobile

Filtres :
- Marque.
- Modèle.
- Prix.
- Année.
- Kilométrage.
- Carburant.
- Boîte.
- Transmission.
- Carrosserie.
- Couleur.
- État.
- Puissance.
- Portes.
- Places.
- Garantie.

Tri :
- Prix croissant.
- Prix décroissant.
- Année.
- Kilométrage.
- Nouveautés.
- Pertinence.

## 7.3. Fiche véhicule

- Galerie.
- Caractéristiques.
- Description.
- Équipements.
- Prix.
- Disponibilité.
- Garantie.
- Demande de renseignements.
- Demande de devis.
- Réservation selon conditions.
- Contact.
- Véhicules similaires.

## 7.4. Catalogue pièces

Filtres :
- Catégorie.
- Marque fabricant.
- Référence OEM.
- Référence fabricant.
- Prix.
- État.
- Compatibilité.
- Disponibilité.
- Promotion.

Prévoir un sélecteur de véhicule permettant au client de retrouver les pièces compatibles.

## 7.5. Fiche pièce

- Photographies.
- Référence.
- Description.
- État.
- Prix.
- Disponibilité.
- Garantie.
- Compatibilités.
- Quantité.
- Ajout au panier.
- Contact.
- Produits similaires.

# 8. ESPACE CLIENT

Routes :

```text
/compte/
/compte/profil/
/compte/adresses/
/compte/favoris/
/compte/demandes/
/compte/devis/
/compte/commandes/
/compte/commandes/<id>/
/compte/factures/
/compte/notifications/
```

Fonctionnalités :
- Inscription.
- Connexion.
- Déconnexion.
- Vérification e-mail.
- Réinitialisation du mot de passe.
- Modification du profil.
- Gestion des adresses.
- Favoris.
- Historique.
- Suivi des demandes.
- Suivi des commandes.
- Téléchargement des documents.

Toutes les requêtes doivent vérifier que les ressources consultées appartiennent bien au client connecté.

# 9. ADMINISTRATION

Créer une interface d'administration métier distincte de l'administration Django native.

Prévoir les sections :

1. Tableau de bord.
2. Véhicules.
3. Pièces.
4. Catégories.
5. Marques.
6. Compatibilités.
7. Disponibilités.
8. Mouvements de stock.
9. Fournisseurs.
10. Approvisionnements.
11. Clients.
12. Prospects.
13. Devis.
14. Commandes.
15. Facturation.
16. Paiements.
17. Promotions.
18. Utilisateurs.
19. Permissions.
20. Documents.
21. Notifications.
22. Reporting.
23. Journal d'audit.
24. Paramètres.

Chaque tableau doit proposer selon sa nature :
- Recherche.
- Filtres.
- Tri.
- Pagination.
- Export.
- Actions groupées autorisées.
- Consultation détaillée.
- Historique.

## 9.1. Rôles

Créer les groupes :

- SUPER_ADMIN.
- DIRECTION.
- RESPONSABLE_COMMERCIAL.
- COMMERCIAL.
- GESTIONNAIRE_STOCK.
- GESTIONNAIRE_CATALOGUE.
- COMPTABILITE.
- PREPARATEUR.

Utiliser les permissions Django et des permissions métier complémentaires.

Ne pas utiliser uniquement des conditions dans les templates pour sécuriser les actions.

## 9.2. Tableau de bord

Indicateurs :

- Chiffre d'affaires.
- CA facturé.
- CA encaissé.
- Nombre de ventes.
- Véhicules disponibles.
- Véhicules réservés.
- Pièces disponibles.
- Pièces en rupture.
- Devis en attente.
- Commandes en cours.
- Prospects.
- Taux de conversion.
- Marge commerciale.
- Paiements en attente.

Prévoir les filtres temporels et les exports.

Distinguer systématiquement CA commandé, CA facturé et CA encaissé.

# 10. DESIGN SYSTEM

Créer une interface moderne, sobre et professionnelle.

Palette de départ :

| Couleur | Code |
|---|---|
| Noir | #07080A |
| Blanc cassé | #F6F7FB |
| Bleu | #0B2DFF |
| Vert | #22C55E |
| Gris | #64748B |

Typographies :
- Space Grotesk pour les titres.
- Inter pour les textes.

Principes :
- Design responsive.
- Hiérarchie visuelle claire.
- Cartes produits cohérentes.
- Tableaux administratifs lisibles.
- Espacements réguliers.
- États de chargement.
- États vides.
- Messages d'erreur compréhensibles.
- Notifications discrètes.
- Modales accessibles.
- Navigation clavier.

Animations :
- Transitions légères.
- Apparition des éléments.
- Hover des cartes.
- Menus.
- Modales.
- Retours visuels sur les actions.

Ne pas surcharger les interfaces d'animations.

Respecter prefers-reduced-motion.

# 11. SÉCURITÉ

Obligatoire :

- HTTPS en production.
- CSRF.
- Protection contre les injections SQL.
- Validation serveur.
- Contrôle des permissions.
- Protection des ressources privées.
- Hachage sécurisé des mots de passe.
- Limitation des tentatives de connexion.
- Gestion des sessions.
- Validation des fichiers téléversés.
- Protection des documents.
- Journalisation des actions sensibles.
- Secrets dans les variables d'environnement.
- Sauvegardes automatiques.
- Procédure de restauration testée.

Appliquer les bonnes pratiques OWASP.

Respecter le RGPD :
- Information des utilisateurs.
- Gestion des consentements applicables.
- Gestion des demandes d'accès.
- Rectification.
- Suppression ou anonymisation lorsque possible.
- Conservation adaptée.
- Politique de confidentialité.

# 12. PERFORMANCE ET FIABILITÉ

- Pagination systématique des listes.
- Optimisation des requêtes ORM.
- Utilisation de select_related et prefetch_related.
- Index sur les champs de recherche.
- Redimensionnement des images.
- Chargement différé des images secondaires.
- Cache des données peu changeantes.
- Compression des réponses.
- Tâches longues en arrière-plan.
- Gestion des erreurs.
- Journalisation des exceptions.

Ne pas charger tous les véhicules ou toutes les pièces en mémoire pour construire un catalogue.

Les filtres doivent être exécutés en base de données.

Les opérations de réservation et de commande doivent utiliser des transactions atomiques.

Utiliser select_for_update pour les opérations de concurrence nécessitant un verrouillage.

# 13. INTÉGRATIONS

Prévoir une architecture permettant l'ajout futur de :

- Prestataire de paiement.
- Service d'e-mail transactionnel.
- WhatsApp Business.
- SMS.
- Cartographie.
- Logiciel comptable.
- Fournisseurs de données automobiles.
- Sources de compatibilité OEM.

Ne pas simuler une intégration qui n'est pas réellement configurée.

Les intégrations externes doivent être encapsulées dans des services dédiés.

# 14. TESTS ET RECETTE

Utiliser pytest et pytest-django.

Chaque application doit posséder ses tests.

## 14.1. Tests catalogue

- Création d'un véhicule.
- Modification.
- Publication.
- Dépublication.
- Création d'une pièce.
- Gestion des images.
- Filtres.
- Recherche.
- Compatibilités.

## 14.2. Tests stock

- Entrée de stock.
- Sortie de stock.
- Réservation.
- Libération.
- Retour client.
- Réception partielle.
- Stock négatif interdit.
- Concurrence sur la dernière pièce.

## 14.3. Tests commerciaux

- Création de prospect.
- Création de devis.
- Acceptation.
- Conversion en commande.
- Commande mixte véhicule/pièces.
- Annulation.
- Réservation.
- Vente finalisée.

## 14.4. Tests de sécurité

- Client A ne consulte pas les commandes du client B.
- Commercial sans permission ne modifie pas les prix d'achat.
- Collaborateur sans permission ne valide pas une facture.
- Utilisateur non connecté n'accède pas à l'administration.
- Document privé inaccessible publiquement.

## 14.5. Tests financiers

- Paiement partiel.
- Paiement total.
- Plusieurs paiements.
- Remboursement.
- Avoir.
- Numérotation.
- Arrondis.
- Calcul des taxes.

Aucune fonctionnalité ne sera considérée comme terminée sans tests adaptés.

# 15. PHASAGE DE L'IMPLÉMENTATION

Le développement doit suivre un ordre contrôlé.

## PHASE 0 — INITIALISATION ET CONCEPTION

Tâches :
- Initialiser le dépôt Git.
- Créer le projet Django.
- Configurer les environnements.
- Configurer PostgreSQL.
- Définir les variables d'environnement.
- Configurer les paramètres de développement, test et production.
- Créer la structure des applications.
- Définir les conventions de code.
- Créer les premières documentations.

Livrables :
- Projet démarrable.
- Structure validée.
- Configuration fonctionnelle.
- Documentation initiale.

## PHASE 1 — SOCLE ET AUTHENTIFICATION

Tâches :
- Modèle User personnalisé.
- Authentification.
- Inscription.
- Connexion.
- Réinitialisation.
- Profils.
- Adresses.
- Groupes.
- Permissions.
- Journalisation.

Critères de validation :
- Inscription fonctionnelle.
- Connexion sécurisée.
- Permissions vérifiées côté serveur.
- Tests d'authentification réussis.

## PHASE 2 — CATALOGUE COMMUN

Tâches :
- CatalogItem.
- Category.
- Brand.
- ProductImage.
- Gestion des médias.
- Références.
- Publication.
- Recherche globale.

Critères :
- Création de produits.
- Modification.
- Archivage.
- Publication.
- Gestion des images.

## PHASE 3 — VÉHICULES

Tâches :
- Vehicle.
- VehicleModel.
- VehicleConfiguration.
- VehicleFeature.
- Formulaires.
- Administration.
- Galerie.
- Catalogue public.
- Filtres.
- Fiches détaillées.

Critères :
- Véhicules neufs et occasions.
- Recherche opérationnelle.
- Filtres combinables.
- Gestion des statuts.
- Prévention des doubles réservations.

## PHASE 4 — PIÈCES ET COMPATIBILITÉS

Tâches :
- Part.
- PartReference.
- PartCompatibility.
- Catégories.
- Configurations automobiles.
- Filtres.
- Sélecteur de véhicule.
- Catalogue public.
- Fiches détaillées.

Critères :
- Plusieurs références par pièce.
- Plusieurs compatibilités.
- Recherche par référence.
- Filtrage par véhicule.

## PHASE 5 — STOCK ET FOURNISSEURS

Tâches :
- PartStock.
- StockMovement.
- StockReservation.
- Supplier.
- SupplierOffer.
- PurchaseOrder.
- PurchaseOrderLine.
- GoodsReceipt.
- Alertes.

Critères :
- Quantités cohérentes.
- Traçabilité.
- Réceptions partielles.
- Aucune gestion d'emplacement physique.
- Protection contre le stock négatif.

## PHASE 6 — CRM ET ESPACE CLIENT

Tâches :
- CustomerProfile.
- Lead.
- Interaction.
- FollowUp.
- Favoris.
- Demandes.
- Notifications.
- Tableau de bord client.

Critères :
- Isolation des données clients.
- Historique.
- Affectation des prospects.
- Suivi des demandes.

## PHASE 7 — DEVIS ET COMMANDES

Tâches :
- Quote.
- QuoteLine.
- Order.
- OrderLine.
- Reservation.
- Panier.
- Validation des disponibilités.
- Conversion devis/commande.
- Workflow commercial.

Critères :
- Commande mixte.
- Réservation cohérente.
- Historisation des prix.
- Gestion des annulations.
- Protection contre les commandes concurrentes.

## PHASE 8 — FACTURATION ET PAIEMENTS

Tâches :
- Invoice.
- InvoiceLine.
- Payment.
- Refund.
- CreditNote.
- Numérotation.
- Génération PDF.
- Paiement sur place.
- Architecture d'intégration d'un paiement en ligne.

Critères :
- Documents cohérents.
- Paiements partiels.
- Historique.
- Calculs financiers vérifiés.
- Aucune modification silencieuse des factures émises.

## PHASE 9 — ADMINISTRATION ET REPORTING

Tâches :
- Tableau de bord.
- Gestion utilisateurs.
- Permissions.
- Reporting.
- Exports.
- Journal d'audit.
- Paramètres.
- Actions groupées.

Critères :
- Interface opérationnelle.
- Permissions cohérentes.
- Indicateurs calculés à partir des données réelles.

## PHASE 10 — DESIGN, OPTIMISATION ET AUTOMATISATION

Tâches :
- Finitions UI.
- Responsive.
- Animations.
- Notifications.
- E-mails.
- Optimisation ORM.
- Cache.
- Accessibilité.
- SEO.
- Performance.

## PHASE 11 — RECETTE ET PRODUCTION

Tâches :
- Tests complets.
- Audit de sécurité.
- Vérification des permissions.
- Vérification des sauvegardes.
- Test de restauration.
- Configuration du serveur.
- HTTPS.
- Configuration du domaine.
- Déploiement.
- Documentation utilisateur.
- Formation des collaborateurs.

# 16. CONVENTIONS DE DÉVELOPPEMENT

## 16.1. Qualité du code

- PEP 8.
- Ruff.
- Typage Python lorsque pertinent.
- Fonctions courtes et spécialisées.
- Noms explicites.
- Pas de duplication inutile.
- Pas de logique métier dans les templates.
- Pas de logique financière dans JavaScript.
- Pas de requêtes ORM complexes directement dans les templates.
- Pas de secrets dans Git.

## 16.2. Gestion des migrations

- Une migration par évolution cohérente.
- Vérification des migrations.
- Pas de suppression de données sans procédure.
- Sauvegarde avant migration de production.
- Vérification de la compatibilité des changements.

## 16.3. Gestion des erreurs

Prévoir :
- Pages 400.
- Pages 403.
- Pages 404.
- Pages 500.
- Messages de validation.
- Journalisation serveur.
- Gestion des erreurs HTMX.
- Retour visuel des opérations.

## 16.4. Principes de développement

Ne jamais :
- Développer une fonctionnalité fictive.
- Utiliser des données codées en dur à la place de données métier.
- Faire confiance aux données du navigateur.
- Contourner les permissions.
- Modifier directement les stocks sans mouvement.
- Modifier une facture validée.
- Supprimer une transaction finalisée.
- Créer une seconde source de vérité.
- Ajouter une dépendance inutile.

Toujours :
- Vérifier les règles métier.
- Écrire les tests.
- Contrôler les permissions.
- Utiliser les transactions.
- Documenter les décisions techniques.
- Vérifier le rendu mobile.
- Contrôler les performances.

# 17. DOCUMENTATION À MAINTENIR

Créer les fichiers suivants à la racine :

```text
SPEC.md
ARCHITECTURE.md
DATABASE.md
BUSINESS_RULES.md
PERMISSIONS.md
ROADMAP.md
API_AND_ROUTES.md
TESTING.md
DEPLOYMENT.md
DECISIONS.md
```

Rôle de chaque fichier :

- SPEC.md : spécifications fonctionnelles et techniques.
- ARCHITECTURE.md : organisation technique.
- DATABASE.md : modèles et relations.
- BUSINESS_RULES.md : règles métier.
- PERMISSIONS.md : matrice des accès.
- ROADMAP.md : progression du développement.
- API_AND_ROUTES.md : routes HTTP et conventions HTMX.
- TESTING.md : stratégie de tests.
- DEPLOYMENT.md : déploiement et exploitation.
- DECISIONS.md : décisions d'architecture et changements.

Toute modification importante doit être répercutée dans la documentation correspondante.

# 18. MÉTHODE DE TRAVAIL AVEC CURSOR

Cursor doit travailler progressivement et ne pas générer toute l'application en une seule opération.

Pour chaque phase :

1. Lire les spécifications.
2. Examiner l'architecture existante.
3. Identifier les dépendances.
4. Définir les fichiers à créer ou modifier.
5. Implémenter le périmètre demandé.
6. Créer les tests.
7. Exécuter les tests.
8. Corriger les erreurs.
9. Vérifier les migrations.
10. Mettre à jour la documentation.
11. Présenter un bilan des fonctionnalités terminées et restantes.

Ne pas commencer une phase tant que les dépendances nécessaires ne sont pas fonctionnelles.

Ne pas réécrire les fonctionnalités déjà validées sans raison technique documentée.

## 18.1. Fichier de règles Cursor

Créer `.cursor/rules/project.mdc` avec les principes suivants :

- Respect obligatoire de SPEC.md.
- Respect obligatoire de l'architecture Django.
- Pas de React.
- Pas de microservices.
- Pas de gestion d'entrepôt.
- Pas de logique métier dans les templates.
- Pas de contournement des permissions.
- Tests obligatoires pour les règles métier.
- Transactions atomiques pour les opérations financières et de stock.
- Utilisation de Decimal pour les montants.
- Respect des conventions de nommage.
- Documentation des modifications.
- Vérification de l'absence de régression.

Les règles détaillées spécifiques à chaque application pourront être ajoutées dans des fichiers `.mdc` dédiés.

# 19. CRITÈRES GÉNÉRAUX DE LIVRAISON

La plateforme sera considérée comme prête à être mise en production lorsque :

- Le catalogue automobile est opérationnel.
- Le catalogue des pièces est opérationnel.
- Les filtres fonctionnent.
- Les fiches détaillées sont accessibles.
- Les compatibilités sont gérées.
- L'espace client fonctionne.
- Les collaborateurs disposent de leurs permissions.
- Les demandes sont centralisées.
- Les devis sont générés.
- Les commandes sont traitées.
- Les véhicules sont réservés correctement.
- Les stocks de pièces sont cohérents.
- Les fournisseurs sont gérés.
- Les paiements sont suivis.
- Les documents commerciaux sont générés.
- Le reporting utilise des données réelles.
- Les tests critiques passent.
- Les données sont sauvegardées.
- La restauration a été testée.
- Les exigences de sécurité sont vérifiées.
- L'interface fonctionne sur ordinateur, tablette et mobile.

# 20. POINTS MÉTIER À CONFIRMER AVANT LE GEL DÉFINITIF

Les éléments suivants nécessitent une validation de SB Transak Guyane.

| Sujet | Décision attendue |
|---|---|
| Durée de réservation | Nombre d'heures ou de jours |
| Vente sur commande | Autoriser ou non les pièces non détenues |
| Paiement en ligne | Prestataire et modalités |
| Paiement sur place | Espèces, carte, virement, autres |
| Livraison | Retrait, livraison locale, expédition |
| Frais de livraison | Calcul et conditions |
| Acompte véhicule | Montant fixe, pourcentage ou décision commerciale |
| Financement | Présence ou non d'une solution de financement |
| Garantie | Durées et conditions selon les produits |
| TVA | Régime fiscal et règles applicables |
| Facturation | Paramètres et séquences |
| Compatibilités | Source des données automobiles |
| Fournisseurs | Mode de récupération de leurs disponibilités |
| Gestion commerciale | Nombre et profils des collaborateurs |

Ne pas inventer ces règles dans le code. Les rendre configurables lorsque cela est pertinent et bloquer les comportements qui dépendent d'une décision non validée.

---

# DIRECTIVE FINALE DE DÉVELOPPEMENT

Le projet SB Transak Guyane doit être construit comme une application métier complète, modulaire, maintenable et évolutive.

La priorité est la cohérence des données, la fiabilité des opérations commerciales et la qualité de l'expérience utilisateur.

Django doit rester le centre de la logique métier. HTMX assure les interactions dynamiques. Alpine.js complète les comportements locaux. PostgreSQL garantit l'intégrité relationnelle.

Le développement doit être progressif, documenté et testé.

**Aucune fonctionnalité ne doit être considérée comme achevée uniquement parce que son interface est visible : elle doit être reliée à ses modèles, à ses règles métier, à ses permissions et à ses tests.**

Le résultat attendu est un système opérationnel permettant à SB Transak Guyane de gérer son activité commerciale automobile depuis une plateforme unique, sans dépendre de fichiers dispersés ni de traitements manuels non traçables.
