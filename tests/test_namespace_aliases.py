"""Deutsche Suchbegriffe: Zuordnung im System-Prompt statt in den Schemas.

Warum nicht in den Tool-Beschreibungen? Das Schema-Budget ist mit 4.898 von
4.900 Tokens exakt ausgeschoepft (``scripts/assert_audit.py --max-eager 4900
--max-tool-tokens code_edit=1000``). Ein deutscher Satz pro Dispatcher kostet
~50 Tokens und reisst das Gate — gemessen: 7 Zeilen = 5.244 Tokens.

Warum die Zuordnung ueberhaupt? ``tools.tool_search_catalog`` laesst ein
Dokument nur zu, wenn der *seltenste* Query-Token darin vorkommt
(``_gate_token``). Ein deutsches Wort, das in keiner Beschreibung steht, sperrt
die ganze Suche aus: 7 von 7 Anfragen -> 0 Treffer ("wer benutzt diese
funktion", "git blame zeile", "was bricht wenn ich das ändere").

Der Ausweg steht in der Steering-Sektion (System-Prompt, kein Schema-Budget):
deutsches Wort -> Dispatcher-Name. Danach sucht das Modell mit dem Namen, und
das trifft immer. Der Canary-Test unten haelt fest, ob Hermes die Ursache selbst
fixt — dann darf die Zeile wieder raus.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest


@pytest.fixture(scope="module", autouse=True)
def _dispatcher_surface():
    """t2 (0.6.176): Default ist die Einzel-Tool-Flaeche; diese Tests pruefen die
    Dispatcher-Flaeche -> Namespace-Modus an, Katalog-Cache davor/danach leer."""
    import os as _os

    import code_intel.namespaces as _ns

    _prev = _os.environ.get("CODE_INTEL_NAMESPACES")
    _os.environ["CODE_INTEL_NAMESPACES"] = "1"
    _ns.reset_catalog()
    yield
    _ns.reset_catalog()
    if _prev is None:
        _os.environ.pop("CODE_INTEL_NAMESPACES", None)
    else:
        _os.environ["CODE_INTEL_NAMESPACES"] = _prev


PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

# Deutsche Formulierung -> Dispatcher, die die Steering-Sektion nennen muss.
MAPPING = {
    "Referenzen": "code_lsp",
    "wer benutzt das": "code_lsp",
    "Diagnose": "code_lsp",
    "Auswirkung": "code_graph",
    "Aufrufer": "code_graph",
    "umbenennen": "code_edit",
    "blame": "code_git",
    "Pruefung": "code_review",
    "Metriken": "code_meta",
    "Uebersicht": "code_search",
}


class _FakeCtx:
    """Minimaler PluginContext: faengt die registrierte Sektion auf."""

    def __init__(self) -> None:
        self.sections: dict[str, str] = {}

    def register_system_prompt_section(self, section_id: str, text: str) -> None:
        self.sections[section_id] = text


@pytest.fixture(scope="module")
def plugin():
    return importlib.import_module("code_intel")


@pytest.fixture(scope="module")
def steering_text(plugin):
    ctx = _FakeCtx()
    plugin._register_steering_section(ctx)
    return "\n".join(ctx.sections.values())


@pytest.mark.parametrize("german,tool", sorted(MAPPING.items()))
def test_steering_maps_german_term_to_dispatcher(steering_text, german, tool):
    assert german in steering_text, f"{german!r} fehlt in der Steering-Sektion"
    assert tool in steering_text


def test_steering_says_search_by_dispatcher_name(steering_text):
    """Ohne diesen Satz sucht das Modell weiter auf Deutsch und findet nichts.

    0.6.154: tool_search indexiert nur die englischen Tool-Beschreibungen —
    der Hinweis nennt jetzt die englischen Tool-/Op-Namen (z. B. code_graph
    callers), nicht nur den Dispatcher-Namen.
    """
    assert "tool_search" in steering_text
    assert "englische Tool-/Op-Namen" in steering_text


def test_steering_keeps_the_english_core_rules(steering_text):
    for needle in ("code_search op=overview", "code_lsp", "code_graph", "code_edit"):
        assert needle in steering_text


# ---------------------------------------------------------------------------
# Canary: solange der Host deutsche Anfragen nicht aufloest, bleibt die
# Zuordnung noetig. Fix Hermes das (Stoppwoerter/Mehrsprachigkeit), faellt
# dieser Test und die Steering-Zeile darf schrumpfen.
# ---------------------------------------------------------------------------
_CANDIDATES = [
    os.environ.get("HERMES_SOURCE", ""),
    str(Path.home() / ".hermes" / "hermes-agent"),
    "/opt/hermes-agent",
]


def _load_host_catalog_module():
    for root in _CANDIDATES:
        if not root:
            continue
        target = Path(root) / "tools" / "tool_search_catalog.py"
        if not target.is_file():
            continue
        try:
            import snowballstemmer  # noqa: F401 — Host-Abhaengigkeit
        except ImportError:
            pytest.skip("snowballstemmer fehlt — Host-Katalog nicht ladbar")
        spec = importlib.util.spec_from_file_location("_host_tsc", target)
        assert spec is not None and spec.loader is not None, target
        module = importlib.util.module_from_spec(spec)
        sys.modules["_host_tsc"] = module
        spec.loader.exec_module(module)
        return module
    pytest.skip("Host-Quellbaum (tools/tool_search_catalog.py) nicht gefunden")


@pytest.fixture(scope="module")
def host_catalog():
    module = _load_host_catalog_module()
    from code_intel.namespaces import GROUPS

    defs = [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": cfg["description"],
                "parameters": {"type": "object", "properties": {"op": {}, "path": {}}},
            },
        }
        for name, cfg in GROUPS.items()
    ]
    return module.build_catalog(defs), module.search_catalog


def test_english_queries_still_hit(host_catalog):
    cat, search = host_catalog
    for query, expected in (
        ("references definition hover", "code_lsp"),
        ("git blame", "code_git"),
        ("impact callers", "code_graph"),
    ):
        hits = [e.name for e in search(cat, query, limit=3)]
        assert expected in hits, f"{query!r} -> {hits}"


def test_german_natural_query_is_still_host_limited(host_catalog):
    """Canary: trifft das hier ploetzlich zu, ist die Steering-Zeile obsolet."""
    cat, search = host_catalog
    hits = [e.name for e in search(cat, "wer benutzt diese funktion", limit=3)]
    assert hits == [], (
        "tool_search loest deutsche Anfragen jetzt selbst auf — die "
        "Deutsch-Zeile in der Steering-Sektion kann entfernt werden."
    )
