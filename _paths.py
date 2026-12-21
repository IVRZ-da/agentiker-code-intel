"""Pfade für Nutzdaten des Plugins (Hermes-Review PR #157345, Empfehlung 1).

Vorher lagen Symbol-Caches, Marker und der Knowledge-Graph hartkodiert unter
``~/.hermes/...``. Damit teilten sich **alle** Hermes-Profile einen Cache, und
``HERMES_HOME`` wurde ignoriert.

Jetzt kommt die Wurzel aus ``hermes_constants.get_hermes_home()`` — dieselbe
Quelle, die Hermes selbst für Profile verwendet — und liegt unter
``<hermes-home>/plugin-data/agentiker-code-intel``. Ist das Host-Modul nicht
importierbar (Standalone-Betrieb, Tests), greift derselbe Default-Pfad wie in
Hermes.

Das Plugin-Usage-Log (``usage.py``) bleibt bewusst im globalen Log-Verzeichnis:
es ist dieselbe Datei und dasselbe Format wie bei den anderen Plugins und wird
zentral ausgewertet.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

__all__ = [
    "plugin_data_dir",
    "cache_dir",
    "DEFAULT_EXCLUDE_DIRS",
    "BUNDLE_FILE_RE",
    "is_generated_file",
    "iter_source_files",
    "resolve_session_relative_path",
]

PLUGIN_SLUG = "agentiker-code-intel"

# ─── Scan-Filter ────────────────────────────────────────────────────────────
# Eine Quelle für alle Verzeichnis-Scans. Vorher filterte nur ``ImportGraph``,
# während ``search``/``symbols``/``overview`` weiter Vite-Chunks und
# ``node_modules`` lasen: 5 von 6 Treffern kamen aus Build-Output, und
# ``files_scanned`` sprengte den Ausgabe-Deckel, bevor echter Code drankam
# (Bughunt Runde 23, R23-01).
DEFAULT_EXCLUDE_DIRS = {
    "node_modules", ".venv", "venv", "__pycache__", ".git",
    ".next", "dist", "build", "target", "out",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".hypothesis",
    # Build-Output, der wie Quellcode aussieht. Ohne diese Ordner bestehen
    # hot_paths/complexity aus Bundle-Chunks mit hunderten Aufrufern pro Datei
    # (gemessen auf ivory-green-poc: 689 Caller auf ein Vite-Chunk).
    ".medusa", ".turbo", ".cache", "coverage", "storybook-static",
    ".svelte-kit", ".nuxt", ".output", "vendor",
}

# Gebaute Dateien, die in einem Quellordner liegen (Vite/Webpack):
# `chunk-DK4WIVY6-CYCbBMOO.js`, `index-BbCrwLSf.js`, `app.min.js`.
BUNDLE_FILE_RE = re.compile(
    r"\.min\.(?:js|css)$"
    r"|^chunk-[A-Za-z0-9_-]+\.(?:js|css)$"
    r"|^index-[A-Za-z0-9_-]{8,}\.(?:js|css)$"
)


def is_generated_file(path, root=None) -> bool:
    """True, wenn *path* Build-Ausgabe ist und in einem Verzeichnis-Scan nicht
    als Quellcode zaehlen soll.

    ``root`` begrenzt die Verzeichnispruefung auf den Scan-Bereich — sonst
    wuerde ein Projekt unter ``~/build/mein-repo`` komplett verworfen.
    """
    p = Path(path)
    if root is not None:
        try:
            parts = p.relative_to(root).parts
        except ValueError:
            parts = p.parts
    else:
        parts = p.parts
    if any(part in DEFAULT_EXCLUDE_DIRS for part in parts[:-1]):
        return True
    if BUNDLE_FILE_RE.search(p.name):
        return True
    # Gebautes Frontend liegt in public/*/assets (Vite, Rails, Hugo):
    # sprechende Namen mit Hash-Suffix, die keine Regex sicher von Quellcode
    # trennt.
    if "public" in parts[:-1] and "assets" in parts[:-1]:
        return True
    return False


def iter_source_files(root, pattern: str = "*", skipped: list | None = None,
                      predicate=None) -> list[Path]:
    """Quelldateien unter *root*, Build-Ausgabe ausgenommen.

    Ersatz für ``target.rglob(f"*{ext}")`` in allen Tools — dieselbe Semantik
    wie ``ImportGraph.scan``.

    R49-13: mit *skipped* sammelt der Aufrufer die übersprungenen
    nicht-regulären Einträge (FIFO, Socket, Device). Vorher verschwanden sie
    still — vier Sammel-Ops lieferten byte-identische Payloads mit und ohne
    FIFO im Baum (Vorbild: ``workspace_symbols`` mit ``files_skipped``).

    R52-08: *skipped* wird erst NACH Generated-/Exclude-/Symlink-/Extension-
    filter gesammelt. Vorher erzeugte ein FIFO in ``node_modules``/``.git``,
    eine ``pipe.txt`` oder ein kaputter Symlink ein falsches ``partial``.
    *predicate* (Path -> bool) filtert Kandidaten und übersprungene Eintraege
    nach denselben Kriterien; Aufrufer uebergeben ihre Endungs-/Tiefenfilter.
    """
    root_path = Path(root)
    resolved_root = root_path.resolve()
    out: list[Path] = []
    for f in sorted(root_path.rglob(pattern)):
        # R52-08: kaputte Symlinks und Links aus dem Baum heraus sind weder
        # Kandidat noch "uebersprungene nicht-regulaere Datei".
        if f.is_symlink():
            if not f.exists():
                continue
            try:
                f.resolve().relative_to(resolved_root)
            except (ValueError, OSError):
                continue
        if is_generated_file(f, root_path):
            continue
        if not f.is_file():
            if skipped is not None and not f.is_dir():
                if predicate is not None and not predicate(f):
                    continue
                skipped.append(str(f))
            continue
        if predicate is not None and not predicate(f):
            continue
        out.append(f)
    return out


def _hermes_home() -> Path:
    """Hermes-Home: ``$HERMES_HOME``, sonst Host-Modul, sonst ``~/.hermes``.

    ``HERMES_HOME`` hat Vorrang, weil der Host selbst so profiliert. Ohne den
    Env-Zweig schrieben Tests und Profilwechsel in das Default-Profil
    (Regression aus Bughunt-Runde 5, F12).
    """
    env = os.environ.get("HERMES_HOME", "").strip()
    if env:
        return Path(env).expanduser()
    try:  # noqa: PLC0415 — Host-Modul, im Standalone-Betrieb nicht vorhanden
        from hermes_constants import get_hermes_home
    except Exception:  # noqa: BLE001 — kein Host = Default
        return Path.home() / ".hermes"
    try:
        home = get_hermes_home()
    except Exception:  # noqa: BLE001
        return Path.home() / ".hermes"
    return Path(home) if home else Path.home() / ".hermes"


def plugin_data_dir(*parts: str) -> Path:
    """``<hermes-home>/plugin-data/agentiker-code-intel[/parts…]``."""
    return _hermes_home().joinpath("plugin-data", PLUGIN_SLUG, *parts)


def cache_dir() -> Path:
    """Verzeichnis für persistente AST-/File-Caches (pro Profil)."""
    return plugin_data_dir("cache")


def resolve_session_relative_path(raw: Any, session_id: Any = None) -> str:
    """Relativen ``path`` gegen die Session-cwd aufloesen (0.6.152, Adoption B1).

    Der Gateway-Prozess laeuft mit cwd ``~/.hermes``; Tool-Aufrufe nennen aber
    oft projektrelative Pfade (``src/auth.ts``). Vorher galt nur das Prozess-cwd
    — gemessen 30 Tage: ~30 ``Path not found`` auf relative Pfade. Reihenfolge:

      1. leer / nicht-string / absolut / ``~``-Praefix -> unveraendert,
      2. existiert relativ zum Prozess-cwd -> unveraendert (altes Verhalten),
      3. existiert relativ zur Session-cwd (``sessions.cwd`` in state.db) ->
         dieser absolute Pfad,
      4. sonst unveraendert (die Fehlermeldung nennt Kandidaten).
    """
    if not isinstance(raw, str) or not raw.strip() or os.path.isabs(raw):
        return raw if isinstance(raw, str) else ""
    if raw.startswith("~"):
        return raw
    try:
        if os.path.exists(raw):
            return raw
    except OSError:
        pass
    sid = str(session_id or "")
    if not sid:
        return raw
    try:
        from .hooks import _session_cwd

        cwd = _session_cwd(sid)
    except Exception:  # noqa: BLE001 — Aufloesung darf nie brechen
        return raw
    if not cwd:
        return raw
    candidate = os.path.abspath(os.path.join(cwd, raw))
    try:
        if os.path.exists(candidate):
            return candidate
    except OSError:
        pass
    return raw
