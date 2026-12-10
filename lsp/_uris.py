"""URI-Hilfen fuer den LSP-Pfad — beide Richtungen an einer Stelle.

R39-P2-05: ``uri[7:]`` reicht nicht — LSP-Clients kodieren Sonderzeichen
(Leerzeichen, ``#``, ``%``, Umlaute) prozent-kodiert. Ohne ``unquote`` schlaegt
jeder Apply auf solchen Pfaden mit ``No such file or directory`` fehl.

R41-B3/F7: die **Erzeugung** war unkodiert (``f"file://{pfad}"`` an 36 Stellen),
und es gab zwei Dekoder (``LSPBridge._uri_to_path`` und diese Datei), die bei
``file://localhost/…`` und Windows-Laufwerken auseinanderliefen. Beides laeuft
jetzt hier zusammen: ``path_to_uri`` kodiert, ``uri_to_path`` dekodiert, die
Bridge delegiert.
"""
from __future__ import annotations

import os
from urllib.parse import quote, unquote

__all__ = ["uri_to_path", "path_to_uri"]


def path_to_uri(path: object) -> str:
    """Lokalen Pfad in eine prozent-kodierte ``file://``-URI umsetzen (R41-B3).

    ``quote(safe="/:")`` laesst Pfadtrenner und Laufwerksdoppelpunkt stehen und
    kodiert Leerzeichen, ``#``, ``%`` und Umlaute. Fuer reine ASCII-Pfade ohne
    Sonderzeichen ist das Ergebnis identisch mit dem alten ``f"file://{pfad}"``.
    """
    raw = str(path)
    if os.sep != "/":
        raw = raw.replace(os.sep, "/")
    if raw.startswith("//"):
        # UNC: //server/share -> file://server/share
        return "file:" + quote(raw, safe="/:")
    if not raw.startswith("/"):
        raw = "/" + raw          # C:/x -> /C:/x
    return "file://" + quote(raw, safe="/:")


def uri_to_path(uri: str) -> str:
    """``file://``-URI in einen lokalen Pfad umsetzen, inkl. Prozent-Dekodierung.

    Behandelt die Formen, die real vorkommen: ``file:///pfad``,
    ``file://localhost/pfad``, ``file:///C:/x`` (Laufwerk ohne fuehrendes Slash)
    und ``file://server/share`` (UNC bleibt ``server/share``).
    """
    if not uri:
        return ""
    if not uri.startswith("file://"):
        return uri
    raw = uri[7:]
    if raw.startswith("localhost/"):
        raw = raw[len("localhost"):]
    raw = unquote(raw)
    # file:///C:/x -> C:/x
    if raw.startswith("/") and len(raw) > 2 and raw[2] == ":":
        return raw[1:]
    # file://C:/x (Windows ohne fuehrendes Slash) bleibt wie es ist
    if len(raw) > 1 and raw[1] == ":":
        return raw
    # R42-P3-A11: ``file://server/share/x`` ist UNC. Ohne das ``//`` wurde
    # daraus ein relativer Pfad — die Gegenrichtung zu ``path_to_uri``.
    if raw and not raw.startswith("/"):
        return "//" + raw
    return raw
