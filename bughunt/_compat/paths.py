"""shared/paths.py — eine Wahrheit fuer alle Nutzdaten-Pfade des Plugins.

Warum
-----
Nutzdaten (Sessions, Recherche-Ergebnisse, Custom-Patterns) gehoerten bisher
in das Plugin-Verzeichnis (``bughunt/data/``, ``research/data/``). Folgen:

* ein Plugin-Update ueberschreibt oder verwirrt Nutzdaten,
* Backups muessen Code und Daten auseinanderhalten,
* Tests schrieben in die echten Datenverzeichnisse (ueber 1000 Leichen).

Deshalb liegt alles Nutzdaten-Zeug jetzt in ``~/.hermes/data/scout`` — neben den
Daten der anderen Plugins, nicht im Code-Repo.

Ueberschreiben
--------------
``SCOUT_DATA_DIR`` setzen, um ein anderes Wurzelverzeichnis zu nutzen. Tests
und ``scripts/run_evals.py`` tun genau das, damit sie nichts Echtes anfassen.

Versionierte Ausnahme
---------------------
``bughunt/data/patterns_data.json`` (die 69 Built-in-Patterns) ist *Code*, kein
Nutzdatenverzeichnis. Sie bleibt im Plugin und wird hier bewusst nicht angefasst.
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

logger = logging.getLogger("scout.paths")

PLUGIN_DIR = Path(__file__).resolve().parent.parent

#: Verzeichnisname unter ``<hermes-home>/plugin-data/``.
PLUGIN_SLUG = "agentiker-code-intel"

#: Umgebungsvariable, die das Wurzelverzeichnis fuer Nutzdaten ueberschreibt.
ENV_DATA_DIR = "BUGHUNT_DATA_DIR"
#: Alter Schalter (Scout-Zeit) — bleibt als Fallback lesbar.
ENV_DATA_DIR_LEGACY = "SCOUT_DATA_DIR"


def legacy_root() -> Path:
    """Alter Wurzelpfad (Scout-Plugin-Daten) — Quelle fuer die einmalige Kopie.

    Bleibt unangetastet (kein Move): der Altordner dient als Archiv, bis Scout
    entfernt ist.
    """
    return _hermes_home() / "plugin-data" / "agentiker-scout"


def _expand(raw: str) -> Path:
    """``Path.expanduser`` ohne Import-Risiko (S3-09).

    ``expanduser`` wirft ``RuntimeError``, wenn der Benutzer nicht existiert
    (``SCOUT_DATA_DIR=~tippfehler``). Der Aufruf stand auf Modulebene — der
    ganze Plugin-Import starb, alle drei Namespaces und jedes Tool verschwanden.
    Im Fehlerfall bleibt der Rohpfad stehen.
    """
    try:
        return Path(raw).expanduser()
    except (RuntimeError, ValueError, OSError):
        return Path(raw)


def _hermes_home() -> Path:
    """Hermes-Home: ``$HERMES_HOME`` vor Host-Modul, sonst ``~/.hermes``.

    Die Env-Variable gewinnt, weil sie auch ohne Host gilt (Skripte, Tests,
    Unterprozesse). Vorher fragte die Funktion nur ``hermes_constants``; im
    Standalone-Betrieb fiel sie auf ``~/.hermes`` zurueck und ``HERMES_HOME``
    war wirkungslos — derselbe Fehler wie in code_intel (Bughunt F12).

    C-12: Der Rueckgabewert wird immer aufgeloest. Vorher blieb ein relatives
    ``HERMES_HOME`` relativ: ``LEGACY_ROOT`` zeigte dann abhaengig vom cwd
    woanders hin, waehrend ``DATA_ROOT`` (``resolve_data_root``) schon absolut
    war. Beide Wurzeln muessen denselben Bezug haben.
    """
    raw = os.environ.get("HERMES_HOME", "").strip()
    if raw:
        return _expand(raw).resolve()
    try:  # noqa: PLC0415 - Host-Modul, im Standalone-Betrieb nicht vorhanden
        from hermes_constants import get_hermes_home
    except Exception:  # noqa: BLE001 - kein Host = Default
        return (Path.home() / ".hermes").resolve()
    try:
        return Path(get_hermes_home()).expanduser().resolve()
    except Exception:  # noqa: BLE001
        return (Path.home() / ".hermes").resolve()


#: Beim Import aufgeloest (wie DATA_ROOT). Tests, die einen anderen Legacy-Store
#: simulieren, setzen das Attribut direkt.
LEGACY_ROOT: Path = legacy_root()


def resolve_data_root() -> Path:
    """Wurzelverzeichnis fuer alle Nutzdaten (Env > plugin-data pro Profil).

    Review #157391 Punkt 4: vorher hartkodiert ``~/.hermes/data/scout``, damit
    teilten sich alle Hermes-Profile einen Store und ``HERMES_HOME`` war
    wirkungslos.
    """
    raw = (os.environ.get(ENV_DATA_DIR, "") or os.environ.get(ENV_DATA_DIR_LEGACY, "")).strip()
    if raw:
        return _expand(raw).resolve()
    return (_hermes_home() / "plugin-data" / PLUGIN_SLUG).resolve()


# Beim Import aufgeloest, damit Import-Zeit-Konstanten in den Domain-Modulen
# funktionieren. Wer zur Laufzeit umschalten will, setzt die Env-Variable vor
# dem Import (so machen es conftest.py und scripts/run_evals.py) oder ruft
# reload_paths().
DATA_ROOT: Path = resolve_data_root()

# Bug-Hunt
BUGHUNT_DIR: Path = DATA_ROOT / "bughunt"
SESSIONS_DIR: Path = BUGHUNT_DIR / "sessions"
EXPORTS_DIR: Path = BUGHUNT_DIR / "exports"
PATTERNS_DIR: Path = BUGHUNT_DIR / "patterns"
CUSTOM_PATTERNS_FILE: Path = PATTERNS_DIR / "custom_patterns.json"

def _all_dirs() -> tuple[Path, ...]:
    """Aktuelle Verzeichnisliste — bewusst berechnet, nicht als Modul-Konstante.

    Eine Konstante wuerde die Pfade beim Import einfrieren; nach
    ``reload_paths()`` haette ``ensure_dirs()`` dann die alten Verzeichnisse
    angelegt und die neuen gefehlt.
    """
    return (
        BUGHUNT_DIR,
        SESSIONS_DIR,
        EXPORTS_DIR,
        PATTERNS_DIR,
    )


def _legacy_belongs_to_home() -> bool:
    """Gehoert ``LEGACY_ROOT`` zu dem Hermes-Home, in dem dieser Prozess laeuft?

    R5-20: Nur dann darf migriert werden. Ein Legacy-Pfad aus einem anderen
    Home (etwa der Default-Store, waehrend ``HERMES_HOME`` auf ein fremdes
    Profil zeigt) wuerde fremde Daten verschieben und am alten Ort loeschen.
    """
    try:
        return LEGACY_ROOT.resolve().is_relative_to(_hermes_home().resolve())
    except (OSError, ValueError):  # pragma: no cover - nur bei kaputten Pfaden
        return False


def migrate_legacy_root() -> Path | None:
    """Kopiert ``plugin-data/agentiker-scout`` (Scout-Plugin) einmalig nach hier.

    Nicht-destruktiv: die Quelle wird nur gelesen (kein ``move``), vorhandene
    Ziele werden nie ueberschrieben. Laeuft nur, wenn kein Env-Override gesetzt
    ist; idempotent.
    """
    if (os.environ.get(ENV_DATA_DIR, "") or os.environ.get(ENV_DATA_DIR_LEGACY, "")).strip():
        return None
    if not LEGACY_ROOT.is_dir() or LEGACY_ROOT == DATA_ROOT:
        return None
    if not _legacy_belongs_to_home():
        logger.warning(
            "bughunt: Legacy-Store %s liegt ausserhalb von %s — keine Kopie",
            LEGACY_ROOT, _hermes_home(),
        )
        return None
    copied = 0
    for src in sorted(LEGACY_ROOT.rglob("*")):
        if not src.is_file():
            continue
        rel = src.relative_to(LEGACY_ROOT)
        if rel.parts[0] != "bughunt":
            continue  # nur die bughunt-Daten; research/analysis sind migriert/entfallen
        if src.name.endswith(".lock"):
            continue
        dst = DATA_ROOT / rel
        if dst.exists():
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied += 1
        except OSError as exc:  # pragma: no cover
            logger.warning("bughunt: konnte %s nicht kopieren: %s", src, exc)
    if not copied:
        return None
    logger.info("bughunt: %d Datei(en) aus %s nach %s kopiert", copied, LEGACY_ROOT, DATA_ROOT)
    return DATA_ROOT


def ensure_dirs() -> list[Path]:
    """Legt alle Nutzdatenverzeichnisse an. Gibt die angelegten Pfade zurueck."""
    migrate_legacy_root()
    created: list[Path] = []
    for path in _all_dirs():
        try:
            path.mkdir(parents=True, exist_ok=True)
            created.append(path)
        except OSError as exc:  # pragma: no cover - nur bei kaputten Rechten
            logger.warning("scout: konnte %s nicht anlegen: %s", path, exc)
    return created


def describe() -> dict[str, str]:
    """Aktuelle Pfadbelegung — fuer Diagnose und ``--show-paths``."""
    return {
        "data_root": str(DATA_ROOT),
        "sessions": str(SESSIONS_DIR),
        "exports": str(EXPORTS_DIR),
        "custom_patterns": str(CUSTOM_PATTERNS_FILE),
        "plugin_dir": str(PLUGIN_DIR),
    }


#: Attributname -> Pfad. Basis fuer reload_paths() und fuer das Nachziehen von
#: Modulen, die die Konstanten per ``from x import y`` kopiert haben.
PATH_ATTRS = (
    "DATA_ROOT",
    "BUGHUNT_DIR",
    "SESSIONS_DIR",
    "EXPORTS_DIR",
    "PATTERNS_DIR",
    "CUSTOM_PATTERNS_FILE",
)


def reload_paths() -> dict[str, Path]:
    """Alles neu aus der Env-Variable aufloesen (Wurzel + abgeleitete Pfade).

    Wird von Tests und ``scripts/run_evals.py`` genutzt, wenn die Umschaltung
    erst nach dem Import erfolgt. Module, die die Konstanten kopiert haben,
    muessen ihre Attribute danach selbst nachziehen — deshalb gibt es
    ``PATH_ATTRS`` als Namensliste.
    """
    global DATA_ROOT, BUGHUNT_DIR, SESSIONS_DIR, EXPORTS_DIR, PATTERNS_DIR, CUSTOM_PATTERNS_FILE
    global LEGACY_ROOT

    DATA_ROOT = resolve_data_root()
    LEGACY_ROOT = legacy_root()
    BUGHUNT_DIR = DATA_ROOT / "bughunt"
    SESSIONS_DIR = BUGHUNT_DIR / "sessions"
    EXPORTS_DIR = BUGHUNT_DIR / "exports"
    PATTERNS_DIR = BUGHUNT_DIR / "patterns"
    CUSTOM_PATTERNS_FILE = PATTERNS_DIR / "custom_patterns.json"

    return {name: globals()[name] for name in PATH_ATTRS}
