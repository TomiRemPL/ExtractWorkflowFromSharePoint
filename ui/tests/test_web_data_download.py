"""Testy zakładki 3.3 'Pobieranie danych' w NiceGUI."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from nicegui import ui

from core.automation_service import ListItemView, RelationEdgeView, RelationsData
from core.config_service import GuiConfig
from core.logging_service import LogSession
from tools.sp_automation.catalog import Catalog, FieldRecord, ListRecord
from ui.state import AppState, RelationsViewState
from ui.tab_data_download import build_data_download_tab


def _build_sample_catalog() -> tuple[Catalog, list[ListItemView], list[RelationEdgeView]]:
    cat = Catalog()
    cat.lists["orders"] = ListRecord(
        id="guid-orders",
        title="Zamówienia",
        fields={
            "ID": FieldRecord(internal_name="ID", title="ID", type_as_string="Counter"),
            "Title": FieldRecord(internal_name="Title", title="Tytuł", type_as_string="Text"),
            "Link": FieldRecord(internal_name="Link", title="Odnośnik", type_as_string="URL"),
            "Client": FieldRecord(
                internal_name="Client",
                title="Klient",
                type_as_string="Lookup",
                lookup_list="guid-clients",
                lookup_field="Title",
            ),
        },
        rows=[
            {
                "ID": 1,
                "Title": "Zamówienie A",
                "Link": {"Url": "https://example.com/a", "Description": "Szczegóły A"},
                "ClientId": 10,
            },
            {
                "ID": 2,
                "Title": "Zamówienie B",
                "Link": {"Url": "https://example.com/b", "Description": "Szczegóły B"},
                "ClientId": 20,
            },
        ],
    )
    cat.lists["clients"] = ListRecord(
        id="guid-clients",
        title="Klienci",
        fields={
            "ID": FieldRecord(internal_name="ID", title="ID", type_as_string="Counter"),
            "Title": FieldRecord(internal_name="Title", title="Nazwa klienta", type_as_string="Text"),
            "Tags": FieldRecord(internal_name="Tags", title="Tagi", type_as_string="MultiChoice"),
        },
        rows=[
            {"ID": 10, "Title": "Klient X", "Tags": ["VIP", "PL"]},
            {"ID": 20, "Title": "Klient Y", "Tags": ["STD"]},
        ],
    )

    list_views = [
        ListItemView("orders", "Zamówienia", ""),
        ListItemView("clients", "Klienci", ""),
        ListItemView("ext:users", "Użytkownicy", "", is_external=True),
    ]
    edge_views = [
        RelationEdgeView("orders:Client", "orders", "clients", "Klient", "Lookup", "Klienci"),
    ]
    return cat, list_views, edge_views


def _fire_table_event(table: ui.table, event_type: str, row: dict) -> None:
    listener = next(l for l in table._event_listeners.values() if l.type == event_type)
    listener.handler(SimpleNamespace(args=[{}, row]))


@pytest.fixture
def data_download_tab(tmp_path, monkeypatch):
    downloads: list[tuple[bytes, str | None, str]] = []
    monkeypatch.setattr("ui.tab_data_download.ui.notify", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        "ui.tab_data_download.ui.download",
        lambda src, filename=None, media_type="": downloads.append((src, filename, media_type)),
    )

    state = AppState(GuiConfig(relations_in=str(tmp_path)), LogSession(tmp_path))
    presets_dir = tmp_path / "presets"
    with ui.column() as container:
        previous_ids = set(container.client.elements)
        build_data_download_tab(state, presets_dir=presets_dir)
        elements = [el for key, el in container.client.elements.items() if key not in previous_ids]

        tables = [e for e in elements if isinstance(e, ui.table)]
        lists_table, fields_table, csv_preview_table = tables[0], tables[1], tables[2]
        text_preview = next(e for e in elements if isinstance(e, ui.textarea))
        limit_input = next(e for e in elements if isinstance(e, ui.number))
        selects = [e for e in elements if isinstance(e, ui.select)]
        primary_select, format_select, delimiter_select, encoding_select, preset_select = (
            selects[0],
            selects[1],
            selects[2],
            selects[3],
            selects[4],
        )
        preset_name_input = next(e for e in elements if type(e) is ui.input)

        def click_button(text: str) -> None:
            btn = next(e for e in elements if isinstance(e, ui.button) and e.text == text)
            listener = next(l for l in btn._event_listeners.values() if l.type == "click")
            listener.handler(None)

        yield SimpleNamespace(
            state=state,
            presets_dir=presets_dir,
            lists_table=lists_table,
            fields_table=fields_table,
            csv_preview_table=csv_preview_table,
            text_preview=text_preview,
            limit_input=limit_input,
            primary_select=primary_select,
            format_select=format_select,
            delimiter_select=delimiter_select,
            encoding_select=encoding_select,
            preset_select=preset_select,
            preset_name_input=preset_name_input,
            click_button=click_button,
            downloads=downloads,
            elements=elements,
        )


def test_syncs_visible_lists_and_excludes_external(data_download_tab):
    cat, list_views, edge_views = _build_sample_catalog()
    data = RelationsData(list_views, edge_views, "Test", "", cat)

    data_download_tab.state.set_relations_view(
        RelationsViewState(
            data=data,
            selected_keys={"orders", "clients", "ext:users"},
            visible_lists=list_views,
            visible_edges=edge_views,
        )
    )

    keys = [row["key"] for row in data_download_tab.lists_table.rows]
    assert keys == ["orders", "clients"]
    assert "Zamówienie A" in data_download_tab.text_preview.value
    assert "https://example.com/a###Szczegóły A" in data_download_tab.text_preview.value


def test_row_click_switches_fields_and_limit_controls_text_preview(data_download_tab):
    cat, list_views, edge_views = _build_sample_catalog()
    data = RelationsData(list_views, edge_views, "Test", "", cat)
    data_download_tab.state.set_relations_view(
        RelationsViewState(data=data, selected_keys={"orders", "clients"}, visible_lists=list_views, visible_edges=edge_views)
    )

    _fire_table_event(data_download_tab.lists_table, "rowClick", {"key": "clients"})
    field_names = [row["internal_name"] for row in data_download_tab.fields_table.rows]
    assert field_names == ["ID", "Title", "Tags"]
    assert "Klient X" in data_download_tab.text_preview.value
    assert "Klient Y" in data_download_tab.text_preview.value

    data_download_tab.limit_input.value = 1
    assert "Klient X" in data_download_tab.text_preview.value
    assert "Klient Y" not in data_download_tab.text_preview.value


def test_double_click_adds_columns_updates_live_join_preview_and_downloads_csv(data_download_tab):
    cat, list_views, edge_views = _build_sample_catalog()
    data = RelationsData(list_views, edge_views, "Test", "", cat)
    data_download_tab.state.set_relations_view(
        RelationsViewState(data=data, selected_keys={"orders", "clients"}, visible_lists=list_views, visible_edges=edge_views)
    )

    # Double-click Title and Link on 'orders' (and verify duplicate dblclick is ignored)
    _fire_table_event(data_download_tab.fields_table, "rowDblclick", {"internal_name": "Title"})
    _fire_table_event(data_download_tab.fields_table, "rowDblclick", {"internal_name": "Title"})
    _fire_table_event(data_download_tab.fields_table, "rowDblclick", {"internal_name": "Link"})

    # Switch to 'clients' and double-click Tags
    _fire_table_event(data_download_tab.lists_table, "rowClick", {"key": "clients"})
    _fire_table_event(data_download_tab.fields_table, "rowDblclick", {"internal_name": "Tags"})

    # Verify live preview at bottom has 2 joined rows and ### complex formatting
    assert len(data_download_tab.csv_preview_table.columns) == 3
    assert len(data_download_tab.csv_preview_table.rows) == 2
    assert data_download_tab.csv_preview_table.rows[0]["c0"] == "Zamówienie A"
    assert data_download_tab.csv_preview_table.rows[0]["c1"] == "https://example.com/a###Szczegóły A"
    assert data_download_tab.csv_preview_table.rows[0]["c2"] == "VIP###PL"

    # Change preview limit to 1: preview shrinks to 1 row, but download still exports all 2 rows
    data_download_tab.limit_input.value = 1
    assert len(data_download_tab.csv_preview_table.rows) == 1

    # Default format is xlsx; CSV controls are hidden
    assert data_download_tab.format_select.value == "xlsx"
    assert data_download_tab.delimiter_select.visible is False
    assert data_download_tab.encoding_select.visible is False

    # Switch to CSV: CSV controls become visible
    data_download_tab.format_select.value = "csv"
    assert data_download_tab.delimiter_select.visible is True
    assert data_download_tab.encoding_select.visible is True

    data_download_tab.click_button("Pobierz plik")
    assert len(data_download_tab.downloads) == 1
    csv_bytes, filename, media_type = data_download_tab.downloads[0]
    assert filename == "dora_orders.csv"
    assert media_type == "text/csv"
    text = csv_bytes.decode("utf-8-sig")
    assert "Zamówienie A;https://example.com/a###Szczegóły A;VIP###PL" in text
    assert "Zamówienie B;https://example.com/b###Szczegóły B;STD" in text

    # Clear columns resets bottom preview
    data_download_tab.click_button("Wyczyść wybrane")
    assert data_download_tab.csv_preview_table.rows == []


def test_download_xlsx_and_parquet_preserve_newlines_and_long_text(data_download_tab):
    import io
    from openpyxl import load_workbook
    import pyarrow.parquet as pq

    cat, list_views, edge_views = _build_sample_catalog()
    long_multiline = ("Linia 1\nLinia 2\n" + ("X" * 40000))
    cat.lists["orders"].rows[0]["Title"] = "Wiersz 1\nWiersz 2\x00"
    cat.lists["orders"].rows[1]["Title"] = long_multiline
    data = RelationsData(list_views, edge_views, "Test", "", cat)
    data_download_tab.state.set_relations_view(
        RelationsViewState(
            data=data,
            selected_keys={"orders", "clients"},
            visible_lists=list_views,
            visible_edges=edge_views,
        )
    )

    _fire_table_event(data_download_tab.fields_table, "rowDblclick", {"internal_name": "Title"})
    _fire_table_event(data_download_tab.lists_table, "rowClick", {"key": "clients"})
    _fire_table_event(data_download_tab.fields_table, "rowDblclick", {"internal_name": "Tags"})

    # 1. Download XLSX (default)
    data_download_tab.click_button("Pobierz plik")
    xlsx_bytes, xlsx_name, xlsx_mime = data_download_tab.downloads[0]
    assert xlsx_name == "dora_orders.xlsx"
    assert xlsx_mime == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    wb = load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb.active
    assert ws.cell(row=2, column=1).value == "Wiersz 1\nWiersz 2"
    assert ws.cell(row=2, column=1).alignment.wrap_text is True
    assert len(ws.cell(row=3, column=1).value) <= 32767
    assert "[OBCIĘTO >32767 znaków]" in ws.cell(row=3, column=1).value

    # 2. Download Parquet (preserves full >32767 char multiline text)
    data_download_tab.format_select.value = "parquet"
    data_download_tab.click_button("Pobierz plik")
    pq_bytes, pq_name, pq_mime = data_download_tab.downloads[1]
    assert pq_name == "dora_orders.parquet"
    assert pq_mime == "application/vnd.apache.parquet"

    table = pq.read_table(io.BytesIO(pq_bytes))
    col0 = table.column(0).to_pylist()
    assert col0[0] == "Wiersz 1\nWiersz 2\x00"
    assert col0[1] == long_multiline


def test_data_download_tables_show_all_rows_and_compact_style(data_download_tab):
    for tbl in (
        data_download_tab.lists_table,
        data_download_tab.fields_table,
        data_download_tab.csv_preview_table,
    ):
        assert tbl.pagination == {"rowsPerPage": 0}
        assert tbl.props.get("dense") is True
        assert "dora-compact-table" in tbl.classes


def test_data_download_save_and_load_preset_roundtrip(data_download_tab):
    cat, list_views, edge_views = _build_sample_catalog()
    data = RelationsData(list_views, edge_views, "Test", "", cat)
    data_download_tab.state.set_relations_view(
        RelationsViewState(
            data=data,
            selected_keys={"orders", "clients"},
            visible_lists=list_views,
            visible_edges=edge_views,
        )
    )

    # Select fields from two tables and customize export settings
    _fire_table_event(data_download_tab.fields_table, "rowDblclick", {"internal_name": "Title"})
    _fire_table_event(data_download_tab.lists_table, "rowClick", {"key": "clients"})
    _fire_table_event(data_download_tab.fields_table, "rowDblclick", {"internal_name": "Tags"})
    data_download_tab.format_select.value = "parquet"
    data_download_tab.delimiter_select.value = ","
    data_download_tab.encoding_select.value = "utf-8"
    data_download_tab.limit_input.value = 5

    # Open save dialog, enter name, confirm save
    data_download_tab.click_button("Zapisz konfigurację")
    data_download_tab.preset_name_input.value = "Zamówienia i tagi"
    data_download_tab.click_button("Zapisz")

    assert (data_download_tab.presets_dir / "Zamówienia_i_tagi.json").is_file()
    assert data_download_tab.preset_select.value == "Zamówienia_i_tagi"
    assert data_download_tab.preset_select.options["Zamówienia_i_tagi"] == "Zamówienia i tagi"

    # Reset everything to verify loading restores the full state
    data_download_tab.click_button("Wyczyść wybrane")
    data_download_tab.format_select.value = "csv"
    data_download_tab.delimiter_select.value = ";"
    data_download_tab.encoding_select.value = "utf-8-sig"
    data_download_tab.limit_input.value = 10
    assert data_download_tab.csv_preview_table.rows == []

    # Load saved configuration
    data_download_tab.click_button("Wczytaj konfigurację")
    assert data_download_tab.format_select.value == "parquet"
    assert data_download_tab.delimiter_select.visible is False
    assert data_download_tab.delimiter_select.value == ","
    assert data_download_tab.encoding_select.value == "utf-8"
    assert int(data_download_tab.limit_input.value) == 5
    assert data_download_tab.primary_select.value == "orders"
    assert len(data_download_tab.csv_preview_table.columns) == 2
    assert len(data_download_tab.csv_preview_table.rows) == 2
    assert data_download_tab.csv_preview_table.rows[0]["c0"] == "Zamówienie A"
    assert data_download_tab.csv_preview_table.rows[0]["c1"] == "VIP###PL"


def test_data_download_floating_relations_map_window(data_download_tab):
    cat, list_views, edge_views = _build_sample_catalog()
    data = RelationsData(list_views, edge_views, "Test", "", cat)

    mermaid_view = next(e for e in data_download_tab.elements if isinstance(e, ui.mermaid))
    floating_window = next(
        e
        for e in data_download_tab.elements
        if isinstance(e, ui.card) and e._style.get("position") == "fixed"
    )
    assert floating_window.visible is False

    # Tylko "orders" jest jawnie zaznaczone; "clients" zostało dodane automatycznie przez relację
    data_download_tab.state.set_relations_view(
        RelationsViewState(
            data=data,
            selected_keys={"orders"},
            visible_lists=list_views,
            visible_edges=edge_views,
        )
    )

    data_download_tab.click_button("Pokaż mapę powiązań tabel")
    assert floating_window.visible is True
    assert '["Zamówienia"]:::selectedList' in mermaid_view.content
    assert '["Klienci"]:::userList' in mermaid_view.content
    assert '["Użytkownicy"]:::externalList' in mermaid_view.content
    assert "-->" in mermaid_view.content

    data_download_tab.click_button("Zamknij")
    assert floating_window.visible is False


def test_data_download_highlights_selected_tables_in_list(data_download_tab):
    cat, list_views, edge_views = _build_sample_catalog()
    data = RelationsData(list_views, edge_views, "Test", "", cat)

    data_download_tab.state.set_relations_view(
        RelationsViewState(
            data=data,
            selected_keys={"orders"},
            visible_lists=list_views,
            visible_edges=edge_views,
        )
    )

    rows_by_key = {row["key"]: row for row in data_download_tab.lists_table.rows}
    assert rows_by_key["orders"]["is_selected"] is True
    assert rows_by_key["clients"]["is_selected"] is False
    assert "body-cell" in data_download_tab.lists_table.slots
    assert "bg-green-100" in data_download_tab.lists_table.slots["body-cell"].template
