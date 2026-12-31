"""Docs-Gewicht: skills/SKILL.md bleibt unter 20 KiB, Details leben in references/.

t6 (0.6.176): SKILL.md war auf 83.767 B angewachsen (1385 Zeilen) und wurde
auf den aktuellen Betriebskern reduziert; Patterns 1-41 und die Release-/
Vertrags-Kapitel stehen jetzt in skills/references/patterns-legacy.md und
skills/references/contracts-and-operations.md.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "SKILL.md"
REFS = ROOT / "skills" / "references"
MAX_BYTES = 20 * 1024


def test_skill_core_under_20kb():
    assert SKILL.is_file()
    size = SKILL.stat().st_size
    assert size <= MAX_BYTES, (
        f"skills/SKILL.md ist {size} B (Limit {MAX_BYTES}) — Details nach "
        "skills/references/ auslagern"
    )


def test_skill_links_point_to_existing_references():
    text = SKILL.read_text(encoding="utf-8")
    links = set(re.findall(r"`(references/[A-Za-z0-9_.\-/]+)`", text))
    links |= set(re.findall(r"\((references/[^)]+)\)", text))
    assert links, "SKILL.md verweist auf keine references-Dateien"
    missing = sorted(link for link in links if not (SKILL.parent / link).is_file())
    assert not missing, f"tote references-Links: {missing}"


def test_plugin_root_reference_links_resolve():
    text = SKILL.read_text(encoding="utf-8")
    assert "../references/standing-facts.md" in text
    links = set(re.findall(r"`(\.\./references/[A-Za-z0-9_.\-/]+)`", text))
    links.add("../references/standing-facts.md")
    missing = sorted(link for link in links if not (SKILL.parent / link).is_file())
    assert not missing, f"tote Plugin-Referenzen: {missing}"


def test_archived_and_core_references_exist():
    for name, minimum in (
        ("patterns-legacy.md", 20_000),
        ("contracts-and-operations.md", 20_000),
        ("tool-reference.md", 2_000),
        ("bughunt.md", 2_000),
    ):
        path = REFS / name
        assert path.is_file(), name
        assert path.stat().st_size >= minimum, f"{name}: {path.stat().st_size} B"


def test_skill_mentions_current_surface():
    text = SKILL.read_text(encoding="utf-8")
    for token in (
        "code_search", "code_symbols", "code_overview", "code_diagnostics",
        "CODE_INTEL_NAMESPACES", "CODE_INTEL_SESSION_OVERVIEW",
        "tool_search", "bughunt", "security_scan", "unused_finder",
    ):
        assert token in text, f"SKILL.md fehlt: {token}"
