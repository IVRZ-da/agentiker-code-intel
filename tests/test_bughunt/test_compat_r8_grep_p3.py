"""R8 Gruppe C (P3): vier Befunde in ``grep_batch`` / ``regex_scan``.

* C-03 — ``\\x``/``\\u``-Escapes: grep liest sie literal, Python-``re`` als
  Zeichen. Das Muster lief im gemeinsamen Chunk, grep lieferte die Zeile, der
  ``re``-Nachfilter verwarf sie → 0 Treffer ohne Status, obwohl grep traf.
* C-04 — PCRE-Konstrukte (``(?i)secret``, ``secret(?= )``): Python-``re``
  kompiliert sie, ``grep -E`` sucht sie literal → 0 Treffer ohne Status. Der
  BugHunt-Runner filtert sie vorher weg (``bughunt_scanrunner``), ``grep_batch``
  selbst und damit ``analysis`` nicht.
* C-05 — Dateiname mit Doppelpunkt: ``a:1:b.txt:1:TOKEN`` wurde als
  ``file="a"``, ``line=1`` geparst; unter einem Glob fiel der Treffer ganz weg.
  Fix: ``grep -Z`` (NUL nach dem Dateinamen).
* C-06 — ``regex_scan`` kappt bei ``MAX_MATCHES_PER_PATTERN`` (200) ohne
  Status; der Aufrufer haelt die Liste fuer vollstaendig.

Die Tests fahren echten ``grep`` — die Divergenz ist genau die zwischen
grep und ``re``, ein Mock wuerde sie nicht zeigen.
"""
from __future__ import annotations

import os

from code_intel.bughunt._compat.grep_batch import grep_batch
from code_intel.bughunt._compat.regex_scan import regex_batch


def _grep_lines(pattern: str, path: str) -> list[str]:
    """Zeilen, die ``grep -E`` fuer ``pattern`` liefert — die Referenz."""
    import subprocess

    proc = subprocess.run(["grep", "-En", "-e", pattern, "--", path],
                          capture_output=True, text=True)
    assert proc.returncode in (0, 1), proc.stderr
    return proc.stdout.splitlines()


# ---------------------------------------------------------------------------
# C-03: \x-Escape
# ---------------------------------------------------------------------------

def test_hex_escape_returns_what_grep_finds(tmp_path):
    """``\\x41``: grep liest literal ``x41``, ``re`` die Zeichenklasse ``A``.

    Der Nachfilter darf den grep-Treffer nicht wegwerfen — grep ist die
    Referenz, die Engine-Zuordnung muss derselben Antwort folgen.
    """
    corpus = tmp_path / "corpus.txt"
    corpus.write_text("A hex lit\nx41 hexlit\n", encoding="utf-8")

    reference = _grep_lines(r"\x41", str(corpus))
    assert reference == ["2:x41 hexlit"], reference

    status: dict[str, str] = {}
    result = grep_batch([{"pattern_id": "X", "scan_query": r"\x41"}],
                        str(tmp_path), status=status)

    assert [hit["line"] for hit in result["X"]] == [2], result["X"]
    assert status == {}, status


def test_unicode_escape_returns_what_grep_finds(tmp_path):
    """``\\u0041`` ist dieselbe Klasse: grep literal, ``re`` = ``A``."""
    corpus = tmp_path / "corpus.txt"
    corpus.write_text("A hex lit\nu0041 hexlit\n", encoding="utf-8")

    reference = _grep_lines(r"\u0041", str(corpus))
    assert reference == ["2:u0041 hexlit"], reference

    status: dict[str, str] = {}
    result = grep_batch([{"pattern_id": "U", "scan_query": r"\u0041"}],
                        str(tmp_path), status=status)

    assert [hit["line"] for hit in result["U"]] == [2], result["U"]
    assert status == {}, status


# ---------------------------------------------------------------------------
# C-04: PCRE-Konstrukte
# ---------------------------------------------------------------------------

def test_pcre_patterns_are_evaluated_not_silently_empty(tmp_path):
    """``(?i)`` und Lookahead: grep kann sie nicht, ``re`` schon.

    Erwartet wird dasselbe Ergebnis wie ``regex_batch`` (2 bzw. 1 Treffer),
    nicht die stille 0 aus dem literalen grep-Lauf.
    """
    (tmp_path / "a.py").write_text(
        "secret = 1\nMySecret = 2\npublic = 3\n", encoding="utf-8")

    status: dict[str, str] = {}
    result = grep_batch([
        {"pattern_id": "I", "scan_query": "(?i)secret"},
        {"pattern_id": "L", "scan_query": "secret(?= )"},
    ], str(tmp_path), status=status)

    assert len(result["I"]) == 2, result["I"]
    assert len(result["L"]) == 1, result["L"]
    assert status == {}, status


def test_pcre_pattern_that_python_cannot_translate_is_reported(tmp_path):
    """``(?<name>…)`` (PCRE) ist kein Python-Regex — das ist ein Status,
    kein stiller Nullbefund."""
    (tmp_path / "a.py").write_text("secret = 1\n", encoding="utf-8")

    status: dict[str, str] = {}
    result = grep_batch([{"pattern_id": "P", "scan_query": "(?<name>secret)"}],
                        str(tmp_path), status=status)

    assert result["P"] == [], result["P"]
    assert status.get("P") == "invalid_pattern", status


# ---------------------------------------------------------------------------
# C-05: Doppelpunkt im Dateinamen
# ---------------------------------------------------------------------------

def test_colon_filename_keeps_its_path(tmp_path):
    """Ohne Glob war der Pfad ``…/a`` (existiert nicht), mit Glob fiel der
    Treffer komplett weg."""
    sub = tmp_path / "colon"
    sub.mkdir()
    (sub / "a:1:b.txt").write_text("TOKEN colonpath\n", encoding="utf-8")
    (sub / "plain.txt").write_text("TOKEN other\n", encoding="utf-8")

    status: dict[str, str] = {}
    result = grep_batch([{"pattern_id": "T", "scan_query": "TOKEN"}],
                        str(tmp_path), status=status)

    by_name = {os.path.basename(hit["file"]): hit for hit in result["T"]}
    assert set(by_name) == {"a:1:b.txt", "plain.txt"}, result["T"]
    assert by_name["a:1:b.txt"]["line"] == 1
    # Der ausgelieferte Pfad muss existieren — kein Phantompfad "…/a".
    assert os.path.exists(by_name["a:1:b.txt"]["file"])
    assert status == {}, status


def test_colon_filename_survives_the_glob_filter(tmp_path):
    sub = tmp_path / "colon"
    sub.mkdir()
    (sub / "a:1:b.txt").write_text("TOKEN colonpath\n", encoding="utf-8")

    status: dict[str, str] = {}
    result = grep_batch([{"pattern_id": "T", "scan_query": "TOKEN",
                          "scan_file_glob": "colon/*.txt"}],
                        str(tmp_path), status=status)

    assert len(result["T"]) == 1, (result["T"], status)
    assert result["T"][0]["file"].endswith("a:1:b.txt"), result["T"][0]
    assert status == {}, status


# ---------------------------------------------------------------------------
# C-06: Kappung bei max_matches
# ---------------------------------------------------------------------------

def test_cap_sets_a_status_instead_of_silence(tmp_path):
    """grep liefert alle Treffer, ``regex_batch`` hoert bei max_matches auf.

    Ohne Status liest der Aufrufer die gekappte Liste als vollstaendig —
    "≥5 Treffer" und "genau 5" sind verschiedene Aussagen.
    """
    for index in range(8):
        (tmp_path / f"f{index}.py").write_text("CAPTOKEN\n", encoding="utf-8")

    status: dict[str, str] = {}
    result = regex_batch([{"pattern_id": "CAP", "scan_query": "CAPTOKEN"}],
                         str(tmp_path), max_matches=5, status=status)

    assert len(result["CAP"]) == 5, result["CAP"]
    assert status.get("CAP") == "max_matches", status


def test_no_cap_status_below_the_limit(tmp_path):
    (tmp_path / "a.py").write_text("CAPTOKEN\n", encoding="utf-8")

    status: dict[str, str] = {}
    result = regex_batch([{"pattern_id": "CAP", "scan_query": "CAPTOKEN"}],
                         str(tmp_path), max_matches=5, status=status)

    assert len(result["CAP"]) == 1
    assert "CAP" not in status, status
