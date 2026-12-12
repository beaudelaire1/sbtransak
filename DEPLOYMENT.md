# Déploiement

Cible : ARCHITECTURE.md §8, avec l'hébergeur Netcup (ADR-012). Un serveur piloté par Coolify v4, quatre services issus de la même image, décrits dans `docker-compose.coolify.yml`.

| Service | Commande | Rôle |
|---|---|---|
| `migrate` | `migrate` puis `createcachetable` | S'exécute une fois avant le démarrage des autres services |
| `web` | `gunicorn -c config/gunicorn.conf.py config.wsgi:application` (CMD du Dockerfile) | Site, espace client, gestion |
| `worker` | `python manage.py db_worker` | Tâches : outbox, envoi des e-mails |
| `scheduler` | `python manage.py run_scheduler` | Enfile les tâches périodiques (`PERIODIC_TASKS`) |

Tâches périodiques (heure de Cayenne) : envoi de l'outbox toutes les 15 s ; libération des réservations
échues toutes les 5 min ; escalade des demandes sans réponse et rappel des relances toutes les 15 min ;
récapitulatif des pièces sous le seuil chaque jour à 7 h ; rapprochement du grand livre de stock à 2 h 30.

Fichiers : avec `FILE_STORAGE=local`, le volume `media` est partagé par `web`, `worker` et `scheduler`
(le worker produit les variantes d'images). Il doit être inclus dans les sauvegardes Coolify. Avec `s3`,
le volume reste vide et les sauvegardes du stockage objet relèvent du fournisseur (versionnement activé).

Sonde de santé Coolify : `/healthz` (vivant) et `/readyz` (base joignable, migrations appliquées).

## Variables d'environnement (production et staging)

| Variable | Exemple | Obligatoire |
|---|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings.prod` | oui |
| `DJANGO_SECRET_KEY` | 50 caractères aléatoires | oui |
| `DJANGO_ALLOWED_HOSTS` | `sbtransak-guyane.fr,www.sbtransak-guyane.fr` | oui |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://sbtransak-guyane.fr` | oui |
| `DJANGO_ADMIN_URL` | chemin non devinable, terminé par `/` | oui |
| `DATABASE_URL` | `postgres://…` (rôle applicatif sans DDL) | oui |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | prestataire transactionnel | oui |
| `DEFAULT_FROM_EMAIL` | `SB Transak Guyane <no-reply@…>` | oui |
| `CSP_IMAGE_HOSTS` | vide quand les photos sont servies par le stockage objet | non |
| `FILE_STORAGE` | `s3` (recommandé) ou `local` (volume Docker `media`, photos servies par l'application) | non, `local` par défaut |
| `S3_ENDPOINT_URL`, `S3_REGION`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | stockage objet compatible S3 dans l'UE | si `FILE_STORAGE=s3` |
| `S3_PUBLIC_BUCKET`, `S3_PRIVATE_BUCKET` | deux compartiments : photos publiques, documents privés (lecture refusée au public) | si `FILE_STORAGE=s3` |
| `FIELD_ENCRYPTION_KEYS` | `1:<clé base64 de 32 octets>` ; rotation : `2:<nouvelle>,1:<ancienne>` (la première chiffre, toutes déchiffrent) | oui (identités du registre, AES-GCM) |
| `STRIPE_PUBLISHABLE_KEY`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` | clé publiable `pk_live_…` (servie à la page de paiement), clé secrète `sk_live_…` et secret de signature `whsec_…` du point de terminaison | non : paiement en ligne masqué et refusé tant qu'ils manquent ou que D-04 n'est pas tranchée |
| `S3_PUBLIC_DOMAIN` | domaine public des photos (CDN), ajouté automatiquement à la CSP | non |
| `TRUSTED_PROXY_COUNT` | `1` (Traefik seul) ; `2` si un CDN ou relais est placé devant Traefik | non, `1` par défaut en production |
| `ACCEPT_INCOMING_REQUEST_ID` | `true` seulement si le proxy pose lui-même `X-Request-ID` | non, `false` par défaut |

## Mise en production d'une version

1. Construction de l'image (CI), puis déploiement automatique en staging depuis `main`.
2. Avant bascule : `python manage.py migrate --noinput` puis `python manage.py createcachetable`.
3. Tests de fumée : `/readyz`, accueil, envoi d'une demande de contact, réception dans la boîte de l'équipe.
4. Production sur étiquette, après validation manuelle. Retour arrière : image précédente.

Premier collaborateur : `python manage.py create_staff … --role SUPER_ADMIN --ref SA-001`.

## Mise en place sur Netcup (une fois)

1. Commander un root server Netcup dans un centre de l'UE après mesure de latence depuis Cayenne
   (`ping` et chargement de l'accueil depuis une connexion guyanaise vers chaque centre de test).
2. Ubuntu LTS, mises à jour automatiques de sécurité, connexion SSH par clé uniquement, pare-feu
   ouvrant seulement 22, 80 et 443. Installer Coolify v4 (script officiel), puis protéger son interface (2FA).
3. Dans Coolify : créer un projet « SB Transak », deux environnements `staging` et `production`.
4. Dans chaque environnement :
   - ressource **PostgreSQL 16** (non publique), sauvegarde planifiée quotidienne vers un stockage S3
     situé dans un autre centre (Netcup Object Storage d'un autre site, ou autre fournisseur UE),
     rétention 30 jours ;
   - ressource **Application** depuis le dépôt Git, build pack *Docker Compose*,
     fichier `docker-compose.coolify.yml` ; domaine sur le service `web` : `https://<domaine>:8000` ;
   - renseigner les variables du tableau ci-dessus (Coolify refuse le déploiement s'il en manque une) ;
     `DATABASE_URL` = URL interne de la ressource PostgreSQL.
5. Staging : déploiement automatique à chaque push sur `main` (webhook Git de Coolify).
   Production : déploiement manuel d'une étiquette.

## Restauration (test mensuel, §8.4)

1. Dans la ressource PostgreSQL du staging, restaurer la dernière sauvegarde de production.
2. Lancer `python manage.py migrate --check` puis vérifier `/readyz`.
3. Comparer le nombre de lignes des tables principales et le dernier numéro de facture avec la production.
4. Consigner le résultat (date, durée, écarts) dans le journal d'exploitation.

## Reste à faire pour clore le lot 0 (SPEC §14.2)

- Commander le serveur Netcup et installer Coolify (étapes ci-dessus).
- Brancher le déploiement automatique de `main` vers le staging.
- Sauvegardes : en plus du pg_dump quotidien de Coolify, archivage WAL continu et sauvegarde quotidienne chiffrée vers une autre région,
  rétention 30 jours et 12 mois ; restauration mensuelle automatisée vers le staging avec contrôles
  (nombre de lignes par table, dernier numéro de facture, empreinte des derniers PDF).
- Brancher le suivi d'erreurs (Sentry ou GlitchTip) et la sonde externe.

## Lot 2 : chiffrement et PDF

- Générer la clé une fois : `python -c "import base64,os;print('1:'+base64.b64encode(os.urandom(32)).decode())"`,
  la saisir dans Coolify (variable `FIELD_ENCRYPTION_KEYS`, cochée « secret ») et la **conserver hors du serveur**
  (coffre de l'entreprise) : sans elle, les identités du registre sont illisibles, sauvegardes comprises.
- Rotation : ajouter la nouvelle clé en tête (`2:…,1:…`), redéployer ; les nouvelles inscriptions utilisent la
  clé 2, les anciennes restent lisibles avec la clé 1. Ne jamais retirer une clé encore utilisée.
- Les bons de commande et l'export du registre sont produits par WeasyPrint ; l'image Docker installe Pango,
  HarfBuzz et les polices DejaVu nécessaires. Les PDF de commande sont stockés dans le compartiment privé,
  avec leur empreinte SHA-256.

## Lot 3 : facturation et paiement en ligne

- Avant la première facture : renseigner dans /gestion/parametres/ la raison sociale, le SIRET, l'adresse, les
  trois préfixes (factures, acomptes, avoirs, distincts), les mentions validées par l'expert-comptable, puis
  trancher D-11 et D-12. Sans cela, l'émission est refusée côté serveur ; les brouillons restent possibles.
- Moyens de paiement au comptoir : cocher ceux qui sont acceptés (D-05). Aucun n'est actif par défaut.
- Stripe : créer dans le tableau de bord Stripe un point de terminaison `https://<domaine>/webhooks/stripe/`
  abonné à `checkout.session.completed`, `checkout.session.async_payment_succeeded` et
  `checkout.session.expired` ; saisir dans Coolify `STRIPE_PUBLISHABLE_KEY`, `STRIPE_SECRET_KEY` et `STRIPE_WEBHOOK_SECRET` (secrets),
  redéployer, puis trancher D-04. Le règlement n'est créé qu'à réception du webhook signé.
- Devis et factures sont stockés dans le compartiment privé avec leur empreinte SHA-256 ; une facture émise est
  protégée contre toute modification par des déclencheurs en base.


## Lot 4 : vente en ligne

- Publier les CGV dans /gestion/contenus/ : sans version publiée, la validation de commande est refusée.
- Durée de réservation d'une commande en ligne : /gestion/parametres/ (48 h par défaut, D-02).
- Rétractation : ouverte quand D-01 est tranchée avec le paramètre `{"distance_selling": true}`.
- Tâche planifiée ajoutée : `apps.sales.tasks.purge_carts` (04:00, paniers inactifs depuis 30 jours).
- Aucune nouvelle variable d'environnement. Migrations : `parties` 0004, `catalog` 0003, `sales` 0003,
  `core` 0008.

## Lot 5 : pilotage

- Tâche planifiée ajoutée : `apps.reporting.tasks.daily_snapshot` (00:20, instantané de la veille).
- Migrations : `reporting` 0001 et 0002 (permissions attribuées aux rôles).
- Aucune nouvelle variable d'environnement. Le CI pose désormais `SITE_URL` et une clé factice
  `FIELD_ENCRYPTION_KEYS` pour `check --deploy` (variables déjà obligatoires en production).
- Budgets de performance (§13.1) à mesurer en staging : p95 < 500 ms sur les pages de gestion, dont
  `/gestion/indicateurs/`.

## Factures Factur-X et facture électronique (2026-12-12)

- Chaque facture, facture d'acompte et avoir émis est un PDF Factur-X (PDF/A-3 avec `factur-x.xml`, profil
  EN 16931) ; l'empreinte SHA-256 scellée est celle de ce fichier final. Rien à configurer.
- Migrations : `einvoicing` 0001 et 0002 (journal de cycle de vie en ajout seul, déclencheur PostgreSQL).
- Dépôt sur une plateforme agréée : désactivé par défaut. Pour l'activer, saisir dans Coolify
  `EINVOICING_PDP_PROVIDER` (`b2brouter` ou `iopole`), `EINVOICING_PDP_SANDBOX` (`true` tant que la
  plateforme n'a pas validé le compte), puis, en secrets, les accès de la plateforme
  (`EINVOICING_PDP_API_KEY` et `EINVOICING_PDP_ACCOUNT_ID` pour B2Brouter ; `EINVOICING_PDP_OAUTH_CLIENT_ID`
  et `EINVOICING_PDP_OAUTH_CLIENT_SECRET` pour IOPOLE) et `EINVOICING_PDP_WEBHOOK_SECRET`. Optionnels :
  `EINVOICING_PDP_BASE_URL`, `EINVOICING_PDP_API_VERSION`, `EINVOICING_PDP_TOKEN_PATH`,
  `EINVOICING_PDP_API_PREFIX`, `EINVOICING_PDP_TIMEOUT_SECONDS`, `EINVOICING_PDP_RETRY_MAX_ATTEMPTS`.
- Seules les factures à un client identifié par un SIRET sont déposées (B2B), par la tâche
  `apps.einvoicing.tasks.transmit_invoice` programmée après l'émission. Les ventes aux particuliers ne
  sont pas déposées.
- Notifications de la plateforme : déclarer `https://<domaine>/webhooks/facturation/<plateforme>/`
  (ex. `/webhooks/facturation/b2brouter/`), signées HMAC-SHA256 avec le secret ci-dessus. Sans plateforme
  configurée, la route répond 404.

## Dépendances ajoutées

- 2026-12-05 : `openpyxl==3.1.5` et `defusedxml==0.7.1` (imports et exports Excel). L'image les installe via
  `requirements/base.txt` ; en développement local : `pip install -r requirements/base.txt`.
- 2026-12-12 : `pikepdf==10.18.4` (XML joint au PDF/A-3) et `lxml==6.2.1` (XML CII), plus `packaging==26.4`
  tiré par pikepdf. Verrou `requirements/base.lock` régénéré avec empreintes (autres versions inchangées).

## Sécurité : correctifs de l'audit du 6 décembre 2026

- **Adresse du client** : `TRUSTED_PROXY_COUNT` règle à la fois allauth (limites de connexion) et
  l'application (limites des formulaires, journal d'audit). Seule l'entrée de `X-Forwarded-For` ajoutée par
  le proxy de confiance est retenue. Contrôle sur staging : envoyer `X-Forwarded-For: 1.2.3.4` et vérifier
  que le journal d'audit enregistre l'adresse réelle, pas 1.2.3.4. Toute modification de la chaîne de proxys
  (CDN, second Traefik) impose de revoir cette valeur.
- **Invariant réseau** : le service `web` n'est jamais publié (`ports:` interdit dans
  `docker-compose.coolify.yml`) ; seul Traefik le joint. C'est ce qui autorise `forwarded_allow_ips = "*"`.
- **Taille des requêtes** : 20 Mo au plus (`MAX_REQUEST_BYTES`, réponse 413). Poser la même limite dans
  Traefik pour refuser au plus tôt : étiquette du service `web`
  `traefik.http.middlewares.sbt-body.buffering.maxRequestBodyBytes=20971520`, ajoutée à son routeur.
- **Dépendances** : l'image installe `requirements/base.lock` avec `--require-hashes`. Après toute
  modification de `requirements/base.txt`, régénérer le verrou (commande en tête du fichier) et le versionner.
  L'image de base Python est figée par empreinte dans le `Dockerfile` : la mettre à jour volontairement.
- **Journaux d'accès** : les jetons des liens de paiement, des fichiers privés, de réinitialisation de mot de
  passe et de confirmation d'e-mail sont masqués (`config/gunicorn.conf.py`).
- **Paiement en ligne** : un événement Stripe dont le traitement échoue est retraité au renvoi suivant de
  Stripe ; un événement non traité depuis 15 minutes, un montant ou une devise inattendus et un trop-perçu
  (commande payée deux fois) déclenchent l'alerte d'exploitation aux super administrateurs.
- **Collaborateurs** : la double authentification doit être activée dans les 72 heures qui suivent
  l'invitation ; au-delà, l'accès est suspendu jusqu'à « Renvoyer l'invitation » (fiche du collaborateur), qui
  invalide le mot de passe et envoie un nouveau lien. Les comptes reçoivent un e-mail à chaque changement de
  mot de passe, d'adresse ou de 2FA. Migration : `identity` 0004.
- **Rapports CSP** : les violations sont journalisées par `/securite/csp/` (logger `security.csp`).
- Reste à décider : outil de suivi d'erreurs hébergé dans l'UE (Sentry ou GlitchTip), déjà prévu ci-dessus.
