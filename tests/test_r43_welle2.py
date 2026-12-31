"""Regressionstests der Fixwelle 2 aus Bughunt-Runde 43 (0.6.116).

Themen: zentrale line-Bereichspruefung, unused_finder (Timeout, .mjs),
batch-Envelope-Status, Regex in batch_refactor, Zaehler gegen Listen,
leeres LSP-Ergebnis.
"""

import json
import time

import pytest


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



def _catalog():
    from code_intel import _register_ast_tools, _register_lsp_and_cache
    from code_intel.namespaces import build_catalog

    return build_catalog(_register_ast_tools, _register_lsp_and_cache)


@pytest.fixture(scope="module")
def catalog():
    return _catalog()


# ── R43-P2-C2/C5/C14: line hinter dem Dateiende ist ein Fehler ─────────────


@pytest.fixture
def sample(tmp_path):
    f = tmp_path / "sample.py"
    f.write_text(
        "def alpha(x):\n    return x\n\n\ndef beta():\n    return 2\n\n\nVALUE = 3\n",
        encoding="utf-8",
    )
    return f


def test_r43_line_blast_radius_out_of_range(catalog, sample):
    out = json.loads(
        catalog["code_graph"]["handler"](
            {"op": "blast_radius", "path": str(sample), "line": 100000}
        )
    )
    assert out["status"] == "error"
    assert "is outside sample.py" in out["error"]


def test_r43_line_git_log_symbol_out_of_range(catalog, sample):
    out = json.loads(
        catalog["code_git"]["handler"](
            {"op": "git_log_symbol", "path": str(sample), "line": 100000}
        )
    )
    assert out["status"] == "error"
    assert "is outside" in out["error"]


def test_r43_line_capsule_out_of_range(catalog, sample):
    out = json.loads(
        catalog["code_search"]["handler"](
            {"op": "capsule", "path": str(sample), "line": -1}
        )
    )
    # -1 wird vom Pflichtfeld-Guard abgefangen, 100000 vom Bereich.
    out2 = json.loads(
        catalog["code_search"]["handler"](
            {"op": "capsule", "path": str(sample), "line": 100000}
        )
    )
    assert out["status"] == "error"
    assert out2["status"] == "error"
    assert "is outside" in out2["error"]


def test_r43_line_valid_line_still_works(catalog, sample):
    out = json.loads(
        catalog["code_graph"]["handler"](
            {"op": "blast_radius", "path": str(sample), "line": 1}
        )
    )
    assert out["status"] in ("ok", "partial")
    assert "is outside" not in str(out.get("error") or "")


# ── R43-P2-B9/B8/C13: unused_finder ────────────────────────────────────────


def test_r43_unused_negative_timeout_is_an_error(catalog, tmp_path):
    (tmp_path / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    out = json.loads(
        catalog["code_unused_finder"]["handler"](
            {"path": str(tmp_path), "kinds": ["functions"], "timeout": -5}
        )
    )
    assert out["status"] == "error"
    assert "timeout must be >= 0" in out["error"]


def test_r43_unused_mjs_functions_are_scanned(catalog, tmp_path):
    (tmp_path / "a.py").write_text("def dead_py():\n    return 1\n", encoding="utf-8")
    (tmp_path / "b.mjs").write_text(
        "export function dead_js() {\n  return 1;\n}\n", encoding="utf-8"
    )
    out = json.loads(
        catalog["code_unused_finder"]["handler"](
            {"path": str(tmp_path), "kinds": ["functions"]}
        )
    )
    assert out["status"] in ("ok", "partial")
    assert out["scan_files"]["functions"] == 2, out
    names = {u.get("name") for f in out.get("files", []) for u in f.get("unused", [])}
    assert "dead_js" in names, names


def test_r43_unused_timeout_is_reported(catalog, tmp_path, monkeypatch):
    from code_intel.tools import unused as unused_mod

    def _slow(path, depth=5, max_files=5000, timeout=0):
        time.sleep(1.2)
        return [], 1

    monkeypatch.setattr(unused_mod, "_find_unused_functions", _slow)
    (tmp_path / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    out = json.loads(
        catalog["code_unused_finder"]["handler"](
            {"path": str(tmp_path), "kinds": ["functions"], "timeout": 1}
        )
    )
    assert out["status"] == "partial"
    assert out["timed_out"] is True
    assert "functions" in out["timed_out_branches"]
    assert "timed out" in out["warning"]


# ── R43-P2-1: batch-Envelope ──────────────────────────────────────────────


def test_r43_batch_envelope_error_entry_is_not_ok(catalog):
    out = json.loads(
        catalog["code_search"]["handler"]({"op": "batch", "ops": [{"op": "batch"}]})
    )
    assert out["status"] == "error"
    assert out["batch"][0]["status"] == "error"


def test_r43_batch_envelope_counts_error_entries(catalog, sample):
    out = json.loads(
        catalog["code_search"]["handler"](
            {"op": "batch", "ops": [{"op": "overview", "path": str(sample)}, {"nix": 1}]}
        )
    )
    assert out["status"] == "partial"
    assert "1 of 2" in out["warning"]


# ── R43-P2-B3: Regex-Muster in batch_refactor ─────────────────────────────


def test_r43_batch_regex_numeric_capture_uses_fallback(catalog, tmp_path):
    f = tmp_path / "d.js"
    f.write_text("console.log(x);\n", encoding="utf-8")
    out = json.loads(
        catalog["code_batch_refactor"]["handler"](
            {
                "path": str(tmp_path),
                "pattern": r"console\.log\((.*)\)",
                "rewrite": "logger.info($1)",
                "file_glob": "*.js",
                "dry_run": False,
            }
        )
    )
    # R43-P2 (B3): das Muster ist Regex, kein ast-grep-Muster. Vorher lief der
    # ast-grep-Scan und meldete 0 Treffer bei status ok; jetzt uebernimmt der
    # Text-Fallback, der $1 versteht.
    assert out["status"] in ("ok", "partial"), out
    assert out.get("used_ast_grep") is False
    assert "logger.info(x)" in f.read_text(encoding="utf-8")


# ── R43-P2-C3/C4: Zaehler gegen Listen ────────────────────────────────────


def test_r43_counts_symbol_count_matches_list():
    from code_intel.namespaces import _reconcile_count

    payload = json.dumps(
        {
            "status": "partial",
            "symbol_count": 300,
            "symbols": [{"name": "a"}, {"name": "b"}],
            "truncated": {"dropped": 298, "of": 300, "hint": "narrow"},
        }
    )
    out = json.loads(_reconcile_count(payload))
    assert out["symbol_count"] == 2
    assert out["symbol_count_before_truncation"] == 300


def test_r43_counts_search_counts_files_without_matches(catalog, tmp_path):
    for i in range(3):
        (tmp_path / f"m{i}.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    out = json.loads(
        catalog["code_search"]["handler"](
            {"op": "search", "path": str(tmp_path), "query": "zzz_nicht_vorhanden"}
        )
    )
    assert out["status"] in ("ok", "partial")
    assert out["files_scanned"] == 3, out


# ── R43-P3/C6: leeres LSP-Ergebnis ist ok ────────────────────────────────


class _FakeBridge:
    def __init__(self, completion=None, folding=None):
        self._completion = completion
        self._folding = folding

    def ensure_initialized(self):
        return True

    def completion(self, *a, **k):
        return self._completion

    def folding_range(self, *a, **k):
        return self._folding


class _FakeManager:
    def __init__(self, bridge):
        self._bridge = bridge

    def get_bridge(self, lang, path):
        return self._bridge


def test_r43_lsp_empty_completion_is_ok(tmp_path, monkeypatch):
    from code_intel.lsp.extra import completion as comp

    target = tmp_path / "c.py"
    target.write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(comp, "get_lsp_manager", lambda: _FakeManager(_FakeBridge(completion=None)))
    out = json.loads(comp.code_completion_tool(path=str(target), line=1, character=1))
    assert out["status"] == "ok"
    assert out["total"] == 0
    assert out["completions"] == []


def test_r43_lsp_empty_folding_range_is_ok(tmp_path, monkeypatch):
    from code_intel.lsp.extra import completion as comp

    target = tmp_path / "empty.py"
    target.write_text("", encoding="utf-8")
    monkeypatch.setattr(comp, "get_lsp_manager", lambda: _FakeManager(_FakeBridge(folding=[])))
    out = json.loads(comp.code_folding_range_tool(path=str(target)))
    assert out["status"] == "ok"
    assert out["total"] == 0
    assert out["ranges"] == []
