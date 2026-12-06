"""Synchronisation des groupes de rôles, appelée par les migrations de données.

Chaque module attribue ses propres permissions aux rôles dans sa migration :
`sync_role_permissions(apps, ["crm"])`. La matrice vit dans `domain/roles.py`.
"""

from django.contrib.auth.management import create_permissions

from apps.identity.domain.roles import ROLE_PERMISSIONS, Role


def sync_role_permissions(apps, app_labels: list[str]) -> None:
    for label in app_labels:
        app_config = apps.get_app_config(label)
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    for role in Role:
        group, _ = Group.objects.get_or_create(name=role.value)
        wanted = {c for c in ROLE_PERMISSIONS[role] if c.split(".")[0] in app_labels}
        current = group.permissions.filter(content_type__app_label__in=app_labels)
        for perm in current:
            if f"{perm.content_type.app_label}.{perm.codename}" not in wanted:
                group.permissions.remove(perm)
        for code in sorted(wanted):
            app_label, codename = code.split(".")
            perm = Permission.objects.filter(content_type__app_label=app_label, codename=codename).first()
            if perm is None:
                # Permission créée par une migration ultérieure de son module :
                # la migration de rôles de ce module la rattachera.
                continue
            group.permissions.add(perm)
