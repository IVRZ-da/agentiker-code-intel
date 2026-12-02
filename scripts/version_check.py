#!/usr/bin/env python3
"""
Version Consistency Check für agentiker-code-intel-plugin.

Prüft ob plugin.yaml, pyproject.toml und CHANGELOG.md die gleiche Version führen.
Exit-Codes:
  0 — Konsistent
  1 — Drift erkannt
  2 — Fehler beim Lesen / keine Version gefunden

Usage:
  python3 scripts/version_check.py           # Prüft + Ausgabe
  python3 scripts/version_check.py --quiet    # Nur Exit-Code, keine Ausgabe

Bughunt Runde 9 (R9-06): Bis 0.6.54 wurden die Statuszeilen zwar gebaut, aber
nie gedruckt (`if not quiet: pass`) — das Gate war stumm und damit als CI-Check
wertlos: es meldete weder Drift noch Konsistenz.
"""

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

SOURCES = {
    "plugin.yaml": r"version:\s*([\d.]+)",
    "pyproject.toml": r'version\s*=\s*"([\d.]+)"',
    "CHANGELOG.md": r"^## \[([\d.]+)\]",
    "VERSION": r"^\s*v?([\d.]+)\s*$",
}


def extract_version(filepath: str, pattern: str) -> str | None:
    """Extrahiert eine Version via Regex aus einer Datei."""
    path = REPO_ROOT / filepath
    if not path.exists():
        return None
    try:
        text = path.read_text("utf-8")
        m = re.search(pattern, text, re.MULTILINE)
        return m.group(1) if m else None
    except (OSError, UnicodeDecodeError):
        return None


def check(quiet: bool = False) -> int:
    """Prüft Version-Konsistenz. Returns 0=ok, 1=drift, 2=error."""
    versions = {
        name: extract_version(name, pattern) for name, pattern in SOURCES.items()
    }

    found = {name: ver for name, ver in versions.items() if ver is not None}
    if not found:
        if not quiet:
            print(
                "version_check: FEHLER — in keiner Quelle eine Version gefunden "
                f"({', '.join(SOURCES)})"
            )
        return 2

    unique = set(found.values())
    # R17-13: Eine fehlende oder nicht parsebare Quelle ist kein "konsistent".
    # Vorher filterte `found` die None-Werte weg; blieb eine Quelle uebrig,
    # meldete das Skript "konsistent" mit Exit 0 — auch mit --quiet, also im
    # CI still, waehrend check_version_consistency() im Hook auf demselben
    # Baum rot meldete.
    missing_sources = sorted(set(SOURCES) - set(found))
    if missing_sources:
        if not quiet:
            print(
                "version_check: FEHLER — keine Version gefunden in: "
                + ", ".join(missing_sources)
            )
            print("  Muster in der Datei pruefen; eine fehlende Quelle ist kein 'konsistent'.")
        return 2
    if len(unique) > 1:
        # Mehrheit als Referenz: die abweichende Datei wird markiert.
        reference = max(unique, key=lambda ver: sum(1 for v in found.values() if v == ver))
        if not quiet:
            print(f"version_check: DRIFT erkannt (Referenz {reference})")
            for name, ver in versions.items():
                shown = ver or "NICHT GEFUNDEN"
                mark = "" if ver == reference else "  ← DRIFT"
                print(f"  {name}: {shown}{mark}")
        return 1

    version = next(iter(unique))
    if not quiet:
        missing = sorted(set(SOURCES) - set(found))
        suffix = f" (ohne {', '.join(missing)})" if missing else ""
        print(f"version_check: {version} konsistent in {', '.join(sorted(found))}{suffix}")
    return 0


if __name__ == "__main__":
    sys.exit(check(quiet="--quiet" in sys.argv))
