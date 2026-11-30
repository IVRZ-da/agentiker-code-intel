"""_fmt — das echte Formatierungs-Modul (conftest ersetzt es durch einen Mock).

`tests/conftest.py` legt ein Mock-Modul als ``code_intel._fmt`` in ``sys.modules``,
damit Handler-Tests JSON statt Rich-Panels sehen. Die Folge: die echten
Formatierer liefen in **keinem** Test (0 % Coverage, 167 Statements). Diese Datei
laedt das Original von der Platte und stellt den Mock danach wieder her.

Der Ausgabe-Modus liegt in einem ``ContextVar`` — also kontextweit, nicht pro
Fixture. Zwei gleichzeitig aktive Modus-Fixtures wuerden sich gegenseitig
ueberschreiben; deshalb setzt der ``mode``-Helper den Modus **innerhalb** eines
Tests und stapelt die Reset-Tokens.
"""

from __future__ import annotations

import importlib
import json
import sys

import pytest


@pytest.fixture(scope="module")
def fmt():
    """Das echte ``code_intel._fmt`` — Mock-Eintrag wird gesichert und restauriert."""
    import code_intel

    saved_module = sys.modules.get("code_intel._fmt")
    saved_attr = getattr(code_intel, "_fmt", None)

    sys.modules.pop("code_intel._fmt", None)
    if hasattr(code_intel, "_fmt"):
        delattr(code_intel, "_fmt")
    module = importlib.import_module("code_intel._fmt")

    yield module

    if saved_module is not None:
        sys.modules["code_intel._fmt"] = saved_module
    if saved_attr is not None:
        code_intel._fmt = saved_attr


@pytest.fixture()
def mode(fmt):
    """``mode("panel")`` / ``mode("json")`` — Tokens werden rueckwaerts resettet."""

    tokens = []

    def _set(value):
        tokens.append(fmt.set_output_mode(value))
        return fmt

    yield _set

    for token in reversed(tokens):
        fmt.reset_output_mode(token)


# ── Modus-Umschaltung ────────────────────────────────────────────────
@pytest.mark.parametrize(
    "value,expected",
    [
        (None, "json"),
        ("", "json"),
        ("   ", "json"),
        ("json", "json"),
        ("data", "json"),
        ("machine", "json"),
        ("raw", "json"),
        ("structured", "json"),
        ("true", "json"),
        ("1", "json"),
        ("yes", "json"),
        ("on", "json"),
        ("panel", "panel"),
        ("rich", "panel"),
        ("text", "panel"),
        ("human", "panel"),
        ("pretty", "panel"),
        ("false", "panel"),
        ("0", "panel"),
        ("no", "panel"),
        ("off", "panel"),
        ("  JSON  ", "json"),
        ("vielleicht", "json"),
        (True, "json"),
    ],
)
def test_normalize_mode(fmt, value, expected):
    assert fmt.normalize_mode(value) == expected


def test_mode_roundtrip(fmt):
    fmt._OUTPUT_MODE.set("panel")
    token = fmt.set_output_mode("json")
    assert fmt.output_mode() == "json"
    assert fmt.json_mode() is True

    fmt.reset_output_mode(token)
    assert fmt.output_mode() == "panel"
    assert fmt.json_mode() is False


# ── fmt_ok / fmt_err / fmt_warn / fmt_info ───────────────────────────
def test_fmt_ok_json_includes_status_and_title(mode):
    fmt = mode("json")
    payload = json.loads(fmt.fmt_ok({"count": 3}))
    assert payload["status"] == "ok"
    assert payload["count"] == 3
    assert "title" not in payload, "Default-Titel gehoert nicht ins JSON"


def test_fmt_ok_json_keeps_explicit_title_and_data_status(mode):
    fmt = mode("json")
    payload = json.loads(fmt.fmt_ok({"status": "eigener"}, title="Fertig"))
    assert payload["title"] == "Fertig"
    assert payload["status"] == "eigener", "status aus data gewinnt"


def test_fmt_ok_panel_contains_values(mode):
    fmt = mode("panel")
    out = fmt.fmt_ok({"pfad": "/tmp/x.py", "anzahl": 7})
    assert "Success" in out
    assert "/tmp/x.py" in out
    assert "anzahl" in out


def test_fmt_err_both_modes(mode):
    fmt = mode("panel")
    assert "Error" in fmt.fmt_err("kaputt")
    fmt = mode("json")
    payload = json.loads(fmt.fmt_err("kaputt"))
    assert payload == {"status": "error", "error": "kaputt", "message": "kaputt"}


def test_fmt_err_custom_title(mode):
    fmt = mode("panel")
    assert "Eigener Titel" in fmt.fmt_err("kaputt", title="Eigener Titel")


def test_fmt_warn_both_modes(mode):
    fmt = mode("panel")
    assert "Warning" in fmt.fmt_warn("aufpassen")
    fmt = mode("json")
    assert json.loads(fmt.fmt_warn("aufpassen"))["status"] == "warning"


def test_fmt_info_both_modes(mode):
    fmt = mode("panel")
    assert "Info" in fmt.fmt_info("zur Kenntnis")
    fmt = mode("json")
    assert json.loads(fmt.fmt_info("zur Kenntnis"))["status"] == "info"


def test_fmt_info_custom_title(mode):
    fmt = mode("panel")
    assert "Hinweis" in fmt.fmt_info("zur Kenntnis", title="Hinweis")


def test_fmt_compact_merges_message(fmt):
    token = fmt.set_output_mode("panel")
    try:
        payload = json.loads(fmt.fmt_compact({"a": 1}, msg="hinweis"))
        assert payload == {"a": 1, "message": "hinweis"}
        assert json.loads(fmt.fmt_compact({"a": 2})) == {"a": 2}
    finally:
        fmt.reset_output_mode(token)


# ── Tabellen ─────────────────────────────────────────────────────────
def test_fmt_table_json_returns_rows(mode):
    fmt = mode("json")
    rows = [{"name": "a", "n": 1}]
    assert json.loads(fmt.fmt_table(rows)) == rows


def test_fmt_table_panel_empty_and_filled(mode):
    fmt = mode("panel")
    assert fmt.fmt_table([])
    out = fmt.fmt_table([{"name": "alpha", "n": 1}], title="Liste")
    assert "alpha" in out
    assert "Liste" in out


def test_fmt_table_respects_column_selection(mode):
    fmt = mode("panel")
    out = fmt.fmt_table([{"a": "AAA", "b": "BBB"}], columns=["a"])
    assert "AAA" in out


def test_fmt_table_simple_both_modes(mode):
    fmt = mode("json")
    rows = [["x", "y"]]
    assert json.loads(fmt.fmt_table_simple(rows, ["A", "B"])) == rows
    fmt = mode("panel")
    assert "x" in fmt.fmt_table_simple(rows, ["A", "B"], title="T")


# ── Bäume ────────────────────────────────────────────────────────────
SYMBOLS = [
    {"kind": "class", "name": "K", "line": 1, "children": [
        {"kind": "method", "name": "m", "line": 3, "end_line": 5},
    ]},
    {"kind": "unbekannt", "name": "u", "line": 9, "end_line": 9},
]


def test_fmt_tree_json_and_panel(mode):
    fmt = mode("json")
    payload = json.loads(fmt.fmt_tree("Wurzel", SYMBOLS))
    assert payload["label"] == "Wurzel"

    fmt = mode("panel")
    out = fmt.fmt_tree("Wurzel", SYMBOLS)
    assert "Wurzel" in out
    assert "K" in out and "u" in out


# ── Code / Markdown ──────────────────────────────────────────────────
def test_fmt_code_both_modes(mode):
    fmt = mode("json")
    assert fmt.fmt_code("x = 1") == "x = 1", "JSON-Modus liefert Rohtext"
    fmt = mode("panel")
    assert "x = 1" in fmt.fmt_code("x = 1", line_numbers=False)


def test_fmt_markdown_both_modes(mode):
    fmt = mode("json")
    assert fmt.fmt_markdown("# Titel") == "# Titel"
    fmt = mode("panel")
    assert fmt.fmt_markdown("# Titel")


def test_fmt_json_is_valid_and_keeps_umlauts(fmt):
    out = fmt.fmt_json({"grüße": "äöü"})
    assert "grüße" in out, "ensure_ascii=False erwartet"
    assert json.loads(out) == {"grüße": "äöü"}


# ── Report ───────────────────────────────────────────────────────────
def test_report_summary_truncates_long_lists(fmt):
    data = {"kurz": [1, 2], "lang": list(range(50)), "zahl": 5}
    summary = fmt._report_summary(data)
    assert summary["kurz"] == [1, 2]
    assert "50 Einträge" in summary["lang"]
    assert summary["zahl"] == 5


def test_report_renderable_variants(fmt):
    assert fmt._report_renderable({"a": 1}) is not None
    assert "leer" in fmt._report_renderable([]).renderable
    assert fmt._report_renderable([1, 2, 3]) is not None
    table = fmt._report_renderable([{"a": 1}] * 30)
    assert "30 Einträge" in (table.caption or "")
    assert fmt._report_renderable({"a": "x"}).row_count >= 1


def test_fmt_report_both_modes(mode):
    fmt = mode("json")
    data = {"ok": True}
    assert json.loads(fmt.fmt_report(data)) == data
    fmt = mode("panel")
    assert "Report" in fmt.fmt_report(data)
    assert "Eigener" in fmt.fmt_report(data, title="Eigener")


# ── fmt_result / _strip_ansi ────────────────────────────────────────
def test_fmt_result_raw_and_panel(mode):
    fmt = mode("panel")
    assert json.loads(fmt.fmt_result({"a": 1}, raw=True)) == {"a": 1}
    assert "Success" in fmt.fmt_result({"a": 1})


def test_fmt_result_json_mode_overrides_panel(mode):
    # raw/json_mode liefern die Daten unveraendert — kein status-Wrapper.
    fmt = mode("json")
    assert json.loads(fmt.fmt_result({"a": 2})) == {"a": 2}


def test_strip_ansi_removes_escape_codes(fmt):
    # Ohne TTY erzeugt Rich keine Farben — der Test faerbt selbst ein.
    colored = "\x1b[31mrot\x1b[0m \x1b[1mfett\x1b[0m"
    assert fmt._strip_ansi(colored) == "rot fett"
