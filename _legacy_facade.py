"""_legacy_facade.py — gemeinsame Vor- und Nachbehandlung fuer die Legacy-Tools.

Drei Befunde aus Runde 45 haben dieselbe Wurzel: jedes Legacy-Tool ruft seine
Implementierung direkt mit ``args.get("path", "")`` auf und baut seinen Payload
selbst. Statt 42 Handler einzeln anzufassen, haengt diese Fassade an der
Registrierung (``__init__._register_ast_tools``) und im Dispatcher
(``namespaces._run``):

* R45-C-10 — ``path=""`` wurde zu ``Path("").resolve()`` (= Arbeitsverzeichnis);
  ein Aufruf ohne Ziel scannte bis zu 147 Dateien.
* R45-C-06 — unlesbare Datei (``chmod 000``), FIFO oder Socket liefen in den
  Handler und kamen als ``status: ok`` mit falschem Grund zurueck ("no document
  symbols returned", "could not identify call sites").
* R45-C-05 — ``would_write`` war je Op ``str``, ``None`` oder ``bool``.

Bewusst **nicht** hier: der Deckel-Guard (R45-C-03). ``max_count=0`` heisst in
den Legacy-Tools "keine Ergebnisse", nicht "unbegrenzt"; das umzudeuten waere
eine Verhaltensaenderung an 42 Tools und braucht eigene Messungen je Tool.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Optional

from ._limits import cap_output

_WOULD_WRITE_CONTENT = 4000

_EMPTY_PATH_HINT = "Nenne eine Datei oder ein Verzeichnis (path=.)."

#: R48-C-03: Deckel-Argumente der Legacy-Tools. ``0`` heisst in den
#: Dispatcher-Ops "unbegrenzt" (Schema-Vertrag) und wird hier auf einen Wert
#: abgebildet, den die alten Slices verstehen. Ohne das lieferten 42 Tools bei
#: ``max_count=0`` "0 Ergebnisse" und behaupteten damit, es gäbe nichts.
_LIMIT_ARGS = ("max_count", "max_files")
_UNLIMITED = 1_000_000


def expand_limits(payload: Any) -> Any:
    """Bildet ``max_count=0`` / ``max_files=0`` auf "unbegrenzt" ab."""
    if not isinstance(payload, dict):
        return payload
    if not any(payload.get(k) == 0 for k in _LIMIT_ARGS):
        return payload
    out = dict(payload)
    for key in _LIMIT_ARGS:
        if out.get(key) == 0:
            out[key] = _UNLIMITED
    return out


def _error(message: str, hint: Optional[str] = None) -> str:
    payload: dict = {"status": "error", "error": message}
    if hint:
        payload["hint"] = hint
    return json.dumps(payload, ensure_ascii=False)


def path_problem(name: str, raw: Any) -> Optional[str]:
    """Fehlertext, wenn *raw* als Ziel unbrauchbar ist — sonst ``None``.

    Nur *regulaere Dateien* werden geprueft: ein Verzeichnis ist ein legitimes
    Ziel vieler Ops, und ein Pfad, den der Handler selbst aufloest (relativ,
    Tilde), bleibt ihm ueberlassen.
    """
    if raw is None or not isinstance(raw, str):
        return None
    if not raw.strip():
        return _error(f"{name}: path='' ist kein Ziel.", hint=_EMPTY_PATH_HINT)
    target = Path(raw).expanduser()
    try:
        exists = target.exists()
        if not exists:
            return None
        if target.is_symlink():
            # R46-B-06: ein Symlink auf ein Verzeichnis kam als
            # "Unsupported language"/"Could not auto-detect language" zurueck —
            # die Tools haben den Link als Datei behandelt.
            if target.is_dir():
                return _error(
                    f"{name}: {raw} is a symlink to a directory, not a file."
                )
        if target.is_dir():
            return None
    except OSError:
        return None
    from ._limits import file_problem

    problem = file_problem(str(target))
    if problem == "not_regular":
        return _error(
            f"{name}: {raw} is not a regular file (FIFO, socket or device). "
            "Nothing was read — this is NOT an empty file."
        )
    if problem == "unreadable":
        return _error(
            f"{name}: cannot read {raw} — unreadable or permission denied. "
            "This is NOT an empty/unanalysable file."
        )
    return None


def _arg_path(args: Any, kw: dict) -> Any:
    if isinstance(args, dict) and "path" in args:
        return args["path"]
    return kw.get("path")


_ALLOWED_FMT = frozenset(
    {
        "json", "data", "machine", "raw", "structured",
        "panel", "rich", "text", "human", "pretty",
        "true", "false", "1", "0", "yes", "no", "on", "off",
    }
)


def _schema_fmt_enum(schema: Any) -> set[str]:
    """Enum-Werte des eigenen ``fmt``-Parameters aus dem Tool-Schema.

    R52-06: ``code_export`` deklariert ``fmt: json|markdown|summary`` — die
    Fassade prueft aber jeden ``fmt`` gegen die Ausgabe-Modus-Aliase und lehnte
    die tool-eigenen Werte ab. Das Schema-Enum ist deshalb Teil der erlaubten
    Werte.
    """
    if not isinstance(schema, dict):
        return set()
    params = schema.get("parameters")
    props = params.get("properties") if isinstance(params, dict) else None
    spec = props.get("fmt") if isinstance(props, dict) else None
    enum = spec.get("enum") if isinstance(spec, dict) else None
    if not isinstance(enum, (list, tuple)):
        return set()
    return {str(value).strip().lower() for value in enum if value is not None}


def unsupported_fmt(
    args: Any = None, kw: Any = None, schema: Any = None
) -> Optional[str]:
    """R49-C-14: ``fmt=bogus`` wurde im Legacy-Pfad still auf ``json`` gemappt.

    ``_fmt.normalize_mode`` faellt bei unbekannten Werten ohne Fehler auf
    ``json`` zurueck — der Aufrufer bekam also eine Antwort in einem Format,
    das er nie angefordert hat. Im Namespace-Pfad deckt das Schema-Enum den
    Fall ab, hier fehlte er.

    R52-06: erlaubt sind zusaetzlich die Enum-Werte des Tool-Schemas (z. B.
    ``code_export: markdown|summary``). ``fmt`` neben dem args-Dict (kwargs)
    wird genauso geprueft wie das Dict-Feld.
    """
    values: list[Any] = []
    if isinstance(args, dict) and "fmt" in args:
        values.append(args.get("fmt"))
    if isinstance(kw, dict) and "fmt" in kw:
        values.append(kw.get("fmt"))
    if not values:
        source = args if isinstance(args, dict) else kw
        if isinstance(source, dict) and "fmt" in source:
            values.append(source.get("fmt"))
    allowed = _ALLOWED_FMT | _schema_fmt_enum(schema)
    for value in values:
        if value is None or value == "":
            continue
        if str(value).strip().lower() in allowed:
            continue
        return json.dumps(
            {
                "status": "error",
                "error": (
                    f"unsupported fmt={value!r}; expected one of "
                    "json, panel (aliases: data/machine/raw/structured, "
                    "rich/text/human/pretty, true/false)"
                ),
            },
            ensure_ascii=False,
        )
    return None


def normalise_payload(text: Any) -> Any:
    """Vereinheitlicht ``would_write`` in einer JSON-Antwort (R45-C-05).

    ``str`` (der komplette Dateiinhalt) wird zu ``True`` plus
    ``would_write_content``; ``None`` (Vorschau nicht berechnet) wird zu ``True``
    mit ``would_write_note`` — ``False`` waere gelogen, denn geschrieben wuerde.
    """
    if not isinstance(text, str) or not text.lstrip().startswith("{"):
        return text
    try:
        payload = json.loads(text)
    except ValueError:
        return text
    if not isinstance(payload, dict):
        return text
    changed = False
    # R49-C-11: 13 Legacy-Ops lieferten gar kein `status`-Feld — der Agent
    # konnte "ok" nicht von "kaputt" unterscheiden. Fehlt `status` und ist
    # auch kein `error` da, ist die Antwort ein Erfolg.
    if "status" not in payload and "error" not in payload:
        payload["status"] = "ok"
        changed = True
    if "would_write" not in payload:
        return json.dumps(payload, ensure_ascii=False) if changed else text
    value = payload["would_write"]
    if isinstance(value, str):
        payload["would_write"] = True
        payload["would_write_content"] = value[:_WOULD_WRITE_CONTENT]
        if len(value) > _WOULD_WRITE_CONTENT:
            payload["would_write_content_truncated"] = True
            payload["would_write_note"] = (
                f"content truncated to {_WOULD_WRITE_CONTENT} chars"
            )
        changed = True
    elif value is None:
        payload["would_write"] = True
        payload["would_write_note"] = "content not included in the dry-run payload"
        changed = True
    if not changed:
        return text
    return json.dumps(payload, ensure_ascii=False)


def legacy_facade(schema: dict, handler: Callable) -> Callable:
    """Ummantelt *handler* mit der Pfadpruefung und der Payload-Normalisierung."""
    name = str((schema or {}).get("name") or "code_tool")
    if getattr(handler, "_legacy_facade", False):
        return handler

    def _wrapped(args: Any = None, **kw: Any) -> Any:
        # R52-07: der Namespace-Dispatcher kappt selbst (mit op-eigenem
        # max_items/max_tokens). Eine zweite Kappung hier wuerde `truncated`
        # auf die Zwischenlaenge stutzen. `_skip_cap` wird deshalb vor dem
        # Handler entfernt und dieser Pfad gibt die Antwort ungekappt weiter.
        skip_cap = bool(kw.pop("_skip_cap", False))
        problem = path_problem(name, _arg_path(args, kw))
        if problem is not None:
            return problem
        fmt_problem = unsupported_fmt(args, kw, schema)
        if fmt_problem is not None:
            return fmt_problem
        if args is not None:
            args = expand_limits(args)
        elif kw:
            kw = expand_limits(kw)
        if args is None:
            out = handler(**kw)
        else:
            out = handler(args, **kw)
        # R52-07: Handler liefern vereinzelt ein Dict statt JSON-Text — vor
        # der Kappung serialisieren, sonst ist es nicht schrumpfbar.
        if isinstance(out, dict):
            out = json.dumps(out, ensure_ascii=False)
        # R49-C-12: der Namespace-Pfad deckelt jede Antwort auf 8 KB, der
        # Legacy-Pfad lieferte bis 186 KB am Stueck. `cap_output` schrumpft
        # JSON-Strukturen (statt sie zu ersetzen) und setzt `truncated`.
        out = normalise_payload(out)
        if skip_cap:
            return out
        return cap_output(out)

    _wrapped.__name__ = getattr(handler, "__name__", "legacy_wrapped")
    _wrapped.__doc__ = getattr(handler, "__doc__", None)
    _wrapped._legacy_facade = True  # type: ignore[attr-defined]
    return _wrapped


__all__ = ["path_problem", "normalise_payload", "legacy_facade", "unsupported_fmt"]
