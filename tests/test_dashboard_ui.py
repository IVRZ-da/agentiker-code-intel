"""Smoke-Test fuer dashboard/app.js und dashboard/manifest.json.

Prueft ohne Browser: IIFE laeuft unter einem Stub-SDK, registriert sich unter
"agentiker-code-intel", und die Komponente rendert einen Baum (Lade-Zustand).
Node muss vorhanden sein (auf dem Host ja; sonst skip).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

APP_JS = PLUGIN_DIR / "dashboard" / "app.js"
MANIFEST = PLUGIN_DIR / "dashboard" / "manifest.json"

NODE_SCRIPT = r"""
const fs = require("fs");
const path = process.env.CI_APP_JS;
let registered = null;
const h = (type, props, ...children) => ({ type, props, children });
const noop = () => {};
const realSetTimeout = setTimeout;
global.setTimeout = () => 0;
const appended = [];
global.document = {
  currentScript: null,
  body: { appendChild: (el) => appended.push(el) },
  createElement: (tag) => ({ tag: tag, style: {}, attrs: {},
    setAttribute: function (k, v) { this.attrs[k] = v; }, textContent: "" }),
};
if (process.env.CI_NOSDK === "1") {
  global.window = {};
  eval(fs.readFileSync(path, "utf8"));
  realSetTimeout(() => {
    process.stdout.write(JSON.stringify({ ok: true, nosdk: appended.map((el) => el.textContent),
      text: [], buttons: [], inputs: [], selects: [], calls: [], clickError: "", after: null }));
  }, 5);
} else {
  const META = (value, extra) => Object.assign(
    { value: value, source: "config", type: "bool", live: true, label: "", description: "", env: "", choices: [] },
    extra || {}
  );
  const eager = process.env.CI_EAGER || "code_search,code_lsp";
  const SETTINGS = {
    grep_guard: META(process.env.CI_MASTER === "off" ? false : true, { label: "LABEL_grep_guard", description: "d1" }),
    read_file_guard: META(true, { label: "LABEL_read_file_guard", description: "d2" }),
    search_files_guard: META(false, { label: "LABEL_search_files_guard", description: "d3" }),
    policy_enforce: META(true, { label: "LABEL_policy_enforce", description: "d4" }),
    transform_enabled: META(true, { label: "LABEL_transform_enabled", description: "d5" }),
    eager_tools: META(eager, { type: "str", live: false, label: "LABEL_eager_tools", description: "d6" }),
    ticket_ttl_min: META("45", { type: "str", label: "LABEL_ticket_ttl_min", description: "d7" }),
    log_level: META("WARNING", { type: "str", live: false, label: "LABEL_log_level", description: "d8",
      choices: ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] }),
    backup_dir: META("", { type: "str", label: "LABEL_backup_dir", description: "d9" }),
  };
  const envKeys = (process.env.CI_ENV || "").split(",").filter(Boolean);
  for (const k of envKeys) { if (SETTINGS[k]) SETTINGS[k].source = "env"; }
  const STATUS = {
    version: "0.0.0",
    settings: SETTINGS,
    readonly: { namespaces: true, tool_profile: "all" },
    usage: { available: true, days: 7, calls: 1, guard_served: 2, errors: 0, top_tools: { code_search: 1 } },
    now: 0,
  };
  const store = [];
  let hookIndex = 0;
  const useState = (init) => {
    const i = hookIndex++;
    if (process.env.CI_THROW === "1" && i === 0) throw new Error("kaputt");
    if (process.env.CI_THROW === "empty" && i === 0) throw "";
    if (store.length <= i) store.push(i === 0 ? STATUS : init);
    return [store[i], (v) => { store[i] = (typeof v === "function") ? v(store[i]) : v; }];
  };
  function Component(props) { this.props = props || {}; this.state = {}; }
  Component.prototype.setState = function (s) { this.state = Object.assign({}, this.state, s); };
  const calls = [];
  const Button = function Button() { return null; };
  const Input = function Input() { return null; };
  const Select = function Select() { return null; };
  const components = new Proxy({ Button: Button, Input: Input, Select: Select },
    { get: (t, k) => t[k] || function () { return null; } });
  global.window = {
    __HERMES_PLUGIN_SDK__: {
      React: { createElement: h, Component: Component },
      hooks: { useState: useState, useEffect: noop, useCallback: (fn) => fn },
      components: components,
      fetchJSON: (url, opts) => {
        calls.push({ url: url, method: (opts || {}).method || "GET", body: (opts || {}).body || "" });
        return Promise.resolve(STATUS);
      },
    },
    __HERMES_PLUGINS__: { register: (name, comp) => { registered = { name, comp }; } },
  };
  eval(fs.readFileSync(path, "utf8"));
  if (!registered) throw new Error("kein register()");
  if (registered.name !== "agentiker-code-intel") throw new Error("falscher Name: " + registered.name);
  let buttons = [];
  let inputs = [];
  let selects = [];
  let rowLabel = "";
  let wrapperTitle = "";
  function render(node) {
    if (node == null || node === false || node === true) return [];
    if (typeof node === "string" || typeof node === "number") return [String(node)];
    if (Array.isArray(node)) {
      let out = [];
      for (const n of node) out = out.concat(render(n));
      return out;
    }
    if (typeof node === "object") {
      let out = [];
      const p = node.props || {};
      if (node.type === "div" && typeof p.className === "string" && p.className.indexOf("grid grid-cols-2") >= 0) rowLabel = "";
      if (node.type === "div" && typeof p.title === "string") wrapperTitle = p.title;
      if (node.type === "span" && p.className === "text-sm") {
        const lab = (node.children || []).filter((c) => typeof c === "string").join("");
        if (lab) rowLabel = lab;
      }
      if (node.type === Button) {
        const label = (node.children || []).filter((c) => typeof c === "string").join("");
        buttons.push({ label: label, row: rowLabel, disabled: !!p.disabled, title: String(p.title || ""), onClick: p.onClick });
      }
      if (node.type === Input) {
        inputs.push({ value: String(p.value == null ? "" : p.value), row: rowLabel, disabled: !!p.disabled, title: String(p.title || "") });
      }
      if (node.type === Select) {
        selects.push({ value: String(p.value || ""), row: rowLabel, disabled: !!p.disabled,
          wrapperTitle: wrapperTitle, options: (node.children || []).flatMap((c) => render(c)) });
      }
      if (typeof node.type === "function" && node.type !== Button && node.type !== Input && node.type !== Select) {
        out = out.concat(render(node.type(Object.assign({}, p, { children: node.children }))));
      }
      out = out.concat(render(node.children || []));
      return out;
    }
    return [];
  }
  function scan() {
    buttons = [];
    inputs = [];
    selects = [];
    rowLabel = "";
    wrapperTitle = "";
    hookIndex = 0;
    const comp = registered.comp;
    const isClass = typeof comp === "function" && comp.prototype && typeof comp.prototype.render === "function";
    const inst = isClass ? new comp({}) : null;
    let text;
    try {
      const tree = isClass ? inst.render() : comp();
      if (!tree || typeof tree !== "object") throw new Error("kein Baum");
      text = render(tree);
    } catch (e) {
      if (!isClass || typeof comp.getDerivedStateFromError !== "function") throw e;
      buttons = [];
      inputs = [];
      selects = [];
      rowLabel = "";
      wrapperTitle = "";
      hookIndex = 0;
      inst.state = comp.getDerivedStateFromError(e);
      text = render(inst.render());
    }
    return { text: text, buttons: buttons.map((b) => ({ label: b.label, row: b.row, disabled: b.disabled, title: b.title })),
      inputs: inputs, selects: selects, handlers: buttons };
  }
  const first = scan();
  const spec = process.env.CI_CLICK || "bughunt";
  let target = null;
  if (spec.indexOf("row:") === 0) {
    const r = spec.slice(4);
    target = first.handlers.find((b) => b.row === r && b.label !== "Aktualisieren" && b.label !== "Neu laden");
  } else {
    target = first.handlers.find((b) => b.label === spec);
  }
  let clickError = "";
  let after = null;
  if (target && typeof target.onClick === "function") {
    try { target.onClick(); } catch (e) { clickError = String(e && e.message ? e.message : e); }
  }
  Promise.resolve().then(() => Promise.resolve()).then(() => Promise.resolve())
    .then(() => Promise.resolve()).then(() => Promise.resolve())
    .then(() => {
      if (target && typeof target.onClick === "function") {
        const second = scan();
        after = { text: second.text, buttons: second.buttons, inputs: second.inputs, selects: second.selects };
      }
      realSetTimeout(() => {
        process.stdout.write(JSON.stringify({
          name: registered.name,
          ok: true,
          text: first.text,
          buttons: first.buttons,
          inputs: first.inputs,
          selects: first.selects,
          calls: calls,
          clickError: clickError,
          after: after,
        }));
      }, 5);
    });
}
"""


def test_manifest_fields():
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert data["name"] == "agentiker-code-intel"  # muss in plugins.enabled stehen (API-Gate)
    assert data["entry"] == "app.js"
    assert data["api"] == "plugin_api.py"
    assert data["tab"]["path"] == "/code-intel"
    assert data["version"] == (PLUGIN_DIR / "VERSION").read_text(encoding="utf-8").strip()
    assert (PLUGIN_DIR / "dashboard" / data["entry"]).is_file()
    assert (PLUGIN_DIR / "dashboard" / data["api"]).is_file()
    # Kein dist/: plugin-deploy schliesst "dist" beim Staging aus
    assert "dist" not in data["entry"].split("/")


def test_app_js_registers_and_renders_with_stub_sdk():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    done = subprocess.run(["node", "--check", str(APP_JS)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    data = _run_stub(CI_EAGER="code_search,code_lsp")
    assert data["name"] == "agentiker-code-intel"
    assert data["ok"] is True
    text = "\n".join(data["text"])
    for key in ("grep_guard", "read_file_guard", "search_files_guard", "policy_enforce",
                "transform_enabled", "eager_tools", "ticket_ttl_min", "log_level", "backup_dir"):
        assert "LABEL_" + key in text, f"Setting fehlt in der UI: {key}"
    assert "Neustart nötig" in text
    assert "wirkt sofort" in text
    assert "8 Dispatcher (Namespaces)" in text
    assert "45" in text  # ticket_ttl_min in der Status-Karte
    labels = [b["label"] for b in data["buttons"]]
    for name in ("code_search", "code_lsp", "code_graph", "code_edit",
                 "code_review", "code_git", "code_meta", "bughunt"):
        assert name in labels, f"Dispatcher-Button fehlt: {name}"
    assert data["clickError"] == ""
    puts = [c for c in data["calls"] if c["method"] == "PUT"]
    assert len(puts) == 1
    assert puts[0]["url"] == "/api/plugins/agentiker-code-intel/settings"
    body = json.loads(puts[0]["body"])
    assert body["values"]["eager_tools"] == "code_search,code_lsp,bughunt"


def _run_stub(**extra_env):
    env = {**os.environ, "CI_APP_JS": str(APP_JS), **extra_env}
    run = subprocess.run(["node", "-e", NODE_SCRIPT], capture_output=True, text=True, env=env)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_eager_tools_letzter_dispatcher_bleibt_eager():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_EAGER="code_search")
    by_label = {b["label"]: b for b in data["buttons"]}
    assert by_label["code_search"]["disabled"] is True
    assert "mindestens ein Dispatcher bleibt eager" in by_label["code_search"]["title"]
    assert by_label["bughunt"]["disabled"] is False


def test_env_quelle_deaktiviert_schalter():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_ENV="read_file_guard,ticket_ttl_min,log_level,eager_tools")
    text = "\n".join(data["text"])
    assert text.count("env gewinnt") >= 4
    env_buttons = [b for b in data["buttons"] if "env gewinnt" in b["title"]]
    assert len(env_buttons) >= 2
    assert all(b["disabled"] for b in env_buttons)
    eager_buttons = [b for b in data["buttons"] if b["row"] == "LABEL_eager_tools"]
    assert eager_buttons
    assert all(b["disabled"] for b in eager_buttons)
    assert all("env gewinnt" in b["title"] for b in eager_buttons)


def test_master_aus_markiert_abhaengige_guards():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_MASTER="off")
    text = "\n".join(data["text"])
    assert "durch Master aus" in text
    rows = {b["row"]: b for b in data["buttons"]}
    rf = rows["LABEL_read_file_guard"]
    assert rf["label"] == "AUS"
    assert rf["disabled"] is True
    assert "durch Master aus" in rf["title"]
    sf = rows["LABEL_search_files_guard"]
    assert sf["label"] == "AUS"
    assert sf["disabled"] is True
    assert "durch Master aus" in sf["title"]
    gg = rows["LABEL_grep_guard"]
    assert gg["label"] == "AUS"
    assert gg["disabled"] is False
    assert gg["title"] == "Klick: einschalten"
    pe = rows["LABEL_policy_enforce"]
    assert pe["label"] == "AN"
    assert pe["disabled"] is False
    assert pe["title"] == "Klick: ausschalten"


def test_master_an_kein_master_hinweis():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub()
    text = "\n".join(data["text"])
    assert "durch Master aus" not in text
    rows = {b["row"]: b for b in data["buttons"]}
    rf = rows["LABEL_read_file_guard"]
    assert rf["label"] == "AN"
    assert rf["disabled"] is False
    assert rf["title"] == "Klick: ausschalten"
    sf = rows["LABEL_search_files_guard"]
    assert sf["label"] == "AUS"
    assert sf["disabled"] is False
    assert sf["title"] == "Klick: einschalten"


def test_letzter_dispatcher_klick_erzeugt_keinen_put():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_EAGER="code_search", CI_CLICK="code_search")
    puts = [c for c in data["calls"] if c["method"] == "PUT"]
    assert puts == []
    assert data["clickError"] == ""


def test_textrow_speichern_nur_wenn_dirty():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub()
    rows = {b["row"]: b for b in data["buttons"]}
    # draft im Stub = {} -> ticket_ttl leer (required) und backup_dir leer == stored '' (nicht dirty)
    assert rows["LABEL_ticket_ttl_min"]["disabled"] is True
    assert rows["LABEL_backup_dir"]["disabled"] is True


def test_log_level_env_deaktiviert_select():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_ENV="log_level")
    assert data["selects"]
    sel = data["selects"][0]
    assert sel["disabled"] is True
    assert sel["wrapperTitle"] == "env gewinnt — Änderung wirkt nicht"
    log_inputs = [i for i in data["inputs"] if i["row"] == "LABEL_log_level"]
    assert log_inputs == []


def test_master_aus_mit_bestaetigung():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_CLICK="row:LABEL_grep_guard")
    puts = [c for c in data["calls"] if c["method"] == "PUT"]
    assert puts == []
    assert data["after"] is not None
    after_text = "\n".join(data["after"]["text"])
    assert "grep_guard wirklich ausschalten?" in after_text
    labels = [b["label"] for b in data["after"]["buttons"]]
    assert "Ja, ausschalten" in labels
    assert "Abbrechen" in labels


def test_keine_ascii_umlaute_in_ui_strings():
    content = APP_JS.read_text(encoding="utf-8")
    assert "ungueltig" not in content
    assert "noetig" not in content
    assert "verfuegbar" not in content


def test_error_boundary_faengt_render_fehler():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_THROW="1")
    text = "\n".join(data["text"])
    assert "beim Anzeigen auf einen Fehler gestoßen" in text
    assert "kaputt" in text
    assert "Seite neu laden" in text


def test_error_boundary_faengt_falsy_wurf():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_THROW="empty")
    text = "\n".join(data["text"])
    assert "beim Anzeigen auf einen Fehler gestoßen" in text
    assert "unbekannt" in text

def test_ohne_sdk_hinweis_statt_weissem_tab():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_NOSDK="1")
    joined = "\n".join(data.get("nosdk") or [])
    assert "Dashboard-SDK ist nicht geladen" in joined
    assert "F5" in joined
