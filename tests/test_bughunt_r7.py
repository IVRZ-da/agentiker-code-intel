"""Regressionstests fuer Bughunt-Runde 7 (R7-01 … R7-10).

Jeder Test bildet den Befund nach, der vor dem Fix reproduzierbar war.
"""

import json
import threading
import time

from code_intel._import_graph import ImportGraph
from code_intel._limits import MAX_FILE_BYTES, is_too_large
from code_intel.tools.batch import (
    _rewrite_to_python_template,
    _run_fallback_subprocess,
    code_batch_refactor_tool,
)
from code_intel.tools.duplicates_extractor import _detect_duplicate_groups
from code_intel.tools.migration import code_migration_tool
from code_intel.tools.unused import _find_unused_functions


# ── R7-01: Migration bricht nicht aus dem Projekt-Root aus ──────────────
def test_migration_rejects_file_glob_outside_root(tmp_path):
    """file_glob='../../*.py' darf keine Datei ausserhalb des Roots aendern."""
    root = tmp_path / "proj" / "sub"
    root.mkdir(parents=True)
    outside = tmp_path / "escape.py"
    outside.write_text("ESCAPED = 1\n", encoding="utf-8")

    code_migration_tool(
        path=str(root),
        rules=[{"pattern": "ESCAPED", "rewrite": "OWNED", "file_glob": "../../*.py"}],
        dry_run=False,
    )

    assert outside.read_text(encoding="utf-8") == "ESCAPED = 1\n"


def test_migration_still_writes_inside_root(tmp_path):
    """Gegenprobe: innerhalb des Roots wird weiterhin migriert."""
    root = tmp_path / "proj"
    root.mkdir()
    target = root / "inside.py"
    target.write_text("ESCAPED = 1\n", encoding="utf-8")

    code_migration_tool(
        path=str(root),
        rules=[{"pattern": "ESCAPED", "rewrite": "OWNED", "file_glob": "*.py"}],
        dry_run=False,
    )

    assert target.read_text(encoding="utf-8") == "OWNED = 1\n"


# ── R7-03: Fallback expandiert $1 statt es woertlich zu schreiben ───────
def test_rewrite_template_translates_ast_grep_vars():
    assert _rewrite_to_python_template("let $1") == r"let \g<1>"
    assert _rewrite_to_python_template("$NAME") == r"\g<NAME>"
    assert _rewrite_to_python_template("${NAME}-x") == r"\g<NAME>-x"
    assert _rewrite_to_python_template("cost: $$5") == "cost: $5"
    # Mehrfach-Metavariablen kann der Text-Fallback nicht abbilden.
    assert _rewrite_to_python_template("f($$$ARGS)") is None


def test_batch_fallback_expands_group_instead_of_literal(tmp_path, monkeypatch):
    """Vor dem Fix stand 'let $1 = 1;' in der Datei."""
    # Die conftest ersetzt Module in sys.modules; deshalb im echten
    # Funktions-Namespace patchen statt im importierten Modulobjekt.
    monkeypatch.setitem(
        code_batch_refactor_tool.__globals__, "_find_ast_grep", lambda: None
    )
    (tmp_path / "f.ts").write_text("const a = 1;\nconst b = 2;\n", encoding="utf-8")

    code_batch_refactor_tool(
        path=str(tmp_path),
        pattern=r"const (\w+)",
        rewrite="let $1",
        file_glob="**/*.ts",
        dry_run=False,
        language="typescript",
    )

    assert (tmp_path / "f.ts").read_text(encoding="utf-8") == "let a = 1;\nlet b = 2;\n"


# ── R7-02: katastrophales Regex wird per Kindprozess abgebrochen ────────
def test_fallback_regex_has_hard_timeout(tmp_path):
    """Ein exponentiell backtrackendes Muster darf den Aufruf nicht haengen."""
    (tmp_path / "a.txt").write_text("a" * 40 + "!", encoding="utf-8")

    started = time.monotonic()
    results, error = _run_fallback_subprocess(
        "scan", str(tmp_path), r"(\w+\w?)+$", "**/*.txt", timeout=2
    )
    elapsed = time.monotonic() - started

    assert results is None
    assert error and "abgebrochen" in error
    assert elapsed < 30, f"Rueckkehr dauerte {elapsed:.1f}s — Timeout greift nicht"


def test_fallback_subprocess_returns_matches_for_cheap_pattern(tmp_path):
    """Gegenprobe: harmlose Muster laufen weiterhin durch den Kindprozess."""
    (tmp_path / "a.txt").write_text("hello world\n", encoding="utf-8")

    results, error = _run_fallback_subprocess(
        "scan", str(tmp_path), "hello", "**/*.txt", timeout=20
    )

    assert error is None
    assert results and results[0]["matches"][0]["old"] == "hello"


# ── R7-04: changes_applied zaehlt nur echte Writes ─────────────────────
def test_changes_applied_does_not_count_matches_when_write_fails(tmp_path, monkeypatch):
    monkeypatch.setitem(
        code_batch_refactor_tool.__globals__, "_find_ast_grep", lambda: None
    )
    target = tmp_path / "f.ts"
    target.write_text("const a = 1;\n", encoding="utf-8")

    # write_source schreibt atomar (temp + os.replace) — chmod 0444 auf die Zieldatei
    # verhindert das Ersetzen nicht mehr. Der Fehler wird an os.replace erzeugt.
    def _boom(*args, **kwargs):
        raise OSError("write denied")

    monkeypatch.setattr("code_intel._offsets.os.replace", _boom)

    out = code_batch_refactor_tool(
        path=str(tmp_path),
        pattern=r"const (\w+)",
        rewrite="let $1",
        file_glob="**/*.ts",
        dry_run=False,
        language="typescript",
    )

    payload = json.loads(out) if isinstance(out, str) else out
    assert payload["total_matches"] == 1
    assert payload["changes_applied"] == 0, "Treffer darf nicht als Write gelten"
    assert target.read_text(encoding="utf-8") == "const a = 1;\n"


# ── R7-05: Kappung macht 0 Referenzen als unvollstaendig kenntlich ─────
def test_unused_functions_marks_capped_scan(tmp_path):
    (tmp_path / "a_defs.py").write_text(
        "def important_helper(x):\n    return x + 1\n", encoding="utf-8"
    )
    (tmp_path / "z_callers.py").write_text(
        "import a_defs\n\n\ndef run(v):\n    return a_defs.important_helper(v)\n",
        encoding="utf-8",
    )

    # R42-P3-C14: die Funktion liefert (unused, files_scanned).
    capped, files_read = _find_unused_functions(str(tmp_path), max_files=1)

    assert capped, "gekappter Lauf muss den Kandidaten nennen"
    assert files_read >= 0
    assert all(entry.get("references_complete") is False for entry in capped)
    assert all("unbekannt" in entry.get("note", "") for entry in capped)


def test_unused_functions_full_scan_has_no_limit_flag(tmp_path):
    (tmp_path / "a_defs.py").write_text(
        "def important_helper(x):\n    return x + 1\n", encoding="utf-8"
    )
    (tmp_path / "z_callers.py").write_text(
        "import a_defs\n\n\ndef run(v):\n    return a_defs.important_helper(v)\n",
        encoding="utf-8",
    )

    full, files_read = _find_unused_functions(str(tmp_path), max_files=0)

    assert all("references_complete" not in entry for entry in full)
    assert files_read >= 2


# ── R7-06/R7-07: Deadlines werden durchgesetzt ─────────────────────────
def test_duplicate_detection_reports_timeout():
    normalized = [
        {"name": f"f{i}", "text": "def f%d(a):\n    return a + %d\n" % (i, i), "file": "x", "line": i}
        for i in range(40)
    ]

    _groups, timed_out = _detect_duplicate_groups(normalized, 0.99, timeout=0.0001)

    assert timed_out is True


def test_duplicate_detection_without_timeout_is_complete():
    normalized = [
        {"name": "a", "text": "def a(x):\n    return x\n", "file": "x", "line": 1},
        {"name": "b", "text": "def b(x):\n    return x\n", "file": "y", "line": 2},
    ]

    groups, timed_out = _detect_duplicate_groups(normalized, 0.9)

    assert timed_out is False
    assert len(groups) == 1


# ── R7-08: Groessenlimit ───────────────────────────────────────────────
def test_is_too_large_respects_limit(tmp_path):
    small = tmp_path / "small.py"
    small.write_bytes(b"x" * 10)
    assert is_too_large(small) is False

    big = tmp_path / "big.py"
    big.write_bytes(b"x" * (MAX_FILE_BYTES + 1))
    assert is_too_large(big) is True

    assert is_too_large(tmp_path / "fehlt.py") is True


def test_symbols_skip_oversized_file(tmp_path):
    from code_intel.tools.symbols_extractor import _symbols_extract_single

    big = tmp_path / "big.py"
    big.write_bytes(b"def f():\n    return 1\n" + b"#" * (MAX_FILE_BYTES + 1))

    symbols, total_lines, _skip = _symbols_extract_single(big, "python", None, None, False)

    assert symbols == []
    assert total_lines == 0


# ── R7-09: Wissensgraph wird ungueltig ────────────────────────────────
def test_graph_sees_new_file_and_drops_deleted_rows(tmp_path):
    (tmp_path / "a.py").write_text("import b\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("x = 1\n", encoding="utf-8")
    db = tmp_path / ".code_intel" / "graph.db"

    g = ImportGraph(str(tmp_path))
    g.scan()
    g.parse_all()
    g.persist(str(db))
    assert len(g.files) == 2

    # Neue Datei: vor dem Fix blieb es bei 2 (die DB-Zeilen waren die einzige Quelle)
    (tmp_path / "new.py").write_text("import a\n", encoding="utf-8")
    fresh = ImportGraph.for_project(str(tmp_path), db_path=str(db), force_rescan=False)
    assert len(fresh.files) == 3
    assert any(str(f).endswith("new.py") for f in fresh.files)

    # Geloeschte Datei: die Zeile darf nicht als Phantom zurueckbleiben
    (tmp_path / "a.py").unlink()
    after = ImportGraph.for_project(str(tmp_path), db_path=str(db), force_rescan=False)
    assert not any(str(f).endswith("/a.py") for f in after.files)

    import sqlite3

    conn = sqlite3.connect(str(db))
    try:
        nodes = [row[0] for row in conn.execute("SELECT node FROM code_graph").fetchall()]
    finally:
        conn.close()
    assert not any(node.endswith("/a.py") for node in nodes)


# ── R7-10: Symbol-Cache ist unter Lock ────────────────────────────────
def test_symbol_lock_exists_and_is_reentrant():
    from code_intel.tools.base import _SYMBOL_LOCK

    assert isinstance(_SYMBOL_LOCK, type(threading.RLock()))


def test_symbol_cache_survives_concurrent_clear_and_invalidate():
    """Vor dem Fix: 'OrderedDict mutated during iteration' unter Last."""
    from code_intel.tools.base import _SYMBOL_CACHE, _SYMBOL_LOCK
    from code_intel.tools.cache import _invalidate_cache, clear_symbol_cache

    errors = []
    stop = threading.Event()

    def churn():
        # R10-D7: ohne try/except landete eine Exception im stderr von
        # threading, `assert not errors` blieb gruen — der Test konnte nicht
        # rot werden, egal wie der Cache kaputtging.
        try:
            i = 0
            while not stop.is_set():
                _SYMBOL_CACHE[f"/tmp/x{i}.py|1|python|||False"] = [i]
                i += 1
                if i > 500:
                    i = 0
        except BaseException as exc:  # noqa: BLE001 — Test sammelt alles
            errors.append(exc)

    def wipe():
        try:
            for _ in range(400):
                clear_symbol_cache()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def invalidate():
        try:
            for i in range(400):
                _invalidate_cache(f"/tmp/x{i % 50}.py")
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=churn), threading.Thread(target=wipe),
               threading.Thread(target=invalidate)]
    for t in threads:
        t.start()
    # 10 s reichten isoliert schon knapp nicht: der Lauf brauchte 10,9 s und
    # riss unter --cov + xdist-Last das Timeout (Bughunt Runde 11, R11-13).
    # Der Wert ist eine Obergrenze fuer den Fehlerfall, nicht die Laufzeit.
    _join_timeout = 30
    # R12-12: ``churn`` laeuft bis ``stop`` — ihn VOR dem stop zu joinen kostete
    # immer das volle Timeout (isoliert 30,24 s gemessen, unter xdist-Last mehr).
    # Erst die terminierenden Threads abwarten, dann stop setzen und churn joinen.
    # Die Laufzeit faellt damit auf die Dauer von 400 clears/invalidates.
    threads[1].join(timeout=_join_timeout)
    stop.set()
    threads[0].join(timeout=_join_timeout)
    threads[2].join(timeout=_join_timeout)

    alive = [t.name for t in threads if t.is_alive()]
    assert not alive, f"thread did not finish: {alive}"
    assert not errors, errors

    with _SYMBOL_LOCK:
        _SYMBOL_CACHE.clear()
