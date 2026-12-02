"""R11-01: ``comment_ratio`` ist ein Anteil, kein Vielfaches.

Vorher rechnete ``_format_metrics_result`` mit ``comment_lines / code_lines``.
Auf einem stark dokumentierten Repo (61743 Kommentarzeilen, 5166 Codezeilen)
ergab das 11.9518 — wer den Wert als Prozent anzeigt, zeigt 1195 %. Der Anteil
an allen Zeilen ist 0.7576. Die Antwort widersprach sich ausserdem selbst, weil
comment+code+blank exakt ``total_lines`` ergibt, der Anteil aber auf
``code_lines`` bezog.
"""

from __future__ import annotations

from pathlib import Path

from code_intel.tools.metrics import _format_metrics_result


def _ratio(**kwargs):
    base = dict(
        total_files=1,
        files_by_language={"python": 1},
        total_lines=0,
        code_lines=0,
        blank_lines=0,
        comment_lines=0,
        all_complexities=[],
    )
    base.update(kwargs)
    return _format_metrics_result(Path("/x"), **base)["comment_ratio"]


def test_anteil_an_allen_zeilen_nicht_an_codezeilen():
    """Ohne Fix: 10/70 = 0.1429 statt 10/100 = 0.1."""
    assert _ratio(total_lines=100, code_lines=70, blank_lines=20, comment_lines=10) == 0.1


def test_ueberwiegend_kommentare_bleibt_unter_eins():
    """Der Fehlerfall: mehr Kommentar- als Codezeilen darf keinen Wert > 1 liefern."""
    ratio = _ratio(total_lines=1000, code_lines=100, blank_lines=100, comment_lines=800)
    assert 0.0 <= ratio <= 1.0
    assert ratio == 0.8


def test_leere_datei_ist_null():
    assert _ratio(total_lines=0, code_lines=0, blank_lines=0, comment_lines=0) == 0.0
