"""Pattern CRUD — custom pattern persistence and built-in pattern library."""

import fcntl
import hashlib
import json
import logging
import os
import re
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

from code_intel.bughunt import bughunt_patterns as bp
from code_intel.bughunt._compat import paths as _paths
from code_intel.bughunt.core.model import (
    CUSTOM_PATTERNS_FILE,
    CUSTOM_PREFIX,
    MAX_CUSTOM_PATTERNS,
    PATTERNS_DIR,
)

try:  # gemeinsame Klasse — Aufrufer behandeln beide Stores gleich
    from code_intel.bughunt._compat.patterns import PatternStoreCorrupt
except ImportError:  # pragma: no cover - Top-Level-Import im Testlauf
    class PatternStoreCorrupt(RuntimeError):
        """Custom-Pattern-Datei ist nicht lesbar oder strukturell kaputt."""

logger = logging.getLogger(__name__)

#: Verwaiste Temp-Dateien werden erst nach dieser Frist entfernt (R17-02),
#: gleiche Frist wie im Shared-Writer (``shared/patterns._TMP_MAX_AGE``).
_TMP_MAX_AGE = 3600


def _create_temp_file(path: Path) -> tuple[int, str]:
    """Temp-Datei mit umask-abgeleitetem Modus anlegen (R16-12, wie R16-07)."""
    for _ in range(10):
        candidate = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        try:
            fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
        except FileExistsError:  # pragma: no cover - Namenskollision
            continue
        return fd, str(candidate)
    raise FileExistsError(f"kein freier Temp-Name fuer {path}")  # pragma: no cover

# ======================================================================
# Konstanten
# ======================================================================

DATA_DIR = _paths.DATA_ROOT
SESSIONS_DIR = _paths.SESSIONS_DIR

SEVERITY_VALUES = ["P0", "P1", "P2", "P3", "INFO"]
FINDING_CATEGORIES = [
    "security",
    "code-quality",
    "typescript",
    "react-next",
    "admin-ui",
    "performance",
    "testing",
    "dependency",
    "database",
    "other",
]

# ======================================================================
# In-Memory Pattern Registry — wird via init_patterns() befüllt
# ======================================================================

PATTERNS_BY_ID: dict = {}
PATTERNS_BY_CATEGORY: dict = {}
ALL_PATTERNS: list = []

# ======================================================================
# Hilfsfunktionen (Persistenz)
# ======================================================================


def _ensure_dirs() -> None:
    """Ensure required directories exist."""
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    PATTERNS_DIR.mkdir(parents=True, exist_ok=True)


def _sweep_orphan_tmps(directory: Path, name: str) -> None:
    """Alte Temp-Dateien desselben Stores wegraeumen (R17-02).

    ``_create_temp_file`` laesst bei einem Abbruch zwischen ``open`` und
    ``os.replace`` eine ``.name.pid.hex.tmp`` liegen. Der Shared-Writer raeumt
    solche Reste auf, der bughunt-Store nicht — dort sammelten sie sich an.
    Nur Dateien aelter als eine Stunde, damit ein laufender Schreiber nicht
    seine eigene Datei verliert.
    """
    cutoff = time.time() - _TMP_MAX_AGE
    try:
        candidates = list(Path(directory).glob(f".{name}.*.tmp"))
    except OSError:  # pragma: no cover - unlesbares Verzeichnis
        return
    for tmp in candidates:
        try:
            if tmp.stat().st_mtime < cutoff:
                tmp.unlink(missing_ok=True)
        except OSError:  # pragma: no cover - Wettlauf mit einem Schreiber
            continue


def _atomic_write_json(path: Path, data: list) -> None:
    """Atomischer JSON-Write via mkstemp + rename.

    R9-04: Der feste Pfad ``<datei>.tmp`` war der Grund, warum parallele Saves
    kollidierten — zwei Schreiber benannten das Tempfile des anderen weg
    (11 von 20 Saves scheiterten mit FileNotFoundError). ``mkstemp`` vergibt
    einen eindeutigen Namen; ``os.replace`` bleibt atomar.
    R16-12: mkstemp legt 0600 an und der Modus wurde uebernommen — eine
    0640-Datei wurde beim ersten Save still zu 0600. Der alte Modus wird jetzt
    wie im Shared-Writer bewahrt, Neuanlage folgt der umask.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _sweep_orphan_tmps(path.parent, path.name)
    try:
        existing_mode = path.stat().st_mode & 0o777
    except OSError:
        existing_mode = None
    fd, tmp_name = _create_temp_file(path)
    handle = None
    try:
        if existing_mode is not None:
            try:
                os.fchmod(fd, existing_mode)
            except OSError:  # pragma: no cover - exotische Dateisysteme
                pass
        handle = os.fdopen(fd, "w", encoding="utf-8")
        # R15-32: fdopen hat den Deskriptor uebernommen. Vorher blieb er offen,
        # wenn fdopen selbst scheiterte (EMFILE/ENOMEM) — derselbe Fix wie
        # R14-22 im Shared-Writer.
        fd = -1
        with handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
        # R15-32: Verzeichnis-fsync — ohne ihn kann der Rename nach einem
        # Stromausfall verloren gehen (der Shared-Writer macht das seit R13).
        dir_fd = None
        try:
            dir_fd = os.open(str(path.parent), os.O_RDONLY)
            os.fsync(dir_fd)
        except OSError:  # pragma: no cover - nicht ueberall erlaubt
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
            # R12 (C009): Aufraeumen nach fehlgeschlagenem Write. Der Originalfehler
            # wird per ``raise`` weitergereicht und darf nicht von einem
            # Cleanup-Fehler ueberdeckt werden.
            pass
        raise


#: R15-31: Reentranz-Zaehler je Thread (verschachtelter Aufruf im selben
#: Thread darf nicht gegen die eigene open file description blockieren).
_pattern_lock_state = threading.local()
#: Wartezeit auf den Store-Lock, danach TimeoutError statt stillem Haenger.
_PATTERN_LOCK_TIMEOUT = 10.0


@contextmanager
def _patterns_lock() -> Iterator[None]:
    """Exklusiver Datei-Lock fuer den Custom-Pattern-Store (R9-04).

    Ohne ihn lasen parallele Schreiber denselben Stand, vergaben beide
    ``CUSTOM_001`` und der letzte gewann — die Datei enthielt danach zwei
    Eintraege mit derselben ID.

    R15-31: reentrant und mit Deadline wie ``shared/patterns.py:_store_lock``.
    Vorher blockierte ein verschachtelter Aufruf im selben Thread unbegrenzt
    (flock ueber eine zweite open file description).
    """
    _ensure_dirs()
    depth = getattr(_pattern_lock_state, "depth", 0)
    if depth:
        _pattern_lock_state.depth = depth + 1
        try:
            yield
        finally:
            _pattern_lock_state.depth -= 1
        return
    lock_path = CUSTOM_PATTERNS_FILE.with_suffix(".lock")
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        deadline = time.monotonic() + _PATTERN_LOCK_TIMEOUT
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(
                        "Custom-Pattern-Store-Lock nicht innerhalb von "
                        f"{_PATTERN_LOCK_TIMEOUT:.0f}s frei ({lock_path})"
                    )
                time.sleep(0.05)
        _pattern_lock_state.depth = 1
        try:
            yield
        finally:
            _pattern_lock_state.depth = 0
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:  # pragma: no cover
                pass
    finally:
        os.close(fd)


# ======================================================================
# Custom Pattern Persistenz (v0.6.0)
# ======================================================================


def _pattern_hash(name: str, scan_query: str) -> str:
    """Deterministischer Hash für Deduplizierung via name + scan_query."""
    return hashlib.md5(f"{name}::{scan_query}".encode(), usedforsecurity=False).hexdigest()


def _next_custom_id(existing: Optional[list[dict]] = None) -> str:
    """Auto-ID: hoechste existierende CUSTOM_XXX + 1.

    R9-04: Grundlage ist der **Dateistand** (plus Speicher), nicht nur der
    Speicher. Zwei Prozesse vergaben sonst beide ``CUSTOM_001``; nach einem
    Neustart war die Datei die einzige Wahrheit.
    """
    highest = 0
    ids = set(PATTERNS_BY_ID)
    if existing:
        ids |= {str(entry.get("pattern_id", "")) for entry in existing}
    for pid in ids:
        if pid.startswith(CUSTOM_PREFIX):
            try:
                num = int(pid[len(CUSTOM_PREFIX) :])
                if num > highest:
                    highest = num
            except ValueError:
                continue
    return f"{CUSTOM_PREFIX}{highest + 1:03d}"


def _validate_custom_pattern(data: dict) -> Optional[str]:
    """Validierung eines Custom Pattern. Returns error string or None.

    S1-05: Nicht-String-Felder liefen in ``.strip()``/``.upper()`` und liessen
    ``save_from_session``/``import_from_session`` mit ``AttributeError``
    sterben — die Tools fangen nur ``ValueError``. Jetzt typgeprueft.
    """
    name = data.get("name")
    # R21-B9: das Feld liegt im Dispatcher im ``pattern``-Objekt — ein
    # Top-Level-``name`` weist er als unbekannt ab. Der Fehlertext nennt den
    # Pfad deshalb explizit.
    if name is None:
        return "pattern.name ist erforderlich"
    if not isinstance(name, str):
        return "pattern.name muss ein String sein"
    if not name.strip():
        return "pattern.name ist erforderlich"
    scan_type = data.get("scan_type", "")
    if not isinstance(scan_type, str):
        return "scan_type muss ein String sein"
    # code_search bleibt als Altform gueltig (Alt-Patterns in user-Daten), wird
    # aber als grep ausgefuehrt. code_duplicates/code_unused_finder gehen an
    # code_intel (code_review op=duplicates|unused_finder) und brauchen keine
    # scan_query.
    if scan_type not in ("grep", "code_search", "code_diagnostics",
                         "code_duplicates", "code_unused_finder", "regex"):
        return ("scan_type muss eine sein von: grep, regex, code_search, "
                "code_diagnostics, code_duplicates, code_unused_finder")
    scan_query = data.get("scan_query", "")
    # R16-27: scan_query=None lief bei Nicht-grep-Typen durch die Pruefung und
    # starb erst in save_custom_pattern an ``.strip()`` (AttributeError statt
    # ValueError, das die Tools fangen).
    if scan_query is not None and not isinstance(scan_query, str):
        return "scan_query muss ein String sein"
    if scan_type in ("grep", "code_search", "regex"):
        if not isinstance(scan_query, str) or not scan_query.strip():
            return "scan_query ist erforderlich für grep/code_search/regex (String)"
        if scan_type == "regex":
            # R18-B7: ein nicht kompilierbares Muster scheiterte bisher erst im
            # Lauf als invalid_pattern — beim Speichern ist es noch korrigierbar.
            try:
                re.compile(scan_query)
            except re.error as exc:
                return f"scan_query ist kein gueltiger Python-Regex: {exc}"
    sev_raw = data.get("severity", "P2")
    if not isinstance(sev_raw, str):
        return f"Ungültige severity: {sev_raw!r} (String erwartet)"
    sev = sev_raw.upper()
    if sev not in SEVERITY_VALUES:
        return f"Ungültige severity: {sev}"
    cat = data.get("category", "")
    if cat and not isinstance(cat, str):
        return "category muss ein String sein"
    if cat and cat not in FINDING_CATEGORIES and cat not in ("custom",):
        return f"Ungültige category: {cat}"
    return None


def save_custom_pattern(pattern_data: dict) -> str:
    """Neues Custom Pattern speichern oder existierendes updaten.

    Deduplizierung: name + scan_query (via Hash).
    Auto-ID: CUSTOM_001, CUSTOM_002, ... — aus dem Dateistand.
    Max 500 Custom Patterns.
    Der Lese-Aendere-Schreibe-Lauf liegt unter :func:`_patterns_lock`
    (R9-04), der Write laeuft ueber ``mkstemp`` + ``os.replace``.

    Returns:
        pattern_id (neu oder existierend)
    """
    _ensure_dirs()

    # Validierung
    err = _validate_custom_pattern(pattern_data)
    if err:
        raise ValueError(err)

    name = pattern_data["name"].strip()
    scan_query = (pattern_data.get("scan_query") or "")
    scan_query = scan_query.strip() if isinstance(scan_query, str) else str(scan_query)
    new_hash = _pattern_hash(name, scan_query)

    with _patterns_lock():
        # Bestehende Patterns laden (innerhalb des Locks: der Stand, der
        # gleich ueberschrieben wird)
        existing = _load_custom_patterns_raw()

        # Deduplizierung: Prüfen ob name+scan_query bereits existiert
        for ep in existing:
            ep_hash = _pattern_hash(
                ep.get("name", ""),
                ep.get("scan_query", ""),
            )
            if ep_hash == new_hash:
                # Update existierendes Pattern
                pid = ep["pattern_id"]
                old_category = str(ep.get("category") or "other")
                for k, v in pattern_data.items():
                    if k in ("pattern_id", "created_at", "source"):
                        continue
                    # S1-05: der Tool-Pfad (save_from_session/import) liefert
                    # fuer nicht uebergebene Felder ''/[]-Defaults. Die haben
                    # hier bestehende Metadaten geloescht.
                    if v is None or v == "" or v == [] or v == {}:
                        continue
                    ep[k] = v
                ep["updated_at"] = datetime.now(timezone.utc).isoformat()
                _atomic_write_json(CUSTOM_PATTERNS_FILE, existing)
                # R9-16: ein Kategorie-Wechsel muss den Index mitziehen,
                # sonst steht das Pattern weiter unter der alten Kategorie.
                _update_custom_pattern_in_memory(ep, old_category)
                return pid

        # Neues Pattern
        if len(existing) >= MAX_CUSTOM_PATTERNS:
            raise ValueError(f"Maximum von {MAX_CUSTOM_PATTERNS} Custom Patterns erreicht")

        pid = _next_custom_id(existing)
        now = datetime.now(timezone.utc).isoformat()
        entry = {
            "pattern_id": pid,
            "name": name,
            "category": pattern_data.get("category", "other"),
            "severity": pattern_data.get("severity", "P2").upper(),
            "description": pattern_data.get("description", ""),
            "scan_type": pattern_data.get("scan_type", ""),
            "scan_query": scan_query,
            "scan_file_glob": pattern_data.get("scan_file_glob", ""),
            "scan_language": pattern_data.get("scan_language", ""),
            "fix_description": pattern_data.get("fix_description", ""),
            "false_positive_notes": pattern_data.get("false_positive_notes", ""),
            "source": "custom",
            "source_session": pattern_data.get("source_session", ""),
            "source_project": pattern_data.get("source_project", ""),
            "source_finding_id": pattern_data.get("source_finding_id", ""),
            "match_count": pattern_data.get("match_count", 0),
            "tags": pattern_data.get("tags", []),
            "created_at": now,
            "updated_at": now,
        }
        existing.append(entry)
        _atomic_write_json(CUSTOM_PATTERNS_FILE, existing)

        # In init_patterns-merged Version synchron halten
        _sync_custom_pattern_to_memory(entry)
        return pid


def _update_custom_pattern_in_memory(entry: dict, old_category: str) -> None:
    """Bestehendes Pattern im Speicher aktualisieren (R9-16).

    Setzt die Felder am vorhandenen Objekt und haengt es in die Kategorieliste
    der **neuen** Kategorie um. Vorher blieb es unter der alten stehen und
    ``list_categories`` zeigte die falsche Zuordnung.
    """
    pid = str(entry.get("pattern_id", ""))
    pattern = PATTERNS_BY_ID.get(pid)
    if pattern is None:
        _sync_custom_pattern_to_memory(entry)
        return
    for key, value in entry.items():
        if key != "pattern_id" and hasattr(pattern, key):
            setattr(pattern, key, value)
    new_category = str(entry.get("category") or "other")
    if new_category == old_category:
        return
    for cat in list(PATTERNS_BY_CATEGORY.keys()):
        PATTERNS_BY_CATEGORY[cat] = [
            item for item in PATTERNS_BY_CATEGORY[cat]
            if getattr(item, "pattern_id", "") != pid
        ]
    for cat in {new_category, "custom"}:
        PATTERNS_BY_CATEGORY.setdefault(cat, []).append(pattern)


def _sync_custom_pattern_to_memory(entry: dict) -> None:
    """Custom Pattern in die In-Memory PATTERNS_* Dictionaries mergen.

    Wird von save_custom_pattern() und init_patterns() aufgerufen.
    """
    p = (
        bp.BugPattern.from_dict(entry)
        if hasattr(bp, "BugPattern")
        else _dict_to_pattern(entry)
    )
    # In ALL_PATTERNS (nur wenn noch nicht vorhanden)
    if not any(getattr(x, "pattern_id", "") == p.pattern_id for x in ALL_PATTERNS):
        ALL_PATTERNS.append(p)
    PATTERNS_BY_ID[p.pattern_id] = p
    cat = p.category or "other"
    if cat not in PATTERNS_BY_CATEGORY:
        PATTERNS_BY_CATEGORY[cat] = []
    if not any(x.pattern_id == p.pattern_id for x in PATTERNS_BY_CATEGORY[cat]):
        PATTERNS_BY_CATEGORY[cat].append(p)
    # Auch in 'custom' Kategorie
    if "custom" not in PATTERNS_BY_CATEGORY:
        PATTERNS_BY_CATEGORY["custom"] = []
    if not any(x.pattern_id == p.pattern_id for x in PATTERNS_BY_CATEGORY["custom"]):
        PATTERNS_BY_CATEGORY["custom"].append(p)


def _dict_to_pattern(d: dict) -> object:
    """Fallback: dict zu pattern-ähnlichem Objekt wenn BugPattern nicht importierbar."""

    class _P:
        def __init__(self, **kw):
            for k, v in kw.items():
                setattr(self, k, v)

    return _P(**d)


def _backup_corrupt_patterns() -> None:
    """Kaputte Store-Datei weglegen, statt sie still zu ueberschreiben (R9-17).

    R16-28: fehlt die Datei (Aufruf nach einem Wettlauf oder nach dem ersten
    ``replace``), meldete der Fehlerzweig "nicht gesichert" — ein falscher
    Alarm. Es gibt dann nichts zu sichern.
    """
    if not CUSTOM_PATTERNS_FILE.exists():
        return
    try:
        # R15-33: ein fester .bak-Name ueberschrieb das Backup des ersten
        # Korruptionsfalls. Jetzt zeitgestempelt, damit jeder Stand erhalten
        # bleibt; der Pfad wird geloggt (sonst weiss niemand, wo er liegt).
        # Mikrosekunden, weil zwei Korruptionsfaelle in derselben Sekunde
        # sonst wieder denselben Namen bekaemen (R15-33).
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
        backup = CUSTOM_PATTERNS_FILE.with_suffix(f".json.{stamp}.bak")
        CUSTOM_PATTERNS_FILE.replace(backup)
        logger.warning("Kaputte Pattern-Datei gesichert: %s", backup)
    except OSError as exc:
        # R12 (C009): vorher ``pass``. Scheitert das Backup, bleibt die
        # kaputte Datei liegen und wird ueberschrieben — das muss sichtbar sein.
        logger.warning("Kaputte Pattern-Datei nicht gesichert (%s): %s", CUSTOM_PATTERNS_FILE, exc)


def _load_custom_patterns_raw() -> list[dict]:
    """Raw aus JSON-Datei laden (als list[dict]).

    R9-17: Nicht-UTF-8 und ein gueltiges JSON, das kein Array ist, galten
    vorher als "keine Patterns" — der naechste Save ueberschrieb die Datei
    ohne Backup. Beides wird jetzt wie eine Korruption behandelt.

    R16-10/11: zwei Loecher geschlossen.
    * Ein ``OSError`` (EACCES, EIO) ist KEINE Korruption: die Datei wurde
      weggeschoben und als leer gemeldet, der naechste Save schrieb eine frische
      Datei — der Bestand war weg. Jetzt wird ``PatternStoreCorrupt`` geworfen,
      die Datei bleibt liegen.
    * Eine Liste mit Nicht-Dict-Elementen wurde durchgereicht; erst
      ``delete_custom_pattern``/``save_custom_pattern`` starben mit
      AttributeError. Jetzt dieselbe Behandlung wie im Shared-Store.
    """
    if not CUSTOM_PATTERNS_FILE.exists():
        return []
    try:
        raw = CUSTOM_PATTERNS_FILE.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        logger.warning("Custom patterns file corrupted, starting fresh: %s", e)
        _backup_corrupt_patterns()
        return []
    except OSError as e:
        logger.warning("Custom patterns file nicht lesbar: %s", e)
        raise PatternStoreCorrupt(f"{CUSTOM_PATTERNS_FILE}: nicht lesbar ({e})") from e
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        logger.warning("Custom patterns file corrupted, starting fresh: %s", e)
        _backup_corrupt_patterns()
        return []
    if isinstance(data, list):
        bad = [i for i, item in enumerate(data) if not isinstance(item, dict)]
        if bad:
            logger.warning("Custom patterns: %d Eintrag/Eintraege sind kein Objekt",
                           len(bad))
            raise PatternStoreCorrupt(
                f"{CUSTOM_PATTERNS_FILE}: {len(bad)} Eintrag/Eintraege sind kein "
                f"Objekt (erster Index {bad[0]})"
            )
        return data
    logger.warning("Custom patterns file enthaelt kein Array (%s) — Backup angelegt",
                   type(data).__name__)
    _backup_corrupt_patterns()
    return []


def load_custom_patterns() -> list[dict]:
    """Custom Patterns laden und BugPattern-Objekte mergen.

    Returns:
        List of pattern dicts (für BugPattern.from_dict).
    """
    raw = _load_custom_patterns_raw()
    return raw


def delete_custom_pattern(pattern_id: str) -> bool:
    """Custom Pattern löschen.

    Nur Patterns mit CUSTOM_-Prefix sind löschbar.
    Entfernt auch aus In-Memory PATTERNS_BY_ID / PATTERNS_BY_CATEGORY / ALL_PATTERNS.
    """
    if not pattern_id.startswith(CUSTOM_PREFIX):
        raise ValueError(
            f"Kann Built-in Pattern {pattern_id} nicht löschen. "
            f"Nur {CUSTOM_PREFIX}XXX Patterns sind löschbar."
        )

    with _patterns_lock():
        # R9-04: unter dem Lock laden — der Stand von vorhin konnte von einem
        # parallelen Save ueberholt worden sein.
        existing = _load_custom_patterns_raw()
        before = len(existing)
        existing = [e for e in existing if e.get("pattern_id") != pattern_id]
        if len(existing) == before:
            return False  # Nicht gefunden

        _atomic_write_json(CUSTOM_PATTERNS_FILE, existing)

    # Aus In-Memory entfernen
    PATTERNS_BY_ID.pop(pattern_id, None)
    ALL_PATTERNS[:] = [
        p for p in ALL_PATTERNS if getattr(p, "pattern_id", "") != pattern_id
    ]
    for cat in list(PATTERNS_BY_CATEGORY.keys()):
        PATTERNS_BY_CATEGORY[cat] = [
            p
            for p in PATTERNS_BY_CATEGORY[cat]
            if getattr(p, "pattern_id", "") != pattern_id
        ]
    return True


def list_custom_patterns() -> list[dict]:
    """Alle Custom Patterns als Dicts zurückgeben."""
    return [
        p.to_dict() if hasattr(p, "to_dict") else p
        for p in ALL_PATTERNS
        if getattr(p, "source", "built-in") == "custom"
    ]


# ======================================================================
# Pattern Library — geladen von bughunt_patterns
# ======================================================================


def init_patterns() -> None:
    """Load all patterns from bughunt_patterns module plus custom patterns.

    Called once at plugin registration time. Populates the forward
    declarations so all core.* pattern functions work.
    After loading built-in patterns, merges any custom patterns
    from data/patterns/custom_patterns.json.
    """
    # Ensure patterns_data lazy-loaded from JSON
    try:
        from code_intel.bughunt.data.patterns_data import _ensure_loaded as _pd_load
        _pd_load()
    except ImportError:
        try:
            from bughunt.data.patterns_data import _ensure_loaded as _pd_load
            _pd_load()
        except ImportError as exc:
            # R12 (C009): vorher ``pass``. Fehlen die Pattern-Daten, laeuft der
            # Scan mit leerem Katalog — das muss im Log stehen.
            logger.warning("Pattern-Daten nicht geladen: %s", exc)

    try:
        from code_intel.bughunt import bughunt_patterns as bp2
    except ImportError:
        import bughunt_patterns as bp2  # pytest (top-level Import)

    PATTERNS_BY_ID.clear()
    PATTERNS_BY_ID.update(dict(bp2.PATTERNS_BY_ID))
    PATTERNS_BY_CATEGORY.clear()
    # R9-16: Listen kopieren. ``update`` teilte die Listenobjekte mit
    # ``bughunt_patterns`` — ein Delete/Custom-Sync mutierte damit den
    # Built-in-Index, und die ID geisterte nach einem Re-Init weiter.
    PATTERNS_BY_CATEGORY.update({cat: list(items)
                                 for cat, items in bp2.PATTERNS_BY_CATEGORY.items()})
    ALL_PATTERNS.clear()
    ALL_PATTERNS.extend(bp2.ALL_PATTERNS)

    # Merge Custom Patterns aus JSON-Datei (v0.6.0)
    try:
        custom_data = load_custom_patterns()
        for entry in custom_data:
            _sync_custom_pattern_to_memory(entry)
    except Exception as e:
        logger.debug("init_patterns: custom patterns skipped (%s)", e)


def get_pattern(pattern_id: str):
    return PATTERNS_BY_ID.get(pattern_id)


def get_patterns_by_category(category: str) -> list:
    return PATTERNS_BY_CATEGORY.get(category, [])


def get_patterns_by_ids(pattern_ids: list[str]) -> list:
    return [p for p in (get_pattern(pid) for pid in pattern_ids) if p]


def list_categories() -> list[dict]:
    return [
        {"category": cat, "count": len(patterns)}
        for cat, patterns in sorted(PATTERNS_BY_CATEGORY.items())
    ]


def list_all_patterns() -> list[dict]:
    return [p.to_dict() for p in ALL_PATTERNS]
