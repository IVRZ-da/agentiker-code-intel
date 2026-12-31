"""t1 — Katalog-Recall-Eval (Query -> Hermes tool_search, Recall@5).

Vertrag des Eval-Scripts ``scripts/tool_catalog_recall.py``:
- Katalog = Legacy-Einzelkatalog des Plugins (90 Tools) — was im Deferred-Modus
  als tool_search-Katalog sichtbar waere.
- Jedes Katalog-Tool ist durch mindestens eine Query abgedeckt.
- Erwartete Namen existieren (Ausnahme: ``CANDIDATE_REMOVALS``, die t2 streichen darf).
- Recall@5 haelt den gemessenen Baseline-Floor (EN) bzw. Gesamt-Floor; ein
  Rueckschritt der Beschreibungen faellt hier auf.
- ``--min-recall`` steuert den Exit-Code (0/1) und ist damit in Gates nutzbar.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "tool_catalog_recall", ROOT / "scripts" / "tool_catalog_recall.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RECALL = _load_script()

# Baseline 2026-12-31 (90 Tools, Hermes search_catalog BM25):
# overall 77.6 % (83/107), EN 88.3 % (83/94), DE 0.0 % (0/13).
# Nach t2 (79 Tools): overall 77.1 %, EN 89.2 %, DE 0.0 %.
# Nach t3 (Katalogtexte, tools/catalog_texts.py): overall 100 %, EN 100 %, DE 100 %.
# Floors knapp unter der Messung, nie senken.
FLOOR_OVERALL = 0.98
FLOOR_EN = 0.95
FLOOR_DE = 0.90


@pytest.fixture(scope="module")
def result():
    return RECALL.evaluate()


def test_queries_are_wellformed():
    qs = RECALL.QUERIES
    assert len(qs) >= 60, f"zu wenige Queries: {len(qs)}"
    texts = [q for q, _, _ in qs]
    assert len(texts) == len(set(texts)), "Query-Texte muessen eindeutig sein"
    for q, expect, lang in qs:
        assert isinstance(q, str) and q.strip(), q
        assert expect and all(isinstance(e, str) and e for e in expect), (q, expect)
        assert lang in {"en", "de"}, (q, lang)
    assert sum(1 for _, _, lang in qs if lang == "de") >= 10, "DE-Queries fehlen"


def test_catalog_has_enough_tools():
    cat = RECALL.legacy_catalog()
    assert len(cat) >= 75, f"Katalog zu klein: {len(cat)}"


def test_every_catalog_tool_is_covered_by_a_query():
    cat = RECALL.legacy_catalog()
    covered = {name for _, expect, _ in RECALL.QUERIES for name in expect}
    missing = sorted(set(cat) - covered)
    assert not missing, f"Tools ohne Eval-Query: {missing}"


def test_expected_names_are_known_or_removal_candidates():
    cat = RECALL.legacy_catalog()
    unknown = []
    for query, expect, _ in RECALL.QUERIES:
        for name in expect:
            if name not in cat and name not in RECALL.CANDIDATE_REMOVALS:
                unknown.append((query, name))
    assert not unknown, f"unbekannte Erwartungen (Tippfehler?): {unknown}"


def test_recall_floor(result):
    overall = result["overall"]["recall5"] / 100.0
    en = result["en"]["recall5"] / 100.0
    de = result["de"]["recall5"] / 100.0
    assert result["overall"]["n"] >= 60, result["overall"]
    assert overall >= FLOOR_OVERALL, (
        f"Recall@5 overall {overall:.3f} < Floor {FLOOR_OVERALL} — "
        f"Fehltreffer: {[(m['query'], m['expect'], m['got']) for m in result['misses']][:8]}"
    )
    assert en >= FLOOR_EN, f"Recall@5 EN {en:.3f} < Floor {FLOOR_EN}"
    assert de >= FLOOR_DE, f"Recall@5 DE {de:.3f} < Floor {FLOOR_DE}"
    assert result["de"]["n"] >= 10, result["de"]


def test_deterministic(result):
    again = RECALL.evaluate()
    assert again["overall"] == result["overall"]
    assert again["en"] == result["en"]
    assert again["de"] == result["de"]
    assert len(again["misses"]) == len(result["misses"])


def test_min_recall_controls_exit_code(capsys):
    assert RECALL.main(["--json", "--min-recall", "0.0"]) == 0
    capsys.readouterr()
    assert RECALL.main(["--json", "--min-recall", "1.01"]) == 1
    capsys.readouterr()
