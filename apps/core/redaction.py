"""Masquage des jetons portés par certaines URL, partagé par le journal d'accès et le suivi d'erreurs.

Lien de paiement, fichier privé signé, réinitialisation de mot de passe, confirmation d'e-mail : le segment
qui suit ces préfixes vaut autorisation et ne doit apparaître ni dans un journal ni chez un tiers.
"""

import re

SECRET_SEGMENTS = re.compile(r"(/(?:paiement|fichiers|password/reset/key|confirm-email)/)[^/?#\s]+")


def redact(value):
    return SECRET_SEGMENTS.sub(r"\1***", value) if isinstance(value, str) else value
