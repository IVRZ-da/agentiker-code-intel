from __future__ import annotations

from typing import Optional

from .._logging import setup_logger as _setup_code_intel_logger

logger = _setup_code_intel_logger(__name__)

# ---------------------------------------------------------------------------
# AST Type Hierarchy (Fallback für Python/TS ohne LSP-Support)
# ---------------------------------------------------------------------------

# Language → AST query for class extends/implements detection
_TYPE_HIERARCHY_FALLBACK_LANGS = {"python", "typescript", "tsx", "javascript"}

_PYTHON_CLASS_EXTENDS = """
(class_definition
    name: (identifier) @class_name
    (argument_list
        (identifier) @extends_name
    )
) @class_def
"""

_TS_CLASS_EXTENDS = """
; class Foo extends Bar { }
(class_declaration
    name: (type_identifier) @class_name
    (class_heritage
        (identifier) @extends_name
    )
) @class_def

; interface Foo extends Bar { }
(interface_declaration
    name: (type_identifier) @class_name
    (class_heritage
        (identifier) @extends_name
    )
) @class_def
"""


def _walk_ast_supertypes(
    target_class_name: str, tree, query, source: bytes, target_path: str
) -> Optional[list]:
    """Walk AST matches to find parent classes/interfaces for target_class_name."""
    from tree_sitter import QueryCursor as _QueryCursor

    result = []
    qc2 = _QueryCursor(query)
    for _pi, cd in qc2.matches(tree.root_node):
        for n in cd.get("extends_name", []):
            try:
                name = source[n.start_byte:n.end_byte].decode("utf-8", errors="replace")
            except (UnicodeDecodeError, IndexError) as e:
                logger.debug("_ast_type_hierarchy_supertypes: decoding extends_name: %s", e)
                continue
            for class_node in cd.get("class_name", []):
                try:
                    cn = source[class_node.start_byte:class_node.end_byte].decode(
                        "utf-8", errors="replace"
                    )
                except (UnicodeDecodeError, IndexError) as e:
                    logger.debug("_ast_type_hierarchy_supertypes: decoding class_name: %s", e)
                    continue
                if name != target_class_name and cn == target_class_name:
                    for def_node in cd.get("class_def", []):
                        start = def_node.start_point[0] if hasattr(def_node, "start_point") else 0
                        result.append({
                            "name": name,
                            "kind": "class" if "class" in str(def_node.type) else "interface",
                            "line": start + 1,
                            "file": str(target_path),
                        })
    return result if result else None


def _ast_type_hierarchy_supertypes(path: str, line: int) -> Optional[list]:
    """AST-basierte Supertypes (Eltern-Klassen/Interfaces).

    Funktioniert für Python und TypeScript/JS als Fallback
    wenn der LSP-Server TypeHierarchy nicht unterstützt.
    """
    from pathlib import Path as _Path
    target = _Path(path).expanduser().resolve()
    if not target.exists():
        return None

    from ..code_tools import _get_language, _get_parser, detect_language
    lang_key = detect_language(str(target))
    if not lang_key or lang_key not in _TYPE_HIERARCHY_FALLBACK_LANGS:
        return None

    if lang_key == "python":
        query_source = _PYTHON_CLASS_EXTENDS
    else:
        query_source = _TS_CLASS_EXTENDS

    try:
        from tree_sitter import Query
        lang_obj = _get_language(lang_key)
        if lang_obj is None:
            return None
        query = Query(lang_obj, query_source)
    except Exception:
        logger.debug("type_hierarchy: root resolution failed")
        return None

    parser = _get_parser(lang_key)
    if parser is None:
        return None

    try:
        with open(str(target), "rb") as f:
            source = f.read()
    except (OSError, IOError):
        return None

    tree = parser.parse(source)
    if tree is None:
        return None

    target_class_name = _find_target_class_name(str(target), line, lang_key, parser, query, source)
    if not target_class_name:
        return None

    return _walk_ast_supertypes(target_class_name, tree, query, source, str(target))


def _iter_ast_nodes(node):
    """Alle Knoten eines tree-sitter-Baums (iterativ, Tiefe zuerst)."""
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        children = getattr(current, "children", None) or []
        stack.extend(reversed(children))


def _class_name_at_line(tree, source: bytes, line: int) -> Optional[str]:
    """R35-L2: Klassenname an *line*, auch ohne Basisklasse.

    ``_find_target_class_name`` fragt den ``extends``-Query — der matcht nur
    ``class X(Base):``. Eine Wurzelklasse (``class Base:``) wurde damit nie
    gefunden, und genau die Klassen mit Subklassen sind Wurzelklassen: die
    Subtypes-Liste war strukturell immer leer.
    """
    for node in _iter_ast_nodes(tree.root_node):
        if "class" not in str(getattr(node, "type", "")):
            continue
        start_point = getattr(node, "start_point", None)
        if not start_point or start_point[0] != line - 1:
            continue
        try:
            name_node = node.child_by_field_name("name")
        except Exception:  # noqa: BLE001 — Fremdgrammatik ohne Feldnamen
            name_node = None
        if name_node is None:
            continue
        return source[name_node.start_byte:name_node.end_byte].decode("utf-8", errors="replace")
    return None


def _find_target_class_name(
    target_path: str, line: int, lang_key: str, parser, query, source: bytes
) -> Optional[str]:
    """Finde den Klassennamen an der angegebenen Zeile im AST."""
    from tree_sitter import QueryCursor as _QueryCursor

    tree = parser.parse(source)
    if tree is None:
        return None

    target_class_name = None
    qc = _QueryCursor(query)
    for _pi, cd in qc.matches(tree.root_node):
        for n in cd.get("class_def", []):
            start_line = n.start_point[0] if hasattr(n, "start_point") else 0
            if start_line == line - 1:
                for name_node in cd.get("class_name", []):
                    target_class_name = source[name_node.start_byte:name_node.end_byte].decode(
                        "utf-8", errors="replace"
                    )
                break
        if target_class_name:
            break
    if target_class_name:
        return target_class_name
    # R35-L2: Wurzelklassen (ohne Basisklasse) matcht der extends-Query nicht.
    return _class_name_at_line(tree, source, line)



def _scan_subtypes_in_project(
    target_class_name: str, scan_dir, parser, query, lang_key: str
) -> list:
    """Scanne alle Dateien im Projekt nach Klassen, die von target_class_name erben."""
    from pathlib import Path as _Path

    from tree_sitter import QueryCursor as _QueryCursor

    scan_dir = _Path(scan_dir) if not isinstance(scan_dir, _Path) else scan_dir
    result = []
    for ext in [".py", ".ts", ".tsx", ".js"]:
        for f in scan_dir.glob(f"**/*{ext}"):
            if any(p in str(f) for p in ["node_modules", ".venv", "__pycache__", ".git"]):
                continue
            try:
                with open(f, "rb") as sf:
                    scan_source = sf.read()
            except (OSError, IOError) as e:
                logger.debug("_scan_subtypes_in_project: reading file: %s", e)
                continue
            scan_tree = parser.parse(scan_source)
            if scan_tree is None:
                continue
            qc3 = _QueryCursor(query)
            for _pi2, cd2 in qc3.matches(scan_tree.root_node):
                for n in cd2.get("extends_name", []):
                    try:
                        name = scan_source[n.start_byte:n.end_byte].decode(
                            "utf-8", errors="replace"
                        )
                    except (UnicodeDecodeError, IndexError) as e:
                        logger.debug("_scan_subtypes_in_project: decoding extends_name: %s", e)
                        continue
                    if name == target_class_name:
                        for def_node in cd2.get("class_def", []):
                            start = def_node.start_point[0] if hasattr(def_node, "start_point") else 0
                            cn = "?"
                            for cn_node in cd2.get("class_name", []):
                                try:
                                    cn = scan_source[cn_node.start_byte:cn_node.end_byte].decode(
                                        "utf-8", errors="replace"
                                    )
                                except (UnicodeDecodeError, IndexError):
                                    cn = "?"
                            result.append({
                                "name": cn,
                                "kind": "class" if "class" in str(def_node.type) else "interface",
                                "line": start + 1,
                                "file": str(f),
                            })
    return result


def _ast_type_hierarchy_subtypes(path: str, line: int) -> Optional[list]:
    """AST-basierte Subtypes (Kind-Klassen/Interfaces).

    Findet alle Klassen die VON der Klasse an position line erben.
    """
    from pathlib import Path as _Path
    target = _Path(path).expanduser().resolve()
    if not target.exists():
        return None

    from ..code_tools import _get_language, _get_parser, detect_language
    lang_key = detect_language(str(target))
    if not lang_key or lang_key not in _TYPE_HIERARCHY_FALLBACK_LANGS:
        return None

    if lang_key == "python":
        query_source = _PYTHON_CLASS_EXTENDS
    else:
        query_source = _TS_CLASS_EXTENDS

    try:
        from tree_sitter import Query
        lang_obj = _get_language(lang_key)
        if lang_obj is None:
            return None
        query = Query(lang_obj, query_source)
    except Exception:
        logger.debug("type_hierarchy: root resolution failed")
        return None

    parser = _get_parser(lang_key)
    if parser is None:
        return None

    try:
        with open(str(target), "rb") as f:
            source = f.read()
    except (OSError, IOError):
        return None

    target_class_name = _find_target_class_name(
        str(target), line, lang_key, parser, query, source
    )
    if not target_class_name:
        return None

    result = _scan_subtypes_in_project(
        target_class_name, target.parent, parser, query, lang_key
    )
    return result if result else None
