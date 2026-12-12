"""Port `PdfRenderer` (ARCHITECTURE.md §5.14) : WeasyPrint, polices embarquées.

Sans WeasyPrint ou ses bibliothèques système, l'émission est bloquée (`IntegrationNotConfigured`) :
aucun document n'est simulé.

Ressources : seuls les fichiers du dossier `static/` (polices, feuilles de style) et les URI `data:`
sont chargés. Toute autre adresse (http, https, ftp, file hors de `static/`) est refusée, pour qu'un
texte injecté dans un document ne puisse ni lire un fichier du serveur ni appeler le réseau interne.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import SplitResult, urlsplit

from django.conf import settings
from django.template.loader import render_to_string

from apps.core.errors import IntegrationNotConfigured


@dataclass(frozen=True, slots=True)
class RenderedPdf:
    content: bytes
    sha256: str


def _local_path(parts: SplitResult) -> Path | None:
    """Chemin local d'une URL `file:`, ou None si elle désigne une autre machine.

    `Path.from_uri` gère les deux systèmes : `file:///C:/Dev/x` donne `C:\\Dev\\x` sous Windows et
    `/C:/Dev/x` n'est jamais produit. Une URL avec un hôte (`file://serveur/partage`) est refusée
    avant toute résolution, pour ne pas ouvrir de connexion réseau (partage SMB sous Windows).
    Requête et fragment sont ignorés.
    """
    if parts.netloc not in ("", "localhost"):
        return None
    try:
        return Path.from_uri(f"file://{parts.path}")
    except ValueError:
        return None


def _static_only_fetcher():
    from weasyprint.urls import URLFetcher

    root = (Path(settings.BASE_DIR) / "static").resolve()

    class StaticOnlyFetcher(URLFetcher):
        def fetch(self, url, headers=None):
            parts = urlsplit(url)
            if parts.scheme == "file":
                path = _local_path(parts)
                if path is not None and path.resolve().is_relative_to(root):
                    return super().fetch(url, headers)
            elif parts.scheme == "data":
                return super().fetch(url, headers)
            raise ValueError(f"Ressource refusée dans un PDF : {url[:120]}")

    return StaticOnlyFetcher(allowed_protocols=("file", "data"), allow_redirects=False)


def render_pdf(template: str, context: dict, *, pdf_variant: str | None = None) -> RenderedPdf:
    """PDF du gabarit. `pdf_variant` (ex. "pdf/a-3b") : variante normalisée produite par WeasyPrint."""
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as exc:  # bibliothèque ou dépendances système absentes
        raise IntegrationNotConfigured("Génération PDF indisponible (WeasyPrint).") from exc
    html = render_to_string(template, context)
    content = HTML(
        string=html, base_url=str(settings.BASE_DIR / "static"), url_fetcher=_static_only_fetcher()
    ).write_pdf(pdf_variant=pdf_variant)
    return RenderedPdf(content=content, sha256=hashlib.sha256(content).hexdigest())
