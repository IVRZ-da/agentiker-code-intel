"""Katalogtaugliche Tool-Beschreibungen (t3, 0.6.176).

Hermes' tool_search-Listing zeigt ``- name: <erster Satz, 80 Zeichen>`` und die
BM25-Suche (Snowball **englisch**) indexiert Name + Toolset + volle Description
+ Parameternamen. Darum:

- **Satz 1 <= 80 Zeichen**: Capability + Suchwort (EN), damit die Katalogzeile
  allein verstaendlich ist und nicht mit "..." abgeschnitten wird.
- **Satz 2**: deutsche Stichworte in ASCII-Transliteration (Uebersicht,
  Sicherheitsluecken, Aenderung) — ``_tokenize``/Snowball-EN zerlegt Umlaute in
  unbrauchbare Fragmente. Zusaetzlich EN-Synonyme, die das Gate-Token der Suche
  bedienen (wer ruft, who calls, lint, entire, against ...).
- Edit-Tools nennen ihren Aufrufhinweis (``dry_run=true`` / name_path).

Die Overrides werden bei der Registrierung angewandt (Legacy- und Katalogpfad,
``apply_catalog_text``), damit Schema, Beschreibung und Facade deckungsgleich
bleiben. Messung: ``scripts/tool_catalog_recall.py`` (t1-Eval, Floor in
``tests/test_tool_catalog_recall.py``); Regeln geprueft von
``tests/test_tool_descriptions_catalog.py``.
"""
from __future__ import annotations

from typing import Any

CATALOG_TEXTS = {
    "code_search": 'AST-aware code search: text search, pattern, calls, imports, decorators. Struktur-Suche, Suche im Code, Textsuche, Muster, Bezeichner finden, AST-Suche.',
    "code_symbols": 'Structured index of functions, classes, methods in a source file. List all symbols in a source file, Symbole einer Datei, Aufbau.',
    "code_overview": "Compact overview of symbols in a file or directory tree. Uebersicht, Aufbau einer Datei mit allen Symbolen, Datei-Struktur.",
    "code_capsule": "One-shot symbol capsule: signature, doc, location, top references. Symbol-Kontext, Kurzprofil.",
    "code_find": "Natural-language keyword search over code chunks (FTS5 BM25 + graph). Semantische Suche, Stichwortsuche, Suchindex.",
    "code_query": "Smart query router: describe intent, get the right code tool. Absicht, Frage-Router.",
    "code_explain": 'Structured explanation of a symbol: signature, docstring, complexity, callers. Symbol erklaeren, Beschreibung.',
    "code_search_by_error": 'Find places that handle an error type: raise, throw, catch, except. Fehlerbehandlung, Fehlertyp suchen.',
    "code_todo_finder": "Find TODO, FIXME, HACK, XXX and WORKAROUND comments in the repo. Offene Punkte, Aufgabenliste, Kommentare.",
    "code_definition": "Go to definition of a symbol: where it is declared (LSP). Definition, wo ist, Sprungstelle, Deklaration.",
    "code_references": "Find all references/usages of a symbol across the project (LSP). Referenzen, wer nutzt, Verwendungen, wer ruft diese Funktion auf.",
    "code_callers": 'Find who calls this function: callers, call sites, files and lines. Aufrufer, wer ruft diese Funktion auf, Aufrufer einer Funktion finden.',
    "code_callees": "Find symbols called by a function or method (callees). Aufgerufene Funktionen, was ruft diese Funktion auf.",
    "code_call_hierarchy": "Call hierarchy: incoming and outgoing calls for a symbol (LSP). Aufruf-Hierarchie, Aufrufkette, Aufrufe.",
    "code_hover": "Symbol hover: type signature, parameters and docstring (LSP). Typinfo, Kurzhilfe, Beschreibung.",
    "code_document_symbols": "All symbols of a file via LSP document symbols (nested hierarchy). Symbolbaum, Datei-Struktur, Gliederung.",
    "code_type_definition": "Jump to the type definition (interface, class, alias) of a symbol (LSP). Typdefinition, Typ finden.",
    "code_implementations": "Find implementations of an interface or abstract symbol (LSP). Implementierungen, Umsetzungen.",
    "code_type_hierarchy": "Type hierarchy: supertypes and subtypes of a symbol (LSP). Klassenbaum, Vererbung, Typhinweis.",
    "code_signatures": "Signature help at call site: parameters and types (LSP). Signatur, Funktionsparameter, Aufrufhilfe.",
    "code_highlight": "Highlight occurrences of a symbol inside the current file (LSP). Vorkommen markieren, Treffer in der Datei.",
    "code_semantic_tokens": "Semantic tokens of a document for syntax highlighting (LSP). Tokenklassen, Farben.",
    "code_completion": "Completion suggestions at a cursor position (LSP). Autovervollstaendigung, Vorschlaege, Code-Vervollstaendigung.",
    "code_prepare_rename": "Check whether a symbol is safe to rename and show its range (LSP). Umbenennung pruefen, Umbenennbarkeit.",
    "code_folding_range": "Foldable regions of a file: blocks, imports, comments (LSP). Faltbare Bereiche, Code-Faltung.",
    "code_diagnostics": 'Fetch diagnostics info for a source file: errors, warnings, lint, type errors. Typfehler und Linter-Diagnose fuer eine Datei, Fehler, Warnungen.',
    "code_workspace_symbols": 'Fuzzy search symbols across the entire workspace (LSP). Symbolsuche projektweit, Namenssuche.',
    "code_impact": 'Impact analysis before refactor: affected files, callers, test coverage. Auswirkungen einer Aenderung analysieren, Auswirkung, Abhaengigkeiten.',
    "code_blast_radius": "Blast radius: files and callers affected by changing a symbol. what breaks if I change a symbol, Auswirkung einer Aenderung, Risiko.",
    "code_pr_impact": "Pull request impact: changed functions, blast radius, coverage gaps. PR-Auswirkung, Aenderung pruefen, pull request.",
    "code_diagram_symbol": "Mermaid call graph diagram for a symbol (incoming and outgoing calls). Aufrufdiagramm, Ablaufdiagramm.",
    "code_dependency_graph": "Dependency graph of a project as Mermaid flowchart or ASCII tree. Abhaengigkeitsgraph, Importgraph, Module.",
    "code_graph_query": "Query the cached code knowledge graph: callers, callees, cycles, health. Wissensgraph, Abfrage, Graph.",
    "code_cycle_detector": "Find circular import cycles in a project (Tarjan SCC). Zyklen, Ringschluesse, Importzirkel.",
    "code_hot_paths": "Most-imported files (hot paths) ranked by transitive callers. heisse Pfade, Import-Ranking, meistgenutzt.",
    "code_complexity": "Cyclomatic complexity for a function or hotspots in a project. Komplexitaet, Hotspots, verschachtelte Zweige.",
    "code_index": "Build and persist the code knowledge graph and search index. Index bauen, neu indizieren, Projektindex.",
    "code_repo_map": "Token-budgeted repository map (PageRank over files and symbols). Uebersicht, Projektkarte, Karte, Repo-Uebersicht.",
    "code_workspace_summary": "Compact monorepo summary: apps, packages, markers, entry points. Struktur des Projekts anzeigen, Projekt-Uebersicht, Monorepo.",
    "code_framework": "Detect project frameworks and tooling with confidence scores. Framework-Erkennung, Technik-Stack, Tooling.",
    "code_export": "Export the symbol index as JSON or Markdown documentation. Export, Doku, Symbolverzeichnis.",
    "code_dependency_risk": "Dependency health risk score 0-10: cycles, hot imports, fan-out. Risikoanalyse, Abhaengigkeitsrisiko.",
    "code_docstring_generate": "Generate a docstring template from a function AST signature. Docstring erzeugen, Dokumentation.",
    "code_generate_tests": "Generate unit test scaffolding for a function or class. Tests erzeugen, Test-Geruest, Unit-Tests.",
    "code_tests_for_symbol": "Find tests that cover a symbol with relevance scores. Tests fuer ein Symbol finden, Testabdeckung, Testabdeckung pruefen.",
    "code_ui_gap": "Compare backend modules against frontend usage; list coverage gaps. UI-Luecken, Frontend-Abdeckung, UI-Abdeckung.",
    "code_diff_analysis": 'Diff analysis between two git refs: changed functions, complexity delta. Diff-Analyse, Aenderungen, geaenderte Funktionen.',
    "code_review_assistant": "Automated code review for changes between two git refs. Code-Review, Pruefung, Review-Bericht, Checkliste.",
    "code_security_scan": "Security scan: vulnerabilities in a project directory (regex rules). Sicherheitsluecken im Projekt suchen, Sicherheits-Scan, Schwachstellen, Secrets.",
    "code_unused_finder": "Find unused imports and dead functions (unused code). tote Funktionen und ungenutzter Code, toter Code, Leichen.",
    "code_duplicates": "Find duplicate or similar code blocks (AST comparison). doppelte Codebloecke finden, Duplikate, Klone, Kopien.",
    "code_refactor": 'AST-aware structural search and replace (refactoring, rewrite). Code mit Muster umschreiben Refactoring, Muster ersetzen, Rewrite; dry_run=true (Default) zeigt nur den Diff.',
    "code_batch_refactor": 'Apply an ast-grep pattern rewrite across multiple files. Batch-Refactoring, Massen-Ersetzung, mehrere Dateien; dry_run=true zeigt nur den Diff.',
    "code_rename": 'Rename a symbol across all files using LSP (semantic). Symbol umbenennen, Umbenennung, Rename; dry_run=true zeigt die Vorschau.',
    "code_replace_body": 'Replace a symbol definition body by AST boundaries (name_path). Body ersetzen, Definition ersetzen; name_path=Klasse.methode, dry_run=true zeigt den Diff.',
    "code_insert_before": 'Insert code before a symbol definition (name_path syntax). Code davor einfuegen; name_path=Klasse.methode, dry_run=true zeigt den Diff.',
    "code_insert_after": 'Insert code after a symbol definition (name_path syntax). Code danach einfuegen; name_path=Klasse.methode, dry_run=true zeigt den Diff.',
    "code_move": 'Move a symbol to another file via AST extraction. Verschieben, Symbol verschieben, umziehen; dry_run=true zeigt den Plan.',
    "code_safe_delete": 'Delete a symbol only when it has no external references. Sicher loeschen, pruefen und loeschen; dry_run=true zeigt die Referenzpruefung.',
    "code_format": 'Format a file with the LSP server textDocument/formatting. Formatieren, Einrueckung, Stil, Format; dry_run=true zeigt nur den Diff.',
    "code_migration": 'Apply YAML-based bulk pattern migrations across a codebase. Migrationen, Codemod, Umstellung; dry_run=true zeigt die Aenderungen.',
    "code_git_blame": "Per-line git blame for a file (whole file when line=0). Git-Historie, Urheber, Autor, blame line author whole file.",
    "code_git_diff_file": "Uncommitted git diff for a file or the whole project. Aenderungen, Diff, Arbeitsbaum.",
    "code_git_log_symbol": "Git history of a symbol: commits, signature changes, blame. Git-Historie eines Symbols, Verlauf, Historie.",
    "code_timeline": "Evolution of a symbol across git history: commits, complexity trend. Historie eines Symbols, Entwicklung, Zeitverlauf.",
    "bug_hunt_scan": 'Run automated pattern scan against a project, create findings from matches. Automatische Muster-Suche, Pruefung des Projekts, Findings erzeugen, Scan.',
    "bug_hunt_start": "Open a bug-hunt session for a project before recording findings. Bug-Hunt starten, Session anlegen, Befund-Erfassung.",
    "bug_hunt_finding": "Record one bug finding inside an existing bug-hunt session. Finding erfassen, Befund aufnehmen, Fehlermeldung.",
    "bug_hunt_list": "List findings of a session filtered by severity, status, category, file. Findings auflisten, offenen Befunde.",
    "bug_hunt_triage": 'Triage findings: set workflow status, severity, category, notes. einsortieren, bewerten.',
    "bug_hunt_verify": "Mark findings as verified after reproducing or confirming them. Verifizieren, bestaetigen, reproduziert.",
    "bug_hunt_fix": "Build a fix prompt for one finding (suggested fix instruction). Fix-Vorschlag, Reparatur planen.",
    "bug_hunt_report": "Render the session report as Markdown or JSON, grouped as needed. Bericht, Report, Zusammenfassung.",
    "bug_hunt_export": "Export a session report to a file on disk (path, size, format). Bericht exportieren, Datei schreiben.",
    "bug_hunt_stats": "Summarise a session: findings by severity, status, category, top files. Statistik, Zusammenfassung, Zaehlung, summarise findings statistics severity.",
    "bug_hunt_history": "List past bug-hunt sessions with project, date, status, counts. Verlauf, Session-Liste, fruehere Sitzungen.",
    "bug_hunt_close": "Close a bug-hunt session with a summary and persist final state. Session schliessen, abschliessen.",
    "bug_hunt_delete": "Delete a bug-hunt session file, including damaged ones. Session loeschen, entfernen.",
    "bug_hunt_pattern": "Manage the bug pattern catalogue: list, show, categories, save custom. Musterkatalog, Patterns, Regeln.",
}


def catalog_text(name: str) -> str | None:
    """Override-Text fuer ein Tool (None = Original-Description bleibt)."""
    return CATALOG_TEXTS.get(name)


def apply_catalog_text(schema: dict[str, Any]) -> dict[str, Any]:
    """Gibt eine Kopie des Schemas mit Katalog-Description zurueck (fallback: Original)."""
    if not isinstance(schema, dict):
        return schema
    text = CATALOG_TEXTS.get(schema.get("name", ""))
    if text is None:
        return schema
    out = dict(schema)
    out["description"] = text
    return out
