"""Parse-/Compile-Nachlauf fuer alle Schreibpfade (Bughunt-Runde 43, R43-P2-11).

Warum dieses Modul existiert
----------------------------
``code_replace_body`` prueft seit R19-05 vor dem Schreiben, ob das Ergebnis noch
parst. Die drei ast-grep-Schreibpfade taten das nicht: ``code_refactor``,
``code_migration`` und ``code_batch_refactor`` schrieben ein Rewrite-Ergebnis
unbesehen und meldeten ``status ok``. Gemessen in R43: das Rewrite
``return $A +`` erzeugte drei Dateien mit ``return x + 1 +``, ``compile()`` warf
``SyntaxError``, der Payload sagte ``errors 0``. Ein Agent hat damit keinen
Hinweis, dass er gerade Code zerlegt hat.

Diese Pruefung sitzt deshalb an einer Stelle und wird von allen Schreibpfaden
benutzt. Sie ist bewusst eine *Plausibilitaets*pruefung: fehlt der Parser
(unbekannte Sprache, tree-sitter nicht installiert), blockiert sie nicht.

Python laeuft ueber ``compile()``, nicht ``ast.parse``: ``return`` ausserhalb
einer Funktion ist grammatisch erlaubt, aber nicht kompilierbar (R42-P2-02).
Alle anderen Sprachen pruefen die Fehlerknoten des tree-sitter-Baums.
"""

from __future__ import annotations

from typing import Optional


def _first_error_node(node):
    """Erster ERROR-/MISSING-Knoten unter ``node`` (oder ``None``)."""
    if node.type == "ERROR" or node.is_missing:
        return node
    for child in node.children:
        if child.has_error or child.is_missing:
            found = _first_error_node(child)
            if found is not None:
                return found
    return None


def _problem_for(content: bytes, path: str, lang_key: str) -> Optional[str]:
    """Parse-/Compile-Fehler fuer eine bereits bestimmte Sprache."""
    import warnings

    from .code_tools import _get_language, _get_parser

    if lang_key == "python":
        try:
            # R26-16: Dateien mit UTF-8-BOM scheiterten an ``U+FEFF``.
            # R32-B1: eine latin-1-Datei wurde hart als UTF-8 gelesen; aus
            # ``groesse`` wurde ein Ersatzzeichen-Paar und der Edit scheiterte.
            try:
                text = content.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = content.decode("latin-1")
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                compile(text, str(path or "<write_gate>"), "exec")
        except SyntaxError as exc:
            return f"SyntaxError at line {exc.lineno}: {exc.msg}"
        except ValueError as exc:  # z. B. Nullbytes im Quelltext
            return f"SyntaxError: {exc}"
        return None

    parser = _get_parser(lang_key)
    if parser is None or _get_language(lang_key) is None:
        return None
    # R54-01: tree-sitter trennt Zeilen nur an \n — CR-only-Quellen wuerden
    # sonst als fehlerhaft abgelehnt, obwohl der Edit korrekt ist.
    _parse_bytes = content.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    tree = parser.parse(_parse_bytes)
    if not tree.root_node.has_error:
        return None
    node = _first_error_node(tree.root_node)
    line = (node.start_point[0] + 1) if node is not None else 1
    return f"parse error near line {line}"


def syntax_problem(
    content: bytes,
    path: str,
    language: Optional[str] = None,
    original: Optional[bytes] = None,
) -> Optional[str]:
    """Parse-Fehler im Ergebnis, ``None`` wenn sauber.

    Args:
        content: die Bytes, die geschrieben werden sollen.
        path: Zielpfad — bestimmt die Sprache, wenn ``language`` fehlt.
        language: explizite Sprachangabe des Aufrufers (optional).
        original: Bytes vor dem Edit. Ist das Original schon fehlerhaft, wird
            nichts blockiert (R44-10) — sonst ist der Reparaturpfad genau dort
            zu, wo der Agent ihn braucht.

    Returns:
        Fehlertext (einzeilig, ohne Zeilenumbruch) oder ``None``.
    """
    from .code_tools import detect_language

    lang_key = detect_language(path, language)
    if not lang_key:
        return None

    if original is not None and _problem_for(original, path, lang_key) is not None:
        return None

    return _problem_for(content, path, lang_key)


def gate_skipped_reason(
    original: Optional[bytes],
    path: str,
    language: Optional[str] = None,
) -> Optional[str]:
    """Grund, warum das Gate nichts geprueft hat — sonst ``None`` (R45-B-02).

    ``syntax_problem`` gibt bei unparsbarem Original bewusst ``None`` zurueck,
    damit der Reparaturpfad offen bleibt. Der Preis war, dass ein Rewrite in einer
    kaputten Datei **jede** Verschlechterung durchbrachte, ohne dass die Antwort
    es erwaehnte. Diese Funktion liefert den Vorbehalt als Text, den die
    Aufrufer in ihren Payload legen.
    """
    if original is None:
        return None
    from .code_tools import detect_language

    lang_key = detect_language(path, language)
    if not lang_key:
        return None
    problem = _problem_for(original, path, lang_key)
    if problem is None:
        return None
    return (
        f"original did not parse ({problem}) — the result was written without a "
        "syntax comparison"
    )


def encode_for_gate(text: str, encoding: str) -> Optional[bytes]:
    """Kodiert den Kandidaten fuer die Pruefung — ``None``, wenn das Zeichen fehlt."""
    try:
        return text.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return None


__all__ = ["syntax_problem", "gate_skipped_reason", "encode_for_gate"]
