"""LSP Bridge — Server process lifecycle and I/O."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import stat
import queue
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("agentiker_code_intel")

from ..._logging import setup_logger as _setup_lsp_bridge_logger
from ..._offsets import read_source, write_source
from ..._offsets import split_lines as _split_lines
from ..._write_guard import guard_write, reject_symlink_target
from .._uris import path_to_uri, uri_to_path

# Umgebungs-Allowlist fuer Language-Server-Prozesse (Hermes-Review #157345, Punkt 4).
# Ein LSP-Server ist ein Fremdprozess und bekommt nur, was eine Toolchain braucht --
# keine Provider-Keys und keine Credentials aus der Hermes-Umgebung.
_LSP_ENV_ALLOWLIST = frozenset({
    "PATH", "HOME", "PWD", "TMPDIR", "TMP", "TEMP",
    "LANG", "LANGUAGE", "TERM", "SHELL", "USER", "LOGNAME",
    # Toolchains (Go, Rust, Node, Python-venv, Java)
    "GOPATH", "GOROOT", "GOBIN", "CARGO_HOME", "RUSTUP_HOME",
    "NODE_PATH", "NPM_CONFIG_PREFIX", "VIRTUAL_ENV", "CONDA_PREFIX",
    "JAVA_HOME", "SDKMAN_DIR",
    # XDG-Pfade: pyright/tsserver/gopls legen Caches und Configs dort ab.
    # Ohne sie schreiben sie in nicht existierende Home-Verzeichnisse oder
    # finden ihre Konfiguration nicht (Runde-6-Befund 8e4d0cd0).
    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR",
    "NODE_OPTIONS", "NODE_EXTRA_CA_CERTS", "DENO_DIR",
    # TLS/Proxy: Language-Server laden Schemas und Pakete nach. Fehlen die
    # Zertifikats- und Proxy-Variablen, scheitert die Indexierung stumm.
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "no_proxy",
})
# Präfixe statt Einzelnamen: npm/pyright setzen dutzende Varianten
# (npm_config_registry, PYRIGHT_PYTHON_*), die sonst einzeln gepflegt werden
# müssten.
_LSP_ENV_PREFIXES = ("LC_", "npm_config_", "NPM_CONFIG_", "PYRIGHT_")

# Selbst wenn ein Präfix passt, fliegt alles raus, was nach Credential
# aussieht: ``npm_config_//registry/:_authToken`` matcht das Präfix und wäre
# sonst ein Leak. Der Filter greift vor der Allowlist.
_LSP_ENV_DENY_SUBSTRINGS = (
    "TOKEN", "PASSWORD", "PASSWD", "SECRET", "CREDENTIAL",
    "_AUTH", "APIKEY", "API_KEY", "PRIVATE_KEY",
)


def _env_allowed(key: str) -> bool:
    """Darf diese Umgebungsvariable an einen Language-Server?

    Deny gewinnt: ein passendes Präfix reicht nicht, wenn der Name nach einem
    Zugangsdatum aussieht (Runde-6-Befund: das neue ``npm_config_``-Präfix
    hätte ``npm_config_*_authToken`` durchgelassen).
    """
    upper = key.upper()
    if any(bad in upper for bad in _LSP_ENV_DENY_SUBSTRINGS):
        return False
    return key in _LSP_ENV_ALLOWLIST or key.startswith(_LSP_ENV_PREFIXES)

#!/usr/bin/env python3
"""
LSP Bridge — Native Language Server Protocol integration for Hermes code_intel.

Provides ``code_definition`` and ``code_references`` tools by spawning real
LSP servers (pyright, pylsp, etc.) and communicating via JSON-RPC over
stdin/stdout.  Includes automatic lifecycle management, timeout handling,
and a graceful fallback to AST-based search when the server is unavailable.

Architecture
------------
- ``LSPBridge``: manages a single LSP server process.  Thread-safe request/
  response matching via a background reader thread.
- ``LSPManager``: lazy singleton per language-server type.  Discovers the
  workspace root and keeps a warm server alive across calls.
"""



import logging

logging.raiseExceptions = False  # Suppress logging errors during shutdown (closed stderr)
import resource  # noqa: E402
import shutil  # noqa: E402
from collections import OrderedDict, deque  # noqa: E402
from dataclasses import dataclass, field  # noqa: E402
from selectors import EVENT_READ, DefaultSelector  # noqa: E402

logger = _setup_lsp_bridge_logger(__name__)
logger.propagate = True

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Maximum time (seconds) to wait for a single LSP response.
# Reduced from 30 → 15: LSP servers routinely respond in <1s. If they
# don't, it's usually a deadlock (e.g. tsserver parsing a giant file
# that isn't actually relevant to the query).
_LSP_REQUEST_TIMEOUT = 15
# Writer-Queue: begrenzt, damit ein nicht lesender Server den Aufrufer
# nicht ewig blockiert (Bughunt-Runde 5, F10).
_LSP_WRITE_QUEUE_MAX = 64
_LSP_WRITE_TIMEOUT = 10.0

# Maximum time (seconds) to wait for the server to start and respond to
# the ``initialize`` handshake.
# Reduced from 60 → 15: if a server can't init in 15s (warm or cold),
# it's likely blocked on something (stderr pipe, plugin init, etc.).
# A 60s timeout just makes Hermes stall for a full minute.
_LSP_INIT_TIMEOUT = 15

# How long to keep an idle server alive before shutting it down.
_LSP_IDLE_TIMEOUT = 300  # 5 minutes

# Delay constants for _wait_for_document_ready
_LSP_FIRST_REQUEST_DELAY = 0.5    # TS/JS first request delay
_LSP_SUBSEQUENT_DELAY = 0.05      # TS/JS subsequent request delay
_LSP_PYTHON_FIRST_DELAY = 0.05    # Python first request delay
_LSP_GENERIC_DELAY = 0.01         # Other languages / Python subsequent delay

# Supported language servers (checked in order of preference).
_LANGUAGE_SERVERS: Dict[str, List[Dict[str, Any]]] = {
    "python": [
        # pylsp — pure Python fallback, widely available (PIPE-safe)
        {"command": "pylsp", "args": [], "language_id": "python"},
        # pyright-langserver — excellent type resolution (via pyright npm/pip)
        # Requires PTY (doesn't work with subprocess.PIPE) — kept as secondary option
        {"command": "pyright-langserver", "args": ["--stdio"], "language_id": "python"},
    ],
    "typescript": [
        # typescript-language-server — the standard TS LSP (install via npm)
        {"command": "typescript-language-server", "args": ["--stdio"], "language_id": "typescript"},
    ],
    "tsx": [
        # typescript-language-server handles TSX via languageId: typescriptreact
        {"command": "typescript-language-server", "args": ["--stdio"], "language_id": "typescriptreact"},
    ],
    "javascript": [
        {"command": "typescript-language-server", "args": ["--stdio"], "language_id": "javascript"},
    ],
    "jsx": [
        {"command": "typescript-language-server", "args": ["--stdio"], "language_id": "javascriptreact"},
    ],
    "rust": [
        # rust-analyzer — official Rust LSP (via rustup component)
        {"command": "rust-analyzer", "args": [], "language_id": "rust"},
    ],
    "rattle": [
        # rattle-lsp — tree-sitter based LSP (own repo: IVRZ-da/rattle-lsp).
        # Install: scripts/install-local.sh -> launcher ~/.local/bin/rattle-lsp.
        {"command": "rattle-lsp", "args": ["--stdio"], "language_id": "rattle"},
    ],
    "antt": [
        # antt lsp — LSP des AnTT-Beweispruefers (Upstream: anthropics/rattle, antt/).
        # Echte Typ-/Goal-Diagnostics ueber stdio. Launcher ~/.local/bin/antt.
        {"command": "antt", "args": ["lsp"], "language_id": "antt"},
    ],
    "go": [
        # gopls — official Go LSP (go install golang.org/x/tools/gopls@latest)
        {"command": "gopls", "args": [], "language_id": "go"},
    ],
    "java": [
        # eclipse.jdt.ls — the standard Java LSP (via jdtls or java-language-server npm)
        {"command": "java-language-server", "args": [], "language_id": "java"},
    ],
    "c": [
        # clangd — LLVM-based C/C++ LSP (apt install clangd-18 or clangd)
        {"command": "clangd", "args": [], "language_id": "c"},
        # ccls — alternative C/C++ LSP
        {"command": "ccls", "args": [], "language_id": "c"},
    ],
    "cpp": [
        # clangd handles .cpp, .h, .hpp via language_id: cpp
        {"command": "clangd", "args": [], "language_id": "cpp"},
    ],
}

# ---------------------------------------------------------------------------
# AST File-Read Cache
# ---------------------------------------------------------------------------

_ast_file_cache: dict = {}  # abs_path -> (lines, timestamp, (mtime_ns, size))
_AST_CACHE_TTL = 30    # seconds (was 5 — increased for better hit rate)
_AST_CACHE_MAX = 100   # files (was 10 — increased for directory operations)




def _group_by_file(items: List[dict], file_key: str = "file") -> Dict[str, List[dict]]:
    """Group a list of items (each having a *file_key* field) by file.

    Eliminates the duplicated setdefault-pattern seen in
    ``code_callers_tool`` and ``code_references_tool``.
    """
    result: Dict[str, List[dict]] = {}
    for item in items:
        result.setdefault(item.get(file_key, ""), []).append(item)
    return result


def _stat_stamp(path: str):
    """(mtime_ns, size) oder ``None``, wenn die Datei nicht lesbar ist."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _cached_read_lines(path: str) -> list[str]:
    """Read file lines with a short cache keyed by path **and** stat stamp.

    R30-02: der Cache war mtime-blind — nach einer Datei-Aenderung lieferten
    definition/references/callers/diagnostics bis zu 30 s lang alte Zeilen mit
    ``status: ok``. Der Stamp (mtime_ns, size) kostet einen ``stat`` und macht
    die Antwort sofort frisch.
    """
    abs_path = os.path.abspath(path)
    # R33-C1a: read_text() auf einer FIFO blockiert unbegrenzt; der Aufrufer
    # (lsp/heuristics) faengt OSError und faellt auf die AST-Heuristik zurueck.
    try:
        info = os.stat(abs_path)
    except OSError as exc:
        raise OSError(f"cannot read {path}: {exc}") from exc
    if not stat.S_ISREG(info.st_mode):
        raise OSError(f"not a regular file: {path}")
    now = time.monotonic()
    stamp = _stat_stamp(abs_path)
    cached = _ast_file_cache.get(abs_path)
    if cached and stamp is not None and len(cached) > 2 and cached[2] == stamp and now - cached[1] < _AST_CACHE_TTL:
        return cached[0]
    lines = Path(path).read_text("utf-8", errors="replace").split("\n")
    if stamp is None:
        stamp = _stat_stamp(abs_path)
    _ast_file_cache[abs_path] = (lines, now, stamp)
    if len(_ast_file_cache) > _AST_CACHE_MAX:
        oldest = min(_ast_file_cache, key=lambda k: _ast_file_cache[k][1])
        del _ast_file_cache[oldest]
    return lines


# ── Re-exports aus lsp/discovery ────────────────────────────────


def _parse_workspace_edit(workspace_edit: dict) -> Dict[str, list]:
    """Parse LSP WorkspaceEdit into {file_path: [TextEdit]} dict.
    Handles both {changes: ...} and {documentChanges: [...]} formats."""
    edits_by_file: dict = {}
    for uri, text_edits in (workspace_edit.get("changes") or {}).items():
        edits_by_file.setdefault(uri_to_path(uri), []).extend(text_edits)
    for doc_change in workspace_edit.get("documentChanges") or []:
        if "textDocument" in doc_change:
            uri = doc_change["textDocument"].get("uri", "")
            edits_by_file.setdefault(uri_to_path(uri), []).extend(doc_change.get("edits", []))
    return edits_by_file


def _decode_like_file(data: bytes) -> str:
    """Dekodiert Dateibytes mit der erkannten Kodierung (R43-W4-P3-05)."""
    try:
        from ...tools.ast_edit_tools.base import detect_encoding

        return data.decode(detect_encoding(data), errors="replace")
    except Exception:
        return data.decode("utf-8", errors="replace")


def _build_rename_preview(edits_by_file: Dict[str, list], new_name: str = "") -> List[dict]:
    """Build a human-readable preview of rename edits.

    R31-11: pylsp liefert *einen* Volltext-TextEdit je Datei (``start 0:0``,
    ``newText`` = ganzer Inhalt). ``len(tedits)`` war deshalb immer 1 und die
    Zeile immer 1. Bei einem Volltext-Edit werden die geaenderten Zeilen per
    Zeilenvergleich gegen den Dateiinhalt bestimmt.
    """
    preview = []
    for fp, tedits in sorted(edits_by_file.items()):
        lines: set = set()
        count = 0
        for edit in tedits:
            rng = edit.get("range") or {}
            start = (rng.get("start") or {}).get("line", 0)
            end = (rng.get("end") or {}).get("line", start)
            text = edit.get("newText")
            full_text_edit = (
                isinstance(text, str)
                and len(tedits) == 1
                and start == 0
                and end >= 1
                and text.count("\n") >= end
            )
            if full_text_edit:
                try:
                    raw_old = Path(fp).read_bytes()
                except OSError:
                    raw_old = b""
                # R43-W4-P3-05: utf-8 mit errors='replace' machte aus jeder
                # latin-1-Zeile mit 0xF6/0xDF eine "Aenderung" — der Preview
                # nannte Scheinzeilen (z. B. [2,5,6,10] bei einer echten
                # Aenderung). Jetzt wird mit der erkannten Kodierung gelesen.
                old = _decode_like_file(raw_old) if raw_old else ""
                if old:
                    old_lines = old.splitlines()
                    new_lines = text.splitlines()
                    changed = [
                        i
                        for i, (before, after) in enumerate(
                            zip(old_lines, new_lines), start=1
                        )
                        if before != after
                    ]
                    changed += list(range(len(old_lines) + 1, len(new_lines) + 1))
                    lines.update(changed)
                    count += (
                        sum(line.count(new_name) for line in new_lines)
                        if new_name
                        else len(changed)
                    )
                    continue
            lines.add(start + 1)
            count += 1
        preview.append({
            "file": fp,
            "edit_count": count or len(tedits),
            # R43-W4-P3-05: edit_count zaehlt Vorkommen, lsp_edits die
            # TextEdits des Servers. ``total_edits`` summierte die Vorkommen und
            # passte damit nicht zu applied[].edits.
            "lsp_edits": len(tedits),
            "occurrences": count,
            "lines": sorted(lines),
        })
    return preview


def _utf16_col_to_index(line: str, utf16_col: int) -> int:
    """Wandelt eine LSP-Spalte (UTF-16-Code-Units) in einen Python-Index.

    LSP-Positionen zählen in UTF-16-Code-Units; ein Zeichen außerhalb der BMP
    (Emoji) belegt dort zwei. Python-Strings sind Code-Point-indiziert — ohne
    Umrechnung landet der Edit bei jedem Emoji um eins daneben, mit
    ``status: ok`` (Bughunt-Runde 5, F14).
    """
    if utf16_col <= 0:
        return 0
    units = 0
    for index, char in enumerate(line):
        width = 2 if ord(char) > 0xFFFF else 1
        if units + width > utf16_col:
            return index
        units += width
        if units == utf16_col:
            return index + 1
    return len(line)


def _line_starts(content: str) -> List[int]:
    """Offsets der Zeilenanfänge (LSP: ``\\n``, ``\\r\\n`` und ``\\r``; R54-01).

    ``str.splitlines`` trennt zusätzlich an ``\\x0b``, ``\\x0c``, ``\\u2028``
    und ``\\x85`` — damit verschieben sich alle Zeilennummern nach einem
    Formfeed (F14). Die fruehere Zeichenzaehlung kannte nur ``\\n``; in
    CR-only-Dateien zaehlte der Server eine einzige Zeile und wies Edits mit
    "file has 1 lines" ab.
    """
    from ..._offsets import line_starts

    return line_starts(content)


def _apply_edits_by_file(edits_by_file: Dict[str, list]) -> List[Dict[str, object]]:
    """Apply TextEdits per file, sorted in reverse order to avoid offset drift.

    Die Offsets werden einmal aus dem Originalinhalt berechnet: durch das
    Abarbeiten von hinten nach vorn bleiben sie gültig.
    """
    applied = []
    for fp, tedits in edits_by_file.items():
        # Symlink-Guard inkl. Elternkette (R8-07) — bisher lief hier nur die
        # Host-Denylist, ein `linkdir/mod.py` schrieb in eine fremde Datei.
        _denied = reject_symlink_target(fp) or guard_write(fp)
        if _denied:
            applied.append({"file": fp, "edits": len(tedits), "status": f"error: {_denied}"})
            continue
        try:
            # Kodierung und Zeilenenden bleiben erhalten (R9B-02/R9B-03).
            content, encoding = read_source(fp)
            starts = _line_starts(content)
            lines_arr = _split_lines(content)
            # line_starts haengt hinter einem Schluss-Umbruch die Leerzeile an;
            # split_lines liefert sie nicht — fuer den Indexzugriff angleichen.
            if len(lines_arr) < len(starts):
                lines_arr += [""] * (len(starts) - len(lines_arr))

            def _offset(ln: int, ch: int) -> int:
                if ln < 0:
                    raise ValueError(f"negative line {ln}")
                if ln >= len(starts):
                    # Frueher still `len(content)`: der Edit landete am
                    # Dateiende statt einen Fehler zu erzeugen (R9B-07).
                    raise ValueError(
                        f"edit line {ln} out of file (file has {len(starts)} lines)"
                    )
                column = _utf16_col_to_index(lines_arr[ln], ch)
                return starts[ln] + column

            edits_sorted = sorted(
                tedits,
                key=lambda e: (
                    e["range"]["start"]["line"],
                    e["range"]["start"]["character"],
                ),
                reverse=True,
            )
            new_content = content
            for e in edits_sorted:
                s = e["range"]["start"]
                en = e["range"]["end"]
                start_off = _offset(s["line"], s["character"])
                end_off = _offset(en["line"], en["character"])
                new_content = new_content[:start_off] + e["newText"] + new_content[end_off:]

            # Ein Volltext-Edit kann das U+FEFF-Zeichen mitschicken, das der
            # LSP-Server aus dem didOpen-Text kennt. Da write_source bei
            # "utf-8-sig" selbst ein BOM voranstellt, stünde es sonst doppelt
            # in der Datei (R10-5).
            if encoding == "utf-8-sig" and new_content.startswith("\ufeff"):
                new_content = new_content[1:]

            write_source(fp, new_content, encoding)
            applied.append({"file": fp, "edits": len(tedits), "status": "ok"})
        except Exception as exc:
            applied.append({"file": fp, "edits": len(tedits), "status": f"error: {exc}"})
            logger.exception("code_rename apply failed for %s", fp)
    return applied


def _resolve_command(cmd: str) -> Optional[str]:
    """Return the full path for *cmd* if it exists on ``$PATH``, else ``None``."""
    return shutil.which(cmd)


# ---------------------------------------------------------------------------
# LSP Bridge — manages a single server process
# ---------------------------------------------------------------------------


def _log_diagnostics(diagnostics: list, path: str) -> None:
    """Log LSP diagnostics: errors as warning, warnings as debug."""
    errors = [d for d in diagnostics if isinstance(d, dict) and d.get("severity") == 1]
    warnings = [d for d in diagnostics if isinstance(d, dict) and d.get("severity") == 2]
    for e in errors[:5]:
        logger.warning("LSP diagnostic: %s:%d: %s",
            path, e.get("range", {}).get("start", {}).get("line", 0) + 1,
            e.get("message", ""))
    for w in warnings[:3]:
        logger.debug("LSP diagnostic: %s:%d: %s",
            path, w.get("range", {}).get("start", {}).get("line", 0) + 1,
            w.get("message", ""))




def _stderr_log_path(language_id: Optional[str], root_uri: str) -> str:
    """Pfad der stderr-Logdatei eines Language-Servers.

    Enthaelt einen kurzen Hash des absoluten Roots: zwei Projekte mit gleichem
    Verzeichnisnamen teilten sich sonst eine Datei, und der stderr-Tail mischte
    fremde Fehler in die Diagnose (Bughunt-Runde 5, F21).
    """
    slug_source = os.path.normpath(str(root_uri))
    slug = "".join(
        c for c in os.path.basename(slug_source) if c.isalnum() or c in "-_"
    )[:40] or "root"
    digest = hashlib.sha1(slug_source.encode("utf-8", "replace")).hexdigest()[:8]
    return os.path.join(
        tempfile.gettempdir(),
        f"code_intel_lsp_{language_id or 'lsp'}_{slug}_{digest}.stderr.log",
    )


def open_stderr_log(path: str):
    """Oeffnet die stderr-Logdatei append + ``O_NOFOLLOW`` (Bughunt R7-22).

    Der Name ist aus Sprache und Projekt-Root deterministisch. Auf Hosts mit
    geteiltem ``TMPDIR`` konnte ein anderer lokaler Nutzer den Pfad vorab als
    Symlink auf eine Datei des Hermes-Nutzers legen — ``open(path, "ab")``
    haengte LSP-stderr (inkl. Projekt-Fehlermeldungen) dort an.
    Bei einem Symlink wirft ``os.open`` ``ELOOP``; der Aufrufer faellt auf
    ``None`` zurueck (kein Log statt falsches Ziel).
    """
    fd = os.open(
        path,
        os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    return os.fdopen(fd, "ab", buffering=0)


# ─── Resource-Limits für Language-Server-Kindprozesse ─────────────────
# CPU-Zeit ist kumulativ (nicht Wall-Clock). Soft < Hard, damit bei Erreichen
# zuerst SIGXCPU kommt (Server kann aufräumen und einen Fehler melden) statt
# SIGKILL. Bei soft == hard tötet der Kernel sofort — verifiziert:
# (1,1) -> rc -9 (SIGKILL), (1,5) -> rc -24 (SIGXCPU).
LSP_RLIMIT_CPU_SOFT = 120
LSP_RLIMIT_CPU_HARD = 300
# Adressraum: 4 GB verhinderte den JVM-Start (jdtls reserviert Heap +
# Metaspace + Code-Cache + Thread-Stacks; java -version scheiterte unter
# RLIMIT_AS=4GB) und widersprach maxTsServerMemory=8192.
LSP_RLIMIT_AS_BYTES = 12 * 1024**3


def _apply_child_limits() -> None:
    """Setzt die Limits im Kindprozess (nach fork, vor exec).

    Modul-Ebene statt Closure, damit es prüfbar ist: ein Test startet einen
    Subprozess mit dieser Funktion und liest ``resource.getrlimit`` zurück.

    Bewusst kein ``sys``-Import hier: die Funktion läuft zwischen fork und
    exec, wo Fremdcode riskant ist. Fehler landen auf fd 2, ohne Python-API.
    """
    try:
        resource.setrlimit(
            resource.RLIMIT_AS, (LSP_RLIMIT_AS_BYTES, LSP_RLIMIT_AS_BYTES)
        )
        # RLIMIT_RSS wird auf modernen Kernels nicht mehr unterstützt.
        resource.setrlimit(
            resource.RLIMIT_CPU, (LSP_RLIMIT_CPU_SOFT, LSP_RLIMIT_CPU_HARD)
        )
    except (ValueError, OSError):
        try:
            os.write(2, b"LSP child: resource limit failed, continuing\n")
        except OSError:
            pass


# ─── Fehlerklassen: Timeout, Tod und JSON-RPC-Fehler unterscheidbar ────
# Vorher gaben alle drei Pfade ``None`` zurück. Ein Serverfehler
# ("document not open", "method not found") sah damit aus wie "nichts
# gefunden" und löste still den AST-Fallback aus.
class LspRequestError(RuntimeError):
    """Basisklasse für fehlgeschlagene JSON-RPC-Requests."""


class LspTimeout(LspRequestError):
    """Der Server hat nicht innerhalb des Timeouts geantwortet."""


class LspServerDied(LspRequestError):
    """Der Prozess ist während des Requests gestorben (poll() != None)."""


class LspRpcError(LspRequestError):
    """Der Server hat mit einem JSON-RPC-``error`` geantwortet — er lebt."""

    def __init__(self, code: Any, message: str, method: str) -> None:
        self.code = code
        self.message = message
        self.method = method
        super().__init__(f"{method}: JSON-RPC error {code}: {message}")


@dataclass
class LSPBridge:

    """Manages one LSP server process over JSON-RPC stdin/stdout."""

    command: str
    args: List[str]
    root_uri: str
    language_id: str
    workspace_folders: List[str] = field(default_factory=list)
    _process: Optional[subprocess.Popen] = field(default=None, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _req_id: int = field(default=0, init=False, repr=False)
    _pending: Dict[int, threading.Event] = field(default_factory=dict, init=False, repr=False)
    _responses: Dict[int, Any] = field(default_factory=dict, init=False, repr=False)
    # JSON-RPC-Fehlerantworten, getrennt von den Ergebnissen: sonst ist
    # "Server sagt: document not open" nicht von "nichts gefunden" zu
    # unterscheiden (Runde-6-Befund fdec5d73).
    _errors: Dict[int, Any] = field(default_factory=dict, init=False, repr=False)
    _reader_thread: Optional[threading.Thread] = field(default=None, init=False, repr=False)
    # Eigener Schreib-Thread: der Write darf nie unter _lock passieren.
    _write_queue: Optional[queue.Queue] = field(default=None, init=False, repr=False)
    _writer_thread: Optional[threading.Thread] = field(default=None, init=False, repr=False)
    _alive: bool = field(default=False, init=False, repr=False)
    _last_activity: float = field(default=0.0, init=False, repr=False)
    _last_heartbeat: float = field(default=0.0, init=False, repr=False)
    _last_used: float = field(default=0.0, init=False, repr=False)
    # Generationszähler: jede neue Server-Instanz erhöht ihn. Der Reader
    # setzt _alive nur zurück, wenn seine Generation noch die aktuelle ist —
    # sonst killte das finally einer alten Generation den frisch gestarteten
    # Server (Runde-6-Befund 3e578d4e, reproduziert).
    _generation: int = field(default=0, init=False, repr=False)
    _initialized: bool = field(default=False, init=False, repr=False)
    # RLock statt Lock: shutdown() wird auch aus Fehlerpfaden von _start_and_init()
    # aufgerufen, die den Lock bereits halten (ueber ensure_initialized). Mit einem
    # nicht-reentranten Lock war das ein Selbst-Deadlock — der Tool-Call hing fuer
    # immer, sobald ein LSP-Server beim Start scheiterte.
    _init_lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)
    _diagnostics_cache: OrderedDict = field(default_factory=lambda: OrderedDict(), init=False, repr=False)
    _open_documents: set = field(default_factory=set, init=False, repr=False)  # Track open docs to avoid duplicate didOpen
    # Dokument-Sync: Version und Stempel pro URI. Ohne diese beiden sahen die
    # Language-Server nach einer Bearbeitung weiter den Dateistand des ersten
    # didOpen (falsche Zeilennummern, veraltete Diagnostics).
    _document_versions: Dict[str, int] = field(default_factory=dict, init=False, repr=False)
    _document_stamps: Dict[str, Any] = field(default_factory=dict, init=False, repr=False)
    _closing_uris: Dict[str, float] = field(default_factory=dict, init=False, repr=False)  # URI→timestamp — TTL-based guard vs open_document race
    _reconcile_close_uris: OrderedDict[str, float] = field(default_factory=OrderedDict, init=False, repr=False)
    # Circuit breaker — prevents repeated attempts after N failures
    _failure_count: int = field(default=0, init=False, repr=False)
    _circuit_open_until: float = field(default=0.0, init=False, repr=False)
    _CIRCUIT_THRESHOLD: int = field(default=3, init=False, repr=False)
    _CIRCUIT_BACKOFF_BASE: int = field(default=30, init=False, repr=False)

    # Journal der letzten Request-Fehlschlaege. Ein Timeout im
    # Nicht-strict-Pfad gibt ``None`` zurueck; ohne dieses Journal war das fuer
    # den Tool-Layer nicht von "nichts gefunden" zu unterscheiden (R8-10).
    # Ohne eigenes Lock: append/popleft sind unter dem GIL atomar, und ein
    # zusaetzliches Lock im Fehlerpfad waere ein Deadlock-Risiko.
    _failures: Any = field(default_factory=lambda: deque(maxlen=8), init=False, repr=False)
    _FAILURE_TTL: float = field(default=120.0, init=False, repr=False)

    # LSP-stderr geht in eine Datei statt nach DEVNULL. Grund: ein Startfehler
    # (kaputte Workspace-Config, fehlende Grammatik, nicht ladbare Lib) war
    # vorher voellig unsichtbar — es blieb nur "LSP server unavailable" ohne
    # Ursache, und der Text-Fallback lief still weiter. Datei statt PIPE, weil
    # ein ungeleerter PIPE den Server beim Schreiben blockiert (der Deadlock
    # aus test_lsp_bridge_deadlock.py).
    _stderr_path: Optional[str] = field(default=None, init=False, repr=False)
    _stderr_file: Any = field(default=None, init=False, repr=False)

    # TTL Response Cache — vermeidet wiederholte LSP-Requests
    _response_cache: Dict[str, tuple[float, Any]] = field(default_factory=dict, init=False, repr=False)
    _CACHE_TTL: float = field(default=5.0, init=False, repr=False)  # Seconds before cache entry expires

    # Heartbeat — periodic health checks
    _LSP_HEARTBEAT_INTERVAL: int = field(default=60, init=False, repr=False)   # seconds between keepalive checks
    # R17-12: Ein haengender Server wurde nie erkannt. Der Docstring von
    # ``_send_heartbeat`` versprach ``_LSP_HEARTBEAT_TIMEOUT``, aber die
    # Konstante wurde nirgends gelesen: der Heartbeat prueft nur ``poll()``,
    # also den Prozess, nicht die Antwort. Jetzt eskaliert der Request-Timeout
    # selbst — nach dieser Anzahl aufeinanderfolgender Timeouts gilt der Server
    # als tot, der Prozess wird beendet und der naechste Aufruf startet neu.
    _TIMEOUT_CIRCUIT_THRESHOLD: int = field(default=2, init=False, repr=False)
    _consecutive_timeouts: int = field(default=0, init=False, repr=False)

    # -- lifecycle -----------------------------------------------------------

    # ── TTL Cache Helpers ───────────────────────────────────────────────

    @staticmethod
    def _file_stamp(file_path: str) -> tuple:
        """``(mtime_ns, size)`` — Invalidierungs-Stempel einer Datei (R7-25)."""
        try:
            st = os.stat(file_path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return (0, 0)

    def _cache_key(self, method: str, file_path: str, line: int, character: int) -> str:
        """Generate a cache key for a method call.

        Der Datei-Stempel gehoert in den Key: der AST-Edit-Pfad notified den
        Language-Server nicht, also lieferte ``op=references`` nach einem
        Rename bis zu 5 s lang das Vorher-Ergebnis (R7-25).
        """
        mtime_ns, size = self._file_stamp(file_path)
        return f"{method}:{file_path}:{line}:{character}:{mtime_ns}:{size}"

    def _cache_get(self, method: str, file_path: str, line: int, character: int) -> Any:
        """Return cached result if fresh, None otherwise."""
        key = self._cache_key(method, file_path, line, character)
        entry = self._response_cache.get(key)
        if entry is None:
            return None
        timestamp, result = entry
        if time.monotonic() - timestamp > self._CACHE_TTL:
            # Expired
            self._response_cache.pop(key, None)
            return None
        return result

    def _cache_set(self, method: str, file_path: str, line: int, character: int, result: Any) -> None:
        """Store result in cache."""
        key = self._cache_key(method, file_path, line, character)
        self._response_cache[key] = (time.monotonic(), result)
        # Limit cache size to 100 entries (oldest evicted)
        if len(self._response_cache) > 100:
            try:
                oldest = min(self._response_cache.keys(), key=lambda k: self._response_cache[k][0])
                self._response_cache.pop(oldest, None)
            except Exception:
                pass

    def _cache_clear(self) -> None:
        """Clear all cached responses."""
        self._response_cache.clear()

    def _cache_invalidate_file(self, file_path: str) -> None:
        """Invalidate all cache entries for a given file."""
        to_remove = [k for k in self._response_cache if f":{file_path}:" in k]
        for k in to_remove:
            self._response_cache.pop(k, None)

    def _build_env(self) -> Dict[str, str]:
        """Build environment variables for the LSP server process.

        Allowlist statt ``{**os.environ}``: ein Language-Server ist ein
        Fremdprozess (pyright, gopls, rust-analyzer …) und hat keinen Grund,
        Provider-Keys oder andere Credentials aus der Umgebung zu sehen
        (Hermes-Review PR #157345, Punkt 4). Nur was ein Toolchain-Prozess
        wirklich braucht, wird durchgereicht.
        """
        env = {
            key: value
            for key, value in os.environ.items()
            if _env_allowed(key)
        }
        if self.language_id == "python":
            env["PYRIGHT_PYTHON_FORCE_VERSION"] = ""
            # Suppress plugin deprecation/indexing warnings that can fill stderr
            # and cause backpressure even with stderr=DEVNULL (some servers write
            # to stderr before the pipe is connected to /dev/null).
            env["PYTHONWARNINGS"] = "ignore"
        # TypeScript: ensure TSServer can resolve types from workspace
        if self.language_id in ("typescript", "typescriptreact", "javascript", "javascriptreact"):
            env["TSS_LOG"] = "-"  # Log to stderr (captured, not lost)
        return env

    def _get_initialization_options(self) -> Dict[str, Any]:
        """Return language-specific initialization options."""
        if self.language_id in ("typescript", "typescriptreact", "javascript", "javascriptreact"):
            return {
                "preferences": {
                    "includeCompletionsForModuleExports": True,
                    "includeCompletionsWithInsertText": True,
                },
                "completionDisableFilterText": True,
                "maxTsServerMemory": 8192,
            }
        if self.language_id == "python":
            # Pyright-specific: enable type resolution for workspace libraries
            return {
                "python": {
                    "analysis": {
                        "autoSearchPaths": True,
                        "useLibraryCodeForTypes": True,
                        "diagnosticMode": "openFilesOnly",
                    }
                }
            }
        return {}

    def _record_lsp_failure(self) -> None:
        """Record a failure and open circuit breaker if threshold exceeded.

        Uses exponential backoff: 30s, 60s, 120s, 240s, ... capped at 600s.
        """
        self._failure_count += 1
        if self._failure_count >= self._CIRCUIT_THRESHOLD:
            backoff = self._CIRCUIT_BACKOFF_BASE * (2 ** (self._failure_count - self._CIRCUIT_THRESHOLD))
            self._circuit_open_until = time.monotonic() + min(backoff, 600)
            logger.warning(
                "LSP circuit breaker opened for %s (%d failures, backoff %.0fs)",
                self.command, self._failure_count, min(backoff, 600),
            )

    def _mark_unresponsive(self, method: str) -> None:
        """Haengenden Server als tot behandeln (R17-12).

        Der Prozess lebt, antwortet aber nicht mehr: ``poll()`` bleibt ``None``,
        der Heartbeat sieht nichts, und jeder Request verbrennt den vollen
        Timeout. Nach ``_TIMEOUT_CIRCUIT_THRESHOLD`` aufeinanderfolgenden
        Timeouts wird der Prozess beendet, der Circuit Breaker geoeffnet und der
        naechste Aufruf startet einen frischen Server (oder faellt auf die
        Text-Heuristik zurueck).
        """
        logger.error(
            "LSP server %s antwortet nicht (%d Timeouts in Folge, zuletzt %s) — "
            "wird beendet und beim naechsten Aufruf neu gestartet",
            self.command, self._consecutive_timeouts, method,
        )
        self._alive = False
        self._initialized = False
        self._consecutive_timeouts = 0
        self._record_lsp_failure()
        with self._lock:
            self._pending.clear()
            self._responses.clear()
            self._errors.clear()
        self._reap_process()

    def _lsp_circuit_open(self) -> bool:
        """Check if circuit breaker is open (too many recent failures)."""
        if time.monotonic() < self._circuit_open_until:
            return True
        if self._circuit_open_until > 0:
            self._failure_count = 0
            self._circuit_open_until = 0.0
        return False

    def _send_heartbeat(self) -> bool:
        """Pruefen, ob der LSP-Server noch laeuft (R12-05).

        Frueher wurde ``textDocument/documentLink`` mit leerer URI als Ping
        gesendet. pylsp bietet die Methode nicht an und antwortet -32601; R11-09
        hat nur das Plugin-Log auf ``debug`` gestellt, der Server schrieb aber
        bei jedem Heartbeat einen Traceback ins LSP-stderr. Ein standardisierter
        Ping existiert in LSP nicht. Der Prozessstatus ist die einzige Aussage,
        die kein Fehlerprotokoll erzeugt.
        Ein haengender Prozess (lebt, antwortet nicht) wird nicht hier erkannt,
        sondern ueber den Request-Timeout: nach
        ``_TIMEOUT_CIRCUIT_THRESHOLD`` aufeinanderfolgenden Timeouts laeuft
        ``_mark_unresponsive()`` und der Server wird neu gestartet (R17-12).
        """
        if not self._alive:
            return False
        proc = getattr(self, "_process", None)
        if proc is not None and proc.poll() is not None:
            self._alive = False
            self._initialized = False
            logger.warning(
                "LSP server %s is gone (rc=%s) — marking as dead",
                self.command, proc.returncode,
            )
            return False
        self._last_activity = time.monotonic()
        return True

    def ensure_initialized(self) -> bool:
        """Start the server (if needed) and complete the LSP handshake."""
        if self._lsp_circuit_open():
            logger.warning(
                "LSP circuit breaker open for %s, skipping init "
                "(failures=%d, %.0fs left) — using text fallback",
                self.command, self._failure_count,
                max(0.0, self._circuit_open_until - time.monotonic()),
            )
            return False
        with self._init_lock:
            if self._alive and self._initialized:
                # Periodic heartbeat check
                if time.monotonic() - self._last_heartbeat > self._LSP_HEARTBEAT_INTERVAL:
                    self._last_heartbeat = time.monotonic()
                    if not self._send_heartbeat():
                        self._alive = False
                        self._initialized = False
                        return False
                self._last_activity = time.monotonic()
                return True
            if self._alive:
                self.shutdown()
            success = self._start_and_init()
            if not success:
                self._record_lsp_failure()
            return success

    def _stderr_tail(self, max_lines: int = 8) -> str:
        """Letzte Zeilen der Server-stderr-Ausgabe fuer Fehlermeldungen.

        Ohne das blieb bei einem Startfehler nur "LSP server unavailable"
        uebrig — die eigentliche Ursache (Config, Grammatik, fehlende Lib)
        stand ausschliesslich auf dem verworfenen stderr.
        """
        path = self._stderr_path
        if not path:
            return ""
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                lines = handle.read().strip().splitlines()
        except OSError:
            return ""
        return " | ".join(lines[-max_lines:])

    def _start_and_init(self) -> bool:
        try:
            cmd_path = _resolve_command(self.command)
            if cmd_path is None:
                logger.warning("LSP server not found on PATH: %s", self.command)
                return False

            logger.info("Starting LSP server: %s %s", cmd_path, " ".join(self.args))
            logger.debug("  rootUri: %s", self.root_uri)
            logger.debug("  language_id: %s", self.language_id)
            if self.workspace_folders:
                logger.debug("  workspace_folders (%d): %s",
                    len(self.workspace_folders),
                    self.workspace_folders[:5])
                if len(self.workspace_folders) > 5:
                    logger.debug("    ... and %d more", len(self.workspace_folders) - 5)

            # stderr in eine Datei statt DEVNULL — sonst ist der Grund eines
            # Startfehlers nicht ermittelbar. Append, mit Groessen-Deckel,
            # damit die Datei ueber die Prozesslaufzeit nicht unbegrenzt waechst.
            self._stderr_path = _stderr_log_path(self.language_id, self.root_uri)
            try:
                if os.path.exists(self._stderr_path) and os.path.getsize(self._stderr_path) > 65536:
                    os.remove(self._stderr_path)
                self._stderr_file = open_stderr_log(self._stderr_path)
            except OSError:
                self._stderr_file = None

            self._process = subprocess.Popen(
                [cmd_path] + self.args,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self._stderr_file or subprocess.DEVNULL,
                cwd=self.root_uri,
                env=self._build_env(),
                preexec_fn=_apply_child_limits,
            )
            self._alive = True
            self._last_activity = time.monotonic()
            self._last_used = time.monotonic()
            # Neue Generation: ein noch laufender Reader der Vorgängerinstanz
            # darf diesen Prozess nicht mehr für tot erklären.
            self._generation += 1
            generation = self._generation

            # Poll briefly (0.5s) to detect immediate crashes (bad binary, permission issues)
            for _ in range(10):  # 10 × 0.05s = 0.5s total
                if self._process.poll() is not None:
                    logger.error(
                        "LSP server exited during startup (rc=%s, stderr: %s) — %s",
                        self._process.returncode, self._stderr_tail() or "<leer>",
                        self._stderr_path,
                    )
                    self.shutdown()
                    return False
                time.sleep(0.1)

            # Start background reader
            self._reader_thread = threading.Thread(
                target=self._read_loop, args=(generation,), daemon=True, name="lsp-reader"
            )
            self._reader_thread.start()

            # Initialize handshake
            root_uri = path_to_uri(self.root_uri)
            init_params: Dict[str, Any] = {
                "processId": os.getpid(),
                "rootUri": root_uri,
                "rootPath": self.root_uri,
                "workspaceFolders": [
                    {"uri": path_to_uri(f), "name": Path(f).name}
                    for f in self.workspace_folders
                ] if self.workspace_folders else None,
                "capabilities": {
                    "textDocument": {
                        "definition": {"dynamicRegistration": False},
                        "references": {"dynamicRegistration": False},
                        "hover": {"dynamicRegistration": False, "contentFormat": ["plaintext", "markdown"]},
                        "typeDefinition": {"dynamicRegistration": False},
                        "rename": {"dynamicRegistration": False, "prepareSupport": True},
                        "callHierarchy": {"dynamicRegistration": False},
                        "typeHierarchy": {"dynamicRegistration": False},
                    },
                    "workspace": {
                        "symbol": {"dynamicRegistration": False},
                        "workspaceEdit": {"documentChanges": True},
                    },
                },
            }
            # Add language-specific initialization options (e.g. TS preferences)
            ts_opts = self._get_initialization_options()
            if ts_opts:
                init_params["initializationOptions"] = ts_opts

            init_result = self._send_request(
                "initialize",
                init_params,
                timeout=_LSP_INIT_TIMEOUT,
            )
            if init_result is None:
                logger.error(
                    "LSP initialize timed out (server: %s, stderr: %s) — %s",
                    self.command, self._stderr_tail() or "<leer>", self._stderr_path,
                )
                self.shutdown()
                return False

            # Send initialized notification
            self._send_notification("initialized", {})
            self._initialized = True
            server_info = init_result.get("serverInfo", {})
            logger.info("LSP server initialized: %s (%s %s) in %.1fs",
                self.command,
                server_info.get("name", "?"),
                server_info.get("version", "?"),
                time.monotonic() - self._last_activity)
            return True

        except Exception as exc:
            logger.error(
                "Failed to start LSP server %s: %s (stderr: %s) — %s",
                self.command, exc, self._stderr_tail() or "<leer>", self._stderr_path,
            )
            self.shutdown()
            return False

    def shutdown(self) -> None:
        """Gracefully shut down the server.

        Reentrant-safe: ``_init_lock`` ist ein RLock, weil die Fehlerpfade in
        ``_start_and_init()`` (Binary fehlt, sofortiger Exit, Init-Timeout) unter
        gehaltenem Lock hierherein laufen. Mit einem einfachen Lock war das ein
        Selbst-Deadlock — der Tool-Call blockierte fuero immer.
        """
        with self._init_lock:
            # Kein früher Return mehr: ein Prozess kann leben, während _alive
            # bereits False ist (Heartbeat schlug fehl, Reader gestorben, alter
            # Reader setzte den Zustand zurück). Mit dem alten Guard blieb er
            # als Waise zurück und hielt Ports/Speicher (Runde-6-Befund).
            if self._alive:
                try:
                    if self._initialized and self._process and self._process.stdin:
                        # _alive bleibt bis nach dem Handshake True: sonst beendet
                        # der Reader seine Schleife sofort und die shutdown-Response
                        # kommt nie an -> 5 s Timeout bei jedem Stopp.
                        self._send_request("shutdown", None, timeout=5)
                        self._send_notification("exit", None)
                except Exception as e:
                    logger.debug("LSP shutdown/exit notification failed: %s", e)
            self._alive = False
            if self._process:
                try:
                    self._process.terminate()
                    self._process.wait(timeout=5)
                except Exception:
                    try:
                        self._process.kill()
                    except Exception as e:
                        logger.debug("LSP process.kill failed: %s", e)
            self._initialized = False
            # Lock shared state to prevent race with reader thread AND
            # _write_message — same lock guards both state + process
            with self._lock:
                self._pending.clear()
                self._responses.clear()
                self._open_documents.clear()
                self._document_versions.clear()
                self._document_stamps.clear()
                self._process = None
            if self._stderr_file is not None:
                try:
                    self._stderr_file.close()
                except OSError:
                    pass
                self._stderr_file = None
            self._diagnostics_cache.clear()
            # R17-20: Der Writer-Thread wartete auf ``q.get()`` und bekam nie
            # ein Sentinel — pro shutdown/init-Zyklus blieb ein Thread zurueck
            # (der Loop kennt ``None`` seit Runde 5, nur shutdown schickte es
            # nie). Jetzt: Sentinel, kurzer Join, Zustand zuruecksetzen.
            writer, q = self._writer_thread, self._write_queue
            self._writer_thread = None
            self._write_queue = None
            if q is not None:
                try:
                    q.put_nowait(None)
                except (queue.Full, ValueError) as e:
                    logger.debug("LSP writer sentinel not delivered: %s", e)
            if writer is not None and writer.is_alive():
                writer.join(timeout=1.0)
            try:
                logger.info("LSP server stopped: %s", self.command)
            except ValueError as e:
                logger.debug("LSP shutdown logging failed: %s", e)  # stderr already closed during Python shutdown

    @property
    def is_alive(self) -> bool:
        if not self._alive or self._process is None:
            return False
        if self._process.poll() is not None:
            # Der Prozess ist tot, `_alive` stand aber noch auf True. Vorher
            # wurde nur das Flag zurueckgesetzt: der Prozess blieb als Zombie
            # mit offenen Pipes stehen, und der naechste Aufruf startete einen
            # zweiten Server daneben (R8-09/R8-10).
            self._alive = False
            self._initialized = False
            with self._lock:
                dead, self._process = self._process, None
            try:
                dead.wait(timeout=1)  # reapt den Zombie, ohne zu blockieren
            except Exception as exc:  # noqa: BLE001
                logger.debug("LSP reap of exited process failed: %s", exc)
            return False
        # Check idle timeout
        if time.monotonic() - self._last_activity > _LSP_IDLE_TIMEOUT:
            logger.info("LSP server idle timeout, shutting down: %s", self.command)
            self.shutdown()
            return False
        return True

    # -- JSON-RPC -----------------------------------------------------------

    def _note_failure(self, kind: str, message: str, method: Optional[str] = None) -> None:
        """Letzten Request-Fehlschlag merken (Timeout, Prozess-Tod, RPC-Fehler).

        R46-B-05: ``method`` wird mitgeschrieben — ohne sie war nicht
        unterscheidbar, ob der eigene Aufruf scheiterte oder ein fremder
        Heartbeat (``textDocument/documentLink`` liefert bei pylsp -32601).
        """
        try:
            self._failures.append(
                {
                    "kind": kind,
                    "message": message,
                    "method": method,
                    "at": time.monotonic(),
                }
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("LSP failure journal write failed: %s", exc)

    def last_failure(self, max_age: float = 0.0, method: Optional[str] = None,
                     include_unsupported: bool = False) -> Optional[dict]:
        """Juengster Fehlschlag als ``{kind, message, method, age}`` — sonst ``None``.

        ``max_age`` in Sekunden: aeltere Eintraege zaehlen nicht, damit ein
        Timeout von vor zehn Minuten nicht das naechste, erfolgreiche
        Leer-Ergebnis als Fehler ausgibt.

        R46-B-05: ``method`` filtert auf genau diese Methode. Ohne Angabe
        zaehlen ``unsupported_method``-Eintraege nicht mit — sie stammen meist
        vom Heartbeat, und ein fremder -32601 wurde bisher als Timeout des
        eigenen Aufrufs gemeldet ("retry, the request timed out"), obwohl der
        Server geantwortet hatte. Wer den -32601 selbst sehen will
        (``document_links``), setzt ``include_unsupported=True``.
        """
        try:
            entries = list(self._failures)
        except Exception:  # noqa: BLE001
            return None
        if method:
            entries = [e for e in entries if e.get("method") == method]
        elif not include_unsupported:
            entries = [e for e in entries if e.get("kind") != "unsupported_method"]
        if not entries:
            return None
        newest = entries[-1]
        age = time.monotonic() - float(newest.get("at", 0.0))
        limit = max_age if max_age > 0 else self._FAILURE_TTL
        if age > limit:
            return None
        return {
            "kind": newest.get("kind", "unknown"),
            "message": newest.get("message", ""),
            "method": newest.get("method"),
            "age_seconds": round(age, 1),
        }

    def _send_request(self, method: str, params: Any, timeout: float = _LSP_REQUEST_TIMEOUT,
                      strict: bool = False) -> Any:
        """Send a JSON-RPC request and wait for the response.

        ``strict=False`` (Default) behält das alte Verhalten: jeder Fehler
        ergibt ``None``. ``strict=True`` wirft die passende Unterklasse von
        :class:`LspRequestError`, damit der Aufrufer Timeout, Prozess-Tod und
        Serverfehler unterscheiden kann (Runde-6-Befund fdec5d73).
        """
        with self._lock:
            self._req_id += 1
            req_id = self._req_id
            event = threading.Event()
            self._pending[req_id] = event
        logger.debug("LSP >> %s (id=%d)", method, req_id)
        try:
            self._write_message({
                "jsonrpc": "2.0",
                "id": req_id,
                "method": method,
                "params": params,
            })
            if event.wait(timeout=timeout):
                with self._lock:
                    resp = self._responses.pop(req_id, None)
                    err = self._errors.pop(req_id, None)
                    self._pending.pop(req_id, None)
                if err is not None:
                    # Der Server hat geantwortet — er lebt, nur diese Anfrage
                    # war ihm nicht recht. -32601 (MethodNotFound) ist erwartbar:
                    # der Heartbeat fragt textDocument/documentLink, das pylsp
                    # nicht implementiert. Als debug statt WARNING, sonst steht
                    # pro Heartbeat eine Warnung im Log (Runde 11, R11-09).
                    err_code = err.get("code")
                    log = logger.debug if err_code == -32601 else logger.warning
                    log(
                        "LSP << %s (id=%d) JSON-RPC error %s: %s",
                        method, req_id, err_code, err.get("message"),
                    )
                    # R41-F10: eine Fehlerantwort beweist, dass der Server lebt.
                    # Vorher blieb der Timeout-Zaehler stehen, und -32601-Antworten
                    # (MethodNotFound) markierten den Server faelschlich als tot.
                    self._consecutive_timeouts = 0
                    # R42-P2-03: eine Fehlerantwort landete nirgends — der
                    # Aufrufer sah None und behauptete "LSP server unavailable",
                    # obwohl der Server geantwortet hatte (nur die Methode
                    # fehlte). Jetzt im Fehlerspeicher, damit last_failure()
                    # die Wahrheit erzaehlt.
                    if err_code == -32601:
                        self._note_failure(
                            "unsupported_method",
                            f"{method}: JSON-RPC -32601 (method not found)",
                            method=method,
                        )
                    else:
                        self._note_failure(
                            "rpc_error",
                            f"{method}: JSON-RPC {err_code} {err.get('message', '')}".strip(),
                            method=method,
                        )
                    if strict:
                        raise LspRpcError(
                            err.get("code"), str(err.get("message", "")), method
                        )
                    return None
                # Log response summary — truncate large payloads
                resp_str = json.dumps(resp) if resp else "None"
                if len(resp_str) > 300:
                    resp_str = resp_str[:300] + "..."
                try:
                    logger.debug("LSP << %s (id=%d) %s", method, req_id, resp_str)
                except ValueError as e:
                    logger.debug("LSP response logging failed: %s", e)  # stderr already closed during Python shutdown
                # R17-12: eine Antwort beweist, dass der Server lebt.
                self._consecutive_timeouts = 0
                return resp
            else:
                with self._lock:
                    self._pending.pop(req_id, None)
                    self._responses.pop(req_id, None)
                    self._errors.pop(req_id, None)
                proc = self._process
                died = proc is not None and proc.poll() is not None
                logger.warning(
                    "LSP request %s: %s (id=%d, timeout=%.1fs)",
                    "process died during" if died else "timed out:",
                    method, req_id, timeout,
                )
                # R17-12: Ein Prozess, der lebt aber nicht antwortet, blieb
                # unbegrenzt "alive" — jeder Aufruf verbrannte den vollen
                # Timeout, der Circuit Breaker erfuhr davon nichts.
                if died:
                    self._consecutive_timeouts = 0
                else:
                    self._consecutive_timeouts += 1
                    if self._consecutive_timeouts >= self._TIMEOUT_CIRCUIT_THRESHOLD:
                        self._mark_unresponsive(method)
                if strict:
                    if died and proc is not None:
                        raise LspServerDied(
                            f"{method}: LSP process exited (rc={proc.returncode}) "
                            f"stderr: {self._stderr_tail(4) or '<leer>'}"
                        )
                    raise LspTimeout(f"{method}: no response within {timeout:.1f}s")
                # Nicht-strict: der Aufrufer bekommt None. Ohne Notiz sieht das
                # aus wie "nichts gefunden" — der Tool-Layer liest die Notiz
                # aus und meldet den Timeout als Fehler (R8-10).
                if died and proc is not None:
                    self._note_failure(
                        "died",
                        f"{method}: LSP process exited (rc={proc.returncode})",
                        method=method,
                    )
                else:
                    self._note_failure(
                        "timeout", f"{method}: no response within {timeout:.1f}s",
                        method=method,
                    )
                return None
        except LspRequestError:
            raise
        except Exception as exc:
            logger.error("LSP request failed: %s (id=%d): %s", method, req_id, exc)
            if strict:
                raise LspRequestError(f"{method}: {exc}") from exc
            return None
        finally:
            with self._lock:
                self._pending.pop(req_id, None)
            self._last_activity = time.monotonic()
            # _last_used speist cleanup_stale_bridges; ohne diesen Write blieb
            # der Wert 0.0 und keine Bridge galt je als veraltet.
            self._last_used = time.monotonic()

    def _send_notification(self, method: str, params: Any) -> None:
        """Send a JSON-RPC notification (no response expected)."""
        self._write_message({
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
        })

    def _write_message(self, msg: dict) -> None:
        """Serialisiert die Nachricht und übergibt sie an den Writer-Thread.

        Der eigentliche ``stdin``-Write passiert in einem eigenen Thread. Vorher
        hielt der Aufrufer ``_lock`` über den blockierenden Write: lief die Pipe
        voll (großes ``didOpen``, hängender Server), warteten ``shutdown()`` und
        jeder Timeout auf dasselbe Lock — die Bridge hing dauerhaft
        (Bughunt-Runde 5, F10). Ist die Queue voll, bricht der Aufruf nach
        ``_LSP_WRITE_TIMEOUT`` mit einem Fehler ab statt zu blockieren.
        """
        proc = self._process
        if proc is None or proc.stdin is None:
            raise RuntimeError("LSP process not running")
        body = json.dumps(msg).encode("utf-8")
        frame = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body
        self._ensure_writer()
        q = self._write_queue
        if q is None:  # pragma: no cover — _ensure_writer setzt sie immer
            raise RuntimeError("LSP writer queue not available")
        try:
            q.put(frame, timeout=_LSP_WRITE_TIMEOUT)
        except queue.Full as exc:
            raise RuntimeError(
                "LSP write queue full — server liest keine Eingaben"
            ) from exc
        # Deckt Request und Notification ab: beide gehen durch hier.
        self._last_used = time.monotonic()

    def _ensure_writer(self) -> None:
        """Startet den Writer-Thread, falls er noch nicht läuft."""
        with self._lock:
            if self._writer_thread is not None and self._writer_thread.is_alive():
                return
            self._write_queue = queue.Queue(maxsize=_LSP_WRITE_QUEUE_MAX)
            thread = threading.Thread(
                target=self._writer_loop,
                args=(self._write_queue,),
                daemon=True,
                name="lsp-writer",
            )
            self._writer_thread = thread
        thread.start()

    def _writer_loop(self, q: "queue.Queue") -> None:
        """Schreibt Frames in stdin; ein Fehler beendet nur diesen Frame."""
        while True:
            frame = q.get()
            if frame is None:  # Sentinel von shutdown()
                return
            proc = self._process
            try:
                if proc is None or proc.stdin is None:
                    continue
                proc.stdin.write(frame)
                proc.stdin.flush()
            except Exception as exc:  # noqa: BLE001 — Pipe tot, Server weg
                logger.debug("LSP write failed: %s", exc)

    def _reap_process(self, proc: Optional[subprocess.Popen] = None) -> None:
        """Beendet einen Prozess, wenn ihn kein Reader mehr bedient.

        Ohne das überlebte der Language-Server jeden Reader-Abbruch: der nächste
        Start überschrieb ``self._process`` und der alte Prozess lief als Waise
        weiter (Bughunt-Runde 5, F11).

        ``proc`` ist der Prozess, den der aufrufende Reader bedient hat. Ohne
        diese Bindung räumte das ``finally`` einer alten Reader-Generation den
        inzwischen frisch gestarteten Server ab (Runde-6-Befund 3e578d4e).
        """
        with self._lock:
            if proc is None:
                proc = self._process
                self._process = None
            elif self._process is proc:
                self._process = None
        if proc is None or proc.poll() is not None:
            # Auch ein bereits beendeter Prozess muss gereapt werden, sonst
            # bleibt er als Zombie stehen (R8-09).
            if proc is not None:
                try:
                    proc.wait(timeout=1)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("LSP reap wait failed: %s", exc)
            return
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception as exc:  # noqa: BLE001
                logger.debug("LSP reap kill failed: %s", exc)

    def _read_loop(self, generation: Optional[int] = None) -> None:
        """Background thread: read LSP messages and dispatch to waiters.

        ``generation`` bindet den Reader an die Server-Instanz, die er bedient.
        Ohne Angabe gilt die aktuelle — so bleiben direkte Aufrufe (Tests,
        manuelle Reparatur) gültig.
        """
        if generation is None:
            generation = self._generation

        proc = None
        try:
            buf = b""
            proc = self._process
            if proc is None or proc.stdout is None:
                return  # Cannot read without stdout pipe
            fd = proc.stdout.fileno()
            while self._alive and proc and proc.poll() is None:
                try:
                    # Use os.read() to read available bytes without blocking
                    # (unlike .read(4096) which blocks until 4096 bytes or EOF)
                    sel = DefaultSelector()
                    sel.register(proc.stdout, EVENT_READ)
                    ready = sel.select(timeout=1.0)
                    sel.close()
                    if not ready:
                        continue  # No data yet, check if still alive
                    chunk = os.read(fd, 65536)
                    if not chunk:
                        break
                    buf += chunk
                except Exception as exc:
                    logger.debug("read_loop: parse err: %s", exc)
                    break

                # Parse complete messages from buffer
                while True:
                    # Look for header separator
                    sep_idx = buf.find(b"\r\n\r\n")
                    if sep_idx == -1:
                        break

                    header = buf[:sep_idx].decode("ascii", errors="replace")
                    # Extract Content-Length
                    content_length = 0
                    for line in header.split("\r\n"):
                        if line.lower().startswith("content-length:"):
                            content_length = int(line.split(":", 1)[1].strip())
                            break

                    body_start = sep_idx + 4
                    body_end = body_start + content_length
                    if len(buf) < body_end:
                        break  # Incomplete message, wait for more data

                    body = buf[body_start:body_end].decode("utf-8", errors="replace")
                    buf = buf[body_end:]

                    try:
                        msg = json.loads(body)
                    except json.JSONDecodeError as e:
                        logger.debug("LSP read_loop: invalid JSON: %s", e)
                        continue

                    self._dispatch(msg)
        except Exception as exc:
            logger.debug("read_loop: outer err: %s", exc)
        finally:
            # Nur die eigene Generation darf den Zustand zurücksetzen: sonst
            # markiert ein sterbender alter Reader den frisch gestarteten
            # Server als tot und hängt dessen Waiter ab (Befund 3e578d4e).
            if generation == self._generation:
                self._alive = False
                # Wake up any pending waiters — nur die der eigenen Generation.
                for event in list(self._pending.values()):
                    event.set()
            # Den Prozess, den DIESER Reader bedient hat, immer aufräumen —
            # aber keinen fremden (der neue Server gehört einer anderen
            # Generation).
            self._reap_process(proc)

        #: Antworten auf Anfragen des Servers. Ein unbeantworteter Request lässt den
    #: Server warten (pyright/gopls senden ``workspace/configuration`` direkt
    #: nach ``initialize``); vorher wurde er stillschweigend ignoriert.
    _SERVER_REQUEST_RESULTS = {
        "workspace/configuration": lambda params: [None] * len(params.get("items") or []),
        "workspace/workspaceFolders": lambda params: [],
        "workspace/applyEdit": lambda params: {"applied": False},
        "client/registerCapability": lambda params: None,
        "client/unregisterCapability": lambda params: None,
        "window/workDoneProgress/create": lambda params: None,
        "window/showMessageRequest": lambda params: None,
    }

    def _dispatch(self, msg: dict) -> None:
        """Verteilt eine eingehende JSON-RPC-Nachricht.

        Drei Fälle, strikt getrennt:

        1. **Response** auf einen eigenen Request (``id``, keine ``method``) →
           Waiter wecken.
        2. **Request** des Servers (``id`` *und* ``method``) → beantworten.
        3. **Notification** (``method``, keine ``id``) → verarbeiten.

        Vorher entschied nur ``"id" in msg``: eine Server-Anfrage mit
        kollidierender id wurde als Antwort konsumiert (Waiter bekam
        ``result=None``) und blieb unbeantwortet (Bughunt-Runde 5, F8+F9).
        """
        msg_id = msg.get("id")
        method = msg.get("method")

        if method is None:
            if msg_id is None:
                logger.debug("LSP: response without id ignored")
                return
            with self._lock:
                if "error" in msg:
                    self._errors[msg_id] = msg.get("error")
                    self._responses.pop(msg_id, None)
                else:
                    self._responses[msg_id] = msg.get("result")
                    self._errors.pop(msg_id, None)
                event = self._pending.get(msg_id)
            if event is not None:
                event.set()
            else:
                logger.debug("LSP: response for unknown id %r ignored", msg_id)
            return

        if msg_id is not None:
            self._answer_server_request(msg_id, method, msg.get("params"))
            return

        if method == "window/logMessage":
            self._handle_log_message(msg)
        elif method == "textDocument/publishDiagnostics":
            self._handle_publish_diagnostics(msg)
        elif method in ("$/progress", "textDocument/didOpen", "textDocument/didChange",
                        "textDocument/didClose", "textDocument/didSave"):
            pass
        else:
            logger.debug("LSP notification: %s", method)

    def _answer_server_request(self, msg_id: Any, method: str, params: Any) -> None:
        """Beantwortet einen Request des Language-Servers."""
        handler = self._SERVER_REQUEST_RESULTS.get(method)
        if handler is None:
            logger.debug("LSP: unknown server request %s (id=%r) answered with null", method, msg_id)
            result: Any = None
        else:
            try:
                result = handler(params if isinstance(params, dict) else {})
            except Exception as exc:  # noqa: BLE001 — Handler darf nie den Reader killen
                logger.debug("LSP: handler for %s failed: %s", method, exc)
                result = None
        try:
            self._write_message({"jsonrpc": "2.0", "id": msg_id, "result": result})
        except Exception as exc:  # noqa: BLE001
            logger.debug("LSP: could not answer %s: %s", method, exc)

    def _handle_log_message(self, msg: dict) -> None:
        """Handle a window/logMessage notification from the LSP server."""
        # LSP MessageType: 1=Error, 2=Warning, 3=Info, 4=Log
        # NOTE: tsserver and other servers routinely send informational
        # messages with type=1 (Error). We downgrade 1→INFO to avoid
        # false-positive ERROR log spam.
        params = msg.get("params")
        if not isinstance(params, dict):
            params = {}
        level = params.get("type", 3)
        text = params.get("message", "")
        if self._is_expected_reconcile_close_message(text):
            logger.debug("LSP server reconcile-close noise suppressed: %s", text)
            return
        level_map = {1: logging.INFO, 2: logging.WARNING, 3: logging.INFO, 4: logging.DEBUG}
        logger.log(level_map.get(level, logging.DEBUG), "LSP server: %s", text)

    def _handle_publish_diagnostics(self, msg: dict) -> None:
        """Handle a textDocument/publishDiagnostics notification."""
        params = msg.get("params")
        if not isinstance(params, dict):
            params = {}
        uri = params.get("uri", "")
        if not isinstance(uri, str):
            uri = str(uri) if uri is not None else ""
        diagnostics = params.get("diagnostics", [])
        if not isinstance(diagnostics, list):
            diagnostics = []
        path = LSPBridge._uri_to_path(uri)
        # LRU-evict: cap at 500 entries to prevent unbounded growth
        cache = self._diagnostics_cache
        cache[path] = diagnostics
        cache.move_to_end(path)
        while len(cache) > 500:
            cache.popitem(last=False)
        _log_diagnostics(diagnostics, path)

    def _is_expected_reconcile_close_message(self, text: str) -> bool:
        """Return True for expected server noise from best-effort reconcile closes."""
        if not text:
            return False
        lower_text = text.lower()
        if "close" not in lower_text and "unexpected resource" not in lower_text:
            return False
        now = time.monotonic()
        # Keep the suppression window short and prune old entries so unrelated
        # close/open errors are still logged once reconciliation is over.
        stale_cutoff = now - 5.0
        with self._lock:
            for uri, ts in list(self._reconcile_close_uris.items()):
                if ts < stale_cutoff:
                    self._reconcile_close_uris.pop(uri, None)
        if not self._reconcile_close_uris:
            return False
        if "unexpected resource" in lower_text:
            return any(uri in text for uri in self._reconcile_close_uris)
        if "not open" not in lower_text and "not opened" not in lower_text:
            return False
        # URI-precise matching for "not opened" — if the server reports a
        # corrupted URI (e.g. s4ore instead of store), it won't match any
        # known reconcile URI and will be surfaced as a warning.
        any_match = any(uri in text for uri in self._reconcile_close_uris)
        if not any_match:
            logger.warning(
                "LSP URI mismatch (possible tsserver corruption): %s",
                text,
            )
        return any_match

    # -- LSP operations ------------------------------------------------------

    def open_document(self, file_path: str, content: Optional[str] = None) -> None:
        """Tell the LSP server to open a document. No-op if already open.

        Some LSP servers (notably ``typescript-language-server``) can keep a
        document open internally after a bridge restart while our Python-side
        bookkeeping is empty. In that stale-state case a duplicate ``didOpen``
        fails with "Can't open already open document". Closing first usually
        fixes that, but TypeScript also logs "Unexpected resource" when we
        close a document that was *not* actually open. We suppress the known
        reconciliation noise in the log handler.
        """
        uri = path_to_uri(file_path)
        # If the URI is currently being closed (didClose in flight), wait briefly
        # for it to complete before opening. Uses TTL (0.5s) on the timestamp to
        # prevent didClose from killing a freshly opened document.
        for _wait in range(50):  # max ~0.5s spin-wait
            with self._lock:
                ts = self._closing_uris.get(uri)
                if ts is None or (time.monotonic() - ts) > 0.5:
                    self._closing_uris.pop(uri, None)
                    break
            time.sleep(0.01)

        # Inhalt und Stempel VOR dem Lock ermitteln: Datei-I/O gehört nicht unter
        # den Lock, und der Stempel entscheidet, ob didOpen, didChange oder gar
        # nichts nötig ist.
        if content is None:
            try:
                stat = os.stat(file_path)
                stamp: Any = (stat.st_mtime_ns, stat.st_size)
                # read_source statt read_text: ein UTF-8-BOM bleibt sonst als
                # U+FEFF im Text und verschiebt jede Spalte in Zeile 0 um eins.
                # pyright antwortet dann mit einem Volltext-Edit, dessen newText
                # das U+FEFF-Zeichen enthaelt — beim Zurueckschreiben (utf-8-sig)
                # entstand ein zweites BOM und die Datei war nicht mehr
                # kompilierbar (R10-5). Latin-1 wurde hier ausserdem zu U+FFFD.
                content, _source_encoding = read_source(file_path)
                # R55-06: CR-only-Quellen dem Server mit LF geben — LSP-Zeilen
                # zaehlen nur \n, sonst steht jedes Symbol auf Zeile 0 (→ 1).
                if "\r" in content and "\n" not in content:
                    content = content.replace("\r", "\n")
            except OSError:
                logger.warning("open_document: failed to read %s", file_path)
                with self._lock:
                    self._open_documents.discard(uri)
                    self._document_versions.pop(uri, None)
                    self._document_stamps.pop(uri, None)
                return
        else:
            # Aufrufer liefert den Text (z.B. nach einem Edit) — dann zählt der
            # Inhalt, nicht die Datei auf der Platte.
            if "\r" in content and "\n" not in content:
                content = content.replace("\r", "\n")
            stamp = ("text", hashlib.sha1(content.encode("utf-8", "replace")).hexdigest())

        with self._lock:
            is_open = uri in self._open_documents
            if is_open and self._document_stamps.get(uri) == stamp:
                return  # unverändert — weder didOpen noch didChange nötig
            if is_open:
                # Der Server hält noch den alten Text: didChange statt didOpen.
                version = self._document_versions.get(uri, 1) + 1
                self._document_versions[uri] = version
                self._document_stamps[uri] = stamp
            else:
                version = 1
                # Pre-register BEFORE sending to prevent concurrent threads from
                # racing through and sending duplicate didOpen.
                self._open_documents.add(uri)
                self._document_versions[uri] = version
                self._document_stamps[uri] = stamp
                # Track URI for suppression of expected server-side errors.
                # The actual didClose before didOpen is disabled because it
                # triggers tsserver heap corruption under load (not opened errors
                # accumulate in the server's internal document registry and
                # cause URI corruption like s4ore instead of store).
                if uri not in self._reconcile_close_uris:
                    self._reconcile_close_uris[uri] = time.monotonic()
                    # LRU bound: cap at 1000 to prevent unbounded growth
                    while len(self._reconcile_close_uris) > 1000:
                        self._reconcile_close_uris.popitem(last=False)

        if is_open:
            logger.debug("LSP didChange: %s (v%d, %d chars)", file_path, version, len(content))
            self._send_notification("textDocument/didChange", {
                "textDocument": {"uri": uri, "version": version},
                "contentChanges": [{"text": content}],
            })
            return
        logger.debug("LSP didOpen: %s (%d chars)", file_path, len(content))
        self._send_notification("textDocument/didOpen", {
            "textDocument": {
                "uri": uri,
                "languageId": self.language_id,
                "version": version,
                "text": content,
            }
        })

    def close_document(self, file_path: str) -> None:
        """Tell the LSP server to close a document.

        Registers the URI with a timestamp so that ``open_document`` can detect
        an in-flight ``didClose`` via TTL guard (see spin-wait above).
        The notification is sent outside the lock to avoid deadlock with
        ``_write_message`` (which also takes ``self._lock``).
        """
        uri = path_to_uri(file_path)
        with self._lock:
            if uri not in self._open_documents:
                return
            self._open_documents.discard(uri)
            self._document_versions.pop(uri, None)
            self._document_stamps.pop(uri, None)
            self._closing_uris[uri] = time.monotonic()
        self._send_notification("textDocument/didClose", {
            "textDocument": {"uri": uri},
        })
        # No second lock — _closing_uris entry is cleaned by open_document's
        # TTL guard or the next close_document for the same URI.

    def _wait_for_document_ready(self, is_first_request: bool = False) -> None:
        """Wait briefly for the LSP server to process a didOpen notification.

        TS/JS servers need more time for project indexing on first request.
        This is a best-effort delay — the request itself has a timeout.
        Use ``is_first_request=True`` for the very first request to a cold
        bridge; subsequent calls to the same bridge are faster.
        """
        if self.language_id in ("typescript", "typescriptreact", "javascript", "javascriptreact"):
            delay = _LSP_FIRST_REQUEST_DELAY if is_first_request else _LSP_SUBSEQUENT_DELAY
        elif self.language_id in ("python",):
            delay = _LSP_PYTHON_FIRST_DELAY if is_first_request else _LSP_GENERIC_DELAY
        else:
            delay = _LSP_GENERIC_DELAY
        time.sleep(delay)

    def goto_definition(
        self, file_path: str, line: int, character: int
    ) -> Optional[List[dict]]:
        """Request 'textDocument/definition' from the LSP server (TTL-cached)."""
        # Cache-Check
        cached = self._cache_get("definition", file_path, line, character)
        if cached is not None:
            logger.debug("goto_definition: cache HIT %s:%d:%d", file_path, line, character)
            return cached
        logger.debug("goto_definition: cache MISS %s:%d:%d", file_path, line, character)

        if not self.ensure_initialized():
            return None

        # Open the document first (ensure the server has its content)
        self.open_document(file_path)

        self._wait_for_document_ready(is_first_request=True)

        t0 = time.monotonic()
        logger.debug("goto_definition: %s:%d:%s", file_path, line, character)
        result = self._send_request("textDocument/definition", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "position": {"line": line, "character": character},
        })
        logger.debug("  definition response in %.2fs, raw keys: %s",
            time.monotonic() - t0, list(result.keys()) if isinstance(result, dict) else type(result).__name__)

        normalized = self._normalize_locations(result)
        logger.debug("  normalized: %d locations", len(normalized) if normalized else 0)

        # TS server sometimes returns the import binding itself as definition.
        # Try typeDefinition for a more useful result (jumps to the actual class).
        if (
            normalized
            and self.language_id in ("typescript", "typescriptreact", "javascript", "javascriptreact")
            and len(normalized) == 1
        ):
            loc = normalized[0]
            # If the definition points to the same file and same line, it might
            # be an import binding — try typeDefinition for the actual type.
            def_path = LSPBridge._uri_to_path(loc.get("uri", ""))
            def_line = loc.get("range", {}).get("start", {}).get("line", -1)
            logger.debug("  import binding check: def_path=%s, def_line=%d, orig_path=%s, orig_line=%d",
                def_path, def_line, file_path, line)
            if def_path == file_path and def_line == line:
                logger.debug("  -> import binding detected, trying typeDefinition...")
                td_result = self._send_request("textDocument/typeDefinition", {
                    "textDocument": {"uri": path_to_uri(file_path)},
                    "position": {"line": line, "character": character},
                })
                td_normalized = self._normalize_locations(td_result)
                logger.debug("  typeDefinition: %d locations", len(td_normalized) if td_normalized else 0)
                if td_normalized:
                    # Prefer typeDefinition result (points to actual class/interface)
                    normalized = td_normalized

        # TS server sometimes returns stale/empty results on first request
        # Retry once after a short delay if no locations found
        if not normalized and self.language_id in ("typescript", "typescriptreact", "javascript", "javascriptreact"):
            logger.debug("  definition empty, retrying after 50ms...")
            self._wait_for_document_ready()
            result2 = self._send_request("textDocument/definition", {
                "textDocument": {"uri": path_to_uri(file_path)},
                "position": {"line": line, "character": character},
            })
            normalized = self._normalize_locations(result2)
            logger.debug("  retry: %d locations", len(normalized) if normalized else 0)

        logger.debug("goto_definition done: %d locations in %.2fs",
            len(normalized) if normalized else 0, time.monotonic() - t0)
        # Cache the result (even None/empty — verhindert Wiederholungen)
        self._cache_set("definition", file_path, line, character, normalized)
        return normalized

    def find_references(
        self, file_path: str, line: int, character: int, include_declaration: bool = True
    ) -> Optional[List[dict]]:
        """Request 'textDocument/references' from the LSP server (TTL-cached)."""
        # Cache-Check (include_declaration im Key via "1"/"0")
        decl_flag = "1" if include_declaration else "0"
        cached = self._cache_get(f"references:{decl_flag}", file_path, line, character)
        if cached is not None:
            logger.debug("find_references: cache HIT %s:%d:%d", file_path, line, character)
            return cached
        logger.debug("find_references: cache MISS %s:%d:%d", file_path, line, character)

        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready(is_first_request=True)

        t0 = time.monotonic()
        logger.debug("find_references: %s:%d:%s (includeDeclaration=%s)",
            file_path, line, character, include_declaration)
        result = self._send_request("textDocument/references", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "position": {"line": line, "character": character},
            "context": {"includeDeclaration": include_declaration},
        })
        logger.debug("  references response in %.2fs, raw type: %s",
            time.monotonic() - t0, type(result).__name__)

        normalized = self._normalize_locations(result)
        logger.debug("  normalized: %d locations", len(normalized) if normalized else 0)

        # TS server sometimes returns empty results on first request
        if not normalized and self.language_id in ("typescript", "typescriptreact", "javascript", "javascriptreact"):
            logger.debug("  references empty, retrying after 50ms...")
            self._wait_for_document_ready()
            result2 = self._send_request("textDocument/references", {
                "textDocument": {"uri": path_to_uri(file_path)},
                "position": {"line": line, "character": character},
                "context": {"includeDeclaration": include_declaration},
            })
            normalized = self._normalize_locations(result2)
            logger.debug("  retry: %d locations", len(normalized) if normalized else 0)

        logger.debug("find_references done: %d locations in %.2fs",
            len(normalized) if normalized else 0, time.monotonic() - t0)
        self._cache_set(f"references:{decl_flag}", file_path, line, character, normalized)
        return normalized

    def document_highlight(
        self, file_path: str, line: int, character: int
    ) -> Optional[List[dict]]:
        """Request 'textDocument/documentHighlight' from LSP server (TTL-cached)."""
        cached = self._cache_get("highlight", file_path, line, character)
        if cached is not None:
            logger.debug("document_highlight: cache HIT %s:%d:%d", file_path, line, character)
            return cached
        logger.debug("document_highlight: cache MISS %s:%d:%d", file_path, line, character)

        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()

        result = self._send_request("textDocument/documentHighlight", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "position": {"line": line, "character": character},
        })
        self._cache_set("highlight", file_path, line, character, result)
        return result

    def inlay_hints(
        self, file_path: str, start_line: int = 1, end_line: int = 0
    ) -> Optional[List[dict]]:
        """Request 'textDocument/inlayHint' from the LSP server.

        Returns inferred type hints for a code range: types for variables,
        parameters, and return values.

        Args:
            file_path: Absolute path to the file.
            start_line: 1-based start line (default: 1).
            end_line: 1-based end line (default: 0 = full file).

        Returns:
            List of inlay hint dicts with position, label, kind, or None on failure.
        """
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        lsp_start = max(0, start_line - 1)
        lsp_end = (end_line - 1) if end_line >= 1 else 9999
        return self._send_request("textDocument/inlayHint", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "range": {
                "start": {"line": lsp_start, "character": 0},
                "end": {"line": lsp_end, "character": 0},
            },
        })

    def document_symbols(
        self, file_path: str
    ) -> Optional[List[dict]]:
        """Request 'textDocument/documentSymbol' from the LSP server.

        Returns all symbols (functions, classes, variables, constants, type
        aliases, etc.) in a file as a hierarchical tree. Supplements the
        AST-based code_symbols with LSP-level information including constants,
        type aliases, and proper nesting.

        Args:
            file_path: Absolute path to the file.

        Returns:
            List of DocumentSymbol dicts with name, kind, range,
            selectionRange, children, or None on failure.
        """
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        return self._send_request("textDocument/documentSymbol", {
            "textDocument": {"uri": path_to_uri(file_path)},
        })

    def workspace_symbol(self, query: str, anchor_file: Optional[str] = None) -> Optional[List[dict]]:
        """Query workspace/symbol. Returns list of SymbolInformation-like dicts.

        Some LSP servers (notably typescript-language-server) require at least one
        file to be opened before the workspace index is available. If ``anchor_file``
        is provided, it will be opened first to seed the index.
        """
        if not self.ensure_initialized():
            return None
        # TypeScript server needs a didOpen before workspace/symbol returns results
        if anchor_file:
            self.open_document(anchor_file)
            self._wait_for_document_ready(is_first_request=True)
        try:
            result = self._send_request("workspace/symbol", {"query": query})
        except Exception as exc:
            logger.debug("workspace_symbol error: %s", exc)
            return None
        if not result:
            # Retry — TS server might still be indexing on first call
            if anchor_file and self.language_id in ("typescript", "typescriptreact", "javascript", "javascriptreact"):
                logger.debug("workspace_symbol: empty result, retrying after 1s...")
                time.sleep(1.0)
                try:
                    result = self._send_request("workspace/symbol", {"query": query})
                except Exception as exc:
                    logger.debug("workspace_symbol retry error: %s", exc)
                    return None
            if not result:
                return []
        if isinstance(result, list):
            return result
        return None

    def rename(self, file_path: str, line: int, character: int, new_name: str) -> Optional[dict]:
        """Request textDocument/rename. Returns WorkspaceEdit dict or None."""
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        try:
            result = self._send_request(
                "textDocument/rename",
                {
                    "textDocument": {"uri": path_to_uri(file_path)},
                    "position": {"line": line, "character": character},
                    "newName": new_name,
                },
            )
        except Exception as exc:
            logger.debug("rename error: %s", exc)
            return None
        return result if isinstance(result, dict) else None

    def hover(self, file_path: str, line: int, character: int) -> Optional[dict]:
        """Request 'textDocument/hover' from the LSP server."""
        if not self.ensure_initialized():
            return None

        self.open_document(file_path)
        self._wait_for_document_ready()

        logger.debug("hover: %s:%d:%s", file_path, line, character)
        result = self._send_request("textDocument/hover", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "position": {"line": line, "character": character},
        })

        if result is None:
            return None
        return {
            "contents": result.get("contents", ""),
            "range": result.get("range"),
        }

    def format_document(self, file_path: str) -> Optional[list]:
        """Request 'textDocument/formatting' from the LSP server.

        Returns a list of TextEdit items or None if formatting failed
        or is not supported by the server.
        """
        if not self.ensure_initialized():
            return None

        self.open_document(file_path)
        self._wait_for_document_ready()

        logger.debug("format: %s", file_path)
        result = self._send_request("textDocument/formatting", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "options": {"tabSize": 4, "insertSpaces": True},
        })

        if not result:
            return None
        return result

    # -- helpers -------------------------------------------------------------

    def type_definition(
        self, file_path: str, line: int, character: int
    ) -> Optional[List[dict]]:
        """Request 'textDocument/typeDefinition' from the LSP server."""
        if not self.ensure_initialized():
            return None

        self.open_document(file_path)
        self._wait_for_document_ready()

        result = self._send_request("textDocument/typeDefinition", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "position": {"line": line, "character": character},
        })

        return self._normalize_locations(result)

    def implementations(
        self, file_path: str, line: int, character: int
    ) -> Optional[List[dict]]:
        """Request 'textDocument/implementation' from the LSP server.

        Returns locations where the symbol at the given position is implemented.
        Useful for finding concrete implementations of interfaces, abstract classes,
        or method overrides.
        """
        if not self.ensure_initialized():
            return None

        self.open_document(file_path)
        self._wait_for_document_ready()

        result = self._send_request("textDocument/implementation", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "position": {"line": line, "character": character},
        })

        return self._normalize_locations(result)

    def signature_help(
        self, file_path: str, line: int, character: int
    ) -> Optional[dict]:
        """Request 'textDocument/signatureHelp' — returns signatures + active param."""
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        try:
            result = self._send_request("textDocument/signatureHelp", {
                "textDocument": {"uri": path_to_uri(file_path)},
                "position": {"line": line, "character": character},
            })
        except Exception as exc:
            logger.debug("signatureHelp error: %s", exc)
            return None
        return result if isinstance(result, dict) else None

    def code_action(
        self,
        file_path: str,
        line: int,
        character: int,
        end_line: Optional[int] = None,
        end_character: Optional[int] = None,
        only_kinds: Optional[List[str]] = None,
        diagnostics: Optional[List[dict]] = None,
    ) -> Optional[List[dict]]:
        """Request 'textDocument/codeAction' — returns list of actions/commands."""
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        end_l = end_line if end_line is not None else line
        end_c = end_character if end_character is not None else character
        context: dict = {"diagnostics": diagnostics or []}
        if only_kinds:
            context["only"] = only_kinds
        try:
            result = self._send_request("textDocument/codeAction", {
                "textDocument": {"uri": path_to_uri(file_path)},
                "range": {
                    "start": {"line": line, "character": character},
                    "end": {"line": end_l, "character": end_c},
                },
                "context": context,
            })
        except Exception as exc:
            logger.debug("codeAction error: %s", exc)
            return None
        if result is None:
            return []
        return result if isinstance(result, list) else []

    def execute_command(self, command: str, arguments: Optional[List] = None) -> Optional[dict]:
        """Send 'workspace/executeCommand' (used to apply a code action's Command)."""
        if not self.ensure_initialized():
            return None
        try:
            return self._send_request("workspace/executeCommand", {
                "command": command,
                "arguments": arguments or [],
            })
        except Exception as exc:
            logger.debug("executeCommand error: %s", exc)
            return None

    def publish_diagnostics(self, file_path: str) -> Optional[List[dict]]:
        """Request 'textDocument/diagnostic' (pull diagnostics) from the LSP server.

        Many LSP servers also push diagnostics via 'textDocument/publishDiagnostics'
        — this method requests them explicitly.

        Returns:
            List of diagnostics dicts with keys: range, severity, code, message, source.
            None on failure.
        """
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        result = self._send_request("textDocument/diagnostic", {
            "textDocument": {"uri": path_to_uri(file_path)},
        }, timeout=10)
        if result and isinstance(result, dict) and "items" in result:
            return result["items"]
        # Pull diagnostics not supported — fall back to cached publishDiagnostics
        return None

    def outgoing_calls(
        self, file_path: str, line: int, character: int
    ) -> Optional[List[dict]]:
        """Request 'callHierarchy/outgoingCalls' — functions this symbol calls."""
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        # Prepare call hierarchy item first
        prep = self._send_request("textDocument/prepareCallHierarchy", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "position": {"line": line, "character": character},
        }, timeout=10)
        if not prep:
            return None
        items = prep if isinstance(prep, list) else [prep]
        if not items:
            return []
        results = []
        for item in items:
            outgoing = self._send_request("callHierarchy/outgoingCalls", {
                "item": item,
            }, timeout=10)
            if isinstance(outgoing, list):
                for o in outgoing:
                    to_call = o.get("to") or o.get("target") or o
                    results.append({
                        "name": to_call.get("name", ""),
                        "kind": to_call.get("kind", 0),
                        "uri": to_call.get("uri", ""),
                        "range": to_call.get("range"),
                        "selectionRange": to_call.get("selectionRange"),
                    })
        return results if results else None

    def incoming_calls(
        self, file_path: str, line: int, character: int
    ) -> Optional[List[dict]]:
        """Request 'callHierarchy/incomingCalls' — functions that call this symbol."""
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        prep = self._send_request("textDocument/prepareCallHierarchy", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "position": {"line": line, "character": character},
        }, timeout=10)
        if not prep:
            return None
        items = prep if isinstance(prep, list) else [prep]
        if not items:
            return []
        results = []
        for item in items:
            incoming = self._send_request("callHierarchy/incomingCalls", {
                "item": item,
            }, timeout=10)
            if isinstance(incoming, list):
                for inc in incoming:
                    from_call = inc.get("from") or inc.get("origin") or inc
                    results.append({
                        "name": from_call.get("name", ""),
                        "kind": from_call.get("kind", 0),
                        "uri": from_call.get("uri", ""),
                        "range": from_call.get("range"),
                        "selectionRange": from_call.get("selectionRange"),
                    })
        return results if results else None

    def type_supertypes(
        self, file_path: str, line: int, character: int
    ) -> Optional[List[dict]]:
        """Request 'typeHierarchy/supertypes' — parent types of a symbol."""
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        prep = self._send_request("textDocument/prepareTypeHierarchy", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "position": {"line": line, "character": character},
        }, timeout=10)
        if not prep:
            return None
        items = prep if isinstance(prep, list) else [prep]
        if not items:
            return []
        results = []
        for item in items:
            parents = self._send_request("typeHierarchy/supertypes", {
                "item": item,
            }, timeout=10)
            if isinstance(parents, list):
                for p in parents:
                    results.append({
                        "name": p.get("name", ""),
                        "kind": p.get("kind", 0),
                        "uri": p.get("uri", ""),
                        "detail": p.get("detail", ""),
                    })
        return results if results else None

    def type_subtypes(
        self, file_path: str, line: int, character: int
    ) -> Optional[List[dict]]:
        """Request 'typeHierarchy/subtypes' — child types of a symbol."""
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        prep = self._send_request("textDocument/prepareTypeHierarchy", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "position": {"line": line, "character": character},
        }, timeout=10)
        if not prep:
            return None
        items = prep if isinstance(prep, list) else [prep]
        if not items:
            return []
        results = []
        for item in items:
            children = self._send_request("typeHierarchy/subtypes", {
                "item": item,
            }, timeout=10)
            if isinstance(children, list):
                for c in children:
                    results.append({
                        "name": c.get("name", ""),
                        "kind": c.get("kind", 0),
                        "uri": c.get("uri", ""),
                        "detail": c.get("detail", ""),
                    })
        return results if results else None

    def get_cached_diagnostics(self, file_path: str) -> Optional[List[dict]]:
        """Return cached diagnostics that were pushed by textDocument/publishDiagnostics."""
        return self._diagnostics_cache.get(file_path)

    def get_server_info(self) -> dict:
        """Return basic health info about this bridge."""
        return {
            "command": self.command,
            "language_id": self.language_id,
            "root_uri": self.root_uri,
            "alive": self.is_alive if self._alive else False,
            "initialized": self._initialized,
            "workspace_folders": len(self.workspace_folders),
            "last_activity": time.monotonic() - self._last_activity if self._last_activity else None,
            "diagnostic_files": len(self._diagnostics_cache),
        }

    @staticmethod
    def _normalize_locations(result: Any) -> Optional[List[dict]]:
        """Normalize LSP Location/LocationLink results to a uniform list."""
        if result is None:
            return None

        locations: List[dict] = []

        if isinstance(result, dict):
            # Single Location
            if "uri" in result and "range" in result:
                locations.append(result)
            # LocationLink (range + targetUri + targetRange)
            elif "targetUri" in result:
                locations.append({
                    "uri": result["targetUri"],
                    "range": result.get("targetRange", result.get("targetSelectionRange", {})),
                })
        elif isinstance(result, list):
            for item in result:
                if isinstance(item, dict):
                    if "uri" in item and "range" in item:
                        locations.append(item)
                    elif "targetUri" in item:
                        locations.append({
                            "uri": item["targetUri"],
                            "range": item.get("targetRange", item.get("targetSelectionRange", {})),
                        })

        return locations if locations else None

    @staticmethod
    def _uri_to_path(uri: str) -> str:
        """``file://``-URI in einen Pfad umsetzen (R41-F7: eine Quelle).

        Vorher stand hier eine zweite Implementierung, die von
        ``lsp/_uris.uri_to_path`` abwich (``file://localhost/…`` ergab
        ``localhost/home/…``). Jetzt delegiert die Bridge.
        """
        if not isinstance(uri, str):
            return ""
        return uri_to_path(uri)

    # ---- New LSP 3.18 methods for code_intel tools ----

    def completion(
        self, file_path: str, line: int, character: int
    ) -> Optional[dict]:
        """Request 'textDocument/completion' from the LSP server.

        Returns completion items at the given position.
        """
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        return self._send_request("textDocument/completion", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "position": {"line": line, "character": character},
            "context": {"triggerKind": 1},
        })

    def code_lens(self, file_path: str) -> Optional[List[dict]]:
        """Request 'textDocument/codeLens' from the LSP server.

        Returns code lens items (reference counts, test status, etc.).
        """
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        return self._send_request("textDocument/codeLens", {
            "textDocument": {"uri": path_to_uri(file_path)},
        })

    def folding_range(self, file_path: str) -> Optional[List[dict]]:
        """Request 'textDocument/foldingRange' from the LSP server.

        Returns foldable regions in the file (imports, comments, regions).
        """
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        return self._send_request("textDocument/foldingRange", {
            "textDocument": {"uri": path_to_uri(file_path)},
        })

    def selection_range(
        self, file_path: str, line: int, character: int
    ) -> Optional[List[dict]]:
        """Request 'textDocument/selectionRange' from the LSP server.

        Returns nested selection ranges (smallest → parent → top-level).
        """
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        return self._send_request("textDocument/selectionRange", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "positions": [{"line": line, "character": character}],
        })

    def linked_editing(
        self, file_path: str, line: int, character: int
    ) -> Optional[dict]:
        """Request 'textDocument/linkedEditingRange' from the LSP server.

        Returns word range + list of paired editing ranges (e.g. HTML tags).
        """
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        return self._send_request("textDocument/linkedEditingRange", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "position": {"line": line, "character": character},
        })

    def prepare_rename(
        self, file_path: str, line: int, character: int
    ) -> Optional[dict]:
        """Request 'textDocument/prepareRename' from the LSP server.

        Returns the range and placeholder text if the symbol is renameable,
        or an error/default range if not.
        """
        if not self.ensure_initialized():
            return None
        self.open_document(file_path)
        self._wait_for_document_ready()
        return self._send_request("textDocument/prepareRename", {
            "textDocument": {"uri": path_to_uri(file_path)},
            "position": {"line": line, "character": character},
        })


    def semantic_tokens_full(self, file_path: str) -> Optional[dict]:
        """Get semantic tokens for a document (LSP textDocument/semanticTokens/full).

        Returns token data with line, startCharacter, length, tokenType, tokenModifiers.
        Useful for code analysis and structure understanding.
        """
        uri = path_to_uri(file_path)
        if not self.ensure_initialized():
            return None
        self._wait_for_document_ready()
        return self._send_request("textDocument/semanticTokens/full", {"textDocument": {"uri": uri}})

    def semantic_tokens_range(self, file_path: str, line: int, character: int, end_line: int, end_character: int) -> Optional[dict]:
        """Get semantic tokens for a range (LSP textDocument/semanticTokens/range)."""
        uri = path_to_uri(file_path)
        if not self.ensure_initialized():
            return None
        self._wait_for_document_ready()
        return self._send_request("textDocument/semanticTokens/range", {
            "textDocument": {"uri": uri},
            "range": {
                "start": {"line": line, "character": character},
                "end": {"line": end_line, "character": end_character},
            }
        })

    def document_link(self, file_path: str) -> Optional[List[dict]]:
        """Get document links (LSP textDocument/documentLink).

        Returns links to type definitions, references, imports in the document.
        Useful for navigation and understanding dependencies.
        """
        uri = path_to_uri(file_path)
        if not self.ensure_initialized():
            return None
        self._wait_for_document_ready()
        return self._send_request("textDocument/documentLink", {"textDocument": {"uri": uri}})

    def inline_value(self, file_path: str, line: int, character: int, end_line: int, end_character: int) -> Optional[List[dict]]:
        """Get inline values for a range (LSP textDocument/inlineValue).

        Shows variable values computed by the language server.
        """
        uri = path_to_uri(file_path)
        if not self.ensure_initialized():
            return None
        self._wait_for_document_ready()
        return self._send_request("textDocument/inlineValue", {
            "textDocument": {"uri": uri},
            "range": {
                "start": {"line": line, "character": character},
                "end": {"line": end_line, "character": end_character},
            }
        })

# ---------------------------------------------------------------------------
# LSP Manager — lazy singleton per workspace
# ---------------------------------------------------------------------------
