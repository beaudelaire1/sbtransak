"""Crée ou met à jour un collaborateur avec un ou plusieurs rôles.

Exemple : manage.py create_staff direction@exemple.fr --role DIRECTION --ref DIR-001
Le mot de passe est demandé de façon interactive, ou lu dans STAFF_PASSWORD.
"""

import getpass
import os

from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.identity.domain.roles import Role
from apps.identity.models import StaffProfile, User


class Command(BaseCommand):
    help = "Crée un collaborateur (profil actif) et lui attribue des rôles."

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("--role", action="append", required=True, choices=Role.values)
        parser.add_argument("--ref", required=True, help="Matricule unique")
        parser.add_argument("--first-name", default="")
        parser.add_argument("--last-name", default="")

    @transaction.atomic
    def handle(self, email, role, ref, first_name, last_name, **options):
        email = email.strip().lower()
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            password = os.environ.get("STAFF_PASSWORD") or getpass.getpass("Mot de passe : ")
            if len(password) < 12:
                raise CommandError("Mot de passe de 12 caractères au moins.")
            user = User.objects.create_user(email, password, first_name=first_name, last_name=last_name)
        is_super = Role.SUPER_ADMIN in role
        user.is_superuser = user.is_staff = is_super
        user.save(update_fields=["is_superuser", "is_staff"])
        StaffProfile.objects.update_or_create(
            user=user, defaults={"employee_reference": ref, "is_active": True}
        )
        user.groups.set(Group.objects.filter(name__in=role))
        from allauth.account.models import EmailAddress

        EmailAddress.objects.update_or_create(
            user=user, email=email, defaults={"verified": True, "primary": True}
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"{email} : rôles {', '.join(role)}. La double authentification sera exigée à la première "
                "connexion à /gestion/."
            )
        )
