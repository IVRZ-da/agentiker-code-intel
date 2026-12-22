(function () {
  "use strict";

  // Dashboard-Tab "Code Intel": Status + Schalter fuer code_intel.
  // Backend: /api/plugins/agentiker-code-intel (dashboard/plugin_api.py).
  // Kein dist/-Ordner: plugin-deploy schliesst "dist" aus, daher app.js.

  var SDK = window.__HERMES_PLUGIN_SDK__;
  if (!SDK) return;

  var React = SDK.React;
  var h = React.createElement;
  var useState = SDK.hooks.useState;
  var useEffect = SDK.hooks.useEffect;
  var useCallback = SDK.hooks.useCallback;

  var C = SDK.components;
  var Card = C.Card, CardHeader = C.CardHeader, CardTitle = C.CardTitle, CardContent = C.CardContent;
  var Badge = C.Badge, Button = C.Button, Input = C.Input, Label = C.Label;
  var Select = C.Select, SelectOption = C.SelectOption, Separator = C.Separator;

  var BASE = "/api/plugins/agentiker-code-intel";
  var GUARDS = ["grep_guard", "read_file_guard", "search_files_guard"];

  function putSettings(values) {
    return SDK.fetchJSON(BASE + "/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ values: values }),
    });
  }

  function sourceBadge(src) {
    if (src === "env") return h(Badge, { tone: "warning", title: "Umgebungsvariable gewinnt" }, "env");
    if (src === "config") return h(Badge, { tone: "secondary" }, "config");
    return h(Badge, { tone: "outline" }, "default");
  }

  function GuardRow(props) {
    var key = props.skey, meta = props.meta, onToggle = props.onToggle, busy = props.busy;
    var on = !!meta.value;
    return h("div", { className: "flex items-start justify-between gap-4 py-2" },
      h("div", { className: "min-w-0" },
        h("div", { className: "flex items-center gap-2 flex-wrap" },
          h("span", { className: "text-sm" }, meta.label || key),
          sourceBadge(meta.source),
          h(Badge, { tone: "success" }, "wirkt sofort")
        ),
        h("div", { className: "text-xs text-muted-foreground mt-1" }, meta.description || "")
      ),
      h(Button, {
        size: "sm",
        outlined: !on,
        ghost: on,
        disabled: busy,
        onClick: function () { onToggle(key, !on); },
        title: on ? "Klick: Guard ausschalten" : "Klick: Guard einschalten",
      }, on ? "AN" : "AUS")
    );
  }

  function CodeIntelPage() {
    var st = useState(null);
    var status = st[0], setStatus = st[1];
    var er = useState(null);
    var error = er[0], setError = er[1];
    var bu = useState(false);
    var busy = bu[0], setBusy = bu[1];
    var msg = useState(null);
    var message = msg[0], setMessage = msg[1];
    var bd = useState("");
    var backupDir = bd[0], setBackupDir = bd[1];

    var load = useCallback(function () {
      SDK.fetchJSON(BASE + "/status")
        .then(function (data) {
          setStatus(data);
          setError(null);
          var b = data.settings && data.settings.backup_dir;
          setBackupDir(b && b.value ? b.value : "");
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
            var next = Object.assign({}, status, { settings: resp.settings });
            setStatus(next);
          }
          setError(null);
          setMessage("gespeichert");
        })
        .catch(function (e) {
          setError(String(e && e.message ? e.message : e));
        })
        .then(function () { setBusy(false); });
    }, [status]);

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
            "Quelle: env schlaegt config.yaml, config.yaml schlaegt Default."),
          error ? h("div", { className: "text-xs text-destructive mt-2" }, "Fehler: " + error) : null
        )
      ),

      h(Card, null,
        h(CardHeader, null, h(CardTitle, null, "Guards")),
        h(CardContent, null,
          GUARDS.map(function (key) {
            return h(GuardRow, {
              key: key,
              skey: key,
              meta: s[key] || {},
              busy: busy,
              onToggle: function (k, v) { save({ [k]: v }); },
            });
          }),
          h(Separator, null),
          h("div", { className: "text-xs text-muted-foreground mt-2" },
            "grep_guard ist der Master: AUS schaltet read_file- und search_files-Guard mit ab.")
        )
      ),

      h(Card, null,
        h(CardHeader, null, h(CardTitle, null, "Protokoll & Backups")),
        h(CardContent, null,
          h("div", { className: "flex items-start justify-between gap-4 py-2" },
            h("div", { className: "min-w-0" },
              h("div", { className: "flex items-center gap-2 flex-wrap" },
                h("span", { className: "text-sm" }, (s.log_level && s.log_level.label) || "Log-Level"),
                s.log_level ? sourceBadge(s.log_level.source) : null,
                h(Badge, { tone: "warning" }, "Neustart noetig")
              ),
              h("div", { className: "text-xs text-muted-foreground mt-1" },
                (s.log_level && s.log_level.description) || "")
            ),
            h("div", { style: { width: "140px", flex: "0 0 auto" } },
              h(Select, {
                value: s.log_level ? s.log_level.value : "WARNING",
                disabled: busy,
                onValueChange: function (v) { save({ log_level: v }); },
              }, ((s.log_level && s.log_level.choices) || ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]).map(function (lv) {
                return h(SelectOption, { key: lv, value: lv }, lv);
              }))
            )
          ),
          h(Separator, null),
          h("div", { className: "flex items-start justify-between gap-4 py-2" },
            h("div", { className: "min-w-0" },
              h("div", { className: "flex items-center gap-2 flex-wrap" },
                h("span", { className: "text-sm" }, (s.backup_dir && s.backup_dir.label) || "Backup-Verzeichnis"),
                s.backup_dir ? sourceBadge(s.backup_dir.source) : null,
                h(Badge, { tone: "success" }, "wirkt sofort")
              ),
              h("div", { className: "text-xs text-muted-foreground mt-1" },
                (s.backup_dir && s.backup_dir.description) || "")
            ),
            h("div", { className: "flex items-center gap-2", style: { flex: "0 0 auto" } },
              h(Input, {
                value: backupDir,
                placeholder: "leer = Standardpfad",
                style: { width: "260px" },
                onChange: function (e) { setBackupDir(e.target.value); },
              }),
              h(Button, {
                size: "sm",
                outlined: true,
                disabled: busy,
                onClick: function () { save({ backup_dir: backupDir }); },
              }, "Speichern")
            )
          )
        )
      ),

      h(Card, null,
        h(CardHeader, null, h(CardTitle, null, "Status")),
        h(CardContent, null,
          h("div", { className: "grid grid-cols-2 gap-x-6 gap-y-1 text-xs" },
            h("span", { className: "text-muted-foreground" }, "Registrierung"),
            h("span", null, ro.namespaces ? "7 Dispatcher (Namespaces)" : "Einzeltools (CODE_INTEL_NAMESPACES=0)"),
            h("span", { className: "text-muted-foreground" }, "Tool-Profil"),
            h("span", null, ro.tool_profile || "-"),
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

  window.__HERMES_PLUGINS__.register("agentiker-code-intel", CodeIntelPage);
})();
