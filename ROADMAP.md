# Feuille de route

Lots et critères : SPEC.md §14.2.

## Lot 0 — Socle (en cours)

| Élément | État |
|---|---|
| Dépôt, 19 modules au format ARCHITECTURE §4.3 | Fait |
| `identity.User` (UUIDv7, e-mail unique sans casse), `StaffProfile`, 8 rôles | Fait |
| allauth : e-mail vérifié, limitation des tentatives, TOTP et codes de secours | Fait |
| `/gestion/` refusée sans profil actif ni double authentification ; inactivité 30 min | Fait, testé |
| `core` : argent, temps de Cayenne, machines à états, cas d'usage, audit (ajout seul), outbox, séquences sans trou, fichiers, paramètres, verrous D-01 à D-21 | Fait, testé |
| Extensions `pg_trgm`, `unaccent`, configuration `french_unaccent` | Fait |
| Design de base : gabarits public, compte et gestion ; accueil et contact repris | Fait |
| Premier flux de bout en bout : contact → demande CRM → outbox → e-mails | Fait, testé |
| CI : Ruff, import-linter, tests d'architecture, pytest sur PostgreSQL, migrations, `check --deploy`, pip-audit | Fait (à activer sur GitHub) |
| Notifications internes (cloche, centre de notifications, client et gestion) et e-mails à la charte, y compris ceux d'allauth | Fait, testé |
| Gestion : tableau de bord par rôle, collaborateurs (invitation, rôles, désactivation), audit filtrable, supervision | Fait, testé |
| Alertes d'exploitation (ARCHITECTURE §8.5) | Fait, testé |
| Hébergement Netcup + Coolify (ADR-012) : `docker-compose.coolify.yml`, contrôles de santé | Fait |
| Mise en ligne du staging sur Netcup, déploiement depuis `main`, sauvegardes et restauration | **À faire sur le serveur** (DEPLOYMENT.md) |

Critères d'acceptation : accès `/gestion/` refusé sans double authentification ✔ ·
contrats import-linter actifs ✔ · déploiement depuis `main` ✘ · restauration en staging ✘.

## Lot 1 — Catalogue public

`autodata`, `catalog`, `vehicles`, `parts`, recherche, site public, `crm` (prospects, attribution),
`content` (pages légales), import initial (D-21).

État : code livré et testé (192 tests). Reste côté entreprise : textes légaux validés par le conseil puis
publiés depuis /gestion/contenus/, saisie du stock réel (ou import CSV), décisions D-01 à D-21, mise en ligne
sur Netcup (DEPLOYMENT.md).

## Lot 2 — Achats et registre

`procurement` (fournisseurs, offres, commandes et bons PDF, réceptions partielles, frais d'approche répartis
au centime, PMP, achats directs, retours) et `registry` (registre des objets mobiliers, identités chiffrées,
rectifications, consultations tracées, export PDF).

État : code livré et testé (230 tests). PMP vérifié sur un cas calculé à la main ; stock négatif impossible
(contraintes en base) ; réception validée figée par déclencheurs. Reste côté entreprise : générer et conserver
`FIELD_ENCRYPTION_KEYS`, faire valider la liste des mentions du registre (§15.2), saisir fournisseurs et
inventaire initial (ajustement « Stock initial » ou import CSV, puis inventaire rapproché depuis /gestion/stock/).

## Lot 3 — Vente au comptoir et facturation

`parties` complet (adresses, consentements, justificatifs chiffrés, doublons et fusion), `sales` (devis
versionnés et PDF, commandes, réservations, exécutions partielles, remise avec coût figé, retours et
rétractation), `billing` (factures, acomptes déduits, avoirs plafonnés, PDF scellés SHA-256, numérotation
continue par type et par exercice, règlements multiples, contre-passation, remboursement plafonné sous verrou,
plafond des espèces, exports comptables CSV), paiement en ligne Stripe (page à la charte, webhook signé),
e-mails clients à la charte avec PDF joints, écrans de gestion et indicateurs du tableau de bord.

État : code livré et testé (268 tests, dont concurrence réelle sur la dernière pièce, un véhicule, la
numérotation et les remboursements). Reste côté entreprise : faire valider par l'expert-comptable les mentions
de facture et la fiscalité (D-11, D-12), saisir préfixes et coordonnées légales, activer les moyens de paiement
(D-05), puis, pour le paiement en ligne, trancher D-04 et poser `STRIPE_SECRET_KEY` et `STRIPE_WEBHOOK_SECRET`.

## Lot 4 — Vente en ligne

Panier lié à la session puis au compte (prix et disponibilité recalculés à chaque affichage, fusion à la
connexion), validation de commande (client connecté à l'e-mail vérifié, CGV acceptées avec version, date et
adresse IP, total revérifié, clé d'idempotence), commande « soumise » avec stock réservé 48 h (D-02,
paramétrable) puis confirmée ou rejetée par un commercial, annulation par le client tant qu'elle n'est que
soumise, demandes de réservation de véhicule (SAL-11), favoris avec alerte de baisse de prix sur consentement,
espace client complet (profil, adresses, alertes, demandes, devis avec versions et acceptation en ligne,
commandes, factures PDF par URL signée, règlements, export JSON et fermeture du compte), formulaire de
rétractation (échéance calculée, accusé par e-mail), e-mails et notifications associés.

État : code livré et testé (288 tests, dont isolation entre clients et concurrence en ligne sur la dernière
pièce). Reste côté entreprise : publier les CGV, faire valider le parcours par un juriste et trancher D-01 ;
la rétractation s'ouvre quand D-01 est tranchée avec le paramètre `{"distance_selling": true}`. Le test
d'intrusion du critère d'acceptation est à commander avant l'ouverture.

## Lot 5 — Pilotage

Module `reporting` : les 18 indicateurs du SPEC §9.6 calculés sur les données réelles (CA commandé, facturé
et encaissé distingués, marge brute et taux de marge, ventes par type, véhicules disponibles et réservés,
pièces disponibles, en rupture et sous le seuil, valeur du stock, devis en attente et taux de transformation,
commandes en cours, conversion des demandes, délai de première réponse, paiements en attente, durée de vente
d'un véhicule, pièces populaires), période jour, semaine, mois, année ou personnalisée avec comparaison,
instantané quotidien (`KpiSnapshot`), écran `/gestion/indicateurs/` avec exports CSV du tableau et de
l'historique, carte « CA du mois » sur le tableau de bord, permissions `reporting.view_reports` et
`reporting.view_financials`.

État : code livré et testé (305 tests, dont rapprochement des indicateurs avec factures, avoirs, règlements
et remboursements, et nombre de requêtes constant). Reste côté entreprise, critère d'acceptation : rapprocher
les indicateurs d'un mois réel avec l'expert-comptable, et mesurer les budgets de performance (SPEC §13.1) en
staging avec les données réelles.
