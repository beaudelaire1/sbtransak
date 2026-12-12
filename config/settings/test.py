"""Réglages utilisés par pytest (PostgreSQL obligatoire, comme en production)."""

from .base import *  # noqa: F403

DEBUG = False
ALLOWED_HOSTS = ["testserver", "localhost"]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
MAILERS = {"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
TASKS = {"default": {"BACKEND": "django.tasks.backends.immediate.ImmediateBackend"}}
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    "public_files": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
        "OPTIONS": {"base_url": "/media/public/"},
    },
    "private_files": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
}
FILE_STORAGE = "local"
ACCOUNT_RATE_LIMITS = False
LOGGING["handlers"]["console"]["formatter"] = "plain"  # noqa: F405
WHITENOISE_USE_FINDERS = True
WHITENOISE_AUTOREFRESH = True
FIELD_ENCRYPTION_KEYS = "1:AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="  # clé de test uniquement
# Aucune plateforme de facturation électronique en test : aucun appel réseau, quel que soit le .env.
INVOICING = {"FACTURX_PROFILE": "EN16931", "PDP": {"PROVIDER": "", "SANDBOX": True}}  # noqa: F405
