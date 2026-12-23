"""Der Ausgabe-Modus darf nicht zwischen Tests lecken (Befund 9f9e0795).

Ursprünglich war ``reset_output_mode`` im conftest-Mock ein No-Op und der Modus
ein globales Modulattribut: Ein Test, der ``format="json"`` benutzte, ließ
``json`` für den Rest des Prozesses stehen. Sichtbar wurde das nur im
Gesamtlauf (2 failed), nie isoliert — und wanderte so unentdeckt weiter.

Diese Datei prüft die zweite Verteidigungslinie: die autouse-Fixture setzt den
Modus vor JEDEM Test zurück. Die erste Linie (Token-Reset im Handler) kann nur
greifen, wenn der Aufruf durch ``_make_handler`` geht.
"""

from __future__ import annotations


def test_this_test_poisons_the_mode():
    """Setzt den Modus absichtlich und räumt NICHT auf."""
    from code_intel._fmt import set_output_mode

    set_output_mode("json")
    from code_intel._fmt import output_mode

    assert output_mode() == "json"


def test_next_test_starts_in_panel_mode():
    """Ohne autouse-Reset wäre hier noch 'json' aktiv."""
    from code_intel._fmt import output_mode

    assert output_mode() == "panel"


def test_direct_set_and_reset_works():
    """Der Token-Reset des Mocks muss den echten ContextVar zurücksetzen."""
    from code_intel._fmt import output_mode, reset_output_mode, set_output_mode

    token = set_output_mode("json")
    assert output_mode() == "json"
    reset_output_mode(token)
    assert output_mode() == "panel"


def test_reset_without_token_is_harmless():
    from code_intel._fmt import reset_output_mode

    reset_output_mode()  # darf nicht werfen


def test_plugin_data_dirs_are_isolated_from_prod_home():
    """m2: Tests duerfen nie unter ~/.hermes/plugin-data schreiben.

    Vorher landeten 236 Callgraph-Fixture-DBs, Test-Graphen und ein
    21-MB-Suchindex im Produktiv-Datenverzeichnis des Hosts.
    """
    import os
    from pathlib import Path

    from code_intel import _paths
    from code_intel._call_graph import call_graph_db_path
    from code_intel.tools import knowledge_graph, search_index

    home = Path(os.environ["HERMES_HOME"]).resolve()
    prod = (Path.home() / ".hermes").resolve()
    assert home != prod
    assert home != (prod / "plugin-data")

    for sub in ("cache", "code_graph"):
        assert _paths.plugin_data_dir(sub).resolve().is_relative_to(home)
    assert _paths.plugin_data_dir().resolve() != prod / "plugin-data" / "agentiker-code-intel"

    for env_key in ("CODE_INTEL_CALLGRAPH_DIR", "CODE_INTEL_SEARCH_DIR"):
        assert Path(os.environ[env_key]).resolve().is_relative_to(home)

    probe = "/tmp/code-intel-m2-probe"
    assert Path(call_graph_db_path(probe)).resolve().is_relative_to(home)
    assert Path(knowledge_graph._default_cache_path(probe)).resolve().is_relative_to(home)
    assert search_index._db_path(Path(probe)).resolve().is_relative_to(home)
    for p in (
        Path(call_graph_db_path(probe)).resolve(),
        Path(knowledge_graph._default_cache_path(probe)).resolve(),
        search_index._db_path(Path(probe)).resolve(),
    ):
        assert not p.is_relative_to(prod / "plugin-data" / "agentiker-code-intel"), p


def test_explicit_test_env_override_still_wins(monkeypatch, tmp_path):
    """Testeigene monkeypatch-Overrides behalten Vorrang (bestehende Fixtures)."""
    from code_intel import _paths

    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "eigenes-home"))
    assert _paths.plugin_data_dir().resolve() == (
        tmp_path / "eigenes-home" / "plugin-data" / "agentiker-code-intel"
    ).resolve()
