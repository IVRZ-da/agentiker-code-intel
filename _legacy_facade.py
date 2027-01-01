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


def path_problem(
    name: str, raw: Any, allow_dir_symlink: bool = False
) -> Optional[str]:
    """Fehlertext, wenn *raw* als Ziel unbrauchbar ist — sonst ``None``.

    Nur *regulaere Dateien* werden geprueft: ein Verzeichnis ist ein legitimes
    Ziel vieler Ops, und ein Pfad, den der Handler selbst aufloest (relativ,
    Tilde), bleibt ihm ueberlassen. R53-19: ein Symlink auf ein Verzeichnis
    wird nur fuer Datei-Ops abgelehnt; Directory-Scan-Ops duerfen ihn scannen.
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
        if target.is_symlink() and target.is_dir():
            # R46-B-06: ein Symlink auf ein Verzeichnis kam als
            # "Unsupported language"/"Could not auto-detect language" zurueck —
            # die Tools haben den Link als Datei behandelt. R53-19: fuer
            # Directory-Scan-Ops ist das Verzeichnis ein gueltiges Ziel.
            if allow_dir_symlink:
                return None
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


#: Hinweise in der ``path``-Beschreibung, dass eine Op Verzeichnisse scannt.
_DIR_PATH_HINTS = (
    "directory", "verzeichnis", "project", "projekt", "repository",
    "repo root", "ordner",
)


def schema_accepts_directory(schema: Any) -> bool:
    """R53-19: True, wenn die Op laut Schema ein Verzeichnis als Ziel kennt.

    Directory-Scan-Ops (search, overview, duplicates, export, metrics, …)
    duerfen auch einen Symlink auf ein Verzeichnis bekommen; Datei-Ops (capsule,
    definition, …) lehnen ihn weiter explizit ab.
    """
    params = (schema or {}).get("parameters") if isinstance(schema, dict) else None
    props = params.get("properties") if isinstance(params, dict) else None
    if not isinstance(props, dict):
        return False
    if any(key in props for key in ("max_files", "directory", "file_glob")):
        return True
    spec = props.get("path")
    if isinstance(spec, dict):
        desc = str(spec.get("description", "")).lower()
        if any(hint in desc for hint in _DIR_PATH_HINTS):
            return True
    return False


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


def _schema_prop_enum(schema: Any, key: str) -> set[str]:
    """Enum-Werte des Parameters *key* aus dem Tool-Schema (lower-case)."""
    if not isinstance(schema, dict):
        return set()
    params = schema.get("parameters")
    props = params.get("properties") if isinstance(params, dict) else None
    spec = props.get(key) if isinstance(props, dict) else None
    enum = spec.get("enum") if isinstance(spec, dict) else None
    if not isinstance(enum, (list, tuple)):
        return set()
    return {str(value).strip().lower() for value in enum if value is not None}


def _schema_fmt_enum(schema: Any) -> set[str]:
    """Enum-Werte des eigenen ``fmt``-Parameters aus dem Tool-Schema.

    R52-06: ``code_export`` deklariert ``fmt: json|markdown|summary`` — die
    Fassade prueft aber jeden ``fmt`` gegen die Ausgabe-Modus-Aliase und lehnte
    die tool-eigenen Werte ab. Das Schema-Enum ist deshalb Teil der erlaubten
    Werte.
    """
    return _schema_prop_enum(schema, "fmt")


def _param_values(args: Any, kw: Any, key: str) -> list[Any]:
    values: list[Any] = []
    if isinstance(args, dict) and key in args:
        values.append(args.get(key))
    if isinstance(kw, dict) and key in kw:
        values.append(kw.get(key))
    if not values:
        source = args if isinstance(args, dict) else kw
        if isinstance(source, dict) and key in source:
            values.append(source.get(key))
    return values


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
    R53-12: ``format=`` wird genauso validiert (Ausgabemodus-Alias oder ein
    vom Op-Schema deklarierter Wert) statt still ignoriert.
    """
    checks = (
        ("fmt", _ALLOWED_FMT | _schema_fmt_enum(schema)),
        ("format", _ALLOWED_FMT | _schema_prop_enum(schema, "format")),
    )
    for key, allowed in checks:
        for value in _param_values(args, kw, key):
            if value is None or value == "":
                continue
            if str(value).strip().lower() in allowed:
                continue
            if key == "fmt":
                expected = (
                    "json, panel (aliases: data/machine/raw/structured, "
                    "rich/text/human/pretty, true/false)"
                )
            else:
                expected = (
                    "an output mode (json, panel and aliases) or a format "
                    "this op declares"
                )
            return json.dumps(
                {
                    "status": "error",
                    "error": f"unsupported {key}={value!r}; expected {expected}",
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
    # R53-32: Fehler-Payloads mit `error` blieben ohne status.
    if "status" not in payload:
        if payload.get("error"):
            payload["status"] = "error"
        else:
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


def _arg_problem(name: str, payload: Any, schema: Any) -> Optional[str]:
    """R53-06: Legacy-Tools pruefen Typ und Enum gegen ihr JSON-Schema.

    Der Namespace-Dispatcher validiert seit R12-03/04; die Legacy-Fassade
    (direkte ``code_*``-Tools, ``CODE_INTEL_NAMESPACES=0``) lief ungeprueft
    durch: ``kind='banana'`` lieferte ``status ok`` mit 0 Symbolen und der
    Meldung "Datei ist leer", ``kinds='banana'`` und ``max_results=-1``
    ebenso, ein falscher Typ warf ``TypeError`` aus dem Handler.
    """
    if not isinstance(payload, dict):
        return None
    params = (schema or {}).get("parameters")
    props = params.get("properties") if isinstance(params, dict) else None
    if not isinstance(props, dict) or not props:
        return None
    try:
        from .namespaces import _validate_params
    except Exception:  # pragma: no cover — Importzyklen
        return None
    check_payload = payload
    if isinstance(payload.get("fmt"), str):
        # R53-12: `fmt='MARKDOWN'` passierte die Fassade, weil das Schema-Enum
        # case-sensitiv ist; der Handler verglich danach exakt und lieferte
        # still JSON. Validierung gegen lower-case, Handler normalisiert selbst.
        check_payload = dict(payload)
        check_payload["fmt"] = check_payload["fmt"].strip().lower()
    # R55-08: die Fassade prueft Pflichtfelder nicht — `code_workspace_symbols
    # {"query": "   "}` und `code_search_by_error {}` liefen mit status ok in
    # den Handler (Defaults `path="."` bzw. cwd). Namespace-Dispatcher prueft
    # das seit R54-13; hier dieselbe Regel (Leerzeichen = fehlend, `path`
    # ausgenommen:  dessen Fehlermeldung kommt aus path_problem).
    required = params.get("required") if isinstance(params, dict) else None
    if isinstance(required, list) and required:
        missing = []
        for r in required:
            value = check_payload.get(r)
            # R56-24: die bughunt-Tools akzeptieren `session_id` als Legacy-Alias
            # fuer `hunt_id` (base.hunt_session_id) — das ist kein fehlendes Feld.
            if value in (None, "") and r == "hunt_id":
                alt = check_payload.get("session_id")
                if alt not in (None, "") and str(alt).strip():
                    continue
            if value in (None, ""):
                missing.append(str(r))
            elif r != "path" and isinstance(value, str) and not value.strip():
                missing.append(str(r))
        if missing:
            return (
                f"{name}: requires {', '.join(str(m) for m in missing)} "
                "(missing_field)"
            )
    return _validate_params(name, check_payload, props)


def _take_output_mode(payload: dict, schema: Any) -> Any:
    """Zieht ``format`` als Ausgabemodus-Alias aus *payload* (R56-21).

    Werte des op-eigenen ``format``-Enums (dependency_graph: json|tree|mermaid)
    bleiben im Payload; jeder andere Alias aus ``_ALLOWED_FMT`` (text, panel,
    human, …) ist ein Steuerfeld und wird konsumiert. Rueckgabe: Modus oder
    ``None``. Vorher lehnte die Enum-Pruefung den Alias ab (dependency_graph
    format=text), bei Tools ohne eigenes ``format`` wurde er still ignoriert.
    """
    if "format" not in payload:
        return None
    value = payload.get("format")
    if value is None or not str(value).strip():
        payload.pop("format", None)
        return None
    candidate = str(value).strip()
    if candidate in _schema_prop_enum(schema, "format"):
        return None
    if candidate.lower() not in _ALLOWED_FMT:
        return None
    return payload.pop("format")


_INTERNAL_ARGS = frozenset({
    "conversation_id", "session_id", "task_id", "user_task", "_raw", "_skip_cap",
})


def _unknown_args(schema: Any, args: Any, kw: Any) -> list[str]:
    """R57-12: Argumente, die das Tool-Schema nicht kennt (nicht still verschlucken).

    Der Namespace-Dispatcher meldet sie ueber ``ignored_fields`` (R8-40); die
    Legacy-Flaeche schwieg bisher, der Agent glaubte ``foo=1`` habe gewirkt.
    """
    try:
        params = (schema or {}).get("parameters")
        props = params.get("properties") if isinstance(params, dict) else None
        if not isinstance(props, dict) or not props:
            return []
    except AttributeError:  # pragma: no cover — defektes Schema
        return []
    names: set[str] = set()
    if isinstance(args, dict):
        names.update(str(k) for k in args)
    if isinstance(kw, dict):
        names.update(str(k) for k in kw)
    names -= set(props)
    names -= _INTERNAL_ARGS
    return sorted(names)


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
        problem = path_problem(
            name,
            _arg_path(args, kw),
            allow_dir_symlink=schema_accepts_directory(schema),
        )
        if problem is not None:
            return problem
        fmt_problem = unsupported_fmt(args, kw, schema)
        if fmt_problem is not None:
            return fmt_problem
        # R56-21: format-Alias ist ein Steuerfeld (wie im Namespace-Dispatcher).
        # In-place poppen, NICHT kopieren: _ReadTrackingDict verliert sonst seine
        # Lesezaehlung und jedes Feld landete in ``ignored_fields`` (R10-2).
        mode_flag = None
        if isinstance(args, dict):
            mode_flag = _take_output_mode(args, schema)
        elif isinstance(kw, dict) and kw:
            mode_flag = _take_output_mode(kw, schema)
        # R53-06/R53-29: Validierung liest aus einer Kopie — sonst zaehlt
        # `_source.get("depth")` als Handler-Lesezugriff und `ignored_fields`
        # meldet einen wirkungslosen Parameter (`depth`) nicht mehr (R8-40).
        _plain = args if type(args) is dict else (
            dict(args) if isinstance(args, dict) else (
                kw if type(kw) is dict else (dict(kw) if isinstance(kw, dict) else None)
            )
        )
        _source = _plain
        if isinstance(_source, dict):
            _depth = _source.get("depth")
            if (
                isinstance(_depth, int)
                and not isinstance(_depth, bool)
                and _depth < 0
            ):
                return _error(
                    f"{name}: depth must be >= 0 — got {_depth}."
                )
        arg_problem = _arg_problem(name, _source, schema)
        if arg_problem is not None:
            return _error(arg_problem)
        # R57-12: unbekannte Argumente sammeln (skip_cap = Namespace-Pfad, der
        # prueft selbst) und am Ende ueber ignored_fields melden.
        _unknown = [] if skip_cap else _unknown_args(schema, args, kw)
        if args is not None:
            args = expand_limits(args)
        elif kw:
            kw = expand_limits(kw)
        _mode_token = None
        if isinstance(mode_flag, str) and mode_flag.strip():
            from ._fmt import set_output_mode

            _mode_token = set_output_mode(mode_flag)
        try:
            if args is None:
                out = handler(**kw)
            else:
                out = handler(args, **kw)
        finally:
            if _mode_token is not None:
                from ._fmt import reset_output_mode

                reset_output_mode(_mode_token)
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
        # R53-18: die Legacy-Fassade kappte per cap_output, ohne die Zaehler
        # abzugleichen oder status zu setzen — veraltete Zahlen mit status ok.
        capped = cap_output(out)
        try:
            from .namespaces import _ensure_status, _reconcile_count
        except Exception:  # pragma: no cover — Importzyklen
            return capped
        reconciled = _reconcile_count(capped)
        if reconciled != capped:
            final = _ensure_status(reconciled)
        else:
            try:
                payload = json.loads(reconciled)
            except (TypeError, ValueError):
                payload = None
            if not isinstance(payload, dict):
                final = reconciled
            # Stufe-3-Stub (`truncated: true` als bool) behaelt den Handler-Status
            # (R52-21); fehlender Status oder echte truncated-Metadaten werden
            # nachgezogen (R10-15).
            elif "status" not in payload or (
                isinstance(payload.get("truncated"), dict)
                and payload.get("status") == "ok"
            ):
                final = _ensure_status(reconciled)
            else:
                final = reconciled
        if _unknown:
            try:
                from .namespaces import _add_ignored

                final = _add_ignored(final, _unknown)
            except Exception:  # pragma: no cover — Importzyklen
                pass
        return final

    _wrapped.__name__ = getattr(handler, "__name__", "legacy_wrapped")
    _wrapped.__doc__ = getattr(handler, "__doc__", None)
    _wrapped._legacy_facade = True  # type: ignore[attr-defined]
    return _wrapped


__all__ = ["path_problem", "normalise_payload", "legacy_facade", "unsupported_fmt"]
