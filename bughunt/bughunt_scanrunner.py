"""Scan-Runner für bug_hunt_scan() — automatische Ausführung von grep, regex + code_intel Scans.

Architektur:
- **grep-Scans** (security, code-quality pattern mit scan_type=grep) → automatisch via subprocess
- **regex-Scans** (scan_type=regex) → Python-``re`` über denselben Dateibaum (kein BRE-Limit)
- **code_intel-Scans** (Custom-Patterns mit scan_type=code_security_scan & Co.) → via Registry
  Dispatch, Namespace-first (``code_review``/``op=security_scan``), Legacy-Fallback
- **code_search** / **code_diagnostics** → weiterhin Instructions (kein auto-exec)

Alle Wege teilen dieselben Verzeichnisausschlüsse (``shared/scan_paths``): kein
Treffer aus ``node_modules``, ``dist`` oder ``.venv``.
"""
import json
import logging
import re
from typing import Any

from code_intel.bughunt._compat.grep_batch import grep_batch  # C15: eine Kopie
from code_intel.bughunt._compat.regex_scan import regex_batch

logger = logging.getLogger(__name__)

#: ANSI-Escapes aus Rich-Ausgaben entfernen, bevor Text geprüft wird.
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

# ASCII-freundliche Severity-Icons
SEVERITY_ICONS = {"P0": "[P0]", "P1": "[P1]", "P2": "[P2]", "P3": "[P3]", "INFO": "[INFO]"}


def run_grep_scan(scan_query: str, scan_file_glob: str,
                  project_root: str, timeout: int = 30,
                  status: dict[str, str] | None = None) -> list[dict]:
    """Ein Lauf ueber die gemeinsame grep-Engine (C15).

    Delegiert an ``shared.grep_batch``. Die frueheren Eigenheiten (BRE statt
    ERE, ``--include`` aus dem Pfadanteil, kein ``-H``) traten nur hier auf —
    und wer diese Funktion aufrief, bekam sie zurueck.

    ``status`` (optional, out) nimmt die Engine-Diagnose auf, u.a.
    ``glob_rejected_all:<n>`` (grep fand Zeilen, der Glob verwarf alle).

    Returns:
        Liste von Dicts mit ``file``, ``line``, ``match``.
    """
    from code_intel.bughunt._compat.grep_batch import grep_batch  # C15: eine Kopie

    # Der fruehere Sonderweg (Glob ohne Pfadanteil -> "**/<glob>") ist mit
    # 0.6.20 in die Engine gewandert: ein Muster ohne "/" matcht dort gegen den
    # Basisnamen auf jeder Ebene. Eine Regel statt zwei.
    batch = grep_batch(
        [{"pattern_id": "_legacy", "scan_query": scan_query,
          "scan_file_glob": scan_file_glob}],
        project_root,
        timeout=float(timeout),
        status=status,
    )
    return batch.get("_legacy", [])


# ---------------------------------------------------------------------------
# code_intel Scan Dispatch (Phase 1 — Neue Scan-Typen)
# ---------------------------------------------------------------------------
# 🔴 F2: Graceful Degradation — jeder Scan hat try/except
# Wenn code_intel Plugin nicht geladen ist, wird der Scan übersprungen
# und als "not available" vermerkt (kein Abbruch des gesamten Batches).

# Mapping: scan_type → registry tool name
#
# code_intel 0.6.25 hat seine 70 Einzeltools zu 7 Namespace-Dispatchern gefaltet:
# ``code_security_scan`` heißt jetzt ``code_review`` mit ``op="security_scan"``.
# Die alten Namen sind mit ``CODE_INTEL_NAMESPACES=0`` noch da, deshalb steht
# ``legacy`` daneben: der Scan nimmt den Namespace, wenn er registriert ist, und
# fällt sonst auf den Einzelnamen zurück.
_CODE_INTEL_SCAN_MAP = {
    "code_security_scan": {
        "tool": "code_review",
        "op": "security_scan",
        "legacy": "code_security_scan",
        "kwargs": {"severity": "all"},
        "finding_extractor": lambda r: [
            {"file": f.get("file", ""), "line": f.get("line", 0),
             "evidence": f.get("evidence", f.get("description", ""))[:200],
             "severity": _map_security_severity(f.get("severity", "P3"))}
            for f in (r.get("findings", []) if isinstance(r, dict) else [])
        ],
    },
    "code_todo_finder": {
        "tool": "code_search",
        "op": "todo_finder",
        "legacy": "code_todo_finder",
        "kwargs": {},
        "finding_extractor": lambda r: [
            {"file": m.get("file", ""), "line": m.get("line", 0),
             "evidence": (m.get("text") or m.get("match") or m.get("content") or "")[:200],
             "severity": "P3"}
            for m in ((r.get("findings") or r.get("matches") or r.get("data") or [])
                      if isinstance(r, dict) else [])
            if isinstance(m, dict)
        ],
    },
    "console_errors": {
        "tool": "mcp_chrome_devtools_list_console_messages",
        "kwargs": {},
        "finding_extractor": lambda r: _extract_console_errors(r),
    },
    # Struktur-Scans: lieferten vorher als scan_type="code_search" eine
    # grep-Suche nach dem Tool-Namen selbst (C021/C024) — also nie einen Fund.
    "code_duplicates": {
        "tool": "code_review",
        "op": "duplicates",
        "legacy": "code_duplicates",
        "kwargs": {"min_lines": 6, "top_n": 20},
        "finding_extractor": lambda r: [
            {
                "file": (g.get("functions") or [{}])[0].get("file", ""),
                "line": (g.get("functions") or [{}])[0].get("line", 0),
                "evidence": " == ".join(
                    f"{f.get('name')} ({f.get('file')}:{f.get('line')})"
                    for f in g.get("functions", [])
                )[:200],
                "severity": "P3",
            }
            for g in (r.get("duplicates", []) if isinstance(r, dict) else [])
        ],
    },
    "code_unused_finder": {
        "tool": "code_review",
        "op": "unused_finder",
        "legacy": "code_unused_finder",
        "kwargs": {"kinds": ["imports"]},
        "finding_extractor": lambda r: [
            {
                "file": u.get("file", f.get("file", "")),
                "line": u.get("line", 0),
                "evidence": (u.get("statement") or u.get("name") or "")[:200],
                "severity": "P3",
            }
            for f in (r.get("files", []) if isinstance(r, dict) else [])
            for u in f.get("unused", [])
        ],
    },
    "network_errors": {
        "tool": "mcp_chrome_devtools_list_network_requests",
        "kwargs": {},
        "finding_extractor": lambda r: _extract_network_errors(r),
    },
}


def is_mcp_devtools_available() -> bool:
    """Prüft ob Chrome DevTools MCP Tools in der Hermes Registry verfügbar sind.

    Returns:
        True wenn mcp_chrome_devtools Tools registriert sind.
    """
    try:
        from code_intel.bughunt._compat.registry import registry
        return registry.get_entry("mcp_chrome_devtools_list_console_messages") is not None
    except (ImportError, AttributeError):
        return False


def _extract_console_errors(result) -> list[dict]:
    """Extrahiert Console Error/Warning Findings aus list_console_messages Ergebnis.

    Erwartet Ergebnis von mcp_chrome_devtools_list_console_messages():
    {"result": "## Console messages\\n<Message level=error ...>\\n..."}
    oder strukturiertes Format.

    Returns:
        Liste von Finding-Dicts (leer wenn keine Fehler).
    """
    if not result:
        return []
    findings = []
    # Textuelles Format parsen (Fallback)
    if isinstance(result, str):
        for line in result.split("\n"):
            if any(level in line.lower() for level in ("error", "warning", "warn")):
                findings.append({
                    "file": "browser_console",
                    "line": 0,
                    "evidence": line[:200],
                    "severity": "P1" if "error" in line.lower() else "P2",
                })
    elif isinstance(result, dict):
        # Strukturiertes Format (JSON-Response)
        raw = _get_result_text(result)
        if raw:
            for line in raw.split("\n"):
                if any(level in line.lower() for level in ("error", "warning", "warn")):
                    findings.append({
                        "file": "browser_console",
                        "line": 0,
                        "evidence": line[:200],
                        "severity": "P1" if "error" in line.lower() else "P2",
                    })
    return findings


def _get_result_text(result: dict) -> str:
    """Hilfsfunktion: Extrahiert Text aus verschiedenen MCP-Response-Formaten."""
    if not isinstance(result, dict):
        return ""
    # MCP-Format: result["result"]["content"][...]["text"]
    res = result.get("result", result)
    if isinstance(res, dict):
        content = res.get("content")
        if isinstance(content, list):
            texts = []
            for c in content:
                if isinstance(c, dict):
                    texts.append(c.get("text", ""))
            return "\n".join(t for t in texts if t)
        text = res.get("text", "")
        if text:
            return text
    # Roh-Format: result["result"] ist String
    if isinstance(res, str):
        return res
    return ""


def _extract_network_errors(result) -> list[dict]:
    """Extrahiert 4xx/5xx Network Findings aus list_network_requests Ergebnis.

    Erwartet Ergebnis von mcp_chrome_devtools_list_network_requests().
    Parst textuelles Format mit Status-Codes.
    """
    if not result:
        return []
    findings = []
    raw = result if isinstance(result, str) else _get_result_text(result or {})
    if not raw:
        return []
    for line in raw.split("\n"):
        # Format: reqid=N METHOD URL [STATUS]
        match = re.search(r"\[(\d{3})\]", line)
        if match:
            status = int(match.group(1))
            if status >= 400:
                severity = "P1" if status >= 500 else "P2"
                findings.append({
                    "file": "browser_network",
                    "line": 0,
                    "evidence": line.strip()[:200],
                    "severity": severity,
                })
    return findings


def _map_security_severity(sev: str) -> str:
    """Map security scan severity to P-Level."""
    sev_map = {"CRITICAL": "P0", "HIGH": "P1", "MEDIUM": "P2", "LOW": "P3", "INFO": "INFO"}
    return sev_map.get(sev.upper(), "P2")


def _interpret_code_intel_result(tool_name: str, result: Any) -> tuple[bool, Any]:
    """Antwort des Host-Tools bewerten: ``(verwertbar, payload|fehlertext)``.

    Ohne diese Pruefung galt eine leere oder fehlerhafte Dispatch-Antwort als
    "keine Treffer": der Report meldete einen sauberen Scan, der nie lief.
    """
    if result is None:
        return False, f"{tool_name}: keine Antwort (dispatch None)"
    if isinstance(result, str):
        text = result
        try:
            result = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            plain = _ANSI.sub("", text)
            if "No Vulnerabilities Found" in plain:
                return True, {"findings": []}
            return False, (f"{tool_name}: Ergebnis ist Rich-Text, nicht JSON — "
                           "bitte diesen Aufruf direkt ausführen")
    if isinstance(result, dict):
        if result.get("error"):
            return False, f"{tool_name}: {result['error']}"
        if str(result.get("status", "")).lower() == "error":
            return False, f"{tool_name}: {result.get('message') or 'status error'}"
        # C9: ein abgebrochener oder degradierter Lauf ist keine Datengrundlage.
        if result.get("timed_out"):
            return False, f"{tool_name}: Timeout — Scan unvollstaendig"
        if str(result.get("status", "")).lower() in ("partial", "timeout"):
            return False, f"{tool_name}: status={result.get('status')} — unvollstaendig"
        if result.get("method") == "fallback":
            return False, f"{tool_name}: Fallback-Antwort ohne echte Analyse"
        if not result:
            return False, f"{tool_name}: leere Antwort"
        return True, result
    # C9: alles andere (Liste, Zahl, "null") ist keine Tool-Antwort. Vorher
    # galt es als "ok" und der Scan meldete Sauberkeit ohne Datengrundlage.
    return False, (f"{tool_name}: unerwartete Antwortform "
                   f"{type(result).__name__} — Aufruf bitte direkt prüfen")


def _run_code_intel_scan(scan_type: str, scan_path: str) -> dict:
    """Führt einen code-intel Scan via Registry Dispatch aus.

    code_intel 0.6.25 registriert standardmäßig nur noch die 7
    Namespace-Dispatcher (``code_review`` mit ``op="security_scan"``). Der
    Legacy-Einzelname existiert nur mit ``CODE_INTEL_NAMESPACES=0`` — deshalb
    erst den Namespace versuchen, dann den alten Namen.

    🔴 F2: Bei fehlendem Plugin/Registry → graceful Fallback.
    Returns: dict mit "findings" (list) und "tool_status".
    """
    scan_config = _CODE_INTEL_SCAN_MAP.get(scan_type)
    if not scan_config:
        return {"findings": [], "tool_status": "unknown_scan_type"}

    kwargs = dict(scan_config["kwargs"])
    kwargs["path"] = scan_path
    # code_intel ab 0.6.42 liefert JSON als Default; explizit setzen, damit ein
    # spaeterer Default-Wechsel die Scans nicht wieder in Panel-Text kippt.
    kwargs.setdefault("format", "json")
    op = scan_config.get("op")
    if op:
        kwargs["op"] = op

    try:
        from code_intel.bughunt._compat.registry import hermes_has_tool, registry
    except (ImportError, AttributeError) as exc:
        return {"findings": [], "tool_status": f"registry nicht verfügbar: {exc}"}

    candidates = [scan_config["tool"]]
    legacy = scan_config.get("legacy")
    if legacy and legacy not in candidates:
        candidates.append(legacy)

    # Verfuegbarkeit ueber die HOST-Registry pruefen. ``registry.get_entry``
    # liest nur die lokale Plugin-Registry und findet code_* nie — deshalb
    # galten alle code_intel-Scans als "nicht verfuegbar (Plugin?)".
    def _available(name: str) -> bool:
        try:
            return bool(hermes_has_tool(name))
        except Exception:  # noqa: BLE001 - Host-API darf den Scan nicht kippen
            logger.debug("hermes_has_tool(%s) warf eine Exception", name)
            return False

    registered = [name for name in candidates if _available(name)]
    if not registered:
        logger.debug("code_intel scan skipped — %s not registered", " / ".join(candidates))
        hint = f"{scan_config['tool']} (op={op})" if op else scan_config["tool"]
        return {"findings": [], "tool_status": f"{hint} nicht verfügbar (Plugin?)"}

    extractor = scan_config["finding_extractor"]
    last_error = ""
    for tool_name in registered:
        try:
            # dispatch deckt Host-Tools ab (get_entry nur die lokalen).
            result = registry.dispatch(tool_name, kwargs)
        except Exception as e:  # noqa: BLE001 - naechster Kandidat
            last_error = f"{tool_name}: {e}"
            logger.debug("code_intel scan %s failed: %s", tool_name, e)
            continue

        usable, payload = _interpret_code_intel_result(tool_name, result)
        if not usable:
            # Namespace antwortet leer/fehlerhaft: Legacy-Namen versuchen.
            last_error = str(payload)
            logger.debug("code_intel scan %s unbrauchbar: %s", tool_name, payload)
            continue

        findings = extractor(payload) if callable(extractor) else []
        return {"findings": findings, "tool_status": "ok", "raw_count": len(findings)}

    return {"findings": [], "tool_status": last_error or "keine Antwort"}


def batch_grep_scans(patterns: list[dict], project_root: str, timeout: int | None = None) -> dict:
    """Execute multiple grep scans and collect results.

    Args:
        patterns: List of pattern dicts (from pattern library).
        project_root: Project root to scan.

    Returns:
        dict with auto_findings (list of finding dicts) and manual_instructions.
    """
    auto_findings = []
    manual_instructions = []
    # R9-34: „✅ 3 Treffer automatisch erfasst" stand in derselben Liste wie
    # „🔧 bitte selbst scannen" und wurde als manual_count gezaehlt. Notizen
    # zum Lauf und echte Handlungsauftraege sind jetzt getrennt.
    scan_notes: list[str] = []

    # Alle grep-Patterns in einem Rutsch: ein Subprozess pro --include-Gruppe
    # statt einer pro Pattern (vorher 32 vollstaendige Dateibaum-Scans).
    # ``code_search`` bleibt als Altform erlaubt (Custom-Patterns in
    # user-Daten), ist aber in der Bibliothek seit 0.6.12 nicht mehr verwendet:
    # die 13 Eintraege mit Regex in scan_query heissen jetzt ``grep``, damit
    # Label und Ausfuehrung uebereinstimmen.
    grep_patterns = [
        p for p in patterns
        if p.get("scan_type") in ("grep", "code_search") and p.get("scan_query")
        and "(?" not in p["scan_query"]
    ]
    # C4/C5/C8: Statuskanal — eine leere Trefferliste darf nicht als "sauber"
    # gelesen werden, wenn der Lauf gar nicht stattfand (Timeout, kaputter Pfad).
    scan_status: dict[str, str] = {}
    # R14-17: der Aufrufer setzt das Zeitbudget; ohne Angabe bleibt der
    # bisherige Default von grep_batch.
    grep_kwargs: dict = {"status": scan_status}
    if timeout:
        grep_kwargs["timeout"] = int(timeout)
    grep_results = (
        grep_batch(grep_patterns, project_root, **grep_kwargs)
        if grep_patterns else {}
    )

    # Python-Regex-Patterns (scan_type=regex): grep kann sie nicht abbilden
    # (BRE, kein (?x)). Ein Dateibaum-Durchlauf für alle, gleiche Ergebnisform.
    # Auch grep-Patterns mit PCRE-Konstrukten ("(?...") landen hier: grep -E
    # meldet sie nicht als Fehler, wuerde sie aber literal suchen und damit
    # lautlos 0 Treffer liefern.
    regex_patterns = [
        p for p in patterns
        if p.get("scan_query")
        and (p.get("scan_type") == "regex"
             or (p.get("scan_type") in ("grep", "code_search") and "(?" in p["scan_query"]))
    ]
    if regex_patterns:
        # R18-B1: das Zeitbudget gilt auch fuer den Regex-Durchlauf. Vorher
        # bekam nur grep_batch den timeout, regex_batch lief mit seinem
        # Default von 60 s — ein Aufruf mit timeout=5 wartete bis zu einer
        # Minute (bei path='/' gemessen 2:33 min).
        regex_kwargs: dict = {"status": scan_status}
        if timeout:
            regex_kwargs["timeout"] = float(timeout)
        grep_results.update(regex_batch(regex_patterns, project_root, **regex_kwargs))

    for pattern in patterns:
        scan_type = pattern.get("scan_type", "")
        scan_query = pattern.get("scan_query", "")
        scan_file_glob = pattern.get("scan_file_glob", "")
        pattern_id = pattern.get("pattern_id", "")
        name = pattern.get("name", "")
        severity = pattern.get("severity", "P2")

        if scan_type in ("grep", "code_search", "regex") and scan_query:
            matches = grep_results.get(pattern_id) or []
            run_status = scan_status.get(pattern_id, "")
            if matches:
                for m in matches:
                    auto_findings.append({
                        "pattern_id": pattern_id,
                        "severity": severity,
                        "title": name,
                        "file": m["file"],
                        "line": m["line"],
                        # R4-22: Spalte mitnehmen, sonst kollabieren zwei Funde
                        # desselben Musters auf einer Zeile im Session-Store.
                        "column": m.get("column", 0),
                        "evidence": m["match"],
                        "category": pattern.get("category", "other"),
                        "description": pattern.get("description", ""),
                        "suggested_fix": pattern.get("fix_description", ""),
                    })
                scan_notes.append(
                    f"✅ {pattern_id} ({name}): {len(matches)} Treffer automatisch erfasst"
                    # R4-19: ein Timeout mit Teiltreffern verlor seinen Status,
                    # weil `if matches:` vor `elif run_status:` stand.
                    + (f" — UNVOLLSTAENDIG ({run_status}), Teiltreffer" if run_status else "")
                )
            elif run_status:
                # Der Lauf fand nicht statt oder endete vorzeitig — das ist
                # keine Aussage ueber den Code.
                label = {
                    "missing_path": "Projektpfad existiert nicht",
                    "timeout": "Timeout — Scan unvollständig",
                    "error": "grep-Fehler",
                }.get(run_status, run_status)
                scan_notes.append(
                    f"⚠️ {pattern_id} ({name}): {label} — KEINE Aussage möglich"
                )
            else:
                scan_notes.append(
                    f"ℹ️ {pattern_id} ({name}): Keine Treffer (grep)"
                )

        elif scan_type in _CODE_INTEL_SCAN_MAP:
            # 🔴 F2: Graceful Degradation — bei Fehler kein Abbruch
            scan_result = _run_code_intel_scan(scan_type, project_root)
            findings = scan_result.get("findings", [])
            tool_status = scan_result.get("tool_status", "unknown")

            if tool_status == "ok" and findings:
                for f_data in findings:
                    auto_findings.append({
                        "pattern_id": pattern_id,
                        "severity": f_data.get("severity", severity),
                        "title": name,
                        "file": f_data.get("file", ""),
                        "line": f_data.get("line", 0),
                        "evidence": f_data.get("evidence", ""),
                        "category": pattern.get("category", "other"),
                        "description": pattern.get("description", ""),
                        "suggested_fix": pattern.get("fix_description", ""),
                    })
                scan_notes.append(
                    f"✅ {pattern_id} ({name}): {len(findings)} Treffer via {scan_type}"
                )
            elif tool_status == "ok" and not findings:
                scan_notes.append(
                    f"ℹ️ {pattern_id} ({name}): Keine Treffer ({scan_type})"
                )
            else:
                # 🔴 F2: Tool nicht verfügbar — kein Abbruch, nur Hinweis.
                # R14-05: zusaetzlich in den Statuskanal, sonst meldet die
                # Antwort `incomplete: false`, obwohl das Pattern nie lief.
                scan_status[pattern_id] = f"skipped:{tool_status}"
                scan_notes.append(
                    f"⚠️ {pattern_id} ({name}): {tool_status} — Scan übersprungen"
                )

        elif scan_type == "code_diagnostics":
            # code_intel prueft Dateien, keine Verzeichnisse: ein Aufruf mit dem
            # Projektordner antwortet nur "Is a directory".
            manual_instructions.append(
                f"🔧 {pattern_id} ({name}): `code_lsp op=diagnostics path=<Datei>` "
                f"je betroffener Datei ausführen ({scan_file_glob or 'alle Dateien'}) — "
                f"code_intel prüft keine Verzeichnisse."
            )

        elif scan_type == "code_search_by_error":
            # Pflichtparameter `error` fehlt ohne echten Fehlertext — der Scan
            # laeuft nicht automatisch, der Agent muss ihn benennen.
            manual_instructions.append(
                f"🔧 {pattern_id} ({name}): `code_search op=search_by_error "
                f"error=<Fehlertext>` ausführen — der Fehlertext ergibt sich aus "
                f"dem Code-Pfad ({scan_file_glob or 'alle Dateien'})."
            )

        elif scan_type == "code_search":
            manual_instructions.append(
                f"🔧 {pattern_id} ({name}): Bitte führe `code_search` aus: "
                f"{scan_query} (Dateien: {scan_file_glob or 'alle'})"
            )

        else:
            manual_instructions.append(
                f"❓ {pattern_id} ({name}): Unbekannter Scan-Typ '{scan_type}'"
            )

    return {
        "auto_findings": auto_findings,
        "scan_notes": scan_notes,
        "manual_instructions": manual_instructions,
        "auto_count": len(auto_findings),
        "manual_count": len(manual_instructions),
        "scan_note_count": len(scan_notes),
        # R4-19: der Statuskanal gehoert ins Ergebnis. Vorher lebte er nur
        # innerhalb des Runners; der Konsument sah „N Treffer" ohne Hinweis,
        # dass der Lauf unvollstaendig war.
        "scan_status": dict(scan_status),
    }


def get_scan_summary(scan_result: dict) -> str:
    """Generate a human-readable summary of scan results."""
    auto_findings = scan_result.get("auto_findings", [])
    manual = scan_result.get("manual_instructions", [])
    notes = scan_result.get("scan_notes", [])

    lines = []
    created = scan_result.get("created_count")
    if auto_findings:
        # Group by severity
        by_sev: dict[str, list] = {}
        for f in auto_findings:
            sev = f.get("severity", "P2")
            by_sev.setdefault(sev, []).append(f)

        # R16-16: die Zahl im Kopf ist, was in der Session steht (neu
        # gespeicherte Findings), nicht die Kandidatenzahl. Weichen beide ab,
        # werden Kandidaten und Cap-Verwurf daneben genannt.
        if isinstance(created, int) and created != len(auto_findings):
            lines.append(
                f"🔍 {created} automatische Findings "
                f"({len(auto_findings)} Kandidaten)")
        elif isinstance(created, int):
            lines.append(f"🔍 {created} automatische Findings:")
        else:
            lines.append(f"🔍 {len(auto_findings)} automatische Treffer:")
        for sev in ["P0", "P1", "P2", "P3", "INFO"]:
            if sev in by_sev:
                icon = SEVERITY_ICONS.get(sev, "•")
                lines.append(f"  {icon} {sev}: {len(by_sev[sev])} Treffer")
        dropped = (scan_result.get("cap_dropped") or {}).get("count")
        if dropped:
            lines.append(f"  ⚠️ {dropped} Kandidat(en) ueber dem Cap nicht gespeichert")
    elif isinstance(created, int) and created:
        lines.append(f"🔍 {created} automatische Findings:")
    else:
        lines.append("🔍 Keine automatischen Treffer")

    if notes:
        lines.append("")
        lines.extend(f"  {note}" for note in notes)

    if manual:
        lines.append(f"\n📋 {len(manual)} manuelle Scans nötig:")
        for instr in manual:
            lines.append(f"  {instr}")

    return "\n".join(lines)
