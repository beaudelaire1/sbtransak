# Registre des décisions (ADR)

Statuts : **Acceptée** (appliquée dans le code), **Proposée** (cible validée, pas encore exercée),
**À trancher**. Le contexte détaillé de chaque ADR est dans ARCHITECTURE.md.

| ADR | Décision | Statut | Mise en œuvre au lot 0 |
|---|---|---|---|
| ADR-001 | Monolithe modulaire à frontières vérifiées par la CI | Acceptée | 19 modules sous `apps/`. `import-linter` (couches) et `tests/architecture/` (graphe exact, façades `api.py`). |
| ADR-002 | Grand livre de stock unique, suivi sériel ou vrac | Acceptée | `inventory` : mouvements en ajout seul, PMP à 4 décimales, réceptions et retours fournisseurs passent par le grand livre (lot 2). |
| ADR-003 | Statuts dérivés non stockés | Acceptée | Lot 3 : statuts d'exécution, de paiement et de facturation d'une commande calculés, jamais stockés. |
| ADR-004 | Tâches avec `django.tasks` et backend PostgreSQL, sans Redis ni Celery | Acceptée | `django-tasks-db` 0.13.0 retenu après essai. Conteneurs `worker` (`db_worker`) et `scheduler` (`run_scheduler`). |
| ADR-005 | Outbox transactionnelle pour tous les effets différés | Acceptée | `core.events` : écriture dans la transaction du cas d'usage, `SKIP LOCKED`, idempotence `ProcessedEvent`, reprise exponentielle, quarantaine après 8 essais. Premier flux : `crm.inquiry_received.v1` → e-mails. |
| ADR-006 | Documents légaux scellés, numérotation sans trou | Acceptée | Lot 3 : devis figés et factures émises protégés par déclencheurs, PDF et SHA-256, numéros `PRÉFIXE-AAAA-NNNNN` par type et par exercice, testés sous concurrence. |
| ADR-007 | Administration hybride | Acceptée | Admin Django réservée à SUPER_ADMIN avec double authentification, chemin configurable, audit et outbox en lecture seule. |
| ADR-008 | Modèle de tiers unique (*Party*) | Acceptée | `parties.Party` minimal, rattachement par e-mail ou téléphone (CRM-02). |
| ADR-009 | Version de htmx | **Tranchée : htmx 2.0.11** | htmx 4 n'est publié qu'en préversion (`next`) sur npm au 4 décembre 2026. Configuration CSP stricte : `allowEval: false`, styles d'indicateur désactivés. Réévaluer quand htmx 4 sera la version stable. |
| ADR-010 | Django 6.1 au démarrage, passage à 6.2 LTS en 2027 | Acceptée | Django 6.1.4, Python 3.14. Réglage `MAILERS` de Django 6.1 utilisé (les réglages `EMAIL_*` sont dépréciés). |
| ADR-011 | Chiffrement applicatif des pièces d'identité | Acceptée | `core.crypto` : AES-GCM, clés versionnées (`FIELD_ENCRYPTION_KEYS`), contexte authentifié par usage. Premier usage : identité des vendeurs au registre (lot 2). |
| ADR-012 | Hébergement **Netcup** et Coolify (remplace OVH, décision du 5 décembre 2026) | Acceptée | Voir ci-dessous. `docker-compose.coolify.yml`. |

## Décisions complémentaires du lot 0

- **PostgreSQL 16** figé en local (docker compose) et en CI. À aligner sur la version proposée par l'hébergeur au moment du staging.
- **Étiquette d'application `customer_account`** pour le module `account` : l'étiquette `account` est déjà prise par `allauth.account`. Les gabarits du module sont dans `templates/customer_account/`.
- **Routes d'authentification en français** (`/connexion/`, `/inscription/`, `/mot-de-passe-oublie/`), le reste d'allauth sous `/compte/acces/`.
- **Double authentification** : allauth exige une confirmation du mot de passe juste avant d'activer la double authentification (réglage par défaut conservé, plus sûr).
- **CSP** native de Django 6 : `script-src 'self'`, `style-src 'self'`, aucun style ni script en ligne. Les images de démonstration d'Unsplash sont autorisées par `CSP_IMAGE_HOSTS`, à retirer quand les photos du client seront en ligne.
- **Rôles** : groupes Django créés par migration. Chaque module attribue ses propres permissions dans sa migration (`identity.api.sync_role_permissions`).
- **Palette** : ARCHITECTURE §6.5 renvoie à la palette du plan v1.0 §10 (bleu `#0B2DFF`). La charte retenue
  par le client pour l'accueil (carte de visite, PLAN_ACCUEIL) est noir et or (`#07080A`, `#D6A53A`) ;
  c'est elle qui fait foi dans `@theme`. Les couleurs fonctionnelles (succès, erreur) restent séparées.
- **Notifications** : `account` et `backoffice` lisent `notifications.api` (centre de notifications) ; arêtes
  ajoutées au graphe de dépendances des tests d'architecture. `notifications` reste en lecture transverse (§4.2).
- **E-mails à la charte** : gabarit `templates/emails/base.html` (tableaux, styles en ligne, bouton compatible Outlook),
  version texte systématique (NTF-03). Les e-mails d'authentification d'allauth passent par le même gabarit
  (`identity.adapter.AccountAdapter`) et partent après validation de la transaction.
- **Alertes d'exploitation** (ARCHITECTURE §8.5) : le contrôle tourne dans le conteneur `scheduler`, pas dans le
  worker, pour qu'une panne du worker soit au moins journalisée en erreur. Les sondes externes (disponibilité,
  certificat, disque, âge des sauvegardes) sont configurées dans Coolify (DEPLOYMENT.md).
- **Stripe** : reporté au lot 3, avec la facturation et les règlements (choix du client du 5 décembre 2026).
  La page de paiement suivra la charte (Stripe Checkout personnalisé ou Payment Element).
- **E-mails** : un `EmailMessage` par destinataire, idempotent par clé de déduplication, envoyé par une tâche après validation de la transaction, jamais pendant.

## ADR-012 — Hébergement Netcup et Coolify

**Contexte.** ARCHITECTURE.md §8.1 prévoyait OVH. Le 5 décembre 2026, le choix s'est porté sur Netcup,
avec Coolify v4 comme orchestrateur. ARCHITECTURE.md n'est pas modifié : cette ADR le complète.

**Décision.**
- Un serveur Netcup (root server, cœurs dédiés, 4 vCPU, 8 Go au minimum, §8.6) avec Coolify v4 et son proxy Traefik.
- Région : centres Netcup en Union européenne (Nuremberg, Vienne, Amsterdam), pour rester dans le cadre du RGPD
  sans transfert hors UE. Manassas (États-Unis) et Singapour sont écartés pour cette raison.
  Le centre est choisi après une mesure de latence depuis Cayenne (ping et temps de chargement de l'accueil).
- Application : ressource Coolify « Docker Compose » depuis le dépôt Git, fichier `docker-compose.coolify.yml`.
  Services `migrate` (unique, avant bascule), `web` (Gunicorn, contrôle de santé `/readyz`), `worker`
  (`db_worker`) et `scheduler` (`run_scheduler`), tous issus de la même image.
- PostgreSQL 16 : ressource base de données Coolify séparée, non exposée sur Internet.
- Sauvegardes : sauvegarde planifiée de Coolify (pg_dump quotidien) vers un stockage objet S3 situé dans un
  **autre centre** que le serveur (§8.4). L'archivage WAL continu reste à mettre en place (voir DEPLOYMENT.md).
- Staging et production : deux environnements Coolify sur le même serveur au départ, bases séparées.

**Conséquences.** Aucun port applicatif n'est publié : Traefik route le domaine vers `web:8000`.
Les secrets vivent dans les variables d'environnement Coolify ; le fichier compose les déclare obligatoires
(`${VAR:?}`), ce qui bloque un déploiement incomplet.

## Décisions du lot 2

- **Registre et achats sans dépendance directe.** `procurement` et `registry` sont dans la même couche : la
  réception appelle un point d'extension (`procurement.services.hooks`) que la couche de composition
  (`backoffice.composition`) branche au démarrage. L'inscription a lieu dans la transaction de la réception ;
  sans branchement, la réception échoue (jamais d'entrée de stock sans contrôle du registre).
- **Bien d'occasion = état `USED` ou `REFURBISHED`, ou véhicule.** Le neuf n'est pas inscrit.
- **Coût d'achat d'un véhicule** reporté automatiquement sur sa fiche de coûts à la réception (achat et frais
  d'approche), pour une marge fiable.
- **Consultation du registre** : motif obligatoire pour la liste, l'identité et l'export ; journal purgé après
  366 jours.

## Décisions du lot 3

- **Facturation branchée sur les ventes par inversion de dépendance.** `sales` (couche inférieure) consulte
  l'encaissé, les quantités facturées et les préalables d'annulation via `sales.services.hooks` ; `billing`
  s'enregistre dans `BillingConfig.ready()`. Sans branchement, la remise d'un véhicule échoue.
- **Facture sur les quantités remises.** Une facture partielle prend la part proportionnelle de chaque ligne ;
  la dernière part prend le reste exact, pour que la somme des factures égale la commande au centime.
- **Affectation des règlements** aux factures et acomptes émis, du plus ancien au plus récent, sous verrou
  consultatif par commande ; une contre-passation annule les affectations en miroir.
- **Plafond des espèces** cumulé par commande, net des contre-passations ; justificatif d'identité exigé
  au-delà du plafond résident (1 000 € par défaut), y compris pour un non-résident.
- **Retour reçu → avoir en brouillon** (abonnement à `sales.return_received.v1`) ; l'émission reste humaine.
- **Paiement en ligne** : Stripe Checkout par l'API HTTP (sans SDK), lien de paiement signé de 14 jours ;
  seul le webhook signé crée le règlement (`stripe:<session>`), l'événement brut est conservé.

## Décisions du lot 4

- **Rattachement du compte web** (`parties.CustomerAccount`, SPEC §6.3 `Customer.user`) : au premier accès
  d'un compte à l'e-mail vérifié, rattachement au client de même e-mail s'il n'a pas déjà de compte, sinon
  création d'un client ; la gestion fusionne les doublons (PTY-05).
- **Aucun identifiant client dans les cas d'usage du client** : le client est toujours déduit de l'utilisateur
  connecté ; les documents sont cherchés par numéro et client, sinon 404 (ACC-06).
- **Commande en ligne** : créée et soumise dans la même transaction (transition `submit`, sans écran de
  gestion) ; prix publié sans remise ni dérogation ; une allocation à échéance devient ferme à la
  confirmation, et une allocation échue est réallouée si le stock le permet, sinon la confirmation échoue.
- **Véhicules** : jamais au panier tant que D-01 n'est pas tranchée ; la fiche propose la demande de
  réservation (CRM), visible dans l'espace client.
- **Rétractation** : ouverte pour les commandes en ligne si D-01 est tranchée avec `distance_selling: true` ;
  14 jours à compter du lendemain de la dernière remise ; la demande crée un retour « rétractation ».
- **Panier invité** : jeton aléatoire en session (survit au changement de clé de session à la connexion),
  fusionné à la première page vue après connexion ; aucun récepteur de signal hors `core` (R5).
- **Fermeture de compte** : connexion désactivée et favoris effacés immédiatement ; tiers, documents de vente
  et factures conservés pour leur durée légale, effacement du reste par la direction (SPEC §13.5).

## Décisions du lot 5

- **Indicateurs calculés à la demande** (RPT-01) : aucune table de cumuls ; chaque indicateur est lu par les
  façades `sales`, `billing`, `crm`, `inventory`, `vehicles`, `catalog` en requêtes agrégées (nombre de
  requêtes constant, testé). Jours et périodes en heure de Cayenne, bornes [début, fin[.
- **Période précédente** (RPT-02) : jour → veille ; semaine, mois, année → même nombre de jours écoulés de la
  période précédente (le 31 mars se compare au 28 ou 29 février) ; période personnalisée → période de même
  durée qui la précède. Trois ans au plus par requête.
- **Indicateurs « au jour »** (stock, devis en attente, commandes en cours, paiements en attente) : valeur
  courante pour une période qui inclut aujourd'hui, sinon valeur de l'instantané du dernier jour ; la
  comparaison lit l'instantané du dernier jour de la période précédente.
- **Instantané quotidien** (RPT-04) : tâche `daily_snapshot` à 00:20 (Cayenne) pour la veille, idempotente ;
  un rattrapage d'un jour ancien ne fige que les indicateurs de période.
- **Conversion des demandes** : demandes reçues hors indésirables, converties en prospect gagné. **Pièces
  populaires** : quantités remises sur 90 jours glissants, retours reçus déduits. **Durée de vente** : médiane
  de `ready_at` à la remise.
- **RC voit les indicateurs financiers** (SPEC §11 « ✔ (commerciaux) ») : il voit déjà coûts et marges
  (`catalog.view_costs`) ; à restreindre si la direction le souhaite, par la seule table des rôles.
- **« Promotions avancées »** (§14.2) : le SPEC ne définit aucune exigence au-delà de CAT-07 (déjà livré) ;
  rien n'est ajouté sans spécification.

## Imports et exports Excel (2026-12-05)

- **Format** : `.xlsx` lu et écrit par `openpyxl` 3.1.5 (avec `defusedxml`, qui protège la lecture XML).
  Le CSV reste accepté à l'import et proposé pour le logiciel comptable. Socle : `apps/core/spreadsheets.py`.
- **Limites de lecture** : 5 Mo, 60 Mo décompressés (bombe zip), 5 000 lignes, première feuille seule,
  colonne inconnue refusée (une faute dans un en-tête ne fait jamais perdre une donnée en silence).
- **Écriture** : un texte commençant par `= + - @` est écrit comme texte, jamais comme formule (injection
  de formules) ; dates en heure de Cayenne ; avoirs en négatif dans l'export des factures.
- **Prix en masse** : chaque ligne passe par `catalog.change_price` (audit + `PriceChanged`, donc alertes de
  baisse de prix). **Inventaire** : la feuille réimportée remplit le comptage, tout ou rien ; aucun stock
  n'est ajusté avant la validation de l'inventaire.
- **Exports de listes** : mêmes filtres que l'écran, 20 000 lignes au plus.

## Correctifs de l'audit de sécurité (2026-12-06)

- **Adresse IP du client** : une seule règle pour allauth et l'application, `TRUSTED_PROXY_COUNT` (1 en
  production). La première valeur de `X-Forwarded-For`, choisie par le client, n'est jamais retenue.
- **Accusé de réception des formulaires publics** : texte fixe, sans le nom, l'objet ni le message saisis
  (l'adresse n'est pas vérifiée) ; 3 accusés au plus par adresse et par 24 heures.
- **Webhook Stripe** : un événement n'est « duplicate » qu'une fois traité ; une session ouverte est fermée
  avant d'en créer une autre pour la même commande ; un paiement encaissé est toujours enregistré, le
  trop-perçu est signalé (sonde `apps.billing.operations.payment_issues`, réglage `OPS_PROBES`), un montant
  ou une devise inattendus ne sont pas enregistrés et sont signalés.
- **CSV** : textes libres préfixés d'une apostrophe s'ils commencent par `= + - @`, tabulation ou retour
  chariot ; montants et dates intacts.
- **Collaborateurs** : 2FA à activer dans les 72 h (`StaffProfile.mfa_enrollment_until`), réinvitation
  sinon ; session de gestion plafonnée à 8 h depuis son ouverture, activité ou non ; inactivité de 30 min
  contrôlée aussi sur les pages de compte ; `ACCOUNT_EMAIL_NOTIFICATIONS` activé.
- **Chiffrement** : contexte AES-GCM lié à l'identifiant de la fiche (registre, justificatifs d'identité).
  Les fiches du registre antérieures au 7 décembre 2026 (développement) gardent l'ancien contexte : le
  registre est en ajout seul et n'est pas réécrit.
- **PDF** : WeasyPrint 70.0 ; seuls `static/` et `data:` sont chargés.
- **Verrouillage par compte** (5 échecs en 5 minutes) : conservé volontairement. Il protège contre la force
  brute ; le revers (un tiers peut bloquer un compte 5 minutes) est accepté, la réinitialisation par e-mail
  restant possible.

## Paiement par carte intégré à la page (2026-12-11)

- Demande du client : aucune rupture de charte au paiement. Stripe Checkout passe en mode intégré
  (`ui_mode=elements`, API `2026-11-18.endive`) : le formulaire de carte (Payment Element) s'affiche dans
  notre page `/paiement/<jeton>/`, habillé en noir et or (Appearance API, `static/js/payment.js`).
- La carte reste saisie dans des cadres servis par Stripe (PCI SAQ A) ; 3-D Secure et Link sont gérés par Stripe.js.
- La politique CSP n'est élargie aux hôtes Stripe que sur la page de paiement (`PAYMENT_CSP`, `csp_override`).
- Le règlement n'est toujours créé que par le webhook signé ; `return_url` mène à la page « merci ».
- Polices : le formulaire utilise Inter si elle est installée, sinon la police système (pas de Google Fonts, RGPD).

## Parcours de commande et suivi client (2026-12-11)

- Demande du client : des intitulés compréhensibles en gestion, et un espace client qui suit la commande.
- Frise en 5 étapes, commune au client et à la gestion (`apps/sales/domain/progress.py`) : commande reçue,
  confirmée, prête à retirer ou à livrer, retirée ou livrée, terminée. Les dates viennent de l'historique
  des statuts.
- Page commande en gestion : un encadré « Prochaine étape » propose une seule action, dans l'ordre du
  parcours ; les autres actions restent accessibles en dessous.
- Libellés : la commande « Soumise » devient « À confirmer » ; l'exécution « Planifiée » devient
  « En préparation » (migration `sales.0004`, choix seulement). Le terme « Exécution » est remplacé à
  l'écran par « Retrait » ou « Livraison » selon le mode, et l'onglet par « Retraits et livraisons ».

## Remise après paiement complet, pour toute commande (2026-12-11)

- Décision du client (directeur) : aucune commande, pièces comprises, n'est remise au client avant son
  paiement complet.
- BR-14, jusqu'ici limitée aux véhicules, s'applique à toute commande : `sales.hand_over` refuse la remise
  tant qu'il reste un montant à payer (code `order_unpaid`).
- Dérogation : possible avec un motif écrit et la permission `sales.override_vehicle_handover` (direction ;
  le nom de code est conservé, sans migration de permission). Elle est auditée avec le reste dû.
- Ordre du parcours de gestion : confirmer, préparer, prévenir le client, encaisser, remettre, facturer.
  Une commande prête et non soldée affiche « Encaisser avant la remise » dans « Prochaine étape ».
- Le règlement est enregistré avant toute facture ; il est affecté aux factures à leur émission (BIL-07).
  BIL-05 (facture d'acompte pour un acompte encaissé) n'est ni imposé ni signalé par le code : point à
  valider avec l'expert-comptable pour un paiement encaissé avant la facture finale.

## Facturation sans verrou D-11 / D-12 (2026-12-11)

- Décision du client (directeur) : il fixe lui-même la TVA et la numérotation des factures, sans
  validation préalable par un expert-comptable. Le logiciel ne bloque plus la facturation en attendant
  D-11 et D-12.
- TVA (D-11) : taux réglables dans /gestion/ › Paramètres › TVA, par catégorie fiscale de l'article :
  taux normal et taux réduit de 0 à 100 % (deux décimales au plus), exonéré toujours à 0. Défauts : 0 / 0 / 0.
  Les taux sont enregistrés dans `DecisionGate(D-11).parameters` (`{"rates": {...}}`), validés côté serveur
  par `apps.core.domain.tax_rates` (clé inconnue refusée), audités (`decision_gate.tax_rates`) et protégés
  par la version. Le moteur de taxes les lit que le verrou soit tranché ou non. Trancher D-11 sans
  paramètres conserve les taux saisis.
- Un changement de taux ne vaut que pour les prochains chiffrages : le taux reste figé sur les lignes de
  devis et de commande déjà chiffrées et sur les factures émises.
- La mention d'exonération (« TVA non applicable, art. 294 du CGI. » par défaut) reste éditable dans les
  paramètres et s'imprime quand la TVA d'un document vaut 0.
- Numérotation (D-12) : FAC pour les factures, AV pour les avoirs, préfixe d'acompte distinct (FACAC), soit
  FAC-2026-00001, AV-2026-00001, FACAC-2026-00001. Une série continue par type et par année, sans trou.
- L'émission n'exige plus que les données obligatoires de la facture : préfixes (facture, acompte, avoir),
  raison sociale, SIRET et adresse du vendeur. Le message indique quoi remplir et où
  (« Renseignez le SIRET dans Paramètres › Entreprise. »).
- Écran Paramètres : D-11 et D-12 s'affichent « Réglée par la direction », avec le renvoi vers le réglage ;
  elles ne comptent plus parmi les décisions en attente du tableau de bord. SPEC.md n'est pas modifié.

## Factures : mise en forme et Factur-X repris du studio (2026-12-12)

- Demande du client : reprendre et adapter les modules `factures` (mise en forme) et `einvoicing`
  (facture électronique) du projet Trait d'Union Studio. Le projet du studio n'est pas modifié.
- Mise en forme : `billing/pdf/invoice.html` suit la structure du gabarit du studio (en-tête, bandeau
  dates et montant, blocs vendeur et client, statut, tableau des lignes, ventilation de TVA, totaux et
  montant en toutes lettres, conditions de paiement, mentions, pied de page). Couleurs et polices SB Transak
  (noir #07080A, or #D6A53A, Space Grotesk et Inter servies depuis `static/`), logo texte « SB TRANSAK
  GUYANE » faute de fichier logo. Pied de page répété sur chaque page avec la pagination ; l'en-tête du
  tableau se répète. Même gabarit pour facture, facture d'acompte et avoir. Aucun nom, logo ni couleur du
  studio. Le gabarit commun `pdf/base.html` (devis, bon de commande, livre de police) n'est pas touché.
- Nouveau module `apps.einvoicing` (couche juste au-dessus de `core`, dont il dépend seul). Complément à
  ARCHITECTURE §4.2, qui n'est pas modifié : `billing` dépend de `einvoicing` ; contrats import-linter
  ajoutés (couche, « einvoicing ne dépend que de core », « façade api.py seulement ») et
  `tests/architecture` mis à jour. `billing` construit un document figé (`EInvoice`) à partir des
  instantanés de la facture ; `einvoicing` ne lit jamais les modèles de facturation.
- Émission : le PDF est rendu en PDF/A-3b, le XML CII y est joint (`factur-x.xml`, relation Alternative,
  métadonnées XMP Factur-X), puis l'empreinte SHA-256 est calculée sur ce fichier final et scellée. Toute
  erreur de génération annule l'émission : aucun numéro consommé, aucune facture à moitié émise. Un
  document incohérent (totaux du XML différents de ceux imprimés, catégorie hors champ mêlée à un taux)
  est refusé avec un message clair.
- TVA du XML déduite des Paramètres, sans nouveau blocage : taux > 0 → catégorie S ; taux 0 avec la
  mention « art. 294 » → catégorie O, motif VATEX-EU-O et la mention en clair (Guyane) ; « art. 293 B » →
  E, VATEX-EU-79-C ; autre mention → E avec la mention. Corrections par rapport au studio : motif en clair
  et code VATEX dans leurs champs respectifs, ni taux ni N° de TVA en catégorie O, référence à la facture
  d'origine sur l'avoir, remise de ligne en remise de ligne.
- Journal de cycle de vie en ajout seul, chaîné par SHA-256 (refus du modèle et déclencheur PostgreSQL) ;
  premier événement « Émise » à l'émission.
- Plateformes agréées (B2Brouter, IOPOLE) reprises, désactivées par défaut (`EINVOICING_PDP_PROVIDER`
  vide) : aucun appel réseau sans configuration. Configurées, elles reçoivent les factures B2B (client avec
  SIRET) après l'émission ; leurs notifications signées arrivent sur `/webhooks/facturation/<plateforme>/`.
- Contrôleur de conformité du studio repris (EN 16931, totaux, identifiants, catégories), complété par
  BR-S-2, BR-O-2 et BR-E-10 / BR-O-10.
- Non repris : synchronisation Stripe du studio, profils clients du studio, générateur UBL.
- Limites connues :
  - conformité PDF/A-3b non garantie sans un passage par veraPDF (non installé) ;
  - pas de générateur UBL (seul le CII est produit ; le contrôleur sait lire l'UBL) ;
  - le XML n'est pas validé contre le XSD ni le Schematron officiels EN 16931 : la conformité est obtenue
    par construction et par le contrôleur interne ;
  - au taux normal, la règle BR-S-2 exige le N° de TVA du vendeur (Paramètres › Entreprise), aujourd'hui
    vide : sans lui, le contrôleur signale la facture non conforme, sans bloquer l'émission ;
  - la TVA par taux est la somme des TVA de ligne arrondies (celle imprimée) ; un écart d'un centime avec
    base × taux reste possible sur de nombreuses lignes ;
  - e-reporting des ventes aux particuliers non traité.

