"""lsp/extra/ — LSP code action tool + helpers."""
from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional

from ..._fmt import fmt_err, fmt_ok
from ..._offsets import line_starts, position_to_offset, read_source, write_source
from ..._write_guard import guard_write, reject_symlink_target
from .._uris import uri_to_path
from ..bridge import (
    _detect_language_for_lsp,
    get_lsp_manager,
    logger,
)


def _filter_diagnostics_in_range(bridge, file_path: str, lsp_line: int, lsp_end_line: int) -> list:
    """Pull diagnostics from bridge and filter to those overlapping the given range."""
    diags = bridge.publish_diagnostics(file_path) or []
    return [
        d for d in diags
        if d.get("range", {}).get("start", {}).get("line", -1) <= lsp_end_line
        and d.get("range", {}).get("end", {}).get("line", -1) >= lsp_line
    ]


def _summarize_actions(actions: list) -> list:
    """Summarize LSP code actions for display."""
    summary = []
    for i, a in enumerate(actions):
        if not isinstance(a, dict):
            continue
        summary.append({
            "index": i,
            "title": a.get("title", ""),
            "kind": a.get("kind", ""),
            "is_preferred": a.get("isPreferred", False),
            "has_edit": bool(a.get("edit")),
            "has_command": bool(a.get("command")),
        })
    return summary


def _apply_resource_operation(change: dict) -> dict:
    """``documentChanges``-Eintrag ohne ``textDocument`` ausfuehren (R39-P2-04).

    Vorher wurden ``create``/``rename``/``delete`` stillschweigend verworfen: der
    Aufrufer bekam ``[*]`` bzw. nur die Text-Edit-Status und konnte „nichts zu tun"
    nicht von „nicht unterstuetzt" unterscheiden. ``delete`` bleibt bewusst
    abgelehnt — es ist nicht reversibel und gehoert nicht in einen Quick-Fix.
    """
    kind = str(change.get("kind") or "").strip().lower()
    old = uri_to_path(change.get("oldUri") or "")
    new = uri_to_path(change.get("newUri") or "")

    if not kind:
        return {"file": old or new or "?", "edits": 0,
                "status": "error: documentChanges entry without kind"}
    if kind == "create":
        # R41-B8: fehlte newUri, wurde ``Path("")`` = CWD geprueft und die
        # Antwort meldete "already exists" mit applied true.
        if not new:
            return {"file": "?", "edits": 0,
                    "status": "error: create needs newUri", "operation": "create"}
        target = Path(new)
        denied = reject_symlink_target(target) or guard_write(target)
        if denied:
            return {"file": new, "edits": 0, "status": f"error: {denied}"}
        try:
            if target.exists():
                # R42-P3-A7: ``ok`` hiess hier "nichts erzeugt, aber Erfolg" — die
                # Datei landete damit in ``applied_files``. ``skipped`` haelt
                # "nichts passiert" von "erzeugt" getrennt.
                return {"file": new, "edits": 0, "status": "skipped", "operation": "create",
                        "note": "already exists — nothing created"}
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("", encoding="utf-8")
            return {"file": new, "edits": 1, "status": "ok", "operation": "create"}
        except OSError as exc:
            return {"file": new, "edits": 0, "status": f"error: {exc}", "operation": "create"}
    if kind == "rename":
        if not old or not new:
            return {"file": old or new or "?", "edits": 0,
                    "status": "error: rename needs oldUri and newUri"}
        denied = (reject_symlink_target(Path(old)) or reject_symlink_target(Path(new))
                  or guard_write(Path(old)) or guard_write(Path(new)))
        if denied:
            return {"file": new, "edits": 0, "status": f"error: {denied}", "operation": "rename"}
        try:
            Path(new).parent.mkdir(parents=True, exist_ok=True)
            os.replace(old, new)
            return {"file": new, "edits": 1, "status": "ok", "operation": "rename",
                    "from": old}
        except OSError as exc:
            return {"file": new, "edits": 0, "status": f"error: {exc}", "operation": "rename"}
    if kind == "delete":
        return {"file": old or "?", "edits": 0,
                "status": "error: resource operation 'delete' is not supported — "
                          "delete the file explicitly if intended",
                "operation": "delete"}
    return {"file": old or new or "?", "edits": 0,
            "status": f"error: unknown resource operation {kind!r}"}


def _apply_workspace_edit(workspace_edit: dict) -> List[dict]:
    """Apply an LSP WorkspaceEdit to the filesystem. Returns per-file status list.

    Shared between code_action and (in future) any tool that produces edits.
    """
    edits_by_file: dict = {}
    for uri, text_edits in (workspace_edit.get("changes") or {}).items():
        edits_by_file.setdefault(uri_to_path(uri), []).extend(text_edits)
    resource_ops: list = []
    for doc_change in workspace_edit.get("documentChanges") or []:
        if "textDocument" in doc_change:
            fp = uri_to_path(doc_change["textDocument"].get("uri", ""))
            edits_by_file.setdefault(fp, []).extend(doc_change.get("edits", []))
        else:
            resource_ops.append(doc_change)

    # R39-P2-04: Resource-Operationen zuerst — ein rename muss stehen, bevor
    # Text-Edits auf den neuen Pfad laufen koennten.
    applied = [_apply_resource_operation(change) for change in resource_ops]
    for fp, tedits in edits_by_file.items():
        # Symlink-Guard vor jedem Lesen: `resolve()` folgt dem Link, danach ist
        # nicht mehr feststellbar, dass in eine fremde Datei geschrieben wird
        # (R8-07 — bisher lief hier nur die Host-Denylist).
        _denied = reject_symlink_target(fp) or guard_write(fp)
        if _denied:
            applied.append({"file": fp, "edits": len(tedits), "status": f"error: {_denied}"})
            continue
        try:
            # Zeilenenden und Kodierung bleiben erhalten (R9B-02/R9B-03).
            content, encoding = read_source(fp)
            starts = line_starts(content)
            positioned = []
            for edit in tedits:
                start = edit["range"]["start"]
                end = edit["range"]["end"]
                start_off = position_to_offset(
                    content, start["line"], start["character"], starts=starts
                )
                end_off = position_to_offset(
                    content, end["line"], end["character"], starts=starts
                )
                if start_off is None or end_off is None:
                    raise ValueError(
                        f"edit range out of file: line {start['line']}..{end['line']} "
                        f"(file has {max(0, len(starts) - 1)} lines)"
                    )
                positioned.append((start_off, end_off, edit["newText"]))

            # R39-P3-02: LSP-WorkspaceEdits muessen disjunkt und aufsteigend sein.
            # Vorher wurden sie still angewendet — ueberlappend ergab "Xamma",
            # invertiert "alpha bet beta gamma", jeweils mit status ok.
            if any(start > end for start, end, _text in positioned):
                raise ValueError("edit range inverted (start > end)")
            _ordered = sorted(positioned, key=lambda item: (item[0], item[1]))
            for (_s1, _e1, _t1), (_s2, _e2, _t2) in zip(_ordered, _ordered[1:]):
                if _e1 > _s2:
                    raise ValueError(
                        f"overlapping edits at offset {_s2}..{_e1} — "
                        "workspace edits must be disjoint"
                    )

            new_content = content
            for start_off, end_off, new_text in sorted(
                positioned, key=lambda item: item[0], reverse=True
            ):
                new_content = new_content[:start_off] + new_text + new_content[end_off:]
            write_source(fp, new_content, encoding)
            applied.append({"file": fp, "edits": len(tedits), "status": "ok"})
        except Exception as exc:
            applied.append({"file": fp, "edits": len(tedits), "status": f"error: {exc}"})
            logger.exception("apply_workspace_edit failed for %s", fp)
    return applied


def code_action_tool(
    path: str,
    line: int,
    end_line: Optional[int] = None,
    only_kinds: Optional[List[str]] = None,
    apply_index: Optional[int] = None,
    language: Optional[str] = None,
) -> str:
    """Request available LSP code actions (quick-fixes, organize imports, source actions).

    Two modes:
      1. apply_index=None (default): list all available actions. Inspect titles + kinds.
      2. apply_index=N: apply the Nth action (0-based) — writes files / runs commands.

    Common kinds:
      - quickfix: fix a diagnostic (e.g. add missing import)
      - source.organizeImports: organize all imports in the file
      - source.fixAll: apply all auto-fixable issues
      - refactor.extract: extract function/variable
      - refactor.inline: inline function/variable

    Args:
        path: Absolute file path.
        line: 1-based line number.
        end_line: 1-based end line for range-based actions (defaults to line).
        only_kinds: Optional filter list (e.g. ["source.organizeImports"]).
        apply_index: If set, apply the Nth action returned (0-based). Otherwise list-only.
        language: Language override.
    """

    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")
    # R54-05: LSP-Code-Actions schreiben Dateien (apply_index). Der rohe Pfad
    # wird vor dem Resolve geprueft — sonst fuehrte ein Symlink ins Ziel
    # ausserhalb, status ok (wie in apply_edits_by_file geschlossen).
    _denied = reject_symlink_target(path) or guard_write(target)
    if _denied:
        return fmt_err(_denied)

    lang = language or _detect_language_for_lsp(str(target))
    if not lang:
        # R40-B04: die Bridge wurde hier nie gefragt — unerkannt war die
        # Sprache. Acht Zeilen tiefer ist dieselbe Klasse schon richtig gefixt.
        return fmt_err(
            f"Cannot detect language for {path} — pass language= "
            "(e.g. python, typescript, tsx, javascript)"
        )

    lsp_line = int(line) - 1
    lsp_end_line = (end_line - 1) if end_line else lsp_line

    manager = get_lsp_manager()
    bridge = manager.get_bridge(lang, str(target))
    if bridge is None or not bridge.ensure_initialized():
        # R39-P2-20: der Pfad existiert; es fehlt der Language-Server.
        return fmt_err(
            f"No language server available for {lang} — install it or pass language= "
            f"(file exists: {path})"
        )

    relevant_diags = _filter_diagnostics_in_range(bridge, str(target), lsp_line, lsp_end_line)

    actions = bridge.code_action(
        str(target), lsp_line, 0, lsp_end_line, 999,
        only_kinds=only_kinds, diagnostics=relevant_diags,
    ) or []

    if not actions:
        return fmt_ok({
            "found": False,
            "query": {"path": str(target), "line": line, "end_line": end_line, "only_kinds": only_kinds},
            "diagnostics_in_range": len(relevant_diags),
            "hint": "No actions available. Try widening range, removing only_kinds filter, or check diagnostics first.",
        })

    summary = _summarize_actions(actions)

    if apply_index is None:
        return fmt_ok({
            "found": True,
            "lsp_server": bridge.command,
            "diagnostics_in_range": len(relevant_diags),
            "actions": summary,
            "hint": "Re-run with apply_index=N to apply. Prefer is_preferred=true actions for safe quick-fixes.",
        })

    if apply_index < 0 or apply_index >= len(actions):
        # R39-P2-20: out of range ist kein Pfadproblem.
        return fmt_err(
            f"apply_index {apply_index} out of range — {len(actions)} action(s) available "
            f"(valid: 0..{len(actions) - 1})"
        )

    action = actions[apply_index]
    applied_edits = []
    cmd_result = None
    cmd_executed = False

    if action.get("edit"):
        applied_edits = _apply_workspace_edit(action["edit"])

    if action.get("command"):
        cmd = action["command"]
        if isinstance(cmd, dict):
            # R39-P3-03: ein Server kann JSON-null zurueckgeben, waehrend der Befehl
            # sehr wohl lief. `applied` hing vorher am Result-Wert.
            cmd_executed = True
            cmd_result = bridge.execute_command(cmd.get("command", ""), cmd.get("arguments"))
            # Some servers send back a WorkspaceEdit via applyEdit instead — already
            # handled by the bridge's incoming dispatch. For now we just record the result.

    ok_files = [e for e in applied_edits if e.get("status") == "ok"]
    failed_files = [
        {"file": e.get("file"), "error": e.get("status")}
        for e in applied_edits
        if str(e.get("status", "")).startswith("error")
    ]
    # R38-04 (R37-16): "applied": True stand hier unbedingt — auch wenn jede
    # Datei scheiterte (0444, Symlink-Guard, Range out of file). Jetzt sagt der
    # Payload, was wirklich geschrieben wurde; ein Teilfehler ist als solcher
    # markiert, statt Erfolg zu behaupten.
    if failed_files and not ok_files:
        return fmt_err(
            "Kein Edit uebernommen — "
            + "; ".join(f"{f['file']}: {f['error']}" for f in failed_files[:3])
        )

    payload = {
        "applied": bool(ok_files) or cmd_executed,
        "action": {"title": action.get("title", ""), "kind": action.get("kind", "")},
        "edits_applied": applied_edits,
        "applied_files": [e.get("file") for e in ok_files],
        "failed_files": failed_files,
        "command_result": cmd_result,
        "command_executed": cmd_executed,
    }
    # R39-P3-04: eine Action ohne edit und ohne command ist ein Leerlauf — der
    # Payload sah bisher wie "nichts zu tun" aus, ohne Warnung.
    if not action.get("edit") and not action.get("command"):
        payload["warning"] = (
            "action hat weder edit noch command — der Language-Server lieferte "
            "einen leeren Vorschlag; es wurde nichts geschrieben."
        )
    if failed_files:
        payload["partial"] = True
        payload["status"] = "partial"
        payload["warning"] = (
            f"{len(failed_files)} Datei(en) nicht geschrieben, {len(ok_files)} uebernommen — "
            "kein Rollback; failed_files pruefen."
        )
    return fmt_ok(payload)


CODE_ACTION_SCHEMA = {
    "name": "code_action",
    "description": (
        "Request LSP code actions: quick-fixes, organize imports, source.fixAll, refactor.extract/inline. "
        "Two modes — list (default) or apply_index=N. Use this AFTER code_diagnostics to auto-fix errors "
        "(e.g. add missing imports, remove unused vars). Use kind='source.organizeImports' for cleanup. "
        "MUCH safer than manual edits — preserves semantics via the language server."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file path."},
            "line": {"type": "integer", "description": "1-based line number."},
            "end_line": {"type": "integer", "description": "1-based end line (defaults to line)."},
            "only_kinds": {
                "type": "array", "items": {"type": "string"},
                "description": "Filter to specific kinds: quickfix, source.organizeImports, source.fixAll, refactor.extract, etc.",
            },
            "apply_index": {"type": "integer", "description": "0-based index of action to apply. Omit to list-only."},
            "language": {"type": "string", "description": "Language override."},
        },
        "required": ["path", "line"],
    },
}


def _handle_code_action(args, **kw):
    return code_action_tool(
        path=args.get("path", ""),
        line=args.get("line", 1),
        end_line=args.get("end_line"),
        only_kinds=args.get("only_kinds"),
        apply_index=args.get("apply_index"),
        language=args.get("language"),
    )


# ---------------------------------------------------------------------------
# New LSP 3.18 Tools (added 2026-06-21)
# ---------------------------------------------------------------------------
