"""Site public du lot 1 : catalogues, fiches, sélecteur, recherche, demande, pages légales (SPEC §5.13)."""

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.catalog import api as catalog
from apps.catalog.tests.fixtures import png_bytes, ready_vehicle, reference
from apps.content import api as content
from apps.crm.models import Inquiry
from apps.inventory import api as inventory
from apps.parts import api as parts
from apps.storefront.catalogue import SESSION_VEHICLE
from conftest import make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def boss(ctx_for):
    return ctx_for(make_staff("boss@example.test", "DIRECTION"))


@pytest.fixture
def shop(boss):
    ref = reference(boss)
    vehicle = ready_vehicle(boss, ref)
    inventory.adjust_stock(
        boss,
        product_id=vehicle.product_id,
        tracking="SERIAL",
        delta=1,
        reason="INITIAL",
        comment="Stock initial",
        unit_cost=Decimal("21000"),
    )
    catalog.publish_product(boss, product_id=vehicle.product_id)
    part = parts.create_part(
        boss, title="Plaquettes avant", category_id=ref["pleaf"].pk, list_price=Decimal("49.90"),
        data={"condition": "NEW", "brand_id": ref["brand"].pk}, references=[("OEM", "04465-0K240")],
    )  # fmt: skip
    catalog.add_image(boss, product_id=part.product_id, data=png_bytes(), alt_text="Plaquettes")
    parts.save_fitment(boss, part_id=part.pk, configuration_id=ref["conf"].pk, status="INDICATIVE")
    inventory.adjust_stock(
        boss,
        product_id=part.product_id,
        tracking="BULK",
        delta=12,
        reason="INITIAL",
        comment="Stock initial",
        unit_cost=Decimal("20"),
    )
    catalog.publish_product(boss, product_id=part.product_id)
    return {
        "ref": ref,
        "vehicle": vehicle,
        "part": part,
        "vproduct": catalog.get_product(vehicle.product_id),
        "pproduct": catalog.get_product(part.product_id),
    }


def test_vehicle_catalogue_filters_and_htmx_fragment(client, shop):
    page = client.get(reverse("storefront:vehicles"))
    html = page.content.decode()
    assert page.status_code == 200 and "Toyota Hilux 2.4 D-4D" in html and "Disponible" in html
    assert "28 900 €" in html
    none = client.get(reverse("storefront:vehicles"), {"carburant": "PETROL"})
    assert "Aucun véhicule ne correspond" in none.content.decode()
    fragment = client.get(
        reverse("storefront:vehicles"),
        {"prix_max": "30000", "tri": "prix-croissant"},
        headers={"HX-Request": "true"},
    )
    body = fragment.content.decode()
    assert "<html" not in body and 'id="resultats"' in body and "Hilux" in body
    assert (
        client.get(reverse("storefront:vehicles"), {"prix_min": "abc", "annee_min": "x"}).status_code == 200
    )


def test_vehicle_detail_hides_internal_data_and_publishes_schema(client, shop):
    product = shop["vproduct"]
    html = client.get(reverse("storefront:vehicle_detail", args=[product.slug])).content.decode()
    assert '"@type": "Vehicle"' in html and '"priceCurrency": "EUR"' in html
    assert "JTFDE626000123456" not in html  # VEH-06 : pas de VIN
    assert "GF-123-AB" not in html and "GF-•••-AB" in html
    assert "21000" not in html and "21 000" not in html  # coût d'achat jamais public
    assert "Demander une réservation" in html


def test_old_slug_redirects_permanently(client, shop, boss):
    product = shop["vproduct"]
    catalog.update_details(
        boss,
        product_id=product.id,
        expected_version=product.version,
        title=product.title,
        category_id=product.category_id,
        description="",
        tax_category=product.tax_category,
        slug="hilux-2018",
    )
    response = client.get(reverse("storefront:vehicle_detail", args=[product.slug]))
    assert response.status_code == 301 and response["Location"].endswith("/vehicules/hilux-2018/")


def test_unpublished_and_wrong_kind_are_404(client, shop, boss):
    assert client.get(reverse("storefront:vehicle_detail", args=[shop["pproduct"].slug])).status_code == 404
    catalog.unpublish_product(boss, product_id=shop["vproduct"].id, reason="test")
    assert client.get(reverse("storefront:vehicle_detail", args=[shop["vproduct"].slug])).status_code == 404


def test_vehicle_selector_filters_parts_and_is_remembered(client, shop):
    ref = shop["ref"]
    step = client.get(
        reverse("storefront:vehicle_selector"),
        {"make": ref["make"].pk, "model": ref["model"].pk, "year": 2018},
    )
    assert "2.4 D-4D 150 ch" in step.content.decode()
    response = client.get(reverse("storefront:parts"), {"vehicule": str(ref["conf"].pk)})
    assert response.status_code == 302 and client.session[SESSION_VEHICLE] == str(ref["conf"].pk)
    html = client.get(reverse("storefront:parts")).content.decode()
    assert "Toyota Hilux" in html and "Plaquettes avant" in html and "Indicative" in html
    detail = client.get(reverse("storefront:part_detail", args=[shop["pproduct"].slug])).content.decode()
    assert "à confirmer avec un conseiller" in detail  # PRT-06 : jamais présentée comme certaine
    client.get(reverse("storefront:parts"), {"vehicule": ""})
    assert SESSION_VEHICLE not in client.session


def test_part_availability_label_and_reference_filter(client, shop):
    html = client.get(reverse("storefront:parts"), {"oem": "044650K240", "dispo": "1"}).content.decode()
    assert "Plaquettes avant" in html and "En stock" in html and ">12<" not in html
    assert "Aucune pièce" in client.get(reverse("storefront:parts"), {"oem": "999999"}).content.decode()


def test_global_search_by_title_and_reference(client, shop):
    html = client.get(reverse("storefront:search"), {"q": "hilux"}).content.decode()
    assert "Toyota Hilux 2.4 D-4D" in html
    html = client.get(reverse("storefront:search"), {"q": "04465 0K240"}).content.decode()
    assert "Plaquettes avant" in html
    html = client.get(reverse("storefront:search"), {"q": "plaquete"}).content.decode()  # faute légère
    assert "Plaquettes avant" in html


def test_product_inquiry_creates_linked_inquiry(client, shop):
    product = shop["vproduct"]
    url = f"{reverse('storefront:inquiry')}?produit={product.sku}&type=RESERVATION_REQUEST"
    page = client.get(url)
    assert "Réserver ce véhicule" in page.content.decode()
    data = {
        "kind": "RESERVATION_REQUEST",
        "first_name": "Léa",
        "last_name": "Martin",
        "phone": "0694123456",
        "email": "lea@example.test",
        "message": "Disponible samedi ?",
        "consent": "on",
    }
    response = client.post(url, data, headers={"HX-Request": "true"})
    assert response.status_code == 200 and "Merci" in response.content.decode()
    inquiry = Inquiry.objects.get()
    assert (
        inquiry.kind == "RESERVATION_REQUEST"
        and inquiry.product_id == product.id
        and product.sku in inquiry.subject
    )


def test_reservation_not_offered_for_parts(client, shop):
    url = f"{reverse('storefront:inquiry')}?produit={shop['pproduct'].sku}"
    data = {
        "kind": "RESERVATION_REQUEST",
        "first_name": "L",
        "last_name": "M",
        "phone": "0694123456",
        "message": "x",
        "consent": "on",
    }
    assert client.post(url, data).status_code == 422


def test_legal_pages_show_only_published_versions(client, boss):
    assert "en cours de validation" in client.get(reverse("storefront:cgv")).content.decode()
    content.save_legal_draft(boss, kind="CGV", body="## Objet\nVente de véhicules.")
    content.publish_legal_draft(boss, kind="CGV")
    content.save_legal_draft(boss, kind="CGV", body="## Objet\nBrouillon non publié.")
    html = client.get(reverse("storefront:cgv")).content.decode()
    assert "<h2>Objet</h2>" in html and "Brouillon non publié" not in html


def test_sitemap_and_robots(client, shop):
    sitemap = client.get(reverse("storefront:sitemap")).content.decode()
    assert (
        f"/vehicules/{shop['vproduct'].slug}/" in sitemap and f"/pieces/{shop['pproduct'].slug}/" in sitemap
    )
    robots = client.get(reverse("storefront:robots")).content.decode()
    assert "Disallow: /gestion/" in robots and "Sitemap:" in robots


def test_robots_never_reveals_the_admin_path(client, settings):
    settings.ADMIN_URL = "chemin-secret-9f3a/"
    robots = client.get(reverse("storefront:robots")).content.decode()
    assert "chemin-secret-9f3a" not in robots


def test_home_shows_real_catalogue(client, shop):
    html = client.get(reverse("storefront:home")).content.decode()
    assert "Toyota Hilux 2.4 D-4D" in html and "Plaquettes avant" in html


def test_home_brand_cards_open_the_brand_catalogue_not_the_contact_form(client, shop):
    """Régression : les cartes de marque menaient au formulaire « Présenter mon projet »."""
    import re

    html = client.get(reverse("storefront:home")).content.decode()
    cards = re.findall(r'<a class="brand-card[^"]*" href="([^"]+)"', html)
    assert len(cards) == 4
    assert all(href.startswith(reverse("storefront:vehicles") + "?marque=") for href in cards)
    assert "?marque=mercedes-benz" in html and "Sur commande depuis la France" in html


def test_brand_catalogue_lists_the_brand_or_explains_it_is_on_order(client, shop, boss):
    from apps.autodata import api as autodata

    toyota = client.get(reverse("storefront:vehicles"), {"marque": "toyota"}).content.decode()
    assert "Toyota Hilux 2.4 D-4D" in toyota and "<h1" in toyota and ">Toyota</h1>" in toyota
    autodata.save_make(boss, name="Audi")
    audi = client.get(reverse("storefront:vehicles"), {"marque": "audi"}).content.decode()
    assert "Aucune Audi en ligne pour le moment" in audi and "Toyota Hilux" not in audi
    assert '<option value="audi" selected>Audi</option>' in audi
    bmw = client.get(reverse("storefront:vehicles"), {"marque": "bmw"}).content.decode()
    assert ">BMW</h1>" in bmw and "Aucune BMW en ligne" in bmw


def test_home_carousel_shows_price_and_see_more_link(client, shop):
    html = client.get(reverse("storefront:home")).content.decode()
    detail = reverse("storefront:vehicle_detail", args=[shop["vproduct"].slug])
    assert 'x-data="carousel"' in html and 'aria-roledescription="carrousel"' in html
    assert f'class="btn btn-ghost btn-sm carousel-more" href="{detail}"' in html
    assert '<span class="price-now">28\u202f900\xa0€</span>' in html  # prix sur la diapositive
    assert "Mettre en pause" not in html  # libellés posés par le script, aucun code inline (CSP)
