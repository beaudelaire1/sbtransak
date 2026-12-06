import io

import pytest
from django.db import transaction
from PIL import Image

from apps.core.errors import BusinessRuleViolation
from apps.core.files import clean_upload
from apps.core.sequences import next_number

pytestmark = pytest.mark.django_db


def test_sequence_is_gapless_even_after_rollback():
    with transaction.atomic():
        assert next_number("invoice", "2027") == 1
    with pytest.raises(RuntimeError), transaction.atomic():
        assert next_number("invoice", "2027") == 2
        raise RuntimeError("émission annulée")
    with transaction.atomic():
        assert next_number("invoice", "2027") == 2  # le numéro annulé est réutilisé : aucun trou
        assert next_number("invoice", "2028") == 1


def _jpeg_with_exif() -> bytes:
    img = Image.new("RGB", (40, 30), "gold")
    exif = Image.Exif()
    exif[0x010F] = "Appareil secret"
    out = io.BytesIO()
    img.save(out, format="JPEG", exif=exif.tobytes())
    return out.getvalue()


def test_upload_is_sniffed_reencoded_and_exif_stripped():
    data = _jpeg_with_exif()
    assert b"Appareil secret" in data
    clean = clean_upload(data, allowed={"image/jpeg"})
    assert clean.mime_type == "image/jpeg" and len(clean.sha256) == 64
    assert b"Appareil secret" not in clean.content


def test_upload_type_is_checked_by_signature_not_name():
    with pytest.raises(BusinessRuleViolation):
        clean_upload(b"MZ\x90\x00 executable", allowed={"image/jpeg", "application/pdf"})


def test_healthz_and_readyz(client):
    response = client.get("/healthz")
    assert response.status_code == 200 and response.json() == {"status": "ok"}
    assert len(response["X-Request-ID"]) >= 8
    assert client.get("/readyz").json() == {"status": "ok"}


def test_request_id_from_proxy_is_kept_only_when_allowed(client, settings):
    sent = client.get("/healthz", headers={"X-Request-ID": "trace-12345678"})
    assert sent["X-Request-ID"] != "trace-12345678"  # par défaut, le client ne choisit pas l'identifiant
    settings.ACCEPT_INCOMING_REQUEST_ID = True
    response = client.get("/healthz", headers={"X-Request-ID": "trace-12345678"})
    assert response["X-Request-ID"] == "trace-12345678"
