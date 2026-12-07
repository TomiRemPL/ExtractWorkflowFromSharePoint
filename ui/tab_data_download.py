"""Zakładka 3.3: Pobieranie danych (eksport offline do XLSX, Parquet i CSV na podstawie relacji)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from nicegui import ui

from core.automation_service import ListItemView
from core.data_export_service import (
    DEFAULT_EXPORT_PRESETS_DIR,
    EXPORT_FORMATS,
    CsvExportPreset,
    FieldColumnInfo,
    SelectedCsvColumn,
    build_joined_csv_data,
    get_list_fields,
    list_export_presets,
    load_export_preset,
    preview_list_fields_text,
    render_csv_bytes,
    render_parquet_bytes,
    render_xlsx_bytes,
    save_export_preset,
)
from ui.state import AppState, RelationsViewState
from ui.tab_relations import build_relations_mermaid, relations_legend


def _format_text_preview(records: list[dict[str, str]]) -> str:
    """Formatuje listę rekordów do czytelnego podglądu tekstowego."""
    if not records:
        return "Brak rekordów w lokalnym zrzucie (20_dane_*.json) dla wybranej listy."
    blocks: list[str] = []
    for idx, rec in enumerate(records, start=1):
        lines = [f"[Rekord #{idx}]"]
        for field_name, value in rec.items():
            lines.append(f"  {field_name}: {value}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _extract_row_dict(args: Any) -> dict[str, Any] | None:
    """Wyciąga słownik wiersza z argumentów zdarzenia Quasar q-table (rowClick / rowDblclick)."""
    if isinstance(args, list) and len(args) >= 2 and isinstance(args[1], dict):
        return args[1]
    if isinstance(args, dict):
        return args
    return None


def _build_relations_mermaid_code(view: RelationsViewState | None) -> str:
    """Buduje kod diagramu Mermaid dla aktywnego widoku relacji."""
    if not view or not view.visible_lists:
        return 'flowchart LR\n  empty["Brak zaznaczonych tabel w zakładce Relacje offline"]'
    return build_relations_mermaid(
        view.visible_lists,
        view.visible_edges,
        highlighted_keys=view.selected_keys,
    )


def build_relations_map_page(state: AppState) -> None:
    """Buduje osobne okno przeglądarki (/relations-map) z interaktywną mapą powiązań tabel."""
    ui.page_title("Mapa powiązań tabel — DORA")
    ui.colors(primary="#1d4ed8", secondary="#475569", accent="#2563eb")
    ui.query("body").classes("bg-slate-50 text-slate-800 m-0 p-0")

    local_map: dict[str, Any] = {
        "zoom": 100,
        "mermaid_code": _build_relations_mermaid_code(state.relations_view),
    }

    with ui.column().classes("w-screen h-screen flex flex-col bg-slate-50 gap-0 p-0"):
        with ui.row().classes(
            "w-full items-center justify-between bg-slate-200/80 border-b border-slate-300 px-4 py-2 gap-2"
        ):
            with ui.row().classes("items-center gap-2"):
                ui.icon("account_tree").classes("text-blue-700 text-lg")
                ui.label("Mapa powiązań tabel (Mermaid)").classes("text-sm font-semibold text-slate-800")
            with ui.row().classes("items-center gap-1"):
                zoom_label = ui.label("100%").classes("text-xs text-slate-600 w-10 text-center")

                def _set_zoom(new_zoom: int) -> None:
                    z = max(50, min(250, new_zoom))
                    local_map["zoom"] = z
                    zoom_label.text = f"{z}%"
                    map_zoom_wrap.style(f"width: {z}%; min-width: {int(720 * z / 100)}px;")

                ui.button(icon="zoom_out", on_click=lambda: _set_zoom(local_map["zoom"] - 25)).props(
                    "outline color=primary size=xs"
                ).tooltip("Pomniejsz")
                ui.button("100%", on_click=lambda: _set_zoom(100)).props(
                    "outline color=primary size=xs"
                )
                ui.button(icon="zoom_in", on_click=lambda: _set_zoom(local_map["zoom"] + 25)).props(
                    "outline color=primary size=xs"
                ).tooltip("Powiększ")
                ui.button("Zamknij", icon="close").props("unelevated color=primary size=xs").on(
                    "click",
                    js_handler="() => window.close()",
                )

        with ui.scroll_area().classes("w-full flex-1 bg-white p-4"):
            relations_legend()
            with ui.column().style("width: 100%; min-width: 720px;") as map_zoom_wrap:
                mermaid_view = ui.mermaid(local_map["mermaid_code"]).classes("w-full")

    def _on_relations_update(view: RelationsViewState | None) -> None:
        code = _build_relations_mermaid_code(view)
        local_map["mermaid_code"] = code
        mermaid_view.set_content(code)

    state.on_relations_change(_on_relations_update)
    ui.context.client.on_disconnect(lambda: state.off_relations_change(_on_relations_update))


def build_data_download_tab(
    state: AppState,
    presets_dir: Path = DEFAULT_EXPORT_PRESETS_DIR,
) -> None:
    """Buduje podstronę 'Pobieranie danych' w sekcji 3. Automatyzacje."""
    local: dict[str, Any] = {
        "view": state.relations_view,
        "available_lists": [],
        "active_list_key": None,
        "fields_by_name": {},
        "selected_columns": [],
        "preview_limit": 10,
        "mermaid_code": 'flowchart LR\n  empty["Brak zaznaczonych tabel w zakładce Relacje offline"]',
        "map_zoom": 100,
    }

    # --- Pływające, przesuwane okno z mapą powiązań (fallback przy blokadzie popupów) ---
    floating_map_window = (
        ui.card()
        .classes("bg-slate-50 border border-slate-300 rounded-xl shadow-2xl p-0 flex flex-col")
        .style(
            "position: fixed; top: 72px; right: 24px; width: 780px; height: 560px; "
            "min-width: 420px; min-height: 320px; max-width: 100vw; max-height: 100vh; "
            "z-index: 5000; overflow: hidden;"
        )
    )
    floating_map_window.visible = False
    with floating_map_window:
        with (
            ui.row()
            .classes("w-full items-center justify-between bg-slate-200/80 border-b border-slate-300 px-4 py-2 gap-2")
            .style("cursor: move; user-select: none;")
        ) as map_drag_handle:
            with ui.row().classes("items-center gap-2"):
                ui.icon("drag_indicator").classes("text-slate-500 text-base")
                ui.label("Mapa powiązań (Mermaid)").classes("text-sm font-semibold text-slate-800")
            with ui.row().classes("items-center gap-1"):
                map_zoom_label = ui.label("100%").classes("text-xs text-slate-600 w-10 text-center")

                def _set_map_zoom(new_zoom: int) -> None:
                    z = max(50, min(250, new_zoom))
                    local["map_zoom"] = z
                    map_zoom_label.text = f"{z}%"
                    map_zoom_wrap.style(f"width: {z}%; min-width: {int(720 * z / 100)}px;")

                ui.button(icon="zoom_out", on_click=lambda: _set_map_zoom(local["map_zoom"] - 25)).props(
                    "outline color=primary size=xs"
                ).tooltip("Pomniejsz")
                ui.button("100%", on_click=lambda: _set_map_zoom(100)).props(
                    "outline color=primary size=xs"
                )
                ui.button(icon="zoom_in", on_click=lambda: _set_map_zoom(local["map_zoom"] + 25)).props(
                    "outline color=primary size=xs"
                ).tooltip("Powiększ")
                map_maximize_btn = ui.button(icon="fullscreen").props(
                    "outline color=primary size=xs"
                ).tooltip("Maksymalizuj / Przywróć")
                ui.button(
                    "Zamknij",
                    icon="close",
                    on_click=lambda: floating_map_window.set_visibility(False),
                ).props("unelevated color=primary size=xs")

        with ui.scroll_area().classes("w-full flex-1 bg-white p-4"):
            relations_legend()
            with ui.column().style("width: 100%; min-width: 720px;") as map_zoom_wrap:
                floating_mermaid_view = ui.mermaid(local["mermaid_code"]).classes("w-full")

        map_resize_handle = (
            ui.icon("south_east")
            .classes("text-slate-400 text-sm select-none")
            .style("position: absolute; right: 4px; bottom: 4px; cursor: nwse-resize; z-index: 10;")
        )

    with ui.column().classes("w-full gap-4"):
        with ui.card().classes("w-full bg-white rounded-xl shadow-sm p-4 gap-2"):
            with ui.row().classes("w-full items-center justify-between gap-2 wrap"):
                ui.label("Pobieranie danych offline (XLSX / Parquet / CSV)").classes(
                    "text-base font-semibold text-slate-800"
                )
                show_map_btn = ui.button(
                    "Pokaż mapę powiązań tabel",
                    icon="account_tree",
                ).props("outline color=primary size=sm")
            ui.label(
                "Wybierz tabelę z listy powiązanych list (z zakładki „Relacje offline”), "
                "kliknij dwukrotnie pole (lub użyj „+ Dodaj pole”), aby dodać je do eksportu. "
                "Pola złożone są łączone separatorem „###”. "
                "Dla pól wielowierszowych wybierz Excel (.xlsx), a dla bardzo dużych zbiorów lub tekstów >32 767 znaków — Parquet (.parquet)."
            ).classes("text-xs text-slate-600")
            status_banner = ui.label("").classes(
                "text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 w-full"
            )
            status_banner.visible = False

        # Górny wiersz: Powiązane tabele + Pola i podgląd tekstowy
        with ui.row().classes("w-full gap-4 items-start wrap lg:flex-nowrap"):
            with ui.card().classes("w-full lg:w-1/3 bg-white rounded-xl shadow-sm p-4 gap-3"):
                ui.label("Powiązane tabele (offline)").classes("text-sm font-semibold text-slate-800")
                ui.label("Kliknij wiersz tabeli, aby wyświetlić jej pola i podgląd wartości.").classes(
                    "text-xs text-slate-500"
                )
                with ui.row().classes("items-center gap-2 text-xs"):
                    ui.label("Wybrana przez użytkownika").classes(
                        "px-2 py-0.5 rounded bg-green-100 text-green-900 border border-green-500 font-medium"
                    )
                    ui.label("Powiązana automatycznie").classes(
                        "px-2 py-0.5 rounded bg-slate-50 text-slate-700 border border-slate-300"
                    )
                lists_table = ui.table(
                    columns=[
                        {"name": "title", "label": "Lista", "field": "title", "align": "left", "sortable": True},
                        {"name": "key", "label": "Klucz", "field": "key", "align": "left", "sortable": True},
                        {"name": "item_count", "label": "Rekordy", "field": "item_count", "align": "right"},
                    ],
                    rows=[],
                    row_key="key",
                    pagination=0,
                ).props("dense flat bordered").classes("w-full dora-compact-table")
                lists_table.add_slot(
                    "body-cell",
                    """
                    <q-td :props="props" :class="props.row.is_selected ? 'bg-green-100 text-green-900 font-medium' : ''">
                        {{ props.value }}
                    </q-td>
                    """,
                )

            with ui.card().classes("w-full lg:w-2/3 bg-white rounded-xl shadow-sm p-4 gap-3"):
                with ui.row().classes("w-full items-center justify-between gap-2 wrap"):
                    active_list_label = ui.label("Pola wybranej tabeli: (brak)").classes(
                        "text-sm font-semibold text-slate-800"
                    )
                    add_field_btn = ui.button("+ Dodaj pole", icon="add").props("dense outline color=primary")

                fields_table = ui.table(
                    columns=[
                        {"name": "title", "label": "Nazwa pola", "field": "title", "align": "left", "sortable": True},
                        {
                            "name": "internal_name",
                            "label": "InternalName",
                            "field": "internal_name",
                            "align": "left",
                            "sortable": True,
                        },
                        {"name": "type_as_string", "label": "Typ", "field": "type_as_string", "align": "left"},
                        {"name": "complex_label", "label": "Złożone (###)", "field": "complex_label", "align": "center"},
                    ],
                    rows=[],
                    row_key="internal_name",
                    selection="single",
                    pagination=0,
                ).props("dense flat bordered").classes("w-full dora-compact-table")

                with ui.row().classes("w-full items-center justify-between gap-3 pt-1 wrap"):
                    text_preview_info = ui.label("Tekstowy podgląd wartości pól:").classes(
                        "text-xs font-medium text-slate-700"
                    )
                    preview_limit_input = ui.number(
                        label="Liczba rekordów podglądu",
                        value=10,
                        min=1,
                        max=500,
                        step=1,
                    ).props("dense outlined").classes("w-48")

                text_preview_area = (
                    ui.textarea(value="")
                    .props("readonly outlined rows=10")
                    .classes("w-full font-mono text-xs")
                )

        # Środkowy wiersz: Formularz eksportu danych
        with ui.card().classes("w-full bg-white rounded-xl shadow-sm p-4 gap-3"):
            with ui.row().classes("w-full items-center justify-between gap-2 wrap"):
                ui.label("Formularz eksportu danych (LEFT JOIN po relacjach Lookup)").classes(
                    "text-sm font-semibold text-slate-800"
                )
                with ui.row().classes("items-center gap-2"):
                    clear_cols_btn = ui.button("Wyczyść wybrane", icon="delete_sweep").props(
                        "dense flat color=negative"
                    )
                    download_btn = ui.button("Pobierz plik", icon="download").props("color=primary")

            with ui.row().classes("w-full gap-4 items-end wrap"):
                primary_list_select = ui.select(
                    options={},
                    label="Lista główna (LEFT JOIN)",
                ).props("dense outlined options-dense").classes("w-72")
                format_select = ui.select(
                    options={
                        "xlsx": "Excel (.xlsx)",
                        "parquet": "Parquet (.parquet)",
                        "csv": "CSV (.csv)",
                    },
                    value="xlsx",
                    label="Format pliku",
                ).props("dense outlined options-dense").classes("w-44")
                delimiter_select = ui.select(
                    options={";": "Średnik (;)", ",": "Przecinek (,)", "\t": "Tabulator (\\t)"},
                    value=";",
                    label="Separator CSV",
                ).props("dense outlined").classes("w-44")
                encoding_select = ui.select(
                    options={
                        "utf-8-sig": "UTF-8 z BOM (Excel PL)",
                        "utf-8": "UTF-8",
                        "cp1250": "Windows-1250 (cp1250)",
                    },
                    value="utf-8-sig",
                    label="Kodowanie",
                ).props("dense outlined").classes("w-56")
                preset_select = ui.select(
                    options={},
                    label="Zapisane konfiguracje",
                ).props("dense outlined options-dense clearable").classes("w-60")
                load_preset_btn = ui.button("Wczytaj konfigurację", icon="folder_open").props(
                    "dense outline color=primary"
                )
                save_preset_btn = ui.button("Zapisz konfigurację", icon="save").props(
                    "dense outline color=primary"
                )

            save_preset_dialog = ui.dialog()
            with save_preset_dialog, ui.card().classes("w-[420px] max-w-[95vw] p-5 gap-3"):
                ui.label("Zapisz konfigurację pobierania danych").classes(
                    "text-base font-semibold text-slate-800"
                )
                preset_name_input = ui.input(
                    label="Nazwa konfiguracji",
                    placeholder="np. Zamówienia z klientami",
                ).props("outlined dense").classes("w-full")
                with ui.row().classes("w-full justify-end gap-2 pt-1"):
                    ui.button("Anuluj", on_click=save_preset_dialog.close).props("flat color=primary")
                    confirm_save_preset_btn = ui.button("Zapisz", icon="save").props(
                        "unelevated color=primary"
                    )

            selected_cols_container = ui.column().classes("w-full gap-0.5 pt-1")

        # Dolny wiersz: Dynamiczny podgląd wybranego eksportu
        with ui.card().classes("w-full bg-white rounded-xl shadow-sm p-4 gap-3"):
            with ui.row().classes("w-full items-center justify-between gap-2 wrap"):
                ui.label("Podgląd eksportu (na żywo)").classes("text-sm font-semibold text-slate-800")
                csv_preview_meta = ui.label("Dodaj pola do formularza, aby zobaczyć podgląd.").classes(
                    "text-xs text-slate-500"
                )
            join_warnings_label = ui.label("").classes(
                "text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 w-full"
            )
            join_warnings_label.visible = False
            csv_preview_table = ui.table(columns=[], rows=[], row_key="__row_id", pagination=0).props(
                "dense flat bordered"
            ).classes("w-full dora-compact-table")

    def _current_limit() -> int:
        raw = preview_limit_input.value
        try:
            parsed = int(raw) if raw is not None else 10
        except (TypeError, ValueError):
            parsed = 10
        return max(1, min(500, parsed))

    def _refresh_fields_and_text_preview() -> None:
        view: RelationsViewState | None = local["view"]
        catalog = view.data.catalog if view and view.data else None
        active_key: str | None = local["active_list_key"]

        if not catalog or not active_key:
            active_list_label.set_text("Pola wybranej tabeli: (brak)")
            fields_table.rows = []
            fields_table.selected = []
            fields_table.update()
            local["fields_by_name"] = {}
            text_preview_info.set_text("Tekstowy podgląd wartości pól:")
            text_preview_area.value = ""
            text_preview_area.update()
            return

        list_title = next(
            (lst.title for lst in local["available_lists"] if lst.key == active_key),
            active_key,
        )
        active_list_label.set_text(f"Pola tabeli: {list_title} ({active_key})")

        fields: list[FieldColumnInfo] = get_list_fields(catalog, active_key)
        local["fields_by_name"] = {f.internal_name: f for f in fields}
        fields_table.rows = [
            {
                "title": f.title,
                "internal_name": f.internal_name,
                "type_as_string": f.type_as_string,
                "complex_label": "Tak" if f.is_complex else "Nie",
            }
            for f in fields
        ]
        fields_table.selected = []
        fields_table.update()

        limit = _current_limit()
        records, total = preview_list_fields_text(catalog, active_key, limit=limit)
        text_preview_info.set_text(
            f"Tekstowy podgląd wartości pól — pokazano {len(records)} z {total} rekordów ({list_title}):"
        )
        text_preview_area.value = _format_text_preview(records)
        text_preview_area.update()

    def _refresh_csv_preview() -> None:
        view: RelationsViewState | None = local["view"]
        selected_cols: list[SelectedCsvColumn] = local["selected_columns"]
        primary_key = primary_list_select.value

        if not view or not view.data or not view.data.catalog or not primary_key or not selected_cols:
            csv_preview_meta.set_text("Dodaj przynajmniej jedno pole i wybierz listę główną, aby zobaczyć podgląd.")
            join_warnings_label.visible = False
            csv_preview_table.columns = []
            csv_preview_table.rows = []
            csv_preview_table.update()
            return

        limit = _current_limit()
        headers, rows, warnings = build_joined_csv_data(
            view.data.catalog,
            view.data.relations,
            str(primary_key),
            selected_cols,
            limit=limit,
        )

        if warnings:
            join_warnings_label.set_text(" | ".join(warnings))
            join_warnings_label.visible = True
        else:
            join_warnings_label.visible = False

        col_defs = [
            {"name": f"c{idx}", "label": header, "field": f"c{idx}", "align": "left"}
            for idx, header in enumerate(headers)
        ]
        row_dicts = []
        for r_idx, row_vals in enumerate(rows):
            item: dict[str, Any] = {"__row_id": r_idx}
            for c_idx, val in enumerate(row_vals):
                item[f"c{c_idx}"] = val
            row_dicts.append(item)

        csv_preview_table.columns = col_defs
        csv_preview_table.rows = row_dicts
        csv_preview_table.update()
        csv_preview_meta.set_text(
            f"Podgląd: {len(rows)} rekordów (limit {limit}), kolumn: {len(headers)}."
        )

    def _refresh_selected_columns_ui() -> None:
        selected_cols_container.clear()
        selected_cols: list[SelectedCsvColumn] = local["selected_columns"]
        with selected_cols_container:
            if not selected_cols:
                ui.label("Brak wybranych pól. Kliknij dwukrotnie pole w tabeli powyżej, aby dodać je do eksportu.").classes(
                    "text-xs text-slate-500"
                )
            else:
                for col in selected_cols:
                    with ui.row().classes(
                        "w-full items-center justify-between bg-slate-50 border border-slate-200 rounded px-2 py-0.5 leading-tight"
                    ):
                        ui.label(
                            f"{col.list_title} ({col.list_key}) → {col.field_title} [{col.internal_name}] ({col.type_as_string})"
                        ).classes("text-xs text-slate-800")
                        ui.button(
                            icon="close",
                            on_click=lambda _e, cid=col.column_id: _remove_column(cid),
                        ).props("flat dense round size=xs color=negative")
        _refresh_csv_preview()

    def _remove_column(column_id: str) -> None:
        local["selected_columns"] = [
            c for c in local["selected_columns"] if c.column_id != column_id
        ]
        _refresh_selected_columns_ui()

    def _add_field_by_internal_name(internal_name: str) -> None:
        field_info: FieldColumnInfo | None = local["fields_by_name"].get(internal_name)
        if not field_info:
            return
        new_col = SelectedCsvColumn(
            list_key=field_info.list_key,
            list_title=field_info.list_title,
            internal_name=field_info.internal_name,
            field_title=field_info.title,
            type_as_string=field_info.type_as_string,
        )
        if any(c.column_id == new_col.column_id for c in local["selected_columns"]):
            ui.notify(f"Pole {field_info.title} jest już na liście eksportu.", type="info")
            return
        local["selected_columns"].append(new_col)
        _refresh_selected_columns_ui()
        ui.notify(f"Dodano pole: {field_info.list_title}.{field_info.title}", type="positive")

    def _on_list_row_click(e: Any) -> None:
        row = _extract_row_dict(e.args)
        if not row or "key" not in row:
            return
        local["active_list_key"] = str(row["key"])
        _refresh_fields_and_text_preview()

    def _on_field_row_dblclick(e: Any) -> None:
        row = _extract_row_dict(e.args)
        if not row or "internal_name" not in row:
            return
        _add_field_by_internal_name(str(row["internal_name"]))

    def _on_add_selected_field() -> None:
        selected = fields_table.selected or []
        if not selected:
            ui.notify("Zaznacz najpierw pole w tabeli powyżej (lub kliknij je dwukrotnie).", type="warning")
            return
        internal_name = selected[0].get("internal_name")
        if internal_name:
            _add_field_by_internal_name(str(internal_name))

    def _on_clear_columns() -> None:
        local["selected_columns"] = []
        _refresh_selected_columns_ui()

    def _sync_format_controls() -> None:
        is_csv = str(format_select.value or "xlsx").lower() == "csv"
        delimiter_select.visible = is_csv
        encoding_select.visible = is_csv

    def _on_download_data() -> None:
        view: RelationsViewState | None = local["view"]
        selected_cols: list[SelectedCsvColumn] = list(local["selected_columns"])
        primary_key = primary_list_select.value

        if not view or not view.data or not view.data.catalog:
            ui.notify("Brak wczytanych danych offline. Wczytaj katalog w zakładce „Relacje offline”.", type="warning")
            return
        if not primary_key:
            ui.notify("Wybierz listę główną (LEFT JOIN).", type="warning")
            return
        if not selected_cols:
            ui.notify("Dodaj przynajmniej jedno pole do eksportu.", type="warning")
            return

        headers, rows, warnings = build_joined_csv_data(
            view.data.catalog,
            view.data.relations,
            str(primary_key),
            selected_cols,
            limit=None,
        )
        fmt = str(format_select.value or "xlsx").lower()
        if fmt not in EXPORT_FORMATS:
            fmt = "xlsx"

        if fmt == "xlsx":
            sheet_name = next(
                (lst.title for lst in local["available_lists"] if lst.key == str(primary_key)),
                str(primary_key),
            )
            payload = render_xlsx_bytes(headers, rows, sheet_name=sheet_name, warnings_out=warnings)
            filename = f"dora_{primary_key}.xlsx"
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif fmt == "parquet":
            payload = render_parquet_bytes(headers, rows)
            filename = f"dora_{primary_key}.parquet"
            media_type = "application/vnd.apache.parquet"
        else:
            delimiter = str(delimiter_select.value or ";")
            encoding = str(encoding_select.value or "utf-8-sig")
            payload = render_csv_bytes(headers, rows, delimiter=delimiter, encoding=encoding)
            filename = f"dora_{primary_key}.csv"
            media_type = "text/csv"

        ui.download(payload, filename=filename, media_type=media_type)

        if warnings:
            ui.notify(
                f"Pobrano {filename} ({len(rows)} wierszy) z ostrzeżeniami: {'; '.join(warnings)}",
                type="warning",
            )
        else:
            ui.notify(f"Pobrano {filename} ({len(rows)} wierszy, {len(headers)} kolumn).", type="positive")

    def _sync_from_relations_view(view: RelationsViewState | None) -> None:
        local["view"] = view
        available: list[ListItemView] = []
        if view and view.data:
            available = [lst for lst in view.visible_lists if not lst.is_external]
        local["available_lists"] = available

        if not view or not view.data or not view.data.catalog:
            status_banner.set_text(
                "Brak wczytanych danych offline. Przejdź do zakładki „Relacje offline” i wczytaj katalog eksportu."
            )
            status_banner.visible = True
        elif not available:
            status_banner.set_text(
                "Brak zaznaczonych list lokalnych w zakładce „Relacje offline”. Zaznacz co najmniej jedną listę."
            )
            status_banner.visible = True
        else:
            status_banner.visible = False

        catalog_lists = view.data.catalog.lists if view and view.data and view.data.catalog else {}
        selected_keys = view.selected_keys if view else set()
        lists_table.rows = [
            {
                "title": lst.title,
                "key": lst.key,
                "item_count": len(catalog_lists[lst.key].rows) if lst.key in catalog_lists else 0,
                "is_selected": lst.key in selected_keys,
            }
            for lst in available
        ]
        lists_table.update()

        available_keys = {lst.key for lst in available}
        if local["active_list_key"] not in available_keys:
            local["active_list_key"] = available[0].key if available else None

        options = {lst.key: f"{lst.title} ({lst.key})" for lst in available}
        primary_list_select.options = options
        if primary_list_select.value not in available_keys:
            primary_list_select.value = available[0].key if available else None
        primary_list_select.update()

        local["selected_columns"] = [
            c for c in local["selected_columns"] if c.list_key in available_keys
        ]
        _refresh_fields_and_text_preview()
        _refresh_selected_columns_ui()

        mermaid_code = _build_relations_mermaid_code(view)
        local["mermaid_code"] = mermaid_code
        floating_mermaid_view.set_content(mermaid_code)

    def _open_floating_map() -> None:
        floating_mermaid_view.set_content(local["mermaid_code"])
        floating_map_window.visible = True
        if not getattr(floating_map_window.client, "has_socket_connection", False):
            return
        try:
            ui.run_javascript(
                f"""
                requestAnimationFrame(() => {{
                    const win = document.getElementById('c{floating_map_window.id}');
                    const handle = document.getElementById('c{map_drag_handle.id}');
                    const resizeHandle = document.getElementById('c{map_resize_handle.id}');
                    const maxBtn = document.getElementById('c{map_maximize_btn.id}');
                    if (!win || !handle || handle.dataset.doraDragBound) return;
                    handle.dataset.doraDragBound = '1';

                    let isMaximized = false;
                    let savedRect = null;

                    const toggleMaximize = () => {{
                        if (!isMaximized) {{
                            const rect = win.getBoundingClientRect();
                            savedRect = {{
                                left: rect.left + 'px',
                                top: rect.top + 'px',
                                width: rect.width + 'px',
                                height: rect.height + 'px',
                            }};
                            win.style.right = 'auto';
                            win.style.bottom = 'auto';
                            win.style.left = '8px';
                            win.style.top = '8px';
                            win.style.width = 'calc(100vw - 16px)';
                            win.style.height = 'calc(100vh - 16px)';
                            isMaximized = true;
                        }} else if (savedRect) {{
                            win.style.left = savedRect.left;
                            win.style.top = savedRect.top;
                            win.style.width = savedRect.width;
                            win.style.height = savedRect.height;
                            isMaximized = false;
                        }}
                    }};

                    if (maxBtn) {{
                        maxBtn.addEventListener('click', toggleMaximize);
                    }}

                    handle.addEventListener('pointerdown', (e) => {{
                        if (e.button !== 0 || e.target.closest('button') || isMaximized) return;
                        e.preventDefault();
                        const rect = win.getBoundingClientRect();
                        win.style.right = 'auto';
                        win.style.bottom = 'auto';
                        win.style.left = rect.left + 'px';
                        win.style.top = rect.top + 'px';
                        const startX = e.clientX - rect.left;
                        const startY = e.clientY - rect.top;
                        const onMove = (ev) => {{
                            const maxX = Math.max(0, window.innerWidth - 80);
                            const maxY = Math.max(0, window.innerHeight - 48);
                            const nextX = Math.min(maxX, Math.max(0, ev.clientX - startX));
                            const nextY = Math.min(maxY, Math.max(0, ev.clientY - startY));
                            win.style.left = nextX + 'px';
                            win.style.top = nextY + 'px';
                        }};
                        const onUp = () => {{
                            window.removeEventListener('pointermove', onMove);
                            window.removeEventListener('pointerup', onUp);
                        }};
                        window.addEventListener('pointermove', onMove);
                        window.addEventListener('pointerup', onUp);
                    }});

                    if (resizeHandle) {{
                        resizeHandle.addEventListener('pointerdown', (e) => {{
                            if (e.button !== 0 || isMaximized) return;
                            e.preventDefault();
                            e.stopPropagation();
                            const rect = win.getBoundingClientRect();
                            win.style.right = 'auto';
                            win.style.bottom = 'auto';
                            win.style.left = rect.left + 'px';
                            win.style.top = rect.top + 'px';
                            const startX = e.clientX;
                            const startY = e.clientY;
                            const startW = rect.width;
                            const startH = rect.height;
                            const onResize = (ev) => {{
                                const nextW = Math.max(420, Math.min(window.innerWidth - rect.left - 8, startW + (ev.clientX - startX)));
                                const nextH = Math.max(320, Math.min(window.innerHeight - rect.top - 8, startH + (ev.clientY - startY)));
                                win.style.width = nextW + 'px';
                                win.style.height = nextH + 'px';
                            }};
                            const onUp = () => {{
                                window.removeEventListener('pointermove', onResize);
                                window.removeEventListener('pointerup', onUp);
                            }};
                            window.addEventListener('pointermove', onResize);
                            window.addEventListener('pointerup', onUp);
                        }});
                    }}
                }});
                """
            )
        except RuntimeError:
            pass

    def _refresh_preset_options(selected_id: str | None = None) -> None:
        options = list_export_presets(presets_dir)
        preset_select.options = options
        if selected_id and selected_id in options:
            preset_select.value = selected_id
        elif preset_select.value not in options:
            preset_select.value = None
        preset_select.update()

    def _open_save_preset_dialog() -> None:
        current_id = preset_select.value
        if current_id and isinstance(preset_select.options, dict) and current_id in preset_select.options:
            preset_name_input.value = preset_select.options[current_id]
        elif primary_list_select.value:
            title = next(
                (lst.title for lst in local["available_lists"] if lst.key == primary_list_select.value),
                str(primary_list_select.value),
            )
            preset_name_input.value = title
        else:
            preset_name_input.value = ""
        preset_name_input.update()
        save_preset_dialog.open()

    def _on_confirm_save_preset() -> None:
        name = (preset_name_input.value or "").strip()
        if not name:
            ui.notify("Podaj nazwę konfiguracji.", type="warning")
            return
        preset = CsvExportPreset(
            name=name,
            primary_list_key=str(primary_list_select.value) if primary_list_select.value else None,
            export_format=str(format_select.value or "xlsx"),
            delimiter=str(delimiter_select.value or ";"),
            encoding=str(encoding_select.value or "utf-8-sig"),
            preview_limit=_current_limit(),
            active_list_key=local["active_list_key"],
            selected_columns=tuple(local["selected_columns"]),
        )
        try:
            saved_path = save_export_preset(preset, presets_dir=presets_dir)
        except ValueError as exc:
            ui.notify(str(exc), type="warning")
            return
        save_preset_dialog.close()
        _refresh_preset_options(selected_id=saved_path.stem)
        ui.notify(f"Zapisano konfigurację: {preset.name}", type="positive")

    def _on_load_preset() -> None:
        preset_id = preset_select.value
        if not preset_id:
            ui.notify("Wybierz zapisaną konfigurację z listy.", type="warning")
            return
        try:
            preset = load_export_preset(str(preset_id), presets_dir=presets_dir)
        except Exception as exc:
            ui.notify(f"Nie udało się wczytać konfiguracji: {exc}", type="negative")
            return

        if preset.export_format in format_select.options:
            format_select.value = preset.export_format
            format_select.update()
        _sync_format_controls()
        if preset.delimiter in delimiter_select.options:
            delimiter_select.value = preset.delimiter
            delimiter_select.update()
        if preset.encoding in encoding_select.options:
            encoding_select.value = preset.encoding
            encoding_select.update()
        preview_limit_input.value = preset.preview_limit
        preview_limit_input.update()

        available_keys = {lst.key for lst in local["available_lists"]}
        missing_lists: list[str] = []

        if available_keys:
            if preset.primary_list_key and preset.primary_list_key in available_keys:
                primary_list_select.value = preset.primary_list_key
                primary_list_select.update()
            elif preset.primary_list_key:
                missing_lists.append(preset.primary_list_key)

            kept_cols: list[SelectedCsvColumn] = []
            for col in preset.selected_columns:
                if col.list_key in available_keys:
                    kept_cols.append(col)
                elif col.list_key not in missing_lists:
                    missing_lists.append(col.list_key)
            local["selected_columns"] = kept_cols

            if preset.active_list_key and preset.active_list_key in available_keys:
                local["active_list_key"] = preset.active_list_key
        else:
            local["selected_columns"] = list(preset.selected_columns)

        _refresh_fields_and_text_preview()
        _refresh_selected_columns_ui()

        if missing_lists:
            ui.notify(
                f"Wczytano konfigurację „{preset.name}”, ale pominięto pola z list niezaznaczonych w Relacjach offline: {', '.join(missing_lists)}.",
                type="warning",
            )
        else:
            ui.notify(f"Wczytano konfigurację: {preset.name}", type="positive")

    lists_table.on("rowClick", _on_list_row_click)
    fields_table.on("rowDblclick", _on_field_row_dblclick)
    def _on_show_map_click(e: Any = None) -> None:
        args = getattr(e, "args", None)
        if isinstance(args, dict) and args.get("opened"):
            return
        _open_floating_map()

    show_map_btn.on(
        "click",
        handler=_on_show_map_click,
        js_handler="""() => {
            const win = window.open(
                '/relations-map',
                'dora_relations_map',
                'popup=yes,width=1024,height=740,resizable=yes,scrollbars=yes'
            );
            if (win && !win.closed) {
                win.focus();
                emit({opened: true});
            } else {
                emit({opened: false});
            }
        }""",
    )
    add_field_btn.on_click(_on_add_selected_field)
    clear_cols_btn.on_click(_on_clear_columns)
    download_btn.on_click(_on_download_data)
    format_select.on_value_change(lambda _e: _sync_format_controls())
    save_preset_btn.on_click(_open_save_preset_dialog)
    confirm_save_preset_btn.on_click(_on_confirm_save_preset)
    load_preset_btn.on_click(_on_load_preset)
    preset_name_input.on("keydown.enter", _on_confirm_save_preset)
    preview_limit_input.on_value_change(
        lambda _e: (_refresh_fields_and_text_preview(), _refresh_csv_preview())
    )
    primary_list_select.on_value_change(lambda _e: _refresh_csv_preview())

    _sync_format_controls()
    _refresh_preset_options()
    state.on_relations_change(_sync_from_relations_view)
    _sync_from_relations_view(state.relations_view)
