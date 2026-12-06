"""Gestion du lot 1 (SPEC §10.3, BO-01 à BO-03) : rendu des écrans, permissions, actions, import CSV."""

from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.catalog import api as catalog
from apps.catalog.tests.fixtures import ready_vehicle, reference
from apps.crm import api as crm
from apps.crm.models import FollowUp, Inquiry, Lead
from apps.inventory import api as inventory
from apps.parties.models import Party
from apps.parts import api as parts
from conftest import make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def boss_user():
    return make_staff("boss@example.test", "DIRECTION")


@pytest.fixture
def data(boss_user, ctx_for):
    boss = ctx_for(boss_user)
    ref = reference(boss)
    vehicle = ready_vehicle(boss, ref)
    part = parts.create_part(
        boss,
        title="Plaquettes avant",
        category_id=ref["pleaf"].pk,
        list_price=Decimal("49.90"),
        data={"condition": "NEW", "brand_id": ref["brand"].pk},
        references=[("OEM", "04465-0K240")],
    )
    inventory.adjust_stock(
        boss,
        product_id=part.product_id,
        tracking="BULK",
        delta=12,
        reason="INITIAL",
        comment="Stock initial",
        unit_cost=Decimal("20"),
    )
    party = Party.objects.create(first_name="Jo", last_name="Client", phone="+594694000000")
    inquiry = Inquiry.objects.create(
        kind="CONTACT", channel="WEB", party=party, message="Bonjour", subject="Hilux disponible ?"
    )
    lead = crm.convert_inquiry(
        boss, inquiry_id=inquiry.pk, title="Achat Hilux", estimated_value=Decimal("28000")
    )
    return {"ref": ref, "vehicle": vehicle, "part": part, "inquiry": inquiry, "lead": lead, "boss": boss}


def test_every_lot1_screen_renders_for_direction(client, boss_user, data):
    client.force_login(boss_user)
    count = inventory.open_count(
        data["boss"], label="Inventaire test", product_ids=[data["part"].product_id], scope={}
    )
    urls = [
        reverse("backoffice:dashboard"),
        reverse("backoffice:vehicles"),
        reverse("backoffice:vehicle_create"),
        reverse("backoffice:vehicle_detail", args=[data["vehicle"].pk]),
        reverse("backoffice:parts"),
        reverse("backoffice:part_create"),
        reverse("backoffice:part_detail", args=[data["part"].pk]),
        reverse("backoffice:fitments"),
        reverse("backoffice:catalogue"),
        reverse("backoffice:promotion_create"),
        reverse("backoffice:reference"),
        reverse("backoffice:stock"),
        reverse("backoffice:stock_product", args=[data["part"].product_id]),
        reverse("backoffice:allocations"),
        reverse("backoffice:counts"),
        reverse("backoffice:count_detail", args=[count.pk]),
        reverse("backoffice:inquiries"),
        reverse("backoffice:inquiry_detail", args=[data["inquiry"].pk]),
        reverse("backoffice:leads"),
        reverse("backoffice:lead_detail", args=[data["lead"].pk]),
        reverse("backoffice:follow_ups"),
        reverse("backoffice:content"),
        reverse("backoffice:legal_edit", args=["CGV"]),
        reverse("backoffice:import"),
        reverse("backoffice:import") + "?type=clients",
    ]
    for url in urls:
        response = client.get(url)
        assert response.status_code == 200, url
    nav = client.get(reverse("backoffice:dashboard")).content.decode()
    for label in ("Véhicules", "Pièces", "Stock", "Prospects", "Relances", "Contenus", "Imports Excel"):
        assert label in nav


def test_dashboard_shows_lot1_indicators(client, boss_user, data):
    client.force_login(boss_user)
    html = client.get(reverse("backoffice:dashboard")).content.decode()
    assert "Relances du jour" in html and "Pièces sous le seuil" in html
    assert "Pages légales jamais publiées" in html


def test_commercial_is_refused_catalogue_editing_and_content(client, commercial, data):
    client.force_login(commercial)
    assert client.get(reverse("backoffice:content")).status_code == 403
    assert client.get(reverse("backoffice:vehicle_create")).status_code == 403
    assert client.get(reverse("backoffice:counts")).status_code in (200, 403)
    response = client.post(
        reverse("backoffice:product_publication", args=[data["part"].product_id, "publier"])
    )
    assert response.status_code == 403
    assert catalog.get_product(data["part"].product_id).status != "PUBLISHED"


def test_commercial_does_not_see_inquiries_of_others(client, commercial, data):
    client.force_login(commercial)
    other = make_staff("other@example.test", "COMMERCIAL")
    Inquiry.objects.filter(pk=data["inquiry"].pk).update(assigned_to=other)
    Lead.objects.filter(pk=data["lead"].pk).update(assigned_to=other)
    assert client.get(reverse("backoffice:inquiry_detail", args=[data["inquiry"].pk])).status_code == 404
    assert client.get(reverse("backoffice:lead_detail", args=[data["lead"].pk])).status_code == 404


def test_lead_follow_up_cycle_from_screens(client, boss_user, data):
    client.force_login(boss_user)
    lead = data["lead"]
    response = client.post(
        reverse("backoffice:lead_action", args=[lead.pk, "relance"]),
        {"due_at": "2030-01-10T09:00", "notes": "Rappeler pour l'essai"},
    )
    assert response.status_code == 302
    fu = FollowUp.objects.get(lead=lead)
    assert "Rappeler pour l" in client.get(reverse("backoffice:follow_ups")).content.decode()
    client.post(reverse("backoffice:follow_up_action", args=[fu.pk, "faite"]))
    fu.refresh_from_db()
    assert fu.status == "DONE"
    client.post(reverse("backoffice:lead_action", args=[lead.pk, "perdu"]), {"reason": "Budget"})
    assert Lead.objects.get(pk=lead.pk).status == "LOST"


def test_count_shows_variance(client, boss_user, data):
    client.force_login(boss_user)
    count = inventory.open_count(
        data["boss"], label="Inventaire", product_ids=[data["part"].product_id], scope={}
    )
    line = count.lines.get()
    client.post(
        reverse("backoffice:count_detail", args=[count.pk]), {f"line-{line.pk}": "10", "action": "save"}
    )
    html = client.get(reverse("backoffice:count_detail", args=[count.pk])).content.decode()
    assert ">-2<" in html


def test_legal_draft_cannot_be_published_while_incomplete(client, boss_user):
    client.force_login(boss_user)
    response = client.post(reverse("backoffice:legal_edit", args=["CGV"]), {"action": "publish"})
    assert response.status_code == 302
    from apps.content import api as content

    assert content.current_legal("CGV") is None


def _csv(text: str) -> SimpleUploadedFile:
    return SimpleUploadedFile("import.csv", text.encode("utf-8"), content_type="text/csv")


PARTS_CSV = (
    "reference_interne;titre;etat;prix;categorie;references_oem;quantite;cout_unitaire\n"
    "IMP-001;Filtre à huile;neuf;12,50;{cat};90915-YZZD4;5;6\n"
    "IMP-002;Disque;cassé;30;;;;\n"
    ";Rétroviseur;occasion;;;;;\n"
)


def test_parts_import_simulation_then_real(client, boss_user, data):
    client.force_login(boss_user)
    cat = data["ref"]["pleaf"].slug
    sim = client.post(
        reverse("backoffice:import"),
        {"kind": "parts", "mode": "simulation", "file": _csv(PARTS_CSV.format(cat=cat))},
    )
    html = sim.content.decode()
    assert (
        sim.status_code == 200
        and "Simulation" in html
        and "État inconnu" in html
        and "Valeur manquante : prix" in html
    )
    assert catalog.product_id_by_sku("IMP-001", public_only=False) is None  # rien d'enregistré
    real = client.post(
        reverse("backoffice:import"),
        {"kind": "parts", "mode": "import", "file": _csv(PARTS_CSV.format(cat=cat))},
    )
    assert real.status_code == 200
    pid = catalog.product_id_by_sku("IMP-001", public_only=False)
    assert pid is not None and inventory.availability_for([pid])[pid].on_hand == 5
    again = client.post(
        reverse("backoffice:import"),
        {"kind": "parts", "mode": "import", "file": _csv(PARTS_CSV.format(cat=cat))},
    )
    assert "déjà présente" in again.content.decode()


def test_clients_import_deduplicates(client, boss_user, data):
    client.force_login(boss_user)
    text = (
        "prenom,nom,email,telephone\n"
        "Anne,Martin,anne@example.test,0694 11 22 33\n"
        "Jo,Client,,0694 00 00 00\n"
        "X,Y,,\n"
    )
    response = client.post(
        reverse("backoffice:import"), {"kind": "clients", "mode": "import", "file": _csv(text)}
    )
    html = response.content.decode()
    assert "Déjà connu" in html and "e-mail ou un téléphone est obligatoire" in html
    assert Party.objects.filter(email="anne@example.test", phone="+594694112233").count() == 1
    assert Party.objects.filter(phone="+594694000000").count() == 1


def test_import_rejects_unknown_columns_and_unauthorized_users(client, boss_user, commercial):
    client.force_login(boss_user)
    response = client.post(
        reverse("backoffice:import"),
        {"kind": "clients", "mode": "simulation", "file": _csv("nom;iban\nA;FR76\n")},
    )
    assert response.status_code == 422 and "Colonnes inconnues : iban" in response.content.decode()
    preparer = make_staff("prep@example.test", "PREPARATEUR")
    client.force_login(preparer)
    assert client.get(reverse("backoffice:import")).status_code == 403
