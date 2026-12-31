"""t3 — Katalogtaugliche Tool-Beschreibungen (80-Zeichen-Regel + Override-Wiring).

Hermes' Katalogzeile kuerzt auf den ersten Satz (80 Zeichen); die BM25-Suche
sieht die volle Description. ``tools/catalog_texts.py`` haelt die Texte an EINER
Stelle und wird bei jeder Registrierung angewandt (Legacy- und Katalogpfad).
"""
from __future__ import annotations

import re

import pytest

from code_intel import _register_ast_tools, _register_bughunt, namespaces as ns
from code_intel.lsp.handlers import register_lsp_tools
from code_intel.tools.catalog_texts import CATALOG_TEXTS, apply_catalog_text

MAX_FIRST_SENTENCE = 80
MAX_DESCRIPTION = 260


def _first_sentence(text: str) -> str:
    t = " ".join(text.split())
    m = re.search(r"(?<!\be\.g)(?<!\bi\.e)(?<!\betc)[.!?](?=\s|$)", t)
    return t[: m.end()] if m else t


@pytest.fixture(scope="module")
def catalog():
    ns.reset_catalog()
    cat = ns.build_catalog(_register_ast_tools, register_lsp_tools, _register_bughunt)
    yield cat
    ns.reset_catalog()


def test_every_catalog_tool_has_catalog_text(catalog):
    missing = sorted(set(catalog) - set(CATALOG_TEXTS))
    assert missing == [], f"ohne Katalogtext: {missing}"


def test_no_orphan_catalog_texts(catalog):
    orphan = sorted(set(CATALOG_TEXTS) - set(catalog))
    assert orphan == [], f"Katalogtext ohne Tool: {orphan}"


def test_registration_uses_catalog_text(catalog):
    wrong = []
    for name in catalog:
        desc = (catalog[name].get("schema") or {}).get("description")
        if desc != CATALOG_TEXTS[name]:
            wrong.append(name)
    assert wrong == [], f"Registrierung ohne Override: {wrong}"


@pytest.mark.parametrize("name", sorted(CATALOG_TEXTS))
def test_first_sentence_fits_catalog_line(name):
    first = _first_sentence(CATALOG_TEXTS[name])
    assert len(first) <= MAX_FIRST_SENTENCE, f"{name}: {len(first)} > 80: {first!r}"
    assert "…" not in first and "..." not in first


@pytest.mark.parametrize("name", sorted(CATALOG_TEXTS))
def test_text_shape(name):
    text = CATALOG_TEXTS[name]
    assert text == text.strip()
    assert "  " not in text
    assert len(text) <= MAX_DESCRIPTION, f"{name}: {len(text)} Zeichen"
    assert re.search(r"[a-z]{3}", text)


EDIT_TOOLS = (
    "code_refactor", "code_batch_refactor", "code_rename", "code_replace_body",
    "code_insert_before", "code_insert_after", "code_move", "code_safe_delete",
    "code_format", "code_migration",
)


@pytest.mark.parametrize("name", EDIT_TOOLS)
def test_edit_tools_carry_a_usage_hint(name):
    """Input-Hinweis fuer Edit-Tools: dry_run=true + name_path stehen im Text."""
    assert "dry_run=true" in CATALOG_TEXTS[name]


def test_apply_catalog_text_is_pure():
    schema = {"name": "code_search", "description": "alt", "parameters": {}}
    out = apply_catalog_text(schema)
    assert out["description"] == CATALOG_TEXTS["code_search"]
    assert schema["description"] == "alt"
    fallback = {"name": "unbekannt", "description": "x"}
    assert apply_catalog_text(fallback)["description"] == "x"
    assert apply_catalog_text(None) is None
