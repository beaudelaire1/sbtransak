"""Assemblage Factur-X : PDF/A-3 (rendu WeasyPrint) + XML CII joint sous le nom `factur-x.xml`.

Repris du studio :
1. le PDF source est produit par WeasyPrint en variante `pdf/a-3b` (profil de couleur sRGB, polices
   incorporées) ;
2. le XML est joint avec pikepdf, relation `AFRelationship = Alternative`, et inscrit dans le tableau
   `/AF` du catalogue (ISO 19005-3, clause 6.8) ;
3. les métadonnées XMP déclarent PDF/A-3 niveau B et le schéma d'extension Factur-X.

Différences avec le studio : aucune génération implicite du PDF (le PDF est toujours fourni par
l'appelant, déjà mis en page), métadonnées SB Transak, dates d'attachement et de métadonnées dérivées
de la date d'émission pour qu'un même document donne le même fichier, et toute erreur est remontée :
pas de PDF « à moitié Factur-X ».

Limite connue : la conformité PDF/A-3b stricte n'est pas certifiée sans un passage par veraPDF.
"""

from __future__ import annotations

from datetime import UTC, datetime, time
from io import BytesIO

from apps.einvoicing.builders.cii import DEFAULT_PROFILE, EInvoiceError

FACTURX_FILENAME = "factur-x.xml"
RELATIONSHIP = "Alternative"
CONFORMANCE_LEVELS = {
    "MINIMUM": "MINIMUM",
    "BASIC_WL": "BASIC WL",
    "BASIC": "BASIC",
    "EN16931": "EN 16931",
    "EXTENDED": "EXTENDED",
}
DOCUMENT_TITLES = {
    "380": "Facture",
    "381": "Avoir",
    "384": "Facture rectificative",
    "386": "Facture d'acompte",
}

_XMP_TEMPLATE = """<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
 <rdf:Description rdf:about=""
  xmlns:dc="http://purl.org/dc/elements/1.1/"
  xmlns:pdf="http://ns.adobe.com/pdf/1.3/"
  xmlns:xmp="http://ns.adobe.com/xap/1.0/"
  xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/"
  xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/"
  xmlns:pdfaExtension="http://www.aiim.org/pdfa/ns/extension/"
  xmlns:pdfaSchema="http://www.aiim.org/pdfa/ns/schema#"
  xmlns:pdfaProperty="http://www.aiim.org/pdfa/ns/property#"
  xmlns:fx="urn:factur-x:pdfa:CrossIndustryDocument:invoice:1p0#">
 <dc:format>application/pdf</dc:format>
 <dc:title><rdf:Alt><rdf:li xml:lang="x-default">{title}</rdf:li></rdf:Alt></dc:title>
 <dc:creator><rdf:Seq><rdf:li>{creator}</rdf:li></rdf:Seq></dc:creator>
 <dc:description><rdf:Alt><rdf:li xml:lang="x-default">{description}</rdf:li></rdf:Alt></dc:description>
 <pdf:Producer>{producer}</pdf:Producer>
 <xmp:CreatorTool>{creator}</xmp:CreatorTool>
 <xmp:CreateDate>{created_at}</xmp:CreateDate>
 <xmp:ModifyDate>{created_at}</xmp:ModifyDate>
 <xmpMM:DocumentID>uuid:{doc_uuid}</xmpMM:DocumentID>
 <pdfaid:part>3</pdfaid:part>
 <pdfaid:conformance>B</pdfaid:conformance>
 <fx:DocumentType>INVOICE</fx:DocumentType>
 <fx:DocumentFileName>{xml_filename}</fx:DocumentFileName>
 <fx:Version>1.0</fx:Version>
 <fx:ConformanceLevel>{conformance}</fx:ConformanceLevel>
 <pdfaExtension:schemas>
  <rdf:Bag>
  <rdf:li rdf:parseType="Resource">
   <pdfaSchema:schema>Factur-X PDFA Extension Schema</pdfaSchema:schema>
   <pdfaSchema:namespaceURI>urn:factur-x:pdfa:CrossIndustryDocument:invoice:1p0#</pdfaSchema:namespaceURI>
   <pdfaSchema:prefix>fx</pdfaSchema:prefix>
   <pdfaSchema:property>
   <rdf:Seq>
    <rdf:li rdf:parseType="Resource">
    <pdfaProperty:name>DocumentFileName</pdfaProperty:name>
    <pdfaProperty:valueType>Text</pdfaProperty:valueType>
    <pdfaProperty:category>external</pdfaProperty:category>
    <pdfaProperty:description>name of the embedded XML invoice file</pdfaProperty:description>
    </rdf:li>
    <rdf:li rdf:parseType="Resource">
    <pdfaProperty:name>DocumentType</pdfaProperty:name>
    <pdfaProperty:valueType>Text</pdfaProperty:valueType>
    <pdfaProperty:category>external</pdfaProperty:category>
    <pdfaProperty:description>INVOICE</pdfaProperty:description>
    </rdf:li>
    <rdf:li rdf:parseType="Resource">
    <pdfaProperty:name>Version</pdfaProperty:name>
    <pdfaProperty:valueType>Text</pdfaProperty:valueType>
    <pdfaProperty:category>external</pdfaProperty:category>
    <pdfaProperty:description>The actual version of the Factur-X XML schema</pdfaProperty:description>
    </rdf:li>
    <rdf:li rdf:parseType="Resource">
    <pdfaProperty:name>ConformanceLevel</pdfaProperty:name>
    <pdfaProperty:valueType>Text</pdfaProperty:valueType>
    <pdfaProperty:category>external</pdfaProperty:category>
    <pdfaProperty:description>The conformance level of the embedded XML invoice</pdfaProperty:description>
    </rdf:li>
   </rdf:Seq>
   </pdfaSchema:property>
  </rdf:li>
  </rdf:Bag>
 </pdfaExtension:schemas>
 </rdf:Description>
</rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>"""


def _xml_escape(value: str) -> str:
    return (
        (value or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


def embed_facturx(
    pdf_bytes: bytes,
    xml_bytes: bytes,
    *,
    number: str,
    type_code: str,
    issued_on,
    document_id: str,
    seller_name: str,
    profile: str | None = None,
) -> bytes:
    """PDF Factur-X : `pdf_bytes` (PDF/A-3b) avec `xml_bytes` joint et les métadonnées XMP Factur-X."""
    key = (profile or DEFAULT_PROFILE).upper()
    if key not in CONFORMANCE_LEVELS:
        raise EInvoiceError(f"Profil Factur-X inconnu : {profile}")
    import pikepdf  # chargé à l'usage : évite de l'initialiser à chaque démarrage

    stamp = datetime.combine(issued_on, time(0, 0), tzinfo=UTC)
    pdf_date = stamp.strftime("D:%Y%m%d%H%M%SZ")
    out = BytesIO()
    with pikepdf.open(BytesIO(pdf_bytes)) as pdf:
        spec = pikepdf.AttachedFileSpec(
            pdf,
            xml_bytes,
            description="Factur-X (XML CII EN 16931)",
            filename=FACTURX_FILENAME,
            mime_type="text/xml",
            creation_date=pdf_date,
            mod_date=pdf_date,
            relationship=pikepdf.Name(f"/{RELATIONSHIP}"),
        )
        pdf.attachments[FACTURX_FILENAME] = spec
        filespec = pdf.attachments[FACTURX_FILENAME].obj
        if not filespec.is_indirect:
            filespec = pdf.make_indirect(filespec)
        # ISO 19005-3 §6.8 : le fichier joint doit être associé au document (/AF du catalogue).
        pdf.Root.AF = pikepdf.Array([filespec])

        title = f"{DOCUMENT_TITLES.get(type_code, 'Facture')} {number}"
        xmp = _XMP_TEMPLATE.format(
            title=_xml_escape(title),
            creator=_xml_escape(seller_name or "SB Transak"),
            description=_xml_escape(f"Facture électronique EN 16931 ({CONFORMANCE_LEVELS[key]})"),
            producer="SB Transak · WeasyPrint et pikepdf",
            created_at=stamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
            doc_uuid=_xml_escape(document_id),
            xml_filename=FACTURX_FILENAME,
            conformance=CONFORMANCE_LEVELS[key],
        )
        stream = pdf.make_stream(xmp.encode("utf-8"))
        stream.Type = pikepdf.Name.Metadata
        stream.Subtype = pikepdf.Name.XML
        pdf.Root.Metadata = stream
        pdf.docinfo[pikepdf.Name.Title] = title
        pdf.docinfo[pikepdf.Name.Producer] = "SB Transak · WeasyPrint et pikepdf"
        pdf.docinfo[pikepdf.Name.CreationDate] = pdf_date
        pdf.docinfo[pikepdf.Name.ModDate] = pdf_date
        pdf.save(out, linearize=False, compress_streams=True, deterministic_id=True)
    return out.getvalue()


def extract_facturx_xml(pdf_bytes: bytes) -> bytes | None:
    """XML Factur-X joint au PDF, ou None."""
    import pikepdf

    with pikepdf.open(BytesIO(pdf_bytes)) as pdf:
        attachment = pdf.attachments.get(FACTURX_FILENAME)
        return attachment.get_file().read_bytes() if attachment is not None else None
