#!/usr/bin/env bash
# Volle Suite in der Env, in der Hermes tatsaechlich laeuft (R12-13).
#
# Nicht im Commit-Pfad: 2-3 Minuten und abhaengig von einer lease-verwalteten
# Env. Der Pre-Commit-Hook ruft das Skript nur, wenn VERSION gestaged ist
# (Release) — dort ist die Aussage genau das, was R12-10 gefehlt hat.
#
# Manuell:  scripts/run_runtime_suite.sh
# Exit:     0 gruen | 2 Interpreter nicht ermittelbar | 3 pytest fehlt | sonst pytest
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO" || exit 2

# R17-03: Der Hook uebergibt Interpreter und site-packages der Env direkt.
# Fehlt beides, wird die Env aus PYTHONPATH abgeleitet — und wenn auch das
# fehlt, NICHT auf den Bootstrap-Python ausgewichen: der kennt die Pakete nur
# ueber PYTHONPATH, meldete "pytest fehlt" fuer den falschen Interpreter und
# schickte den Leser in eine Reparatur, die die Laufzeit nicht erreicht (R17-02).
RUNTIME_JSON=""
PY="${HERMES_RUNTIME_PY:-}"
SITE="${HERMES_RUNTIME_SITE:-}"
# Nur fragen, wenn der Hook nichts uebergibt: hermes --print-runtime-command
# kann selbst einen pm-Sync anstossen (Env-Rotation), und die uebergebenen
# Werte sind die Laufzeit, die der Hook gerade geprueft hat.
if [ -z "$PY" ] || [ -z "$SITE" ]; then
    RUNTIME_JSON="$(hermes --print-runtime-command 2>/dev/null | tail -1)"
fi
if [ -z "$SITE" ]; then
    SITE="$(printf '%s' "${PYTHONPATH:-}" | tr ':' '\n' \
            | sed 's:/*$::' \
            | grep -m1 -E '/venv/lib/python3\.[0-9]+/site-packages$' || true)"
fi
if [ -z "${SITE:-}" ]; then
    echo "Laufzeit-Env nicht ermittelbar: kein HERMES_RUNTIME_SITE, kein PYTHONPATH mit env/site-packages." >&2
    echo "Von einer Hermes-Shell starten (setzt PYTHONPATH) oder 'hermes pm doctor' pruefen." >&2
    exit 2
fi
# Der Bootstrap-Python kennt die Env-Pakete nur ueber PYTHONPATH; das fuehrt zu
# doppelt aufgeloesten Modulen und 30 Testfehlern, die es mit der Env-Python nicht
# gibt. Bevorzugt wird deshalb der Interpreter DER ENV
# (<env>/venv/lib/python3.X/site-packages -> <env>/venv/bin/python3).
if [ -z "${PY:-}" ]; then
    cand="${SITE%/lib/python3.*/site-packages}/bin/python3"
    [ -x "$cand" ] && PY="$cand"
fi
if [ -z "${PY:-}" ]; then
    PY="$(printf '%s' "$RUNTIME_JSON" | /usr/bin/python3 -c 'import json,sys; print(json.load(sys.stdin)[0])' 2>/dev/null)"
fi
if [ -z "${PY:-}" ] || [ ! -x "$PY" ]; then
    echo "Runtime-Interpreter nicht ermittelbar (hermes --print-runtime-command)" >&2
    exit 2
fi
# PYTHONPATH MUSS die site-packages der Env enthalten: Die LSP-Tests starten
# ``~/.local/bin/pylsp``, und dieses User-Install (Python 3.14) ist unvollstaendig
# — ohne pluggy aus der Env bricht pylsp beim Start ab ("No module named 'pluggy'")
# und 28 LSP-Tests werden rot. ``~/.hermes/plugins`` gehoert NICHT hinein.
# HERMES_RUNTIME_OVERLAY (vom Pre-Commit) liefert pytest & Co. vor die Env-Site:
# die Laufzeit-Venv enthaelt keine Testwerkzeuge (dependency-groups dev) und wird
# bei jeder Member-Aenderung durch eine neue Generation ersetzt.
export PYTHONPATH="${HERMES_RUNTIME_OVERLAY:+$HERMES_RUNTIME_OVERLAY:}$SITE"

if ! "$PY" -m pytest --version >/dev/null 2>&1; then
    echo "pytest fehlt in der Laufzeit-Env: $PY" >&2
    echo "Pre-Commit-Lauf setzt HERMES_RUNTIME_OVERLAY (Testtools in ~/.cache/code_intel-runtime-testtools)." >&2
    echo "Manuell: HERMES_RUNTIME_OVERLAY=<overlay> setzen (Overlay: uv pip install --python $PY --target <overlay> pytest pytest-cov pytest-xdist hypothesis)" >&2
    exit 3
fi

echo "Laufzeit-Env: $PY"
# xdist wie im normalen Lauf (addopts: -n auto --dist loadfile). Seriell war eine
# Sackgasse: mit -n0 teilten alle Tests einen Prozess und 30 wurden rot, weil
# LSP-Bridges, Monkeypatches und Modul-Caches kollidieren.
exec "$PY" -m pytest tests -q --no-cov
