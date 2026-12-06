"""Lecture des paramètres métier, en cache, invalidée à chaque modification."""

from django.core.cache import cache

from apps.core.models import BusinessSettings

CACHE_KEY = "core:business_settings:v1"


def load() -> BusinessSettings:
    obj = cache.get(CACHE_KEY)
    if obj is None:
        obj, _ = BusinessSettings.objects.get_or_create(singleton=True)
        cache.set(CACHE_KEY, obj, timeout=300)
    return obj


def invalidate() -> None:
    cache.delete(CACHE_KEY)
