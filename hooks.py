"""pre_llm_call hook for code_intel — injects symbol context + diagnostics for mentioned files."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any, Optional

# Cache for pre_llm_call context lookups
_pre_llm_call_cache: dict = {}  # abs_path -> (text, timestamp, (mtime_ns, size))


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
    '.py', '.ts', '.tsx', '.js', '.rs', '.go', '.java',
    ' file', ' code', ' fix', ' refactor', ' test',
    'funktion', 'klasse', 'methode', 'modul', 'datei', 'symbol', 'schnittstelle',
    'referenz', 'aufrufer', 'abhängig', 'abhaengig', 'refactor', 'umbenenn',
    'bug', 'fehler', 'stacktrace', 'implementier', 'unit test', 'diagnose',
)

# Strenger als _code_keywords: loest den Kurzhinweis im Haupt-Agenten aus.
# Bewusst konservativ — der Text landet in JEDEM passenden Turn im Prompt.
_CODE_INTENT_RE = re.compile(
    r"(?i)(code[ _-]?intel|codebasis|codebase|quellcode"
    r"|\bdatei\b|\bfunktion\b|\bklasse\b|\bmethode\b|\bsymbol\b"
    r"|refactor|umbenenn|rename|callers?|callees?|referenzen"
    r"|dead ?code|ungenutzt|testabdeckung|coverage"
    r"|\.(py|ts|tsx|js|jsx|go|rs|java|rb|php|sql)\b)"
)

_CODE_INTENT_HINT = (
    "code_intel (geladen, JSON): `code_search op=overview` sagt in ~300 Zeichen, "
    "was in einer Datei steckt — vor jedem read_file einer ganzen Datei. "
    "`op=capsule` gibt Signatur + Top-Referenzen, `code_lsp op=references` ersetzt grep, "
    "`code_graph op=impact` zeigt den Blast-Radius vor Aenderungen, "
    "`code_lsp op=diagnostics` prueft direkt nach dem Edit. "
    "read_file nur fuer exakte Zeilenbereiche und Nicht-Code-Dateien."
)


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


def _find_file_references(text: str) -> list[str]:
    """Extract file references from text using regex patterns."""
    refs = re.findall(
        r'(?:^|[\s"\'`({])((?:@/|\./|/)?[\w/_.-]+\.(?:py|ts|tsx|js|jsx|rs|go|java|css|scss))',
        text
    )
    if not refs:
        refs = re.findall(
            r'(?:^|[\s"\'`({])((?:@/|\./)?[\w/_.-]+/(?:[\w/_.-]+\.(?:py|ts|tsx|js|jsx|rs|go|java)))',
            text
        )
    return refs[:3]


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


def _code_intent_hint(kwargs: dict) -> Optional[str]:
    """Kurzhinweis fuer eine Code-Frage im Haupt-Agenten (ohne Dateipfad).

    Zweck: Die Steering-Sektion steht einmal im System-Prompt und wird im
    Turn-Rauschen uebersehen. Scout injiziert seinen Hinweis bei jedem Turn —
    deshalb gewinnt es den Wettbewerb um Aufmerksamkeit. Dieser Hook zieht
    nach: nur bei erkanntem Code-Intent, nur ohne Dateipfad (sonst gibt es
    schon konkreten Symbolkontext) und nie in Subagenten (die haben ihre
    eigene Steering).
    """
    if kwargs.get("parent_session_id"):
        return None
    msg = _last_user_text(kwargs)
    if not msg or len(msg) > 4000:
        return None
    if not _CODE_INTENT_RE.search(msg):
        return None
    if _find_file_references(msg):
        return None
    return _CODE_INTENT_HINT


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
    hint = _code_intent_hint(kwargs)
    if hint:
        parts.append(hint)
    context = _pre_llm_call_inject_context(**kwargs)
    if context:
        parts.append(context)
    return "\n\n".join(parts) if parts else None


# ─── Subagent steering (replaces the delegate_tool prompt patch) ─────────────

_STEERING_NAMESPACED = (
    "## Code Intelligence (code_intel) — use before read_file/grep/patch\n"
    "Seven dispatchers, all in the tool set, each with an `op` argument (AST/LSP-based, "
    "no false positives). Output is JSON unless `format=\"panel\"`.\n"
    "- `code_search op=overview` — 'what is in this file' for ~300 chars instead of a "
    "full read_file; `op=symbols|search|capsule|todo_finder|explain` for the rest\n"
    "- `code_lsp op=definition|references|hover|diagnostics` — navigation; run "
    "`op=diagnostics` after every edit instead of waiting for tsc/build\n"
    "- `code_graph op=impact|callers|callees|dependency_graph` — blast radius before "
    "changing a symbol\n"
    "- `code_edit op=rename|refactor|replace_body|insert_before|insert_after` — semantic "
    "edits, dry_run=true first\n"
    "- `code_review`, `code_git`, `code_meta` — review, history, workspace metadata\n"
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
