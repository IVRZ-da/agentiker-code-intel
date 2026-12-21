"""R8 C-01/C-02: ``grep`` mit rc=2 und unlesbaren Pfaden ist ein *Teilergebnis*.

Befund (R8, Fixgruppe C):

* C-01 — grep liefert Treffer **und** rc=2 (z.B. ein unlesbares
  Unterverzeichnis neben lesbaren Dateien). Die Treffer wurden uebernommen,
  stderr verworfen: der Aufrufer las "vollstaendig" und uebersah die Luecke.
* C-02 — grep liefert *keine* Treffer und rc=2. Die Aufloesung prueft nur die
  Muster-Gueltigkeit, alle Muster sind gueltig → "keine Treffer". Bei einem
  Berechtigungsfehler ist der Lauf aber unvollstaendig, nicht sauber.

Vertrag seit 0.6.30 — ein gemeinsamer Mechanismus fuer beide Faelle:

``status[pid] = "partial"`` genau dann, wenn stderr einen Pfad nennt, der
**existiert** (Rechte-/E-A-Fehler). Die Meldung selbst wird nie ausgewertet
(sie ist lokalisiert: "Keine Berechtigung" vs. "Permission denied"), nur das
stabile Format ``grep: <pfad>: <text>`` und ``os.path.exists``.

Damit bleibt R7-07 erhalten: ein haengender Symlink nennt einen Pfad, der
*nicht* existiert — das ist kein Fehler und setzt keinen Status (siehe
``tests/test_shared/test_r7_grep_hardening.py::TestDanglingSymlink``, das
unveraendert gruen bleiben muss).

``status="partial"`` heisst **nicht** "keine Treffer": die Treffer in
``result[pid]`` sind gueltig und bleiben. Der Aufrufer
(``bughunt/bughunt_scanrunner.py``) schreibt bei Treffern
"— UNVOLLSTAENDIG (partial), Teiltreffer" und bei 0 Treffern
"KEINE Aussage moeglich".
"""
from __future__ import annotations

import os

import pytest
from code_intel.bughunt._compat.grep_batch import grep_batch


def _require_nonroot() -> None:
    """chmod 000 wirkt nur ohne root — root ignoriert Dateirechte."""
    if os.geteuid() == 0:  # pragma: no cover - CI laeuft als normaler User
        pytest.skip("root ignoriert Dateirechte — Fall nicht reproduzierbar")


# ---------------------------------------------------------------------------
# C-01: Treffer vorhanden, trotzdem rc=2 (unlesbares Verzeichnis)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "query",
    [
        # Batch-Pfad: _ere_only() ist False -> ein gemeinsamer Chunk-Lauf.
        "NEEDLE_ALPHA",
        # Einzellauf-Pfad: ERE-Konstrukt, das Python-`re` anders liest.
        "NEEDLE_ALPHA[[:space:]]",
    ],
    ids=["chunk", "single"],
)
def test_unreadable_subdir_keeps_hits_and_marks_partial(tmp_path, query):
    """Treffer neben einem unlesbaren Unterverzeichnis bleiben, Status partial.

    Beide Codepfade (Chunk-Lauf und Einzellauf) muessen den Status setzen —
    sonst haengt die Ehrlichkeit davon ab, wie das Muster geschrieben ist.
    """
    _require_nonroot()

    (tmp_path / "good.py").write_text("NEEDLE_ALPHA = 1\n", encoding="utf-8")
    locked = tmp_path / "locked"
    locked.mkdir()
    (locked / "hidden.py").write_text("NEEDLE_ALPHA = 1\n", encoding="utf-8")
    locked.chmod(0o000)

    status: dict[str, str] = {}
    try:
        result = grep_batch(
            [{"pattern_id": "P", "scan_query": query, "scan_file_glob": "*.py"}],
            str(tmp_path), status=status)
    finally:
        locked.chmod(0o755)

    # Die lesbaren Treffer sind gueltig und duerfen nicht verschwinden ...
    assert len(result["P"]) == 1, result["P"]
    assert result["P"][0]["file"].endswith("good.py")
    # ... aber der Lauf ist nicht vollstaendig, und das muss ankommen.
    assert status.get("P") == "partial", status


def test_partial_marks_every_pattern_of_the_chunk(tmp_path):
    """Der Status haengt am Lauf, nicht am einzelnen Pattern.

    Zwei Patterns teilen sich einen Chunk; der Lesefehler betrifft beide.
    Ein Muster ohne eigenen Treffer darf nicht als "sauber" durchrutschen
    (das war C-02 im Chunk-Kontext).
    """
    _require_nonroot()

    (tmp_path / "good.py").write_text("alpha = 1\nbeta = 2\n", encoding="utf-8")
    locked = tmp_path / "locked"
    locked.mkdir()
    (locked / "hidden.py").write_text("alpha = 1\n", encoding="utf-8")
    locked.chmod(0o000)

    status: dict[str, str] = {}
    try:
        result = grep_batch([
            {"pattern_id": "A", "scan_query": "alpha", "scan_file_glob": "*.py"},
            {"pattern_id": "B", "scan_query": "beta", "scan_file_glob": "*.py"},
        ], str(tmp_path), status=status)
    finally:
        locked.chmod(0o755)

    assert len(result["A"]) == 1
    assert len(result["B"]) == 1
    assert status.get("A") == "partial", status
    assert status.get("B") == "partial", status


# ---------------------------------------------------------------------------
# C-02: keine Treffer, rc=2 durch einen Lesefehler -> keine Aussage
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "query",
    ["NEEDLE_ALPHA", "NEEDLE_ALPHA[[:space:]]"],
    ids=["chunk", "single"],
)
def test_unreadable_file_without_hits_is_partial(tmp_path, query):
    """Nur eine unlesbare Datei: hits leer, aber eben nicht "nichts gefunden"."""
    _require_nonroot()

    locked = tmp_path / "locked.py"
    locked.write_text("NEEDLE_ALPHA\n", encoding="utf-8")
    locked.chmod(0o000)

    status: dict[str, str] = {}
    try:
        result = grep_batch(
            [{"pattern_id": "P", "scan_query": query, "scan_file_glob": "*.py"}],
            str(tmp_path), status=status)
    finally:
        locked.chmod(0o644)

    assert result["P"] == []
    assert status.get("P") == "partial", status


# ---------------------------------------------------------------------------
# R7-07 bleibt: haengender Symlink ist kein Lesefehler
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("with_hits", [False, True], ids=["no-hit", "with-hit"])
def test_dangling_symlink_does_not_set_status(tmp_path, with_hits):
    """Der Link nennt einen Pfad, der nicht existiert — RC=2 ohne Luecke.

    Auch *mit* Treffern im Baum darf kein "partial" entstehen: sonst waere
    jedes Projekt mit einem toten Link dauerhaft "unvollstaendig" (genau die
    Regression, die R7-07 verhindert).
    """
    if with_hits:
        (tmp_path / "good.py").write_text("NEEDLE_ALPHA\n", encoding="utf-8")
    else:
        (tmp_path / "good.py").write_text("etwas anderes\n", encoding="utf-8")
    (tmp_path / "dangling.py").symlink_to(tmp_path / "gibt-es-nicht.py")

    status: dict[str, str] = {}
    result = grep_batch(
        [{"pattern_id": "P", "scan_query": "NEEDLE_ALPHA", "scan_file_glob": "*.py"}],
        str(tmp_path), status=status)

    assert len(result["P"]) == (1 if with_hits else 0), result["P"]
    assert status == {}, status


# ---------------------------------------------------------------------------
# Normalfall: der Statuskanal bleibt leer
# ---------------------------------------------------------------------------

def test_normal_run_keeps_status_empty(tmp_path):
    (tmp_path / "a.py").write_text("import os\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "b.py").write_text("import sys\n", encoding="utf-8")

    status: dict[str, str] = {}
    result = grep_batch(
        [{"pattern_id": "P", "scan_query": "import", "scan_file_glob": "*.py"}],
        str(tmp_path), status=status)

    assert len(result["P"]) == 2
    assert status == {}, status


# ---------------------------------------------------------------------------
# Parser: sprachneutral, nur existierende Pfade zaehlen
# ---------------------------------------------------------------------------

def test_unreadable_paths_parses_paths_not_messages(tmp_path):
    """Die Meldung ist lokalisiert, der Pfad nicht — nur er wird bewertet."""
    # Lokal importiert: vor 0.6.30 gibt es den Helfer nicht, und der Fehlschlag
    # soll diesen Test treffen, nicht die ganze Sammlung (Red-Beleg).
    from code_intel.bughunt._compat.grep_batch import _unreadable_paths

    real = tmp_path / "mit: doppelpunkt.py"
    real.write_text("x\n", encoding="utf-8")
    missing = tmp_path / "weg.py"
    (tmp_path / "dangling.py").symlink_to(missing)

    stderr = "\n".join([
        f"grep: {real}: Keine Berechtigung",              # deutsch
        f"grep: {real}: Permission denied",               # englisch
        f"grep: {missing}: Datei oder Verzeichnis nicht gefunden",
        f"grep: {tmp_path / 'dangling.py'}: Keine Berechtigung",
        "grep: warning: stray \\ before +",
        "grep: zeile ohne trenner",
    ])

    # Reihenfolge und Duplikate sind egal — es geht um die Menge.
    assert set(_unreadable_paths(stderr)) == {str(real)}


def test_unreadable_paths_empty_stderr():
    from code_intel.bughunt._compat.grep_batch import _unreadable_paths

    assert _unreadable_paths("") == []
