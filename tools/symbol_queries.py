"""Tree-Sitter symbol queries for all supported languages.

Extracted from code_tools.py for lazy loading — only imported when
symbol extraction is actually needed (not at plugin startup).
"""

_SYMBOL_QUERIES = {
    "python": """
        ; Functions (sync and async) — catches top-level AND bare methods
        ; (method detection happens in extract_symbols via parent chain)
        (function_definition
            name: (identifier) @name
        ) @def

        ; Classes
        (class_definition
            name: (identifier) @name
        ) @def

        ; Module-level assignments that look like constants (UPPER_CASE)
        (assignment
            left: (identifier) @name
        ) @constant

        ; R26-14: Zuweisung an ein Muster (``x, y = 1, 2``) — left ist pattern_list.
        (assignment
            left: (pattern_list
                (identifier) @name
            )
        ) @def

        (assignment
            left: (tuple_pattern
                (identifier) @name
            )
        ) @def

        ; Decorated functions/classes (including decorated methods inside classes)
        (decorated_definition
            definition: (function_definition
                "async"? @keyword
                name: (identifier) @name
            ) @def
        )

        (decorated_definition
            definition: (class_definition
                name: (identifier) @name
            ) @def
        )
    """,
    "typescript": """
        ; Functions (sync and async)
        (function_declaration
            name: (identifier) @name
        ) @def

        ; Arrow functions assigned to variables (const/let)
        (lexical_declaration
            (variable_declarator
                name: (identifier) @name
                value: (arrow_function) @arrow
            )
        )

        ; Arrow functions assigned to variables (var)
        (variable_declaration
            (variable_declarator
                name: (identifier) @name
                value: (arrow_function) @arrow
            )
        )

        ; R24-01: Top-Level-Konstanten/Variablen ohne Arrow-Value. Der Block
        ; oben erfasst nur ``const f = () => …``; ``export const API_URL = …``
        ; war unsichtbar. Bewusst nur auf Modulebene, damit lokale Variablen
        ; die Symbolliste nicht fluten.
        (program
            (lexical_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        (export_statement
            (lexical_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        (program
            (variable_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        (export_statement
            (variable_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        ; Classes
        (class_declaration
            name: (type_identifier) @name
        ) @def

        ; Interfaces
        (interface_declaration
            name: (type_identifier) @name
        ) @def

        ; Type aliases
        (type_alias_declaration
            name: (type_identifier) @name
        ) @def

        ; Enums
        (enum_declaration
            name: (identifier) @name
        ) @def

        ; R19-04: ``abstract class`` und ``namespace`` sind eigene Knotentypen —
        ; ``class_declaration`` matcht sie nicht, die Symbole fehlten komplett.
        (abstract_class_declaration
            name: (type_identifier) @name
        ) @def

        (internal_module
            name: (identifier) @name
        ) @def

        (module
            name: (identifier) @name
        ) @def

        ; Export statements wrapping the above
        (export_statement
            (function_declaration
                name: (identifier) @name
            ) @def
        )

        (export_statement
            (class_declaration
                name: (type_identifier) @name
            ) @def
        )

        (export_statement
            (abstract_class_declaration
                name: (type_identifier) @name
            ) @def
        )

        (export_statement
            (internal_module
                name: (identifier) @name
            ) @def
        )

        (export_statement
            (interface_declaration
                name: (type_identifier) @name
            ) @def
        )

        ; Class methods (including decorated — decorator is a sibling, not parent)
        (method_definition
            name: (property_identifier) @name
        ) @def

        ; R23-06b: ``abstract run(): void;`` ist ein eigener Knotentyp —
        ; method_definition matcht ihn nicht, die Methode fehlte im Baum.
        (abstract_method_signature
            name: (property_identifier) @name
        ) @def

        ; R25-05: ``declare const X: string`` haengt in ambient_declaration und
        ; wurde von den program/export_statement-Bloecken nicht erreicht.
        (ambient_declaration
            (lexical_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        (ambient_declaration
            (variable_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        ; R25-06: Klassenfelder (``field = 1``) sind public_field_definition.
        (public_field_definition
            name: (property_identifier) @name
        ) @def

        ; R26-10: ``declare function df(): void;`` haengt in function_signature.
        (ambient_declaration
            (function_signature
                name: (identifier) @name
            ) @def
        )
""",
    "tsx": """
        ; Same as typescript plus component detection
        ; Functions (sync and async)
        (function_declaration
            name: (identifier) @name
        ) @def

        ; Arrow functions (const/let)
        (lexical_declaration
            (variable_declarator
                name: (identifier) @name
                value: (arrow_function) @arrow
            )
        )

        ; Arrow functions (var)
        (variable_declaration
            (variable_declarator
                name: (identifier) @name
                value: (arrow_function) @arrow
            )
        )

        (class_declaration
            name: (type_identifier) @name
        ) @def

        (interface_declaration
            name: (type_identifier) @name
        ) @def

        (type_alias_declaration
            name: (type_identifier) @name
        ) @def

        (enum_declaration
            name: (identifier) @name
        ) @def

        ; R19-04: siehe ``typescript`` — eigene Knotentypen.
        (abstract_class_declaration
            name: (type_identifier) @name
        ) @def

        (internal_module
            name: (identifier) @name
        ) @def

        (module
            name: (identifier) @name
        ) @def

        ; "use client" / "use server" directives
        (expression_statement
            (string
                (string_fragment) @name
            )
        ) @directive

        ; Export default function/class (has "default" keyword child)
        (export_statement
            "default"
            .
            (function_declaration
                name: (identifier) @name
            ) @def
        )

        (export_statement
            "default"
            .
            (class_declaration
                name: (type_identifier) @name
            ) @def
        )

        ; Named exports
        (export_statement
            (function_declaration
                name: (identifier) @name
            ) @def
        )

        (export_statement
            (class_declaration
                name: (type_identifier) @name
            ) @def
        )

        (export_statement
            (interface_declaration
                name: (type_identifier) @name
            ) @def
        )

        ; Class methods (including decorated)
        (method_definition
            name: (property_identifier) @name
        ) @def

        ; R23-06b: abstrakte Methoden sind ein eigener Knotentyp
        (abstract_method_signature
            name: (property_identifier) @name
        ) @def

        ; R24-01: Top-Level-Konstanten/Variablen ohne Arrow-Value (siehe typescript).
        (program
            (lexical_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        (export_statement
            (lexical_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        (program
            (variable_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        (export_statement
            (variable_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        ; R25-05: ``declare const X: string`` haengt in ambient_declaration und
        ; wurde von den program/export_statement-Bloecken nicht erreicht.
        (ambient_declaration
            (lexical_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        (ambient_declaration
            (variable_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        ; R25-06: Klassenfelder (``field = 1``) sind public_field_definition.
        (public_field_definition
            name: (property_identifier) @name
        ) @def
""",
    "javascript": """
        ; Functions (sync and async — async is a keyword child, handled automatically)
        (function_declaration
            name: (identifier) @name
        ) @def

        ; Arrow functions (const/let)
        (lexical_declaration
            (variable_declarator
                name: (identifier) @name
                value: (arrow_function) @arrow
            )
        )

        ; Arrow functions (var)
        (variable_declaration
            (variable_declarator
                name: (identifier) @name
                value: (arrow_function) @arrow
            )
        )

        ; Classes
        (class_declaration
            name: (identifier) @name
        ) @def

        ; Class methods (including decorated)
        (method_definition
            name: (property_identifier) @name
        ) @def

        ; Export statements
        (export_statement
            (function_declaration
                name: (identifier) @name
            ) @def
        )

        (export_statement
            (class_declaration
                name: (identifier) @name
            ) @def
        )

        ; R24-01: Top-Level-Konstanten/Variablen ohne Arrow-Value (siehe typescript).
        (program
            (lexical_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        (export_statement
            (lexical_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        (program
            (variable_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        (export_statement
            (variable_declaration
                (variable_declarator
                    name: (identifier) @name
                )
            ) @def
        )

        ; R25-06: Klassenfelder in JavaScript sind field_definition (ohne Feldnamen
        ; am Kind, deshalb strukturell statt ``name:``).
        (field_definition
            (property_identifier) @name
        ) @def

        ; R26-08: private Felder tragen private_property_identifier.
        (field_definition
            (private_property_identifier) @name
        ) @def

        ; R26-09: Destructuring-Deklarationen (Objekt- und Array-Muster).
        (lexical_declaration
            (variable_declarator
                name: (object_pattern
                    (shorthand_property_identifier_pattern) @name
                )
            )
        ) @def

        (lexical_declaration
            (variable_declarator
                name: (object_pattern
                    (pair_pattern
                        value: (identifier) @name
                    )
                )
            )
        ) @def

        (lexical_declaration
            (variable_declarator
                name: (array_pattern
                    (identifier) @name
                )
            )
        ) @def

        (lexical_declaration
            (variable_declarator
                name: (array_pattern
                    (rest_pattern
                        (identifier) @name
                    )
                )
            )
        ) @def
""",
    "rust": """
        ; Functions (matches both sync and async — async is a function_modifiers child)
        (function_item
            name: (identifier) @name
        ) @def

        ; Structs
        (struct_item
            name: (type_identifier) @name
        ) @def

        ; Enums
        (enum_item
            name: (type_identifier) @name
        ) @def

        ; Traits
        (trait_item
            name: (type_identifier) @name
        ) @def

        ; impl blocks — methods
        (impl_item
            body: (declaration_list
                (function_item
                    name: (identifier) @name
                ) @def
            )
        )

        ; impl blocks for traits
        (impl_item
            trait: (type_identifier) @trait_name
            type: (type_identifier) @impl_for
            body: (declaration_list
                (function_item
                    name: (identifier) @name
                ) @def
            )
        )

        ; Constants
        (const_item
            name: (identifier) @name
        ) @constant

        ; Type aliases
        (type_item
            name: (type_identifier) @name
        ) @def

        ; Mods
        (mod_item
            name: (identifier) @name
        ) @def

        ; R26-12: static, union und macro_rules hatten keinen Block.
        (static_item
            name: (identifier) @name
        ) @def

        (union_item
            name: (type_identifier) @name
        ) @def

        (macro_definition
            name: (identifier) @name
        ) @def
    """,
    "rattle": """
        ; Rattle (.rt) — eigene Symbol-Queries fuer die Fork-Grammatik.
        ; Bewusst eigener Block statt Rust-Alias: Rattle erweitert die
        ; Grammatik (Contracts, ghost, prove!), Abweichungen sollen hier
        ; sichtbar werden.
        (function_item
            name: (identifier) @name
        ) @def

        (struct_item
            name: (type_identifier) @name
        ) @def

        (enum_item
            name: (type_identifier) @name
        ) @def

        (trait_item
            name: (type_identifier) @name
        ) @def

        ; impl blocks — methods
        (impl_item
            body: (declaration_list
                (function_item
                    name: (identifier) @name
                ) @def
            )
        )

        ; impl blocks for traits
        (impl_item
            trait: (type_identifier) @trait_name
            type: (type_identifier) @impl_for
            body: (declaration_list
                (function_item
                    name: (identifier) @name
                ) @def
            )
        )

        (const_item
            name: (identifier) @name
        ) @constant

        (type_item
            name: (type_identifier) @name
        ) @def

        (mod_item
            name: (identifier) @name
        ) @def

        (static_item
            name: (identifier) @name
        ) @def

        (union_item
            name: (type_identifier) @name
        ) @def

        (macro_definition
            name: (identifier) @name
        ) @def

        (function_signature_item
            name: (identifier) @name
        ) @def

        (ghost_item
            name: (identifier) @name
        ) @def

        (enum_variant
            name: (identifier) @name
        ) @def

        (field_declaration
            name: (field_identifier) @name
        ) @def

        (associated_type
            name: (type_identifier) @name
        ) @def
    """,
    "go": """
        ; Functions
        (function_declaration
            name: (identifier) @name
        ) @def

        ; Methods (receiver functions)
        (method_declaration
            name: (field_identifier) @name
        ) @def

        ; Structs
        (type_declaration
            (type_spec
                name: (type_identifier) @name
                type: (struct_type)
            ) @def
        )

        ; Interfaces
        (type_declaration
            (type_spec
                name: (type_identifier) @name
                type: (interface_type)
            ) @def
        )

        ; Type aliases (``type Alias = int`` ist ein eigener Knoten)
        (type_declaration
            (type_alias
                name: (type_identifier) @name
            ) @def
        )

        ; Type aliases ohne ``=`` (benannte Typen)
        (type_declaration
            (type_spec
                name: (type_identifier) @name
            ) @def
        )

        ; Variables
        (var_declaration
            (var_spec
                name: (identifier) @name
            )
        ) @constant

        ; R26-11: Gruppen (``var ( … )``) haengen unter var_spec_list.
        (var_declaration
            (var_spec_list
                (var_spec
                    name: (identifier) @name
                )
            )
        ) @constant

        ; R25-04: Konstanten hatten keinen Block (``const C = 2``, auch Gruppen).
        (const_declaration
            (const_spec
                name: (identifier) @name
            ) @def
        )
""",
    "java": """
        ; Classes
        (class_declaration
            name: (identifier) @name
        ) @def

        ; Interfaces
        (interface_declaration
            name: (identifier) @name
        ) @def

        ; Enums
        (enum_declaration
            name: (identifier) @name
        ) @def

        ; Methods
        (class_declaration
            body: (class_body
                (method_declaration
                    name: (identifier) @name
                ) @def
            )
        )

        ; Fields
        (class_declaration
            body: (class_body
                (field_declaration
                    (variable_declarator
                        name: (identifier) @name
                    )
                ) @field
            )
        )

        ; R26-13: Konstruktoren, record, @interface und Interface-Methoden.
        (constructor_declaration
            name: (identifier) @name
        ) @def

        (record_declaration
            name: (identifier) @name
        ) @def

        (annotation_type_declaration
            name: (identifier) @name
        ) @def

        (interface_declaration
            body: (interface_body
                (method_declaration
                    name: (identifier) @name
                ) @def
            )
        )
    """,
}
