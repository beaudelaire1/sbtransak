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
| `DATABASE_URL` | `postgres://sbt_app:<mdp>@<hôte interne>:5432/sbtransak` (rôle applicatif, sans DDL) | oui |
| `DATABASE_MIGRATE_URL` | `postgres://sbt_owner:<mdp>@<hôte interne>:5432/sbtransak` (propriétaire du schéma, service `migrate` seulement) | oui |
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
| `SENTRY_DSN` | DSN d'un projet Sentry de la région UE (`https://…@….ingest.de.sentry.io/…`) | non : suivi d'erreurs désactivé s'il est vide |
| `SENTRY_ENVIRONMENT` | `staging` ou `production` | non, `production` par défaut |
| `SENTRY_TRACES_SAMPLE_RATE` | `0` (erreurs seules) ; `0.05` pour échantillonner 5 % des requêtes | non, `0` par défaut |
| `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY` | clés du widget Cloudflare Turnstile (`0x4AAAA…`) | non : contrôle anti-robot inactif si l'une manque |

## Mise en production d'une version

1. Chaîne de contrôle locale verte (`scripts/check.ps1`), fusion dans `main`, construction de l'image et
   déploiement automatique en staging par Coolify.
2. Avant bascule, le service `migrate` (rôle `sbt_owner`) applique `migrate --noinput` puis `createcachetable`.
3. Tests de fumée : `/readyz`, accueil, envoi d'une demande de contact, réception dans la boîte de l'équipe.
4. Production sur étiquette, après validation manuelle. Retour arrière : image précédente.

Premier collaborateur : `python manage.py create_staff … --role SUPER_ADMIN --ref SA-001`.

## Contrôle avant fusion et avant déploiement

GitHub Actions ne s'exécute pas sur ce dépôt (offre gratuite, compte bloqué pour facturation) : le fichier
`.github/workflows/ci.yml` reste la référence des étapes, mais c'est la chaîne locale qui fait foi.

- Windows : `.\scripts\check.ps1` (ajouter `-Docker` pour construire l'image) ;
- Linux, macOS : `scripts/check.sh` (`--docker` pour l'image).

Elle enchaîne Ruff, import-linter, `makemigrations --check`, pytest, `check --deploy`, la collecte des statiques
avec les réglages de production, la compilation reproductible du CSS et `pip-audit`. Ne rien fusionner dans
`main` sans qu'elle soit verte : `main` part automatiquement en staging. Le build Coolify du staging sert de
second contrôle (construction réelle de l'image).

CSS : la source Tailwind est `assets/css/input.css`, hors de `static/` pour ne pas être collectée ; seul
`static/css/app.css`, compilé et versionné, part dans l'image. Recompiler (`scripts/tailwind.ps1`) après toute
modification de gabarit, puis versionner `app.css`.

## Mise en place sur Netcup (une fois)

### 1. Serveur

1. Commander un root server Netcup (au moins 4 vCPU, 8 Go de RAM, §8.6) dans un centre de l'UE, après mesure
   de latence depuis Cayenne (`ping` vers les serveurs de test de chaque centre depuis une connexion guyanaise).
2. Installer Ubuntu LTS depuis le SCP Netcup, ajouter une clé SSH, puis : connexion SSH par clé uniquement
   (`PasswordAuthentication no`), mises à jour de sécurité automatiques (`unattended-upgrades`), pare-feu
   n'ouvrant que 22, 80 et 443. Pendant l'installation de Coolify, son interface écoute aussi sur 8000 :
   l'y laisser joignable le temps de lui attribuer un domaine (étape 2), puis refermer 8000.
3. Installer Coolify v4 avec le script officiel (`curl -fsSL https://cdn.coollabs.io/coolify/install.sh | sudo bash`),
   créer le compte administrateur immédiatement, activer la double authentification.

### 2. DNS

Chez le registraire du domaine, créer des enregistrements A (et AAAA si IPv6) vers l'IP du serveur :

| Nom | Usage |
|---|---|
| `coolify.<domaine>` | interface Coolify (Settings > Instance Domain) |
| `staging.<domaine>` | staging |
| `<domaine>` et `www.<domaine>` | production |

Les certificats Let's Encrypt sont délivrés par Traefik dès que le DNS répond.

### 3. Coolify : projet, base, rôles

1. Projet « SB Transak », environnements `staging` et `production`.
2. Dans chaque environnement, ressource **PostgreSQL 16**, non publique (« Make it publicly available » décoché).
3. Ouvrir le terminal de la ressource PostgreSQL et créer les rôles (ARCHITECTURE §7.1), une seule fois :
   copier le contenu de `scripts/db/roles.sql` dans `psql -U postgres -d <base>`, puis
   `\password sbt_owner` et `\password sbt_app` (mots de passe longs, générés, conservés dans le coffre).
4. Noter l'hôte interne affiché par Coolify (« Postgres URL (internal) ») : il sert aux deux URL
   `DATABASE_MIGRATE_URL` (sbt_owner) et `DATABASE_URL` (sbt_app).

### 4. Coolify : application

1. Source : dépôt GitHub `beaudelaire1/sbtransak` via la GitHub App de Coolify (dépôt privé), branche `main`.
2. Build pack *Docker Compose*, fichier `/docker-compose.coolify.yml`.
3. Cocher **Connect To Predefined Network** : sans cela, les services ne joignent pas la ressource PostgreSQL.
4. Domaine du service `web` : `https://staging.<domaine>:8000` (staging) ou
   `https://<domaine>:8000,https://www.<domaine>:8000` (production). Aucun domaine sur les autres services.
5. Variables : tableau ci-dessus, cochées « secret » pour les clés, mots de passe et URL de base. Coolify
   refuse le déploiement s'il en manque une. Le plus simple : sur un poste de confiance,
   `python scripts/coolify_env.py staging --domain <domaine>` (puis `production`) écrit
   `.env.coolify.<environnement>` (ignoré par Git) avec des secrets neufs ; y remplacer `A_RENSEIGNER` par
   l'hôte interne PostgreSQL, renseigner le compte SMTP, coller le tout dans Coolify
   (Environment Variables > Developer view), mettre `FIELD_ENCRYPTION_KEYS` au coffre, supprimer le fichier.
   Pour générer une valeur isolément :
   - `DJANGO_SECRET_KEY` : `python -c "import secrets;print(secrets.token_urlsafe(50))"` ;
   - `DJANGO_ADMIN_URL` : `python -c "import secrets;print('admin-'+secrets.token_hex(8)+'/')"` ;
   - `FIELD_ENCRYPTION_KEYS` : voir « Lot 2 » ci-dessous. **Une clé différente par environnement.**
6. Staging : déploiement automatique à chaque push sur `main` (option « Auto Deploy »).
   Production : déploiement manuel, après recette du staging.
7. Premier déploiement : le service `migrate` applique les migrations, puis `web`, `worker` et `scheduler`
   démarrent. Contrôler `https://<domaine>/readyz`, puis créer le premier collaborateur depuis le terminal du
   service `web` : `python manage.py create_staff … --role SUPER_ADMIN --ref SA-001`.
   Variante sans mot de passe saisi : ajouter `--invite` ; le collaborateur reçoit un lien à usage unique pour
   choisir son mot de passe (lien valable seulement si `SITE_URL` pointe déjà vers ce serveur : en production,
   l'envoyer après la bascule DNS), puis active sa double authentification sous 72 heures. Les suivants
   s'invitent depuis Gestion › Collaborateurs.
8. Contrôles de santé : seul `web` en a un (`python -m config.healthcheck readyz`, qui présente le premier nom
   de `DJANGO_ALLOWED_HOSTS` comme en-tête Host) ; `migrate`, `worker` et `scheduler` le désactivent. Ne pas
   ajouter `127.0.0.1` à `DJANGO_ALLOWED_HOSTS`.

### 5. E-mail transactionnel

Prestataire SMTP de l'UE (par exemple Brevo ou Scaleway TEM), avec un sous-domaine d'envoi dédié. Avant la mise
en production : enregistrements SPF, DKIM et DMARC publiés chez le registraire, puis envoi d'essai (formulaire
de contact) vérifié dans la boîte de l'équipe et chez un destinataire Gmail (en-têtes `spf=pass`, `dkim=pass`).

### 6. Sauvegardes

1. Coolify > Storages : déclarer un stockage S3 situé dans un **autre centre** que le serveur (Netcup Object
   Storage d'un autre site, ou autre fournisseur UE), clé limitée à ce compartiment.
2. Ressource PostgreSQL de production > Backups, deux planifications (décision du 8 décembre 2026 :
   RPO de 15 minutes tenu par des `pg_dump` fréquents, sans archivage WAL) :
   - **courante** : cron `*/15 * * * *`, base `sbtransak` seule, destination S3 cochée, « Delete after S3
     upload », rétention S3 « Days to keep » = 30 ;
   - **mensuelle** : cron `30 3 1 * *`, même destination, rétention S3 « Days to keep » = 365 (12 mensuelles).
   Contrôler la durée d'un dump dans l'historique : elle doit rester très en dessous de 15 minutes. Quand elle
   dépasse 5 minutes, ou si la base dépasse quelques Go, passer à l'archivage WAL (ARCHITECTURE §8.4).
3. Avec `FILE_STORAGE=local`, sauvegarder aussi le volume `media` ; avec `s3`, activer le versionnement des
   deux compartiments.
4. Dès la première sauvegarde : restauration d'essai en staging (section suivante), à consigner.

### 7. Suivi d'erreurs (Sentry)

1. Créer une organisation Sentry dans la région **UE** (choix fait à la création, non modifiable), puis un
   projet Django par environnement ou un seul projet distingué par `SENTRY_ENVIRONMENT`.
2. Copier le DSN dans `SENTRY_DSN` (Coolify, coché « secret »), redéployer. Dans Coolify, cocher
   « Include Source Commit in Build » pour que chaque erreur porte la version déployée (`SOURCE_COMMIT`).
3. Ce qui part chez Sentry (`config/sentry.py`) : les exceptions non gérées et les journaux de niveau
   `ERROR` (alertes d'exploitation, outbox en quarantaine, tâches en échec), sans adresse IP, cookies,
   utilisateur, corps de formulaire ni variables locales ; jetons des URL masqués.
4. Règles d'alerte Sentry : e-mail aux super administrateurs pour tout nouveau problème et pour plus de
   10 événements en 5 minutes. Le seuil 5xx de §8.5 se règle de la même façon.
5. Contrôle : depuis le terminal du service `web`,
   `python -c "import django,logging;django.setup();logging.getLogger('ops').error('Essai Sentry')"`
   doit faire apparaître l'événement dans Sentry.

### 8. Cloudflare (optionnel, à activer après la recette)

Cloudflare joue le rôle de CDN prévu en §8.1 : cache des statiques et des photos, protection contre les
abus. À activer en deux temps, une fois le site stable sans lui.

1. **DNS** : déléguer le domaine à Cloudflare, recréer les enregistrements de l'étape 2 en « DNS only »
   (nuage gris). `coolify.<domaine>` reste toujours en nuage gris.
2. **TLS** : SSL/TLS en mode **Full (strict)** ; désactiver Rocket Loader, Email Address Obfuscation et
   l'injection automatique de Web Analytics : ces fonctions insèrent des scripts que la CSP stricte bloque.
3. **Adresse réelle des visiteurs**, avant de passer en nuage orange (sinon tous les visiteurs ont
   l'adresse de Cloudflare et partagent les mêmes limites de débit) :
   - Coolify > Servers > Proxy : ajouter aux deux points d'entrée de Traefik
     `--entrypoints.http.forwardedHeaders.trustedIPs=<plages>` et
     `--entrypoints.https.forwardedHeaders.trustedIPs=<plages>`, où `<plages>` est la liste publiée sur
     https://www.cloudflare.com/ips/ (IPv4 et IPv6, séparées par des virgules), puis redémarrer le proxy ;
   - pare-feu du serveur : n'ouvrir 80 et 443 qu'à ces mêmes plages (22 reste limité à vos adresses) ;
   - passer `TRUSTED_PROXY_COUNT` à `2` dans Coolify et redéployer.
4. Passer `<domaine>`, `www.<domaine>` et `staging.<domaine>` en nuage orange.
5. Contrôle : soumettre le formulaire de contact avec `X-Forwarded-For: 1.2.3.4` ; le journal d'audit doit
   enregistrer la vraie adresse, ni 1.2.3.4 ni une adresse de Cloudflare.
6. Plages de Cloudflare : les revérifier chaque trimestre (Traefik et pare-feu).

### 9. Anti-robot (Cloudflare Turnstile)

Turnstile protège le formulaire de contact et les demandes depuis une fiche (rappel, essai, reprise), en
plus du champ piège et des limites de débit déjà en place. Il ne dépend pas du proxy Cloudflare : il
fonctionne en nuage gris.

1. Cloudflare > Turnstile > Add widget : mode **Managed**, domaines `sbtransak-guyane.fr` et
   `staging.sbtransak-guyane.fr` (un widget pour les deux, ou un par environnement).
2. Copier la clé de site dans `TURNSTILE_SITE_KEY` et la clé secrète dans `TURNSTILE_SECRET_KEY` (Coolify,
   cochée « secret »), redéployer. La CSP autorise alors `challenges.cloudflare.com` (script et cadre),
   seulement si les deux clés sont présentes.
3. Vérification côté serveur (`apps/core/integrations.py`) : jeton obligatoire, à usage unique, vérifié
   après les autres champs ; le nom d'hôte renvoyé doit figurer dans `DJANGO_ALLOWED_HOSTS`.
4. Panne de Cloudflare : après deux tentatives (même clé d'idempotence), la demande est **acceptée** et un
   avertissement « Turnstile indisponible » est journalisé. Choix délibéré : ne pas perdre un client pour
   une panne externe ; le champ piège et les limites de débit restent actifs.
5. Non couvert : l'inscription et la connexion (allauth) restent protégées par la vérification de l'e-mail,
   les limites de débit et le verrouillage de compte.
6. Contrôle : envoyer le formulaire de contact en staging ; la demande doit apparaître dans `/gestion/`.
   Envoyer `cf-turnstile-response=faux` avec curl : refus (HTTP 422).

### Services non retenus

- **Cloudinary** : non intégré. ARCHITECTURE §5.12 confie déjà le traitement des images à l'application
  (réencodage, suppression des EXIF, variantes AVIF et WebP en tâche de fond) et leur stockage à un S3 de
  l'UE ; Cloudflare en assure la diffusion. Un second circuit d'images ferait doublon et sortirait les
  photos de l'UE. À rouvrir seulement par une décision d'architecture (ADR).

## Restauration (test mensuel, §8.4)

1. Dans la ressource PostgreSQL du staging, restaurer la dernière sauvegarde de production.
2. Lancer `python manage.py migrate --check` puis vérifier `/readyz`.
3. Comparer le nombre de lignes des tables principales et le dernier numéro de facture avec la production.
4. Consigner le résultat (date, durée, écarts) dans le journal d'exploitation.

## Reste à faire pour clore le lot 0 (SPEC §14.2)

- Commander le serveur Netcup et installer Coolify (étapes ci-dessus).
- Brancher le déploiement automatique de `main` vers le staging.
- Sauvegardes : SPEC §13 fixe un RPO de 15 minutes. Les sauvegardes de Coolify sont des `pg_dump` planifiés,
  sans archivage WAL ni restauration à un instant donné : le RPO est donc l'intervalle entre deux sauvegardes.
  Décidé le 8 décembre 2026 : `pg_dump` toutes les 15 minutes vers S3 (étape 6), en attendant que le volume
  justifie l'archivage WAL continu prévu par ARCHITECTURE §8.4. Reste à faire : chiffrement côté stockage,
  restauration mensuelle vers le staging avec contrôles (nombre de lignes par table, dernier numéro de
  facture, empreinte des derniers PDF).
- Suivi d'erreurs : Sentry intégré (étape 7), DSN à créer. Reste la sonde de disponibilité externe.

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
- **Architecture** : le serveur Netcup de production est en **ARM64 (aarch64)**. L'empreinte de l'image de base
  désigne un index multi-architecture (amd64 et arm64) et le verrou contient les empreintes de toutes les
  roues publiées. Après chaque régénération du verrou, vérifier qu'il s'installe sur ARM64 :
  `pip download --only-binary=:all: --platform manylinux_2_28_aarch64 --platform manylinux_2_17_aarch64
  --python-version 3.14 --implementation cp --abi cp314 --require-hashes -r requirements/base.lock -d <dossier>`
  (vérifié le 9 décembre 2026 : 45 paquets).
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
- Suivi d'erreurs : Sentry, région UE (étape 7 de la mise en place).
