"""Integration: echter AnTT-LSP (``antt lsp``) ueber die code_intel-LSP-Bridge.

Voraussetzung: ``antt`` im PATH (~/.local/bin/antt, gebaut aus anthropics/rattle/antt)
und die AnTT-Stdbibliothek (ANTT_LIB, Default ~/dev/upstream/rattle/antt/lib).
Ohne antt werden die LSP-Tests uebersprungen; die CLI-Tests ebenso.

Festgehaltenes Serververhalten (gemessen 2026-12-21, antt 0.0.0, LSP-Handshake per Probe):

- ``antt lsp`` spricht LSP ueber stdio, was auch ``_LANGUAGE_SERVERS["antt"]``
  mit ``args=["lsp"]`` startet. Capabilities: definitionProvider, hoverProvider,
  documentFormattingProvider, semanticTokensProvider, textDocumentSync change=1 (full).
- **Kein Pull-Diagnostics**: kein diagnosticProvider; ``textDocument/diagnostic``
  antwortet -32601. Der Server **pusht** ``textDocument/publishDiagnostics`` nach
  didOpen/change — code_intel liest das aus dem Bridge-Cache
  (``LSPBridge.get_cached_diagnostics``, genutzt von ``code_lsp op=diagnostics``).
- Ohne auffindbare ``antt-project.json`` bzw. Library, die das Dokument haelt,
  pusht der Server eine Diagnostic ``code=NoModule`` mit der Meldung
  "``… has no project file, and antt checks a file only as a module of a library.``"
  (Scratch-Rezept des Servers: Datei ``Lib.antt`` nennen und neben ihr
  ``{"name": "scratch", "src": "."}`` ablegen).
- Ein File in einem Projekt: gute Datei -> Diagnostics ``[]``; ungebundener Name ->
  ``code=Scope``, severity 1, Meldung "``… is not in scope``".
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ANTT = shutil.which("antt")
ANTT_LIB = Path(os.environ.get("ANTT_LIB", "/home/jo/dev/upstream/rattle/antt/lib"))
FIXTURE_PROJECT = Path(__file__).parent / "fixtures" / "antt_project"
# Das Repo-Fixture bindet std relativ (../../../../../upstream/rattle/antt/lib);
# wenn der Upstream-Klon an diesem Layout fehlt (fremder Checkout/worktree),
# wird der CLI-Test uebersprungen statt mit NoModule zu scheitern.
FIXTURE_UPSTREAM_LIB = (FIXTURE_PROJECT / "../../../../../upstream/rattle/antt/lib").resolve()

pytestmark = pytest.mark.skipif(ANTT is None, reason="antt nicht installiert")

GOOD_SRC = "from std.Nat use ℕ, zero\n\ngood : ℕ\ngood = zero\n"
BAD_SRC = "from std.Nat use ℕ, zero\n\nbad : ℕ\nbad = undefiniert\n"
LIB_SRC = "mod Good\nmod Bad\n"


def _make_project(root: Path) -> tuple[Path, Path]:
    """Mini-AnTT-Library mit absolutem std-Mount (portabel fuer tmp_path)."""
    src = root / "src"
    src.mkdir(parents=True)
    (root / "antt-project.json").write_text(
        '{"name": "scratch", "mounts": {"std": "%s"}}' % ANTT_LIB.as_posix(),
        encoding="utf-8",
    )
    (src / "Lib.antt").write_text(LIB_SRC, encoding="utf-8")
    good = src / "Good.antt"
    bad = src / "Bad.antt"
    good.write_text(GOOD_SRC, encoding="utf-8")
    bad.write_text(BAD_SRC, encoding="utf-8")
    return good, bad


def _wait_for_diagnostics(bridge, path: str, timeout: float = 60.0):
    """Warte auf die Push-Notification (antt lsp pusht, statt Pull zu koennen)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cached = bridge.get_cached_diagnostics(path)
        if cached is not None:
            return cached
        time.sleep(0.05)
    return None


@pytest.mark.skipif(not FIXTURE_UPSTREAM_LIB.is_dir(), reason="Upstream-AnTT-Lib fuer Repo-Fixture fehlt")
def test_repo_fixture_project_cli_good_and_bad():
    """Fixture-Projekt im Repo: antt check accept=0, bad!=0 (echte Scope-Meldung)."""
    good = subprocess.run(
        [ANTT, "check", "src/Good.antt"], cwd=FIXTURE_PROJECT,
        capture_output=True, text=True, timeout=120,
    )
    assert good.returncode == 0, good.stdout + good.stderr
    assert "admitted" in (good.stdout + good.stderr)

    bad = subprocess.run(
        [ANTT, "check", "src/Bad.antt"], cwd=FIXTURE_PROJECT,
        capture_output=True, text=True, timeout=120,
    )
    assert bad.returncode != 0, bad.stdout + bad.stderr
    out = bad.stdout + bad.stderr
    assert "not in scope" in out and "undefiniert" in out


@pytest.mark.skipif(not ANTT_LIB.is_dir(), reason="AnTT-Stdbibliothek (ANTT_LIB) fehlt")
def test_antt_bridge_push_diagnostics(tmp_path):
    from code_intel.lsp.bridge.pool import get_lsp_manager

    good, bad = _make_project(tmp_path)
    manager = get_lsp_manager()
    bridge = manager.get_bridge("antt", str(bad))
    assert bridge is not None, "kein Bridge-Config fuer language_id antt"
    try:
        assert bridge.ensure_initialized(), "antt lsp Handshake fehlgeschlagen"

        bridge.open_document(str(bad))
        diags = _wait_for_diagnostics(bridge, str(bad))
        assert diags is not None, "antt lsp hat keine publishDiagnostics geliefert"
        assert any(
            d.get("severity") == 1 and "undefiniert" in d.get("message", "") and "not in scope" in d.get("message", "")
            for d in diags
        ), diags
        assert any(d.get("code") == "Scope" for d in diags), diags

        bridge.open_document(str(good))
        good_diags = _wait_for_diagnostics(bridge, str(good))
        assert good_diags is not None
        assert good_diags == [], good_diags
    finally:
        bridge.shutdown()


def test_antt_bridge_without_project_file(tmp_path):
    """Ohne antt-project.json: LSP startet, pusht aber NoModule-Diagnostic."""
    from code_intel.lsp.bridge.pool import get_lsp_manager

    loose = tmp_path / "x.antt"
    loose.write_text("x : Type 0\n", encoding="utf-8")
    manager = get_lsp_manager()
    bridge = manager.get_bridge("antt", str(loose))
    assert bridge is not None
    try:
        assert bridge.ensure_initialized()
        bridge.open_document(str(loose))
        diags = _wait_for_diagnostics(bridge, str(loose))
        assert diags, "erwartet NoModule-Diagnostic ohne Projektdatei, keine erhalten"
        assert any(d.get("code") == "NoModule" for d in diags), diags
        assert any("project file" in d.get("message", "") for d in diags), diags
    finally:
        bridge.shutdown()
