"""La commande de démonstration charge un site exploitable, une seule fois, et jamais hors DEBUG."""

import pytest
from django.core.management import CommandError, call_command

from apps.catalog.models import Product
from apps.sales.models import Order

pytestmark = pytest.mark.django_db


def test_seed_demo_loads_once(settings):
    settings.DEBUG = True
    call_command("seed_demo")
    assert Product.objects.filter(status="PUBLISHED", kind="VEHICLE").count() == 6
    assert Product.objects.filter(status="PUBLISHED", kind="PART").count() == 12
    assert Order.objects.filter(status="CONFIRMED").count() == 1
    call_command("seed_demo")
    assert Product.objects.count() == 18


def test_seed_demo_refused_outside_debug(settings):
    settings.DEBUG = False
    with pytest.raises(CommandError):
        call_command("seed_demo")


def test_seed_demo_reuses_existing_reference(settings, ctx_for):
    from apps.autodata import api as autodata
    from conftest import make_staff

    settings.DEBUG = True
    autodata.save_make(ctx_for(make_staff("cat@example.test", "DIRECTION")), name="Toyota")
    call_command("seed_demo")
    assert len([m for m in autodata.makes() if m.name == "Toyota"]) == 1
