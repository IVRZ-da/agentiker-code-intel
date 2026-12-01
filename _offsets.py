"""Zeilen-/Spalten-Umrechnung und kodierungserhaltendes Lesen/Schreiben.

Zwei Befunde aus Bughunt Runde 9 hatten dieselbe Wurzel: die Schreibpfade
rechneten mit ``content.splitlines()`` und rohen Spalten und schrieben immer
UTF-8.

* **R8-06 / R9-08b** — LSP-Spalten sind **UTF-16-Code-Units**, nicht Zeichen.
  Ein Emoji oder ein Zeichen ausserhalb der BMP verschiebt jede Spalte danach;
  ein Edit landet dann auf der falschen Stelle — mit ``status: ok``.
  ``formfeed``/``\x0b``/``\u2028`` zerlegen zusaetzlich die Zeile, weil
  ``str.splitlines()`` an mehr Zeichen trennt als ``\\n``.
* **R9B-02** — ``open(..., "w")`` ohne ``newline=""`` uebersetzt ``\\n`` und
  macht aus einer CRLF-Datei eine LF-Datei.
* **R9B-03** — ``errors="replace"`` beim Lesen plus UTF-8 beim Schreiben
  transkodiert latin-1-Dateien still.

Alle drei sind hier zentral geloest, damit die Handler nur noch
``read_source``/``write_source`` und :func:`position_to_offset` benutzen.
"""

from __future__ import annotations

import codecs
from pathlib import Path
from typing import Optional, Tuple

#: Nur dieses Zeichen trennt fuer LSP eine Zeile.
_LINE_BREAKS = ("\r\n", "\r", "\n")


def split_lines(text: str) -> list[str]:
    """Zerlegt *text* in Zeilen — nur an echten Zeilenenden (nicht ``\\x0c``)."""
    lines: list[str] = []
    start = 0
    i = 0
    length = len(text)
    while i < length:
        char = text[i]
        if char == "\n":
            lines.append(text[start : i + 1])
            start = i + 1
        elif char == "\r":
            if i + 1 < length and text[i + 1] == "\n":
                lines.append(text[start : i + 2])
                start = i + 2
                i += 1
            else:
                lines.append(text[start : i + 1])
                start = i + 1
        i += 1
    if start < length:
        lines.append(text[start:])
    return lines


def line_starts(text: str) -> list[int]:
    """Zeichen-Offsets der Zeilenanfaenge (Index *n* = Zeile *n*)."""
    starts = [0]
    for line in split_lines(text):
        starts.append(starts[-1] + len(line))
    return starts


def _utf16_column_to_index(line_text: str, utf16_column: int) -> int:
    """Rechnet eine LSP-Spalte (UTF-16-Code-Units) in einen Zeichenindex um."""
    if utf16_column <= 0:
        return 0
    units = 0
    for index, char in enumerate(line_text):
        if units >= utf16_column:
            return index
        units += 2 if ord(char) > 0xFFFF else 1
        if units > utf16_column:
            # Spalte zeigt mitten in ein Surrogatpaar: auf das Zeichen davor.
            return index
    return len(line_text)


def position_to_offset(
    text: str, line: int, character: int = 0, *, starts: Optional[list[int]] = None
) -> Optional[int]:
    """Offset fuer ``(line, character)`` — ``0``-basiert, LSP-konform.

    ``None``, wenn die Zeile hinter dem Dateiende liegt. Frueher lieferte die
    Umrechnung dann still ``len(content)`` — der Edit landete am Dateiende
    statt einen Fehler zu erzeugen (R9B-07).
    """
    if line < 0 or character < 0:
        return None
    lines = split_lines(text)
    if line >= len(lines):
        return None
    offsets = starts if starts is not None else line_starts(text)
    return offsets[line] + _utf16_column_to_index(lines[line], character)


def detect_encoding(raw: bytes) -> str:
    """Encoding einer Datei bestimmen, ohne sie zu veraendern."""
    for bom, encoding in (
        (codecs.BOM_UTF8, "utf-8-sig"),
        (codecs.BOM_UTF32_LE, "utf-32-le"),
        (codecs.BOM_UTF32_BE, "utf-32-be"),
        (codecs.BOM_UTF16_LE, "utf-16-le"),
        (codecs.BOM_UTF16_BE, "utf-16-be"),
    ):
        if raw.startswith(bom):
            return encoding
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return "latin-1"
    return "utf-8"


def read_source(path) -> Tuple[str, str]:
    """Liest *path* und gibt ``(text, encoding)`` zurueck — Zeilenenden bleiben.

    ``newline=""`` ist entscheidend: sonst wandelt Python CRLF beim Lesen in
    ``\\n`` und der naechste Write macht die Datei still zu einer LF-Datei
    (R9B-02).
    """
    raw = Path(path).read_bytes()
    encoding = detect_encoding(raw)
    text = raw.decode(encoding)
    if encoding.startswith("utf-16") or encoding.startswith("utf-32"):
        # Diese Codecs liefern keinen BOM im Text, Zeilenenden sind schon roh.
        return text, encoding
    return text, encoding


def write_source(path, text: str, encoding: str = "utf-8") -> None:
    """Schreibt *text* mit *encoding* und unveraenderten Zeilenenden."""
    data = text.encode(encoding)
    Path(path).write_bytes(data)
