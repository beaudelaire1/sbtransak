"""Tableurs : lecture d'un fichier Excel (.xlsx) ou CSV, écriture d'un classeur Excel.

Lecture
- `.xlsx` reconnu à sa signature (archive ZIP), sinon CSV (UTF-8 avec ou sans BOM, ou Windows-1252 ;
  séparateur « ; » ou « , »).
- Garde-fous : taille du fichier, taille décompressée de l'archive (bombe ZIP), nombre de lignes.
  openpyxl lit le XML par defusedxml (dépendance installée), ce qui bloque les entités externes.
- Les cellules sont rendues en texte, comme dans un CSV : nombres sans « .0 » parasite, dates ISO.

Écriture
- Ligne d'en-tête en gras, figée, filtre automatique, largeurs de colonnes ajustées.
- Aucune formule n'est jamais écrite : un texte qui commence par « = », « + », « - », « @ », une
  tabulation ou un retour chariot est stocké comme texte (OWASP « CSV injection »). En CSV, où rien ne
  distingue un texte d'une formule, ce texte est précédé d'une apostrophe (`csv_text`).
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from decimal import Decimal

from django.http import HttpResponse

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_BYTES = 5 * 1024 * 1024
MAX_UNZIPPED = 60 * 1024 * 1024
MAX_ROWS = 5000
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")  # OWASP « CSV injection »


class SpreadsheetError(ValueError):
    """Fichier illisible ou hors limites ; le message s'affiche tel quel à l'utilisateur."""


# --- Lecture -----------------------------------------------------------------------------------


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, float):
        return format(Decimal(repr(value)).normalize(), "f") if value != int(value) else str(int(value))
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == datetime.min.time() else value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _read_xlsx(raw: bytes) -> list[list[str]]:
    from openpyxl import load_workbook

    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if sum(info.file_size for info in archive.infolist()) > MAX_UNZIPPED:
                raise SpreadsheetError("Classeur trop volumineux une fois décompressé.")
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except SpreadsheetError:
        raise
    except Exception as exc:  # fichier corrompu, chiffré, ou au mauvais format
        raise SpreadsheetError("Classeur Excel illisible : enregistrez-le au format .xlsx.") from exc
    try:
        sheet = workbook.worksheets[0]
        rows = []
        for values in sheet.iter_rows(values_only=True):
            if len(rows) > MAX_ROWS + 1:
                break
            rows.append([_cell_text(v) for v in values])
    finally:
        workbook.close()
    return rows


def _read_csv(raw: bytes) -> list[list[str]]:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    first = text.split("\n", 1)[0]
    delimiter = ";" if first.count(";") >= first.count(",") else ","
    return [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), delimiter=delimiter)]


def read_table(raw: bytes, columns: Iterable[str], required: Iterable[str] = ()) -> list[dict[str, str]]:
    """Première feuille (ou CSV) → lignes {colonne: texte}. En-têtes insensibles à la casse.

    Les lignes entièrement vides sont ignorées. Une colonne inconnue est refusée, pour qu'une faute
    de frappe dans un en-tête ne fasse pas perdre silencieusement une donnée.
    """
    if not raw:
        raise SpreadsheetError("Le fichier est vide.")
    if len(raw) > MAX_BYTES:
        raise SpreadsheetError("Fichier trop volumineux (5 Mo au plus).")
    table = _read_xlsx(raw) if raw[:4] == b"PK\x03\x04" else _read_csv(raw)
    while table and not any(table[0]):
        table.pop(0)
    if not table:
        raise SpreadsheetError("Aucune ligne d'en-tête trouvée.")
    columns, headers = tuple(columns), [h.strip().lower() for h in table[0]]
    while headers and not headers[-1]:
        headers.pop()
    missing = [c for c in required if c not in headers]
    if missing:
        raise SpreadsheetError(f"Colonnes obligatoires absentes : {', '.join(missing)}.")
    unknown = [h for h in headers if h and h not in columns]
    if unknown:
        raise SpreadsheetError(
            f"Colonnes inconnues : {', '.join(unknown)}. Colonnes acceptées : {', '.join(columns)}."
        )
    rows = []
    for values in table[1:]:
        if not any(values):
            continue
        rows.append({h: (values[i] if i < len(values) else "") for i, h in enumerate(headers) if h})
    if len(rows) > MAX_ROWS:
        raise SpreadsheetError(f"Trop de lignes ({len(rows)}). Découpez le fichier par {MAX_ROWS} lignes.")
    return rows


# --- Écriture ----------------------------------------------------------------------------------


def _safe(value):
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return value, True
    if isinstance(value, datetime) and value.tzinfo is not None:
        from apps.core.time import BUSINESS_TZ

        return value.astimezone(BUSINESS_TZ).replace(tzinfo=None), False
    return value, False


def csv_text(value: str) -> str:
    """Cellule de texte d'un CSV : neutralisée si un tableur pouvait la lire comme une formule.

    À n'appliquer qu'aux textes libres (noms, références) : un montant négatif reste un nombre.
    """
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def workbook_bytes(sheets: Sequence[tuple[str, Sequence[str], Iterable[Sequence]]]) -> bytes:
    """Classeur à une ou plusieurs feuilles : [(titre, en-têtes, lignes)]."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    for title, header, rows in sheets:
        ws = wb.create_sheet(title=title[:31])
        ws.append(list(header))
        for cell in ws[1]:
            cell.font = Font(bold=True, color="07080A")
            cell.fill = PatternFill("solid", fgColor="D6A53A")
            cell.alignment = Alignment(vertical="center")
        widths = [len(str(h)) for h in header]
        for r, row in enumerate(rows, start=2):
            for c, raw_value in enumerate(row, start=1):
                value, as_text = _safe(raw_value)
                cell = ws.cell(row=r, column=c, value=value)
                if as_text:
                    cell.data_type = "s"
                elif isinstance(value, Decimal):
                    cell.number_format = "#,##0.00"
                elif isinstance(value, datetime):
                    cell.number_format = "dd/mm/yyyy hh:mm"
                elif isinstance(value, date):
                    cell.number_format = "dd/mm/yyyy"
                if c <= len(widths):
                    widths[c - 1] = max(widths[c - 1], min(len(str(value or "")), 60))
        for i, width in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = width + 3
        ws.freeze_panes = "A2"
        if ws.max_row > 1:
            ws.auto_filter.ref = ws.dimensions
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def xlsx_response(
    filename: str, sheets: Sequence[tuple[str, Sequence[str], Iterable[Sequence]]]
) -> HttpResponse:
    response = HttpResponse(workbook_bytes(sheets), content_type=XLSX_TYPE)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
