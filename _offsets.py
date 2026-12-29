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
import logging
import os
import re
import stat
import tempfile
import time
from pathlib import Path
from typing import Optional, Tuple

from ._limits import MAX_FILE_BYTES, file_problem
from ._settings import get_setting

#: PEP 263: ``# -*- coding: latin-1 -*-`` in Zeile 1/2.
_CODING_COOKIE = re.compile(rb"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)")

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


def detect_newline_text(text: str) -> str:
    """Dominantes Zeilenende eines Textes (``\\r\\n``, ``\\r`` oder ``\\n``; R54-01).

    Gleiche Regel wie ``_detect_newline`` auf Bytes: CR-only gewinnt nur, wenn
    es beide anderen Stile strikt dominiert; sonst CRLF bei mindestens halb so
    vielen Vorkommen wie LF, sonst LF.
    """
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    if cr and cr > lf and cr >= crlf:
        return "\r"
    return "\r\n" if crlf and crlf >= lf else "\n"


def normalise_newlines(text: str) -> str:
    """Bringt ``\\r\\n`` und ``\\r`` auf ``\\n`` (R54-01)."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def normalise_parser_source(source: bytes) -> bytes:
    """CR-only-Quellen fuer den Parser auf LF bringen (R55-06).

    tree-sitter erhoeht ``start_point``-Zeilen nur an ``\\n``; eine Datei mit
    reinen ``\\r``-Zeilenenden lieferte deshalb fuer jedes Symbol Zeile 1.
    Nur CR-only wird ersetzt — die Byte-Laenge bleibt gleich, Byte-Spannen
    aus dem Baum stimmen also weiter. ``\\r\\n`` zaehlt tree-sitter bereits
    korrekt.
    """
    if b"\r" in source and b"\n" not in source:
        return source.replace(b"\r", b"\n")
    return source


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
        # R10-17: die Position direkt hinter dem letzten Newline ist die leere
        # letzte Zeile — LSP-konform und von Editoren genutzt. split_lines
        # verwirft sie, deshalb hier explizit.
        if line == len(lines) and text.endswith("\n") and character == 0:
            return len(text)
        return None
    offsets = starts if starts is not None else line_starts(text)
    return offsets[line] + _utf16_column_to_index(lines[line], character)


def _cookie_encoding(raw: bytes) -> Optional[str]:
    """R35-W6: deklarierte Kodierung aus einem PEP-263-Cookie (Zeile 1/2).

    R55-02: ``raw.split(b"\\n")`` erkannte eine CR-only-Datei nicht —
    Zeile 1 (leer) und Zeile 2 (``# -*- coding: latin-1 -*-``) waren ein
    einziger Chunk. ``splitlines`` trennt an ``\\r``, ``\\n`` und ``\\r\\n``.
    """
    for line in raw.splitlines()[:2]:
        match = _CODING_COOKIE.match(line)
        if not match:
            continue
        name = match.group(1).decode("ascii", "ignore").strip()
        try:
            codec = codecs.lookup(name)
        except LookupError:
            return None
        try:
            raw.decode(codec.name)
        except UnicodeDecodeError:
            return None  # Cookie passt nicht zum Inhalt — nicht raten
        # Stabiler Name: latin-1/iso8859-1 sind derselbe Codec, die Antworten
        # nannten bisher "latin-1" (Tests und Payloads verlassen sich darauf).
        if codec.name == "iso8859-1":
            return "latin-1"
        return codec.name
    return None


def detect_encoding(raw: bytes) -> str:
    """Encoding einer Datei bestimmen, ohne sie zu veraendern."""
    for bom, encoding in (
        (codecs.BOM_UTF8, "utf-8-sig"),
        # R10-A10: "utf-32"/"utf-16" statt "-le"/"-be". Die LE/BE-Codecs lassen
        # das BOM als U+FEFF im Text stehen; ein Edit in Zeile 0 schob es dann
        # in die Dateimitte. Die Basis-Codecs entfernen es beim Lesen und
        # setzen es beim Schreiben wieder davor.
        (codecs.BOM_UTF32_LE, "utf-32"),
        (codecs.BOM_UTF32_BE, "utf-32"),
        (codecs.BOM_UTF16_LE, "utf-16"),
        (codecs.BOM_UTF16_BE, "utf-16"),
    ):
        if raw.startswith(bom):
            return encoding
    # R35-W6: Vor der Byte-Heuristik fragen. Eine ASCII-only Datei mit
    # "# -*- coding: latin-1 -*-" galt sonst als utf-8; move schrieb dann
    # UTF-8-Bytes hinein, Python las laut Cookie latin-1 -> Mojibake.
    cookie = _cookie_encoding(raw)
    if cookie:
        return cookie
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

    R33-C1a: ``read_bytes()`` blockiert unbegrenzt, wenn *path* eine FIFO oder
    ein Device ist. Dies ist der zentrale Lesehelfer aller Edit- und
    LSP-Pfade — der Guard gehoert hierher, nicht an die 18 Aufrufstellen.
    """
    target = Path(path)
    problem = file_problem(target)
    if problem == "not_regular":
        raise OSError(f"not a regular file: {target}")
    if problem == "too_large":
        raise OSError(f"file exceeds MAX_FILE_BYTES ({MAX_FILE_BYTES}): {target}")
    raw = target.read_bytes()
    encoding = detect_encoding(raw)
    text = raw.decode(encoding)
    if encoding.startswith("utf-16") or encoding.startswith("utf-32"):
        # Diese Codecs liefern keinen BOM im Text, Zeilenenden sind schon roh.
        return text, encoding
    return text, encoding


class EditEncodingError(ValueError):
    """R35-W4: Datei-Kodierung, in der byteweise Schnitte die Datei zerstoeren."""


#: Codecs, deren Zeichenbreite vom BOM abhaengt. ``'a'.encode('utf-16')`` liefert
#: jedes Mal ein BOM (4 Byte), ``'ab'.encode('utf-16')`` auch — die Byte-Offsets
#: einer Datei sind damit nicht als Summe der Einzelkodierungen berechenbar.
#: Alle ast-edit-Ops rechnen aber genau so (``ast_edit_tools/base.py:_prepare_parse``)
#: und schneiden danach in ``source_bytes``: bei UTF-16 kam 94 -> 12 Byte heraus,
#: mit ``status: ok``.
_EDIT_UNSAFE_CODECS = ("utf-16", "utf-32")


def check_edit_encoding(encoding: str) -> Optional[str]:
    """Fehlertext, wenn *encoding* fuer byteweise Edits unbrauchbar ist (R35-W4)."""
    if encoding and encoding.replace("_", "-").lower().startswith(_EDIT_UNSAFE_CODECS):
        return (
            f"Editing {encoding} files is not supported: byte offsets depend on the "
            f"BOM, so a byte-level patch would corrupt the file. Convert the file to "
            f"UTF-8 first."
        )
    return None


def write_source(path, text: str, encoding: str = "utf-8", *, backup: bool = False,
                 allow_symlink: bool = False):
    """Schreibt *text* atomar mit *encoding* und unveraenderten Zeilenenden.

    Atomar heisst: temporaere Datei im Zielverzeichnis, ``fsync``, dann
    ``os.replace``. Vorher schrieb ``open(..., "w")`` direkt in die Datei — ein
    Abbruch (Timeout, Kill, voller Datentraeger) liess eine halb geschriebene
    Quelle zurueck (R9B-05).

    ``backup=True`` legt vorher eine Kopie unter
    ``~/.hermes/cache/scratch/code_intel_backups`` ab (per
    ``CODE_INTEL_BACKUP_DIR`` umlenkbar) und gibt deren Pfad zurueck. Bewusst
    nicht neben der Datei: ``.bak``-Dateien im Repo landen sonst im Commit.
    """
    target = Path(path)
    # R39-P2-03: ein Volltext-Edit kann das U+FEFF mitschicken, das der LSP-Server
    # aus dem didOpen-Text kennt. ``utf-8-sig`` stellt beim Kodieren selbst ein BOM
    # voran — ohne diesen Abzug steht es doppelt in der Datei. Bisher nur in
    # ``lsp/bridge/server.py`` gefixt (R10-5), der zweite Apply-Pfad schrieb doppelt.
    if encoding.replace("_", "-").lower() in ("utf-8-sig", "utf8-sig") and text.startswith("\ufeff"):
        text = text[1:]

    # R39-P2-06: der Schreibpfad hatte keinen Dateiart-Guard. `read_bytes()` auf
    # einem FIFO blockiert ohne Schreiber unbegrenzt; `read_source` prueft
    # `file_problem()`, `write_source` nicht.
    if target.exists() and not target.is_file():
        raise OSError(
            f"{target} is not a regular file — refusing to write "
            f"(read_source rejects it for the same reason)"
        )
    data = text.encode(encoding)

    # R39-P2-07: os.replace ersetzt den Symlink selbst, nicht sein Ziel — der Link
    # verschwindet und das Ziel behaelt den alten Inhalt. Die LSP-Pfade pruefen das
    # seit R8-07, die Refactor-Pfade nicht. Default: ablehnen.
    if not allow_symlink:
        from ._write_guard import reject_symlink_target
        _denied = reject_symlink_target(target)
        if _denied:
            raise OSError(_denied)

    try:
        existing: Optional[bytes] = target.read_bytes()
    except OSError:
        existing = None

    if existing == data:
        return None  # nichts zu tun — kein Schreiben, kein Backup

    backup_path = backup_file(target, existing) if (backup and existing is not None) else None

    mode = 0o644
    if target.exists():
        try:
            mode = stat.S_IMODE(target.stat().st_mode)
        except OSError:
            pass
    else:
        # R39-P3-05: 0o644 stand hart und umging die umask — eine Datei unter
        # umask 077 wurde world-readable.
        _umask = os.umask(0)
        os.umask(_umask)
        mode = 0o666 & ~_umask

    # R39-P3-06: os.replace bricht Hardlinks; der andere Name behaelt den alten
    # Inhalt. Sichtbar machen statt still divergieren lassen.
    try:
        if target.exists() and target.stat().st_nlink > 1:
            logging.getLogger("agentiker_code_intel").warning(
                "code_intel: %s has %d hard links — write replaces the inode, "
                "the other names keep the old content",
                target, target.stat().st_nlink,
            )
    except OSError:
        pass

    handle_fd, tmp_name = tempfile.mkstemp(
        dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(handle_fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return backup_path if backup_path else None


def backup_file(path, data: Optional[bytes] = None) -> Optional[str]:
    """Kopie von *path* unter ``code_intel_backups`` ablegen; Pfad zurueckgeben."""
    try:
        target = Path(path)
        payload = data if data is not None else target.read_bytes()
        root = Path(
            get_setting("backup_dir")
            or (Path.home() / ".hermes" / "cache" / "scratch" / "code_intel_backups")
        )
        root.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest = root / f"{stamp}-{target.name}"
        counter = 1
        while dest.exists():
            dest = root / f"{stamp}-{counter}-{target.name}"
            counter += 1
        dest.write_bytes(payload)
        return str(dest)
    except (OSError, ValueError, TypeError) as exc:
        # R35-W10: ein fehlgeschlagenes Backup war stumm — `write_source` liest
        # `None` als "kein Backup noetig" und schrieb trotzdem. Der Schreibvorgang
        # bleibt erlaubt (ein Backup ist eine Zusatzsicherung), aber er ist jetzt
        # sichtbar statt unsichtbar. ValueError/TypeError: ein kaputter backup_dir-
        # Wert (z. B. NUL) darf den Refactoring-Aufruf nicht abbrechen.
        logging.getLogger("agentiker_code_intel").warning(
            "code_intel: backup of %s failed (%s) — the write continues without a backup",
            path, exc,
        )
        return None
