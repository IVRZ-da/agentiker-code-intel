"""lsp/handlers.py — Tool schemas, handlers, and registration extracted from lsp_bridge.py."""

from __future__ import annotations

from .._guards import line_guard
from .._legacy_facade import legacy_facade
from .bridge import logger
from .tools import (
    CODE_ACTION_SCHEMA,
    CODE_CALL_HIERARCHY_SCHEMA,
    CODE_CALLEES_SCHEMA,
    CODE_CALLERS_SCHEMA,
    CODE_CODE_LENS_SCHEMA,
    # New LSP 3.18 schemas
    CODE_COMPLETION_SCHEMA,
    CODE_DEFINITION_SCHEMA,
    CODE_DIAGNOSTICS_SCHEMA,
    CODE_DOCUMENT_LINKS_SCHEMA,
    CODE_DOCUMENT_SYMBOLS_SCHEMA,
    CODE_FOLDING_RANGE_SCHEMA,
    CODE_FORMAT_SCHEMA,
    CODE_HIGHLIGHT_SCHEMA,
    CODE_HOVER_SCHEMA,
    CODE_IMPLEMENTATIONS_SCHEMA,
    CODE_INLAY_HINTS_SCHEMA,
    CODE_INLINE_VALUES_SCHEMA,
    CODE_LINKED_EDITING_SCHEMA,
    CODE_PREPARE_RENAME_SCHEMA,
    CODE_REFERENCES_SCHEMA,
    CODE_RENAME_SCHEMA,
    CODE_SELECTION_RANGE_SCHEMA,
    # New LSP 3.18.3 schemas
    CODE_SEMANTIC_TOKENS_SCHEMA,
    CODE_SIGNATURES_SCHEMA,
    CODE_TYPE_DEFINITION_SCHEMA,
    CODE_TYPE_HIERARCHY_SCHEMA,
    CODE_WORKSPACE_SYMBOLS_SCHEMA,
    _handle_code_action,
    _handle_code_call_hierarchy,
    _handle_code_callees,
    _handle_code_callers,
    _handle_code_code_lens,
    # New LSP 3.18 handlers
    _handle_code_completion,
    _handle_code_definition,
    _handle_code_diagnostics,
    _handle_code_document_links,
    _handle_code_document_symbols,
    _handle_code_folding_range,
    _handle_code_format,
    _handle_code_highlight,
    _handle_code_hover,
    _handle_code_implementations,
    _handle_code_inlay_hints,
    _handle_code_inline_values,
    _handle_code_linked_editing,
    _handle_code_prepare_rename,
    _handle_code_references,
    _handle_code_rename,
    _handle_code_selection_range,
    # New LSP 3.18.3 handlers
    _handle_code_semantic_tokens,
    _handle_code_signatures,
    _handle_code_type_definition,
    _handle_code_type_hierarchy,
    _handle_code_workspace_symbols,
)


def _register_lsp_tool(ctx, schema, handler):
    """Register a single LSP tool via ctx.register_tool().

    NOTE: pass the FULL schema dict. ``tools.registry.register()`` reads
    ``schema.get("parameters")`` itself; handing it the inner parameters object
    made that lookup return None -> every LSP tool was published with an empty
    ``{"properties": {}}`` schema and was uncallable (schema_sanitizer filled the
    gap). See tests/test_lsp_registration_schema.py.
    """
    try:
        from ..tools.catalog_texts import apply_catalog_text

        # t3 (0.6.176): Katalogbeschreibung (Satz 1 <= 80 Zeichen, DE/EN-Suchworte).
        schema = apply_catalog_text(schema)
        ctx.register_tool(
            name=schema["name"],
            toolset="agentiker_code_intel",
            schema=schema,
            # R46-B-06: derselbe Pfad-Check wie bei den AST-Tools — unlesbare
            # Datei, FIFO und Symlink-auf-Verzeichnis kommen sonst als
            # "No document symbols returned"/"No LSP bridge available" an.
            handler=legacy_facade(schema, handler),
            description=schema["description"],
        )
    except Exception as e:
        logger.warning("Failed to register tool '%s': %s", schema.get("name", "?"), e)


_lsp_tool_registrations = [
    (CODE_DEFINITION_SCHEMA, _handle_code_definition),
    (CODE_TYPE_HIERARCHY_SCHEMA, _handle_code_type_hierarchy),
    (CODE_CALL_HIERARCHY_SCHEMA, _handle_code_call_hierarchy),
    (CODE_HIGHLIGHT_SCHEMA, _handle_code_highlight),
    (CODE_INLAY_HINTS_SCHEMA, _handle_code_inlay_hints),
    (CODE_DOCUMENT_SYMBOLS_SCHEMA, _handle_code_document_symbols),
    (CODE_REFERENCES_SCHEMA, _handle_code_references),
    (CODE_DIAGNOSTICS_SCHEMA, _handle_code_diagnostics),
    (CODE_CALLERS_SCHEMA, _handle_code_callers),
    (CODE_CALLEES_SCHEMA, _handle_code_callees),
    (CODE_WORKSPACE_SYMBOLS_SCHEMA, _handle_code_workspace_symbols),
    (CODE_RENAME_SCHEMA, _handle_code_rename),
    (CODE_HOVER_SCHEMA, _handle_code_hover),
    (CODE_FORMAT_SCHEMA, _handle_code_format),
    (CODE_TYPE_DEFINITION_SCHEMA, _handle_code_type_definition),
    (CODE_IMPLEMENTATIONS_SCHEMA, _handle_code_implementations),
    (CODE_SIGNATURES_SCHEMA, _handle_code_signatures),
    (CODE_ACTION_SCHEMA, _handle_code_action),
    # New LSP 3.18 tools
    (CODE_COMPLETION_SCHEMA, _handle_code_completion),
    (CODE_CODE_LENS_SCHEMA, _handle_code_code_lens),
    (CODE_FOLDING_RANGE_SCHEMA, _handle_code_folding_range),
    (CODE_SELECTION_RANGE_SCHEMA, _handle_code_selection_range),
    (CODE_LINKED_EDITING_SCHEMA, _handle_code_linked_editing),
    (CODE_PREPARE_RENAME_SCHEMA, _handle_code_prepare_rename),
    # New LSP 3.18.3 tools
    (CODE_SEMANTIC_TOKENS_SCHEMA, _handle_code_semantic_tokens),
    (CODE_DOCUMENT_LINKS_SCHEMA, _handle_code_document_links),
    (CODE_INLINE_VALUES_SCHEMA, _handle_code_inline_values),
]


def register_lsp_tools(ctx) -> None:
    """Register LSP-backed tools via PluginContext.

    Called from ``__init__.py`` to make tools available to the agent.
    Tools in ``code_intel.DEPRECATED_TOOLS`` (nie genutzte Editor-Ops, 2026-12-31)
    werden uebersprungen — sie sind weder im Dispatcher- noch im Legacy-Katalog.
    """
    try:
        from .. import DEPRECATED_TOOLS  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 — Import-Zyklus/Teilimport: dann nichts streichen
        DEPRECATED_TOOLS = frozenset()  # type: ignore[assignment]
    registered = 0
    for schema, handler in _lsp_tool_registrations:
        if schema.get("name") in DEPRECATED_TOOLS:
            continue
        _register_lsp_tool(ctx, schema, line_guard(schema, handler))
        registered += 1

    logger.info("code_intel: %d LSP tools registered via ctx.register_tool()", registered)
