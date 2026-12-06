"""Configuration de Gunicorn (image unique : web). Lancement : gunicorn -c config/gunicorn.conf.py.

Les jetons portés par certaines URL (lien de paiement, fichier privé signé, réinitialisation de mot de
passe, confirmation d'e-mail) valent autorisation : ils sont masqués dans le journal d'accès.
"""

import re

from gunicorn.glogging import Logger

bind = "0.0.0.0:8000"
workers = 3
timeout = 30
accesslog = "-"
# Le conteneur n'est joignable que par Traefik, sur le réseau interne de Coolify : le port 8000 n'est
# jamais publié (DEPLOYMENT.md). Gunicorn n'utilise ces en-têtes que pour le schéma (https).
forwarded_allow_ips = "*"

_SECRET_SEGMENTS = re.compile(
    r"(/(?:paiement|fichiers|password/reset/key|confirm-email)/)[^/?#\s]+",
)


def redact(value):
    return _SECRET_SEGMENTS.sub(r"\1***", value) if isinstance(value, str) else value


class RedactingLogger(Logger):
    def atoms(self, resp, req, environ, request_time):
        atoms = super().atoms(resp, req, environ, request_time)
        for key in ("r", "U", "f", "{referer}i"):
            if key in atoms:
                atoms[key] = redact(atoms[key])
        return atoms


logger_class = RedactingLogger
