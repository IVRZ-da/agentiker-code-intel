"""R14-26: grep_batch hat ein Gesamtbudget statt 60 s pro Aufruf.

Der C8-Kommentar stand ohne Code da: jeder Chunk bekam erneut das volle
Timeout, die Laufzeit war n x 60 s ohne Obergrenze.
"""
from __future__ import annotations

from code_intel.bughunt._compat import grep_batch as gb


def test_budget_factor_exists():
    assert gb._TOTAL_BUDGET_FACTOR >= 2


def test_exhausted_budget_marks_timeout(monkeypatch, tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")

    # erster tick = Deadline-Berechnung, zweiter = Restzeit bereits vorbei
    ticks = iter([0.0, 10_000.0])
    monkeypatch.setattr(gb.time, "monotonic", lambda: next(ticks, 10_000.0))

    status: dict[str, str] = {}
    result = gb.grep_batch(
        [{"pattern_id": "T1", "scan_query": "x = 1", "scan_file_glob": "*.py"}],
        str(tmp_path), timeout=1, status=status,
    )

    assert status.get("T1") == "timeout"
    assert not (result or {}).get("T1")


def test_no_deadline_comment_without_code():
    from pathlib import Path

    source = Path(gb.__file__).read_text(encoding="utf-8")
    assert "C8: Deadline fuer den ganzen Lauf." not in source
    assert "_remaining_timeout()" in source


def test_normal_run_still_works(tmp_path):
    (tmp_path / "a.py").write_text("needle = 1\n", encoding="utf-8")
    status: dict[str, str] = {}
    result = gb.grep_batch(
        [{"pattern_id": "T1", "scan_query": "needle", "scan_file_glob": "*.py"}],
        str(tmp_path), timeout=10, status=status,
    )
    assert result["T1"], result
    assert status.get("T1") in (None, "")


def test_budget_exhausted_returns_dict_and_status_for_all(monkeypatch, tmp_path):
    """R15-01/R15-07: bei erschoepftem Budget kommt ein Dict zurueck.

    Vorher verliess der Chunk-Pfad die Funktion mit ``return`` — der Runner
    rief ``.get()`` auf None (AttributeError) und Patterns ohne Status wurden
    als "Keine Treffer" gemeldet.
    """
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.js").write_text("let y = 1;\n", encoding="utf-8")

    monkeypatch.setattr(gb, "_TOTAL_BUDGET_FACTOR", 0)
    status: dict[str, str] = {}
    result = gb.grep_batch(
        [{"pattern_id": "T1", "scan_query": "x", "scan_file_glob": "*.py"},
         {"pattern_id": "T2", "scan_query": "y", "scan_file_glob": "*.js"}],
        str(tmp_path), timeout=1, status=status,
    )

    assert isinstance(result, dict), "Rueckgabe muss ein dict sein, nicht None"
    assert set(status) == {"T1", "T2"}
    assert all(v == "timeout" for v in status.values())
