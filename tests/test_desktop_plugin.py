"""Tests fuer desktop/plugin.js (Desktop-SDK-Haelfte des Plugins).

Der Desktop laedt die Datei unkompiliert (kein Build): erlaubte Importe sind nur
@hermes/plugin-sdk, react und react/jsx-runtime; UI als jsx()/jsxs()-Aufrufe.
Syntax-Check ueber `node --check` auf einer .mjs-Kopie (stdin prueft nicht).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
DESKTOP = PLUGIN_DIR / "desktop" / "plugin.js"
ALLOWED_IMPORTS = {
    "@hermes/plugin-sdk",
    "@hermes/plugin-sdk/status",
    "react",
    "react/jsx-runtime",
    "react/jsx-dev-runtime",
}


def _src() -> str:
    return DESKTOP.read_text(encoding="utf-8")


def test_desktop_plugin_datei_existiert():
    assert DESKTOP.is_file()


def test_default_export_id_und_register():
    src = _src()
    assert "export default" in src
    assert "id: PLUGIN_ID" in src
    assert "PLUGIN_ID = 'agentiker-code-intel'" in src
    assert "register(ctx)" in src


def test_importe_nur_erlaubte_module():
    src = _src()
    mods = re.findall(r"(?:from\s+|import\s*\()\s*['\"]([^'\"]+)['\"]", src)
    mods += re.findall(r"^\s*import\s+['\"]([^'\"]+)['\"]", src, re.M)
    assert mods, "keine Importe gefunden"
    assert set(mods) <= ALLOWED_IMPORTS
    assert "import(" not in src, "dynamischer Import gefunden"
    assert "import(`" not in src, "Template-Import gefunden"


def test_bereiche_routen_und_settings():
    src = _src()
    assert "ROUTES_AREA" in src
    assert "SIDEBAR_NAV_AREA" in src
    assert "registerSettingsPage" in src
    assert "typeof ctx.registerSettingsPage === 'function'" in src
    assert "typeof ctx.onDispose === 'function'" in src
    assert "codicon: 'pulse'" in src
    assert "label: 'Code Intel'" in src
    assert "'/code-intel'" in src
    assert "ctx.rest('/status')" in src
    assert "'/usage?days='" in src
    assert "ctx.rest('/health')" in src
    assert "ctx.rest('/events')" in src
    assert "ctx.rest('/settings', { method: 'PUT', body: { values: values } })" in src


def test_kein_jsx_und_kein_build():
    src = _src()
    assert not re.search(r"<[A-Za-z][A-Za-z0-9.]*[\s>]", src), "JSX-Syntax gefunden"
    assert not (PLUGIN_DIR / "desktop" / "dist").exists()


def test_node_syntax_check(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    copy = tmp_path / "plugin.mjs"
    copy.write_text(_src(), encoding="utf-8")
    proc = subprocess.run(["node", "--check", str(copy)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_projects_seite_und_nav():
    """t05: Route /projects + Nav 'Projekte' mit Liste/Detail aus der Dashboard-API."""
    src = _src()
    assert "function ProjectsPage({ ctx })" in src
    assert "ctx.rest('/projects')" in src
    assert "ctx.rest('/projects/' + encodeURIComponent(slug))" in src
    assert "data: { path: '/projects' }" in src
    assert "label: 'Projekte'" in src
    assert "codicon: 'repo'" in src
    assert "Lade Projekte" in src
    assert "Zurück zur Liste" in src
    assert "Keine Projekte registriert." in src
    assert "id: 'projects-page'" in src
    assert "id: 'projects-nav'" in src


def test_projects_schreib_ui():
    """t10: Anlegen-Formular, Aktiv setzen, Discovery-Liste, Cleanup-Vorschau."""
    src = _src()
    assert "title: 'Projekt anlegen'" in src
    assert "placeholder: 'Name'" in src
    assert "placeholder: 'Pfad (Ordner)'" in src
    assert "children: 'Anlegen'" in src
    assert "children: 'Aktiv setzen'" in src
    assert "encodeURIComponent(slug) + '/use', { method: 'POST' }" in src
    assert "ctx.rest('/projects', { method: 'POST', body: { name: name, path: formPath || undefined } })" in src
    assert "children: 'Discovery starten'" in src
    assert "ctx.rest('/projects/discover')" in src
    assert "children: 'Registrieren'" in src
    assert "children: 'Vorschau'" in src
    assert "ctx.rest('/projects/cleanup', { method: 'POST', body: {} })" in src
    assert "children: 'Wirklich löschen'" in src
    assert "ctx.rest('/projects/cleanup', { method: 'POST', body: { dry_run: false } })" in src
    assert "children: 'Fehler: ' + formError" in src


def test_projects_detail_listen():
    """t12: Detail zeigt Plaene und Bughunt-Sessions (Deckel 20)."""
    src = _src()
    assert "title: 'Pläne'" in src
    assert "title: 'Bughunt-Sessions'" in src
    assert "p.plans_detail" in src and "p.bughunt_detail" in src
    assert "(planDetail.items || []).slice(0, 20)" in src
    assert "(sessionDetail.items || []).slice(0, 20)" in src
    assert "children: 'Keine Pläne.'" in src
    assert "children: 'Keine Sessions.'" in src
