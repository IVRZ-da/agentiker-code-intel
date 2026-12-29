"""Bug-Hunt Persistenz — Session Speichern/Laden/Cleanup."""

import fcntl
import json
import logging
import math
import os
import re
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from .model import (
    CLOSED_FINDING_STATUSES,
    MAX_SESSIONS,
    SESSION_TTL_DAYS,
    SESSIONS_DIR,
    SEVERITY_ORDER,
    BugHuntSession,
    is_same_finding,
)

logger = logging.getLogger(__name__)

# ======================================================================
# Session Persistenz
# ======================================================================


def _ensure_dirs():
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)


def _mtime_key(path: Path) -> str:
    """Sortierschluessel fuer Sessions ohne ``started_at`` (R9-03).

    Gleiches Format wie ``started_at`` (ISO-8601 mit Offset), damit beide
    Werte in derselben Sortierung landen.
    """
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()
    except OSError:
        return ""


#: R19-A4: Zeichen, die eine Eingabe in Fehlertexten behalten darf.
_BRIEF_LIMIT = 64


def _brief(value: Any, limit: int = _BRIEF_LIMIT) -> str:
    """Eingabe fuer Fehlertexte kuerzen (R19-A4).

    Fehlertexte landen in Antworten **und** in Logzeilen. Ohne Deckel kostet
    eine 100.000-Zeichen-``session_id`` 100 KB Journal pro Fehlversuch.
    """
    text = str(value)
    if len(text) <= limit:
        return repr(text)
    return f"{text[:limit]!r}…(len={len(text)})"


# Die session_id landet im Dateinamen. Nur harmlose Zeichen zulassen, damit
# weder "../../etc/passwd" noch ein absoluter Pfad das Verzeichnis verlaesst.
_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _canonical_session_id(session_id: str) -> str:
    """Kanonische session_id (gestrippt, validiert). Raises ValueError.

    R19-A4: die Fehlermeldung trug die rohe Eingabe ungekuerzt. ``load_session``
    und ``delete_session`` loggen ``str(exc)`` — ein Aufruf mit 100.000 Zeichen
    schrieb eine 100.000-Zeichen-Logzeile pro Fehlversuch ins Journal.
    """
    sid = str(session_id or "").strip()
    if not _SESSION_ID.match(sid):
        raise ValueError(f"ungueltige session_id: {_brief(session_id)}")
    return sid


def _session_path(session_id: str) -> Path:
    """Pfad zu einer Session-Datei. Raises ValueError bei ungueltiger ID."""
    sid = _canonical_session_id(session_id)
    path = SESSIONS_DIR / f"{sid}.json"
    if path.resolve().parent != SESSIONS_DIR.resolve():
        raise ValueError(f"session_id verlaesst das Session-Verzeichnis: {session_id!r}")
    return path


def session_id_validation_error(session_id: str) -> Optional[str]:
    """Formaler Fehler der Eingabe-ID (None = formal gueltig). 0.6.167.

    Trennt eine ungueltige ID (z.B. die 70-Zeichen-Host-ID ``local-<sha256>``)
    von einer existierenden, aber unlesbaren Session-Datei. ``session_load_error``
    liefert fuer beides einen Text — die Tools meldeten die Host-ID deshalb als
    "Session unlesbar … Die Datei bleibt erhalten" und luden zum Reparieren einer
    Datei ein, die es nie gab.
    """
    try:
        _canonical_session_id(session_id)
    except ValueError as exc:
        sid = str(session_id or "").strip()
        if sid.startswith("local-"):
            return (
                f"ungueltige hunt_id: {_brief(session_id)} — das ist die "
                f"Hermes-Host-Session-ID (local-…, {len(sid)} Zeichen), keine "
                "Bug-Hunt-Session. hunt_id aus bughunt(op=start) verwenden."
            )
        if len(sid) > 64:
            return (
                f"ungueltige hunt_id: {_brief(session_id)} — hoechstens 64 Zeichen "
                "(A-Za-z0-9_-), hunt_id aus bughunt(op=start) verwenden."
            )
        return str(exc).replace("session_id", "hunt_id")
    return None


@contextmanager
def _session_lock(session_id: str, timeout: Optional[float] = None) -> Iterator[None]:
    """Exklusiver Lock je Session — serialisiert Schreibvorgaenge ueber Prozesse.

    Erwartet die *kanonische* ID: ein Lock-Name aus der rohen ID (' abc ')
    wuerde dieselbe Zieldatei unter einem anderen Lock schuetzen.
    R18-C4: mit Deadline. Vorher blockierte ein haengender Schreiber
    ``save_session`` unbegrenzt; die Pattern-Stores warten seit jeher 10 s.
    R19-C3: nach dem ``flock`` wird geprueft, ob der Pfad noch auf denselben
    Inode zeigt. ``cleanup_old_sessions`` loescht Lock-Dateien; ein Prozess, der
    die Datei zwischen ``open`` und ``flock`` geoeffnet hat, sperrt sonst einen
    namenlosen Inode, waehrend der naechste Schreiber eine neue Datei anlegt —
    zwei Halter, die sich fuer exklusiv halten.
    """
    _ensure_dirs()
    lock_path = SESSIONS_DIR / f"{session_id}.lock"
    # R20-A1: ``timeout=0`` ist der "einmal versuchen, nicht warten"-Modus
    # fuer den Cleanup (laeuft in ``session_start``).
    wait = _LOCK_TIMEOUT if timeout is None else max(0.0, float(timeout))
    deadline = time.monotonic() + wait
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)
    locked = False
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                if _lock_belongs_to_path(fd, lock_path):
                    locked = True
                    break
                # Pfad wurde ersetzt oder geloescht — Neuversuch auf der
                # aktuellen Datei, sonst schuetzt der Lock nichts.
                try:
                    os.close(fd)
                except OSError:  # pragma: no cover
                    pass
                # R21-A1: Sentinel VOR dem Reopen. Scheitert ``os.open``
                # (EMFILE/ENOMEM), schloss ``finally`` sonst die alte Nummer,
                # die in einem Prozess mit Threads laengst neu vergeben ist
                # (gemessen: 'fd 3 nach dem Fehlerpfad: GESCHLOSSEN -> Bad file
                # descriptor'). Dieselbe Klasse ist in ``_atomic_write_json``
                # mit Sentinel bereits behoben.
                fd = -1
                fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)
                # R20-A3: KEIN ``continue`` — sonst liefe dieser Zweig an
                # Deadline und sleep vorbei (Spin, Deadline unerreichbar).
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Session-Lock {session_id} nach {wait:g}s nicht erhalten"
                ) from None
            time.sleep(0.05)
        yield
    finally:
        if fd >= 0:
            if locked:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:  # pragma: no cover - fd bereits ungueltig
                    pass
            try:
                os.close(fd)
            except OSError:  # pragma: no cover
                pass


def _lock_belongs_to_path(fd: int, lock_path: Path) -> bool:
    """Gehoert der gehaltene Lock zu dem Inode, auf den der Pfad zeigt? (R19-C3)"""
    try:
        held = os.fstat(fd)
        current = os.stat(lock_path)
    except OSError:
        return False
    return (held.st_dev, held.st_ino) == (current.st_dev, current.st_ino)


#: R18-C4: Wartezeit auf den Session-Lock (wie die Pattern-Stores).
_LOCK_TIMEOUT = 10.0

#: R18-C3: verwaiste Temp-Reste werden erst nach dieser Frist entfernt.
_TMP_MAX_AGE = 3600.0


def _sweep_orphan_tmps(directory: Path, name: str) -> None:
    """Alte ``.<name>.*.tmp``-Reste wegraeumen (R18-C3).

    R17-02 hat denselben Schutz nur in ``bughunt/core/patterns.py``
    nachgeruestet; der Session-Writer — der haeufigste Write ueberhaupt —
    liess sie liegen, bis ``cleanup_old_sessions`` lief.
    """
    now = time.time()
    try:
        leftovers = list(Path(directory).glob(f".{name}.*.tmp"))
    except OSError:  # pragma: no cover - unlesbares Verzeichnis
        return
    for leftover in leftovers:
        try:
            if now - leftover.stat().st_mtime > _TMP_MAX_AGE:
                leftover.unlink(missing_ok=True)
        except OSError:  # pragma: no cover - Wettlauf mit einem Schreiber
            continue


def _create_temp_file(path: Path) -> tuple[int, str]:
    """Temp-Datei mit umask-abgeleitetem Modus anlegen (R18-C1).

    ``mkstemp`` legt hart 0600 an; damit verlor der Session-Store sowohl die
    umask (0664 bei umask 0002) als auch den Modus einer bestehenden Datei
    (0640 -> 0600). Identisch zu ``shared/patterns._create_temp_file`` (R16-07).
    """
    for _ in range(10):
        candidate = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        try:
            fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
        except FileExistsError:  # pragma: no cover - Namenskollision
            continue
        return fd, str(candidate)
    raise FileExistsError(f"kein freier Temp-Name fuer {path}")  # pragma: no cover


def _atomic_write_json(path: Path, data: Any) -> None:
    """Atomischer JSON-Write via eindeutigem Tempfile + rename.

    R18-C1: der Tempname kommt aus ``_create_temp_file`` — die umask gilt, und
    der Modus einer bestehenden Datei bleibt erhalten (vorher 0600, weil
    ``mkstemp`` hart 0600 anlegt).
    R18-C2: der fd wird auch geschlossen, wenn ``os.fdopen`` scheitert.
    R18-C3: verwaiste Temp-Reste werden vor dem Schreiben aufgeraeumt.
    Bricht der Write ab, bleibt die Zieldatei unveraendert.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _sweep_orphan_tmps(path.parent, path.name)
    try:
        existing_mode = path.stat().st_mode & 0o777
    except OSError:
        existing_mode = None
    fd, tmp_name = _create_temp_file(path)
    try:
        if existing_mode is not None:
            try:
                os.fchmod(fd, existing_mode)
            except OSError:  # pragma: no cover - exotische Dateisysteme
                pass
        # R19-A2: ``os.fdopen`` uebernimmt den Deskriptor. Die Nummer darf
        # danach nicht mehr geschlossen werden — der Kernel vergibt sie sofort
        # neu (im Normalfall an das Verzeichnis-fsync unten, in einem Prozess
        # mit weiteren Threads an einen fremden fd; der finally-close riss den
        # dann mit). Sentinel wie in ``shared/patterns.py`` (R14-22).
        try:
            fh = os.fdopen(fd, "w", encoding="utf-8")
        except OSError:
            raise  # fd bleibt gesetzt, der finally-Zweig schliesst ihn
        fd = -1  # ab hier besitzt ``fh`` den Deskriptor
        with fh:
            # R19-B5: NaN/Infinity sind kein gueltiges JSON (RFC 8259). Mit
            # dem Default allow_nan=True landete ``"line": NaN`` auf Platte
            # und jeder strikte Parser scheiterte am Report.
            json.dump(data, fh, ensure_ascii=False, indent=2, allow_nan=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
        try:
            dir_fd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            # R12 (C009): Directory-fsync ist Best-Effort. Die Datei ist per
            # os.replace bereits geschrieben; ein Fehler hier betrifft nur die
            # Dauerhaftigkeit nach einem Stromausfall, nicht den Inhalt.
            pass
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            # R12 (C009): Cleanup-Fehler darf den Originalfehler nicht ueberdecken.
            pass
        raise
    finally:
        # R19-A2: ``os.fdopen`` schliesst den fd im Erfolgsfall selbst; scheitert
        # es (EMFILE/ENOMEM), bleibt er offen und wird hier geschlossen. Der
        # Sentinel ``-1`` verhindert den zweiten close auf eine Nummer, die
        # inzwischen einem fremden Deskriptor gehoert (R18-C2 hatte nur den
        # Fehlerpfad im Blick).
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass


def _int_or_zero(value: Any) -> int:
    """Altbestand kann scan_count als String oder Unsinn enthalten.

    B-04: ``int(float('inf'))`` wirft ``OverflowError`` — der lief aus
    ``load_session``/``save_session`` und machte die Session dauerhaft
    unbenutzbar. Unendliche Werte (auch ``1e999`` aus JSON) sind 0.
    """
    try:
        if isinstance(value, float) and not math.isfinite(value):
            return 0
        return int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


#: Felder, die beim Feld-Merge aus dem Zwilling nachgezogen werden, wenn
#: der Gewinner sie leer hat (B-03).
#: S1-01: ``line``/``column``/``file`` gehoeren dazu — sonst verliert der
#: Merge die Fundstelle des reicheren Stands, und weil ``is_same_finding``
#: gleiche ``line`` verlangt, legt der naechste Scan denselben Treffer ein
#: zweites Mal an.
_MERGE_FILL_FIELDS = ("evidence", "description", "suggested_fix",
                      "line", "column", "file", "category", "pattern_id")


def _severity_rank(value: Any) -> Optional[int]:
    """Rang einer Severity nach SEVERITY_ORDER; None = nicht kanonisch."""
    return SEVERITY_ORDER.get(str(value or "").strip().upper())


def _merge_finding_fields(winner: dict, loser: dict,
                          lift_severity: bool = True) -> dict:
    """Feld-Merge zweier inhaltlich gleicher Findings (B-03).

    Vorher gewann der Platten-Eintrag als ganzes Dict: Severity-Eskalation,
    evidence, description und notes des reicheren Zwillings gingen verloren.
    Die ``id`` bleibt beim Gewinner (R7-08: sie ist dem anderen Prozess schon
    zugesagt), die Nutzdaten werden zusammengefuehrt:

    - ``severity`` hebt auf den schwereren kanonischen Wert (SEVERITY_ORDER);
      unbekannte Werte ("P4") ueberschreiben keinen bekannten Rang. Beim
      id-Merge (``lift_severity=False``) bleibt eine bewusste Triage-Herab-
      stufung erhalten — dort geht es nur um fehlende Felder.
    - leere Textfelder (evidence, description, suggested_fix) kommen aus dem
      Zwilling.
    - ``notes`` wird zusammengefuehrt statt halbiert.
    - ``updated_at`` ist das juengere; zusammengefuehrte Fremd-ids stehen in
      ``merged_from`` (Provenienz, auch fuer die Tool-Antwort ``merged``).
    """
    if not isinstance(loser, dict) or winner is loser or not loser:
        return winner
    result = dict(winner)
    changed = False
    w_rank = _severity_rank(result.get("severity"))
    l_rank = _severity_rank(loser.get("severity"))
    if lift_severity and l_rank is not None and (w_rank is None or l_rank < w_rank):
        result["severity"] = loser.get("severity")
        changed = True
    for field in _MERGE_FILL_FIELDS:
        if not result.get(field) and loser.get(field):
            result[field] = loser[field]
            changed = True
    w_notes = str(result.get("notes") or "").strip()
    l_notes = str(loser.get("notes") or "").strip()
    if l_notes and l_notes not in w_notes:
        result["notes"] = f"{w_notes}; {l_notes}" if w_notes else l_notes
        changed = True
    if str(loser.get("updated_at") or "") > str(result.get("updated_at") or ""):
        result["updated_at"] = loser["updated_at"]
        changed = True
    loser_id = loser.get("id")
    if changed and loser_id and loser_id != result.get("id"):
        merged_from = list(result.get("merged_from") or [])
        if loser_id not in merged_from:
            merged_from.append(loser_id)
        result["merged_from"] = merged_from
    return result


def _dedupe_bucket(f: dict) -> tuple:
    """Partitionsschluessel fuer die Dublettenpruefung (R19-B3).

    ``is_same_finding`` vergleicht ``file``, ``line`` und ``pattern_id`` strikt
    und behandelt ``column`` als Wildcard. Zwei Eintraege aus verschiedenen
    Zellen koennen damit nie eine Dublette sein — der Bucket ist eine **exakte**
    Partition, keine Naeherung. Vorher lief fuer jedes Finding eine lineare
    Suche ueber den ganzen Bestand (O(n^2) je Speichern, kumuliert kubisch:
    1.000 Annahmen = 76,6 s).
    """
    return (_bucket_value(f.get("file")), _bucket_value(f.get("line")),
            _bucket_value(f.get("pattern_id")))


def _bucket_value(value: Any) -> Any:
    """Hashbarer Stellvertreter fuer den Bucket-Schluessel (R20-A2).

    Skalare bleiben, wie sie sind — der Bucket muss ``is_same_finding`` exakt
    nachbilden, und ``1 == True`` gilt dort wie hier. Alles andere (Liste, Dict)
    wird kanonisch serialisiert: gleiche Werte ergeben denselben Schluessel,
    statt ``TypeError: unhashable type`` mitten in ``save_session``.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    try:
        return json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)
    except (TypeError, ValueError):  # pragma: no cover - exotische Objekte
        return repr(value)


def _dedupe_incoming(new: list[dict], prefer_ids: frozenset = frozenset()) -> list[dict]:
    """Dublettenpruefung fuer zusammengefuehrte Findings (R5-17).

    Der Merge gruppierte nur ueber ``id``. Zwei parallele Scans laden denselben
    Stand und legen fuer denselben Treffer je ein Finding mit eigener id an —
    beide ueberlebten den Merge. Hier zaehlt der Inhalt (file, line, column,
    pattern_id, Titel), und zwar nur unter offenen Eintraegen. Bei Gleichstand
    gewinnt der zuletzt aktualisierte Stand, damit eine parallele Triage nicht
    verloren geht.

    R7-08: ``prefer_ids`` sind die bereits auf der Platte liegenden Eintraege.
    Ein identischer, frisch angelegter Eintrag aus einem parallelen Prozess darf
    sie nicht verdraengen — der andere Prozess hat deren id schon an den
    Aufrufer zurueckgegeben.

    R19-B3: Kandidaten werden ueber :func:`_dedupe_bucket` vorgefiltert; der
    Inhaltsvergleich bleibt ``is_same_finding``.
    """
    merged: list[dict] = []
    buckets: dict[tuple, list[int]] = {}
    for f in new:
        if not isinstance(f, dict):
            continue
        # R21-A3: ohne ``file`` und ohne ``pattern_id`` ist ein Eintrag nie
        # eine Dublette — ``is_same_finding`` bricht in model.py:105 sofort ab.
        # Er lief trotzdem in den Bucket (None, line, None), und 2000 solche
        # Eintraege kosteten 1.999.000 Vergleiche (1,97 s), die alle False
        # liefern.
        if not f.get("file") and not f.get("pattern_id"):
            merged.append(f)
            continue
        key = _dedupe_bucket(f)
        found = -1
        for i in buckets.get(key, ()):
            if is_same_finding(merged[i], f):
                found = i
                break
        if found < 0:
            merged.append(f)
            buckets.setdefault(key, []).append(len(merged) - 1)
            continue
        kept = merged[found]
        kept_on_disk = kept.get("id") in prefer_ids
        f_on_disk = f.get("id") in prefer_ids
        if f_on_disk != kept_on_disk:
            # R7-08: der bereits gespeicherte Eintrag gewinnt die id.
            # B-03: nur die id — die Nutzdaten des Neuzugangs (Severity,
            # evidence, notes) werden in den Gewinner gemergt.
            if f_on_disk:
                merged[found] = _merge_finding_fields(f, kept)
            else:
                merged[found] = _merge_finding_fields(kept, f)
        elif str(f.get("updated_at", "")) > str(kept.get("updated_at", "")):
            merged[found] = _merge_finding_fields(f, kept)
        else:
            merged[found] = _merge_finding_fields(kept, f)
    return merged


def _merge_findings(disk: Any, new: dict) -> dict:
    """Stand auf Platte und zu speichernden Stand zusammenfuehren.

    Findings sind unabhaengige Eintraege: zwei Aufrufe, die denselben alten
    Stand geladen haben, duerfen sich nicht gegenseitig ueberschreiben
    (Last-Write-Wins). Pro id gewinnt der Eintrag mit dem neueren updated_at;
    nur auf der Platte vorhandene Findings bleiben erhalten — auch solche ohne
    id, die eine aeltere Version geschrieben hat.
    """
    disk_dict = disk if isinstance(disk, dict) else {}
    merged = dict(new)
    new_findings = [f for f in (new.get("findings") or []) if isinstance(f, dict)]

    by_id: dict[str, dict] = {}
    disk_without_id: list[dict] = []
    for f in disk_dict.get("findings") or []:
        if not isinstance(f, dict):
            continue
        if f.get("id"):
            by_id[f["id"]] = f
        else:
            disk_without_id.append(f)

    # R7-08: ids, die schon auf der Platte lagen — vor dem Einmischen der neuen.
    disk_ids = frozenset(by_id)

    without_id: list[dict] = []
    for f in new_findings:
        if not f.get("id"):
            without_id.append(f)
            continue
        old = by_id.get(f["id"])
        if old is None:
            by_id[f["id"]] = f
        elif str(f.get("updated_at", "")) >= str(old.get("updated_at", "")):
            # B-03: der neuere Eintrag gewinnt, zieht aber fehlende Schluessel
            # (evidence, description, suggested_fix, notes) aus dem alten nach.
            # Keine Severity-Eskalation: eine Triage-Herabstufung bleibt gueltig.
            by_id[f["id"]] = _merge_finding_fields(f, old, lift_severity=False)
        else:
            by_id[f["id"]] = _merge_finding_fields(old, f, lift_severity=False)

    merged["findings"] = (sorted(by_id.values(), key=lambda x: str(x.get("created_at", "")))
                          + without_id)
    seen = {json.dumps(f, sort_keys=True, ensure_ascii=False) for f in merged["findings"]}
    for f in disk_without_id:
        sig = json.dumps(f, sort_keys=True, ensure_ascii=False)
        if sig not in seen:
            merged["findings"].append(f)
            seen.add(sig)

    # R5-17: parallele Scans derselben Session erzeugen denselben Treffer mit
    # verschiedenen ids — der id-Merge liess beide stehen. Unter dem
    # Session-Lock (save_session haelt ihn) wird die Inhaltsdublette geprueft.
    # R7-08: Eintraege, die schon auf der Platte liegen, gewinnen gegen einen
    # identischen Neuzugang aus einem parallelen Prozess.
    merged["findings"] = _dedupe_incoming(merged["findings"], disk_ids)

    if "closed" in (disk_dict.get("status"), new.get("status")):
        merged["status"] = "closed"
        merged["closed_at"] = new.get("closed_at") or disk_dict.get("closed_at") or ""
    merged["scan_count"] = max(_int_or_zero(disk_dict.get("scan_count")),
                               _int_or_zero(new.get("scan_count")))
    if not merged.get("summary") and disk_dict.get("summary"):
        merged["summary"] = disk_dict["summary"]
    return merged


class SessionUnreadableError(RuntimeError):
    """Eine vorhandene Session-Datei ist unlesbar, Speichern wurde abgebrochen.

    B-05: vorher ueberschrieb ``save_session`` die kaputte Datei still mit dem
    lokalen (oft leeren) Stand — der Altbestand war danach unwiederbringlich weg.
    """


def _sanitize_nonfinite(value: Any) -> Any:
    """NaN/Infinity rekursiv zu ``None`` (R20-A4).

    ``_atomic_write_json`` schreibt mit ``allow_nan=False``, aber eine Datei aus
    der Zeit davor laedt fehlerfrei und war danach bei JEDEM Save blockiert
    (``ValueError`` ohne Feldnamen, ``session_load_error`` meldete ``None``).
    ``None`` heisst "unbekannt" und ist fuer ``line``/``column`` die richtige
    Aussage.

    R21-A5: iterativ statt rekursiv. Die alte Fassung brach bei Tiefe 32 ab und
    gab den Rest **unveraendert** zurueck — ein NaN darunter ueberlebte,
    ``clean != data`` schlug nicht an, es gab keine Warnung, und der Save war
    wieder dauerhaft blockiert.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if not isinstance(value, (dict, list)):
        return value

    root: Any = dict(value) if isinstance(value, dict) else list(value)
    stack: list[Any] = [root]
    while stack:
        node = stack.pop()
        entries = node.items() if isinstance(node, dict) else enumerate(node)
        for key, child in entries:
            if isinstance(child, float):
                if not math.isfinite(child):
                    node[key] = None
                continue
            if isinstance(child, (dict, list)):
                copy: Any = dict(child) if isinstance(child, dict) else list(child)
                node[key] = copy
                stack.append(copy)
    return root


#: Obergrenze fuer JSON-Verschachtelung. Python 3.13/CPython-Json wirft bei
#: ~1000 Ebenen RecursionError; 3.14 parst tiefe Arrays aus (Test R21-A4
#: erwartet die "zu tief"-Meldung). Vor dem Parse pruefen — schuetzt beide
#: Interpreter und kostet nur einen Zeichenscan.
_JSON_MAX_DEPTH = 200


def _json_nesting_too_deep(raw: str, limit: int = _JSON_MAX_DEPTH) -> bool:
    depth = 0
    in_str = False
    escape = False
    for ch in raw:
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "[{":
            depth += 1
            if depth > limit:
                return True
        elif ch in "]}":
            depth -= 1
    return False


def _read_payload_with_reason(path: Path) -> tuple[Optional[dict], str]:
    """Session-Datei lesen und den Grund getrennt zurueckgeben (R19-B4).

    ``_read_payload`` warf Lesefehler (EACCES, EIO) und Parse-/Encoding-Fehler
    in denselben Topf; ``session_load_error`` meldete ``chmod 000`` als
    "kein gueltiges JSON/UTF-8-Objekt" und lud zum Reparieren einer intakten
    Datei ein. Rueckgabe: ``(payload, grund)`` — ``grund`` ist nur bei
    ``payload is None`` gesetzt.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as e:
        logger.warning("Session %s nicht lesbar: %s", path.name, e)
        return None, f"{path.name} ist nicht lesbar: {e}"
    except UnicodeDecodeError as e:
        logger.warning("Session %s unlesbar: %s", path.name, e)
        return None, f"{path.name} ist kein gueltiges JSON/UTF-8-Objekt"
    if _json_nesting_too_deep(raw):
        logger.warning("Session %s ist zu tief verschachtelt", path.name)
        return None, f"{path.name} ist zu tief verschachtelt (JSON-Verschachtelung)"
    try:
        data = json.loads(raw)
        clean = _sanitize_nonfinite(data)
        if clean != data:
            logger.warning(
                "Session %s enthielt NaN/Infinity — Werte auf None gesetzt (R20-A4)",
                path.name)
            data = clean
    except RecursionError:
        logger.warning("Session %s ist zu tief verschachtelt", path.name)
        return None, f"{path.name} ist zu tief verschachtelt (JSON-Verschachtelung)"
    except json.JSONDecodeError as e:
        logger.warning("Session %s unlesbar: %s", path.name, e)
        return None, f"{path.name} ist kein gueltiges JSON/UTF-8-Objekt"
    if not isinstance(data, dict):
        logger.warning("Session %s hat keine Objektform (%s)", path.name, type(data).__name__)
        return None, f"{path.name} hat keine Objektform ({type(data).__name__})"
    return data, ""


def _read_payload(path: Path) -> Optional[dict]:
    """Session-Datei lesen — unlesbar heisst None, nie eine Ausnahme.

    R7-09: ``path.read_text`` wirft bei Nicht-UTF-8 ``UnicodeDecodeError``
    (eine ValueError-Unterklasse, die der alte ``except``-Zweig nicht fing).
    Eine einzige kaputte Datei machte Session und Tool damit dauerhaft
    unbenutzbar — auch Speichern scheiterte, weil der Merge den Altbestand las.
    """
    data, _reason = _read_payload_with_reason(path)
    return data


def _payload_defect(data: dict) -> Optional[str]:
    """Grund, warum ein geladenes Payload nicht als Session taugt (oder None).

    S1-02: Frueher wurde nur ``findings`` als Liste geprueft. Eine nicht
    hashbare ``id`` (Liste/Dict) liess danach den id-Merge in ``save_session``
    mit ``TypeError`` sterben — ohne Store-Defekt-Meldung, also ohne Grund fuer
    den Aufrufer, die Session zu reparieren. Hier faellt sie als Defekt auf,
    ``save_session`` bricht mit ``SessionUnreadableError`` ab und der Aufrufer
    sieht ``session_load_error()``.
    """
    findings = data.get("findings", [])
    if not isinstance(findings, list):
        return "'findings' ist keine Liste"
    for index, item in enumerate(findings):
        # R5-15/R7-10: Nicht-Objekt-Elemente werden beim Laden verworfen
        # (die Tools sehen sie nie), das ist kein Store-Defekt.
        if not isinstance(item, dict):
            continue
        fid = item.get("id")
        if isinstance(fid, (list, dict, set)):
            return f"'findings[{index}].id' ist nicht hashbar ({type(fid).__name__})"
    return None


def session_load_error(session_id: str) -> Optional[str]:
    """Grund, warum eine *existierende* Session nicht ladbar ist (B-05).

    ``None`` heisst: Session fehlt (dann ist "nicht gefunden" korrekt) oder sie
    ist ladbar. ``load_session`` behaelt seine Signatur ``Optional[Session]``;
    die Tools fragen den Grund hier separat ab, damit sie "Session unlesbar"
    von "nicht gefunden" unterscheiden koennen.
    """
    try:
        path = _session_path(session_id)
    except ValueError as exc:
        return str(exc)
    try:
        if not path.exists():
            return None
    except OSError as exc:  # pragma: no cover — exotische Dateisysteme
        return str(exc)
    data, reason = _read_payload_with_reason(path)
    if data is None:
        # R19-B4: den echten Grund melden (Leserechte vs. Parse-Fehler).
        return reason or f"{path.name} ist kein gueltiges JSON/UTF-8-Objekt"
    return _payload_defect(data)


def _clean_findings(payload: dict) -> dict:
    """Nur Objekt-Findings schreiben (R7-10).

    ``load_session`` verwarf None/"x"/42 schon immer; ``list_sessions`` zaehlte
    sie aber mit. Deshalb wird die Filterung jetzt auch beim Schreiben
    angewandt — beide Pfade sehen denselben Bestand.
    """
    raw = payload.get("findings")
    if not isinstance(raw, list):
        payload["findings"] = []
        return payload
    payload["findings"] = [f for f in raw if isinstance(f, dict)]
    return payload


def _apply_payload(session: BugHuntSession, payload: dict) -> BugHuntSession:
    """Gemergten Plattenstand in das Session-Objekt zurueckschreiben (R7-08).

    ``save_session`` haelt den Lock nur um Merge+Write. Der Aufrufer arbeitet
    danach mit dem Stand weiter, der tatsaechlich auf der Platte steht — nicht
    mit seinem lokalen, den ein paralleler Schreiber ueberstimmt haben kann.

    S1-03: Frueher lief jedes Top-Level-Feld durch ``setattr``. Eine Datei mit
    ``"close": ...`` verdeckte damit die Methode ``close()`` dauerhaft. Jetzt
    werden nur Attribute des Session-Objekts gesetzt; unbekannte Schluessel
    landen in ``extra`` (von dort kommen sie via ``to_dict`` auch wieder heraus).
    """
    known = set(getattr(session, "__dict__", {}) or {})
    for key, value in payload.items():
        if key == "findings":
            session.findings = [f for f in (value or []) if isinstance(f, dict)]
        elif key in known and not key.startswith("_"):
            setattr(session, key, value)
        elif key != "extra":
            extra = dict(getattr(session, "extra", None) or {})
            extra[key] = value
            session.extra = extra
    session.scan_count = _int_or_zero(session.scan_count)
    session._scan_count_base = session.scan_count
    return session


def save_session(session: BugHuntSession) -> str:
    """Session als JSON speichern (atomar, gelockt, gemergt). Returns session_id.

    R7-08: der gemergte Payload wird in ``session`` zurueckgeschrieben. Nur so
    kann der Aufrufer eine Finding-id, die er vor dem Speichern bekommen hat,
    auf den ueberlebenden Eintrag mappen.
    """
    sid = _canonical_session_id(session.session_id)
    path = _session_path(sid)
    with _session_lock(sid):
        payload = _clean_findings(session.to_dict())
        local_scan = _int_or_zero(payload.get("scan_count"))
        if path.exists():
            disk = _read_payload(path)
            if disk is None:
                # B-05: eine kaputte Datei nicht still mit dem lokalen Stand
                # ueberschreiben — der Aufrufer kann sie reparieren/retten.
                raise SessionUnreadableError(
                    f"Session {sid} existiert, ist aber unlesbar ({path}). "
                    "Speichern abgebrochen — die Datei bleibt unveraendert. "
                    "Pruefen mit session_load_error(); reparieren, die Datei "
                    "entfernen oder delete_session() und neu anlegen."
                )
            defect = _payload_defect(disk)
            if defect:
                raise SessionUnreadableError(
                    f"Session {sid} ist beschaedigt ({path}: {defect}). "
                    "Speichern abgebrochen — die Datei bleibt unveraendert."
                )
            payload = _merge_findings(disk, payload)
            # R7-08: scan_count als Delta zum geladenen Stand. Zwei
            # parallele Scans (0 → 1) schrieben sonst 1 statt 2.
            base = getattr(session, "_scan_count_base", None)
            if base is not None:
                delta = max(0, local_scan - base)
                payload["scan_count"] = _int_or_zero(disk.get("scan_count")) + delta
        _atomic_write_json(path, payload)
    _apply_payload(session, payload)
    # R9-02: ``_apply_payload`` uebernimmt den gemergten Stand (inklusive
    # ``session_id``). Der Rueckgabewert und der Pfad bleiben der Dateiname.
    session.session_id = sid
    return session.session_id


def load_session(session_id: str) -> Optional[BugHuntSession]:
    """Session von Disk laden."""
    try:
        path = _session_path(session_id)
    except ValueError as e:
        logger.warning("load_session abgelehnt: %s", e)
        return None
    if not path.exists():
        return None
    try:
        data = _read_payload(path)
        # R4-27: die Datei kam ungeprueft in from_dict. Eine Liste oder ein
        # `findings: null` warf danach AttributeError/TypeError aus dem Tool.
        if data is None:
            return None
        defect = _payload_defect(data)
        if defect:
            logger.warning("Session %s: %s", session_id, defect)
            return None
        # R5-15: Elemente ohne Objektform (None, "x", 42) kamen ungefiltert in
        # die Session; list/report/stats warfen danach AttributeError. Sie
        # werden beim Laden verworfen, nie weitergereicht.
        raw_findings = data.get("findings") or []
        clean = [f for f in raw_findings if isinstance(f, dict)]
        if len(clean) != len(raw_findings):
            logger.warning(
                "Session %s: %d ungueltige Finding-Eintraege verworfen",
                session_id, len(raw_findings) - len(clean))
            data["findings"] = clean
        # S1-06: int-ids aus Altbestand waren ueber triage unerreichbar
        # (update_finding verglich 123 == "123"). Beim Laden vereinheitlichen.
        for finding in clean:
            fid = finding.get("id")
            if fid is not None and not isinstance(fid, str):
                finding["id"] = str(fid)
        # R5-16: scan_count als String machte die Session dauerhaft
        # unscannbar ("5" + 1 → TypeError). Beim Laden normalisieren.
        data["scan_count"] = _int_or_zero(data.get("scan_count", 0))
        session = BugHuntSession.from_dict(data)
        # R9-02: die Identitaet einer Session ist der Dateiname, nicht das
        # Feld im Inhalt. Vorher gewann der Payload: eine kopierte Datei
        # ``A.json`` mit ``session_id: victim000001`` schrieb beim Speichern
        # in ``victim000001.json`` und ueberschrieb dort Projekt und Findings.
        if session.session_id != path.stem:
            logger.warning("Session %s traegt fremde session_id %r im Inhalt — "
                           "massgeblich ist der Dateiname",
                           path.stem, session.session_id)
            session.session_id = path.stem
        # R7-08: Basis fuer das scan_count-Delta beim naechsten Speichern.
        session._scan_count_base = session.scan_count
        return session
    except (json.JSONDecodeError, KeyError, UnicodeDecodeError, OSError,
            OverflowError, TypeError, ValueError) as e:
        # R7-09: UnicodeDecodeError (Nicht-UTF-8) und IO-Fehler liefen vorher
        # ungefangen aus dem Tool. B-04: OverflowError aus int(inf) ebenfalls.
        logger.warning("Failed to load session %s: %s", session_id, e)
        return None


def delete_session_with_reason(session_id: str) -> tuple[bool, Optional[str]]:
    """Session loeschen und den Grund einer Ablehnung mitliefern.

    ``delete_session`` meldet "Pfad ausserhalb des Stores" und "Datei fehlt"
    beide als ``False`` — ein Aufrufer, der das als "nichts zu loeschen"
    deutet, verschluckt die Sicherheitsablehnung. Rueckgabe ist deshalb
    ``(deleted, ablehnung)``: ``ablehnung`` ist gesetzt, wenn die ID ungueltig
    ist, das Ziel das Session-Verzeichnis verlaesst oder das Unlink scheitert.
    """
    try:
        path = _session_path(session_id)
        sid = _canonical_session_id(session_id)
    except ValueError as exc:
        logger.warning("delete_session abgelehnt: %s", exc)
        return False, str(exc)
    try:
        # R9-13: unter demselben Lock wie ``save_session``. Ohne ihn war
        # "geloescht" keine Zusage: ein Schreiber im Lock legte die Datei per
        # ``os.replace`` wieder an (inklusive des gerade geschriebenen Stands).
        with _session_lock(sid):
            path.unlink()
    except FileNotFoundError:
        return False, None
    except OSError as exc:
        logger.warning("delete_session fehlgeschlagen: %s", exc)
        return False, f"Datei nicht loeschbar: {exc}"
    return True, None


def delete_session(session_id: str) -> bool:
    """Session von Disk loeschen.

    Die ``.lock``-Datei bleibt absichtlich liegen: sie zu entfernen, waehrend
    ein anderer Prozess sie haelt, entkoppelt Inode und Namen — ein spaeterer
    Schreiber sperrt dann einen neuen Inode und laeuft parallel zum Halter.
    """
    deleted, _ = delete_session_with_reason(session_id)
    return deleted


def list_sessions(include_broken: bool = False) -> list[dict]:
    """Alle Sessions auflisten (neueste zuerst).

    ``include_broken`` meldet unlesbare Dateien mit ``loadable: False`` und
    ``reason`` statt sie zu ueberspringen (Default bleibt ueberspringen).
    """
    _ensure_dirs()
    entries: list[tuple[str, dict]] = []
    for f in SESSIONS_DIR.glob("*.json"):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            raw_findings = data.get("findings") or []
            # R7-10: load_session verwirft Nicht-Objekte (None/"x"/42), diese
            # Liste zaehlte sie mit. Beide Pfade muessen denselben Bestand
            # zeigen, sonst nennt list 7 und stats 5.
            valid_findings = [f for f in raw_findings if isinstance(f, dict)] \
                if isinstance(raw_findings, list) else []
            started = str(data.get("started_at") or "")
            entries.append((started or _mtime_key(f), {
                # R9-02: der Dateiname ist die Identitaet. ``data["session_id"]``
                # konnte fehlen (leere ID) oder auf eine fremde Datei zeigen.
                "session_id": f.stem,
                "project": data.get("project", ""),
                "scope": data.get("scope", ""),
                "status": data.get("status", ""),
                "findings_count": len(valid_findings),
                "started_at": started,
                "closed_at": data.get("closed_at", ""),
                "loadable": True,
            }))
        except Exception as e:
            logger.warning("Failed to load session %s: %s", f.name, e)
            # Review-Nit (0.6.33): eine unlesbare Datei still zu ueberspringen
            # machte sie unauffindbar — `op=delete` war nur mit bereits
            # bekannter ID erreichbar. Auf Wunsch (``include_broken``) wird
            # sie mit Grund gemeldet; der Default bleibt „ueberspringen".
            if include_broken:
                entries.append((_mtime_key(f), {
                    "session_id": f.stem,
                    "project": "",
                    "scope": "",
                    "status": "unreadable",
                    "findings_count": 0,
                    "started_at": "",
                    "closed_at": "",
                    "loadable": False,
                    "reason": str(e),
                }))
            continue
    # R9-03: nach Zeit sortieren, nicht nach Dateiname. Die IDs sind
    # ``uuid4()[:12]`` — ihre alphabetische Ordnung ist zufaellig, und
    # ``history(limit=1)`` lieferte deshalb eine beliebige Session.
    entries.sort(key=lambda item: item[0], reverse=True)
    return [entry for _, entry in entries]


# ======================================================================
# Path Validation
# ======================================================================

_TRAVERSAL = re.compile(r"(?:^|/|\\)\.{2,}(?:/|\\)|%2e%2e", re.I)
_INVALID_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def validate_path(path: str, allowed_base: Optional[Path] = None) -> Optional[str]:
    """Returns error string or None if valid.

    Args:
        path: The path string to validate.
        allowed_base: Optional base directory. If set, the resolved path
                      must be within this directory (catches symlink bypasses).
    """
    if not path or not isinstance(path, str):
        return "Path is empty or not a string"
    if len(path) > 4096:
        return f"Path too long ({len(path)} chars, max 4096)"
    if _INVALID_CHARS.search(path):
        return "Path contains control characters or null bytes"
    if _TRAVERSAL.search(path):
        return "Path traversal detected"
    # Resolve to catch symlink-based and encoding-based traversal bypasses
    try:
        resolved = Path(path).resolve()
    except (OSError, ValueError):
        return "Path cannot be resolved"
    if allowed_base is not None:
        try:
            resolved.relative_to(Path(allowed_base).resolve())
        except ValueError:
            return "Path traversal detected (outside allowed directory)"
    return None  # path is valid


# ======================================================================
# Session Cleanup — verhindert Datenmüll
# ======================================================================


def _stat_mtime(path: Path) -> Optional[float]:
    """mtime oder ``None`` (R19-C1).

    Zwischen ``glob()`` und ``stat()`` kann ein Eintrag verschwinden (paralleles
    ``delete``, baumelnder Symlink). Vorher warf ``sorted(key=...stat()...)``
    dann ``FileNotFoundError`` und der **ganze** Cleanup-Lauf brach ab — inklusive
    Temp-Sweep.
    """
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def _sessions_by_mtime() -> list[tuple[Path, float]]:
    """Session-Dateien nach mtime, unlesbare Eintraege uebersprungen (R19-C1)."""
    pairs = ((f, _stat_mtime(f)) for f in SESSIONS_DIR.glob("*.json"))
    return sorted(((f, m) for f, m in pairs if m is not None),
                  key=lambda pair: pair[1], reverse=True)


def _remove_session_file(path: Path,
                         expected_mtime: Optional[float] = None) -> bool:
    """Session-Datei samt Lock **unter dem Session-Lock** entfernen (R19-C2/C3).

    ``delete_session`` lockt seit R9-13; der Cleanup lief am Lock vorbei und
    nahm einem aktiven Halter die Datei weg. Der ``unlink`` der Lock-Datei
    passiert ebenfalls im gehaltenen Lock: der eigene fd haelt den Inode, ein
    spaeterer Schreiber erkennt die Ersetzung ueber ``_lock_belongs_to_path``
    und sperrt neu, statt auf einem namenlosen Inode zu landen.
    """
    lock_path = path.with_suffix(".lock")
    try:
        # R20-A1: ``timeout=0`` — der Cleanup laeuft in ``session_start`` und
        # darf dort nicht ``_LOCK_TIMEOUT`` pro belegter Alt-Session absitzen
        # (gemessen 10 s je Halter, seriell).
        with _session_lock(path.stem, timeout=0):
            # R20-A7: die Kandidatur wurde VOR dem Lock anhand der mtime
            # ausgewaehlt. Hat ein paralleler Writer die Datei in der
            # Zwischenzeit geschrieben, ist sie nicht mehr alt — nicht loeschen.
            if expected_mtime is not None:
                current = _stat_mtime(path)
                # R21-A6: ist die Datei schon weg, gibt es nichts zu
                # ueberspringen — die alte Zeile meldete "zwischenzeitlich
                # geschrieben", obwohl niemand geschrieben hatte.
                if current is None:
                    logger.debug("Session %s war beim Cleanup bereits entfernt",
                                 path.name)
                    return False
                if current != expected_mtime:
                    logger.info(
                        "Session %s wurde zwischenzeitlich geschrieben — Cleanup "
                        "ueberspringt sie", path.name)
                    return False
            path.unlink()
            try:
                lock_path.unlink()
            except OSError:  # pragma: no cover - Lock war schon weg
                pass
        return True
    except (TimeoutError, OSError) as exc:
        # R12 (C009): vorher ``pass`` — die Datei blieb ohne Hinweis liegen.
        logger.warning("Session-Datei nicht geloescht (%s): %s", path.name, exc)
        return False


def _session_has_open_findings(path: Path) -> bool:
    """True, wenn die Session-Datei offene Findings traegt (oder unlesbar ist).

    Der Aufraeumer darf keine Arbeit wegwerfen: eine Session mit unerledigten
    Findings bleibt stehen, auch wenn sie alt oder ueberzaehlig ist. Eine
    kaputte Datei wird ebenfalls geschont — sie ist ueber ``op=delete`` gezielt
    entfernbar, nicht durch einen Count-Sweep.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    if not isinstance(data, dict):
        return False
    findings = data.get("findings")
    if not isinstance(findings, list):
        return False
    for finding in findings:
        if not isinstance(finding, dict):
            continue
        if str(finding.get("status") or "open") not in CLOSED_FINDING_STATUSES:
            return True
    return False


def cleanup_old_sessions(max_sessions: int = MAX_SESSIONS,
                         max_age_days: int = SESSION_TTL_DAYS,
                         report: Optional[dict] = None) -> int:
    """Remove old session files beyond limits.

    Sessions mit offenen Findings und unlesbare Dateien werden nie
    aufgeraeumt — weder per Alter noch per Anzahl. ``report`` (optional)
    sammelt die IDs: ``{"deleted": [...], "protected": [...]}``.

    Args:
        max_sessions: Maximum session files to keep (newest first).
        max_age_days: Maximum age in days for any session file.
        report: Optionales dict, das die geloeschten und geschuetzten IDs erhaelt.

    Returns:
        Number of deleted session files — Temp-Reste werden nicht
        mitgezaehlt (R21-A2: vorher meldete der Rueckgabewert 3 Sessions + 2
        Temp-Reste als 5 geloeschte Sessions).
    """
    _ensure_dirs()
    before = len(list(SESSIONS_DIR.glob("*.json")))
    now = time.time()
    cutoff = now - (max_age_days * 86400)
    deleted = 0
    tmp_removed = 0
    deleted_ids: list[str] = []
    protected: list[str] = []

    def _remove(f: Path, mtime: float) -> bool:
        if _session_has_open_findings(f):
            protected.append(f.stem)
            return False
        if _remove_session_file(f, mtime):
            deleted_ids.append(f.stem)
            return True
        return False

    # Remove by age
    for f, mtime in _sessions_by_mtime():
        if mtime < cutoff and _remove(f, mtime):
            deleted += 1

    # Remove by count (keep newest max_sessions)
    for f, _mtime in _sessions_by_mtime()[max_sessions:]:
        if _remove(f, _mtime):
            deleted += 1

    # S1-04: verwaiste mkstemp-Reste. Sie entstehen, wenn ein Prozess zwischen
    # mkstemp und os.replace stirbt; _atomic_write_json raeumt nur im
    # except-Zweig auf. Aelter als eine Stunde = kein laufender Write.
    stale = now - 3600
    for tmp in SESSIONS_DIR.glob(".*.tmp"):
        tmp_mtime = _stat_mtime(tmp)
        if tmp_mtime is None:
            continue
        if tmp_mtime < stale:
            try:
                tmp.unlink()
                tmp_removed += 1
            except OSError as exc:
                # R12 (C009): vorher ``pass`` — verwaister mkstemp-Rest blieb ohne Hinweis.
                logger.warning("Verwaisten Temp-Rest nicht geloescht (%s): %s", tmp.name, exc)

    after = len(list(SESSIONS_DIR.glob("*.json")))
    if report is not None:
        report["deleted"] = deleted_ids
        report["protected"] = protected
    if deleted or tmp_removed:
        logger.debug("cleanup_old_sessions: %d Session(s), %d Temp-Rest(e) entfernt "
                     "(%d \u2192 %d)", deleted, tmp_removed, before, after)
    if protected:
        logger.info("cleanup_old_sessions: %d Session(s) mit offenen Findings geschont",
                    len(protected))
    return deleted
