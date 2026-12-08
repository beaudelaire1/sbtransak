"""Production et staging. Toutes les valeurs sensibles sont obligatoires."""

from config import sentry as _sentry

from .base import *  # noqa: F403
from .base import env

DEBUG = False
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS")
ADMIN_URL = env("DJANGO_ADMIN_URL")  # obligatoire : jamais la valeur par défaut en production
SITE_URL = env("SITE_URL").rstrip("/")  # obligatoire : liens des e-mails
FIELD_ENCRYPTION_KEYS = env("FIELD_ENCRYPTION_KEYS")  # obligatoire : identité des vendeurs du registre

# Traefik (Coolify) ajoute l'adresse du client à X-Forwarded-For : un proxy de confiance par défaut.
# Ajouter 1 par relais supplémentaire (CDN). Voir DEPLOYMENT.md.
TRUSTED_PROXY_COUNT = env.int("TRUSTED_PROXY_COUNT", default=1)
ALLAUTH_TRUSTED_PROXY_COUNT = TRUSTED_PROXY_COUNT

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env.bool("DJANGO_SECURE_SSL_REDIRECT", default=True)
SECURE_REDIRECT_EXEMPT = [r"^healthz$", r"^readyz$"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = env.int("DJANGO_SECURE_HSTS_SECONDS", default=60 * 60 * 24 * 365)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = False
MAILERS["default"]["OPTIONS"].update(  # noqa: F405
    host=env("EMAIL_HOST"),
    port=env.int("EMAIL_PORT", default=587),
    use_tls=env.bool("EMAIL_USE_TLS", default=True),
)
# Préchargement HSTS : à activer seulement quand le domaine définitif et ses sous-domaines sont en HTTPS.
SILENCED_SYSTEM_CHECKS = [*SILENCED_SYSTEM_CHECKS, "security.W021"]  # noqa: F405

# Suivi d'erreurs (ARCHITECTURE §8.5) : inactif tant que SENTRY_DSN est vide. Voir config/sentry.py.
SENTRY_ENABLED = _sentry.init(
    dsn=env("SENTRY_DSN", default=""),
    environment=env("SENTRY_ENVIRONMENT", default="production"),
    release=env("SENTRY_RELEASE", default="") or env("SOURCE_COMMIT", default=""),
    traces_sample_rate=env.float("SENTRY_TRACES_SAMPLE_RATE", default=0.0),
)
