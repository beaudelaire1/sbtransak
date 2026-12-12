"""Contrôle de santé du conteneur : ``python -m config.healthcheck [healthz|readyz]``.

Interroge gunicorn sur 127.0.0.1:8000 en présentant le premier nom de DJANGO_ALLOWED_HOSTS comme en-tête
Host : Django refuse sinon l'hôte « 127.0.0.1 » (DisallowedHost, erreur 500), qu'il ne faut pas ajouter à
ALLOWED_HOSTS. Bibliothèque standard seulement, sans charger Django : le contrôle reste léger.
"""

import http.client
import os
import sys

PATHS = {"healthz", "readyz"}


def probe_host(allowed_hosts: str) -> str:
    """Premier nom exact de DJANGO_ALLOWED_HOSTS (« .domaine » devient « domaine », « * » est ignoré)."""
    for entry in allowed_hosts.split(","):
        name = entry.strip().lstrip(".")
        if name and name != "*":
            return name
    return "localhost"


def check(path: str, allowed_hosts: str, port: int = 8000, timeout: float = 4) -> bool:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", f"/{path}", headers={"Host": probe_host(allowed_hosts)})
        return connection.getresponse().status == 200
    except OSError:
        return False
    finally:
        connection.close()


def main(argv: list[str]) -> int:
    path = argv[1] if len(argv) > 1 else "healthz"
    if path not in PATHS:
        print(f"usage : python -m config.healthcheck [{'|'.join(sorted(PATHS))}]", file=sys.stderr)
        return 2
    return 0 if check(path, os.environ.get("DJANGO_ALLOWED_HOSTS", "")) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
