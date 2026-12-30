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
const intervals = [];
global.setInterval = (fn, ms) => { intervals.push(ms); return intervals.length; };
global.clearInterval = (id) => { intervals.push("clear"); };
const docListeners = {};
const appended = [];
global.document = {
  visibilityState: process.env.CI_HIDDEN === "1" ? "hidden" : "visible",
  currentScript: null,
  body: { appendChild: (el) => appended.push(el) },
  createElement: (tag) => ({ tag: tag, style: {}, attrs: {},
    setAttribute: function (k, v) { this.attrs[k] = v; }, textContent: "" }),
  addEventListener: (name, fn) => { (docListeners[name] = docListeners[name] || []).push(fn); },
  removeEventListener: (name, fn) => {
    const arr = docListeners[name] || [];
    const i = arr.indexOf(fn);
    if (i >= 0) arr.splice(i, 1);
  },
};
if (process.env.CI_NOSDK === "1") {
  global.window = {};
  eval(fs.readFileSync(path, "utf8"));
  realSetTimeout(() => {
    process.stdout.write(JSON.stringify({ ok: true, nosdk: appended.map((el) => el.textContent),
      text: [], buttons: [], inputs: [], selects: [], tabs: [], bars: [], calls: [], clickError: "",
      after: null, intervals: intervals }));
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
  function makeUsage(n) {
    const per_day = [];
    for (let i = 0; i < n; i++) {
      per_day.push({ date: "2026-12-" + String(i + 1).padStart(2, "0"), calls: i + 1, errors: 0, guard: 0 });
    }
    return {
      available: process.env.CI_USAGE_OFF === "1" ? false : true, days: n, now: 0, calls: 10, errors: 2, error_rate: 0.2, guard_served: 3, sessions: 2,
      by_tool: { code_search: 8, code_lsp: 2 }, by_op: { search: 6, overview: 2, references: 2 },
      guard_by_tool: { code_search: 3 },
      errors_by_tool_op: [{ tool: "code_lsp", op: "references", count: 2 }],
      per_day: per_day, top_tools: { code_search: 8, code_lsp: 2 },
    };
  }
  function makeHealth() {
    if (process.env.CI_HEALTH_OFF === "1") {
      return { available: true,
        index: { available: false, root: "/x", dirs: {}, total_files: 0, total_bytes: 0 },
        lsp: { available: false, servers: [], active: 0, reason: "kaputt" },
        tickets: { available: false, reason: "kein bughunt/sessions-Verzeichnis" },
        restart: { available: false, restart_pending: null, reason: "systemctl lieferte keine Startzeit" },
        logs: { path: "/home/jo/.hermes/logs/agent.log", exists: false,
          hint: "journalctl --user -u hermes-gateway -n 200" } };
    }
    const pending = process.env.CI_RESTART_OFF === "1" ? false : true;
    return {
      available: true,
      index: { available: true, root: "/data", dirs: {
        callgraph: { exists: true, files: 12, bytes: 24117248, newest_mtime: "2026-12-30T10:00:00+00:00" },
        search: { exists: true, files: 4, bytes: 37748736, newest_mtime: "2026-12-30T09:00:00+00:00" },
        code_graph: { exists: true, files: 60, bytes: 1887436, newest_mtime: null },
        cache: { exists: true, files: 4, bytes: 17825792, newest_mtime: "2026-12-30T08:00:00+00:00" },
      }, total_files: 80, total_bytes: 81579212 },
      lsp: { available: true, active: 2, servers: [
        { command: "pylsp", installed: true, running: 2 },
        { command: "typescript-language-server", installed: true, running: 0 },
        { command: "rust-analyzer", installed: false, running: 0 },
      ] },
      tickets: { available: true, sessions: 101, open_sessions: 56, findings: 11288, open_findings: 504 },
      restart: { available: true, restart_pending: pending,
        gateway_started: "2026-12-30T14:21:39+00:00", plugin_newest: "2026-12-30T16:29:00+00:00",
        newest_file: "hooks.py", reason: null },
      logs: { path: "/home/jo/.hermes/logs/agent.log", exists: true,
        hint: "journalctl --user -u hermes-gateway -n 200" },
    };
  }
  const store = [];
  let hookIndex = 0;
  let pendingEffects = [];
  let effectPrev = [];
  const cbStore = [];
  let cbIndex = 0;
  const cleanups = [];
  const useCallback = (fn, deps) => {
    const idx = cbIndex++;
    const prev = cbStore[idx];
    if (prev && deps && prev.deps && deps.length === prev.deps.length
        && deps.every((d, i) => d === prev.deps[i])) {
      return prev.fn;
    }
    cbStore[idx] = { fn: fn, deps: deps ? deps.slice() : null };
    return fn;
  };
  const runEffects = () => {
    for (const e of pendingEffects) {
      const prev = effectPrev[e.idx];
      const changed = !prev || !e.deps || !prev.deps || e.deps.length !== prev.deps.length
        || e.deps.some((d, j) => d !== prev.deps[j]);
      if (!changed) continue;
      effectPrev[e.idx] = { deps: e.deps ? e.deps.slice() : null };
      try {
        const c = e.fn();
        if (typeof c === "function") cleanups.push(c);
      } catch (err) { /* Effekt-Fehler nicht testrelevant */ }
    }
  };
  const useState = (init) => {
    const i = hookIndex++;
    if (process.env.CI_THROW === "1" && i === 0) throw new Error("kaputt");
    if (process.env.CI_THROW === "empty" && i === 0) throw "";
    if (store.length <= i) store.push(i === 0 ? STATUS : init);
    return [store[i], (v) => { store[i] = (typeof v === "function") ? v(store[i]) : v; }];
  };
  const useEffect = (fn, deps) => {
    pendingEffects.push({ fn: fn, deps: deps || null, idx: pendingEffects.length });
  };
  function Component(props) { this.props = props || {}; this.state = {}; }
  Component.prototype.setState = function (s) { this.state = Object.assign({}, this.state, s); };
  const calls = [];
  const Button = function Button() { return null; };
  const Input = function Input() { return null; };
  const Select = function Select() { return null; };
  const Tabs = function Tabs() { return null; };
  const TabsList = function TabsList() { return null; };
  const TabsTrigger = function TabsTrigger() { return null; };
  const components = new Proxy(
    { Button: Button, Input: Input, Select: Select, Tabs: Tabs, TabsList: TabsList, TabsTrigger: TabsTrigger },
    { get: (t, k) => t[k] || function () { return null; } });
  global.window = {
    __HERMES_PLUGIN_SDK__: {
      React: { createElement: h, Component: Component },
      hooks: { useState: useState, useEffect: useEffect, useCallback: useCallback },
      components: components,
      utils: { isoTimeAgo: function () { return "vor 3 M"; } },
      fetchJSON: (url, opts) => {
        calls.push({ url: url, method: (opts || {}).method || "GET", body: (opts || {}).body || "" });
        if (String(url).indexOf("/usage") >= 0) {
          const m = /days=(\d+)/.exec(String(url));
          return Promise.resolve(makeUsage(m ? parseInt(m[1], 10) : 7));
        }
        if (String(url).indexOf("/health") >= 0) {
          if (process.env.CI_HEALTH_ERR === "1") return Promise.reject(new Error("health kaputt"));
          return Promise.resolve(makeHealth());
        }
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
  let tabs = [];
  let bars = [];
  let rowLabel = "";
  let wrapperTitle = "";
  let tabsActive = null;
  let panes = [];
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
      if (node.type === "div" && typeof p.className === "string"
          && (p.className.indexOf("grid grid-cols-2") >= 0 || p.className === "flex gap-1")) rowLabel = "";
      if (node.type === "div" && typeof p.title === "string") {
        wrapperTitle = p.title;
        if (p.title.indexOf("Aufrufe") >= 0) bars.push(p.title);
      }
      if (node.type === "span" && p.className === "text-sm") {
        const lab = (node.children || []).filter((c) => typeof c === "string").join("");
        if (lab) rowLabel = lab;
      }
      if (node.type === Tabs) {
        if (tabsActive === null) tabsActive = String(p.defaultValue || "");
        let fn = null;
        for (const c of (node.children || [])) if (typeof c === "function") fn = c;
        if (fn) out = out.concat(render(fn(tabsActive, (v) => { tabsActive = v; })));
        return out;
      }
      if (node.type === TabsTrigger) {
        const lab = (node.children || []).filter((c) => typeof c === "string").join("");
        tabs.push({ label: lab, value: String(p.value || ""), active: !!p.active, onClick: p.onClick });
        out = out.concat(render(node.children || []));
        return out;
      }
      if (node.type === "div" && p["data-tab"]) panes.push({ name: String(p["data-tab"]), className: String(p.className || "") });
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
      if (typeof node.type === "function" && node.type !== Button && node.type !== Input
          && node.type !== Select && node.type !== Tabs && node.type !== TabsList && node.type !== TabsTrigger) {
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
    tabs = [];
    bars = [];
    panes = [];
    rowLabel = "";
    wrapperTitle = "";
    hookIndex = 0;
    pendingEffects = [];
    cbIndex = 0;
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
      tabs = [];
      bars = [];
      panes = [];
      rowLabel = "";
      wrapperTitle = "";
      hookIndex = 0;
      inst.state = comp.getDerivedStateFromError(e);
      text = render(inst.render());
    }
    return {
      text: text,
      buttons: buttons.map((b) => ({ label: b.label, row: b.row, disabled: b.disabled, title: b.title })),
      inputs: inputs, selects: selects,
      tabs: tabs.map((t) => ({ label: t.label, value: t.value, active: t.active })),
      bars: bars.slice(),
      panes: panes.slice(),
      handlers: buttons, tabHandlers: tabs,
    };
  }
  function flush() {
    return Promise.resolve().then(() => Promise.resolve()).then(() => Promise.resolve())
      .then(() => Promise.resolve()).then(() => Promise.resolve()).then(() => Promise.resolve());
  }
  const first = scan();
  const beforeText = first.text;
  // Mount-Effekte (load/loadUsage/Auto-Refresh) ausfuehren
  runEffects();
  let clickError = "";
  let after = null;
  let loaded = null;
  function emit() {
    process.stdout.write(JSON.stringify({
      name: registered.name,
      ok: true,
      text: loaded ? loaded.text : beforeText,
      beforeText: beforeText,
      buttons: loaded ? loaded.buttons : [],
      inputs: loaded ? loaded.inputs : [],
      selects: loaded ? loaded.selects : [],
      tabs: loaded ? loaded.tabs : [],
      bars: loaded ? loaded.bars : [],
      panes: loaded ? loaded.panes : [],
      calls: calls,
      clickError: clickError,
      after: after,
      intervals: intervals,
      cleanupCount: cleanups.length,
    }));
  }
  function findTarget(cur, spec) {
    if (spec.indexOf("tab:") === 0) {
      return cur.tabHandlers.find((t) => t.value === spec.slice(4)) || null;
    }
    if (spec.indexOf("row:") === 0) {
      return cur.handlers.find((b) => b.row === spec.slice(4) && b.label !== "Aktualisieren"
        && b.label !== "Neu laden") || null;
    }
    return cur.handlers.find((b) => b.label === spec) || null;
  }
  const clickSpecs = (process.env.CI_CLICKS || process.env.CI_CLICK || "bughunt").split("|");
  (async () => {
    await flush();
    loaded = scan();
    if (process.env.CI_VIS_TOGGLE === "1") {
      global.document.visibilityState = "hidden";
      (docListeners.visibilitychange || []).slice().forEach((fn) => { try { fn(); } catch (e) {} });
    }
    let cur = loaded;
    for (const spec of clickSpecs) {
      const t = findTarget(cur, spec);
      if (!t || typeof t.onClick !== "function") continue;
      try { t.onClick(); } catch (e) { clickError = String(e && e.message ? e.message : e); }
      cur = scan();
      runEffects();
      await flush();
      cur = scan();
    }
    if (clickSpecs.length) {
      after = { text: cur.text, buttons: cur.buttons, inputs: cur.inputs, selects: cur.selects,
        tabs: cur.tabs, bars: cur.bars, panes: cur.panes };
    }
    realSetTimeout(emit, 5);
  })();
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


def test_tabs_and_sparkline_bars():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_CLICK="tab:nutzung")
    assert [t["label"] for t in data["tabs"]] == ["Übersicht", "Guards", "Nutzung", "Erweitert"]
    assert [t["value"] for t in data["tabs"] if t["active"]] == ["uebersicht"]
    after = data["after"]
    assert after is not None
    assert [t["active"] for t in after["tabs"] if t["value"] == "nutzung"] == [True]
    assert len(after["bars"]) == 7
    after_text = "\n".join(after["text"])
    assert "Stand: vor 3 M" in after_text
    assert "Fehler nach Tool/Op" in after_text
    assert "references" in after_text
    assert "Guard-Ersatz nach Tool" in after_text
    assert "code_search: 3" in after_text


def test_days_toggle_requests_30_days():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_CLICK="30 Tage")
    calls = data["calls"]
    status = [c for c in calls if c["url"].endswith("/status")]
    u7 = [c for c in calls if "days=7" in c["url"]]
    u30 = [c for c in calls if "days=30" in c["url"]]
    assert len(status) == 1   # Mount; Toggle loest keinen /status aus
    assert len(u7) == 1       # Mount
    assert len(u30) == 1      # genau ein Nachladen fuer 30 Tage
    assert data["after"] is not None
    assert len(data["after"]["bars"]) == 30


def test_auto_refresh_interval_and_hidden():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub()
    assert 30000 in data["intervals"]
    hidden = _run_stub(CI_HIDDEN="1")
    assert 30000 not in hidden["intervals"]


def test_save_reloads_usage():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_CLICKS="30 Tage|row:LABEL_eager_tools")
    calls = data["calls"]
    put_idx = max(i for i, c in enumerate(calls) if c["method"] == "PUT")
    reloads = [c["url"] for c in calls[put_idx + 1:] if "/usage" in c["url"]]
    assert reloads
    assert all("days=30" in u for u in reloads)


def test_nutzung_aktualisieren_mit_gewaehlten_tagen():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_CLICKS="30 Tage|Nutzung aktualisieren")
    calls = data["calls"]
    assert len([c for c in calls if "days=30" in c["url"]]) == 2  # Toggle-Effekt + Button
    assert len([c for c in calls if "days=7" in c["url"]]) == 1   # nur Mount
    assert len([c for c in calls if c["url"].endswith("/status")]) == 1


def test_lade_zustand_vor_effekten():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub()
    before = "\n".join(data["beforeText"])
    assert "Lade Nutzung…" in before
    assert "Lade Betriebsstatus…" in before
    assert "Kein Usage-Log verfügbar." not in before


def test_pane_klassen_und_tab_klick():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_CLICK="tab:nutzung")
    val = {p["name"]: p["className"] for p in data["panes"]}
    assert "hidden" not in val["uebersicht"]
    assert val["guards"] == "hidden"
    assert val["nutzung"] == "hidden"
    assert val["erweitert"] == "hidden"
    aval = {p["name"]: p["className"] for p in data["after"]["panes"]}
    assert "hidden" not in aval["nutzung"]
    assert aval["uebersicht"] == "hidden"


def test_visibilitychange_stoppt_refresh():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_VIS_TOGGLE="1")
    assert "clear" in data["intervals"]
    assert data["cleanupCount"] >= 1


def test_usage_unavailable_zeigt_hinweis():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_USAGE_OFF="1")
    text = "\n".join(data["text"])
    assert "Kein Usage-Log verfügbar." in text


def test_betrieb_karte_zeigt_index_lsp_tickets_und_log():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_CLICK="tab:erweitert")
    assert data["after"] is not None
    txt = "\n".join(data["after"]["text"])
    assert "Betrieb" in txt
    assert "Neustart ausstehend" in txt
    assert "Index & Cache" in txt
    assert "callgraph" in txt
    assert "12 Dateien" in txt
    assert "23 MB" in txt
    assert "36 MB" in txt
    assert "1.8 MB" in txt
    assert "Summe 77.8 MB in 80 Dateien (/data)" in txt
    assert "LSP-Server aktiv: 2" in txt
    assert "pylsp" in txt
    assert "x2" in txt
    assert "typescript-language-server" not in txt
    assert "rust-analyzer" not in txt
    assert "Sessions 101 (56 offen), Findings 11288 (504 offen)" in txt
    assert "Gateway-Start 2026-12-30T14:21:39+00:00" in txt
    assert "neueste Plugin-Datei hooks.py" in txt
    assert "/home/jo/.hermes/logs/agent.log" in txt
    assert "journalctl --user -u hermes-gateway -n 200" in txt


def test_betrieb_kein_neustart_noetig():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_RESTART_OFF="1")
    txt = "\n".join(data["text"])
    assert "Neustart ausstehend" not in txt
    assert "kein Neustart nötig" in txt


def test_betrieb_fehlerzweige():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_HEALTH_OFF="1")
    txt = "\n".join(data["text"])
    assert "Neustart ausstehend" not in txt
    assert "kein Neustart nötig" not in txt
    assert "Index-Verzeichnis nicht gefunden" in txt
    assert "nicht verfügbar: kaputt" in txt
    assert "nicht verfügbar: kein bughunt/sessions-Verzeichnis" in txt
    assert "nicht verfügbar: systemctl lieferte keine Startzeit" in txt
    assert "(fehlt)" in txt


def test_betrieb_health_fehler_zeigt_karte():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_HEALTH_ERR="1")
    txt = "\n".join(data["text"])
    assert "Fehler: health kaputt" in txt
    assert "Lade Betriebsstatus…" not in txt
