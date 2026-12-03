"""Testy jednostkowe dla core.data_export_service."""
from __future__ import annotations

from core.automation_service import RelationEdgeView
from core.data_export_service import (
    SelectedCsvColumn,
    build_joined_csv_data,
    format_field_value,
    get_list_fields,
    preview_list_fields_text,
    render_csv_bytes,
)
from tools.sp_automation.catalog import Catalog, FieldRecord, ListRecord


def _sample_catalog() -> Catalog:
    cat_list = ListRecord(
        id="list-cat",
        title="Kategorie",
        fields={
            "ID": FieldRecord("ID", "ID", "Counter"),
            "Title": FieldRecord("Title", "Nazwa kategorii", "Text"),
            "Link": FieldRecord("Link", "Adres dokumentacji", "URL"),
        },
        rows=[
            {"ID": 10, "Title": "IT", "Link": {"Url": "https://intranet/it", "Description": "Portal IT"}},
            {"ID": 20, "Title": "HR", "Link": {"Url": "https://intranet/hr", "Description": ""}},
        ],
    )
    req_list = ListRecord(
        id="list-req",
        title="Wnioski",
        fields={
            "ID": FieldRecord("ID", "ID", "Counter"),
            "Title": FieldRecord("Title", "Tytuł", "Text"),
            "Category": FieldRecord(
                "Category",
                "Kategoria",
                "Lookup",
                lookup_list="list-cat",
                lookup_field="Title",
            ),
            "Tags": FieldRecord("Tags", "Tagi", "MultiChoice"),
        },
        rows=[
            {"ID": 1, "Title": "Wniosek A", "CategoryId": 10, "Tags": ["Pilne", "DORA"]},
            {"ID": 2, "Title": "Wniosek B", "CategoryId": 999, "Tags": []},
            {"ID": 3, "Title": "Wniosek C", "CategoryId": None, "Tags": ["Standard"]},
        ],
    )
    return Catalog(lists={"list-cat": cat_list, "list-req": req_list})


def test_format_field_value_handles_url_lists_and_none():
    assert format_field_value(None) == ""
    assert format_field_value(True) == "true"
    assert format_field_value({"Url": "https://a.pl", "Description": "Opis"}, "URL") == "https://a.pl###Opis"
    assert format_field_value({"Url": "https://a.pl", "Description": ""}, "URL") == "https://a.pl"
    assert format_field_value(["A", "B", "C"], "MultiChoice") == "A###B###C"
    assert format_field_value({"results": ["X", "Y"]}, "LookupMulti") == "X###Y"


def test_get_list_fields_and_preview_with_limit():
    catalog = _sample_catalog()
    fields = get_list_fields(catalog, "list-req")
    assert [f.internal_name for f in fields] == ["ID", "Category", "Tags", "Title"]
    assert next(f for f in fields if f.internal_name == "Tags").is_complex is True
    assert next(f for f in fields if f.internal_name == "Title").is_complex is False

    preview, total = preview_list_fields_text(catalog, "list-req", limit=2)
    assert total == 3
    assert len(preview) == 2
    assert preview[0]["Title"] == "Wniosek A"
    assert preview[0]["Tags"] == "Pilne###DORA"
    assert preview[0]["Category"] == "10"


def test_build_joined_csv_data_left_join_forward_and_url_separator():
    catalog = _sample_catalog()
    relations = [
        RelationEdgeView(
            key="list-req:Category",
            source="list-req",
            target="list-cat",
            label="Kategoria",
            details="",
            target_title="Kategorie",
        )
    ]
    columns = [
        SelectedCsvColumn("list-req", "Wnioski", "Title", "Tytuł", "Text"),
        SelectedCsvColumn("list-req", "Wnioski", "Tags", "Tagi", "MultiChoice"),
        SelectedCsvColumn("list-cat", "Kategorie", "Title", "Nazwa kategorii", "Text"),
        SelectedCsvColumn("list-cat", "Kategorie", "Link", "Adres dokumentacji", "URL"),
    ]
    headers, rows, warnings = build_joined_csv_data(catalog, relations, "list-req", columns)
    assert warnings == []
    assert headers == [
        "Wnioski.Tytuł",
        "Wnioski.Tagi",
        "Kategorie.Nazwa kategorii",
        "Kategorie.Adres dokumentacji",
    ]
    assert rows == [
        ["Wniosek A", "Pilne###DORA", "IT", "https://intranet/it###Portal IT"],
        ["Wniosek B", "", "", ""],
        ["Wniosek C", "Standard", "", ""],
    ]


def test_build_joined_csv_data_reverse_join_and_missing_path_warning():
    catalog = _sample_catalog()
    relations = [
        RelationEdgeView(
            key="list-req:Category",
            source="list-req",
            target="list-cat",
            label="Kategoria",
            details="",
            target_title="Kategorie",
        )
    ]
    columns = [
        SelectedCsvColumn("list-cat", "Kategorie", "Title", "Nazwa kategorii", "Text"),
        SelectedCsvColumn("list-req", "Wnioski", "Title", "Tytuł", "Text"),
    ]
    headers, rows, warnings = build_joined_csv_data(catalog, relations, "list-cat", columns)
    assert warnings == []
    assert headers == ["Kategorie.Nazwa kategorii", "Wnioski.Tytuł"]
    assert rows == [
        ["IT", "Wniosek A"],
        ["HR", ""],
    ]

    # Brak relacji do nieistniejącej listy daje ostrzeżenie i puste komórki.
    orphan = ListRecord(
        id="list-orphan",
        title="Sieroty",
        fields={"Title": FieldRecord("Title", "Nazwa", "Text")},
        rows=[{"ID": 1, "Title": "X"}],
    )
    catalog.lists["list-orphan"] = orphan
    _, orphan_rows, orphan_warnings = build_joined_csv_data(
        catalog,
        relations,
        "list-req",
        [
            SelectedCsvColumn("list-req", "Wnioski", "Title", "Tytuł", "Text"),
            SelectedCsvColumn("list-orphan", "Sieroty", "Title", "Nazwa", "Text"),
        ],
    )
    assert len(orphan_warnings) == 1
    assert orphan_rows[0] == ["Wniosek A", ""]


def test_render_csv_bytes_encoding_and_delimiter():
    raw = render_csv_bytes(["Kolumna A", "Kolumna B"], [["Żółć", "1###2"]], delimiter=";", encoding="utf-8-sig")
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    assert "Kolumna A;Kolumna B" in text
    assert "Żółć;1###2" in text
