from __future__ import annotations

import logging
import re
import time
from typing import Any, Optional

from ._dep_hint import DEP_IMPORTS as _DEP_IMPORTS
from ._dep_hint import install_hint
from ._fmt import fmt_info
from ._logging import setup_logger as _setup_code_intel_logger
from ._profiles import _TOOL_PROFILES, get_active_profile, get_profile_tools

# ---------------------------------------------------------------------------
# Tool Profile System
# ---------------------------------------------------------------------------

def _setup_logger(name: str) -> logging.Logger:
    """Einheitliches Logging — delegiert an _logging.setup_logger."""
    return _setup_code_intel_logger(name)
def _status_show_summary(symbol_entries: int, file_cache_size: int) -> list:
    """Zeige Grund-Infos: Symbol-Cache + File-Read-Cache + Profile."""
    lines = ["[agentiker_code_intel] Status:"]
    profile = get_active_profile()
    tool_count = len(get_profile_tools(profile))
    lines.append(f"  Profile: {profile} ({tool_count}/{len(_TOOL_PROFILES['all'])} tools)")
    lines.append(f"  Symbol cache: {symbol_entries} parsed AST files in memory.")
    if file_cache_size:
        lines.append(f"  File-read cache: {file_cache_size} files cached")
    return lines

def _format_bridge_line(bridge_id, bridge):
    """Format a single LSP bridge status line."""
    info = bridge.get_server_info() if hasattr(bridge, 'get_server_info') else {}
    alive = "✓" if info.get("alive") else "✗"
    init = "init" if info.get("initialized") else "pending"
    diag = info.get("diagnostic_files", 0)
    cb = ""
    if bridge._circuit_open_until > 0:
        remaining = int(bridge._circuit_open_until - time.monotonic())
        cb = f" CB=open({remaining}s)" if remaining > 0 else " CB=closed"
    failures = bridge._failure_count
    idle = info.get("last_activity", None)
    idle_str = f" idle={idle:.0f}s" if idle is not None else ""
    text = f"    {bridge_id}: {alive} {init} diag_files={diag}{cb} fail={failures}{idle_str}"
    return fmt_info(text, title="LSP Bridge Status")
def _status_show_lsp_health(mgr) -> list:
    """Zeige LSP Bridge Details + Circuit Breaker Status."""
    from .lsp_bridge import _LANGUAGE_SERVERS
    lines = []
    active = []
    for lang_key, cfgs in _LANGUAGE_SERVERS.items():
        for cfg in cfgs:
            cmd = cfg.get("command")
            if cmd:
                active.append(f"{lang_key} ({cmd})")
    bridge_count = len(mgr._bridges)
    lines.append(f"  LSP bridges: {bridge_count} active")
    lines.append(f"  Registered servers: {', '.join(active) if active else 'none'}")

    for bridge_id, bridge in mgr._bridges.items():
        lines.append(_format_bridge_line(bridge_id, bridge))

    roots = set()
    for b in mgr._bridges.values():
        if getattr(b, "root_uri", None):
            roots.add(b.root_uri)
    if roots:
        lines.append(f"  Workspace roots: {', '.join(roots)}")

    total_diag = sum(
        len(b._diagnostics_cache) if hasattr(b, '_diagnostics_cache') else 0
        for b in mgr._bridges.values()
    )
    if total_diag:
        lines.append(f"  Cached diagnostics: {total_diag} files across bridges")
    return lines
def _handle_code_intel_slash(raw_args: str) -> Optional[str]:
    from .code_tools import clear_symbol_cache, get_symbol_cache_stats

    argv = raw_args.strip().split()
    if not argv or argv[0] in ("help", "-h", "--help"):
        return (
            "/code-intel — AST code intelligence management\n\n"
            "Subcommands:\n"
            "  status   Show symbol cache, LSP health, workspace roots\n"
            "  clear    Clear the AST symbol cache to free memory\n"
        )

    sub = argv[0]
    if sub == "status":
        stats = get_symbol_cache_stats()
        lines = _status_show_summary(
            stats['entries'],
            0,  # file_cache — via lsp_bridge import (not available at module level)
        )
        try:
            from .lsp_bridge import _ast_file_cache, get_lsp_manager
            if _ast_file_cache:
                lines[1] = f"  Symbol cache: {stats['entries']} parsed AST files in memory."
                lines.append(f"  File-read cache: {len(_ast_file_cache)} files cached")
            mgr = get_lsp_manager()
            lines.extend(_status_show_lsp_health(mgr))
        except Exception as exc:
            lines.append(f"  LSP info unavailable: {exc}")
        return "\n".join(lines)

    if sub == "clear":
        clear_symbol_cache()
        return "[agentiker_code_intel] AST symbol cache cleared successfully."

    if sub == "profile":
        if len(argv) > 1:
            new_profile = argv[1].lower()
            if new_profile in _TOOL_PROFILES:
                return (
                    f"Set CODE_INTEL_TOOL_PROFILE={new_profile} to enable.\n"
                    f"Run: export CODE_INTEL_TOOL_PROFILE={new_profile}\n"
                    f"Then restart Hermes or re-source your shell to apply."
                )
            else:
                return (
                    f"Unknown profile: {new_profile}\n"
                    f"Available: {', '.join(_TOOL_PROFILES.keys())}"
                )
        current = get_active_profile()
        count = len(get_profile_tools(current))
        total = len(_TOOL_PROFILES["all"])
        lines = [f"[agentiker_code_intel] Active profile: {current} ({count}/{total} tools)"]
        lines.append(f"Available profiles: {', '.join(_TOOL_PROFILES.keys())}")
        lines.append("Set via: CODE_INTEL_TOOL_PROFILE=<profile>")
        return "\n".join(lines)

    return f"Unknown subcommand: {sub}\nRun `/code-intel help` for usage."

# Hook handler
def _on_session_end(**kwargs: Any) -> None:
    """Persist AST caches to disk at session end.

    ``clear_symbol_cache()`` gehoert NICHT hierher: der Hook feuert laut Host pro
    Turn (``hermes_cli/hooks.py``, Payload mit ``turn_id``). Damit wurde nach
    jedem Turn der Cache ALLER Sessions im Prozess geleert — der Prozess-Cache war
    dauerhaft kalt, und die persistierte Datei wurde pro Turn neu geschrieben.
    Die Speichergrenze regelt das LRU in ``_set_cache`` (2000 Eintraege); nach dem
    Beenden raeumt der Prozess ohnehin (Bughunt Runde 7, R7-15).
    """
    from .code_tools import persist_symbol_cache
    persist_symbol_cache()

def _register_command_and_hooks(ctx: PluginContext) -> None:  # noqa: F821
    """Register slash command, session hooks, and pre_llm_call context injection."""
    ctx.register_command(
        "code-intel",
        handler=_handle_code_intel_slash,
        description="Manage AST-aware code intelligence and symbol caching."
    )
    ctx.register_hook("on_session_end", _on_session_end)

    from .hooks import (
        on_commit_gate, on_grep_guard, on_nudge_post_tool_call, on_pre_llm_call,
        on_transform_terminal_output, on_transform_tool_result,
    )
    ctx.register_hook("pre_llm_call", on_pre_llm_call)
    ctx.register_hook("pre_tool_call", on_grep_guard)
    # Commit-Gate (t8): git commit mit Source-Aenderungen ohne code_review blocken.
    ctx.register_hook("pre_tool_call", on_commit_gate)
    # Merge-Konflikt-Anhang (t9): Terminal-Output mit "<<<<<<<" bekommt Dateien + Treffer.
    try:
        ctx.register_hook("transform_terminal_output", on_transform_terminal_output)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("agentiker_code_intel").warning(
            "transform_terminal_output nicht registriert: %s", exc
        )
    # Auto-Begleiter (Plan codeintel-auto-begleiter, t1): Ergebnis-Zusatz vor
    # der Modell-Uebernahme. Aeltere Hosts ohne diesen Hook brechen den Load nicht.
    try:
        ctx.register_hook("transform_tool_result", on_transform_tool_result)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("agentiker_code_intel").warning(
            "transform_tool_result nicht registriert: %s", exc
        )
    # Nudge-Zaehler (t16): zaehlt code-lose Calls; Nudge haengt transform_tool_result an.
    try:
        ctx.register_hook("post_tool_call", on_nudge_post_tool_call)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("agentiker_code_intel").warning(
            "Nudge-Zaehler nicht registriert: %s", exc
        )

    # Policy-Middleware (Plan codeintel-policy-middleware, p2): read_file auf
    # Source liefert eine code_search-Uebersicht statt Dateitext; Zeilenbereiche
    # erst nach code_search/code_lsp-Ticket. Aeltere Hosts ohne
    # register_middleware ueberspringen das (Plugin darf nicht sterben).
    try:
        from . import policy as policy_mod

        ctx.register_hook("pre_tool_call", policy_mod.on_pre_tool_call_execute_code)
        if hasattr(ctx, "register_middleware"):
            ctx.register_middleware("tool_execution", policy_mod.on_tool_execution)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("agentiker_code_intel").warning(
            "policy-Middleware nicht registriert: %s", exc
        )

    # Nutzungs-Messung (0.6.34): zählt pro Dispatcher + op, damit "wird kaum
    # genutzt" künftig eine Zahl hat statt eines Gefühls.
    from . import usage as usage_mod
    ctx.register_hook("post_tool_call", usage_mod.on_post_tool_call)
    # t7: Session-Bilanz (ops_distinct je Session) am Session-Ende schreiben.
    ctx.register_hook("on_session_finalize", usage_mod.on_session_finalize)

    # Bughunt-Domain (Phase 2, aus Scout uebernommen): Persistenz ans
    # Session-Ende (on_session_finalize, nicht on_session_end — der Host feuert
    # letzteres nach jedem Turn), Pattern-Ableitung/Auto-Findings nach Tool-Calls,
    # Intent-Hinweis und Nutzungsmessung als eigene Handler (ein Defekt kippt
    # nicht die code_intel-Hooks).
    try:
        from .bughunt import bughunt_hooks
        ctx.register_hook("post_tool_call", bughunt_hooks.on_post_tool_call)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("agentiker_code_intel").warning(
            "bughunt-Hooks nicht registriert: %s", exc
        )
    try:
        from .bughunt._compat import usage as bughunt_usage
        ctx.register_hook("post_tool_call", bughunt_usage.on_post_tool_call)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("agentiker_code_intel").debug("bughunt-usage: %s", exc)
    # bughunt-Intent-Hinweis laeuft im EINEN pre_llm_call-Pfad (hooks.on_pre_llm_call),
    # nicht als zweiter Handler — der Host ruft pro Hook-Name alle Handler.
    try:
        from .bughunt._compat import memory as bughunt_memory
        ctx.register_hook("post_tool_call", bughunt_memory.on_post_tool_call)
        ctx.register_hook("on_session_finalize", bughunt_memory.on_session_end)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("agentiker_code_intel").debug("bughunt-memory: %s", exc)
#: 11 nie genutzte Tools (30/45-Tage-Nutzungsanalyse, t1-Katalog): abgekuendigt.
#: Sie werden weder im Dispatcher- noch im Legacy-Pfad registriert (Hermes-
#: tool_search-Katalog und Schema enthalten sie nicht mehr). Handler und
#: Tool-Module bleiben fuer Tests/Kompat erhalten.
DEPRECATED_TOOLS = frozenset({
    "code_action", "code_code_lens", "code_document_links", "code_inlay_hints",
    "code_inline_values", "code_linked_editing", "code_merge_conflict_finder",
    "code_metrics", "code_project", "code_projects", "code_selection_range",
})


class _SkipDeprecated:
    """Registrar-Proxy, der Aufrufe fuer ``DEPRECATED_TOOLS`` verwirft."""

    def __init__(self, target: Any) -> None:
        self._target = target

    def register_tool(self, *args: Any, **kwargs: Any) -> Any:
        name = kwargs.get("name")
        if name is None and args:
            name = args[0]
        if isinstance(name, str) and name in DEPRECATED_TOOLS:
            return None
        return self._target.register_tool(*args, **kwargs)

    def __getattr__(self, item: str) -> Any:
        return getattr(self._target, item)


def _skip_deprecated(target: Any) -> Any:
    """Proxy fuer AST-/LSP-/bughunt-Registrierung (auch im build_catalog-Replay)."""
    return _SkipDeprecated(target)


def _register_ast_tools(ctx) -> None:
    """Register all AST-based code_intel tools with ctx.register_tool().

    Called during plugin load. Schemas and handlers imported directly from
    tool sub-modules (statt ueber code_tools-Facade, die 28+ Module ladet).
    """

    from .tools.ast_edit_tools.insert import (
        _handle_code_insert_after,
        _handle_code_insert_before,
    )
    from .tools.ast_edit_tools.move import _handle_code_move
    from .tools.ast_edit_tools.replace_body import _handle_code_replace_body
    from .tools.ast_edit_tools.safe_delete import _handle_code_safe_delete

    # Schemas + Handler aus Tool-Sub-Modulen (direkt, ohne code_tools-Umweg)
    from .tools.ast_edit_tools.schemas import (
        CODE_INSERT_AFTER_SCHEMA,
        CODE_INSERT_BEFORE_SCHEMA,
        CODE_MOVE_SCHEMA,
        CODE_REPLACE_BODY_SCHEMA,
        CODE_SAFE_DELETE_SCHEMA,
    )
    from .tools.batch import (
        CODE_BATCH_REFACTOR_SCHEMA,
        _handle_code_batch_refactor,
    )
    from .tools.blame import (
        CODE_GIT_BLAME_SCHEMA,
        _handle_code_git_blame,
    )
    from .tools.capsule import (
        CODE_CAPSULE_SCHEMA,
        _handle_code_capsule,
    )
    from .tools.complexity import (
        CODE_COMPLEXITY_SCHEMA,
        _handle_code_complexity,
    )
    from .tools.diagram import (
        CODE_DIAGRAM_SYMBOL_SCHEMA,
        _handle_code_diagram_symbol,
    )
    from .tools.diff_analysis import (
        CODE_DIFF_ANALYSIS_SCHEMA,
        _handle_code_diff_analysis,
    )
    from .tools.duplicates_extractor import (
        CODE_DUPLICATES_SCHEMA,
        _handle_code_duplicates,
    )
    from .tools.explain_extractor import (
        CODE_EXPLAIN_SCHEMA,
        _handle_code_explain,
    )
    from .tools.export import (
        CODE_DEPENDENCY_RISK_SCHEMA,
        CODE_DOCSTRING_GENERATE_SCHEMA,
        CODE_EXPORT_SCHEMA,
        _handle_code_dependency_risk,
        _handle_code_docstring_generate,
        _handle_code_export,
    )
    from .tools.framework_op import (
        CODE_FRAMEWORK_SCHEMA,
        _handle_code_framework,
    )
    from .tools.git import (
        CODE_GIT_DIFF_FILE_SCHEMA,
        CODE_GIT_LOG_SYMBOL_SCHEMA,
        CODE_MERGE_CONFLICT_FINDER_SCHEMA,
        CODE_TODO_FINDER_SCHEMA,
        _handle_code_git_diff_file,
        _handle_code_git_log_symbol,
        _handle_code_merge_conflict_finder,
        _handle_code_todo_finder,
    )
    from .tools.graph_analysis import (
        CODE_CYCLE_DETECTOR_SCHEMA,
        CODE_DEPENDENCY_GRAPH_SCHEMA,
        CODE_HOT_PATHS_SCHEMA,
        _handle_code_cycle_detector,
        _handle_code_dependency_graph,
        _handle_code_hot_paths,
    )
    from .tools.impact import (
        CODE_BLAST_RADIUS_SCHEMA,
        CODE_IMPACT_SCHEMA,
        CODE_PR_IMPACT_SCHEMA,
        _handle_code_blast_radius,
        _handle_code_impact,
        _handle_code_pr_impact,
    )
    from .tools.knowledge_graph import (
        CODE_GRAPH_QUERY_SCHEMA,
        CODE_INDEX_SCHEMA,
        _handle_code_graph_query,
        _handle_code_index,
    )
    from .tools.metrics import (
        CODE_METRICS_SCHEMA,
        _handle_code_metrics,
    )
    from .tools.migration import (
        CODE_MIGRATION_SCHEMA,
        _handle_code_migration,
    )
    from .tools.overview import (
        CODE_OVERVIEW_SCHEMA,
        _handle_code_overview,
    )
    from .tools.search_index import (
        CODE_FIND_SCHEMA,
        _handle_code_find,
    )
    from .tools.repo_map import (
        CODE_REPO_MAP_SCHEMA,
        _handle_code_repo_map,
    )
    from .tools.query import (
        CODE_QUERY_SCHEMA,
        _handle_code_query,
    )
    from .tools.refactor_extractor import (
        CODE_REFACTOR_SCHEMA,
        _handle_code_refactor,
    )
    from .tools.review_assistant import (
        CODE_REVIEW_ASSISTANT_SCHEMA,
        _handle_code_review_assistant,
    )
    from .tools.search_by_error import (
        CODE_SEARCH_BY_ERROR_SCHEMA,
        _handle_code_search_by_error,
    )
    from .tools.search_extractor import (
        CODE_SEARCH_SCHEMA,
        _handle_code_search,
    )
    from .tools.security import (
        CODE_SECURITY_SCHEMA,
        _handle_code_security,
    )
    from .tools.symbol_tests import (
        CODE_TESTS_FOR_SYMBOL_SCHEMA,
        _handle_code_tests_for_symbol,
    )
    from .tools.symbols_extractor import (
        CODE_SYMBOLS_SCHEMA,
        _check_code_intel_reqs,
        _handle_code_symbols,
    )
    from .tools.testgen import (
        CODE_GENERATE_TESTS_SCHEMA,
        _handle_code_generate_tests,
    )
    from .tools.timeline import (
        CODE_TIMELINE_SCHEMA,
        _handle_code_timeline,
    )
    from .tools.ui_gap import (
        CODE_UI_GAP_SCHEMA,
        _handle_code_ui_gap,
    )
    from .tools.unused import (
        CODE_UNUSED_FINDER_SCHEMA,
        _handle_code_unused_finder,
    )
    from .tools.workspace import (
        CODE_WORKSPACE_SUMMARY_SCHEMA,
        _handle_code_workspace_summary,
    )
    from .tools.projects_tool import (
        CODE_PROJECTS_SCHEMA,
        CODE_PROJECT_SCHEMA,
        _handle_code_projects,
        _handle_code_project,
    )

    _AST_TOOL_REGISTRATIONS = [
        (CODE_SYMBOLS_SCHEMA, _handle_code_symbols),
        (CODE_SEARCH_SCHEMA, _handle_code_search),
        (CODE_FIND_SCHEMA, _handle_code_find),
        (CODE_REPO_MAP_SCHEMA, _handle_code_repo_map),
        (CODE_REFACTOR_SCHEMA, _handle_code_refactor),
        (CODE_CAPSULE_SCHEMA, _handle_code_capsule),
        (CODE_EXPLAIN_SCHEMA, _handle_code_explain),
        (CODE_WORKSPACE_SUMMARY_SCHEMA, _handle_code_workspace_summary),
        (CODE_IMPACT_SCHEMA, _handle_code_impact),
        (CODE_COMPLEXITY_SCHEMA, _handle_code_complexity),
        (CODE_SEARCH_BY_ERROR_SCHEMA, _handle_code_search_by_error),
        (CODE_HOT_PATHS_SCHEMA, _handle_code_hot_paths),
        (CODE_CYCLE_DETECTOR_SCHEMA, _handle_code_cycle_detector),
        (CODE_DEPENDENCY_GRAPH_SCHEMA, _handle_code_dependency_graph),
        (CODE_BLAST_RADIUS_SCHEMA, _handle_code_blast_radius),
        (CODE_PR_IMPACT_SCHEMA, _handle_code_pr_impact),
        (CODE_TESTS_FOR_SYMBOL_SCHEMA, _handle_code_tests_for_symbol),
        (CODE_QUERY_SCHEMA, _handle_code_query),
        (CODE_REPLACE_BODY_SCHEMA, _handle_code_replace_body),
        (CODE_SAFE_DELETE_SCHEMA, _handle_code_safe_delete),
        (CODE_INSERT_BEFORE_SCHEMA, _handle_code_insert_before),
        (CODE_INSERT_AFTER_SCHEMA, _handle_code_insert_after),
        (CODE_OVERVIEW_SCHEMA, _handle_code_overview),
        (CODE_UNUSED_FINDER_SCHEMA, _handle_code_unused_finder),
        (CODE_METRICS_SCHEMA, _handle_code_metrics),
        (CODE_DUPLICATES_SCHEMA, _handle_code_duplicates),
        (CODE_MOVE_SCHEMA, _handle_code_move),
        (CODE_EXPORT_SCHEMA, _handle_code_export),
        (CODE_DIAGRAM_SYMBOL_SCHEMA, _handle_code_diagram_symbol),
        (CODE_DOCSTRING_GENERATE_SCHEMA, _handle_code_docstring_generate),
        (CODE_DEPENDENCY_RISK_SCHEMA, _handle_code_dependency_risk),
        (CODE_FRAMEWORK_SCHEMA, _handle_code_framework),
        (CODE_UI_GAP_SCHEMA, _handle_code_ui_gap),
        # Git tools
        (CODE_TODO_FINDER_SCHEMA, _handle_code_todo_finder),
        (CODE_MERGE_CONFLICT_FINDER_SCHEMA, _handle_code_merge_conflict_finder),
        (CODE_GIT_LOG_SYMBOL_SCHEMA, _handle_code_git_log_symbol),
        (CODE_GIT_DIFF_FILE_SCHEMA, _handle_code_git_diff_file),
        # Batch refactoring
        (CODE_BATCH_REFACTOR_SCHEMA, _handle_code_batch_refactor),
        # Security scanning
        (CODE_SECURITY_SCHEMA, _handle_code_security),
        # Git blame
        (CODE_GIT_BLAME_SCHEMA, _handle_code_git_blame),
        # Test generation
        (CODE_GENERATE_TESTS_SCHEMA, _handle_code_generate_tests),
        # Migration
        (CODE_MIGRATION_SCHEMA, _handle_code_migration),
        # Diff analysis
        (CODE_DIFF_ANALYSIS_SCHEMA, _handle_code_diff_analysis),
        # Timeline
        (CODE_TIMELINE_SCHEMA, _handle_code_timeline),
        # Knowledge graph
        (CODE_INDEX_SCHEMA, _handle_code_index),
        (CODE_GRAPH_QUERY_SCHEMA, _handle_code_graph_query),
        # Code review
        (CODE_REVIEW_ASSISTANT_SCHEMA, _handle_code_review_assistant),
        # Projektverwaltung
        (CODE_PROJECTS_SCHEMA, _handle_code_projects),
        (CODE_PROJECT_SCHEMA, _handle_code_project),
    ]
    from ._guards import line_guard
    from ._legacy_facade import legacy_facade
    from .tools.catalog_texts import apply_catalog_text

    for schema, handler in _AST_TOOL_REGISTRATIONS:
        if schema.get("name") in DEPRECATED_TOOLS:
            continue
        # t3 (0.6.176): katalogtaugliche Beschreibung (Satz 1 <= 80 Zeichen,
        # DE/EN-Stichworte) — zentral in tools/catalog_texts.py.
        schema = apply_catalog_text(schema)
        try:
            ctx.register_tool(
                name=schema.get("name", ""),
                toolset="agentiker_code_intel",
                schema=schema,
                # R46: zentrale Pfad-/Payload-Fassade fuer alle Legacy-Tools
                # (C-05 would_write, C-06 unlesbar, C-10 leerer Pfad) — nach
                # line_guard, damit dessen Meldungen zuerst kommen.
                handler=legacy_facade(schema, line_guard(schema, handler)),
                description=schema.get("description", ""),
                check_fn=_check_code_intel_reqs,
                emoji="🔍",
            )
        except Exception as e:
            import logging
            logging.getLogger("agentiker_code_intel").warning(
                "Failed to register AST tool '%s': %s", schema.get("name", "?"), e
            )
    import logging
    logging.getLogger("agentiker_code_intel").info(
        "code_intel: %d AST tools registered", len(_AST_TOOL_REGISTRATIONS),
    )
def _wrap_bughunt_response_format(handler):
    """Wendet ``response_format="concise"`` zentral auf das Handler-Ergebnis an.

    Die 14 bughunt-Schemas bewerben ``response_format``; die Verdichtung liegt
    wie im frueheren Scout-Plugin in der Compat-Fassung von ``_fmt`` (Felder
    wie report/content/diagram bleiben ungekuerzt, siehe condense()).
    """
    if handler is None:
        return handler
    from .bughunt._compat._fmt import condense_json, wants_concise

    def wrapped(args: dict | None = None, **kwargs):
        result = handler(args or {}, **kwargs)
        if wants_concise(args):
            return condense_json(result)
        return result

    return wrapped


def _register_bughunt(target) -> None:
    """Registriert die 14 bughunt-Tools aus ``bughunt/data/tool_schemas.json``.

    Quelle ist die JSON-Datei (Name, Handler-Modul/-Name, Schema) — dieselbe
    Wahrheit wie im frueheren Scout-Plugin. Der Namespace-Modus sammelt die
    Registrierungen in den Katalog und baut daraus den 8. Dispatcher
    ``bughunt``; ``CODE_INTEL_NAMESPACES=0`` registriert die 14 Einzeltools
    ``bug_hunt_*`` direkt.
    """
    import importlib
    import json
    from pathlib import Path

    from .tools.catalog_texts import apply_catalog_text

    schema_path = Path(__file__).resolve().parent / "bughunt" / "data" / "tool_schemas.json"
    try:
        entries = json.loads(schema_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("agentiker_code_intel").warning(
            "bughunt: Schemas nicht lesbar (%s): %s", schema_path, exc
        )
        return
    if isinstance(entries, dict):
        entries = entries.get("tools", [])
    registered = 0
    for entry in entries:
        try:
            name = entry["name"]
            schema = apply_catalog_text(entry.get("schema") or {})
            raw_handler_module = entry.get("handler_module") or "code_intel.bughunt.bughunt_tools"
            # Schema-JSON nennt die Paketwurzel historisch "code_intel". Live laedt
            # Hermes das Plugin unter seinem eigenen Paketnamen — daher auf __name__
            # umschreiben, sonst "No module named 'code_intel'" (0.6.155).
            if raw_handler_module == "code_intel" or raw_handler_module.startswith("code_intel."):
                handler_module = __name__ + raw_handler_module[len("code_intel"):]
            else:
                handler_module = raw_handler_module
            handler_name = entry.get("handler_name") or name
            mod = importlib.import_module(handler_module)
            handler = _wrap_bughunt_response_format(getattr(mod, handler_name))
            # R56-24: mit dem Surface-Flip 0.6.176 sind die 14 bug_hunt_*-
            # Einzeltools die Default-Flaeche. Ohne legacy_facade fehlten ihnen
            # cap_output (8-KB-Deckel), Pflichtfeld-/Typ-Validierung und die
            # Payload-Normalisierung — `bug_hunt_pattern {action:list}` lieferte
            # 13 KB statt 8 KB (Namespace: 7,5 KB, status partial).
            from ._legacy_facade import legacy_facade

            handler = legacy_facade(schema, handler)
            target.register_tool(
                name=name,
                toolset="agentiker_code_intel",
                schema=schema,
                handler=handler,
                description=schema.get("description", ""),
            )
            registered += 1
        except Exception as exc:  # noqa: BLE001 — ein Tool darf nicht alle kippen
            logging.getLogger("agentiker_code_intel").warning(
                "bughunt-Tool %s nicht registrierbar: %s", entry.get("name", "?"), exc
            )
    logging.getLogger("agentiker_code_intel").info(
        "code_intel: %d bughunt tools registriert", registered
    )


def _register_lsp_and_cache(ctx) -> None:
    """Register LSP-backed tools, AST tools, and restore the persisted symbol cache.

    Two modes (see namespaces.py):
    * default — deferred legacy single tools: all ~79 ``code_*``/``bug_hunt_*``
      tools are registered 1:1; Hermes defers every tool that is not in the
      eager list (``code_search``, ``code_symbols``, ``code_overview``,
      ``code_diagnostics``) behind tool_search/tool_describe/tool_call.
    * ``CODE_INTEL_NAMESPACES=1`` — 8 namespace dispatchers replace the
      individual schemas; every op still runs the original handler.
    """
    from . import code_tools
    from .namespaces import build_catalog, namespaces_enabled, register_namespaces

    def _register_ast(target) -> None:
        _register_ast_tools(_skip_deprecated(target))

    def _register_lsp(target) -> None:
        try:
            from .lsp_bridge import register_lsp_tools
            register_lsp_tools(_skip_deprecated(target))
        except Exception as e:
            import logging
            logging.getLogger("agentiker_code_intel").warning(
                "LSP tool registration failed: %s", e)

    if namespaces_enabled():
        catalog = build_catalog(_register_ast, _register_lsp, _register_bughunt)
        register_namespaces(ctx, catalog)
    else:
        _register_ast(ctx)
        _register_lsp(ctx)
        _register_bughunt(ctx)

    loaded = code_tools.load_symbol_cache()
    if loaded:
        import logging
        logging.getLogger("agentiker_code_intel").info("Restored %d symbol cache entries from disk", loaded)


_STEERING_SECTION_ID = "code-intel"


def _ops_uebersicht() -> str:
    """Alle Ops je Dispatcher (ohne help/batch) aus ``namespaces.GROUPS``.

    Im deferred Modus steht je Dispatcher nur eine abgeschnittene
    Ein-Zeilen-Beschreibung im tool_search-Katalog; die Ops sah das Modell
    nur nach einem tool_describe (gemessen: 28 Code-Describe-Aufrufe in 30 Tagen
    auf 1996 Calls). Diese Zeile steht im System-Prompt jeder Session und kostet
    kein Schema-Budget. Gemessen vorher: ~20 von 70 Ops in 30 Tagen genutzt.
    """
    try:
        from .namespaces import GROUPS, _EDITOR_ONLY_OPS

        parts = []
        for group, cfg in GROUPS.items():
            ops = [
                o for o in cfg.get("ops", [])
                if o not in ("help", "batch") and o not in _EDITOR_ONLY_OPS
            ]
            if ops:
                parts.append(f"{group}: {'|'.join(ops)}")
        return "; ".join(parts)
    except Exception:  # noqa: BLE001 — Sektion darf nie brechen
        return ""


def _tool_surface_is_dispatcher() -> bool:
    """True, wenn die Namespace-Dispatcher-Flaeche aktiv ist."""
    try:
        from .namespaces import namespaces_enabled

        return bool(namespaces_enabled())
    except Exception:  # noqa: BLE001
        return False


#: Kurzbeschreibung der vier Default-Eager-Tools fuer die Steering-Sektion.
_EAGER_PURPOSE = {
    "code_search": "text/AST search",
    "code_symbols": "symbols of a file",
    "code_overview": "file/dir map",
    "code_diagnostics": "type errors/lint",
}


def _deferred_steering_text(standing_facts) -> str:
    """System-Prompt-Sektion fuer die Deferred-Einzeltool-Flaeche (Default).

    R56-30: die Sektion nennt die *wirksamen* Eager-Tools (Setting
    ``eager_tools``) und die daraus folgende Deferred-Zahl — vorher stand dort
    fest ``code_search, code_symbols, code_overview, code_diagnostics`` und
    ``~75 more``, auch wenn das Setting etwas anderes sagte.
    """
    try:
        eager = tuple(_eager_tools())
    except Exception:  # noqa: BLE001 — Sektion darf nie brechen
        eager = tuple(_EAGER_DEFAULT)
    try:
        total = len(_eager_universe())
    except Exception:  # noqa: BLE001
        total = 79
    deferred = max(total - len(eager), 0)
    eager_list = ", ".join(
        f"`{name}` ({_EAGER_PURPOSE[name]})" if name in _EAGER_PURPOSE else f"`{name}`"
        for name in eager
    )
    return (
        "## Code intelligence (agentiker-code-intel)\n"
        "For any code question use the code_intel tools before read_file/search_files/terminal grep. "
        f"Always loaded (direct): {eager_list}.\n"
        f"~{deferred} more code tools are deferred in the `tool_search` catalog (self-describing names): "
        "code_references, code_definition, code_callers, code_impact, code_blast_radius, "
        "code_security_scan, code_unused_finder, code_workspace_summary, code_rename, "
        "code_replace_body, code_refactor, code_git_blame, bug_hunt_start, ... "
        "Find them with tool_search(queries=[\"<english keywords>\"]) then "
        "tool_describe(names=[...]) then tool_call(calls=[{name, arguments}]).\n"
        "Deutsch -> englische Suchworte: Diagnose=diagnostics/type errors, Referenzen/wer nutzt="
        "references, Aufrufer=callers, Auswirkung=impact/blast radius, Sicherheit=security scan, "
        "tote Funktionen=unused code, Uebersicht=workspace summary, umbenennen=rename, "
        "Historie=blame/timeline, Tests=tests for symbol.\n"
        "read_file remains correct for exact line ranges and non-code files.\n"
        f"- Working on the plugin itself: read {standing_facts} first "
        "(standing facts: gates, env pitfalls).\n"
    )


def _register_steering_section(ctx) -> None:  # noqa: F821
    """Registriere den Code-Intel-Steering-Text als System-Prompt-Sektion.

    Fruehere Versionen patchten die ``description`` der Core-Tools
    (``search_files``/``read_file``/``patch``) im Host-Registry. Das ist eine
    Mutation fremder Schemas; Hermes-Review (PR #157345, Punkt 2) hat sie
    abgelehnt. Der oeffentliche Weg ist ``ctx.register_system_prompt_section``:
    der Text landet im System-Prompt jeder neuen Session und nennt die
    Dispatcher, ohne fremde Tools anzufassen.
    """
    from pathlib import Path

    ops_line = _ops_uebersicht()
    standing_facts = Path(__file__).resolve().parent / "references" / "standing-facts.md"
    if not _tool_surface_is_dispatcher():
        try:
            ctx.register_system_prompt_section(
                _STEERING_SECTION_ID, _deferred_steering_text(standing_facts))
        except Exception as exc:  # noqa: BLE001 — aeltere Hermes-Version ohne diese API
            logging.getLogger("agentiker_code_intel").debug(
                "Steering-Sektion nicht registriert (Hermes-API fehlt): %s", exc)
        return
    try:
        from .hooks import _tool_search_eager_dispatchers

        eager = _tool_search_eager_dispatchers()
    except Exception:  # noqa: BLE001 — Sektion darf nie brechen
        eager = set()
    if eager:
        # Seit 0.6.152 ist code_search direkt (EAGER_TOOLS in _HERMES_CORE_TOOLS);
        # 0.6.162-Experiment: code_lsp zusaetzlich eager (589 -> 482 Tok/Turn).
        # Text dynamisch: er nennt genau die eager Dispatcher und waehlt fuer das
        # Bridge-Beispiel einen deferred Dispatcher (nicht code_lsp, wenn es eager ist).
        names = sorted(eager)
        example_tool = next(
            (t for t in ("code_lsp", "code_graph", "code_edit", "code_review",
                         "code_git", "code_meta", "code_search") if t not in eager),
            "code_lsp",
        )
        if len(names) == 1:
            direct = f"`{names[0]}` is a direct tool"
            rest = "The other six are deferred"
            pron = "it"
        elif len(names) >= 8:
            direct = ", ".join(f"`{n}`" for n in names) + " are direct tools"
            rest = "All dispatchers are direct"
            pron = "them"
        else:
            direct = ", ".join(f"`{n}`" for n in names) + " are direct tools"
            rest = f"The other {7 - len(names)} are deferred"
            pron = "them"
        if len(names) >= 8:
            intro = (
                f"{direct} — call {pron} like any listed tool "
                '(code_search(op="overview", path="…")). '
                f"{rest}; no tool_search/tool_call bridge needed. "
                'Output is compact JSON (pass `format="panel"` for the human view).\n'
            )
        else:
            intro = (
                f"{direct} — call {pron} like any listed tool "
                '(code_search(op="overview", path="…")). '
                f"{rest} while `tool_search` is active — call one in a step: "
                "tool_call({\"calls\":[{\"name\":\"" + example_tool + "\",\"arguments\":"
                "{\"op\":\"references\",\"path\":\"…\",\"line\":N}}]}). Output is compact JSON "
                "(pass `format=\"panel\"` for the human view).\n"
            )
    else:
        intro = (
            "while `tool_search` is active they are deferred — call one in a step: "
            "tool_call({\"calls\":[{\"name\":\"code_search\",\"arguments\":"
            "{\"op\":\"overview\",\"path\":\"…\"}}]}). Output is compact JSON (pass "
            "`format=\"panel\"` for the human view).\n"
        )
    text = (
        "## Code intelligence (agentiker-code-intel)\n"
        "For any question about the code in this workspace, reach for the code_* "
        "dispatchers before read_file/search_files/terminal grep. Each takes `op`. "
        + intro
        + "- Understand a file: `code_search op=overview` (~300 chars) or `op=capsule` "
        "(signature + top references) — not read_file.\n"
        "- Find/navigate: `code_search op=search|symbols`, `code_lsp "
        "op=definition|references|hover` — AST/LSP, no false positives from comments.\n"
        "- Before changing a symbol: `code_graph op=impact|callers|callees`.\n"
        "- After an edit: `code_lsp op=diagnostics` (sec) instead of waiting for tsc/build.\n"
        "- Structural rewrites: `code_edit op=rename|refactor|replace_body`, dry_run=true "
        "first.\n"
        "- Bug-Hunt: `bughunt op=start path=<repo>` -> `scan` -> `triage` -> `verify` -> "
        "`fix` -> `report` (Befunde mit Severity, Workflow statt Einzel-Suche).\n"
        "read_file remains correct for exact line ranges and non-code files.\n"
        f"- Working on the plugin itself: read {standing_facts} first "
        "(standing facts: gates, env pitfalls).\n"
        # Deutsche Suchbegriffe: `tool_search` indexiert nur die Tool-Beschreibungen,
        # und die sind am Schema-Budget (4.898/4.900 Tokens) ausgereizt — ein
        # deutscher Satz pro Dispatcher kostet ~50 Tokens und reisst das Gate.
        # Deshalb die Zuordnung hier: sie kostet kein Schema-Budget, und das
        # Modell sucht danach mit dem *Namen*, was immer trifft. Gemessen:
        # 7 von 7 deutschen Anfragen lieferten 0 Treffer, weil das seltenste
        # Query-Wort in keiner Beschreibung stand.
        + (
            # A4 (Oekonomie 2026-12-30): alle 8 Dispatcher eager -> das op-Enum
            # steht im Schema, die Ops-Liste hier waere 1:1 redundant (~975
            # Zeichen jeden Turn). Die Suchwort-Klammern sind nur fuer den
            # deferred tool_search-Katalog relevant; im eager-Vollbetrieb
            # reicht die kurze Zuordnung.
            "Deutsch -> Dispatcher: Referenzen/Definition/Diagnose = `code_lsp`; "
            "Aufrufer/Auswirkung/Abhaengigkeiten = `code_graph`; umbenennen/Refactoring = "
            "`code_edit`; blame/Historie/Diff = `code_git`; "
            "Review/Sicherheit/Duplikate = `code_review`; Index/Tests/Docstring = "
            "`code_meta`; wo ist X/Symbole = `code_search`.\n"
            if len(eager) >= 8 else
            "Deutsch -> Dispatcher (tool_search-Suchworte in Klammern): Referenzen / "
            "wer benutzt das / Definition / Signatur / Typ / Interface / Diagnose = "
            "`code_lsp` (reference, definition, diagnostics, signature, type, "
            "implementations); Auswirkung / Aufrufer / Abhaengigkeiten / Zyklen = "
            "`code_graph` (callers, callees, impact, dependency, cycle); umbenennen / "
            "ersetzen / Refactoring = `code_edit` (rename, refactor, replace_body); "
            "blame / Historie / wer hat das geaendert / seit wann / Diff / "
            "Merge-Konflikt = `code_git` (blame, timeline, git_diff_file, "
            "merge_conflict_finder); Pruefung / Review / Sicherheit / Duplikate = "
            "`code_review` (review_assistant, diff_analysis, security_scan, "
            "duplicates); Index / Metriken / Abhaengigkeitsrisiko / Tests erzeugen / "
            "Docstring = `code_meta` (index, workspace_symbols, dependency_risk, "
            "generate_tests, docstring_generate); wo ist X / Uebersicht / Symbole / "
            "Fehler/Stacktrace = `code_search` (overview, symbols, search, "
            "search_by_error). Bei `tool_search` englische Tool-/Op-Namen suchen "
            "(z. B. 'code_graph callers'), nicht die deutsche Formulierung.\n"
            + (f"Ops je Dispatcher (ohne help/batch): {ops_line}\n" if ops_line else "")
        )
    )
    try:
        ctx.register_system_prompt_section(_STEERING_SECTION_ID, text)
    except Exception as exc:  # noqa: BLE001 — aeltere Hermes-Version ohne diese API
        logging.getLogger("agentiker_code_intel").debug(
            "Steering-Sektion nicht registriert (Hermes-API fehlt): %s", exc)
# Subagent-Steering: kein Core-Patch mehr. Zwei frueher hier installierte Rebinds sind
# entfallen (siehe references/core-override-analysis.md):
#   * delegate_tool_toolsets.DEFAULT_TOOLSETS.append(...) — Child-Toolsets werden seit
#     v0.23.1 vom Parent geerbt; der Default greift nur im Fallback ohne Parent-Toolsets.
#   * Patch von tools.delegate_tool._build_child_system_prompt — ersetzt durch den
#     oeffentlichen Hook pre_llm_call (hooks.on_pre_llm_call), der fuer jeden Turn eines
#     Subagenten feuert, wenn ``parent_session_id`` gesetzt ist.
# Die Paketliste lebt in _dep_hint (Import oben), damit Plugin-Load und
# Fehlerpfade dieselbe Wahrheit benutzen (Bughunt Runde 8, R8-01/R8-D2).


def _missing_deps() -> list[str]:
    """Gibt die pip-Namen aller nicht importierbaren Code-Intel-Abhaengigkeiten zurueck."""
    import importlib

    missing: list[str] = []
    for pkg_name, import_name in _DEP_IMPORTS:
        try:
            importlib.import_module(import_name)
        except ImportError:
            missing.append(pkg_name)
    return missing


def _ensure_deps() -> None:
    """Pruefe die Code-Intel-Abhaengigkeiten und melde fehlende.

    Wichtig: Es wird NICHT ungefragt installiert. Ein Plugin-Load darf das
    Runtime-venv nicht veraendern (Hermes-Review: offline/parallele Starts/
    Package-Konflikte koennen das Environment beschaedigen). Installation nur mit
    ``CODE_INTEL_AUTO_INSTALL=1`` und ausschliesslich in ``sys.executable``.

    Hintergrund: Nach einem Hermes-Update laeuft eine NEUE Runtime-venv
    (z.B. Python 3.14 unter ``~/.hermes/installs/<id>/environments/<id>/venv``);
    dort fehlen die Grammatiken und ALLE AST-Tools fallen still aus.
    """
    import logging
    import os
    import subprocess
    import sys

    logger = logging.getLogger(__name__)

    missing = _missing_deps()
    if not missing:
        return

    logger.warning(
        "code_intel: %d Python-Abhaengigkeit(en) fehlen: %s — AST-Tools liefern ohne sie "
        "keine Ergebnisse. %s",
        len(missing), ", ".join(missing), install_hint(),
    )

    if os.environ.get("CODE_INTEL_AUTO_INSTALL") != "1":
        return

    try:
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", *missing],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300,
        )
        logger.info("✅ Dependencies installiert (CODE_INTEL_AUTO_INSTALL=1): %s", missing)
    except Exception as e:  # noqa: BLE001 — Plugin-Load darf nie crashen
        logger.error(
            "❌ Auto-Install fehlgeschlagen: %s. Manuell: %s -m pip install %s",
            e, sys.executable, " ".join(missing),
        )


def _register_bundled_skill(ctx) -> None:  # noqa: F821
    """Registriert ``skills/SKILL.md`` als plugin-eigenen Skill (``plugin:skill``).

    ``ctx.register_skill`` (hermes_cli/plugins_content.py) macht die Doku
    portabel: read-only, Namespace aus dem Manifest-Namen, gelistet in
    ``skills_list`` und ``<available_skills>``. Fehlt die API (aeltere
    Hermes-Version), wird das als Warnung geloggt — der Skill ist dann nicht
    sichtbar (der externe ``skills.external_dirs``-Eintrag ist seit 0.6.147
    bewusst entfernt, sonst gaebe es zwei Eintraege).
    """
    from pathlib import Path

    logger = logging.getLogger("agentiker_code_intel")
    skill_md = Path(__file__).resolve().parent / "skills" / "SKILL.md"
    if not skill_md.is_file():
        logger.warning("Skill-Datei fehlt, nichts registriert: %s", skill_md)
        return
    description = "agentiker-code-intel — Plugin-Maintenance: Struktur, Gates, Env-Fallen"
    try:
        head = skill_md.read_text(encoding="utf-8", errors="replace")[:4000]
        m = re.search(r"^description:\s*\"?(.+?)\"?\s*$", head, re.M)
        parsed = m.group(1).strip() if m else ""
        # YAML-Block-Skalare (|, >) sind mehrzeilig — Regex ist dafuer kein Parser.
        if parsed and parsed not in ("|", ">", "|-", ">-", "|+", ">+"):
            description = parsed
    except OSError:
        pass
    register_skill = getattr(ctx, "register_skill", None)
    if not callable(register_skill):
        logger.warning(
            "Skill nicht registriert: ctx.register_skill fehlt (Hermes-Version zu alt?)")
        return
    try:
        register_skill("agentiker-code-intel", skill_md, description=description)
    except Exception as exc:  # noqa: BLE001 — Skill-Registrierung darf den Load nie brechen
        logger.warning("Skill-Registrierung fehlgeschlagen: %s", exc)


# Hot-Path der Adoption (t2, Plan tool-search-umstellung 2026-12-31): Default
# ist die Deferred-Einzeltool-Flaeche — nur die 4 Arbeitstiere stehen direkt
# im Tool-Set (eager); der Rest (~75 Tools) liegt im tool_search-Katalog.
# Dispatcher-Modus (CODE_INTEL_NAMESPACES=1) hat seine eigene 8er-Liste.
# Ruecknahme ohne Codeaenderung: Setting ``eager_tools`` (CSV) bzw.
# ``CODE_INTEL_EAGER_TOOLS``; wirksame Liste liefert ``_eager_tools()``.
_EAGER_DEFAULT = ("code_search", "code_symbols", "code_overview", "code_diagnostics")
_EAGER_DISPATCHER_DEFAULT = (
    "code_search", "code_lsp", "code_graph", "code_edit",
    "code_review", "code_git", "code_meta", "bughunt",
)
#: Kompatibilitaetsname (Hooks/Tests) — die wirksame Liste liefert ``_eager_tools()``.
EAGER_TOOLS = _EAGER_DEFAULT


def _eager_default() -> tuple[str, ...]:
    """Modus-Default: 4 Einzeltools (deferred) bzw. 8 Dispatcher (Namespace-Modus)."""
    try:
        from .namespaces import namespaces_enabled

        if namespaces_enabled():
            return _EAGER_DISPATCHER_DEFAULT
    except Exception:  # noqa: BLE001 — Modus-Frage darf nicht kippen
        pass
    return _EAGER_DEFAULT


def _legacy_tool_names() -> set[str]:
    """Namen der Einzeltool-Flaeche (Default): ``code_<op>`` + ``bug_hunt_*``.

    R56-20: Quelle ist dieselbe Wahrheit wie die Registrierung —
    ``namespaces.GROUPS`` (ohne die ``bughunt``-Gruppe, deren ops heissen
    ``start``/``finding``/... und ergeben ``bug_hunt_*``-Namen) minus
    ``DEPRECATED_TOOLS`` plus ``bughunt/data/tool_schemas.json``.
    65 + 14 = 79 (gemessen gegen ``get_all_tool_names``).
    """
    names: set[str] = set(_EAGER_DEFAULT)
    try:
        from .namespaces import GROUPS

        for key, group in GROUPS.items():
            if key == "bughunt":
                continue
            for op in group.get("ops") or []:
                name = f"code_{op}"
                if name not in DEPRECATED_TOOLS:
                    names.add(name)
    except Exception:  # noqa: BLE001 — Namensliste darf nichts kippen
        pass
    try:
        import json
        from pathlib import Path

        schema_path = Path(__file__).resolve().parent / "bughunt" / "data" / "tool_schemas.json"
        entries = json.loads(schema_path.read_text(encoding="utf-8"))
        if isinstance(entries, dict):
            entries = entries.get("tools", [])
        for entry in entries or []:
            name = entry.get("name")
            if isinstance(name, str) and name:
                names.add(name)
    except Exception:  # noqa: BLE001 — fehlende Datei = nur code_*-Namen
        pass
    return names


def _eager_universe() -> set[str]:
    """Tool-Namen der aktiven Flaeche (R56-20).

    Dispatcher-Modus: die 8 Dispatcher. Default (Einzeltool-Flaeche): alle 79
    registrierten ``code_*``/``bug_hunt_*``. Ein Setting-Wert der jeweils
    anderen Flaeche (z.B. ``code_lsp`` im Default) wurde vorher still
    akzeptiert und machte damit alle Default-Eager-Tools deferred.
    """
    if _tool_surface_is_dispatcher():
        return set(_EAGER_DISPATCHER_DEFAULT)
    return _legacy_tool_names()


def _eager_tools() -> tuple[str, ...]:
    """Wirksame Eager-Liste: Setting ``eager_tools`` (CSV) > Modus-Default.

    R56-20: gefiltert gegen die aktive Flaeche; bleibt nichts gueltig, gilt
    der Modus-Default (nie eine leere/leere-Wirkung-Liste).
    """
    default = _eager_default()
    try:
        from ._settings import get_setting

        raw = str(get_setting("eager_tools") or "")
    except Exception:  # noqa: BLE001 — fehlende Settings duerfen nichts kippen
        return default
    names = [part.strip() for part in raw.split(",") if part.strip()]
    universe = _eager_universe()
    # R57-06: Duplikate (code_search,code_search) zaehlten im Steering-Text und
    # in der Deferred-Zahl mit — Reihenfolge erhalten, erstes Vorkommen gewinnt.
    valid = tuple(dict.fromkeys(name for name in names if name in universe))
    return valid or default


def _mark_tools_eager() -> None:
    """Traegt die Hot-Path-Tools in Hermes' Core-Liste ein (macht sie eager).

    ``tools/tool_search.py::is_deferrable_tool_name()`` behaelt ein Tool nur
    dann eager, wenn es in ``toolsets._HERMES_CORE_TOOLS`` steht. Plugin-Tools
    stehen dort nie — ohne diesen Eintrag ist ``code_search`` ausschliesslich
    ueber die Bridge (``tool_call``) erreichbar. Gemessen (30 Tage, state.db):
    code_search ist 1842 von 2123 code_*-Calls (87 %); Schema 3.282 Zeichen
    ≈ 841 Tokens pro Turn. code_lsp ist der zweithaeufigste Dispatcher (30 d:
    112 Calls, 7 d: 35) und kostet 482 Tok/Turn — seit 0.6.162 im Eager-Experiment.
    Messung: ``scripts/tool_schema_audit.py .``.

    Fail-open: Aendert eine kuenftige Hermes-Version die Interna, bleibt es
    beim bisherigen Deferral — kein Crash, kein Startabbruch. Die
    Toolset-Bundles der Plattformen sind beim Import bereits gebaut und
    werden durch den Append nicht veraendert.
    """
    try:
        import os

        eager = _eager_tools()
        if os.environ.get("HERMES_PLUGIN_HOST_PROCESS") == "1":
            # Im Plugin-Host laeuft eine eigene Kopie der Core-Module: der Append erreicht
            # Hermes nie. Klar sagen statt still wirkungslos.
            logging.getLogger("agentiker_code_intel").warning(
                "code_intel: die eager-Markierung wirkt im Plugin-Host nicht "
                "(plugins.isolation: host) — %s bleibt dort nur ueber die Tool-Bridge erreichbar",
                ", ".join(eager),
            )
            return
        import toolsets  # type: ignore[import-not-found]

        core = getattr(toolsets, "_HERMES_CORE_TOOLS", None)
        if not isinstance(core, list):
            # Kein Attribut-Rebind: ``hermes plugins validate`` verbietet
            # ``toolsets._HERMES_CORE_TOOLS = ...`` (no core override). Ein
            # Methodenaufruf auf der Host-Liste ist erlaubt; andere Typen
            # bleiben unangetastet (fail-open).
            logging.getLogger("agentiker_code_intel").warning(
                "code_intel: _HERMES_CORE_TOOLS ist %s statt list — Tools bleiben deferred",
                type(core).__name__,
            )
            return
        added = [name for name in eager if name not in core]
        core.extend(added)
        logging.getLogger("agentiker_code_intel").info(
            "code_intel: %d tools eager (%s)", len(added), ", ".join(added) or "keine"
        )
    except Exception as e:  # pragma: no cover - nur bei Hermes-Interna-Aenderung
        logging.getLogger("agentiker_code_intel").warning(
            "code_intel: eager-Markierung fehlgeschlagen (Tools bleiben deferred): %s", e
        )


def register(ctx: PluginContext) -> None:  # noqa: F821
    """Plugin entry point: register skills, commands, toolsets, hooks, and steering."""
    _ensure_deps()
    from hermes_cli.plugins import (
        PluginContext,  # noqa: F811, F401 — lazy import, nur in Hermes-Runtime
    )

    _mark_tools_eager()
    _register_command_and_hooks(ctx)
    _register_steering_section(ctx)
    _register_bundled_skill(ctx)
    _register_lsp_and_cache(ctx)
