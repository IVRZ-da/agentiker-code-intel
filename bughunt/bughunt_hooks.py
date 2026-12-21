"""Bug-Hunt Hooks — pre_llm_call, post_tool_call.

pre_llm_call:  Injects active session context when bug-related keywords detected.
post_tool_call: Tracks code_*/bug_hunt_* tool calls for active session.

Persistenz liegt in ``shared/memory.py``: ``memory.on_session_end`` ist auf
``on_session_finalize`` registriert (Session-Ende, nicht Turn-Ende) und schreibt
die Session inklusive Mustern. Diese Datei definiert deshalb *keinen*
``on_session_end``.
"""

import json
import logging
import re
import time
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, List, Optional

from code_intel.bughunt._compat.result import is_error_result as _is_error_result

logger = logging.getLogger(__name__)

# ---- Cache for pre_llm_call ----
_hook_cache: dict = {}
_HOOK_CACHE_TTL = 60  # seconds

# ---- Keywords triggering context injection ----
BUGHUNT_KEYWORDS = (
    "bug", "bugsuche", "bughunt", "bug hunt", "bug-jagd",
    "sicherheit", "security", "vulnerability", "verwundbarkeit",
    "finding", "audit", "scannen", "durchchecken", "analyse",
    "untersuch", "prüf", "pruf", "scan",
)


def _ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("utf-8")


def _is_bughunt_related(text: str) -> bool:
    """Check if user message contains bug-hunt keywords.

    R9-31: die Nachricht wird ASCII-normalisiert, die Keywords muessen es
    ebenfalls sein — sonst ist ``"prüf"`` nach der Normalisierung (``"pruf"``)
    tot und matcht nie.
    """
    if not text:
        return False
    text_lower = _ascii(text).lower()
    return any(re.search(_ascii(kw), text_lower) for kw in BUGHUNT_KEYWORDS)


def _get_cached(key: str) -> Optional[str]:
    cached = _hook_cache.get(key)
    if cached:
        val, ts = cached
        if time.monotonic() - ts < _HOOK_CACHE_TTL:
            return val
        _hook_cache.pop(key, None)
    return None


def _set_cached(key: str, val: str) -> None:
    _hook_cache[key] = (val, time.monotonic())
    if len(_hook_cache) > 20:
        _hook_cache.pop(next(iter(_hook_cache)), None)


# ======================================================================
# Hook-Baustein: Bug-Hunt-Session-Block
# ======================================================================
# Wird vom zentralen pre_llm_call-Hook (shared/intent.py) aufgerufen, wenn die
# User-Nachricht als Bug-Hunt-Intent erkannt wurde. Kein eigener Hermes-Hook:
# es gibt genau einen pre_llm_call-Handler pro Plugin.

def _open_sessions(core) -> list:
    """Offene Sessions von der Platte — die Wahrheit, nicht der Prozesszustand."""
    out = []
    try:
        entries = core.list_sessions()
    except Exception as e:  # noqa: BLE001
        logger.debug("session_context: list_sessions: %s", e)
        return out
    for entry in entries:
        sid = entry.get("session_id") if isinstance(entry, dict) else None
        if not sid:
            continue
        try:
            session = core.load_session(sid)
        except Exception as e:  # noqa: BLE001
            logger.debug("session_context: load_session %s: %s", sid, e)
            continue
        if session is None:
            continue
        if str(getattr(session, "status", "open")) != "open":
            continue
        out.append(session)
    return out


def _finding_counts(session) -> tuple[int, str]:
    counts = session.findings_count(only_open=True)
    total = sum(counts.values())
    parts = [
        f"{sev}={counts[sev]}" for sev in ("P0", "P1", "P2", "P3") if counts.get(sev, 0) > 0
    ]
    return total, ", ".join(parts)


def _session_line(session) -> str:
    total, parts = _finding_counts(session)
    detail = f"{total} offen" + (f" ({parts})" if parts else "")
    return f"{session.session_id}  {session.project}  {detail}"


def session_context() -> str | None:
    """Session-Block fuer den Intent-Kontext (aktiv oder letzte Sessions).

    R9-40: Die offenen Sessions kommen aus den Session-Dateien, nicht aus dem
    Prozess-Singleton ``get_tracker()``. Der Gateway bedient alle parallelen
    Hermes-Sessions in einem Prozess; der Singleton stand deshalb auf der
    Session der *zuletzt gestarteten* Unterhaltung (im Extremfall eine fremde
    mit hunderten Findings). Der Tracker liefert nur noch die Werkzeugzaehler,
    und die auch nur, wenn genau eine Session offen ist — dann ist die
    Zuordnung eindeutig.
    """
    lines = ["[BUG-HUNT PLUGIN]"]

    try:
        from . import bughunt_core as core  # Hermes Runtime (Package)
    except ImportError:
        import bughunt_core as core  # pytest (top-level Import)

    open_sessions = _open_sessions(core)

    if len(open_sessions) == 1:
        session = open_sessions[0]
        sid = session.session_id
        lines.append(f"  Aktive Session: {sid}")
        tracker = core.get_tracker()
        if tracker.is_active() and tracker.active_session_id == sid:
            ts = tracker.summary()
            lines.append(f"  Tools: {ts['tools_used']}, Files: {ts['files_touched']}")
        lines.append(f"  Projekt: {session.project}")
        total, parts = _finding_counts(session)
        if parts:
            lines.append(f"  Findings: {total} offen ({parts})")
        # R9-32: Empfehlung mit session_id — ohne sie raet das Tool.
        lines.append(
            f'  Nutze bughunt(op="list", session_id="{sid}") für Details oder '
            f'bughunt(op="finding", session_id="{sid}", …) für neue Funde.'
        )
    elif open_sessions:
        lines.append(
            f"  Offene Sessions: {len(open_sessions)} — session_id explizit mitgeben"
        )
        for session in open_sessions[:5]:
            lines.append("    " + _session_line(session))
        if len(open_sessions) > 5:
            lines.append(f"    … {len(open_sessions) - 5} weitere")
        lines.append(
            "  Ohne session_id nimmt das Tool die zuletzt gestartete Session — bei "
            "parallelen Sessions die falsche."
        )
        lines.append('  Nutze bughunt(op="list") für Details.')
    else:
        cached = _get_cached("recent_sessions")
        if cached:
            lines.append(cached)
        else:
            try:
                sessions = core.list_sessions()
            except Exception:  # noqa: BLE001
                sessions = []
            if sessions:
                ids = ", ".join(s.get("session_id", "?") for s in sessions[:3])
                text = f"  Letzte Sessions: {ids}"
                lines.append(text)
                lines.append('  Nutze bughunt(op="history", limit=5) für Details.')
                _set_cached("recent_sessions", "\n".join(lines[-2:]))

    if len(lines) == 1:
        return "[BUG-HUNT PLUGIN]\n  (keine aktiven Sessions)"
    return "\n".join(lines)


# ─── Deduplizierungs-Cache für Auto-Findings (🔴 F3) ─────────────────
_AUTO_FINDING_CACHE: dict[str, float] = {}
_AUTO_FINDING_TTL = 300  # 5 Minuten


#: R14-14: Obergrenze je Security-Lauf, jetzt benannt statt als Literal ``[:20]``.
_AUTO_SECURITY_CAP = 20


def _auto_stats(**extra) -> dict:
    """Einheitliche Rueckgabe von ``_auto_create_findings_from_security``.

    R14-14: die Funktion hatte vier nackte ``return`` (None) — der Aufrufer
    haette auf einem None-Dict gearbeitet. Jetzt gibt jeder Pfad Zahlen zurueck.
    """
    base = {"added": 0, "dropped": 0, "capped": 0, "candidates": 0,
            "rejected_verify": 0, "duplicate_title": 0, "baseline_suppressed": 0}
    base.update(extra)
    return base


def _auto_create_findings_from_security(result_str: str, args: dict) -> dict:
    """🔴 F3: Erzeugt BugHunt-Findings aus analysis_security Ergebnis.

    Mit Deduplizierung via (path + hash) — KEINE Endlosschleife.
    """
    import time

    try:
        from . import bughunt_core as core
    except ImportError:
        import bughunt_core as core

    tracker = core.get_tracker()
    if not tracker.is_active():
        return _auto_stats(skipped="kein aktiver Tracker")

    path = args.get("path", "")
    dedup_key = f"analysis_security:{path}"

    now = time.monotonic()
    last_run = _AUTO_FINDING_CACHE.get(dedup_key, 0)
    if now - last_run < _AUTO_FINDING_TTL:
        return _auto_stats(skipped="ttl")

    try:
        data = json.loads(result_str)
    except (json.JSONDecodeError, TypeError):
        return _auto_stats(skipped="kein JSON")

    findings_list = []
    if isinstance(data, dict):
        findings_section = data.get("findings", {})
        if isinstance(findings_section, dict):
            for cat, items in findings_section.items():
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict):
                            findings_list.append(item)
        elif isinstance(findings_section, list):
            # code_intel code_review(op=security_scan): flache Liste
            findings_list = [item for item in findings_section if isinstance(item, dict)]

    if not findings_list:
        return _auto_stats(skipped="keine Findings")

    # R7-11: der Cache wird erst nach erfolgreichem Parse und nur bei
    # tatsaechlichen Findings gesetzt. Vorher stand er vor dem json.loads —
    # ein kaputtes/leeres Ergebnis blendete denselben Pfad 300 s lang aus,
    # echte Findings wurden in dieser Zeit nicht angelegt.
    _AUTO_FINDING_CACHE[dedup_key] = now

    sessions = core.list_sessions()
    session = None
    new_auto_session = False
    existing_titles: set = set()

    # Zuerst die aktive Session aus dem Tracker: bei mehreren offenen Sessions
    # fuer dasselbe Projekt wuerde die Suche per Projektname eine beliebige
    # treffen und Findings in der falschen Session landen.
    active_id = getattr(core.get_tracker(), "active_session_id", None)
    if active_id:
        candidate = core.load_session(active_id)
        # R11-12: nur Sessions, die dieser Hook selbst angelegt hat. Ein
        # fremder Analyse-Lauf hat in einer Hunt-Session nichts zu suchen —
        # vorher veraenderte er deren Bilanz und P0-Zahl ohne Triage.
        if (candidate is not None
                and getattr(candidate, "scope", "") == "auto"
                and _same_project(getattr(candidate, "project", ""), path)):
            session = candidate

    if session is None:
        for s_data in sessions:
            if (s_data.get("scope") == "auto"
                    and s_data.get("status") == "open"
                    and _same_project(s_data.get("project", ""), path)):
                sid = s_data.get("session_id", "")
                if sid:
                    session = core.load_session(sid)
                    break
    if session:
        # R16-17: die Dublette ist die Fundstelle, nicht der Titel. Vorher galt
        # jeder gleiche Titel als Dublette — ein zweiter Fund in einer anderen
        # Datei verschwand still, und im selben Lauf wurde gar nicht dedupliziert.
        existing_titles = {
            (f.get("title"), f.get("file") or "", int(f.get("line") or 0))
            for f in session.findings if isinstance(f, dict)
        }
    else:
        # R7-13: der Scan gehoert zu keiner offenen Session. Vorher entstand
        # eine Session-Datei, die weder aktiv noch fuer den Aufrufer benannt
        # war — die Findings waren in der Praxis verloren. Sie wird jetzt
        # aktiv geschaltet und traegt scope=auto.
        session = core.BugHuntSession(project=path or "/unknown", scope="auto")
        new_auto_session = True

    dropped = 0
    added = 0
    # U2: Cross-Session-Baseline auch fuer Hooks-Findings. Ein Fund, der in
    # einer frueheren Session desselben Projekts als false_positive/wont_fix
    # triagiert wurde, wird nicht neu angelegt.
    baseline_lookup: dict = {}
    baseline_root = ""
    try:
        from .core import baseline as _baseline
    except ImportError:  # pragma: no cover — defekte Installation
        _baseline = None
    if _baseline is not None and _baseline.enabled():
        project_key = getattr(session, "project", "") or path
        try:
            baseline_lookup = _baseline.load_lookup(core, project_key)
            baseline_root = _baseline.baseline_root(project_key, path or project_key)
        except Exception as exc:  # noqa: BLE001 — Hook darf nicht kippen
            logger.warning("Baseline im Hook nicht verfuegbar: %s", exc)
            baseline_lookup = {}
    baseline_suppressed = 0
    # R15-19: Gegenprobe-Verwurf und Titeldublette waren unsichtbar — der
    # Rueckgabewert schloss nicht (added + dropped + capped != candidates).
    rejected_verify = 0
    duplicate_title = 0
    # R14-14: der Schnitt auf 20 war unsichtbar — der Aufrufer erfuhr nie, dass
    # weitere Treffer existierten. Die Zahl steht jetzt im Rueckgabewert.
    capped = max(0, len(findings_list) - _AUTO_SECURITY_CAP)
    if capped:
        logger.warning(
            "analysis(op=security): %d von %d Kandidaten ueber dem Cap (%d) "
            "nicht uebernommen", capped, len(findings_list), _AUTO_SECURITY_CAP,
        )
    for finding in findings_list[:_AUTO_SECURITY_CAP]:
        # R11-04: der Scanner meldet ``subprocess.run([...])`` als CRITICAL
        # Command Injection, obwohl ohne shell=True kein Interpreter im Spiel
        # ist. Die Gegenprobe entscheidet am Fundort.
        if not _verify_command_injection(finding):
            rejected_verify += 1
            continue
        raw_title = (finding.get("title") or finding.get("message")
                     or finding.get("description") or "Security Finding")
        title = f"🔴 {finding.get('severity', 'MEDIUM')}: {str(raw_title)[:80]}"
        finding_file = finding.get("file", path or "")
        finding_line = int(finding.get("line", 0) or 0)
        dedupe_key = (title[:120], finding_file, finding_line)
        if session and dedupe_key in existing_titles:
            duplicate_title += 1
            continue
        pattern_id = str(finding.get("rule") or finding.get("pattern_id") or "SECURITY_SCAN")[:40]
        evidence = str(finding.get("evidence") or finding.get("snippet")
                       or finding.get("description") or "")[:200]
        if baseline_lookup and _baseline is not None:
            fp = _baseline.fingerprint(pattern_id, finding_file, evidence, baseline_root)
            if fp in baseline_lookup:
                baseline_suppressed += 1
                continue
        try:
            f = core.Finding(
                title=title[:120],
                severity=_map_security_severity(finding.get("severity", "MEDIUM")),
                category=finding.get("category", "security"),
                file=finding_file,
                line=finding_line,
                evidence=evidence,
                pattern_id=pattern_id,
                description=str(finding.get("description", ""))[:200],
            )
            # R11-12: Herkunft ist sichtbar — auto-Findings sind von
            # Hunt-Befunden unterscheidbar (Triage per notes-Filter).
            f.notes = "auto: code_review(op=security_scan)"
            session.add_finding(f)
            # R16-17: im selben Lauf mitdeduplizieren.
            existing_titles.add(dedupe_key)
            added += 1
        except Exception as exc:
            # R12-01: vorher ``except Exception: pass`` — ein fehlgeschlagener
            # Finding-Eintrag verschwand ohne Spur. Jetzt: Log mit Titel und
            # Fehlertyp, Zaehler fuer den Aufrufer.
            dropped += 1
            logger.warning(
                "auto-finding verworfen (%s): %s — %s",
                type(exc).__name__, exc, title[:80],
            )

    if dropped:
        logger.warning("%d auto-finding(s) bei analysis(op=security) verworfen", dropped)
    # R16-15: Gegenprobe-Verwurf und Titeldublette waren zwar gezaehlt, aber
    # nirgends gemeldet — der Aufrufer erfuhr nur bei capped>0 etwas.
    if rejected_verify or duplicate_title:
        logger.info(
            "analysis(op=security): %d per Gegenprobe, %d als Titeldublette verworfen",
            rejected_verify, duplicate_title)

    core.save_session(session)
    if new_auto_session:
        # R7-13: die neue Auto-Session wird die aktive Session, damit sie in
        # Status-Zeile/History sichtbar ist (vorher: Datei ohne Besitzer).
        tracker.start(session.session_id)
    return {
        "added": added,
        "dropped": dropped,
        "capped": capped,
        "rejected_verify": rejected_verify,
        "duplicate_title": duplicate_title,
        "baseline_suppressed": baseline_suppressed,
        "candidates": len(findings_list),
    }


_C_LIKE_SUFFIXES = frozenset({
    "js", "mjs", "cjs", "jsx", "ts", "tsx", "go", "rs", "c", "h", "cc", "cpp",
    "hpp", "java", "kt", "kts", "swift", "cs", "php", "scala", "dart", "css",
    "scss", "json5", "proto",
})
_JS_SUFFIXES = frozenset({"js", "mjs", "cjs", "jsx", "ts", "tsx"})
_HASH_SUFFIXES = frozenset({
    "py", "pyi", "pyx", "sh", "bash", "zsh", "ksh", "rb", "pl", "pm", "yml",
    "yaml", "toml", "cfg", "ini", "conf", "ps1", "r", "jl", "ex", "exs", "nim",
    "tf", "hcl", "mk", "dockerfile", "env",
})


def _language_for(path: str) -> str:
    """Dateiendung als Sprachkuerzel (``app.tsx`` -> ``tsx``)."""
    name = str(path or "").rsplit("/", 1)[-1]
    if "." not in name:
        return ""
    return name.rsplit(".", 1)[-1].lower()


def _regex_can_start(line: str, i: int) -> bool:
    """Steht das ``/`` an einer Stelle, an der JS ein RegExp-Literal erlaubt?"""
    j = i - 1
    while j >= 0 and line[j] in " \t":
        j -= 1
    if j < 0:
        return False
    if line[j] in "=(,:[!&|?;{}":
        return True
    word = line[max(0, j - 5):j + 1].strip().lower()
    return word.endswith(("return", "typeof", "case"))


def _skip_regex(line: str, i: int) -> int:
    """Index hinter dem schliessenden ``/`` eines RegExp-Literals."""
    n = len(line)
    j = i + 1
    while j < n:
        ch = line[j]
        if ch == "\\":
            j += 2
            continue
        if ch == "[":
            j += 1
            while j < n and line[j] != "]":
                j += 2 if line[j] == "\\" else 1
            j += 1
            continue
        if ch == "/":
            return j + 1
        j += 1
    return n


def _strip_code_comment(line: str, language: str = "") -> str:
    """Schneidet einen Zeilenkommentar ab, ohne String-Literale zu zerlegen.

    Zustandsmaschine ueber ``'``, ``"`` und Backtick mit Backslash-Escapes:
    Kommentarzeichen zaehlen nur ausserhalb von Strings, und ``//`` nach einem
    Doppelpunkt ist Teil einer URL, kein Kommentar.

    R15-04: die erste Fassung schnitt am rohen Text. Ein ``//`` in
    ``f"curl http://{host}/api"`` oder ein ``#`` in ``--grep=#{issue}`` lag
    damit VOR dem echten ``shell=True`` derselben Zeile — die Gegenprobe
    verwarf einen echten Command-Injection-Fund und deckelte P0 auf P3.

    R16-03/13: die Kommentarzeichen sind sprachabhaengig. In Python ist
    ``n // 2`` eine Division, kein Kommentar — vorher wurde die Zeile dort
    abgeschnitten und ``shell=True`` dahinter unsichtbar. In JS/TS/Go ist ``#``
    kein Kommentar (private fields), und ein RegExp-Literal (``/a\\/b/``) wird
    uebersprungen statt als Kommentarbeginn gelesen. Ohne Sprachangabe bleibt
    das alte, konservative Verhalten (beide Zeichen duerfen Kommentar sein).
    """
    lang = (language or "").lower().lstrip(".")
    slash_is_comment = lang not in _HASH_SUFFIXES
    hash_is_comment = lang not in _C_LIKE_SUFFIXES
    js_like = lang in _JS_SUFFIXES
    quote = None
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            i += 1
            continue
        if ch == "#" and hash_is_comment:
            return line[:i]
        if ch == "/" and i + 1 < n:
            nxt = line[i + 1]
            if nxt == "/" and slash_is_comment:
                if i > 0 and line[i - 1] == ":":
                    i += 2
                    continue
                return line[:i]
            if js_like and nxt not in ("/", "*") and _regex_can_start(line, i):
                i = _skip_regex(line, i)
                continue
        i += 1
    return line


def _verify_command_injection(finding: dict) -> bool:
    """True = Befund behalten (R11-04).

    Der Scanner meldet ``subprocess.run(["grep", ...])`` als CRITICAL Command
    Injection, obwohl eine Liste ohne ``shell=True`` keinen Shell-String bildet.
    Die Gegenprobe liest die Fundstelle: nur ``shell=True`` oder eine
    String-Konkatenation zaehlen. Ohne lesbare Fundstelle bleibt der Befund
    stehen (im Zweifel nicht verwerfen).
    """
    rule = str(finding.get("rule") or finding.get("pattern_id") or "").upper()
    title = str(finding.get("title") or "").upper()
    # R14-13: S023 ist die Pattern-ID der Command-Injection-Regel — sie fiel
    # durch diesen Filter, die Gegenprobe lief fuer Preset-Treffer also nie.
    # R16-01: S010 ("subprocess mit shell=True") ist dasselbe Muster und lief
    # aus demselben Grund vorbei; Titel mit SHELL-Bezug zaehlen ebenfalls, damit
    # neue Pattern-IDs nicht wieder durchfallen.
    if not (rule.startswith(("S023", "S010"))
            or "COMMAND" in rule or "SHELL" in rule
            or "COMMAND INJECTION" in title or "SHELL=TRUE" in title
            or "SHELL INJECTION" in title):
        return True
    file = finding.get("file") or ""
    line = finding.get("line") or 0
    if not file or not line:
        return True
    try:
        with open(file, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except OSError:
        return True
    try:
        line = int(line)
    except (TypeError, ValueError):
        return True
    # R14-13: der Vergleich lief ueber rohen Text — ein Kommentar, der
    # "shell=True" nur beschreibt, bestaetigte den Befund. Kommentare zaehlen
    # nicht mehr. R16-03: welche Zeichen Kommentar sind, haengt von der Sprache
    # ab (Python kennt kein "//"-Kommentar, JS kein "#").
    lang = _language_for(file)
    window = [_strip_code_comment(x, lang) for x in lines[max(0, line - 3):line + 3]]
    snippet = "".join(window)
    if "shell=True" in snippet or "shell = True" in snippet:
        return True
    # R16-01: nach dem Entfernen der Kommentare entscheidet der bereinigte Code.
    # Steht dort noch ein Shell-Aufruf (auch mit Variable statt True), bleibt der
    # Befund; ein Treffer, der NUR im Kommentar stand, faellt weg.
    lowered = snippet.lower()
    if "shell" in lowered and ("subprocess." in snippet or "popen" in lowered
                               or "os.system" in snippet):
        return True
    if "subprocess." in snippet and "[" in snippet and "shell" not in lowered:
        return False
    if "subprocess." in snippet or "os.system" in snippet:
        return True
    return False


def _map_security_severity(sev: str) -> str:
    """Map security scan severity to P-Level."""
    sev_map = {"CRITICAL": "P0", "HIGH": "P1", "MEDIUM": "P2", "LOW": "P3", "INFO": "INFO"}
    return sev_map.get(sev.upper(), "P2")


# ======================================================================
# Hook: on_post_tool_call (erweitert)
# ======================================================================

def _dispatcher_tool_name(tool_name: str, args: Any) -> str:
    """Loest den Dispatcher-Namen in den Legacy-Namen auf (R4-02, R5-05).

    Hermes ruft im Default ``bughunt`` mit ``op`` im Argument. Der Hook matchte
    nur ``bug_hunt_*``/``code_*`` — der Tracker blieb leer und die
    F3-Auto-Findings feuerten nie. Aus ``bughunt`` + ``op=scan`` wird
    ``bug_hunt_scan``.

    R5-05: der ``bughunt``-Dispatcher wird auf seine Legacy-Namen aufgeloest.
    Seit der Konsolidierung loest ``code_review`` + ``op=security_scan`` auf den
    internen Namen ``analysis_security`` auf: die Auto-Findings haengen an
    diesem Token, die Security-Quelle ist aber code_intel (die analysis-Domain
    ist entfernt).
    """
    op = args.get("op") if isinstance(args, dict) else ""
    if tool_name == "code_review" and op == "security_scan":
        return "analysis_security"
    prefixes = {
        "bughunt": "bug_hunt_",
    }
    prefix = prefixes.get(tool_name)
    if prefix and op:
        return f"{prefix}{op}"
    return tool_name


def _same_project(session_project: str, path: str) -> bool:
    """Gehoeren Session-Projekt und Scan-Pfad zusammen? (R5-14)

    Ohne diese Pruefung landeten Auto-Findings eines Scans in Projekt B in der
    offenen Session von Projekt A, weil irgendeine aktive Session existierte.
    """
    if not session_project or not path:
        return True
    try:
        proj = Path(session_project).resolve()
        target = Path(path).resolve()
    except (OSError, RuntimeError, ValueError):
        return False
    return target == proj or proj in target.parents or target in proj.parents


def on_post_tool_call(**kwargs: Any) -> None:
    """Track code_* and bug_hunt_* tool calls for the active session.

    🔴 F3: Auto-Findings aus analysis_security mit Deduplizierung via Hash.
    """
    try:
        from . import bughunt_core as core  # Hermes Runtime (Package)
    except ImportError:
        import bughunt_core as core  # pytest (top-level Import)
    tracker = core.get_tracker()
    if not tracker.is_active():
        return

    tool_name = kwargs.get("tool_name", "")
    # R4-02: Dispatcher + op -> Legacy-Name (siehe _dispatcher_tool_name).
    tool_name = _dispatcher_tool_name(tool_name, kwargs.get("args"))
    if not tool_name.startswith(("code_", "bug_hunt_", "mcp_chrome_devtools_")):
        # 🔴 F3: Auch analysis_security verarbeiten
        if tool_name != "analysis_security":
            return

    args = kwargs.get("args", {})
    result = kwargs.get("result", "")
    if _is_error_result(result):
        return

    tracker.track_tool(tool_name, args, kwargs.get("status", "ok"))
    if isinstance(args, dict):
        path = args.get("path", "")
        if path and isinstance(path, str):
            tracker.track_file(path)

    # 🔴 F3: Auto-Findings aus analysis_security (mit Deduplizierung)
    _hook_stats: dict = {}
    if tool_name == "analysis_security" and isinstance(result, str) and len(result) > 20:
        _hook_stats = _auto_create_findings_from_security(result, args)
    if _hook_stats.get("capped"):
        logger.info("auto-findings: %s", _hook_stats)


# ======================================================================
# Auto-Deduction: Findings → Shared Patterns
# ======================================================================

# Mapping: Code-Kontext → scan_query (P2b Heuristik)
_CONTEXT_PATTERNS: List[tuple] = [
    # try/except silent catch
    (r"except\s+\w*\s*:\s*pass", "except.*?:\\s*pass", "Silent Catch"),
    (r"except\s*:", r"except\s*:", "Bare Except"),
    # console.log/warn/error
    (r"console\.\s*(log|warn|error)\s*\(", r"console\.(log|warn|error)\(", "Console Log"),
    # execSync / exec
    (r"execSync\s*\(", r"execSync\(", "execSync Call"),
    (r"\bexec\s*\(", r"\bexec\s*\(", "exec Call"),
    # Timer
    (r"setTimeout\s*\(", r"setTimeout\(", "setTimeout"),
    (r"setInterval\s*\(", r"setInterval\(", "setInterval"),
    # eval
    (r"\beval\s*\(", r"\beval\s*\(", "eval Call"),
    # child_process
    (r"(spawn|fork|execFile)\s*\(", r"(spawn|fork|execFile)\(", "Child Process"),
    # SQL-Injection (Template-Strings in Query)
    (r"SELECT\s+.*FROM.*\+", r"SELECT.*FROM.*\\+", "SQL Concatenation"),
    # print() debugging
    (r"print\s*\(.*['\"]debug", r"print\\(.*['\\\"]debug", "Debug Print"),
    (r"print\s*\(.*[a-z]", r"print\\(.*[a-z]", "print() Debug"),
]

# Datei-Extension → scan_language Mapping
_EXTENSION_LANGUAGE: dict = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".rb": "ruby",
    ".php": "php",
}

# Datei-Extension → scan_file_glob Mapping
_EXTENSION_GLOB: dict = {
    ".py": "**/*.py",
    ".ts": "**/*.{ts,tsx}",
    ".tsx": "**/*.{ts,tsx}",
    ".js": "**/*.{js,jsx}",
    ".jsx": "**/*.{js,jsx}",
    ".go": "**/*.go",
    ".rs": "**/*.rs",
    ".java": "**/*.java",
    ".rb": "**/*.rb",
    ".php": "**/*.php",
}


def _deduce_scan_query(evidence: str) -> tuple[str, str]:
    """Extrahiert scan_query und Pattern-Name aus Evidence-Text.

    Nutzt Code-Kontext-Heuristiken statt Regex auf evidence:
    - try/except → except.*?:
    - console.log → console\\.(log|warn|error)\\(
    - execSync → execSync\\(

    Args:
        evidence: Evidence-Text aus Finding

    Returns:
        Tuple (scan_query, pattern_name)
    """
    if not evidence:
        return ("", "")

    ev = evidence.strip()

    # Pattern-Matching gegen Code-Kontext
    for ctx_regex, scan_query, name in _CONTEXT_PATTERNS:
        if re.search(ctx_regex, ev, re.IGNORECASE):
            return (scan_query, name)

    # Fallback: ersten Function-Call oder Keyword extrahieren
    m = re.search(r'([a-zA-Z_]\w*(?:\s*\([\'\"])?)', ev)
    if m:
        word = m.group(1).rstrip("('\"")
        if word:
            # Escape für grep: Function-Call
            escaped = re.escape(word)
            return (f"{escaped}\\(", word)

    # Letzter Fallback: erste 50 Zeichen der evidence
    return (re.escape(ev[:50].strip()), ev[:30])


def _deduce_language(file_path: str) -> tuple[str, str]:
    """Leitet scan_language und scan_file_glob aus Datei-Extension ab.

    Args:
        file_path: Dateipfad aus Finding

    Returns:
        Tuple (scan_language, scan_file_glob)
    """
    if not file_path:
        return ("", "")

    ext = None
    for known_ext in sorted(_EXTENSION_LANGUAGE.keys(), key=len, reverse=True):
        if file_path.endswith(known_ext):
            ext = known_ext
            break

    if ext:
        return (
            _EXTENSION_LANGUAGE.get(ext, ""),
            _EXTENSION_GLOB.get(ext, f"**/*{ext}"),
        )
    return ("", "")


def _deduce_category_from_severity(severity: str) -> str:
    """Leitet eine sinnvolle Kategorie aus der Severity ab."""
    if severity == "P0":
        return "security"
    elif severity == "P1":
        return "code-quality"
    elif severity == "P2":
        return "code-quality"
    elif severity == "P3":
        return "code-quality"
    return "other"


def _pattern_key(name, scan_query, scan_file_glob) -> str:
    """Vergleichsschluessel fuer abgeleitete Patterns (R14-01)."""
    return "\x00".join((
        str(name or "").strip().lower(),
        str(scan_query or "").strip(),
        str(scan_file_glob or "").strip(),
    ))


def _pattern_content_keys() -> set[str]:
    """Alle vorhandenen Pattern-Keys — einmal geladen, nicht pro Finding."""
    from code_intel.bughunt._compat.patterns import list_all_patterns

    try:
        patterns = list_all_patterns()
    except Exception:  # noqa: BLE001 - Dedupe darf den Hook nicht kippen
        return set()
    return {
        _pattern_key(p.get("name"), p.get("scan_query"), p.get("scan_file_glob"))
        for p in patterns
    }


def _auto_deduce_patterns(session) -> List[str]:
    """Analysiert alle Findings einer Session und deduziert Shared Patterns.

    Für jedes Finding das genug Kontext hat (file, evidence, pattern_id):
    1. scan_query aus Evidence extrahieren
    2. scan_language + scan_file_glob aus file path ableiten
    3. Kategorie, Severity und Beschreibung aus Finding übernehmen
    4. Pattern via save_pattern() im Shared Repository registrieren

    Args:
        session: BugHuntSession-Objekt mit findings

    Returns:
        Liste der gespeicherten Pattern-IDs
    """
    from code_intel.bughunt._compat.patterns import PatternStoreCorrupt, save_pattern

    created_patterns = []
    # R15-30: save_pattern kann seit R13/R14 neben ValueError auch
    # PatternStoreCorrupt und TimeoutError werfen.
    # R16-14: vorher landeten ALLE Ausnahmen in einem Zaehler und derselben
    # debug-Zeile — ein AttributeError aus dem eigenen Code sah aus wie eine
    # abgelehnte Validierung, und nur der erste Grund wurde genannt.
    # Jetzt getrennt: erwartbare Ablehnung (skip_reasons) vs. Programmfehler
    # (program_errors, eigener Log-Level mit Traceback).
    skip_reasons: Counter[str] = Counter()
    program_errors: Counter[str] = Counter()
    # R14-01: der Kommentar weiter unten versprach eine Dedupe-Pruefung, die
    # im Code fehlte — jeder Abschluss schrieb weitere Kopien in denselben
    # Store (3922 Eintraege, 200 eindeutig). Der Index wird einmal geladen.
    known_keys = _pattern_content_keys()

    for f in session.findings:
        if not isinstance(f, dict):
            # Finding-Objekt → Dict konvertieren
            if hasattr(f, 'to_dict'):
                f = f.to_dict()
            elif hasattr(f, '__dict__'):
                f = f.__dict__
            else:
                continue

        title = f.get("title") or f.get("name", "")
        evidence = f.get("evidence") or f.get("match", "")
        file_path = f.get("file") or f.get("file_path", "")
        f.get("pattern_id", "")
        severity = f.get("severity", "P2")
        category = f.get("category", "")
        description = f.get("description", "")
        suggested_fix = f.get("suggested_fix") or f.get("fix_description", "")
        source_session = f.get("session_id") or (session.session_id if hasattr(session, 'session_id') else "")
        source_project = getattr(session, 'project', '')

        # Brauchen mindestens Titel und entweder evidence oder file_path
        if not title and not evidence:
            continue

        # scan_query aus Evidence ableiten
        scan_query, deduced_name = _deduce_scan_query(evidence)
        if not scan_query:
            continue

        # scan_language + scan_file_glob aus Datei-Extension
        scan_language, scan_file_glob = _deduce_language(file_path)

        # Kategorie: Finding oder deduced
        bh_categories = [category] if category else ["other"]
        if category:
            analysis_categories = [category]
        else:
            analysis_categories = [_deduce_category_from_severity(severity)]

        # Severity: max P1 für auto-deduced (zu riskant für automatische P0)
        final_severity = severity
        if severity == "P0":
            final_severity = "P1"

        try:
            pattern_data = {
                "name": title or deduced_name,
                "category": category or deduced_name[:30],
                "severity": final_severity,
                "description": description or f"Auto-deduced from finding: {title}",
                "scan_type": "grep",
                "scan_query": scan_query,
                "scan_file_glob": scan_file_glob,
                "scan_language": scan_language,
                "fix_description": suggested_fix,
                "analysis_depth": 2,
                "analysis_kinds": analysis_categories,
                "auto_analysis": True,
                "bughunt_categories": bh_categories,
                "source_plugin": "bughunt",
                "source_session": source_session,
                "source_project": source_project,
                "source_finding_id": f.get("id", "") if isinstance(f, dict) else "",
            }
            # Prüfen, ob das Pattern schon existiert (name + scan_query + glob).
            key = _pattern_key(pattern_data["name"], scan_query, scan_file_glob)
            if key in known_keys:
                continue
            pid = save_pattern(pattern_data)
            known_keys.add(key)
            created_patterns.append(pid)
        except (ValueError, TimeoutError) as e:
            skip_reasons[f"{type(e).__name__}: {e}"] += 1
            logger.debug("bughunt: pattern deduction skipped for %s: %s", title, e)
        except PatternStoreCorrupt as e:
            skip_reasons[f"{type(e).__name__}: {e}"] += 1
        except OSError as e:
            skip_reasons[f"OSError: {e}"] += 1
        except Exception as e:  # noqa: BLE001 — Programmfehler: sichtbar machen
            program_errors[f"{type(e).__name__}: {e}"] += 1
            if sum(program_errors.values()) <= 3:
                # Erste drei mit Traceback, der Rest wird gezaehlt (kein
                # Log-Spam bei einem systematischen Fehler).
                logger.exception(
                    "bughunt: Programmfehler bei der Pattern-Ableitung (%s)", title)

    skipped = sum(skip_reasons.values())
    if skipped:
        # Einmal pro Lauf, nicht pro Finding — und nicht im debug-Level.
        logger.warning(
            "bughunt: %d Pattern(s) nicht abgeleitet — %s",
            skipped,
            "; ".join(f"{reason} ({n}x)" for reason, n in skip_reasons.most_common(3)),
        )
    if program_errors:
        # R16-14: das ist ein Bug im Plugin, kein Datenproblem. Auf error-Level,
        # damit es in der Konsole und im Journal steht.
        logger.error(
            "bughunt: %d Finding(s) an einem Programmfehler gescheitert — %s",
            sum(program_errors.values()),
            "; ".join(f"{reason} ({n}x)" for reason, n in program_errors.most_common(3)),
        )

    return created_patterns
