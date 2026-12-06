# SB Transak Guyane

Plateforme de vente de véhicules et de pièces automobiles en Guyane : site public,
espace client et gestion interne. Monolithe modulaire Django.

- Architecture : [ARCHITECTURE.md](ARCHITECTURE.md)
- Spécification : [SPEC.md](SPEC.md)
- Décisions techniques (ADR) : [DECISIONS.md](DECISIONS.md)
- Avancement par lot : [ROADMAP.md](ROADMAP.md)
- Permissions : [PERMISSIONS.md](PERMISSIONS.md) · Routes : [API_AND_ROUTES.md](API_AND_ROUTES.md)
- Déploiement : [DEPLOYMENT.md](DEPLOYMENT.md) · Tests : [TESTING.md](TESTING.md)
- Maquettes statiques de démonstration : [maquettes/](maquettes/)

## Pile

Python 3.14 · Django 6.1 · PostgreSQL 16 · django-allauth (TOTP et codes de secours) ·
`django.tasks` avec `django-tasks-db` (sans Redis) · htmx 2 · Alpine.js (build CSP) ·
Tailwind CSS 4 (exécutable autonome) · WhiteNoise · Gunicorn.

## Démarrer en local (Windows, PowerShell)

Prérequis : Python 3.14, Docker Desktop.

```powershell
docker compose up -d                      # PostgreSQL + Mailpit (http://localhost:8025)
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements\dev.txt
Copy-Item .env.example .env               # puis remplacer DJANGO_SECRET_KEY
python manage.py migrate
python manage.py createcachetable
python manage.py create_staff vous@exemple.fr --role SUPER_ADMIN --ref SA-001
python manage.py runserver
```

Dans deux autres terminaux, pour les e-mails et l'outbox :

```powershell
python manage.py db_worker                # exécute les tâches (envoi d'e-mails, outbox)
python manage.py run_scheduler            # enfile les tâches périodiques
```

- Site : http://127.0.0.1:8000/ · Contact : `/contact/`
- Connexion : `/connexion/` · Espace client : `/compte/`
- Gestion : `/gestion/` (profil collaborateur actif **et** double authentification exigés)
- Admin Django : `/admin-technique/` en local (SUPER_ADMIN avec double authentification)

CSS : `.\scripts\tailwind.ps1` (ou `-Watch`). Sous Linux et macOS : `scripts/tailwind.sh`.

## Contrôles (identiques à la CI)

```powershell
ruff check . ; ruff format --check .
lint-imports
pytest
python manage.py makemigrations --check --dry-run
```

## Organisation

```text
apps/
  core/          fondations : argent, temps, machines à états, cas d'usage, audit, outbox,
                 séquences, fichiers, paramètres métier, verrous de décision D-01 à D-21
  identity/      comptes, profils collaborateurs, rôles, accès à /gestion/
  parties/ autodata/ content/ catalog/ vehicles/ parts/ inventory/ procurement/
  registry/ crm/ sales/ billing/ notifications/ reporting/
  storefront/ account/ backoffice/     composition : site public, espace client, gestion
config/          réglages (base, dev, test, prod) et routes
templates/       gabarits de base (public, compte, gestion), composants, pages d'erreur
static/          CSS (source et compilé), JS, polices, bibliothèques figées
tests/architecture/   frontières entre modules et règles R2, R3, R5, R7, M4
```

Chaque module suit l'anatomie d'ARCHITECTURE.md §4.3 : `api.py` (seule façade publique),
`domain/`, `models/`, `services/` (un cas d'usage par fichier), `selectors/`, `events.py`,
`handlers.py`, `policies.py`, `forms/`, `web/`, `templates/<module>/`, `tests/`.
