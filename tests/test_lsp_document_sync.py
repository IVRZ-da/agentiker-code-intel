"""Dokument-Sync der LSP-Bridge: didOpen, didChange, didClose.

Regression für Runde-6-Befund ae9010be: ``open_document`` sendete genau einmal
``textDocument/didOpen`` mit dem damaligen Dateiinhalt und kehrte bei jedem
weiteren Aufruf sofort zurück. ``textDocument/didChange`` existierte nirgends,
``close_document`` hatte keinen Aufrufer — der Server arbeitete nach jeder
Bearbeitung auf einem eingefrorenen Dateistand (falsche Zeilennummern,
veraltete Diagnostics, „0 locations" nach einem Rename).

Ohne den Fix schlagen ``test_changed_file_sends_did_change`` und die
Versions-Tests fehl: es kommt nie eine didChange-Notification an.
"""

from __future__ import annotations

import os

from code_intel.lsp_bridge import LSPBridge


def _make_bridge(language_id="python", root="/tmp") -> LSPBridge:
    """Bridge ohne echten Server-Prozess."""
    return LSPBridge(command="", args=[], root_uri=root, language_id=language_id)


def _record(bridge: LSPBridge) -> list:
    sent: list = []
    bridge._send_notification = lambda method, params: sent.append((method, params))
    return sent


def _touch(path, text: str, stamp_seed: int = 1) -> None:
    """Datei schreiben und mtime deterministisch verändern.

    ``write_text`` allein reicht nicht: bei schnellen Schreibvorgängen kann
    ``st_mtime_ns`` identisch bleiben und der Sync würde die Änderung zu Recht
    übersehen.
    """
    path.write_text(text, encoding="utf-8")
    os.utime(path, ns=(stamp_seed * 1_000_000_000, stamp_seed * 1_000_000_000))


def _methods(sent) -> list:
    return [m for m, _ in sent]


# =============================================================================
# didOpen
# =============================================================================


def test_first_open_sends_did_open_with_version_1(tmp_path):
    f = tmp_path / "a.py"
    _touch(f, "x = 1\n")
    bridge = _make_bridge()
    sent = _record(bridge)

    bridge.open_document(str(f))

    assert _methods(sent) == ["textDocument/didOpen"]
    doc = sent[0][1]["textDocument"]
    assert doc["version"] == 1
    assert doc["text"] == "x = 1\n"
    assert doc["languageId"] == "python"


# =============================================================================
# didChange — der eigentliche Fix
# =============================================================================


def test_changed_file_sends_did_change(tmp_path):
    f = tmp_path / "a.py"
    _touch(f, "x = 1\n", stamp_seed=1)
    bridge = _make_bridge()
    sent = _record(bridge)

    bridge.open_document(str(f))
    _touch(f, "x = 2\ny = 3\n", stamp_seed=2)
    bridge.open_document(str(f))

    assert _methods(sent) == ["textDocument/didOpen", "textDocument/didChange"]
    change = sent[1][1]
    assert change["textDocument"]["version"] == 2
    assert change["contentChanges"][0]["text"] == "x = 2\ny = 3\n"


def test_version_increases_on_every_change(tmp_path):
    f = tmp_path / "a.py"
    _touch(f, "v = 0\n", stamp_seed=1)
    bridge = _make_bridge()
    sent = _record(bridge)

    bridge.open_document(str(f))
    for version, seed in ((1, 2), (2, 3), (3, 4)):
        _touch(f, f"v = {version}\n", stamp_seed=seed)
        bridge.open_document(str(f))

    changes = [p for m, p in sent if m == "textDocument/didChange"]
    assert [c["textDocument"]["version"] for c in changes] == [2, 3, 4]


def test_unchanged_file_sends_nothing(tmp_path):
    """Zweiter Aufruf ohne Änderung: weder didOpen noch didChange."""
    f = tmp_path / "a.py"
    _touch(f, "x = 1\n")
    bridge = _make_bridge()
    sent = _record(bridge)

    bridge.open_document(str(f))
    bridge.open_document(str(f))
    bridge.open_document(str(f))

    assert _methods(sent) == ["textDocument/didOpen"]


def test_same_size_different_content_is_detected(tmp_path):
    """Gleiche Länge, anderer Inhalt — mtime+size müssen reichen, weil die
    Datei in der Praxis immer neu geschrieben wird."""
    f = tmp_path / "a.py"
    _touch(f, "aaa\n", stamp_seed=1)
    bridge = _make_bridge()
    sent = _record(bridge)

    bridge.open_document(str(f))
    _touch(f, "bbb\n", stamp_seed=2)
    bridge.open_document(str(f))

    assert _methods(sent) == ["textDocument/didOpen", "textDocument/didChange"]
    assert sent[1][1]["contentChanges"][0]["text"] == "bbb\n"


# =============================================================================
# Übergebener Text (Hash-Pfad)
# =============================================================================


def test_explicit_content_uses_content_hash(tmp_path):
    f = tmp_path / "a.py"
    _touch(f, "disk\n")
    bridge = _make_bridge()
    sent = _record(bridge)

    bridge.open_document(str(f), content="edited\n")
    bridge.open_document(str(f), content="edited\n")
    bridge.open_document(str(f), content="edited again\n")

    methods = _methods(sent)
    assert methods == [
        "textDocument/didOpen",
        "textDocument/didChange",
    ]
    assert sent[1][1]["contentChanges"][0]["text"] == "edited again\n"


# =============================================================================
# close / Fehlerpfad
# =============================================================================


def test_close_then_open_sends_did_open_again(tmp_path):
    f = tmp_path / "a.py"
    _touch(f, "x = 1\n")
    bridge = _make_bridge()
    sent = _record(bridge)

    bridge.open_document(str(f))
    bridge.close_document(str(f))
    bridge.open_document(str(f))

    assert _methods(sent) == [
        "textDocument/didOpen",
        "textDocument/didClose",
        "textDocument/didOpen",
    ]
    # nach dem Schließen beginnt die Version wieder bei 1
    assert sent[2][1]["textDocument"]["version"] == 1


def test_close_clears_version_and_stamp(tmp_path):
    f = tmp_path / "a.py"
    _touch(f, "x = 1\n")
    bridge = _make_bridge()
    _record(bridge)
    uri = f"file://{f}"

    bridge.open_document(str(f))
    assert uri in bridge._document_versions
    assert uri in bridge._document_stamps

    bridge.close_document(str(f))
    assert uri not in bridge._document_versions
    assert uri not in bridge._document_stamps


def test_missing_file_clears_tracking(tmp_path):
    bridge = _make_bridge()
    sent = _record(bridge)
    path = str(tmp_path / "gone.py")

    bridge.open_document(path)

    assert sent == []
    assert f"file://{path}" not in bridge._document_versions
    assert f"file://{path}" not in bridge._document_stamps


def test_reopened_after_file_deleted_and_recreated(tmp_path):
    """Datei verschwindet zwischen zwei Aufrufen: Zustand darf nicht hängen
    bleiben, der nächste Aufruf muss wieder didOpen senden."""
    f = tmp_path / "a.py"
    _touch(f, "x = 1\n")
    bridge = _make_bridge()
    sent = _record(bridge)

    bridge.open_document(str(f))
    f.unlink()
    bridge.open_document(str(f))  # OSError-Pfad räumt auf
    _touch(f, "z = 9\n", stamp_seed=5)
    bridge.open_document(str(f))

    assert _methods(sent) == ["textDocument/didOpen", "textDocument/didOpen"]
