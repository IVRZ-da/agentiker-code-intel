"""Brace-Globs und YAML-Regel-Normalisierung (Runde-6-Befunde 42d46c4c, 3f92c322).

Beides sind stille Ausfälle: Der eine findet 0 Dateien ohne Warnung, der
andere bricht mit einem TypeError ab, der keine Regel nennt.
"""

from __future__ import annotations

import pytest

from code_intel.tools.batch import _glob_to_extensions
from code_intel.tools.migration import _load_rules_from_yaml


# =============================================================================
# Brace-Globs
# =============================================================================


def test_plain_glob():
    assert _glob_to_extensions("**/*.py") == {".py"}


def test_brace_glob_is_expanded():
    """Vorher: {'.{ts,tsx}'} — ein Filter, der keine Datei erfasst."""
    assert _glob_to_extensions("**/*.{ts,tsx}") == {".ts", ".tsx"}


def test_brace_glob_with_three_options():
    assert _glob_to_extensions("src/**/*.{js,jsx,tsx}") == {".js", ".jsx", ".tsx"}


def test_nested_braces():
    assert _glob_to_extensions("**/*.{js,{ts,tsx}}") == {".js", ".ts", ".tsx"}


def test_glob_without_extension_yields_empty_set():
    assert _glob_to_extensions("**/*") == set()


def test_brace_glob_matches_real_files(tmp_path):
    """Ende-zu-Ende: der Filter muss die vorhandenen Dateien wirklich treffen."""
    (tmp_path / "a.ts").write_text("x", encoding="utf-8")
    (tmp_path / "b.tsx").write_text("y", encoding="utf-8")
    (tmp_path / "c.py").write_text("z", encoding="utf-8")

    exts = _glob_to_extensions("**/*.{ts,tsx}")
    hits = [p.name for p in tmp_path.iterdir() if p.suffix in exts]

    assert sorted(hits) == ["a.ts", "b.tsx"]


# =============================================================================
# YAML-Typ-Coercion
# =============================================================================


def _write_rules(tmp_path, body: str):
    path = tmp_path / "rules.yaml"
    path.write_text(body, encoding="utf-8")
    return str(path)


def test_numeric_pattern_is_stringified(tmp_path):
    """``pattern: 1`` wird von YAML zu int — daraus wurde später
    ``TypeError: 'int' object is not subscriptable``."""
    rules = _load_rules_from_yaml(_write_rules(tmp_path, "rules:\n  - pattern: 1\n    rewrite: 2\n"))

    assert rules[0]["pattern"] == "1"
    assert rules[0]["rewrite"] == "2"


def test_boolean_rewrite_is_stringified(tmp_path):
    rules = _load_rules_from_yaml(_write_rules(tmp_path, "rules:\n  - pattern: foo\n    rewrite: true\n"))
    assert rules[0]["rewrite"] == "true"


def test_missing_pattern_names_the_rule_index(tmp_path):
    with pytest.raises(ValueError) as excinfo:
        _load_rules_from_yaml(_write_rules(tmp_path, "rules:\n  - rewrite: x\n"))
    assert "Regel 0" in str(excinfo.value)


def test_null_pattern_is_rejected(tmp_path):
    with pytest.raises(ValueError) as excinfo:
        _load_rules_from_yaml(_write_rules(tmp_path, "rules:\n  - pattern: null\n    rewrite: x\n"))
    assert "pattern" in str(excinfo.value)


def test_non_mapping_rule_is_rejected(tmp_path):
    with pytest.raises(ValueError) as excinfo:
        _load_rules_from_yaml(_write_rules(tmp_path, "rules:\n  - just-a-string\n"))
    assert "Regel 0" in str(excinfo.value)


def test_extra_keys_survive(tmp_path):
    """Unbekannte Felder dürfen nicht verloren gehen."""
    rules = _load_rules_from_yaml(
        _write_rules(tmp_path, "rules:\n  - pattern: a\n    rewrite: b\n    name: my-rule\n")
    )
    assert rules[0]["name"] == "my-rule"


def test_happy_path_strings_are_untouched(tmp_path):
    rules = _load_rules_from_yaml(
        _write_rules(tmp_path, "rules:\n  - pattern: 'console.log($A)'\n    rewrite: 'logger.info($A)'\n")
    )
    assert rules[0]["pattern"] == "console.log($A)"
    assert rules[0]["rewrite"] == "logger.info($A)"
