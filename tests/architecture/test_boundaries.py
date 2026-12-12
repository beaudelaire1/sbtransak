"""Tests d'architecture (ARCHITECTURE.md §3.2 et §10). Complètent import-linter.

R2 : un module n'importe d'un autre module que sa façade `api.py` (core excepté).
R3 : le graphe des dépendances respecte ARCHITECTURE.md §4.2 ; clés étrangères déclarées par chaîne.
R5 : aucun récepteur de signal Django hors de core.
R7 : aucun champ float.
M4 : `status` n'est modifié que par `transition_to()`.
"""

import ast
from pathlib import Path

import pytest
from django.apps import apps as django_apps
from django.db import models

ROOT = Path(__file__).resolve().parents[2] / "apps"
MODULES = sorted(p.name for p in ROOT.iterdir() if p.is_dir() and (p / "apps.py").exists())
COMPOSITION = {"storefront", "account", "backoffice"}

# Dépendances directes autorisées (ARCHITECTURE.md §4.2). Les transitives le sont aussi.
# Complément (DECISIONS.md) : les modules de composition account et backoffice lisent aussi notifications
# (centre de notifications, SPEC §10.2 et §10.3). Aucun cycle : notifications est en couche 6.
# Complément (DECISIONS.md, 2026-12-12) : einvoicing, facture électronique, ne dépend que de core ;
# billing lui transmet un document figé.
DIRECT = {
    "core": set(),
    "identity": {"core"},
    "einvoicing": {"core"},
    "parties": {"identity"},
    "autodata": {"core"},
    "content": {"core"},
    "catalog": {"autodata"},
    "vehicles": {"catalog"},
    "parts": {"catalog"},
    "inventory": {"catalog"},
    "procurement": {"inventory", "parts", "parties"},
    "registry": {"parties", "catalog"},
    "crm": {"parties", "catalog"},
    "sales": {"inventory", "parties", "vehicles", "crm", "content"},
    "billing": {"sales", "einvoicing"},
    "notifications": {"billing"},
    "reporting": {"billing", "procurement"},
    "storefront": {"reporting"},
    "account": {"billing", "notifications"},
    "backoffice": {"reporting", "registry", "notifications"},
}


def closure(module: str) -> set[str]:
    seen: set[str] = set()
    stack = list(DIRECT[module])
    while stack:
        m = stack.pop()
        if m not in seen:
            seen.add(m)
            stack.extend(DIRECT[m])
    return seen


def python_files(module: str, *, include_tests: bool = True):
    for path in (ROOT / module).rglob("*.py"):
        if "migrations" in path.parts or (not include_tests and "tests" in path.parts):
            continue
        yield path


def imports_of(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found += [f"{node.module}.{a.name}" for a in node.names]
    return [name for name in found if name.startswith("apps.")]


def test_module_list_matches_architecture():
    assert set(MODULES) == set(DIRECT)


@pytest.mark.parametrize("module", MODULES)
def test_module_anatomy(module):
    base = ROOT / module
    required = [
        "api.py",
        "apps.py",
        "web/urls.py",
        "tests",
        f"templates/{module}" if module != "account" else "templates/customer_account",
    ]
    if module not in COMPOSITION:
        required += [
            "domain",
            "models",
            "services",
            "selectors",
            "events.py",
            "handlers.py",
            "policies.py",
            "forms",
            "admin.py",
            "tasks.py",
            "migrations",
        ]
    missing = [r for r in required if not (base / r).exists()]
    assert not missing, f"{module} : éléments manquants {missing}"


@pytest.mark.parametrize("module", MODULES)
def test_r2_r3_only_facades_of_allowed_modules(module):
    allowed = closure(module)
    errors = []
    # Les tests peuvent inspecter les tables des autres modules pour vérifier un effet.
    for path in python_files(module, include_tests=False):
        for name in imports_of(path):
            parts = name.split(".")
            if len(parts) < 2 or parts[1] == module:
                continue
            target = parts[1]
            if target not in DIRECT:
                continue
            if target not in allowed:
                errors.append(f"{path.relative_to(ROOT)} : dépendance interdite vers {target}")
            elif target != "core" and not (len(parts) >= 3 and parts[2] == "api"):
                errors.append(f"{path.relative_to(ROOT)} : importe {name} au lieu de apps.{target}.api")
    assert not errors, "\n".join(errors)


def test_r5_no_signal_receivers_outside_core():
    offenders = []
    for module in MODULES:
        if module == "core":
            continue
        for path in python_files(module):
            text = path.read_text(encoding="utf-8")
            if "@receiver" in text or ".connect(" in text:
                offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, offenders


def project_models():
    return [m for m in django_apps.get_models() if m.__module__.startswith("apps.")]


def test_r7_no_float_fields():
    floats = [
        f"{m.__name__}.{f.name}"
        for m in project_models()
        for f in m._meta.fields
        if isinstance(f, models.FloatField)
    ]
    assert not floats, floats


def test_primary_keys_are_uuid():
    bad = [m.__name__ for m in project_models() if not isinstance(m._meta.pk, models.UUIDField)]
    assert not bad, bad


def test_status_columns_are_bounded_by_check_constraint():
    missing = []
    for m in project_models():
        names = {f.name for f in m._meta.fields}
        if "status" in names:
            checks = [
                c
                for c in m._meta.constraints
                if isinstance(c, models.CheckConstraint) and "status" in str(c.condition)
            ]
            if not checks:
                missing.append(m.__name__)
    assert not missing, missing


def test_r3_foreign_keys_declared_by_string():
    errors = []
    for module in MODULES:
        for path in (ROOT / module).glob("models/*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, "attr", "") in (
                    "ForeignKey",
                    "OneToOneField",
                    "ManyToManyField",
                ):
                    first = node.args[0] if node.args else None
                    ok = isinstance(first, ast.Constant) or (
                        isinstance(first, ast.Attribute) and first.attr == "AUTH_USER_MODEL"
                    )
                    # Une clé vers un modèle du même fichier (historique de statut) est tolérée.
                    if not ok and isinstance(first, ast.Name):
                        ok = any(isinstance(n, ast.ClassDef) and n.name == first.id for n in tree.body)
                    if not ok:
                        errors.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not errors, errors


def test_status_is_only_assigned_by_transition_to():
    errors = []
    for module in MODULES:
        for path in python_files(module):
            if path.name == "fsm.py" or "tests" in path.parts:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                targets = (
                    node.targets
                    if isinstance(node, ast.Assign)
                    else [node.target]
                    if isinstance(node, ast.AugAssign | ast.AnnAssign)
                    else []
                )
                for t in targets:
                    if (
                        isinstance(t, ast.Attribute)
                        and t.attr == "status"
                        and not (isinstance(t.value, ast.Name) and t.value.id == "message")
                    ):
                        errors.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not errors, errors
