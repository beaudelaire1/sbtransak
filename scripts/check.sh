#!/usr/bin/env sh
# Chaîne de contrôle locale, à lancer avant toute fusion dans main et tout déploiement :
# GitHub Actions ne s'exécute pas sur ce dépôt (offre gratuite, voir DEPLOYMENT.md). Mêmes étapes que
# .github/workflows/ci.yml, plus la collecte des statiques avec les réglages de production.
# Prérequis : environnement virtuel activé (pip install -r requirements/dev.txt), PostgreSQL 16 joignable
# par DATABASE_URL (docker compose up -d db). Usage : scripts/check.sh [--docker]   (--docker : construit l'image)
set -eu
step() { printf '\n==> %s\n' "$1"; }

PROD_ENV="DJANGO_SETTINGS_MODULE=config.settings.prod DJANGO_SECRET_KEY=check-local-0123456789abcdefghijklmnopqrstuvwxyz-ABCDEFGHIJ \
DJANGO_ALLOWED_HOSTS=sbtransak.example DJANGO_ADMIN_URL=check-admin/ EMAIL_HOST=smtp.example \
SITE_URL=https://sbtransak.example FIELD_ENCRYPTION_KEYS=1:Y2ktb25seS1ub3QtYS1yZWFsLWtleS0zMmJ5dGVzISE="

step "Ruff (lint)";                     ruff check .
step "Ruff (format)";                   ruff format --check .
step "Frontières entre modules";        lint-imports
step "Migrations à jour";               DJANGO_SETTINGS_MODULE=config.settings.test python manage.py makemigrations --check --dry-run
step "Tests (PostgreSQL)";              pytest
step "Contrôles de déploiement";        env $PROD_ENV python manage.py check --deploy --fail-level WARNING
step "Statiques de production";         env $PROD_ENV python manage.py collectstatic --noinput --clear >/dev/null
step "CSS à jour (Tailwind autonome)";  sh scripts/tailwind.sh >/dev/null
                                        git diff --exit-code static/css/app.css
step "Audit des dépendances";           pip-audit --require-hashes --disable-pip -r requirements/base.lock
if [ "${1:-}" = "--docker" ]; then
  step "Image Docker";                  docker build -t sbtransak:check .
fi
printf '\nTous les contrôles sont passés.\n'
