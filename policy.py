"""Policy-Kern fuer die code_intel-Policy-Middleware (Plan codeintel-policy-middleware).

Warum: Der Guard blockiert heute read_file/search_files/terminal mit einer
Fehlermeldung samt Hinweis. Gemessen in 14 Tagen (state.db): 934 Blocks, danach
nur ~7 % der Folge-Calls an code_*, und 151/179 read_file-Vollblocks endeten in
gechunktem read_file(offset/limit). Die Regel "Source-Code nur ueber code_intel"
kann erst greifen, wenn der Aufruf ERSETZT wird statt blockiert (p2-p4).

Dieses Modul enthaelt nur die reine Logik und die Settings-Leser:

* ``policy_enabled()`` / ``ticket_ttl_s()`` — Schalter und Ticket-Lebensdauer
* ``is_source_file(path)`` — Sprachen, die ``detect_language`` kennt, ohne
  Build-Artefakte (node_modules, dist, build, target, .venv, ...)
* ``TicketStore`` — In-Memory-Tickets (session_id, realpath) -> monotonic ts;
  nach einem code_search/code_lsp auf eine Datei ist der Zeilen-Read frei
* ``decide_read()`` / ``decide_search()`` — die Regelentscheidung ohne Host-Bezug

Keine Hook-/Middleware-Registrierung in diesem Modul (das machen p2-p4 in
``__init__``/. ``hooks``). Kein Import von ``hooks`` auf Modulebene: hooks darf
policy nicht importieren (Zyklus), Aufrufer importieren Helfer lazy.
"""

from __future__ import annotations

import ast
import json
import os
import re
import threading
import time
from typing import Any, Callable, Optional

# Build-Artefakte: per AST nicht rekonstruierbar -> nie ersetzen. Wie
# hooks._BUILD_ARTIFACTS, plus .venv/ und __pycache__/.
_BUILD_ARTIFACTS = re.compile(
    r"node_modules|(?:^|[\\/])dist/|\.next/|(?:^|[\\/])build/|vendor/|"
    r"\.min\.|(?:^|[\\/])target/|\.bundle\.|(?:^|[\\/])\.venv/|__pycache__/"
)

# Ein nackter Bezeichner (R3 search_files -> code_search); Regex/Glob/Alternation
# bleibt beim nativen Tool. Deckungsgleich mit hooks._PLAIN_IDENT.
PLAIN_IDENT_RE = re.compile(r"^[A-Za-z_][\w.]*$")

DEFAULT_TICKET_TTL_MIN = 60.0


def policy_enabled() -> bool:
    """True, wenn die Policy-Middleware aktiv ist (Setting ``policy_enforce``)."""
    from ._settings import get_setting

    return bool(get_setting("policy_enforce"))


def ticket_ttl_s() -> float:
    """Ticket-TTL in Sekunden aus ``ticket_ttl_min`` (Fallback 60 min, nie negativ)."""
    from ._settings import get_setting

    raw = get_setting("ticket_ttl_min")
    try:
        minutes = float(str(raw).strip())
    except (TypeError, ValueError):
        minutes = DEFAULT_TICKET_TTL_MIN
    if minutes < 0:
        minutes = 0.0
    return minutes * 60.0


def is_source_file(path: Any) -> bool:
    """True, wenn code_intel die Datei parsen kann und sie kein Build-Artefakt ist.

    Die Sprachliste kommt ausschliesslich aus ``tools.language.detect_language``
    (``_EXT_TO_LANG``: .py .pyi .js .jsx .mjs .cjs .ts .tsx .mts .cts .rs .rt
    .antt .go .java .c .cpp .cc .cxx .h .hpp). Alles andere (.md .json .yaml
    .log .css .vue .svelte .sql .rb .php, unbekannte Endungen) bleibt beim
    nativen Tool. Wirft nie — Policy darf keinen Turn brechen.
    """
    if not isinstance(path, (str, os.PathLike)):
        return False
    text = str(path).strip()
    if not text:
        return False
    if _BUILD_ARTIFACTS.search(text.replace("\\", "/")):
        return False
    try:
        from .tools.language import detect_language

        return detect_language(text) is not None
    except Exception:  # noqa: BLE001 — Policy darf nie werfen
        return False


class TicketStore:
    """Tickets ``(session_id, realpath) -> monotonic-Zeitstempel``.

    Ein Ticket entsteht nach einem code_search/code_lsp-Aufruf auf eine Datei (p2)
    und erlaubt danach read_file-Zeilenbereiche auf genau diese Datei. Abgelaufene
    Tickets raeumt ``has()`` beim naechsten Zugriff weg. Threadsicher, weil
    Middleware- und Post-Hooks im Gateway-Prozess aus mehreren Threads laufen
    koennen. ``ttl_s``/``now`` sind fuer Tests injizierbar; ohne Angabe gilt das
    Setting ``ticket_ttl_min``.
    """

    def __init__(self, ttl_s: Optional[float] = None) -> None:
        self._lock = threading.Lock()
        self._tickets: dict[tuple[str, str], float] = {}
        self._ttl_s = ttl_s

    def _ttl(self) -> float:
        if self._ttl_s is None:
            return ticket_ttl_s()
        return float(self._ttl_s)

    @staticmethod
    def _key(session_id: Any, path: Any) -> tuple[str, str]:
        text = str(path)
        try:
            real = os.path.realpath(text)
        except OSError:
            real = text
        return (str(session_id or ""), real)

    def record(self, session_id: Any, path: Any, *, now: Optional[float] = None) -> None:
        """Ticket fuer (Session, Datei) setzen; ``now`` nur fuer Tests."""
        ts = time.monotonic() if now is None else float(now)
        key = self._key(session_id, path)
        with self._lock:
            self._tickets[key] = ts

    def has(self, session_id: Any, path: Any, *, now: Optional[float] = None) -> bool:
        """True, wenn ein gueltiges (nicht abgelaufenes) Ticket existiert."""
        key = self._key(session_id, path)
        ts = time.monotonic() if now is None else float(now)
        ttl = self._ttl()
        with self._lock:
            recorded = self._tickets.get(key)
            if recorded is None:
                return False
            if ts - recorded > ttl:
                self._tickets.pop(key, None)
                return False
            return True

    def clear(self, session_id: Any = None) -> None:
        """Alle Tickets loeschen — oder nur die einer Session."""
        with self._lock:
            if session_id is None:
                self._tickets.clear()
                return
            sid = str(session_id)
            for key in [k for k in self._tickets if k[0] == sid]:
                self._tickets.pop(key, None)

    def __len__(self) -> int:
        with self._lock:
            return len(self._tickets)


def decide_read(path: Any, args: Optional[dict], *, has_ticket: bool = False) -> str:
    """Regel R1/R2: ``"overview"`` (Ersatz liefern) oder ``"passthrough"``.

    * kein Source (Doku, YAML, JSON, Logs, nicht unterstuetzte Sprache,
      Build-Artefakt) -> passthrough
    * Zeilenbereich (``offset`` oder ``limit`` gesetzt) -> passthrough
      (t5: Bereichsabruf ist erlaubt, auch ohne Ticket; die ersetzte
      Volltext-Meldung sagte das bereits zu — 77 Blocks/30d widersprachen)
    * ganzer Read (weder ``offset`` noch ``limit``) -> overview, auch mit Ticket

    ``has_ticket`` bleibt nur als API-kompatibles Argument erhalten und hat
    fuer read_file keine Wirkung mehr (Tickets gelten dem Shell-Zeilenbereich).
    """
    if not is_source_file(path):
        return "passthrough"
    if not isinstance(args, dict):
        args = {}
    from .hooks import _is_real_read_range

    if _is_real_read_range(args):
        return "passthrough"
    return "overview"


def decide_search(args: Optional[dict]) -> str:
    """Regel R3: ``"code_search"`` (Ersatz) oder ``"passthrough"``.

    Nur content-Suche nach einem nackten Bezeichner ohne Filter. Regex,
    Alternation, Globs, ``target=files`` und ``file_glob`` bleiben beim nativen
    Tool (code_search kann diese Filter nicht abbilden).
    """
    if not isinstance(args, dict):
        return "passthrough"
    target = str(args.get("target") or "content").strip().lower()
    if target != "content":
        return "passthrough"
    if args.get("file_glob"):
        return "passthrough"
    pattern = str(args.get("pattern") or "").strip()
    if not pattern or not PLAIN_IDENT_RE.match(pattern):
        return "passthrough"
    return "code_search"


# ---------------------------------------------------------------------------
# Middleware (p2): tool_execution — read_file-Ersatz, Ticket-Pflicht
# ---------------------------------------------------------------------------

_STORE: Optional[TicketStore] = None
_STORE_LOCK = threading.Lock()

# Tools, die ein Ticket auf eine Datei ausstellen (R2).
_TICKET_TOOLS = ("code_search", "code_lsp")

_OVERVIEW_RESULT = (
    "[code_intel] {path} — Dateitext wird von der Policy nicht geliefert "
    "(Source-Code laeuft ueber code_intel).\n"
    "{payload}\n"
    "Zeilen lesen: read_file(offset=1, limit=120) ist jederzeit erlaubt "
    "(kein Ticket noetig)."
)


def ticket_store() -> TicketStore:
    """Prozessweiter Ticket-Store (Singleton; ``reset_ticket_store()`` fuer Tests)."""
    global _STORE
    with _STORE_LOCK:
        if _STORE is None:
            _STORE = TicketStore()
        return _STORE


def reset_ticket_store() -> None:
    """Ticket-Store verwerfen (nur Tests/Neuinitialisierung)."""
    global _STORE
    with _STORE_LOCK:
        _STORE = None


def _looks_like_error(result: Any) -> bool:
    """True, wenn ein Tool-Ergebnis einen Fehler meldet (dann kein Ticket)."""
    if not isinstance(result, str):
        return False
    head = result[:500]
    if '"status": "error"' in head or '"status":"error"' in head:
        return True
    if "❌ Error" in head or "Tree-sitter not available" in head:
        return True
    return head.lstrip().startswith("Error:")


def _as_dict(raw: Any) -> dict:
    """JSON-String oder dict -> dict (sonst leer)."""
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _ticket_targets(tool_name: Any, args: Any) -> list[str]:
    """Datei-Pfade, die ein erfolgreicher code_*-Call 'angefasst' hat.

    Direkt (code_search/code_lsp) oder ueber die tool_call-Bridge
    (``{"calls": [{"name": ..., "arguments": {...}}]}``).
    """
    targets: list[str] = []
    if tool_name in _TICKET_TOOLS:
        args = _as_dict(args)
        path = args.get("path")
        if isinstance(path, str) and path.strip():
            targets.append(path.strip())
        return targets
    if tool_name == "tool_call":
        calls = _as_dict(args).get("calls") or []
        if isinstance(calls, str):
            try:
                calls = json.loads(calls)
            except ValueError:
                calls = []
        if isinstance(calls, list):
            for call in calls:
                if not isinstance(call, dict) or call.get("name") not in _TICKET_TOOLS:
                    continue
                inner = _as_dict(call.get("arguments"))
                path = inner.get("path")
                if isinstance(path, str) and path.strip():
                    targets.append(path.strip())
    return targets


def _resolve_target(raw: str, session_id: str) -> Optional[str]:
    """Path zum Ticket-Schluessel aufloesen (Session-cwd-aware); None bei Fehler."""
    try:
        from .hooks import _resolve_guard_path

        return _resolve_guard_path(raw, {"session_id": session_id})
    except Exception:  # noqa: BLE001 — Policy darf nie werfen
        return None


def _record_tickets(session_id: str, targets: list[str]) -> None:
    store = ticket_store()
    for raw in targets:
        resolved = _resolve_target(raw, session_id)
        if resolved and os.path.isfile(resolved):
            store.record(session_id, resolved)


# ---------------------------------------------------------------------------
# Impact-Anhang im read_file-Ersatz (t3, Plan codeintel-auto-begleiter)
# ---------------------------------------------------------------------------
# Der Ersatztext lieferte bisher nur die Symboluebersicht; code_graph (callers/
# impact) wurde dadurch nie automatisch benutzt. Jetzt haengt der Ersatz eine
# knappe callers-Zeile je Top-Level-Symbol an — best effort, nur wenn eine
# Callgraph-DB des Projekts existiert, mit hartem Zeitbudget.
_IMPACT_SYMBOL_LIMIT = 3
_IMPACT_TIMEOUT_S = 1.0
_IMPACT_KINDS = ("function", "class", "interface", "struct")


def _impact_timeout(fn, seconds: float):
    """``fn()`` mit Zeitgrenze; Timeout/Exception -> None (nie werfen)."""
    box: dict = {}

    def _run() -> None:
        try:
            box["value"] = fn()
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    worker = threading.Thread(target=_run, daemon=True)
    worker.start()
    worker.join(max(0.0, float(seconds)))
    if worker.is_alive() or "error" in box:
        return None
    return box.get("value")


def _top_level_symbol_names(resolved: str, limit: int = _IMPACT_SYMBOL_LIMIT) -> list[str]:
    """Namen der Top-Level-Symbole einer Datei (max ``limit``); Fehler -> []."""
    try:
        from .tools.symbols_extractor import code_symbols_tool

        raw = code_symbols_tool(path=resolved, pattern="", include_body=False, _raw=True)
        data = json.loads(raw) if isinstance(raw, str) else raw
        symbols = data if isinstance(data, list) else (data or {}).get("symbols", [])
        names: list[str] = []
        for sym in symbols or []:
            if not isinstance(sym, dict):
                continue
            if str(sym.get("kind") or "") not in _IMPACT_KINDS:
                continue
            name = str(sym.get("name") or "").strip()
            if name and name not in names:
                names.append(name)
            if len(names) >= limit:
                break
        return names
    except Exception:  # noqa: BLE001 — Policy darf nie werfen
        return []


def _compute_impact(resolved: str) -> str:
    names = _top_level_symbol_names(resolved)
    if not names:
        return ""
    from . import _call_graph as call_graph

    root = call_graph._project_root_for(resolved)
    db = call_graph.call_graph_db_path(root)
    if not os.path.exists(db):
        return ""
    # Einmal die Kanten laden (je Symbol 0,4 s fuer callers_of waere ueber Budget);
    # sieht die API anders aus, je Symbol ueber callers_of.
    try:
        by_dst = call_graph._load_edges(root)
    except Exception:  # noqa: BLE001
        by_dst = None
    parts: list[str] = []
    for name in names:
        try:
            if by_dst is not None:
                rows = [
                    r for r in by_dst.get(name, [])
                    if isinstance(r, tuple) and len(r) > 2 and r[2] == "calls"
                ]
                count = len({(r[0], r[1]) for r in rows})
            else:
                res = call_graph.callers_of(root, name, depth=0)
                count = len(res.get("direct") or [])
        except Exception:  # noqa: BLE001 — ein Symbol darf die anderen nicht kippen
            continue
        parts.append(f"{name}={count}")
    if not parts:
        return ""
    return f"callers: {', '.join(parts)} — code_graph op=callers"


def _impact_line(resolved: str) -> str:
    """Impact-Zeile fuer den read_file-Ersatz; ``""`` wenn nichts ermittelbar."""
    try:
        line = _impact_timeout(lambda: _compute_impact(resolved), _IMPACT_TIMEOUT_S)
    except Exception:  # noqa: BLE001 — Policy darf nie werfen
        return ""
    return line if isinstance(line, str) else ""


def _read_file_replacement(args: Any, session_id: str) -> Optional[str]:
    """R1/R2: Ersatztext fuer read_file auf Source ohne (gueltiges) Ticket."""
    args = _as_dict(args)
    raw_path = args.get("path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        return None
    resolved = _resolve_target(raw_path, session_id)
    if resolved is None:
        return None
    if decide_read(resolved, args) != "overview":
        return None
    from .hooks import _overview_payload, _record_guard_usage

    payload = _overview_payload(resolved, raw_path)
    if not payload:
        return None
    text = _OVERVIEW_RESULT.format(path=raw_path, payload=payload)
    impact = _impact_line(resolved)
    if impact:
        text += "\n" + impact
    # t14: Auto-Index — Callgraph-DB bauen/aktualisieren, Zeile anhängen.
    try:
        from .hooks import auto_index_hint

        index_line = auto_index_hint(resolved, session_id)
    except Exception:  # noqa: BLE001 — Zusatz darf den Ersatz nie kippen
        index_line = ""
    if index_line:
        text += "\n" + index_line
    _record_guard_usage("overview", {"session_id": session_id})
    return text


_SEARCH_RESULT = (
    "[code_intel] search_files(\"{pattern}\", \"{path}\") — Bezeichnersuche auf "
    "Source liefert code_search-Treffer mit Symbolkontext statt eines Fehlers.\n"
    "{payload}"
)


def _search_files_replacement(args: Any, session_id: str) -> Optional[str]:
    """R3: search_files-Bezeichnersuche auf Source -> code_search-Treffer (Erfolg)."""
    args = _as_dict(args)
    if decide_search(args) != "code_search":
        return None
    pattern = str(args.get("pattern") or "").strip()
    raw_path = str(args.get("path") or ".")
    resolved = _resolve_target(raw_path, session_id)
    if not resolved:
        return None
    try:
        from . import hooks

        if hooks._BUILD_ARTIFACTS.search(resolved.replace("\\", "/")):
            return None
        if os.path.isdir(resolved):
            # R56-16: Projektwurzel mit src/ — eine Ebene zu wenig.
            if not hooks._dir_has_source_near(resolved):
                return None
        elif not hooks._SRC_EXT.search(resolved):
            return None
        payload = hooks._search_replacement(resolved, pattern)
        if not payload:
            return None
        hooks._record_guard_usage("search", {"session_id": session_id})
        return _SEARCH_RESULT.format(pattern=pattern, path=raw_path, payload=payload)
    except Exception:  # noqa: BLE001 — Policy darf nie werfen
        return None


def on_tool_execution(
    tool_name: str,
    args: Any,
    next_call: Callable[[Any], Any],
    session_id: str = "",
    **kwargs: Any,
) -> Any:
    """tool_execution-Middleware: read_file auf Source -> code_intel-Ersatz.

    Vertrag des Hosts (hermes_cli/middleware.py): ``next_call(args)`` genau
    einmal rufen ODER weglassen und ein Ergebnis liefern (= Ersatz, kein Fehler).
    Eine Exception NACH ``next_call`` wird vom Host re-raised — deshalb steht
    ``next_call`` nie in einem try, das nochmal ruft. Alles andere ist fail-open.
    """
    sid = str(session_id or "")
    enabled = False
    try:
        enabled = policy_enabled()
    except Exception:  # noqa: BLE001
        enabled = False

    if enabled and tool_name in ("read_file", "search_files"):
        try:
            if tool_name == "read_file":
                replacement = _read_file_replacement(args, sid)
            else:
                replacement = _search_files_replacement(args, sid)
        except Exception:  # noqa: BLE001 — Policy darf nie werfen
            replacement = None
        if replacement is not None:
            return replacement

    targets: list[str] = []
    if enabled:
        try:
            targets = _ticket_targets(tool_name, args)
        except Exception:  # noqa: BLE001
            targets = []

    result = next_call(args)
    if targets:
        try:
            if not _looks_like_error(result):
                _record_tickets(sid, targets)
        except Exception:  # noqa: BLE001 — Ticket-Pflege darf nie werfen
            pass
    return result


# ---------------------------------------------------------------------------
# execute_code-Gate (p4, R5)
# ---------------------------------------------------------------------------
# hermes_tools.terminal in execute_code laeuft ueber handle_function_call und
# wird vom grep-Guard erfasst. subprocess/os.system/os.popen und open()/
# Path.read_text umgehen den Hook (14 Tage: 122 subprocess-grep, 220 open(src),
# 367 read_text) — dieses Gate schliesst das Loch.

_R5_SHELL = re.compile(r"\b(?:subprocess|os\.system|os\.popen)\b")
_R5_SHELL_READ = re.compile(
    r"\b(?:grep|egrep|fgrep|rg|sed|cat|head|tail|awk|nl|less|more)\b"
)
_R5_PATH_TOKEN = re.compile(
    r"[\w./@~-]+\.(?:py|pyi|ts|tsx|js|jsx|mjs|cjs|go|rs|java|c|h|cpp|cc|cxx|hpp|rt)\b"
)
_R5_OPEN_CALL = re.compile(
    r"""\bopen\s*\(\s*[fF]?['"]([^'"\n]+)['"]\s*(?:,\s*[fF]?['"]([^'"\n]*)['"])?"""
)
_R5_PATH_READ = re.compile(
    r"""\bPath\s*\(\s*[fF]?['"]([^'"\n]+)['"]\s*\)\s*\.\s*(?:read_text|read_bytes|open)\s*\("""
)

def _execute_code_message(path: str) -> str:
    """Blocktext fuer execute_code-Reads in der aktiven Tool-Flaeche (R56-03)."""
    from ._hints import call_hint

    return (
        "🚫 code_intel Policy: execute_code liest Source-Code am code_intel vorbei "
        f"(R5, {path}).\n"
        f"Nutze {call_hint('overview', path=path)} | {call_hint('symbols', path=path)} | "
        f"{call_hint('search', query='<begriff>', path='<dir>')} oder read_file mit "
        "Ticket nach code_search. hermes_tools.terminal-Aufrufe laufen ueber den "
        "grep-Guard.\nAbschalten: CODE_INTEL_POLICY=0"
    )


def _const_str(node: Any) -> Optional[str]:
    """String-Konstante eines AST-Knotens oder None."""
    if isinstance(node, getattr(ast, "Constant", ())) and isinstance(getattr(node, "value", None), str):
        return node.value
    return None


def _python_read_violations(code: str) -> Optional[list[tuple[str, str]]]:
    """``open()``/``Path.read_text`` auf Source per AST (praezise).

    Rueckgabe Liste ``(raw_path, kind)``; ``None`` wenn der Code nicht parsbar
    ist (dann greift der Regex-Fallback in ``_execute_code_violation``).
    """
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return None
    hits: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id == "open":
            raw = _const_str(node.args[0]) if node.args else None
            if raw is None:
                for kw in node.keywords:
                    if kw.arg == "file":
                        raw = _const_str(kw.value)
            if not raw:
                continue
            mode = _const_str(node.args[1]) if len(node.args) >= 2 else None
            for kw in node.keywords:
                if kw.arg == "mode":
                    mode = _const_str(kw.value)
            if mode and any(ch in mode for ch in ("w", "a", "x", "+")):
                continue
            if is_source_file(raw):
                hits.append((raw, "open"))
        elif isinstance(func, ast.Attribute) and func.attr in ("read_text", "read_bytes", "open"):
            base = func.value
            if isinstance(base, ast.Call) and base.args:
                bf = base.func
                if isinstance(bf, ast.Name) and bf.id == "Path":
                    raw = _const_str(base.args[0])
                    if raw and is_source_file(raw):
                        hits.append((raw, "path_read"))
    return hits


def _execute_code_violation(code: Any) -> Optional[dict]:
    """R5-Heuristik: liest der execute_code-Code Source am code_intel vorbei?

    Rueckgabe ``{"raw_path": ..., "kind": "shell"|"open"|"path_read"}`` oder None.
    Schreibendes ``open(..., "w"/"a"/"x"/"+")`` ist erlaubt; hermes_tools.terminal
    ist hier absichtlich nicht erfasst (laeuft ueber handle_function_call ->
    grep-Guard).
    """
    if not isinstance(code, str) or not code.strip():
        return None
    if _R5_SHELL.search(code) and _R5_SHELL_READ.search(code):
        for m in _R5_PATH_TOKEN.finditer(code):
            if is_source_file(m.group(0)):
                return {"raw_path": m.group(0), "kind": "shell"}
    hits = _python_read_violations(code)
    if hits:
        raw, kind = hits[0]
        return {"raw_path": raw, "kind": kind}
    if hits is not None:
        return None
    # Code nicht parsbar (Fragment/SyntaxError): Regex-Fallback.
    for m in _R5_OPEN_CALL.finditer(code):
        path = m.group(1)
        mode = m.group(2) or ""
        if any(ch in mode for ch in ("w", "a", "x", "+")):
            continue
        if is_source_file(path):
            return {"raw_path": path, "kind": "open"}
    for m in _R5_PATH_READ.finditer(code):
        path = m.group(1)
        if is_source_file(path):
            return {"raw_path": path, "kind": "path_read"}
    return None


def _execute_code_payload(code: str, raw_path: str, session_id: str) -> str:
    """Treffer-/Overview-Payload fuer das execute_code-Gate (best effort)."""
    try:
        resolved = _resolve_target(raw_path, session_id)
        if not resolved:
            return ""
        from . import hooks

        pm = hooks._GREP_PATTERN_RE.search(code or "")
        pattern = ""
        if pm:
            pattern = pm.group(1) or pm.group(2) or pm.group(3) or ""
        if pattern and PLAIN_IDENT_RE.match(pattern):
            payload = hooks._search_replacement(resolved, pattern)
            if payload:
                hooks._record_guard_usage("search", {"session_id": session_id})
                return payload
        payload = hooks._overview_payload(resolved, raw_path)
        if payload:
            hooks._record_guard_usage("overview", {"session_id": session_id})
        return payload
    except Exception:  # noqa: BLE001 — Policy darf nie werfen
        return ""


def on_pre_tool_call_execute_code(
    tool_name: str = "", args: Any = None, session_id: str = "", **kwargs: Any
) -> Optional[dict]:
    """pre_tool_call-Hook (R5): execute_code, das Source am code_intel vorbei liest."""
    try:
        if tool_name != "execute_code" or not policy_enabled():
            return None
        code = _as_dict(args).get("code")
        violation = _execute_code_violation(code)
        if not violation:
            return None
        raw_path = violation["raw_path"]
        message = _execute_code_message(raw_path)
        payload = _execute_code_payload(
            code if isinstance(code, str) else "", raw_path, str(session_id or "")
        )
        if payload:
            message = message + "\n\n" + payload
        return {"action": "block", "message": message}
    except Exception:  # noqa: BLE001 — Hook darf nie werfen
        return None
