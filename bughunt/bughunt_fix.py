"""Bug-Hunt Auto-Fix — generiert Subagent-Prompts für die automatische Fehlerbehebung.

Architektur:
1. bug_hunt_fix() lädt Finding + Pattern, generiert fix_prompt
2. Der Agent ruft delegate_task(goal=fix_prompt) auf
3. Der Subagent fixt den Code und verifiziert

Das Plugin ruft NICHT direkt delegate_task auf (nicht im Plugin-Kontext verfügbar).
"""
import json
import logging
import shlex
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


def _shell_arg(value: str) -> str:
    """Ein Argument so quoten, dass die POSIX-Shell es unveraendert uebergibt.

    R5-03: `file` kam aus einem Scan-Treffer und landete ungequotet in einer
    Zeile, die der Agent ausfuehren sollte — ein Dateiname mit `'` oder `$()`
    brach daraus aus. Zeilenumbrueche werden entfernt, weil sie das Kommando
    unabhaengig vom Quoting zerlegen.
    """
    return shlex.quote(str(value).replace("\r", " ").replace("\n", " "))


def _outside_project(file_path: str, project_root: str) -> bool:
    """True, wenn `file_path` nicht unterhalb von `project_root` liegt.

    R5-03: Ein Finding mit `file=/etc/passwd` wurde ungeprueft in den Prompt
    uebernommen. Ohne Projektwurzel wird nicht geprueft (Aufrufer ohne Session).

    B-07: `project` ist oft nur ein Name ("ivory-green"), kein Pfad. Gegen den
    aufgeloesten Namen liegt jedes Finding "ausserhalb" — die Warnung feuerte
    immer und wurde damit wertlos. Geprueft wird nur, wenn die Wurzel ein
    Verzeichnis ist oder wenigstens als absoluter Pfad daherkommt; ein
    relativer Name ohne Verzeichnis wird uebersprungen.
    """
    root = _project_root_or_none(project_root)
    if not file_path or root is None:
        return False
    try:
        target = Path(file_path)
        # R7-02: Findings tragen oft relative Pfade. Sie gehoeren gegen die
        # Projektwurzel aufgeloest, nicht gegen das Arbeitsverzeichnis.
        if not target.is_absolute():
            target = root / target
        target = target.resolve()
    except (OSError, RuntimeError, ValueError):
        return True
    return target != root and root not in target.parents


def _project_root_or_none(project_root: str) -> Optional[Path]:
    """Aufgeloeste Projektwurzel, oder None, wenn sie keine ist (B-07, R8-10).

    Ein relativer Name ("ivory-green") ist kein Pfad: ihn an das
    Arbeitsverzeichnis zu haengen erfindet einen Ort, den es nicht gibt.
    """
    if not project_root:
        return None
    try:
        root = Path(project_root)
        if not root.is_dir() and not root.is_absolute():
            return None
        return root.resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def _absolute_target(file_path: str, project_root: str) -> str:
    """Derselbe absolute Pfad, den `_outside_project` prueft (B-06).

    Das Verify-Kommando lief mit dem rohen (oft relativen) Pfad gegen das
    Arbeitsverzeichnis des Agenten — bei `project_root=/srv/proj` und
    `file=src/x.py` also gegen den falschen Ort. Jetzt wird relativ zur
    Projektwurzel aufgeloest, wie beim Outside-Check.

    R8-10: Ohne denselben Waechter wie `_outside_project` wurde aus dem
    Projektnamen "ivory-green" ein Pfad `<cwd>/ivory-green/src/x.py`, den es
    nicht gibt — der Verify-Befehl pruefte ins Leere. Ist die Wurzel keine,
    bleibt der Pfad unveraendert.
    """
    if not file_path:
        return file_path
    root = _project_root_or_none(project_root)
    try:
        target = Path(file_path)
        if not target.is_absolute() and root is not None:
            target = root / target
        return str(target.resolve())
    except (OSError, RuntimeError, ValueError):
        return file_path


def build_fix_prompt(finding: dict, pattern: Optional[dict] = None, project_root: str = "") -> str:
    """Build a delegate_task prompt for auto-fixing a bug finding.

    Args:
        finding: Finding dict (title, file, line, severity, evidence, etc.)
        pattern: Optional BugPattern dict (fix_description, scan_type, etc.)
        project_root: Session-Projekt; wenn gesetzt, muss `file` darunter liegen

    Returns:
        A self-contained prompt for delegate_task().
    """
    title = finding.get("title", "Unknown Bug")
    file_path = finding.get("file", "")
    line = finding.get("line", 0)
    evidence = finding.get("evidence", "")
    description = finding.get("description", "")
    pattern_id = finding.get("pattern_id", "")
    suggested_fix = finding.get("suggested_fix", "")
    severity = finding.get("severity", "P2")

    # Pattern details
    fix_description = ""
    scan_query = ""
    scan_file_glob = ""
    if pattern:
        fix_description = pattern.get("fix_description", "")
        scan_query = pattern.get("scan_query", "")
        scan_file_glob = pattern.get("scan_file_glob", "")

    # Use suggested_fix from finding or fix_description from pattern
    fix_instruction = suggested_fix or fix_description or "Manuell prüfen und fixen"

    # Build language-specific verification — jedes Argument einzeln gequotet.
    # B-06: der Verify-Befehl laeuft in einer fremden Shell. Ein relativer
    # Finding-Pfad wurde dort gegen das Arbeitsverzeichnis aufgeloest, nicht
    # gegen das Session-Projekt — die Pruefung traf eine andere Datei (oder
    # keine). Deshalb derselbe aufgeloeste Pfad wie im Outside-Check.
    verify_path = _absolute_target(file_path, project_root)
    if file_path.endswith(".py"):
        # R7-01: der Pfad steht IM Python-Ausdruck — er braucht dort eigene
        # Quotes (repr), sonst ergibt `open(/pfad/x.py)` einen SyntaxError.
        # _shell_arg quotet danach nur noch die Shell-Ebene.
        code = f"compile(open({verify_path!r}).read(), {verify_path!r}, 'exec')"
        verify_cmd = f"python3 -c {_shell_arg(code)}"
    elif file_path.endswith((".ts", ".tsx")):
        verify_cmd = "npx tsc --noEmit --pretty 2>&1 | head -20"
    else:
        verify_cmd = "Prüfe die Änderung manuell"

    path_warning = ""
    if _outside_project(file_path, project_root):
        path_warning = (
            "\n### ⚠️ Pfad-Warnung\n"
            f"`{file_path}` liegt **ausserhalb** des Session-Projekts `{project_root}`.\n"
            "Nicht bearbeiten — pruefe zuerst, ob das Finding oder die Session falsch ist.\n"
        )

    prompt = f"""## Auto-Fix Task: {title}

### Finding
- **Severity:** {severity}
- **Pattern:** {pattern_id}
- **File:** {file_path}:{line}
- **Description:** {description}

### Evidence (aktueller Code Context)
```
{evidence[:500]}
```

### Fix-Anleitung
{fix_instruction}

### Scan-Informationen
- Scan-Typ: {pattern.get('scan_type', 'code_search') if pattern else 'code_search'}
- Such-Query: {scan_query}
- Datei-Glob: {scan_file_glob}
{path_warning}
### Aufgabe
1. **Lokalisieren** — Öffne {file_path} und finde die betroffene Stelle um Zeile {line}
2. **Fix anwenden** — Wende den Fix gemäss der Fix-Anleitung an
3. **Verifizieren** — Führe genau diesen Befehl aus (ein Kommando, POSIX-Shell):
   `{verify_cmd}`
4. **Bericht** — Teile mir mit ob der Fix erfolgreich war oder ob es Probleme gab

### Wichtige Hinweise
- Nur die betroffene Datei editieren, keine anderen Dateien verändern
- Nach dem Fix: Syntax-Prüfung durchführen
- Bei Unsicherheit: Schritt für Schritt vorgehen
- **Optional:** Nutze `code_review(op='review_assistant')` nach dem Fix um den geänderten Code zu reviewen
  (vergleicht main vs HEAD und zeigt Security/Complexity-Delta)
"""
    return prompt


def _ok(data: dict) -> str:
    """Success response — JSON-String für Tool-Output."""
    data.setdefault("status", "ok")
    return json.dumps(data, ensure_ascii=False)


def _err(msg: str) -> str:
    """Error response.

    A-05 (0.6.32): `message` traegt denselben Text wie `error` — ein Consumer,
    der `message` liest, sah bei Handler-Fehlern bisher einen leeren String.
    """
    return json.dumps({"error": msg, "message": msg, "status": "error"},
                      ensure_ascii=False)
