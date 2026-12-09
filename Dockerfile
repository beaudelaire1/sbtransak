# Image unique, promue telle quelle de staging en production (ARCHITECTURE.md §8.3).
# Rôles : web (par défaut), worker (manage.py db_worker), scheduler (manage.py run_scheduler).
# Image de base figée par empreinte (python:3.14-slim au 27/11/2026) : mise à jour volontaire et tracée.
FROM python:3.14-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604 AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=config.settings.prod \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
# Bibliothèques de WeasyPrint (PDF des bons de commande et du registre, ARCHITECTURE §5.8).
RUN apt-get update \
    && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 1000 app
# Dépendances vérifiées par empreinte : un paquet altéré sur l'index fait échouer la construction.
COPY requirements/base.lock requirements/base.lock
RUN pip install --require-hashes -r requirements/base.lock

COPY --chown=app:app . .
# Le CSS (static/css/app.css) est compilé et versionné avant le push (scripts/tailwind.sh) : pas de Node dans l'image.
# Valeurs factices propres à cette étape : les réglages de production exigent ces variables au chargement,
# collectstatic ne les utilise pas et elles ne sont pas conservées dans l'environnement de l'image.
RUN DJANGO_SECRET_KEY=build-only DJANGO_ALLOWED_HOSTS=localhost DJANGO_ADMIN_URL=build-only/ \
    EMAIL_HOST=localhost SITE_URL=http://localhost \
    FIELD_ENCRYPTION_KEYS="1:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=" \
    python manage.py collectstatic --noinput

RUN mkdir -p /app/media/public /app/media/private && chown -R app:app /app/media
USER app
EXPOSE 8000
# Contrôle propre au rôle web ; worker, scheduler et migrate le désactivent (docker-compose.coolify.yml).
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-m", "config.healthcheck", "healthz"]
CMD ["gunicorn", "-c", "config/gunicorn.conf.py", "config.wsgi:application"]
