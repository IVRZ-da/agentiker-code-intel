"""Sammel-grep: viele Patterns, wenige Subprozesse.

Der Kern der Aenderung ist nicht nur Geschwindigkeit, sondern Korrektheit:
Patterns sind BRE, ein einziges ungueltiges ERE-Pattern darf den Batch nicht
kippen und kein Pattern darf stillschweigend verschwinden.
"""
from __future__ import annotations

import subprocess

import pytest
from code_intel.bughunt._compat.grep_batch import build_include_flags, grep_batch


def test_build_include_flags_single():
    assert build_include_flags("*.ts") == ("--include", "*.ts")


def test_build_include_flags_multiple():
    assert build_include_flags("**/*.{ts,tsx}") == (
        "--include", "*.ts", "--include", "*.tsx",
    )


def test_build_include_flags_empty():
    assert build_include_flags("") == ()


def test_grep_batch_finds_each_pattern(tmp_path):
    (tmp_path / "a.py").write_text("api_key = 'x'\neval('1')\npass\n")
    (tmp_path / "b.ts").write_text("const secret = 'y';\n")

    patterns = [
        {"pattern_id": "S1", "scan_query": "api_key", "scan_file_glob": "*.py"},
        {"pattern_id": "S2", "scan_query": "eval(", "scan_file_glob": "*.py"},
        {"pattern_id": "S3", "scan_query": "secret", "scan_file_glob": "*.ts"},
    ]
    result = grep_batch(patterns, str(tmp_path))

    assert result["S1"][0]["file"].endswith("a.py")
    assert result["S1"][0]["line"] == 1
    # "eval(" ist BRE-gueltig, aber kein Python-Regex -> Literal-Fallback
    assert result["S2"][0]["line"] == 2
    assert result["S3"][0]["file"].endswith("b.ts")


def test_grep_batch_groups_by_include(tmp_path, monkeypatch):
    """Gleiche Globs teilen sich einen Prozess, verschiedene bekommen eigene."""
    (tmp_path / "a.py").write_text("alpha\n")
    (tmp_path / "b.ts").write_text("beta\n")

    calls: list[list[str]] = []
    real_run = subprocess.run

    def counting_run(cmd, *args, **kwargs):
        calls.append(list(cmd))
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr("code_intel.bughunt._compat.grep_batch.subprocess.run", counting_run)

    patterns = [
        {"pattern_id": f"P{i}", "scan_query": "alpha", "scan_file_glob": "*.py"}
        for i in range(5)
    ] + [
        {"pattern_id": f"Q{i}", "scan_query": "beta", "scan_file_glob": "*.ts"}
        for i in range(5)
    ]
    grep_batch(patterns, str(tmp_path))

    # 10 Patterns, 2 Glob-Gruppen -> 2 Prozesse statt 10
    assert len(calls) == 2, calls


def test_grep_batch_empty_patterns_makes_no_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "code_intel.bughunt._compat.grep_batch.subprocess.run",
        lambda *a, **k: calls.append(a) or pytest.fail("kein Aufruf erwartet"),
    )
    assert grep_batch([], "/tmp") == {}
    assert calls == []


def test_grep_batch_skips_pattern_without_query(tmp_path):
    result = grep_batch([{"pattern_id": "X"}], str(tmp_path))
    assert "X" not in result


def test_grep_batch_survives_missing_binary(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise FileNotFoundError("grep weg")

    monkeypatch.setattr("code_intel.bughunt._compat.grep_batch.subprocess.run", boom)
    result = grep_batch([{"pattern_id": "S1", "scan_query": "x"}], str(tmp_path))
    assert result == {"S1": []}


def test_grep_batch_survives_timeout(tmp_path, monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="grep", timeout=1)

    monkeypatch.setattr("code_intel.bughunt._compat.grep_batch.subprocess.run", timeout)
    result = grep_batch([{"pattern_id": "S1", "scan_query": "x"}], str(tmp_path))
    assert result == {"S1": []}


def test_grep_batch_handles_colons_in_path(tmp_path):
    sub = tmp_path / "weird:name"
    sub.mkdir()
    (sub / "f.py").write_text("needle\n")

    result = grep_batch([{"pattern_id": "S1", "scan_query": "needle"}], str(tmp_path))
    assert result["S1"], "Treffer mit Doppelpunkt im Pfad ging verloren"
    assert result["S1"][0]["line"] == 1


def test_grep_batch_returns_empty_list_for_no_match(tmp_path):
    (tmp_path / "a.py").write_text("nichts\n")
    result = grep_batch([{"pattern_id": "S1", "scan_query": "zzz"}], str(tmp_path))
    assert result["S1"] == []


def test_invalid_ere_pattern_does_not_kill_the_chunk(tmp_path, monkeypatch):
    """Ein kaputtes ERE-Pattern (unbalancierte Klammer) darf die Nachbarn nicht verschlucken."""
    (tmp_path / "a.py").write_text("needle_one\nneedle_two\n")

    patterns = [
        {"pattern_id": "GUT1", "scan_query": "needle_one"},
        {"pattern_id": "KAPUTT", "scan_query": "a(b"},   # ungueltig fuer grep -E
        {"pattern_id": "GUT2", "scan_query": "needle_two"},
    ]
    result = grep_batch(patterns, str(tmp_path))

    assert result["GUT1"], "guter Nachbar verlor seine Treffer"
    assert result["GUT2"], "guter Nachbar verlor seine Treffer"
    assert result["KAPUTT"] == []


def test_hit_behind_column_300_is_found(tmp_path):
    """Gematcht wird gegen den vollen Zeileninhalt, nicht die 300-Zeichen-Kopie."""
    padding = "x" * 400
    (tmp_path / "long.py").write_text(
        f"{padding} api_key = 'abcdefghijklmnop1234'\n", encoding="utf-8")
    result = grep_batch([{"pattern_id": "S",
                          "scan_query": r"api_key\s*=\s*'[A-Za-z0-9_]{16,}'"}], str(tmp_path))
    assert result["S"], "Treffer hinter Spalte 300 ging verloren"


def test_leading_whitespace_anchor_is_found(tmp_path):
    """Ein Pattern mit fuehrendem Whitespace-Anker darf nicht am strip() scheitern."""
    (tmp_path / "anch.py").write_text("    assert x == 1\n", encoding="utf-8")
    result = grep_batch([{"pattern_id": "A", "scan_query": r"^    assert "}], str(tmp_path))
    assert result["A"], "Whitespace-Anker traf nicht"


def test_literal_paren_falls_back_to_fixed_string(tmp_path, monkeypatch):
    """ERE kennt "eval(" nicht (unbalancierte Klammer) — der Fixed-Fallback muss greifen."""
    calls: list[list[str]] = []
    real_run = subprocess.run

    def counting(cmd, *args, **kwargs):
        calls.append(list(cmd))
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr("code_intel.bughunt._compat.grep_batch.subprocess.run", counting)
    (tmp_path / "f.py").write_text("eval('1')\nneedle\n", encoding="utf-8")

    result = grep_batch([
        {"pattern_id": "A", "scan_query": "eval("},
        {"pattern_id": "B", "scan_query": "needle"},
    ], str(tmp_path))

    assert result["A"], "Literal-Fallback verlor den eval(-Treffer"
    assert result["B"], "guter Nachbar verlor seine Treffer"
    assert len(calls) > 1, f"keine Eskalation nach rc=2: {calls}"

def test_unreadable_file_does_not_drop_hits(tmp_path):
    """C1: grep rc=2 bei Datei-Fehlern darf die Treffer der anderen nicht wegwerfen.

    Vorher gab _run_grep None zurueck, der -F-Fallback fand das Regex-Literal
    nie — ein unlesbares File loeschte den ganzen Lauf.
    """
    import os

    if os.geteuid() == 0:
        pytest.skip("root ignoriert Dateirechte — Fall nicht reproduzierbar")

    (tmp_path / "good.py").write_text("eval(user_input)\n", encoding="utf-8")
    locked = tmp_path / "locked.py"
    locked.write_text("x = 1\n", encoding="utf-8")
    locked.chmod(0o000)
    try:
        result = grep_batch(
            [{"pattern_id": "X1", "scan_query": "eval\\("}], str(tmp_path))
    finally:
        locked.chmod(0o644)

    assert len(result["X1"]) == 1, result
    assert result["X1"][0]["file"].endswith("good.py")


def test_invalid_pattern_still_falls_back(tmp_path):
    """C1: ein echter Pattern-Fehler bleibt ein Fallback-Fall (rc=2, kein Treffer)."""
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    result = grep_batch(
        [{"pattern_id": "X2", "scan_query": "eval("}], str(tmp_path))
    # Kein Absturz; das Pattern wird als Fixed-String nachgefasst.
    assert "X2" in result

def test_unreadable_file_named_invalid_keeps_hits(tmp_path):
    """Ein Dateiname mit 'invalid' darf die Treffer nicht wegwerfen.

    Die erste C1-Fassung pruefte stderr auf Schluesselwoerter — hiess die
    unlesbare Datei 'invalid_creds.py', wurde stdout verworfen und der Effekt
    kehrte zurueck. Jetzt entscheidet allein: nicht-leeres stdout = Datei-Fehler.
    """
    import os

    if os.geteuid() == 0:
        pytest.skip("root ignoriert Dateirechte — Fall nicht reproduzierbar")

    (tmp_path / "good.py").write_text("eval(user_input)\n", encoding="utf-8")
    locked = tmp_path / "invalid_creds.py"
    locked.write_text("x = 1\n", encoding="utf-8")
    locked.chmod(0o000)
    try:
        result = grep_batch(
            [{"pattern_id": "X3", "scan_query": "eval\\("}], str(tmp_path))
    finally:
        locked.chmod(0o644)

    assert len(result["X3"]) == 1, result

def test_timeout_is_reported_not_swallowed(tmp_path, monkeypatch):
    """C4: ein Timeout darf nicht als 'keine Treffer' zurueckkommen.

    R13/t7: deterministisch ueber einen erzwungenen TimeoutExpired. Der alte
    Lauf mit ``timeout=0.0001`` hing an der Systemlast — unter Coverage-Last
    konnte schon der Spawn scheitern (OSError -> "error"), dann war der Test
    flaky, ohne dass der Timeout-Pfad sich anders verhielt.
    """
    import subprocess

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")

    def always_timeout(*_a, **_kw):
        raise subprocess.TimeoutExpired(cmd="grep", timeout=1)

    monkeypatch.setattr("code_intel.bughunt._compat.grep_batch.subprocess.run", always_timeout)
    status: dict[str, str] = {}
    result = grep_batch(
        [{"pattern_id": "T1", "scan_query": "x = 1"}], str(tmp_path),
        timeout=1, status=status)
    assert result["T1"] == []
    assert status.get("T1") == "timeout"


def test_missing_project_path_is_reported(tmp_path):
    """C5: ein nicht existierender Pfad ist ein Fehler, nicht 'sauber'."""
    status: dict[str, str] = {}
    result = grep_batch(
        [{"pattern_id": "M1", "scan_query": "import"}],
        str(tmp_path / "gibt-es-nicht"), status=status)
    assert result["M1"] == []
    assert status.get("M1") == "missing_path"


def test_status_stays_empty_on_a_normal_run(tmp_path):
    (tmp_path / "a.py").write_text("import os\n", encoding="utf-8")
    status: dict[str, str] = {}
    result = grep_batch(
        [{"pattern_id": "N1", "scan_query": "import"}], str(tmp_path), status=status)
    assert len(result["N1"]) == 1
    assert status == {}

def test_unreadable_directory_is_reported(tmp_path):
    """C5: chmod 000 auf der Wurzel ist ein Fehler, nicht 'keine Treffer'."""
    import os

    if os.geteuid() == 0:
        pytest.skip("root ignoriert Dateirechte — Fall nicht reproduzierbar")

    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.py").write_text("import os\n", encoding="utf-8")
    root.chmod(0o000)
    status: dict[str, str] = {}
    try:
        result = grep_batch(
            [{"pattern_id": "R1", "scan_query": "import"}], str(root), status=status)
    finally:
        root.chmod(0o755)

    assert result["R1"] == []
    assert status.get("R1") == "unreadable"


# ---------------------------------------------------------------------------
# Glob-Semantik (0.6.20): ein Muster ohne "/" matcht den Basisnamen auf jeder
# Ebene, ein Muster mit "/" ist relativ zur Wurzel verankert.
# ---------------------------------------------------------------------------

def _tree(tmp_path):
    (tmp_path / "top.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "deep.py").write_text("x = 2\n", encoding="utf-8")
    (tmp_path / "src" / "sub").mkdir()
    (tmp_path / "src" / "sub" / "deeper.py").write_text("x = 3\n", encoding="utf-8")
    return tmp_path


def _hits(tmp_path, glob):
    batch = grep_batch(
        [{"pattern_id": "P", "scan_query": "x = ", "scan_file_glob": glob}],
        str(tmp_path),
    )
    return sorted(h["file"].split("/")[-1] for h in batch["P"])


def test_glob_without_slash_matches_every_level(tmp_path):
    _tree(tmp_path)
    assert _hits(tmp_path, "*.py") == ["deep.py", "deeper.py", "top.py"]


def test_glob_with_slash_stays_anchored(tmp_path):
    _tree(tmp_path)
    assert _hits(tmp_path, "src/*.py") == ["deep.py"]


def test_leading_slash_anchors_to_root(tmp_path):
    _tree(tmp_path)
    assert _hits(tmp_path, "/top.py") == ["top.py"]


def test_include_prefilter_and_glob_filter_agree(tmp_path):
    """Der Vorfilter (grep --include, Basename) und der Nachfilter
    (_glob_match) muessen dieselbe Menge akzeptieren. Vorher lieferte grep
    drei Dateien und der Nachfilter warf zwei weg — der Scan meldete
    "keine Treffer", obwohl er sie gelesen hatte."""
    _tree(tmp_path)
    # Trefferzahl == Dateien im Baum, nicht nur die oberste Ebene.
    assert len(_hits(tmp_path, "*.py")) == 3
    assert len(_hits(tmp_path, "**/*.py")) == 3


def test_legacy_run_grep_scan_stays_recursive(tmp_path):
    """run_grep_scan reicht den Glob durch; rekursiv kommt aus der Engine."""
    from code_intel.bughunt.bughunt_scanrunner import run_grep_scan

    _tree(tmp_path)
    hits = run_grep_scan("x = ", "*.py", str(tmp_path))
    assert sorted(h["file"].split("/")[-1] for h in hits) == [
        "deep.py", "deeper.py", "top.py",
    ]


def test_net_reports_glob_that_swallows_every_hit(tmp_path):
    """Netz (0.6.20): grep liefert, der Glob verwirft alles -> Status.

    Konstruiert: die Datei liegt in ``src/sub/``, der Glob verlangt sie direkt
    in ``src/``. Frueher war das von "nichts gefunden" nicht unterscheidbar.
    """
    (tmp_path / "src" / "sub").mkdir(parents=True)
    (tmp_path / "src" / "sub" / "a.py").write_text("x = 1\n", encoding="utf-8")
    status: dict[str, str] = {}
    batch = grep_batch(
        [{"pattern_id": "P", "scan_query": "x = ", "scan_file_glob": "src/*.py"}],
        str(tmp_path), status=status,
    )
    assert batch["P"] == []
    assert status["P"] == "glob_rejected_all:1"


def test_net_stays_quiet_when_the_glob_fits(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    status: dict[str, str] = {}
    batch = grep_batch(
        [{"pattern_id": "P", "scan_query": "x = ", "scan_file_glob": "src/*.py"}],
        str(tmp_path), status=status,
    )
    assert len(batch["P"]) == 1
    assert status == {}


def test_net_does_not_fire_when_the_pattern_simply_does_not_occur(tmp_path):
    """Der Glob passt, das Muster steht nirgends: das ist ein echter Nullbefund."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("y = 1\n", encoding="utf-8")
    status: dict[str, str] = {}
    grep_batch(
        [{"pattern_id": "P", "scan_query": "zzz_absent", "scan_file_glob": "src/*.py"}],
        str(tmp_path), status=status,
    )
    assert status == {}


def test_dot_slash_glob_is_anchored(tmp_path):
    """./a.py ist (wie gitignore) wurzelverankert, nicht irgendwo."""
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 2\n", encoding="utf-8")
    assert _hits(tmp_path, "./a.py") == ["a.py"]


def test_character_class_is_supported(tmp_path):
    """[ab].py muss wie grep --include (fnmatch) treffen — der Vorfilter
    kennt Zeichenklassen, der Nachfilter darf sie nicht literal nehmen."""
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("x = 2\n", encoding="utf-8")
    (tmp_path / "c.py").write_text("x = 3\n", encoding="utf-8")
    assert _hits(tmp_path, "[ab].py") == ["a.py", "b.py"]


def test_path_outside_root_is_never_a_hit(tmp_path):
    from code_intel.bughunt._compat.grep_batch import _glob_match

    root = str(tmp_path)
    assert _glob_match(str(tmp_path.parent / "elsewhere.py"), root, "*.py") is False


def test_single_file_with_anchored_glob_does_not_claim_a_filter_problem(tmp_path):
    """Einzeldatei-Ziel: der relpath ist nur der Basisname, ein verankerter
    Glob kann dort nie passen — das ist ein Nutzungsfehler, kein Verdacht."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "b.py").write_text("x = 1\n", encoding="utf-8")
    status: dict[str, str] = {}
    batch = grep_batch(
        [{"pattern_id": "P", "scan_query": "x = ", "scan_file_glob": "src/*.py"}],
        str(tmp_path / "src" / "b.py"), status=status,
    )
    assert batch["P"] == []
    assert status == {}

# ---------------------------------------------------------------------------
# Runde 5: Teiltreffer beim Timeout, Symlinks, gescheiterter -F-Fallback,
# ungefilterter Lauf bei kaputtem Glob.
# ---------------------------------------------------------------------------

def _timeout_with(output: str):
    """subprocess.run, das wie ein echter Timeout mit Teilausgabe abbricht."""
    def raiser(cmd, *args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=1, output=output)
    return raiser


def test_timeout_keeps_the_partial_hits_of_the_chunk(tmp_path, monkeypatch):
    """R5-08: grep schrieb vor dem Abbruch Treffer — die sind gueltig.

    Ohne Zuordnung kam "timeout" mit 0 Treffern an; der Teiltreffer-Zweig in
    bughunt_scanrunner (R4-19) war damit unerreichbar.
    """
    (tmp_path / "a.py").write_text("needle\n", encoding="utf-8")
    line = f"{tmp_path / 'a.py'}:1:needle here"
    monkeypatch.setattr("code_intel.bughunt._compat.grep_batch.subprocess.run",
                        _timeout_with(line + "\n"))
    status: dict[str, str] = {}
    result = grep_batch([{"pattern_id": "P", "scan_query": "needle"}],
                        str(tmp_path), status=status)

    assert status["P"] == "timeout"
    assert len(result["P"]) == 1, "Teiltreffer des Timeouts wurde verworfen"
    assert result["P"][0]["line"] == 1


def test_timeout_keeps_the_partial_hits_of_a_single_run(tmp_path, monkeypatch):
    """R5-08 auch fuer den Einzellauf (ERE-only-Muster)."""
    (tmp_path / "a.py").write_text("needle\n", encoding="utf-8")
    line = f"{tmp_path / 'a.py'}:1:needle here"
    monkeypatch.setattr("code_intel.bughunt._compat.grep_batch.subprocess.run",
                        _timeout_with(line + "\n"))
    status: dict[str, str] = {}
    result = grep_batch([{"pattern_id": "S", "scan_query": r"\<needle"}],
                        str(tmp_path), status=status)

    assert status["S"] == "timeout"
    assert len(result["S"]) == 1, "Einzellauf verwarf den Teiltreffer"


def test_failed_fixed_fallback_is_an_error_not_no_hits(tmp_path):
    """R5-41: auch ``grep -F`` kann scheitern (rc=2, kein stdout).

    Nur unlesbare Dateien im Baum: erst scheitert ``-E`` am Muster, dann ``-F``
    an der Datei. Frueher blieb der Status leer — das sah wie "keine Treffer"
    aus, obwohl kein Lauf stattfand.
    """
    import os

    if os.geteuid() == 0:
        pytest.skip("root ignoriert Dateirechte — Fall nicht reproduzierbar")

    locked = tmp_path / "locked.py"
    locked.write_text("x = 1\n", encoding="utf-8")
    locked.chmod(0o000)
    status: dict[str, str] = {}
    try:
        result = grep_batch([{"pattern_id": "X", "scan_query": "eval("}],
                            str(tmp_path), status=status)
    finally:
        locked.chmod(0o644)

    assert result["X"] == []
    assert status.get("X") == "error", status


def test_symlinked_file_is_scanned(tmp_path):
    """R5-44 + R7-05: eine symlinkte Datei wird gelesen, aber nur einmal gezaehlt.

    Der Inhalt ist derselbe; ``real.py`` und ``link.py`` sind fuer den Report
    eine Fundstelle. Vor R7-05 standen beide Pfade als zwei Treffer drin.
    """
    target = tmp_path / "real.py"
    target.write_text("needle\n", encoding="utf-8")
    (tmp_path / "link.py").symlink_to(target)

    result = grep_batch([{"pattern_id": "P", "scan_query": "needle",
                          "scan_file_glob": "*.py"}], str(tmp_path))
    names = sorted(hit["file"].rsplit("/", 1)[-1] for hit in result["P"])
    assert len(names) == 1, names
    assert names[0] in ("link.py", "real.py")


def test_invalid_glob_marks_the_run_as_unfiltered(tmp_path):
    """R5-10: kaputter Glob -> Status bleibt ``invalid_glob``, plus unfiltered.

    Der Lauf geht dann ueber den ganzen Baum. Ohne das Flag las der Aufrufer
    die Treffer als "gefiltert" und den Lauf als "keine Aussage".
    """
    (tmp_path / "a.py").write_text("needle\n", encoding="utf-8")
    status: dict[str, str] = {}
    unfiltered: dict[str, bool] = {}
    result = grep_batch(
        [{"pattern_id": "P", "scan_query": "needle", "scan_file_glob": "[a-"}],
        str(tmp_path), status=status, unfiltered=unfiltered)

    assert status["P"] == "invalid_glob"
    assert unfiltered["P"] is True
    assert len(result["P"]) == 1


def test_valid_glob_is_not_marked_unfiltered(tmp_path):
    (tmp_path / "a.py").write_text("needle\n", encoding="utf-8")
    status: dict[str, str] = {}
    unfiltered: dict[str, bool] = {}
    grep_batch([{"pattern_id": "P", "scan_query": "needle",
                 "scan_file_glob": "*.py"}], str(tmp_path),
               status=status, unfiltered=unfiltered)
    assert status == {}
    assert unfiltered == {}


def test_whitespace_escape_runs_as_single_pattern(tmp_path, monkeypatch):
    """R7-30 (korrigiert R5-09): ``\\s``/``\\S`` laufen EINZELN.

    ``re.\\s`` kennt Unicode-Leerraum (NBSP), GNU grep nicht. Im gemeinsamen
    Chunk ordnete der Nachfilter deshalb Treffer zu, die grep nie findet.
    Der Preis: zwei Prozesse statt einem — Korrektheit vor Prozesszahl.
    """
    (tmp_path / "a.py").write_text("a b\n", encoding="utf-8")
    calls: list[list[str]] = []
    real_run = subprocess.run

    def counting(cmd, *args, **kwargs):
        calls.append(list(cmd))
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr("code_intel.bughunt._compat.grep_batch.subprocess.run", counting)
    result = grep_batch([
        {"pattern_id": "S", "scan_query": r"a\sb"},
        {"pattern_id": "T", "scan_query": r"a\Sb"},
    ], str(tmp_path))

    grep_calls = [c for c in calls if c and c[0] == "grep"]
    assert len(grep_calls) == 2, f"\\s/\\S sollten einzeln laufen: {len(grep_calls)}"
    assert len(result["S"]) == 1
    assert result["T"] == []
