"""Compteur du panier dans l'en-tête public (une requête légère, seulement si un panier peut exister)."""

from __future__ import annotations


def cart(request) -> dict:
    if request.path.startswith("/gestion/") or not hasattr(request, "session"):
        return {}

    def count() -> int:
        from apps.sales import api as sales
        from apps.storefront.web.cart import SESSION_KEY, customer_id_for, merge_guest_cart

        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            customer_id = customer_id_for(request)
            if customer_id:
                merge_guest_cart(request, customer_id)
            return sales.cart_count(session_key=None, customer_id=customer_id) if customer_id else 0
        token = request.session.get(SESSION_KEY)
        return sales.cart_count(session_key=token, customer_id=None) if token else 0

    from django.utils.functional import SimpleLazyObject

    return {"cart_count": SimpleLazyObject(count)}
