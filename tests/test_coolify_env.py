"""Le générateur de variables Coolify couvre toutes les variables du fichier compose."""

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("coolify_env", ROOT / "scripts" / "coolify_env.py")
coolify_env = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(coolify_env)


def _parse(text: str) -> dict[str, str]:
    pairs = (line.split("=", 1) for line in text.splitlines() if line and not line.startswith("#"))
    return dict(pairs)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_every_compose_variable_is_provided(env):
    compose = (ROOT / "docker-compose.coolify.yml").read_text(encoding="utf-8")
    provided_by_coolify = {"SOURCE_COMMIT"}
    expected = set(re.findall(r"\$\{([A-Z0-9_]+):[?-]", compose)) - provided_by_coolify
    values = _parse(coolify_env.build(env, "exemple.fr"))
    assert expected <= set(values)
    # Le compte SMTP reste vide : Coolify refuse alors de déployer tant qu'il n'est pas renseigné.
    required = set(re.findall(r"\$\{([A-Z0-9_]+):\?", compose))
    left_empty = {name for name in required if not values[name]}
    assert left_empty == {"EMAIL_HOST", "EMAIL_HOST_USER", "EMAIL_HOST_PASSWORD"}


def test_hosts_and_fresh_secrets_per_environment():
    staging = _parse(coolify_env.build("staging", "exemple.fr"))
    production = _parse(coolify_env.build("production", "exemple.fr"))
    assert staging["DJANGO_ALLOWED_HOSTS"] == "staging.exemple.fr"
    assert production["DJANGO_ALLOWED_HOSTS"] == "exemple.fr,www.exemple.fr"
    assert production["SITE_URL"] == "https://exemple.fr"
    for name in ("DJANGO_SECRET_KEY", "DJANGO_ADMIN_URL", "FIELD_ENCRYPTION_KEYS", "DATABASE_URL"):
        assert staging[name] != production[name]
    assert production["DATABASE_URL"].startswith("postgres://sbt_app:")
    assert production["DATABASE_MIGRATE_URL"].startswith("postgres://sbt_owner:")
    assert production["STRIPE_SECRET_KEY"] == ""
    assert (staging["SENTRY_ENVIRONMENT"], production["SENTRY_ENVIRONMENT"]) == ("staging", "production")


def test_refuses_bad_domain_and_existing_file(tmp_path):
    with pytest.raises(SystemExit):
        coolify_env.main(["production", "--domain", "https://exemple.fr"])
    out = tmp_path / ".env.coolify.production"
    assert coolify_env.main(["production", "--domain", "exemple.fr", "--output", str(out)]) == 0
    first = out.read_text(encoding="utf-8")
    assert coolify_env.main(["production", "--domain", "exemple.fr", "--output", str(out)]) == 1
    assert out.read_text(encoding="utf-8") == first
