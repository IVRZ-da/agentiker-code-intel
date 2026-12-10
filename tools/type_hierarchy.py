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

; R38-02: qualifizierte Basis — class X(collections.abc.Sized).
; Ohne dieses Pattern lieferte type_hierarchy fuer solche Klassen None.
(class_definition
    name: (identifier) @class_name
    (argument_list
        (attribute) @extends_name
    )
) @class_def

; R39-P2-15: Generic[T] — der Capture sitzt am inneren identifier, sonst
; stuende "Generic[T]" als Basisname im Ergebnis.
(class_definition
    name: (identifier) @class_name
    (argument_list
        (subscript value: (identifier) @extends_name)
    )
) @class_def

; R40-C04: qualifizierte Subscript-Basis — typing.Generic[T], a.b.Base[T].
(class_definition
    name: (identifier) @class_name
    (argument_list
        (subscript value: (attribute) @extends_name)
    )
) @class_def

; R39-P2-15: *bases / *kwargs — list_splat.
(class_definition
    name: (identifier) @class_name
    (argument_list
        (list_splat [(identifier) (attribute)] @extends_name)
    )
) @class_def
"""

# R38-01: Die bisherige Query war in der installierten Grammatik unmoeglich
# ("Impossible pattern") — class_heritage enthaelt keine identifier, sondern
# extends_clause / implements_clause, und Interfaces nutzen extends_type_clause.
# Der TypeScript-Fallback lieferte deshalb immer None.
# R39-P2-13/14: Typargumente (extends Base<T>), Qualifier (a.b.Base), mehrere
# Basen in einem Clause, abstract class und Klassen-Ausdruck fehlten.
_TS_CLASS_EXTENDS = """
; class Foo extends Bar { } / extends a.b.Base
(class_declaration
    name: (type_identifier) @class_name
    (class_heritage
        (extends_clause
            [(identifier) (member_expression) (nested_type_identifier)] @extends_name
        )
    )
) @class_def

; class Foo implements Bar, Baz { }
(class_declaration
    name: (type_identifier) @class_name
    (class_heritage
        (implements_clause
            [(type_identifier) (member_expression) (nested_type_identifier)] @extends_name
        )
    )
) @class_def

; class Foo implements Store<Product> { }
(class_declaration
    name: (type_identifier) @class_name
    (class_heritage
        (implements_clause
            (generic_type (type_identifier) @extends_name)
        )
    )
) @class_def

; interface Foo extends Bar, Baz { }
(interface_declaration
    name: (type_identifier) @class_name
    (extends_type_clause
        [(type_identifier) (member_expression) (nested_type_identifier)] @extends_name
    )
) @class_def

; interface Foo extends Base<T> { }
(interface_declaration
    name: (type_identifier) @class_name
    (extends_type_clause
        (generic_type (type_identifier) @extends_name)
    )
) @class_def

; abstract class Foo extends Bar { }
(abstract_class_declaration
    name: (type_identifier) @class_name
    (class_heritage
        (extends_clause
            [(identifier) (member_expression) (nested_type_identifier)] @extends_name
        )
    )
) @class_def

; R40-C02: abstract class ohne extends, aber mit implements — vorher lieferte
; das None, weil nur class_declaration ein implements-Muster hatte.
(abstract_class_declaration
    name: (type_identifier) @class_name
    (class_heritage
        (implements_clause
            [(type_identifier) (member_expression) (nested_type_identifier)] @extends_name
        )
    )
) @class_def

; R40-C02: abstract class Foo implements Store<Product> { }
(abstract_class_declaration
    name: (type_identifier) @class_name
    (class_heritage
        (implements_clause
            (generic_type (type_identifier) @extends_name)
        )
    )
) @class_def

; R42-P2-05: export default class extends Base {} hat kein name-Feld. Der
; Query braucht oben eines, anonyme Subtypen fehlten deshalb komplett
; (status ok, keine Warnung). Das Matchen ohne name: liefert auch benannte
; Klassen — die werden im Scan ueber das name-Feld aussortiert.
; Der Knoten ist im TS-Grammatik ``class`` (Klassen-Ausdruck), nicht
; ``class_declaration`` — nachgemessen an ``export default class extends Base``.
(class
    (class_heritage
        (extends_clause
            [(identifier) (member_expression) (nested_type_identifier)] @extends_name
        )
    )
) @class_def

; const Foo = class extends Bar { }
(variable_declarator
    name: (identifier) @class_name
    value: (class
        (class_heritage
            (extends_clause
                [(identifier) (member_expression)] @extends_name
            )
        )
    )
) @class_def
"""


# R38-07: tree-sitter-javascript ist NICHT tree-sitter-typescript — dort ist
# ``class_heritage`` direkt ein identifier (kein extends_clause), und der
# Klassenname ist ein ``identifier`` (kein ``type_identifier``). Die alte
# tautologische Assertion im Test (``result is None or result is not None``)
# hat diesen Pfad nie geprueft.
_JS_CLASS_EXTENDS = """
; class Foo extends Bar { }
(class_declaration
    name: (identifier) @class_name
    (class_heritage
        (identifier) @extends_name
    )
) @class_def

; R42-P2-05: anonyme Klasse (export default class extends Bar {}) — kein
; name-Feld, deshalb vom Muster oben nie erfasst.
(class
    (class_heritage
        (identifier) @extends_name
    )
) @class_def

; class Foo extends ns.Bar { }
(class_declaration
    name: (identifier) @class_name
    (class_heritage
        (member_expression) @extends_name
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
                    for _def_node in cd.get("class_def", []):
                        # R35-L3: hier stand die Zeile des KINDES (class_def des
                        # Matches), nicht die Deklaration der Elternklasse. Ein
                        # Agent, der zur Zeile springt, landete beim Kind.
                        parent_line = _declaration_line(tree, source, name)
                        # R40-C03: kind beschreibt die BASIS, nicht das Kind.
                        parent_kind = _declaration_kind(tree, source, name) or "class"
                        result.append({
                            "name": name,
                            "kind": parent_kind,
                            "line": parent_line,
                            "file": str(target_path) if parent_line else None,
                        })
    return result if result else None


def _anon_class_supertypes(tree, source: bytes, line: int,
                           target_path=None) -> Optional[list]:
    """Supertypes einer namenlosen Klasse (R41-C05).

    ``export default class extends Base`` hat kein ``name``-Feld; der
    extends-Query verlangt eines und lieferte deshalb nichts. Hier wird die
    ``class_heritage`` direkt am Knoten gelesen.
    """
    for node in _iter_ast_nodes(tree.root_node):
        if "class" not in str(getattr(node, "type", "")):
            continue
        start_point = getattr(node, "start_point", None)
        if not start_point or start_point[0] != line - 1:
            continue
        names: list = []
        for child in node.children:
            if "heritage" not in str(getattr(child, "type", "")):
                continue
            for sub in _iter_ast_nodes(child):
                if str(getattr(sub, "type", "")) not in (
                    "identifier", "type_identifier", "member_expression", "nested_type_identifier",
                ):
                    continue
                text = source[sub.start_byte:sub.end_byte].decode("utf-8", errors="replace")
                if text and text not in names:
                    names.append(text)
        if names:
            # R42-P3-C10: hier stand die Zeile des KINDES und kein ``file``.
            # Ein Agent, der dem Eintrag folgt, landete beim Kind ohne Datei.
            entries = []
            for n in names:
                parent_line = _declaration_line(tree, source, n)
                entries.append({
                    "name": n,
                    "kind": _declaration_kind(tree, source, n) or "class",
                    "line": parent_line or line,
                    "file": str(target_path) if parent_line and target_path else None,
                })
            return entries
        return None
    return None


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
    elif lang_key in ("javascript", "jsx"):
        query_source = _JS_CLASS_EXTENDS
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
    # R41-C05: anonyme Klasse — Query greift nicht, Knoten direkt lesen.
    if target_class_name == "default":
        _anon = _anon_class_supertypes(tree, source, line, target_path=path)
        if _anon:
            return _anon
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
        node_type = str(getattr(node, "type", ""))
        # R39-P2-16: Interface-Wurzeln haben `interface` im Knotentyp
        # (interface_declaration) — der Filter auf "class" liess sie durchfallen,
        # obwohl die supertypes der Kinder funktionierten.
        if "class" not in node_type and "interface" not in node_type:
            continue
        start_point = getattr(node, "start_point", None)
        if not start_point or start_point[0] != line - 1:
            continue
        try:
            name_node = node.child_by_field_name("name")
        except Exception:  # noqa: BLE001 — Fremdgrammatik ohne Feldnamen
            name_node = None
        if name_node is None:
            # R41-C05: ``export default class extends Base`` hat kein name-Feld.
            return "default"
        return source[name_node.start_byte:name_node.end_byte].decode("utf-8", errors="replace")
    return None


def _declaration_kind(tree, source: bytes, name: str) -> Optional[str]:
    """R40-C03: ``interface`` oder ``class`` der Deklaration von *name*.

    Vorher wurde das ``kind`` aus dem Typ des KIND-Knotens abgeleitet
    (``class Kid implements Root`` → Root galt als ``class``, und
    ``interface I extends Base`` → Base als ``interface``). ``None`` heisst:
    die Basis steht nicht in dieser Datei, ihr Typ ist unbekannt.
    """
    simple = name.rsplit(".", 1)[-1] if "." in name else name
    weak: Optional[str] = None
    for node in _iter_ast_nodes(tree.root_node):
        node_type = str(getattr(node, "type", ""))
        if "class" not in node_type and "interface" not in node_type:
            continue
        try:
            name_node = node.child_by_field_name("name")
        except Exception:  # noqa: BLE001 — Fremdgrammatik ohne Feldnamen
            name_node = None
        if name_node is None:
            continue
        try:
            found = source[name_node.start_byte:name_node.end_byte].decode(
                "utf-8", errors="replace"
            )
        except (UnicodeDecodeError, IndexError):
            continue
        kind = "interface" if "interface" in node_type else "class"
        if found == name:
            return kind
        if found == simple and weak is None:
            weak = kind
    return weak


def _declaration_line(tree, source: bytes, name: str):
    """R35-L3: 1-basierte Zeile der Deklaration von *name* — ``None``, wenn die
    Elternklasse nicht in dieser Datei steht (dann ist die Zeile unbekannt, nicht
    die des Kindes)."""
    for node in _iter_ast_nodes(tree.root_node):
        node_type = str(getattr(node, "type", ""))
        if "class" not in node_type and "interface" not in node_type:
            continue
        try:
            name_node = node.child_by_field_name("name")
        except Exception:  # noqa: BLE001 — Fremdgrammatik ohne Feldnamen
            name_node = None
        if name_node is None:
            continue
        try:
            found = source[name_node.start_byte:name_node.end_byte].decode("utf-8", errors="replace")
        except (UnicodeDecodeError, IndexError):
            continue
        if found == name:
            return node.start_point[0] + 1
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



#: R35-L18: der Subtypes-Scan lief ungebremst rekursiv ueber das Eltern-
#: verzeichnis (Symlinks doppelt gezaehlt). Auf /home/jo sind das Minuten.
_SUBTYPE_SCAN_MAX_FILES = 2000
_SUBTYPE_SCAN_TIME_S = 2.0

#: R39-P2-17: Endungen je Sprach-Key. detect_language kennt mehr als die vier,
#: die der Scan vorher hart kodiert hatte (.mjs/.cjs/.mts/.cts/.jsx/.pyi).
#: R40-A5: ein ``.tsx``-Ziel hatte nur ``.tsx`` — Subklassen in ``.ts`` fielen
#: weg, obwohl beide dieselbe Grammatik nutzen. TSX und TypeScript teilen sich
#: deshalb dieselbe Endungsliste.
_TS_SUBTYPE_EXTENSIONS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
_SUBTYPE_SCAN_EXTENSIONS = {
    "python": (".py", ".pyi"),
    "typescript": _TS_SUBTYPE_EXTENSIONS,
    "tsx": _TS_SUBTYPE_EXTENSIONS,
    "javascript": (".js", ".jsx", ".mjs", ".cjs"),
}


def _scan_subtypes_in_project(
    target_class_name: str, scan_dir, parser, query, lang_key: str,
    stats: Optional[dict] = None
) -> list:
    """Scanne alle Dateien im Projekt nach Klassen, die von target_class_name erben.

    Begrenzt durch :data:`_SUBTYPE_SCAN_MAX_FILES` und
    :data:`_SUBTYPE_SCAN_TIME_S`; ein Deckel ist besser als ein Aufruf, der
    minutenlang haengt.
    """
    import time as _time
    from pathlib import Path as _Path

    from tree_sitter import QueryCursor as _QueryCursor

    scan_dir = _Path(scan_dir) if not isinstance(scan_dir, _Path) else scan_dir
    result = []
    seen = 0
    started = _time.monotonic()
    # R39-P2-17: Endungen aus der Sprachzuordnung, nicht hart kodiert. `.mjs`,
    # `.cjs`, `.mts`, `.cts`, `.jsx` kennt detect_language — der Scan fand sie nicht.
    exts = _SUBTYPE_SCAN_EXTENSIONS.get(lang_key, (".py", ".ts", ".tsx", ".js"))
    for ext in exts:
        for f in scan_dir.glob(f"**/*{ext}"):
            if seen >= _SUBTYPE_SCAN_MAX_FILES or _time.monotonic() - started > _SUBTYPE_SCAN_TIME_S:
                # R36-02: der Abbruch gehoert in den Payload, nicht nur ins Log —
                # ein leeres Subtypes-Ergebnis war sonst nicht von "keine Subtypen"
                # zu unterscheiden.
                elapsed = _time.monotonic() - started
                logger.info(
                    "type_hierarchy: subtypes scan capped after %d files / %.1fs in %s",
                    seen, elapsed, scan_dir,
                )
                if stats is not None:
                    stats["limit_reached"] = True
                    stats["files_scanned"] = seen
                    stats["elapsed_s"] = round(elapsed, 2)
                    stats["max_files"] = _SUBTYPE_SCAN_MAX_FILES
                    stats["time_budget_s"] = _SUBTYPE_SCAN_TIME_S
                return result
            if any(p in str(f) for p in ["node_modules", ".venv", "__pycache__", ".git"]):
                continue
            # R39-P2-18: `seen` erst nach dem Filter zaehlen. Vorher verbrauchten
            # node_modules/__pycache__ das Budget, und 2000 .py-Dateien liefen
            # zuerst durch — eine .ts-Zieldatei wurde nie erreicht.
            seen += 1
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
                    # R41-C07: "ns.Root" fand "Root" nicht — das letzte
                    # Namenssegment vergleichen, wenn der volle Name nicht passt.
                    _target_short = (target_class_name or "").split(".")[-1]
                    _name_short = (name or "").split(".")[-1]
                    if name == target_class_name or (
                        _target_short and _name_short == _target_short
                    ):
                        for def_node in cd2.get("class_def", []):
                            start = def_node.start_point[0] if hasattr(def_node, "start_point") else 0
                            # R42-P2-05: das Anon-Clause matcht auch benannte
                            # Klassen (es hat kein name:-Muster). Nur Klassen
                            # ohne name-Feld sind wirklich anonym — sonst
                            # stuende jede Klasse doppelt im Ergebnis.
                            try:
                                _has_name = def_node.child_by_field_name("name") is not None
                            except Exception:  # noqa: BLE001 — Fremdgrammatik
                                _has_name = True
                            # Eine ``class`` unter ``const Foo = class …`` traegt
                            # ihren Namen am Declarator — das erledigt das
                            # named-Clause, hier waere es ein Duplikat.
                            _parent_type = str(getattr(getattr(def_node, "parent", None), "type", ""))
                            if not _has_name and _parent_type not in ("variable_declarator", "pair"):
                                if any(
                                    e.get("file") == str(f) and e.get("line") == start + 1
                                    and e.get("anonymous")
                                    for e in result
                                ):
                                    continue
                                result.append({
                                    "name": None,
                                    "kind": "class" if "class" in str(def_node.type) else "interface",
                                    "line": start + 1,
                                    "file": str(f),
                                    "anonymous": True,
                                })
                                continue
                            cn = "?"
                            for cn_node in cd2.get("class_name", []):
                                try:
                                    cn = scan_source[cn_node.start_byte:cn_node.end_byte].decode(
                                        "utf-8", errors="replace"
                                    )
                                except (UnicodeDecodeError, IndexError):
                                    cn = "?"
                            if any(
                                e.get("file") == str(f) and e.get("line") == start + 1
                                and not e.get("anonymous")
                                for e in result
                            ):
                                continue
                            result.append({
                                "name": cn,
                                "kind": "class" if "class" in str(def_node.type) else "interface",
                                "line": start + 1,
                                "file": str(f),
                            })
    return result


def _ast_type_hierarchy_subtypes(
    path: str, line: int, stats: Optional[dict] = None
) -> Optional[list]:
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
    elif lang_key in ("javascript", "jsx"):
        query_source = _JS_CLASS_EXTENDS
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
        target_class_name, target.parent, parser, query, lang_key, stats=stats
    )
    return result if result else None
