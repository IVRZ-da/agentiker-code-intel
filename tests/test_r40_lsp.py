"""R40: LSP-Vertraege aus der Bughunt-Runde 40.

B01 Prozent-Dekodierung der URIs, B02 Zeilenbasis der Spaltenerkennung,
B04 Sprache statt Bridge im Fehlertext.
"""

from __future__ import annotations

import json

from code_intel.lsp.bridge import LSPBridge
from code_intel.lsp.tools_core import _resolve_target_and_lang
from code_intel.lsp.extra.actions import code_action_tool


# ── B01: file://-URI dekodieren ─────────────────────────────────────────────
def test_uri_mit_leerzeichen_wird_dekodiert():
    assert LSPBridge._uri_to_path("file:///tmp/my%20file.py") == "/tmp/my file.py"


def test_uri_mit_umlaut_wird_dekodiert():
    assert LSPBridge._uri_to_path("file:///tmp/M%C3%BCll.py") == "/tmp/Müll.py"


def test_uri_windows_laufwerk_ohne_fuehrenden_slash():
    assert LSPBridge._uri_to_path("file:///C:/proj/a.py") == "C:/proj/a.py"


def test_uri_ohne_prozentzeichen_bleibt():
    assert LSPBridge._uri_to_path("file:///tmp/plain.py") == "/tmp/plain.py"


# ── B02: Spalte kommt aus der angefragten Zeile ─────────────────────────────
def test_spalte_stammt_aus_der_angefragten_zeile(tmp_path):
    """1-basierte Zeile 2 -> Zeile "    beta = 2" -> beta beginnt bei Spalte 4.

    Mit der alten Rechnung (``line`` statt ``line - 1``) las die Erkennung
    Zeile 3 ("gamma = 3") und lieferte 0.
    """
    f = tmp_path / "t.py"
    f.write_text("alpha = 1\n    beta = 2\ngamma = 3\n", encoding="utf-8")
    target, lang, col = _resolve_target_and_lang(str(f), 2, None, "python")
    assert target == f.resolve()
    assert lang == "python"
    assert col == 5, f"Spalte {col} statt 5 — Zeilenbasis pruefen"


# ── B04: unerkannte Sprache nennt nicht die Bridge ──────────────────────────
def test_code_action_ohne_sprache_nennt_die_sprache(tmp_path):
    f = tmp_path / "datei_ohne_endung"
    f.write_text("x = 1\n", encoding="utf-8")
    result = json.loads(code_action_tool(path=str(f), line=1))
    assert result.get("status") == "error"
    text = result.get("error") or result.get("message") or ""
    assert "Cannot detect language" in text
    assert "No LSP bridge for" not in text
