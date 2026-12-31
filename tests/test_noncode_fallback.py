"""Nicht-Code-Dateien (.md, endungslos) werden als Textsuche bedient (t7).

Einzelne .md-Dateien und endungslose Skripte lieferten historisch
``Unsupported language``; fuer ``code_search`` mit Suchbegriff laeuft dort
schon die Textsuche. Neu: ein Verzeichnis ohne Quellcode-Dateien (nur Doku,
endungslose Skripte) meldete ``No matches found`` mit ``files_scanned: 0`` —
eine stille Falsch-negative. Jetzt: bounded Textsuche ueber Nicht-Code-
Textdateien (Teilstring, case-insensitiv), Modus ``text-search``.
"""

from __future__ import annotations

import json

from code_intel.tools.search_extractor import code_search_tool


def _as_dict(result) -> dict:
    if isinstance(result, dict):
        return result
    return json.loads(result)


def test_single_markdown_query_is_text_search(tmp_path):
    readme = tmp_path / "README.md"
    readme.write_text("# Titel\nfoobar hier\n", encoding="utf-8")
    data = _as_dict(code_search_tool(path=str(readme), query="foobar"))
    assert data["status"] == "ok"
    assert data.get("mode") == "text-search"
    assert data["match_count"] == 1


def test_single_extensionless_pattern_is_text_search(tmp_path):
    script = tmp_path / "pre-commit-hook"
    script.write_text("#!/bin/sh\necho foobar\n", encoding="utf-8")
    data = _as_dict(code_search_tool(path=str(script), pattern="foobar"))
    assert data["status"] == "ok"
    assert data.get("mode") == "text-search"
    assert data["match_count"] == 1


def test_directory_with_only_noncode_files_falls_back_to_text(tmp_path):
    (tmp_path / "README.md").write_text("# Doku\nfoobar im Readme\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "notes.txt").write_text("foobar in Notizen\n", encoding="utf-8")
    (tmp_path / "mytool").write_text("#!/bin/sh\necho foobar\n", encoding="utf-8")
    data = _as_dict(code_search_tool(path=str(tmp_path), pattern="foobar"))
    assert data["status"] == "ok", data
    assert data.get("mode") == "text-search", data
    assert data.get("match_count") == 3, data
    assert data.get("files_with_matches") == 3, data
    assert data.get("files_scanned") == 3, data
    files = {item["file"] for item in data.get("results") or []}
    assert any(p.endswith("README.md") for p in files)
    assert any(p.endswith("notes.txt") for p in files)
    assert any(p.endswith("mytool") for p in files)


def test_directory_text_fallback_query_identifier(tmp_path):
    (tmp_path / "notes.md").write_text("Nutze ensure_index fuer den Index.\n", encoding="utf-8")
    data = _as_dict(code_search_tool(path=str(tmp_path), query="ensure_index"))
    assert data["status"] == "ok", data
    assert data.get("mode") == "text-search", data
    assert data["match_count"] == 1


def test_directory_text_fallback_without_match_is_explained(tmp_path):
    (tmp_path / "notes.md").write_text("nichts passendes\n", encoding="utf-8")
    data = _as_dict(code_search_tool(path=str(tmp_path), pattern="zzz-nicht-da"))
    assert data["status"] == "ok", data
    assert data.get("mode") == "text-search", data
    assert data["match_count"] == 0
    assert data["files_scanned"] == 1
    assert "non-code text files" in (data.get("message") or "")


def test_directory_with_code_files_keeps_ast_scan(tmp_path):
    code = tmp_path / "app.py"
    code.write_text("foobar = 1\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("foobar in Doku\n", encoding="utf-8")
    data = _as_dict(code_search_tool(path=str(tmp_path), pattern="foobar"))
    # Es gibt Quelldateien -> AST-/Filter-Pfad wie bisher, README bleibt aussen vor.
    assert data["status"] == "ok", data
    assert data.get("mode") != "text-search", data
    assert data["match_count"] >= 1, data
    files = {item.get("file") for item in data.get("results") or []}
    assert any(str(f).endswith("app.py") for f in files), data
    assert not any(str(f).endswith("README.md") for f in files)


def test_directory_text_fallback_skips_binary(tmp_path):
    (tmp_path / "blob.md").write_bytes(b"foobar\x00\x01\x02")
    (tmp_path / "real.md").write_text("foobar text\n", encoding="utf-8")
    data = _as_dict(code_search_tool(path=str(tmp_path), pattern="foobar"))
    assert data["status"] == "ok", data
    assert data.get("mode") == "text-search", data
    assert data["match_count"] == 1
    files = {item["file"] for item in data.get("results") or []}
    assert not any(p.endswith("blob.md") for p in files)


def test_directory_text_fallback_respects_max_results(tmp_path):
    for i in range(5):
        (tmp_path / f"doc{i}.md").write_text(f"foobar zeile {i}\n", encoding="utf-8")
    data = _as_dict(code_search_tool(path=str(tmp_path), pattern="foobar", max_results=2))
    assert data["status"] == "ok", data
    assert data.get("mode") == "text-search", data
    assert data["match_count"] == 2
    assert data.get("truncated") is True


def test_directory_text_fallback_skipped_for_ts_query(tmp_path):
    (tmp_path / "notes.md").write_text("(call) @c\n", encoding="utf-8")
    data = _as_dict(code_search_tool(path=str(tmp_path), query="(call function: (identifier) @func) @call"))
    assert data["status"] == "ok", data
    assert data.get("mode") != "text-search", data


def test_single_markdown_without_term_still_explains(tmp_path):
    readme = tmp_path / "README.md"
    readme.write_text("# Titel\n", encoding="utf-8")
    data = _as_dict(code_search_tool(path=str(readme)))
    assert data["status"] == "error"
    assert "Unsupported language" in (data.get("error") or "")
    assert "read_file" in (data.get("error") or "")
