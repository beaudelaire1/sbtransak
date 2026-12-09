"""Prépare les variables d'environnement d'un environnement Coolify (staging ou production).

Usage, sur un poste de confiance, depuis la racine du dépôt :

    python scripts/coolify_env.py staging --domain sbtransak-guyane.fr
    python scripts/coolify_env.py production --domain sbtransak-guyane.fr

Écrit `.env.coolify.<environnement>` (ignoré par Git) :
- génère les secrets propres à l'environnement : DJANGO_SECRET_KEY, DJANGO_ADMIN_URL, FIELD_ENCRYPTION_KEYS
  et les mots de passe des rôles PostgreSQL sbt_owner et sbt_app ;
- laisse à compléter ce qui vient de l'extérieur : hôte interne PostgreSQL (`A_RENSEIGNER`), compte SMTP
  (vide : Coolify refuse de déployer sans), Sentry, Stripe et S3 (vides tant qu'ils ne sont pas utilisés).

Ensuite :
1. remplacer `A_RENSEIGNER` par l'hôte interne PostgreSQL et renseigner le compte SMTP ;
2. coller le contenu dans Coolify (Environment Variables > Developer view), cocher « secret » sur les clés
   et mots de passe ;
3. saisir les deux mots de passe PostgreSQL avec `\\password` (DEPLOYMENT.md, étape 3) ;
4. copier FIELD_ENCRYPTION_KEYS dans le coffre de l'entreprise, puis supprimer le fichier du poste.
Aucun secret n'est versionné ; le script refuse d'écraser un fichier existant.
"""

from __future__ import annotations

import argparse
import base64
import re
import secrets
import sys
from pathlib import Path

TODO = "A_RENSEIGNER"
ROOT = Path(__file__).resolve().parent.parent
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def build(env: str, domain: str) -> str:
    if env == "staging":
        hosts = [f"staging.{domain}"]
        sender = f"SB Transak Guyane Staging <no-reply@{domain}>"
    else:
        hosts = [domain, f"www.{domain}"]
        sender = f"SB Transak Guyane <no-reply@{domain}>"
    site = f"https://{hosts[0]}"
    owner_pw = secrets.token_hex(24)  # hexadécimal : utilisable tel quel dans une URL de connexion
    app_pw = secrets.token_hex(24)
    field_key = base64.b64encode(secrets.token_bytes(32)).decode()
    lines = [
        f"# SB Transak Guyane : variables Coolify, environnement {env}. Voir DEPLOYMENT.md.",
        "# NE PAS VERSIONNER. Supprimer ce fichier une fois les valeurs saisies dans Coolify et le coffre.",
        "",
        "# Django",
        f"DJANGO_SECRET_KEY={secrets.token_urlsafe(50)}",
        f"DJANGO_ALLOWED_HOSTS={','.join(hosts)}",
        f"DJANGO_CSRF_TRUSTED_ORIGINS={','.join('https://' + h for h in hosts)}",
        f"DJANGO_ADMIN_URL=admin-{secrets.token_hex(8)}/",
        f"SITE_URL={site}",
        "DJANGO_LOG_LEVEL=INFO",
        "# 1 = Traefik seul. Passer à 2 au moment d'activer le proxy Cloudflare (nuage orange), après avoir",
        "# réglé Traefik pour faire confiance aux adresses de Cloudflare (DEPLOYMENT.md, « Cloudflare »).",
        "TRUSTED_PROXY_COUNT=1",
        "",
        "# Suivi d'erreurs : DSN d'un projet Sentry de la région UE (ingest.de.sentry.io). Vide = inactif.",
        "SENTRY_DSN=",
        f"SENTRY_ENVIRONMENT={env}",
        "SENTRY_TRACES_SAMPLE_RATE=0",
        "",
        "# Anti-robot Cloudflare Turnstile (contact, demandes sur fiche). Les deux vides = inactif.",
        "TURNSTILE_SITE_KEY=",
        "TURNSTILE_SECRET_KEY=",
        "",
        "# PostgreSQL : <hôte> = hôte de « Postgres URL (internal) » de la ressource Coolify.",
        f"# Mots de passe à saisir dans psql : \\password sbt_owner -> {owner_pw}",
        f"#                                   \\password sbt_app   -> {app_pw}",
        f"DATABASE_URL=postgres://sbt_app:{app_pw}@{TODO}:5432/sbtransak",
        f"DATABASE_MIGRATE_URL=postgres://sbt_owner:{owner_pw}@{TODO}:5432/sbtransak",
        "",
        "# Chiffrement du registre : à garder AUSSI hors du serveur. Perdue : identités illisibles.",
        f"FIELD_ENCRYPTION_KEYS=1:{field_key}",
        "",
        "# E-mail transactionnel (prestataire SMTP de l'UE, SPF/DKIM/DMARC publiés pour le domaine).",
        "# À RENSEIGNER : laissées vides, Coolify refuse le déploiement tant qu'elles manquent.",
        "EMAIL_HOST=",
        "EMAIL_PORT=587",
        "EMAIL_HOST_USER=",
        "EMAIL_HOST_PASSWORD=",
        "EMAIL_USE_TLS=true",
        f"DEFAULT_FROM_EMAIL={sender}",
        "",
        "# Fichiers : « local » (volume media, à sauvegarder) ou « s3 » (compléter les S3_*).",
        "FILE_STORAGE=local",
        "CSP_IMAGE_HOSTS=https://images.unsplash.com",
        "S3_ENDPOINT_URL=",
        "S3_REGION=",
        "S3_ACCESS_KEY_ID=",
        "S3_SECRET_ACCESS_KEY=",
        "S3_PUBLIC_BUCKET=",
        "S3_PRIVATE_BUCKET=",
        "S3_PUBLIC_DOMAIN=",
        "",
        "# Paiement en ligne : vides tant que D-04 n'est pas tranchée (paiement masqué et refusé).",
        "STRIPE_SECRET_KEY=",
        "STRIPE_WEBHOOK_SECRET=",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("env", choices=["staging", "production"])
    parser.add_argument("--domain", required=True, help="domaine principal, sans www ni https://")
    parser.add_argument("--output", type=Path, help="fichier produit (défaut : .env.coolify.<env>)")
    args = parser.parse_args(argv)

    domain = args.domain.strip().lower()
    if not DOMAIN_RE.match(domain) or domain.startswith(("www.", "staging.")):
        parser.error("domaine attendu sous la forme exemple.fr (sans www., staging. ni https://)")
    out = args.output or ROOT / f".env.coolify.{args.env}"
    if out.exists():
        print(f"{out} existe déjà : supprimez-le d'abord pour régénérer les secrets.", file=sys.stderr)
        return 1
    out.write_text(build(args.env, domain), encoding="utf-8", newline="\n")
    print(f"Écrit : {out}")
    print(f"À compléter : hôte PostgreSQL ({TODO}) et compte SMTP. Puis DEPLOYMENT.md, étapes 3 et 4.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
