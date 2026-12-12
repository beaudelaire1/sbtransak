"""Assemblage Factur-X (repris de test_facturx_assembly du studio)."""

import io

import pikepdf
import pytest

from apps.einvoicing.builders.cii import EInvoiceError, build_cii_xml
from apps.einvoicing.builders.facturx import FACTURX_FILENAME, embed_facturx, extract_facturx_xml
from apps.einvoicing.conformity import check_invoice
from apps.einvoicing.services.issuance import build_facturx
from apps.einvoicing.tests.documents import document


def blank_pdf() -> bytes:
    pdf = pikepdf.Pdf.new()
    pdf.add_blank_page(page_size=(595, 842))
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


def assembled(**kw):
    doc = document(**kw)
    return doc, build_facturx(blank_pdf(), doc)


def test_xml_is_attached_under_canonical_name():
    doc, fx = assembled()
    assert extract_facturx_xml(fx.pdf) == fx.xml == build_cii_xml(doc)


def test_af_relationship_and_catalog_af():
    _, fx = assembled()
    with pikepdf.open(io.BytesIO(fx.pdf)) as pdf:
        spec = pdf.attachments[FACTURX_FILENAME].obj
        assert spec.AFRelationship == pikepdf.Name.Alternative
        assert len(pdf.Root.AF) == 1
        assert pdf.Root.AF[0].objgen == spec.objgen


def test_xmp_declares_pdfa3b_and_facturx_extension():
    _, fx = assembled()
    with pikepdf.open(io.BytesIO(fx.pdf)) as pdf:
        xmp = bytes(pdf.Root.Metadata.read_bytes()).decode("utf-8")
    assert "<pdfaid:part>3</pdfaid:part>" in xmp
    assert "<pdfaid:conformance>B</pdfaid:conformance>" in xmp
    assert "<fx:DocumentFileName>factur-x.xml</fx:DocumentFileName>" in xmp
    assert "<fx:ConformanceLevel>EN 16931</fx:ConformanceLevel>" in xmp
    assert "Trait" not in xmp and "TUS" not in xmp


def test_hash_covers_final_file_and_output_is_deterministic():
    import hashlib

    doc = document()
    first = build_facturx(blank_pdf(), doc)
    second = build_facturx(blank_pdf(), doc)
    assert first.sha256 == hashlib.sha256(first.pdf).hexdigest()
    assert first.pdf == second.pdf


def test_assembled_pdf_passes_conformity_checker():
    _, fx = assembled()
    report = check_invoice(fx.pdf, "FAC-2026-00001.pdf")
    assert report.format_detected == "facturx_pdf"
    assert report.is_conformant, [(c.code, c.detail) for c in report.checks if c.status == "fail"]


def test_inconsistent_document_produces_no_pdf():
    with pytest.raises(EInvoiceError):
        build_facturx(blank_pdf(), document(number=""))


def test_unknown_profile_is_refused():
    with pytest.raises(EInvoiceError):
        embed_facturx(
            blank_pdf(),
            b"<x/>",
            number="F",
            type_code="380",
            issued_on=document().issue_date,
            document_id="x",
            seller_name="SB",
            profile="AUTRE",
        )
