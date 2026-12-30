"""
AST-basierter Import-Graph für Python/TypeScript/Go/Rust.

Wiederverwendet von code_cycle_detector, code_dependency_graph,
code_unused_finder, code_hot_paths, code_blast_radius und code_pr_impact.

Nutzt die existierenden tree-sitter Parser aus code_intel:
  - detect_language() — extension → lang_key
  - _get_parser() / _get_language() — tree-sitter Setup
  - _SYMBOL_QUERIES (teilweise) — AST-Patterns
"""

import json
import os
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from ._logging import setup_logger as _setup_logger

logger = _setup_logger(__name__)

# ---------------------------------------------------------------------------
# Language → Import-Query-Map
# Jede Query matcht Import-Statements und extrahiert das Ziel-Modul.
# ---------------------------------------------------------------------------

_IMPORT_QUERIES: Dict[str, str] = {
    "python": """
        ; import x
        (import_statement
            name: (dotted_name) @import_name
        )

        ; from x import y — capture module_name (e.g. "os" in "from os import path")
        (import_from_statement
            module_name: [(dotted_name) (relative_import)] @from_module
        )

        ; R40-C01: importierte NAMEN sind Attribute, keine Module. Nur bei
        ; "from . import x" ist x ein Untermodul (Kante), bei "from .mod import x"
        ; ist x ein Attribut von mod. Name und Modul werden deshalb zusammen
        ; erfasst statt global gesammelt — sonst wurde aus
        ; "from .helpers import thing" eine Phantom-Kante auf thing.py.
        (import_from_statement
            module_name: [(dotted_name) (relative_import)] @from_module_name
            name: (dotted_name) @from_name
        )
        (import_from_statement
            module_name: [(dotted_name) (relative_import)] @from_module_name
            name: (aliased_import name: (dotted_name) @from_name)
        )
    """,
    "typescript": """
        ; import ... from 'x'
        (import_statement
            source: (string) @import_name
        )

        ; import 'x' (side-effect import)
        (import_statement
            source: (string) @import_name
        )

        ; require('x')
        (call_expression
            function: (identifier) @require_func
            (#eq? @require_func "require")
            arguments: (arguments
                (string) @import_name
            )
        )
    """,
    "tsx": """
        (import_statement
            source: (string) @import_name
        )
        (call_expression
            function: (identifier) @require_func
            (#eq? @require_func "require")
            arguments: (arguments
                (string) @import_name
            )
        )
    """,
    "go": """
        ; import "x" (single and multi-line)
        (import_spec
            path: (interpreted_string_literal) @import_name
        )
    """,
    "rust": """
        ; R39-P2-09: `use_path` existiert in tree-sitter-rust nicht — jede
        ; Rust-Datei lieferte [] (QueryError wurde geschluckt).
        ; use x::y;
        (use_declaration
            argument: (_) @import_name
        )

        ; extern crate x;
        (extern_crate_declaration
            (identifier) @import_name
        )
    """,
    "rattle": """
        ; Rattle-Grammatik ist ein Fork von tree-sitter-rust.
        (use_declaration
            argument: (_) @import_name
        )
        (extern_crate_declaration
            (identifier) @import_name
        )
    """,
    "java": """
        ; R39-P2-10: `import_declaration` hat kein Feld `name`; das Muster war
        ; unmoeglich. Das scoped_identifier ist ein direktes Kind.
        ; import x.y.Z;
        (import_declaration
            (scoped_identifier) @import_name
        )
    """,
    "javascript": """
        (import_statement
            source: (string) @import_name
        )
        (call_expression
            function: (identifier) @require_func
            (#eq? @require_func "require")
            arguments: (arguments
                (string) @import_name
            )
        )
    """,
}

_SUPPORTED_LANGUAGES = set(_IMPORT_QUERIES.keys())
#: Cache-Schema-Marker in graph_meta. Erhoehen, wenn die Kanten-Extraktion
#: sich aendert; DBs mit anderem/fehlendem Marker werden in for_project neu
#: geparst (heilt z. B. Alt-Caches mit 0 Kanten).
_GRAPH_PARSER_VERSION = "2"


class ImportParseUnavailable(RuntimeError):
    """Parser-Stack (tree-sitter/Grammatik) fehlt in dieser Laufzeit.

    Darf nie als ``[]`` (keine Imports) durchgehen: ein leeres Ergebnis mit
    gueltigen mtimes wurde sonst dauerhaft als ``0 Kanten`` gecacht
    (0.6.162: Cron-Index ohne Deps -> 0 Kanten in allen realen Projekt-DBs).
    """

# Eine Quelle für Index UND Tools: die Liste lag früher hier, während search und
# symbols ihre Dateien mit blankem rglob sammelten (R23-01). Re-Export, damit
# bestehende Importe von ``code_intel._import_graph._DEFAULT_EXCLUDE`` halten.
from ._paths import (  # noqa: E402 — bewusst nach den Query-Tabellen
    BUNDLE_FILE_RE as _BUNDLE_FILE_RE,
    DEFAULT_EXCLUDE_DIRS as _DEFAULT_EXCLUDE,
    is_generated_file,  # noqa: F401 — re-export für ImportGraph-Nutzer
)


# ── Parser (extrahiert aus ImportGraph-Klasse) ──────────────────────────

def _counts_as_runtime_import(node: Any, source_bytes: bytes) -> bool:
    """True, wenn der Import beim Modul-Import ausgefuehrt wird.

    Docstring von parse_imports_in_file versprach „module-level", der Query-Cursor
    matchte aber Importe in Funktionskoerpern (deferred/lazy) und in
    ``if TYPE_CHECKING:``-Bloecken. Beide sind KEINE Laufzeitkanten: deferred
    Importe sind das uebliche Mittel, Zyklen aufzuloesen; TYPE_CHECKING laeuft
    nie. In code_intel erzeugte das einen 70-Datei-SCC (2026-12-30).
    """
    parent = node.parent
    while parent is not None:
        ptype = getattr(parent, "type", "")
        if ptype in {
            "function_definition", "function_declaration", "method_definition",
            "arrow_function", "generator_function_declaration", "lambda",
        }:
            return False
        if ptype == "if_statement":
            cond = parent.child_by_field_name("condition")
            if cond is not None:
                text = _extract_node_text(source_bytes, cond) or ""
                if "TYPE_CHECKING" in text:
                    return False
        parent = parent.parent
    return True


def parse_imports_in_file(file_path: str) -> list[str]:
    """Parse Imports aus einer Datei via tree-sitter AST (module-level).

    Kann unabhaengig von ImportGraph-Instanz getestet werden.
    Returns: Liste der importierten Modul-Pfade (originals, unveraendert).
    """
    from .code_tools import _get_language, _get_parser, detect_language

    lang_key = detect_language(file_path)
    if not lang_key or lang_key not in _SUPPORTED_LANGUAGES:
        return []

    try:
        parser = _get_parser(lang_key)
    except Exception as exc:  # noqa: BLE001 — fehlende Deps sind kein „keine Imports"
        raise ImportParseUnavailable(
            f"tree-sitter parser unavailable for language '{lang_key}': {exc}"
        ) from exc
    if parser is None:
        raise ImportParseUnavailable(
            f"tree-sitter parser unavailable for language '{lang_key}' — "
            f"code-intel dependencies missing in this Python runtime"
        )

    try:
        lang_obj = _get_language(lang_key)
    except Exception as exc:  # noqa: BLE001
        raise ImportParseUnavailable(
            f"tree-sitter language unavailable for '{lang_key}': {exc}"
        ) from exc
    if lang_obj is None:
        raise ImportParseUnavailable(
            f"tree-sitter language unavailable for '{lang_key}'"
        )

    # Query kompilieren
    query_source = _IMPORT_QUERIES.get(lang_key)
    if not query_source:
        return []

    try:
        from tree_sitter import Query, QueryCursor

        query = Query(lang_obj, query_source)
    except Exception as exc:
        logger.debug("ImportGraph: Query compile error for %s: %s", lang_key, exc)
        raise ImportParseUnavailable(
            f"tree-sitter query compile failed for '{lang_key}': {exc}"
        ) from exc

    # Datei parsen
    # R44-03: eine FIFO/Device blockiert ``open``/``read`` bis zum Schreiber —
    # ohne Timeout haengt der ganze Turn. ``file_problem`` erkennt den Fall
    # (``not_regular``), bevor gelesen wird.
    from ._limits import file_problem

    _fp_problem = file_problem(str(file_path))
    if _fp_problem is not None:
        logger.debug("ImportGraph: %s: %s", _fp_problem, file_path)
        if _fp_problem == "unreadable" and os.path.exists(str(file_path)):
            # R54-08: Lesbarkeitsfehler (chmod, Rechte) ist umgebungsabhaengig
            # und aendert die mtime nicht — nicht als 0 Kanten persistieren.
            # Eine fehlende Datei bleibt wie bisher "keine Imports" ([]).
            raise ImportParseUnavailable(
                f"cannot read {file_path} ({_fp_problem})"
            )
        return []
    try:
        with open(file_path, "rb") as f:
            source_bytes = f.read()
    except (OSError, IOError) as exc:
        # R54-08: ein Lesefehler ist kein „keine Imports". Vorher wurde die
        # Datei dauerhaft mit 0 Kanten gecacht (mtime unveraendert -> stale-
        # Check heilt nie). Wie ein Parser-Ausfall behandeln: nicht persistieren.
        raise ImportParseUnavailable(
            f"cannot read {file_path}: {exc}"
        ) from exc

    tree = parser.parse(source_bytes)
    if tree is None:
        raise ImportParseUnavailable(
            f"tree-sitter parse returned no tree for {file_path}"
        )

    # Captures durchgehen — nutzt QueryCursor (tree-sitter API v0.23+)
    imports = []
    from_modules = []  # @from_module captures
    rel_symbols = []  # (Modul, importierter Name) aus EINEM Match
    seen = set()
    qc = QueryCursor(query)
    for _pattern_idx, captures_dict in qc.matches(tree.root_node):
        # 1. Standard-Import: import x, import x.y
        for node in captures_dict.get("import_name", []):
            if not _counts_as_runtime_import(node, source_bytes):
                continue
            raw = _extract_node_text(source_bytes, node)
            if raw and raw not in seen:
                seen.add(raw)
                imports.append(raw)

        # 2. from-Import: from x import y → module_name (x)
        for node in captures_dict.get("from_module", []):
            if not _counts_as_runtime_import(node, source_bytes):
                continue
            raw = _extract_node_text(source_bytes, node)
            if raw and raw not in seen:
                seen.add(raw)
                from_modules.append(raw)

        # 3. R40-C01: Name und Modul gehoeren zusammen — ein Match ohne Modul
        # darf keinen Namen als Kante erzeugen.
        rel_mods = [
            raw
            for node in captures_dict.get("from_module_name", [])
            if _counts_as_runtime_import(node, source_bytes)
            for raw in [_extract_node_text(source_bytes, node)]
            if raw
        ]
        rel_names = [
            raw
            for node in captures_dict.get("from_name", [])
            if _counts_as_runtime_import(node, source_bytes)
            for raw in [_extract_node_text(source_bytes, node)]
            if raw
        ]
        for rel in rel_mods:
            for sym in rel_names:
                rel_symbols.append((rel, sym))

    # From-Import Verarbeitung:
    for mod in from_modules:
        if mod.startswith("."):
            # Punkt-Praefix EXAKT erhalten: "._fmt" bleibt "._fmt".
            # Frueher wurde das Praefix verdoppelt (".._fmt") — dadurch ging
            # jede relative Aufloesung eine Ebene zu hoch (Kanten-Bug 2026-11-30).
            level = len(mod) - len(mod.lstrip("."))
            rest = mod[level:]
            imports.append("." * level + rest)
        else:
            imports.append(mod)

    # R40-C01: Ein from-Import liefert als Kante nur das MODUL — der Name ist
    # ein Attribut. Frueher wurde "from .helpers import thing" zu "./thing"
    # und damit zu einer Phantom-Kante auf ein gleichnamiges thing.py.
    # Der zusammengesetzte Modulpfad (".helpers.thing", "pkg.name") wird nur
    # aufgeloest, wenn es den Untermodul wirklich gibt; "from . import c"
    # (Modul ohne Rest) ist dagegen selbst ein Untermodul → "./c".
    for rel, sym in rel_symbols:
        if not rel.startswith("."):
            # Absolut: "from pkg import name" → "pkg.name" (Punktnotation).
            cand = f"{rel}.{sym}"
        else:
            level = len(rel) - len(rel.lstrip("."))
            rest = rel[level:]
            if rest:
                cand = f"{rel}.{sym}"
            else:
                cand = f"./{sym}" if level == 1 else "." * level + sym
        if cand not in seen:
            seen.add(cand)
            imports.append(cand)

    return imports


class ImportGraph:
    """AST-basierter Import-Graph für mehrsprachige Projekte.

    Baut einen gerichteten Graphen aus Datei-Import-Beziehungen.
    Alle Pfade sind absolut (str), nicht Path — für einfache Serialisierung.
    """

    def __init__(self, project_root: str):
        self.project_root = Path(project_root).resolve()
        self._files: List[Path] = []
        self._graph: Dict[str, Set[str]] = {}
        self._reverse_graph: Dict[str, Set[str]] = defaultdict(set)
        self._exclude_dirs = _DEFAULT_EXCLUDE.copy()
        self._go_module: Optional[str] = None  # lazy aus go.mod
        self._ts_base_cache: Optional[List[Path]] = None  # lazy aus tsconfig
        self._parser_version: Optional[str] = None  # Marker aus graph_meta (load)

    # ------------------------------------------------------------------
    # Scanning
    # ------------------------------------------------------------------

    def scan(self, depth: int = 5, exclude: Optional[List[str]] = None) -> None:
        """Scanne das Projekt nach Quelldateien (rekursiv bis depth).

        depth = 0: nur root-Verzeichnis (keine Subdirs)
        depth >= 1: Subdirs bis zur angegebenen Tiefe (default 5)
        """
        exclude_set = set(exclude or [])
        root = self.project_root

        for ext, lang_key in _EXT_TO_LANG.items():
            if lang_key not in _SUPPORTED_LANGUAGES:
                continue
            pattern = f"**/*{ext}"
            # depth=0: nur root/**/*.ext (Subdirs eingeschlossen)
            # Wir nutzen Path.rglob() mit manuellem Tiefen-Filter
            for f in sorted(root.glob(pattern)):
                try:
                    rel = f.relative_to(root)
                except ValueError:
                    continue
                parts = rel.parts
                # Exclude-Prüfung
                if any(p in self._exclude_dirs or p in exclude_set for p in parts):
                    continue
                # Gebaute Dateien in Quellordnern (Vite/Webpack) sind kein Code.
                if _BUNDLE_FILE_RE.search(f.name):
                    continue
                # Gebautes Frontend liegt in public/*/assets (Vite, Rails, Hugo):
                # sprechende Namen mit Hash-Suffix (product-create-RAFFRA25-…),
                # die keine Regex sicher von Quellcode trennt.
                if "public" in parts and "assets" in parts:
                    continue
                # Tiefen-Filter: depth=0 erlaubt nur root-level
                # depth=N erlaubt bis N Ebenen
                if depth >= 0 and len(parts) > depth + 1:
                    continue
                self._files.append(f)

        logger.debug(
            "ImportGraph.scan: %d files in %s (depth=%d, exclude=%d dirs)",
            len(self._files), root, depth, len(exclude_set) + len(self._exclude_dirs),
        )

    def add_exclude_dir(self, *dirs: str) -> None:
        """Zusätzliche Exclude-Verzeichnisse hinzufügen."""
        for d in dirs:
            self._exclude_dirs.add(d)

    @property
    def files(self) -> List[Path]:
        return list(self._files)

    @property
    def graph(self) -> Dict[str, Set[str]]:
        return dict(self._graph)

    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------

    def parse_imports(self, file_path: str) -> List[str]:
        """Parse Imports aus einer Datei via tree-sitter AST (delegiert an module-level Funktion)."""
        return parse_imports_in_file(file_path)


    def parse_all(self) -> None:
        """Parse ALLE gescannten Dateien → baue den gerichteten Graphen."""
        if not self._files:
            logger.warning("ImportGraph.parse_all: No files scanned. Call scan() first.")
            return

        self._graph = {}
        self._reverse_graph = defaultdict(set)

        for f in self._files:
            abs_path = str(f.resolve())
            imports = self.parse_imports(abs_path)
            # Nur Projekt-interne Imports behalten (relative Pfade)
            project_imports = set()
            for imp in imports:
                resolved = self._resolve_import(abs_path, imp)
                if resolved:
                    project_imports.add(resolved)
            self._graph[abs_path] = project_imports
            for target in project_imports:
                self._reverse_graph[target].add(abs_path)

        logger.debug(
            "ImportGraph.parse_all: %d nodes, %d edges",
            len(self._graph),
            sum(len(v) for v in self._graph.values()),
        )

    # ------------------------------------------------------------------
    # SQLite Persistence
    # ------------------------------------------------------------------

    def persist(self, db_path: str) -> int:
        """Persist the import graph to a SQLite database.

        Args:
            db_path: Path to SQLite database file.

        Returns:
            Number of persisted nodes.
        """
        import sqlite3
        import time

        db = Path(db_path).expanduser().resolve()
        db.parent.mkdir(parents=True, exist_ok=True)

        conn = sqlite3.connect(str(db))
        try:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS code_graph (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    project     TEXT NOT NULL,
                    node        TEXT NOT NULL UNIQUE,
                    mtime       REAL NOT NULL DEFAULT 0,
                    kind        TEXT NOT NULL DEFAULT 'file',
                    imports     TEXT NOT NULL DEFAULT '[]',
                    imported_by TEXT NOT NULL DEFAULT '[]',
                    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_code_graph_project ON code_graph(project);
                CREATE INDEX IF NOT EXISTS idx_code_graph_node ON code_graph(node);
                CREATE TABLE IF NOT EXISTS graph_meta (
                    key   TEXT PRIMARY KEY,
                    value TEXT
                );
            """)

            project_key = str(self.project_root)
            now = time.time()
            count = 0

            # Zeilen des Projekts zuerst entfernen: sonst bleiben Dateien, die
            # inzwischen geloescht wurden, als Phantom im Graphen und
            # _check_stale meldet bei jedem Aufruf erneut 'stale' (R7-09).
            conn.execute("DELETE FROM code_graph WHERE project = ?", (project_key,))

            for node, import_set in self._graph.items():
                imports_json = list(import_set)
                # Compute imported_by from reverse graph
                importers = list(self._reverse_graph.get(node, set()))
                # Get file mtime
                fpath = Path(node)
                mtime = fpath.stat().st_mtime if fpath.exists() else now

                conn.execute(
                    """INSERT OR REPLACE INTO code_graph
                       (project, node, mtime, kind, imports, imported_by, updated_at)
                       VALUES (?, ?, ?, 'file', ?, ?, ?)""",
                    (project_key, node, mtime,
                     json.dumps(imports_json),
                     json.dumps(importers),
                     now),
                )
                count += 1

            # Parser-Marker: DBs ohne diesen Marker (Alt-Caches aus Laeufen ohne
            # tree-sitter-Deps) gelten in for_project als stale und werden neu
            # geparst, statt 0 Kanten dauerhaft auszuliefern.
            conn.execute(
                "INSERT OR REPLACE INTO graph_meta(key, value) VALUES ('parser_version', ?)",
                (_GRAPH_PARSER_VERSION,),
            )
            conn.commit()
            logger.debug("ImportGraph.persist: %d nodes → %s", count, db)
        finally:
            conn.close()

        return count

    @classmethod
    def load(cls, db_path: str, project_root: str) -> Optional["ImportGraph"]:
        """Load an ImportGraph from a SQLite database.

        Args:
            db_path: Path to SQLite database file.
            project_root: Project root path (must match persisted project).

        Returns:
            ImportGraph instance with loaded data, or None if no data.
        """
        import json
        import sqlite3

        db = Path(db_path).expanduser().resolve()
        if not db.exists():
            return None

        conn = sqlite3.connect(str(db))
        try:
            project_key = str(Path(project_root).resolve())
            rows = conn.execute(
                "SELECT node, imports, imported_by FROM code_graph WHERE project = ?",
                (project_key,),
            ).fetchall()

            if not rows:
                return None

            graph = cls(project_root)
            parser_version = None
            try:
                row = conn.execute(
                    "SELECT value FROM graph_meta WHERE key = 'parser_version'"
                ).fetchone()
                if row:
                    parser_version = str(row[0])
            except sqlite3.Error:
                # Alt-DB ohne graph_meta: Marker fehlt -> for_project rescannt.
                parser_version = None
            graph._parser_version = parser_version
            for node, imports_json, importers_json in rows:
                imports = set(json.loads(imports_json))
                graph._graph[node] = imports
                for imp in imports:
                    graph._reverse_graph[imp].add(node)
                graph._files.append(Path(node))

            logger.debug("ImportGraph.load: %d nodes from %s", len(graph._graph), db)
            return graph
        finally:
            conn.close()

    @classmethod
    def for_project(cls, project_root: str, db_path: str = "",
                    depth: int = 5, force_rescan: bool = False) -> "ImportGraph":
        """Get or create an ImportGraph for a project, using SQLite cache.

        Args:
            project_root: Project root path.
            db_path: Path to SQLite cache (default: project_root/.code_intel/graph.db).
            depth: Scan depth.
            force_rescan: If True, always rescan.

        Returns:
            ImportGraph instance with loaded/scanned data.
        """
        if not db_path:
            db_path = str(Path(project_root) / ".code_intel" / "graph.db")

        if not force_rescan:
            graph = cls.load(db_path, project_root)
            if graph is not None:
                # Alt-Cache ohne aktuellen Parser-Marker (z. B. mit fehlenden
                # tree-sitter-Deps als 0 Kanten geparst) einmal neu parsen;
                # sonst wuerde die mtime-Pruefung den vergifteten Stand halten.
                if getattr(graph, "_parser_version", None) == _GRAPH_PARSER_VERSION:
                    # Check if any files changed (simple mtime check)
                    stale = graph._check_stale(db_path, depth=depth)
                    if not stale:
                        return graph
                else:
                    logger.info(
                        "ImportGraph.for_project: Cache %s ohne Parser-Marker %s — Rescan",
                        db_path, _GRAPH_PARSER_VERSION,
                    )

        # Scan and persist
        graph = cls(project_root)
        graph.scan(depth=depth)
        graph.parse_all()
        graph.persist(db_path)
        return graph

    def _check_stale(self, db_path: str, depth: int = 5) -> bool:
        """Check if any indexed files have changed since last persist."""
        import sqlite3

        db = Path(db_path)
        if not db.exists():
            return True

        conn = sqlite3.connect(str(db))
        try:
            rows = conn.execute(
                "SELECT node, mtime FROM code_graph WHERE project = ?",
                (str(self.project_root),),
            ).fetchall()
        finally:
            conn.close()

        indexed = {node: mtime for node, mtime in rows}

        for node, cached_mtime in rows:
            fpath = Path(node)
            if not fpath.exists():
                return True  # File was deleted
            try:
                # Ungleich statt ">": eine zurueckgesetzte mtime (tar -x,
                # rsync -a, cp -a) galt sonst nie als Aenderung (R7-09).
                if fpath.stat().st_mtime != cached_mtime:
                    return True
            except OSError:
                return True

        # Neue Dateien kann die DB allein nicht kennen — die Zeilenliste war die
        # einzige Quelle, dadurch blieben neue Dateien unsichtbar (R7-09).
        probe = ImportGraph(str(self.project_root))
        probe.scan(depth=depth)
        for fpath in probe.files:
            if str(fpath) not in indexed:
                return True

        return False

    def _ts_bases(self) -> List[Path]:
        """Basen fuer TS/JS-Aliase (``@/x``): Root, src/app und jedes
        Verzeichnis mit eigener ``tsconfig.json``/``jsconfig.json``.

        Monorepos legen den Alias pro App aus (z. B. ``apps/storefront``),
        deshalb reicht ``root`` allein nicht.
        """
        if self._ts_base_cache is not None:
            return self._ts_base_cache
        root = self.project_root
        bases: List[Path] = [root, root / "src", root / "app"]
        try:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in _DEFAULT_EXCLUDE]
                depth = len(Path(dirpath).relative_to(root).parts)
                if depth > 3:
                    dirnames[:] = []
                    continue
                if "tsconfig.json" in filenames or "jsconfig.json" in filenames:
                    candidate = Path(dirpath)
                    if candidate not in bases:
                        bases.append(candidate)
                    src_dir = candidate / "src"
                    if src_dir.is_dir() and src_dir not in bases:
                        bases.append(src_dir)
        except OSError:
            pass
        self._ts_base_cache = bases
        return bases

    def _python_candidates(self, source_dir: Path, import_path: str) -> List[Path]:
        """Kandidaten fuer Python-Imports — Punkt-Notation wird zu Pfaden.

        ``from ._fmt import x``      -> ``<src>/_fmt.py``
        ``from ..pkg.mod import y``  -> ``<src>/../pkg/mod.py``
        ``from code_intel.tools import z`` -> ``<root>/code_intel/tools/__init__.py``
        """
        root = self.project_root
        out: List[Path] = []

        if import_path.startswith("."):
            level = len(import_path) - len(import_path.lstrip("."))
            rest = import_path[level:]
            base = source_dir
            for _ in range(max(0, level - 1)):
                base = base.parent
            if rest:
                out.extend(_try_resolve_import(base, rest.replace(".", "/"), root))
            else:
                out.append(base / "__init__.py")
            return out

        tail = import_path.replace(".", "/")
        for base in (root, source_dir):
            out.extend(_try_resolve_import(base, tail, root))
        return out

    def _go_module_target(self, import_path: str) -> Optional[str]:
        """Go-Modulpfad (``github.com/org/repo/internal/x``) auf eine Datei abbilden."""
        if self._go_module is None:
            self._go_module = ""
            gomod = self.project_root / "go.mod"
            try:
                for line in gomod.read_text(encoding="utf-8", errors="replace").splitlines():
                    line = line.strip()
                    if line.startswith("module "):
                        self._go_module = line.split(None, 1)[1].strip().strip('"')
                        break
            except OSError:
                self._go_module = ""
        mod = self._go_module
        if not mod or not import_path.startswith(mod):
            return None
        tail = import_path[len(mod):].lstrip("/")
        if not tail:
            return None
        # Go importiert PAKETE (Verzeichnisse), nicht Dateien: erste
        # Nicht-Test-.go-Datei ist der repraesentative Knoten.
        target_dir = self.project_root / tail
        if target_dir.is_dir():
            go_files = sorted(target_dir.glob("*.go"))
            for cand in go_files:
                if not cand.name.endswith("_test.go"):
                    return str(cand)
            if go_files:
                return str(go_files[0])
        for resolved in _try_resolve_import(self.project_root, tail, self.project_root):
            if resolved.exists() and resolved.is_file():
                return str(resolved)
        return None

    def _resolve_import(self, source_file: str, import_path: str) -> Optional[str]:
        """Löse einen Import-Pfad zu einer existierenden Datei auf.

        Reihenfolge:
        0. TS/JS-Alias (``@/…``, ``~/…``)
        1. Relative Imports (./, ../)
        2. Python-Punktnotation (``.pkg``, ``a.b.c``)
        3. Python-Kurzname (``utils``)
        4. Go-Modulpfad aus go.mod
        5. Alles andere → extern (None)
        """
        root = self.project_root
        source_dir = Path(source_file).resolve().parent
        raw = str(import_path or "").strip().strip("'\"")
        if not raw:
            return None

        # 0. TS/JS-Aliase
        if raw.startswith(("@/", "~/")):
            tail = raw[2:]
            for base in self._ts_bases():
                for resolved in _try_resolve_import(base, tail, root):
                    if resolved.exists() and resolved.is_file():
                        return str(resolved)
            return None

        # 1. Relative Imports (./, ../)
        if raw.startswith(("./", "../")):
            for resolved in _try_resolve_import(source_dir, raw, root):
                if resolved.exists() and resolved.is_file():
                    return str(resolved)
            # TypeScript-ESM: "../src/x.js" meint die Quelle "../src/x.ts"
            # (NodeNext-Konvention; unitos-planer nutzt sie durchgehend).
            for js_ext, ts_ext in ((".js", ".ts"), (".jsx", ".tsx"),
                                   (".mjs", ".mts"), (".cjs", ".cts")):
                if raw.endswith(js_ext):
                    alt = raw[: -len(js_ext)] + ts_ext
                    for resolved in _try_resolve_import(source_dir, alt, root):
                        if resolved.exists() and resolved.is_file():
                            return str(resolved)
            return None

        # 2. Python-Punktnotation
        if raw.startswith(".") or ("." in raw and "/" not in raw):
            for resolved in self._python_candidates(source_dir, raw):
                if resolved.exists() and resolved.is_file():
                    return str(resolved)
            if raw.startswith("."):
                return None

        # 3. Python: Kurznamen ohne Punkte
        if "." not in raw and raw.isidentifier():
            for resolved in _try_resolve_import(source_dir, f"./{raw}", root):
                if resolved.exists() and resolved.is_file():
                    return str(resolved)

        # 4. Go: Modulpfad
        go_hit = self._go_module_target(raw)
        if go_hit:
            return go_hit

        # 5. Extern (PyPI, npm, stdlib) — nicht auflösbar
        return None

    # ------------------------------------------------------------------
    # Analyse: Zyklen
    # ------------------------------------------------------------------

    def find_cycles(self) -> List[List[str]]:
        """Tarjan SCC Algorithmus → finde Zyklen > 1 (starke Zyklen).

        Returns: Liste von Zyklen, jeder Cycle ist [file1, file2, ...]
        """
        if not self._graph:
            return []

        index = 0
        stack: List[str] = []
        indices: Dict[str, int] = {}
        lowlinks: Dict[str, int] = {}
        on_stack: Set[str] = set()
        cycles: List[List[str]] = []

        def strongconnect(node: str) -> None:
            nonlocal index
            indices[node] = index
            lowlinks[node] = index
            index += 1
            stack.append(node)
            on_stack.add(node)

            for neighbor in self._graph.get(node, set()):
                if neighbor not in indices:
                    strongconnect(neighbor)
                    lowlinks[node] = min(lowlinks[node], lowlinks[neighbor])
                elif neighbor in on_stack:
                    lowlinks[node] = min(lowlinks[node], indices[neighbor])

            if lowlinks[node] == indices[node]:
                scc: List[str] = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    scc.append(w)
                    if w == node:
                        break
                if len(scc) > 1:
                    cycles.append(scc)

        for node in list(self._graph.keys()):
            if node not in indices:
                strongconnect(node)

        return cycles

    # ------------------------------------------------------------------
    # Analyse: Hot Paths
    # ------------------------------------------------------------------

    def find_hot_paths(self, top_n: int = 10) -> List[Dict]:
        """Ranke Dateien nach Anzahl transitiver Caller (Importeure).

        Returns: [{"file": "...", "caller_count": N, "callers": [...]}, ...]
        """
        if not self._reverse_graph:
            self.parse_all()

        scores = []
        for symbol in self._reverse_graph:
            visited: Set[str] = set()
            queue: deque = deque([symbol])
            while queue:
                node = queue.popleft()
                if node in visited:
                    continue
                visited.add(node)
                for caller in self._reverse_graph.get(node, set()):
                    if caller not in visited:
                        queue.append(caller)

            caller_count = len(visited) - 1  # subtract self
            scores.append({
                "file": symbol,
                "caller_count": caller_count,
                "callers": list(visited - {symbol}),
            })

        scores.sort(key=lambda x: x["caller_count"], reverse=True)
        return scores[:top_n or None]

    # ------------------------------------------------------------------
    # Analyse: Blast Radius
    # ------------------------------------------------------------------

    def analyze_blast_radius(
        self, file_path: str, depth: int = 3
    ) -> Dict:
        """Finde transitive Importeure (Caller) einer Datei.

        Args:
            file_path: Absolute Pfad zur Datei
            depth: Maximale Tiefe (default 3)

        Returns:
            {"levels": {1: [...], 2: [...], ...},
             "total": N,
             "max_depth_reached": True/False}
        """
        if not self._reverse_graph:
            self.parse_all()

        abs_path = str(Path(file_path).resolve())
        if abs_path not in self._reverse_graph:
            return {"levels": {}, "total": 0, "max_depth_reached": False}

        levels: Dict[int, List[str]] = {}
        visited: Set[str] = {abs_path}
        current: Set[str] = set(self._reverse_graph.get(abs_path, set())) - visited
        total = 0

        for d in range(1, depth + 1):
            if not current:
                break
            levels[d] = sorted(current)
            total += len(current)
            visited.update(current)

            # Nächste Ebene: Caller der aktuellen Caller
            next_level: Set[str] = set()
            for c in current:
                callers = self._reverse_graph.get(c, set())
                next_level.update(callers - visited)
            current = next_level

        return {
            "levels": levels,
            "total": total,
            "max_depth_reached": bool(current),
        }

    # ------------------------------------------------------------------
    # Visualisierung
    # ------------------------------------------------------------------

    def to_mermaid(self, direction: str = "LR", module_level: bool = False) -> str:
        """Generiere Mermaid-Code-Block."""
        if not self._graph:
            return f"graph {direction}\n    %% No imports found\n"

        lines = [f"graph {direction}"]
        edges = set()

        for caller, callees in self._graph.items():
            caller_label = _short_label(caller, module_level)
            for callee in callees:
                if callee not in self._graph:
                    continue  # nur interne Nodes
                callee_label = _short_label(callee, module_level)
                edge = (caller_label, callee_label)
                if edge not in edges:
                    edges.add(edge)
                    lines.append(f"    {caller_label} --> {callee_label}")

        return "\n".join(lines)

    def to_tree(self, root: Optional[str] = None) -> str:
        """Generiere Text-Tree der Import-Struktur.

        Args:
            root: Start-Datei (absoluter Pfad). None = alle Dateien.
        """
        if not self._graph:
            return "(empty)"

        if root:
            root_abs = str(Path(root).resolve())
            if root_abs not in self._graph:
                return f"(not found: {root})"
            return _build_tree(root_abs, self._graph, visited=set(), prefix="")

        # Alle Roots (Dateien ohne Importeure) zeigen
        all_files = set(self._graph.keys())
        imported: Set[str] = set()
        for callees in self._graph.values():
            imported.update(callees)
        roots = sorted(all_files - imported)

        if not roots:
            # Zyklisch — irgendeinen nehmen
            roots = [sorted(all_files)[0]]

        parts = []
        for r in roots:
            tree = _build_tree(r, self._graph, visited=set(), prefix="")
            parts.append(f"{r}\n{tree}")
        return "\n".join(parts)


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

# Kopie der Extension→Language-Map aus code_intel
_EXT_TO_LANG = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".mts": "typescript",
    ".cts": "typescript",
    ".rs": "rust",
    ".rt": "rattle",
    ".antt": "antt",
    ".go": "go",
    ".java": "java",
}


def _extract_node_text(source_bytes: bytes, node) -> Optional[str]:
    """Extrahiere bereinigten Text aus einem tree-sitter Node."""
    try:
        raw = source_bytes[node.start_byte:node.end_byte].decode("utf-8")
    except (UnicodeDecodeError, IndexError):
        return None
    cleaned = raw.strip().strip("\"'`").strip()
    return cleaned or None


def _short_label(abs_path: str, module_level: bool = False) -> str:
    """Kurzes Label für einen Dateipfad (z.B. für Mermaid)."""
    p = Path(abs_path)
    if module_level:
        # Nur der Dateiname ohne Extension
        return p.stem
    # Relativer Pfad vom Projekt (oder nur filename)
    return p.name


def _try_resolve_import(
    source_dir: Path, import_path: str, root: Path
) -> List[Path]:
    """Versuche verschiedene Extension-Varianten für einen Import.

    Reihenfolge: exakte Datei → +.py → +.ts → +.tsx → +.js → +.jsx → +.go → +.rs
    → index/index.ts → index/index.js
    """
    candidates: List[Path] = []

    # 1. Exakter Pfad (schon mit Extension)
    candidates.append(source_dir / import_path)

    # 2. Mit Extension
    for ext in [".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".rt", ".java"]:
        candidates.append(source_dir / f"{import_path}{ext}")

    # 3. index-Dateien (TypeScript/JavaScript Konvention)
    import_dir = source_dir / import_path
    if import_dir.exists() and import_dir.is_dir():
        for idx in ["index.ts", "index.tsx", "index.js", "index.jsx", "__init__.py"]:
            candidates.append(import_dir / idx)

    return candidates


def _build_tree(
    node: str, graph: Dict[str, Set[str]],
    visited: Set[str], prefix: str,
) -> str:
    """Rekursiver Tree-Builder (für to_tree)."""
    if node in visited:
        return f"{prefix}└── {Path(node).name} (*cycle*)\n"
    visited.add(node)

    children = sorted(graph.get(node, set()), key=lambda x: Path(x).name)
    if not children:
        return ""

    lines = []
    for i, child in enumerate(children):
        is_last = i == len(children) - 1
        connector = "└── " if is_last else "├── "
        lines.append(f"{prefix}{connector}{Path(child).name}\n")
        next_prefix = prefix + ("    " if is_last else "│   ")
        subtree = _build_tree(child, graph, visited.copy(), next_prefix)
        if subtree:
            lines.append(subtree)

    return "".join(lines)
