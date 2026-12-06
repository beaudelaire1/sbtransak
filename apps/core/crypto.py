"""Chiffrement applicatif de champs sensibles (ARCHITECTURE.md §7.5, ADR-011, REG-06).

AES-256-GCM (bibliothèque `cryptography`). Les clés viennent de l'environnement :
`FIELD_ENCRYPTION_KEYS = "2:<base64 32 octets>,1:<ancienne clé>"`. La clé de numéro le plus élevé
chiffre ; toutes les clés listées déchiffrent, ce qui permet la rotation sans réécriture immédiate.

Format stocké : `v<numéro>:<base64(nonce de 12 octets + texte chiffré + tag)>`.
"""

from __future__ import annotations

import base64
import json
import os
from functools import cache
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings

from apps.core.errors import IntegrationNotConfigured


@cache
def _keys() -> dict[int, bytes]:
    raw = getattr(settings, "FIELD_ENCRYPTION_KEYS", "") or ""
    keys: dict[int, bytes] = {}
    for part in filter(None, (p.strip() for p in raw.split(","))):
        version, _, b64 = part.partition(":")
        key = base64.b64decode(b64)
        if len(key) != 32 or not version.isdigit():
            raise IntegrationNotConfigured(
                "FIELD_ENCRYPTION_KEYS : chaque clé est « n:<32 octets en base64> »."
            )
        keys[int(version)] = key
    if not keys:
        raise IntegrationNotConfigured("FIELD_ENCRYPTION_KEYS n'est pas configurée.")
    return keys


def reset_keys() -> None:
    """Pour les tests qui changent les clés."""
    _keys.cache_clear()


def encrypt(value: dict[str, Any] | str, *, context: str) -> str:
    """Chiffre une valeur (texte ou dictionnaire JSON). `context` lie le chiffré à son usage (AAD)."""
    keys = _keys()
    version = max(keys)
    data = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    nonce = os.urandom(12)
    sealed = AESGCM(keys[version]).encrypt(nonce, data.encode(), context.encode())
    return f"v{version}:{base64.b64encode(nonce + sealed).decode()}"


def decrypt(token: str, *, context: str) -> str:
    head, _, body = token.partition(":")
    if not head.startswith("v") or not head[1:].isdigit():
        raise ValueError("Valeur chiffrée invalide.")
    key = _keys().get(int(head[1:]))
    if key is None:
        raise IntegrationNotConfigured(f"Clé de chiffrement {head} absente de FIELD_ENCRYPTION_KEYS.")
    raw = base64.b64decode(body)
    return AESGCM(key).decrypt(raw[:12], raw[12:], context.encode()).decode()


def decrypt_json(token: str, *, context: str) -> dict[str, Any]:
    return json.loads(decrypt(token, context=context))


def generate_key() -> str:
    """Nouvelle clé en base64, pour `FIELD_ENCRYPTION_KEYS`."""
    return base64.b64encode(AESGCM.generate_key(bit_length=256)).decode()
