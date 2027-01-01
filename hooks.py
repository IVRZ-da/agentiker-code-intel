"""pre_llm_call hook for code_intel — injects symbol context + diagnostics for mentioned files."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any, Optional

from ._hints import call_hint, dispatcher_surface

# Cache for pre_llm_call context lookups
_pre_llm_call_cache: dict = {}  # abs_path -> (text, timestamp, (mtime_ns, size))

# ---------------------------------------------------------------------------
# transform_tool_result (Auto-Begleiter, Plan codeintel-auto-begleiter)
# ---------------------------------------------------------------------------
# Hermes ruft ``transform_tool_result`` mit tool_name/args/result und Kontext-
# feldern NACH post_tool_call und VOR der Uebernahme ins Modell; der erste
# zurueckgegebene String gewinnt (model_tools._apply_transform_tool_result_hook).
# t1 = Hook-Punkt: patch/write_file auf Source liefern das Ergebnis unveraendert
# zurueck; t2 haengt Diagnostics an, t16 den Nudge.
# t5 (0.6.176): auch die code_edit-Einzeltools (deferred Default-Flaeche) —
# patch/write_file plus die 10 Tools mit ``path`` auf eine Source-Datei.
_AUTO_EDIT_TOOLS = (
    "patch", "write_file",
    "code_refactor", "code_batch_refactor", "code_rename", "code_replace_body",
    "code_insert_before", "code_insert_after", "code_move", "code_safe_delete",
    "code_format", "code_migration",
)

#: Zeitbudget des Anhangs (Task t2: harte Grenze ~2 s gesamt; der Hook laeuft im
#: Tool-Pfad jedes Edits, darf also nie auf einem LSP-Erststart haengen).
_AUTO_DIAG_TIMEOUT_S = 1.2
_AUTO_UNUSED_TIMEOUT_S = 0.8
_AUTO_APPEND_MAX = 320


def _with_timeout(fn, seconds: float):
    """``fn()`` mit harter Zeitgrenze; Timeout/Exception -> None (nie werfen)."""
    import threading

    box: dict = {}

    def _run() -> None:
        try:
            box["value"] = fn()
        except Exception as exc:  # noqa: BLE001 — Hook darf nie werfen
            box["error"] = exc

    worker = threading.Thread(target=_run, daemon=True)
    worker.start()
    worker.join(max(0.0, float(seconds)))
    if worker.is_alive() or "error" in box:
        return None
    return box.get("value")


def _auto_diagnostics_line(path: str, display: str) -> Optional[str]:
    """Kompakte Diagnostics-Zeile fuer eine eben bearbeitete Source-Datei.

    Nur echte Antworten (``method`` lsp/tsc, nicht ``degraded``): die AST-
    Heuristik meldet "0 diagnostics = nicht geprueft, nicht sauber" und taugt
    nicht als Fakt. 0 errors + 0 warnings -> None (kein Rauschen).
    """
    def _fetch():
        from .lsp_bridge import code_diagnostics_tool

        raw = code_diagnostics_tool(path=path, _raw=True)
        return json.loads(raw) if isinstance(raw, str) else raw

    diag = _with_timeout(_fetch, _AUTO_DIAG_TIMEOUT_S)
    if not isinstance(diag, dict) or diag.get("degraded"):
        return None
    if diag.get("method") not in ("lsp", "tsc"):
        return None
    errors = int(diag.get("errors") or 0)
    warnings = int(diag.get("warnings") or 0)
    if errors <= 0 and warnings <= 0:
        return None
    first = ""
    for entry in diag.get("diagnostics") or []:
        if not isinstance(entry, dict):
            continue
        message = str(entry.get("message") or "").strip().splitlines()
        msg = message[0][:120] if message else ""
        line = entry.get("line")
        first = f"L{line} {msg}".strip() if line is not None else msg
        break
    head = f"code_intel auto-diagnostics: {display}: {errors} errors"
    if warnings:
        head += f", {warnings} warnings"
    return (head + (f"; first: {first}" if first else ""))[:_AUTO_APPEND_MAX]


def _auto_unused_line(path: str, display: str) -> Optional[str]:
    """Knappe unused_finder-Zeile (ungenutzte Importe) fuer eine Datei."""
    def _fetch():
        from ._fmt import reset_output_mode, set_output_mode
        from .tools.unused import code_unused_finder_tool

        token = set_output_mode("json")
        try:
            raw = code_unused_finder_tool(path=path, kinds=["imports"])
        finally:
            reset_output_mode(token)
        return json.loads(raw) if isinstance(raw, str) else raw

    payload = _with_timeout(_fetch, _AUTO_UNUSED_TIMEOUT_S)
    if not isinstance(payload, dict):
        return None
    total = int(payload.get("total_unused") or 0)
    if total <= 0:
        return None
    names: list[str] = []
    for group in payload.get("files") or []:
        if not isinstance(group, dict):
            continue
        for item in group.get("unused") or []:
            if isinstance(item, dict) and item.get("name"):
                names.append(str(item["name"]))
            if len(names) >= 4:
                break
        if len(names) >= 4:
            break
    head = (
        f"code_intel unused: {', '.join(names[:4])}"
        if names
        else f"code_intel unused: {total} import(s)"
    )
    return (f"{head} — {call_hint('unused_finder', path=display)}")[:_AUTO_APPEND_MAX]


def on_transform_tool_result(**kwargs: Any) -> Optional[str]:
    """Haengt Zusatzinfos an das Ergebnis von patch/write_file auf Source-Dateien.

    Trigger: tool_name in ``patch``/``write_file``, ``args['path']`` ist Source
    (``policy.is_source_file``), Setting ``transform_enabled`` an, ``result`` ist
    ein String. Anhang (t2): auto-diagnostics + unused_finder-Zeile; ohne Treffer
    bleibt das Ergebnis unveraendert (t1-Vertrag).

    Fail-open: jede Exception -> None, das Original-Ergebnis bleibt.
    """
    try:
        tool_name = str(kwargs.get("tool_name") or "")
        args = kwargs.get("args")
        result = kwargs.get("result")
        # t16: anstehenden Nudge-Zusatz (Nudge-Zaehler, post_tool_call) anhaengen —
        # EINE Zeile, danach ist pending leer. Fuer Nicht-Edit-Tools ist das die
        # einzige Aenderung (sonst unveraendert None).
        if isinstance(result, str):
            if tool_name.startswith("code_"):
                # t4 R2: bei code_*-Tools läuft transform_tool_result VOR
                # post_tool_call — ein pending Nudge darf nicht am code_*-Ergebnis
                # haengen und keinen Session-Slot verbrauchen.
                st = _NUDGE_STATE.get(str(kwargs.get("session_id") or "-"))
                if st:
                    st["pending"] = ""
                    st["streak"] = 0
                nudge = ""
            else:
                nudge = _nudge_take(kwargs.get("session_id"))
            if nudge:
                result = result + "\n" + nudge
                if tool_name not in _AUTO_EDIT_TOOLS or not isinstance(args, dict):
                    return result
        if tool_name not in _AUTO_EDIT_TOOLS:
            return None
        if not isinstance(args, dict):
            return None
        from . import policy as _policy

        if not _policy.is_source_file(args.get("path")):
            return None
        from ._settings import get_setting

        if not get_setting("transform_enabled"):
            return None
        if not isinstance(result, str):
            return None
        display = str(args.get("path"))
        resolved = _resolve_guard_path(display, kwargs) or display
        extra = [
            line
            for line in (
                _auto_diagnostics_line(resolved, display),
                _auto_unused_line(resolved, display),
            )
            if line
        ]
        if not extra:
            return result
        return result + "\n" + "\n".join(extra)
    except Exception:  # noqa: BLE001 — ein defekter Hook darf keinen Turn brechen
        return None


def _file_stamp(path: str) -> tuple:
    """``(mtime_ns, size)`` der Datei — Cache-Invalidierung ohne Extra-Stat-Lauf.

    Fehlt die Datei, ist der Stempel ``(0, 0)``; ein spaeterer Treffer auf
    dieselbe Signatur ist dann unwahrscheinlich.
    """
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, 0)
_PRE_LLM_CALL_CACHE_MAX = 50
_PRE_LLM_CALL_CACHE_TTL = 120  # seconds

# Code keywords for quick-check filtering (DE + EN — die Sessions laufen deutsch)
_code_keywords = (
    'def ', 'class ', 'function ', 'import ', 'const ',
    '.py', '.ts', '.tsx', '.js', '.rs', '.rt', '.go', '.java',
    ' file', ' code', ' fix', ' refactor', ' test',
    'funktion', 'klasse', 'methode', 'modul', 'datei', 'symbol', 'schnittstelle',
    'referenz', 'aufrufer', 'abhängig', 'abhaengig', 'refactor', 'umbenenn',
    'bug', 'fehler', 'stacktrace', 'implementier', 'unit test', 'diagnose',
)

# Strenger als _code_keywords: loest den Kurzhinweis im Haupt-Agenten aus.
# Bewusst konservativ — der Text landet in JEDEM passenden Turn im Prompt.
_SRC_EXTS = "tsx|jsx|mjs|cjs|py|ts|js|go|rs|rt|kt|java|vue|svelte|css|scss|rb|php|sql"

_CODE_INTENT_RE = re.compile(
    r"(?i)(code[ _-]?intel|codebasis|codebase|quellcode"
    r"|\bdatei\b|\bfunktion\b|\bklasse\b|\bmethode\b|\bsymbol\b"
    r"|refactor|umbenenn|rename|callers?|callees?|referenzen"
    r"|dead ?code|ungenutzt|testabdeckung|coverage"
    r"|\.(" + _SRC_EXTS + r")\b)"
)

# Analyse-Verben allein sind zu breit ("analysiere den Mietvertrag"). Sie
# loesen den Hinweis deshalb nur zusammen mit einem Dateipfad aus.
# Genau dieser Fall schwieg bis 0.6.69: _CODE_INTENT_RE traf die Endung,
# danach brach `if _find_file_references(msg): return None` ab — 11 Injektionen
# in 30 Tagen. "analysiere src/auth.ts" ist aber der haeufigste Code-Auftrag.
_ANALYSIS_INTENT_RE = re.compile(
    r"(?i)(analysier|debugg|untersuch|nachvollzieh|prüfe|pruefe"
    r"|warum|weshalb|funktioniert nicht|schlägt fehl|schlaegt fehl)"
)


def _tool_search_defers_code_tools() -> bool:
    """True, wenn Hermes die Plugin-Tools (auch code_search) hinter tool_search legt.

    Quelle ist der Host (``tools/tool_search.py``: ``ToolSearchConfig.enabled`` +
    ``is_deferrable_tool_name``), nicht eine Annahme im Text. Ein Plugin-Tool ist
    immer deferrable; aktiv wird die Bridge, sobald tool_search nicht ``off`` ist.
    Faellt die Erkennung aus (andere Hermes-Version, Import nicht moeglich), gilt die
    Bridge-Form: so steht diese Installation, und sie ist die Form, die einen
    Dispatcher unabhaengig vom direkten Tool-Set erreichbar macht.
    Override: ``CODE_INTEL_BRIDGE_MODE=1`` / ``=0``.
    """
    override = os.environ.get("CODE_INTEL_BRIDGE_MODE", "").strip().lower()
    if override in ("1", "true", "on", "yes"):
        return True
    if override in ("0", "false", "off", "no"):
        return False
    try:
        from tools.tool_search import load_config_readonly

        # Plugin-Tools sind IMMER deferrable (is_deferrable_tool_name: kein Core-Tool,
        # Toolset nicht in _DIRECT_SURFACE_TOOLSETS). Sobald tool_search nicht "off"
        # ist, aktiviert der Host die Bridge — mehr ist hier nicht zu pruefen.
        return getattr(load_config_readonly(), "enabled", "off") != "off"
    except Exception:  # noqa: BLE001 — Hinweis darf nie brechen
        return True


def _tool_search_eager_dispatchers() -> set[str]:
    """Dispatcher, die der Host direkt im Tool-Set fuehrt (nicht deferred).

    ``__init__._mark_tools_eager`` traegt ``EAGER_TOOLS`` in
    ``toolsets._HERMES_CORE_TOOLS`` ein; der Host macht nur diese Tools eager.
    Ein direkter Aufruftext fuer ein deferred Tool und ein Bridge-Block fuer ein
    direkt gelistetes Tool sind beide falsch (die Bridge lehnt direkt gelistete
    Tools ab: "is a directly-listed tool, not a deferred one"). Deshalb wird die
    echte Host-Liste gelesen; fehlt sie, gilt konservativ "alles deferred".
    """
    try:
        from . import EAGER_TOOLS
    except Exception:  # noqa: BLE001
        return set()
    try:
        from . import _eager_tools

        eager_tools = _eager_tools()  # Setting eager_tools/Env (t6), Default alle 8
    except Exception:  # noqa: BLE001
        eager_tools = EAGER_TOOLS
    try:
        import toolsets  # type: ignore[import-not-found]

        core = getattr(toolsets, "_HERMES_CORE_TOOLS", None)
        if isinstance(core, (list, tuple, set, frozenset)):
            return {name for name in eager_tools if name in core}
    except Exception:  # noqa: BLE001 — kein Host-Modul: Bild wie vor 0.6.152
        pass
    return set()


def _git_root_status(path: str) -> tuple[bool, str]:
    """(ok, repo_root) fuer den Pfad — nur bei absoluten Pfaden pruefbar.

    Relative Pfade werden erst im Projektkontext aufgeloest (wie bei
    ``_resolve_file_path``); sie gelten als "moeglich → Bloecke zeigen".
    Ein absoluter Pfad ausserhalb jedes Git-Repos macht code_review/code_git
    unbrauchbar (live: ~/.hermes/plugins/* ist eine rsync-Kopie ohne .git).
    """
    if not os.path.isabs(path):
        return True, ""
    d = path if os.path.isdir(path) else os.path.dirname(path)
    while d and d != os.path.dirname(d):
        if os.path.exists(os.path.join(d, ".git")):
            return True, d
        d = os.path.dirname(d)
    return False, ""


# Intent -> passende Op. In 30 Tagen wurden ~20 von 70 Ops genutzt; impact,
# callees, blast_radius, security_scan, tests_for_symbol, unused_finder,
# duplicates, complexity ... nie. Der kopierfertige Block zeigt immer dieselben
# sieben Beispiele — diese Tabelle nennt die Op, die die Frage tatsaechlich braucht.
_INTENT_OPS: list[tuple[re.Pattern, str, str]] = [
    (re.compile(r"(?i)umbenenn|rename"), "code_edit", "rename (dry_run=true)"),
    (re.compile(r"(?i)wer (benutzt|nutzt|verwendet)|referenz|references"), "code_lsp",
     "references (path, line=N)"),
    (re.compile(r"(?i)\bblame\b|wer hat .*(ge(ä|ae)ndert|eingebaut)|historie"), "code_git",
     "git_blame (path, line=N)"),
    (re.compile(r"(?i)\breview\b|review_assistant|pr(ü|ue)fen|gegen main|\bpr\b|pull.?request"),
     "code_review", "review_assistant | diff_analysis | pr_impact (path=<repo>)"),
    (re.compile(r"(?i)impact|auswirkung|blast|was bricht|folgen"), "code_graph",
     "impact (path, symbol)"),
    (re.compile(r"(?i)aufrufer|callers|wer ruft"), "code_graph", "callers (path, symbol)"),
    (re.compile(r"(?i)\bcallees?\b|was ruft (die|der)"), "code_graph", "callees (path, symbol)"),
    (re.compile(r"(?i)komplexit|hot.?path|metrik|metrics"), "code_graph",
     "complexity|metrics|hot_paths"),
    (re.compile(r"(?i)security|sicherheit|schwachstelle|hardcoded"), "code_review", "security_scan"),
    (re.compile(r"(?i)duplikat|duplicate"), "code_review", "duplicates"),
    (re.compile(r"(?i)tests? (f(ü|ue)r|zu)|testabdeckung"), "code_review", "tests_for_symbol"),
    (re.compile(r"(?i)\bzykl|cycle|abh(ä|ae)ngigkeitsgraph|diagramm"), "code_graph",
     "cycle_detector | dependency_graph (format=tree|mermaid)"),
    (re.compile(r"(?i)\breindex\b|\bindex\b"), "code_meta", "index"),
    (re.compile(r"(?i)workspace|alle symbole"), "code_meta", "workspace_symbols"),
    (re.compile(r"(?i)dead ?code|ungenutzt|toter? code"), "code_review", "unused_finder"),
    # 0.6.153 (Adoption): Konzepte aus der Ops-Matrix, die bis 0.6.152 gar keinen
    # Trigger hatten (28 von 72 Ops mit 0 Calls in 30 Tagen). Jeder Op hier wurde
    # zuerst live geprobt (ok-Antwort mit den genannten Pflicht-Argumenten).
    (re.compile(r"(?i)stack.?trace|traceback|fehler ?(behandl|abgefangen|werfen)|fehlertyp|"
                r"error.?typ|wirft .*(error|exception)|raise|except|exceptions?"),
     "code_search", 'search_by_error error="<ErrorName>" (path)'),
    (re.compile(r"(?i)implementier|interface|abc\b"), "code_lsp",
     "implementations (path, line=N)"),
    (re.compile(r"(?i)type_definition|typedefinition|welcher typ|typ ?von|typen? von"), "code_lsp",
     "type_definition (path, line=N)"),
    (re.compile(r"(?i)signatur|welche parameter|parameter ?von|argumente ?von"), "code_lsp",
     "signatures (path, line=N)"),
    (re.compile(r"(?i)was hat sich ge(ä|ae)ndert|uncommittet|unstaged|\bstaged\b|git diff|"
                r"diff (der|dieser|von)|(ä|ae)nderungen an"), "code_git",
     "git_diff_file (path)"),
    (re.compile(r"(?i)verlauf|entwicklung|wann (wurde|kam|entstand)|seit wann"), "code_git",
     "timeline (path, line=N)"),
    (re.compile(r"(?i)merge.?konflikt|konfliktmarker|<<<<<<<"), "code_git", "merge_conflict_finder (path)"),
    (re.compile(r"(?i)abh(ä|ae)ngigkeitsrisiko|dependency.?risk|importrisiko|risikoscore|"
                r"wie riskant"), "code_meta", "dependency_risk (path)"),
    (re.compile(r"(?i)docstring|doku.?string|dokumentationskommentar"), "code_meta",
     "docstring_generate (path, line=N)"),
    (re.compile(r"(?i)test.?ger(ü|ue)st|tests? (schreiben|generieren)|test.?scaffold"), "code_meta",
     "generate_tests (path, line=N)"),
    (re.compile(r"(?i)graph.?query|wissensgraph|knowledge.?graph"), "code_graph",
     "graph_query (path, query=<…>)"),
    # t15 (Plan codeintel-auto-begleiter): Bug-Hunt-Auftraege -> bughunt-Workflow.
    (re.compile(r"(?i)\bbughunt\b|bug.?hunt|bug.?suche|\bfinde? (bugs?|fehler)\b|"
                r"\bauditiere?\b|code.?audit|sicherheits?audit|\bprüfe? .*auf (bugs?|fehler)"),
     "bughunt", "start (path=<repo>) \u2192 scan \u2192 triage \u2192 verify \u2192 fix \u2192 report"),
    # t5 (P1): Trigger fuer find/repo_map und Konstanten-/Wert-Aenderung fehlten.
    (re.compile(r"(?i)\bwo (ist|steht|liegt|wird)\b|find(e|et)? .*(funktion|klasse|methode|symbol)|"
                r"suche .*(symbol|funktion|klasse)"), "code_search", "find (path, query)"),
    (re.compile(r"(?i)(ü|ue)berblick|projektstruktur|repo.?map|wie ist .* aufgebaut|"
                r"wo fange ich an"), "code_meta", "repo_map (path)"),
    (re.compile(r"(?i)konstant|modul.?variable|default.?wert|wert (ändern|aendern|ersetzen)|"
                r"literal"), "code_edit", "replace_body (path, symbol, new_body)"),
    (re.compile(r"(?i)\b(lediglich|nur) (die )?zeile|zeile \d+ (ändern|aendern|ersetzen)|"
                r"\bsource.?edit\b"), "code_edit",
     "replace_body | refactor | insert_after (dry_run=true zuerst)"),
]


def _intent_ops_hinweis(msg: str) -> str:
    """Zeile mit den Ops, die zu dieser Frage passen — leer, wenn kein Signal."""
    if not msg:
        return ""
    treffer: list[str] = []
    for pat, tool, op in _INTENT_OPS:
        if pat.search(msg):
            entry = f"{tool} op={op}"
            if entry not in treffer:
                treffer.append(entry)
    if not treffer:
        return ""
    return "Passende Ops zur Frage: " + "; ".join(treffer[:4]) + "."


def _dispatcher_ops_line() -> str:
    """Alle Ops je Dispatcher (ohne help/batch) fuer den Intent-Hint.

    Einzige Quelle ist ``__init__._ops_uebersicht`` (liest ``namespaces.GROUPS``);
    die System-Prompt-Sektion und der Turn-Hint zeigen damit denselben Text.
    Im deferred Modus steht nur ein Ein-Zeilen-Katalogtext je Tool im
    tool_search-Manifest; diese Zeile setzt die Ops-Oekonomie (70 Ops, ~20
    genutzt) in den Kontext der konkreten Code-Frage — kostet nur in
    Code-Intent-Turns und kein Schema-Budget.
    """
    try:
        from . import _ops_uebersicht

        return _ops_uebersicht() or ""
    except Exception:  # noqa: BLE001 — Hinweis darf nie brechen
        return ""


def _build_intent_hint(paths: list[str], ops_hint: str = "") -> str:
    """Kopierfertiger Aufrufplan statt Prosa.

    Scout gewinnt den Wettbewerb um Aufmerksamkeit, weil sein Hinweis den
    fertigen ``tool_call``-Block enthaelt (852 Calls gegen 166). Hier dasselbe.
    Seit tool_search aktiv ist (0.6.141: alle sieben Dispatcher deferred) steht
    ``code_search`` NICHT im Tool-Set — der Hinweis nennt es deshalb als
    Bridge-Block, nicht mehr als direkten Aufruf. Ob direkt oder Bridge,
    entscheidet :func:`_tool_search_defers_code_tools`.
    """
    try:
        from .namespaces import namespaces_enabled

        if not namespaces_enabled():
            # Legacy-Modus: 70 Einzeltools, kein Dispatcher. Ein Hint, der
            # code_search/code_lsp nennt, zeigt dort ins Leere.
            legacy_path = paths[0] if paths else "<datei>"
            return (
                "## code_intel (Code-Frage, Legacy-Tools)\n"
                f'code_symbols(path="{legacy_path}")      Symbole + Zeilennummern\n'
                f'code_definition(path="{legacy_path}", line=N)\n'
                f'code_references(path="{legacy_path}", line=N)   wer nutzt das\n'
                f'code_capsule(path="{legacy_path}", line=N)      Signatur + Top-Referenzen\n'
                "read_file nur fuer exakte Zeilenbereiche. Fehlerursache nennen, "
                "nicht auf grep ausweichen."
            )
    except Exception:  # noqa: BLE001 — Hinweis darf nie brechen
        pass
    path = paths[0] if paths else "<datei>"
    extra = ""
    if len(paths) > 1:
        extra = "\n  weitere Pfade: " + ", ".join(paths[1:])
    ops_line = _dispatcher_ops_line()
    git_ok, repo = _git_root_status(path)
    # diff_analysis prueft (path/".git") (tools/diff_analysis.py) — es braucht das
    # Repo-Verzeichnis, nicht die Datei. Der Block lieferte live immer
    # "Not a git repository", auch in einem echten Repo.
    diff_path = repo or "<repo>"

    def bridge(tool: str, args: dict) -> str:
        # Ein fertiger Bridge-Block je Dispatcher: ohne ihn kostet jeder
        # deferred Aufruf erst tool_search + tool_describe (~600 Tokens), und
        # genau diese zwei Turns sind der Grund, warum cat/grep gewinnt.
        payload = {"calls": [{"name": tool, "arguments": args}]}
        return "  tool_call(" + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ")"

    eager = _tool_search_eager_dispatchers()

    def call_line(tool: str, args: dict) -> str:
        """Direkt (eager) als Aufrufzeile, sonst kopierfertiger Bridge-Block.

        Die Bridge lehnt direkt gelistete Tools ab ("is a directly-listed
        tool, not a deferred one") — ein Bridge-Block fuer code_search waere
        also ein Fehlversuch, sobald die Markierung greift.
        """
        if tool in eager:
            kv = ", ".join(
                f'{k}={"true" if v is True else "false" if v is False else json.dumps(v, ensure_ascii=False)}'
                for k, v in args.items()
            )
            return f"  {tool}({kv})"
        return bridge(tool, args)

    diagnostics_note = (
        "diagnostics: nur lsp/tsc --noEmit (tsconfig); AST-Heuristik zaehlt nicht."
    )
    no_git_note = f"code_review/code_git fehlen: {path} liegt in keinem Git-Repo."

    # t5: Regel-Zeile — ohne sie blieb patch/write_file der Default fuer Code.
    edit_rule = (
        "Source-Edit: code_edit op=replace_body (auch Modul-Konstanten) | refactor | "
        "rename, dry_run=true; patch/write_file nur Nicht-Code/Multi-Symbol."
    )

    if not _tool_search_defers_code_tools():
        # tool_search aus: alle sieben stehen direkt im Tool-Set. Kein tool_call,
        # der Bridge-Tool existiert dann gar nicht.
        lines = [
            "## code_intel (Code-Frage)",
            f'code_search op="overview"|"symbols" path="{path}"',
            f'code_lsp op="diagnostics" path="{path}"',
            f'code_lsp op="references" path="{path}" symbol="<sym>"',
            f'code_graph op="callers" path="{path}" symbol="<sym>"',
            f'code_edit op="replace_body" path="{path}" symbol="<sym>" '
            f'new_body="<Definition>" dry_run=true',
            f'code_meta op="workspace_symbols" path="{path}" query="<sym>"',
            edit_rule,
        ]
        if git_ok:
            lines.append(f'code_review op="diff_analysis" path="{diff_path}"')
            lines.append(f'code_git op="git_blame" path="{path}" line=<Zeilennr>')
        else:
            lines.append(no_git_note)
        lines.append(diagnostics_note)
        if ops_line:
            lines.append(f"Ops je Dispatcher (ohne help/batch): {ops_line}")
        if ops_hint:
            lines.append(ops_hint)
        lines.append("read_file nur Zeilenbereiche; nicht auf grep ausweichen.")
        return "\n".join(lines) + extra

    blocks = [
        call_line("code_search", {"op": "overview", "path": path}),
        call_line("code_lsp", {"op": "diagnostics", "path": path}),
        call_line("code_lsp", {"op": "references", "path": path, "symbol": "<sym>"}),
        call_line("code_graph", {"op": "callers", "path": path, "symbol": "<sym>"}),
        call_line("code_edit", {"op": "replace_body", "path": path, "symbol": "<sym>",
                                "new_body": "<Definition>", "dry_run": True}),
        call_line("code_meta", {"op": "workspace_symbols", "path": path, "query": "<sym>"}),
    ]
    tail: list[str] = [edit_rule]
    if ops_line:
        tail.append(f"Ops je Dispatcher (ohne help/batch): {ops_line}")
    if git_ok:
        blocks.append(call_line("code_review", {"op": "diff_analysis", "path": diff_path}))
        blocks.append(call_line("code_git", {"op": "git_blame", "path": path, "line": "<Zeilennr>"}))
    else:
        tail.append(no_git_note)
    tail.append(diagnostics_note)
    if ops_hint:
        tail.append(ops_hint)
    tail.append("read_file nur Zeilenbereiche; nicht auf grep ausweichen.")
    if eager:
        head = (
            "## code_intel (Code-Frage)\n"
            "Direkt im Tool-Set: " + ", ".join(sorted(eager))
            + " — direkt aufrufen (kein tool_call).\n"
            "Uebrige Dispatcher deferred (tool_search aktiv) — kopierfertige Bridge-Aufrufe:\n"
        )
    else:
        head = (
            "## code_intel (Code-Frage)\n"
            "Dispatcher deferred (tool_search aktiv) — kopierfertige Bridge-Aufrufe:\n"
        )
    return (
        head
        + "\n".join(blocks) + "\n"
        + "\n".join(tail)
        + extra
    )


def _build_dir_intent_hint(dirs: list[str], ops_hint: str = "") -> str:
    """Kopierfertiger Aufrufplan fuer einen Projekt-/Verzeichnisauftrag.

    Gegenstueck zu :func:`_build_intent_hint` fuer Auftraege, die nur ein
    Projektverzeichnis nennen (z. B. Subagenten-Lane „am Projekt
    /home/jo/unitos-planer"): Struktur und Suche laufen direkt auf das
    Verzeichnis, Datei-Ops nennen Platzhalter bis zum ersten Treffer.
    """
    path = dirs[0] if dirs else "<projekt>"
    extra = ""
    if len(dirs) > 1:
        extra = "\n  weitere Projektpfade: " + ", ".join(dirs[1:])
    defers = _tool_search_defers_code_tools()
    eager = _tool_search_eager_dispatchers()

    def call_line(tool: str, args: dict) -> str:
        if not defers or tool in eager:
            kv = ", ".join(
                f'{k}={"true" if v is True else "false" if v is False else json.dumps(v, ensure_ascii=False)}'
                for k, v in args.items()
            )
            return f"  {tool}({kv})"
        payload = {"calls": [{"name": tool, "arguments": args}]}
        return "  tool_call(" + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ")"

    head = "## code_intel — Projektauftrag (vor read_file/grep nutzen)"
    lines = [
        head,
        call_line("code_search", {"op": "overview", "path": path}),
        call_line("code_search", {"op": "search", "query": "<Bezeichner>", "path": path}),
        call_line("code_search", {"op": "find", "query": "<Frage/Stichworte>", "path": path}),
        call_line("code_lsp", {"op": "diagnostics", "path": "<datei>"}),
        call_line("code_graph", {"op": "callers", "path": "<datei>", "symbol": "<sym>"}),
        "  Datei-Ops (diagnostics/callers/rename) nach dem ersten Treffer mit dem echten Pfad aufrufen;",
        "  read_file nur fuer exakte Zeilenbereiche, nicht auf grep/cat ausweichen.",
    ]
    if ops_hint:
        lines.append(ops_hint)
    return "\n".join(lines) + extra


_logger = logging.getLogger("agentiker_code_intel")


def _extract_last_user_message(messages: list) -> Optional[str]:
    """Find the last user message from the messages list."""
    for m in reversed(messages):
        if isinstance(m, dict) and m.get("role") == "user":
            content = m.get("content", "")
            if isinstance(content, str):
                return content
    return None


def _has_code_keywords(text: str) -> bool:
    """Quick-check: does the text contain code-related keywords?"""
    return any(kw in text.lower() for kw in _code_keywords)


# Pfad-Muster einmal definiert: Intent-Regex und Pfad-Erkennung muessen
# dieselben Endungen kennen, sonst erkennt der eine Teil, was der andere
# verwirft (.css/.scss fehlten in _CODE_INTENT_RE).
_REF_PATTERN = (
    r'(?:^|[\s"\'`({])((?:@/|\./|/)?[\w/_.-]+\.(?:'
    + _SRC_EXTS
    + r'))(?!\w)'
)
_REF_PATTERN_DIR = (
    r'(?:^|[\s"\'`({])((?:@/|\./)?[\w/_.-]+/(?:[\w/_.-]+\.(?:'
    + _SRC_EXTS
    + r")))" +
    r'(?!\w)'
)


def _find_file_references(text: str) -> list[str]:
    """Dateipfade aus dem Text, laengste Endung zuerst.

    Mit ``ts`` vor ``tsx`` machte die Alternation aus ``app/page.tsx`` das
    Fragment ``app/page.ts`` — der Pfad existiert nicht, also injizierte der
    Hook keinen Symbolkontext und ``code_search path=…`` antwortete
    "Path not found".
    """
    refs = re.findall(_REF_PATTERN, text)
    if not refs:
        refs = re.findall(_REF_PATTERN_DIR, text)
    return refs[:3]


_DIR_TOKEN_RE = re.compile(
    r"(?<![\w./-])((?:~|\.{1,2})?/[\w@+.-]+(?:/[\w@+.-]+)*/?)"
)
_SKIP_SOURCE_DIRS = frozenset({
    ".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build",
    ".next", ".turbo", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "site-packages", "target", "vendor",
})


def _find_directory_references(text: str) -> list[str]:
    """Projekt-/Verzeichnispfade aus einem Auftrag (existierend, mit Source).

    Nur absolute, ``~``- oder ``./``/``../``-Pfade: freie Woerter wie
    ``src/auth`` sind relativ zum Gateway-cwd (~/.hermes) und wuerden ins Leere
    zeigen. Datei-Referenzen sind hier keine Treffer (os.path.isdir false).
    """
    out: list[str] = []
    for raw in _DIR_TOKEN_RE.findall(text or ""):
        for tok in (raw, raw.rstrip(".,:;!?")):
            if not tok or "//" in tok[1:]:
                continue
            cand = os.path.abspath(os.path.expanduser(tok))
            if not os.path.isdir(cand) or not _dir_has_source_near(cand):
                continue
            if cand not in out:
                out.append(cand)
            break
        if len(out) >= 3:
            break
    return out


def _resolve_file_path(fref: str) -> Optional[str]:
    """Resolve a file reference to an absolute path."""
    path = fref
    if path.startswith("@/"):
        cwd = os.getcwd()
        for prefix in ("src", "app", "lib", "components"):
            candidate = os.path.join(cwd, prefix, path[2:])
            if os.path.exists(candidate):
                path = candidate
                break
    if not os.path.isabs(path):
        path = os.path.join(os.getcwd(), path)
    if not os.path.exists(path):
        return None
    return os.path.abspath(path)


def _session_cwd(session_id: str) -> str:
    """cwd einer Session aus der state.db (read-only) — fuer relative Guard-Pfade.

    Der pre_tool_call-Hook laeuft im Gateway-Prozess (cwd ``~/.hermes``), die
    Session kann aber ein anderes Arbeitsverzeichnis haben (``sessions.cwd``).
    Ohne diesen Lookup geht ein relativer Pfad im Guard als "nicht aufloesbar"
    fail-open durch (gemessen 30 Tage: 2 relative read_file-Source-Pfade).
    """
    if not session_id:
        return ""
    home = ""
    try:
        from hermes_constants import get_hermes_home

        home = str(get_hermes_home())
    except Exception:  # noqa: BLE001 — ohne Hermes-Kontext gilt die Env
        home = ""
    if not home:
        home = os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes")
    db = os.path.join(home, "state.db")
    if not os.path.exists(db):
        return ""
    try:
        import sqlite3
        import urllib.parse

        # URI maskieren: ein '#'/'?'/'%' im Home-Pfad (Profilname) wuerde die
        # file:-URI sonst verstuemmeln und still auf eine falsche/leere DB zeigen.
        db_uri = "file:" + urllib.parse.quote(os.path.abspath(db)) + "?mode=ro"
        con = sqlite3.connect(db_uri, uri=True, timeout=0.5)
        try:
            row = con.execute(
                "select cwd from sessions where id=?", (session_id,)
            ).fetchone()
        finally:
            con.close()
        return str(row[0]) if row and row[0] else ""
    except Exception:  # noqa: BLE001 — Guard darf nie brechen
        return ""


_CD_RE = re.compile(
    r"(?:^|[;&|(]\s*)cd(?:\s+-[LP]+)?\s+(?:--\s+)?"
    r"(?:'([^']+)'|\"([^\"]+)\"|([^\s;&|]+))"
)


def _cd_base_dir(command: str, kwargs: dict | None, upto: int | None = None) -> str:
    """Verzeichnis, in dem ein ``cd <dir> && …``-Kommando laeuft.

    Verarbeitet cd-Wechsel der Reihe nach (``cd /repo && cd src && grep …``
    -> /repo/src) und beruecksichtigt nur cds VOR ``upto`` (ein ``cd /other``
    NACH dem grep darf dessen Basis nicht aendern). ``cd -P``/``cd --`` sind
    erlaubt. Ohne cd-Ziel: Session-cwd (oder Prozess-cwd).
    """
    base = _session_cwd(str((kwargs or {}).get("session_id") or "")) or os.getcwd()
    text = (command or "")[:(upto if upto is not None else len(command or ""))]
    mask = _quote_mask(text)
    for m in _CD_RE.finditer(text):
        cd_pos = text.find("cd", m.start(), m.end())
        if cd_pos >= 0 and mask[cd_pos]:
            continue  # "&& cd /tmp" in Anfuehrungszeichen ist kein cd
        raw = m.group(1) or m.group(2) or m.group(3) or ""
        if not raw or raw == "-":
            continue
        target = os.path.expanduser(raw)
        if not os.path.isabs(target):
            target = os.path.join(base, target)
        target = os.path.normpath(target)
        if os.path.isdir(target):
            base = target
    return base


def _resolve_guard_path(
    raw_path: str, kwargs: dict, command: str = "", at: int | None = None
) -> Optional[str]:
    """Pfad fuer den Guard aufloesen: cd-Ziel, Session-cwd, dann Prozess-cwd.

    ``_resolve_file_path`` nimmt das Prozess-cwd des Gateways (~/.hermes) —
    fuer ``cd /repo && grep foo src/a.ts`` oder Subagenten im Projekt waere das
    falsch (Payload blieb leer, 30d: 4,5 % Grep-Payload). Deshalb zuerst das
    cd-Ziel des Kommandos (an Position ``at``), dann die Session-cwd, erst
    danach die normale Aufloesung.
    """
    if raw_path.startswith("~"):
        raw_path = os.path.expanduser(raw_path)
    if not os.path.isabs(raw_path):
        bases: list[str] = []
        if command:
            bases.append(_cd_base_dir(command, kwargs, upto=at))
        cwd = _session_cwd(str((kwargs or {}).get("session_id") or ""))
        if cwd:
            bases.append(cwd)
        for base in bases:
            if not base:
                continue
            candidate = os.path.abspath(os.path.join(base, raw_path))
            if os.path.exists(candidate):
                return candidate
    return _resolve_file_path(raw_path)


def _format_symbol_summary(fref: str, sym_list: list) -> str:
    """Build a compact symbol summary string."""
    summary = f"[auto-context] {fref}: {len(sym_list)} symbols"
    for s in sym_list[:8]:
        name = s.get("name", "?")
        kind = s.get("kind", "")
        line = s.get("line", "")
        summary += f"\n  L{line} {kind} {name}"
    return summary


def _fetch_symbol_context(path: str, fref: str) -> Optional[str]:
    """Fetch symbol context + diagnostics for a file path."""
    from .code_tools import code_symbols_tool, detect_language
    from .lsp_bridge import code_diagnostics_tool as _diag_tool

    lang = detect_language(path)
    if not lang:
        return None

    parts = []
    try:
        symbols_json = code_symbols_tool(path=path, pattern="", include_body=False, _raw=True)
        symbols = json.loads(symbols_json) if isinstance(symbols_json, str) else symbols_json
        sym_list = symbols if isinstance(symbols, list) else symbols.get("symbols", [])
        if sym_list:
            parts.append(_format_symbol_summary(fref, sym_list))
    except Exception as e:
        _logger.debug("pre_llm_call: symbol fetch failed: %s", e)
        return None

    try:
        diag_json = _diag_tool(path=path, _raw=True)
        diag = json.loads(diag_json) if isinstance(diag_json, str) else diag_json
        if isinstance(diag, dict):
            errs = diag.get("errors", 0) or diag.get("diagnostic_count", 0)
            if errs:
                parts.append(f"  \u26a0 {errs} diagnostics")
    except Exception as e:
        _logger.debug("pre_llm_call: diagnostics failed: %s", e)

    return "\n".join(parts) if parts else None


def _process_file_ref(fref: str) -> Optional[str]:
    """Process a single file reference: check cache, fetch context, update cache."""
    abs_path = _resolve_file_path(fref)
    if abs_path is None:
        return None

    # Cache hit — nur wenn die Datei unveraendert ist. Vorher galt allein der
    # 120-s-TTL: nach einem Edit injizierte der Hook bis zu zwei Minuten lang
    # die alten Symbole in den Prompt (R7-26). ``pop`` statt ``del``, weil
    # zwei Threads denselben abgelaufenen Eintrag sehen konnten (KeyError).
    stamp = _file_stamp(abs_path)
    cached = _pre_llm_call_cache.get(abs_path)
    if cached:
        cached_text, cached_ts, cached_stamp = cached
        if (
            time.monotonic() - cached_ts < _PRE_LLM_CALL_CACHE_TTL
            and cached_stamp == stamp
        ):
            return cached_text
        _pre_llm_call_cache.pop(abs_path, None)

    # Fetch fresh context
    context = _fetch_symbol_context(abs_path, fref)
    if context:
        _pre_llm_call_cache[abs_path] = (context, time.monotonic(), stamp)
        if len(_pre_llm_call_cache) > _PRE_LLM_CALL_CACHE_MAX:
            _pre_llm_call_cache.pop(next(iter(_pre_llm_call_cache)), None)
    return context


def _last_user_text(kwargs: dict) -> Optional[str]:
    """Letzte Nutzernachricht aus den verschiedenen Hook-Payload-Formen.

    Der Host ruft ``pre_llm_call`` mit ``user_message`` und
    ``conversation_history`` auf (hermes_cli/hooks.py::_DEFAULT_PAYLOADS);
    ``messages`` gibt es nur bei aelteren Aufrufern.
    """
    last_msg: Optional[str] = None
    messages = kwargs.get("messages")
    if messages:
        last_msg = _extract_last_user_message(messages)
    if not last_msg:
        user_message = kwargs.get("user_message")
        if isinstance(user_message, str):
            last_msg = user_message
        elif isinstance(user_message, dict):
            last_msg = str(user_message.get("content") or "") or None
    if not last_msg:
        history = kwargs.get("conversation_history")
        if history:
            last_msg = _extract_last_user_message(history)
    return last_msg


def _pre_llm_call_inject_context(**kwargs: Any) -> Optional[str]:
    """Before the LLM prompt, inject compact context for files in the message."""
    try:
        last_msg = _last_user_text(kwargs)
        if not last_msg:
            return None

        if not _has_code_keywords(last_msg):
            return None

        file_refs = _find_file_references(last_msg)
        if not file_refs:
            return None

        context_parts = []
        for fref in file_refs:
            ctx = _process_file_ref(fref)
            if ctx:
                context_parts.append(ctx)

        return "\n".join(context_parts) if context_parts else None

    except Exception as e:
        logging.getLogger("agentiker_code_intel").debug("pre_llm_call hook error: %s", e)
        return None


def _has_code_intent(text: str) -> bool:
    """True, wenn der Text nach einer Code-Frage aussieht.

    Keyword-Treffer (``_CODE_INTENT_RE``) oder Dateipfad + Analyseverb.
    """
    if not text:
        return False
    if _CODE_INTENT_RE.search(text):
        return True
    return bool(_find_file_references(text) and _ANALYSIS_INTENT_RE.search(text))


def _previous_user_text(kwargs: dict, current: str) -> Optional[str]:
    """Letzte User-Nachricht vor *current* aus ``conversation_history``.

    Vergleich ueber den Text statt ueber einen Index: je nach Hermes-Version
    enthaelt die History die aktuelle Nachricht oder nicht.
    """
    hist = kwargs.get("conversation_history")
    if not isinstance(hist, list):
        return None
    for m in reversed(hist):
        if isinstance(m, dict) and m.get("role") == "user":
            content = m.get("content")
            if isinstance(content, str) and content != current:
                return content
    return None


def _code_intent_hint(kwargs: dict) -> Optional[str]:
    """Kopierfertiger Hinweis fuer eine Code-Frage im Haupt-Agenten.

    Zweck: Die Steering-Sektion steht einmal im System-Prompt und wird im
    Turn-Rauschen uebersehen. Scout injiziert seinen Hinweis bei jedem Turn —
    deshalb gewinnt es den Wettbewerb um Aufmerksamkeit. Dieser Hook zieht
    nach: nur bei erkanntem Code-Intent und nie in Subagenten (die haben ihre
    eigene Steering).

    Bis 0.6.69 brach der Hinweis ab, sobald ein Dateipfad im Text stand
    (``if _find_file_references(msg): return None``) — also genau im
    haeufigsten Fall. Ergebnis: 11 Injektionen in 30 Tagen gegen 36 des
    Konkurrenten. Jetzt wird der Pfad stattdessen in den fertigen Aufruf
    eingesetzt.

    0.6.152 (Adoption C): die 4000-Zeichen-Grenze fiel — 41 % der Code-Intent-
    Nachrichten (274 von 674 in 30 Tagen) waren laenger (Logpaste + Frage) und
    genau dort fehlte der Hinweis. Kurze Folge-Nachrichten ("weiter", "mach")
    erben den Intent der vorherigen User-Nachricht.
    """
    if kwargs.get("parent_session_id"):
        return None
    msg = _last_user_text(kwargs)
    if not msg:
        return None
    paths = _find_file_references(msg)
    intent_text = msg
    if not _has_code_intent(msg):
        # Folge-Turn einer Code-Session: nur kurze Nachrichten erben den
        # Intent (lange Nachrichten ohne Signal bleiben stumm — der Hint
        # kostet ~600 Tokens pro Turn).
        if len(msg) > 400:
            return None
        prev = _previous_user_text(kwargs, msg)
        if not prev or not _has_code_intent(prev):
            return None
        intent_text = prev
        paths = paths or _find_file_references(prev)
    # Absolute Pfade muessen existieren, sonst zeigt der Hinweis ins Leere
    # ("Path not found"). Relative Pfade bleiben stehen: sie werden erst im
    # Projektkontext des Tools aufgeloest, nicht im cwd des Hooks.
    usable = [
        p for p in paths
        if not os.path.isabs(p) or _resolve_file_path(p) is not None
    ]
    return _build_intent_hint(usable, _intent_ops_hinweis(intent_text))


def on_pre_llm_call(**kwargs: Any) -> Optional[str]:
    """Public wrapper for the pre_llm_call hook.

    Three jobs, one hook:

    * subagent steering — replaces the former patch of
      ``tools.delegate_tool._build_child_system_prompt``. A subagent turn is
      recognised by ``parent_session_id``; the text names the tool surface that
      the current mode actually publishes (7 dispatchers vs. 70 legacy tools),
    * a short intent hint for code questions in the parent session, and
    * file context injection (unchanged).
    """
    parts: list[str] = []
    steering = _child_steering_text(kwargs)
    if steering:
        parts.append(steering)
    child_hint = _child_intent_hint(kwargs)
    if child_hint:
        parts.append(child_hint)
    hint = _code_intent_hint(kwargs)
    if hint:
        parts.append(hint)
    context = _pre_llm_call_inject_context(**kwargs)
    if context:
        parts.append(context)
    bughunt_hint = _bughunt_intent_hint(kwargs)
    if bughunt_hint:
        parts.append(bughunt_hint)
    project_line = _project_context_line(kwargs)
    if project_line:
        parts.append(project_line)
    overview = _workspace_overview_line(kwargs)
    if overview:
        parts.append(overview)
    return "\n\n".join(parts) if parts else None


def _project_context_line(kwargs: dict) -> Optional[str]:
    """Kurzzeile: aktives Hermes-Projekt + Index-Status (Setting project_context_line).

    Default aus, nie in Subagenten (parent_session_id); jede Exception => None.
    """
    try:
        from ._settings import get_setting

        if not get_setting("project_context_line"):
            return None
        if kwargs.get("parent_session_id"):
            return None
        from . import projects_bridge as bridge

        record = bridge.active_project()
        path = bridge.active_project_path()
        if not isinstance(record, dict) or not path:
            return None
        name = str(record.get("name") or record.get("slug") or "").strip()
        slug = str(record.get("slug") or "").strip()
        label = name + (f" ({slug})" if slug and slug != name else "")
        index_text = ""
        try:
            from . import projects_status as status

            info = status._index_info(path)
            entries = (info.get("symidx") or {}).get("entries")
            bytes_total = int(info.get("bytes") or 0)
            if entries is None and not bytes_total:
                index_text = "Index: fehlt"
            else:
                index_text = f"Index: {bytes_total / 1_000_000:.1f} MB"
                if isinstance(entries, int):
                    index_text += f", {entries} Symbole"
        except Exception:  # noqa: BLE001 — Index-Status ist optional
            index_text = ""
        bits = [f"Projekt: {label}" if label else "Projekt", f"Ordner: {path}"]
        if index_text:
            bits.append(index_text)
        return "[code_intel] " + " · ".join(bits)
    except Exception:  # noqa: BLE001 — Zeile darf den Hook nie kippen
        return None


# ---------------------------------------------------------------------------
# Session-Start-Workspace-Uebersicht (t5, 0.6.176)
# ---------------------------------------------------------------------------
# pre_llm_call: in der ERSTEN User-Nachricht einer Eltern-Session, deren cwd
# ein Projekt ist (Marker .git/pyproject.toml/package.json/Cargo.toml/go.mod/
# setup.py), eine knappe Uebersicht (Dateien ~, Sprachen Top 3, Top-Ordner 5)
# mit Verweis auf code_meta op="workspace_summary". Einmal je (Session, Root);
# CODE_INTEL_SESSION_OVERVIEW=0 schaltet aus; bounded os.walk (600 Dateien).
_SESSION_OVERVIEW_SEEN: set[tuple[str, str]] = set()
_SESSION_OVERVIEW_MAX_ENTRIES = 400
_SESSION_OVERVIEW_MAX_CHARS = 400
_SESSION_OVERVIEW_MAX_FILES = 600
_SESSION_OVERVIEW_TIMEOUT_S = 0.6
_PROJECT_MARKER_FILES = (
    "pyproject.toml", "package.json", "Cargo.toml", "go.mod", "setup.py",
)
_OVERVIEW_EXT_LANG = {
    ".py": "python", ".ts": "typescript", ".tsx": "typescript",
    ".js": "javascript", ".jsx": "javascript", ".rs": "rust", ".go": "go",
    ".java": "java", ".rb": "ruby", ".php": "php", ".c": "c", ".h": "c",
    ".cpp": "c++", ".cs": "c#", ".sh": "shell", ".sql": "sql",
}
_OVERVIEW_SKIP_DIRS = frozenset({
    ".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build",
    "target", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".idea", ".next",
})


def reset_session_overview_state() -> None:
    """Test-Hook: Einmal-Merker der Session-Start-Uebersicht leeren."""
    _SESSION_OVERVIEW_SEEN.clear()


def _session_overview_enabled() -> bool:
    raw = os.environ.get("CODE_INTEL_SESSION_OVERVIEW", "1").strip().lower()
    return raw not in ("0", "false", "off", "no")


def _first_user_text(kwargs: dict) -> Optional[str]:
    """Text der einzigen User-Nachricht (None, wenn keine/mehrere/nicht Liste)."""
    messages = kwargs.get("messages")
    if not isinstance(messages, list):
        return None
    users = [
        m for m in messages
        if isinstance(m, dict) and m.get("role") == "user"
    ]
    if len(users) != 1:
        return None
    content = users[0].get("content")
    if isinstance(content, list):
        content = " ".join(
            str(part.get("text") or "")
            for part in content if isinstance(part, dict)
        )
    return content if isinstance(content, str) else ""


def _quick_workspace_facts(root: str) -> Optional[tuple[list[str], list[str], int]]:
    """(Sprachen Top 3, Top-Ordner 5, Dateizahl bis 600) oder None (kein Projekt)."""
    if not os.path.isdir(root):
        return None
    is_project = os.path.isdir(os.path.join(root, ".git")) or any(
        os.path.isfile(os.path.join(root, marker))
        for marker in _PROJECT_MARKER_FILES
    )
    if not is_project:
        return None
    counts: dict[str, int] = {}
    top: set[str] = set()
    total = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in _OVERVIEW_SKIP_DIRS and not d.startswith(".")
        )
        if dirpath == root:
            top.update(dirnames)
        for name in filenames:
            total += 1
            lang = _OVERVIEW_EXT_LANG.get(os.path.splitext(name)[1].lower())
            if lang:
                counts[lang] = counts.get(lang, 0) + 1
        if total >= _SESSION_OVERVIEW_MAX_FILES:
            break
    langs = [
        lang for lang, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    ]
    return langs, sorted(top)[:5], total


def _workspace_overview_line(kwargs: dict) -> Optional[str]:
    """Einmalige Session-Start-Uebersicht (eine Zeile <= 400 Zeichen) oder None."""
    try:
        if not _session_overview_enabled():
            return None
        if kwargs.get("parent_session_id"):
            return None
        user_text = _first_user_text(kwargs)
        if user_text is None or not _has_code_intent(user_text):
            return None
        session_id = str(kwargs.get("session_id") or "")
        root = _session_cwd(session_id) or os.getcwd()
        if not isinstance(root, str) or not root:
            return None
        root = os.path.normpath(root)
        key = (session_id or root, root)
        if key in _SESSION_OVERVIEW_SEEN:
            return None
        facts = _with_timeout(
            lambda: _quick_workspace_facts(root), _SESSION_OVERVIEW_TIMEOUT_S
        )
        if not facts:
            return None
        langs, top, total = facts
        if len(_SESSION_OVERVIEW_SEEN) >= _SESSION_OVERVIEW_MAX_ENTRIES:
            _SESSION_OVERVIEW_SEEN.clear()
        _SESSION_OVERVIEW_SEEN.add(key)
        label = os.path.basename(root.rstrip(os.sep)) or root
        bits = [f"[code_intel] Workspace {label}: ~{total} Dateien"]
        if langs:
            bits.append("Sprachen: " + ", ".join(langs))
        if top:
            bits.append("Top: " + ", ".join(top))
        detail = f" — Details: {call_hint('workspace_summary', path=root)}"
        return (" · ".join(bits) + detail)[:_SESSION_OVERVIEW_MAX_CHARS]
    except Exception:  # noqa: BLE001 — Uebersicht darf den Hook nie kippen
        return None


def _bughunt_intent_hint(kwargs: dict) -> Optional[str]:
    """Intent-/Session-Hinweis der bughunt-Domain (eine Pipeline, kein 2. Hook)."""
    try:
        from .bughunt._compat import intent as bughunt_intent

        return bughunt_intent.on_pre_llm_call(**kwargs)
    except Exception:  # noqa: BLE001 — Hinweis darf den Hook nie kippen
        return None


# ─── Subagent steering (replaces the delegate_tool prompt patch) ─────────────

_STEERING_NAMESPACED = (
    "## Code Intelligence (code_intel) — use before read_file/grep/patch\n"
    "All eight dispatchers are direct tools and take `op` like any listed tool: "
    "`code_search`, `code_lsp`, `code_graph`, `code_edit`, `code_review`, `code_git`, "
    "`code_meta`, `bughunt`. Never wrap them in `tool_call` (that is only for deferred "
    "tools). Output is JSON unless `format=\"panel\"`.\n"
    "- `code_search op=overview` — 'what is in this file' for ~300 chars instead of a "
    "full read_file; `op=symbols|search|capsule|find|todo_finder|explain` for the rest\n"
    "Projektauftrag mit Verzeichnis: zuerst code_search op=\"search\"/\"find\" path=\"<dir>\", "
    "nicht ganze Dateien lesen.\n"
    "- `code_lsp op=definition|references|hover|signatures|diagnostics` — navigation; "
    "edits run diagnostics automatically, call `op=diagnostics` only for details\n"
    "- `code_graph op=impact|callers|callees|dependency_graph` — blast radius before "
    "changing a symbol\n"
    "- Source edit (every change to code) -> `code_edit`: `op=replace_body` (whole "
    "definition of any symbol, also module-level constants), `op=refactor` (pattern/"
    "rewrite), `op=rename`, `op=insert_before|insert_after`, `op=safe_delete`; "
    "dry_run=true first. `patch`/`write_file` only for non-code files or hunks that "
    "span several symbols.\n"
    "- `code_review op=pr_impact|diff_analysis|security_scan` before commit; "
    "`code_git op=git_blame|timeline|git_log_symbol` for history\n"
    "read_file stays correct for exact line ranges and non-code files; use code_* for "
    "anything structural.\n"
)

_STEERING_LEGACY = (
    "## Code Intelligence (code_intel) — use before read_file/grep/patch\n"
    "AST/LSP-based tools, no false positives.\n"
    "- `code_symbols(path)`, `code_workspace_symbols(query)` — discovery instead of read_file\n"
    "- `code_definition(path, line)`, `code_references(path, line)`, `code_capsule(path, line)` — "
    "navigation instead of grep\n"
    "- `code_impact(path, line)` — blast radius before refactoring\n"
    "- `code_rename(path, line, new_name)`, `code_refactor(path, pattern, rewrite)` — semantic "
    "edits, dry-run by default\n"
    "- `code_diagnostics(path)` — LSP errors/warnings; run after editing\n"
)


def _child_steering_text(kwargs: dict) -> Optional[str]:
    """Steering block for a subagent turn, else ``None``.

    Only subagents get it: the parent session already carries the tool
    descriptions, and repeating them in every parent turn would cost tokens.
    """
    if not kwargs.get("parent_session_id"):
        return None
    try:
        from .namespaces import namespaces_enabled

        return _STEERING_NAMESPACED if namespaces_enabled() else _STEERING_LEGACY
    except Exception:  # noqa: BLE001 — steering must never break a turn
        return _STEERING_LEGACY


def _child_intent_hint(kwargs: dict) -> Optional[str]:
    """Kopierfertiger Aufrufplan mit den Pfaden aus dem Child-Auftrag.

    Die generische Steering oben nennt sieben Dispatcher, aber keinen Pfad —
    ein Subagent liest dann doch die ganze Datei. Gemessen (30 Tage): 209
    Subagenten-Sessions mit 15.156 Tool-Calls, davon 3.834 ``read_file`` auf
    Source-Dateien (mehr als im Haupt-Agenten), bei 266 code_*-Calls. Der Block
    setzt die konkreten Pfade ein, wie es der Haupt-Agent seit 0.6.75 bekommt.
    Nur im ersten Turn: danach steht er in der Historie, und Kinder sind kurz.
    """
    if not kwargs.get("parent_session_id"):
        return None
    if not kwargs.get("is_first_turn"):
        return None
    msg = _last_user_text(kwargs)
    if not msg or len(msg) > 4000:
        return None
    paths = _find_file_references(msg)
    usable = [
        p for p in paths
        if not os.path.isabs(p) or _resolve_file_path(p) is not None
    ]
    if not usable:
        # Projekt-/Verzeichnisauftraege („am Projekt /home/jo/unitos-planer")
        # haben keine Datei-Endung; ohne diesen Zweig bekam der Subagent nur
        # die generische Steering und las die Dateien trotzdem ganz.
        dirs = _find_directory_references(msg)
        if not dirs:
            return None
        try:
            from .namespaces import namespaces_enabled

            if not namespaces_enabled():
                return None
        except Exception:  # noqa: BLE001 — Hinweis darf nie brechen
            return None
        return _build_dir_intent_hint(dirs, _intent_ops_hinweis(msg))
    return _build_intent_hint(usable, _intent_ops_hinweis(msg))


# ─── pre_tool_call: terminal|grep auf Source-Code abfangen ───────────────────
#
# Warum: Die Red Line "kein grep fuer Source-Code" stand seit Monaten in SOUL.md
# und wurde zu 73 % ignoriert (gemessen 2026-11-30: 2.852 Source-greps in 90
# Tagen gegen 134 code_*-Aufrufe). Prosa aendert die Default-Wahl nicht — ein
# Guard schon: er kostet den falschen Aufruf und nennt den richtigen.
#
# Bewusst konservativ: nur `terminal`, nur grep/rg, nur wenn eine Source-Datei
# im Kommando steht, und nie bei Build-/Test-/Git-/System-Kontexten.

_SRC_EXT = re.compile(
    r"\.(py|ts|tsx|js|jsx|mjs|cjs|go|rs|rt|java|kt|rb|php|vue|svelte|css|scss|sql)\b"
)
# Kontexte, in denen grep im Terminal korrekt ist.
_ALLOWED = re.compile(
    r"systemctl|journalctl|dpkg|apt-|apt |ps aux|ps -|ss -|df -|free -|ip a|"
    r"nginx -t|docker |podman |ufw |fail2ban|/var/log/|/etc/|"
    r"\bpytest\b|\bnpm\b|\bpnpm\b|\byarn\b|\bnext build\b|\bgo test\b|"
    r"\bcargo\b|\bmake\b|\btsc\b|\beslint\b|\bruff\b|pre-commit|"
    r"git (log|diff|show|status|branch|tag|remote)|"
    r"hermes (plugins|status)|pip show|dpkg -l"
)
_GREP = re.compile(r"\b(grep|rg|ripgrep)\b")

# Lese-Kommandos, die eine ganze Datei in den Kontext ziehen. Gemessen (30 Tage):
# 5.923 solcher Aufrufe auf Source-Dateien — doppelt so viele wie read_file.
# Der Guard sah davon nichts, weil er nur grep/rg kannte.
_READ_CMD = re.compile(r"\b(cat|bat|less|more|nl|head|tail|sed|awk|tac|strings)\b")
# `sed -i` aendert Dateien; das ist kein Lesevorgang und wird nicht geblockt.
# Mehrere Flags davor (`sed -E -i`) muessen mit: sonst Fehlblockade.
_SED_EDIT = re.compile(r"\bsed\b[^|;]*\s-[a-zA-Z]*i\b|--in-place")
# `cat > datei` schreibt. Ein Block waere hier falsch. `2>/dev/null` ist
# dagegen KEIN Schreiben — ohne den Lookbehind war das ein freier Ausweg.
_REDIRECT_OUT = re.compile(r"\b(cat|tee)\s+[^|]*?(?<![0-9&])>")
# Source-Pfad im Original (nicht lowercased: er wird im Hinweis eingesetzt).
# `*` und `{}` gehoeren dazu: `cat src/*.ts` war sonst frei.
_SRC_PATH_RE = re.compile(
    r"(?i)[\w./@~*{},-]+\.(?:tsx|jsx|mjs|cjs|py|ts|js|go|rs|java|vue|svelte|css|scss|rb|php|sql)\b"
)
# Build-Artefakte sind per AST nicht rekonstruierbar und bleiben frei — sonst
# muesste man den Guard abschalten, um `cat dist/bundle.js` zu lesen.
_BUILD_ARTIFACTS = re.compile(
    r"node_modules|\bdist/|\.next/|\bbuild/|vendor/|\.min\.|\btarget/|\.bundle\."
)

# Kurzform (t3): Ursache + EIN konkreter Aufruf. Die 4-zeilige Menuekarte
# (_GUARD_MESSAGE) haengt nur noch dran, wenn kein konkreter Aufruf ableitbar
# ist (30d: 2568 Blocks = 4,8 Mio Zeichen, Ø ~1870 Zeichen; Ziel Ø <= 900).
_GUARD_SHORT = "🚫 code_intel Guard: `terminal | grep` auf Source-Code ist gesperrt."

_GUARD_MESSAGE = (
    "🚫 code_intel Guard: `terminal | grep` auf Source-Code ist gesperrt.\n"
    "Nutze stattdessen — ein Aufruf, praeziser, gleiche Kosten:\n"
    "  code_search op=\"symbols\" path=\"<datei>\"            Symbole einer Datei\n"
    "  code_search op=\"overview\" path=\"<datei>\"           Was steckt drin (300 Zeichen)\n"
    "  code_search op=\"search\" query=\"<name>\" path=\"<dir>\" Symbol im Baum finden\n"
    "  code_search op=\"batch\" path=\"<datei>\" ops=[{\"op\":\"overview\"},"
    "{\"op\":\"symbols\"}]   mehrere Fragen in EINEM Call\n"
    "Deferred, aber kopierfertig: tool_call({\"calls\":[{\"name\":\"code_lsp\","
    "\"arguments\":{\"op\":\"references\",\"path\":\"<datei>\",\"line\":N}}]})\n"
    "Erlaubt bleiben: Build-/Test-Logs, Git-Output, systemctl/journalctl/dpkg, "
    "/var/log, /etc. Abschalten: CODE_INTEL_GREP_GUARD=0"
)

# R56-03: Seit 0.6.176 ist der Default die Einzeltool-Flaeche (code_search hat
# dort kein op-Feld, die Dispatcher gibt es nur mit CODE_INTEL_NAMESPACES=1).
_GUARD_MESSAGE_LEGACY = (
    "🚫 code_intel Guard: `terminal | grep` auf Source-Code ist gesperrt.\n"
    "Nutze stattdessen — ein Aufruf, praeziser, gleiche Kosten:\n"
    '  code_symbols(path="<datei>")            Symbole einer Datei\n'
    '  code_overview(path="<datei>")           Was steckt drin (300 Zeichen)\n'
    '  code_search(query="<name>", path="<dir>") Symbol im Baum finden\n'
    '  code_references(path="<datei>", line=<N>) wer nutzt das\n'
    "Erlaubt bleiben: Build-/Test-Logs, Git-Output, systemctl/journalctl/dpkg, "
    "/var/log, /etc. Abschalten: CODE_INTEL_GREP_GUARD=0"
)


def _guard_message() -> str:
    """Menuekarte des terminal-Guards in der aktiven Tool-Flaeche."""
    return _GUARD_MESSAGE if dispatcher_surface() else _GUARD_MESSAGE_LEGACY


def _guard_enabled() -> bool:
    from ._settings import get_setting

    return bool(get_setting("grep_guard"))


# ---------------------------------------------------------------------------
# read_file-Guard
# ---------------------------------------------------------------------------
# Gemessen (30 Tage, state.db): 2.173 Voll-Reads auf Source-Dateien ohne
# offset/limit. Mit der alten Schwelle 300 gingen 1.380 davon durch (Median 128
# Zeilen, zusammen 190.626 Zeilen Kontext; 372 im Bereich 121-200, 354 in
# 201-300). Schwelle deshalb auf 120: kleine Dateien (<=120 Zeilen) bleiben frei,
# alles darueber braucht einen Zeilenbereich oder die Uebersicht.
_READ_FILE_GUARD_MIN_LINES = 120
#: R56-15: groesser ist kein Zeilenfenster mehr (Hermes-Default 2000 Zeilen).
_READ_RANGE_MAX_LIMIT = 2000


def _is_real_read_range(args: dict) -> bool:
    """R56-15: nur ein echtes, kleines Zeilenfenster ist ein "Bereich".

    Vorher galt jeder truthy ``offset``/``limit``-Wert als Bereich:
    ``offset=1`` allein (Hermes liest dann bis zu 2000 Zeilen ab 1),
    ``limit=100000``, ``offset="0"`` und ``offset=-5`` liefen als Voll-Read
    durch Policy und Guard. Ein Bereich braucht ein positives int-``limit``
    bis zur Guardschwelle; ``offset`` ist optional, muss dann aber >= 1 sein.
    """
    offset = args.get("offset")
    limit = args.get("limit")
    if limit is None:
        return False
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        return False
    if offset is not None:
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 1:
            return False
    # Hermes' Default-Seitengroesse ist 2000 Zeilen; ein "limit" darueber
    # (z. B. 100000) ist kein Fenster mehr, sondern ein Voll-Read.
    return limit < _READ_RANGE_MAX_LIMIT

_READ_FILE_GUARD_SHORT = (
    "🚫 code_intel Guard: ganze Source-Datei ({lines} Zeilen) ist gesperrt.\n"
    'Zeilenbereich: read_file(path="{path}", offset=1, limit=120)'
)

_READ_FILE_GUARD_MESSAGE = (
    "🚫 code_intel Guard: ganze Source-Datei ({lines} Zeilen) ist gesperrt.\n"
    "Ein Zeilenbereich ist immer erlaubt:\n"
    '  read_file(path="{path}", offset=1, limit=120)\n'
    "Uebersicht statt Datei-Dump:\n"
    '  code_search op="overview" path="{path}"    was steckt drin\n'
    '  code_search op="symbols" path="{path}"     Symbole + Zeilennummern\n'
    '  code_search op="capsule" path="{path}" symbol="<name>"   Signatur + Referenzen\n'
    "Abschalten: CODE_INTEL_READ_FILE_GUARD=0"
)

_READ_FILE_GUARD_MESSAGE_LEGACY = (
    "🚫 code_intel Guard: ganze Source-Datei ({lines} Zeilen) ist gesperrt.\n"
    "Ein Zeilenbereich ist immer erlaubt:\n"
    '  read_file(path="{path}", offset=1, limit=120)\n'
    "Uebersicht statt Datei-Dump:\n"
    '  code_overview(path="{path}")                    was steckt drin\n'
    '  code_symbols(path="{path}")                     Symbole + Zeilennummern\n'
    '  code_capsule(path="{path}", symbol="<name>")    Signatur + Referenzen\n'
    "Abschalten: CODE_INTEL_READ_FILE_GUARD=0"
)


def _read_file_guard_message(path: str, lines: int) -> str:
    """Menue des read_file-Guards ohne Payload, modusabhaengig (R56-03)."""
    template = (
        _READ_FILE_GUARD_MESSAGE if dispatcher_surface() else _READ_FILE_GUARD_MESSAGE_LEGACY
    )
    return template.format(path=path, lines=lines)


def _read_file_guard_enabled() -> bool:
    from ._settings import get_setting

    return _guard_enabled() and bool(get_setting("read_file_guard"))


def _count_lines(path: str, limit: int) -> int:
    """Zeilenzahl, hoechstens ``limit`` — grosse Dateien nicht komplett lesen."""
    n = 0
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                n += chunk.count(b"\n")
                if n >= limit:
                    return n
    except OSError:
        return 0
    return n


def _read_file_guard(kwargs: dict) -> Optional[dict]:
    """pre_tool_call: blockt den Voll-Read einer grossen Source-Datei."""
    if str(kwargs.get("tool_name") or "") != "read_file":
        return None
    if not _read_file_guard_enabled():
        return None
    args = kwargs.get("args") or {}
    if not isinstance(args, dict):
        return None
    if _is_real_read_range(args):
        return None  # Zeilenbereich: genau das Verhalten, das wir wollen
    raw_path = args.get("path")
    if not isinstance(raw_path, str) or not _SRC_EXT.search(raw_path):
        return None
    if _BUILD_ARTIFACTS.search(raw_path):
        return None
    resolved = _resolve_guard_path(raw_path, kwargs)
    if resolved is None:
        return None
    lines = _count_lines(resolved, _READ_FILE_GUARD_MIN_LINES + 1)
    if lines <= _READ_FILE_GUARD_MIN_LINES:
        return None
    _logger.warning(
        "code_intel read_file guard blocked: %s (%d Zeilen)", raw_path[:120], lines
    )
    payload = _overview_payload(resolved, raw_path)
    if payload:
        message = _READ_FILE_GUARD_SHORT.format(path=raw_path, lines=lines) + "\n\n" + payload
        _record_guard_usage("overview", kwargs)
    else:
        message = _read_file_guard_message(raw_path, lines)
    return {"action": "block", "message": message}


# ---------------------------------------------------------------------------
# search_files-Guard (nur Klartext-Bezeichner auf Source-Pfaden)
# ---------------------------------------------------------------------------
# Gemessen (30 Tage): 2.855 search_files-Calls, davon 2.390 mit Regex-Muster —
# die bleiben frei, code_search kann sie nicht ersetzen. 373 sind dagegen ein
# nackter Bezeichner ("_HERMES_CORE_TOOLS", "active_plan_id"): genau das, was
# ``code_search op=search`` als Wortsuche mit Symbolkontext liefert.
_PLAIN_IDENT = re.compile(r"^[A-Za-z_][\w.]*$")

_SEARCH_FILES_GUARD_SHORT = (
    "🚫 code_intel Guard: Suche nach einem Bezeichner ist gesperrt (Regex bleibt frei).\n"
    '  code_search op="search" query="{pattern}" path="{path}"'
)

_SEARCH_FILES_GUARD_SHORT_LEGACY = (
    "🚫 code_intel Guard: Suche nach einem Bezeichner ist gesperrt (Regex bleibt frei).\n"
    '  code_search(query="{pattern}", path="{path}")'
)


def _search_files_guard_message(pattern: str, path: str) -> str:
    """Blockkopf des search_files-Guards in der aktiven Tool-Flaeche (R56-03)."""
    template = (
        _SEARCH_FILES_GUARD_SHORT
        if dispatcher_surface()
        else _SEARCH_FILES_GUARD_SHORT_LEGACY
    )
    return template.format(pattern=pattern, path=path)


def _search_files_guard_enabled() -> bool:
    from ._settings import get_setting

    return _guard_enabled() and bool(get_setting("search_files_guard"))


def _dir_has_source(path: str) -> bool:
    """Gibt es im Verzeichnis (eine Ebene) ueberhaupt eine Source-Datei?"""
    try:
        with os.scandir(path) as it:
            for entry in it:
                if entry.is_file() and _SRC_EXT.search(entry.name):
                    return True
    except OSError:
        return False
    return False


def _dir_has_source_near(path: str) -> bool:
    """Source im Verzeichnis selbst oder einer direkten Unterebene.

    Projektwurzeln (unitos-planer: ``src/*.ts``; code_intel: Module im Root)
    haben selten Source direkt im Root, aber fast immer in ``src/``.
    """
    if _dir_has_source(path):
        return True
    try:
        with os.scandir(path) as it:
            for entry in it:
                if (
                    entry.is_dir(follow_symlinks=False)
                    and entry.name not in _SKIP_SOURCE_DIRS
                    and _dir_has_source(entry.path)
                ):
                    return True
    except OSError:
        return False
    return False


def _search_replacement(path: str, pattern: str) -> str:
    """Die Treffer gleich mitliefern — best effort, nie den Guard aufhalten.

    Gecacht in ``_REPLACEMENT_CACHE`` (Datei-Stempel bzw. 30-s-Fenster fuer
    Verzeichnisse): derselbe Block-Aufruf in einer Session kostet keinen
    zweiten code_search-Lauf.
    """
    try:
        try:
            if os.path.isdir(path):
                stamp = (0, int(time.time() // 30))
            else:
                st = os.stat(path)
                stamp = (st.st_mtime_ns, st.st_size)
        except OSError:
            stamp = (0, int(time.time() // 30))
        key = ("search", path, pattern)
        cached = _REPLACEMENT_CACHE.get(key)
        if cached and cached[0] == stamp:
            return cached[1]
        from ._fmt import reset_output_mode, set_output_mode
        from .tools.search_extractor import code_search_tool

        # json-Modus: im Default-Format ("panel") sind die ersten ~450 Zeichen
        # nur der Rich-Box-Kopf — bei _REPLACEMENT_MAX_CHARS=450 fehlten die
        # Trefferzeilen komplett (Review t3). JSON lesen, selbst knapp formatieren.
        token = set_output_mode("json")
        try:
            body = code_search_tool(path=path, query=pattern, max_results=20)
        finally:
            reset_output_mode(token)
        if not isinstance(body, str) or not body or "❌ Error" in body:
            return ""
        try:
            data = json.loads(body)
        except ValueError:
            return ""
        if not isinstance(data, dict) or data.get("status") == "error":
            return ""
        results = data.get("results") or []
        header = (
            f'--- {call_hint("search", query=pattern, path=path)} '
            "(Ergebnis schon hier, kein Turn noetig) ---\n"
        )
        is_dir = os.path.isdir(path)
        base = path.rstrip("/") + "/"
        lines: list[str] = []
        used = 0
        shown = 0
        for r in results:
            if not isinstance(r, dict):
                continue
            rpath = str(r.get("path") or r.get("file") or "")
            rline = r.get("line")
            rtext = " ".join(str(r.get("text") or "").split())
            if not rtext and rline is None:
                continue
            if len(rtext) > 120:
                rtext = rtext[:117] + "..."
            disp = ""
            if rpath and (is_dir or rpath != path):
                # Verzeichnis-Treffer ohne Dateipfad sind nicht zuordenbar
                # (Review t3 R2): Pfad relativ zur Suchwurzel voranstellen.
                disp = rpath[len(base):] if rpath.startswith(base) else rpath
            loc = ":".join(x for x in (disp, str(rline) if rline is not None else "") if x)
            item = f"{loc}: {rtext}" if loc else rtext
            # 32 Zeichen fuer den moeglichen Footer freihalten, damit die
            # Kappung ihn nicht abschneidet (Review t3 R2 low).
            if lines and used + len(item) + 1 + 32 > _REPLACEMENT_MAX_CHARS:
                break
            lines.append(item)
            used += len(item) + 1
            shown += 1
        if not lines:
            count = int(data.get("match_count") or 0)
            if not count:
                return ""
            lines.append(f"{count} Treffer (ohne Zeileninfo)")
            shown = 0
        rest = len(results) - shown
        if rest > 0:
            lines.append(f"… ({rest} weitere; gekuerzt)")
        cut = "\n".join(lines)
        if len(cut) > _REPLACEMENT_MAX_CHARS:
            cut = cut[: _REPLACEMENT_MAX_CHARS - 1].rstrip() + "…"
        text = header + cut
        _REPLACEMENT_CACHE[key] = (stamp, text)
        if len(_REPLACEMENT_CACHE) > _REPLACEMENT_CACHE_MAX:
            _REPLACEMENT_CACHE.pop(next(iter(_REPLACEMENT_CACHE)), None)
        return text
    except Exception:  # noqa: BLE001 — Ersatz darf nie brechen
        return ""


def _search_files_guard(kwargs: dict) -> Optional[dict]:
    """pre_tool_call: Klartext-Bezeichnersuche auf Source -> code_search."""
    if str(kwargs.get("tool_name") or "") != "search_files":
        return None
    if not _search_files_guard_enabled():
        return None
    args = kwargs.get("args") or {}
    if not isinstance(args, dict):
        return None
    if str(args.get("target") or "content").strip().lower() != "content":
        return None
    if args.get("file_glob"):
        # R56-19: wie decide_search — eine auf Nicht-Code-Dateien gefilterte
        # Suche (``*.json``/``*.md``) kann code_search nicht ersetzen.
        return None
    pattern = str(args.get("pattern") or "").strip()
    if not _PLAIN_IDENT.match(pattern):
        return None  # Regex, Glob, Alternation: code_search ersetzt das nicht
    raw_path = str(args.get("path") or ".")
    resolved = _resolve_guard_path(raw_path, kwargs)
    if resolved is None:
        return None
    if os.path.isdir(resolved):
        # R56-16: Projektwurzeln haben Source oft erst unter src/ — eine Ebene
        # zu wenig liess den Guard auf dem Repo-Root wirkungslos.
        if not _dir_has_source_near(resolved):
            return None
    elif not _SRC_EXT.search(resolved):
        return None
    _logger.warning(
        "code_intel search_files guard blocked: %s in %s", pattern[:60], raw_path[:120]
    )
    message = _search_files_guard_message(pattern, raw_path)
    payload = _search_replacement(resolved, pattern)
    if payload:
        message = message + "\n\n" + payload
        _record_guard_usage("search", kwargs)
    return {"action": "block", "message": message}


def _strip_quoted(command: str) -> str:
    """Entfernt den Inhalt von Anfuehrungszeichen.

    Ohne das blockte ``python3 -c "…open('hooks.py').read()…" | grep`` als
    »grep auf Source-Code«: das Wort ``grep`` und die Endung ``.py`` standen
    beide **im Python-Programm**, nicht im Shell-Aufruf (R9A-06/12).
    """
    out: list[str] = []
    quote: Optional[str] = None
    i = 0
    while i < len(command):
        ch = command[i]
        if quote:
            if ch == "\\" and quote == '"' and i + 1 < len(command):
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _heredoc_delimiter(line: str) -> str | None:
    """Delimiter eines echten Heredoc-Operators in dieser Zeile, sonst ``None``.

    R25-02: ``<<`` zaehlt nur ausserhalb von Quotes. ``python -c "x = y << n"``
    ist ein Bit-Shift, kein Heredoc — vorher setzte der Strip dort einen
    Delimiter, der nie wieder auftaucht, und alle Folgezeilen verschwanden aus
    der Analyse (``cat src/app.py`` danach blieb ungeblockt).
    """
    quote: str | None = None
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            i += 1
            continue
        if line.startswith("<<", i):
            # here-string (``<<<``) und Shift-Assign (``<<=``) sind keine Heredocs
            if line.startswith("<<<", i) or line.startswith("<<=", i):
                i += 3
                continue
            j = i + 2
            if j < n and line[j] == "-":
                j += 1
            while j < n and line[j] in " \t":
                j += 1
            # R26-05: ``<<\EOF`` ist ein gueltiger Heredoc (Backslash statt Quote);
            # Delimiter duerfen ausserdem Bindestriche enthalten (``END-OF-TEXT``).
            if j < n and line[j] == "\\":
                j += 1
            m = re.match(r"""(['"]?)([A-Za-z_][A-Za-z0-9_-]*)\1(?=\s|$)""", line[j:])
            if m:
                return m.group(2)
            i += 2
            continue
        i += 1
    return None


def _strip_heredocs(command: str) -> str:
    """Entfernt Heredoc-Koerper (``cat <<'EOF' … EOF``).

    R24-05: Der Koerper ist Text, kein Shell-Kommando. Vorher zerlegte
    ``_split_segments`` ihn an Zeilenumbruechen und wertete ``cat src/app.py``
    im Beispieltext als Leseoperation.
    """
    if "<<" not in command:
        return command
    kept: list[str] = []
    delimiter: str | None = None
    for line in command.split("\n"):
        if delimiter is not None:
            if line.strip().strip("'\"") == delimiter:
                delimiter = None
            continue
        found = _heredoc_delimiter(line)
        if found:
            delimiter = found
        kept.append(line)
    return "\n".join(kept)


# R26-05: Heredoc an eine Shell = ausgefuehrter Shell-Code (bleibt sichtbar).
_SHELL_NAMES = ("bash", "sh", "zsh", "dash", "ksh", "fish")


def _heredoc_to_shell(command: str) -> bool:
    """True, wenn ein Heredoc an eine SHELL geht (nicht an python/node/...).

    R26-05: ``bash <<EOF`` fuehrt den Body als Shell aus — der Body ist Code
    und muss geprueft werden. Der Body von ``python3 <<PY`` ist dagegen
    Python-Programm: ``for x in y`` oder ein ``.py``-Pfad darin ist weder ein
    Shell-Loop noch ein Shell-Read. Vorher blockte der Guard genau solche
    Kommandos (Adoption-Analyse 2026-12-30: 61 von 1.658 Terminal-Blocks).

    Kommando = erste Token der letzten Stufe vor ``<<`` (``bash -c x && python3
    <<PY`` ist Python, ``python3 sh.py <<PY`` auch — ``sh`` im Dateinamen zaehlt
    nicht) oder ein Pipe-Nachlauf ``<<EOF | bash`` (Review t1 Runde 4).
    """
    for line in command.split("\n"):
        if not _heredoc_delimiter(line):
            continue
        head = line.split("<<", 1)[0].lower()
        stage = _strip_quoted(re.split(r"&&|\|\||;|\|", head)[-1])
        if any(os.path.basename(w.strip("(){}")) in _SHELL_NAMES for w in stage.split()):
            return True
        after = line.split("<<", 1)[1]
        if re.search(r"\|\s*(?:bash|sh|zsh|dash|ksh|fish)\b", after):
            return True
    return False


def _split_segments(command: str, split_pipes: bool = True) -> list[str]:
    """Zerlegt eine Shell-Zeile an ``|``, ``||``, ``&&``, ``;`` und Zeilenumbruechen
    — aber nur ausserhalb von Anfuehrungszeichen.

    Ein naives ``re.split`` traf auch Trenner im Programmtext von
    ``python3 -c "…"``. Danach begann ein Segment mitten im String-Literal,
    ``_strip_quoted`` verlor den Quote-Zustand und der Programmtext wurde als
    Shell-Leseoperation gewertet (R23-02).

    ``split_pipes=False`` laesst eine Pipeline zusammen (R26-01): innerhalb einer
    Pipe-Kette teilen sich alle Glieder den Kontext, ``;``/``&&``/``||`` trennen
    dagegen eigenstaendige Kommandos.
    """
    segs: list[str] = []
    buf: list[str] = []
    quote: Optional[str] = None
    i = 0
    while i < len(command):
        ch = command[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < len(command):
                buf.append(command[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if command[i:i + 2] in ("||", "&&"):
            segs.append("".join(buf))
            buf = []
            i += 2
            continue
        if ch == "|" and not split_pipes:
            buf.append(ch)
            i += 1
            continue
        if ch in "|;\n":
            segs.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    segs.append("".join(buf))
    return [s for s in segs if s.strip()]


# 0.6.154: Der terminal-Guard blockt nur noch, was code_* ersetzen kann.
# Gemessen (30 d, 1.411 Blocks): 518 von 586 Lese-Blocks sind Zeilenbereiche
# (sed -n 'a,bp' 231, head -N 135, tail -N 152) — genau read_file(offset,limit),
# das der read_file-Guard ausdruecklich erlaubt; und 566 von 775 grep-Blocks
# sind Regex-/Selektionsabfragen, die code_search op=search nicht liefert
# (der search_files-Guard laesst Regex aus demselben Grund frei).
# Optionen mit Wert als eigenem Token: ``-A 80``, ``--include *.py``. Ohne das
# las die Muster-Erkennung ``80`` als Suchmuster und der Guard liess
# ``grep -A 80 alpha src/app.py`` durch (Review t2).
_GREP_OPT_VAL = (
    r"(?:-[ABCmd]|--(?:context|after-context|before-context|include|exclude|"
    r"exclude-dir|max-count|directories))(?:\s+|=)(?:\S+|\"[^\"]*\"|'[^']*')"
)
_GREP_INVOCATION_RE = re.compile(
    r"\b(?:grep|egrep|fgrep|rg|ripgrep)\b"
    rf"(?P<flags>(?:\s+(?:{_GREP_OPT_VAL}|--?[\w-]+(?:=\S+)?))*)\s+"
    r"(?:\"(?P<dq>[^\"\n]+)\"|'(?P<sq>[^'\n]+)'|(?P<bare>(?!-)[^\s|;'\"]+))"
)
# Flags, die regex-/selektionsbasiert sind: code_search op=search liefert das
# Ergebnis nicht (Pattern wird als Text behandelt, kein -v/-c/-l/-o/-m).
_GREP_SELECT_SHORT = frozenset("EevclLoqfmP")
_GREP_SELECT_LONG = frozenset({
    "--extended-regexp", "--invert-match", "--count", "--files-with-matches",
    "--files-without-match", "--only-matching", "--quiet", "--silent",
    "--file", "--regexp", "--max-count", "--perl-regexp",
})
# Transformationen im selben Pipe-Verbund: das Ergebnis waere nicht dasselbe.
_GREP_TRANSFORM = re.compile(
    r"\b(awk|sed|sort|uniq|cut|tr|jq|perl|python3?|node)\b"
)


def _quote_mask(text: str) -> list[bool]:
    """True je Zeichen, das in Anfuehrungszeichen steht (inkl. der Quotes)."""
    mask = [False] * len(text)
    quote: Optional[str] = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            mask[i] = True
            if ch == "\\" and quote == '"' and i + 1 < len(text):
                mask[i + 1] = True
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            mask[i] = True
        i += 1
    return mask


def _grep_invocation_replaceable(m: re.Match) -> bool:
    """Einzelner grep-Aufruf: plain-Bezeichner, keine Regex-/Selektionsflags."""
    pattern = m.group("dq") or m.group("sq") or m.group("bare") or ""
    if not _PLAIN_IDENT.match(pattern):
        return False
    for tok in (m.group("flags") or "").split():
        if tok.startswith("--"):
            if tok.split("=", 1)[0] in _GREP_SELECT_LONG:
                return False
        elif tok.startswith("-") and len(tok) > 1:
            if any(ch in _GREP_SELECT_SHORT for ch in tok[1:]):
                return False
    return True


def _grep_unit_replaceable(unit: str) -> bool:
    """True, wenn der grep-Aufruf im Pipe-Verbund durch code_search ersetzbar ist.

    t12: geprueft wird der ERSTE grep-Aufruf (die Datenquelle). Folge-greps im
    selben Verbund (``grep -rn foo src/ | grep -v test``) filtern nur dessen
    Ausgabe — der Scan selbst ist weiter ein plain-Bezeichner-Scan. Vorher
    machte ``len(invocations) != 1`` den ganzen Verbund frei (141 Kommandos/7d).
    Regex-/Selektionsflags am ersten grep und Transformationen
    (awk/sed/sort/uniq/cut/tr/jq/perl/python/node) bleiben frei.
    """
    mask = _quote_mask(unit)
    invocations = [m for m in _GREP_INVOCATION_RE.finditer(unit) if not mask[m.start()]]
    if not invocations:
        return False
    if _GREP_TRANSFORM.search(_strip_quoted(unit).lower()):
        return False
    return _grep_invocation_replaceable(invocations[0])


def _grep_segment_recursive(segment: str) -> bool:
    """True, wenn dieses Segment einen rekursiven grep/rg/git-grep faehrt.

    ``grep -r``/``-R``, ``--recursive``, ``--directories=recurse``,
    ``grep -d recurse``, ``rg``/``ripgrep`` und ``git [-C dir] grep`` scannen
    das Verzeichnis. Geprueft werden ALLE Flags, nicht nur das erste Kurzflag
    (Review t1 Runde 3).
    """
    low = _strip_quoted(segment).lower()
    if re.search(r"\bgit\b[^|;]*\bgrep\b", low):
        return True
    if re.search(r"\b(?:grep|egrep|fgrep)\b[^|;]*-d\s*recurse\b", low):
        return True
    mask = _quote_mask(segment)
    for m in _GREP_INVOCATION_RE.finditer(segment):
        if mask[m.start()]:
            continue
        if re.match(r"^(rg|ripgrep)\b", m.group(0).lower()):
            return True
        for tok in (m.group("flags") or "").split():
            if tok.startswith("--"):
                key, _, val = tok.partition("=")
                if key in ("--recursive", "--dereference-recursive"):
                    return True
                if key == "--directories" and val == "recurse":
                    return True
            elif tok.startswith("-") and ("r" in tok[1:] or "R" in tok[1:]):
                return True
    return False


def _pipe_upstream_reads_source(upstream: str) -> bool:
    """True, wenn ein Upstream-Glied der Pipe Source-Code liest.

    ``cat src/app.ts | grep foo``: ja. ``./run.py | head -5 | grep foo``: nein —
    head liest hier STDIN (Interpreter-Ausgabe), keine Datei (Review t1 R3).
    """
    for stage in upstream.split("|"):
        low = _strip_quoted(stage).lower()
        if (_READ_CMD.search(low) or _GREP.search(low)) and (
            _SRC_EXT.search(low) or _grep_segment_recursive(stage)
        ):
            return True
    return False


def _grep_filters_stdin(unit: str, invocations: list[re.Match]) -> bool:
    """True, wenn der grep-Aufruf seine Eingabe aus einer Pipe liest.

    ``python3 x.py 2>&1 | grep ERR`` oder ``./run.py | grep foo``: grep filtert
    die Ausgabe eines Programms, die ``.py``-Endung im Kommando ist das
    ausgefuehrte Skript — kein Source-Scan. ``cat src/app.ts | grep foo``
    bleibt blockiert, weil davor ein Source-Lesekommando steht (das ist ein
    Scan durch die Hintertuer). ``grep foo src/app.py`` hat ein Dateiargument
    und ist kein Filter.
    """
    if not invocations:
        return False
    m = invocations[0]
    # Rekursives grep/rg/git grep ohne Pfadargument durchsucht das cwd — kein
    # Filter auf stdin (Review t1 Runde 2: ``echo hi | grep -rn foo``).
    if re.match(r"^(rg|ripgrep)\b", m.group(0).lower()):
        return False
    for tok in (m.group("flags") or "").split():
        if tok.startswith("--"):
            key, _, val = tok.partition("=")
            if key in ("--recursive", "--dereference-recursive"):
                return False
            if key == "--directories" and val == "recurse":
                return False
        elif tok.startswith("-") and ("r" in tok[1:] or "R" in tok[1:]):
            return False
    before = unit[:m.start()]
    if "|" not in before:
        return False
    upstream_raw = before.rsplit("|", 1)[0]
    upstream = _strip_quoted(upstream_raw).lower()
    if re.search(r"\bgit\b[^|;]*\bgrep\b", upstream):
        return False
    if re.search(r"\b(xargs|parallel|find)\b", upstream):
        return False
    if _pipe_upstream_reads_source(upstream_raw):
        return False
    # Eigenes Dateiargument nach dem Muster? Dann ist grep der Scan selbst.
    # Redirects (``> out.txt``, ``2>&1``) und Kommentare sind keine Dateiarg.
    after = unit[m.end():].split("|", 1)[0]
    after = re.sub(r"\d*[><]{1,2}\s*\S*", " ", after).split("#", 1)[0]
    for tok in after.split():
        tok = tok.strip("\"'").rstrip(";")
        if not tok or tok.startswith(("-", "2>", ">", "<")):
            continue
        return False
    return True


def _grep_tail_stages_scan(unit: str, invocations: list[re.Match]) -> bool:
    """True, wenn NACH dem Filter-grep noch ein Scan im Pipe-Verbund steht.

    ``./run.py | grep foo | grep bar src/app.py`` und
    ``./run.py | grep foo | grep -r bar``: der erste grep ist ein Filter, die
    spaeteren Stufen scannen aber Source (Review t1 Runde 4).
    """
    if not invocations:
        return False
    for stage in unit[invocations[0].end():].split("|")[1:]:
        if not _GREP.search(_strip_quoted(stage).lower()):
            continue
        if _grep_segment_recursive(stage):
            return True
        mask = _quote_mask(stage)
        for mm in _GREP_INVOCATION_RE.finditer(stage):
            if mask[mm.start()]:
                continue
            after = stage[mm.end():].split("|", 1)[0]
            after = re.sub(r"\d*[><]{1,2}\s*\S*", " ", after)
            for tok in after.split():
                tok = tok.strip("\"'").rstrip(";")
                if tok and not tok.startswith(("-", "#")) and _SRC_PATH_RE.search(tok):
                    return True
            break
    return False


_RANGE_READ_WORDS = frozenset({"head", "tail", "sed"})


def _range_read_only(raw_seg: str) -> bool:
    """True, wenn das Segment nur einen Zeilenbereich liest.

    ``sed -n '1,80p'``, ``head -50`` und ``tail -n 20`` sind dieselbe Operation
    wie ``read_file(offset, limit)``. ``cat``/``awk``/``nl``/``less`` und
    ``sed`` ohne ``-n``+Bereich bleiben blockiert (Ganzdatei-Dump).
    """
    stripped_low = _strip_quoted(raw_seg).lower()
    words = re.findall(
        r"\b(?:cat|bat|less|more|nl|head|tail|sed|awk|tac|strings)\b",
        stripped_low,
    )
    if not words or any(w not in _RANGE_READ_WORDS for w in words):
        return False
    if "sed" in words:
        # sed braucht -n und ein Bereichsmuster ('1,80p' / '5p') im Original.
        if not re.search(r"\bsed\b[^;|&]*\s-n\b", stripped_low):
            return False
        if not re.search(r"\d+(?:,\d+)?p\b", raw_seg):
            return False
    return True


def _range_read_source_path(command: str) -> str:
    """Source-Datei, die ein Zeilenbereichs-Kommando (head/tail/sed -n) liest.

    ``python3 skript.py 2>&1 | tail -70``: hier liest ``tail`` STDIN aus der
    Pipe; der ``.py``-Pfad ist das ausgefuehrte Programm, nicht das Leseziel.
    Gezaehlt wird nur ein Segment, dessen Lesekommando eine Source-Datei als
    Argument hat (``head -20 src/app.py``, ``sed -n '1,20p' x.ts``).
    """
    command = command or ""
    if not _heredoc_to_shell(command):
        command = _strip_heredocs(command)
    for seg in _split_segments(command):
        if _BUILD_ARTIFACTS.search(seg):
            continue
        if not _range_read_only(seg):
            continue
        if not re.search(r"\b(head|tail|sed)\b", _strip_quoted(seg).lower()):
            continue
        # Pfad aus dem ROH-Segment: ``head -20 'src/app.py'`` verliert den
        # Pfad, wenn man vorher _strip_quoted anwendet (Review-Befund t1 high).
        for tok in seg.split():
            tok = tok.strip(";")
            core = tok.strip("\"'")
            if not core or core.startswith("-"):
                continue
            if core.lower() in ("head", "tail", "sed"):
                continue
            m = _SRC_PATH_RE.search(core)
            if m:
                return m.group(0)
    return ""


def _range_source_read_unlicensed(command: str, kwargs: dict | None) -> bool:
    """t4/R6: Zeilenbereichs-Read per Shell auf Source ohne Ticket.

    ``head -20``/``tail -5``/``sed -n '1,20p'`` auf eine Source-Datei brauchen
    weiterhin ein Ticket der Session (code_search/code_lsp auf die Datei) —
    diese Shell-Regel ist bewusst strenger als read_file: read_file-Zeilen-
    bereiche sind seit t5 ohne Ticket erlaubt, Shell-Zeilenbereichs-Reads
    werden ohne Ticket geblockt (Ticket-Pflicht statt read_file-Vergleich).
    Nicht aufloesbare Pfade bleiben fail-open.

    Gezaehlt wird nur, was wirklich eine Source-Datei liest
    (``_range_read_source_path``): Interpreter-Ausgabe in ``head``/``tail``
    (``python3 x.py | tail -70``) ist kein Shell-Read — das war der groesste
    Falschpositiv-Block (Adoption-Analyse 2026-12-30: 304 von 1.658).
    """
    raw_path = _range_read_source_path(command)
    if not raw_path:
        return False
    at = command.find(raw_path)
    resolved = _resolve_guard_path(
        raw_path, kwargs or {}, command=command, at=(at if at >= 0 else None)
    )
    if not resolved:
        return False
    try:
        from . import policy as _policy

        session_id = str((kwargs or {}).get("session_id") or "")
        if _policy.ticket_store().has(session_id, resolved):
            return False
    except Exception:  # noqa: BLE001 — Guard darf nie brechen (fail-open)
        return False
    return True


def classify_terminal_command(command: str) -> str:
    """``block`` | ``allow`` — warum eine Shell-Zeile durchgelassen wird.

    Zwei Wege fuehren an code_intel vorbei, beide werden hier bewertet:

    1. **grep/rg** auf Source-Code. Nur die grep-Segmente zaehlen, nicht das
       ganze Kommando: eine Source-Endung in einem ``cat``/``python3``-Teil
       sagt nichts darueber, ob grep auf Code laeuft. Ein rekursiver Lauf
       (``grep -r … .``/``rg``) auf ``.`` bleibt ein Repo-Scan.
    2. **Lese-Kommandos** (``cat``/``sed -n``/``head``/``tail``/``awk``/``nl``)
       auf einer Source-Datei. Gemessen 2026-12-02: 5.923 solche Aufrufe in
       30 Tagen — der groesste Einzelblock, den der alte Guard nicht sah.
    """
    command = command or ""
    # R26-05, praezisiert 30.12.: ``bash <<EOF`` fuehrt den Body als Shell aus
    # (bleibt sichtbar). Der Body von ``python3 <<PY`` ist Python-Programm —
    # ``for x in y`` und ``.py``-Pfade darin sind kein Shell-Loop/Shell-Read.
    if not _heredoc_to_shell(command):
        command = _strip_heredocs(command)
    stripped = _strip_quoted(command)
    low = stripped.lower()
    # Ausnahmen gelten fuer beide Wege: Logs, Git, Build/Test, Systemstatus.
    # R26-01: aber je Kommando-Einheit, nicht fuer die ganze Zeile. Innerhalb
    # einer Pipe teilen sich alle Glieder den Kontext (``git diff | grep x``
    # bleibt frei); nach ``;``/``&&``/``||`` gilt die Ausnahme nur fuer ihr
    # eigenes Segment (``git status; cat src/app.py`` blockt).
    units = _split_segments(command, split_pipes=False)
    if units and all(_ALLOWED.search(_strip_quoted(u).lower()) for u in units):
        return "allow"

    if _GREP.search(low):
        # t12: ``for f in src/*.py; do grep -n foo $f; done`` — Schleifenkopf
        # traegt das Quellmuster, der Rumpf den plain-ident-grep. Gleiche Regel
        # wie beim Lese-Loop (R26-06): ohne sie rutschten 27 Loops/7d durch.
        if (
            re.search(r"\bfor\s+\w+\s+in\b", low)
            and _grep_unit_replaceable(command)
            and _SRC_EXT.search(command.lower())
        ):
            return "block"
        # R28-08: geprueft wird je Kommando-Einheit (Pipe bleibt zusammen,
        # ``;``/``&&``/``||`` trennen). Vorher galt eine Source-Endung irgendwo
        # in der Zeile fuer den ganzen Aufruf: ``python3 gen.py > out.log;
        # grep hits out.log`` wurde geblockt, obwohl grep nur eine Log-Datei liest.
        for unit in _split_segments(command, split_pipes=False):
            unit_stripped = _strip_quoted(unit).lower()
            if not _GREP.search(unit_stripped):
                continue
            # 0.6.154: geblockt wird nur der ersetzbare Fall (plain-Bezeichner,
            # keine Regex-/Selektionsflags). Regex-/Filter-greps bleiben frei.
            if not _grep_unit_replaceable(unit):
                continue
            # Filter auf fremder Ausgabe (``python3 x.py | grep ERR``) ist kein
            # Source-Scan: Eingabe ist der Pipe-Strom, nicht eine Datei.
            _inv = [
                mm for mm in _GREP_INVOCATION_RE.finditer(unit)
                if not _quote_mask(unit)[mm.start()]
            ]
            if _grep_filters_stdin(unit, _inv):
                if _grep_tail_stages_scan(unit, _inv):
                    return "block"
                continue
            # R10-18: "find . -name '*.py' | xargs grep foo" — die Source-Endung
            # steht in Anfuehrungszeichen und wird von _strip_quoted entfernt,
            # grep laeuft ausserhalb. Bei find/xargs zaehlt die ungefilterte Form.
            if _SRC_EXT.search(unit.lower()) and re.search(
                r"\b(find|xargs|parallel)\b", unit_stripped
            ):
                return "block"
            # Source-Endung in derselben Pipeline — aber nur ausserhalb von
            # Anfuehrungszeichen: `cat src/app.ts | grep …` ist ein Code-Scan,
            # `python3 -c "…app.py…" | grep …` nicht (R9A-06). Ein GANZ
            # gequoteter Source-Pfad (`grep -n foo "src/app.py"`) zaehlt aber:
            # den fand der Guard vorher nicht und liess ihn durch (t2).
            if _SRC_EXT.search(unit_stripped) or _QUOTED_SRC_PATH_RE.search(unit):
                return "block"
            for raw_segment in re.split(r"\|\||&&|;|\|", unit):
                if not _GREP.search(_strip_quoted(raw_segment).lower()):
                    continue
                # R26-02: ``git grep`` ist immer rekursiv; es hat nur kein ``-r``,
                # an dem die Erkennung haengen koennte. Alle Flags pruefen.
                if _grep_segment_recursive(raw_segment):
                    return "block"
        # Kein sofortiges allow: andere Units derselben Zeile (``python3 x.py |
        # grep foo ; cat src/app.ts``) muessen weiter die Lese-Pruefung sehen
        # (Review t1 Runde 3).

    # Lese-Kommando auf einer Source-Datei. Geprueft wird je Segment:
    # ``python3 x.py | head -40`` bleibt frei (head konsumiert Programmausgabe),
    # ``sudo cat src/app.ts`` rutscht nicht mehr durch (R23-03), und
    # ``cat x > /dev/null; head src/y.ts`` wird nicht als Ganzes freigegeben
    # (R23-04). ``sed -i`` und ``cat > datei`` bleiben im Segment erlaubt.
    # R26-06: ``for f in src/*.py; do cat $f; done`` — der Pfad steht im
    # Schleifenkopf, das Lesen im Rumpf; die Segmentpruefung sieht beide getrennt.
    if (
        re.search(r"\bfor\s+\w+\s+in\b", low)
        and _READ_CMD.search(low)
        and _SRC_EXT.search(command.lower())
        and not _range_read_only(command)
    ):
        return "block"

    for raw_seg in _split_segments(command):
        low_seg = raw_seg.lower()
        if _BUILD_ARTIFACTS.search(raw_seg):
            continue
        # R24-02/R25-03: ``while read l; do …; done < src/app.py`` liest die Datei
        # zeilenweise aus — funktional ein ``cat``. Geprueft wird das ZIEL des
        # Redirects, nicht ein Source-Pfad irgendwo im Segment: sonst blockte auch
        # ``python src/tool.py < /tmp/in.json`` und ``node src/app.js < input.txt``.
        # ``2<&1`` ist eine fd-Duplikation und liest nichts.
        for _scan in (raw_seg, _strip_quoted(raw_seg)):
            for _redir in re.finditer(
                r"(?<!<)<(?!<)(?!&)\s*([^\s;|&<>]+)", _scan
            ):
                if _SRC_PATH_RE.search(_redir.group(1)):
                    return "block"
        # Kommandoerkennung auf dem gestrippten Segment: das Wort steht evtl.
        # hinter einem Praefix (sudo/env/command), und der Programmtext in
        # Quotes darf nicht mitzaehlen. Die Pfadsuche laeuft im Roh-Segment —
        # ``cat 'src/app.ts'`` verliert den Pfad beim Strippen.
        if not _READ_CMD.search(_strip_quoted(raw_seg)):
            continue
        if _SED_EDIT.search(low_seg) or _REDIRECT_OUT.search(low_seg):
            continue
        # 0.6.154: Zeilenbereich (sed -n 'a,bp', head -N, tail -N) ist
        # read_file(offset, limit) — kein Ganzdatei-Dump, bleibt frei.
        if _range_read_only(raw_seg):
            continue
        if _SRC_PATH_RE.search(raw_seg) or _SRC_EXT.search(low_seg):
            return "block"
    # `find … -name '*.ts' | xargs cat` — Endung steht im Quote, cat laeuft
    # ausserhalb. Gleiche Regel wie im grep-Zweig (R10-18). Geblockt wird nur,
    # wenn die Funde auch GELESEN werden: ``find . -name '*.py' | head -20`` ist
    # ein Listing (Adoption-Analyse 30.12.: 9 Fehlblocks).
    if (
        re.search(r"\b(find|xargs|parallel)\b", low)
        and _SRC_EXT.search(command.lower())
        and not _range_read_only(command)
    ):
        _readers = (
            r"cat|sed|head|tail|awk|nl|bat|less|more|tac|strings|grep|rg|"
            r"perl|python3?|node|ruby|php"
        )
        if re.search(
            rf"\b(?:xargs|parallel)\b[^\n]*\b(?:{_readers})\b"
            rf"|(?:^|\s)-(?:exec|execdir)\b[^\n]*\b(?:{_readers})\b",
            command.lower(),
        ) or (
            re.search(
                r"\b(?:while|until)\s+"
                r"(?:[A-Za-z_][A-Za-z0-9_]*=(?:\S*|'[^']*'|\"[^\"]*\")\s+)*read\b",
                command.lower(),
            )
            and (_READ_CMD.search(command.lower()) or _GREP.search(command.lower()))
        ):
            return "block"
    return "allow"


_READ_GUARD_SHORT = "🚫 code_intel Guard: Source-Datei per Shell lesen ist gesperrt."

_READ_GUARD_MESSAGE = (
    "🚫 code_intel Guard: Source-Datei per Shell lesen ist gesperrt.\n"
    "Nimm den Aufruf, der dasselbe liefert, nur kuerzer:\n"
    '  code_search op="overview" path="<datei>"            was steckt drin (~300 Zeichen)\n'
    '  code_search op="symbols"  path="<datei>"            Symbole + Zeilennummern\n'
    '  code_search op="capsule"  path="<datei>" symbol="<name>"   Signatur + Referenzen\n'
    '  code_lsp op="references"  path="<datei>" line=<N>   wer nutzt das\n'
    "Ganze Dateien nur ueber read_file, wenn exakte Zeilenbereiche gebraucht werden "
    "(offset/limit). Nicht-Code-Dateien (JSON, MD, Logs) und Configs ausserhalb "
    "eines Repos bleiben frei. Abschalten: CODE_INTEL_GREP_GUARD=0"
)

_READ_GUARD_MESSAGE_LEGACY = (
    "🚫 code_intel Guard: Source-Datei per Shell lesen ist gesperrt.\n"
    "Nimm den Aufruf, der dasselbe liefert, nur kuerzer:\n"
    '  code_overview(path="<datei>")                 was steckt drin (~300 Zeichen)\n'
    '  code_symbols(path="<datei>")                  Symbole + Zeilennummern\n'
    '  code_capsule(path="<datei>", symbol="<name>") Signatur + Referenzen\n'
    '  code_references(path="<datei>", line=<N>)     wer nutzt das\n'
    "Ganze Dateien nur ueber read_file, wenn exakte Zeilenbereiche gebraucht werden "
    "(offset/limit). Nicht-Code-Dateien (JSON, MD, Logs) und Configs ausserhalb "
    "eines Repos bleiben frei. Abschalten: CODE_INTEL_GREP_GUARD=0"
)


def _read_guard_message() -> str:
    """Menuekarte des Shell-Lese-Guards in der aktiven Tool-Flaeche (R56-03)."""
    return _READ_GUARD_MESSAGE if dispatcher_surface() else _READ_GUARD_MESSAGE_LEGACY

# Ersatzleistung: der Block liefert das Ergebnis gleich mit, damit der falsche
# Aufruf keinen Turn kostet (Scout-Prinzip: ein Turn statt drei).
_REPLACEMENT_CACHE: dict = {}
_REPLACEMENT_CACHE_MAX = 32
# t3: Payload-Budget gesenkt (1800 -> 450). Blockmeldungen waren 30d im Schnitt
# 1074 Zeichen (read_file/search_files ~2200, weil der Payload dominierte);
# Ziel Ø <= 900 bei gleicher Konkretheit. 450 Zeichen Symboluebersicht /
# Trefferliste reichen fuer den ersten Griff, der Rest ist ein Aufruf.
_REPLACEMENT_MAX_CHARS = 450


def _overview_payload(resolved: str, display_path: str) -> str:
    """Symboluebersicht fuer eine aufgeloeste Datei, gecappt — oder ``""``.

    ``display_path`` ist der Pfad, wie ihn der Agent aufrufen wuerde; die
    Frueher-Variante parste den Pfad aus dem Shell-Kommando mit
    ``_SRC_PATH_RE`` (Charset ohne Leerzeichen/Klammern) — ein Session-cwd
    mit Spaces verlor so den Payload still. Der Guard blockte weiter, lieferte
    aber kein "Ergebnis schon hier".
    """
    try:
        st = os.stat(resolved)
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        return ""
    if st.st_size > 400_000:
        return ""
    # Cache-Key enthaelt display_path: der Header „path=…“ soll zum Aufruf
    # passen; dieselbe Datei kann ueber verschiedene relative Pfade/Session-cwd
    # kommen (Review-Finding low Runde 2).
    key = (resolved, display_path)
    cached = _REPLACEMENT_CACHE.get(key)
    if cached and cached[0] == stamp:
        return cached[1]
    try:
        from .tools.overview import code_overview_tool

        body = code_overview_tool(path=resolved, depth=1)
        if not isinstance(body, str):
            body = str(body)
        # Keine Fehlermeldung als "Ersatz" ausliefern: fehlt tree-sitter oder
        # ist die Datei unlesbar, bleibt es beim reinen Hinweis.
        if not body or "❌ Error" in body or "Tree-sitter not available" in body:
            return ""
        if '"status": "error"' in body or '"status":"error"' in body:
            return ""
        cut = body[: _REPLACEMENT_MAX_CHARS]
        if len(body) > _REPLACEMENT_MAX_CHARS:
            # R26-18: an der letzten Zeilengrenze schneiden, statt mitten im
            # Symbolnamen zu enden.
            cut = cut.rsplit("\n", 1)[0]
            cut += "\n… (gekuerzt; vollstaendig via " + call_hint("overview") + ")"
        text = (
            f'--- {call_hint("overview", path=display_path)} '
            "(Ergebnis schon hier, kein Turn noetig) ---\n"
            + cut
        )
    except Exception:  # noqa: BLE001 — Guard darf nie brechen
        return ""
    _REPLACEMENT_CACHE[key] = (stamp, text)
    if len(_REPLACEMENT_CACHE) > _REPLACEMENT_CACHE_MAX:
        _REPLACEMENT_CACHE.pop(next(iter(_REPLACEMENT_CACHE)), None)
    return text


# 0.6.153 (Adoption D): Das Kommando nennt das Muster nach den Flags; nur ein
# schlichter Bezeichner taugt als code_search-query (Regex waere dort Text).
_GREP_PATTERN_RE = re.compile(
    r"\b(?:grep|egrep|fgrep|rg|ripgrep)\b"
    rf"(?:\s+(?:{_GREP_OPT_VAL}|--?[\w-]+(?:=\S+)?))*\s+"
    r"(?:\"([^\"\n]+)\"|'([^'\n]+)'|((?!-)[^\s|;'\"]+))"
)
# Source-Pfad in Anfuehrungszeichen (z. B. grep -rn foo "src/app.ts").
_QUOTED_SRC_PATH_RE = re.compile(
    r"""['"]([\w./@~{}-]+\.(?:tsx|jsx|mjs|cjs|py|ts|js|go|rs|rt|kt|java|vue|svelte|css|scss|rb|php|sql))['"]"""
)


def _guard_source_path(command: str) -> str:
    """Erster Source-Pfad im Kommando — unquoted zuerst, dann quoted."""
    m = _SRC_PATH_RE.search(_strip_quoted(command or ""))
    if m:
        return m.group(0)
    m = _QUOTED_SRC_PATH_RE.search(command or "")
    return m.group(1) if m else ""


# Flags, nach denen ein Wert-Token folgt (``-A 80``, ``--include *.py``).
_READER_OPT_WITH_VALUE = frozenset({
    "-A", "-B", "-C", "-m", "-e", "-f", "-d",
    "--context", "--after-context", "--before-context", "--include",
    "--exclude", "--exclude-dir", "--color", "--max-count",
})


def _segment_path_tokens(segment: str) -> list[str]:
    """Kandidaten-Tokens aus einem Shell-Segment (quotes/Globs/Flags beachtet)."""
    out: list[str] = []
    skip_next = False
    for raw_tok in segment.split():
        core = raw_tok.strip(";").strip("\"'")
        if skip_next:
            skip_next = False
            continue
        if core in _READER_OPT_WITH_VALUE:
            skip_next = True
            continue
        if not core or core.startswith("-"):
            continue
        if any(ch in core for ch in ("*", "{", "}", "$", "`")):
            continue
        out.append(core)
    return out


def _first_segment_source_path(command: str) -> tuple[str, int]:
    """Erster Source-Pfad aus einem Les-/grep-Segment + Segmentposition."""
    command = command or ""
    for seg in _split_segments(command):
        low = _strip_quoted(seg).lower()
        if not (_READ_CMD.search(low) or _GREP.search(low)):
            continue
        for core in _segment_path_tokens(seg):
            m = _SRC_PATH_RE.search(core)
            if m:
                pos = command.find(seg)
                return m.group(0), (pos if pos >= 0 else 0)
    return "", 0


def _grep_target_path(command: str, pm: re.Match) -> str:
    """Pfad/Verzeichnis, das DER grep-Aufruf scannt (nach dem Muster).

    ``cd /repo && grep -n foo -A 80 src/a.ts`` -> ``src/a.ts`` (nicht ``-A``
    oder ``80``); ``grep -rn foo src/ | head`` -> ``src/``; Globs -> ``""``.
    """
    cmd = command or ""
    tail = cmd[pm.end():]
    end = len(tail)
    for sep in ("&&", "||", ";", "|", "\n"):
        pos = tail.find(sep)
        if pos != -1:
            end = min(end, pos)
    skip_next = False
    for raw_tok in tail[:end].split():
        core = raw_tok.strip(";").strip("\"'").strip("()")
        if skip_next:
            skip_next = False
            continue
        if core in _READER_OPT_WITH_VALUE:
            skip_next = True
            continue
        if not core or core.startswith("-") or core in ("|", "&&", "||", ";", ">", "<"):
            continue
        if any(ch in core for ch in ("*", "{", "}", "$", "`")):
            continue
        if core.isdigit():
            continue
        m_src = _SRC_PATH_RE.search(core)
        if m_src:
            return m_src.group(0)
        if "/" in core or core in (".", "..") or core.lower().endswith((".md", ".json", ".yaml", ".yml", ".txt", ".log")):
            return core
    return ""


def _record_guard_usage(op: str, kwargs: Optional[dict]) -> None:
    """Ersatzleistung als ``origin="guard"`` loggen (0.6.154).

    Nur aufrufen, wenn der Payload wirklich ausgeliefert wurde — ein Block ohne
    Ergebnis ist keine Nutzung von code_intel.
    """
    try:
        from .usage import record_guard_served

        record_guard_served("code_search", op, (kwargs or {}).get("session_id"))
    except Exception:  # noqa: BLE001 — Messung darf nie einen Turn brechen
        pass


def _guard_concrete_call(command: str, kwargs: dict | None) -> tuple[str, str]:
    """Fallbezogene Aufrufzeile mit echtem Pfad (und Suchbegriff) oder ``("", "")``.

    Die Blockmeldung nannte bis 0.6.152 nur Platzhalter (``<datei>``). Gemessen
    (30 Tage, 2.019 Blocks): nach einem terminal-Block folgten nur 74 (5 %)
    einem code_*-Aufruf, 536 (39 %) liefen wieder in terminal, und 347 von 606
    Folgekommandos (57 %) wichen in python/scratch/awk aus. Ein fertiger Aufruf
    mit dem Pfad aus dem Kommando senkt die Huerde auf einen Kopiervorgang.

    Rueckgabe ``(zeile, op)``; ``op`` ist ``"search"``/``"overview"`` fuer die
    Nutzungszaehlung (R56-03: vorher wurde ``'op="search"'`` im Text gesucht).
    """
    raw_path = _guard_source_path(command)
    if not raw_path or "*" in raw_path or "{" in raw_path:
        return "", ""
    at = (command or "").find(raw_path)
    resolved = _resolve_guard_path(
        raw_path, kwargs or {}, command=command or "", at=(at if at >= 0 else None)
    )
    if resolved is None:
        return "", ""
    stripped = _strip_quoted(command or "")
    if _GREP.search(stripped.lower()):
        # Zuerst im ROHTEXT suchen: _strip_quoted entfernt das gequotete Muster
        # ("grep -n \"alpha\" mod.py" -> "grep -n  mod.py"), sonst gaelte der
        # Pfad ("mod.py") als Suchbegriff (R4-Befund p3).
        pm = _GREP_PATTERN_RE.search(command or "") or _GREP_PATTERN_RE.search(stripped)
        if pm:
            pattern = pm.group(1) or pm.group(2) or pm.group(3) or ""
            if _PLAIN_IDENT.match(pattern):
                return "  " + call_hint("search", query=pattern, path=resolved), "search"
    return "  " + call_hint("overview", path=resolved), "overview"


def _replacement_payload(command: str, kwargs: dict | None = None) -> str:
    """Symboluebersicht der betroffenen Datei, gecappt — oder ``""``.

    Nur best effort: ein Fehler hier darf den Guard nie aufhalten.
    Der Pfad kommt aus dem Les-/grep-Segment (quotes, ``cd``-Ziel), erst danach
    gilt die alte globale Source-Pfad-Suche als Fallback.
    """
    command = command or ""
    path, seg_pos = _first_segment_source_path(command)
    if not path:
        m = _SRC_PATH_RE.search(_strip_quoted(command))
        if not m:
            return ""
        path = m.group(0)
        if "*" in path or "{" in path:
            return ""
        seg_pos = m.start()
    resolved = _resolve_guard_path(path, kwargs or {}, command=command, at=seg_pos)
    if resolved is None:
        return ""
    if _BUILD_ARTIFACTS.search(resolved.replace("\\", "/")):
        return ""
    # Display-Pfad = absoluter aufgeloester Pfad: ``path="mod.py"`` aus
    # ``cd /repo && cat mod.py`` wuerde gegen das Gateway-cwd laufen (t2-Review).
    return _overview_payload(resolved, resolved)


def _grep_dir_arg(command: str, pattern_match: re.Match) -> str:
    """Pfad-Token nach dem Muster, wenn keine Source-Datei im Kommando steht.

    ``grep -rn foo .`` / ``grep -rn foo src/``: ``_guard_source_path`` verlangt
    eine Endung und findet hier nichts. Erster plausibler Token reicht ("./",
    "src/", "src", relativ oder absolut).
    """
    tail = _strip_quoted(command or "")[pattern_match.end():]
    for tok in tail.split():
        tok = tok.strip("\"'").rstrip(";")
        if not tok or tok.startswith("-") or "|" in tok or ">" in tok:
            continue
        if tok in (".", "./", ".."):
            return tok
        if "/" in tok and not tok.startswith("~"):
            return tok
    return ""


def _grep_hit_payload(command: str, kwargs: dict | None = None) -> str:
    """Bei einfachem grep mit nacktem Bezeichner: code_search-Treffer als Payload.

    Ersetzt seit t3 den Overview-Payload (``_replacement_payload``) statt ihn
    zu ergaenzen: ``grep -n alpha mod.py`` blockt mit den Treffern statt mit
    Uebersicht + Trefferliste. Regex-Muster, Glob-Pfade und Fehler -> ``""``
    (Guard blockt weiter, nur ohne Treffer-Payload). Best effort, wirft nie.
    """
    try:
        stripped = _strip_quoted(command or "")
        if not _GREP.search(stripped.lower()):
            return ""
        # Roh-Text zuerst: gequotete Muster fallen bei _strip_quoted weg und der
        # naechste Token (der Pfad) wuerde sonst als query enden.
        pm = _GREP_PATTERN_RE.search(command or "") or _GREP_PATTERN_RE.search(stripped)
        if not pm:
            return ""
        pattern = pm.group(1) or pm.group(2) or pm.group(3) or ""
        if not _PLAIN_IDENT.match(pattern):
            return ""
        raw_path = _grep_target_path(command or "", pm)
        if raw_path and ("*" in raw_path or "{" in raw_path):
            raw_path = ""
        if not raw_path:
            raw_path = _guard_source_path(command or "")
            if raw_path and ("*" in raw_path or "{" in raw_path):
                raw_path = ""
        if not raw_path:
            raw_path = _grep_dir_arg(command or "", pm)
        if not raw_path:
            return ""
        resolved = _resolve_guard_path(
            raw_path, kwargs or {}, command=command or "", at=pm.start()
        )
        if resolved is None:
            return ""
        if os.path.isdir(resolved) and not _dir_has_source_near(resolved):
            return ""
        if _BUILD_ARTIFACTS.search(resolved.replace("\\", "/")):
            return ""
        return _search_replacement(resolved, pattern)
    except Exception:  # noqa: BLE001 — Guard darf nie brechen
        return ""


def on_grep_guard(**kwargs: Any) -> Optional[dict]:
    """pre_tool_call-Hook: blockt grep auf Source-Code mit konkreter Alternative.

    Rueckgabe ``{"action": "block", "message": …}`` beendet nur den Tool-Call,
    nicht den Turn — der Agent liest die Meldung und ruft das richtige Tool.
    """
    if not _guard_enabled():
        return None
    # read_file hat einen eigenen, engeren Guard: nur der ungeteilte Voll-Read
    # einer grossen Source-Datei. Zeilenbereiche bleiben unberuehrt.
    blocked = _read_file_guard(kwargs)
    if blocked is not None:
        return blocked
    blocked = _search_files_guard(kwargs)
    if blocked is not None:
        return blocked
    if str(kwargs.get("tool_name") or "") != "terminal":
        return None
    args = kwargs.get("args") or {}
    if not isinstance(args, dict):
        return None
    command = args.get("command")
    if not isinstance(command, str) or not command:
        return None
    if classify_terminal_command(command) != "block":
        # t4/R6: Zeilenbereichs-Read per Shell (head/tail/sed -n) braucht ein
        # Ticket (code_search/code_lsp); read_file-Zeilenbereiche sind seit t5
        # dagegen ohne Ticket erlaubt. Ohne Ticket in den Block-Zweig.
        if not _range_source_read_unlicensed(command, kwargs):
            return None
    # WARNING, nicht INFO: der Gateway-Logger laesst INFO nicht durch, damit war
    # der einzige Zwangsmechanismus unsichtbar (0 Zeilen in 7 Tagen, obwohl
    # geblockt wurde). Die Zeile im Journal ist die Adoption-Telemetrie.
    _logger.warning("code_intel guard blocked: %s", command[:160].replace("\n", " "))
    is_grep = bool(_GREP.search(_strip_quoted(command).lower()))
    message = _guard_message() if is_grep else _read_guard_message()
    concrete, concrete_op = _guard_concrete_call(command, kwargs)
    if concrete:
        message = (
            (_GUARD_SHORT if is_grep else _READ_GUARD_SHORT)
            + "\nKonkret fuer diesen Aufruf:\n"
            + concrete
        )
    hits = _grep_hit_payload(command, kwargs) if is_grep else ""
    payload = "" if hits else _replacement_payload(command, kwargs)
    usage_op = ""
    if hits:
        # Trefferliste ersetzt die Overview-Zweitkopie: bei grep-Blocks standen
        # sonst BEIDE Payloads in der Meldung (t3: Ø 1074 -> Ziel Ø <= 900).
        message = message + "\n\n" + hits
        usage_op = "search"
    elif payload:
        message = message + "\n\n" + payload
        usage_op = concrete_op or "overview"
    if usage_op:
        _record_guard_usage(usage_op, kwargs)
    return {"action": "block", "message": message}


# ---------------------------------------------------------------------------
# Commit-Gate (t8, Plan codeintel-auto-begleiter)
# ---------------------------------------------------------------------------
# git commit mit Source-Aenderungen, ohne dass die Session code_review benutzt
# hat -> Block mit kopierfertigem Aufruf. Docs-only, Plan-Store und
# CODE_INTEL_POLICY=0 (Setting policy_enforce) bleiben frei.
_COMMIT_RE = re.compile(r"\bgit\b(?:\s+-C\s+\S+)?\s+commit\b")

_COMMIT_GATE_MESSAGE = (
    "🚫 code_intel Commit-Gate: Source-Aenderungen ohne code_review in dieser Session "
    "({count} Datei(en): {sample}).\n"
    "Erst pruefen, dann committen (Diff enthaelt den Arbeitsbaum, nicht nur Commits):\n"
    '  code_review op="diff_analysis" path="<repo>"       Diff inkl. uncommitteter Aenderungen\n'
    '  code_review op="review_assistant" path="<repo>"    Review-Bericht (Arbeitsbaum)\n'
    "Docs-only-Commits und CODE_INTEL_POLICY=0 sind frei.\n"
)

# t5 (0.6.176): zusaetzlich Pre-Commit-Hinweis auf security_scan/unused_finder —
# mit Status je Session (usage.session_ops liefert "tool:op").
def _session_seen_ops(session_id: str) -> set[str]:
    """Bereits benutzte Ops der Session als ``tool:op``-Strings (fail-open: leer)."""
    try:
        from .usage import session_ops

        return {str(op) for op in session_ops(session_id)}
    except Exception:  # noqa: BLE001
        return set()


def _commit_gate_message_for(count: int, sample: str, seen_ops: set[str]) -> str:
    """Commit-Gate-Text inkl. Pre-Commit-Checks security_scan/unused_finder."""
    lines = [
        "🚫 code_intel Commit-Gate: Source-Aenderungen ohne code_review in dieser "
        f"Session ({count} Datei(en): {sample}).",
        "Erst pruefen, dann committen (Diff enthaelt den Arbeitsbaum, nicht nur Commits):",
        f"  {call_hint('diff_analysis', path='<repo>')}       Diff inkl. uncommitteter Aenderungen",
        f"  {call_hint('review_assistant', path='<repo>')}    Review-Bericht (Arbeitsbaum)",
    ]
    for key, legacy, op, label in (
        ("code_review:security_scan", "code_security_scan", "security_scan",
         "Schwachstellen/Secrets"),
        ("code_review:unused_finder", "code_unused_finder", "unused_finder",
         "tote Importe/Funktionen"),
    ):
        # 0.6.176: In der Default-Flaeche zeichnet usage.session_ops den
        # Legacy-Toolnamen auf (code_security_scan), im Dispatcher-Modus
        # code_review:security_scan (R56-32).
        tag = "erledigt" if (key in seen_ops or legacy in seen_ops) else "offen"
        lines.append(f"  {call_hint(op, path='<repo>')}  {label} [{tag}]")
    lines.append("Docs-only-Commits und CODE_INTEL_POLICY=0 sind frei.")
    return "\n".join(lines) + "\n"


def _changed_source_files(cwd: str) -> list[str]:
    """Source-Dateien in ``git status --porcelain`` (staged + unstaged); Fehler -> []."""
    try:
        import subprocess

        # GIT_* aus der Umgebung entfernen: im Pre-Commit/Commit-Kontext exportiert
        # git GIT_DIR/GIT_INDEX_FILE — sonst fragt der Gate das Aussen-Repo ab.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        out = subprocess.run(
            ["git", "status", "--porcelain"], cwd=cwd or None,
            capture_output=True, text=True, timeout=2, env=env,
        )
        if out.returncode != 0:
            return []
        files: list[str] = []
        for line in out.stdout.splitlines():
            if len(line) < 4:
                continue
            path = line[3:].strip().split(" -> ")[-1].strip('"')
            if _SRC_EXT.search(path.lower()):
                files.append(path)
        return files
    except Exception:  # noqa: BLE001 — Gate darf nie brechen
        return []


_COMMIT_CD_RE = re.compile(r"\bcd\s+(['\"]?)([^\s'\"&;|]+)\1")
_COMMIT_GIT_C_RE = re.compile(r"\bgit\s+-C\s+(['\"]?)([^\s'\"&;|]+)\1")


def _commit_repo_dir(command: str, session_id: str) -> str:
    """Repo-Verzeichnis fuer das Commit-Gate (t2, 2026-12-30).

    Die Session-cwd ist ``/home/jo`` und kein Git-Repo — das Gate lief damit
    ins Leere (10 Commits, 0 Blocks). Repo kommt jetzt aus dem Kommando
    (``cd <repo> && git commit`` oder ``git -C <repo> commit``), sonst Session-cwd.
    """
    target = ""
    m = _COMMIT_GIT_C_RE.search(command or "")
    if m:
        target = m.group(2)
    if not target:
        m = _COMMIT_CD_RE.search(command or "")
        target = m.group(2) if m else ""
    if target:
        target = os.path.expanduser(target)
        if not os.path.isabs(target):
            base = _session_cwd(session_id) or os.getcwd()
            target = os.path.join(base, target)
        target = os.path.normpath(target)
        # Nur ein echtes Repo (Arbeitsbaum: .git Datei oder Verzeichnis) zaehlt;
        # sonst (Test-Fixtures, Platzhalter wie "repo") Fallback auf Session-cwd.
        if os.path.exists(os.path.join(target, ".git")):
            return target
    return _session_cwd(session_id) or os.getcwd()


#: Legacy-Einzeltools der Review-Gruppe (Default-Flaeche seit 0.6.176: dort
#: traegt eine Session-Zeile den Toolnamen, kein ``code_review:<op>``).
_LEGACY_REVIEW_TOOLS = frozenset({
    "code_diff_analysis", "code_review_assistant", "code_security_scan",
    "code_unused_finder", "code_pr_impact", "code_duplicates",
    "code_tests_for_symbol", "code_ui_gap",
})


def _session_code_review_seen(session_id: str) -> bool:
    """Hat die Session eine Review-Op benutzt (Dispatcher- oder Legacy-Name)?"""
    try:
        from .usage import session_ops

        for entry in session_ops(session_id):
            if entry.startswith("code_review:") or entry in _LEGACY_REVIEW_TOOLS:
                return True
        return False
    except Exception:  # noqa: BLE001
        return False


def on_commit_gate(**kwargs: Any) -> Optional[dict]:
    """pre_tool_call: ``git commit`` mit Source-Aenderungen braucht code_review.

    Rueckgabe ``{"action": "block", "message": …}`` beendet nur den Tool-Call.
    """
    try:
        if not _guard_enabled():
            return None
        from ._settings import get_setting

        if not get_setting("policy_enforce"):
            return None
        if str(kwargs.get("tool_name") or "") != "terminal":
            return None
        args = kwargs.get("args") or {}
        command = args.get("command") if isinstance(args, dict) else ""
        if not isinstance(command, str) or not _COMMIT_RE.search(command):
            return None
        session_id = str(kwargs.get("session_id") or "")
        if _session_code_review_seen(session_id):
            return None
        cwd = _commit_repo_dir(command, session_id)
        changed = _changed_source_files(cwd)
        if not changed:
            return None
        _logger.warning(
            "code_intel commit-gate blocked: %d source file(s) changed", len(changed)
        )
        sample = ", ".join(changed[:3])
        return {
            "action": "block",
            "message": _commit_gate_message_for(
                len(changed), sample, _session_seen_ops(session_id)
            ),
        }
    except Exception:  # noqa: BLE001 — ein defektes Gate darf keinen Turn brechen
        return None


# ---------------------------------------------------------------------------
# Merge-Konflikt-Anhang (t9, Plan codeintel-auto-begleiter)
# ---------------------------------------------------------------------------
# transform_terminal_output: Output mit Konfliktmarkern ("<<<<<<<") bekommt
# einen knappen Hinweis mit den betroffenen Dateien + merge_conflict_finder-Zahl.
_MERGE_CONFLICT_PATH_RES = (
    re.compile(r"Merge conflict in\s+([^\s'\"(),]+)"),
    re.compile(r"both modified:\s+([^\s'\"(),]+)"),
)
_MERGE_CONFLICT_TIMEOUT_S = 1.0
_MERGE_CONFLICT_MAX_PATHS = 5
_MERGE_CONFLICT_MAX_CHARS = 400


def _conflict_paths(output: str) -> list[str]:
    paths: list[str] = []
    for pattern in _MERGE_CONFLICT_PATH_RES:
        for match in pattern.finditer(output):
            candidate = match.group(1).strip().strip("'\"")
            if candidate and candidate not in paths:
                paths.append(candidate)
            if len(paths) >= _MERGE_CONFLICT_MAX_PATHS:
                return paths
    return paths


def _conflict_count(path: str) -> Optional[int]:
    """Konfliktzahl via code_merge_conflict_finder_tool (json-Modus, Timeout)."""
    def _fetch():
        from ._fmt import reset_output_mode, set_output_mode
        from .tools.git import code_merge_conflict_finder_tool

        token = set_output_mode("json")
        try:
            raw = code_merge_conflict_finder_tool(path=path)
        finally:
            reset_output_mode(token)
        return json.loads(raw) if isinstance(raw, str) else raw

    payload = _with_timeout(_fetch, _MERGE_CONFLICT_TIMEOUT_S)
    if not isinstance(payload, dict):
        return None
    for key in ("conflict_count", "conflicts_count", "total_conflicts", "total"):
        value = payload.get(key)
        if isinstance(value, int):
            return value
    conflicts = payload.get("conflicts")
    if isinstance(conflicts, list):
        return len(conflicts)
    return None


def on_transform_terminal_output(**kwargs: Any) -> Optional[str]:
    """Terminal-Output mit Konfliktmarkern: Dateien + finder-Zahl anhaengen.

    Fail-open: jeder Fehler -> None (Original-Output bleibt).
    """
    try:
        output = kwargs.get("output")
        if not isinstance(output, str) or "<<<<<<<" not in output:
            return None
        markers = output.count("<<<<<<<")
        paths = _conflict_paths(output)
        sample = ", ".join(paths) if paths else "(Datei im Output ungenannt)"
        number = ""
        if paths:
            count = None
            try:
                resolved = (
                    paths[0] if os.path.isabs(paths[0])
                    else os.path.join(os.getcwd(), paths[0])
                )
                count = _conflict_count(resolved)
            except Exception:  # noqa: BLE001 — Zahl ist Beiwerk, der Hinweis bleibt
                count = None
            if isinstance(count, int):
                number = f", finder: {count} Konflikt(e)"
        first = paths[0] if paths else "<datei>"
        line = (
            f"code_intel merge-conflict: {len(paths) or 1} Datei(en) ({markers} Marker im "
            f"Output{number}): {sample} — code_git op=\"merge_conflict_finder\" path=\"{first}\""
        )[:_MERGE_CONFLICT_MAX_CHARS]
        return output + "\n" + line
    except Exception:  # noqa: BLE001 — Hook darf nie werfen
        return None


# ---------------------------------------------------------------------------
# Auto-Index (t14, Plan codeintel-auto-begleiter)
# ---------------------------------------------------------------------------
# Beim ersten Kontakt mit einem Repo in einer Session: fehlt die Callgraph-DB
# oder ist sie aelter als der letzte Commit -> ensure_call_graph (inkrementell,
# SHA-256 je Datei) im Zeitbudget; Ergebnis als knappe Zeile. Max 1x je Session
# und Repo, auch bei Fehler (kein Spam).
_AUTO_INDEX_DONE: set[tuple[str, str]] = set()
_AUTO_INDEX_TIMEOUT_S = 5.0


def reset_auto_index() -> None:
    """Auto-Index-Merkliste leeren (Tests)."""
    _AUTO_INDEX_DONE.clear()


def _head_commit_time(root: str) -> Optional[float]:
    """ctime des letzten Commits (git log -1 --format=%ct) oder None."""
    try:
        import subprocess

        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        out = subprocess.run(
            ["git", "-C", root, "log", "-1", "--format=%ct"],
            capture_output=True, text=True, timeout=2, env=env,
        )
        if out.returncode == 0 and out.stdout.strip().isdigit():
            return float(out.stdout.strip())
    except Exception:  # noqa: BLE001
        pass
    return None


def auto_index_hint(
    resolved: str, session_id: Any = "", timeout_s: float = _AUTO_INDEX_TIMEOUT_S
) -> str:
    """Callgraph-DB automatisch bauen/aktualisieren; knappe Zeile oder ``""``."""
    try:
        from . import _call_graph as cg

        root = str(cg._project_root_for(resolved))
        db = str(cg.call_graph_db_path(root))
        key = (str(session_id or "-"), root)
        if key in _AUTO_INDEX_DONE:
            return ""
        _AUTO_INDEX_DONE.add(key)
        if os.path.exists(db):
            head = _head_commit_time(root)
            try:
                fresh = head is None or os.path.getmtime(db) >= head
            except OSError:
                fresh = False
            if fresh:
                return ""
        result = _with_timeout(
            lambda: cg.ensure_call_graph(root, time_budget_s=timeout_s),
            timeout_s + 0.5,
        )
        if not isinstance(result, dict):
            return ""
        files = int(result.get("files") or 0)
        defs = int(result.get("defs") or 0)
        calls = int(result.get("calls") or 0)
        if not files:
            return ""
        name = os.path.basename(root.rstrip("/")) or root
        return (
            f"code_intel auto-index: {files} Dateien, {defs} Symbole, {calls} Aufruf(e) "
            f"in {name} — frisch fuer callers/impact/repo_map/workspace_symbols "
            f"({call_hint('index', path=root)} baut manuell neu)"
        )
    except Exception:  # noqa: BLE001 — Auto-Index darf nie werfen
        return ""


# ---------------------------------------------------------------------------
# Nudge-Zaehler (t16, Plan codeintel-auto-begleiter)
# ---------------------------------------------------------------------------
# post_tool_call zaehlt code-lose Calls je Session; beim 3. in Folge legt er einen
# Nudge an, den transform_tool_result an das NAECHSTE Ergebnis anhaengt (eine Zeile).
# Danach Drossel (fruehestens 5 Calls spaeter), max 3 pro Session (t4: war 6,
# Nudge zaehlte 4x fälschlich — Plan-/MD-Reads und neue Scratch-Dateien).
_NUDGE_TOOLS = frozenset({"read_file", "search_files", "patch", "write_file"})
_NUDGE_THRESHOLD = 3
_NUDGE_COOLDOWN = 5
_NUDGE_MAX_PER_SESSION = 3
_NUDGE_STATE: dict[str, dict[str, Any]] = {}
# Grobe Symbol-Erkennung fuer write_file-Inhalte: ohne Definition ist eine frisch
# geschriebene Datei kein code_edit-Kandidat (kein replace_body-Hinweis).
_DEF_RE = re.compile(
    r"(?m)^\s*(?:pub(?:\([^)]*\))?\s+)?(?:export\s+(?:default\s+)?)?(?:async\s+)?"
    r"(?:def|class|function|func|fun|fn|struct|interface|type|impl|"
    r"const|let|var|public|private|protected|static)\b"
)
# R57-07: Fehlermeldungen am Ergebnis-Anfang (read_file/patch). Inhaltstreffer wie
# `error = compute()` mitten im Text sind kein Fehlschlag.
_READ_FAIL_RE = re.compile(
    r"^(?:error\b|exception\b|traceback\b|could not\b|failed to\b|"
    r"file not found|path not found|not found\b|no such file|does not exist|"
    r"nicht gefunden|permission denied|is a directory)"
)


def _nudge_path(tool_name: str, args: dict) -> str:
    p = args.get("path")
    if isinstance(p, str) and p.strip():
        return p.strip()
    return ""


def reset_nudge_state() -> None:
    """Nudge-Zaehler leeren (Tests)."""
    _NUDGE_STATE.clear()


def _nudge_state(session_id: Any) -> dict[str, Any]:
    return _NUDGE_STATE.setdefault(
        str(session_id or "-"),
        {"streak": 0, "since": 0, "emitted": 0, "pending": "",
         "last_path": "", "last_tool": "", "seen_paths": set()},
    )


def _nudge_take(session_id: Any) -> str:
    state = _NUDGE_STATE.get(str(session_id or "-"))
    if state and state.get("pending"):
        line = str(state["pending"])
        state["pending"] = ""
        # t4: Slot erst zaehlen, wenn der Hinweis wirklich ausgeliefert wurde
        # (verworfenes pending nach code_* verbraucht kein Session-Budget).
        state["emitted"] = int(state.get("emitted") or 0) + 1
        return line
    return ""


def _is_code_losing_call(tool_name: str, args: dict) -> bool:
    if tool_name in _NUDGE_TOOLS:
        path = _nudge_path(tool_name, args)
        if path:
            low = path.lower()
            if _BUILD_ARTIFACTS.search(path.replace("\\", "/")):
                return False
            if tool_name == "search_files":
                # Verzeichnis/Repo-Root ('.', 'src', 'repo/') ist Source-Suche
                # und zaehlt; nur eine Datei mit Nicht-Source-Endung nicht.
                base = low.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
                if base not in (".", "..") and "." in base and not _SRC_EXT.search(base):
                    return False
            elif not _SRC_EXT.search(low):
                return False          # .md/.json/Plan-Dateien zaehlen nicht
        return True
    if tool_name == "terminal":
        cmd = args.get("command")
        if isinstance(cmd, str) and _GREP.search(cmd) and _SRC_EXT.search(cmd.lower()):
            return True
    return False


def _nudge_line(last_path: str, last_tool: str = "") -> str:
    if last_path and _SRC_EXT.search(last_path.lower()):
        if last_tool == "patch":
            # t11: echte Aenderungen bekommen den Edit-Pfad, nicht overview.
            # t4: write_file nie replace_body — auf neue Dateien passt das nicht.
            return (
                f"code_intel nudge: {_NUDGE_THRESHOLD} code-lose Aufrufe in Folge — "
                f"Datei-Aenderung: naechster Schritt "
                f'{call_hint("replace_body", path=last_path, symbol="<name>")} '
                "(new_body=<Definition>, dry_run=true) oder "
                f"{call_hint('refactor', path=last_path)} fuer Muster."
            )
        return (
            f"code_intel nudge: {_NUDGE_THRESHOLD} code-lose Aufrufe in Folge — "
            f"naechster Schritt: {call_hint('overview', path=last_path)} "
            f"(oder {call_hint('impact', path='<datei>', symbol='<name>')})."
        )
    return (
        f"code_intel nudge: {_NUDGE_THRESHOLD} code-lose Aufrufe in Folge — "
        f"{call_hint('search', query='<begriff>', path='<repo>')} spart den naechsten grep."
    )


def on_nudge_post_tool_call(**kwargs: Any) -> None:
    """post_tool_call: zaehlt code-lose Calls; beim 3. in Folge Nudge anlegen."""
    try:
        tool_name = str(kwargs.get("tool_name") or "")
        raw_args = kwargs.get("args")
        args = raw_args if isinstance(raw_args, dict) else {}
        state = _nudge_state(kwargs.get("session_id"))
        state["since"] += 1
        if tool_name.startswith("code_"):
            state["streak"] = 0
            state["pending"] = ""  # t4: Nudge nach code_*-Aufruf verwerfen
            return
        if tool_name == "write_file":
            content = args.get("content")
            no_symbols = isinstance(content, str) and not _DEF_RE.search(content)
            raw_key = _nudge_path(tool_name, args)
            path_key = os.path.abspath(os.path.expanduser(raw_key)) if raw_key else ""
            seen = state.get("seen_paths")
            if not isinstance(seen, set):
                seen = state["seen_paths"] = set()
            first_seen = bool(path_key) and path_key not in seen
            if path_key:
                seen.add(path_key)
            if no_symbols:
                return  # Datei ohne Symbole: kein Code-Edit-Kandidat
            if first_seen:
                return  # neu angelegte Datei zaehlt nicht
        if not _is_code_losing_call(tool_name, args):
            return
        if tool_name in ("read_file", "patch"):
            # R56-18: fehlgeschlagene oder nicht existierende Ziele zaehlen
            # nicht — sonst empfahl der Nudge einen Pfad, den es nicht gibt.
            # Nur wenn ein Ergebnis vorliegt (post_tool_call liefert `result`);
            # ohne Ergebnis bleibt das bisherige Zaehlverhalten.
            raw_target = _nudge_path(tool_name, args)
            result_text = str(kwargs.get("result") or "")
            if result_text:
                # R57-07: Fehlschlag nur, wenn das Ergebnis mit einer Fehlermeldung
                # BEGINNT. Vorher genuegte "error"/"not found" irgendwo in den
                # ersten 300 Zeichen — ein erfolgreicher Read von Code mit
                # ``error = ...`` zaehlte damit nie.
                head = result_text.lstrip()[:160].lower()
                failed = bool(_READ_FAIL_RE.match(head))
                if failed:
                    return
                if raw_target and not os.path.exists(os.path.expanduser(raw_target)):
                    return
        state["streak"] += 1
        state["last_tool"] = tool_name
        last = args.get("path") if isinstance(args.get("path"), str) else ""
        if not last and isinstance(args.get("command"), str):
            last = _guard_source_path(args["command"])
        if last:
            state["last_path"] = last
        else:
            last = state.get("last_path", "")
        if (
            state["streak"] >= _NUDGE_THRESHOLD
            and not state["pending"]
            and state["emitted"] < _NUDGE_MAX_PER_SESSION
            and (state["emitted"] == 0 or state["since"] >= _NUDGE_COOLDOWN)
        ):
            state["pending"] = _nudge_line(last, str(state.get("last_tool") or ""))
            state["since"] = 0
            state["streak"] = 0
    except Exception:  # noqa: BLE001 — Zaehler darf nie werfen
        pass
