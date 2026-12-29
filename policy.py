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

import os
import re
import threading
import time
from typing import Any, Optional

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


def decide_read(path: Any, args: Optional[dict], *, has_ticket: bool) -> str:
    """Regel R1/R2: ``"overview"`` (Ersatz liefern) oder ``"passthrough"``.

    * kein Source (Doku, YAML, JSON, Logs, nicht unterstuetzte Sprache,
      Build-Artefakt) -> passthrough
    * ganzer Read (ohne ``offset``/``limit``) -> overview
    * Zeilenbereich -> nur mit Ticket passthrough, sonst overview
    """
    if not is_source_file(path):
        return "passthrough"
    if not isinstance(args, dict):
        args = {}
    has_range = bool(args.get("offset")) or bool(args.get("limit"))
    if has_range and has_ticket:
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
