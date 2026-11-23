"""Ausgabe-Vertrag: Erfolg, Fehler, Warnung und Info sind symmetrisch.

Befund 6a15a201: ``fmt_err``/``fmt_warn``/``fmt_info`` setzten im JSON-Modus
ein ``status``-Feld, ``fmt_ok`` nicht. Ein Agent, der auf ``status`` verzweigt,
funktioniert damit bei Fehlern und bricht bei Erfolg.

Befund 9a88fff4: ``tests/conftest.py`` ersetzt ``code_intel._fmt`` global. Der
Mock spiegelte den Vertrag nicht (er *erfand* ``status: "ok"``), also konnten
162 Assertions in 35 Dateien einen Fehler nicht zeigen. Diese Datei prüft
beides gegen das echte Modul — und vergleicht es mit dem Mock.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent

_REAL_STATUSES = {
    "fmt_ok": "ok",
    "fmt_err": "error",
    "fmt_warn": "warning",
    "fmt_info": "info",
}


@pytest.fixture(scope="module")
def real_fmt():
    src = PLUGIN_ROOT / "_fmt.py"
    spec = importlib.util.spec_from_file_location("_contract_real_fmt", src)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def json_mode(real_fmt):
    token = real_fmt.set_output_mode("json")
    yield real_fmt
    real_fmt.reset_output_mode(token)


# =============================================================================
# Symmetrie: jede Antwortart trägt einen Status
# =============================================================================


def test_fmt_ok_carries_status_ok(json_mode):
    payload = json.loads(json_mode.fmt_ok({"path": "a.py"}))
    assert payload["status"] == "ok"
    assert payload["path"] == "a.py"


def test_all_four_formatters_agree_on_the_contract(json_mode):
    """Der Kern: Erfolg darf nicht das einzige Format ohne ``status`` sein."""
    outputs = {
        "fmt_ok": json_mode.fmt_ok({"path": "a.py"}),
        "fmt_err": json_mode.fmt_err("kaputt"),
        "fmt_warn": json_mode.fmt_warn("aufpassen"),
        "fmt_info": json_mode.fmt_info("zur Kenntnis"),
    }
    for name, raw in outputs.items():
        payload = json.loads(raw)
        assert "status" in payload, f"{name} liefert kein status-Feld"
        assert payload["status"] == _REAL_STATUSES[name]


def test_data_supplied_status_wins(json_mode):
    """Ein Tool, das selbst ``status`` mitbringt, wird nicht überschrieben."""
    payload = json.loads(json_mode.fmt_ok({"status": "partial", "path": "a.py"}))
    assert payload["status"] == "partial"


def test_explicit_title_reaches_json(json_mode):
    payload = json.loads(json_mode.fmt_ok({"a": 1}, title="Speziell"))
    assert payload["title"] == "Speziell"


def test_default_title_stays_out_of_json(json_mode):
    """Sonst trüge jeder der 61 fmt_ok-Aufrufe ein nutzloses Titelfeld."""
    payload = json.loads(json_mode.fmt_ok({"a": 1}))
    assert "title" not in payload


def test_panel_mode_has_no_status_field_but_is_a_panel(real_fmt):
    token = real_fmt.set_output_mode("panel")
    try:
        output = real_fmt.fmt_ok({"path": "a.py"})
    finally:
        real_fmt.reset_output_mode(token)
    assert not output.lstrip().startswith("{")


# =============================================================================
# Mock-Drift: conftest muss den echten Vertrag spiegeln
# =============================================================================


def test_conftest_mock_matches_the_real_ok_contract(json_mode):
    """Wenn Mock und Original auseinanderlaufen, prüfen 162 Assertions den Mock."""
    mock_fmt = sys.modules.get("code_intel._fmt")
    assert mock_fmt is not None, "conftest hat den _fmt-Mock nicht installiert"

    for kwargs in ({}, {"title": "Speziell"}):
        real = json.loads(json_mode.fmt_ok({"path": "a.py"}, **kwargs))
        mocked = json.loads(mock_fmt.fmt_ok({"path": "a.py"}, **kwargs))
        assert set(mocked) == set(real), (
            f"Mock-Keys {sorted(mocked)} != echte Keys {sorted(real)} (kwargs={kwargs})"
        )


def test_conftest_mock_signature_matches_the_original(real_fmt):
    """Die alte Mock-Signatur hatte ein ``msg``, das das Original nicht kennt."""
    import inspect

    mock_fmt = sys.modules["code_intel._fmt"]
    real_params = list(inspect.signature(real_fmt.fmt_ok).parameters)
    mock_params = list(inspect.signature(mock_fmt.fmt_ok).parameters)

    assert mock_params[: len(real_params)] == real_params


def test_conftest_mock_error_shape_matches(json_mode):
    mock_fmt = sys.modules["code_intel._fmt"]
    real = json.loads(json_mode.fmt_err("kaputt"))
    mocked = json.loads(mock_fmt.fmt_err("kaputt"))

    assert real["status"] == mocked["status"] == "error"
    assert "message" in mocked
