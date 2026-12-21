"""Klassifikation von Tool-Ergebnissen (R2, 0.6.33).

Vorher gab es zwei Kopien derselben Entscheidung:
``bughunt/bughunt_hooks._is_error_result`` und
``research/research_hooks._is_error_result``. Beide beantworten dieselbe Frage —
"ist dieses Tool-Result ein Fehler?" — aber mit auseinanderlaufenden Regeln:
die Research-Fassung kannte kein ``ok``-Feld, kein ``record_status`` und kein
``not_found``; die Bughunt-Fassung akzeptierte nur JSON-Strings, keine dicts.
Diese Datei ist die eine Stelle, an der die Frage beantwortet wird.
"""

from __future__ import annotations

import json
from typing import Any

#: Zustaende, die einen Fehlschlag bedeuten. ``not_found`` zaehlt dazu: ein
#: nicht gefundenes Ergebnis ist kein brauchbares Ergebnis (A-04/B-08).
ERROR_STATES = frozenset({"error", "failed", "failure", "not_found"})

#: Zustaende, die einen Erfolg bedeuten. Alles andere ist *unbekannt* und
#: entscheidet nicht — es gilt dann nur noch das ``error``-Feld.
OK_STATES = frozenset({"ok", "success", "completed", "done"})


def is_error_result(result: Any) -> bool:
    """True nur fuer echte Fehlerantworten.

    Praezedenz (von stark nach schwach):

    1. ``ok`` als echtes ``bool`` gewinnt gegen jeden Status — das ist das
       ausdrueckliche Werkzeug-Verdikt (``fmt_research_status`` setzt es).
       Ein ``ok``, das kein ``bool`` ist (z.B. ``0``), ist *kein* Verdikt.
    2. ``record_status``, dann ``status``: bekannter Fehlerzustand -> Fehler,
       bekannter Erfolgszustand -> kein Fehler. Nur *explizite* Werte zaehlen;
       ein unbekannter Status (z.B. ``partial``) ist kein Fehler.
    3. Ohne bekannten Status entscheidet das ``error``-Feld (Legacy-Antworten
       wie ``{"error": "kaputt"}`` bleiben Fehler).

    Ein Result darf ein dict oder ein JSON-String sein. Ein nicht parsebarer
    String ist *kein* Fehler: Legacy-Hosts liefern teils freie Texte, und das
    Wort "error" im Fliesstext ist kein Verdikt (R5-35). ``None`` und alles
    andere sind ebenfalls kein Fehler.
    """
    if isinstance(result, dict):
        data: dict[str, Any] = result
    elif isinstance(result, str) and result.strip():
        try:
            parsed = json.loads(result)
        except (json.JSONDecodeError, TypeError, ValueError):
            return False
        if not isinstance(parsed, dict):
            return False
        data = parsed
    else:
        return False

    verdict = data.get("ok")
    if isinstance(verdict, bool):
        # R8-04-Nit: nur echtes bool — `{"ok": 0, "status": "error"}` war sonst
        # ein Erfolg.
        return not verdict

    for field in ("record_status", "status"):
        state = str(data.get(field, "")).strip().lower()
        if state in ERROR_STATES:
            return True
        if state in OK_STATES:
            # R7-12: status=ok + error-Feld ist kein Fehler. Ein Security-Scan
            # mit "error": "partial failure" meldete sonst Fehler, obwohl das
            # Ergebnis brauchbar war.
            return False

    return bool(data.get("error"))
