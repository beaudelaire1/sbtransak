"""Lecture et écriture des classeurs Excel (D-21) : limites, en-têtes, injection de formules."""

import io
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from openpyxl import Workbook, load_workbook

from apps.core import spreadsheets


def _xlsx(rows) -> bytes:
    wb = Workbook()
    for row in rows:
        wb.active.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_reads_xlsx_with_typed_cells_and_skips_empty_rows():
    raw = _xlsx(
        [
            ["Reference_Interne", "Prix", "Date"],
            ["P-1", 12.5, datetime(2026, 12, 5)],
            [None, None, None],
            ["P-2", 30, None],
        ]
    )
    rows = spreadsheets.read_table(raw, ("reference_interne", "prix", "date"), ("reference_interne",))
    assert rows == [
        {"reference_interne": "P-1", "prix": "12.5", "date": "2026-12-05"},
        {"reference_interne": "P-2", "prix": "30", "date": ""},
    ]


def test_reads_csv_with_semicolon_or_comma():
    assert spreadsheets.read_table(b"a;b\n1;2\n", ("a", "b")) == [{"a": "1", "b": "2"}]
    assert spreadsheets.read_table("a,b\né,2\n".encode("cp1252"), ("a", "b")) == [{"a": "é", "b": "2"}]


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (b"", "vide"),
        (b"a;iban\n1;2\n", "Colonnes inconnues : iban"),
        (b"b\n1\n", "Colonnes obligatoires absentes : a"),
        (b"PK\x03\x04pas un classeur", "illisible"),
    ],
)
def test_rejects_bad_files(raw, message):
    with pytest.raises(spreadsheets.SpreadsheetError, match=message):
        spreadsheets.read_table(raw, ("a", "b"), ("a",))


def test_rejects_oversized_and_zip_bomb(monkeypatch):
    with pytest.raises(spreadsheets.SpreadsheetError, match="volumineux"):
        spreadsheets.read_table(b"a\n" + b"1\n" * (spreadsheets.MAX_BYTES // 2 + 1), ("a",))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/bomb.xml", b"0" * (spreadsheets.MAX_UNZIPPED + 1))
    with pytest.raises(spreadsheets.SpreadsheetError, match="décompressé"):
        spreadsheets.read_table(out.getvalue(), ("a",))


def test_rejects_too_many_rows(monkeypatch):
    monkeypatch.setattr(spreadsheets, "MAX_ROWS", 3)
    with pytest.raises(spreadsheets.SpreadsheetError, match="Trop de lignes"):
        spreadsheets.read_table(b"a\n1\n2\n3\n4\n", ("a",))


def test_written_workbook_neutralises_formulas_and_keeps_types():
    raw = spreadsheets.workbook_bytes(
        [
            (
                "Feuille",
                ("texte", "montant", "jour", "horodatage"),
                [
                    [
                        '=HYPERLINK("http://x")',
                        Decimal("12.50"),
                        date(2026, 12, 5),
                        datetime(2026, 12, 5, 15, 0, tzinfo=UTC),
                    ],
                    ["+33 6", Decimal("-3"), None, None],
                ],
            )
        ]
    )
    ws = load_workbook(io.BytesIO(raw)).active
    assert ws["A2"].data_type == "s" and ws["A2"].value.startswith("=")
    assert ws["A3"].data_type == "s"
    assert ws["B2"].value == 12.5 and ws["B3"].value == -3
    assert ws["C2"].value.date() == date(2026, 12, 5)
    assert ws["D2"].value == datetime(2026, 12, 5, 12, 0)  # heure de Cayenne (UTC−3), sans fuseau
    assert ws.freeze_panes == "A2" and ws["A1"].font.bold
