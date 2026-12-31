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

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path

from code_intel.hooks import (  # noqa: E402
    _build_intent_hint,
    _code_intent_hint,
    on_pre_llm_call,
)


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
def _bridge_mode(monkeypatch):
    """Diese Installation laeuft mit tool_search an — der Hint ist die Bridge-Form.

    Ueber den Override, damit die Erkennung selbst hier testbar bleibt.
    """
    monkeypatch.setenv("CODE_INTEL_BRIDGE_MODE", "1")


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

    def test_zu_lange_nachricht_traegt_den_hint_jetzt(self):
        """0.6.152 (C): 41 % der Code-Intent-Nachrichten waren > 4000 Zeichen."""
        hint = _code_intent_hint(_msg("x" * 4001 + " src/auth.ts"))
        assert hint
        assert "src/auth.ts" in hint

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
    def test_deferred_nennt_code_search_als_bridge_und_kein_eager(self):
        hint = _build_intent_hint(["src/auth.ts"])
        # 0.6.141: auch code_search ist deferred — die alte Zeile "(eager)" war falsch.
        assert "(eager)" not in hint
        assert '"name":"code_search"' in hint
        assert '"op":"overview"' in hint
        # Ohne diese Bloecke kostet jeder deferred Dispatcher erst
        # tool_search + tool_describe — genau die zwei Turns, die cat gewinnen.
        assert "tool_call(" in hint
        for tool in ("code_lsp", "code_graph", "code_edit", "code_review", "code_git", "code_meta"):
            assert tool in hint

    def test_alle_acht_bloecke_sind_gueltiges_json(self):
        hint = _build_intent_hint(["src/auth.ts"])
        blocks = re.findall(r"tool_call\((\{.*?\})\)", hint)
        assert len(blocks) == 8, f"erwartet 8 Bridge-Bloecke, gefunden {len(blocks)}"
        names = set()
        for raw in blocks:
            payload = json.loads(raw)  # echtes JSON, ohne Platzhalter im Geruest
            call = payload["calls"][0]
            names.add(call["name"])
            assert call["name"].startswith("code_")
            if call["name"] == "code_review":
                # diff_analysis prueft (path/".git") — der Block braucht das Repo,
                # nicht die Datei (sonst "Not a git repository" im echten Repo).
                assert call["arguments"]["path"] == "<repo>"
            elif call["name"] == "code_meta":
                # workspace_symbols braucht den Projektanker: ohne path nimmt der
                # Handler Path.cwd() im Gateway (~/.hermes) — falscher Workspace.
                assert call["arguments"]["op"] == "workspace_symbols"
                assert call["arguments"]["path"] == "src/auth.ts"
                assert call["arguments"]["query"] == "<sym>"
            else:
                assert call["arguments"]["path"] == "src/auth.ts"
        assert "code_search" in names, "code_search fehlt als Bridge-Block"
        assert "code_meta" in names, "code_meta fehlt als Bridge-Block"

    def test_ops_liste_aller_dispatcher_im_hint(self):
        """Die Op-Oekonomie (70 Ops, ~20 genutzt) muss in der Frage stehen."""
        hint = _build_intent_hint(["src/auth.ts"])
        assert "Ops je Dispatcher (ohne help/batch):" in hint
        for tool in ("code_search: ", "code_lsp: ", "code_graph: ", "code_edit: ",
                     "code_review: ", "code_git: ", "code_meta: "):
            assert tool in hint, f"{tool} fehlt in der Op-Liste"
        assert "blast_radius" in hint
        assert "security_scan" in hint
        assert "workspace_symbols" in hint

    def test_git_bloecke_fehlen_ausserhalb_eines_repos(self, tmp_path):
        target = tmp_path / "service.ts"
        target.write_text("export const a = 1\n")
        hint = _build_intent_hint([str(target)])
        assert '"name":"code_review"' not in hint
        assert '"name":"code_git"' not in hint
        assert "keinem Git-Repo" in hint

    def test_git_bloecke_mit_repo_und_repo_pfad(self, tmp_path):
        (tmp_path / ".git").mkdir()
        target = tmp_path / "service.ts"
        target.write_text("export const a = 1\n")
        hint = _build_intent_hint([str(target)])
        assert '"name":"code_review"' in hint
        assert '"name":"code_git"' in hint
        payloads = [json.loads(raw) for raw in re.findall(r"tool_call\((\{.*?\})\)", hint)]
        review = [p["calls"][0] for p in payloads if p["calls"][0]["name"] == "code_review"]
        assert review and review[0]["arguments"]["path"] == str(tmp_path)

    def test_diagnostics_note_ist_genannt(self):
        hint = _build_intent_hint(["src/auth.ts"])
        assert "AST-Heuristik" in hint
        assert "tsc --noEmit" in hint

    def test_eager_zweig_nennt_direkte_aufrufe_ohne_bridge(self, monkeypatch):
        """tool_search aus: kein tool_call (den Bridge-Tool gibt es dann nicht)."""
        monkeypatch.setenv("CODE_INTEL_BRIDGE_MODE", "0")
        hint = _build_intent_hint(["src/auth.ts"])
        assert 'code_search op="overview"|"symbols"' in hint
        assert 'code_lsp op="diagnostics"' in hint
        assert 'code_meta op="workspace_symbols"' in hint
        assert "Ops je Dispatcher (ohne help/batch):" in hint
        assert "tool_call(" not in hint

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


class TestBridgeModeDetection:
    def test_env_override_gewinnt(self, monkeypatch):
        from code_intel import hooks as _hooks

        monkeypatch.setenv("CODE_INTEL_BRIDGE_MODE", "1")
        assert _hooks._tool_search_defers_code_tools() is True
        monkeypatch.setenv("CODE_INTEL_BRIDGE_MODE", "0")
        assert _hooks._tool_search_defers_code_tools() is False

    def test_ohne_override_faellt_auf_bridge(self, monkeypatch):
        """Import des Host-Moduls scheitert -> Bridge-Form (so steht die Installation)."""
        from code_intel import hooks as _hooks

        monkeypatch.delenv("CODE_INTEL_BRIDGE_MODE", raising=False)
        monkeypatch.setitem(sys.modules, "tools.tool_search", None)
        assert _hooks._tool_search_defers_code_tools() is True


class TestSteeringSection:
    def test_sektion_nennt_bridge_statt_all_seven(self):
        """Die Sektion steht in jedem System-Prompt — sie darf nichts Falsches sagen."""
        from code_intel import _register_steering_section

        captured = {}

        class _Ctx:
            def register_system_prompt_section(self, section_id, text):
                captured["text"] = text

        _register_steering_section(_Ctx())
        text = captured["text"]
        assert "All seven are in the tool set" not in text
        assert "tool_call(" in text
        assert '"name":"code_search"' in text

    def test_deutsche_aliase_mit_englischen_suchworten(self):
        """0.6.154: tool_search ist lexikalisch (6 deferred, 0/7 dt. Treffer).

        Die Sektion (kein Schema-Budget) nennt je Dispatcher deutsche Stichworte
        mit den englischen Tool-/Op-Namen in Klammern, damit das Modell den
        Query richtig formuliert.
        """
        from code_intel import _register_steering_section

        captured = {}

        class _Ctx:
            def register_system_prompt_section(self, section_id, text):
                captured["text"] = text

        _register_steering_section(_Ctx())
        text = captured["text"]
        deutsch = text.split("Deutsch ->", 1)[1]
        for wort in (
            "reference", "definition", "diagnostics", "signature", "type",
            "implementations", "callers", "callees", "impact", "dependency",
            "cycle", "rename", "refactor", "replace_body", "blame", "timeline",
            "git_diff_file", "merge_conflict_finder", "review_assistant",
            "diff_analysis", "security_scan", "duplicates", "index",
            "workspace_symbols", "dependency_risk", "generate_tests",
            "docstring_generate", "overview", "symbols", "search_by_error",
        ):
            assert wort in deutsch, wort
        for tool in ("code_lsp", "code_graph", "code_edit", "code_git",
                     "code_review", "code_meta", "code_search"):
            assert f"`{tool}`" in deutsch, tool
        assert "englische Tool-/Op-Namen suchen" in deutsch

    def test_sektion_bleibt_unter_dem_zeichenbudget(self):
        """Sektion steht in jedem System-Prompt — Budget 3.400 Zeichen (0.6.154)."""
        from code_intel import _register_steering_section

        captured = {}

        class _Ctx:
            def register_system_prompt_section(self, section_id, text):
                captured["text"] = text

        _register_steering_section(_Ctx())
        text = captured["text"]
        assert len(text) <= 3400, f"Sektion {len(text)} Zeichen > 3400"


class TestOpsUebersicht:
    def test_kaputte_gruppen_liefern_leere_zeile(self, monkeypatch):
        """Die Sektion darf nie brechen — fehlende GROUPS ergeben eine leere Zeile."""
        import sys
        import types

        from code_intel import _ops_uebersicht

        fake = types.ModuleType("code_intel.namespaces")  # kein GROUPS-Attribut
        monkeypatch.setitem(sys.modules, "code_intel.namespaces", fake)

        assert _ops_uebersicht() == ""

    def test_sektion_listet_die_ops_aller_dispatcher(self):
        from code_intel import _ops_uebersicht

        ops = _ops_uebersicht()
        for tool in ("code_search", "code_lsp", "code_graph", "code_edit",
                     "code_review", "code_git", "code_meta"):
            assert f"{tool}: " in ops
        # genau die Ops, die vorher nie genutzt wurden
        assert "blast_radius" in ops
        assert "security_scan" in ops
        assert "workspace_summary" in ops
        # help/batch sind Boilerplate und stehen nicht in der Uebersicht
        assert "|help" not in ops and "help|" not in ops

    def test_sektion_enthaelt_die_ops_zeile(self):
        from code_intel import _register_steering_section

        captured = {}

        class _Ctx:
            def register_system_prompt_section(self, section_id, text):
                captured["text"] = text

        _register_steering_section(_Ctx())
        assert "Ops je Dispatcher" in captured["text"]

    def test_eager_sektion_kurz_ohne_ops_zeile(self, monkeypatch):
        """A4: alle 8 eager -> op-Enum steht im Schema, Ops-Liste waere redundant."""
        from code_intel import _register_steering_section
        from code_intel import hooks as _hooks

        names = {"code_search", "code_lsp", "code_graph", "code_edit",
                 "code_review", "code_git", "code_meta", "bughunt"}
        monkeypatch.setattr(_hooks, "_tool_search_eager_dispatchers", lambda: names)
        captured = {}

        class _Ctx:
            def register_system_prompt_section(self, section_id, text):
                captured["text"] = text

        _register_steering_section(_Ctx())
        text = captured["text"]
        assert "Ops je Dispatcher" not in text
        assert "Deutsch -> Dispatcher" in text
        assert len(text) <= 1800, len(text)


class TestIntentOps:
    def test_umbenennen_nennt_rename(self):
        from code_intel.hooks import _intent_ops_hinweis

        assert "code_edit op=rename" in _intent_ops_hinweis("bitte umbenennen der Funktion foo")

    def test_wer_benutzt_nennt_references(self):
        from code_intel.hooks import _intent_ops_hinweis

        assert "code_lsp op=references" in _intent_ops_hinweis("wer benutzt diese Funktion?")

    def test_blame(self):
        from code_intel.hooks import _intent_ops_hinweis

        assert "code_git op=git_blame" in _intent_ops_hinweis("git blame fuer Zeile 10")

    def test_security_scan(self):
        from code_intel.hooks import _intent_ops_hinweis

        assert "code_review op=security_scan" in _intent_ops_hinweis("security-check dieser datei")

    def test_ohne_signal_leer(self):
        from code_intel.hooks import _intent_ops_hinweis

        assert _intent_ops_hinweis("lies die Datei") == ""

    def test_hint_nennt_passende_op(self):
        hint = _code_intent_hint(_msg("analysiere src/auth.ts und umbenennen die Funktion"))
        assert "Passende Ops zur Frage" in hint
        assert "code_edit op=rename" in hint


class TestEagerCodeSearch:
    """0.6.152: code_search steht direkt im Tool-Set — kein Bridge-Block dafuer."""

    def test_eager_set_aus_host_liste(self, monkeypatch):
        import types

        from code_intel.hooks import _tool_search_eager_dispatchers

        fake = types.ModuleType("toolsets")
        fake._HERMES_CORE_TOOLS = ["terminal", "code_search"]
        monkeypatch.setitem(sys.modules, "toolsets", fake)
        assert _tool_search_eager_dispatchers() == {"code_search"}

    def test_ohne_host_modul_bleibt_deferred(self, monkeypatch):
        from code_intel.hooks import _tool_search_eager_dispatchers

        monkeypatch.setitem(sys.modules, "toolsets", None)
        assert _tool_search_eager_dispatchers() == set()

    def test_hint_nutzt_direkten_aufruf_fuer_code_search(self, monkeypatch):
        import types

        fake = types.ModuleType("toolsets")
        fake._HERMES_CORE_TOOLS = ["code_search"]
        monkeypatch.setitem(sys.modules, "toolsets", fake)

        hint = _build_intent_hint(["src/auth.ts"])
        assert 'code_search(op="overview", path="src/auth.ts")' in hint
        assert '"name":"code_search"' not in hint
        assert "Direkt im Tool-Set: code_search" in hint
        blocks = re.findall(r"tool_call\((\{.*?\})\)", hint)
        assert len(blocks) == 7, f"6 uebrige Dispatcher + review/git erwartet, {len(blocks)}"
        for raw in blocks:
            call = json.loads(raw)["calls"][0]
            assert call["name"] != "code_search"
            assert call["name"].startswith("code_")

    def test_sektion_nennt_code_search_direkt_wenn_eager(self, monkeypatch):
        import types

        from code_intel import _register_steering_section

        fake = types.ModuleType("toolsets")
        fake._HERMES_CORE_TOOLS = ["code_search"]
        monkeypatch.setitem(sys.modules, "toolsets", fake)
        captured = {}

        class _Ctx:
            def register_system_prompt_section(self, section_id, text):
                captured["text"] = text

        _register_steering_section(_Ctx())
        text = captured["text"]
        assert "`code_search` is a direct tool" in text
        assert '"name":"code_lsp"' in text

    def test_beide_eager_nennt_alle_direkt_und_bridge_beispiel_aus_rest(self, monkeypatch):
        """0.6.162: code_search + code_lsp eager -> Bridge-Beispiel ist code_graph."""
        import types

        from code_intel import _register_steering_section

        fake = types.ModuleType("toolsets")
        fake._HERMES_CORE_TOOLS = ["code_search", "code_lsp"]
        monkeypatch.setitem(sys.modules, "toolsets", fake)
        captured = {}

        class _Ctx:
            def register_system_prompt_section(self, section_id, text):
                captured["text"] = text

        _register_steering_section(_Ctx())
        text = captured["text"]
        assert "`code_lsp`, `code_search` are direct tools" in text
        assert "The other 5 are deferred" in text
        assert '"name":"code_graph"' in text

    def test_hint_nutzt_direkte_aufrufe_fuer_beide_eager(self, monkeypatch):
        import types

        fake = types.ModuleType("toolsets")
        fake._HERMES_CORE_TOOLS = ["code_search", "code_lsp"]
        monkeypatch.setitem(sys.modules, "toolsets", fake)

        hint = _build_intent_hint(["src/auth.ts"])
        assert 'code_search(op="overview", path="src/auth.ts")' in hint
        assert 'code_lsp(op="diagnostics", path="src/auth.ts")' in hint
        assert "Direkt im Tool-Set: code_lsp, code_search" in hint
        blocks = re.findall(r"tool_call\((\{.*?\})\)", hint)
        for raw in blocks:
            call = json.loads(raw)["calls"][0]
            assert call["name"] not in ("code_search", "code_lsp")
        assert len(blocks) == 5, f"5 uebrige Dispatcher erwartet, {len(blocks)}"


class TestFolgeTurnIntent:
    """0.6.152 (C): kurze Folge-Nachrichten erben den Code-Intent der Vor-Nachricht."""

    HISTORY = [
        {"role": "user", "content": "analysiere src/auth.ts"},
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": "weiter"},
    ]

    def test_kurze_folgenachricht_erbt_intent(self):
        hint = _code_intent_hint({
            "user_message": "weiter",
            "conversation_history": self.HISTORY,
        })
        assert hint, "Hinweis fehlt im Folge-Turn"
        assert "src/auth.ts" in hint

    def test_ohne_vorherigen_code_intent_kein_hint(self):
        hint = _code_intent_hint({
            "user_message": "weiter",
            "conversation_history": [
                {"role": "user", "content": "wie beantrage ich Grundsicherungsgeld?"},
                {"role": "user", "content": "weiter"},
            ],
        })
        assert hint is None

    def test_lange_folgenachricht_ohne_signal_bleibt_stumm(self):
        hint = _code_intent_hint({
            "user_message": "y" * 401,
            "conversation_history": self.HISTORY[:-1] + [{"role": "user", "content": "y" * 401}],
        })
        assert hint is None

    def test_kurze_folgenachricht_mit_eigenem_pfad_nutzt_diesen(self):
        hint = _code_intent_hint({
            "user_message": "schau noch in lib/x.ts",
            "conversation_history": [
                {"role": "user", "content": "analysiere src/auth.ts"},
                {"role": "user", "content": "schau noch in lib/x.ts"},
            ],
        })
        assert hint
        assert "lib/x.ts" in hint
