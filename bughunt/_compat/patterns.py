"""Shared Pattern Repository — single source of truth for all 3 domains.

Konsolidiert:
- patterns_core.py aus ~/.hermes/patterns/ (shared_patterns.json)
- bughunt data/patterns/custom_patterns.json (lokal — ENTFÄLLT)
- analysis tools/base.py _run_shared_patterns (Pattern-Ausführung)
"""

from __future__ import annotations

import errno
import fcntl
import json
import logging
import os
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

logger = logging.getLogger("scout.patterns")

# R14-11: Reentranz-Zaehler je Thread + Deadline fuer den Store-Lock.
_lock_state = threading.local()
_STORE_LOCK_TIMEOUT = 10.0

PATTERNS_DIR = Path.home() / ".hermes" / "patterns"
SHARED_PATTERNS_FILE = PATTERNS_DIR / "shared_patterns.json"
PATTERNS_CORE_MIGRATED = PATTERNS_DIR / ".scout_migrated"
# Quelle der einmaligen Migration aus dem alten bughunt-Store.
BUGHUNT_CUSTOM_FILE = (
    Path.home() / ".hermes" / "plugins" / "bughunt" / "data" / "patterns"
    / "custom_patterns.json"
)

# ─── Lazy init ────────────────────────────────────────────────────────────


def _create_temp_file(path: Path) -> tuple[int, str]:
    """Temp-Datei anlegen, deren Modus die umask des Prozesses traegt.

    R16-07: ``mkstemp`` legt hart 0600 an; der frueher benutzte
    ``umask(0)/umask(mask)``-Trick war prozessweit und nicht thread-sicher.
    ``os.open(..., 0o666)`` laesst den Kernel die umask anwenden — wie
    ``write_text`` — ohne den Prozesszustand anzufassen.
    """
    for _ in range(10):
        candidate = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        try:
            fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
        except FileExistsError:  # pragma: no cover - Namenskollision
            continue
        return fd, str(candidate)
    raise FileExistsError(f"kein freier Temp-Name fuer {path}")  # pragma: no cover


def _ensure_dirs() -> None:
    PATTERNS_DIR.mkdir(parents=True, exist_ok=True)

class PatternStoreCorrupt(RuntimeError):
    """Pattern-Datei ist kaputt. Wird nie still zu [] (E): sonst wuerde der
    naechste Schreibzyklus den Bestand ueberschreiben."""


def _load_patterns() -> list[dict]:
    """Load all shared patterns from disk.

    Fehlt die Datei, ist der Store leer. Ist sie kaputt, wird
    PatternStoreCorrupt geworfen: Die Datei bleibt dann unangetastet.
    """
    _ensure_dirs()
    if not SHARED_PATTERNS_FILE.exists():
        return []
    try:
        raw = SHARED_PATTERNS_FILE.read_text(encoding="utf-8")
    except OSError as e:
        # R15-28: PermissionError, FileNotFoundError (Datei verschwindet zwischen
        # exists() und read_text) und IsADirectoryError liefen als roher OSError
        # am Statuskanal der analysis-Seite vorbei, die nur PatternStoreCorrupt
        # kennt — "Store nicht lesbar" sah dann aus wie "keine Patterns".
        raise PatternStoreCorrupt(f"{SHARED_PATTERNS_FILE}: {e}") from e
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise PatternStoreCorrupt(f"{SHARED_PATTERNS_FILE}: {e}") from e
    if isinstance(data, list):
        # R15-29: eine Liste mit Nicht-Dict-Elementen wurde akzeptiert; erst
        # save_pattern/increment_match_counts starben mit AttributeError.
        bad = [i for i, item in enumerate(data) if not isinstance(item, dict)]
        if bad:
            raise PatternStoreCorrupt(
                f"{SHARED_PATTERNS_FILE}: {len(bad)} Eintrag/Eintraege sind "
                f"kein Objekt (erster Index {bad[0]})"
            )
        return data
    if isinstance(data, dict) and isinstance(data.get("patterns"), list):
        # R16-09: die Nicht-Dict-Pruefung galt nur fuer die Listenform. Ein
        # Store im Umschlag {"patterns": [42]} reichte 42 an save_pattern und
        # increment_match_counts weiter -> AttributeError statt StoreCorrupt.
        nested = data["patterns"]
        bad = [i for i, item in enumerate(nested) if not isinstance(item, dict)]
        if bad:
            raise PatternStoreCorrupt(
                f"{SHARED_PATTERNS_FILE}: {len(bad)} Eintrag/Eintraege sind "
                f"kein Objekt (erster Index {bad[0]})"
            )
        return nested
    raise PatternStoreCorrupt(f"{SHARED_PATTERNS_FILE}: unerwartete Struktur")

_TMP_MAX_AGE = 3600.0  # verwaiste Temp-Dateien aelter als eine Stunde


def _sweep_orphan_tmps(directory: Path, name: str) -> None:
    """R14-21: SIGKILL/Stromausfall hinterlaesst ``.<name>.*.tmp``-Reste.

    Der except-Zweig raeumt nur den regulaeren Fehlerpfad; ein Prozessabbruch
    mitten im Schreiben laesst die Datei liegen. Beim naechsten Schreibvorgang
    werden verwaiste Reste (aelter als ``_TMP_MAX_AGE``) entfernt.
    """
    now = time.time()
    for leftover in directory.glob(f".{name}.*.tmp"):
        try:
            if now - leftover.stat().st_mtime > _TMP_MAX_AGE:
                leftover.unlink()
        except OSError:  # pragma: no cover - Wettlauf mit einem anderen Schreiber
            continue


def _write_json_atomic(path: Path, data) -> None:
    """Atomares JSON-Schreiben: Temp-Datei im selben Verzeichnis, fsync, os.replace.

    R13-01: Ein Absturz mitten im Schreiben laesst die Zieldatei unveraendert
    (alter Stand) statt abgeschnitten. Das Temp-File wird bei Fehlern entfernt.
    R14-20: ``mkstemp`` legt 0600 an, ``os.replace`` uebernimmt den Modus —
    eine 0644-Datei wurde still zu 0600. Der alte Modus wird jetzt uebernommen.
    R14-21: nach dem Replace wird das Verzeichnis gefsync't (sonst ist der
    Rename nach einem Stromausfall nicht garantiert) und verwaiste Temp-Reste
    werden aufgeraeumt.
    R14-22: der mkstemp-fd wird auch dann geschlossen, wenn ``os.fdopen``
    scheitert (EMFILE/ENOMEM) — vorher leakte er.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _sweep_orphan_tmps(path.parent, path.name)
    try:
        existing_mode = path.stat().st_mode & 0o777
    except OSError:
        existing_mode = None
    # R16-07: neue Dateien erben die umask (Kernel wendet sie an), bestehende
    # behalten ihren Modus (R14-20).
    fd, tmp_name = _create_temp_file(path)
    handle = None
    try:
        if existing_mode is not None:
            try:
                os.fchmod(fd, existing_mode)
            except OSError:  # pragma: no cover - exotische Dateisysteme
                pass
        handle = os.fdopen(fd, "w", encoding="utf-8")
        fd = -1  # fdopen hat den Deskriptor uebernommen
        with handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
        dir_fd = None
        try:
            dir_fd = os.open(str(path.parent), os.O_RDONLY)
            os.fsync(dir_fd)
        except OSError:  # pragma: no cover - Dir-fsync nicht ueberall erlaubt
            pass
        finally:
            if dir_fd is not None:
                os.close(dir_fd)
    except BaseException:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:  # pragma: no cover
                pass
        try:
            os.unlink(tmp_name)
        except OSError:
            # Aufraeumen nach fehlgeschlagenem Write; der Originalfehler wird weitergereicht.
            pass
        raise


def _save_patterns(patterns: list[dict]) -> None:
    """Save all shared patterns to disk (atomar, R13-01).

    Achtung: Aufrufer muessen _store_lock() bereits halten (RMW-Zyklus).
    """
    _ensure_dirs()
    _write_json_atomic(SHARED_PATTERNS_FILE, patterns)


@contextmanager
def _store_lock() -> Iterator[None]:
    """Exklusiver flock ueber den gesamten Lese-Modify-Schreib-Zyklus (R13-01/B).

    R14-11: zwei Haerten.
    1. Reentranz: ``flock`` haengt an der open file description, nicht am
       Prozess — ein zweiter ``_store_lock`` im selben Thread blockierte
       dauerhaft und legte danach alle Schreiber des Prozesses still.
       Ein threading.local-Zaehler laesst verschachtelte Aufrufe durch.
    2. Timeout: ``LOCK_EX`` blockierte unbegrenzt. ``LOCK_NB`` mit Deadline
       macht aus einem verklemmten Lock einen sichtbaren TimeoutError.
    """
    depth = getattr(_lock_state, "depth", 0)
    if depth:
        _lock_state.depth = depth + 1
        try:
            yield
        finally:
            _lock_state.depth = depth
        return

    _ensure_dirs()
    lock_path = PATTERNS_DIR / ".shared_patterns.lock"
    deadline = time.monotonic() + _STORE_LOCK_TIMEOUT
    with open(lock_path, "a+") as fh:
        while True:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if e.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError(
                        f"Pattern-Store-Lock nicht erhalten innerhalb "
                        f"{_STORE_LOCK_TIMEOUT}s ({lock_path})"
                    ) from e
                time.sleep(0.05)
        _lock_state.depth = 1
        try:
            yield
        finally:
            _lock_state.depth = 0
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

# ─── Public API ──────────────────────────────────────────────────────────

# Felder, die ein Update aus dem Altbestand uebernimmt (R13/C): Statistik und Herkunft.
#: R15-26: Rangfolge fuer das eng begrenzte Update im Duplikat-Zweig.
#: Severity wird nur hochgesetzt, nie heruntergestuft.
_SEVERITY_RANK = {"INFO": 0, "P3": 1, "P2": 2, "P1": 3, "P0": 4}
#: Fremde Skalen (bughunt-Scanner, security-Scans) auf die eigenen P-Level.
_SEVERITY_ALIASES = {
    "CRITICAL": "P0", "SEVERE": "P1", "HIGH": "P1", "MEDIUM": "P2",
    "MODERATE": "P2", "LOW": "P3", "MINOR": "P3",
}


def _severity_rank(value: str) -> int | None:
    """Rang einer Severity, auch fuer fremde Skalen (R16-08)."""
    key = str(value or "").strip().upper()
    key = _SEVERITY_ALIASES.get(key, key)
    return _SEVERITY_RANK.get(key)

_ERHALT_FELDER = ("created_at", "match_count")


def _content_key(data: dict) -> str:
    """Inhalts-Schluessel eines Patterns fuer die Duplikat-Erkennung (R14-01)."""
    name = str(data.get("name") or "").strip().lower()
    query = str(data.get("scan_query") or "").strip()
    glob = str(data.get("scan_file_glob") or "").strip()
    if not name or not query:
        return ""
    return "\x00".join((name, query, glob))


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _next_pattern_id(existing_ids) -> str:
    """Naechste freie P00N-ID."""
    counter = 1
    while f"P{counter:03d}" in existing_ids:
        counter += 1
    return f"P{counter:03d}"


def save_pattern(pattern_data: dict) -> str:
    """Save a pattern to the shared repository.

    Args:
        pattern_data: Dict with pattern_id, name, description, scan_pattern, etc.
            ``reset_stats=True`` setzt ``created_at``/``match_count`` bewusst
            zurueck (R14-23).

    Returns:
        Pattern ID (existing or newly generated).

    R14-23: zwei Luecken der R13-Haertung.
    1. Die Erhalt-Felder waren unloeschbar — es gab kein Opt-out. Jetzt setzt
       ``reset_stats=True`` den Zaehler auf 0 und ``created_at`` neu.
    2. Der explizite-ID-Pfad defaultete ``created_at`` nie. Nach
       ``delete_pattern`` + ``save_pattern`` mit derselben ID war das Feld weg,
       waehrend der Auto-ID-Pfad es setzte.

    R16-30: der Duplikat-Vertrag steht hier, nicht nur im Code. Ein Pattern
    ohne ``pattern_id`` mit identischem Inhalt (Name + Scan-Query, gehasht)
    bekommt die bestehende ID zurueck; dabei wird die Severity hoechstens
    hochgesetzt, ``fix_description``/``suggested_fix`` nur gefuellt, wenn sie
    leer sind, und ``match_count``/``created_at`` bleiben unangetastet.
    """
    reset_stats = bool(pattern_data.get("reset_stats"))
    with _store_lock():
        patterns = _load_patterns()
        pid = str(pattern_data.get("pattern_id") or "").strip()
        pattern_data = {k: v for k, v in pattern_data.items() if k != "reset_stats"}

        if pid:
            for i, p in enumerate(patterns):
                if p.get("pattern_id") == pid:
                    merged = dict(pattern_data)
                    if reset_stats:
                        merged["match_count"] = 0
                        merged.setdefault("created_at", _now())
                    else:
                        for keep in _ERHALT_FELDER:
                            if keep in p:
                                merged[keep] = p[keep]
                        merged.setdefault("created_at", _now())
                    patterns[i] = merged
                    break
            else:
                pattern_data.setdefault("match_count", 0)
                pattern_data.setdefault("created_at", _now())
                patterns.append(pattern_data)
        else:
            existing_ids = {p.get("pattern_id", "") for p in patterns}
            # R14-01: identischer Inhalt bekommt keine neue ID. Ohne diese
            # Pruefung legte der Auto-Deduce-Pfad bei jedem Lauf eine Kopie an
            # (Live-Store: 3922 Eintraege, 200 eindeutig, ein Pattern 1262x).
            key = _content_key(pattern_data)
            if key:
                for idx, p in enumerate(patterns):
                    if _content_key(p) == key:
                        # R15-26: der Duplikat-Zweig gab nur die bestehende ID
                        # zurueck — neue Severity und fix_description gingen
                        # verloren (_auto_deduce_patterns gibt beides mit).
                        # Eng begrenztes Update: Severity nur hochsetzen,
                        # Beschreibungsfelder nur fuellen wenn leer; Zaehler
                        # und created_at bleiben unangetastet.
                        updated = dict(p)
                        new_sev = str(pattern_data.get("severity") or "").upper()
                        old_sev = str(updated.get("severity") or "").upper()
                        # R16-08: unbekannte Altwerte (HIGH/MEDIUM aus fremden
                        # Quellen) hatten Rang -1, damit "gewann" sogar INFO.
                        # Aliase bilden sie ab; ist der Altwerk unbekannt, gilt
                        # der neue Wert als einzige Information.
                        _old_rank = _severity_rank(old_sev)
                        _new_rank = _severity_rank(new_sev)
                        if _new_rank is not None and (_old_rank is None
                                                      or _new_rank > _old_rank):
                            updated["severity"] = new_sev
                        for field in ("fix_description", "suggested_fix"):
                            if pattern_data.get(field) and not updated.get(field):
                                updated[field] = pattern_data[field]
                        if updated != p:
                            patterns[idx] = updated
                            _save_patterns(patterns)
                        logger.debug(
                            "scout.patterns: Duplikat erkannt, nutze bestehende ID %s",
                            updated.get("pattern_id"))
                        return str(updated.get("pattern_id") or "")
            pid = _next_pattern_id(existing_ids)
            pattern_data["pattern_id"] = pid
            pattern_data["created_at"] = _now()
            pattern_data.setdefault("match_count", 0)
            patterns.append(pattern_data)

        _save_patterns(patterns)
    logger.debug("scout.patterns: Pattern %s gespeichert", pid)
    return pid



def get_pattern(pattern_id: str) -> Optional[dict]:
    """Get a single pattern by ID."""
    patterns = _load_patterns()
    for p in patterns:
        if p.get("pattern_id") == pattern_id:
            return p
    return None


def get_patterns_for_analysis(scan_language: str = "") -> list[dict]:
    """Get all patterns applicable for analysis (security, deadcode scans).

    Args:
        scan_language: Optional language filter (python, typescript, go).

    Returns:
        List of pattern dicts with scan_pattern, category, language, etc.
    """
    scan_language = str(scan_language or "").strip().lower()
    patterns = _load_patterns()
    if not scan_language:
        return patterns

    lang_map = {
        "python": {"py"},
        # R4-20: JavaScript ist eine eigene Sprache, kein TS-Anhaengsel.
        # R11-06: der Shared-Store enthaelt ausschliesslich
        # ``**/*.{ts,tsx}``-Globs; mit nur {js,jsx,mjs,cjs} lieferte
        # ``javascript`` auf jedem Host 0 Patterns. JS/TS teilen die
        # Web-Sprachfamilie, deshalb erbt javascript die ts/tsx-Globs.
        "javascript": {"js", "jsx", "mjs", "cjs", "ts", "tsx"},
        "typescript": {"ts", "tsx", "js", "jsx"},
        "go": {"go"},
        "rust": {"rs"},
    }
    valid_exts = lang_map.get(scan_language, set())
    if not valid_exts:
        # R11-08: Frueher lief ein nicht normalisierter Wert still durch und
        # ergab 0 Patterns ('python ' mit Leerzeichen, 'PHP' gross). Normalisiert
        # wird oben; bleibt die Sprache unbekannt, ist das Ergebnis weiter leer,
        # aber die Ursache ist jetzt benannt.
        logger.info("get_patterns_for_analysis: unbekannte Sprache %r", scan_language)
        return [p for p in patterns
                if str(p.get("scan_language") or "").strip().lower() == scan_language]

    return [
        p for p in patterns
        if str(p.get("scan_language") or "").strip().lower() == scan_language
        or _glob_matches_language(p.get("scan_file_glob", ""), valid_exts)
    ]


def get_patterns_for_frameworks(
    frameworks: dict,
    scan_language: str = "",
) -> list[dict]:
    """Get patterns applicable for specific frameworks.

    Filters shared patterns based on detected frameworks.
    Patterns without framework metadata are treated as generic ("*").

    Args:
        frameworks: Framework dict from FrameworkDetector.detect().frameworks
                    e.g. { "backend": [{"name": "medusa-v2"}, ...] }
        scan_language: Optional additional language filter.

    Returns:
        Filtered list of pattern dicts.
    """
    patterns = get_patterns_for_analysis(scan_language)
    if not patterns:
        return []

    # Extrahiere Framework-Namen aus dem Profil
    detected_names: set[str] = {"*"}  # "*" = generische Patterns immer laden
    for fw_list in frameworks.values():
        if isinstance(fw_list, dict):
            fw_list = [fw_list]
        if not isinstance(fw_list, (list, tuple, set)):
            continue
        for fw in fw_list:
            if isinstance(fw, dict):
                name = fw.get("name", "")
            elif isinstance(fw, str):
                # R11-07: eine reine Namensliste ({"backend": ["django"]}) ist
                # gueltig — vorher fiel sie auf getattr("django", "name") = ""
                # zurueck und filterte alles weg.
                name = fw
            else:
                name = getattr(fw, "name", "")
            # R11-07: ein leerer Name ist kein Framework — er matchte sonst
            # Patterns, deren frameworks-Liste "" enthaelt, und die Antwort
            # sah gefiltert aus, obwohl sie es nicht war.
            name = str(name or "").strip().lower()
            if name:
                detected_names.add(name)

    filtered: list[dict] = []
    for p in patterns:
        p_frameworks = p.get("frameworks") or ["*"]
        if isinstance(p_frameworks, str):
            p_frameworks = [p_frameworks]
        p_frameworks = [str(fw).strip().lower() for fw in p_frameworks if str(fw).strip()]
        # Pattern gilt wenn: kein Framework-Eintrag oder "*" (generisch) ODER
        # eins der Pattern-Frameworks im detected Namespace.
        if not p_frameworks or "*" in p_frameworks or any(
                fw in detected_names for fw in p_frameworks):
            filtered.append(p)

    return filtered


def _glob_matches_language(glob: str, valid_exts: set[str]) -> bool:
    """Check if a file glob matches a language's extensions."""
    import fnmatch
    for ext in valid_exts:
        if fnmatch.fnmatch(glob, f"*{ext}") or fnmatch.fnmatch(glob, f"*.{ext}"):
            return True
        if ext in glob:  # fallback for list globs like **/*.{ts,tsx}
            return True
    return False


def increment_match_count(pattern_id: str) -> None:
    """Increment match count for a pattern (tracking stats)."""
    increment_match_counts({pattern_id: 1})


def increment_match_counts(counts: dict[str, int]) -> None:
    """Gebündelte Zaehler: ein Lock, ein Load, ein Write (R14-02).

    Vorher schrieb jeder Treffer den kompletten Store neu (3 MB + fsync,
    131 ms je Aufruf bei 3922 Patterns) — ein Scan ueber zwei Dateien
    verbrachte 97 % seiner Laufzeit damit. Jetzt kommt ein Dict herein und
    der Store wird genau einmal angefasst.
    """
    if not counts:
        return
    with _store_lock():
        patterns = _load_patterns()
        by_id = {p.get("pattern_id"): p for p in patterns}
        changed = False
        for pid, step in counts.items():
            pattern = by_id.get(pid)
            if pattern is None:
                continue
            pattern["match_count"] = pattern.get("match_count", 0) + int(step)
            changed = True
        if changed:
            _save_patterns(patterns)

def count_patterns() -> int:
    """Count total patterns in repository."""
    return len(_load_patterns())


def list_all_patterns() -> list[dict]:
    """List all patterns with metadata."""
    return _load_patterns()


def get_patterns_by_category(category: str) -> list[dict]:
    """Get patterns filtered by category."""
    return [p for p in _load_patterns() if p.get("category") == category]


def delete_pattern(pattern_id: str) -> bool:
    """Delete a pattern by ID."""
    with _store_lock():
        patterns = _load_patterns()
        before = len(patterns)
        patterns = [p for p in patterns if p.get("pattern_id") != pattern_id]
        if len(patterns) < before:
            _save_patterns(patterns)
            return True
        return False



def migrate_bughunt_custom_patterns() -> int:
    """Migrate custom patterns from bughunt's local store into shared repository.

    R15-25: wird **nicht** automatisch beim Laden aufgerufen — der frueher hier
    behauptete Activation-Hook existiert nicht. Aufruf manuell (Skript/Test).
    Der Pfad ist idempotent: Content-Key-Dedupe (R15-24) verhindert, dass ein
    zweiter Lauf dieselben Eintraege erneut anhaengt.

    F: Lesen, Mergen und Schreiben laufen unter einem Lock in einer einzigen
    Schreibung. Der Marker wird erst NACH dem erfolgreichen Schreiben gesetzt
    (atomar), damit ein Abbruch einen Neulauf erlaubt statt die Migration als
    erledigt zu markieren.
    """
    bughunt_custom = BUGHUNT_CUSTOM_FILE
    if not bughunt_custom.exists():
        return 0

    if PATTERNS_CORE_MIGRATED.exists():
        return 0

    try:
        custom_data = json.loads(bughunt_custom.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        logger.warning("scout.patterns: Migration uebersprungen, Quelle unlesbar: %s", e)
        return 0
    if not isinstance(custom_data, list):
        custom_data = custom_data.get("patterns", []) if isinstance(custom_data, dict) else []

    try:
        with _store_lock():
            # R15-23: der Marker wurde vor dem Lock geprueft. Zwei Prozesse
            # sahen "nicht migriert" und haengten denselben Inhalt doppelt an.
            if PATTERNS_CORE_MIGRATED.exists():
                return 0
            patterns = _load_patterns()
            existing_ids = {p.get("pattern_id") for p in patterns}
            # R15-24: Dedupe ueber Inhalt, nicht nur ueber pattern_id —
            # ID-lose Eintraege bekommen sonst bei jedem Lauf eine neue ID.
            known_keys = {
                _content_key(p) for p in patterns if isinstance(p, dict)
            }
            migrated = 0
            dropped = 0
            for pat in custom_data:
                if not isinstance(pat, dict):
                    dropped += 1
                    continue
                entry = dict(pat)
                pid = str(entry.get("pattern_id") or "").strip()
                if not pid:
                    # R14-24: Eintraege ohne ID wurden still verworfen, obwohl
                    # der Marker anschliessend "erledigt" behauptete.
                    pid = _next_pattern_id(existing_ids)
                key = _content_key(entry)
                if pid in existing_ids or (key and key in known_keys):
                    continue
                entry["pattern_id"] = pid
                entry.setdefault("created_at", _now())
                patterns.append(entry)
                existing_ids.add(pid)
                if key:
                    known_keys.add(key)
                migrated += 1
            # R14-24: bei 0 Migrationen wird der Store nicht neu geschrieben
            # (voller Rewrite + fsync nur fuer den Marker waere Unsinn).
            if migrated:
                _save_patterns(patterns)
            # R15-24: der Marker wird AUCH bei verworfenen Eintraegen gesetzt.
            # Vorher blieb er weg, und jeder weitere Lauf haengte dieselben
            # ID-losen Eintraege erneut an (3 Aufrufe -> 3 Kopien). Nicht-Dict-
            # Eintraege lassen sich ohnehin nicht migrieren; der Neulauf bringt
            # nichts, der Zustand steht jetzt im Marker.
            payload = {"migrated": migrated, "timestamp": _now()}
            if dropped:
                payload["dropped"] = dropped
                payload["status"] = "partial"
                logger.warning(
                    "scout.patterns: %d Eintraege ohne Dict-Struktur dauerhaft "
                    "verworfen (Migrationsmarker: partial)", dropped,
                )
            _write_json_atomic(PATTERNS_CORE_MIGRATED, payload)
        logger.info("scout.patterns: %d custom patterns migriert", migrated)
        return migrated
    except PatternStoreCorrupt as e:
        logger.warning("scout.patterns: Migration abgebrochen, Store unlesbar: %s", e)
        return 0
    except Exception as e:
        logger.warning("scout.patterns: Migration fehlgeschlagen: %s", e)
        return 0
