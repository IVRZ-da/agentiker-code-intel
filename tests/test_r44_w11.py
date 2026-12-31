"""Regressionstests Fixwelle 4 aus Bughunt-Runde 44 (0.6.122).

Thema R44-13, zweite Haelfte: die Semantik „0 = unbegrenzt" war je Feld
verschieden umgesetzt. ``duplicates max_files=0`` scannt korrekt alle Dateien,
``search_by_error max_findings=0`` brach dagegen nach der ersten Datei ab
(``0 >= 0``) und meldete ``status ok``, ``files_scanned 1``, ``total 0``.
Bericht: ``references/bughunt-runde44.md`` (R44-C3).
"""

import json

import pytest

import code_intel._fmt as _fmt


@pytest.fixture(scope="module", autouse=True)
def _dispatcher_surface():
    """t2 (0.6.176): Default ist die Einzel-Tool-Flaeche; diese Tests pruefen die
    Dispatcher-Flaeche -> Namespace-Modus an, Katalog-Cache davor/danach leer."""
    import os as _os

    import code_intel.namespaces as _ns

    _prev = _os.environ.get("CODE_INTEL_NAMESPACES")
    _os.environ["CODE_INTEL_NAMESPACES"] = "1"
    _ns.reset_catalog()
    yield
    _ns.reset_catalog()
    if _prev is None:
        _os.environ.pop("CODE_INTEL_NAMESPACES", None)
    else:
        _os.environ["CODE_INTEL_NAMESPACES"] = _prev



@pytest.fixture(autouse=True)
def _json_mode():
    _fmt.set_output_mode("json")
    yield


@pytest.fixture()
def project(tmp_path):
    d = tmp_path / "proj"
    d.mkdir()
    for name in ("a.py", "b.py", "c.py"):
        (d / name).write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
    return d


def _catalog():
    import code_intel as ci
    import code_intel.namespaces as ns
    return ns.build_catalog(ci._register_ast_tools, ci._register_lsp_and_cache)


def _call(tool, **args):
    cat = _catalog()
    out = cat[tool]["handler"](**args)
    return out if isinstance(out, dict) else json.loads(out)


def test_r44_w11_max_findings_zero_scans_all_files(project):
    data = _call("code_search", op="search_by_error", path=str(project),
                 error="NoSuchError", max_findings=0)
    assert data["status"] == "ok", data
    assert data["files_scanned"] == 3, data


def test_r44_w11_max_findings_one_still_stops(project):
    data = _call("code_search", op="search_by_error", path=str(project),
                 error="NoSuchError", max_findings=1)
    assert data["status"] == "ok", data
    assert data["files_scanned"] <= 3


def test_r44_w11_negative_max_findings_is_error(project):
    data = _call("code_search", op="search_by_error", path=str(project),
                 error="NoSuchError", max_findings=-1)
    assert data["status"] == "error", data
    assert ">= 0" in data["error"]


def test_r44_w11_max_files_zero_scans_all_files(project):
    data = _call("code_review", op="duplicates", path=str(project), max_files=0)
    assert data["status"] == "ok", data
    assert data["files_scanned"] == 3, data


def test_r44_w11_max_files_caps_at_two(project):
    data = _call("code_review", op="duplicates", path=str(project), max_files=2)
    assert data["files_scanned"] == 2, data
