"""R10-D6/D7/A12: Test-Hygiene und Gate-Reserve.

D6: vier ``xfail``-Tests prueften Fehlerpfade, die es nicht gibt.
D7: der Concurrency-Test konnte nicht rot werden (Exceptions im Thread
    landeten nur im stderr von ``threading``).
A12: das Coverage-Gate hatte 50 s Luft bei 130 s Laufzeit.
"""

from __future__ import annotations

import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parent.parent


def test_type_hierarchy_has_no_xfail_zombies():
    src = (REPO / "tests" / "test_type_hierarchy.py").read_text()
    # nur echte Decoratoren zaehlen, nicht die Notiz im Dateikopf
    assert not re.search(r"^\s*@pytest\.mark\.xfail", src, re.M)
    assert "R10-D6" in src, "die Begruendung muss im Test bleiben"


def test_concurrency_test_collects_thread_exceptions():
    src = (REPO / "tests" / "test_bughunt_r7.py").read_text()
    start = src.find("def test_symbol_cache_survives_concurrent_clear_and_invalidate")
    assert start > 0
    body = src[start:start + 3000]

    # jede der drei Thread-Funktionen muss Exceptions einsammeln
    assert body.count("errors.append(exc)") >= 3, body.count("errors.append(exc)")
    assert "is_alive()" in body
    assert "assert not errors" in body


def test_coverage_gate_has_reserve():
    hook = (REPO / "scripts" / "pre-commit-hook").read_text()
    # R12-11: Der Coverage-Lauf MUSS env=cov_env mitgeben (ohne env erbt pytest
    # das PYTHONPATH der Shell — Python-3.14-venv, dessen Extensions unter 3.13
    # nicht ladbar sind; das Gate meldete dann 73 % statt 91 %). Das Praefix
    # ``env=cov_env`` macht den Treffer eindeutig: ``run_tests`` ruft dieselbe
    # Funktion mit ``timeout=120`` und ``env=env`` auf.
    m = re.search(r"r = run_cmd\(args, timeout=(\d+), env=cov_env\)", hook)
    assert m, "Coverage-Aufruf mit env=cov_env nicht gefunden (R12-11)"
    assert int(m.group(1)) >= 300, m.group(1)
