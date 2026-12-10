"""Regressionstests der Fixwelle 3 aus Bughunt-Runde 43 (0.6.117).

Thema: Sammelminimum — Tests, die wegen eines fehlenden Pakets still aus der
Sammlung fallen (``pytest.importorskip``), muessen den Commit blockieren.

Dazu die LSP-Integrationstests, deren Patch-Ziele nach dem Umzug nach
``lsp/extra/`` ins Leere liefen (siehe ``tests/test_lsp_gaps.py`` u. a.).
"""

import importlib.util
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]


def _load_collect_floor():
    spec = importlib.util.spec_from_file_location(
        "collect_floor", _ROOT / "scripts" / "collect_floor.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def cf():
    return _load_collect_floor()


# ── Parser ─────────────────────────────────────────────────────────────────


def test_r43_collect_floor_parse_plain(cf):
    assert cf.parse_collected("5040 tests collected in 3.11s") == 5040


def test_r43_collect_floor_parse_with_deselection(cf):
    """Bei ``N/M`` ist N die Zahl der gesammelten (ausgewaehlten) Tests."""
    assert cf.parse_collected("5029/5040 tests collected, 11 deselected") == 5029


def test_r43_collect_floor_parse_unknown(cf):
    assert cf.parse_collected("no tests ran in 0.01s") is None
    assert cf.parse_collected("") is None


# ── Gate ───────────────────────────────────────────────────────────────────


def test_r43_collect_floor_check_passes_at_minimum(cf, tmp_path, monkeypatch):
    monkeypatch.setattr(cf, "MIN_FILE", tmp_path / ".collect_minimum")
    (tmp_path / ".collect_minimum").write_text("5040\n", encoding="utf-8")
    monkeypatch.setattr(cf, "collect", lambda python=None: 5040)
    assert cf.main(["--check"]) == 0


def test_r43_collect_floor_check_fails_below_minimum(cf, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cf, "MIN_FILE", tmp_path / ".collect_minimum")
    (tmp_path / ".collect_minimum").write_text("5040\n", encoding="utf-8")
    # 11 Property-Tests fehlen, weil hypothesis in der Env nicht installiert ist.
    monkeypatch.setattr(cf, "collect", lambda python=None: 5029)
    assert cf.main(["--check"]) == 1
    out = capsys.readouterr().out
    assert "11 Tests fehlen" in out


def test_r43_collect_floor_update_writes_minimum(cf, tmp_path, monkeypatch):
    target = tmp_path / ".collect_minimum"
    monkeypatch.setattr(cf, "MIN_FILE", target)
    monkeypatch.setattr(cf, "collect", lambda python=None: 5100)
    assert cf.main(["--update"]) == 0
    assert target.read_text(encoding="utf-8").strip() == "5100"


# ── Das Repo selbst: Minimum vorhanden und plausibel ──────────────────────


def test_r43_collect_floor_repo_has_minimum(cf):
    """``.collect_minimum`` muss im Repo liegen, sonst greift das Gate nie."""
    minimum = cf.read_minimum()
    assert minimum is not None and minimum > 4000, minimum


# ── LSP-Patchziele zeigen auf die echten Module ───────────────────────────


def test_r43_lsp_tests_patch_real_modules():
    """Kein Integrationstest darf mehr die Re-Export-Fassade patchen.

    ``lsp/tools_extra.py`` reicht die Namen nur durch; ein ``patch`` dort
    erreichte den echten Manager nicht, die Tests liefen gegen pyright.
    """
    stale = []
    needle = "code_intel.lsp." + "tools_extra.get_lsp_manager"  # nicht selbst matchen
    for path in (_ROOT / "tests").glob("test_*.py"):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8")
        if needle in text:
            stale.append(path.name)
    assert stale == []
