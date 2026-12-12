"""Réglages communs (ARCHITECTURE.md §5, §7, §9).

Les valeurs sensibles ou propres à un environnement viennent des variables
d'environnement (fichier .env en local). Voir .env.example.
"""

from pathlib import Path

import environ
from django.utils.csp import CSP

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env", overwrite=False)

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])

# Modules dans l'ordre des couches (ARCHITECTURE.md §4.2).
MODULES = [
    "core",
    "identity",
    "einvoicing",
    "parties",
    "autodata",
    "content",
    "catalog",
    "vehicles",
    "parts",
    "inventory",
    "procurement",
    "registry",
    "crm",
    "sales",
    "billing",
    "notifications",
    "reporting",
    "storefront",
    "account",
    "backoffice",
]

INSTALLED_APPS = [
    "apps.core.admin_apps.SecureAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "django.forms",
    "allauth",
    "allauth.account",
    "allauth.mfa",
    "django_htmx",
    "django_tasks_db",
    *[f"apps.{m}" for m in MODULES],
]

MIDDLEWARE = [
    "apps.core.middleware.RequestIdMiddleware",
    "apps.core.middleware.RequestSizeLimitMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "apps.identity.middleware.GestionAccessMiddleware",
    "apps.core.middleware.BusinessErrorMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.csp",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.business",
                "apps.backoffice.context_processors.gestion",
                "apps.storefront.context_processors.cart",
            ],
            "builtins": ["apps.core.templatetags.sbt"],
        },
    },
]
FORM_RENDERER = "django.forms.renderers.TemplatesSetting"

# PostgreSQL uniquement (ARCHITECTURE.md §7.1).
DATABASES = {
    "default": env.db(
        "DATABASE_URL", default="postgres://sbtransak:sbtransak@127.0.0.1:5432/sbtransak?connect_timeout=5"
    )
}
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DATABASE_CONN_MAX_AGE", default=60)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Cache en base (ARCHITECTURE.md §7.6). Créé par `manage.py createcachetable`.
CACHES = {"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "django_cache"}}

# Tâches : django.tasks avec backend PostgreSQL, sans Redis (ADR-004).
TASKS = {"default": {"BACKEND": "django_tasks_db.DatabaseBackend"}}
# Tâches périodiques (run_scheduler) : (chemin, secondes | « HH:MM » heure de Cayenne).
PERIODIC_TASKS = [
    ("apps.core.tasks.dispatch_outbox", 15),
    ("apps.inventory.tasks.expire_allocations", 300),  # STK-04
    ("apps.crm.tasks.escalate_inquiries", 900),  # CRM-04
    ("apps.crm.tasks.remind_follow_ups", 900),  # CRM-07
    ("apps.inventory.tasks.stock_low_digest", "07:00"),  # STK-07
    ("apps.inventory.tasks.reconcile_ledger", "02:30"),  # §8.5
    ("apps.registry.tasks.purge_register_access_log", "03:00"),  # REG-05
    ("apps.sales.tasks.expire_quotes", "00:05"),  # SAL-04
    ("apps.sales.tasks.purge_carts", "04:00"),  # SAL-01
    ("apps.reporting.tasks.daily_snapshot", "00:20"),  # RPT-04
]

# Sondes d'exploitation des modules métier, appelées par `core.operations.check_operations` (§8.5).
OPS_PROBES = ["apps.billing.operations.payment_issues"]

# Authentification (ARCHITECTURE.md §5.10, SPEC §5.1).
AUTH_USER_MODEL = "identity.User"
AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
PASSWORD_RESET_TIMEOUT = 60 * 60  # IDN-03 : lien valable une heure
LOGIN_URL = "account_login"
LOGIN_REDIRECT_URL = "account:home"
LOGOUT_REDIRECT_URL = "storefront:home"

ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_PRESERVE_USERNAME_CASING = False
ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION = True
ACCOUNT_LOGOUT_ON_PASSWORD_CHANGE = False
ACCOUNT_SESSION_REMEMBER = None
# E-mail au titulaire à chaque changement sensible (mot de passe, adresse, double authentification) :
# un collaborateur est prévenu si un tiers active la 2FA à sa place.
ACCOUNT_EMAIL_NOTIFICATIONS = True
# Adresse du client derrière le proxy (Traefik dans Coolify) : nombre de proxys de confiance qui
# ajoutent leur entrée à X-Forwarded-For. 0 = pas de proxy (REMOTE_ADDR). Un seul réglage pour allauth
# (limites de connexion) et pour l'application (limites des formulaires, audit) : `core.usecase.client_ip`.
TRUSTED_PROXY_COUNT = env.int("TRUSTED_PROXY_COUNT", default=0)
ALLAUTH_TRUSTED_PROXY_COUNT = TRUSTED_PROXY_COUNT
ACCOUNT_RATE_LIMITS = {
    "login_failed": "5/5m/ip,5/5m/key",  # IDN-04 : par compte et par adresse IP
    "signup": "10/h/ip",
    "reset_password": "5/h/ip,3/h/key",
}
MFA_SUPPORTED_TYPES = ["totp", "recovery_codes"]
MFA_TOTP_ISSUER = "SB Transak Guyane"

# Sessions : 8 heures au plus, 30 minutes d'inactivité en gestion (ARCHITECTURE.md §9).
SESSION_COOKIE_AGE = 8 * 60 * 60
STAFF_SESSION_MAX_AGE = 8 * 60 * 60
STAFF_IDLE_TIMEOUT = 30 * 60
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False  # jeton lu par hx-headers sur <body>

# Internationalisation et temps (ARCHITECTURE.md §5.16).
LANGUAGE_CODE = "fr"
LANGUAGES = [("fr", "Français")]
TIME_ZONE = "America/Cayenne"
USE_I18N = True
USE_TZ = True

# X-Request-ID reçu : repris seulement si le proxy le pose lui-même (sinon le client le choisirait).
ACCEPT_INCOMING_REQUEST_ID = env.bool("ACCEPT_INCOMING_REQUEST_ID", default=False)

# Taille maximale d'une requête (fichiers compris) : 20 Mo, au-dessus des 15 Mo d'un justificatif.
MAX_REQUEST_BYTES = 20 * 1024 * 1024
FILE_UPLOAD_HANDLERS = ["apps.core.uploads.LimitedUploadHandler"]

# Fichiers statiques et médias.
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "/media/"
MEDIA_ROOT = env.path("DJANGO_MEDIA_ROOT", default=BASE_DIR / "media")
# Fichiers métier (ARCHITECTURE §5.12) : deux compartiments, public (photos) et privé (factures,
# justificatifs, registre). FILE_STORAGE=s3 pour un stockage objet compatible S3, sinon disque local
# (volume persistant en production).
# Chiffrement applicatif (ARCHITECTURE §7.5) : « n:<clé base64>, … ». Obligatoire en production.
FIELD_ENCRYPTION_KEYS = env("FIELD_ENCRYPTION_KEYS", default="")
FILE_STORAGE = env("FILE_STORAGE", default="local")
if FILE_STORAGE == "s3":
    _s3 = {
        "endpoint_url": env("S3_ENDPOINT_URL"),
        "region_name": env("S3_REGION", default=None) or None,
        "access_key": env("S3_ACCESS_KEY_ID"),
        "secret_key": env("S3_SECRET_ACCESS_KEY"),
        "file_overwrite": False,
    }
    _public_files = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            **_s3,
            "bucket_name": env("S3_PUBLIC_BUCKET"),
            "querystring_auth": False,
            "custom_domain": env("S3_PUBLIC_DOMAIN", default=None) or None,
            "object_parameters": {"CacheControl": "public, max-age=31536000, immutable"},
        },
    }
    _private_files = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {**_s3, "bucket_name": env("S3_PRIVATE_BUCKET"), "default_acl": "private"},
    }
else:
    _public_files = {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": Path(str(MEDIA_ROOT)) / "public", "base_url": "/media/public/"},
    }
    _private_files = {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": Path(str(MEDIA_ROOT)) / "private", "base_url": None},
    }
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
    "public_files": _public_files,
    "private_files": _private_files,
}

# Sécurité (ARCHITECTURE.md §9).
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
# Images de démonstration hébergées par Unsplash : à retirer quand les photos du client seront en ligne.
CSP_IMAGE_HOSTS = env.list("CSP_IMAGE_HOSTS", default=["https://images.unsplash.com"])
if FILE_STORAGE == "s3":  # photos des produits servies par le stockage objet
    _public_host = env("S3_PUBLIC_DOMAIN", default=None)
    CSP_IMAGE_HOSTS.append(f"https://{_public_host}" if _public_host else env("S3_ENDPOINT_URL"))
# Vérification anti-robot des formulaires publics (Cloudflare Turnstile) : inactive sans les deux clés.
TURNSTILE_SITE_KEY = env("TURNSTILE_SITE_KEY", default="")
TURNSTILE_SECRET_KEY = env("TURNSTILE_SECRET_KEY", default="")
_TURNSTILE_HOSTS = (
    ["https://challenges.cloudflare.com"] if TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY else []
)
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF, CSP.NONCE, *_TURNSTILE_HOSTS],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF, "data:", *CSP_IMAGE_HOSTS],
    "font-src": [CSP.SELF],
    "connect-src": [CSP.SELF],
    "form-action": [CSP.SELF],  # paiement par carte intégré à la page : plus de redirection Stripe
    "frame-src": [CSP.SELF, *_TURNSTILE_HOSTS],
    "frame-ancestors": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "object-src": [CSP.NONE],
    "report-uri": ["/securite/csp/"],  # violations journalisées (core.web.public.csp_report)
}

# Page de paiement uniquement (formulaire de carte Stripe intégré) : hôtes exigés par Stripe.js.
# https://docs.stripe.com/security/guide (Content Security Policy › Stripe.js et Link)
STRIPE_JS_URL = "https://js.stripe.com/endive/stripe.js"
_STRIPE_FRAMES = ["https://js.stripe.com", "https://*.js.stripe.com", "https://hooks.stripe.com"]
_LINK = ["https://link.com", "https://*.link.com"]
PAYMENT_CSP = {
    **SECURE_CSP,
    "script-src": [*SECURE_CSP["script-src"], "https://js.stripe.com", "https://*.js.stripe.com"],
    "frame-src": [*SECURE_CSP["frame-src"], *_STRIPE_FRAMES, *_LINK],
    "connect-src": [CSP.SELF, "https://api.stripe.com", *_LINK],
    "img-src": [*SECURE_CSP["img-src"], "https://*.stripe.com", "https://*.link.com"],
}

# E-mail (port EmailSender, ARCHITECTURE.md §5.14). Réglage MAILERS de Django 6.1.
MAILERS = {
    "default": {
        "BACKEND": env("EMAIL_BACKEND", default="django.core.mail.backends.smtp.EmailBackend"),
        "OPTIONS": {
            "host": env("EMAIL_HOST", default="localhost"),
            "port": env.int("EMAIL_PORT", default=1025),
            "username": env("EMAIL_HOST_USER", default=""),
            "password": env("EMAIL_HOST_PASSWORD", default=""),
            "use_tls": env.bool("EMAIL_USE_TLS", default=False),
            "timeout": 15,
        },
    }
}
EMAIL_CONFIGURED = env.bool("EMAIL_CONFIGURED", default=True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="SB Transak Guyane <no-reply@localhost>")
SERVER_EMAIL = DEFAULT_FROM_EMAIL

# Adresse publique du site, utilisée pour les liens absolus des e-mails (sans / final).
# Paiement en ligne (D-04). Vides : paiement en ligne masqué et refusé côté serveur.
STRIPE_SECRET_KEY = env("STRIPE_SECRET_KEY", default="")
STRIPE_PUBLISHABLE_KEY = env("STRIPE_PUBLISHABLE_KEY", default="")  # publique : servie à la page de paiement
STRIPE_WEBHOOK_SECRET = env("STRIPE_WEBHOOK_SECRET", default="")
# Facturation électronique (apps.einvoicing). Factur-X toujours produit à l'émission ; dépôt sur une
# plateforme agréée seulement si EINVOICING_PDP_PROVIDER est renseigné (b2brouter ou iopole).
INVOICING = {
    "FACTURX_PROFILE": env("EINVOICING_FACTURX_PROFILE", default="EN16931"),
    "PDP": {
        "PROVIDER": env("EINVOICING_PDP_PROVIDER", default=""),
        "SANDBOX": env.bool("EINVOICING_PDP_SANDBOX", default=True),
        "BASE_URL": env("EINVOICING_PDP_BASE_URL", default=""),
        "API_KEY": env("EINVOICING_PDP_API_KEY", default=""),
        "ACCOUNT_ID": env("EINVOICING_PDP_ACCOUNT_ID", default=""),
        "API_VERSION": env("EINVOICING_PDP_API_VERSION", default=""),
        "OAUTH_CLIENT_ID": env("EINVOICING_PDP_OAUTH_CLIENT_ID", default=""),
        "OAUTH_CLIENT_SECRET": env("EINVOICING_PDP_OAUTH_CLIENT_SECRET", default=""),
        "TOKEN_PATH": env("EINVOICING_PDP_TOKEN_PATH", default="/oauth/token"),
        "API_PREFIX": env("EINVOICING_PDP_API_PREFIX", default="/v1"),
        "WEBHOOK_SECRET": env("EINVOICING_PDP_WEBHOOK_SECRET", default=""),
        "TIMEOUT_SECONDS": env.int("EINVOICING_PDP_TIMEOUT_SECONDS", default=20),
        "RETRY_MAX_ATTEMPTS": env.int("EINVOICING_PDP_RETRY_MAX_ATTEMPTS", default=5),
    },
}
SITE_URL = env("SITE_URL", default="http://127.0.0.1:8000").rstrip("/")

# Admin Django sur un chemin non devinable (SUPER_ADMIN avec 2FA uniquement).
ADMIN_URL = env("DJANGO_ADMIN_URL", default="admin-technique/")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"request_id": {"()": "apps.core.logging.RequestIdFilter"}},
    "formatters": {
        "json": {"()": "apps.core.logging.JsonFormatter"},
        "plain": {"format": "{asctime} {levelname} [{request_id}] {name} : {message}", "style": "{"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": env("DJANGO_LOG_FORMAT", default="json"),
            "filters": ["request_id"],
        }
    },
    "root": {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", default="INFO")},
    # Bibliothèques PDF très bavardes (sous-ensembles de polices, CSS) : avertissements seulement.
    "loggers": {name: {"level": "WARNING"} for name in ("fontTools", "weasyprint")},
}

# L'unicité de l'e-mail est garantie sans distinction de casse par une contrainte
# sur Lower(email) (SPEC IDN-02) : l'avertissement générique ne s'applique pas.
SILENCED_SYSTEM_CHECKS = ["auth.W004"]

ACCOUNT_ADAPTER = "apps.identity.adapter.AccountAdapter"
