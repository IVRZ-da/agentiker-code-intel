"""Offsets und Kodierung im Schreibpfad (Bughunt Runde 9, R9-08b/R9-08c).

Drei Fehlerklassen, die alle ``status: ok`` meldeten und die Datei still
veraenderten:

* LSP-Spalten sind UTF-16-Code-Units — nach einem Emoji landet jeder Edit eine
  Spalte zu weit links.
* ``str.splitlines()`` trennt auch an ``\\x0c``, ``\\x0b``, ``\\u2028`` —
  Zeilennummern verschieben sich.
* Lesen mit ``errors="replace"`` und Schreiben als UTF-8 transkodiert
  latin-1-Dateien; ``open(..., "w")`` ohne ``newline=""`` macht aus CRLF ein LF.
"""

from __future__ import annotations

import pytest

from code_intel._offsets import (
    detect_encoding,
    line_starts,
    position_to_offset,
    read_source,
    split_lines,
    write_source,
)


class TestSplitLines:
    def test_formfeed_does_not_split(self):
        """``str.splitlines`` wuerde hier 3 Zeilen sehen (R8-06)."""
        text = "a\x0cb\nc\n"
        assert len(text.splitlines()) == 3
        assert split_lines(text) == ["a\x0cb\n", "c\n"]

    def test_crlf_and_lf_mixed(self):
        assert split_lines("a\r\nb\nc") == ["a\r\n", "b\n", "c"]

    def test_line_starts(self):
        assert line_starts("ab\ncd\n") == [0, 3, 6]


class TestPositionToOffset:
    def test_ascii_columns(self):
        text = "abc\ndef\n"
        assert position_to_offset(text, 0, 1) == 1
        assert position_to_offset(text, 1, 2) == 6

    def test_emoji_counts_as_two_units(self):
        text = "s = '😀x'; t = 9\n"
        # Ordinal in Python: 't' steht bei Index 10. LSP (UTF-16) sieht 11.
        assert text[10] == "t"
        assert position_to_offset(text, 0, 11) == 10

    def test_column_inside_surrogate_pair_clamps(self):
        text = "😀a\n"
        assert position_to_offset(text, 0, 1) == 0
        assert text[position_to_offset(text, 0, 2)] == "a"

    def test_line_past_end_is_none(self):
        assert position_to_offset("a\n", 5, 0) is None

    def test_crlf_columns(self):
        text = "ab\r\ncd\r\n"
        assert position_to_offset(text, 1, 1) == 5


class TestEncoding:
    def test_latin1_roundtrip_is_byte_identical(self, tmp_path):
        path = tmp_path / "legacy.py"
        raw = "# gr\u00fc\u00dfe\nx = 1\n".encode("latin-1")
        path.write_bytes(raw)
        text, encoding = read_source(path)
        assert encoding == "latin-1"
        assert "gr\u00fc\u00dfe" in text
        write_source(path, text, encoding)
        assert path.read_bytes() == raw

    def test_crlf_is_preserved(self, tmp_path):
        path = tmp_path / "win.py"
        raw = b"a = 1\r\nb = 2\r\n"
        path.write_bytes(raw)
        text, encoding = read_source(path)
        write_source(path, text, encoding)
        assert path.read_bytes() == raw

    def test_utf8_bom_is_preserved(self, tmp_path):
        path = tmp_path / "bom.py"
        raw = b"\xef\xbb\xbfx = 1\n"
        path.write_bytes(raw)
        text, encoding = read_source(path)
        assert detect_encoding(raw) == "utf-8-sig"
        write_source(path, text, encoding)
        assert path.read_bytes() == raw

    def test_utf8_with_umlauts(self, tmp_path):
        path = tmp_path / "de.py"
        raw = "# äöü\n".encode()
        path.write_bytes(raw)
        text, encoding = read_source(path)
        assert encoding == "utf-8"
        assert text == "# äöü\n"


class TestApplyWorkspaceEdit:
    """Die LSP-Bruecke schreibt ueber ``_apply_workspace_edit``."""

    @pytest.fixture
    def apply_edit(self):
        from code_intel.lsp.extra.actions import _apply_workspace_edit

        return _apply_workspace_edit

    def _edit(self, path, line, character, end_line, end_character, text):
        uri = f"file://{path}"
        return {
            "changes": {
                uri: [
                    {
                        "range": {
                            "start": {"line": line, "character": character},
                            "end": {"line": end_line, "character": end_character},
                        },
                        "newText": text,
                    }
                ]
            }
        }

    def test_emoji_offset_hits_the_right_character(self, apply_edit, tmp_path):
        path = tmp_path / "emoji.py"
        path.write_text("s = '😀x'; t = 9\n", "utf-8")
        result = apply_edit(self._edit(str(path), 0, 11, 0, 12, "T"))
        assert result[0]["status"] == "ok"
        content = path.read_text("utf-8")
        assert "T = 9" in content
        assert "T= 9" not in content

    def test_crlf_survives_an_edit(self, apply_edit, tmp_path):
        path = tmp_path / "win.py"
        path.write_bytes(b"a = 1\r\nb = 2\r\n")
        result = apply_edit(self._edit(str(path), 1, 0, 1, 1, "B"))
        assert result[0]["status"] == "ok"
        assert path.read_bytes() == b"a = 1\r\nB = 2\r\n"

    def test_latin1_survives_an_edit(self, apply_edit, tmp_path):
        path = tmp_path / "legacy.py"
        path.write_bytes("# gr\u00fc\u00dfe\nx = 1\n".encode("latin-1"))
        result = apply_edit(self._edit(str(path), 1, 4, 1, 5, "2"))
        assert result[0]["status"] == "ok"
        assert path.read_bytes() == "# gr\u00fc\u00dfe\nx = 2\n".encode("latin-1")

    def test_range_past_end_is_an_error_not_a_silent_append(self, apply_edit, tmp_path):
        path = tmp_path / "short.py"
        path.write_text("x = 1\n", "utf-8")
        result = apply_edit(self._edit(str(path), 40, 0, 40, 0, "y = 2\n"))
        assert result[0]["status"].startswith("error")
        assert "out of file" in result[0]["status"]
        assert path.read_text("utf-8") == "x = 1\n"

    def test_symlink_is_refused(self, apply_edit, tmp_path):
        victim = tmp_path / "victim.py"
        victim.write_text("def victim():\n    return 1\n", "utf-8")
        link = tmp_path / "mod.py"
        link.symlink_to(victim)
        result = apply_edit(self._edit(str(link), 1, 4, 1, 5, "2"))
        assert result[0]["status"].startswith("error")
        assert victim.read_text("utf-8") == "def victim():\n    return 1\n"
