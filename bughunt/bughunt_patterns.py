"""Bug-Hunt Pattern Library — Functions (Daten in data/patterns_data.py)."""
from typing import Optional

from code_intel.bughunt.data.patterns_data import (
    ALL_PATTERNS,
    PATTERNS_BY_CATEGORY,
    PATTERNS_BY_ID,
    PRESETS,
    BugPattern,
)


def resolve_preset(preset_name: str) -> list[str]:
    """Löst ein Preset in Pattern-IDs auf.

    Args:
        preset_name: Name des Presets (z.B. 'medusa-full').

    Returns:
        Liste von Pattern-IDs (z.B. ['A001', 'A002', 'S001', ...]).

    R4-09: die Daten werden lazy geladen (`patterns_data._ensure_loaded`).
    Ohne den Aufruf war `PRESETS` auf einer frischen Instanz leer und die
    Funktion meldete „Unbekanntes Preset ... Verfuegbar: " (leere Liste).
    """
    from code_intel.bughunt.data import patterns_data

    patterns_data._ensure_loaded()
    preset = PRESETS.get(preset_name)
    if not preset:
        raise ValueError(
            f"Unbekanntes Preset: {preset_name}. "
            f"Verfügbar: {', '.join(sorted(PRESETS.keys()))}"
        )

    pattern_ids: list[str] = []
    seen: set[str] = set()
    # T4 preset_default: Patterns mit ``preset_default: false`` (0 Signal ueber
    # viele Projekte, z.B. T002/C002/C007) sind nur ueber explizite Auswahl
    # erreichbar. ``all`` ist der Vollkatalog und ignoriert das Flag.
    include_flagged = (preset_name == "all")

    # 1. Kategorien auflösen
    for cat in preset.get("categories", []):
        for p in PATTERNS_BY_CATEGORY.get(cat, []):
            if not include_flagged and getattr(p, "preset_default", True) is False:
                continue
            if p.pattern_id not in seen:
                pattern_ids.append(p.pattern_id)
                seen.add(p.pattern_id)

    return pattern_ids


def _ensure_patterns_loaded() -> None:
    """R5-34: jeder oeffentliche Accessor muss die Daten laden.

    `_ensure_loaded` stand nur in `resolve_preset` — auf einer frischen Instanz
    lieferten `list_presets`, `list_categories` und `get_pattern` leere
    Ergebnisse, obwohl `resolve_preset('all')` 67 Patterns fand.
    """
    from code_intel.bughunt.data import patterns_data

    patterns_data._ensure_loaded()


def list_presets() -> list[dict]:
    """Listet alle verfügbaren Presets mit Beschreibung und Pattern-Count."""
    _ensure_patterns_loaded()
    result = []
    for name, data in sorted(PRESETS.items()):
        ids = resolve_preset(name)
        result.append({
            "name": name,
            "description": data["description"],
            "pattern_count": len(ids),
            "categories": data.get("categories", []),
        })
    return result


def get_pattern(pattern_id: str) -> Optional[BugPattern]:
    _ensure_patterns_loaded()
    return PATTERNS_BY_ID.get(pattern_id)


def get_patterns_by_category(category: str) -> list[BugPattern]:
    _ensure_patterns_loaded()
    return PATTERNS_BY_CATEGORY.get(category, [])


def get_patterns_by_ids(pattern_ids: list[str]) -> list[BugPattern]:
    _ensure_patterns_loaded()
    return [p for p in (get_pattern(pid) for pid in pattern_ids) if p]


def list_categories() -> list[dict]:
    _ensure_patterns_loaded()
    return [
        {"category": cat, "count": len(patterns)}
        for cat, patterns in sorted(PATTERNS_BY_CATEGORY.items())
    ]


def list_all_patterns() -> list[dict]:
    _ensure_patterns_loaded()
    return [p.to_dict() for p in ALL_PATTERNS]
