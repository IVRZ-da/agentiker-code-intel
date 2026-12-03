"""Intent-Hint (0.6.70): kopierfertig statt Prosa, und auch MIT Dateipfad.

Der alte Hook brach bei jedem Dateipfad ab — also in genau dem Fall, in dem
die Frage am konkretesten ist ("analysiere src/auth.ts"). Gemessen: 11
Injektionen in 30 Tagen gegen 36 des Konkurrenten (scout), der den fertigen
``tool_call``-Block mitschickt.
"""

from __future__ import annotations

import json
import re
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

from code_intel.hooks import (  # noqa: E402
    _build_intent_hint,
    _code_intent_hint,
    on_pre_llm_call,
)


def _msg(text: str, **extra):
    payload = {"user_message": text}
    payload.update(extra)
    return payload


class TestFires:
    def test_dateipfad_mit_analyseverb(self):
        """Der Kernbug: Pfad im Text schaltete den Hinweis ab."""
        hint = _code_intent_hint(_msg("analysiere src/auth.ts: warum crasht der Login?"))
        assert hint, "Hinweis fehlt bei Pfad + Analyseverb"
        assert "src/auth.ts" in hint

    def test_pfad_ohne_analyseverb(self):
        hint = _code_intent_hint(_msg("schau kurz in app/page.tsx"))
        assert hint
        assert "app/page.tsx" in hint

    def test_endungen_werden_nicht_abgeschnitten(self):
        """.tsx wurde als .ts gematcht — der Pfad existierte dann nicht."""
        for ref, raw in [
            ("src/page.tsx", "src/page.tsx"),
            ("src/app.jsx", "src/app.jsx"),
            ("lib/x.mjs", "lib/x.mjs"),
            ("a/b.ts", "a/b.ts"),
        ]:
            hint = _code_intent_hint(_msg(f"lies {raw}"))
            assert hint and ref in hint

    def test_ohne_pfad_bleibt_generisch(self):
        hint = _code_intent_hint(_msg("welche Funktion ruft den Importer auf?"))
        assert hint
        assert "<datei>" in hint

    def test_mehrere_pfade_werden_genannt(self):
        hint = _code_intent_hint(
            _msg("prüfe hooks.py und namespaces.py auf Namensdrift")
        )
        assert hint
        assert "hooks.py" in hint and "namespaces.py" in hint


class TestSilent:
    def test_analyseverb_ohne_codepfad(self):
        assert _code_intent_hint(_msg("analysiere den Mietvertrag vom Westerhof")) is None

    def test_kein_code_intent(self):
        assert _code_intent_hint(_msg("wie beantrage ich Grundsicherungsgeld?")) is None

    def test_subagent_bekommt_eigene_steering(self):
        assert _code_intent_hint(
            _msg("analysiere src/auth.ts", parent_session_id="parent-1")
        ) is None

    def test_zu_lange_nachricht(self):
        assert _code_intent_hint(_msg("x" * 4001 + " src/auth.ts")) is None

    def test_grenze_4000_zeichen(self):
        msg = "x" * (4000 - len(" src/auth.ts")) + " src/auth.ts"
        assert len(msg) == 4000
        assert _code_intent_hint(_msg(msg)) is not None

    def test_relativer_pfad_bleibt_stehen(self):
        """Relative Pfade loest das Tool auf, nicht der Hook (cwd-Differenz)."""
        hint = _code_intent_hint(_msg("analysiere gibts/nicht.ts"))
        assert hint and "gibts/nicht.ts" in hint

    def test_absoluter_pfad_ohne_datei_faellt_auf_platzhalter(self):
        """"Path not found" waere die Folge — also keinen toten Pfad einsetzen."""
        hint = _code_intent_hint(_msg("analysiere /tmp/gibt/es/nicht.ts"))
        assert hint
        assert "/tmp/gibt/es/nicht.ts" not in hint
        assert "<datei>" in hint

    def test_maximal_drei_pfade(self):
        hint = _code_intent_hint(_msg("prüfe a.py b.ts c.tsx d.js alles"))
        assert hint
        assert "d.js" not in hint


class TestBridgeBlock:
    def test_eager_und_bridge_stehen_drin(self):
        hint = _build_intent_hint(["src/auth.ts"])
        assert 'op="overview"' in hint
        # Seit 0.6.75 in einer Zeile: op="overview"|"symbols" (spart 60 Zeichen,
        # der Hinweis landet in jedem Code-Turn).
        assert '"symbols"' in hint
        # Ohne diese Bloecke kostet jeder deferred Dispatcher erst
        # tool_search + tool_describe — genau die zwei Turns, die cat gewinnen.
        assert "tool_call(" in hint
        for tool in ("code_lsp", "code_graph", "code_edit", "code_review", "code_git"):
            assert tool in hint

    def test_alle_sechs_bloecke_sind_gueltiges_json(self):
        hint = _build_intent_hint(["src/auth.ts"])
        blocks = re.findall(r"tool_call\((\{.*?\})\)", hint)
        assert len(blocks) == 6, f"erwartet 6 Bridge-Bloecke, gefunden {len(blocks)}"
        for raw in blocks:
            payload = json.loads(raw)  # echtes JSON, ohne Platzhalter im Geruest
            call = payload["calls"][0]
            assert call["name"].startswith("code_")
            assert call["arguments"]["path"] == "src/auth.ts"

    def test_diagnostics_braucht_kein_line(self):
        """line=1 lieferte 'Could not extract an identifier' — Folgefehler."""
        hint = _build_intent_hint(["src/auth.ts"])
        seen = False
        for raw in re.findall(r"tool_call\((\{.*?\})\)", hint):
            call = json.loads(raw)["calls"][0]
            if call["arguments"].get("op") == "diagnostics":
                seen = True
                assert "line" not in call["arguments"]
        assert seen, "diagnostics-Block fehlt"

    def test_fehlerregel_ist_genannt(self):
        assert "nicht auf grep ausweichen" in _build_intent_hint([])


class TestWrapper:
    def test_on_pre_llm_call_liefert_hint(self):
        out = on_pre_llm_call(user_message="wo wird die Funktion Store() aufgerufen? in store.py")
        assert out and "code_intel" in out
