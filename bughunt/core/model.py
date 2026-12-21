"""Bug-Hunt Datenmodell — Finding und BugHuntSession.

Finding: Ein einzelnes Bug-Finding (title, severity, file, line, ...)
BugHuntSession: Ein Scan-Durchlauf (findings, status, project)
"""

import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

# ======================================================================
# Pfade — eine Wahrheit in shared/paths.py (Nutzdaten ausserhalb des Repos)
# ======================================================================

PLUGIN_DIR = Path(__file__).parent.parent

from code_intel.bughunt._compat import paths as _paths  # noqa: E402

DATA_DIR = _paths.DATA_ROOT
SESSIONS_DIR = _paths.SESSIONS_DIR
PATTERNS_DIR = _paths.PATTERNS_DIR
CUSTOM_PATTERNS_FILE = _paths.CUSTOM_PATTERNS_FILE
CUSTOM_PREFIX = "CUSTOM_"
MAX_CUSTOM_PATTERNS = 500
MAX_SESSIONS = 100
SESSION_TTL_DAYS = 30

# ======================================================================
# Konstanten
# ======================================================================

SEVERITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3, "INFO": 4}
SEVERITY_VALUES = list(SEVERITY_ORDER.keys())

#: Altbestand-Schreibweisen (R9-39). Die Reports und das Finding-Schema fuehren
#: ``P4`` als eigene Stufe; die Session kennt sie nicht. ``P4`` wird deshalb
#: beim Erfassen auf ``INFO`` abgebildet (niedrigste Stufe), statt den Aufruf
#: mit einem ungueltigen Wert abzuweisen.
SEVERITY_ALIASES = {"P4": "INFO"}


def normalize_severity(value: object) -> str:
    """Severity fuer den internen Gebrauch normalisieren (R9-39)."""
    sev = str(value or "").strip().upper()
    return SEVERITY_ALIASES.get(sev, sev)

FINDING_STATUSES = [
    "open", "triaged", "in_progress", "fixed",
    "verified", "false_positive", "wont_fix",
]

#: Status, die einen Befund als abgeschlossen markieren (R4-12). Sie zaehlen
#: weder im Report noch in stats/close als offene Funde.
#: B-02: ``verified`` gehoert NICHT dazu. Verify bestaetigt nur, dass der Fehler
#: noch da ist — der Befund ist damit ungefixt und in jedem offenen Zaehler
#: weiter sichtbar. Vorher verschwand ein bestaetigter Fehler aus allen
#: offenen Summen, obwohl genau seine Bestaetigung die Arbeit begruendet.
CLOSED_FINDING_STATUSES = frozenset({"fixed", "false_positive", "wont_fix"})

#: Status, die fuer die Dublettenpruefung Historie sind (R7-15). ``verified``
#: fehlt hier bewusst: verify setzt einen weiterhin vorhandenen Fehler auf
#: ``verified``; stand er in der Ausnahmeliste, legte der naechste Scan fuer
#: denselben Treffer jedes Mal einen neuen Eintrag an. Nach B-02 ist das auch
#: zaehltechnisch konsistent: verified heisst "bestaetigt, ungefixt" — also
#: offen fuer Zaehlung UND weiter Teil des Inhaltsvergleichs.
DEDUPE_HISTORY_STATUSES = frozenset({"fixed", "false_positive", "wont_fix"})

FINDING_CATEGORIES = [
    "security", "code-quality", "typescript", "react-next",
    "admin-ui", "performance", "testing", "dependency",
    "database", "other",
]


def _title_key(title: str) -> str:
    """Titel als Vergleichsschluessel: Whitespace/Case egal."""
    return " ".join(str(title or "").split()).casefold()


#: Status, unter denen ein Finding als abgeschlossen gilt (R4-12, R5-32).
#: Eine Quelle fuer Report, stats, close und die Dublettenpruefung: vorher
#: fehlte ``wont_fix`` in der Ausnahmeliste von ``add_finding_unique`` — ein
#: bewusst verworfener Befund wurde beim Re-Scan still verschluckt.


def is_same_finding(a: dict, b: dict) -> bool:
    """Inhaltliche Dublette: gleiche Fundstelle, Pattern und Titel, beide nicht Historie.

    Wird von ``add_finding_unique`` und vom Merge unter dem Session-Lock
    benutzt (R5-17). ``column == 0`` ist Wildcard (Alt-Findings ohne Spalte).

    Historie sind nur die Endzustaende aus ``DEDUPE_HISTORY_STATUSES``
    (``fixed``, ``false_positive``, ``wont_fix``). ``verified`` ist KEIN
    Endzustand: B-02 — ein verifizierter Fehler ist bestaetigt, aber ungefixt;
    er bleibt offen (zaehlt in ``CLOSED_FINDING_STATUSES``-Zaehlungen mit) und
    nimmt deshalb weiter am Inhaltsvergleich teil, damit ein Re-Scan keine
    zweite Kopie desselben Fehlers anlegt.
    """
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    if not (a.get("file") or a.get("pattern_id")):
        return False
    # R7-15: nur echte Endzustaende sind Historie; ``verified`` nimmt weiter am
    # Inhaltsvergleich teil (siehe DEDUPE_HISTORY_STATUSES).
    if a.get("status") in DEDUPE_HISTORY_STATUSES or b.get("status") in DEDUPE_HISTORY_STATUSES:
        return False
    if a.get("file") != b.get("file") or a.get("line") != b.get("line"):
        return False
    try:
        a_col = int(a.get("column", 0) or 0)
        b_col = int(b.get("column", 0) or 0)
    except (TypeError, ValueError):
        return False
    if not (a_col == b_col or a_col == 0 or b_col == 0):
        return False
    if a.get("pattern_id") != b.get("pattern_id"):
        return False
    return _title_key(a.get("title", "")) == _title_key(b.get("title", ""))


def severity_buckets(findings) -> list[str]:
    """Severity-Werte fuer Breakdown und Abschnitte, in kanonischer Reihenfolge.

    R7-34: Report-Breakdown (``findings_count``) und Severity-Abschnitte liefen
    beide ueber eine fest verdrahtete Liste ``P0..P3, INFO``. Ein Finding mit
    nicht-kanonischer Severity (Altbestand: ``P4``) fiel aus beiden heraus —
    der Kopf nannte 29 offene Funde, die Breakdown-Summe 25. Hier stehen alle
    tatsaechlich vorkommenden Werte, bekannte zuerst, unbekannte alphabetisch.
    """
    seen: set[str] = set()
    for f in findings or []:
        if not isinstance(f, dict):
            continue
        seen.add(str(f.get("severity") or "P3").strip().upper() or "P3")
    ordered = [sev for sev in SEVERITY_VALUES if sev in seen]
    ordered += sorted(seen - set(SEVERITY_VALUES))
    return ordered or ["P3"]


# ======================================================================
# Datenmodell: Finding
# ======================================================================

def _as_str(value: Any) -> str:
    return "" if value is None else str(value)


def _as_opt_str(value: Any) -> Optional[str]:
    return None if value is None else str(value)


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _as_list(value: Any) -> list:
    return list(value) if isinstance(value, (list, tuple)) else []


def _as_findings(value: Any) -> list[dict]:
    if not isinstance(value, (list, tuple)):
        return []
    return [item for item in value if isinstance(item, dict)]


#: Felder, die ``Finding.from_dict`` uebernimmt (R9-15).
_FINDING_FIELDS = frozenset({
    "id", "title", "severity", "category", "file", "line", "column",
    "description", "evidence", "pattern_id", "suggested_fix", "status",
    "notes", "created_at", "updated_at", "finding_class",
})


class Finding:
    """Ein einzelnes Bug-Finding."""

    def __init__(self, title: str = "", severity: str = "P2",
                 category: str = "other", file: str = "", line: int = 0,
                 description: str = "", evidence: str = "",
                 pattern_id: str = "", suggested_fix: str = "",
                 status: str = "open", column: int = 0,
                 finding_class: str = ""):
        self.id = str(uuid.uuid4())[:8]
        self.title = title
        self.severity = severity
        self.category = category
        self.file = file
        self.line = line
        # R4-22: die Spalte gehoert zur Fundstelle. Ohne sie kollabieren zwei
        # Treffer desselben Musters auf einer Zeile im Dedupe-Schluessel.
        self.column = column
        self.description = description
        self.evidence = evidence
        self.pattern_id = pattern_id
        # U3: optionales Klassen-/Mechanik-Tag (z.B. "deadline", "redaction"),
        # gesetzt per triage; Report gruppiert und zaehlt danach.
        self.finding_class = finding_class
        self.suggested_fix = suggested_fix
        self.status = status
        self.notes = ""
        now = datetime.now(timezone.utc).isoformat()
        self.created_at = now
        self.updated_at = now
        # R9-15: unbekannte Felder aus einer neueren Datei bleiben erhalten.
        self.extra: dict = {}

    def to_dict(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if k != "extra"}
        # R9-15: unbekannte Felder wieder herausgeben, sonst gingen sie beim
        # Speichern verloren (Vorwaerts-Kompatibilitaet mit neueren Dateien).
        d.update({k: v for k, v in self.extra.items() if k not in d})
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Finding":
        """Finding aus einem Dict — nur bekannte Felder (R9-15)."""
        f = cls()
        for key, value in (d or {}).items():
            if key in _FINDING_FIELDS:
                setattr(f, key, value)
            else:
                f.extra[key] = value
        return f

    @staticmethod
    def validate_severity(v: str) -> bool:
        return v.upper() in SEVERITY_VALUES

    @staticmethod
    def validate_status(v: str) -> bool:
        return v in FINDING_STATUSES


# ======================================================================
# Datenmodell: BugHuntSession
# ======================================================================

class BugHuntSession:
    """Eine Bug-Hunt Session (entspricht einem Scan-Durchlauf)."""

    #: Felder, die ``from_dict`` uebernimmt (R9-15). Alles andere landet in
    #: ``extra`` — vorher setzte ``setattr`` beliebige Schluessel und eine
    #: Datei mit ``"findings": "x"`` legte jedes Tool lahm.
    _LOAD_FIELDS = frozenset({
        "session_id", "project", "scope", "focus_areas", "findings",
        "status", "started_at", "closed_at", "summary", "scan_count",
    })

    #: Typ-Korrekturen beim Laden (R9-15).
    _COERCE = {
        "session_id": _as_str,
        "project": _as_str,
        "scope": _as_str,
        "focus_areas": _as_list,
        "findings": _as_findings,
        "status": _as_str,
        "started_at": _as_str,
        "closed_at": _as_opt_str,
        "summary": _as_str,
        "scan_count": _as_int,
    }

    def __init__(self, project: str = "", scope: str = "quick",
                 focus_areas: Optional[list[str]] = None):
        self.session_id = str(uuid.uuid4())[:12]
        self.project = project
        self.scope = scope  # quick, comprehensive, custom
        self.focus_areas = focus_areas or []
        self.findings: list[dict] = []
        self.status = "open"
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.closed_at: Optional[str] = None
        self.summary = ""
        self.scan_count = 0
        # R9-15: unbekannte Felder aus der Datei bleiben beim Speichern erhalten.
        self.extra: dict = {}
        # R7-08: Stand beim Laden. Nur damit laesst sich beim Speichern ein
        # Delta statt eines Maximums berechnen — zwei parallele Scans, die
        # beide 0 laden und 1 schreiben, ergaben sonst auf der Platte 1.
        # None = frisch konstruiert (ein gesetzter scan_count ist absolut).
        self._scan_count_base: Optional[int] = None

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        d.pop("_scan_count_base", None)
        extra = d.pop("extra", None) or {}
        # R9-15: unbekannte Felder aus der Datei unveraendert zurueckschreiben.
        d.update({k: v for k, v in extra.items() if k not in d})
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "BugHuntSession":
        """Session aus einem Dict bauen — nur bekannte Felder, typgeprueft.

        R9-15: ``setattr`` fuer jeden Schluessel machte aus einer Datei mit
        ``{"__class__": …}`` oder ``{"findings": "x"}`` eine Session, an der
        danach jedes Tool starb (``'str' object has no attribute 'append'``).
        Unbekannte Schluessel wandern nach ``extra`` und bleiben erhalten.
        """
        s = cls()
        for key, value in (d or {}).items():
            if key in cls._LOAD_FIELDS:
                coerced = cls._COERCE.get(key)
                if coerced is not None:
                    value = coerced(value)
                setattr(s, key, value)
            else:
                s.extra[key] = value
        return s

    def add_finding_unique(self, finding: Finding) -> tuple[str, bool]:
        """Finding hinzufügen; gibt ``(finding_id, created)`` zurück.

        Duplikat = gleicher file + line + pattern_id **und gleicher Titel** und
        Status nicht abgeschlossen. Der Titel gehörte vorher nicht zum
        Schlüssel: zwei verschiedene Befunde an derselben Datei/Zeile (etwa
        "Enum-Union fehlt" und "Sammelbefund P2") galten als derselbe Eintrag,
        der zweite verschwand still und der Aufrufer bekam die id des ersten
        zurueck (Befund 66223f0b).

        ``created=False`` sagt dem Aufrufer, dass nichts gespeichert wurde.
        """
        has_id_fields = bool(finding.file or finding.pattern_id)
        new_dict = finding.to_dict()
        if has_id_fields:
            for existing in self.findings:
                # R5-32/B-02: der Dedupe-Schluessel kommt aus
                # DEDUPE_HISTORY_STATUSES (nur echte Endzustaende). ``verified``
                # bleibt draussen, damit der Re-Scan keine Kopie anlegt.
                if is_same_finding(existing, new_dict):
                    return existing["id"], False
        d = new_dict
        # Letzte Sicherung: eine zufaellig doppelte uuid8 darf keinen fremden
        # Eintrag ueberschreiben oder den neuen verschlucken.
        taken = {f.get("id") for f in self.findings}
        while d["id"] in taken:
            d["id"] = str(uuid.uuid4())[:8]
        self.findings.append(d)
        return d["id"], True

    def add_finding(self, finding: Finding) -> str:
        """Finding hinzufügen (mit Duplikat-Prüfung). Gibt die finding_id zurück."""
        return self.add_finding_unique(finding)[0]

    def update_finding(self, finding_id: str, updates: dict) -> bool:
        """Finding aktualisieren. Returns True bei Erfolg."""
        for existing in self.findings:
            if existing["id"] == finding_id:
                allowed = {"severity", "status", "notes", "suggested_fix", "title",
                           "description", "finding_class"}
                for k, v in updates.items():
                    if k in allowed:
                        existing[k] = v
                existing["updated_at"] = datetime.now(timezone.utc).isoformat()
                return True
        return False

    def get_findings(self, severity: str = None, status: str = None,
                     category: str = None, file: str = None) -> list[dict]:
        """Gefilterte Findings, sortiert nach Severity (P0 zuerst).

        R21-B2/B6/B7: alle Filterwerte werden case-insensitiv verglichen.
        Vorher prueften ``_filter_error`` und dieser Filter unterschiedlich —
        ``category='Security'`` bestand die Validierung und lieferte dann still
        0 Treffer. ``severity='P4'`` ist im Schema erlaubt und wird beim
        Speichern zu INFO; der Filter bildet das jetzt nach. ``status='all'``
        hebt den Filter auf, ``'closed'`` deckt alle Endzustaende ab.
        """
        results = self.findings
        if severity:
            wanted = str(severity).strip().upper()
            if wanted == "P4":
                wanted = "INFO"
            results = [f for f in results if str(f.get("severity") or "").upper() == wanted]
        if status:
            wanted_status = str(status).strip().lower()
            if wanted_status != "all":
                if wanted_status == "closed":
                    # R21-B7: "closed" ist sowohl ein echter Status als auch
                    # der Sammelbegriff der Liste — beides muss treffen.
                    erlaubt = {str(s).lower() for s in CLOSED_FINDING_STATUSES} | {"closed"}
                    results = [f for f in results
                               if str(f.get("status") or "").lower() in erlaubt]
                else:
                    results = [f for f in results
                               if str(f.get("status") or "").lower() == wanted_status]
        if category:
            wanted_category = str(category).strip().lower()
            results = [f for f in results
                       if str(f.get("category") or "").lower() == wanted_category]
        if file:
            results = [f for f in results if file.lower() in f.get("file", "").lower()]
        return sorted(results, key=lambda x: SEVERITY_ORDER.get(x.get("severity", "P3"), 5))

    def findings_count(self, only_open: bool = False) -> dict[str, int]:
        """Zählung pro Severity.

        ``only_open=True`` laesst abgeschlossene Findings weg (``fixed``,
        ``false_positive``, ``wont_fix``). R4-12: Report, stats und close
        zaehlten vorher ``false_positive`` als offene P0 mit — nach einer
        Triage standen 60 Fixture-Treffer weiter im Ergebnisdokument.

        B-02: ``verified`` ist bestaetigt, aber ungefixt — es zaehlt als offen.

        B-01: derselbe Schluessel wie ``severity_buckets``/Report. Vorher
        wurden nur exakte ``SEVERITY_VALUES`` gezaehlt; ``P4``, ``"p2"`` oder
        ``null`` fielen still heraus und die Summe lag unter der Zahl der
        offenen Findings. Jetzt wird normalisiert (trim/upper, leer → ``P3``),
        unbekannte Werte bekommen einen eigenen Schluessel.
        """
        counts = {s: 0 for s in SEVERITY_VALUES}
        for f in self.findings:
            if not isinstance(f, dict):
                continue
            if only_open and f.get("status") in CLOSED_FINDING_STATUSES:
                continue
            sev = str(f.get("severity") or "P3").strip().upper() or "P3"
            counts[sev] = counts.get(sev, 0) + 1
        return counts

    def close(self, summary: str = "") -> None:
        """Session als abgeschlossen markieren.

        R9-36: idempotent — ein zweiter Aufruf ueberschreibt den
        urspruenglichen Zeitstempel nicht.
        R18-B3: eine neue Zusammenfassung wird uebernommen. Vorher verwarf der
        zweite Aufruf sie still, waehrend der Handler ``persisted: true``
        meldete und der Report weiter die erste zeigte.
        """
        if str(self.status) == "closed":
            if summary:
                self.summary = summary
            return
        self.status = "closed"
        self.closed_at = datetime.now(timezone.utc).isoformat()
        self.summary = summary
