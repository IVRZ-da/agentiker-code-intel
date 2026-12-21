"""Python-Regex-Scans fuer Patterns, die grep nicht abbilden kann.

Warum es das gibt: ``grep`` laeuft in BRE und ohne ``(?x)``; viele Security-Muster
brauchen aber Freiraum (Kommentare, verschachtelte Alternativen, ``\\s*``-Ketzer).
Ein Muster wie "Secret-Zuweisung, aber kein Variablenverweis" ist als BRE nicht
mehr lesbar und als Python-Regex ein Zweizeiler.

Deshalb ein eigener ``scan_type: "regex"``: dieselben Patterns wie ``grep``,
gleiche Ergebnisform ``{pattern_id: [{file, line, match}]}``, gleiche
Verzeichnisausschluesse (``scan_paths``) — nur ausgewertet in Python.

Grenzen sind Pflicht, sonst haengt ein Scan an einem 200-MB-Bundle: pro Datei
wird nur bis ``MAX_FILE_BYTES`` gelesen, Binaerdateien werden uebersprungen, und
pro Pattern gibt es eine Obergrenze an Treffern.
"""

from __future__ import annotations

import itertools
import logging
import os
import re
import time
from pathlib import Path

from code_intel.bughunt._compat.scan_paths import iter_source_files

logger = logging.getLogger(__name__)

#: Groessere Dateien sind generiert oder Daten — nicht scannen.
MAX_FILE_BYTES = 1_000_000
#: Obergrenze pro Pattern, damit ein einzelnes Rauschmuster den Report nicht flutet.
MAX_MATCHES_PER_PATTERN = 200
#: Laenge des Evidence-Texts pro Treffer.
MAX_MATCH_CHARS = 300
#: C8: Zeilenlaenge, ab der gekappt wird. Ein Muster mit ``[^;]{0,400}?``
#: bekommt auf einer 1-MB-Zeile an jeder Position 400 Anlaeufe — genau der
#: Fall, den ``MAX_FILE_BYTES`` nicht abdeckt.
MAX_LINE_CHARS = 20_000
#: C8/R21-C1: Kanarien-Probe. Jedes Muster laeuft gestaffelt gegen Zeilen aus
#: 'a'; waechst die Laufzeit dabei exponentiell oder reisst sie das Budget,
#: wird es als ``slow_pattern`` uebersprungen. Eine einzelne 1-KB-Probe haengt
#: bei katastrophalem Backtracking (``(a+)+b``) selbst — die Staffelung bricht
#: ab, bevor der teure Fall laeuft. Gemessen: 16 Zeichen 80 ms, 24 Zeichen
#: 1,3 s, 30 Zeichen 96 s. ``re`` kennt keinen Timeout und ein Thread laesst
#: sich nicht abbrechen; frueh erkennen ist der einzige Weg ohne
#: Prozess-Isolation.
CANARY_STEPS = (8, 10, 12, 14, 16, 20, 24, 32, 48, 64, 96, 128, 192, 256)
CANARY_BUDGET = 0.2
#: Ab diesem Faktor gilt das Wachstum als exponentiell. Lineares Wachstum
#: bleibt bei zwei Zeichen mehr unter 1,3x, gemessenes Backtracking liegt bei
#: Faktor 4-16 — die Schwelle trennt beides mit Reserve. Die absolute
#: Untergrenze haelt Messrauschen bei kurzen Laufzeiten heraus.
CANARY_GROWTH_FACTOR = 4.0
CANARY_GROWTH_FLOOR = 0.001

#: ``scan_flags``-Buchstaben → re-Flags. ``m`` ist immer an.
_FLAG_MAP = {
    "i": re.IGNORECASE,
    "m": re.MULTILINE,
    "s": re.DOTALL,
    "x": re.VERBOSE,
}


def compile_flags(scan_flags: str | None) -> int:
    """Uebersetzt ``scan_flags`` (z. B. ``"im"``) in ``re``-Flags."""
    flags = re.MULTILINE
    for letter in scan_flags or "":
        flags |= _FLAG_MAP.get(letter.lower(), 0)
    return flags


def _read_text(path: Path) -> tuple[str | None, str]:
    """Datei als Text lesen → ``(text, grund)``.

    ``grund`` ist ``""`` bei Erfolg, sonst ``"too_large"`` (ueber
    ``MAX_FILE_BYTES``), ``"binary"`` (NUL in den ersten 8 KiB) oder
    ``"unreadable"`` (IO-Fehler). C-07: Vorher warf der Aufrufer alle drei
    Faelle als ``None`` weg — der Scan meldete fuer einen Baum mit
    uebersprungenen Dateien trotzdem Vollstaendigkeit.
    """
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return None, "too_large"
        raw = path.read_bytes()
    except OSError as exc:
        logger.debug("regex_scan: %s nicht lesbar (%s)", path, exc)
        return None, "unreadable"
    if b"\x00" in raw[:8192]:
        return None, "binary"
    return raw.decode("utf-8", errors="replace"), ""


def _canary_is_slow(matcher) -> bool:
    """R21-C1: erkennt katastrophales Backtracking, bevor es teuer wird.

    ``re`` kennt keinen Timeout und ein Thread laesst sich nicht abbrechen —
    eine einzelne Probe gegen 1 KB haengt bei ``(a+)+b`` selbst (gemessen:
    16 Zeichen 80 ms, 24 Zeichen 1,3 s, 30 Zeichen 96 s). Deshalb gestaffelt:
    ein Sprung der Laufzeit um ``CANARY_GROWTH_FACTOR`` markiert exponentielles
    Wachstum, solange die absolute Zeit noch klein ist. Ein lineares Muster
    laeuft alle Stufen durch.
    """
    previous = 0.0
    total = 0.0
    for size in CANARY_STEPS:
        # Zwei Texte je Stufe: 'a'*n trifft Muster, die am Zeilenende ankern,
        # 'a'*n+'b' bricht sie. Ohne den zweiten Text ist (a+)+$ blind — es
        # matcht auf 'a'*n sofort und backtrackt erst am 'b' (gemessen 1,3 s
        # bei n=24).
        started = time.monotonic()
        for text in ("a" * size, "a" * size + "b"):
            for _ in itertools.islice(matcher.finditer(text), 3):
                pass
        elapsed = time.monotonic() - started
        total += elapsed
        if elapsed > CANARY_BUDGET or total > CANARY_BUDGET:
            return True
        if (previous > 0 and elapsed >= CANARY_GROWTH_FLOOR
                and elapsed > previous * CANARY_GROWTH_FACTOR):
            return True
        previous = max(previous, elapsed)
    return False


def regex_batch(
    patterns: list[dict],
    project_root: str,
    max_matches: int = MAX_MATCHES_PER_PATTERN,
    timeout: float = 60.0,
    status: dict[str, str] | None = None,
) -> dict[str, list[dict]]:
    """Fuehrt alle ``scan_type=regex``-Patterns in einem Dateibaum-Durchlauf aus.

    Args:
        patterns: Dicts mit ``pattern_id``, ``scan_query`` (Python-Regex),
            optional ``scan_file_glob`` und ``scan_flags``.
        project_root: Projektwurzel.
        max_matches: Obergrenze an Treffern pro Pattern.

    Returns:
        ``{pattern_id: [{file, line, match}, ...]}`` — Patterns ohne Treffer
        stehen mit leerer Liste drin.

    ``status`` (optional, out): ``pattern_id → "timeout"|"missing_path"|
    "unreadable"|"slow_pattern"|"line_truncated"|"invalid_pattern"|
    "max_matches"|"skipped:<grund>=<n>"``.
    C8: ohne Deadline lief ein backtracking-intensives Muster unbegrenzt, und
    ein Abbruch war von "nichts gefunden" nicht zu unterscheiden.
    R5-45: ein Muster, das ``re`` nicht kompiliert, wird nie ausgefuehrt —
    ``invalid_pattern`` trennt das von einem echten Nullbefund.
    C-06: ``max_matches`` heisst "die Liste ist gekappt" — der Aufrufer darf
    sie nicht als vollstaendige Antwort lesen (grep liefert in derselben Lage
    alle Treffer).
    C-07: ``skipped:too_large=2+unreadable=1`` heisst, dass Dateien nicht
    gelesen wurden — der Lauf ist ein Teilergebnis. Mehrere Gruende werden mit
    ``+`` verbunden, die Zahl ist die Anzahl der Dateien.
    """
    results: dict[str, list[dict]] = {}
    usable: list[tuple[dict, re.Pattern]] = []
    from code_intel.bughunt._compat.grep_batch import _glob_is_valid

    for pattern in patterns:
        pattern_id = pattern.get("pattern_id") or pattern.get("id") or ""
        query = (pattern.get("scan_query") or "").strip()
        if not pattern_id or not query:
            continue
        # R9-19: Dieselbe Glob-Validierung wie in grep_batch. Ein Glob, den
        # ``re`` nicht uebersetzen kann (``[]``, ``[z-a]``), lief hier bisher
        # still in 0 Treffer — ohne Status und ohne Hinweis an den Aufrufer.
        glob = pattern.get("scan_file_glob") or ""
        if glob and not _glob_is_valid(glob):
            if status is not None:
                status[pattern_id] = "invalid_glob"
            logger.warning("regex_scan: Pattern %s hat einen ungueltigen Glob %r",
                           pattern_id, glob)
            pattern = {**pattern, "scan_file_glob": ""}
        try:
            matcher = re.compile(query, compile_flags(pattern.get("scan_flags")))
        except re.error as exc:
            # Ein kaputtes Muster darf die anderen nicht mitreissen.
            logger.warning("regex_scan: Pattern %s ungueltig (%s)", pattern_id, exc)
            results.setdefault(pattern_id, [])
            # R5-45: eine leere Liste ohne Status las sich als "keine Treffer".
            # Das Muster wurde nie ausgefuehrt — das ist ein Fehler.
            if status is not None:
                status[pattern_id] = "invalid_pattern"
            continue
        results.setdefault(pattern_id, [])
        usable.append(({**pattern, "pattern_id": pattern_id}, matcher))

    if not usable:
        return results

    # C5: ein nicht existierender Pfad ergab einen leeren Lauf und damit
    # "Keine Treffer" — dieselbe stille Falschaussage wie bei grep.
    single_file = os.path.isfile(project_root)
    if (not os.path.isdir(project_root) and not single_file) or not os.access(project_root, os.R_OK):
        label = "unreadable" if os.path.exists(project_root) else "missing_path"
        logger.warning("regex_scan: Projektpfad %s: %s", label, project_root)
        if status is not None:
            for pattern, _ in usable:
                status[pattern["pattern_id"]] = label
        return results

    # Ein Walk fuer alle Patterns; Datei-Globs unterscheiden sich, also pro Datei
    # gegen die Glob-Liste des jeweiligen Patterns pruefen. C7: gegen den
    # relativen Pfad, sonst trifft "**/admin/**/*.tsx" nie.
    glob_root = os.path.dirname(project_root) or "." if single_file else project_root
    globs = {item[0]["pattern_id"]: _glob_matcher(item[0].get("scan_file_glob", ""), glob_root)
             for item in usable}

    # C8/R21-C1: Kanarien-Probe vor dem Baum-Durchlauf. Gestaffelt statt in
    # einem 1-KB-Schlag: bei katastrophalem Backtracking haengt schon die
    # Probe, und ein Thread laesst sich nicht abbrechen. Der Sprung zwischen
    # zwei Stufen markiert das Muster, bevor der teure Fall laeuft.
    slow: set[str] = set()
    for pattern, matcher in usable:
        if _canary_is_slow(matcher):
            pattern_id = pattern["pattern_id"]
            slow.add(pattern_id)
            results[pattern_id] = []
            if status is not None:
                status.setdefault(pattern_id, "slow_pattern")
            logger.warning("regex_scan: Pattern %s ist zu langsam — uebersprungen",
                           pattern_id)
    if slow:
        usable = [item for item in usable if item[0]["pattern_id"] not in slow]
        globs = {k: v for k, v in globs.items() if k not in slow}
    if not usable:
        return results

    # C8: Deadline fuer den ganzen Lauf.
    deadline = time.monotonic() + max(0.0, float(timeout))
    timed_out = False

    files = [Path(project_root)] if single_file else iter_source_files(project_root)
    # R9-21: grep_batch verwirft Treffer hinter einem Symlink, der aus der
    # Projektwurzel herauszeigt (R7-05). Die Python-Engine las das Ziel und
    # meldete fremde Dateien als Projektfund — dieselbe Grenze gilt hier.
    root_real = os.path.realpath(glob_root)
    outside_count = 0

    def _outside_root(path: Path) -> bool:
        real = os.path.realpath(path)
        return not (real == root_real or real.startswith(root_real + os.sep))

    # C-07: Grund je Pattern zaehlen. Ein zu grosses Fremdformat, das der
    # Datei-Glob des Patterns gar nicht umfasst, ist fuer dieses Pattern keine
    # Luecke — sonst meldet jeder Lauf "unvollstaendig".
    skipped: dict[str, dict[str, int]] = {}
    for path in files:
        if time.monotonic() > deadline:
            timed_out = True
            break
        if not single_file and _outside_root(path):
            outside_count += 1
            continue
        text, skip_reason = _read_text(path)
        if text is None:
            if skip_reason:
                for pattern, _ in usable:
                    pid = pattern["pattern_id"]
                    path_glob = globs[pid]
                    if path_glob is None or path_glob(path):
                        per_pattern = skipped.setdefault(pid, {})
                        per_pattern[skip_reason] = per_pattern.get(skip_reason, 0) + 1
            continue
        # C8: Zeilen kappen, bevor ein Muster darauf laeuft (1-MB-Zeilen).
        truncated = False
        if len(text) > MAX_LINE_CHARS:
            lines = text.split("\n")
            if any(len(line) > MAX_LINE_CHARS for line in lines):
                text = "\n".join(line[:MAX_LINE_CHARS] for line in lines)
                truncated = True
        for pattern, matcher in usable:
            if time.monotonic() > deadline:
                timed_out = True
                break
            pattern_id = pattern["pattern_id"]
            if len(results[pattern_id]) >= max_matches:
                # C-06: die Liste ist gekappt, nicht vollstaendig. Ohne Status
                # las der Aufrufer "genau max_matches Treffer".
                if status is not None:
                    status.setdefault(pattern_id, "max_matches")
                continue
            glob_check = globs[pattern_id]
            if glob_check is not None and not glob_check(path):
                continue
            if truncated and status is not None:
                status.setdefault(pattern_id, "line_truncated")
            matches = matcher.finditer(text)
            while True:
                # R21-C1: Die Deadline gilt auch INNERHALB eines Musters.
                # Vorher pruefte nur der Schleifenkopf je Pattern — ein Muster
                # mit vielen Treffern lief darueber hinaus, ohne dass
                # ``timed_out`` je gesetzt wurde.
                if time.monotonic() > deadline:
                    timed_out = True
                    break
                try:
                    match = next(matches)
                except StopIteration:
                    break
                line = text.count("\n", 0, match.start()) + 1
                # R4-22: Fundstelle braucht die Spalte. Ohne sie sind zwei
                # Treffer desselben Musters auf einer Zeile fuer den
                # Dedupe-Schluessel (file, line, pattern, Titel) identisch.
                column = match.start() - (text.rfind("\n", 0, match.start()) + 1) + 1
                evidence = " ".join(match.group(0).split())[:MAX_MATCH_CHARS]
                results[pattern_id].append({
                    "file": str(path),
                    "line": line,
                    "column": column,
                    "match": evidence,
                })
                if len(results[pattern_id]) >= max_matches:
                    logger.info("regex_scan: %s bei %d Treffern abgeschnitten",
                                pattern_id, max_matches)
                    # C-06: Kappung sichtbar machen — "weiter als 200" ist eine
                    # andere Aussage als "genau 200".
                    if status is not None:
                        status.setdefault(pattern_id, "max_matches")
                    break

    # Kein Glob-Netz in dieser Engine: hier gibt es keinen Vorfilter, also
    # auch keinen Beweis, dass der Glob einen Treffer verschluckt hat. Ein
    # Glob, auf den keine Datei passt, ist eine Tatsache ueber das Repo
    # ("kein Java hier") — als Status gemeldet flutet er jeden monolingualen
    # Lauf (gemessen: 12 Dauerwarnungen bei 67 Patterns). Das Netz lebt in
    # shared.grep_batch, wo `--include` die Gegenseite belegt.

    if outside_count and status is not None:
        # R9-21: Symlink-Ziele ausserhalb der Wurzel wurden nicht gelesen. Wie
        # in grep_batch nur melden, wenn die Liste sonst leer waere.
        for pattern, _ in usable:
            pid = pattern["pattern_id"]
            if not results.get(pid):
                status.setdefault(pid, f"skipped_outside:{outside_count}")

    if timed_out:
        logger.warning("regex_scan: Zeitbudget %.0fs erschoepft — Lauf unvollstaendig", timeout)
        if status is not None:
            for pattern, _ in usable:
                pid = pattern["pattern_id"]
                # Ein bereits gemeldeter Status (slow_pattern/line_truncated)
                # ist die genauere Auskunft — nicht ueberschreiben.
                if len(results.get(pid) or []) < max_matches:
                    status.setdefault(pid, "timeout")

    # C-07: uebersprungene Dateien sind eine Luecke in der Abdeckung, kein
    # Nullbefund. Der Status nennt Grund und Anzahl (``skipped:too_large=1``);
    # ein praeziserer bestehender Status (timeout/max_matches/...) bleibt
    # stehen — er beschreibt dieselbe Unvollstaendigkeit genauer.
    if skipped and status is not None:
        for pid, reasons in skipped.items():
            detail = "+".join(f"{reason}={count}" for reason, count in sorted(reasons.items()))
            status.setdefault(pid, f"skipped:{detail}")

    return results


def _glob_matcher(file_glob: str, root: str = ""):
    """Pfad-Filter aus einem Glob; ``None`` = alle Dateien.

    Nutzt dieselbe Semantik wie :func:`code_intel.bughunt._compat.grep_batch._glob_match`
    (relativer Pfad) — ``fnmatch`` gegen den Basisnamen liess jeden Glob mit
    Verzeichnisanteil ins Leere laufen (C7).
    """
    if not file_glob:
        return None
    from code_intel.bughunt._compat.grep_batch import _glob_match

    return lambda path: _glob_match(str(path), root or ".", file_glob)
