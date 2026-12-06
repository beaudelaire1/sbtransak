from apps.identity import api as identity
from apps.notifications import api as notifications

AUTH_PREFIX = "/compte/acces/"


def gestion(request):
    """Compteur de notifications non lues (gestion, espace client) et coque des pages d'authentification.

    `staff_shell` : un collaborateur actif voit les pages allauth (mot de passe, e-mails, double
    authentification) dans la coque de la gestion, jamais dans celle de l'espace client.
    """
    user = getattr(request, "user", None)
    if not (user and user.is_authenticated) or not request.path.startswith(("/gestion/", "/compte/")):
        return {}
    context = {"unread_notifications": notifications.unread_count(user.pk)}
    if request.path.startswith(AUTH_PREFIX):
        context["staff_shell"] = identity.is_active_staff(user)
    return context
