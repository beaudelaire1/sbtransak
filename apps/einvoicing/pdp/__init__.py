"""Plateformes agréées (réforme 2026-2027). Toujours passer par `get_pdp_client()`."""

from apps.einvoicing.pdp.base import PDPClient, PDPLifecycleEvent, PDPSubmission
from apps.einvoicing.pdp.exceptions import (
    PDPAuthError,
    PDPError,
    PDPNotFoundError,
    PDPRateLimitError,
    PDPTransportError,
    PDPValidationError,
)
from apps.einvoicing.pdp.factory import get_pdp_client

__all__ = [
    "PDPAuthError",
    "PDPClient",
    "PDPError",
    "PDPLifecycleEvent",
    "PDPNotFoundError",
    "PDPRateLimitError",
    "PDPSubmission",
    "PDPTransportError",
    "PDPValidationError",
    "get_pdp_client",
]
