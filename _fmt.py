"""_fmt.py — Rich-basierte Formatierungs-Helper für code_intel.

Nutzt `rich` (global installiert) für farbige, strukturierte Terminal-Ausgaben.
Design-System: siehe plugin-terminal-formatting Skill.

Verwendung in Tool-Handlern:
    from ._fmt import fmt_ok, fmt_err, fmt_table, fmt_tree

    def my_tool(args, **kwargs) -> str:
        return fmt_ok({"result": "data"})
        return fmt_err("Something went wrong")

Ausgabe-Modus (neu, 0.6.42)
---------------------------
Jede ``fmt_*``-Funktion liefert standardmäßig ein Rich-Panel (Menschen).
Ein Agent braucht Daten, kein Panel: die Namespace-Dispatcher setzen pro
Aufruf einen ContextVar-Modus (``format="json"`` oder rückwärtskompatibel
``_raw=True``). Im JSON-Modus geben **alle** Formatierer ``json.dumps``
zurück — kein ANSI, keine Box, kein Padding.

Das ist der Grund, warum ``_raw`` früher wirkungslos war: der Schalter
existierte nur in ``fmt_result`` einiger weniger Tools. Mit dem ContextVar
gilt er für jeden Handler, der über ``_fmt`` formatiert.
"""

import json
from contextvars import ContextVar
from typing import Any, Optional

from rich import box as rich_box
from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape as _escape
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text as _Text
from rich.tree import Tree

# ─── Globale Console (erkennt Terminal-Breite automatisch) ──────
_console = Console()

# ─── Ausgabe-Modus: "panel" (Menschen) oder "json" (Agenten) ────
_OUTPUT_MODE: ContextVar[str] = ContextVar("code_intel_output_mode", default="panel")
_JSON_VALUES = {"json", "data", "machine", "raw", "structured"}
_PANEL_VALUES = {"panel", "rich", "text", "human", "pretty"}


def normalize_mode(value: Any) -> str:
    """Übersetzt Nutzer-Eingaben in ``"json"`` oder ``"panel"``."""
    if value is None:
        return "json"
    text = str(value).strip().lower()
    if not text:
        return "json"
    if text in _JSON_VALUES or text in {"true", "1", "yes", "on"}:
        return "json"
    if text in _PANEL_VALUES or text in {"false", "0", "no", "off"}:
        return "panel"
    return "json"


def set_output_mode(mode: str):
    """Setzt den Modus für den aktuellen Aufruf und gibt das Reset-Token zurück."""
    return _OUTPUT_MODE.set(normalize_mode(mode))


def reset_output_mode(token) -> None:
    """Stellt den vorherigen Modus wieder her (immer im ``finally``)."""
    try:
        _OUTPUT_MODE.reset(token)
    except (ValueError, RuntimeError):  # pragma: no cover — fremder Context
        pass


def output_mode() -> str:
    return _OUTPUT_MODE.get()


def json_mode() -> bool:
    """True, wenn maschinenlesbar (JSON) formatiert werden soll."""
    return _OUTPUT_MODE.get() == "json"


# ─── Theme-Farben ─────────────────────────────────────────────────
STYLE_TITLE     = "bold cyan"
STYLE_OK        = "green"
STYLE_WARN      = "yellow"
STYLE_ERROR     = "bold red"
STYLE_INFO      = "blue"
STYLE_DIM       = "dim white"
STYLE_HIGHLIGHT = "magenta"
STYLE_PATH      = "italic cyan"
STYLE_LINE      = "yellow"
STYLE_ACTIVE    = "bright_green"
STYLE_PENDING   = "bright_black"


def _capture(renderable) -> str:
    """Render a rich object and return the ANSI-formatted string."""
    with _console.capture() as capture:
        _console.print(renderable)
    return capture.get()


# ═══════════════════════════════════════════════════════════════════
# Standard-Responses: fmt_ok / fmt_err
# ═══════════════════════════════════════════════════════════════════

def _cell(value: Any) -> _Text:
    """Zellinhalt ohne Markup-Deutung (R28-02).

    Rich parst jeden ``str``, den es in einer Tabelle oder einem Panel
    rendert, als Markup. Symbolnamen, Signaturen und Docstrings enthalten
    aber ``[…]`` — ein ``[/…]`` wirft dann ``MarkupError`` und die ganze Op
    stirbt am Anzeigeformat. ``Text`` wird nie als Markup gelesen.
    """
    return _Text(str(value))


_DEFAULT_OK_TITLE = "✅ Success"


def fmt_ok(data: dict, title: str = _DEFAULT_OK_TITLE) -> str:
    """Format success response as green ROUNDED Panel (JSON im Agenten-Modus).

    Im JSON-Modus bekommt auch der Erfolg ein ``status``-Feld: ``fmt_err``,
    ``fmt_warn`` und ``fmt_info`` setzen es seit immer, ``fmt_ok`` nicht. Ein
    Agent, der auf ``status`` verzweigt, funktionierte damit bei Fehlern und
    brach bei Erfolg (Runde-6-Befund 6a15a201). Ein von ``data`` mitgebrachtes
    ``status`` gewinnt, weil es nach dem Default eingefügt wird.

    ``title`` wandert mit ins JSON, wenn er explizit übergeben wurde — dann
    verhalten sich Mock (conftest) und Original gleich, und der Vertragstest
    kann die Drift beider Seiten bemerken.
    """
    if json_mode():
        # R41-B5: ein Teilausfall (``partial: true``) ist kein "ok" — vorher
        # meldeten code_action/refactor_dirs status ok mit partial true.
        _default_status = "partial" if isinstance(data, dict) and data.get("partial") else "ok"
        payload: dict = {"status": _default_status, **data}
        if title != _DEFAULT_OK_TITLE:
            payload["title"] = title
        return fmt_json(payload)
    return _capture(Panel(
        _dict_to_table(data, title=""),
        title=title,
        border_style=STYLE_OK,
        box=rich_box.ROUNDED,
    ))


def fmt_err(msg: str, title: str = "❌ Error") -> str:
    """Format error response as red ROUNDED Panel (JSON im Agenten-Modus)."""
    if json_mode():
        return fmt_json({"status": "error", "error": msg, "message": msg})
    # R33-B6: Panel() interpretiert eckige Klammern als Rich-Markup. Eine
    # Fehlermeldung mit Pfad wie "/tmp/nope[/x].py" wurde dadurch zu
    # "closing tag '[/x]' doesn't match any open tag" — die Ursache war weg.
    return _capture(Panel(
        _Text(str(msg)),
        title=title,
        border_style=STYLE_ERROR,
        box=rich_box.ROUNDED,
    ))


def fmt_warn(msg: str, title: str = "⚠️ Warning") -> str:
    """Format warning response as yellow ROUNDED Panel (JSON im Agenten-Modus)."""
    if json_mode():
        return fmt_json({"status": "warning", "message": msg})
    return _capture(Panel(
        _Text(str(msg)),
        title=title,
        border_style=STYLE_WARN,
        box=rich_box.ROUNDED,
    ))


def fmt_info(msg: str, title: str = "📝 Info") -> str:
    """Format info response as blue ROUNDED Panel (JSON im Agenten-Modus)."""
    if json_mode():
        return fmt_json({"status": "info", "message": msg})
    return _capture(Panel(
        _Text(str(msg)),
        title=title,
        border_style=STYLE_INFO,
        box=rich_box.ROUNDED,
    ))


# ═══════════════════════════════════════════════════════════════════
# Compact Response (token-arm, ohne rich.Panel-Overhead)
# ═══════════════════════════════════════════════════════════════════

def fmt_compact(data: dict, msg: str = "", title: str = "") -> str:
    """Format a dict as plain JSON — ohne Panel, ohne Syntax-Highlighting.

    Gegenüber fmt_ok() spart fmt_compact() ~200 Zeichen Token-Overhead pro Call,
    weil es kein rich.Panel mit Rahmen- und ANSI-Styling erzeugt.
    """
    output = dict(data)
    if msg:
        output["message"] = msg
    return fmt_json(output)


# ═══════════════════════════════════════════════════════════════════
# Tabellen
# ═══════════════════════════════════════════════════════════════════

def fmt_table(rows: list[dict],
              columns: Optional[list[str]] = None,
              title: str = "",
              header_style: str = STYLE_TITLE) -> str:
    """Format a list of dicts as a rich Table (JSON-Liste im Agenten-Modus)."""
    if json_mode():
        return fmt_json(rows)
    if not rows:
        return _capture(Panel("[dim]Keine Daten[/dim]", border_style=STYLE_DIM))

    cols = columns or list(rows[0].keys())
    table = Table(title=title or None, box=rich_box.ROUNDED,
                  header_style=header_style)

    for col in cols:
        table.add_column(_escape(str(col)))

    for row in rows:
        table.add_row(*[_cell(row.get(col, "")) for col in cols])

    return _capture(table)


def fmt_table_simple(rows: list,
                     columns: list[str],
                     title: str = "") -> str:
    """Kompakte Tabelle ohne Rahmen (SIMPLE box); JSON im Agenten-Modus."""
    if json_mode():
        return fmt_json(rows)
    table = Table(title=title or None, box=rich_box.SIMPLE,
                  header_style=STYLE_TITLE)
    for col in columns:
        table.add_column(_escape(str(col)))
    for row in rows:
        table.add_row(*[_cell(c) for c in row])
    return _capture(table)


# ═══════════════════════════════════════════════════════════════════
# Bäume (Hierarchien)
# ═══════════════════════════════════════════════════════════════════

def fmt_tree(label: str, symbols: list[dict],
             kind_style: str = "cyan",
             name_style: str = "bold") -> str:
    """Format a symbol tree as rich Tree (JSON im Agenten-Modus)."""
    if json_mode():
        return fmt_json({"label": label, "symbols": symbols})
    tree = Tree(_escape(str(label)), guide_style=STYLE_DIM)
    for sym in symbols:
        _add_symbol_node(tree, sym, kind_style, name_style)
    return _capture(tree)


def _add_symbol_node(parent, sym: dict,
                     kind_style: str, name_style: str) -> None:
    """Rekursiv: Füge Symbol-Knoten zum Baum hinzu."""
    icon = {"function": "ƒ", "method": "ƒ", "class": "⊞",
            "interface": "⊟", "struct": "⊡", "enum": "⊡",
            "type": "τ", "variable": "v", "constant": "c",
            "module": "⊟", "trait": "τ"}.get(sym.get("kind", ""), "•")
    line_info = f"L{sym['line']}" + (f"-{sym['end_line']}"
                                      if sym.get('end_line') and sym['end_line'] != sym['line']
                                      else "")

    label = (f"[{kind_style}]{icon} {_escape(str(sym['kind']))}[/] "
             f"[{name_style}]{_escape(str(sym['name']))}[/] "
             f"[{STYLE_DIM}]({line_info})[/]")
    node = parent.add(label)

    for child in sym.get("children", []):
        _add_symbol_node(node, child, kind_style, name_style)


# ═══════════════════════════════════════════════════════════════════
# Code / Syntax
# ═══════════════════════════════════════════════════════════════════

def fmt_code(code: str, lang: str = "python",
             line_numbers: bool = True,
             theme: str = "monokai") -> str:
    """Format code with Syntax highlighting (roher Text im Agenten-Modus)."""
    if json_mode():
        return code
    return _capture(Syntax(
        code, lang, theme=theme, line_numbers=line_numbers,
    ))


# ═══════════════════════════════════════════════════════════════════
# Markdown
# ═══════════════════════════════════════════════════════════════════

def fmt_markdown(md: str) -> str:
    """Render Markdown string via rich (roher Text im Agenten-Modus)."""
    if json_mode():
        return md
    try:
        return _capture(Markdown(md))
    except Exception:
        return md


# ═══════════════════════════════════════════════════════════════════
# Hilfsfunktionen
# ═══════════════════════════════════════════════════════════════════

def _dict_to_table(data: dict, title: str = "") -> Table:
    """Convert a dict to a two-column Table (MINIMAL box)."""
    table = Table(title=title or None, box=rich_box.MINIMAL,
                  show_header=False)
    table.add_column("Key", style=STYLE_TITLE)
    table.add_column("Value")
    for key, value in data.items():
        table.add_row(_cell(key), _cell(value))
    return table


def fmt_json(data: Any) -> str:
    """Serialisiere ``data`` als JSON-String — bewusst OHNE Rich-Rendering.

    ``fmt_code`` (Syntax-Highlighting) bricht Zeilen an der Konsolenbreite um
    und schneidet lange Werte ab. Das Ergebnis ist dann kein valides JSON mehr,
    obwohl der Tool-Vertrag "JSON" lautet. Andere Tools parsen diesen String
    weiter (``capsule`` → ``explain``, ``tests_for_symbol`` → ``impact``,
    ``_analyze_file_complexity_single`` → ``complexity``), deshalb muss hier
    roher ``json.dumps`` stehen. Anzeige-Formatierung gehört in ``fmt_code``.
    """
    return json.dumps(data, indent=2, ensure_ascii=False)


# ═══════════════════════════════════════════════════════════════════
# Report-Ausgabe (modusabhängig)
# ═══════════════════════════════════════════════════════════════════

#: Ab dieser Eintragszahl zeigt das Panel nur noch eine Zusammenfassung.
#: Ein Panel mit 200 Zeilen ist weder lesbar noch billiger als JSON.
_REPORT_PANEL_MAX_ITEMS = 20


def _report_summary(data: dict) -> dict:
    """Kürzt lange Listen für die Panel-Darstellung (JSON bleibt vollständig)."""
    summary: dict = {}
    for key, value in data.items():
        if isinstance(value, list) and len(value) > _REPORT_PANEL_MAX_ITEMS:
            summary[key] = f"[{len(value)} Einträge — format=json zeigt alle]"
        else:
            summary[key] = value
    return summary


def _report_renderable(data: Any):
    """Baut aus einem Report-Wert ein Rich-Element (Tabelle oder Text)."""
    if isinstance(data, dict):
        return _dict_to_table(_report_summary(data), title="")
    if isinstance(data, list):
        if not data:
            return Panel("(leer)")
        rows = [row for row in data if isinstance(row, dict)]
        if not rows:
            return Panel(_cell(data[: _REPORT_PANEL_MAX_ITEMS]))
        table = Table(show_header=True, header_style=STYLE_TITLE)
        for column in rows[0].keys():
            table.add_column(_escape(str(column)))
        for row in rows[:_REPORT_PANEL_MAX_ITEMS]:
            table.add_row(*(_cell(row.get(col, "")) for col in rows[0].keys()))
        if len(rows) > _REPORT_PANEL_MAX_ITEMS:
            table.caption = f"{len(rows)} Einträge — format=json zeigt alle"
        return table
    return Panel(_cell(data))


def fmt_report(data: Any, title: str = "") -> str:
    """Modusabhängige Ausgabe für Berichts-Ops.

    ``json_mode()`` → JSON (Maschinen-Vertrag), sonst ein Rich-Panel. Damit
    erfüllt der dokumentierte ``format="panel"``-Pfad endlich seine Zusage
    (Runde-6-Befund 9059f012).

    NICHT für Ops verwenden, deren Rückgabe ein anderes Tool weiterparst
    (``capsule``, ``complexity``, ``impact``, ``search_by_error``,
    ``symbols``) — dort bricht der Panel-Zweig das ``json.loads`` des
    Aufrufers. Die Liste steht in ``tests/test_chain_contract.py``.
    """
    if json_mode():
        return fmt_json(data)
    return _capture(Panel(
        _report_renderable(data),
        title=title or "📊 Report",
        border_style=STYLE_TITLE,
        box=rich_box.ROUNDED,
    ))


def fmt_result(data: dict, title: str = "✅ Success", raw: bool = False) -> str:
    """Ergebnis als Panel (Default) oder als maschinenlesbares JSON (``raw``).

    Interne Aufrufer (``hooks``, ``test_coverage``, ``impact``) brauchen Daten,
    keine Panels. Statt in jedem Tool ein eigenes ``if _raw`` zu bauen, laeuft
    das hier zusammen — und kann nicht wieder auseinanderlaufen.
    ``raw=False`` erzwingt das Panel nur, wenn nicht schon der Agenten-Modus
    aktiv ist.
    """
    if raw or json_mode():
        return fmt_json(data)
    return fmt_ok(data, title=title)


def _strip_ansi(text: str) -> str:
    """Remove ANSI codes from formatted output (für Tests)."""
    from rich.ansi import AnsiDecoder
    decoder = AnsiDecoder()
    return "".join(segment.plain for segment in decoder.decode(text))
