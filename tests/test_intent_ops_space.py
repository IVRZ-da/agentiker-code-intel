"""0.6.153 (Adoption): Intent-Trigger fuer die Ops mit 0 Calls in 30 Tagen.

30-Tage-Matrix (Adoption-Diagnose): 28 von 72 Ops ohne einen Aufruf. Jeder hier
verdrahtete Op wurde vorher live geprobt und antwortet mit den genannten
Pflicht-Argumenten mit ``ok`` (z. B. ``search_by_error`` mit ``error``,
``type_definition`` mit ``path`` + ``line``).
"""

from __future__ import annotations

import pytest

from code_intel.hooks import _intent_ops_hinweis


@pytest.mark.parametrize(
    ("msg", "expected"),
    [
        ("warum wirft die Funktion ValueError? zeig mir den stacktrace", "code_search op=search_by_error"),
        ("welche stellen fangen diese exception ab", "code_search op=search_by_error"),
        ("wer implementiert das Interface Repo", "code_lsp op=implementations"),
        ("welcher typ von Config ist das, type_definition", "code_lsp op=type_definition"),
        ("zeig mir die Signatur und welche Parameter die Funktion hat", "code_lsp op=signatures"),
        ("was hat sich in der Datei geaendert, git diff", "code_git op=git_diff_file"),
        ("uncommittete aenderungen an hooks.py", "code_git op=git_diff_file"),
        ("entwicklung der funktion ueber den verlauf anzeigen", "code_git op=timeline"),
        ("wann wurde diese zeile eingefuehrt, seit wann gibt es das", "code_git op=timeline"),
        ("gibt es einen merge-konflikt mit den konfliktmarkern", "code_git op=merge_conflict_finder"),
        ("wie hoch ist das abhaengigkeitsrisiko (dependency_risk)", "code_meta op=dependency_risk"),
        ("schreib den docstring fuer diese funktion", "code_meta op=docstring_generate"),
        ("bitte ein testgeruest fuer die funktion", "code_meta op=generate_tests"),
        ("gibt es import zyklen, cycle im modul", "code_graph op=cycle_detector"),
        ("zeig die abhaengigkeitsgraph als diagramm", "dependency_graph"),
        ("graph_query auf dem wissensgraph, callers von foo", "code_graph op=graph_query"),
        ("review fuer den pull request gegen main", "review_assistant | diff_analysis | pr_impact"),
    ],
)
def test_neue_trigger_nennen_die_passende_op(msg, expected):
    hint = _intent_ops_hinweis(msg)
    assert expected in hint, (msg, hint)


def test_negative_faelle_bleiben_stumm():
    # Kein Signal -> kein Hint (der Hint kostet Tokens in jedem Turn).
    for msg in ("lies die Datei", "danke, passt", "wie ist das Wetter"):
        assert _intent_ops_hinweis(msg) == "", msg


def test_max_vier_eintraege_bleibt_unveraendert():
    """Die Obergrenze von vier Eintraegen gilt weiterhin (Prompt-Budget)."""
    hint = _intent_ops_hinweis(
        "umbenennen referenzen impact review security blame stacktrace"
    )
    eintraege = hint.split(":", 1)[1].count(";") + 1
    assert eintraege <= 4, hint
