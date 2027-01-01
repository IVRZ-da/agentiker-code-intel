"""Zentrale Groessengrenzen fuer Datei- und Scan-Operationen.

Die AST-Werkzeuge lasen Dateien ohne ``st_size``-Pruefung komplett ein. Eine
30-MB-Datei belegte 1,86 GB RSS, weil der Baum zusaetzlich im Speicher liegt;
bei 500 MB stirbt der Hermes-Prozess (Bughunt-Runde 7, R7-08).

Die Grenze ist bewusst grosszuegig: Sie soll generierten/minifizierten Code
abfangen, nicht normale Quelldateien.

Ausgabe-Deckel (Bughunt-Runde 9, R9-01)
--------------------------------------
Der erste Deckel (R8-05) kuerzte nur Listen, die direkt unter einem Schluessel
aus ``_LIST_KEYS`` lagen. Passte ein einzelnes Element nicht ins Budget — oder
steckte ein grosser Skalar-String (``mermaid``) im selben Dict —, blieb kein
Kuerzungsschritt uebrig und die **ganze** Antwort wurde durch einen
Metadaten-Stub ersetzt. ``dependency_graph`` lieferte damit 0 von 19 Kanten,
``op=export`` 0 von 15.818 Symbolen.

Der Deckel arbeitet jetzt in drei Stufen:

1. ``max_items`` (die op-eigene Zusage aus ``op=help``) auf jede Liste,
2. rekursives Kuerzen **aller** Listen und langer Strings, wobei der
   Kuerzungsgrad binaer gesucht wird — es bleibt so viel Nutzlast stehen, wie
   ins Budget passt; wenige lange Strings (z. B. ein ``report``) werden dabei
   budgetbezogen gekuerzt statt fix auf ``MIN_STRING_CHARS`` (R57-02),
3. Metadaten-Stub nur noch, wenn es weder Listen noch lange Strings gibt
   (z. B. ein Dict aus 200 Skalaren).

Jede Kuerzung wird als ``truncated: {dropped, of, hint}`` in der Antwort
ausgewiesen, damit ein Agent „gekuerzt" von „leer" unterscheiden kann.
"""

import json
import os
import stat
from pathlib import Path
from typing import Optional

#: Dateien darueber werden uebersprungen (5 MB).
MAX_FILE_BYTES = 5 * 1024 * 1024

#: Obergrenze einer Tool-Antwort (8 KB). Gemessen 2026-11-30: code_search
#: lieferte im Mittel 12.745 Zeichen, im Maximum 85.355 (Panel-Box) — das
#: 139-fache des Medians (612). Die unkalkulierbare Groesse war ein Hauptgrund,
#: warum der Agent stattdessen ``terminal | grep`` benutzte.
MAX_OUTPUT_BYTES = 8 * 1024

#: Lange Strings werden auf so viele Zeichen gebracht, bevor ein Stub entsteht.
MIN_STRING_CHARS = 80

#: R57-02: ab so vielen langen Strings kein String-Budget-Feinschnitt mehr
#: (viele Skalar-Dicts fallen weiter in Stufe 3 — Stub statt 200 Reste).
_STRING_FIT_MAX = 8

#: Platz, den die ``truncated``-Metadaten im Budget belegen duerfen.
_HEADROOM = 300

_DEFAULT_HINT = "Narrow the query (path=, depth=, limit=) instead of widening."

#: Schluessel, deren Listen frueher allein gekuerzt wurden. Nur noch fuer
#: Rueckwaertskompatibilitaet von Imports stehen gelassen.
_LIST_KEYS = (
    "items", "results", "matches", "symbols", "edges", "files", "nodes",
    "callers", "callees", "entries", "data", "ops", "findings", "tests",
)

#: Steuerfelder, die ein Stufe-3-Stub erhalten muss (R52-21): ohne `status`,
#: `error` oder `path` sah eine gekappte Fehler-/Statusantwort wie ein reiner
#: Metadaten-Stub aus und der Agent verlor die Diagnose.
_STUB_CONTROL_KEYS = (
    "status", "error", "message", "warning", "hint", "path", "op", "format",
    "title",
    # R53-15: diese Steuerfelder gingen im Stufe-3-Stub verloren.
    "partial", "timed_out", "max_files_reached", "files_available",
    "files_skipped", "file_errors",
)


def directory_message(path) -> Optional[str]:
    """R56-29: klare Meldung, wenn eine Datei-Op ein Verzeichnis bekommt.

    ``path_problem`` laesst Verzeichnisse bewusst durch (viele Ops wie
    ``code_overview``, ``dependency_graph``, ``workspace_symbols`` arbeiten auf
    Ordnern). Datei-Ops melden sonst ``status: "ok"`` + leere Liste oder
    ``not_regular`` — beides falsch. Rueckgabe: Meldung oder ``None``.
    """
    try:
        if Path(path).is_dir():
            return (
                f"{path} is a directory, not a file — "
                "use code_search op=overview (or op=search) for directories."
            )
    except OSError:
        return None
    return None


def file_problem(path, limit: int = MAX_FILE_BYTES) -> Optional[str]:
    """Grund, warum *path* nicht als Textdatei gelesen werden darf — oder ``None``.

    ``is_too_large`` faltet drei verschiedene Faelle in ein Bool. Fuer die
    Fehlermeldung ist der Unterschied wichtig: eine FIFO „ueberschreitet
    MAX_FILE_BYTES“ zu nennen schickt den Agenten in die falsche Richtung
    (R33-C1). Rueckgabe: ``"unreadable"``, ``"not_regular"``, ``"too_large"``.
    """
    try:
        info = Path(path).stat()
    except OSError:
        return "unreadable"
    if not stat.S_ISREG(info.st_mode):
        return "not_regular"
    if info.st_size > limit:
        return "too_large"
    # R45-C-02: ``chmod 000`` besteht die stat-Pruefung; erst ``read_text``
    # scheitert — und zwar als unbehandelter PermissionError direkt im Handler.
    # Die Rechteprobe hier deckt alle Aufrufer (capsule, symbols, explain, impact).
    if not os.access(path, os.R_OK):
        return "unreadable"
    return None


def is_too_large(path, limit: int = MAX_FILE_BYTES) -> bool:
    """True, wenn *path* groesser als *limit* ist oder sich nicht staten laesst.

    R32-C1: eine FIFO hat ``st_size == 0`` und bestand die Groessenpruefung —
    der anschliessende ``read_bytes()`` blockierte dann unbegrenzt. Alles, was
    kein regulaeres File ist (FIFO, Socket, Block-/Character-Device), gilt als
    nicht lesbar.
    """
    return file_problem(path, limit) is not None


def _utf8_len(text: str) -> int:
    return len(text.encode("utf-8"))


def _render(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _cut(text: str, limit: int, hint: str) -> str:
    """Schneidet Klartext byteweise auf *limit* und haengt einen Marker an.

    Frueher wurde ``text[:limit]`` geschnitten — das Limit gilt aber in Bytes.
    Bei Umlauten oder Panel-Rahmen lag das Ergebnis dadurch bis zu doppelt
    ueber der Grenze (R9A-10).
    """
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    marker = f"\n… truncated ({len(raw) - limit} bytes). {hint}".rstrip()
    budget = max(0, limit - _utf8_len(marker))
    head = raw[:budget].decode("utf-8", errors="ignore")
    return head + marker


def _is_data_mapping(node: dict) -> bool:
    """True, wenn das Dict selbst Nutzlast traegt (Mapping Datei -> Liste).

    ``op=export`` liefert ``symbols_by_file`` mit 300 Schluesseln, jeder eine
    Liste. Solche Maps muessen wie Listen kuerzbar sein, sonst bleibt selbst
    bei Kuerzungsgrad 0 ein Element pro Schluessel uebrig und die Antwort
    passt nie ins Budget. Struktur-Dicts (``status``, ``path``, ``files``)
    haben dagegen Skalar-Werte und bleiben unangetastet.
    """
    return len(node) > 8 and all(
        isinstance(value, (list, dict)) for value in node.values()
    )


def _walk(node, keep, str_max, lists, strings, path="", container=""):  # noqa: PLR0913
    """Kuerzt *node* rekursiv und sammelt, was gekuerzt wurde.

    ``keep(n)`` bestimmt, wie viele Elemente einer Liste bleiben,
    ``str_max`` (oder None) begrenzt die Laenge einzelner Strings.
    ``container`` ist der Pfad des umgebenden Dicts (R56-26: Listen mit
    demselben Container, z. B. ``symbols_by_file/<datei>``, werden in
    ``_annotate`` gemeinsam gezaehlt).
    """
    if isinstance(node, dict):
        entries = list(node.items())
        if _is_data_mapping(node):
            kept = keep(len(entries))
            if kept < len(entries):
                # R43-W4-P3-08: bei einer Daten-Map auf oberster Ebene ist path
                # leer — das Label hiess dann "{}" und niemand wusste, welche
                # Liste gekuerzt wurde.
                lists.append((f"{path or '<root>'}{{}}", kept, len(entries), path))
                entries = entries[: max(0, kept)]
        return {
            key: _walk(
                value,
                keep,
                str_max,
                lists,
                strings,
                f"{path}.{key}" if path else str(key),
                path,
            )
            for key, value in entries
        }
    if isinstance(node, list):
        kept = keep(len(node))
        if kept < len(node):
            lists.append((path, kept, len(node), container))
        return [
            _walk(item, keep, str_max, lists, strings, path, container)
            for item in node[: max(0, kept)]
        ]
    if isinstance(node, str) and str_max is not None and len(node) > str_max:
        strings.append((path, len(node)))
        return node[:str_max] + "…"
    return node


def _keep_fn(ratio: float, max_items):
    def keep(count: int) -> int:
        if count <= 0:
            return 0
        # R56-27: negatives max_items kappte die Liste auf -1 Eintraege ->
        # `dropped` wurde groesser als `of`. Nie unter 0 klemmen.
        kept = min(count, max(0, int(max_items))) if max_items is not None else count
        if ratio < 1.0:
            kept = min(kept, max(1, int(round(kept * ratio))))
        return kept

    return keep


def _shrink(data, ratio: float, max_items=None, str_max=None):
    lists: list[tuple] = []
    strings: list[tuple[str, int]] = []
    node = _walk(data, _keep_fn(ratio, max_items), str_max, lists, strings)
    return node, lists, strings


def _fit_stub(meta: dict, limit: int) -> str:
    """Serialisiert *meta* als JSON und kuerzt notfalls Feldwerte (R53-15).

    Nie das fertige JSON schneiden: ein Schnitt mitten im String machte die
    Antwort unparsebar. Stattdessen werden die laengsten String-Felder
    gekuerzt und das Ergebnis neu serialisiert; ``status`` bleibt bis zuletzt.
    """
    rendered = _render(meta)
    for _ in range(96):
        if _utf8_len(rendered) <= limit:
            return rendered
        progressed = False
        strings = [
            k for k, v in meta.items()
            if isinstance(v, str) and k != "status"
        ]
        if strings:
            key = max(strings, key=lambda k: len(meta[k]))
            value = meta[key]
            if len(value) > 5:
                meta[key] = value[: max(4, len(value) // 2)] + "…"
            elif len(value) > 1:
                meta[key] = value[:1]
            else:
                meta.pop(key)
            progressed = True
        elif isinstance(meta.get("keys"), list) and meta["keys"]:
            keys = meta["keys"]
            rest = keys[: max(0, len(keys) // 2)]
            if rest:
                meta["keys"] = rest
            else:
                meta.pop("keys", None)
            progressed = True
        else:
            # R56-27: auch wenn keine Strings/keys mehr da sind, weitere
            # optionale Felder opfern (hint, bytes, keys), damit ein kleines
            # limit noch eingehalten wird.
            for key in ("hint", "bytes", "keys"):
                if key in meta and len(meta) > 2:
                    meta.pop(key, None)
                    progressed = True
                    break
        if not progressed:
            break
        rendered = _render(meta)
    return rendered


def infer_reason_code(data) -> Optional[str]:
    """Maschinenlesbarer Grund fuer partial/error: truncated|degraded|heuristic.

    Reihenfolge: explizites ``reason_code`` gewinnt, dann ``truncated``-Signale,
    dann Heuristik-Fallbacks (AST/Text statt LSP/Parser), dann Teilausfaelle.
    """
    if not isinstance(data, dict):
        return None
    explicit = data.get("reason_code")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    if data.get("truncated") or data.get("scan_truncated") or data.get("call_graph_truncated"):
        return "truncated"
    mode = str(data.get("mode") or "").lower()
    if (
        data.get("tree_sitter_error")
        or data.get("tree_sitter_query_error")
        or data.get("reference_type") == "ast_fallback"
        or data.get("heuristic")
        or mode in ("text-filter", "text-fallback", "identifier-fallback", "ast_fallback")
    ):
        return "heuristic"
    if (
        data.get("partial") is True
        or data.get("degraded") is True
        or data.get("warning")
        or data.get("lsp_error")
        or data.get("errors")
        or data.get("failed_count")
        or data.get("scan_reason")
        or data.get("hint")
    ):
        return "degraded"
    return None


def _annotate(data, lists, strings, hint: str):
    """Haengt ``truncated``-Metadaten an eine bereits gekuerzte Antwort."""
    if not lists and not strings:
        return data
    out = dict(data) if isinstance(data, dict) else {"items": data}
    prior = out.get("truncated") if isinstance(out, dict) else None
    if not isinstance(prior, dict):
        prior = None
    if lists:
        # R53-17: die flachste Liste ist die Hauptsammlung (overview: `files`,
        # nicht `files[].symbols`); nur so passt `of` zu den gelieferten files.
        # R56-26: teilen mehrere Listen denselben Container (z. B.
        # `symbols_by_file/<datei>`), ist die Hauptsammlung die Summe ueber
        # diese Geschwister — sonst nannte `of` nur die groesste Einzeldatei
        # (281) und widersprach `total_symbols_before_truncation` (284).
        main = min(lists, key=lambda event: (str(event[0]).count("."), -event[2]))
        _path, kept, total = main[0], main[1], main[2]
        container = main[3] if len(main) > 3 else ""
        if container:
            siblings = [e for e in lists if len(e) > 3 and e[3] == container]
            if len(siblings) > 1:
                kept = sum(e[1] for e in siblings)
                total = sum(e[2] for e in siblings)
        dropped = max(0, total - kept)
        of = total
        paths = sorted({e[0] for e in lists})
        by_path: dict[str, dict[str, int]] = {}
        for event in lists:
            p, k, t = event[0], event[1], event[2]
            slot = by_path.setdefault(str(p), {"dropped": 0, "of": 0})
            slot["dropped"] += t - k
            slot["of"] += t
        # R52-07: eine bereits gekappte Antwort (auch Handler-eigene
        # `truncated`-Daten) wird nicht auf ihre Zwischenlaenge zurueckgesetzt:
        # das frueher Gekappte bleibt in `dropped`/`of` erhalten. R53-14:
        # Handler-Metadaten mit `scope` (z. B. gekappte Dateiliste) zaehlen
        # NICHT zur gerade gekappten Inhaltsliste — nicht addieren, sondern
        # unter `truncated_before_cap` erhalten.
        prior_paths = prior.get("paths") if prior is not None else None
        prior_scope = prior.get("scope") if prior is not None else None
        prior_of = prior.get("of") if prior is not None else None
        prior_dropped = prior.get("dropped") if prior is not None else None
        if isinstance(prior_paths, list):
            same_source = _path in {str(p) for p in prior_paths}
        elif prior_scope is not None:
            same_source = False
        else:
            same_source = isinstance(prior_of, int) and prior_of >= total
        if (
            same_source
            and isinstance(prior_of, int)
            and isinstance(prior_dropped, int)
        ):
            of = prior_of
            dropped += prior_dropped
            if isinstance(prior_paths, list):
                paths = sorted(set(paths) | {str(p) for p in prior_paths})
        elif prior is not None:
            out["truncated_before_cap"] = dict(prior)
        block = {"dropped": dropped, "of": of, "hint": hint}
        if len(paths) > 1 or (same_source and isinstance(prior_paths, list)):
            block["paths"] = paths[:10]
        if len(by_path) > 1:
            block["by_path"] = by_path
        out["truncated"] = block
    if strings:
        block = out.get("truncated")
        if not isinstance(block, dict):
            block = {}
            out["truncated"] = block
        block["strings"] = sorted({p for p, _ in strings})[:10]
    if isinstance(out, dict):
        out.setdefault("reason_code", "truncated")
    return out


def _search(  # noqa: PLR0913
    data, max_items, str_max, budget: int, hint: str
) -> str | None:
    """Sucht den groessten Kuerzungsgrad, dessen Ergebnis ins Budget passt."""

    def build(ratio: float) -> str:
        node, lists, strings = _shrink(data, ratio, max_items, str_max)
        return _render(_annotate(node, lists, strings, hint))

    candidate = build(1.0)
    if _utf8_len(candidate) <= budget:
        return candidate

    lowest = build(0.0)
    if _utf8_len(lowest) > budget:
        return None

    lo, hi, best = 0.0, 1.0, lowest
    for _ in range(14):
        mid = (lo + hi) / 2
        attempt = build(mid)
        if _utf8_len(attempt) <= budget:
            lo, best = mid, attempt
        else:
            hi = mid
    return best


def _fit_long_strings(data, max_items, budget: int, hint: str) -> str | None:
    """R57-02: Strings budgetbezogen kuerzen statt fix auf MIN_STRING_CHARS.

    Greift nur, wenn wenige lange String-Felder den Grossteil der Nutzlast
    tragen (z. B. ``bug_hunt_report``: ein ``report``-String > 8 KB, oder
    ``dependency_graph``: ``mermaid``). Viele kurze Strings (Skalar-Dicts)
    bleiben der Stub-Stufe vorbehalten (R52-21).

    Binarsuche ueber ``str_max``: groesste String-Grenze, deren gerenderte
    Antwort ins Budget passt. ``None``, wenn schon MIN_STRING_CHARS zu gross
    ist oder die Nutzlast nicht aus wenigen langen Strings besteht.
    """
    long_lengths: list[int] = []

    def collect(node) -> None:
        if isinstance(node, dict):
            for value in node.values():
                collect(value)
        elif isinstance(node, list):
            for value in node:
                collect(value)
        elif isinstance(node, str) and len(node) > MIN_STRING_CHARS:
            long_lengths.append(len(node))

    collect(data)
    if not long_lengths or len(long_lengths) > _STRING_FIT_MAX:
        return None
    if sum(long_lengths) <= budget // 2:
        return None

    def build(str_max: int) -> str:
        node, lists, strings = _shrink(data, 1.0, max_items, str_max)
        return _render(_annotate(node, lists, strings, hint))

    lo, hi = MIN_STRING_CHARS, max(long_lengths)
    best = build(lo)
    if _utf8_len(best) > budget:
        return None
    while lo <= hi:
        mid = (lo + hi) // 2
        attempt = build(mid)
        if _utf8_len(attempt) <= budget:
            best = attempt
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def cap_output(
    text,
    limit: int = MAX_OUTPUT_BYTES,
    hint: str = "",
    max_items: int | None = None,
) -> str:
    """Begrenzt eine Tool-Antwort auf *limit* Bytes, ohne JSON zu zerstoeren.

    JSON-Antworten werden geschrumpft (Listen und lange Strings), nicht
    abgeschnitten: die Struktur bleibt parsebar und ``truncated`` nennt, wie
    viel fehlt. ``max_items`` setzt zusaetzlich die op-eigene Item-Zusage aus
    ``op=help`` durch (R8-05) — auch dann, wenn die Antwort klein genug waere.
    """
    if not isinstance(text, str):
        return text

    raw = _utf8_len(text)
    if raw <= limit and max_items is None:
        return text

    hint = hint or _DEFAULT_HINT

    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return text if raw <= limit else _cut(text, limit, hint)

    if isinstance(data, list):
        data = {"status": "ok", "items": data}
    if not isinstance(data, dict):
        return text if raw <= limit else _cut(text, limit, hint)

    # Stufe 1: die beworbene Item-Grenze — auch bei kleiner Antwort.
    node, lists, strings = _shrink(data, 1.0, max_items)
    if lists or strings:
        rendered = _render(_annotate(node, lists, strings, hint))
        if _utf8_len(rendered) <= limit:
            return rendered
    elif raw <= limit:
        # Nichts zu kuerzen und klein genug: Original unveraendert zurueckgeben,
        # damit Einrueckung/Kodierung nicht durch eine Neuserialisierung
        # verloren gehen (R9A-13).
        return text

    # Stufe 2: Nutzlast schrumpfen, statt sie wegzuwerfen.
    # R56-27: Budget nie ueber das Limit heben (vorher max(256, ...) — bei
    # limit < 256 wurde die Ausgabe dann groesser als das Limit).
    budget = max(0, limit - _HEADROOM)
    # R57-02: zuerst Listen kuerzen, dann wenige lange Strings budgetbezogen
    # (statt sie fix auf MIN_STRING_CHARS zu kappen), erst danach die alte
    # Fixgrenze als Rueckfall.
    found = _search(data, max_items, None, budget, hint)
    if found is None:
        found = _fit_long_strings(data, max_items, budget, hint)
    if found is None:
        found = _search(data, max_items, MIN_STRING_CHARS, budget, hint)
    if found is not None:
        return found

    # Stufe 3: nichts kuerzbar (reine Skalar-Dicts) — Metadaten statt Nutzlast.
    # R52-21: Steuerfelder (status/error/hint/warning/path …) bleiben erhalten;
    # `keys` nennt nur die Datenfelder.
    meta = {key: data[key] for key in _STUB_CONTROL_KEYS if key in data}
    meta["truncated"] = True
    meta.setdefault("reason_code", "truncated")
    meta["bytes"] = raw
    if "hint" not in meta:
        meta["hint"] = hint
    meta["keys"] = sorted(
        key for key in data if key not in _STUB_CONTROL_KEYS
    )[:20]
    return _fit_stub(meta, limit)


# ---------------------------------------------------------------------------
# Kompaktmodus fuer grosse symbols/overview-Antworten (t6)
# ---------------------------------------------------------------------------

#: Ab dieser JSON-Groesse wechseln symbols/overview auf den Kompaktmodus
#: (Name:Zeile, ohne Signatur). Vorher kuerzte cap_output die Symbolliste per
#: Ratio auf ~24 Eintraege, egal was max_results sagte.
COMPACT_TRIGGER_CHARS = 5500
#: Zeichenbudget der kompakten Namensliste (tatsaechlich serialisiert, inkl.
#: Schluessel/Quotes/Komma; ~4,2k Zeichen damit 90 Symbole mit end_line in
#: das Dispatcher-Limit (op_meta max_tokens*4 = 6000, MAX_OUTPUT_BYTES 8192)
#: mit Reserve passen).
COMPACT_BUDGET_CHARS = 4400
_COMPACT_HINT = "pattern=<substr> oder kind=<kind> schraenkt ein"


def json_size(data) -> int:
    """Groesse der kompakten JSON-Darstellung in Zeichen."""
    import json

    try:
        return len(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    except (TypeError, ValueError):
        return 0


def compact_symbols_payload(
    meta: dict, symbols: list, total: Optional[int] = None
) -> dict:
    """Kompakte symbols-Antwort: Dicts mit ``name``, ``line``, ``kind`` (ohne
    ``variable``), ``end_line`` (ohne ``variable``) — ohne Signatur/Body, bis das
    Budget an tatsaechlich serialisierten Zeichen erschoepft ist.

    Die Symbolliste wird in der Reihenfolge des Ergebnisses gefuellt (respektiert
    also max_results aus dem Handler); was nicht mehr ins Budget passt, wird als
    Rest gezaehlt und ueber ``pattern=``/``kind=``-Hinweis erreichbar gemacht.
    """
    entries: list[dict] = []
    used = 0
    for sym in symbols:
        if not isinstance(sym, dict):
            continue
        name = str(sym.get("name", "?"))
        line = sym.get("line")
        kind = sym.get("kind")
        # t6 R3: kompakte Eintraege bleiben Dicts (Consumer wie hooks/policy/
        # symbol_tests/completion erwarten .get("name"/"line"/"kind")).
        entry: dict = {"name": name}
        if line is not None:
            entry["line"] = line
        # kind/end_line "variable" weglassen: kein code_edit-/Impact-Kandidat
        # (spart Budget); end_line ist fuer Consumer wie _tests_find_symbol_name
        # und lsp completion Pflicht, sonst verdecken innere Variablen das Symbol.
        if kind and kind != "variable":
            entry["kind"] = kind
        if kind != "variable" and sym.get("end_line") is not None:
            entry["end_line"] = sym["end_line"]
        raw = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
        cost = len(raw) + 1
        if used + cost > COMPACT_BUDGET_CHARS and entries:
            break  # Prefix bleibt erhalten (kein Loch in der Liste)
        entries.append(entry)
        used += cost
    found = total if isinstance(total, int) and not isinstance(total, bool) and total > 0 else len(symbols)
    found = max(found, len(symbols))
    missing = max(0, found - len(entries))
    missing_by_max = max(0, found - len(symbols))
    missing_by_budget = max(0, len(symbols) - len(entries))
    # Vertrag wie im Normalpfad (t6 R3): symbols meldet single-file status ok,
    # auch wenn max_results/Budget kappt — die Kappung steht in truncated.
    out: dict = {"status": "ok"}
    for key in ("path", "language", "total_lines"):
        if key in meta:
            out[key] = meta[key]
    out["compact"] = True
    out["symbols"] = entries
    out["symbol_count"] = len(entries)
    out["total_symbols"] = found
    hints: list[str] = []
    if missing:
        if missing_by_budget:
            reason = "compact_budget"
            msg = f"{missing} weitere — pattern=<substr> oder kind=<kind>"
            if missing_by_max:
                msg += f" (max_results kappte {missing_by_max})"
            hints.append(msg)
        else:
            reason = "max_results"
            hints.append(
                f"{missing} weitere — max_results erhoeht oder "
                "pattern=<substr>/kind=<kind>"
            )
        out["truncated"] = {
            "dropped": missing,
            "of": found,
            "reason": reason,
            "hint": _COMPACT_HINT,
            "missing_by_max_results": missing_by_max,
            "missing_by_budget": missing_by_budget,
        }
    # t6 R2: Syntax-Warnung aus _syntax_note nie im Kompaktmodus verlieren
    # (grosse Dateien mit Parse-Fehlern sind genau die unsicheren Faelle).
    if meta.get("syntax_errors"):
        out["syntax_errors"] = True
        warn = str(meta.get("hint") or "")
        if warn:
            hints.append(warn)
        elif meta.get("warning"):
            hints.append(str(meta["warning"]))
    if hints:
        out["hint"] = " ".join(hints)
    return out


def compact_overview_entries(
    symbols: list, depth: int = 1
) -> tuple[list[str], int, int]:
    """Kompakte overview-Zeilen: Variablen auslassen, Budget ~4,4k Zeichen
    (Strings inkl. Quotes/Komma gezaehlt).

    Rueckgabe: (Zeilen, nicht mehr aufgenommene Eintraege, ausgelassene Variablen).
    """
    entries: list[str] = []
    rest = 0
    omitted_vars = 0
    used = 0
    full = False

    def add(text: str) -> None:
        nonlocal used, rest, full
        cost = len(text) + 3  # JSON-String: Quotes + Komma
        if full or (used + cost > COMPACT_BUDGET_CHARS and entries):
            full = True  # Prefix-Semantik: danach nichts mehr aufnehmen
            rest += 1
            return
        entries.append(text)
        used += cost

    for sym in symbols:
        if not isinstance(sym, dict):
            continue
        if sym.get("kind") == "variable":
            omitted_vars += 1
        else:
            add(f"{sym.get('kind', 'symbol')} {sym.get('name', '?')}:{sym.get('line', '?')}")
        children = sym.get("children") or []
        if not isinstance(children, list):
            continue
        for child in children:
            if not isinstance(child, dict):
                continue
            if child.get("kind") == "variable":
                omitted_vars += 1
                continue
            if depth <= 0:
                continue
            add(
                f"  {child.get('kind', 'member')} {child.get('name', '?')}:"
                f"{child.get('line', '?')}"
            )
    return entries, rest, omitted_vars
