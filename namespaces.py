"""Namespace tool fusion (P3.3) — 8 dispatcher tools instead of 84 individual ones.

Why
---
Every request ships all tool schemas. 70 ``code_*`` schemas cost far more context
than they earn: in practice a handful of families are used (search/read, LSP
navigation, graph analysis, editing, review, git history, meta). Publishing one
dispatcher per family with an ``op`` enum keeps every capability but shrinks the
schema payload.

Invariants
----------
* Nothing is lost: each op maps 1:1 to a former tool (``code_<op>``); a test
  asserts that the union of all ops equals the real registration catalog.
* Parameters of a namespace are the *union of the real schemas* of its ops, so no
  argument disappears. Required-argument checks are done per op at dispatch time
  and report exactly what is missing.
* Reversible: ``CODE_INTEL_NAMESPACES=0`` restores the legacy 1:1 registration.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Callable, Optional

from ._fmt import json_mode, reset_output_mode, set_output_mode
from ._limits import MAX_OUTPUT_BYTES, cap_output, infer_reason_code
from .tools import op_meta

logger = logging.getLogger(__name__)

#: Obergrenze fuer ``op="batch"`` — schuetzt vor einer Lawine in einem Call.
_MAX_BATCH = 10

#: Werte, die ``format`` als Ausgabemodus meint. Alles andere bleibt im Payload
#: und wird von ``ignored_fields`` gemeldet (R10-13).
_OUTPUT_MODES = frozenset({
    "json", "data", "machine", "raw", "structured",
    "panel", "rich", "text", "human", "pretty",
    "true", "false", "1", "0", "yes", "no", "on", "off",
})

TOOLSET = "agentiker_code_intel"
ENV_FLAG = "CODE_INTEL_NAMESPACES"

# op value -> former tool name is always f"code_{op}".
GROUPS: dict[str, dict[str, Any]] = {
    "code_search": {
        "description": (
            "Search and understand code: AST search, symbol indexes, overviews, "
            "capsules. Start here for 'where is X / what does this file contain'. "
            "Prefer over terminal grep. "
            "search: grep replacement · find: keyword/NL search (BM25+graph) · "
            "symbols: file defs · overview: file map · capsule: sig + references."
        ),
        "ops": ["search", "find", "symbols", "overview", "query", "search_by_error", "todo_finder", "capsule", "explain"],
    },
    "code_lsp": {
        "description": (
            "Language-server navigation and refactoring primitives: definition, "
            "references, hover, diagnostics, document symbols, completion, type "
            "hierarchy, plus prepare_rename. "
            "diagnostics: errors for a file · references: who uses this symbol "
            "· definition: where defined."
        ),
        "ops": [
            "definition",
            "references",
            "hover",
            "implementations",
            "type_definition",
            "type_hierarchy",
            "diagnostics",
            "document_symbols",
            "completion",
            "signatures",
            "highlight",
            "folding_range",
            "semantic_tokens",
            "prepare_rename",
        ],
    },
    "code_graph": {
        "description": (
            "Structure and impact analysis: callers/callees, call hierarchy, blast "
            "radius, impact, dependency graphs, import cycles, hot paths, complexity. "
            "Use before changing a symbol. "
            "callers: who calls it (path+symbol|line) · "
            "impact: what breaks if changed."
        ),
        "ops": [
            "callers",
            "callees",
            "call_hierarchy",
            "blast_radius",
            "impact",
            "dependency_graph",
            "graph_query",
            "cycle_detector",
            "hot_paths",
            "complexity",
            "diagram_symbol",
        ],
    },
    "code_edit": {
        "description": (
            "AST-aware writes: refactor, rename, replace_body, insert/move/delete, "
            "format, migration. dry_run=True first. "
            "rename: symbol rename (path+symbol+new_name) · "
            "replace_body: swap any definition — function, class, module constant "
            "(new_body = full definition/assignment)."
        ),
        "ops": [
            "refactor",
            "batch_refactor",
            "rename",
            "replace_body",
            "insert_before",
            "insert_after",
            "move",
            "safe_delete",
            "format",
            "migration",
        ],
    },
    "code_review": {
        "description": (
            "Review and quality gates: code review between git refs, diff analysis, "
            "PR impact, security scan, unused code, duplicates, tests covering a "
            "symbol, UI coverage gaps. "
            "diff_analysis: review a diff · unused_finder: dead code · "
            "tests_for_symbol: tests covering a symbol."
        ),
        "ops": [
            "review_assistant",
            "diff_analysis",
            "pr_impact",
            "security_scan",
            "unused_finder",
            "duplicates",
            "tests_for_symbol",
            "ui_gap",
        ],
    },
    "code_git": {
        "description": (
            "Repository history: blame (line or file), uncommitted diffs, per-symbol "
            "history, symbol timeline. "
            "git_blame: who last touched a line · "
            "git_log_symbol: symbol history."
        ),
        "ops": ["git_blame", "git_diff_file", "git_log_symbol", "timeline"],
    },
    "code_meta": {
        "description": (
            "Meta and generation: build/refresh the project index, export a project "
            "overview, dependency risk, framework detection, workspace symbols/summary, "
            "docstring and test generation. "
            "index: build the project index · workspace_symbols: find a symbol "
            "across the workspace · repo_map: token-budgeted PageRank overview."
        ),
        "ops": [
            "index",
            "repo_map",
            "export",
            "dependency_risk",
            "workspace_symbols",
            "workspace_summary",
            "framework",
            "docstring_generate",
            "generate_tests",
        ],
    },
    "bughunt": {
        "description": (
            "Bug-hunt sessions and pattern scanning: start a session, scan a project "
            "against 67 built-in patterns or presets, record/triage/verify findings, "
            "generate fixes, reports and exports, manage custom patterns."
        ),
        "ops": [
            "start", "finding", "list", "close", "delete", "scan", "triage",
            "verify", "fix", "report", "export", "history", "pattern", "stats",
        ],
    },
}

#: Ops-Diaet 0.6.162 (references/ops-diaet-2026-12.md): reine Editor-Ops werden
#: nicht mehr im Schema angeboten (kein Agenten-Nutzen in Hermes, 30 d: 0 Calls).
#: Die Single-Tool-Handler bleiben unveraendert erreichbar (Legacy-Modus/Tests).
_EDITOR_ONLY_OPS = frozenset({
    "inlay_hints", "inline_values", "selection_range", "code_lens",
    "linked_editing", "document_links", "folding_range",
})

#: Kern-Ops (30 d: >=5 Calls, klarer Alltag); alles andere einer code-Gruppe ausser
#: _EDITOR_ONLY_OPS ist "advanced" und bleibt per ``op=advanced subop=<op>``
#: erreichbar (Help listet alle). bughunt hat keinen Eintrag -> alle Ops Kern.
_CORE_OPS: dict[str, tuple[str, ...]] = {
    "code_search": ("search", "find", "symbols", "overview", "capsule", "todo_finder"),
    "code_lsp": ("definition", "references", "hover", "diagnostics"),
    "code_graph": ("callers", "dependency_graph"),
    "code_edit": ("refactor", "batch_refactor", "rename", "replace_body", "insert_before"),
    "code_review": ("diff_analysis",),
    "code_git": ("git_blame",),
    "code_meta": ("index", "workspace_symbols", "repo_map"),
}


def _advanced_ops(group: str) -> list[str]:
    """Ops einer Gruppe, die im Schema nur ueber ``op=advanced subop=<op>`` laufen.

    0.6.168 (t5, Plan codeintel-auto-begleiter): Schema voll — jede Gruppen-Op
    (ausser den 7 Editor-Ops) steht direkt im Enum; es gibt nichts Zurueckgehaltenes
    mehr. Die Funktion bleibt fuer die Help-Texte erhalten und liefert leer.
    """
    return []


#: Legacy-Einzelnamen-Praefix je Domain (bughunt heisst ``bug_hunt_*`` mit
#: Unterstrich; die code-Gruppen heissen ``code_<op>``).
DOMAIN_PREFIXES: dict[str, tuple[str, ...]] = {
    "bughunt": ("bug_hunt_",),
}


def _op_tool_name(group: str, op: str) -> str:
    """Name des Legacy-Einzeltools fuer ``(group, op)``."""
    if group == "bughunt":
        return f"bug_hunt_{op}"
    return f"code_{op}"


_CATALOG: dict[str, dict[str, Any]] | None = None
#: Katalog je Registrier-Paar. Vorher gab es genau **einen** Cache: ein Test,
#: der nach ``reset_catalog()`` mit einem anderen LSP-Registrar baute
#: (``lsp.handlers.register_lsp_tools`` statt ``_register_lsp_and_cache``),
#: ueberschrieb den Katalog fuer alle spaeteren Aufrufe. Unter xdist fiel dann
#: in einem Worker ``code_meta op=workspace_symbols`` als "unknown op" aus —
#: ordnungsabhaengig, je Lauf andere Tests (R42-Nebenfund).
_CATALOGS: dict[tuple[str, ...], dict[str, dict[str, Any]]] = {}


def namespaces_enabled() -> bool:
    """Namespace-Dispatcher nur auf Wunsch; Default ist die Deferred-Einzeltool-Flaeche.

    ``CODE_INTEL_NAMESPACES=1|true|yes|on|dispatcher`` schaltet die 8
    Dispatcher-Tools ein (A/B-Arm); alles andere (auch ungesetzt) laesst die
    Legacy-Einzeltools registrieren, die Hermes per tool_search deferriert.
    """
    raw = os.environ.get(ENV_FLAG, "").strip().lower()
    return raw in {"1", "true", "yes", "on", "dispatcher", "namespaces"}


class _Catalog:
    """Minimal ctx stand-in that only records tool registrations."""

    def __init__(self) -> None:
        self.tools: dict[str, dict[str, Any]] = {}

    def register_tool(
        self,
        name: str | None = None,
        toolset: str | None = None,
        schema: dict | None = None,
        handler: Callable | None = None,
        description: str = "",
        **kwargs: Any,
    ) -> None:
        if name:
            self.tools[name] = {
                "schema": schema or {},
                "handler": handler,
                "description": description,
            }

    def __getattr__(self, item: str) -> Callable[..., None]:
        # Commands/hooks/steering calls are irrelevant while collecting schemas.
        def _noop(*args: Any, **kwargs: Any) -> None:
            return None

        return _noop


def _registrar_key(fn: Callable[..., Any]) -> str:
    """Stabiler Schluessel je Registrar (Modul + Qualname)."""
    return f"{getattr(fn, '__module__', '')}.{getattr(fn, '__qualname__', repr(fn))}"


def build_catalog(
    register_ast: Callable[[Any], None],
    register_lsp: Callable[[Any], None],
    register_bughunt: Callable[[Any], None] | None = None,
) -> dict[str, dict[str, Any]]:
    """Replay the legacy registrations into a recorder and return name -> tool.

    Der Cache haengt am Registrar-Paar: verschiedene Registrierer liefern
    verschiedene Kataloge, und ein geteilter Cache liess den zuletzt gebauten
    fuer alle gelten (siehe :data:`_CATALOGS`).
    """
    global _CATALOG
    key = (
        _registrar_key(register_ast),
        _registrar_key(register_lsp),
        _registrar_key(register_bughunt) if register_bughunt is not None else "",
    )
    cached = _CATALOGS.get(key)
    if cached is not None:
        _CATALOG = cached
        return cached

    collector = _Catalog()
    register_ast(collector)
    register_lsp(collector)
    if register_bughunt is not None:
        register_bughunt(collector)
    _CATALOGS[key] = collector.tools
    _CATALOG = collector.tools
    logger.debug("code_intel namespaces: catalog built with %d tools", len(_CATALOG))
    return _CATALOG


def reset_catalog() -> None:
    """Drop all cached catalogs (tests)."""
    global _CATALOG
    _CATALOG = None
    _CATALOGS.clear()


#: Felder, bei denen zwei Ops denselben Namen fuer verschiedene Wertebereiche
#: benutzen. Seit 0.6.64 ist das **keine Whitelist mehr**: :func:`_param_meta`
#: erkennt den Konflikt selbst (beide Seiten haben ein ``enum`` und die Listen
#: sind verschieden). ``code_graph.direction`` ist fuer ``op=dependency_graph``
#: eine Mermaid-Richtung (LR/TD), fuer ``op=call_hierarchy`` die Rufrichtung
#: (incoming/outgoing/both). Ohne Union stand nur ``LR|TD`` im Schema und ein
#: korrekter Aufruf scheiterte (R9-03). Die Menge bleibt als Dokumentation
#: bestehender Konflikte und als Testanker.
_ENUM_CONFLICT_FIELDS = frozenset({"direction"})


def _param_meta(
    catalog: dict[str, dict[str, Any]], ops: list[str], group: str = "code"
) -> dict[str, dict]:
    """Union of the real parameter schemas of all ops.

    Bei gleichnamigen Feldern gewinnt die laengste Beschreibung. Haben beide
    Seiten ein ``enum`` und unterscheiden sich die Listen, wird vereinigt und
    die Beschreibung als Kurzform neu geschrieben — sonst beschreibt sie nur
    den einen Op und ist fuer den anderen falsch.

    Die Erkennung ist generisch (R10-B10): vorher galt das nur fuer die
    handgepflegte Whitelist :data:`_ENUM_CONFLICT_FIELDS`, jeder neue Konflikt
    kam still als falsches Enum an und lehnte gueltige Werte ab.
    """
    meta: dict[str, dict] = {}
    for op in ops:
        params = (catalog.get(_op_tool_name(group, op), {}).get("schema") or {}).get("parameters") or {}
        for key, spec in (params.get("properties") or {}).items():
            if key == "op":
                continue
            existing = meta.get(key)
            if existing is None:
                meta[key] = dict(spec)
                continue
            merged = dict(spec)
            if len(str(existing.get("description", ""))) > len(
                str(spec.get("description", ""))
            ):
                merged = dict(existing)
            ex_enum = list(existing.get("enum") or [])
            sp_enum = list(spec.get("enum") or [])
            merged_enum = list(dict.fromkeys(ex_enum + sp_enum))
            conflict = bool(ex_enum and sp_enum and ex_enum != sp_enum)
            if merged_enum and (conflict or key in _ENUM_CONFLICT_FIELDS):
                merged["enum"] = merged_enum
                if conflict:
                    merged["description"] = "|".join(merged_enum)
            meta[key] = merged
    # R56-23: ``format`` ist op-eigen (dependency_graph: json|tree|mermaid,
    # call_hierarchy: json|tree). Eine Union verspricht dem einen Op die Werte
    # des anderen; die Gruppen-Pruefung lehnte damit gueltige Werte mit der
    # falschen Liste ab („valid: json, tree, mermaid" fuer call_hierarchy).
    # Bei uneinheitlichen Op-Enums bleibt das Enum weg — das Op prueft sein
    # eigenes (op=help query=<op> zeigt es), Einzel-Op-Gruppen behalten es.
    fmt_enums = set()
    fmt_with_enum = 0
    for op in ops:
        params = (catalog.get(_op_tool_name(group, op), {}).get("schema") or {}).get("parameters") or {}
        fmt_spec = (params.get("properties") or {}).get("format")
        if isinstance(fmt_spec, dict) and fmt_spec.get("enum"):
            fmt_enums.add(tuple(str(a) for a in fmt_spec["enum"]))
            fmt_with_enum += 1
    # R57-10: nur report/export (2 von 14 bughunt-Ops) deklarieren ein
    # format-Enum — ops ohne format tragen kein Tupel bei, len(fmt_enums) war
    # 1 und das Enum galt fuer die ganze Gruppe. Gilt nur, wenn ALLE Ops der
    # Gruppe dasselbe Enum deklarieren.
    if (
        isinstance(meta.get("format"), dict)
        and (len(fmt_enums) > 1 or fmt_with_enum < len(ops))
    ):
        meta["format"].pop("enum", None)
        meta["format"]["description"] = "op-eigenes format; Werte je Op: op=help query=<op>"
    return meta


def _default_project_path() -> str:
    """Ordner des aktiven Projekts, wenn ``project_default_path`` an ist (sonst "")."""
    try:
        from ._settings import get_setting

        if not get_setting("project_default_path"):
            return ""
    except Exception:  # noqa: BLE001 — Setting darf den Dispatcher nie brechen
        return ""
    try:
        from . import projects_bridge

        return projects_bridge.active_project_path()
    except Exception:  # noqa: BLE001
        return ""


def _error(msg: str, hint: str = "", reason_code: str = "") -> str:
    """Error payload — JSON, so callers can parse it like every other tool.

    ``hint`` traegt den Registry-Text des betroffenen op (Pflichtfelder, Beispiel,
    Caps). Ein schwaches Modell soll den Fehler in einem Schritt korrigieren koennen,
    statt zu raten — der Maschinenpfad bleibt trotzdem JSON. ``reason_code``
    macht die Fehlerklasse maschinenlesbar (missing_field|invalid_param|...).
    """
    payload: dict[str, Any] = {"status": "error", "error": msg, "message": msg}
    if hint:
        payload["help"] = hint
    if reason_code:
        payload["reason_code"] = reason_code
    return json.dumps(payload, ensure_ascii=False)


def _help_payload(text: str) -> str:
    """``op=help`` liefert JSON wie jeder andere Pfad (statt Prosa)."""
    return json.dumps({"status": "ok", "help": text}, ensure_ascii=False)


def _schema_op_meta(
    catalog: dict[str, dict[str, Any]], group: str, op: str
) -> dict[str, Any]:
    """Pflicht-/Optional-Felder einer Op direkt aus dem registrierten Schema.

    ``op_meta`` beschreibt nur die ``code_*``-Gruppen. Fuer bughunt lieferte
    ``op_meta.get(op)`` bei Namensgleichheit fremde Daten (``export`` ->
    code_meta) oder gar nichts (``list``) — Pflichtfelder kamen damit aus der
    falschen Op.
    """
    tool = catalog.get(_op_tool_name(group, op)) or {}
    schema = tool.get("schema") or {}
    params = schema.get("parameters") or {}
    props = params.get("properties") or {}
    required = [str(r) for r in (params.get("required") or [])]
    optional = [k for k in props if k not in required and k != "op"]
    return {
        "description": str(schema.get("description") or ""),
        "required": required,
        "optional": optional,
        "props": props,
    }


def _schema_example(op: str, props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    """Minimales Beispiel aus den Pflichtfeldern des Schemas."""
    example: dict[str, Any] = {"op": op}
    for key in required:
        spec = props.get(key) or {}
        if spec.get("enum"):
            example[key] = spec["enum"][0]
        elif spec.get("type") == "array":
            example[key] = ["..."]
        elif spec.get("type") == "boolean":
            example[key] = True
        elif spec.get("type") in ("integer", "number"):
            example[key] = spec.get("default", 1)
        else:
            example[key] = "<wert>"
    return example


def _schema_help(catalog: dict[str, dict[str, Any]], group: str, op: str) -> str:
    """Kurztext fuer ``op=help query=<op>`` einer Gruppe ohne ``op_meta``-Tabelle."""
    if not catalog.get(_op_tool_name(group, op)):
        return f"unbekannter op {op!r} in Gruppe {group}."
    meta = _schema_op_meta(catalog, group, op)
    caps = op_meta.caps_for(op)
    lines = [
        f"op={op}  (tool {group})",
        f"  required: {', '.join(meta['required']) or '-'}",
        f"  optional: {', '.join(meta['optional']) or '-'}",
        f"  example:  {_schema_example(op, meta['props'], meta['required'])}",
    ]
    desc = " ".join(meta["description"].split())
    if desc:
        lines.append(f"  what:     {desc[:300]}")
    lines.append(
        f"  limits:   max_items={caps.get('max_items')}, max_tokens={caps.get('max_tokens')}"
    )
    return "\n".join(lines)


def _op_help(group: str, op: str, catalog: dict[str, dict[str, Any]]) -> str:
    """Op-Hilfe je Gruppe: code aus ``op_meta``, alle anderen aus dem Schema."""
    if group == "bughunt":
        return _schema_help(catalog, group, op)
    return op_meta.help_text(op)


def _group_help(
    group: str,
    ops: list[str],
    catalog: dict[str, dict[str, Any]] | None = None,
) -> str:
    """Kompakte Uebersicht einer Gruppe fuer ``op=help`` (ohne Beispiel-Rauschen)."""
    adv_set = set(_advanced_ops(group))
    lines = [f"{group}: {len(ops)} ops — op=help query=<op> zeigt Pflichtfelder, Beispiel und Caps."]
    if adv_set:
        lines[0] += " Advanced: op=advanced subop=<op>."
    if group == "bughunt":
        lines.append(
            '  op=batch  {ops: [{"op": "list"}, {"op": "stats"}], hunt_id: "..."} — '
            "mehrere Ops dieser Gruppe in einem Call"
        )
    else:
        lines.append(
            '  op=batch  {ops: [{"op": "overview"}, {"op": "symbols"}], path: "..."} — '
            "mehrere Ops dieser Gruppe in einem Call"
        )
    for op in ops:
        advanced = op in adv_set
        if group == "bughunt":
            meta = _schema_op_meta(catalog or {}, group, op)
            req = ", ".join(meta["required"]) or "-"
            lines.append(f"  op={op}  required: {req}")
            continue
        meta = op_meta.get(op)
        if meta is None:  # pragma: no cover - vom Konsistenztest abgedeckt
            lines.append(f"  op={op}")
            continue
        req = ", ".join(meta.required) or "-"
        suffix = "  (advanced)" if advanced else ""
        lines.append(f"  op={op}  tier {meta.tier}  required: {req}{suffix}")
    hints = _foreign_group_hints(group, ops)
    if hints:
        lines.append(f"  andere Gruppe (op nur dort): {hints}")
    return "\n".join(lines)


#: Op-Namen, bei denen das Modell die falsche Gruppe ruft oder die leicht zu
#: verwechseln sind (30 d: code_search op=references/diagnostics, code_graph
#: op=type_hierarchy). Der Host validiert das Enum vor dem Handler; die
#: Gruppenhilfe ist der Ort fuer den Hinweis.
_CROSS_GROUP_HINT_OPS = frozenset({
    "definition", "references", "hover", "diagnostics", "type_hierarchy",
    "callers", "callees", "impact", "workspace_symbols", "rename",
    "replace_body", "git_blame", "diff_analysis", "unused_finder",
})

#: Default-Op, wenn der Aufrufer gar keine op mitschickt ("" oder "-").
#: Messbasis 30d: 8 Calls mit op '-' auf code_search.
_DEFAULT_OPS: dict[str, str] = {"code_search": "search"}


def _append_forward_note(result: Any, note: str) -> str:
    """Haengt einen Umleitungs-/Default-Satz an eine Handler-Antwort an."""
    if isinstance(result, dict):
        data = dict(result)
        _old = data.get("note")
        data["note"] = f"{_old} {note}".strip() if _old else note
        return json.dumps(data, ensure_ascii=False)
    text = str(result)
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return text.rstrip() + "\n" + note
    if isinstance(data, dict):
        _old = data.get("note")
        data["note"] = f"{_old} {note}".strip() if _old else note
        return json.dumps(data, ensure_ascii=False)
    return text.rstrip() + "\n" + note


def _registered_ops(group: str, catalog: dict[str, dict[str, Any]]) -> list[str]:
    return [
        op for op in GROUPS[group]["ops"]
        if _op_tool_name(group, op) in catalog and op not in _EDITOR_ONLY_OPS
    ]


def _cross_group_owners(op: str, group: str, catalog: dict[str, dict[str, Any]]) -> list[str]:
    """Alle anderen Gruppen, die ``op`` exakt besitzen (t7)."""
    return [
        other for other in GROUPS
        if other != group and op in _registered_ops(other, catalog)
    ]


def _cross_group_owner(op: str, group: str, catalog: dict[str, dict[str, Any]]) -> str:
    """Gruppe, in der ``op`` existiert (genau eine), sonst "" (t7)."""
    owners = _cross_group_owners(op, group, catalog)
    return owners[0] if len(owners) == 1 else ""


def _foreign_group_hints(group: str, ops: list[str]) -> str:
    own = set(ops)
    parts: list[str] = []
    for other, cfg in GROUPS.items():
        if other == group:
            continue
        names = [
            op for op in cfg.get("ops", [])
            if op in _CROSS_GROUP_HINT_OPS and op not in own
        ]
        if names:
            parts.append(f"{', '.join(names)} -> {other}")
    return " \u00b7 ".join(parts)


def _compact_result(result: Any) -> Any:
    """Entfernt Panel-Duplikate aus einem JSON-Ergebnis (Agenten-Pfad).

    Mehrere Tools liefern neben den Daten ein fertig formatiertes
    ``formatted``-Feld — derselbe Inhalt nochmal als Textblock. Für Menschen
    ist das praktisch, für einen Agenten sind es bezahlte Doppel-Tokens.
    Nur der Dispatcher räumt das weg; die Einzeltools und ihre Tests bleiben
    unverändert.

    Ab 6000 Zeichen wird kompakt serialisiert (ohne ``indent``): bei großen
    Ergebnissen ist der Einzug reiner Whitespace-Overhead.
    """
    if not isinstance(result, str):
        return result
    text = result.strip()
    if not text or text[0] not in "{[":
        return result
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return result
    if isinstance(data, dict) and "formatted" in data:
        data.pop("formatted", None)
    compact = json.dumps(data, ensure_ascii=False)
    if len(compact) > 6000:
        return compact
    return json.dumps(data, indent=2, ensure_ascii=False)


def _narrow_fields(tool: dict) -> str:
    """Feldnamen, mit denen sich die Antwort dieses Ops verkleinern laesst.

    Der Hinweistext war fest verdrahtet (``path=, depth=, limit=``) und nannte
    bei ``code_search`` ein Feld, das es dort nicht gibt (R9C-12). Jetzt kommen
    die Namen aus dem Schema des Ops; Pflichtfelder (``path``) werden nicht als
    Verkleinerungshebel genannt (t6: "narrow with path=" war sinnlos, weil path
    Pflicht ist).
    """
    schema = tool.get("schema") or {}
    params = schema.get("parameters") or {}
    props = params.get("properties") or {}
    required = set(params.get("required") or ())
    names = [
        name for name in props
        if name not in ("op", "format") and name not in required
    ]
    return ", ".join(f"{name}=" for name in names[:4]) or "pattern="


def _narrow_hint(group: str, op: str, tool: dict) -> str:
    """Opspezifischer Verkleinerungs-Hinweis fuer truncated-Antworten (t6)."""
    if group == "code_search" and op == "symbols":
        return "pattern=<substr> oder kind=<kind>"
    if group == "code_search" and op == "overview":
        return "depth=0|1|2 oder language="
    return f"narrow with {_narrow_fields(tool)}"


def _reconcile_count(out: str) -> str:
    """R9A-11: ``count`` muss zur gelieferten Liste passen.

    ``overview`` zaehlt vor dem Cap (50), der Cap kuerzt ``files`` auf 11 — der
    Agent liest "50 Dateien" und bekommt 11. Bei einer gekuerzten Antwort
    wandert der alte Wert nach ``count_before_truncation``.
    """
    try:
        data = json.loads(out)
    except (TypeError, ValueError):
        return out
    if not isinstance(data, dict) or not data.get("truncated"):
        return out
    files = data.get("files")
    count = data.get("count")
    changed = False
    if (
        isinstance(files, list)
        and isinstance(count, int)
        and not isinstance(count, bool)
        and count != len(files)
    ):
        data["count_before_truncation"] = count
        data["count"] = len(files)
        changed = True
    # R53-17: overview zaehlte ok_count/failed_count vor der Kappung; nach
    # dem Cap passten sie nicht mehr zu den gelieferten `files`.
    if isinstance(files, list) and (
        isinstance(data.get("ok_count"), int)
        or isinstance(data.get("failed_count"), int)
    ):
        delivered_ok = sum(
            1 for f in files if isinstance(f, dict) and f.get("status") == "ok"
        )
        delivered_failed = len(files) - delivered_ok
        ok_count = data.get("ok_count")
        failed_count = data.get("failed_count")
        if (
            isinstance(ok_count, int)
            and not isinstance(ok_count, bool)
            and ok_count != delivered_ok
        ):
            data["ok_count_before_truncation"] = ok_count
            data["ok_count"] = delivered_ok
            changed = True
        if (
            isinstance(failed_count, int)
            and not isinstance(failed_count, bool)
            and failed_count != delivered_failed
        ):
            data["failed_count_before_truncation"] = failed_count
            data["failed_count"] = delivered_failed
            changed = True
    # R43-P2 (C3): dasselbe fuer ``symbol_count``. ``symbols``/``document_symbols``
    # meldeten 300 Symbole und lieferten 45 — der Agent hielt die Liste fuer
    # vollstaendig, weil der Deckel nur in ``truncated`` stand.
    symbols = data.get("symbols")
    symbol_count = data.get("symbol_count")
    if (
        isinstance(symbols, list)
        and isinstance(symbol_count, int)
        and not isinstance(symbol_count, bool)
        and symbol_count != len(symbols)
    ):
        data["symbol_count_before_truncation"] = symbol_count
        data["symbol_count"] = len(symbols)
        changed = True
    # R52-24: refactor zaehlte match_count/files_changed vor der Kappung.
    # `match_count 600` neben 20 gelieferten changes und `files_changed 30`
    # neben 5 results waren falsche Zusagen.
    results = data.get("results")
    if isinstance(results, list):
        refactor_results = any(
            isinstance(r, dict) and "changes" in r for r in results
        )
        if refactor_results:
            match_count = data.get("match_count")
            if isinstance(match_count, int) and not isinstance(match_count, bool):
                delivered_changes = sum(
                    len(r.get("changes") or [])
                    for r in results
                    if isinstance(r, dict)
                )
                if delivered_changes != match_count:
                    data["match_count_before_truncation"] = match_count
                    data["match_count"] = delivered_changes
                    changed = True
            files_changed = data.get("files_changed")
            if isinstance(files_changed, int) and not isinstance(files_changed, bool):
                delivered_files = sum(
                    1
                    for r in results
                    if isinstance(r, dict)
                    and ((r.get("changes") or []) or r.get("match_count"))
                )
                if delivered_files != files_changed:
                    data["files_changed_before_truncation"] = files_changed
                    data["files_changed"] = delivered_files
                    changed = True
    elif isinstance(data.get("changes"), list):
        match_count = data.get("match_count")
        changes = data["changes"]
        if (
            isinstance(match_count, int)
            and not isinstance(match_count, bool)
            and match_count != len(changes)
        ):
            data["match_count_before_truncation"] = match_count
            data["match_count"] = len(changes)
            changed = True
    # R52-24: duplicates — Gruppenanzahl und Gruppengroesse nach dem Deckel.
    duplicates = data.get("duplicates")
    if isinstance(duplicates, list):
        total_groups = data.get("total_duplicate_groups")
        if (
            isinstance(total_groups, int)
            and not isinstance(total_groups, bool)
            and total_groups != len(duplicates)
        ):
            data["total_duplicate_groups_before_truncation"] = total_groups
            data["total_duplicate_groups"] = len(duplicates)
            changed = True
        for group in duplicates:
            if not isinstance(group, dict):
                continue
            functions = group.get("functions")
            size = group.get("size")
            if (
                isinstance(functions, list)
                and isinstance(size, int)
                and not isinstance(size, bool)
                and size != len(functions)
            ):
                group["size_before_truncation"] = size
                group["size"] = len(functions)
                changed = True
    # R53-16: search_by_error zaehlt `total` vor dem max_items-Deckel; die
    # gelieferten Findings stehen in `results` (Dict aus Listen).
    results_obj = data.get("results")
    if isinstance(results_obj, dict) and "error_type" in data:
        delivered_findings = sum(
            len(v) for v in results_obj.values() if isinstance(v, list)
        )
        total = data.get("total")
        if (
            isinstance(total, int)
            and not isinstance(total, bool)
            and total != delivered_findings
        ):
            data["total_before_truncation"] = total
            data["total"] = delivered_findings
            changed = True
    # R53-16: complexity setzte `returned` vor der Byte-Kappung der hotspots.
    hotspots = data.get("hotspots")
    returned = data.get("returned")
    if (
        isinstance(hotspots, list)
        and isinstance(returned, int)
        and not isinstance(returned, bool)
        and returned != len(hotspots)
    ):
        data["returned_before_truncation"] = returned
        data["returned"] = len(hotspots)
        changed = True
    # R53-16: git_blame zaehlte blamed_lines vor der Kappung von `lines`.
    blame_lines = data.get("lines")
    blamed = data.get("blamed_lines")
    if (
        isinstance(blame_lines, list)
        and isinstance(blamed, int)
        and not isinstance(blamed, bool)
        and blamed != len(blame_lines)
    ):
        data["blamed_lines_before_truncation"] = blamed
        data["blamed_lines"] = len(blame_lines)
        changed = True
    # R53-16: workspace_symbols setzte total_returned vor der Kappung von
    # `symbols`.
    returned_ws = data.get("total_returned")
    if (
        isinstance(symbols, list)
        and isinstance(returned_ws, int)
        and not isinstance(returned_ws, bool)
        and returned_ws != len(symbols)
    ):
        data["total_returned_before_truncation"] = returned_ws
        data["total_returned"] = len(symbols)
        changed = True
    # R54-12: bughunt pattern/history meldeten count vor der Kappung der Liste.
    # R55-07: `findings` (bughunt op=list) fehlte hier — 21/60 geliefert, count 60.
    for list_key in ("patterns", "sessions", "findings"):
        items = data.get(list_key)
        counted = data.get("count")
        if (
            isinstance(items, list)
            and isinstance(counted, int)
            and not isinstance(counted, bool)
            and counted != len(items)
        ):
            data["count_before_truncation"] = counted
            data["count"] = len(items)
            changed = True
    # R55-07: bughunt op=list — open_count und counts_by_severity zaehlten
    # ebenfalls vor dem Deckel.
    _findings = data.get("findings")
    if isinstance(_findings, list):
        _delivered_open = sum(
            1 for f in _findings
            if isinstance(f, dict) and str(f.get("status") or "open") == "open"
        )
        _open_count = data.get("open_count")
        if (
            isinstance(_open_count, int)
            and not isinstance(_open_count, bool)
            and _open_count != _delivered_open
        ):
            data["open_count_before_truncation"] = _open_count
            data["open_count"] = _delivered_open
            changed = True
        _sev_counts = data.get("counts_by_severity")
        if isinstance(_sev_counts, dict):
            _delivered_sev = {str(k): 0 for k in _sev_counts}
            for _f in _findings:
                if not isinstance(_f, dict):
                    continue
                _sev = str(_f.get("severity") or "").upper()
                if _sev in _delivered_sev:
                    _delivered_sev[_sev] += 1
            if _delivered_sev != _sev_counts:
                data["counts_by_severity_before_truncation"] = dict(_sev_counts)
                data["counts_by_severity"] = _delivered_sev
                changed = True
    # R55-14: zweistufige Kappung (limit + Byte-Cap). cap_output legt die erste
    # Stufe unter truncated_before_cap ab; das Top-Level-truncated beschrieb nur
    # die zweite (of=50 bei total_sessions=60). of/dropped auf die Gesamtzahl.
    _tb = data.get("truncated_before_cap")
    _tr = data.get("truncated")
    _sessions = data.get("sessions")
    if (
        isinstance(_tb, dict)
        and isinstance(_tr, dict)
        and isinstance(_sessions, list)
        and _tb.get("scope") == "sessions"
    ):
        _prior_of = _tb.get("of")
        if (
            isinstance(_prior_of, int)
            and not isinstance(_prior_of, bool)
            and _prior_of >= len(_sessions)
        ):
            _merged = dict(_tr)
            _merged["of"] = _prior_of
            _merged["dropped"] = _prior_of - len(_sessions)
            if _merged != _tr:
                data["truncated"] = _merged
                changed = True
    # R54-12: export zaehlte total_files/total_symbols vor der Kappung von
    # `symbols_by_file` (Daten-Map, cap_output kuerzt Eintraege und Wertelisten).
    by_file = data.get("symbols_by_file")
    if isinstance(by_file, dict):
        delivered_files = len(by_file)
        delivered_symbols = sum(
            len(v) for v in by_file.values() if isinstance(v, list)
        )
        total_files = data.get("total_files")
        if (
            isinstance(total_files, int)
            and not isinstance(total_files, bool)
            and total_files != delivered_files
        ):
            data["total_files_before_truncation"] = total_files
            data["total_files"] = delivered_files
            changed = True
        total_symbols = data.get("total_symbols")
        if (
            isinstance(total_symbols, int)
            and not isinstance(total_symbols, bool)
            and total_symbols != delivered_symbols
        ):
            data["total_symbols_before_truncation"] = total_symbols
            data["total_symbols"] = delivered_symbols
            changed = True
    if changed:
        return json.dumps(data, ensure_ascii=False)
    return out


def _ensure_status(out: str) -> str:
    """Erfolgs-Vertrag: jede JSON-Antwort traegt ``status`` (Welle 2, R9C-03).

    ``fmt_ok`` setzt ``status: ok`` und ``fmt_err`` ``status: error``. Einige
    Handler bauen ihr JSON aber direkt mit ``json.dumps`` (duplicates,
    call_hierarchy, Teile von search) — dort fehlte das Feld, und ein Agent,
    der darauf verzweigt, bekam beim Erfolg nichts. Statt jeden Handler einzeln
    nachzuziehen, wird der Vertrag hier zentral durchgesetzt.

    ``truncated`` → ``partial``: eine gekuerzte Antwort ist weder ok noch
    kaputt, und der Agent soll wissen, dass er weiterblaettern muss.
    """
    text = out.lstrip()
    if not text.startswith("{"):
        return out  # Panel-Text oder Rohstring: kein JSON-Vertrag
    try:
        data = json.loads(out)
    except (ValueError, TypeError):
        return out
    if not isinstance(data, dict):
        return out
    changed = False
    if "status" in data:
        # R10-15: manche Handler setzen status: ok selbst und tragen trotzdem
        # truncated — dann blieb die Kuerzung unsichtbar (overview). Ein
        # vorhandenes error/partial wird nicht heruntergestuft.
        if data.get("truncated") and data.get("status") == "ok":
            data["status"] = "partial"
            changed = True
        if data.get("status") == "partial" and not data.get("reason_code"):
            data["reason_code"] = infer_reason_code(data) or "degraded"
            changed = True
        elif data.get("status") == "error" and not data.get("reason_code"):
            err_text = str(data.get("error") or "")
            if "tree-sitter" in err_text or "query rejected" in err_text:
                data["reason_code"] = "query_error"
                changed = True
        return json.dumps(data, ensure_ascii=False) if changed else out
    if "error" in data:
        data["status"] = "error"
        err_text = str(data.get("error") or "")
        if "tree-sitter" in err_text or "query rejected" in err_text:
            data["reason_code"] = "query_error"
    elif (
        data.get("truncated")
        or data.get("scan_truncated")
        or data.get("call_graph_truncated")
        or data.get("partial") is True
    ):
        data["status"] = "partial"
        data.setdefault(
            "reason_code",
            infer_reason_code(data)
            or ("truncated" if (
                data.get("truncated") or data.get("scan_truncated")
                or data.get("call_graph_truncated")
            ) else "degraded"),
        )
    else:
        data["status"] = "ok"
    return json.dumps(data, ensure_ascii=False)


#: Felder, die die Hermes-Toolschicht bei jedem Call mitschickt. Sie sind keine
#: Nutzer-Parameter und tauchen deshalb nie in ``ignored_fields`` auf.
_CONTEXT_FIELDS = frozenset({
    "conversation_id", "session_id", "task_id", "user_task", "_raw",
})


class _ReadTrackingDict(dict):
    """dict, das mitzaehlt, welche Felder der Handler liest (R10-2).

    ``get``/``__getitem__``/``__contains__`` sind die drei Wege, ueber die ein
    Op-Handler an ein Payload-Feld kommt. Ein Handler, der ``dict(args)`` kopiert,
    wird nicht getrackt — dann gilt das Feld als ungelesen. Der Integrationstest
    ``test_r10_ignored_fields.py`` prueft fuer jede Op, dass ihre Pflichtfelder
    nicht faelschlich als ungelesen gemeldet werden.
    """

    __slots__ = ("read_keys",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.read_keys = set()

    def get(self, key, default=None):
        self.read_keys.add(key)
        return super().get(key, default)

    def __getitem__(self, key):
        self.read_keys.add(key)
        return super().__getitem__(key)

    def __contains__(self, key):
        self.read_keys.add(key)
        return super().__contains__(key)

    def pop(self, key, *args):
        self.read_keys.add(key)
        return super().pop(key, *args)

    def setdefault(self, key, *args):
        self.read_keys.add(key)
        return super().setdefault(key, *args)


def _add_ignored(payload: str, ignored: list[str]) -> str:
    """Meldet Parameter, die diese Op nicht liest (R8-40).

    Der Dispatcher vereinigt die Felder aller Ops einer Gruppe im Schema; ein
    Feld, das nur ``op=a`` kennt, wird bei ``op=b`` still verschluckt. Ohne
    diesen Hinweis glaubt der Agent, ``depth=3`` habe gewirkt.
    """
    if not ignored:
        return payload
    try:
        data = json.loads(payload)
    except (TypeError, ValueError):
        # R10-B9: Panel-Text ist kein JSON — der Hinweis ging bisher ganz
        # verloren, obwohl die Doku den Panel-Modus fuer Menschen empfiehlt.
        note = f"\n⚠️  this op does not read: {', '.join(sorted(ignored))}"
        return payload + note
    if not isinstance(data, dict):
        return payload
    fields = sorted(ignored)
    data["ignored_fields"] = fields
    note = f"this op does not read: {', '.join(fields)}"
    data["hint"] = f"{data['hint']}; {note}" if data.get("hint") else note
    return json.dumps(data, ensure_ascii=False)


def _is_json_object(payload: str) -> bool:
    """True, wenn ``payload`` ein JSON-Objekt ist (kein Text, kein Skalar)."""
    try:
        return isinstance(json.loads(payload), dict)
    except (TypeError, ValueError):
        return False


def _wrap_text(payload: str, op: str, fmt: Any = None) -> str:
    """Bettet eine Text-Antwort in den Envelope ein (R12-01).

    ``dependency_graph`` liefert mit seinem Handler-Default ``format="mermaid"``
    Diagrammtext. Weil eine Op, die ``format`` selbst deklariert, den
    Ausgabe-Modus gewinnt (R10-13), kam dieser Text roh beim Aufrufer an — ohne
    ``status``, nicht parsebar. Jeder andere Op liefert JSON; ein Agent, der
    ``status`` prueft, sah hier ``None``.
    """
    data: dict[str, Any] = {"status": "ok", "op": op, "text": payload}
    if isinstance(fmt, str) and fmt:
        data["format"] = fmt
    return json.dumps(data, ensure_ascii=False)


#: Typ-Erwartungen aus dem Schema. ``bool`` ist in Python ein ``int`` — deshalb
#: die Sonderbehandlung, sonst ginge ``max_results=True`` als Zahl durch (R12-04).
#:
#: Bewusst nur Zahlen und Booleans: dort entstehen die Python-Interna aus
#: Vergleichen und Arithmetik (``'>' not supported between 'str' and 'int'``).
#: Bei ``string``/``array``/``object`` sind die Handler tolerant — ``code_edit
#: op=migration`` nimmt ``rules`` als JSON-String *und* als Liste, das Schema
#: deklariert aber nur ``string``. Eine generische Pruefung wies den gueltigen
#: Aufruf ab (Test ``test_migration_keeps_latin1``).
_TYPE_CHECKS: dict[str, Callable[[Any], bool]] = {
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
}

#: Felder, bei denen der Handler bewusst auch eine Liste/ein Dict nimmt, obwohl
#: das Schema ``string`` sagt (migration: ``rules`` als JSON-String). Eine harte
#: string-Pruefung wies den gueltigen Aufruf ab (test_migration_keeps_latin1).
_LENIENT_STRING_FIELDS = frozenset({"rules", "ops", "calls"})

#: Felder, die ein Pfad sein *muessen*: jeder Handler geht damit aufs Dateisystem,
#: ein dict/list erzeugt sonst ``argument should be a str or os.PathLike`` (R12-04).
_PATH_FIELDS = frozenset({"path", "target", "base", "head"})

# Platzhalter je Parameter: der Fehlertext soll einen Aufruf zeigen, den man
# unveraendert abschicken kann (Pfad und Name sind die 90 %).
_ARG_PLACEHOLDERS = {
    "path": "<pfad>",
    "target": "<pfad>",
    "symbol": "<name>",
    "query": "<name>",
    "error": "<fehlertext>",
    "pattern": "<muster>",
}


def _fmt_example_arg(value: Any) -> str:
    """Platzhalter ohne Quotes, echte Werte als JSON."""
    if isinstance(value, str) and (value.startswith("<") and value.endswith(">")):
        return value
    if isinstance(value, str) and value == "[...]":
        return value
    return json.dumps(value, ensure_ascii=False)


def _example_call(
    group: str, op: str, payload: dict, missing: list[str], props: dict
) -> str:
    """Fertiger Aufruf: uebergebene Argumente plus Platzhalter fuer das Fehlende.

    Vorher nannte der Fehler nur den Grund ("requires line") — das Modell
    probierte denselben Aufruf erneut oder wechselte zu ``cat``. Gemessen: 6
    Fehlversuche auf ``capsule`` in 30 Tagen.
    """
    args: dict[str, Any] = {
        k: v
        for k, v in payload.items()
        if k not in ("op", "format", "_raw") and k not in _CONTEXT_FIELDS
        and v not in (None, "")
    }
    for name in missing:
        ptype = str((props.get(name) or {}).get("type") or "string")
        if ptype in ("integer", "number"):
            args[name] = "<N>"
        elif ptype == "boolean":
            args[name] = True
        elif ptype == "array":
            args[name] = "[...]"
        elif ptype == "object":
            args[name] = "{...}"
        else:
            args[name] = _ARG_PLACEHOLDERS.get(name, "<wert>")
    rendered = [f'op="{op}"'] + [
        f"{k}={_fmt_example_arg(v)}" for k, v in args.items()
    ]
    return f"{group} " + " ".join(rendered)


def _depth_problem(op: str, payload: dict) -> Optional[str]:
    """R53-29: ``depth<0`` war unvalidiert und wurde je Handler anders
    interpretiert (overview wie 0, dependency_graph unbegrenzt, hot_paths
    Fehler). Zentral ablehnen; ``depth=0`` bleibt erlaubt (top-level)."""
    depth = payload.get("depth")
    if isinstance(depth, int) and not isinstance(depth, bool) and depth < 0:
        return (
            f"op '{op}' expects depth >= 0 — got {depth}; a negative value is "
            "not a short form for unlimited."
        )
    return None


def _validate_params(op: str, payload: dict, props: dict[str, Any]) -> Optional[str]:
    """Prueft Typ und Enum-Werte gegen das Gruppen-Schema (R12-03, R12-04).

    Vorher wurde nur ``op`` validiert. Ein Tippfehler in ``kind`` lieferte
    ``status: ok``, ``symbol_count: 0`` und die Meldung „Datei ist leer" — eine
    falsche Diagnose. Ein falscher Typ lief bis in den Handler und kam als
    Python-Interna zurueck (``'>' not supported between 'str' and 'int'``).

    Geprueft wird gegen die Properties der **Gruppe** (das Schema, das der
    Aufrufer sieht), nicht gegen das Ziel-Op: dort hat ``kind`` nur 5 statt 12
    Werte, und ein erlaubter Wert waere sonst ploetzlich ungueltig.
    """
    for key, value in payload.items():
        if value is None or key in _CONTEXT_FIELDS or key in ("op", "_raw"):
            continue
        spec = props.get(key) or {}
        if key in _PATH_FIELDS and not isinstance(value, str):
            return (
                f"op '{op}' expects {key} to be a path string — got "
                f"{type(value).__name__} {str(value)[:40]!r}"
            )
        expected = spec.get("type")
        # R52-13: `kinds="banana"` (String statt Array) umging die Enum-Pruefung
        # unter `items` und endete als stille Null (`files_scanned 0`).
        if expected == "array" and not isinstance(value, (list, tuple)):
            return (
                f"op '{op}' expects {key} to be an array — got "
                f"{type(value).__name__} {str(value)[:40]!r}"
            )
        if expected == "string" and key not in _LENIENT_STRING_FIELDS and not isinstance(value, str):
            # R33-A9: `query=123` lief bis in den Handler und endete als
            # AttributeError ('int' object has no attribute 'lower').
            return (
                f"op '{op}' expects {key} to be a string — got "
                f"{type(value).__name__} {str(value)[:40]!r}"
            )
        check = _TYPE_CHECKS.get(str(expected))
        if check is not None and not check(value):
            return (
                f"op '{op}' expects {key} to be {expected} — got "
                f"{type(value).__name__} {str(value)[:40]!r}"
            )
        # R35-06/R44-13: 0 = unbegrenzt, negativ = Fehler — fuer ALLE Deckel,
        # nicht nur max_results/limit. `duplicates max_files=-1`,
        # `search_by_error max_findings=-1` und `graph_query top_n=-1` liefen
        # vorher in den Handler und endeten als stille Nulllaeufe. Jedes
        # kuenftige `max_*`-Feld ist damit automatisch abgedeckt.
        if (
            (key in ("max_results", "limit", "top_n") or key.startswith("max_"))
            and isinstance(value, int)
            and not isinstance(value, bool)
            and value < 0
        ):
            return (
                f"op '{op}' expects {key} >= 0 — got {value}; 0 means unlimited, "
                "a negative value is not a short form for it."
            )
        # R53-30: duplicates-Grenzen waren ungeprueft; min_lines<0 wurde still
        # wie 0 behandelt, similarity_threshold>1 akzeptierte jeden Vergleich.
        if (
            key == "min_lines"
            and isinstance(value, int)
            and not isinstance(value, bool)
            and value < 0
        ):
            return f"op '{op}' expects min_lines >= 0 — got {value}."
        # R56-31: context_lines < 0 und character < 1 waren ungeprueft —
        # `code_edit refactor context_lines=-1` und `code_graph blast_radius
        # character=-1` liefen mit status ok durch.
        if (
            key == "context_lines"
            and isinstance(value, int)
            and not isinstance(value, bool)
            and value < 0
        ):
            return f"op '{op}' expects context_lines >= 0 — got {value}."
        if (
            key == "character"
            and isinstance(value, int)
            and not isinstance(value, bool)
            and value < 1
        ):
            return f"op '{op}' expects character >= 1 (1-based column) — got {value}."
        if (
            key == "similarity_threshold"
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
            and not (0.0 <= value <= 1.0)
        ):
            return (
                f"op '{op}' expects similarity_threshold between 0 and 1 — "
                f"got {value}."
            )
        allowed = spec.get("enum")
        if allowed:
            valid = {str(a) for a in allowed}
            if str(value) not in valid:
                return (
                    f"op '{op}' does not accept {key}={str(value)[:40]!r} "
                    f"(valid: {', '.join(str(a) for a in allowed)})"
                )
        # R17-10: Enum-Werte in Listen wurden gar nicht geprueft — `kinds`
        # deklariert sein enum unter ``items``, `spec.get("enum")` war dort
        # leer. `unused_finder kinds=['banana']` antwortete `status: ok` mit
        # 0 Treffern, also mit einer falschen Diagnose.
        item_enum = (spec.get("items") or {}).get("enum")
        if item_enum and isinstance(value, (list, tuple)):
            valid_items = {str(a) for a in item_enum}
            for element in value:
                if str(element) not in valid_items:
                    return (
                        f"op '{op}' does not accept {key}={str(element)[:40]!r} "
                        f"(valid: {', '.join(str(a) for a in item_enum)})"
                    )
    return None


def _make_handler(
    group: str,
    ops: list[str],
    catalog: dict[str, dict[str, Any]],
    *,
    core_ops: list[str] | None = None,
    advanced_ops: list[str] | None = None,
) -> Callable[..., str]:
    # Einmal beim Bau (nicht pro Call): die Properties, die der Aufrufer im
    # Namespace-Schema sieht. Grundlage fuer Typ- und Enum-Pruefung (R12-03/04).
    # Seit Ops-Diaet 0.6.162 zaehlen nur die Kern-Ops (das sichtbare Schema);
    # Advanced-Ops werden per op=advanced subop=<op> erreicht und ihr Schema
    # steht in op=help query=<op>.
    group_props: dict[str, Any] = _param_meta(catalog, core_ops if core_ops is not None else ops, group)
    # Fuer Advanced-Ops gilt weiter die alte Union ueber ALLE Ops: das sichtbare
    # Kern-Schema hat z. B. direction=LR|TD, call_hierarchy braucht aber
    # incoming|outgoing|both — die Gruppen-Pruefung darf dieses gueltige Wert
    # nicht ablehnen (der Op-Handler prueft sein eigenes Enum).
    all_props: dict[str, Any] = _param_meta(catalog, ops, group)
    _adv_ops: list[str] = list(advanced_ops) if advanced_ops is not None else _advanced_ops(group)

    def _op_owns_format(op_name: str, grp: Optional[str] = None) -> bool:
        """True, wenn das Ziel-Op selbst einen Parameter ``format`` deklariert.

        ``code_dependency_graph`` deklariert ``format`` mit enum
        ``mermaid|tree``. Das Steuerfeld darf diesen Namen dann nicht
        abfangen, sonst faellt die Op still auf ihr Default-Format zurueck.
        ``grp``: Ziel-Gruppe bei Umleitung (t7 R1).
        """
        params = ((catalog.get(_op_tool_name(grp or group, op_name)) or {}).get("schema") or {}).get("parameters") or {}
        return "format" in (params.get("properties") or {})

    def _op_format_enum(op_name: str, grp: Optional[str] = None) -> set[str]:
        """Enum-Werte des op-eigenen ``format``-Parameters (leer, wenn keiner)."""
        params = ((catalog.get(_op_tool_name(grp or group, op_name)) or {}).get("schema") or {}).get("parameters") or {}
        spec = (params.get("properties") or {}).get("format") or {}
        return {str(a) for a in (spec.get("enum") or [])}

    def _format_problem(op_name: str, value: Any, grp: Optional[str] = None) -> Optional[str]:
        """R52-22: ein gesetztes ``format`` muss Ausgabemodus oder Op-Enum sein.

        Vorher blieb ``format="bogus"`` als unbekanntes Feld im Payload und
        wurde nur unter ``ignored_fields`` gemeldet — Legacy wirft dafuer einen
        Fehler. Leer/None gilt als nicht gesetzt (Default-Ausgabemodus).
        """
        if value is None or not str(value).strip():
            return None
        if str(value).strip().lower() in _OUTPUT_MODES:
            return None
        if _op_owns_format(op_name, grp):
            params = ((catalog.get(_op_tool_name(grp or group, op_name)) or {}).get("schema") or {}).get("parameters") or {}
            spec = (params.get("properties") or {}).get("format") or {}
            enum = {str(a) for a in (spec.get("enum") or [])}
            if str(value) in enum:
                return None
            valid = ", ".join(sorted(enum))
            if valid:
                return (
                    f"op '{op_name}': unsupported format={value!r}; expected "
                    f"one of {valid} (or the panel output mode)."
                )
        return (
            f"op '{op_name}': unsupported format={value!r}; expected an output "
            "mode (json, panel and aliases) or a format this op declares."
        )

    def _handler(args: dict | None = None, **kwargs: Any) -> str:
        # Der Host reicht seine Kontextfelder (session_id, conversation_id,
        # task_id, user_task) als kwargs in jeden Tool-Call. Ein gleichnamiges
        # Agent-Argument (bughunt: session_id = Hunt-Session) darf davon nicht
        # ueberschrieben werden — vorher stand nach
        # ``payload.update(kwargs)`` die 70-Zeichen-Host-ID "local-<sha256>" im
        # Payload und bughunt lehnte sie als "ungueltige session_id" ab.
        # Deshalb: kwargs sind die Basis, args gewinnen. Die Host-Session-ID
        # bleibt separat fuer die Pfadaufloesung erhalten.
        payload = dict(kwargs)
        payload.update(args or {})
        host_session_id = str(kwargs.get("session_id") or "").strip()
        # Ausgabe-Modus: ``format="json"`` (Default, Agenten) oder ``"panel"``
        # (Menschen). ``_raw`` bleibt als Alias gueltig — Scout sendet es
        # unveraendert weiter, seit die Einzeltools gefaltet wurden.
        # Kollidiert der Name mit einem Op-Parameter, gewinnt das Op: dann wird
        # ``format`` nicht gepoppt und der Ausgabemodus bleibt beim Default.
        raw_flag = payload.pop("_raw", None)
        op_name = str(payload.get("op", "") or "").strip()
        # op=advanced traegt den echten Op in subop — fuer die Format-Pruefung
        # muss der Ziel-Op betrachtet werden (z. B. dependency_graph format=tree).
        fmt_probe = op_name
        if op_name == "advanced":
            _sub = payload.get("subop") or payload.get("op_name") or ""
            if isinstance(_sub, str) and _sub.strip():
                fmt_probe = _sub.strip()
        candidate = payload.get("format")
        # t7 R1: Format-Pruefung am Ziel-Op einer Umleitung ausrichten
        # (code_meta op=report format=markdown gehoert bughunt report).
        _fmt_group = group
        if fmt_probe and fmt_probe not in ops and fmt_probe not in ("help", "batch", "advanced"):
            _fmt_owner = _cross_group_owner(fmt_probe, group, catalog)
            if _fmt_owner:
                _fmt_group = _fmt_owner
        fmt_problem = _format_problem(fmt_probe, candidate, _fmt_group)
        if fmt_problem is not None:
            return _error(f"{group}: {fmt_problem}")
        mode_flag = None
        if op_name in ("", "help") or not _op_owns_format(fmt_probe, _fmt_group):
            # R10-13: nur bekannte Ausgabemodi werden geschluckt. Ein Wert wie
            # format="tree" (Parameter von call_hierarchy) gehoert der Op, nicht
            # dem Ausgabemodus — vorher wurde er still zu JSON und der Agent
            # bekam etwas anderes, als er verlangt hatte.
            if candidate is None or not str(candidate).strip() or str(candidate).strip().lower() in _OUTPUT_MODES:
                mode_flag = payload.pop("format", None)
        else:
            # R17-18/R56-21: Das Op deklariert ``format`` selbst (dependency_graph:
            # mermaid|tree|json). Werte seines eigenen Enums bleiben beim Op; jeder
            # andere Ausgabemodus-Alias (panel, text, human, …) wird konsumiert —
            # vorher poppte nur ``panel``, ``text`` lief in die Enum-Pruefung und
            # wurde als „does not accept" abgelehnt.
            _cand = "" if candidate is None else str(candidate).strip()
            if not _cand:
                payload.pop("format", None)
            elif _cand in _op_format_enum(fmt_probe, _fmt_group):
                pass
            elif _cand.lower() in _OUTPUT_MODES:
                mode_flag = payload.pop("format")
        token = set_output_mode(mode_flag if mode_flag not in (None, "") else raw_flag)
        try:
            # t7: fehlende op ("", "-") faellt auf den Dispatcher-Default
            # (code_search: search) zurueck — mit Hinweissatz in der Antwort.
            _pre_op = str(payload.get("op") or "").strip()
            _default_used = ""
            if _pre_op in ("", "-") and group in _DEFAULT_OPS:
                _default_used = _DEFAULT_OPS[group]
                payload["op"] = _default_used
            _out = _run(payload, host_session_id=host_session_id, host_context=kwargs)
            if _default_used:
                _out = _append_forward_note(
                    _out,
                    f"op fehlte — Default '{_default_used}' in {group} ausgefuehrt",
                )
            return _out
        except Exception as exc:  # noqa: BLE001 — kein Handler darf den Turn sprengen
            # R33-B1/B2/A9: ein Handler-Fehler ist eine Antwort, kein Traceback.
            # Vorher verliessen KeyError (timeline), NotADirectoryError
            # (workspace_summary) und AttributeError (workspace_symbols) den
            # Dispatcher und brachen den Tool-Call ab.
            _op = str(payload.get("op") or "").strip() or "?"
            logger.warning("%s: op '%s' raised %s: %s", group, _op, type(exc).__name__, exc)
            return _error(f"{group}: op '{_op}' failed: {type(exc).__name__}: {exc}")
        finally:
            reset_output_mode(token)

    def _run(payload: dict, host_session_id: str = "",
             host_context: Optional[dict] = None) -> str:
        op = str(payload.pop("op", "") or "").strip()
        _alias_note = ""

        if op == "batch":
            # Ein Call, mehrere Fragen — nimmt terminal das Argument, ein
            # Buendel von grep/cat-Aufrufen zu sein (Batch-Oekonomie).
            subs = payload.pop("ops", None) or payload.pop("calls", None) or []
            if isinstance(subs, dict):
                subs = [subs]
            if not isinstance(subs, list) or not subs:
                return _error(
                    f"{group}: 'batch' requires ops=[{{'op': 'name', ...}}, …]",
                    hint=_group_help(group, ops, catalog),
                )
            base = {k: v for k, v in payload.items() if v is not None}
            results: list[dict[str, Any]] = []
            for idx, sub in enumerate(subs[:_MAX_BATCH]):
                if not isinstance(sub, dict) or not str(sub.get("op") or "").strip():
                    # R43-P2-1: ohne ``status`` fiel der Eintrag aus der
                    # Statusbildung — ein Batch, der nur aus diesem Fehler
                    # bestand, meldete ``ok``.
                    results.append({
                        "index": idx, "op": None, "ok": False,
                        "status": "error", "error": "each entry needs 'op'",
                    })
                    continue
                sub_op = str(sub.get("op")).strip()
                if sub_op == "batch":
                    results.append({
                        "index": idx, "op": sub_op, "ok": False,
                        "status": "error", "error": "'batch' cannot nest",
                    })
                    continue
                # R42-P3-C22: der Basis-Payload ging ungefiltert an jeden
                # Sub-Op. ``direction="LR"`` (Mermaid, dependency_graph) landete
                # damit bei call_hierarchy, wo es die Rufrichtung bedeutet und
                # abgelehnt wird — ein Feld vergiftete die Geschwister.
                _dropped = []
                merged = {}
                for k, v in base.items():
                    _props = ((catalog.get(_op_tool_name(group, sub_op)) or {}).get("schema") or {}).get(
                        "parameters", {}
                    ).get("properties") or {}
                    if not _props:
                        merged[k] = v          # unbekannte Op: nicht filtern
                        continue
                    _spec = _props.get(k)
                    if _spec is None:
                        # 0.6.167: Legacy-Alias im Batch — das Top-Level-
                        # session_id (nicht der Host-kwarg) gilt fuer Sub-Ops
                        # mit hunt_id-Property weiter. hunt_id hat Vorrang,
                        # egal in welcher Key-Reihenfolge es im Payload steht.
                        if (
                            k == "session_id"
                            and "hunt_id" in _props
                            and not str(payload.get("hunt_id") or "").strip()
                            and not str(sub.get("hunt_id") or "").strip()
                            and str(v or "").strip()
                            and str(v).strip() != host_session_id
                        ):
                            merged["hunt_id"] = str(v).strip()
                            continue
                        _dropped.append(k)
                        continue
                    _enum = _spec.get("enum")
                    if _enum and str(v) not in {str(a) for a in _enum}:
                        _dropped.append(k)
                        continue
                    merged[k] = v
                merged.update({k: v for k, v in sub.items() if v is not None})
                out = _run(merged, host_session_id=host_session_id,
                           host_context=host_context)
                try:
                    decoded: Any = json.loads(out)
                except (ValueError, TypeError):
                    decoded = out
                # R32-C6: ok folgte aus "op ist in dieser Gruppe", nicht aus
                # dem Ergebnis — ein fehlgeschlagener Sub-Op meldete ok:true.
                sub_status = decoded.get("status") if isinstance(decoded, dict) else None
                _entry = {
                    "index": idx,
                    "op": sub_op,
                    "ok": sub_status == "ok",
                    "status": sub_status or "error",
                    "result": decoded,
                }
                if _dropped:
                    # R42-P3-C22: sichtbar machen, welche Basis-Felder dieser
                    # Sub-Op nicht kennt — sonst wirkt der Batch still anders.
                    _entry["dropped_base_fields"] = _dropped
                results.append(_entry)
            if len(subs) > _MAX_BATCH:
                # R43-P2-1: der Deckel-Eintrag hatte keinen ``status`` — das
                # Envelope meldete ``ok``, obwohl Ops weggefallen waren.
                results.append({
                    "index": None, "ok": False, "status": "error",
                    "error": f"only first {_MAX_BATCH} ops executed",
                })
            # R33-A1: JEDES Sub-Result einzeln budgetieren. Vorher ging der
            # fertige Batch-JSON durch cap_output; die Kuerzung entfernte ganze
            # Listeneintraege, ein batch mit zwei Ops lieferte einen. Jetzt
            # bleibt jeder Op vertreten, notfalls mit eigenem truncated-Stub.
            def _cap_entry(entry: dict[str, Any], budget: int) -> None:
                inner = entry.get("result")
                raw_inner = json.dumps(inner, ensure_ascii=False)
                if len(raw_inner.encode("utf-8")) <= budget:
                    return
                capped = cap_output(
                    raw_inner,
                    limit=budget,
                    hint=(
                        f"Reduce op '{entry.get('op')}' (path=, query=, limit=) — "
                        "each batch entry has its own budget"
                    ),
                )
                try:
                    entry["result"] = json.loads(capped)
                except (ValueError, TypeError):
                    entry["result"] = {
                        "status": "truncated",
                        "truncated": {"bytes": len(raw_inner.encode("utf-8")), "hint": "call the op alone"},
                    }
                entry["result_truncated"] = True

            # R57-09: der Floor 800 galt je Eintrag und rechnete den
            # Envelope-Overhead (~60 B je Eintrag) nicht ein — 12 Sub-Ops
            # ergaben 9198 B > MAX_OUTPUT_BYTES (8192). Budget aus dem
            # Gesamtrahmen ableiten.
            per_op_budget = max(200, (MAX_OUTPUT_BYTES - 200) // max(1, len(results)) - 120)
            for entry in results:
                _cap_entry(entry, per_op_budget)
            # R42-P2-04: das Envelope trug keinen eigenen Status; _ensure_status
            # setzte blind "ok". Liefen alle Sub-Ops auf error, stand trotzdem
            # status ok im Payload — der Aufrufer erkannte den Totalausfall nicht.
            envelope: dict[str, Any] = {"group": group, "batch": results}
            _statuses = [r.get("status") for r in results if r.get("status")]
            # "truncated" und "partial" sind kein Ausfall, aber auch kein voller
            # Erfolg: ein reiner Deckel-Batch bleibt partial, nicht error.
            _err_n = sum(1 for s in _statuses if s not in ("ok", "partial", "truncated"))
            _soft_n = sum(1 for s in _statuses if s in ("partial", "truncated"))
            if _statuses and _err_n == len(_statuses):
                envelope["status"] = "error"
                envelope["error"] = (
                    f"all {len(_statuses)} sub-ops failed — see 'batch' for details"
                )
            elif _err_n or _soft_n:
                envelope["status"] = "partial"
                envelope["warning"] = (
                    f"{_err_n + _soft_n} of {len(_statuses)} sub-ops did not succeed "
                    "— 'batch' names each status"
                )
            out = _ensure_status(json.dumps(envelope, ensure_ascii=False))
            # R57-09: Envelope-Gesamtlaenge pruefen — notfalls Eintraege weiter
            # kappen, bis das Budget steht (max 4 Stufen).
            shrink = 0
            while len(out.encode("utf-8")) > MAX_OUTPUT_BYTES and shrink < 4:
                shrink += 1
                per_op_budget = max(120, per_op_budget // 2)
                for entry in results:
                    _cap_entry(entry, per_op_budget)
                out = _ensure_status(json.dumps(envelope, ensure_ascii=False))
            return out

        if op == "help":
            target = str(
                payload.get("query") or payload.get("symbol") or payload.get("op_name") or ""
            ).strip()
            if target and target in ops:
                return _help_payload(_op_help(group, target, catalog))
            if target:
                return _error(
                    f"{group}: op '{target}' is not in this group ({len(ops)} ops).",
                    hint=_group_help(group, ops, catalog),
                )
            return _help_payload(_group_help(group, ops, catalog))

        if op == "advanced":
            # Ops-Diaet: Advanced-Ops stehen nicht mehr im Schema-Enum, bleiben
            # aber ueber op=advanced subop=<op> erreichbar (Help listet alle).
            sub = str(payload.pop("subop", "") or payload.pop("op_name", "") or "").strip()
            if not sub:
                return _error(
                    f"{group}: op 'advanced' requires subop=<op>. "
                    f"Advanced: {', '.join(_adv_ops) or '-'}",
                    hint=_group_help(group, ops, catalog),
                )
            if sub not in _adv_ops:
                return _error(
                    f"{group}: '{sub}' is not an advanced op in this group. "
                    f"Advanced: {', '.join(_adv_ops) or '-'}",
                    hint=_group_help(group, ops, catalog),
                )
            op = sub

        if not op:
            return _error(
                f"{group}: 'op' is required. One of: {', '.join(list(ops) + ['batch'])}",
                hint=_group_help(group, ops, catalog),
            )
        if op not in ops:
            # t7: falscher Dispatcher -> automatisch umleiten.
            # 1) exakter Treffer in genau einer anderen Gruppe hat Vorrang
            #    (code_lsp op=rename -> code_edit rename, nicht prepare_rename).
            _owner = _cross_group_owner(op, group, catalog)
            if _owner:
                _other_ops = _registered_ops(_owner, catalog)
                _other_handler = _make_handler(_owner, _other_ops, catalog)
                # t7 R2: Host-Kontext als kwargs weitergeben (Ziel braucht
                # host_session_id fuer die Pfadaufloesung), aber Host-Werte
                # nicht als Nutzer-Argumente im Payload mitschleppen; ein vom
                # Aufrufer gesetztes session_id bleibt als Hunt-Alias erhalten.
                _host_ctx = dict(host_context or {})
                _call_payload: dict[str, Any] = {}
                for _k, _v in payload.items():
                    if _k in _CONTEXT_FIELDS and _host_ctx.get(_k) == _v:
                        continue
                    _call_payload[_k] = _v
                _call_payload["op"] = op
                # t7 R2: Format nur setzen, wenn das Ziel-Op kein eigenes
                # format deklariert (sonst Default mermaid/tree erhalten).
                if "format" not in _call_payload and not _op_owns_format(op, _owner):
                    from ._fmt import json_mode as _json_mode
                    _call_payload["format"] = "json" if _json_mode() else "panel"
                _fwd = _other_handler(_call_payload, **_host_ctx)
                return _append_forward_note(
                    _fwd, f"op gehoert zu {_owner} — dort ausgefuehrt"
                )
            _owners = _cross_group_owners(op, group, catalog)
            if len(_owners) > 1:
                return _error(
                    f"{group}: op '{op}' does not exist here; it exists in multiple "
                    f"groups: {', '.join(_owners)} — call the right dispatcher.",
                    hint=_group_help(group, ops, catalog),
                )
            # 2) gleiche Gruppe: eindeutiger Suffix-Alias (blame -> git_blame)
            _aliases = [o for o in ops if o.endswith("_" + op)]
            if len(_aliases) == 1:
                op = _aliases[0]
                _alias_note = f"op gehoert zu {group} — dort ausgefuehrt"
                payload["op"] = op
            else:
                return _error(
                    f"{group}: unknown op '{op}'. One of: {', '.join(list(ops) + ['batch'])}",
                    hint=_group_help(group, ops, catalog),
                )

        # 0.6.152 (Adoption B1): relatives ``path`` gegen die Session-cwd aufloesen,
        # bevor Pflicht-/Existenz-Checks das Prozess-cwd (~/.hermes) anwenden.
        # Vorher: "Path not found: src/auth.ts" (30 Tage ~30 Faelle) → Rueckfall cat.
        if isinstance(payload.get("path"), str) and payload["path"].strip():
            from ._paths import resolve_session_relative_path

            # Die Session-cwd gehoert dem Host, nicht einem Op-Argument
            # (bughunt: session_id = Hunt-Session). Erst der Host-Kontext,
            # nur ohne ihn der Payload-Wert (direkte Aufrufe/Tests).
            _path_sid = host_session_id or payload.get("session_id")
            _abs = resolve_session_relative_path(payload["path"], _path_sid)
            if _abs and _abs != payload["path"]:
                payload["path"] = _abs

        tool_name = _op_tool_name(group, op)
        tool = catalog.get(tool_name)
        if tool is None or tool.get("handler") is None:
            return _error(f"{group}: op '{op}' has no handler ({tool_name} not registered)")

        # 0.6.175 (t13): Setting project_default_path — ops mit path-Parameter, die
        # ohne path gerufen werden, laufen auf dem Ordner des aktiven Projekts.
        if not (isinstance(payload.get("path"), str) and payload["path"].strip()):
            _props = ((tool.get("schema") or {}).get("parameters") or {}).get("properties") or {}
            if "path" in _props:
                _default_path = _default_project_path()
                if _default_path:
                    payload["path"] = _default_path

        # 0.6.167: Legacy-Alias session_id -> hunt_id. Das Schema fuehrt seit der
        # Umbenennung hunt_id; ein alter Aufruf mit session_id soll dennoch beim
        # Handler ankommen (base.hunt_session_id akzeptiert beides). Der
        # Host-Kontext (kwargs session_id = local-<sha256>) ist kein Alias —
        # deshalb zaehlt nur ein abweichend gesetztes Payload-Feld.
        _pl_sid = payload.get("session_id")
        if (
            isinstance(_pl_sid, str)
            and _pl_sid.strip()
            and _pl_sid.strip() != host_session_id
            and not payload.get("hunt_id")
        ):
            _tool_props = ((tool.get("schema") or {}).get("parameters") or {}).get("properties") or {}
            if "hunt_id" in _tool_props:
                payload["hunt_id"] = _pl_sid.strip()

        required = ((tool.get("schema") or {}).get("parameters") or {}).get("required") or []
        # R54-13: auch reine Leerzeichen gelten als fehlend — sonst umging
        # query="   " den Pflichtfeld-Check und erreichte den Handler. Fuer
        # `path` bleibt der eigene Check unten ("kein Ziel"), der Testvertrag
        # aus R45-C-10 nennt diese Meldung.
        missing = [
            r for r in required
            if payload.get(r) in (None, "")
            or (
                r != "path"
                and isinstance(payload.get(r), str)
                and not payload.get(r).strip()
            )
        ]
        if missing:
            # Unbekannte Parameter eigens nennen: der required-Check bricht vor
            # dem ignored_fields-Pfad ab, sonst erfaehrt der Aufrufer nie, dass
            # z. B. 'symbol' fuer capsule gar kein Parameter ist (R11-08).
            props = ((tool.get("schema") or {}).get("parameters") or {}).get("properties") or {}
            # R18-02: der Host reicht conversation_id/session_id/task_id/user_task in
            # die Argumente (siehe _CONTEXT_FIELDS). Sie sind keine Nutzereingabe und
            # gehoeren weder in "got:" noch in "unbekannt:" — vorher stand dort
            # viermal derselbe Session-Bezeichner, und der eigentliche Fehler
            # (fehlendes path) fiel weg.
            known_control = {"op", "format", *_CONTEXT_FIELDS}
            unknown = sorted(k for k in payload if k not in props and k not in known_control)
            # R12-07: ein leerer Pflichtwert taucht nicht zusaetzlich als
            # "uebergeben" auf — vorher stand da "requires path (got: path)".
            got = ", ".join(sorted(
                k for k in payload
                if payload[k] not in (None, "") and k not in _CONTEXT_FIELDS
            )) or "nothing"
            if unknown:
                got += f"; unbekannt: {', '.join(unknown)}"
            missing_desc = []
            for name in missing:
                spec = props.get(name) or {}
                desc = str(spec.get("description") or "").strip().replace("\n", " ")
                if len(desc) > 90:
                    desc = desc[:87] + "..."
                state = "leer" if name in payload else "fehlt"
                missing_desc.append(
                    f"{name} ({state}{'; ' + desc if desc else ''})"
                )
            return _error(
                f"{group}: op '{op}' requires {', '.join(missing)} — "
                f"{'; '.join(missing_desc)} (got: {got}). "
                f"Fertig: {_example_call(group, op, payload, missing, props)}",
                hint=_op_help(group, op, catalog),
                reason_code="missing_field",
            )

        # R12-03/R12-04: Typ und Enum vor dem Handler pruefen. Vorher kam ein
        # Tippfehler als "status ok + 0 Symbole" an und ein falscher Typ als
        # Python-Interna (">' not supported between 'str' and 'int'").
        problem = _validate_params(op, payload, all_props if op in _adv_ops else group_props)
        if problem:
            return _error(
                f"{group}: {problem}",
                hint=_op_help(group, op, catalog),
                reason_code="invalid_param",
            )

        _depth_err = _depth_problem(op, payload)
        if _depth_err:
            return _error(
                f"{group}: {_depth_err}",
                hint=_op_help(group, op, catalog),
                reason_code="invalid_param",
            )

        # R45-C-10: ``path=""`` wurde von ``Path("").resolve()`` still zum
        # Arbeitsverzeichnis — gemessen 47 bis 147 Dateien und bis 186 KB Payload
        # fuer einen Aufruf, der nichts genannt hat.
        if "path" in payload and isinstance(payload["path"], str) and not payload["path"].strip():
            return _error(
                f"{group}: op '{op}': path='' ist kein Ziel.",
                hint="Nenne ein Verzeichnis oder eine Datei (path=.).",
            )

        # R46 (C-06/C-10): derselbe Pfad-Check wie in der Legacy-Fassade, hier
        # fuer die Dispatcher-Ops. Vorher lief `code_graph op=callers` auf einer
        # chmod-000-Datei in den Handler und antwortete "ok" mit leerer Liste.
        from ._legacy_facade import path_problem as _path_problem
        from ._legacy_facade import schema_accepts_directory as _accepts_dir

        _path_err = _path_problem(
            f"{group}: op '{op}'",
            payload.get("path"),
            allow_dir_symlink=_accepts_dir(tool.get("schema")),
        )
        if _path_err is not None:
            return _path_err

        # R35-L14: steht `line` in der Pflichtliste der Op, ist es 1-basiert.
        # Sieben LSP-Ops (implementations, type_definition, linked_editing,
        # prepare_rename, completion, selection_range, signatures) hatten den
        # R34-Guard nicht und schickten `line=0` als `-1` an den Server — der
        # antwortete dann mit einem Ergebnis fuer Zeile 0 oder gar nichts.
        if "line" in required:
            raw_line = payload.get("line")
            try:
                line_ok = int(raw_line) >= 1
            except (TypeError, ValueError):
                line_ok = False
            if not line_ok:
                return _error(
                    f"{group}: op '{op}' needs a 1-based line (got {raw_line!r}) — "
                    "code_search op=\"symbols\" lists them.",
                    hint=_op_help(group, op, catalog),
                )

        # R45-C-07: die Obergrenze fehlte bei code_graph op=callers/impact —
        # `line=1e9` lieferte "ok" mit leerer Liste, obwohl die Datei viel
        # kuerzer ist. Dieselbe Pruefung, die `_guards.line_guard` fuer die
        # Legacy-Tools macht; hier fuer die Dispatcher-Ops.
        if payload.get("line") is not None:
            from ._guards import _line_range_problem

            _range_problem = _line_range_problem(op, payload, {})
            if _range_problem:
                return _range_problem

        # R10-2: gemeldet wird, was der Handler TATSAECHLICH nicht liest.
        # Vorher wurde gegen die Properties des eigenen Op-Schemas geprueft —
        # ein Feld, das die Op deklariert und dann ignoriert, konnte so nie
        # auffallen (das war der Sinn von R8-40, nur halb umgesetzt).
        clean = {k: v for k, v in payload.items() if v is not None and k != "op"}
        try:
            tracked = _ReadTrackingDict(clean)
            # R52-07: Legacy-Handler sind bereits in der Fassade gekappt. Hier
            # wird mit op-eigenem max_items/max_tokens nochmal gekappt — die
            # Fassadenzwischenlaenge wuerde `truncated.of/dropped` verfaelschen.
            handler = tool["handler"]
            if getattr(handler, "_legacy_facade", False):
                result = handler(tracked, _skip_cap=True)
            else:
                result = handler(tracked)
            # R35-01: Pflichtfelder der Op nie als "ungelesen" melden. Bricht der
            # Handler frueh ab (callers/callees/call_hierarchy ohne line *und*
            # symbol), hat er `path` noch nicht angefasst — der Hinweis "this op
            # does not read: path" schickte den Aufrufer in die falsche Richtung.
            required_keys = set(required or ())
            ignored = [k for k in clean
                       if k not in tracked.read_keys
                       and k not in _CONTEXT_FIELDS
                       and k not in required_keys]
            out = _compact_result(result) if json_mode() else result
            out = _add_ignored(out, ignored)
            # R12-01: eine Op, die ihren eigenen ``format``-Parameter besitzt
            # (dependency_graph: mermaid|tree|json), liefert Text. Im JSON-Modus
            # kam der roh beim Aufrufer an — ohne ``status``, nicht parsebar.
            # Der Panel-Modus bleibt absichtlich Text (der Nutzer hat ihn gewollt).
            if json_mode() and not _is_json_object(out):
                out = _wrap_text(out, op, clean.get("format"))
            # Op-eigene Zusagen aus op=help durchsetzen (R8-05): max_items
            # kuerzt Listen, max_tokens begrenzt die Bytes (1 Token ~ 4 Zeichen).
            # Vorher wurde caps_for nur von Tests und help_text gelesen — die
            # beworbene Grenze war eine Behauptung ohne Wirkung.
            caps = op_meta.caps_for(op)
            max_items = caps.get("max_items")
            max_tokens = caps.get("max_tokens")
            limit = MAX_OUTPUT_BYTES
            if isinstance(max_tokens, int) and max_tokens > 0:
                limit = min(limit, max_tokens * 4)
            # Harte Obergrenze: eine 85-KB-Antwort kostet ~21k Tokens und macht
            # das Tool fuer den Agenten teurer als terminal|grep (siehe _limits).
            _final = _ensure_status(_reconcile_count(cap_output(
                out,
                limit=limit,
                max_items=max_items,
                hint=f"{group} op={op}: {_narrow_hint(group, op, tool)}",
            )))
            if _alias_note:
                _final = _append_forward_note(_final, _alias_note)
            return _final
        except Exception as exc:  # a broken op must not kill the whole tool
            logger.warning("code_intel namespaces: op %s failed: %s", op, exc)
            return _error(f"{group}: op '{op}' failed: {exc}")

    _handler.__name__ = f"_handle_{group}"
    return _handler


def build_tool_specs(catalog: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Build (name, schema, description, handler) for all namespace tools."""
    specs: list[dict[str, Any]] = []
    for group, cfg in GROUPS.items():
        all_ops = [
            op for op in cfg["ops"]
            if _op_tool_name(group, op) in catalog and op not in _EDITOR_ONLY_OPS
        ]
        if not all_ops:
            logger.warning("code_intel namespaces: %s has no ops in catalog, skipped", group)
            continue
        # 0.6.168 (Plan codeintel-auto-begleiter, t5): Schema voll — ALLE Ops der
        # Gruppe (ohne die 7 reine Editor-Ops, die oben schon aus all_ops fallen)
        # stehen im Enum UND im Param-Merge. Die fruehere Diaet (nur _CORE_OPS
        # sichtbar, Rest hinter op=advanced) machte 45 von 81 Ops unsichtbar;
        # Beschluss 2026-12-29: Vollnutzung vor Token-Sparen.
        core_set = set(all_ops)
        core_ops = [op for op in all_ops if op in core_set]
        advanced_ops = [op for op in all_ops if op not in core_set]
        op_enum = ["help", "batch", *core_ops]
        if advanced_ops:
            op_enum.append("advanced")

        properties: dict[str, dict] = {
            "op": {
                "type": "string",
                # "help" und "batch" gehoeren ins Enum: beide sind implementiert
                # bzw. 0.6.62 implementiert, fehlten aber in der Validierung — ein
                # Client, der das Enum ernst nimmt, konnte sie nicht senden (R10-14).
                # `ops` steht bewusst nur in op=help: ein Property pro Gruppe kostete
                # ~80 Tokens gegen ein Budget von 25.
                "enum": op_enum,
                "description": (
                    "Operation to run; invalid params are reported. "
                    "op=help [query=<op>] shows required fields and an example."
                    + (" op=advanced subop=<op> runs other ops." if advanced_ops else "")
                ),
            }
        }
        properties.update(_param_meta(catalog, core_ops, group))
        if advanced_ops:
            properties["subop"] = {
                "type": "string",
                "description": "with op=advanced: name of the advanced op (see op=help)",
            }
        # Ausgabe-Modus: der Handler akzeptiert ``format="json"|"panel"`` und
        # ``_raw`` (Alias) — im **Schema** stehen sie bewusst nicht.
        # Grund: die Schemata kosten in jedem Turn mit, und beide Gates sind
        # hart (code_edit 4200 / code_search 3600 Zeichen, eager 6600 Tokens).
        # Zwei Properties pro Tool kosteten 363 Tokens bei 10 Tokens Luft.
        # Die Dokumentation für Agenten steht in skills/SKILL.md.
        #
        # `format` bleibt ausserdem ein Op-Parameter, wo die Op ihn selbst
        # deklariert (dependency_graph: mermaid|tree) — deshalb hier nichts
        # überschreiben.

        # Die Ops stehen im Enum; die fruehere Ops-Liste hier war redundant und
        # kostete Budget, das die Kern-Op-Saetze in der Description brauchen.
        description = (
            cfg["description"]
            + " op=help query=<op> shows required fields and an example."
        )
        # Kein Hinweistext fuer Gruppen mit op-eigenem `format`: das Op-Schema
        # zeigt den Parameter selbst, und jedes Zeichen zaehlt gegen das
        # 6600-Token-Gate (8 Dispatcher, 6456 Tokens in 0.6.154).

        specs.append(
            {
                "name": group,
                "description": description,
                "schema": {
                    "name": group,
                    "description": cfg["description"],
                    "parameters": {
                        "type": "object",
                        "properties": properties,
                        "required": ["op"],
                    },
                },
                "handler": _make_handler(
                    group, all_ops, catalog,
                    core_ops=core_ops, advanced_ops=advanced_ops,
                ),
                "ops": core_ops,
                "advanced_ops": advanced_ops,
            }
        )
    return specs


def register_namespaces(ctx: Any, catalog: dict[str, dict[str, Any]]) -> int:
    """Register the 8 namespace tools on a real PluginContext. Returns the count."""
    specs = build_tool_specs(catalog)
    registered = 0
    failed: list[str] = []
    for spec in specs:
        try:
            handle = ctx.register_tool(
                name=spec["name"],
                toolset=TOOLSET,
                schema=spec["schema"],
                handler=spec["handler"],
                description=spec["description"],
            )
        except Exception as exc:  # one bad group must not block the rest
            failed.append(spec["name"])
            logger.warning("code_intel namespaces: registering %s failed: %s", spec["name"], exc)
            continue
        if handle is None:
            # Der Host gibt None zurueck, wenn ein global belegter Toolname ohne
            # override=True ueberschrieben werden sollte — das Tool ist dann
            # NICHT registriert. Vorher zaehlte der Zaehler trotzdem hoch und
            # meldete "7 registriert" bei 0 verfuegbaren Tools (F19).
            failed.append(spec["name"])
            logger.warning(
                "code_intel namespaces: %s not registered (name claimed by another toolset)",
                spec["name"],
            )
            continue
        registered += 1

    if failed:
        logger.warning(
            "code_intel: %d/%d namespace tools registered, failed: %s",
            registered, len(specs), ", ".join(failed),
        )
    else:
        logger.info(
            "code_intel: %d namespace tools registered (84 legacy tools folded in)", registered,
        )
    return registered
