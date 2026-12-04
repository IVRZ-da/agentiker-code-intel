"""Einzige Quelle fuer die Zuordnung AST-Knotentyp -> Symbol-Kind.

R26-19: Die Map lag in `code_tools.py` und in `tools/language.py`. Der Live-Pfad
(`tools/base.py`) importiert die Kopie aus `language.py`; Aenderungen nur in
`code_tools.py` blieben wirkungslos, die Symbole hiessen dann "symbol".
Beide Module importieren deshalb dieses Modul, das selbst nichts importiert
(kein Zyklusrisiko beim fruehen Laden in `code_tools.py`).
"""

NODE_KIND_MAP = {
    "function_definition": "function",
    "function_declaration": "function",
    "function_item": "function",
    "arrow_function": "function",
    "class_definition": "class",
    "class_declaration": "class",
    "interface_declaration": "interface",
    "type_alias_declaration": "type",
    "enum_declaration": "enum",
    "enum_item": "enum",
    "struct_item": "struct",
    "struct_type": "struct",
    "interface_type": "interface",
    "trait_item": "trait",
    "type_item": "type",
    "type_alias": "type",
    "type_spec": "type",
    "method_definition": "method",
    "method_declaration": "method",
    # TypeScript: `export abstract class` und `namespace` haben eigene Knotentypen.
    "abstract_class_declaration": "class",
    "internal_module": "module",
    "abstract_method_signature": "method",
    "method_signature": "method",
    # R26-10: ``declare function df(): void;`` ist eine function_signature.
    "function_signature": "function",
    "property_signature": "field",
    "impl_item": "impl",
    "mod_item": "module",
    "assignment": "variable",
    "variable_declaration": "variable",
    "const_item": "constant",
    "constant_item": "constant",
    "var_declaration": "variable",
    # R24-01: ``const x = 1`` und ``let y = 2`` landen in lexical_declaration.
    "lexical_declaration": "variable",
    "var_spec": "variable",
    # R25-04: Go-Konstanten (``const C = 2``, auch in Gruppen).
    "const_spec": "constant",
    # R25-06: Klassenfelder heissen je Grammatik anders.
    "public_field_definition": "field",
    "field_definition": "field",
    "field_declaration": "field",
    # R26-13: Java — Konstruktor, record und Annotationstyp.
    "constructor_declaration": "method",
    "record_declaration": "class",
    "annotation_type_declaration": "interface",
    # R26-12: Rust — static, union, macro_rules.
    "static_item": "variable",
    "union_item": "struct",
    "macro_definition": "macro",
}
