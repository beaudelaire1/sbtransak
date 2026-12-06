# SPEC — SB Transak Guyane

**Version :** 1.1 · 3 décembre 2026
**Remplace :** « Spécifications techniques et plan complet d'implémentation » v1.0
**Statut :** proposée. Gel après l'atelier de validation avec SB Transak Guyane (§15).
**Architecture de référence :** `ARCHITECTURE.md` v1.0

## Conventions

- **DOIT**, **NE DOIT PAS** : exigence obligatoire. **PEUT** : option autorisée.
- Chaque exigence porte un identifiant stable (`SAL-07`). Les tests et les tickets y renvoient.
- Les noms de modules, de modèles et de champs sont en anglais dans le code, en français dans l'interface.
- Une exigence qui dépend d'une décision non tranchée renvoie à un verrou `D-xx` (§4). Tant que la décision n'est pas enregistrée, la fonctionnalité est bloquée côté serveur.

---

## 1. Objet et périmètre

SB Transak Guyane vend des véhicules neufs et d'occasion, et des pièces détachées neuves, d'occasion et reconditionnées, à des particuliers et à des professionnels.

La plateforme est son **outil de gestion commerciale unique** : catalogue public, demandes, devis, commandes, réservations, stock, achats, registre d'occasion, facturation, encaissements et pilotage.

### 1.1 Dans le périmètre

- Catalogue public de véhicules et de pièces, recherche, filtres, sélecteur de véhicule pour les pièces compatibles.
- Espace client : profil, adresses, favoris, demandes, devis, commandes, factures, données personnelles.
- Demandes entrantes et suivi des prospects.
- Devis versionnés, commandes au comptoir et en ligne, réservations, retrait et livraison locale.
- Stock des pièces et des véhicules, sans emplacement physique.
- Fournisseurs, commandes fournisseurs, réceptions partielles, frais d'approche, achats directs.
- Registre des objets mobiliers pour les biens d'occasion.
- Factures, factures d'acompte, avoirs, règlements multiples, remboursements, export comptable.
- Gestion des collaborateurs, rôles, audit, paramètres.
- Indicateurs et exports.

### 1.2 Hors périmètre

- Gestion d'entrepôt, emplacements, multi-dépôts, transferts.
- Application mobile native, SPA, microservices.
- Comptabilité générale (seul un export est produit).
- Atelier, réparation, ordres de réparation.
- Place de marché ouverte à des vendeurs tiers.
- Paiement en ligne, tant que D-04 n'est pas tranchée (l'architecture le prévoit).

### 1.3 Écarts avec la version 1.0

| Sujet | Version 1.0 | Version 1.1 | Raison |
|---|---|---|---|
| Client | `CustomerProfile` attaché à `User` | `Party` et `Customer`, compte web facultatif | Vente au comptoir sans compte |
| Stock | `PartStock` pour les pièces, `Reservation` pour les véhicules | Grand livre unique, suivi sériel ou vrac | Une seule logique de disponibilité |
| Statuts de paiement et de livraison | Stockés sur `Order` | Calculés | Une seule source de vérité |
| Pièce d'occasion | Quantité | Unité individualisée possible | Une pièce d'occasion est unique |
| Coûts | Sur le véhicule seulement | Prix moyen pondéré, coût spécifique, frais d'approche, coût figé à la vente | Marge fiable |
| Registre d'occasion | Absent | Module `registry` | Obligation légale |
| Modules | 15 applications | 16 modules métier et 3 de composition, frontières vérifiées | Voir `ARCHITECTURE.md` §4 |
| `compatibility`, `payments` | Applications séparées | Fusionnés dans `parts`, `autodata` et `billing` | Cohésion |
| Tâches | Celery et Redis | `django.tasks` avec backend PostgreSQL | Moins de services à exploiter |
| Administration | Entièrement sur mesure | Gestion sur mesure pour les flux, admin Django pour les référentiels | Effort maîtrisé |
| Phasage | 12 phases | 6 lots livrables | Mise en production progressive |

---

## 2. Acteurs et rôles

| Acteur | Code | Mission |
|---|---|---|
| Visiteur | — | Consulter le catalogue, envoyer une demande |
| Client particulier | `CLIENT` | Commander, suivre ses demandes, devis, commandes et factures |
| Client professionnel | `CLIENT` | Idem, avec raison sociale, SIRET et adresse de facturation |
| Super administrateur | `SUPER_ADMIN` | Comptes, rôles, paramètres techniques. Seul accès à l'admin Django. |
| Direction | `DIRECTION` | Tous les flux, paramètres métier, dérogations, pilotage |
| Responsable commercial | `RESPONSABLE_COMMERCIAL` | Équipe commerciale, prix de vente, remises au-delà du plafond, annulations |
| Commercial | `COMMERCIAL` | Demandes, prospects, devis, commandes, encaissements au comptoir |
| Gestionnaire de stock | `GESTIONNAIRE_STOCK` | Achats, réceptions, inventaires, ajustements, registre |
| Gestionnaire de catalogue | `GESTIONNAIRE_CATALOGUE` | Fiches, médias, compatibilités, publication |
| Comptabilité | `COMPTABILITE` | Émission des factures et avoirs, règlements, remboursements, exports |
| Préparateur | `PREPARATEUR` | Préparation des véhicules et des commandes, réceptions, remise au client |

Un collaborateur PEUT cumuler plusieurs rôles. La matrice des permissions est au §11.

---

## 3. Glossaire

| Terme | Définition |
|---|---|
| Tiers (*Party*) | Personne ou société connue de SB Transak : client, fournisseur, vendeur d'occasion. Une même personne peut tenir plusieurs rôles. |
| Produit | Tout article vendable, véhicule ou pièce. Porte la référence interne, le titre, le prix et la publication. |
| Article de stock (*StockItem*) | Situation de stock d'un produit : quantité physique, quantité allouée, coût moyen. |
| Suivi sériel | Article d'une seule unité (0 ou 1) : véhicule, pièce d'occasion unique. |
| Suivi en vrac | Article en quantité fongible : pièce neuve. |
| Mouvement | Entrée, sortie ou ajustement du grand livre de stock. Jamais modifié ni supprimé. |
| Allocation | Quantité retenue pour une ligne de commande. Bloque la vente à un autre client. |
| Réservation | Allocation d'un véhicule pour un client. |
| Demande (*Inquiry*) | Message entrant : renseignement, demande de devis, demande de réservation, rappel. |
| Prospect (*Lead*) | Opportunité de vente suivie par un commercial. |
| Devis | Proposition commerciale versionnée. Une version envoyée est figée. |
| Commande | Engagement de vente. Ses prix sont figés. |
| Exécution (*Fulfillment*) | Remise au client, par retrait ou livraison, d'une partie ou de la totalité d'une commande. |
| Facture d'acompte | Facture émise à l'encaissement d'un acompte, déduite de la facture finale. |
| Avoir | Document qui annule ou réduit une facture émise. |
| Règlement | Encaissement reçu d'un client, affecté à une commande et à des factures. |
| Frais d'approche | Fret, transitaire, octroi de mer et autres frais ajoutés au coût d'achat. |
| PMP | Prix moyen pondéré du stock d'un article en vrac. |
| Registre | Registre des objets mobiliers d'occasion, tenu au titre des obligations des revendeurs. |
| Verrou de décision | Fonctionnalité bloquée tant qu'une décision métier n'est pas enregistrée. |

---

## 4. Décisions métier en attente (verrous)

Chaque décision est un enregistrement `DecisionGate`. Tant qu'elle n'est pas tranchée, le comportement par défaut ci-dessous s'applique.

| Code | Sujet | Question | Comportement par défaut |
|---|---|---|---|
| D-01 | Commande en ligne | La validation en ligne engage-t-elle le client (vente à distance) ou n'est-ce qu'une demande ? | Pièces : commande soumise, à confirmer par un commercial. Véhicules : demande de réservation uniquement. |
| D-02 | Durée des allocations | Durée d'une allocation en ligne et d'une réservation de véhicule | Allocation en ligne : 48 h. Réservation de véhicule : fixée à la main par le commercial, 7 jours au plus. Paramétrable. |
| D-03 | Vente sur commande | Vendre une pièce non détenue en stock ? | Interdit. Une ligne ne peut pas dépasser la quantité disponible. |
| D-04 | Paiement en ligne | Prestataire et modalités | Désactivé. |
| D-05 | Moyens de paiement sur place | Espèces, carte, virement, chèque, autres | Moyens activables dans les paramètres. Aucun n'est actif par défaut. |
| D-06 | Exécution | Retrait, livraison locale, expédition | Retrait seul. |
| D-07 | Frais de livraison | Calcul et conditions | Aucun frais tant que la livraison est désactivée. |
| D-08 | Acompte véhicule | Montant fixe, pourcentage ou décision commerciale | Saisi par le commercial, sans minimum. |
| D-09 | Financement | Solution de financement proposée ? | Aucune. Pas de mention de crédit sur le site. |
| D-10 | Garanties commerciales | Durées et conditions par type de produit | Champs facultatifs sur la fiche. Les garanties légales s'affichent toujours. |
| D-11 | Fiscalité | Régime, taux, mentions | TVA à 0 avec mention d'exonération (art. 294 du CGI), à valider par l'expert-comptable avant la première facture. |
| D-12 | Facturation et caisse | Formats de numérotation, conditions de paiement, obligation de logiciel de caisse certifié | Émission bloquée tant que le format n'est pas saisi. |
| D-13 | Compatibilités | Source des données | Saisie manuelle, statut « non vérifiée » par défaut. |
| D-14 | Disponibilité fournisseurs | Mode de récupération | Saisie manuelle des offres. |
| D-15 | Équipe | Nombre et profils des collaborateurs | Rôles du §2. |
| D-16 | Registre | Papier alimenté par export, ou registre numérique conforme ISO 14641-1 | Export PDF quotidien à reporter sur le registre papier coté et paraphé. |
| D-17 | Reprises, dépôt-vente | Activités pratiquées ? | Reprise possible comme achat direct. Pas de dépôt-vente. |
| D-18 | Démontage de véhicules | SB Transak démonte-t-il des véhicules ? | Non géré. Le VIN du véhicule donneur PEUT être saisi sur une pièce. |
| D-19 | Tarifs professionnels | Grille de prix ou remises dédiées | Prix unique. Remise manuelle sur devis. |
| D-20 | Clients hors Guyane | Vente et expédition hors du territoire | Non géré. |
| D-21 | Reprise de données | Données existantes à importer | Import CSV des pièces et des clients au lot 1, si fichiers fournis. |

---

## 5. Exigences fonctionnelles

### 5.1 Comptes et authentification (IDN)

| ID | Exigence |
|---|---|
| IDN-01 | Un visiteur DOIT pouvoir créer un compte client par e-mail et mot de passe. L'e-mail DOIT être vérifié avant toute commande. |
| IDN-02 | L'e-mail est unique, sans distinction de casse. |
| IDN-03 | La réinitialisation du mot de passe DOIT passer par un lien à usage unique, valable une heure. |
| IDN-04 | Les tentatives de connexion DOIVENT être limitées par compte et par adresse IP. |
| IDN-05 | Tout collaborateur DOIT activer la double authentification (TOTP et codes de secours) avant d'accéder à `/gestion/`. |
| IDN-06 | Un collaborateur désactivé perd immédiatement toutes ses sessions. |
| IDN-07 | Un client PEUT supprimer son compte. Ses données sont anonymisées. Les documents émis sont conservés (§13.5). |

### 5.2 Tiers et clients (PTY)

| ID | Exigence |
|---|---|
| PTY-01 | Un client DOIT pouvoir exister sans compte web (vente au comptoir, téléphone). |
| PTY-02 | Un compte web s'attache à un client existant par e-mail vérifié, ou crée un nouveau client. |
| PTY-03 | Un client professionnel DOIT porter une raison sociale. SIRET et numéro de TVA sont facultatifs et validés au format. |
| PTY-04 | Un client a plusieurs adresses, avec une adresse de facturation et une adresse de livraison par défaut. |
| PTY-05 | La détection de doublons DOIT signaler un tiers existant de même e-mail, de même téléphone ou de même SIRET. La fusion est réservée à `DIRECTION`. |
| PTY-06 | Les consentements (prospection par e-mail, par SMS) sont enregistrés avec date, canal et texte présenté. |
| PTY-07 | Un justificatif d'identité (type, numéro, autorité, date) PEUT être enregistré, chiffré. Il est exigé pour le registre et pour un paiement en espèces au-delà du plafond résident. |

### 5.3 Référentiel automobile (AUT)

| ID | Exigence |
|---|---|
| AUT-01 | Le référentiel contient les constructeurs, les modèles et les configurations (plage d'années, motorisation, code moteur, carburant, cylindrée, puissance, carrosserie). |
| AUT-02 | Les équipements (`Feature`) forment une liste fermée, groupée par famille, utilisée pour filtrer. |
| AUT-03 | Le référentiel PEUT être importé depuis un fournisseur de données, via un adaptateur (D-13). |

### 5.4 Catalogue et publication (CAT)

| ID | Exigence |
|---|---|
| CAT-01 | Tout produit a une référence interne unique, un titre, un slug unique, une catégorie, un prix catalogue et une catégorie de taxe. |
| CAT-02 | Un produit est soit un véhicule, soit une pièce, jamais les deux (contrainte en base). |
| CAT-03 | Les catégories forment un arbre. Un produit appartient à une catégorie feuille. |
| CAT-04 | Les images sont ordonnées. La première est la principale. Chaque image a un texte alternatif. |
| CAT-05 | La publication suit la machine à états du §7.1. Un produit incomplet NE DOIT PAS être publiable. |
| CAT-06 | Un changement de slug conserve l'ancien et redirige en 301. |
| CAT-07 | Une promotion porte sur des produits ou des catégories, avec un pourcentage ou un montant, une date de début et une date de fin. Les promotions ne se cumulent pas : la plus avantageuse s'applique. |
| CAT-08 | Le prix effectif est calculé par le moteur de prix unique (`ARCHITECTURE.md` §5.6). |
| CAT-09 | Le prix d'achat et le coût de revient ne sont visibles qu'avec la permission `catalog.view_costs`. |
| CAT-10 | Un produit archivé n'est plus visible publiquement mais reste référencé par l'historique. |

### 5.5 Véhicules (VEH)

| ID | Exigence |
|---|---|
| VEH-01 | Un véhicule est une unité physique, suivie en stock en mode sériel. |
| VEH-02 | Le VIN est normalisé (17 caractères, majuscules) et unique quand il est renseigné. Il est obligatoire pour un véhicule d'occasion. |
| VEH-03 | Le cycle de préparation suit le §7.2. Un véhicule en préparation NE DOIT PAS être publiable ni vendable. |
| VEH-04 | Le statut affiché (en préparation, disponible, réservé, vendu) est calculé à partir du cycle et du stock. Il n'est pas saisi. |
| VEH-05 | Les frais rattachés (transport, octroi de mer, préparation, contrôle technique, carte grise) sont saisis en lignes de coût. Le coût de revient est leur somme avec le prix d'achat. |
| VEH-06 | Le VIN et l'immatriculation complète NE DOIVENT PAS apparaître sur le site public. L'immatriculation PEUT être affichée masquée. |
| VEH-07 | Un véhicule vendu reste visible sur le site avec la mention « Vendu » pendant une durée paramétrable, puis il est dépublié automatiquement. Sa fiche est conservée. |
| VEH-08 | La fiche publique affiche des véhicules similaires : même modèle, puis même carrosserie dans une fourchette de prix de plus ou moins 20 %. |

### 5.6 Pièces et compatibilités (PRT)

| ID | Exigence |
|---|---|
| PRT-01 | Une pièce a un état (neuve, occasion, reconditionnée), une marque de fabricant et un mode de suivi (vrac ou sériel). |
| PRT-02 | Une pièce d'occasion unique DOIT être suivie en mode sériel, avec un grade d'état et des photos propres. |
| PRT-03 | Une pièce a plusieurs références (OEM, fabricant). Chacune est stockée telle que saisie et normalisée. La recherche porte sur la forme normalisée. |
| PRT-04 | Une compatibilité relie une pièce à une configuration avec un statut : confirmée, indicative, non vérifiée. |
| PRT-05 | Une compatibilité confirmée DOIT porter une source, une date et un auteur de vérification (contrainte en base). |
| PRT-06 | Le site DOIT afficher le statut de chaque compatibilité. Une compatibilité non vérifiée NE DOIT PAS être présentée comme certaine. |
| PRT-07 | Le sélecteur de véhicule (constructeur, modèle, année, configuration) filtre les pièces compatibles. Le choix est mémorisé pour la session. |
| PRT-08 | Le code douanier PEUT être renseigné, pour le calcul de l'octroi de mer à l'import. |

### 5.7 Stock (STK)

| ID | Exigence |
|---|---|
| STK-01 | Toute variation de stock DOIT passer par un mouvement du grand livre. Aucune quantité n'est modifiable directement. |
| STK-02 | Les mouvements NE DOIVENT PAS être modifiés ni supprimés. Une erreur se corrige par un mouvement de correction lié. |
| STK-03 | La quantité physique ne peut pas être négative. La quantité allouée est comprise entre 0 et la quantité physique (contraintes en base). |
| STK-04 | Une allocation a une date d'expiration facultative. À expiration, elle est libérée automatiquement et le commercial est notifié. |
| STK-05 | Un ajustement exige un motif choisi dans une liste (casse, perte, erreur de saisie, inventaire) et un commentaire. |
| STK-06 | Un inventaire PEUT être fait par sélection (catégorie, marque). Les écarts validés génèrent les ajustements en une transaction. |
| STK-07 | Un seuil minimal par article déclenche une alerte quotidienne aux gestionnaires de stock. |
| STK-08 | Le coût des articles en vrac est le PMP, recalculé à chaque entrée. Le coût des articles sériels est leur coût spécifique. |
| STK-09 | Chaque sortie enregistre son coût unitaire, qui sert au calcul de marge. |

### 5.8 Achats et fournisseurs (PRC)

| ID | Exigence |
|---|---|
| PRC-01 | Un fournisseur est un tiers avec des conditions commerciales : délai de paiement, devise, délai de livraison habituel. |
| PRC-02 | Une offre fournisseur relie un fournisseur à une pièce : référence fournisseur, prix, devise, délai, disponibilité, date de vérification. |
| PRC-03 | Une commande fournisseur suit le §7.9. Elle peut être générée depuis les alertes de seuil. |
| PRC-04 | Une réception PEUT être partielle. Seules les quantités réellement reçues entrent en stock. |
| PRC-05 | Une réception en devise étrangère enregistre le taux de change utilisé. |
| PRC-06 | Les frais d'approche (fret, transitaire, octroi de mer, octroi de mer régional) sont répartis sur les lignes de la réception, au prorata de la valeur par défaut ou de la quantité, avant validation. |
| PRC-07 | Une réception validée est figée. Une erreur se corrige par un retour fournisseur ou un ajustement. |
| PRC-08 | Un achat direct (rachat à un particulier, reprise, achat ponctuel) crée en une seule opération le tiers vendeur, le produit, l'entrée de stock et l'inscription au registre si le bien est d'occasion. |
| PRC-09 | Un retour fournisseur sort le stock et conserve le lien avec la réception d'origine. |

### 5.9 Registre des objets mobiliers (REG)

| ID | Exigence |
|---|---|
| REG-01 | Toute entrée d'un bien d'occasion (réception, achat direct, retour client d'un bien d'occasion acheté ailleurs) DOIT créer une inscription au registre, dans la même transaction. |
| REG-02 | Une inscription porte un numéro d'ordre continu, la date, la description et l'identification du bien (VIN, numéro de série, référence), l'identité du vendeur et son justificatif, le prix et le mode de règlement. La liste exacte des mentions est à valider sur le modèle réglementaire. |
| REG-03 | Une inscription NE DOIT PAS être modifiée ni supprimée. Une erreur se corrige par une inscription rectificative liée. |
| REG-04 | Le registre est exportable en PDF par période, mis en page pour le report sur le registre papier (D-16). |
| REG-05 | Chaque consultation du registre est tracée (qui, quand, quoi, motif) et conservée un an. |
| REG-06 | Les données d'identité des vendeurs sont chiffrées en base. |

### 5.10 CRM (CRM)

| ID | Exigence |
|---|---|
| CRM-01 | Les formulaires publics (contact, renseignement sur un produit, demande de devis, demande de réservation, rappel) créent une demande. |
| CRM-02 | Une demande est rattachée à un tiers existant (e-mail ou téléphone identique) ou en crée un. |
| CRM-03 | Une demande est attribuée à un commercial, manuellement ou par règle (tourniquet entre commerciaux actifs). |
| CRM-04 | Une demande non traitée depuis un délai paramétrable (4 heures ouvrées par défaut) remonte au responsable commercial. |
| CRM-05 | Un prospect regroupe demandes, interactions, devis et commandes pour un même besoin. |
| CRM-06 | Une interaction (appel, e-mail, visite, message) est datée, typée et rattachée au tiers. |
| CRM-07 | Une relance a une échéance et un responsable. Elle apparaît dans le tableau de bord du commercial. |
| CRM-08 | Un prospect se clôt gagné (commande confirmée, clôture automatique) ou perdu (motif obligatoire). |
| CRM-09 | Un commercial voit ses prospects et les demandes non attribuées. Le responsable commercial voit tout. |

### 5.11 Ventes (SAL)

| ID | Exigence |
|---|---|
| SAL-01 | Le panier est lié à la session ou au compte. Il ne fige aucun prix. Prix et disponibilité sont recalculés à chaque affichage et à la validation. |
| SAL-02 | Un devis contient des lignes de véhicules et de pièces. Chaque ligne fige la désignation, la référence, le prix unitaire, la remise et le taux de taxe. |
| SAL-03 | Un devis envoyé est figé. Toute modification crée une nouvelle version. Les versions précédentes restent consultables. |
| SAL-04 | Un devis a une date de validité. À échéance, il passe automatiquement à « expiré ». |
| SAL-05 | Le client PEUT accepter un devis depuis son espace. Le commercial PEUT enregistrer une acceptation reçue autrement, avec sa preuve. |
| SAL-06 | La conversion d'un devis accepté en commande revérifie la disponibilité. Elle échoue avec un message explicite si un article n'est plus disponible. |
| SAL-07 | Une commande peut mêler véhicules et pièces. Une ligne de véhicule a une quantité de 1. |
| SAL-08 | Les allocations sont créées à la soumission en ligne (durée D-02) ou à la confirmation en gestion. |
| SAL-09 | Une remise au-delà du plafond paramétré (en pourcentage) exige `sales.discount_above_limit`. Un prix sous le coût de revient exige `sales.sell_below_cost`. |
| SAL-10 | Une commande en ligne enregistre la version des CGV acceptées, la date et l'adresse IP. |
| SAL-11 | La commande en ligne d'un véhicule est une demande de réservation tant que D-01 n'est pas tranchée. |
| SAL-12 | L'annulation libère les allocations. Une commande ayant un règlement ou une facture exige un remboursement ou un avoir avant de passer à « annulée ». |
| SAL-13 | L'exécution (retrait ou livraison) peut être partielle. La remise consomme les allocations et crée les sorties de stock. |
| SAL-14 | La remise d'un véhicule exige que la commande soit soldée, sauf dérogation tracée de `DIRECTION`. |
| SAL-15 | Un retour client crée une entrée en stock (remise en vente ou rebut) et déclenche un avoir. |
| SAL-16 | Si la vente relève de la vente à distance (D-01), le client PEUT exercer sa rétractation pendant 14 jours à compter du lendemain de la remise. La plateforme fournit le formulaire, calcule l'échéance et trace la demande. |
| SAL-17 | Les statuts de paiement et d'exécution d'une commande sont calculés, jamais saisis (§9.4). |

### 5.12 Facturation et règlements (BIL)

| ID | Exigence |
|---|---|
| BIL-01 | Une facture est créée depuis une commande, sur tout ou partie des lignes remises. |
| BIL-02 | L'émission attribue un numéro continu sans trou, fige les données, génère le PDF et calcule son empreinte SHA-256, en une seule transaction. |
| BIL-03 | Une facture émise NE DOIT PAS être modifiée ni supprimée (trigger en base). |
| BIL-04 | Une correction se fait par un avoir, total ou partiel, qui référence la facture et ne dépasse pas le montant restant à créditer. |
| BIL-05 | Un acompte encaissé DOIT donner lieu à une facture d'acompte. La facture finale déduit les acomptes facturés. |
| BIL-06 | Une commande accepte plusieurs règlements, partiels, par moyens différents. |
| BIL-07 | Un règlement est affecté à une commande, puis aux factures. Le total affecté ne dépasse pas le montant du règlement. |
| BIL-08 | Un règlement est immuable. Une erreur se corrige par une contre-passation (règlement négatif lié), avec motif. |
| BIL-09 | Un remboursement référence un règlement et ne dépasse pas le montant encaissé non remboursé (vérifié sous verrou). |
| BIL-10 | Le paiement en espèces est refusé côté serveur au-delà du plafond applicable à la résidence fiscale du client, cumulé sur la commande (§8.5). |
| BIL-11 | Chaque règlement porte une clé d'idempotence. Une double soumission ne crée pas deux règlements. |
| BIL-12 | Les mentions légales de facture (vendeur, client, numéro, dates, désignations, quantités, prix, taxes, mention d'exonération, conditions de paiement, pénalités pour les professionnels) sont paramétrées et validées par l'expert-comptable (D-11, D-12). |
| BIL-13 | Un export comptable (journal des ventes, journal des encaissements) est disponible en CSV par période. |

### 5.13 Site public (PUB)

| ID | Exigence |
|---|---|
| PUB-01 | L'accueil présente : recherche de véhicule, recherche de pièce, véhicules récents, véhicules mis en avant, pièces populaires, promotions, présentation de l'entreprise, contact. |
| PUB-02 | Catalogue des véhicules, filtres : marque, modèle, prix, année, kilométrage, carburant, boîte, transmission, carrosserie, couleur, état, puissance, portes, places, garantie, équipements. Tris : prix croissant ou décroissant, année, kilométrage, nouveautés, pertinence. |
| PUB-03 | Catalogue des pièces, filtres : catégorie, marque, référence OEM, référence fabricant, prix, état, compatibilité, disponibilité, promotion. |
| PUB-04 | Les filtres s'exécutent en base, sont combinables et modifient l'URL. Une URL filtrée est partageable. |
| PUB-05 | Les listes sont paginées : 24 éléments par page. |
| PUB-06 | La fiche véhicule présente : galerie, caractéristiques, équipements, description, prix, statut, garanties légales et commerciales, actions (renseignement, devis, réservation selon D-01), véhicules similaires. |
| PUB-07 | La fiche pièce présente : photos, références, description, état, prix, disponibilité, garanties, compatibilités avec leur statut, quantité, ajout au panier, produits similaires. |
| PUB-08 | La recherche globale couvre titres, descriptions, références normalisées et modèles, avec tolérance aux accents et aux fautes légères. |
| PUB-09 | Pages : à propos, contact, FAQ, mentions légales, confidentialité, CGV, gestion des cookies. Les pages légales sont versionnées. |
| PUB-10 | Chaque fiche publie des métadonnées structurées (schema.org `Vehicle`, `Product`, `Offer`), un plan de site et des URL canoniques. |

### 5.14 Espace client (ACC)

| ID | Exigence |
|---|---|
| ACC-01 | Le client consulte et modifie son profil, ses adresses, ses consentements et sa sécurité. |
| ACC-02 | Le client consulte ses demandes, devis (avec leurs versions), commandes, factures, avoirs et règlements. |
| ACC-03 | Le client télécharge ses factures et avoirs en PDF, par URL signée de courte durée. |
| ACC-04 | Le client gère ses favoris. Il PEUT être notifié d'une baisse de prix ou de la vente d'un véhicule favori, selon son consentement. |
| ACC-05 | Le client exporte ses données personnelles (JSON) et demande la suppression de son compte. |
| ACC-06 | Toute ressource consultée DOIT appartenir au client connecté. Sinon, la réponse est 404. |

### 5.15 Gestion (BO)

| ID | Exigence |
|---|---|
| BO-01 | Chaque liste propose, selon sa nature : recherche, filtres, tri, pagination, export CSV, actions groupées autorisées, fiche détaillée et historique. |
| BO-02 | Le tableau de bord est personnalisé par rôle : relances du jour, demandes non attribuées, allocations qui expirent, réceptions attendues, factures à émettre, alertes de stock. |
| BO-03 | La recherche interne trouve un produit par référence, VIN ou immatriculation, un document par numéro, un tiers par nom, e-mail, téléphone ou SIRET. |
| BO-04 | Chaque fiche montre son historique de statuts et son journal d'audit, selon les permissions. |
| BO-05 | Une action groupée s'exécute comme une suite de cas d'usage et rend un rapport : réussis, refusés avec motif. |
| BO-06 | Les paramètres métier et les verrous de décision sont gérés dans `/gestion/parametres/`. |

### 5.16 Contenus (CNT)

| ID | Exigence |
|---|---|
| CNT-01 | Les documents légaux (CGV, confidentialité, mentions légales) sont versionnés. Une version publiée est figée. |
| CNT-02 | Les bannières ont une période de diffusion et un emplacement. |
| CNT-03 | Les vitrines (véhicules mis en avant, pièces populaires) sont choisies à la main ou calculées (§9.6). |
| CNT-04 | La FAQ est ordonnée par thème. |

### 5.17 Notifications (NTF)

| ID | Exigence |
|---|---|
| NTF-01 | Tout e-mail part via l'outbox, après validation de la transaction. |
| NTF-02 | Chaque envoi est journalisé : destinataire, modèle, statut, identifiant du prestataire. |
| NTF-03 | Les modèles d'e-mail sont en français, au format HTML et texte. |
| NTF-04 | Les notifications internes s'affichent dans la gestion et peuvent être marquées comme lues. |
| NTF-05 | Les e-mails de prospection ne partent qu'avec un consentement valide et contiennent un lien de désinscription. |

### 5.18 Reporting (RPT)

| ID | Exigence |
|---|---|
| RPT-01 | Les indicateurs du §9.6 sont calculés à partir des données réelles, jamais saisis. |
| RPT-02 | Chaque indicateur accepte une période (jour, semaine, mois, année, personnalisée) et une comparaison avec la période précédente. |
| RPT-03 | CA commandé, CA facturé et CA encaissé sont toujours distingués et définis comme au §9.6. |
| RPT-04 | Un instantané quotidien fige les indicateurs, pour un historique stable. |
| RPT-05 | Tout tableau d'indicateurs est exportable en CSV. |
| RPT-06 | Les indicateurs financiers exigent `reporting.view_financials`. |

---

## 6. Modèle de données

Champs communs à tous les modèles (sauf mention) : `id` (UUIDv7), `created_at`, `updated_at`. Les agrégats édités en gestion ont un champ `version` (verrou optimiste). Les montants sont en `numeric(12,2)`, les coûts unitaires en `numeric(14,4)`.

### 6.1 `core`

- **AuditEntry** (ajout seul) : `actor` (→ User, nul pour le système), `action`, `entity_type`, `entity_id`, `changes` (JSON avant/après), `ip`, `user_agent`, `request_id`, `at`.
- **AccessLogEntry** (ajout seul) : `actor`, `resource_type`, `resource_id`, `purpose`, `at`. Conservé un an.
- **OutboxEvent** : `name` (avec version), `payload` (JSON), `occurred_at`, `available_at`, `attempts`, `processed_at`, `quarantined_at`, `last_error`.
- **ProcessedEvent** : `event` (→ OutboxEvent), `handler`. Unique `(event, handler)`.
- **NumberSequence** : `key` (ex. `invoice`), `period` (ex. `2027`), `next_value`. Unique `(key, period)`.
- **StoredFile** : `bucket` (`public`, `private`), `key`, `sha256`, `size`, `mime_type`, `original_name`, `owner_module`.
- **BusinessSettings** (une seule ligne) : coordonnées légales, logo, plafonds, durées, formats de numérotation, délais. Chaque modification est auditée.
- **DecisionGate** : `code` (D-01 à D-21), `status` (`PENDING`, `DECIDED`), `decision` (texte), `decided_by`, `decided_at`, `parameters` (JSON validé par schéma).

### 6.2 `identity`

- **User** : `email` (unique sur `Lower(email)`), `password`, `first_name`, `last_name`, `is_active`, `is_staff`, `date_joined`, `last_login`. `AUTH_USER_MODEL` défini dès le premier commit.
- **StaffProfile** : `user` (1:1), `employee_reference` (unique), `department`, `is_active`, `max_discount_rate` (facultatif, sinon le plafond global).

### 6.3 `parties`

- **Party** : `kind` (`PERSON`, `ORGANIZATION`), `first_name`, `last_name`, `company_name`, `siret` (14 chiffres, unique si renseigné), `vat_number`, `email`, `phone` (format E.164), `fiscal_residence` (`FR`, `OTHER`), `fiscal_residence_declared_at`, `notes`, `archived_at`. Contrainte : `company_name` obligatoire si `ORGANIZATION`.
- **Customer** : `party` (1:1), `customer_type` (`INDIVIDUAL`, `PROFESSIONAL`), `user` (→ User, 1:1, facultatif), `default_billing_address`, `default_delivery_address`, `assigned_to` (→ User, facultatif).
- **Address** : `party`, `label`, `line1`, `line2`, `postal_code`, `city`, `country` (ISO 3166, `GF` par défaut), `is_billing`, `is_delivery`.
- **Consent** : `party`, `purpose` (`EMAIL_MARKETING`, `SMS_MARKETING`, `PRICE_ALERTS`), `granted`, `channel`, `text_shown`, `at`. Ajout seul : l'état courant est la dernière ligne.
- **IdentityRecord** : `party`, `document_type`, `document_number` (chiffré), `issuing_authority`, `issued_on`, `verified_by`, `verified_at`.

### 6.4 `autodata`

- **Make** : `name` (unique), `slug`.
- **VehicleModel** : `make`, `name`, `slug`. Unique `(make, slug)`.
- **VehicleConfiguration** : `model`, `label`, `year_from`, `year_to` (nul si en cours), `engine_code`, `fuel_type`, `engine_capacity_cc`, `power_kw`, `power_hp`, `body_type`, `source`. Contrainte : `year_from <= year_to`.
- **Feature** : `family`, `name`, `slug`.

### 6.5 `catalog`

- **Category** : `parent` (facultatif), `name`, `slug`, `kind` (`VEHICLE`, `PART`), `position`. Unique `(parent, slug)`.
- **Brand** : `name` (unique), `slug`, `oem_make` (→ autodata.Make, facultatif).
- **Product** : `kind` (`VEHICLE`, `PART`), `sku` (unique), `title`, `slug` (unique), `description`, `category`, `list_price`, `tax_category`, `publication_status`, `published_at`, `search_vector`, `archived_at`. Unique `(id, kind)` pour les clés étrangères composites. Contrainte : `list_price >= 0`.
- **SlugHistory** : `product`, `slug` (unique).
- **ProductImage** : `product`, `file` (→ StoredFile), `variants` (JSON des clés), `alt_text`, `position`. Unique `(product, position)`.
- **Promotion** : `name`, `kind` (`PERCENT`, `AMOUNT`), `value`, `starts_at`, `ends_at`, `is_active`. Cibles dans **PromotionTarget** : `promotion`, `product` ou `category` (exactement un des deux). Contraintes : `ends_at > starts_at`, pourcentage entre 0 et 100.

### 6.6 `vehicles`

- **Vehicle** : `product` (1:1, avec `kind = 'VEHICLE'` imposé par clé composite), `model` (→ VehicleModel, obligatoire), `configuration` (facultatif), `version_label`, `condition` (`NEW`, `USED`), `vin` (unique si renseigné), `registration_number`, `year`, `first_registration_date`, `mileage_km`, `fuel_type`, `gearbox`, `transmission`, `body_type`, `exterior_color`, `interior_color`, `doors`, `seats`, `power_hp`, `fiscal_power`, `features` (M2M → Feature), `commercial_warranty_months`, `commercial_warranty_terms`, `lifecycle` (§7.2), `ready_at`. Contraintes : `condition = 'USED'` implique un VIN, `mileage_km >= 0`.
- **VehicleCostLine** : `vehicle`, `kind` (`PURCHASE`, `TRANSPORT`, `OCTROI_DE_MER`, `PREPARATION`, `INSPECTION`, `REGISTRATION`, `OTHER`), `amount`, `description`, `supporting_file`, `recorded_by`. Le coût de revient est la somme des lignes : il n'est pas stocké.

### 6.7 `parts`

- **Part** : `product` (1:1, avec `kind = 'PART'` imposé), `brand`, `condition` (`NEW`, `USED`, `REFURBISHED`), `condition_grade` (`A`, `B`, `C`, facultatif), `tracking` (`BULK`, `SERIAL`), `technical_description`, `customs_code`, `donor_vin`, `commercial_warranty_months`, `commercial_warranty_terms`. Contrainte : `condition = 'USED'` et pièce unique imposent `tracking = 'SERIAL'` (contrôlé dans le cas d'usage de création).
- **PartReference** : `part`, `kind` (`OEM`, `MANUFACTURER`), `value`, `normalized` (indexé, trigrammes). Unique `(part, kind, normalized)`.
- **Fitment** : `part`, `configuration`, `status` (`CONFIRMED`, `INDICATIVE`, `UNVERIFIED`), `source`, `verified_by`, `verified_at`, `notes`. Unique `(part, configuration)`. Contrainte : `CONFIRMED` impose `source`, `verified_by` et `verified_at`.

### 6.8 `inventory`

- **StockItem** : `product` (1:1), `tracking`, `on_hand`, `allocated`, `minimum_quantity`, `average_cost`, `version`. Contraintes : `on_hand >= 0`, `0 <= allocated <= on_hand`, `tracking = 'SERIAL'` implique `on_hand <= 1`.
- **StockMovement** (ajout seul) : `stock_item`, `kind` (`PURCHASE_RECEIPT`, `SALE`, `ALLOCATE`, `RELEASE`, `CUSTOMER_RETURN`, `SUPPLIER_RETURN`, `ADJUSTMENT`, `CORRECTION`), `delta_on_hand`, `delta_allocated`, `unit_cost`, `average_cost_after`, `reason`, `comment`, `corrects` (→ StockMovement, facultatif), `idempotency_key` (unique), `actor`, `occurred_at`.
- **Allocation** : `stock_item`, `quantity`, `holder` (texte, ex. `sales.order_line:<id>`), `status` (§7.6), `expires_at`, `released_reason`. Contrainte : `quantity > 0`.
- **StockCount** : `scope` (JSON), `status` (`OPEN`, `VALIDATED`, `CANCELLED`), `opened_by`, `validated_by`, `validated_at`. Lignes **StockCountLine** : `count`, `stock_item`, `expected`, `counted`.

### 6.9 `procurement`

- **Supplier** : `party` (1:1), `supplier_type` (`MANUFACTURER`, `DISTRIBUTOR`, `IMPORTER`, `INDIVIDUAL`), `payment_terms_days`, `currency`, `usual_lead_time_days`, `is_active`.
- **SupplierOffer** : `supplier`, `part`, `supplier_reference`, `purchase_price`, `currency`, `lead_time_days`, `availability` (`IN_STOCK`, `ON_ORDER`, `UNAVAILABLE`, `UNKNOWN`), `checked_at`. Unique `(supplier, part, supplier_reference)`.
- **PurchaseOrder** : `number`, `supplier`, `status` (§7.9), `currency`, `ordered_at`, `expected_at`, `notes`, `pdf` (→ StoredFile, à l'envoi).
- **PurchaseOrderLine** : `purchase_order`, `product`, `quantity_ordered`, `unit_price`. La quantité reçue est calculée depuis les réceptions.
- **GoodsReceipt** : `number`, `purchase_order` (facultatif), `supplier`, `status` (`DRAFT`, `POSTED`), `received_at`, `exchange_rate`, `received_by`.
- **GoodsReceiptLine** : `receipt`, `purchase_order_line` (facultatif), `product`, `quantity`, `unit_price`, `allocated_landed_cost`, `unit_cost` (calculé à la validation), `stock_movement` (→ StockMovement, renseigné à la validation).
- **LandedCost** : `receipt`, `kind` (`FREIGHT`, `FORWARDER`, `OCTROI_DE_MER`, `OCTROI_DE_MER_REGIONAL`, `OTHER`), `amount`, `allocation_method` (`BY_VALUE`, `BY_QUANTITY`), `supporting_file`.
- **DirectPurchase** : `seller` (→ Party), `kind` (`BUYBACK`, `TRADE_IN`, `ONE_OFF`), `purchased_at`, `price`, `payment_method`, `receipt` (→ GoodsReceipt créée en même temps), `register_entry` (→ RegisterEntry).
- **SupplierReturn** : `supplier`, `receipt`, `status`, lignes `product`, `quantity`, `reason`, `stock_movement`.

### 6.10 `registry`

- **RegisterEntry** (ajout seul) : `number` (continu, via NumberSequence `register`), `recorded_at`, `product`, `description`, `identification` (VIN, numéro de série, référence), `seller` (→ Party), `seller_identity_snapshot` (chiffré), `price`, `payment_method`, `rectifies` (→ RegisterEntry, facultatif), `recorded_by`.

### 6.11 `crm`

- **Inquiry** : `kind` (`INFORMATION`, `QUOTE_REQUEST`, `RESERVATION_REQUEST`, `CALLBACK`, `CONTACT`), `party`, `product` (facultatif), `channel` (`WEB`, `PHONE`, `WALK_IN`, `EMAIL`, `SOCIAL`), `message`, `status` (§7.11), `assigned_to`, `lead` (facultatif), `outcome`, `source_ip`, `consent_snapshot`.
- **Lead** : `party`, `title`, `status` (§7.12), `assigned_to`, `estimated_value`, `lost_reason`, `closed_at`.
- **Interaction** : `party`, `lead` (facultatif), `kind` (`CALL`, `EMAIL`, `VISIT`, `MESSAGE`, `NOTE`), `content`, `author`, `occurred_at`.
- **FollowUp** : `party`, `lead` (facultatif), `assigned_to`, `due_at`, `status` (`TODO`, `DONE`, `CANCELLED`), `notes`.

### 6.12 `sales`

- **Cart** : `session_key` ou `customer`, `expires_at`. Lignes **CartLine** : `cart`, `product`, `quantity`. Unique `(cart, product)`.
- **Quote** : `number`, `customer`, `lead` (facultatif), `status` (§7.3), `current_version` (→ QuoteVersion), `created_by`.
- **QuoteVersion** : `quote`, `version_no`, `status` (`DRAFT`, `FROZEN`), `issued_at`, `valid_until`, `subtotal`, `discount_total`, `tax_total`, `total`, `terms`, `pdf` (→ StoredFile). Unique `(quote, version_no)`. Immuable une fois `FROZEN` (trigger).
- **QuoteLine** : `version`, `product`, `description_snapshot`, `sku_snapshot`, `quantity`, `unit_price`, `discount_kind`, `discount_value`, `discount_amount`, `tax_rate`, `line_net`, `line_tax`, `line_total`, `price_origin` (JSON : prix catalogue, promotion, dérogation).
- **Order** : `number`, `customer`, `source` (`WEB`, `COUNTER`, `PHONE`, `QUOTE`), `source_quote_version` (facultatif), `status` (§7.4), `billing_address_snapshot`, `delivery_address_snapshot`, `fulfillment_method` (`PICKUP`, `LOCAL_DELIVERY`), `subtotal`, `discount_total`, `tax_total`, `total`, `cgv_version` (→ content.LegalDocumentVersion), `accepted_ip`, `idempotency_key` (unique), `created_by`.
- **OrderLine** : comme `QuoteLine`, plus `order`, `allocation_id`, `unit_cost_snapshot` (renseigné à la remise). Contrainte : véhicule implique `quantity = 1`.
- **Fulfillment** : `order`, `method`, `status` (§7.5), `planned_at`, `handed_over_at`, `handed_over_by`, `recipient_name`, `proof_file`. Lignes **FulfillmentLine** : `fulfillment`, `order_line`, `quantity`, `stock_movement`.
- **CustomerReturn** : `order`, `reason` (`WITHDRAWAL`, `DEFECT`, `NON_CONFORMITY`, `GOODWILL`), `status` (§7.8), `requested_at`, `withdrawal_deadline`, lignes `order_line`, `quantity`, `disposition` (`RESTOCK`, `SCRAP`), `stock_movement`.

### 6.13 `billing`

- **Invoice** : `kind` (`INVOICE`, `DEPOSIT`, `CREDIT_NOTE`), `number` (unique par type et exercice), `order`, `customer`, `credited_invoice` (pour un avoir), `status` (§7.7), `issue_date`, `due_date`, `seller_snapshot`, `customer_snapshot`, `subtotal`, `discount_total`, `tax_total`, `total`, `deducted_deposits`, `legal_mentions`, `pdf` (→ StoredFile), `pdf_sha256`, `issued_by`. Contrainte : `CREDIT_NOTE` impose `credited_invoice`.
- **InvoiceLine** : `invoice`, `order_line` (facultatif pour un acompte), `description_snapshot`, `sku_snapshot`, `quantity`, `unit_price`, `discount_amount`, `tax_rate`, `line_net`, `line_tax`, `line_total`.
- **Payment** : `order`, `customer`, `amount` (négatif pour une contre-passation), `method` (`CASH`, `CARD`, `TRANSFER`, `CHEQUE`, `OTHER`), `received_at`, `reference`, `reverses` (→ Payment, facultatif), `reason`, `idempotency_key` (unique), `recorded_by`. Ajout seul.
- **PaymentAllocation** : `payment`, `invoice`, `amount`. La somme par règlement ne dépasse pas son montant.
- **Refund** : `payment`, `amount`, `method`, `reason`, `refunded_at`, `credit_note` (facultatif), `recorded_by`. Ajout seul.

### 6.14 `content`

- **LegalDocument** : `kind` (`CGV`, `PRIVACY`, `LEGAL_NOTICE`, `COOKIES`). **LegalDocumentVersion** : `document`, `version_no`, `body`, `published_at`. Immuable après publication.
- **FaqEntry** : `theme`, `question`, `answer`, `position`, `is_published`.
- **Banner** : `slot`, `title`, `image`, `link`, `starts_at`, `ends_at`.
- **Showcase** : `slot` (`FEATURED_VEHICLES`, `POPULAR_PARTS`), `mode` (`MANUAL`, `COMPUTED`), éléments ordonnés.

### 6.15 `notifications` et `reporting`

- **Notification** : `recipient` (→ User), `kind`, `title`, `link`, `read_at`.
- **EmailMessage** : `to`, `template`, `context` (JSON), `status` (`QUEUED`, `SENT`, `FAILED`), `provider_id`, `sent_at`, `error`.
- **KpiSnapshot** : `date` (jour de Cayenne), `metric`, `dimension` (JSON), `value`. Unique `(date, metric, dimension)`.

---

## 7. Machines à états

Toute transition passe par `transition_to()` et écrit une ligne d'historique (de, vers, acteur, date, motif). Une transition absente des tableaux est interdite.

### 7.1 Publication d'un produit

| De | Vers | Permission | Garde |
|---|---|---|---|
| `DRAFT` | `PUBLISHED` | `catalog.publish_product` | Titre, catégorie, prix supérieur à 0, au moins une image. Véhicule : cycle `READY`. Pièce : marque et état renseignés. |
| `PUBLISHED` | `UNPUBLISHED` | `catalog.publish_product` ou système (véhicule vendu, délai écoulé) | — |
| `UNPUBLISHED` | `PUBLISHED` | `catalog.publish_product` | Mêmes gardes que la première publication |
| `DRAFT`, `UNPUBLISHED` | `ARCHIVED` | `catalog.archive_product` | Aucune allocation active, stock physique nul ou véhicule vendu |

### 7.2 Cycle d'un véhicule

| De | Vers | Permission | Garde |
|---|---|---|---|
| `PREPARATION` | `READY` | `vehicles.mark_ready` | Champs obligatoires renseignés, au moins une ligne de coût `PURCHASE` |
| `READY` | `PREPARATION` | `vehicles.mark_ready` | Aucune allocation active |
| `READY`, `PREPARATION` | `WITHDRAWN` | `vehicles.withdraw` | Aucune allocation active |
| `WITHDRAWN` | `PREPARATION` | `vehicles.withdraw` | — |

Statut affiché (calculé) : `PREPARATION` → « En préparation ». `READY` avec stock 1 et allocation 0 → « Disponible ». Allocation 1 → « Réservé ». Stock 0 après une vente → « Vendu ». `WITHDRAWN` → non affiché.

### 7.3 Devis

| De | Vers | Permission | Garde ou effet |
|---|---|---|---|
| `DRAFT` | `SENT` | `sales.send_quote` | Au moins une ligne, client renseigné. Effet : version figée, numéro, PDF, e-mail. |
| `SENT` | `ACCEPTED` | Client propriétaire, ou `sales.record_acceptance` avec preuve | Date du jour au plus tard à `valid_until` |
| `SENT` | `DECLINED` | Client ou `sales.send_quote` | Motif facultatif |
| `SENT` | `EXPIRED` | Système | Fin du jour de `valid_until`, heure de Cayenne |
| `SENT`, `DECLINED`, `EXPIRED` | `DRAFT` | `sales.send_quote` | Effet : nouvelle version `n+1` créée depuis la précédente |
| `ACCEPTED` | `CONVERTED` | `sales.create_order` | Disponibilité revérifiée. Effet : commande créée. |

### 7.4 Commande

| De | Vers | Permission | Garde ou effet |
|---|---|---|---|
| — | `DRAFT` | `sales.create_order` | Saisie en gestion |
| — | `SUBMITTED` | Client avec e-mail vérifié | CGV acceptées. Effet : allocations avec expiration (D-02). |
| `DRAFT` | `CONFIRMED` | `sales.confirm_order` | Effet : allocations. Disponibilité suffisante, sinon refus. |
| `SUBMITTED` | `CONFIRMED` | `sales.confirm_order` | Allocations encore actives, ou réallouées |
| `SUBMITTED` | `REJECTED` | `sales.confirm_order` | Motif obligatoire. Effet : allocations libérées, e-mail. |
| `CONFIRMED` | `COMPLETED` | Système | Toutes les lignes remises et facturées |
| `DRAFT`, `SUBMITTED` | `CANCELLED` | `sales.cancel_order` ou client (`SUBMITTED` seulement) | Effet : allocations libérées |
| `CONFIRMED` | `CANCELLED` | `sales.cancel_confirmed_order` | Aucune ligne remise. Solde remboursé et factures annulées par avoir. Effet : allocations libérées. |

### 7.5 Exécution

| De | Vers | Permission | Garde ou effet |
|---|---|---|---|
| — | `PLANNED` | `sales.prepare_fulfillment` | Lignes confirmées, quantités dans la limite du reste à remettre |
| `PLANNED` | `READY` | `sales.prepare_fulfillment` | Effet : notification « commande prête » |
| `READY` | `HANDED_OVER` | `sales.hand_over` | Véhicule : commande soldée ou dérogation. Effet : consommation des allocations, sorties de stock, coût figé sur les lignes. |
| `PLANNED`, `READY` | `CANCELLED` | `sales.prepare_fulfillment` | — |

### 7.6 Allocation

| De | Vers | Déclencheur |
|---|---|---|
| — | `ACTIVE` | Soumission ou confirmation de commande |
| `ACTIVE` | `CONSUMED` | Remise au client |
| `ACTIVE` | `RELEASED` | Annulation, rejet, modification de ligne |
| `ACTIVE` | `EXPIRED` | Échéance dépassée (tâche ou nouvelle allocation sur le même article) |

### 7.7 Facture, facture d'acompte, avoir

| De | Vers | Permission | Garde ou effet |
|---|---|---|---|
| — | `DRAFT` | `billing.prepare_invoice` | — |
| `DRAFT` | `ISSUED` | `billing.issue_invoice` | D-11 et D-12 tranchées. Effet : numéro, gel, PDF, empreinte. |
| `DRAFT` | `DISCARDED` | `billing.prepare_invoice` | — |

Une facture émise n'a pas d'autre transition. Son état de paiement est calculé (§9.4).

### 7.8 Retour client

| De | Vers | Permission | Garde ou effet |
|---|---|---|---|
| — | `REQUESTED` | Client (rétractation) ou `sales.manage_returns` | Rétractation : demande avant l'échéance |
| `REQUESTED` | `RECEIVED` | `sales.manage_returns` | Effet : mouvements de retour selon la disposition |
| `RECEIVED` | `CLOSED` | `sales.manage_returns` | Avoir émis et remboursement enregistré, si applicables |
| `REQUESTED` | `REFUSED` | `sales.manage_returns` | Motif obligatoire |

### 7.9 Commande fournisseur

| De | Vers | Permission | Garde |
|---|---|---|---|
| `DRAFT` | `SENT` | `procurement.send_po` | Au moins une ligne. Effet : numéro, PDF. |
| `SENT` | `PARTIALLY_RECEIVED` | Système | Une réception validée, reste à recevoir |
| `SENT`, `PARTIALLY_RECEIVED` | `RECEIVED` | Système | Tout reçu |
| `PARTIALLY_RECEIVED` | `CLOSED` | `procurement.close_po` | Motif d'abandon du reliquat |
| `RECEIVED` | `CLOSED` | Système ou `procurement.close_po` | — |
| `DRAFT`, `SENT` | `CANCELLED` | `procurement.send_po` | Aucune réception |

### 7.10 Réception

`DRAFT` → `POSTED` (`procurement.post_receipt`). Garde : quantités positives, frais d'approche répartis. Effets : mouvements d'entrée, PMP recalculé, inscriptions au registre pour les biens d'occasion. Une réception validée est figée.

### 7.11 Demande

| De | Vers | Garde ou effet |
|---|---|---|
| `NEW` | `ASSIGNED` | Attribution à un commercial |
| `ASSIGNED` | `IN_PROGRESS` | Première interaction |
| `NEW`, `ASSIGNED`, `IN_PROGRESS` | `CLOSED` | Issue obligatoire : convertie (prospect, devis, commande), répondue, sans suite, indésirable |

### 7.12 Prospect

`OPEN` → `WON` (commande confirmée, automatique) ou `LOST` (motif obligatoire). `LOST` → `OPEN` (réouverture, `crm.manage_leads`).

---

## 8. Règles métier

### 8.1 Prix et remises

- **BR-01** Le prix effectif est le prix catalogue diminué de la meilleure promotion active. Pas de cumul.
- **BR-02** Le prix d'une ligne de devis ou de commande est figé à sa création, avec son origine.
- **BR-03** Une modification du catalogue ne modifie jamais un devis envoyé, une commande ou une facture.
- **BR-04** La remise d'une ligne est un pourcentage ou un montant. Elle ne peut pas rendre la ligne négative.
- **BR-05** Au-delà du plafond de remise (paramètre global, ou plafond propre au collaborateur), la permission `sales.discount_above_limit` est requise.
- **BR-06** Un prix net inférieur au coût de revient exige `sales.sell_below_cost`. La dérogation est auditée.

### 8.2 Véhicules

- **BR-10** Une unité par véhicule. Une ligne de véhicule a une quantité de 1.
- **BR-11** Pas de double réservation : garanti par `allocated <= on_hand <= 1`.
- **BR-12** Un véhicule vendu ne peut plus être alloué : son stock est à 0.
- **BR-13** Un véhicule en préparation ou retiré n'est ni publiable ni vendable.
- **BR-14** La remise d'un véhicule exige une commande soldée, sauf dérogation `DIRECTION` motivée.

### 8.3 Stock

- **BR-20** Aucune variation de stock hors mouvement.
- **BR-21** Une ligne ne peut pas dépasser la quantité disponible (D-03).
- **BR-22** Un mouvement n'est jamais modifié ni supprimé. Une erreur est corrigée par un mouvement `CORRECTION` lié.
- **BR-23** Seules les quantités réellement reçues entrent en stock.
- **BR-24** Une pièce d'occasion unique est suivie en mode sériel.

### 8.4 Commandes

- **BR-30** Une commande a un client, au moins une ligne et des prix figés.
- **BR-31** Une commande validée n'est jamais supprimée. Elle peut être annulée selon le §7.4.
- **BR-32** L'annulation d'une commande ayant des règlements ou des factures exige le remboursement et les avoirs correspondants.
- **BR-33** Une commande en ligne enregistre la version des CGV acceptées.

### 8.5 Règlements

- **BR-40** Plusieurs règlements par commande, partiels autorisés.
- **BR-41** Plafond des espèces : le cumul des règlements en espèces d'une commande ne dépasse pas le plafond lié à la résidence fiscale déclarée du client. Valeurs par défaut, paramétrables : 1 000 € pour un résident fiscal français, 10 000 € pour un non-résident (15 000 € si SB Transak est soumise aux obligations de lutte contre le blanchiment). Un justificatif d'identité est exigé au-delà de 1 000 €.
- **BR-42** Un remboursement ne dépasse pas le montant encaissé non remboursé du règlement.
- **BR-43** Le paiement en ligne n'est possible qu'après intégration d'un prestataire validé (D-04). Sa confirmation est vérifiée côté serveur (webhook signé).

### 8.6 Factures

- **BR-50** Numérotation continue, sans trou, par type de document et par exercice.
- **BR-51** Une facture émise est immuable. Une rectification passe par un avoir.
- **BR-52** La somme des avoirs d'une facture ne dépasse pas son total.
- **BR-53** La facture finale déduit les factures d'acompte de la commande.
- **BR-54** Les taxes et mentions légales viennent du moteur de taxes, paramétré selon D-11.

### 8.7 Registre et conformité

- **BR-60** Toute entrée d'un bien d'occasion est inscrite au registre dans la même transaction.
- **BR-61** Une inscription au registre est immuable.
- **BR-62** La garantie légale de conformité (2 ans, défaut présumé antérieur pendant 12 mois sur un bien d'occasion) est rappelée sur les fiches, les CGV et les factures aux particuliers. Les champs de garantie de la fiche ne décrivent que la garantie commerciale.

---

## 9. Calculs

### 9.1 Ligne de devis, de commande ou de facture

```text
brut          = quantité × prix_unitaire
remise        = brut × taux            (si pourcentage)
              = montant                (si montant)
net_ligne     = arrondi(brut − remise, 0,01)
taxe_ligne    = arrondi(net_ligne × taux_taxe, 0,01)
total_ligne   = net_ligne + taxe_ligne
```

Arrondi au centime, demi supérieur (`ROUND_HALF_UP`). Les totaux d'un document sont des sommes de lignes arrondies.

### 9.2 Coûts

```text
PMP_après = (stock_avant × PMP_avant + quantité_reçue × coût_unitaire_reçu) / (stock_avant + quantité_reçue)
            (si stock_avant = 0 : PMP_après = coût_unitaire_reçu)

coût_unitaire_reçu = prix_unitaire × taux_de_change + frais_d'approche_répartis / quantité

coût_de_revient_véhicule = Σ VehicleCostLine.amount
```

### 9.3 Marge

```text
marge_ligne = net_ligne − quantité × coût_unitaire_figé_à_la_remise
taux_de_marge = marge / net
```

La marge prévisionnelle d'un véhicule non vendu se calcule sur le prix catalogue et le coût de revient courant.

### 9.4 Statuts calculés d'une commande

| Statut | Calcul |
|---|---|
| Paiement | `UNPAID` si encaissé net = 0 ; `PARTIAL` si 0 < encaissé net < total ; `PAID` si égal ; `OVERPAID` si supérieur (alerte). Encaissé net = règlements − remboursements. |
| Exécution | `NOT_FULFILLED`, `PARTIAL` ou `FULFILLED`, selon les quantités remises par rapport aux quantités commandées |
| Facturation | `NOT_INVOICED`, `PARTIAL` ou `INVOICED`, selon les quantités facturées (avoirs déduits) |

Ces statuts sont calculés par des annotations SQL dans les sélecteurs. Ils ne sont pas stockés.

### 9.5 Disponibilité

```text
disponible = on_hand − allocated
```

Affichage public des pièces en vrac : « En stock » au-dessus du seuil d'affichage, « Plus que N » en dessous, « Sur demande » à 0 (sans commande possible, D-03).

### 9.6 Indicateurs

| Indicateur | Définition |
|---|---|
| CA commandé | Σ net HT des commandes passées à `CONFIRMED` dans la période (date de confirmation), moins celles annulées après confirmation (date d'annulation) |
| CA facturé | Σ net HT des factures `INVOICE` émises dans la période − Σ net HT des avoirs émis dans la période. Les factures d'acompte sont exclues. |
| CA encaissé | Σ règlements reçus dans la période − Σ remboursements de la période |
| Marge brute | CA facturé − coût des lignes facturées (coût figé à la remise) |
| Nombre de ventes | Commandes passées à `COMPLETED` dans la période, par type (véhicule, pièces, mixte) |
| Véhicules disponibles, réservés | Comptage au jour, selon le §7.2 |
| Pièces disponibles | Articles publiés avec disponible > 0 |
| Pièces en rupture | Articles en vrac publiés avec disponible = 0 |
| Pièces sous le seuil | Articles avec disponible ≤ seuil minimal |
| Valeur du stock | Σ `on_hand` × PMP (vrac) + Σ coût de revient des véhicules en stock |
| Devis en attente | Devis `SENT` non échus |
| Taux de transformation des devis | Devis acceptés / devis envoyés, par cohorte de date d'envoi |
| Commandes en cours | Commandes `SUBMITTED` ou `CONFIRMED` |
| Taux de conversion des demandes | Demandes clôturées « convertie » ayant abouti à une commande / demandes reçues, par cohorte |
| Délai de première réponse | Médiane entre la réception d'une demande et la première interaction |
| Paiements en attente | Σ reste à payer des commandes `CONFIRMED` et `COMPLETED` |
| Durée de vente d'un véhicule | Médiane entre `ready_at` et la remise |
| Pièces populaires | Quantités vendues sur 90 jours glissants |

---

## 10. Routes

### 10.1 Site public

| Route | Page |
|---|---|
| `/` | Accueil |
| `/vehicules/` | Catalogue des véhicules (filtres en paramètres GET) |
| `/vehicules/<slug>/` | Fiche véhicule |
| `/pieces/` | Catalogue des pièces, `?vehicule=<configuration>` pour le sélecteur |
| `/pieces/<slug>/` | Fiche pièce |
| `/promotions/` | Produits en promotion |
| `/recherche/` | Recherche globale |
| `/demande/` | Formulaire de demande (`?produit=<sku>&type=<kind>`) |
| `/panier/` | Panier |
| `/commande/` | Validation de commande (connexion requise) |
| `/connexion/`, `/inscription/`, `/mot-de-passe-oublie/` | Authentification |
| `/a-propos/`, `/contact/`, `/faq/` | Pages éditoriales |
| `/mentions-legales/`, `/confidentialite/`, `/cgv/`, `/cookies/` | Pages légales versionnées |
| `/sitemap.xml`, `/robots.txt` | Référencement |

### 10.2 Espace client

`/compte/`, `/compte/profil/`, `/compte/adresses/`, `/compte/securite/`, `/compte/favoris/`, `/compte/demandes/`, `/compte/devis/`, `/compte/devis/<numero>/`, `/compte/commandes/`, `/compte/commandes/<numero>/`, `/compte/commandes/<numero>/retractation/`, `/compte/factures/`, `/compte/notifications/`, `/compte/donnees/`.

Les URL de l'espace client utilisent le numéro métier du document, pas l'identifiant technique.

### 10.3 Gestion

| Préfixe | Contenu |
|---|---|
| `/gestion/` | Tableau de bord |
| `/gestion/vehicules/`, `/gestion/pieces/`, `/gestion/catalogue/` | Fiches, médias, publication, catégories, marques, promotions |
| `/gestion/referentiel/` | Constructeurs, modèles, configurations, équipements |
| `/gestion/compatibilites/` | Compatibilités et vérification |
| `/gestion/stock/` | Disponibilités, mouvements, allocations, inventaires, alertes |
| `/gestion/achats/` | Fournisseurs, offres, commandes, réceptions, achats directs, retours |
| `/gestion/registre/` | Registre et exports |
| `/gestion/tiers/` | Clients, tiers, doublons |
| `/gestion/demandes/`, `/gestion/prospects/`, `/gestion/relances/` | CRM |
| `/gestion/devis/`, `/gestion/commandes/`, `/gestion/executions/`, `/gestion/retours/` | Ventes |
| `/gestion/factures/`, `/gestion/reglements/`, `/gestion/exports-comptables/` | Facturation |
| `/gestion/contenus/` | Pages légales, FAQ, bannières, vitrines |
| `/gestion/indicateurs/` | Reporting |
| `/gestion/utilisateurs/`, `/gestion/audit/`, `/gestion/parametres/` | Administration |

### 10.4 Conventions HTTP et HTMX

- Une même URL rend la page complète ou le fragment demandé (`HX-Request`).
- Écriture : POST uniquement, avec jeton CSRF. Aucune écriture en GET.
- Codes de réponse et rendu des erreurs : `ARCHITECTURE.md` §5.17.
- Détail des conventions : `API_AND_ROUTES.md`.

---

## 11. Permissions

Légende : ✔ autorisé · L lecture · — refusé. Colonnes : SA `SUPER_ADMIN`, DIR `DIRECTION`, RC `RESPONSABLE_COMMERCIAL`, COM `COMMERCIAL`, STK `GESTIONNAIRE_STOCK`, CAT `GESTIONNAIRE_CATALOGUE`, CPT `COMPTABILITE`, PRE `PREPARATEUR`.

| Capacité | SA | DIR | RC | COM | STK | CAT | CPT | PRE |
|---|---|---|---|---|---|---|---|---|
| Fiches produits (hors prix) | ✔ | ✔ | ✔ | L | L | ✔ | L | L |
| Publier, dépublier | ✔ | ✔ | ✔ | — | — | ✔ | — | — |
| Prix de vente, promotions | ✔ | ✔ | ✔ | L | L | L | L | — |
| Voir coûts et prix d'achat | ✔ | ✔ | ✔ | — | ✔ | — | ✔ | — |
| Saisir coûts, frais d'approche | ✔ | ✔ | — | — | ✔ | — | ✔ | — |
| Cycle de préparation des véhicules | ✔ | ✔ | ✔ | L | ✔ | L | L | ✔ |
| Compatibilités, vérification | ✔ | ✔ | L | L | L | ✔ | — | L |
| Ajustements et inventaires | ✔ | ✔ | — | — | ✔ | — | L | — |
| Commandes fournisseurs | ✔ | ✔ | L | — | ✔ | — | L | — |
| Réceptions | ✔ | ✔ | — | — | ✔ | — | L | ✔ |
| Achats directs, registre (saisie) | ✔ | ✔ | ✔ | ✔ | ✔ | — | — | — |
| Registre (consultation, export) | ✔ | ✔ | — | — | ✔ | — | ✔ | — |
| Demandes et prospects | ✔ | ✔ | ✔ | ✔ (siens et non attribués) | — | — | — | — |
| Devis | ✔ | ✔ | ✔ | ✔ | — | — | L | — |
| Remise au-delà du plafond | ✔ | ✔ | ✔ | — | — | — | — | — |
| Vente sous le coût | ✔ | ✔ | — | — | — | — | — | — |
| Commandes : créer, confirmer | ✔ | ✔ | ✔ | ✔ | — | — | L | L |
| Annuler une commande confirmée | ✔ | ✔ | ✔ | — | — | — | — | — |
| Préparer, remettre au client | ✔ | ✔ | ✔ | ✔ | ✔ | — | — | ✔ |
| Dérogation de remise d'un véhicule non soldé | — | ✔ | — | — | — | — | — | — |
| Factures : préparer | ✔ | ✔ | ✔ | ✔ | — | — | ✔ | — |
| Factures, avoirs : émettre | ✔ | ✔ | — | — | — | — | ✔ | — |
| Encaisser un règlement | ✔ | ✔ | ✔ | ✔ | — | — | ✔ | — |
| Contre-passation, remboursement | ✔ | ✔ | — | — | — | — | ✔ | — |
| Exports comptables | ✔ | ✔ | — | — | — | — | ✔ | — |
| Indicateurs financiers | ✔ | ✔ | ✔ (commerciaux) | — | — | — | ✔ | — |
| Contenus et pages légales | ✔ | ✔ | — | — | — | ✔ | — | — |
| Paramètres métier, verrous de décision | ✔ | ✔ | — | — | — | — | — | — |
| Utilisateurs et rôles | ✔ | L | — | — | — | — | — | — |
| Journal d'audit | ✔ | ✔ | — | — | — | — | L | — |
| Admin Django | ✔ | — | — | — | — | — | — | — |

Chaque capacité correspond à une ou plusieurs permissions Django déclarées dans le module concerné. La correspondance complète est tenue dans `PERMISSIONS.md`.

---

## 12. Notifications

| Événement | Destinataire | Canal |
|---|---|---|
| `identity.user_registered` | Client | E-mail de vérification |
| `crm.inquiry_received` | Client (accusé de réception), commercial attribué ou responsable | E-mail, notification interne |
| Demande non traitée dans le délai | Responsable commercial | Notification interne |
| Relance échue | Commercial | Notification interne |
| `sales.quote_sent` | Client | E-mail avec lien vers l'espace client |
| Devis accepté par le client | Commercial | E-mail, notification interne |
| `sales.order_submitted` | Client (accusé), commerciaux | E-mail, notification interne |
| `sales.order_confirmed` | Client | E-mail |
| Commande rejetée ou annulée | Client | E-mail |
| Exécution prête | Client | E-mail |
| `inventory.allocation_expired` | Commercial de la commande | Notification interne |
| `inventory.stock_low` | Gestionnaires de stock | Récapitulatif quotidien |
| `billing.invoice_issued` | Client | E-mail avec lien de téléchargement |
| `billing.payment_recorded` | Client | E-mail de reçu |
| Baisse de prix ou vente d'un favori | Client ayant consenti | E-mail |
| Échec de sauvegarde, tâche en quarantaine | `SUPER_ADMIN` | E-mail, outil de supervision |

---

## 13. Exigences non fonctionnelles

### 13.1 Performance

| Mesure | Cible |
|---|---|
| Temps serveur p95, pages du catalogue | Moins de 300 ms |
| Temps serveur p95, pages de gestion | Moins de 500 ms |
| Premier chargement du catalogue sur mobile | Moins de 500 Ko transférés |
| Core Web Vitals sur mobile | LCP < 2,5 s, INP < 200 ms, CLS < 0,1 |
| Requêtes SQL par page de liste | Nombre constant, indépendant du nombre de lignes |

### 13.2 Disponibilité et récupération

Disponibilité de 99,5 % par mois. RPO de 15 minutes, RTO de 4 heures. Restauration testée chaque mois (`ARCHITECTURE.md` §8.4).

### 13.3 Sécurité

OWASP ASVS niveau 2. Contrôles détaillés dans `ARCHITECTURE.md` §9. Test d'intrusion avant l'ouverture de la vente en ligne.

### 13.4 Accessibilité et compatibilité

- WCAG 2.1 niveau AA (RGAA 4.1). L'applicabilité de l'*European Accessibility Act* au site de SB Transak, selon sa taille, est à vérifier.
- Navigation complète au clavier. Focus visible. Contrastes conformes à la palette.
- Navigateurs : deux dernières versions majeures de Chrome, Firefox, Safari et Edge. Safari iOS et Chrome Android.
- Interface en français. Prévoir l'extraction des chaînes (`gettext`) pour une traduction ultérieure.

### 13.5 Conservation des données (à valider par un juriste)

| Données | Durée |
|---|---|
| Factures, avoirs, pièces comptables | 10 ans à compter de la clôture de l'exercice |
| Commandes et devis liés à une facture | 10 ans |
| Registre des objets mobiliers numérique | 10 ans |
| Journal d'accès au registre | 1 an |
| Prospect sans commande | 3 ans après le dernier contact |
| Client | Durée de la relation, puis 3 ans pour la prospection |
| Justificatifs d'identité | Durée de l'obligation qui les justifie (registre, espèces) |
| Journaux techniques | 6 mois |
| Audit métier | 10 ans pour les opérations financières, 3 ans pour le reste |

À échéance, les données sont supprimées ou anonymisées par la tâche de purge. Les documents émis ne sont jamais altérés.

---

## 14. Lots et critères d'acceptation

### 14.1 Définition de « terminé »

Une fonctionnalité est terminée quand :

1. ses exigences sont couvertes par des tests qui passent en CI ;
2. ses permissions sont vérifiées côté serveur et testées (accès autorisé et refusé) ;
3. ses migrations sont revues et réversibles en staging ;
4. elle est utilisable au clavier et sur mobile ;
5. la documentation (`SPEC.md`, `BUSINESS_RULES.md`, `PERMISSIONS.md`, `API_AND_ROUTES.md`) est à jour ;
6. elle est déployée en staging et validée par SB Transak.

### 14.2 Lots

| Lot | Contenu | Critères d'acceptation |
|---|---|---|
| 0. Socle | Dépôt, `User`, allauth et double authentification, `core` (audit, outbox, séquences, machines à états, argent, fichiers, verrous), CI, design de base, staging, sauvegardes | Déploiement depuis `main`. Restauration réussie en staging. Accès `/gestion/` refusé sans double authentification. Contrats `import-linter` actifs. |
| 1. Catalogue public | `autodata`, `catalog`, `vehicles`, `parts`, recherche, site public, `crm` (demandes, prospects), `content`, import initial (D-21) | Stock réel saisi. Filtres combinables en base. Sélecteur de véhicule opérationnel. Aucune donnée interne sur les pages publiques (test). Site en production. |
| 2. Stock et achats | `inventory`, `procurement`, `registry`, frais d'approche, inventaire initial | Inventaire initial rapproché. Réception partielle. PMP vérifié sur un cas calculé à la main. Stock négatif impossible, y compris par l'admin. Registre exporté. |
| 3. Vente au comptoir | `parties` complet, devis, commandes, réservations, exécution, `billing` | Commande mixte de bout en bout. Concurrence sur la dernière pièce et sur un véhicule (tests verts). Facture, acompte et avoir validés par l'expert-comptable. Numérotation sans trou sous charge. Plafond des espèces appliqué. |
| 4. Vente en ligne | Espace client, panier, commande en ligne, demandes de réservation, favoris, rétractation | Parcours validé juridiquement (D-01). Tests d'isolation entre clients verts. Test d'intrusion sans faille critique ni haute. |
| 5. Pilotage | `reporting`, tableaux de bord, exports, promotions avancées, optimisation | Indicateurs rapprochés des factures et règlements sur un mois réel. Budgets de performance tenus. |

### 14.3 Tests obligatoires (reprise du plan v1.0 §14, complétée)

- **Catalogue** : création, modification, publication avec gardes, dépublication, archivage, images, filtres, recherche par référence normalisée, compatibilités et leur affichage.
- **Stock** : entrée, sortie, allocation, libération, expiration, retour client, retour fournisseur, réception partielle, stock négatif interdit, concurrence sur la dernière pièce, rapprochement du grand livre.
- **Commercial** : demande, prospect, devis et versions, acceptation, expiration, conversion, commande mixte, annulation, réservation de véhicule, double réservation impossible, vente finalisée.
- **Sécurité** : client A sans accès aux objets du client B, commercial sans accès aux prix d'achat, collaborateur sans permission incapable d'émettre une facture, anonyme sans accès à la gestion, document privé inaccessible sans URL signée, collaborateur sans double authentification refusé.
- **Financier** : règlement partiel, total, multiple, contre-passation, remboursement plafonné, avoir plafonné, acompte déduit, numérotation sans trou sous concurrence, arrondis, taxes, plafond des espèces.
- **Temps** : opérations après 21 h à Cayenne (date métier correcte).

---

## 15. Validation

### 15.1 Questions à trancher en atelier

Les verrous D-01 à D-21 (§4), en priorité :

1. D-01 : nature de la commande en ligne.
2. D-11 et D-12 : fiscalité, mentions de facture, numérotation, caisse (avec l'expert-comptable).
3. D-16 : forme du registre tenu aujourd'hui.
4. D-05 et D-08 : moyens de paiement et acompte véhicule.
5. D-21 : données existantes à reprendre.
6. Budget et date de mise en ligne visée, qui fixent le contenu des lots 1 à 3.

### 15.2 Points juridiques à valider

- Liste exacte des mentions du registre des objets mobiliers et conformité d'un registre numérique.
- Mentions de facture en l'absence de TVA en Guyane (art. 294 du CGI) et assujettissement éventuel à l'*e-reporting*.
- Obligation d'un logiciel de caisse certifié.
- Parcours de rétractation pour les ventes à distance de véhicules et de pièces.
- Plafonds de paiement en espèces et contrôles associés.
- Durées de conservation (§13.5) et désignation d'un médiateur de la consommation.

### 15.3 Sources réglementaires consultées

- [Vente de biens d'occasion par des professionnels — Entreprendre Service Public](https://entreprendre.service-public.gouv.fr/vosdroits/F39552)
- [Facturation électronique : entreprises non concernées — Entreprendre Service Public](https://entreprendre.service-public.gouv.fr/actualites/A15683)
- [Fiscalité de l'octroi de mer en Guyane — Douane](https://www.douane.gouv.fr/fiche/la-fiscalite-de-loctroi-de-mer-en-guyane)
- [Paiement en espèces — Service Public](https://www.service-public.gouv.fr/particuliers/vosdroits/F10999)
- [Droit de rétractation et retrait en magasin — INC](https://www.inc-conso.fr/node/8181)
- [Rétractation sur l'achat à distance d'un véhicule, Cass. civ. 1, 17 septembre 2025 — Que Choisir](https://www.quechoisir.org/actualite-achat-d-une-voiture-en-ligne-le-droit-de-retractation-confirme-par-la-cour-de-cassation-n172508/)
- [Garantie légale de conformité des véhicules d'occasion — L'argus](https://www.largus.fr/pros/actualite-automobile/garantie-legale-un-risque-accru-pour-les-distributeurs-automobiles-10858390.html)

---

## Historique

| Version | Date | Changement |
|---|---|---|
| 1.0 | — | Spécification initiale |
| 1.1 | 3 décembre 2026 | Refonte sur l'architecture cible : tiers unique, grand livre de stock, statuts calculés, registre, documents scellés, verrous de décision, lots livrables |
