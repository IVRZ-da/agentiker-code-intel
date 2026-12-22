"""R26 C+E: Regressionstests fuer Guard-Restluecken und API-Vertraege.

Befunde R26-04..07, R26-15..18 aus references/bughunt-runde26.md.
"""

from __future__ import annotations

import json
from pathlib import Path

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path


class TestRedirectQuote:
    """R26-04: gequotetes Redirect-Ziel wurde von _strip_quoted entfernt."""

    def test_quoted_ziel_blockt(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c('while read l; do echo "$l"; done < "src/app.py"') == "block"
        assert c("wc -l < 'src/app.go'") == "block"

    def test_unquoted_ziel_blockt_weiter(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("while read l; do echo $l; done < src/app.py") == "block"

    def test_nicht_source_ziel_bleibt_frei(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("python src/tool.py < /tmp/in.json") == "allow"


class TestHeredocDelimiter:
    """R26-05: <<\\EOF und <<'END-OF-TEXT' sind echte Heredocs; bash <<EOF fuehrt aus."""

    def test_backslash_delimiter_ist_text(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("cat <<\\EOF\ncat src/app.py\nEOF") == "allow"

    def test_bindestrich_delimiter_ist_text(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("cat <<'END-OF-TEXT'\ncat src/app.py\nEND-OF-TEXT") == "allow"

    def test_shell_heredoc_wird_geprueft(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("bash <<'EOF'\ncat src/app.py\nEOF") == "block"


class TestForLoop:
    """R26-06: Pfad im Schleifenkopf, cat im Rumpf."""

    def test_source_in_for_kopf(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("for f in src/*.py; do cat $f; done") == "block"

    def test_logs_bleiben_frei(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("for f in logs/*.log; do cat $f; done") == "allow"


class TestSedInPlace:
    """R26-07: sed -i hinter dem Script ist ein Edit, kein Lesen."""

    def test_i_hinter_dem_script(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("sed 's/x/y/' -i src/app.py") == "allow"

    def test_lese_sed_blockt_weiter(self):
        from code_intel.hooks import classify_terminal_command as c

        # sed ohne -n druckt die ganze Datei (Ganzdatei-Dump) -> blockt.
        assert c("sed 's/x/y/' src/app.py") == "block"
        # Bereich mit -n == read_file(offset, limit) -> frei (0.6.154).
        assert c("sed -n 1,5p src/app.py") == "allow"


class TestPayloadCut:
    """R26-18: Ersatzleistung wurde mitten im Symbol abgeschnitten."""

    def test_schnitt_an_zeilengrenze(self):
        from code_intel.hooks import _REPLACEMENT_MAX_CHARS, _replacement_payload

        payload = _replacement_payload("cat tools/base.py")
        assert payload, "kein Payload erzeugt"
        assert len(payload) <= _REPLACEMENT_MAX_CHARS + 250, len(payload)
        assert "gekuerzt" in payload.lower() or "gekürzt" in payload.lower(), payload[-200:]


class TestUnknownLanguage:
    """R26-15: unbekannter language-Wert lieferte still eine leere Liste."""

    def test_unbekannter_override_ist_ein_fehler(self, tmp_path: Path):
        from code_intel.tools.symbols import code_symbols_tool

        f = tmp_path / "x.ts"
        f.write_text("export const a = 1;\n", encoding="utf-8")
        raw = code_symbols_tool(path=str(f), language="py", _raw=True)
        data = json.loads(raw)
        assert data.get("status") == "error" or "error" in data or "unknown" in raw.lower(), raw
        assert "py" in raw

    def test_gueltiger_override_bleibt_ok(self, tmp_path: Path):
        from code_intel.tools.symbols import code_symbols_tool

        f = tmp_path / "x.ts"
        f.write_text("export const a = 1;\n", encoding="utf-8")
        data = json.loads(code_symbols_tool(path=str(f), language="typescript", _raw=True))
        assert data.get("language") == "typescript", data.keys()
        assert data.get("symbols"), data


class TestBomReplace:
    """R26-16: replace_body verweigerte Dateien mit UTF-8-BOM."""

    def test_bom_datei_wird_geschrieben(self, tmp_path: Path):
        from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

        f = tmp_path / "b.py"
        f.write_bytes(b"\xef\xbb\xbfdef a():\n    return 1\n\ndef b():\n    return 2\n")
        raw = code_replace_body_tool(
            path=str(f), symbol="b", new_body="def b():\n    return 3", dry_run=False
        )
        data = json.loads(raw) if raw.strip().startswith("{") else {"raw": raw}
        assert data.get("status") == "ok", raw
        after = f.read_bytes()
        assert after.startswith(b"\xef\xbb\xbf"), "BOM verloren"
        assert b"return 3" in after


class TestBackupZusage:
    """R26-17: Die Zusage 'create .bak backup files' war falsch — die Sicherung
    wird nach Erfolg geloescht (_backup.drop_backup). Reine Doku-Korrektur in
    tools/batch.py; kein Verhaltenstest moeglich, deshalb hier bewusst leer."""

    def test_bak_wird_nach_erfolg_entfernt(self, tmp_path: Path):
        from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

        f = tmp_path / "c.py"
        f.write_text("def a():\n    return 1\n", encoding="utf-8")
        raw = code_replace_body_tool(
            path=str(f), symbol="a", new_body="def a():\n    return 2", dry_run=False
        )
        assert json.loads(raw).get("status") == "ok", raw
        assert not (tmp_path / "c.py.bak").exists(), "Sicherung blieb liegen"
