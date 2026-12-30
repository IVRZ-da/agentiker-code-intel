"""Unsupported-language-Meldung nennt read_file (0.6.152, Adoption B4).

Gemessen 30 Tage: 6 Fehlschlaege wie
``Unsupported language for '…/README.md'. Supported: c, cpp, go, …`` — die
Meldung listete Sprachen, aber nicht, dass read_file fuer Nicht-Quell-Dateien
der richtige Weg ist. Das Modell wich auf cat/read_file aus, ohne den Grund zu
verstehen.
"""

from __future__ import annotations

import json

from code_intel.tools.capsule import code_capsule_tool
from code_intel.tools.overview import code_overview_tool
from code_intel.tools.path_hints import unsupported_language_error
from code_intel.tools.search_extractor import code_search_tool


def _as_dict(result) -> dict:
    if isinstance(result, dict):
        return result
    return json.loads(result)


def test_helper_nennt_read_file():
    msg = unsupported_language_error("README.md", ["python", "typescript"])
    assert "Unsupported language for 'README.md'" in msg
    assert "read_file" in msg
    assert "Textsuche" in msg
    assert "Supported" not in msg


def test_helper_source_liste_bleibt():
    msg = unsupported_language_error("app.unknown", ["python", "typescript"])
    assert "Unsupported language for 'app.unknown'" in msg
    assert "Supported: python, typescript" in msg
    assert "read_file" in msg


def test_helper_endungslos_nennt_shebang(tmp_path):
    f = tmp_path / "pre-commit-hook"
    f.write_text("#!/bin/sh\necho hi\n")

    msg = unsupported_language_error(f)

    assert "Datei ohne Endung" in msg
    assert "#!/bin/sh" in msg
    assert "read_file" in msg
    assert "Supported" not in msg


def test_code_search_endungsloses_skript_textsuche(tmp_path):
    f = tmp_path / "pre-commit-hook"
    f.write_text("#!/bin/sh\necho pytest check\n")

    res = _as_dict(code_search_tool(path=str(f), query="pytest"))

    assert res.get("status") == "ok", res
    assert res.get("mode") == "text-search", res
    assert res.get("match_count") == 1, res


def test_helper_ohne_liste():
    msg = unsupported_language_error("notes.txt")
    assert "Unsupported language for 'notes.txt'" in msg
    assert "read_file" in msg
    assert "Supported" not in msg


def test_code_search_auf_markdown_nennt_read_file(tmp_path):
    f = tmp_path / "README.md"
    f.write_text("# Titel\n")

    res = _as_dict(code_search_tool(path=str(f), query="Titel"))

    assert res.get("status") == "ok", res
    assert res.get("mode") == "text-search", res
    assert res.get("match_count") == 1, res
    assert "read_file" in (res.get("note") or "")


def test_overview_auf_markdown_nennt_read_file(tmp_path):
    f = tmp_path / "README.md"
    f.write_text("# Titel\n")

    res = _as_dict(code_overview_tool(path=str(f)))

    assert res.get("status") == "error", res
    err = res.get("error") or res.get("message") or ""
    assert "Unsupported language" in err
    assert "read_file" in err


def test_capsule_auf_markdown_nennt_read_file(tmp_path):
    f = tmp_path / "README.md"
    f.write_text("# Titel\n")

    res = _as_dict(code_capsule_tool(str(f), line=1))

    assert res.get("status") == "error", res
    err = res.get("error") or res.get("message") or ""
    assert "Unsupported language" in err
    assert "read_file" in err
