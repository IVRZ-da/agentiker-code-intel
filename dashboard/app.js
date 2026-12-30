(function () {
  "use strict";

  // Dashboard-Tab "Code Intel": Status + Schalter fuer code_intel.
  // Backend: /api/plugins/agentiker-code-intel (dashboard/plugin_api.py).
  // Kein dist/-Ordner: plugin-deploy schliesst "dist" aus, daher app.js.

  var SDK = window.__HERMES_PLUGIN_SDK__;
  if (!SDK) {
    // Ohne SDK kein React: sichtbarer Hinweis statt weissem Tab (reines DOM).
    try {
      if (typeof document !== "undefined") {
        var hint = document.createElement("div");
        hint.setAttribute("data-hermes-plugin", "agentiker-code-intel");
        hint.style.cssText = "padding:16px;font-size:13px;line-height:1.5;";
        hint.textContent =
          "Code-Intel-Plugin: Das Dashboard-SDK ist nicht geladen — dieser Tab kann nicht angezeigt werden. " +
          "Bitte die Seite neu laden (F5); bleibt der Hinweis, Hermes/Plugin aktualisieren.";
        var host = (document.currentScript && document.currentScript.parentNode) || document.body;
        if (host && host.appendChild) host.appendChild(hint);
      }
    } catch (e) { /* mehr ist ohne SDK nicht moeglich */ }
    return;
  }

  var React = SDK.React;
  var h = React.createElement;
  var useState = SDK.hooks.useState;
  var useEffect = SDK.hooks.useEffect;
  var useCallback = SDK.hooks.useCallback;

  var C = SDK.components;
  var Card = C.Card, CardHeader = C.CardHeader, CardTitle = C.CardTitle, CardContent = C.CardContent;
  var Badge = C.Badge, Button = C.Button, Input = C.Input;
  var Select = C.Select, SelectOption = C.SelectOption, Separator = C.Separator;

  var BASE = "/api/plugins/agentiker-code-intel";
  var MSG_TIMEOUT_MS = 4000;

  var GUARD_KEYS = ["grep_guard", "read_file_guard", "search_files_guard"];
  var POLICY_KEYS = ["policy_enforce", "transform_enabled"];
  var EAGER_DISPATCHERS = [
    "code_search", "code_lsp", "code_graph", "code_edit",
    "code_review", "code_git", "code_meta", "bughunt",
  ];
  var ENV_TITLE = "env gewinnt — Änderung wirkt nicht";
  var MASTER_TITLE = "durch Master aus — grep_guard ist aus";

  function makeObj(key, value) {
    var o = {};
    o[key] = value;
    return o;
  }

  function putSettings(values) {
    if (typeof SDK.fetchJSON !== "function") {
      return Promise.reject(new Error("Dashboard-SDK ohne fetchJSON — bitte Hermes aktualisieren"));
    }
    return SDK.fetchJSON(BASE + "/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ values: values }),
    });
  }

  function sourceBadge(src) {
    if (src === "env") return h(Badge, { tone: "warning", title: ENV_TITLE }, "env gewinnt");
    if (src === "config") return h(Badge, { tone: "secondary" }, "config");
    return h(Badge, { tone: "outline" }, "default");
  }

  function liveBadge(meta) {
    if (meta.live === false) return h(Badge, { tone: "warning" }, "Neustart nötig");
    return h(Badge, { tone: "success" }, "wirkt sofort");
  }

  function BoolRow(props) {
    var key = props.skey, meta = props.meta, onToggle = props.onToggle, busy = props.busy;
    var stored = !!meta.value;
    var isEnv = meta.source === "env";
    var masterOff = !!props.masterOff;
    var effective = props.effective === undefined ? stored : !!props.effective;
    var disabled = busy || isEnv || masterOff;
    var title = isEnv
      ? ENV_TITLE
      : (masterOff ? MASTER_TITLE : (effective ? "Klick: ausschalten" : "Klick: einschalten"));
    return h("div", { className: "flex items-start justify-between gap-4 py-2" },
      h("div", { className: "min-w-0" },
        h("div", { className: "flex items-center gap-2 flex-wrap" },
          h("span", { className: "text-sm" }, meta.label || key),
          sourceBadge(meta.source),
          liveBadge(meta),
          masterOff && stored ? h(Badge, { tone: "warning" }, "durch Master aus") : null
        ),
        h("div", { className: "text-xs text-muted-foreground mt-1" }, meta.description || "")
      ),
      props.confirming
        ? h("div", { className: "flex items-center gap-2", style: { flex: "0 0 auto" } },
            h("span", { className: "text-xs text-destructive" }, "grep_guard wirklich ausschalten?"),
            h(Button, { size: "sm", outlined: true, disabled: busy, onClick: props.onConfirm }, "Ja, ausschalten"),
            h(Button, { size: "sm", ghost: true, disabled: busy, onClick: props.onCancel }, "Abbrechen")
          )
        : h(Button, {
            size: "sm",
            outlined: !effective,
            ghost: effective,
            disabled: disabled,
            onClick: function () { if (!disabled) onToggle(key, !stored); },
            title: title,
          }, effective ? "AN" : "AUS")
    );
  }

  function textOk(props) {
    var v = String(props.value == null ? "" : props.value).trim();
    if (!props.required) return true;
    return /^\d+$/.test(v);
  }

  function TextRow(props) {
    var key = props.skey, meta = props.meta, onSave = props.onSave, busy = props.busy;
    var isEnv = meta.source === "env";
    var ok = textOk(props);
    var disabled = busy || isEnv;
    var value = String(props.value == null ? "" : props.value).trim();
    var stored = String(props.stored == null ? "" : props.stored).trim();
    var dirty = value !== stored;
    var canSave = ok && dirty && !disabled;
    var title = isEnv
      ? ENV_TITLE
      : (!ok ? "Wert ungültig (Zahl erwartet)" : (!dirty ? "keine Änderung" : "speichern"));
    return h("div", { className: "flex items-start justify-between gap-4 py-2" },
      h("div", { className: "min-w-0" },
        h("div", { className: "flex items-center gap-2 flex-wrap" },
          h("span", { className: "text-sm" }, meta.label || key),
          sourceBadge(meta.source),
          liveBadge(meta)
        ),
        h("div", { className: "text-xs text-muted-foreground mt-1" }, meta.description || "")
      ),
      h("div", { className: "flex items-center gap-2", style: { flex: "0 0 auto" } },
        h(Input, {
          value: props.value,
          placeholder: props.placeholder || "",
          disabled: disabled,
          title: isEnv ? ENV_TITLE : "",
          style: { width: "260px" },
          onChange: function (e) { props.onChange(e.target.value); },
        }),
        h(Button, {
          size: "sm",
          outlined: true,
          disabled: !canSave,
          title: title,
          onClick: function () { if (canSave) onSave(key, value); },
        }, "Speichern")
      )
    );
  }

  function LogLevelRow(props) {
    var s = props.meta;
    var isEnv = s.source === "env";
    var choices = s.choices || ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"];
    return h("div", { className: "flex items-start justify-between gap-4 py-2" },
      h("div", { className: "min-w-0" },
        h("div", { className: "flex items-center gap-2 flex-wrap" },
          h("span", { className: "text-sm" }, s.label || "Log-Level"),
          sourceBadge(s.source),
          liveBadge(s)
        ),
        h("div", { className: "text-xs text-muted-foreground mt-1" }, s.description || "")
      ),
      h("div", { style: { width: "140px", flex: "0 0 auto" }, title: isEnv ? ENV_TITLE : "" },
        h(Select, {
          value: s.value || "WARNING",
          disabled: props.busy || isEnv,
          onValueChange: props.onSelect,
        }, choices.map(function (lv) {
          return h(SelectOption, { key: lv, value: lv }, lv);
        }))
      )
    );
  }

  function EagerRow(props) {
    var meta = props.meta, onSave = props.onSave, busy = props.busy;
    var isEnv = meta.source === "env";
    var active = String(meta.value || "").split(",").map(function (x) { return x.trim(); })
      .filter(function (x) { return x.length > 0; });
    return h("div", { className: "py-2" },
      h("div", { className: "flex items-center gap-2 flex-wrap" },
        h("span", { className: "text-sm" }, meta.label || "eager_tools"),
        sourceBadge(meta.source),
        liveBadge(meta)
      ),
      h("div", { className: "text-xs text-muted-foreground mt-1" }, meta.description || ""),
      h("div", { className: "flex flex-wrap gap-1 mt-2" },
        EAGER_DISPATCHERS.map(function (name) {
          var on = active.indexOf(name) >= 0;
          var last = on && active.length === 1;
          var title = isEnv
            ? ENV_TITLE
            : (last
              ? "mindestens ein Dispatcher bleibt eager (leer = alle 8)"
              : (on ? name + " aus dem Tool-Set nehmen" : name + " eager schalten"));
          return h(Button, {
            key: name,
            size: "sm",
            outlined: !on,
            ghost: on,
            disabled: busy || isEnv || last,
            title: title,
            onClick: function () {
              if (isEnv || last) return;
              var next = active.filter(function (x) { return x !== name; });
              if (!on) next.push(name);
              if (next.length === 0) return;
              onSave({ eager_tools: next.join(",") });
            },
          }, name);
        })
      )
    );
  }

  function errorCard(err) {
    var msg = String(err && err.message ? err.message : (err || "unbekannt"));
    return h(Card, null,
      h(CardHeader, null, h(CardTitle, null, "Code Intel")),
      h(CardContent, null,
        h("div", { className: "text-sm text-destructive" },
          "Der Tab ist beim Anzeigen auf einen Fehler gestoßen: " + msg),
        h("div", { className: "text-xs text-muted-foreground mt-2" },
          "Gespeichert wurde nichts geändert. Seite neu laden; hilft das nicht, das Plugin-Log prüfen."),
        h(Button, {
          size: "sm",
          outlined: true,
          onClick: function () {
            if (typeof location !== "undefined" && typeof location.reload === "function") location.reload();
          },
        }, "Seite neu laden")
      )
    );
  }

  // Error-Boundary: ein Render-Fehler zeigt eine Karte statt eines weissen Tabs.
  function makeBoundary(inner) {
    var R = SDK.React;
    if (R && typeof R.Component === "function") {
      function ErrorBoundary(props) {
        R.Component.call(this, props);
        this.state = { hasError: false, error: null };
      }
      ErrorBoundary.prototype = Object.create(R.Component.prototype);
      ErrorBoundary.prototype.constructor = ErrorBoundary;
      ErrorBoundary.getDerivedStateFromError = function (error) { return { hasError: true, error: error }; };
      ErrorBoundary.prototype.componentDidCatch = function (error) {
        try {
          if (typeof console !== "undefined" && console.error) console.error("agentiker-code-intel", error);
        } catch (e) { /* Log ist optional */ }
      };
      ErrorBoundary.prototype.render = function () {
        if (this.state && this.state.hasError) return errorCard(this.state.error);
        return h(inner, this.props || {});
      };
      return ErrorBoundary;
    }
    return function FallbackBoundary() {
      try { return inner(); } catch (e) { return errorCard(e); }
    };
  }

  function CodeIntelPage() {
    var st = useState(null);
    var status = st[0], setStatus = st[1];
    var er = useState(null);
    var error = er[0], setError = er[1];
    var bu = useState(false);
    var busy = bu[0], setBusy = bu[1];
    var ms = useState(null);
    var message = ms[0], setMessage = ms[1];
    var dr = useState({});
    var draft = dr[0], setDraft = dr[1];
    var cf = useState(null);
    var confirmKey = cf[0], setConfirmKey = cf[1];

    var load = useCallback(function () {
      if (typeof SDK.fetchJSON !== "function") {
        setError("Dashboard-SDK ohne fetchJSON — bitte Hermes aktualisieren");
        return;
      }
      SDK.fetchJSON(BASE + "/status")
        .then(function (data) {
          setStatus(data);
          setError(null);
          var s = data.settings || {};
          setDraft({
            ticket_ttl_min: s.ticket_ttl_min && s.ticket_ttl_min.value != null ? String(s.ticket_ttl_min.value) : "",
            backup_dir: s.backup_dir && s.backup_dir.value ? s.backup_dir.value : "",
          });
        })
        .catch(function (e) { setError(String(e && e.message ? e.message : e)); });
    }, []);

    useEffect(function () { load(); }, [load]);

    var save = useCallback(function (values) {
      setBusy(true);
      setMessage(null);
      putSettings(values)
        .then(function (resp) {
          if (resp && resp.settings && status) {
            var ns = resp.settings;
            setStatus(Object.assign({}, status, { settings: ns }));
            setDraft({
              ticket_ttl_min: ns.ticket_ttl_min && ns.ticket_ttl_min.value != null ? String(ns.ticket_ttl_min.value) : "",
              backup_dir: ns.backup_dir && ns.backup_dir.value ? ns.backup_dir.value : "",
            });
          }
          setError(null);
          setMessage("gespeichert");
          if (typeof setTimeout === "function") {
            setTimeout(function () { setMessage(null); }, MSG_TIMEOUT_MS);
          }
        })
        .catch(function (e) {
          setError(String(e && e.message ? e.message : e));
        })
        .then(function () { setBusy(false); });
    }, [status]);

    var toggle = useCallback(function (key, value) {
      var meta = (status && status.settings && status.settings[key]) || {};
      if (key === "grep_guard" && meta.value && !value) {
        setConfirmKey(key);
        return;
      }
      save(makeObj(key, value));
    }, [status, save]);

    if (error && !status) {
      return h(Card, null,
        h(CardHeader, null, h(CardTitle, null, "Code Intel")),
        h(CardContent, null,
          h("div", { className: "text-sm text-destructive" }, "Fehler: " + error),
          h(Button, { size: "sm", outlined: true, onClick: load }, "Neu laden")
        )
      );
    }
    if (!status) {
      return h(Card, null,
        h(CardHeader, null, h(CardTitle, null, "Code Intel")),
        h(CardContent, null, h("div", { className: "text-sm text-muted-foreground" }, "Lade Status…"))
      );
    }

    var s = status.settings || {};
    var usage = status.usage || {};
    var ro = status.readonly || {};
    var masterOn = s.grep_guard ? !!s.grep_guard.value : true;

    return h("div", { className: "flex flex-col gap-4" },
      h(Card, null,
        h(CardHeader, null,
          h(CardTitle, { className: "flex items-center gap-2 flex-wrap" },
            "Code Intel",
            h(Badge, { tone: "outline" }, "v" + (status.version || "?")),
            message ? h(Badge, { tone: "success" }, message) : null
          )
        ),
        h(CardContent, null,
          h("div", { className: "text-xs text-muted-foreground" },
            "Guards blocken teure Umwege (grep, Voll-Read, Bezeichnersuche) und verweisen auf code_search. " +
            "Quelle: env schlägt config.yaml, config.yaml schlägt Default."),
          error ? h("div", { className: "text-xs text-destructive mt-2" }, "Fehler: " + error) : null
        )
      ),

      h(Card, null,
        h(CardHeader, null, h(CardTitle, null, "Guards")),
        h(CardContent, null,
          GUARD_KEYS.map(function (key) {
            var meta = s[key] || {};
            var masterOff = key !== "grep_guard" && !masterOn;
            var effective = masterOff ? false : !!meta.value;
            return h(BoolRow, {
              key: key,
              skey: key,
              meta: meta,
              busy: busy,
              effective: effective,
              masterOff: masterOff,
              confirming: confirmKey === key,
              onConfirm: function () { setConfirmKey(null); save(makeObj(key, false)); },
              onCancel: function () { setConfirmKey(null); },
              onToggle: toggle,
            });
          }),
          h(Separator, null),
          h("div", { className: "text-xs text-muted-foreground mt-2" },
            "grep_guard ist der Master: AUS schaltet read_file- und search_files-Guard mit ab.")
        )
      ),

      h(Card, null,
        h(CardHeader, null, h(CardTitle, null, "Policy & Auto-Begleiter")),
        h(CardContent, null,
          POLICY_KEYS.map(function (key) {
            return h(BoolRow, {
              key: key,
              skey: key,
              meta: s[key] || {},
              busy: busy,
              onToggle: toggle,
            });
          }),
          h(Separator, null),
          h(TextRow, {
            key: "ticket_ttl_min",
            skey: "ticket_ttl_min",
            meta: s.ticket_ttl_min || {},
            value: draft.ticket_ttl_min || "",
            stored: s.ticket_ttl_min && s.ticket_ttl_min.value != null ? String(s.ticket_ttl_min.value) : "",
            placeholder: "60",
            required: true,
            busy: busy,
            onChange: function (v) { setDraft(Object.assign({}, draft, { ticket_ttl_min: v })); },
            onSave: function (k, v) { save(makeObj(k, v)); },
          }),
          h(Separator, null),
          h(EagerRow, {
            key: "eager_tools",
            meta: s.eager_tools || {},
            busy: busy,
            onSave: function (values) { save(values); },
          })
        )
      ),

      h(Card, null,
        h(CardHeader, null, h(CardTitle, null, "Protokoll & Backups")),
        h(CardContent, null,
          h(LogLevelRow, {
            meta: s.log_level || {},
            busy: busy,
            onSelect: function (v) { save(makeObj("log_level", v)); },
          }),
          h(Separator, null),
          h(TextRow, {
            key: "backup_dir",
            skey: "backup_dir",
            meta: s.backup_dir || {},
            value: draft.backup_dir || "",
            stored: s.backup_dir && s.backup_dir.value ? s.backup_dir.value : "",
            placeholder: "leer = Standardpfad",
            busy: busy,
            onChange: function (v) { setDraft(Object.assign({}, draft, { backup_dir: v })); },
            onSave: function (k, v) { save(makeObj(k, v)); },
          })
        )
      ),

      h(Card, null,
        h(CardHeader, null, h(CardTitle, null, "Status")),
        h(CardContent, null,
          h("div", { className: "grid grid-cols-2 gap-x-6 gap-y-1 text-xs" },
            h("span", { className: "text-muted-foreground" }, "Registrierung"),
            h("span", null, ro.namespaces ? "8 Dispatcher (Namespaces)" : "Einzeltools (CODE_INTEL_NAMESPACES=0)"),
            h("span", { className: "text-muted-foreground" }, "Tool-Profil"),
            h("span", null, ro.tool_profile || "-"),
            h("span", { className: "text-muted-foreground" }, "Eager-Dispatcher"),
            h("span", null, (s.eager_tools && s.eager_tools.value) || "-"),
            h("span", { className: "text-muted-foreground" }, "Ticket-TTL (Minuten)"),
            h("span", null, (s.ticket_ttl_min && s.ticket_ttl_min.value != null) ? String(s.ticket_ttl_min.value) : "-"),
            h("span", { className: "text-muted-foreground" }, "Aufrufe (letzte " + (usage.days || 7) + " Tage)"),
            h("span", null, usage.available ? String(usage.calls || 0) : "kein Usage-Log"),
            h("span", { className: "text-muted-foreground" }, "Guard-Ersatz geliefert"),
            h("span", null, usage.available ? String(usage.guard_served || 0) : "-"),
            h("span", { className: "text-muted-foreground" }, "Fehler"),
            h("span", null, usage.available ? String(usage.errors || 0) : "-")
          ),
          usage.available && usage.top_tools && Object.keys(usage.top_tools).length
            ? h("div", { className: "text-xs text-muted-foreground mt-2" },
                "Top-Tools: " + Object.keys(usage.top_tools).map(function (k) {
                  return k + "=" + usage.top_tools[k];
                }).join(", "))
            : null,
          h("div", { className: "mt-3" },
            h(Button, { size: "sm", ghost: true, onClick: load, disabled: busy }, "Aktualisieren")
          )
        )
      )
    );
  }

  window.__HERMES_PLUGINS__.register("agentiker-code-intel", makeBoundary(CodeIntelPage));
})();
