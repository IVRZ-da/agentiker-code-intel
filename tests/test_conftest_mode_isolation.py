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
