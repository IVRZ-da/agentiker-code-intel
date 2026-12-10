#!/usr/bin/env python3
"""Sammelminimum-Waechter: verschwinden Tests still aus der Sammlung?

Hintergrund (Bughunt R43, `f94ba215`): ``tests/test_property_based.py`` macht
``pytest.importorskip("hypothesis")``. Fehlte ``hypothesis`` in der Laufzeit-Env,
sammelte die Datei **0** Tests — kein Fehler, kein Skip, nichts. Der
Pre-Commit-Hook meldete "5029 passed" und niemand sah, dass 11 Tests nie liefen.

Der Waechter zaehlt die gesammelten Tests und vergleicht sie mit
``.collect_minimum`` im Repo-Wurzelverzeichnis. Unter dem Minimum bricht der
Commit ab; ein bewusst entfernter Test zieht das Minimum im selben Commit nach.

Aufruf:
    python3 scripts/collect_floor.py --check      # Gate
    python3 scripts/collect_floor.py --update     # .collect_minimum neu setzen
    python3 scripts/collect_floor.py --show       # nur messen
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIN_FILE = ROOT / ".collect_minimum"

# "5040 tests collected in 3.11s" / "5029/5040 tests collected, 11 deselected"
_COLLECTED_RE = re.compile(r"(\d+)(?:/(\d+))?\s+tests?\s+collected")


def parse_collected(output: str) -> int | None:
    """Anzahl gesammelter Tests aus ``pytest --collect-only -q``.

    Bei ``N/M`` ist ``N`` die Zahl der gesammelten (also ausgewaehlten) Tests.
    """
    matches = _COLLECTED_RE.findall(output or "")
    if not matches:
        return None
    first, second = matches[-1]
    return int(first or second)


def collect(python: str | None = None) -> int | None:
    cmd = [python or sys.executable, "-m", "pytest", "tests", "--collect-only",
           "-q", "-p", "no:cacheprovider"]
    r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=600)
    count = parse_collected(r.stdout + "\n" + r.stderr)
    if r.returncode != 0 and count is None:
        sys.stderr.write((r.stdout or "")[-400:] + (r.stderr or "")[-400:])
    return count


def read_minimum() -> int | None:
    try:
        return int(MIN_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sammelminimum der Testsuite pruefen")
    ap.add_argument("--check", action="store_true", help="gegen .collect_minimum pruefen")
    ap.add_argument("--update", action="store_true", help=".collect_minimum neu schreiben")
    ap.add_argument("--show", action="store_true", help="nur messen")
    ap.add_argument("--python", default=None, help="Interpreter fuer pytest")
    args = ap.parse_args(argv)

    count = collect(args.python)
    if count is None:
        print("Sammelminimum: Anzahl nicht lesbar (pytest --collect-only fehlgeschlagen)")
        return 2

    if args.update:
        MIN_FILE.write_text(f"{count}\n", encoding="utf-8")
        print(f"Sammelminimum auf {count} gesetzt ({MIN_FILE.name})")
        return 0

    minimum = read_minimum()
    if minimum is None:
        print(f"Sammelminimum: {count} gesammelt, keine {MIN_FILE.name} — --update ausfuehren")
        return 0 if not args.check else 2

    if args.check and count < minimum:
        print(
            f"Sammelminimum: {count} gesammelt, Minimum {minimum} — "
            f"{minimum - count} Tests fehlen (fehlendes Paket oder importorskip?)"
        )
        return 1

    print(f"Sammelminimum: {count} gesammelt (Minimum {minimum})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
