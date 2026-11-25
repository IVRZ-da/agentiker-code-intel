"""Kindprozess fuer den Text-Fallback von ``code_batch_refactor`` (Bughunt R7-02).

Der Fallback kompiliert das Nutzer-Pattern als Python-Regex. Katastrophales
Backtracking laesst sich im Elternprozess nicht abbrechen (die C-Engine haelt die
GIL, SIGALRM greift erst nach der Rueckkehr). Deshalb laeuft die Arbeit hier und
der Elternprozess beendet die Prozessgruppe per ``subprocess.run(timeout=…)``.

Aufruf: ``python _fallback_worker.py <in.json> <out.json>``
"""

import json
import sys
from pathlib import Path


def main() -> int:
    """Liest den Auftrag, ruft den Fallback und schreibt das Ergebnis als JSON."""
    if len(sys.argv) != 3:
        sys.stderr.write("usage: _fallback_worker.py <in.json> <out.json>\n")
        return 2

    payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    mode = payload.get("mode", "scan")

    from code_intel.tools.batch import _fallback_apply, _fallback_scan

    if mode == "apply":
        result = _fallback_apply(
            payload["directory"],
            payload["pattern"],
            payload.get("rewrite", ""),
            payload["file_glob"],
        )
    else:
        result = _fallback_scan(
            payload["directory"],
            payload["pattern"],
            payload["file_glob"],
        )

    Path(sys.argv[2]).write_text(json.dumps(result), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
