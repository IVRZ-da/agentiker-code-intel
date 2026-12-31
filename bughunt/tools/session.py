"""Bug-Hunt Session Tools — Start, Finding, List, Close, Triage, Report, Export, Stats."""

import json
import logging
import os
import re
import uuid
from pathlib import Path
from typing import Any, Optional

from . import base  # noqa: F401

logger = logging.getLogger(__name__)


#: R19-A4/A5: eine Stelle fuer gekuerzte Argumente in Fehlertexten und
#: Antworten. Lokaler Name bleibt ``_short``, damit bestehende Aufrufe und
#: Tests unveraendert greifen.
_short = base.short_arg


def _session_load_reason(session_id: str) -> str:
    """Grund, warum eine *existierende* Session nicht ladbar ist ("" = keiner).

    R1 (0.6.33): auch von ``bug_hunt_list``/``bug_hunt_delete`` genutzt, damit
    eine unlesbare Datei sichtbar bleibt, statt als "nicht gefunden" zu gelten.
    """
    try:
        from ..core.persistence import session_load_error
        return session_load_error(session_id) or ""
    except Exception:  # pragma: no cover — Core-Fassade ohne den Helfer
        logger.debug("session_load_error nicht verfuegbar", exc_info=True)
        return ""


def _invalid_id_error(session_id: str) -> str:
    """Meldung fuer formal ungueltige IDs ("" = gueltig). 0.6.167."""
    try:
        from ..core.persistence import session_id_validation_error
        return session_id_validation_error(session_id) or ""
    except Exception:  # pragma: no cover — Core-Fassade ohne den Helfer
        logger.debug("session_id_validation_error nicht verfuegbar", exc_info=True)
        return ""


def _load_session(core, session_id: str) -> tuple[Any, str]:
    """Session laden oder ``(None, Fehlerantwort)``.

    B-05: ``load_session`` liefert fuer "Datei fehlt" und "Datei kaputt" beide
    ``None``. Die Unterscheidung kommt aus ``session_load_error`` — sonst
    melden die Tools einen korrupten Bestand als "nicht gefunden" und der
    Agent legt eine neue Session an, statt die Datei zu retten.
    0.6.167: eine formal ungueltige ID (z.B. die 70-Zeichen-Host-ID
    ``local-<sha256>``) ist kein kaputter Bestand — eigene Meldung ohne
    "Die Datei bleibt erhalten".
    """
    invalid = _invalid_id_error(session_id)
    if invalid:
        return None, base._err(invalid)
    session = core.load_session(session_id)
    if session is not None:
        return session, ""
    reason = _session_load_reason(session_id)
    if reason:
        return None, base._err(
            f"Session {_short(session_id)} unlesbar: {reason}. Die Datei bleibt erhalten "
            "— Speichern bricht ab statt sie zu ueberschreiben. Reparieren oder "
            "mit bughunt(op='delete', hunt_id=...) entfernen und neu anlegen."
        )
    return None, base._err(f"Session {_short(session_id)} nicht gefunden")

# ======================================================================
# Phase 2: Basic Tools
# ======================================================================

def bug_hunt_start(args: dict, **kwargs) -> str:
    """Start a new bug-hunt session."""
    core = base._get_core()
    project = str(args.get("project") or "").strip()
    if not project:
        return base._err("project ist erforderlich — Pfad oder Name des zu scannenden Projekts")
    # R11-14: start prueft mit expanduser, speicherte aber das Rohargument.
    # Ein '~' landete unexpandiert in der Session, der Scan expandiert nicht
    # und meldete "Projektpfad existiert nicht". Beide Seiten sehen jetzt
    # denselben Pfad.
    project = str(Path(project).expanduser())
    scope = args.get("scope", "quick")
    valid_scopes = {"quick", "comprehensive", "custom"}
    # R19-B5: die Handlerebene prueft selbst. Vorher warf ``scope=['quick']``
    # einen TypeError (unhashable list) aus dem Handler — der Envelope fehlte
    # komplett. Nur der Dispatcher prueft Typen; Hooks und direkte Aufrufe
    # umgehen ihn.
    if not isinstance(scope, str):
        return base._err(
            f"scope muss ein String sein (erhalten: {type(scope).__name__})"
        )
    scope = scope.strip() or "quick"
    if scope not in valid_scopes:
        return base._err(f"scope muss eine sein von: {', '.join(sorted(valid_scopes))}")
    focus_areas = args.get("focus_areas", [])
    if focus_areas in (None, ""):
        focus_areas = []
    if not isinstance(focus_areas, (list, tuple)):
        return base._err(
            f"focus_areas muss eine Liste sein (erhalten: {type(focus_areas).__name__})"
        )
    focus_areas = [str(f) for f in focus_areas]
    # R9-30: sieht der Wert wie ein Pfad aus, muss er einer sein. Ein Tippfehler
    # legte bisher still eine Session an, deren Scans alle ins Leere liefen.
    # Bewusst Warnung statt Fehler: der Pfad darf auch erst spaeter entstehen.
    project_warning = ""
    if "/" in project or project.startswith((".", "~")):
        invalid = core.validate_path(project)
        if invalid:
            return base._err(f"project ungueltig: {invalid}")
        if not Path(project).expanduser().is_dir():
            project_warning = (
                f"project ist kein Verzeichnis: {project} — Pfad pruefen, "
                "sonst finden die Scans nichts"
            )
    session = core.BugHuntSession(project=project, scope=scope, focus_areas=focus_areas)
    core.save_session(session)
    tracker = core.get_tracker()
    tracker.start(session.session_id)

    # R9-18: der Aufraeumer hatte keinen Aufrufer; der Bestand wuchs unbegrenzt
    # (20+ offene Sessions in der Live-Datenbank). Laeuft nach dem Speichern,
    # die neue Datei ist die juengste und damit geschuetzt.
    # Welle 1 (0.6.160): was entfernt bzw. wegen offener Findings geschont
    # wurde, steht in der Antwort — vorher nur logger.debug.
    cleanup_report: dict = {}
    try:
        core.cleanup_old_sessions(report=cleanup_report)
    except TypeError:  # pragma: no cover — aeltere Core-Fassade ohne report
        try:
            core.cleanup_old_sessions()
        except Exception as e:  # noqa: BLE001
            logger.debug("cleanup_old_sessions: %s", e)
    except Exception as e:  # noqa: BLE001 — Aufraeumen darf den Start nie blockieren
        logger.debug("cleanup_old_sessions: %s", e)

    cleanup_info: dict = {}
    if cleanup_report.get("deleted"):
        cleanup_info["removed_sessions"] = cleanup_report["deleted"][:10]
        cleanup_info["removed_count"] = len(cleanup_report["deleted"])
    if cleanup_report.get("protected"):
        cleanup_info["kept_open_findings"] = cleanup_report["protected"][:10]
        cleanup_info["kept_count"] = len(cleanup_report["protected"])

    # Optional: plan_follow integration (silent skip if not loaded)
    plan_result = base._try_create_bughunt_plan(project, session.session_id, scope)
    plan_info = {}
    if plan_result:
        plan_info = {
            "plan_created": True,
            "plan_goal": plan_result.get("goal", ""),
            "plan_status": "Ein Bug-Hunt Plan wurde erstellt. "
                           "Nutze plan_current() für den aktuellen Task.",
        }

    return base._ok({
        "session_id": session.session_id, "project": project, "scope": scope,
        "focus_areas": focus_areas, "session_status": "open", "findings_count": 0,
        **plan_info,
        **({"cleanup": cleanup_info} if cleanup_info else {}),
        **({"warning": project_warning} if project_warning else {}),
        "instruction": (
            "Möchtest du automatische Scans ausführen? Rufe bughunt(op='scan', "
            "hunt_id=..., patterns=['security'] oder ['S001','C001']) auf. "
            "Oder erfasse Findings manuell mit bughunt(op='finding', ...)."
        ),
    })


#: R14-18: Feldlaengen. Ein 100-KB-Titel landete ungekuerzt in jeder
#: Listen-/Report-Antwort (list 225 KB, stats 100 KB).
_FIELD_LIMITS = {"title": 200, "description": 4000, "evidence": 4000, "file": 1024}


def _field_error(args: dict) -> str:
    """Rueckgabe: Fehlertext oder "" — Laenge und Steuerzeichen pruefen."""
    for field, limit in _FIELD_LIMITS.items():
        value = args.get(field)
        if not isinstance(value, str):
            continue
        if len(value) > limit:
            return f"{field} ist zu lang ({len(value)} > {limit} Zeichen)"
        if any(ch < " " and ch not in "\n\t" for ch in value):
            return f"{field} enthaelt Steuerzeichen (z. B. NUL)"
    return ""


def _line_value(raw: Any) -> int:
    """Zeile als ``int`` (R20-B3).

    ``_line_error`` prueft den Wert, gespeichert wurde aber der Rohwert:
    ``"3"`` und ``3`` waren damit zwei Findings fuer dieselbe Zeile, weil
    ``_index_key`` typgenau vergleicht.
    """
    if raw in (None, ""):
        return 0
    try:
        return int(float(raw))
    except (TypeError, ValueError):  # pragma: no cover - von _line_error abgefangen
        return 0


def _filter_error(core: Any, args: dict) -> Optional[str]:
    """Filterwerte der Liste pruefen (R20-B1).

    Vorher gingen sie roh an ``BugHuntSession.get_findings``: ``severity=5``
    warf ``AttributeError: 'int' object has no attribute 'upper'``, waehrend
    ``status=5`` still ``count: 0`` lieferte — zwei Antworten auf denselben
    Eingabefehler. Unbekannte Werte sind jetzt ein Envelope-Fehler.
    """
    severity = args.get("severity")
    if severity not in (None, ""):
        allowed = list(getattr(core, "SEVERITY_VALUES", ()) or ())
        if (not isinstance(severity, str) or not allowed
                or severity.strip().upper() not in allowed):
            return (f"Ungueltige severity: {severity!r} — erlaubt: "
                    f"{', '.join(allowed) or 'P0, P1, P2, P3, INFO'}")
    for field, attr in (("status", "FINDING_STATUSES"),
                        ("category", "FINDING_CATEGORIES")):
        raw = args.get(field)
        if raw in (None, ""):
            continue
        if not isinstance(raw, str):
            return f"{field} muss Text sein (war {type(raw).__name__})"
        allowed = list(getattr(core, attr, ()) or ())
        if field == "status":
            # Sammelfilter der Liste: "closed" deckt alle abgeschlossenen
            # Status (get_findings wertet ihn speziell aus), "all" hebt auf.
            try:
                from ..core.model import CLOSED_FINDING_STATUSES

                allowed += [str(s) for s in CLOSED_FINDING_STATUSES]
            except Exception:  # pragma: no cover - aeltere Core-Staende
                pass
            allowed += ["closed", "all"]
        if allowed and raw.strip().lower() not in {str(a).lower() for a in allowed}:
            return (f"Ungueltige {field}: {raw!r} — erlaubt: "
                    f"{', '.join(sorted(map(str, allowed)))}")
    raw_file = args.get("file")
    if raw_file not in (None, "") and not isinstance(raw_file, str):
        return f"file muss Text sein (war {type(raw_file).__name__})"
    return None


def _line_error(args: dict) -> str:
    """``line`` pruefen — Rueckgabe: Fehlertext oder "" (R19-B5).

    Ohne diese Pruefung nahm der Handler ``float('nan')`` an; der Wert landete
    als ``"line": NaN`` in der Session-Datei (bis 0.6.57 ohne ``allow_nan=False``
    sogar gueltig geschrieben, danach als Ausnahme aus dem Handler). Der
    Dispatcher prueft ``integer`` — Hooks und direkte Aufrufe umgehen ihn.
    """
    raw = args.get("line", 0)
    if raw in (None, ""):
        return ""
    if isinstance(raw, bool):
        return "line muss eine ganze Zahl sein (bool erhalten)"
    try:
        value = int(raw)
    except (TypeError, ValueError, OverflowError):
        return f"line muss eine ganze Zahl sein (erhalten: {raw!r})"
    if isinstance(raw, float) and not float(raw).is_integer():
        return f"line muss eine ganze Zahl sein (erhalten: {raw!r})"
    if value < -1 or value > 10_000_000:
        return f"line ausserhalb des Bereichs [-1, 10000000]: {value}"
    return ""


def bug_hunt_finding(args: dict, **kwargs) -> str:
    """Add a finding to a session."""
    core = base._get_core()
    session_id = base.hunt_session_id(args)
    if not session_id:
        return base._err("hunt_id ist erforderlich — Session-ID aus bughunt(op=start)")
    session, error = _load_session(core, session_id)
    if error:
        return error
    # R9-28: in eine geschlossene Session gehoert kein neuer Befund. Vorher
    # nahm das Tool ihn an, der Report zaehlte ihn nie und niemand sah ihn.
    if str(getattr(session, "status", "open")) != "open":
        return base._err(
            f"Session {base.short_arg(session_id)} ist geschlossen "
            f"(seit {session.closed_at or 'unbekannt'}). "
            "Neue Findings brauchen eine offene Session: bughunt(op='start', project=...)."
        )
    severity = core.normalize_severity(args.get("severity", "P2"))
    if not core.Finding.validate_severity(severity):
        return base._err(
            f"Ungültige severity: {severity}. Erlaubt: {', '.join(core.SEVERITY_VALUES)} "
            "(P4 wird als INFO gespeichert)"
        )
    category = args.get("category", "other")
    if category not in core.FINDING_CATEGORIES:
        return base._err(
                f"Ungültige category: {category} — erlaubt: "
                f"{', '.join(sorted(core.FINDING_CATEGORIES))}")
    # R14-18: Laenge/Steuerzeichen VOR dem Anlegen pruefen.
    field_error = _field_error(args)
    if field_error:
        return base._err(f"finding abgelehnt: {field_error}")
    line_error = _line_error(args)
    if line_error:
        return base._err(f"finding abgelehnt: {line_error}")
    title = str(args.get("title") or "").strip()
    if not title:
        return base._err("title ist erforderlich")
    finding = core.Finding(
        title=title, severity=severity, category=category,
        file=args.get("file", ""), line=_line_value(args.get("line")),
        # R4-01: evidence ist ein eigener Parameter. Vorher wurde description
        # doppelt gespeichert und der Report druckte die Beschreibung als Beweis.
        description=args.get("description", ""),
        evidence=args.get("evidence") or args.get("description", ""),
        # B11/R5: status setzt bug_hunt_triage, den Fix-Vorschlag bug_hunt_fix,
        # pattern_id der Scan-Runner — als Parameter hier mitzuzaehlen sprengte
        # das 8er-Budget ohne Mehrwert (R4-01 tauscht pattern_id gegen evidence).
        pattern_id="",
        suggested_fix="", status="open",
    )
    finding_id, created = session.add_finding_unique(finding)
    core.save_session(session)
    # R7-08: save_session schreibt den gemergten Plattenstand in die Session
    # zurueck. Hat ein paralleler Prozess denselben Treffer zuerst gespeichert,
    # ist die eben vergebene id dort nicht vorhanden — dann auf den
    # ueberlebenden Eintrag mappen, statt eine tote id zurueckzugeben.
    survivor_ids = {f.get("id") for f in session.findings if isinstance(f, dict)}
    if finding_id not in survivor_ids:
        try:
            from ..core.model import is_same_finding
        except ImportError:  # pragma: no cover — Fallback im Tool-Dispatch
            is_same_finding = None
        twin = None
        if is_same_finding is not None:
            twin = next((f for f in session.findings
                         if isinstance(f, dict) and is_same_finding(f, finding.to_dict())), None)
        if twin is not None:
            finding_id, created = twin.get("id"), False
    survivor = next((f for f in session.findings
                     if isinstance(f, dict) and f.get("id") == finding_id), {})
    # B-03: save_session mergt einen identischen Zwilling feldweise in den
    # Platten-Eintrag. Der Aufrufer soll sehen, dass seine Daten (Severity,
    # evidence, notes) uebernommen wurden — sonst wirkt die Antwort wie ein
    # reines Duplikat und der Befund scheint verloren.
    merged_from = list(survivor.get("merged_from") or [])
    tracker = core.get_tracker()
    if finding.file:
        tracker.track_file(finding.file)
    instruction = ""
    if finding.severity in ("P0", "P1"):
        instruction = "P0/P1 Finding. Triage via bug_hunt_triage() oder Fix via bug_hunt_verify()."
    payload = {"finding_id": finding_id, "title": title, "severity": severity,
               "finding_status": "open", "created": created,
               "merged": bool(merged_from),
               "total_findings": len(session.findings),
               "instruction": instruction}
    if merged_from:
        payload["merged_from"] = merged_from
        payload["note"] = (
            "ein identischer Eintrag lag bereits auf der Platte; die Daten "
            "dieses Findings wurden feldweise hineingemergt (id des "
            "Platten-Eintrags bleibt)."
        )
    if not created:
        # Vorher kam hier "status: open" mit der id des bestehenden Eintrags —
        # der Aufrufer hielt den neuen Befund fuer gespeichert (66223f0b).
        existing = next((f for f in session.findings if f.get("id") == finding_id), {})
        payload["finding_status"] = existing.get("status", "open")
        payload["duplicate"] = True
        payload.setdefault("note", (
            "an identical finding (same file, line, column, pattern_id and title) "
            "already exists — nothing was stored. Vary the title to add a separate finding."
        ))
    return base._ok(payload)


def bug_hunt_list(args: dict, **kwargs) -> str:
    """List findings for a session, filterable."""
    core = base._get_core()
    session_id = base.hunt_session_id(args)
    if not session_id:
        return base._err("hunt_id ist erforderlich — Session-ID aus bughunt(op=start)")
    invalid = _invalid_id_error(session_id)
    if invalid:
        return base._err(invalid)
    session = core.load_session(session_id)
    if session is None:
        reason = _session_load_reason(session_id)
        if not reason:
            return base._err(f"Session {base.short_arg(session_id)} nicht gefunden")
        # R1 (0.6.33): eine unlesbare Datei nicht unterschlagen. Sie steht mit
        # loadable=false und dem Grund aus session_load_error in der Antwort und
        # ist ueber bughunt(op='delete') raeumbar. status bleibt "error" — hier
        # gibt es keine Findings zu holen.
        message = (
            f"Session {_short(session_id)} unlesbar: {_short(reason, 300)}. Die Datei bleibt erhalten "
            "— Speichern bricht ab statt sie zu ueberschreiben. Mit "
            "bughunt(op='delete', hunt_id=...) entfernen und neu anlegen."
        )
        return json.dumps({
            "session_id": _short(session_id),
            "loadable": False,
            "reason": _short(reason, 300),
            "findings": [], "count": 0, "total": 0,
            "counts_by_severity": {}, "counts_by_severity_all": {},
            "error": message, "message": message, "status": "error",
        }, ensure_ascii=False)
    filter_error = _filter_error(core, args)
    if filter_error:
        return base._err(f"list abgelehnt: {filter_error}")
    findings = session.get_findings(
        severity=args.get("severity"), status=args.get("status"),
        category=args.get("category"), file=args.get("file"),
    )
    # R4-14: die Zaehlungen gehoeren zum Filter. Vorher standen im Kopf 3x P0,
    # waehrend die Liste (status=false_positive) drei geschlossene Eintraege zeigte.
    # R7-16: list zaehlte alle Filtertreffer, stats/report/close nur die offenen —
    # dieselbe Session hatte je nach Tool verschiedene Summen. counts_by_severity
    # ist jetzt ebenfalls "offen"; der Gesamtstand steht in *_all.
    from ..core.model import CLOSED_FINDING_STATUSES
    sev_keys = ["P0", "P1", "P2", "P3", "INFO"]
    for f in findings:
        if not isinstance(f, dict):
            continue
        sev = str(f.get("severity") or "P3").strip().upper() or "P3"
        if sev not in sev_keys:
            sev_keys.append(sev)
    counts = {s: 0 for s in sev_keys}
    counts_all = {s: 0 for s in sev_keys}
    for f in findings:
        if not isinstance(f, dict):
            continue
        sev = str(f.get("severity") or "P3").strip().upper() or "P3"
        counts_all[sev] = counts_all.get(sev, 0) + 1
        if f.get("status") not in CLOSED_FINDING_STATUSES:
            counts[sev] += 1
    return base._ok({"session_id": session_id, "loadable": True,
                "findings": findings,
                "count": len(findings), "total": len(session.findings),
                "open_count": sum(counts.values()),
                "counts_by_severity": counts,
                "counts_by_severity_all": counts_all})


def bug_hunt_delete(args: dict, **kwargs) -> str:
    """Delete a session file — also one that no longer loads (R1).

    ``save_session`` refuses to overwrite an unreadable file and ``_load_session``
    only points at ``delete_session()``; this op is that missing caller.
    """
    base._get_core()  # Store-Init (SCOUT_DATA_DIR) vor dem Pfadcheck
    session_id = base.hunt_session_id(args)
    if not session_id:
        return json.dumps({
            "deleted": False, "session_id": "",
            "error": "hunt_id ist erforderlich — ohne ID wird nichts geloescht.",
            "message": "hunt_id ist erforderlich — ohne ID wird nichts geloescht.",
            "status": "error",
        }, ensure_ascii=False)
    invalid = _invalid_id_error(session_id)
    if invalid:
        return json.dumps({
            "deleted": False, "session_id": _short(session_id),
            "error": invalid, "message": invalid, "status": "error",
        }, ensure_ascii=False)
    reason = _session_load_reason(session_id)
    from ..core.persistence import delete_session_with_reason
    deleted, refusal = delete_session_with_reason(session_id)
    if not deleted:
        # Die Ablehnung (Pfad ausserhalb des Stores, ungueltige ID) darf nicht
        # als "gibt es nicht" verschwinden — sie ist ein Sicherheitsbefund.
        if refusal:
            error = f"Loeschen abgelehnt: {_short(refusal, 300)}"
        else:
            error = f"Session {_short(session_id)} nicht gefunden — nichts geloescht."
        return json.dumps({
            "deleted": False, "session_id": _short(session_id),
            "error": error, "message": error, "status": "error",
        }, ensure_ascii=False)

    # R1: der Grund nennt, *was* da lag — bei einer kaputten Datei ist das der
    # Grund, aus dem list sie als unladbar meldete.
    detail = f"unlesbare Session-Datei entfernt: {reason}" if reason \
        else "Session-Datei geloescht"
    return base._ok({"deleted": True, "session_id": session_id, "reason": detail})


def bug_hunt_close(args: dict, **kwargs) -> str:
    """Close a bug-hunt session."""
    core = base._get_core()
    session_id = base.hunt_session_id(args)
    if not session_id:
        return base._err("hunt_id ist erforderlich — Session-ID aus bughunt(op=start)")
    session, error = _load_session(core, session_id)
    if error:
        return error
    session.close(summary=args.get("summary", ""))
    core.save_session(session)
    # A4: Endstand persistieren, BEVOR der Tracker zurueckgesetzt wird. Der
    # Hook-Pfad findet danach keine aktive Session mehr, der DB-Eintrag blieb
    # bisher der Stand des letzten Turns — ohne status=closed und summary.
    persisted = False
    backend_off = False
    try:
        from .._compat import memory as _scout_memory
        backend_off = _scout_memory.backend() == "off"
        persisted = _scout_memory.persist_bughunt(session=session)
    except Exception as exc:  # noqa: BLE001 — Persistenz darf close nicht kippen
        logger.debug("bug_hunt_close: Persistenz fehlgeschlagen: %s", exc)
    # A4: Reset nur, wenn der Endstand wirklich im Memory liegt (oder gar kein
    # Backend konfiguriert ist). Sonst bliebe der Write fuer immer verloren: der
    # naechste Hook-Lauf findet keine aktive Session mehr.
    if persisted or backend_off:
        core.get_tracker().reset()
    # B7: Close friert nichts ein — die Schema-Zusage wurde korrigiert (s.
    # tool_schemas.json). Die Antwort nennt jetzt wenigstens, was offen bleibt;
    # vorher schwieg sie und der Agent hielt die Session fuer abgeschlossen.
    # R5-37: closed_findings und counts_by_severity muessen dieselbe
    # Statusmenge benutzen. Vorher zaehlte close nur open/triaged/in_progress
    # als offen, der Report dagegen alles ausserhalb von
    # CLOSED_FINDING_STATUSES — ein nicht-kanonischer Status galt so je nach
    # Feld als offen oder geschlossen.
    from ..core.model import CLOSED_FINDING_STATUSES
    open_ids = [f.get("id") for f in session.findings
                if f.get("status") not in CLOSED_FINDING_STATUSES]
    closed_count = len(session.findings) - len(open_ids)
    payload = {
        "session_id": session_id, "session_status": "closed",
        "total_findings": len(session.findings),
        # R4-12: nur offene zaehlen; die geschlossenen stehen daneben.
        "counts_by_severity": session.findings_count(only_open=True),
        "closed_findings": closed_count,
        "persisted": persisted,
        "instruction": (
            "Session abgeschlossen. Die Zusammenfassung liegt im fts5-memory (scope='bughunt')."
            if persisted else
            "Session abgeschlossen. Das Memory-Backend ist abgeschaltet "
            "(SCOUT_MEMORY_BACKEND=off) — der Endstand liegt nur auf Platte "
            "(bug_hunt_history)."
            if backend_off else
            "Session abgeschlossen. ACHTUNG: der Memory-Write ist fehlgeschlagen — "
            "Endstand liegt auf Platte (bug_hunt_history), Retry moeglich."
        ),
    }
    if not persisted and not backend_off:
        # A4: kein Reset erfolgt — der naechste Aufruf kann es erneut versuchen.
        payload["retry"] = ("Tracker bleibt aktiv, damit der Endstand erneut "
                            "geschrieben werden kann: bug_hunt_close nochmal aufrufen.")
    if open_ids:
        payload["warning"] = (
            f"{len(open_ids)} Finding(s) sind noch nicht abgeschlossen "
            f"({', '.join(str(i) for i in open_ids[:5])}"
            f"{', …' if len(open_ids) > 5 else ''}). "
            "Triage und Verify bleiben offen; finding und scan brauchen eine offene Session."
        )
    return base._ok(payload)


def bug_hunt_triage(args: dict, **kwargs) -> str:
    """Update severity/status for findings."""
    core = base._get_core()
    session_id = base.hunt_session_id(args)
    if not session_id:
        return base._err("hunt_id ist erforderlich — Session-ID aus bughunt(op=start)")
    session, error = _load_session(core, session_id)
    if error:
        return error
    finding_ids = args.get("finding_ids", [])
    if not finding_ids:
        return base._err("finding_ids ist erforderlich")
    severity = core.normalize_severity(args.get("severity", ""))
    status = args.get("status", "")
    if severity and not core.Finding.validate_severity(severity):
        return base._err(
            f"Ungültige severity: '{severity}'. "
            f"Gültige Werte: {', '.join(core.SEVERITY_VALUES)}"
        )
    if status and not core.Finding.validate_status(status):
        return base._err(
            f"Ungültiger status: '{status}'. "
            f"Gültige Werte: {', '.join(core.FINDING_STATUSES)}"
        )
    finding_class = args.get("finding_class")
    if finding_class is not None and not isinstance(finding_class, str):
        return base._err("finding_class muss ein String sein")
    updates = {}
    if severity:
        updates["severity"] = severity
    if status:
        updates["status"] = status
    if args.get("notes"):
        updates["notes"] = args["notes"]
    if finding_class is not None:
        updates["finding_class"] = finding_class.strip()[:80]
    if not updates:
        return base._err(
            "Mindestens eines von severity/status/notes/finding_class ist erforderlich"
        )
    updated = sum(1 for fid in finding_ids if session.update_finding(fid, updates))
    core.save_session(session)
    # R9-33: unbekannte IDs meldeten "ok" mit updated: 0 — der Agent hielt die
    # Triage fuer erledigt. Jetzt stehen sie in der Antwort, und ohne einen
    # einzigen Treffer ist es ein Fehler.
    known = {f.get("id") for f in session.findings if isinstance(f, dict)}
    unknown = [fid for fid in finding_ids if fid not in known]
    # R21-B3: ueberlange IDs wurden roh echot — eine 100k-ID machte die Antwort
    # 200 222 Byte lang, waehrend verify/fix denselben Fall auf 277 Byte
    # kuerzten. Jede ID geht jetzt durch short_arg, die Liste wird gedeckelt.
    if unknown and not updated:
        shown = ", ".join(_short(str(fid), 40) for fid in unknown[:10])
        more = f" (+{len(unknown) - 10} weitere)" if len(unknown) > 10 else ""
        return base._err(
            f"keine der IDs existiert in Session {base.short_arg(session_id)}: {shown}{more}"
        )
    payload = {"session_id": session_id,
               "finding_ids": [_short(str(fid), 40) for fid in finding_ids],
               "updated": updated, "updates": updates}
    if unknown:
        payload["unknown_ids"] = [_short(str(fid), 40) for fid in unknown[:20]]
        payload["warning"] = (
            f"{len(unknown)} ID(s) gibt es in dieser Session nicht — nichts geaendert."
        )
    return base._ok(payload)


# ======================================================================
# Report-Metriken (Konvergenz) — T5
# ======================================================================

#: Formulierungen, die einen Vorrundenbezug signalisieren (aus unitos-planer-
#: Runden belegt: „Regression", „nur teilweise behoben", „Rest…").
_RESIDUE_RE = re.compile(
    r"regression|nur teilweise|teilweise behoben|h(?:ae|a|ä|e)lt nicht|"
    r"unvollst|erneut|rest\b",
    re.IGNORECASE,
)
#: Finding-Kennungen wie R32-C1, B30-5, A29-1, R32-B32-1.
_ID_TOKEN_RE = re.compile(r"\b[A-Z]{1,2}\d{2}(?:-[A-Za-z0-9]+)+\b")
_HIGH_SEV = frozenset({"P0", "P1", "P2"})
_METRIC_HISTORY = 8


def _metric_parts(session, prior_tokens: set[str]) -> dict:
    """Zahlen einer Session (auto/manuell, FP-Quote, Residuen, hohe Severity)."""
    findings = [f for f in (getattr(session, "findings", None) or []) if isinstance(f, dict)]
    auto = [f for f in findings if f.get("pattern_id")]
    manual = [f for f in findings if not f.get("pattern_id")]
    fp = sum(1 for f in auto if f.get("status") == "false_positive")
    residue = 0
    high = 0
    severity: dict[str, int] = {}
    classes: dict[str, int] = {}
    for f in findings:
        klass = str(f.get("finding_class") or "").strip()
        if klass:
            classes[klass] = classes.get(klass, 0) + 1
    for f in manual:
        text = f"{f.get('title', '')} {f.get('description') or ''}"
        if _RESIDUE_RE.search(text) or any(
            tok in prior_tokens for tok in _ID_TOKEN_RE.findall(text)
        ):
            residue += 1
        sev = str(f.get("severity") or "?")
        severity[sev] = severity.get(sev, 0) + 1
        if sev in _HIGH_SEV and f.get("status") != "false_positive":
            high += 1
    return {
        "auto": len(auto),
        "auto_false_positive": fp,
        "fp_share": round(fp / len(auto), 3) if auto else 0.0,
        "manual": len(manual),
        "manual_severity": severity,
        "manual_high": high,
        "residue": residue,
        "residue_share": round(residue / len(manual), 3) if manual else 0.0,
        "classes": classes,
    }


def _report_metrics(core, session) -> dict:
    """Metriken fuer den JSON-Report: FP-Quote, Residuen-Quote, Serie, Stop-Hinweis.

    Die Heuristik ist absichtlich einfach (Regex + Kennungen frueherer Findings
    desselben Projekts, Fenster der letzten 8 Sessions). Sie ersetzt keine
    Bewertung, sondern liefert die Zahlen der Stoppregeln (Skill bug-hunt,
    references/konvergenz-stoppregeln.md).
    """
    project = str(getattr(session, "project", "") or "").rstrip("/")
    current_sid = str(getattr(session, "session_id", "") or "")
    current_parts = _metric_parts(session, set())
    runs: list[dict] = []
    history: list[dict] = []

    lister = getattr(core, "list_sessions", None)
    loader = getattr(core, "load_session", None)
    same: list[dict] = []
    if callable(lister):
        try:
            for s in lister():
                if (isinstance(s, dict) and project
                        and str(s.get("project") or "").rstrip("/") == project):
                    same.append(s)
        except Exception:  # noqa: BLE001 — Metriken duerfen den Report nicht kippen
            same = []
    same.sort(key=lambda s: (str(s.get("started_at") or ""), str(s.get("session_id") or "")))
    prior_tokens: set[str] = set()
    for summary in same[-_METRIC_HISTORY:]:
        sid = str(summary.get("session_id") or "")
        if sid == current_sid:
            obj = session
        else:
            try:
                obj = loader(sid) if callable(loader) else None
            except Exception:  # noqa: BLE001
                obj = None
        if obj is None:
            continue
        parts = _metric_parts(obj, prior_tokens)
        if sid == current_sid:
            current_parts = parts
        runs.append({"session_id": sid, "parts": parts})
        history.append({
            "session_id": sid,
            "started_at": str(summary.get("started_at") or getattr(obj, "started_at", "") or ""),
            "auto": parts["auto"],
            "manual": parts["manual"],
            "fp_share": parts["fp_share"],
            "residue_share": parts["residue_share"],
        })
        for f in (getattr(obj, "findings", None) or []):
            if isinstance(f, dict):
                prior_tokens.update(_ID_TOKEN_RE.findall(str(f.get("title") or "")))

    history.reverse()
    share = current_parts["residue_share"]
    if share > 0.5:
        verdict = "klassenrunde"
    elif len(runs) >= 2 and all(r["parts"]["manual_high"] == 0 for r in runs[-2:]):
        verdict = "stop"
    else:
        verdict = "weiter"
    return {
        "auto": {
            "total": current_parts["auto"],
            "false_positive": current_parts["auto_false_positive"],
            "fp_share": current_parts["fp_share"],
        },
        "manual": current_parts["manual"],
        "manual_severity": current_parts["manual_severity"],
        "classes": current_parts["classes"],
        "residue": current_parts["residue"],
        "residue_share": share,
        "history": history,
        "stop_hint": {
            "verdict": verdict,
            "note": (
                "Heuristik: >50 % manuelle Findings mit Vorrundenbezug -> klassenrunde; "
                "zwei Runden in Folge ohne P0/P1/P2 -> stop; sonst weiter. "
                "Kennungen/Formulierungen werden per Regex erkannt."
            ),
        },
    }


def bug_hunt_report(args: dict, **kwargs) -> str:
    """Generate a structured bug-hunt report."""
    core = base._get_core()
    session_id = base.hunt_session_id(args)
    if not session_id:
        return base._err("hunt_id ist erforderlich — Session-ID aus bughunt(op=start)")
    session, error = _load_session(core, session_id)
    if error:
        return error
    report_format = args.get("format", "json")
    # B10: unbekannte Formate fielen still in den JSON-Zweig.
    if report_format not in ("json", "markdown"):
        return base._err(
            f"format={report_format!r} ungueltig — erlaubt: json, markdown")
    group_by = args.get("group_by", "severity")
    valid_group_by = {"severity", "category", "file", "status", "finding_class"}
    if group_by not in valid_group_by:
        return base._err(
            f"group_by={group_by!r} ungueltig — erlaubt: "
            f"{', '.join(sorted(valid_group_by))}")
    if report_format == "markdown":
        return base._ok({"session_id": _short(session_id, 200),
                         "format": "markdown",
                    "session_status": session.status,
                    "report": core.generate_markdown_report(session, group_by)})
    # B3: group_by wirkte nur im Markdown-Zweig — im Default (json) wurde der
    # validierte Parameter still verworfen. Jetzt liefert JSON dieselbe Gruppierung.
    # Nur IDs: die Finding-Dicts stehen bereits unter "findings", eine zweite
    # Kopie verdoppelte die Nutzlast einer grossen Session.
    groups: dict[str, list] = {}
    for f in session.findings:
        groups.setdefault(str(f.get(group_by) or "unknown"), []).append(f.get("id"))
    # R5-13: Markdown nutzte findings_count(only_open=True), der JSON-Zweig
    # (Default!) zaehlte alle — derselbe Report nannte zwei Zahlen. Jetzt gilt
    # in beiden Zweigen derselbe Filter; die Gesamtzahlen stehen getrennt.
    from ..core.model import CLOSED_FINDING_STATUSES
    open_total = sum(1 for f in session.findings
                     if f.get("status") not in CLOSED_FINDING_STATUSES)
    return base._ok({
        "session_id": session_id, "project": session.project,
        "scope": session.scope, "session_status": session.status,
        "started_at": session.started_at, "closed_at": session.closed_at,
        "summary": session.summary, "total_findings": len(session.findings),
        "open_findings": open_total,
        "closed_findings": len(session.findings) - open_total,
        "counts_by_severity": session.findings_count(only_open=True),
        "metrics": _report_metrics(core, session),
        "findings": session.findings, "format": "json",
        "group_by": group_by,
        "groups": groups,
    })


def _symlink_in_export_path(candidate: Path, root: Path) -> str:
    """Fehlertext, wenn das Exportziel oder ein Elternpfad darunter ein Symlink ist.

    R56-10: ``candidate.resolve()`` folgt einem Link — ein Symlink innerhalb
    ``EXPORTS_DIR`` liess den Export einen fremden Report ueberschreiben.
    Geprueft wird der unaufgeloeste Pfad bis zur Export-Wurzel (oder ``/``).
    """
    path = candidate
    while True:
        try:
            if path.is_symlink():
                return (
                    f"output darf kein Symlink sein (gefunden: {path}). "
                    "Export abgelehnt."
                )
        except OSError:
            return ""
        if path == path.parent or path == root:
            return ""
        path = path.parent


def _atomic_write_text(path: Path, text: str) -> None:
    """Atomarer Text-Write fuer Exporte (R56-10).

    Eigener Temp-Name + ``O_EXCL`` (folgt keinem Symlink), fsync, ``os.replace``
    und Verzeichnis-fsync. Modus einer bestehenden Datei bleibt erhalten,
    Neuanlage nutzt die umask (wie ``bughunt/core/persistence._atomic_write_json``).
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode: Optional[int] = path.stat().st_mode & 0o777
    except OSError:
        mode = None
    tmp = None
    fd = -1
    try:
        for _ in range(10):
            candidate = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
            try:
                fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
            except FileExistsError:  # pragma: no cover - Namenskollision
                continue
            tmp = candidate
            break
        if tmp is None:  # pragma: no cover - 10 Kollisionen in Folge
            raise OSError(f"kein freier Temp-Name fuer {path}")
        if mode is not None:
            try:
                os.fchmod(fd, mode)
            except OSError:  # pragma: no cover - exotische Dateisysteme
                pass
        try:
            handle = os.fdopen(fd, "w", encoding="utf-8")
        except OSError:
            raise  # fd bleibt gesetzt, finally schliesst ihn
        fd = -1
        with handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        tmp = None
        try:
            dir_fd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:  # pragma: no cover - Best-Effort
            pass
    except BaseException:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        raise
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass


def bug_hunt_export(args: dict, **kwargs) -> str:
    """Export findings as JSON or Markdown."""
    core = base._get_core()
    session_id = base.hunt_session_id(args)
    if not session_id:
        return base._err("hunt_id ist erforderlich — Session-ID aus bughunt(op=start)")
    session, error = _load_session(core, session_id)
    if error:
        return error
    export_format = args.get("format", "json")
    # B10: unbekannte Formate lieferten still JSON mit format='xml'.
    if export_format not in ("json", "markdown"):
        return base._err(
            f"format={export_format!r} ungueltig — erlaubt: json, markdown")
    output = args.get("output", "")
    resolved_out = None
    if output:
        # Review #157391 Punkt 2: der Pfad kam vom Modell und durfte ueberallhin
        # schreiben (Shell-RCs, Hermes-Config). Jetzt nur unter EXPORTS_DIR.
        # R19-B2: die Pfadpruefung steht VOR dem Rendern — ein abgelehnter Pfad
        # kostet dann keinen 200-kB-Report.
        from pathlib import Path

        from .._compat import paths as _paths

        try:
            root = _paths.EXPORTS_DIR.resolve()
            # R20-B7: output=5 schrieb still eine Datei namens "5".
            if not isinstance(output, str):
                return base._err(
                    f"output muss Text sein (war {type(output).__name__})")
            candidate = Path(output).expanduser()
            if not candidate.is_absolute():
                candidate = root / candidate
            # R56-10: Symlink-Guard VOR resolve() — resolve() folgt dem Link,
            # sonst ueberschreibt der Export einen anderen Report.
            symlink_error = _symlink_in_export_path(candidate, root)
            if symlink_error:
                return base._err(symlink_error)
            resolved_out = candidate.resolve()
        except Exception as e:
            return base._err(f"Export fehlgeschlagen: {e}")
        if resolved_out != root and root not in resolved_out.parents:
            return base._err(
                f"output muss unter {root} liegen (erhalten: {resolved_out}). "
                "Ohne output kommt der Inhalt inline, mit gueltigem Pfad steht er "
                "in der Datei."
            )
    if export_format == "markdown":
        content = core.generate_markdown_report(session, "severity")
    else:
        content = json.dumps(session.to_dict(), ensure_ascii=False, indent=2)
    result: dict[str, object] = {"session_id": session_id, "format": export_format}
    if resolved_out is not None:
        try:
            resolved_out.parent.mkdir(parents=True, exist_ok=True)
            # R56-10: atomar (Temp + fsync + os.replace) statt write_text.
            _atomic_write_text(resolved_out, content)
        except OSError as e:
            return base._err(f"Export fehlgeschlagen: {e}")
        # R19-B2: der Inhalt steht in der Datei. Ihn zusaetzlich inline zu
        # liefern kostete bei 120 Findings 58k Zeichen, bei 400 rund 199k —
        # der Aufrufer zahlte den Export zweimal.
        result["output_path"] = str(resolved_out)
        result["content_chars"] = len(content)
        result["content_bytes"] = len(content.encode("utf-8"))
    else:
        result["content"] = content
    return base._ok(result)


def bug_hunt_stats(args: dict, **kwargs) -> str:
    """Statistics about findings in a session (Zaehler, Top-Dateien, Status)."""
    core = base._get_core()
    session_id = base.hunt_session_id(args)
    if not session_id:
        return base._err("hunt_id ist erforderlich — Session-ID aus bughunt(op=start)")
    session, error = _load_session(core, session_id)
    if error:
        return error
    findings = session.findings
    # R4-12: by_severity/by_category beziehen sich auf die offenen Funde,
    # by_status zeigt weiter alle.
    from ..core.model import CLOSED_FINDING_STATUSES
    open_findings = [f for f in findings if f.get("status") not in CLOSED_FINDING_STATUSES]
    by_severity = session.findings_count(only_open=True)
    by_category = {}
    by_status = {}
    file_counts = {}
    # R5-36: top_files zaehlte vorher auch geschlossene Findings, waehrend
    # by_severity/by_category nur offene sahen. Ein gefixter Befund darf die
    # Dateiliste nicht weiter dominieren.
    for f in findings:
        by_status[f.get("status", "open")] = by_status.get(f.get("status", "open"), 0) + 1
    for f in open_findings:
        by_category[f.get("category", "other")] = by_category.get(f.get("category", "other"), 0) + 1
        fp = f.get("file", "unknown")
        file_counts[fp] = file_counts.get(fp, 0) + 1
    top_files = sorted(file_counts.items(), key=lambda x: -x[1])[:10]

    result: dict = {
        "session_id": session_id, "total": len(findings),
        "open": len(open_findings), "closed": len(findings) - len(open_findings),
        "by_severity": by_severity, "by_category": by_category,
        "by_status": by_status,
        "top_files": [{"file": f, "count": c} for f, c in top_files],
        "scope": session.scope, "project": session.project,
        "session_status": session.status,
    }

    return base._ok(result)
