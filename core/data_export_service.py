"""Logika offline podglądu pól, relacyjnego złączania (LEFT JOIN) i eksportu CSV."""
from __future__ import annotations

import csv
import io
import json
import re
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.config_service import REPO_ROOT
from tools.sp_automation.catalog import Catalog, FieldRecord, ListRecord
from tools.sp_automation.relations import _id, _row_lookup

EXPORT_FORMATS = ("xlsx", "parquet", "csv")
EXCEL_MAX_CELL_CHARS = 32767
_ILLEGAL_XML_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_EXCEL_SHEET_BAD_CHARS_RE = re.compile(r"[\[\]:*?/\\]")

DEFAULT_EXPORT_PRESETS_DIR = REPO_ROOT / "config" / "data_export_presets"
_SAFE_STEM_RE = re.compile(r"[^0-9A-Za-ząćęłńóśźżĄĆĘŁŃÓŚŹŻ_-]+")

COMPLEX_SEPARATOR = "###"
_COMPLEX_TYPES = {
    "url",
    "lookup",
    "lookupmulti",
    "user",
    "usermulti",
    "multichoice",
    "taxonomyfieldtype",
    "taxonomyfieldtypemulti",
}


@dataclass(frozen=True)
class FieldColumnInfo:
    """Metadane pola wybranej tabeli wyświetlane w podstronie Pobieranie danych."""

    list_key: str
    list_title: str
    internal_name: str
    title: str
    type_as_string: str
    is_complex: bool = False


@dataclass(frozen=True)
class SelectedCsvColumn:
    """Kolumna dodana przez użytkownika do formularza eksportu CSV."""

    list_key: str
    list_title: str
    internal_name: str
    field_title: str
    type_as_string: str

    @property
    def column_id(self) -> str:
        return f"{self.list_key}:{self.internal_name}"


@dataclass(frozen=True)
class CsvExportPreset:
    """Zapisana konfiguracja eksportu CSV (ustawienia i wybrane pola)."""

    name: str
    primary_list_key: str | None = None
    export_format: str = "xlsx"
    delimiter: str = ";"
    encoding: str = "utf-8-sig"
    preview_limit: int = 10
    active_list_key: str | None = None
    selected_columns: tuple[SelectedCsvColumn, ...] = ()


@dataclass(frozen=True)
class _JoinStep:
    from_list: str
    to_list: str
    owner_list: str
    field_internal_name: str
    reverse: bool


def format_field_value(value: Any, field_type: str = "") -> str:
    """Formatuje wartość pola (w tym pola złożone typu URL/Lookup/Multi) z separatorem '###'."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict):
        if "results" in value and isinstance(value["results"], list):
            return format_field_value(value["results"], field_type)
        if field_type.casefold() == "url" or ("Url" in value or "Description" in value):
            parts = [
                str(value[k]).strip()
                for k in ("Url", "Description")
                if value.get(k) not in (None, "")
            ]
            if parts:
                return COMPLEX_SEPARATOR.join(parts)
        parts = [
            format_field_value(v)
            for k, v in value.items()
            if k != "__metadata" and v not in (None, "")
        ]
        return COMPLEX_SEPARATOR.join(p for p in parts if p != "")
    if isinstance(value, list):
        parts = [format_field_value(item) for item in value]
        return COMPLEX_SEPARATOR.join(p for p in parts if p != "")
    return str(value)


def _extract_raw_field_value(row: dict[str, Any], field: FieldRecord) -> Any:
    """Pobiera wartość pola z wiersza JSON z uwzględnieniem wariantów kluczy Lookup."""
    for key in (field.internal_name, field.entity_property_name):
        if key and key in row:
            return row[key]
    for key in (
        f"{field.internal_name}Id",
        f"{field.entity_property_name}Id" if field.entity_property_name else "",
    ):
        if key and key in row:
            return row[key]
    return None


def get_list_fields(catalog: Catalog | None, list_key: str) -> list[FieldColumnInfo]:
    """Zwraca posortowaną listę dostępnych pól dla wskazanej listy w katalogu."""
    if catalog is None or not list_key:
        return []
    record = catalog.lists.get(list_key)
    if record is None:
        return []
    result = [
        FieldColumnInfo(
            list_key=list_key,
            list_title=record.title,
            internal_name=fld.internal_name,
            title=fld.title or fld.internal_name,
            type_as_string=fld.type_as_string or "Text",
            is_complex=fld.type_as_string.casefold() in _COMPLEX_TYPES,
        )
        for fld in record.fields.values()
    ]
    result.sort(key=lambda item: (item.title.casefold(), item.internal_name.casefold()))
    return result


def preview_list_fields_text(
    catalog: Catalog | None,
    list_key: str,
    limit: int = 10,
) -> tuple[list[dict[str, str]], int]:
    """Zwraca sformatowane tekstowo wartości pól dla pierwszych `limit` rekordów listy."""
    if catalog is None or not list_key:
        return [], 0
    record = catalog.lists.get(list_key)
    if record is None or record.rows is None:
        return [], 0
    safe_limit = max(1, int(limit))
    total = len(record.rows)
    preview_rows: list[dict[str, str]] = []
    for row in record.rows[:safe_limit]:
        formatted: dict[str, str] = {}
        for internal_name, fld in record.fields.items():
            raw = _extract_raw_field_value(row, fld)
            formatted[internal_name] = format_field_value(raw, fld.type_as_string)
        preview_rows.append(formatted)
    return preview_rows, total


def _index_rows_by_id(record: ListRecord | None) -> dict[int, dict[str, Any]]:
    if record is None or record.rows is None:
        return {}
    indexed: dict[int, dict[str, Any]] = {}
    for row in record.rows:
        row_id = _id(row.get("Id", row.get("ID")))
        if row_id is not None:
            indexed[row_id] = row
    return indexed


def _build_reverse_index(
    source_record: ListRecord | None,
    field: FieldRecord | None,
) -> dict[int, list[dict[str, Any]]]:
    rev: dict[int, list[dict[str, Any]]] = defaultdict(list)
    if source_record is None or source_record.rows is None or field is None:
        return rev
    for row in source_record.rows:
        status, ids = _row_lookup(row, field)
        if status == "populated":
            for target_id in ids:
                rev[target_id].append(row)
    return rev


def _find_join_path(
    relations: list[Any],
    primary_list_key: str,
    target_list_key: str,
) -> list[_JoinStep] | None:
    """Znajduje najkrótszą ścieżkę złączenia (forward lub reverse Lookup) z listy głównej."""
    if primary_list_key == target_list_key:
        return []
    adj: dict[str, list[_JoinStep]] = defaultdict(list)
    for edge in relations:
        if getattr(edge, "ignored_reason", ""):
            continue
        key = getattr(edge, "key", "")
        if ":" not in key:
            continue
        _, field_name = key.split(":", 1)
        src = edge.source
        dst = edge.target
        adj[src].append(_JoinStep(src, dst, src, field_name, reverse=False))
        adj[dst].append(_JoinStep(dst, src, src, field_name, reverse=True))

    queue: deque[tuple[str, list[_JoinStep]]] = deque([(primary_list_key, [])])
    visited = {primary_list_key}
    while queue:
        current, path = queue.popleft()
        for step in adj[current]:
            if step.to_list in visited:
                continue
            next_path = [*path, step]
            if step.to_list == target_list_key:
                return next_path
            visited.add(step.to_list)
            queue.append((step.to_list, next_path))
    return None


def _build_column_headers(columns: list[SelectedCsvColumn]) -> list[str]:
    base_labels = [f"{col.list_title}.{col.field_title}" for col in columns]
    counts: dict[str, int] = defaultdict(int)
    for label in base_labels:
        counts[label] += 1
    headers: list[str] = []
    for col, label in zip(columns, base_labels):
        if counts[label] > 1:
            headers.append(f"{label} [{col.internal_name}]")
        else:
            headers.append(label)
    return headers


def build_joined_csv_data(
    catalog: Catalog | None,
    relations: list[Any],
    primary_list_key: str,
    columns: list[SelectedCsvColumn],
    *,
    limit: int | None = None,
) -> tuple[list[str], list[list[str]], list[str]]:
    """Buduje nagłówki i wiersze CSV z relacyjnym złączeniem LEFT JOIN od listy głównej."""
    if not columns:
        return [], [], []
    headers = _build_column_headers(columns)
    warnings: list[str] = []
    if catalog is None or not primary_list_key:
        return headers, [], ["Brak wczytanego katalogu lub wybranej listy głównej."]

    primary_record = catalog.lists.get(primary_list_key)
    if primary_record is None or primary_record.rows is None:
        title = primary_record.title if primary_record else primary_list_key
        return headers, [], [f"Brak zrzutu danych (20_dane_*.json) dla listy głównej: {title}."]

    # Wyznacz ścieżki złączenia do każdej unikalnej listy występującej w wybranych kolumnach.
    paths_by_list: dict[str, list[_JoinStep] | None] = {primary_list_key: []}
    for col in columns:
        if col.list_key in paths_by_list:
            continue
        target_rec = catalog.lists.get(col.list_key)
        if target_rec is None or target_rec.rows is None:
            warnings.append(
                f"Brak zrzutu danych (20_dane_*.json) dla powiązanej listy: {col.list_title}."
            )
            paths_by_list[col.list_key] = None
            continue
        path = _find_join_path(relations, primary_list_key, col.list_key)
        if path is None:
            warnings.append(
                f"Brak ścieżki relacji Lookup z '{primary_record.title}' do '{col.list_title}' — wartości będą puste."
            )
        paths_by_list[col.list_key] = path

    # Przygotuj indeksy dla wszystkich kroków złączenia.
    by_id_cache: dict[str, dict[int, dict[str, Any]]] = {}
    rev_cache: dict[tuple[str, str], dict[int, list[dict[str, Any]]]] = {}
    for path in paths_by_list.values():
        if not path:
            continue
        for step in path:
            if not step.reverse and step.to_list not in by_id_cache:
                by_id_cache[step.to_list] = _index_rows_by_id(catalog.lists.get(step.to_list))
            elif step.reverse and (step.owner_list, step.field_internal_name) not in rev_cache:
                owner_rec = catalog.lists.get(step.owner_list)
                fld = owner_rec.fields.get(step.field_internal_name) if owner_rec else None
                rev_cache[(step.owner_list, step.field_internal_name)] = _build_reverse_index(owner_rec, fld)

    # Rozwiń wiersze przez LEFT JOIN wzdłuż aktywnych ścieżek.
    needed_steps: list[_JoinStep] = []
    seen_steps: set[tuple[str, str, str, bool]] = set()
    for path in paths_by_list.values():
        if not path:
            continue
        for step in path:
            sig = (step.from_list, step.to_list, step.field_internal_name, step.reverse)
            if sig not in seen_steps:
                seen_steps.add(sig)
                needed_steps.append(step)

    source_rows = primary_record.rows[:limit] if limit is not None else primary_record.rows
    joined_contexts: list[dict[str, dict[str, Any] | None]] = []

    for base_row in source_rows:
        contexts: list[dict[str, dict[str, Any] | None]] = [{primary_list_key: base_row}]
        for step in needed_steps:
            next_contexts: list[dict[str, dict[str, Any] | None]] = []
            owner_rec = catalog.lists.get(step.owner_list)
            fld = owner_rec.fields.get(step.field_internal_name) if owner_rec else None
            for ctx in contexts:
                parent_row = ctx.get(step.from_list)
                matched_rows: list[dict[str, Any]] = []
                if parent_row is not None and fld is not None:
                    if not step.reverse:
                        status, ids = _row_lookup(parent_row, fld)
                        if status == "populated":
                            target_idx = by_id_cache.get(step.to_list, {})
                            matched_rows = [target_idx[tid] for tid in ids if tid in target_idx]
                    else:
                        parent_id = _id(parent_row.get("Id", parent_row.get("ID")))
                        if parent_id is not None:
                            matched_rows = rev_cache.get(
                                (step.owner_list, step.field_internal_name), {}
                            ).get(parent_id, [])
                if matched_rows:
                    for m_row in matched_rows:
                        new_ctx = dict(ctx)
                        new_ctx[step.to_list] = m_row
                        next_contexts.append(new_ctx)
                else:
                    new_ctx = dict(ctx)
                    new_ctx[step.to_list] = None
                    next_contexts.append(new_ctx)
            contexts = next_contexts
        joined_contexts.extend(contexts)
        if limit is not None and len(joined_contexts) >= limit:
            joined_contexts = joined_contexts[:limit]
            break

    # Zbuduj finalne komórki CSV.
    result_rows: list[list[str]] = []
    for ctx in joined_contexts:
        out_row: list[str] = []
        for col in columns:
            row_data = ctx.get(col.list_key)
            if row_data is None:
                out_row.append("")
                continue
            list_rec = catalog.lists.get(col.list_key)
            fld = list_rec.fields.get(col.internal_name) if list_rec else None
            if fld is None:
                raw = row_data.get(col.internal_name)
                out_row.append(format_field_value(raw, col.type_as_string))
            else:
                raw = _extract_raw_field_value(row_data, fld)
                out_row.append(format_field_value(raw, fld.type_as_string))
        result_rows.append(out_row)

    return headers, result_rows, warnings


def render_csv_bytes(
    headers: list[str],
    rows: list[list[str]],
    *,
    delimiter: str = ";",
    encoding: str = "utf-8-sig",
) -> bytes:
    """Serializuje tabelę do bajtów CSV (domyślnie ';' oraz UTF-8 z BOM pod polski Excel)."""
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, delimiter=delimiter)
    writer.writerow(headers)
    writer.writerows(rows)
    return buf.getvalue().encode(encoding)


def _sanitize_excel_text(value: str) -> str:
    """Usuwa niedozwolone znaki sterujące XML, zachowując znaki nowej linii i tabulatory."""
    if not value:
        return ""
    return _ILLEGAL_XML_CHARS_RE.sub("", value)


def _sanitize_sheet_name(name: str) -> str:
    cleaned = _EXCEL_SHEET_BAD_CHARS_RE.sub("_", (name or "").strip()).strip("'")
    return (cleaned or "Dane")[:31]


def render_xlsx_bytes(
    headers: list[str],
    rows: list[list[str]],
    *,
    sheet_name: str = "Dane",
    warnings_out: list[str] | None = None,
) -> bytes:
    """Serializuje tabelę do pliku Excel (.xlsx) z obsługą wielowierszowych komórek."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = _sanitize_sheet_name(sheet_name)
    ws.freeze_panes = "A2"

    header_font = Font(bold=True)
    wrap_align = Alignment(vertical="top", wrap_text=True)
    truncated_cells = 0

    clean_headers = [_sanitize_excel_text(str(h))[:EXCEL_MAX_CELL_CHARS] for h in headers]
    if clean_headers:
        ws.append(clean_headers)
        for col_idx in range(1, len(clean_headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = header_font
            cell.alignment = Alignment(vertical="center")

    col_widths = [min(60, max(12, len(h) + 4)) for h in clean_headers]

    for row in rows:
        out_row: list[str] = []
        for idx in range(len(clean_headers)):
            raw_val = row[idx] if idx < len(row) else ""
            text = _sanitize_excel_text(str(raw_val))
            if len(text) > EXCEL_MAX_CELL_CHARS:
                suffix = "\n[OBCIĘTO >32767 znaków]"
                text = text[: EXCEL_MAX_CELL_CHARS - len(suffix)] + suffix
                truncated_cells += 1
            out_row.append(text)
            first_line = text.split("\n", 1)[0]
            col_widths[idx] = max(col_widths[idx], min(60, len(first_line) + 2))
        ws.append(out_row)
        row_num = ws.max_row
        for col_idx, text in enumerate(out_row, start=1):
            if "\n" in text:
                ws.cell(row=row_num, column=col_idx).alignment = wrap_align

    for col_idx, width in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    if clean_headers:
        ws.auto_filter.ref = ws.dimensions

    if truncated_cells and warnings_out is not None:
        warnings_out.append(
            f"Przycięto {truncated_cells} komórek przekraczających limit Excela (32 767 znaków). "
            "Dla pełnych długich tekstów użyj formatu Parquet (.parquet)."
        )

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _deduplicate_column_names(headers: list[str]) -> list[str]:
    """Zapewnia unikalne nazwy kolumn wymagane przez format Parquet / Power BI."""
    seen: dict[str, int] = {}
    unique: list[str] = []
    for raw in headers:
        base = str(raw) or "Kolumna"
        count = seen.get(base, 0) + 1
        seen[base] = count
        unique.append(base if count == 1 else f"{base} ({count})")
    return unique


def render_parquet_bytes(
    headers: list[str],
    rows: list[list[str]],
) -> bytes:
    """Serializuje tabelę do formatu Apache Parquet (bez limitu długości tekstu, idealny pod Power BI)."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    col_names = _deduplicate_column_names(headers)
    if not col_names:
        raise ValueError("Brak kolumn do zapisu w formacie Parquet.")

    arrays = [
        pa.array(
            [str(row[idx]) if idx < len(row) and row[idx] is not None else "" for row in rows],
            type=pa.string(),
        )
        for idx in range(len(col_names))
    ]
    table = pa.Table.from_arrays(arrays, names=col_names)
    buf = io.BytesIO()
    pq.write_table(table, buf, compression="snappy")
    return buf.getvalue()


def sanitize_preset_filename(name: str) -> str:
    """Zamienia nazwę konfiguracji na bezpieczną nazwę pliku (bez rozszerzenia)."""
    cleaned = _SAFE_STEM_RE.sub("_", name.strip()).strip("_.")
    if not cleaned:
        raise ValueError("Nazwa konfiguracji musi zawierać co najmniej jeden znak alfanumeryczny.")
    return cleaned


def list_export_presets(presets_dir: Path = DEFAULT_EXPORT_PRESETS_DIR) -> dict[str, str]:
    """Zwraca mapę {preset_id: nazwa_wyświetlana} posortowaną alfabetycznie po nazwie."""
    if not presets_dir.is_dir():
        return {}
    entries: list[tuple[str, str]] = []
    for path in sorted(presets_dir.glob("*.json")):
        display_name = path.stem
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("name"), str) and raw["name"].strip():
                display_name = raw["name"].strip()
        except (OSError, json.JSONDecodeError):
            pass
        entries.append((path.stem, display_name))
    entries.sort(key=lambda item: item[1].casefold())
    return dict(entries)


def save_export_preset(
    preset: CsvExportPreset,
    presets_dir: Path = DEFAULT_EXPORT_PRESETS_DIR,
) -> Path:
    """Zapisuje konfigurację eksportu CSV do pliku JSON i zwraca ścieżkę zapisu."""
    display_name = preset.name.strip()
    if not display_name:
        raise ValueError("Podaj nazwę konfiguracji.")
    stem = sanitize_preset_filename(display_name)
    presets_dir.mkdir(parents=True, exist_ok=True)
    target = presets_dir / f"{stem}.json"
    payload = {
        "version": 2,
        "name": display_name,
        "primary_list_key": preset.primary_list_key,
        "export_format": preset.export_format if preset.export_format in EXPORT_FORMATS else "xlsx",
        "delimiter": preset.delimiter,
        "encoding": preset.encoding,
        "preview_limit": int(preset.preview_limit),
        "active_list_key": preset.active_list_key,
        "selected_columns": [
            {
                "list_key": col.list_key,
                "list_title": col.list_title,
                "internal_name": col.internal_name,
                "field_title": col.field_title,
                "type_as_string": col.type_as_string,
            }
            for col in preset.selected_columns
        ],
    }
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def load_export_preset(
    preset_id: str,
    presets_dir: Path = DEFAULT_EXPORT_PRESETS_DIR,
) -> CsvExportPreset:
    """Wczytuje konfigurację eksportu CSV ze wskazanego pliku JSON."""
    stem = sanitize_preset_filename(preset_id)
    target = (presets_dir / f"{stem}.json").resolve()
    base = presets_dir.resolve()
    target.relative_to(base)
    if not target.is_file():
        raise FileNotFoundError(f"Nie znaleziono konfiguracji: {preset_id}")

    raw = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Nieprawidłowy format pliku konfiguracji.")

    cols: list[SelectedCsvColumn] = []
    for item in raw.get("selected_columns") or []:
        if not isinstance(item, dict):
            continue
        list_key = str(item.get("list_key") or "").strip()
        internal_name = str(item.get("internal_name") or "").strip()
        if not list_key or not internal_name:
            continue
        cols.append(
            SelectedCsvColumn(
                list_key=list_key,
                list_title=str(item.get("list_title") or list_key),
                internal_name=internal_name,
                field_title=str(item.get("field_title") or internal_name),
                type_as_string=str(item.get("type_as_string") or ""),
            )
        )

    raw_limit = raw.get("preview_limit", 10)
    try:
        limit = max(1, min(500, int(raw_limit)))
    except (TypeError, ValueError):
        limit = 10

    raw_format = str(raw.get("export_format") or "csv").strip().lower()
    export_format = raw_format if raw_format in EXPORT_FORMATS else "xlsx"

    return CsvExportPreset(
        name=str(raw.get("name") or stem).strip() or stem,
        primary_list_key=str(raw["primary_list_key"]) if raw.get("primary_list_key") else None,
        export_format=export_format,
        delimiter=str(raw.get("delimiter") or ";"),
        encoding=str(raw.get("encoding") or "utf-8-sig"),
        preview_limit=limit,
        active_list_key=str(raw["active_list_key"]) if raw.get("active_list_key") else None,
        selected_columns=tuple(cols),
    )
