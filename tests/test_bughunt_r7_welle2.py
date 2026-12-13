"""Regressionstests fuer Bughunt-Runde 7, Welle 2 (R7-11 … R7-20)."""

import json
import os
from pathlib import Path

from code_intel._atomic import atomic_write_json, quarantine_corrupt
from code_intel.tools.base import (
    _SYMBOL_CACHE,
    load_symbol_cache,
    persist_symbol_cache,
)
from code_intel.tools.duplicates_extractor import (
    _collect_function_definitions,
    _detect_duplicate_groups,
)
from code_intel.tools.overview import code_overview_tool
from code_intel.tools.symbols_extractor import _symbols_extract_single


# ── R7-13: Cache-Key enthaelt die Dateigroesse ─────────────────────────
def test_cache_key_changes_when_size_changes_with_same_mtime(tmp_path):
    target = tmp_path / "m.py"
    target.write_text("def aaaa():\n    return 1\n", encoding="utf-8")
    first, _, _skip = _symbols_extract_single(target, "python", None, None, False)
    assert first and first[0]["name"] == "aaaa"

    st = target.stat()
    target.write_text("def bbbb():\n    return 1234567\n", encoding="utf-8")
    os.utime(target, ns=(st.st_atime_ns, st.st_mtime_ns))  # mtime einfrieren

    second, _, _skip = _symbols_extract_single(target, "python", None, None, False)
    assert second and second[0]["name"] == "bbbb", "gleiche mtime, andere Groesse"


# ── R7-14: atomarer Write + Quarantaene statt stillem Verwerfen ────────
def test_atomic_write_leaves_old_file_intact_on_error(tmp_path):
    target = tmp_path / "daten.json"
    atomic_write_json(target, {"a": 1})

    class Unserializable:
        pass

    try:
        atomic_write_json(target, {"bad": Unserializable()})
    except TypeError:
        pass
    else:
        raise AssertionError("TypeError erwartet")

    assert json.loads(target.read_text(encoding="utf-8")) == {"a": 1}
    assert not list(tmp_path.glob("*.tmp")), "temp-Datei muss aufgeraeumt sein"


def test_corrupt_cache_file_is_quarantined(tmp_path):
    bad = tmp_path / "symidx_dead.json"
    bad.write_text('{"version": 2, "entries": {', encoding="utf-8")

    assert quarantine_corrupt(bad) is True
    assert not bad.exists()
    assert (tmp_path / "symidx_dead.json.corrupt").exists()


# ── R7-15: eine Datei pro Projekt, Laden unabhaengig vom CWD ───────────
def test_persist_writes_one_file_per_project(tmp_path, monkeypatch):
    import code_intel.tools.base as base_mod

    cache_dir = tmp_path / "cachedir"
    monkeypatch.setattr(base_mod, "_PERSIST_DIR", str(cache_dir))

    proj_a = tmp_path / "projA"
    proj_b = tmp_path / "projB"
    (proj_a / ".git").mkdir(parents=True)
    (proj_b / ".git").mkdir(parents=True)

    d = _SYMBOL_CACHE
    d.clear()
    d[f"{proj_a}/a.py|1|10|python|||False"] = [{"name": "a"}]
    d[f"{proj_b}/b.py|1|10|python|||False"] = [{"name": "b"}]

    written = persist_symbol_cache()
    assert written == 2
    files = sorted(cache_dir.glob("symidx_*.json"))
    assert len(files) == 2, f"je Projekt eine Datei erwartet, gefunden: {files}"

    d.clear()
    loaded = load_symbol_cache()
    assert loaded == 2, "Laden darf nicht vom CWD abhaengen"
    d.clear()


# ── R7-17: Zeilennummern bei Umlauten ─────────────────────────────────
def test_line_numbers_survive_non_ascii_prefix(tmp_path):
    target = tmp_path / "umlaut.py"
    target.write_text(
        'def äääööö_erste():\n'
        '    """Grüße für äöü."""\n'
        '    return 1\n'
        '\n'
        '\n'
        'def zweite():\n'
        '    return 2\n',
        encoding="utf-8",
    )

    functions, _start, _total, _files_available, _timed_out, _skipped = _collect_function_definitions(
        Path(target), 0, 60, 1
    )

    lines = {entry["name"]: entry["line"] for entry in functions}
    assert lines.get("zweite") == 6, f"erwartet Zeile 6, bekommen: {lines}"


# ── R7-18: Aehnlichkeitsgruppen nicht auf Groesse 2 gedeckelt ─────────
def test_similarity_group_collects_all_matches():
    normalized = []
    for i in range(4):
        normalized.append({
            "name": f"f{i}",
            "text": f"def f{i}(a):\n    return a\n",
            "file": f"/x/f{i}.py",
            "line": 1,
        })

    groups, timed_out = _detect_duplicate_groups(normalized, 0.8)

    assert timed_out is False
    assert len(groups) == 1, f"eine Gruppe erwartet, bekommen: {len(groups)}"
    assert len(groups[0]) == 4, f"Groesse 4 erwartet, bekommen: {len(groups[0])}"


# ── R7-19: Symlinks erzeugen keine Phantom-Duplikate ─────────────────
def test_symlinked_file_is_not_counted_twice(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.py").write_text("def x():\n    return 1\n", encoding="utf-8")
    os.symlink(tmp_path / "a" / "x.py", tmp_path / "x_copy.py")

    functions, _start, _total, _files_available, _timed_out, _skipped = _collect_function_definitions(Path(tmp_path), 0, 60, 1)

    names = [entry["name"] for entry in functions]
    assert names.count("x") == 1, f"Symlink wurde mitgezaehlt: {names}"


# ── R7-20: Nicht-UTF-8 liefert vollstaendige Namen ───────────────────
def test_latin1_source_keeps_full_symbol_name(tmp_path):
    target = tmp_path / "legacy.js"
    target.write_bytes("function grüße() {\n  return 1;\n}\n".encode("latin-1"))

    symbols, _, _skip = _symbols_extract_single(target, "javascript", None, None, False)

    names = [s["name"] for s in symbols]
    assert "grüße" in names, f"Name abgeschnitten, bekommen: {names}"


# ── R7-16: overview kappt und ignoriert node_modules ─────────────────
def test_overview_caps_files_and_skips_node_modules(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    for i in range(6):
        (src / f"m{i}.py").write_text(f"def f{i}():\n    return {i}\n", encoding="utf-8")

    vendor = tmp_path / "node_modules" / "pkg"
    vendor.mkdir(parents=True)
    (vendor / "big.py").write_text("def vendor_only():\n    return 1\n", encoding="utf-8")

    out = code_overview_tool(str(tmp_path), depth=0, max_files=2)

    assert "gekappt" in out, "Kappung muss gemeldet werden"
    assert "vendor_only" not in out, "node_modules darf nicht enthalten sein"


# ── R7-11: pnpm-Workspace bricht nicht aus dem Root aus ──────────────
def test_pnpm_workspace_outside_root_is_ignored(tmp_path):
    from code_intel.lsp.discovery import _find_workspace_folders

    root = tmp_path / "proj"
    root.mkdir()
    (root / "inside").mkdir()
    (root / "inside" / "package.json").write_text("{}", encoding="utf-8")
    (root / "pnpm-workspace.yaml").write_text(
        "packages:\n  - 'inside'\n  - '../../../..'\n", encoding="utf-8"
    )

    folders = _find_workspace_folders(str(root))

    root_res = root.resolve()
    for entry in folders:
        Path(entry).resolve().relative_to(root_res)  # wirft, wenn ausserhalb
    assert any(entry.endswith("inside") for entry in folders)
