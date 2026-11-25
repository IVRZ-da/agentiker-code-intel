"""Zentrale Groessengrenzen fuer Datei- und Scan-Operationen.

Die AST-Werkzeuge lasen Dateien ohne ``st_size``-Pruefung komplett ein. Eine
30-MB-Datei belegte 1,86 GB RSS, weil der Baum zusaetzlich im Speicher liegt;
bei 500 MB stirbt der Hermes-Prozess (Bughunt-Runde 7, R7-08).

Die Grenze ist bewusst grosszuegig: Sie soll generierten/minifizierten Code
abfangen, nicht normale Quelldateien.
"""

from pathlib import Path

#: Dateien darueber werden uebersprungen (5 MB).
MAX_FILE_BYTES = 5 * 1024 * 1024


def is_too_large(path, limit: int = MAX_FILE_BYTES) -> bool:
    """True, wenn *path* groesser als *limit* ist oder sich nicht staten laesst."""
    try:
        return Path(path).stat().st_size > limit
    except OSError:
        return True
