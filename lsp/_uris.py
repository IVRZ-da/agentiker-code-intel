"""URI-Hilfen fuer den LSP-Apply-Pfad.

R39-P2-05: ``uri[7:]`` reicht nicht — LSP-Clients kodieren Sonderzeichen
(Leerzeichen, ``#``, ``%``, Umlaute) prozent-kodiert. Ohne ``unquote`` schlaegt
jeder Apply auf solchen Pfaden mit ``No such file or directory`` fehl.
"""
from __future__ import annotations

from urllib.parse import unquote

__all__ = ["uri_to_path"]


def uri_to_path(uri: str) -> str:
    """``file://``-URI in einen lokalen Pfad umsetzen, inkl. Prozent-Dekodierung."""
    if not uri:
        return ""
    raw = uri
    if raw.startswith("file://"):
        raw = raw[7:]
        # file://localhost/pfad -> /pfad ; file:///pfad bleibt /pfad
        if raw.startswith("localhost/"):
            raw = raw[len("localhost"):]
        elif raw and not raw.startswith("/"):
            # file://server/share/... — UNC-Form, unveraendert weiterreichen
            pass
    return unquote(raw)
