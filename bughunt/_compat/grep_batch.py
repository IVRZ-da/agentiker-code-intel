"""Ein grep fuer viele Patterns.

Der Scan-Runner startete bisher pro Pattern einen eigenen ``grep``-Prozess ueber
das gesamte Projekt — bei 32 grep-Patterns also 32 vollstaendige Dateibaum-
Durchlaeufe. Diese Datei gruppiert Patterns nach ihrem ``--include``-Glob, baut
eine Alternation und laesst grep **einmal pro Gruppe** laufen; die Zuordnung
Treffer→Pattern passiert danach in Python.

Damit gibt es genau eine grep-Implementierung, die sowohl BugHunt als auch die
Analysis-Pattern nutzen.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import time
from functools import lru_cache

from code_intel.bughunt._compat.scan_paths import (
    build_exclude_flags,
    is_excluded_dir,
    is_excluded_file,
)

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 60
#: Ab dieser Laenge wird die Alternation aufgeteilt (ARG_MAX und Lesbarkeit).
#: R14-26: Gesamtbudget eines Laufs als Vielfaches des Einzel-Timeouts.
#: Vorher galt das Zeitlimit nur je Aufruf (n Chunks x 60 s).
_TOTAL_BUDGET_FACTOR = 4
MAX_PATTERN_CHARS = 6000


def build_include_flags(file_glob: str) -> tuple[str, ...]:
    """Uebersetzt ``**/*.{ts,tsx}`` in grep-``--include``-Flags.

    ``--include`` matcht gegen den **Basisnamen**, nicht gegen den Pfad. Ein
    Glob mit Verzeichnisanteil (``**/admin/**/*.tsx``) ergab deshalb
    ``--include admin/*.tsx`` und traf nie eine Datei. Hier bleibt nur der
    Basisname; der Verzeichnisanteil wird nach dem Lauf per ``_glob_match``
    geprueft.
    """
    if not file_glob:
        return ()

    base = file_glob.replace("**/", "").rsplit("/", 1)[-1]
    if not base or base in ("*", "**"):
        return ()
    if "{" in base and "}" in base:
        prefix, rest = base.split("{", 1)
        extensions = rest.split("}", 1)[0].split(",")
        flags: list[str] = []
        for ext in extensions:
            ext = ext.strip()
            if ext:
                flags.extend(["--include", f"{prefix}{ext}"])
        return tuple(flags)

    return ("--include", base)


@lru_cache(maxsize=256)
def _glob_regex(glob: str) -> re.Pattern[str]:
    """Glob → Regex, mit gitignore-Semantik fuer Pfade.

    Ein Muster **ohne** ``/`` matcht gegen den Basisnamen auf jeder Ebene
    (``*.py`` trifft ``a.py`` und ``src/deep/a.py``), ein Muster **mit** ``/``
    ist relativ zur Wurzel verankert (``src/*.py`` trifft nur direkt in
    ``src/``). Ein fuehrender ``/`` verankert ebenfalls (``/a.py`` = nur oben).
    Das ist dieselbe Regel, die ``grep --include`` (Basename) und
    ``gitignore`` verwenden; vorher traf ``*.py`` nur die oberste Ebene,
    obwohl der Vorfilter rekursiv lieferte — die Treffer wurden nach dem Lauf
    verworfen.

    ``**`` matcht beliebig tief, ``*`` nur innerhalb eines Segments.
    """
    # "./a.py" ist (wie in gitignore) wurzelverankert, nicht "irgendwo".
    anchored = glob.startswith(("./", "/"))
    if glob.startswith("./"):
        glob = glob[2:]
    glob = glob.lstrip("/")
    anchored = anchored or "/" in glob

    out: list[str] = []
    i = 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        elif glob[i] == "?":
            out.append("[^/]")
            i += 1
        elif glob[i] == "[":
            end = glob.find("]", i + 1)
            if end == -1:
                out.append(re.escape("["))
                i += 1
            else:
                body = glob[i + 1:end]
                # Ein "-" am Anfang/Ende ist literal; "!" negiert (fnmatch-Stil).
                negate = body.startswith("!")
                if negate:
                    body = body[1:]
                body = body.replace("\\", "\\\\")
                out.append("[" + ("^" if negate else "") + body + "]")
                i = end + 1
        elif glob[i] == "{":
            end = glob.find("}", i)
            if end == -1:
                out.append(re.escape(glob[i]))
                i += 1
            else:
                alternatives = glob[i + 1:end].split(",")
                out.append("(?:" + "|".join(re.escape(a.strip()) for a in alternatives) + ")")
                i = end + 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    prefix = "" if anchored else "(?:.*/)?"
    return re.compile("^" + prefix + "".join(out) + "$")


def _glob_is_valid(glob: str) -> bool:
    """True, wenn ``[``/``{`` im Glob geschlossen sind **und** er kompiliert.

    ``[a-`` ist kein Filter, sondern ein Tippfehler: der Glob wurde bisher zum
    Literal escaped und traf nie eine Datei — der Lauf meldete ``0 Treffer``
    ohne Status. Unvollstaendige Globs werden jetzt ignoriert und als
    ``invalid_glob`` gemeldet, statt die Trefferliste still zu leeren.

    R9-01/R9-19: Die Klammer-Bilanz allein reicht nicht. ``[]`` ist bilanzlos
    gueltig, ``[z-a]`` ebenso — beide werfen erst beim Uebersetzen einen
    ``re.error``, und der riss bisher den ganzen Scan ab. Deshalb wird hier
    derselbe Weg gegangen wie spaeter beim Filtern (``_glob_regex``).
    """
    depth_sq = depth_br = 0
    for char in glob:
        if char == "[":
            depth_sq += 1
        elif char == "]":
            depth_sq = max(0, depth_sq - 1)
        elif char == "{":
            depth_br += 1
        elif char == "}":
            depth_br = max(0, depth_br - 1)
    if depth_sq != 0 or depth_br != 0:
        return False
    try:
        _glob_regex(glob)
    except re.error:
        return False
    return True


#: Rang der Statuswerte, hoeher gewinnt (R9-19). ``invalid_glob`` beschreibt
#: die Konfiguration des Laufs, nicht seine Vollstaendigkeit — er darf von
#: ``partial``/``timeout`` nicht ueberschrieben werden (Vertrag R5-10).
_STATUS_PRECEDENCE: dict[str, int] = {
    "invalid_glob": 100,
    "missing_path": 95,
    "unreadable": 95,
    "invalid_pattern": 90,
    "error": 80,
    "timeout": 70,
    "partial": 60,
}


def _set_status(status: dict[str, str] | None, pattern_id: str, value: str) -> None:
    """Status setzen, ohne einen aussagekraeftigeren zu ueberschreiben."""
    if status is None:
        return
    current = status.get(pattern_id)
    if current and _STATUS_PRECEDENCE.get(current, 50) > _STATUS_PRECEDENCE.get(value, 50):
        return
    status[pattern_id] = value


def _glob_match(path: str, root: str, glob: str) -> bool:
    """True, wenn ``path`` (relativ zu ``root``) dem Glob entspricht."""
    if not glob:
        return True
    try:
        rel = os.path.relpath(path, root)
    except ValueError:  # anderes Laufwerk
        rel = path
    rel = rel.replace(os.sep, "/")
    if rel.startswith("./"):
        rel = rel[2:]
    if rel == ".." or rel.startswith("../"):
        # Ausserhalb der Projektwurzel: ein Basename-Glob wuerde hier sonst
        # fremde Pfade akzeptieren.
        return False
    try:
        regex = _glob_regex(glob)
    except re.error:
        # R9-01: ein Glob, den ``_glob_is_valid`` nicht kennt (Aufruf ueber
        # ``_glob_match`` direkt), darf den Lauf nicht toeten. Kein Filter ist
        # die dokumentierte Bedeutung von ``invalid_glob`` — Treffer behalten.
        logger.warning("Glob %r ist kein gueltiger Filter — ignoriert", glob)
        return True
    return regex.match(rel) is not None


_GREP_LINE = re.compile(r"^(?P<file>.+?):(?P<line>\d+):(?P<content>.*)$")
#: Rest nach dem NUL-Trenner von ``grep -Z``: ``zeile:inhalt``.
_GREP_LINE_NUL = re.compile(r"^(?P<line>\d+):(?P<content>.*)$")


def _parse_grep_line(line: str) -> dict | None:
    """``pfad:zeile:inhalt`` → dict. Seit C-05 auch ``pfad\\0zeile:inhalt``.

    RowBox statt ``split(":")``: Pfade duerfen Doppelpunkte enthalten, und der
    Inhalt auch — nur die erste ``:zahl:``-Folge trennt.

    C-05: Diese Heuristik ist bei ``a:1:b.txt:1:x`` mehrdeutig (``file="a"``,
    ``line=1``) — sie bleibt nur der Rueckfall fuer grep ohne ``-Z``. Der
    Normalfall laeuft mit ``-Z``: grep setzt ein NUL nach dem Dateinamen, die
    Zerlegung ist dann eindeutig.

    ``_raw`` ist der ungekuerzte, ungestrippte Inhalt: gematcht wird gegen ihn
    (sonst gehen Treffer hinter Spalte 300 und Whitespace-Anker verloren),
    ausgeliefert wird nur ``match`` (gestrippt, 300 Zeichen).
    """
    if "\0" in line:
        name, _, rest = line.partition("\0")
        match = _GREP_LINE_NUL.match(rest)
        if not name or match is None:
            return None
    else:
        match = _GREP_LINE.match(line)
        if match is None:
            return None
        name = match.group("file")
    content = match.group("content")
    return {
        "file": name,
        "line": int(match.group("line")),
        "match": content.strip()[:300],
        "_raw": content,
    }


#: ERE-Konstrukte, die Python-``re`` anders liest als ``grep -E`` (R4-18, R5-09/46).
#: Jeder Marker wurde einzeln gegen GNU grep 3.11 mit einem echten Teststring
#: geprueft (``printf '%s' "$s" | grep -E "$muster"``) und nur aufgenommen, wenn
#: sich grep und ``re`` unterscheiden:
#:
#:   ``\d`` / ``\D``    grep liest das Literal (``d``/``D``), ``re`` die Zeichenklasse
#:                      (``\d`` traf "d", aber nicht "3")
#:   ``\<`` / ``\>``    GNU-Wortgrenzen; ``re`` kennt sie nicht und liest ``\<`` literal
#:   ``[[:``            POSIX-Klasse; ``re`` liest sie als Literale (``a[[:space:]]b``
#:                      traf "a b" in grep, nicht in ``re``)
#:   ``\p{`` / ``\P{``  ``re`` wirft ``bad escape`` — der Literal-Fallback wuerde
#:                      danach gegen Backslash-Zeichen matchen
#:   ``\z``             dito (``re`` wirft ``bad escape``); grep liest literales ``z``
#:   ``\A`` / ``\Z``    grep liest literales ``A``/``Z``, ``re`` Anker — der
#:                      Nachfilter erfand dort Treffer, die grep nie findet (R5-46)
#:   ``\x`` / ``\u``    (C-03) grep liest ``\x41`` literal als ``x41``, ``re``
#:                      als Zeichen ``A`` — grep traf ``x41 hexlit``, der
#:                      Nachfilter warf die Zeile weg (0 Treffer, kein Status)
#:
#: Bewusst wieder enthalten: ``\s``/``\S`` (R7-30). Sie stimmen gegen ASCII-
#: Leerraum ueberein, aber ``re`` kennt zusaetzlich Unicode-Leerraum (NBSP
#: U+00A0) — der Chunk-Nachfilter erfand dort Treffer, die grep nie findet.
#: Der Preis ist der Einzellauf dieser Muster (R5-09 hatte sie aus
#: Performance-Gruenden entfernt); Korrektheit geht vor 27 Subprozessen.
_ERE_ONLY_MARKERS = ("[[", "\\d", "\\D", "\\s", "\\S", "\\<", "\\>", "\\p{", "\\P{",
                     "\\z", "\\A", "\\Z", "\\x", "\\u")


def _ere_only(query: str) -> bool:
    """True, wenn das Muster nicht gefahrlos als Python-``re`` nachgefiltert wird.

    ``grep -E`` kennt POSIX-Klassen (``[[:space:]]``) und liest ``\\d`` als
    Literal, ``re`` als Zeichenklasse; umgekehrt sind ``\\A``/``\\Z`` in grep
    Literale und in ``re`` Anker. Die Zuordnung im gemeinsamen Chunk-Lauf
    vergleicht die Zeile mit ``re`` — bei Abweichung entstehen Falschtreffer
    oder stille Verluste. Solche Muster laufen einzeln (Belege an
    ``_ERE_ONLY_MARKERS``).
    """
    return any(marker in query for marker in _ERE_ONLY_MARKERS)


def _is_pcre(query: str) -> bool:
    """True, wenn das Muster PCRE-Konstrukte enthaelt, die grep nicht kennt (C-04).

    ``(?i)``, ``(?=…)``, ``(?!…)``, ``(?P<…>)`` kompilieren in Python-``re``,
    ``grep -E`` liest sie dagegen literal (rc=1 mit Warnung "? am Anfang des
    Ausdrucks") — der Lauf lieferte 0 Treffer ohne Status. Dieselbe Erkennung
    benutzt ``bughunt_scanrunner`` (``"(?" in scan_query``) vor dem grep-Lauf;
    hier laeuft das Muster stattdessen ueber ``regex_batch``.

    Auch ein escaped ``\\(\\?`` oder ein ``[?(]``-Zeichenpaar landen dadurch in
    der Python-Engine — dort bedeuten sie dasselbe, es kostet nur einen
    anderen Pfad, keine falsche Antwort.
    """
    return "(?" in query


def _chunks(patterns: list[dict], limit: int = MAX_PATTERN_CHARS) -> list[list[dict]]:
    """Teilt Patterns so auf, dass die Alternation handhabbar bleibt."""
    groups: list[list[dict]] = []
    current: list[dict] = []
    size = 0
    for pattern in patterns:
        length = len(pattern["scan_query"]) + 5
        if current and size + length > limit:
            groups.append(current)
            current, size = [], 0
        current.append(pattern)
        size += length
    if current:
        groups.append(current)
    return groups


def _ere_is_valid(query: str, timeout: int) -> bool:
    """True, wenn ``grep -E`` das Muster kompiliert (Sprache egal: /dev/null).

    R7-07: stderr-Meldungen sind lokalisiert (deutsch: "Ungültiger regulärer
    Ausdruck"). Ein Textvergleich erkennt den Syntaxfehler deshalb nur auf
    englischen Systemen. Der Mini-Lauf gegen /dev/null antwortet sprachunabhaengig:
    rc=1 = Muster gueltig, rc=2 = Syntaxfehler.
    """
    try:
        proc = subprocess.run(["grep", "-E", "-e", query, "/dev/null"],
                              capture_output=True, timeout=min(timeout, 10))
    except (OSError, subprocess.SubprocessError):
        return True
    return proc.returncode in (0, 1)


#: ``grep: <pfad>: <text>`` — das Format ist stabil, der Text ist lokalisiert
#: (deutsch "Keine Berechtigung", englisch "Permission denied"). Ausgewertet
#: wird deshalb nur der Pfad, nie die Meldung.
_GREP_STDERR_PREFIX = "grep: "


def _unreadable_paths(stderr: str) -> list[str]:
    """Pfade aus grep-stderr, die **existieren**, aber nicht gelesen wurden.

    C-01/C-02 (0.6.30): ``rc=2`` heisst nur "grep hatte ein Problem", nicht
    "alles wurde gescannt". Sprachneutral unterscheidbar ist der Grund ueber
    die in stderr genannten Pfade:

    * Pfad **existiert** (Rechte, E/A-Fehler) → der Lauf ist unvollstaendig,
      der Aufrufer bekommt ``status="partial"``.
    * Pfad **existiert nicht** (haengender Symlink, Symlink-Loop) → R7-07:
      das ist kein Fehler, ``status`` bleibt leer.

    ``os.path.exists`` folgt Symlinks — ein haengender Link liefert hier
    ``False`` und wird damit (wie in R7-07 gefordert) nicht als Lesefehler
    gewertet. Rechte werden nicht geprueft: ``exists`` braucht nur ``x`` auf
    den Elternverzeichnissen, eine chmod-000-Datei/-Verzeichnis existiert.
    """
    if not stderr:
        return []
    found: list[str] = []
    for raw in stderr.splitlines():
        line = raw.strip()
        if not line.startswith(_GREP_STDERR_PREFIX):
            continue
        rest = line[len(_GREP_STDERR_PREFIX):]
        if rest.startswith("warning:"):
            # grep-Warnungen (z.B. "stray \\ before") sind keine Lesefehler.
            continue
        # Von rechts trennen: der Pfad darf ": " enthalten, die Meldung nicht.
        path, sep, _text = rest.rpartition(": ")
        if not sep or not path:
            continue
        if os.path.exists(path):
            found.append(path)
    return found


_SCAN_UNREADABLE_CACHE: dict[str, list[tuple[str, bool]]] = {}


def _scan_unreadable(root: str) -> list[tuple[str, bool]]:
    """Unlesbare Pfade unter ``root`` vor dem Lauf einsammeln (R4, 0.6.33).

    ``_unreadable_paths`` liest stderr — das haengt am Textformat einer
    bestimmten grep-Version und Sprache. Deterministisch ist die Vorab-Pruefung
    der Eingabepfade: was hier nicht lesbar ist, ist eine bekannte Luecke,
    unabhaengig davon, ob grep es meldet.

    Rueckgabe: ``[(pfad, ist_verzeichnis), …]``. Ein Verzeichnis gilt als
    Luecke, wenn ``os.scandir`` scheitert (Recht fehlt, E/A-Fehler) — seine
    Inhalte sind dann unbekannt. Eine Datei gilt als Luecke, wenn
    ``os.access(..., os.R_OK)`` ``False`` liefert. Symlinks werden **nicht**
    verfolgt: ein haengender Link bleibt wie bisher statuslos (R7-07).

    M4 (0.6.33): Der Walk laeuft **einmal je ``grep_batch``-Aufruf**, nicht
    einmal je Glob-Gruppe. Auf ``/home/jo/dev`` kostete die Wiederholung bei
    11 echten Glob-Gruppen ~1,1 s pro Scan. Der Cache wird von
    :func:`clear_scan_cache` am Anfang jedes Aufrufs geleert.
    """
    cached = _SCAN_UNREADABLE_CACHE.get(root)
    if cached is not None:
        return cached
    gaps: list[tuple[str, bool]] = []
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            if current != root:
                gaps.append((current, True))
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    # R9-20: grep ueberspringt diese Verzeichnisse per
                    # ``--exclude-dir``. Was grep nie oeffnet, darf hier keine
                    # Luecke erzeugen — sonst meldet jeder Lauf in einem
                    # Projekt mit node_modules dauerhaft ``partial``.
                    if is_excluded_dir(entry.name):
                        continue
                    stack.append(entry.path)
                elif entry.is_file(follow_symlinks=False):
                    # R9-20: dito fuer ``--exclude`` (*.min.js, Lockfiles, ...).
                    if is_excluded_file(entry.name):
                        continue
                    if not os.access(entry.path, os.R_OK):
                        gaps.append((entry.path, False))
            except OSError:
                gaps.append((entry.path, False))
    _SCAN_UNREADABLE_CACHE[root] = gaps
    return gaps


def clear_scan_cache() -> None:
    """Walk-Ergebnis der Vorab-Pruefung verwerfen (Beginn eines neuen Laufs)."""
    _SCAN_UNREADABLE_CACHE.clear()


def _unreadable_targets(root: str, globs: tuple[str, ...]) -> list[str]:
    """Pfade aus :func:`_scan_unreadable`, die ein Lauf mit ``globs`` trifft.

    ``grep --include`` wendet den Filter **vor** dem Oeffnen an: eine
    unlesbare Datei mit nicht passender Endung war fuer grep nie ein Fehler.
    Die Vorab-Pruefung darf deshalb nicht breiter sein als der Lauf, sonst
    entstuende ein Dauer-``partial`` fuer jede fremde, gesperrte Datei.
    Verzeichnisse zaehlen immer — ihr Inhalt ist unbekannt.
    """
    compact = tuple(g for g in globs if g)
    out: list[str] = []
    for path, is_dir in _scan_unreadable(root):
        if is_dir or not compact:
            out.append(path)
            continue
        if any(_glob_match(path, root, glob) for glob in compact):
            out.append(path)
    return out


def _null_flag_index(cmd: list[str]) -> int:
    """Index des grep-Flags, das ``Z`` enthaelt (``-RnIEHZ``), sonst ``-1``.

    Nur Flags **vor** ``-e`` zaehlen: ein Muster, das selbst wie ``-Z``
    aussieht, steht dahinter und ist keine Option (C15).
    """
    try:
        end = cmd.index("-e")
    except ValueError:
        end = len(cmd)
    for index, arg in enumerate(cmd[:end]):
        if arg.startswith("-") and not arg.startswith("--") and "Z" in arg[1:]:
            return index
    return -1


def _without_null_flag(cmd: list[str]) -> list[str]:
    """Kopie des Kommandos ohne ``Z`` im Flag (Rueckfall ohne ``grep -Z``)."""
    index = _null_flag_index(cmd)
    if index < 0:
        return list(cmd)
    out = list(cmd)
    out[index] = out[index].replace("Z", "", 1)
    return out


def _split_grep_records(stdout: str) -> list[str]:
    """Zerlegt die grep-Ausgabe NUL-bewusst in Treffer-Records.

    ``grep -Z`` setzt ein NUL nach dem Dateinamen, Records bleiben durch
    ``\\n`` getrennt. ``str.splitlines()`` zerschneidet aber einen Dateinamen,
    der selbst ein ``\\n`` enthaelt: der Treffer ging dann verloren oder
    landete unter einem Phantompfad (R11/S2-01). Hier wird erst am NUL
    geschnitten, das Record-Ende ist das naechste ``\\n`` danach.

    Laeuft ohne NUL (grep ohne ``-Z``) wie bisher ueber ``splitlines()``.
    """
    if not stdout:
        return []
    if "\0" not in stdout:
        return stdout.splitlines()

    records: list[str] = []
    pos = 0
    while pos < len(stdout):
        nul = stdout.find("\0", pos)
        if nul < 0:
            rest = stdout[pos:]
            if rest.strip():
                records.append(rest)
            break
        nl = stdout.find("\n", nul + 1)
        if nl < 0:
            records.append(stdout[pos:])
            break
        records.append(stdout[pos:nl])
        pos = nl + 1
    return records


def _run_grep(cmd: list[str], timeout: int,
              queries: list[str] | None = None,
              fixed_string: bool = False,
              null_retry: bool = True) -> tuple[list[str] | None, str]:
    """Fuehrt grep aus → ``(zeilen, grund)``.

    ``zeilen is None`` bedeutet: grep hat den Ausdruck abgelehnt (Syntaxfehler).
    ``grund`` ist ``""`` bei Erfolg, sonst ``"timeout"``/``"error"``/
    ``"partial"`` — C4/C5: vorher war ein Timeout von "keine Treffer" nicht zu
    unterscheiden. ``"partial"`` (0.6.30) heisst: die Zeilen sind gueltig, aber
    mindestens ein Pfad war nicht lesbar — der Lauf ist unvollstaendig. Der
    Aufrufer setzt dafuer ``status[pid] = "partial"``.

    ``queries``: die im Lauf verwendeten Muster. Damit laesst sich rc=2 ohne
    stdout sprachunabhaengig aufloesen (R7-07): sind alle Muster gueltig, war
    es ein Dateifehler (haengender Symlink, unlesbare Datei) und es gibt keinen
    Grund, den Lauf als Syntaxfehler zu behandeln.

    ``fixed_string``: der Lauf sucht einen Literal-String (``-F``). Er kann am
    Muster nicht scheitern; rc=2 mit leerem stdout heisst dort Dateifehler und
    wird nach R5-41 als Fehler gemeldet.
    """
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        # C4: was grep bis zum Abbruch geschrieben hat, ist gueltig — verwerfen
        # hiess, bereits gefundene Treffer zu verlieren.
        partial = exc.stdout or ""
        if isinstance(partial, bytes):
            partial = partial.decode("utf-8", errors="replace")
        logger.warning("grep batch timeout nach %ds (%d Teiltreffer)",
                       timeout, len(_split_grep_records(partial)))
        return _split_grep_records(partial), "timeout"
    except FileNotFoundError:
        logger.warning("grep nicht gefunden")
        return [], "error"
    except OSError as exc:
        logger.warning("grep batch fehlgeschlagen: %s", exc)
        return [], "error"

    if proc.returncode == 2:
        # C-05: "grep -Z" ist nicht ueberall vorhanden. Ohne die Option
        # scheitert JEDER Lauf mit rc=2 — der Fehler saehe aus wie "keine
        # Treffer". Erkennbar am Options-Fehler in stderr; dann einmal ohne
        # -Z wiederholen, der Parser faellt auf die Doppelpunkt-Heuristik
        # zurueck. Ein Berechtigungsfehler nennt "option" nicht und wird
        # hier nicht wiederholt.
        stderr_early = proc.stderr or ""
        if (null_retry and not proc.stdout and _null_flag_index(cmd) >= 0
                and "Z" in stderr_early and "option" in stderr_early.lower()):
            logger.debug("grep kennt -Z nicht — Wiederholung ohne NUL-Flag")
            return _run_grep(_without_null_flag(cmd), timeout, queries,
                             fixed_string, null_retry=False)
        # C1: GNU grep kompiliert ALLE Muster, bevor es scannt — bei einem echten
        # Syntaxfehler ist stdout deshalb immer leer. Nicht-leeres stdout heisst
        # Datei-Fehler (unlesbar, verschwunden) und die Treffer bleiben gueltig.
        # Vorher wurde stdout verworfen und der -F-Fallback fand das Regex-Literal
        # nie: ein einziges unlesbares File loeschte alle Treffer des Laufs.
        stderr = proc.stderr or ""
        # C-01/C-02 (0.6.30): rc=2 ist ein Lueckenhinweis, kein Erfolg. Nur
        # wenn stderr einen Pfad nennt, der existiert (Rechte/E-A), ist der
        # Lauf nachweislich unvollstaendig → "partial". Ein haengender Symlink
        # (Pfad existiert nicht) bleibt R7-07 und setzt keinen Status.
        gap = bool(_unreadable_paths(stderr))
        if proc.stdout:
            logger.debug("grep rc=2 mit %d Treffern (Datei-Fehler%s): %s",
                         len(_split_grep_records(proc.stdout)),
                         ", unvollstaendig" if gap else "", stderr[:200])
            return _split_grep_records(proc.stdout), ("partial" if gap else "")
        # R7-07: rc=2 mit leerem stdout ist nur dann ein Syntaxfehler, wenn
        # mindestens ein Muster nicht kompiliert. Ein haengender Symlink oder
        # eine unlesbare Datei erzeugt denselben Exit-Code — vorher endete
        # jedes 0-Treffer-Muster als "error" ("KEINE Aussage").
        if fixed_string:
            # R5-41: -F scheitert nicht am Muster — rc=2 mit leerem stdout ist
            # hier ein Dateifehler und wird als Fehler gemeldet.
            logger.warning("grep -F rc=2 (Dateifehler): %s", stderr[:200])
            return [], "error"
        if queries is not None:
            if not any(not _ere_is_valid(q, timeout) for q in queries):
                logger.debug("grep rc=2 bei gueltigen Mustern (Dateifehler%s): %s",
                             ", unvollstaendig" if gap else "", stderr[:200])
                # C-02: ohne Treffer war "keine Treffer" eine Falschaussage,
                # sobald ein Pfad nicht lesbar war. Ein Symlink-Rest (R7-07)
                # bleibt statuslos.
                return [], ("partial" if gap else "")
            logger.debug("grep Syntaxfehler: %s", stderr[:200])
            return None, "syntax"
        logger.debug("grep rc=2 ohne Musterangabe: %s", stderr[:200])
        return [], ("partial" if gap else "")
    if proc.returncode not in (0, 1):  # 1 = keine Treffer, kein Fehler
        logger.warning("grep exit %d: %s", proc.returncode, (proc.stderr or "")[:200])
        return [], "error"
    return _split_grep_records(proc.stdout), ""


def grep_batch(
    patterns: list[dict],
    project_root: str,
    timeout: int = DEFAULT_TIMEOUT,
    status: dict[str, str] | None = None,
    unfiltered: dict[str, bool] | None = None,
) -> dict[str, list[dict]]:
    """Fuehrt alle grep-Patterns in moeglichst wenigen Subprozessen aus.

    Args:
        patterns: Dicts mit ``pattern_id`` und ``scan_query``, optional
            ``scan_file_glob``.
        project_root: Projektwurzel.
        timeout: Zeitlimit pro grep-Aufruf.

    Returns:
        ``{pattern_id: [{file, line, match}, ...]}`` — Patterns ohne Treffer
        fehlen im Ergebnis nicht zwangslaeufig, sie haben dann eine leere Liste.

    ``status`` (optional, out): ``pattern_id → "timeout"|"error"|"missing_path"``,
    ``"unreadable"``, ``"invalid_glob"``, ``"partial"``,
    ``"glob_rejected_all:<n>"``, ``"skipped_outside:<n>"`` und — fuer PCRE-Muster
    (C-04) — ``"invalid_pattern"``/``"slow_pattern"``. ``"partial"`` (C-01/C-02,
    0.6.30; primaer seit 0.6.33) heisst: grep hat Treffer geliefert (oder keine),
    aber mindestens ein Pfad im Baum war nicht lesbar — die Liste ist ein
    Teilergebnis, keine vollstaendige Antwort. Die Primaerquelle dafuer ist die
    Vorab-Pruefung der Eingabepfade (:func:`_unreadable_targets`, ``os.access``/
    ``os.scandir``), nicht der stderr-Text einer bestimmten grep-Version;
    ``_unreadable_paths`` bleibt als Notnagel fuer Faelle, die die Vorab-Pruefung
    nicht sieht (z.B. Rechteaenderung zwischen Pruefung und Lauf).
    Der Aufrufer muss daraus "UNVOLLSTAENDIG" machen, nicht "sauber".
    Letzteres ist das Netz gegen stilles Nichts-Finden: grep hat ``n`` Zeilen
    geliefert, der Glob-Filter hat alle verworfen. Eine leere Liste ist damit
    eindeutig "nichts gefunden", nicht "durch den Filter gefallen".
    ``"skipped_outside:<n>"`` (C-10) ist dasselbe Netz fuer Treffer, deren
    Symlink-Ziel ausserhalb der Projektwurzel liegt: sie werden verworfen,
    aber gezaehlt.

    **Vertrag fuer ``invalid_glob`` (R5-10):** Ist der Glob unbrauchbar (z.B.
    ``"[a-"``), bleibt der eigene Statuswert ``invalid_glob`` — aber der Lauf
    geht dann ueber den **ganzen Baum**, die Treffer sind ungefiltert. Damit
    der Aufrufer das korrekt beschriften kann ("unvollstaendig / Glob
    ignoriert", nicht "sauber"), setzt ``unfiltered[pattern_id] = True``
    (optional, out). Ein gesetzter Status allein heisst also nicht zwingend
    "keine Aussage": bei ``invalid_glob`` + ``unfiltered`` gibt es Treffer,
    nur ohne Dateifilter.
    """
    results: dict[str, list[dict]] = {}
    usable: list[dict] = []
    compiled: dict[str, re.Pattern | None] = {}
    rejected: dict[str, int] = {}
    outside: dict[str, int] = {}
    pcre: list[dict] = []

    for pattern in patterns:
        pattern_id = pattern.get("pattern_id") or pattern.get("id") or ""
        query = pattern.get("scan_query") or ""
        if not pattern_id or not query:
            continue
        glob = pattern.get("scan_file_glob") or ""
        if glob and not _glob_is_valid(glob):
            # R4-03: kaputter Glob ist kein "nichts gefunden" — Filter
            # ignorieren, Status melden, Treffer nicht verschlucken.
            # R5-10: der Filter faellt damit weg — das ist ein Hinweis an den
            # Aufrufer (Ganzbaum-Scan), kein Freibrief fuer "vollstaendig".
            if status is not None:
                _set_status(status, pattern_id, "invalid_glob")
            if unfiltered is not None:
                unfiltered[pattern_id] = True
            pattern = {**pattern, "scan_file_glob": ""}
        if _is_pcre(query):
            # C-04: grep -E kennt keine PCRE-Konstrukte. "(?i)secret" und
            # "secret(?= )" kompilieren in Python-`re`, grep liest sie aber
            # literal (rc=1 mit Warnung) — 0 Treffer ohne Status. Dieselbe
            # Erkennung wie in bughunt_scanrunner: solche Muster laufen ueber
            # die Python-Engine (regex_batch). Damit kommt auch ein Muster,
            # das Python nicht uebersetzen kann, als `invalid_pattern` an
            # statt als stille 0 Treffer.
            pcre.append({**pattern, "pattern_id": pattern_id})
            results.setdefault(pattern_id, [])
            continue
        if _ere_only(query):
            # R4-18: laeuft einzeln, die Zuordnung braucht kein `re`. Ein
            # re.compile("[[:space:]]") wuerde nur eine FutureWarning loggen.
            compiled[pattern_id] = None
        else:
            try:
                compiled[pattern_id] = re.compile(query)
            except re.error as exc:
                # Patterns sind grep-Regexe (BRE/ERE), nicht Python-Regexe: "eval(" ist
                # dort gueltig, hier nicht. Statt das Pattern zu verlieren, ordnen wir
                # Treffer ueber den Literal-Text zu.
                logger.debug("Pattern %s: kein Python-Regex (%s) — Literal-Fallback",
                             pattern_id, exc)
                compiled[pattern_id] = re.compile(re.escape(query))
        results.setdefault(pattern_id, [])
        usable.append({**pattern, "pattern_id": pattern_id})

    if not usable and not pcre:
        return results

    # C5: ein nicht existierendes Ziel lieferte fuer jedes Pattern rc=2 und damit
    # "Keine Treffer" — der Scan meldete Sauberkeit fuer ein Verzeichnis, das
    # es nicht gibt.
    # C10: eine einzelne Datei ist ein gueltiges Ziel (grep liefert mit -H den Pfad).
    single_file = os.path.isfile(project_root)
    if not os.path.isdir(project_root) and not single_file:
        logger.warning("grep batch: Projektpfad existiert nicht: %s", project_root)
        for pattern in usable + pcre:
            _set_status(status, pattern["pattern_id"], "missing_path")
        return results
    if not os.access(project_root, os.R_OK):
        # C5: chmod 000 lieferte rc=2 mit leerem stdout -> "Syntaxfehler" ->
        # "Keine Treffer". Ein unlesbares Verzeichnis ist ein Fehler, kein Befund.
        logger.warning("grep batch: Projektpfad nicht lesbar: %s", project_root)
        for pattern in usable + pcre:
            _set_status(status, pattern["pattern_id"], "unreadable")
        return results

    # R14-26: C8 stand hier als Kommentar ohne Code — jeder Chunk bekam erneut
    # das volle timeout, die Laufzeit war n x 60 s. Jetzt gibt es ein echtes
    # Gesamtbudget: deadline einmal berechnet, jeder Aufruf bekommt nur die
    # Restzeit; ist sie aufgebraucht, endet der Rest als "timeout".
    # R19-A1: die Deadline steht jetzt **vor** dem PCRE-Block. Vorher bekam
    # ``regex_batch`` weder ``timeout`` noch die Restzeit und lief mit seinem
    # Default von 60 s je Muster — ausserhalb des Gesamtbudgets.
    _deadline = time.monotonic() + timeout * _TOTAL_BUDGET_FACTOR

    def _remaining_timeout() -> int:
        """Restzeit des Gesamtbudgets in Sekunden; 0 = aufgebraucht."""
        left = _deadline - time.monotonic()
        if left <= 0:
            return 0
        return max(1, min(timeout, int(left)))

    if pcre:
        # C-04: PCRE-Muster laufen ueber die Python-Engine — dieselbe, die
        # ``scan_type="regex"`` benutzt. Der Aufrufer bekommt damit Treffer
        # statt einer stillen 0 und im Fehlerfall `invalid_pattern`.
        from code_intel.bughunt._compat.regex_scan import regex_batch
        logger.debug("grep batch: %d PCRE-Patterns via regex_batch", len(pcre))
        # R20-C3: die Restzeit des Gesamtbudgets, gedeckelt auf das
        # Aufruf-Budget. Vorher bekam PCRE das volle Restbudget (bis 240 s)
        # und hungerte die grep-Patterns aus, die danach als "timeout"
        # etikettiert wurden, obwohl sie nie liefen.
        _left = _deadline - time.monotonic()
        if _left <= 0:
            for pattern in pcre:
                _set_status(status, pattern["pattern_id"], "timeout")
        else:
            pcre_budget = min(float(timeout), _left)
            for pid, hits in regex_batch(pcre, project_root,
                                         timeout=pcre_budget,
                                         status=status).items():
                results.setdefault(pid, []).extend(hits)

    if not usable:
        return results

    # R4-18: ERE und Python-`re` sind nicht dieselbe Sprache. Muster mit
    # ERE-Konstrukten, die `re` anders liest, duerfen nicht in einen gemeinsamen
    # Chunk: die Zuordnung ueber `re` erfindet dort Treffer (`\d` gegen "3")
    # oder verschluckt sie (`[[:space:]]`). Sie laufen einzeln, dort steht die
    # Zuordnung fest, ohne Nachfilter.
    chunkable = [p for p in usable if not _ere_only(p["scan_query"])]
    singles = [p for p in usable if _ere_only(p["scan_query"])]

    # Gruppen: gleiche --include-Flags teilen sich einen grep-Lauf
    # M4 (0.6.33): ein Walk je Aufruf, nicht je Glob-Gruppe.
    clear_scan_cache()
    by_glob: dict[tuple[str, ...], list[dict]] = {}
    globs = {p["pattern_id"]: (p.get("scan_file_glob") or "") for p in usable}
    for pattern in chunkable:
        flags = build_include_flags(pattern.get("scan_file_glob", ""))
        # C12: kanonisch = Paare (Option, Wert) sortiert. `tuple(flags)` war es
        # nicht: "*.{ts,tsx}" und "*.{tsx,ts}" ergaben zwei Laeufe ueber denselben
        # Baum, und `sorted(flags)` zerlegte die Paare (Option/Wert).
        pairs = tuple(sorted(zip(flags[::2], flags[1::2]))) if flags else ()
        by_glob.setdefault(pairs, []).append(pattern)

    glob_root = os.path.dirname(project_root) or "." if single_file else project_root
    # R7-05: ein interner Symlink liefert jeden Treffer zweimal (Original- und
    # Linkpfad); dedupliziert wird ueber den aufgeloesten Pfad.
    seen: set[tuple[str, object, int, str]] = set()

    # R4 (0.6.33): Primaerquelle fuer "partial" sind die Eingabepfade, nicht
    # der stderr-Text von grep. Der Walk laeuft einmal pro Lauf, ausgewertet
    # wird je Glob-Satz — eine unlesbare Datei mit fremder Endung war fuer
    # ``--include`` nie ein Fehler und darf keinen Dauerstatus erzeugen.
    _gap_cache: dict[tuple[str, ...], bool] = {}

    def _has_gap(globs: tuple[str, ...]) -> bool:
        if single_file:
            return False
        key = tuple(sorted({glob for glob in globs if glob}))
        if key not in _gap_cache:
            _gap_cache[key] = bool(_unreadable_targets(glob_root, key))
        return _gap_cache[key]

    def _gap_for(pattern: dict) -> bool:
        """M2 (0.6.33): Luecke **dieses** Patterns, nicht des ganzen Chunks.

        Der Chunk teilt sich die ``--include``-Flags; die ``scan_file_glob``
        der Patterns koennen trotzdem verschieden sein. Ein Pattern, dessen
        Glob die unlesbare Datei nicht treffen kann, darf keinen Dauer-partial
        bekommen.
        """
        return _has_gap((pattern.get("scan_file_glob") or "",))

    def _assign_single(lines: list[str], pattern: dict, root: str) -> None:
        """Einzellauf-Zeilen zuordnen — ohne ``re``-Nachfilter (R4-18)."""
        _assign(lines, [pattern], compiled, results, globs, root,
                None if single_file else rejected, check_regex=False, seen=seen,
                outside=outside)

    def _run_single(pattern: dict, flags: tuple, root: str) -> None:
        """Ein Pattern allein fahren; die Zeilen gehoeren ihm (R4-18)."""
        query = pattern["scan_query"]
        cmd = ["grep", "-RnIEHZ", *flags, *build_exclude_flags(),
               "-e", query, "--", project_root]
        budget = _remaining_timeout()
        if budget == 0:
            _set_status(status, pattern["pattern_id"], "timeout")
            return
        lines, reason = _run_grep(cmd, budget, [query])
        # Die Vorab-Pruefung gilt nur fuer einen Lauf, der stattfand. Kam keine
        # Zeile zurueck (Muster ungueltig, rc=2 ohne stdout), ist das kein
        # Teilergebnis — der Fallback unten meldet dann "error".
        if lines is not None and not reason and _gap_for(pattern):
            reason = "partial"
        if reason in ("timeout", "error", "partial"):
            if status is not None:
                status[pattern["pattern_id"]] = reason
            # R5-08: ein Abbruch macht die bereits geschriebenen Zeilen nicht
            # ungueltig. Sie zu verwerfen hiess, Teiltreffer UND Status zu
            # verlieren — der Aufrufer sieht dann nur "timeout, 0 Treffer".
            # C-01: dasselbe fuer "partial" — Treffer behalten, Luecke melden.
            if lines:
                _assign_single(lines, pattern, root)
            return
        if lines is None:
            # ERE-Syntaxfehler (z.B. "eval("): als Fixed-String suchen
            fixed = ["grep", "-RnIFHZ", *flags, *build_exclude_flags(),
                     "-e", query, "--", project_root]
            budget = _remaining_timeout()
            if budget == 0:
                if status is not None:
                    status[pattern["pattern_id"]] = "timeout"
                return
            lines, reason = _run_grep(fixed, budget, fixed_string=True)
            if not reason and _has_gap((pattern.get("scan_file_glob") or "",)):
                reason = "partial"
            if reason in ("timeout", "error", "partial"):
                if status is not None:
                    status[pattern["pattern_id"]] = reason
                if lines:
                    _assign_single(lines, pattern, root)
                return
            if lines is None:
                # R5-41: auch grep -F ist gescheitert (rc=2 ohne stdout, z.B.
                # nur unlesbare Dateien). Frueher fiel das auf ``[]`` zurueck
                # und sah wie "keine Treffer" aus — jetzt ein Fehlerstatus.
                logger.debug("grep Einzellauf %s: -F-Fallback gescheitert",
                             pattern["pattern_id"])
                if status is not None:
                    _set_status(status, pattern["pattern_id"], "error")
                return
        logger.debug("grep Einzellauf %s: %d Zeilen", pattern["pattern_id"], len(lines))
        # Kein re-Nachfilter: grep hat dieses Muster allein ausgewertet, die
        # Zuordnung ist eindeutig. Ein Filter wuerde ERE-Treffer erneut
        # wegwerfen (genau der R4-18-Fehler).
        _assign_single(lines, pattern, root)

    # R15-01/R15-07: bei erschoepftem Gesamtbudget darf die Funktion nicht
    # mitten im Lauf zurueckkehren (das lieferte None und der Runner starb mit
    # AttributeError). Stattdessen: alle noch offenen Patterns als "timeout"
    # markieren, Schleifen regulaer verlassen, ``results`` zurueckgeben.
    budget_exhausted = False
    for pairs, group in by_glob.items():
        if budget_exhausted:
            break
        # Reihenfolge beim Kommando wieder herstellen.
        flags = tuple(item for pair in pairs for item in pair)
        for chunk in _chunks(group):
            # ``-E``: die Patterns sind als Regex geschrieben und werden auch
            # als Python-Regex zur Zuordnung kompiliert. Ohne -E nahm grep sie
            # als BRE, wo "(" und "|" literal sind — C009 und Verwandte trafen
            # dadurch nie. Muster, die ERE nicht kompiliert (z.B. "eval("),
            # laufen unten einzeln und notfalls als Fixed-String.
            # ``-Z`` (C-05): NUL nach dem Dateinamen — nur so bleibt ein Pfad
            # mit Doppelpunkt (``a:1:b.txt``) eindeutig. Ohne die Option
            # (nicht-GNU grep) wiederholt ``_run_grep`` den Lauf ohne -Z und
            # der Parser faellt auf die Doppelpunkt-Heuristik zurueck.
            cmd = ["grep", "-RnIEHZ", *flags, *build_exclude_flags()]
            for pattern in chunk:
                cmd.extend(["-e", pattern["scan_query"]])
            # "--" schuetzt vor Pfaden, die wie eine Option beginnen (C15).
            cmd.extend(["--", project_root])
            logger.debug("grep batch: %d Patterns", len(chunk))

            budget = _remaining_timeout()
            if budget == 0:
                for _p in chunk:
                    _set_status(status, _p["pattern_id"], "timeout")
                budget_exhausted = True
                break
            lines, reason = _run_grep(cmd, budget, [p["scan_query"] for p in chunk])
            # M2 (0.6.33): die Luecke gilt je Pattern, nicht fuer den ganzen
            # Chunk — ein Pattern mit fremdem Glob kann die unlesbare Datei
            # nicht treffen und darf keinen Dauer-partial bekommen. Die
            # Vorab-Pruefung ist die Primaerquelle; meldet grep zusaetzlich
            # einen Fehler, den sie nicht sieht (z. B. Rechte-Aenderung
            # waehrend des Laufs), bleibt der konservative Chunk-Status.
            gap_ids = ({p["pattern_id"] for p in chunk if _gap_for(p)}
                       if lines is not None else set())
            if reason in ("timeout", "error"):
                # C4: Timeout/Fehler ist kein "nichts gefunden" — nach oben melden.
                for pattern in chunk:
                    _set_status(status, pattern["pattern_id"], reason)
            else:
                # C-01: "partial" ebenso; die Treffer des Chunks bleiben gueltig.
                affected = gap_ids or (
                    {p["pattern_id"] for p in chunk} if reason == "partial" else set()
                )
                for pattern_id in affected:
                    # R9-19: ``partial`` darf ein ``invalid_glob`` nicht
                    # ueberschreiben — der Glob galt fuer den ganzen Lauf nicht.
                    _set_status(status, pattern_id, "partial")
                gap_ids = affected
            if reason in ("timeout", "error", "partial") or gap_ids:
                logger.debug("grep batch %s (chunk %d, %d Zeilen)",
                             reason or "partial", len(chunk), len(lines or ()))
                # R5-08: was grep vor dem Abbruch geschrieben hat, ist gueltig.
                # Ohne diese Zuordnung war der Teiltreffer-Zweig in
                # bughunt_scanrunner (R4-19) unerreichbar.
                if lines:
                    _assign(lines, chunk, compiled, results, globs, glob_root,
                            None if single_file else rejected, seen=seen,
                            outside=outside)
                continue
            if lines is None:
                # Ein Pattern im Chunk ist fuer grep ungueltig: einzeln nachfassen,
                # damit die uebrigen nicht leer ausgehen.
                for pattern in chunk:
                    _run_single(pattern, flags, glob_root)
                continue

            _assign(lines, chunk, compiled, results, globs, glob_root,
                    None if single_file else rejected, seen=seen,
                    outside=outside)

    # R4-18: die ERE-Sonderfaelle, jeweils allein.
    if not budget_exhausted:
        for pattern in singles:
            flags = tuple(build_include_flags(pattern.get("scan_file_glob", "")))
            _run_single(pattern, flags, glob_root)
    else:
        # R15-07: was nie lief, bekommt einen Status — sonst meldet der Runner
        # es als "Keine Treffer". _set_status ueberschreibt nichts Staerkeres.
        for group in by_glob.values():
            for pattern in group:
                _set_status(status, pattern["pattern_id"], "timeout")
        for pattern in singles:
            _set_status(status, pattern["pattern_id"], "timeout")

    # Netz (0.6.20): grep hat Zeilen geliefert, der Glob-Filter hat alle
    # verworfen. Das ist kein "nichts gefunden", sondern ein Verdacht.
    if status is not None:
        for pid, n in rejected.items():
            if n and not results.get(pid):
                status.setdefault(pid, f"glob_rejected_all:{n}")
        # C-10: Treffer hinter einem Symlink nach draussen wurden verworfen.
        # Wie beim Glob-Netz nur melden, wenn die Liste sonst leer waere —
        # ein einzelner vendored Link soll keinen Dauerstatus erzeugen.
        for pid, n in outside.items():
            if n and not results.get(pid):
                status.setdefault(pid, f"skipped_outside:{n}")

    return results


def _file_identity(path: str, real: str) -> object:
    """Dedupe-Schluessel einer Trefferdatei — Inode, nicht Pfad.

    C-08: ``realpath`` deckt Symlinks ab, aber zwei **Hardlinks** auf dieselbe
    Inode haben verschiedene Pfade. ``grep -R`` liefert beide, der Treffer
    zaehlte doppelt. ``(st_dev, st_ino)`` identifiziert die Datei unabhaengig
    vom Namen. Faellt ``stat`` aus (Datei zwischen Lauf und Auswertung
    verschwunden), bleibt der aufgeloeste Pfad als Schluessel.
    """
    try:
        st = os.stat(path)
        return (st.st_dev, st.st_ino)
    except OSError:
        return real or path


def _assign(
    lines: list[str],
    chunk: list[dict],
    compiled: dict[str, re.Pattern | None],
    results: dict[str, list[dict]],
    globs: dict[str, str] | None = None,
    project_root: str = "",
    rejected: dict[str, int] | None = None,
    check_regex: bool = True,
    seen: set[tuple[str, object, int, str]] | None = None,
    outside: dict[str, int] | None = None,
) -> None:
    """Ordnet grep-Ausgabezeilen den Patterns zu, die darauf passen.

    Geprueft wird nur der **Inhalt** der Zeile, nicht der Dateiname: ein
    Pattern, das zufaellig im Pfad steht, erzeugte sonst Falschtreffer.
    Zusaetzlich muss der Pfad zum ``scan_file_glob`` passen (Verzeichnisanteil).

    ``check_regex=False`` fuer Einzellaeufe: dort hat grep genau dieses Muster
    ausgewertet, die Zuordnung steht fest. Der Python-``re``-Vergleich wuerde
    ERE-Treffer erneut wegwerfen (R4-18).

    R7-05: ``-R`` folgt Symlinks. Ein Link auf einen Baum ausserhalb der
    Projektwurzel liefert Fremdtreffer, ein interner Link jeden Treffer
    doppelt. Deshalb: Ziel muss (aufgeloest) unter ``project_root`` liegen,
    und ``seen`` enthaelt je ``(pattern_id, datei-identitaet, zeile, inhalt)``.

    C-08: Datei-Identitaet ist ``(st_dev, st_ino)``, damit auch Hardlinks nur
    einmal zaehlen. C-10: Treffer ausserhalb werden in ``outside`` gezaehlt,
    statt still zu verschwinden. C-09: bei einem Alias-Pfad (Symlink im Baum)
    bleibt ``file`` der vom Aufrufer nutzbare Linkpfad; ``real_path`` kommt
    zusaetzlich mit, wenn er sich unterscheidet.
    """
    globs = globs or {}
    root_real = os.path.realpath(project_root) if project_root else ""
    for line in lines:
        parsed = _parse_grep_line(line)
        if parsed is None:
            continue
        raw = parsed.get("_raw", parsed["match"])
        real = os.path.realpath(parsed["file"]) if root_real else ""
        outside_root = bool(root_real) and real != root_real and not real.startswith(root_real + os.sep)
        if outside_root:
            # C-10: der Treffer wird weiterhin verworfen (R7-05), aber je
            # passendem Pattern gezaehlt. Vor der Glob-Pruefung, damit er
            # nicht zusaetzlich als `glob_rejected_all` auftaucht.
            for pattern in chunk:
                pid = pattern["pattern_id"]
                matcher = compiled.get(pid)
                if check_regex and (matcher is None or not matcher.search(raw)):
                    continue
                if outside is not None:
                    outside[pid] = outside.get(pid, 0) + 1
            continue
        for pattern in chunk:
            pid = pattern["pattern_id"]
            matcher = compiled.get(pid)
            # Gegen den vollen, ungestrippten Zeileninhalt matchen: Treffer
            # hinter Spalte 300 und Whitespace-Anker bleiben so erhalten.
            if check_regex and (matcher is None or not matcher.search(raw)):
                continue
            if not _glob_match(parsed["file"], project_root, globs.get(pid, "")):
                # Bei einem Einzeldatei-Ziel ist der relpath nur der Basisname:
                # ein verankerter Glob ("src/*.py") kann dort strukturell nie
                # passen. Das ist ein Nutzungsfehler, kein Filterverdacht.
                if rejected is not None:
                    rejected[pid] = rejected.get(pid, 0) + 1
                continue
            # Eigenes dict je Pattern: kein gemeinsames Objekt, das ein
            # Aufrufer spaeter mutiert.
            key = (pid, _file_identity(parsed["file"], real), parsed["line"], parsed["match"])
            if seen is not None:
                if key in seen:
                    continue
                seen.add(key)
            hit = {"file": parsed["file"], "line": parsed["line"],
                   "match": parsed["match"]}
            # C-09: nur bei einem echten Alias (Symlink im Baum) kommt der
            # kanonische Pfad dazu. ``abspath`` normalisiert die relative
            # grep-Ausgabe, ohne Symlinks aufzuloesen — sonst traege jeder
            # Treffer eines relativ uebergebenen Roots ein ``real_path``.
            if real and real != os.path.abspath(parsed["file"]):
                # Der Alias ist der nutzbare Ort; der kanonische Pfad hilft
                # beim Nachvollziehen, welches Ziel dahinter liegt.
                hit["real_path"] = real
            results[pid].append(hit)
