/**
 * agentiker-code-intel — Desktop-Haelfte (Hermes Desktop SDK).
 *
 * Route /code-intel + Sidebar-Nav + Settings-Seite (Settings -> Plugins).
 * Daten kommen aus dashboard/plugin_api.py ueber ctx.rest('/status' | '/usage' | '/events' | '/health'
 * | PUT '/settings'). Kein Build, kein JSX-Syntax: UI als jsx()/jsxs() aus react/jsx-runtime.
 */
import { ROUTES_AREA, SIDEBAR_NAV_AREA } from '@hermes/plugin-sdk';
import { useEffect, useRef, useState } from 'react';
import { jsx, jsxs } from 'react/jsx-runtime';

const PLUGIN_ID = 'agentiker-code-intel';
const INDEX_DIRS = ['callgraph', 'search', 'code_graph', 'cache'];
const DAY_CHOICES = [7, 30];

function fmtBytes(n) {
  n = Number(n) || 0;
  if (n >= 1073741824) return Math.round((n / 1073741824) * 10) / 10 + ' GB';
  if (n >= 1048576) return Math.round((n / 1048576) * 10) / 10 + ' MB';
  if (n >= 1024) return Math.round((n / 1024) * 10) / 10 + ' KB';
  return Math.round(n) + ' B';
}

function srcLabel(meta) {
  const src = meta && meta.source ? meta.source : 'default';
  if (src === 'env') return 'aus env' + (meta.env ? ': ' + meta.env : '');
  if (src === 'config') return 'aus config.yaml';
  return 'Standard';
}

function Card({ title, badge, children }) {
  return jsxs('div', {
    className: 'rounded border p-3',
    children: [
      jsxs('div', { className: 'flex items-center gap-2 flex-wrap mb-1', children: [
        jsx('div', { className: 'text-sm font-medium', children: title }),
        badge || null,
      ] }),
      children,
    ],
  });
}

function Badge({ text }) {
  return jsx('span', { className: 'px-1 border rounded text-xs', children: text });
}

function kv(label, value) {
  return [
    jsx('span', { className: 'opacity-70', children: label }, 'l-' + label),
    jsx('span', { children: value == null ? '-' : String(value) }, 'v-' + label),
  ];
}

function CodeIntelPage({ ctx }) {
  const [days, setDays] = useState(7);
  const [tab, setTab] = useState('uebersicht');
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const reqRef = useRef(0);

  function refresh(useDays) {
    const id = ++reqRef.current;
    setBusy(true);
    Promise.all([
      ctx.rest('/status'),
      ctx.rest('/usage?days=' + (useDays || days)),
      ctx.rest('/health'),
      ctx.rest('/events'),
    ])
      .then((res) => {
        if (id !== reqRef.current) return;
        setData({ status: res[0], usage: res[1], health: res[2], events: res[3] });
        setError(null);
      })
      .catch((e) => {
        if (id === reqRef.current) setError(String(e && e.message ? e.message : e));
      })
      .then(() => {
        if (id === reqRef.current) setBusy(false);
      });
  }

  useEffect(() => { refresh(days); }, [days]);

  if (!data && !error) {
    return jsx('div', { className: 'p-4 text-sm opacity-70', children: 'Lade Code-Intel-Status…' });
  }
  if (!data) {
    return jsxs('div', { className: 'p-4 text-sm', children: [
      jsx('div', { className: 'text-xs', children: 'Fehler: ' + error }),
      jsx('button', {
        type: 'button',
        className: 'mt-2 px-2 py-1 rounded border text-xs',
        onClick: () => refresh(days),
        children: 'Erneut laden',
      }),
    ] });
  }

  const status = data.status || {};
  const usage = data.usage || {};
  const health = data.health || {};
  const events = data.events || {};
  const settings = status.settings || {};
  const ro = status.readonly || {};
  const hidx = health.index || {};
  const hlsp = health.lsp || {};
  const htk = health.tickets || {};
  const hrs = health.restart || {};
  const hlog = health.logs || {};
  const pending = !error && !!hrs.restart_pending;

  function tabButton(id, label) {
    return jsx('button', {
      type: 'button',
      className: 'px-2 py-1 rounded border text-xs ' + (tab === id ? 'font-medium' : 'opacity-70'),
      onClick: () => setTab(id),
      children: label,
    }, id);
  }

  const head = jsxs('div', { className: 'flex items-center gap-2 flex-wrap', children: [
    jsx('div', { className: 'text-base font-medium', children: 'Code Intel' }),
    jsx(Badge, { text: 'v' + (status.version || '?') }),
    pending ? jsx(Badge, { text: 'Neustart ausstehend' }) : null,
    jsx('div', { className: 'flex-1' }),
    jsx('button', {
      type: 'button',
      className: 'px-2 py-1 rounded border text-xs',
      disabled: busy,
      onClick: () => refresh(days),
      children: busy ? 'lädt…' : 'Aktualisieren',
    }),
  ] });

  const tabs = jsxs('div', { className: 'flex gap-1', children: [
    tabButton('uebersicht', 'Übersicht'),
    tabButton('nutzung', 'Nutzung'),
    tabButton('betrieb', 'Betrieb'),
  ] });

  const errorLine = error
    ? jsx('div', { className: 'text-xs', children: 'Fehler: ' + error })
    : null;

  let body;
  if (tab === 'uebersicht') {
    const settingRows = Object.keys(settings).map((key) => {
      const meta = settings[key] || {};
      const value = meta.type === 'bool' ? (meta.value ? 'an' : 'aus') : String(meta.value == null ? '' : meta.value);
      return jsxs('div', { className: 'flex gap-2 text-xs', children: [
        jsx('span', { className: 'font-mono w-44 shrink-0', children: key }),
        jsx('span', { className: 'w-32 shrink-0', children: value || '-' }),
        jsx('span', { className: 'opacity-70', children: srcLabel(meta) }),
      ] }, key);
    });
    body = jsxs('div', { className: 'flex flex-col gap-3', children: [
      jsx(Card, { title: 'Status', children: jsxs('div', { className: 'grid grid-cols-2 gap-x-4 gap-y-1 text-xs', children: [
        ...kv('Registrierung', ro.namespaces ? '8 Dispatcher (Namespaces)' : 'Einzeltools'),
        ...kv('Tool-Profil', ro.tool_profile),
        ...kv('Eager-Dispatcher', (settings.eager_tools || {}).value),
        ...kv('Aufrufe (letzte ' + (usage.days || 7) + ' Tage)', usage.available ? String(usage.calls || 0) : 'kein Usage-Log'),
        ...kv('Fehler', usage.available ? String(usage.errors || 0) : '-'),
        ...kv('Guard-Ersatz geliefert', usage.available ? String(usage.guard_served || 0) : '-'),
      ] }) }),
      jsx(Card, { title: 'Einstellungen (bearbeiten unter Einstellungen → Plugins)', children: jsxs('div', { className: 'flex flex-col gap-1', children: settingRows }) }),
    ] });
  } else if (tab === 'nutzung') {
    const spark = usage.available && usage.per_day && usage.per_day.length ? usage.per_day : [];
    let max = 1;
    spark.forEach((d) => { if (d.calls > max) max = d.calls; });
    const bars = spark.map((d) => jsx('div', {
      style: { height: Math.max(4, Math.round((d.calls / max) * 100)) + '%', flex: '1 1 0', background: d.errors ? '#dc2626' : '#16a34a', borderRadius: '2px' },
      title: d.date + ': ' + d.calls + ' Aufrufe, ' + d.errors + ' Fehler, ' + d.guard + ' Guard',
    }, d.date));
    const errRows = (usage.errors_by_tool_op || []).slice(0, 10).map((r) => jsxs('div', { className: 'flex gap-4 text-xs', children: [
      jsx('span', { className: 'font-mono', children: r.tool }),
      jsx('span', { className: 'font-mono', children: r.op || '-' }),
      jsx('span', { children: String(r.count) }),
    ] }, r.tool + '|' + r.op));
    const guardRows = (events.guards || []).slice(0, 5).map((g, i) => jsxs('div', { className: 'flex gap-4 text-xs', children: [
      jsx('span', { className: 'font-mono', children: g.tool || '-' }),
      jsx('span', { className: 'font-mono', children: g.op || '-' }),
    ] }, 'g' + i));
    body = jsxs('div', { className: 'flex flex-col gap-3', children: [
      jsx(Card, {
        title: 'Nutzung',
        badge: jsxs('div', { className: 'flex gap-1', children: DAY_CHOICES.map((d) => jsx('button', {
          type: 'button',
          className: 'px-2 py-0.5 rounded border text-xs ' + (days === d ? 'font-medium' : 'opacity-70'),
          onClick: () => setDays(d),
          children: d + ' Tage',
        }, 'd' + d)) }),
        children: jsxs('div', { children: [
          jsx('div', { className: 'grid grid-cols-2 gap-x-4 gap-y-1 text-xs', children: [
            ...kv('Aufrufe', usage.calls || 0),
            ...kv('Fehler', usage.errors || 0),
            ...kv('Fehlerquote', (Math.round((usage.error_rate || 0) * 1000) / 10) + ' %'),
            ...kv('Sessions', usage.sessions || 0),
            ...kv('Guard-Ersatz geliefert', usage.guard_served || 0),
          ] }),
          spark.length
            ? jsx('div', { className: 'flex items-end gap-1 h-16 mt-3', children: bars })
            : jsx('div', { className: 'text-xs opacity-70 mt-2', children: 'keine Tagesdaten' }),
          jsx('div', { className: 'text-xs opacity-70 mt-3', children: 'Fehler nach Tool/Op' }),
          errRows.length ? jsx('div', { className: 'mt-1', children: errRows }) : jsx('div', { className: 'text-xs opacity-70', children: 'keine Fehler im Zeitraum' }),
        ] }),
      }),
      jsx(Card, { title: 'Letzte Guard-Eingriffe', children: guardRows.length ? jsx('div', { children: guardRows }) : jsx('div', { className: 'text-xs opacity-70', children: 'keine Guards im Log' }) }),
    ] });
  } else {
    const dirRows = INDEX_DIRS.map((d) => {
      const st = (hidx.dirs || {})[d] || {};
      return jsxs('div', { className: 'flex gap-4 text-xs', children: [
        jsx('span', { className: 'font-mono w-24 shrink-0', children: d }),
        jsx('span', { children: fmtBytes(st.bytes) }),
        jsx('span', { className: 'opacity-70', children: String(st.files || 0) + ' Dateien' }),
        jsx('span', { className: 'opacity-70', children: st.newest_mtime ? 'zuletzt ' + st.newest_mtime : '-' }),
      ] }, d);
    });
    const lspRows = ((hlsp.servers || []).filter((r) => r.running)).map((r) => jsxs('div', { className: 'flex gap-4 text-xs', children: [
      jsx('span', { className: 'font-mono', children: r.command }),
      jsx('span', { className: 'opacity-70', children: 'x' + String(r.running) }),
    ] }, r.command));
    body = jsxs('div', { className: 'flex flex-col gap-3', children: [
      jsx(Card, {
        title: 'Index & Cache',
        badge: pending ? jsx(Badge, { text: 'Neustart ausstehend' }) : null,
        children: hidx.available
          ? jsxs('div', { children: [
              jsx('div', { children: dirRows }),
              jsx('div', { className: 'text-xs mt-1', children: 'Summe ' + fmtBytes(hidx.total_bytes) + ' in ' + String(hidx.total_files || 0) + ' Dateien' + (hidx.root ? ' (' + hidx.root + ')' : '') }),
            ] })
          : jsx('div', { className: 'text-xs opacity-70', children: 'Index-Verzeichnis nicht gefunden' + (hidx.reason ? ': ' + hidx.reason : '') }),
      }),
      jsx(Card, {
        title: 'LSP',
        children: hlsp.available
          ? jsxs('div', { children: [
              jsx('div', { className: 'text-xs', children: 'LSP-Server aktiv: ' + String(hlsp.active || 0) }),
              lspRows.length ? jsx('div', { className: 'mt-1', children: lspRows }) : null,
            ] })
          : jsx('div', { className: 'text-xs opacity-70', children: 'nicht verfügbar' + (hlsp.reason ? ': ' + hlsp.reason : '') }),
      }),
      jsx(Card, {
        title: 'Tickets (bughunt)',
        children: jsx('div', { className: 'text-xs', children: htk.available
          ? 'Sessions ' + String(htk.sessions || 0) + ' (' + String(htk.open_sessions || 0) + ' offen), Findings ' + String(htk.findings || 0) + ' (' + String(htk.open_findings || 0) + ' offen)'
          : 'nicht verfügbar' + (htk.reason ? ': ' + htk.reason : '') }),
      }),
      jsx(Card, {
        title: 'Neustart',
        children: jsx('div', { className: 'text-xs', children: hrs.available
          ? 'Gateway-Start ' + (hrs.gateway_started || '?') + ', neueste Plugin-Datei ' + (hrs.newest_file || '?') + ' ' + (hrs.plugin_newest || '?')
          : 'nicht verfügbar' + (hrs.reason ? ': ' + hrs.reason : '') }),
      }),
      jsx(Card, {
        title: 'Log',
        children: jsxs('div', { className: 'text-xs', children: [
          jsx('div', { className: 'font-mono', children: (hlog.path || '-') + (hlog.exists ? '' : ' (fehlt)') }),
          hlog.hint ? jsx('div', { className: 'opacity-70', children: hlog.hint }) : null,
        ] }),
      }),
    ] });
  }

  return jsxs('div', { className: 'flex h-full flex-col gap-2 p-3 text-sm overflow-auto', children: [
    head,
    tabs,
    errorLine,
    body,
  ] });
}

function CodeIntelSettings({ ctx }) {
  const [status, setStatus] = useState(null);
  const [draft, setDraft] = useState({});
  const [error, setError] = useState(null);
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(false);

  function load() {
    ctx.rest('/status')
      .then((s) => { setStatus(s); setDraft({}); setError(null); })
      .catch((e) => setError(String(e && e.message ? e.message : e)));
  }

  useEffect(() => { load(); }, []);

  function saveOne(key, value) {
    setBusy(true);
    const values = {};
    values[key] = value;
    ctx.rest('/settings', { method: 'PUT', body: { values: values } })
      .then((res) => {
        setStatus((prev) => {
          const next = Object.assign({}, prev || {});
          next.settings = res.settings || next.settings;
          return next;
        });
        setDraft((d) => {
          const n = Object.assign({}, d);
          delete n[key];
          return n;
        });
        setMessage('gespeichert: ' + key);
        setError(null);
      })
      .catch((e) => setError(String(e && e.message ? e.message : e)))
      .then(() => setBusy(false));
  }

  if (!status && !error) {
    return jsx('div', { className: 'p-4 text-sm opacity-70', children: 'Lade Einstellungen…' });
  }
  if (!status) {
    return jsxs('div', { className: 'p-4 text-sm', children: [
      jsx('div', { className: 'text-xs', children: 'Fehler: ' + error }),
      jsx('button', { type: 'button', className: 'mt-2 px-2 py-1 rounded border text-xs', onClick: () => load(), children: 'Erneut laden' }),
    ] });
  }

  const settings = status.settings || {};
  const masterOff = settings.grep_guard ? !settings.grep_guard.value : false;
  const rows = Object.keys(settings).map((key) => {
    const meta = settings[key] || {};
    const disabled = busy || meta.source === 'env';
    const label = jsxs('div', { className: 'min-w-0', children: [
      jsx('div', { className: 'text-sm', children: (meta.label || key) }),
      jsx('div', { className: 'text-xs opacity-70', children: (meta.description || '') + ' (' + srcLabel(meta) + ')' }),
    ] });
    if (meta.type === 'bool') {
      return jsxs('div', { className: 'flex items-start justify-between gap-4 border-b py-2', children: [
        label,
        jsx('select', {
          className: 'rounded border px-2 py-1 text-xs',
          disabled: disabled,
          value: meta.value ? 'true' : 'false',
          onChange: (ev) => saveOne(key, ev.target.value === 'true'),
          children: [
            jsx('option', { value: 'true', children: 'an' }),
            jsx('option', { value: 'false', children: 'aus' }),
          ],
        }),
      ] }, key);
    }
    const current = draft[key] != null ? draft[key] : String(meta.value == null ? '' : meta.value);
    const control = meta.choices && meta.choices.length
      ? jsx('select', {
          className: 'rounded border px-2 py-1 text-xs',
          disabled: disabled,
          value: current,
          onChange: (ev) => saveOne(key, ev.target.value),
          children: meta.choices.map((c) => jsx('option', { value: c, children: c }, c)),
        })
      : jsx('input', {
          className: 'rounded border px-2 py-1 text-xs w-56',
          disabled: disabled,
          value: current,
          onChange: (ev) => {
            const d = Object.assign({}, draft);
            d[key] = ev.target.value;
            setDraft(d);
          },
        });
    return jsxs('div', { className: 'flex items-start justify-between gap-4 border-b py-2', children: [
      label,
      jsxs('div', { className: 'flex items-center gap-2', children: [
        control,
        (meta.choices && meta.choices.length)
          ? null
          : jsx('button', {
              type: 'button',
              className: 'px-2 py-1 rounded border text-xs',
              disabled: disabled || draft[key] == null,
              onClick: () => saveOne(key, current),
              children: 'Speichern',
            }),
      ] }),
    ] }, key);
  });

  return jsxs('div', { className: 'flex flex-col gap-2 p-3 text-sm', children: [
    jsx('div', { className: 'text-base font-medium', children: 'Code Intel — Einstellungen' }),
    masterOff ? jsx('div', { className: 'text-xs opacity-70', children: 'Hinweis: grep_guard ist der Master und aus — die übrigen Guards wirken nicht.' }) : null,
    error ? jsx('div', { className: 'text-xs', children: 'Fehler: ' + error }) : null,
    message ? jsx('div', { className: 'text-xs opacity-70', children: message }) : null,
    jsx('div', { className: 'flex flex-col', children: rows }),
  ] });
}

function ProjectsPage({ ctx }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [detail, setDetail] = useState(null);
  const [detailError, setDetailError] = useState(null);
  const [formName, setFormName] = useState('');
  const [formPath, setFormPath] = useState('');
  const [formError, setFormError] = useState(null);
  const [message, setMessage] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [discover, setDiscover] = useState(null);
  const [cleanup, setCleanup] = useState(null);
  const reqRef = useRef(0);
  const detailRef = useRef(0);

  function refresh() {
    const id = ++reqRef.current;
    setBusy(true);
    ctx.rest('/projects')
      .then((res) => {
        if (id !== reqRef.current) return;
        setData(res);
        setError(null);
      })
      .catch((e) => {
        if (id === reqRef.current) setError(String(e && e.message ? e.message : e));
      })
      .then(() => {
        if (id === reqRef.current) setBusy(false);
      });
  }

  useEffect(() => { refresh(); }, []);

  function openDetail(slug) {
    const id = ++detailRef.current;
    setDetailError(null);
    ctx.rest('/projects/' + encodeURIComponent(slug))
      .then((res) => {
        if (id === detailRef.current) setDetail(res);
      })
      .catch((e) => {
        if (id === detailRef.current) {
          setDetail(null);
          setDetailError(String(e && e.message ? e.message : e));
        }
      });
  }

  function backToList() {
    detailRef.current += 1;
    setDetail(null);
    setDetailError(null);
  }

  function errText(e) {
    return String(e && e.message ? e.message : e);
  }

  function createProject() {
    const name = String(formName || '').trim();
    if (!name) {
      setFormError('Name fehlt');
      return;
    }
    ctx.rest('/projects', { method: 'POST', body: { name: name, path: formPath || undefined } })
      .then((res) => {
        setFormName('');
        setFormPath('');
        setFormError(null);
        setMessage('Projekt angelegt: ' + (res.project && res.project.slug ? res.project.slug : name));
        refresh();
      })
      .catch((e) => setFormError(errText(e)));
  }

  function activate(slug) {
    ctx.rest('/projects/' + encodeURIComponent(slug) + '/use', { method: 'POST' })
      .then(() => {
        setActionError(null);
        setMessage('Aktiv: ' + slug);
        refresh();
      })
      .catch((e) => setActionError(errText(e)));
  }

  function runDiscover() {
    ctx.rest('/projects/discover')
      .then((res) => {
        setActionError(null);
        setDiscover(res);
      })
      .catch((e) => setActionError(errText(e)));
  }

  function registerCandidate(c) {
    ctx.rest('/projects', { method: 'POST', body: { name: c.name, path: c.path } })
      .then(() => {
        setActionError(null);
        setMessage('Registriert: ' + c.name);
        refresh();
        runDiscover();
      })
      .catch((e) => setActionError(errText(e)));
  }

  function previewCleanup() {
    ctx.rest('/projects/cleanup', { method: 'POST', body: {} })
      .then((res) => {
        setActionError(null);
        setCleanup(res);
      })
      .catch((e) => setActionError(errText(e)));
  }

  function runCleanup() {
    ctx.rest('/projects/cleanup', { method: 'POST', body: { dry_run: false } })
      .then((res) => {
        setActionError(null);
        setCleanup(res);
        setMessage('Gelöscht: ' + String(res.deleted || 0) + ' Dateien');
        refresh();
      })
      .catch((e) => setActionError(errText(e)));
  }

  if (!data && !error) {
    return jsx('div', { className: 'p-4 text-sm opacity-70', children: 'Lade Projekte…' });
  }
  if (!data) {
    return jsxs('div', { className: 'p-4 text-sm', children: [
      jsx('div', { className: 'text-xs', children: 'Fehler: ' + error }),
      jsx('button', {
        type: 'button',
        className: 'mt-2 px-2 py-1 rounded border text-xs',
        onClick: () => refresh(),
        children: 'Erneut laden',
      }),
    ] });
  }

  const projects = data.projects || [];
  const head = jsxs('div', { className: 'flex items-center gap-2 flex-wrap', children: [
    jsx('div', { className: 'text-base font-medium', children: 'Projekte' }),
    jsx(Badge, { text: String(projects.length) + ' Projekte' }),
    data.active_slug ? jsx(Badge, { text: 'aktiv: ' + data.active_slug }) : null,
    jsx('div', { className: 'flex-1' }),
    jsx('button', {
      type: 'button',
      className: 'px-2 py-1 rounded border text-xs',
      disabled: busy,
      onClick: () => refresh(),
      children: busy ? 'lädt…' : 'Aktualisieren',
    }),
  ] });

  if (detail && detail.project) {
    const p = detail.project;
    const git = p.git || {};
    const idx = p.index || {};
    const plans = p.plans || {};
    const bh = p.bughunt || {};
    const planDetail = p.plans_detail || {};
    const planItems = (planDetail.items || []).slice(0, 20);
    const sessionDetail = p.bughunt_detail || {};
    const sessionItems = (sessionDetail.items || []).slice(0, 20);
    return jsxs('div', { className: 'flex h-full flex-col gap-2 p-3 text-sm overflow-auto', children: [
      head,
      jsx('button', {
        type: 'button',
        className: 'px-2 py-1 rounded border text-xs self-start',
        onClick: () => backToList(),
        children: 'Zurück zur Liste',
      }),
      jsxs(Card, {
        title: p.name || p.slug,
        badge: p.active ? jsx(Badge, { text: 'aktiv' }) : null,
        children: jsxs('div', { className: 'grid grid-cols-2 gap-x-4 gap-y-1 text-xs', children: [
          ...kv('Slug', p.slug),
          ...kv('Quelle', detail.backend || p.source),
          ...kv('Ordner', (p.folders || []).join(', ')),
          ...kv('Version', p.version ? p.version.value : null),
          ...kv('Branch', git.branch),
          ...kv('Änderungen', git.dirty),
          ...kv('Ahead/Behind', String(git.ahead || 0) + '/' + String(git.behind || 0)),
          ...kv('Letzter Commit', git.head_date ? (git.head_date + ' ' + (git.head_subject || '')) : null),
          ...kv('Sprachen', ((p.stack || {}).languages || []).join(', ')),
          ...kv('Verify', (p.verify_commands || []).join('; ')),
          ...kv('Index', String(idx.bytes || 0) + ' B (' + String(p.cache_mb || 0) + ' MB)'),
          ...kv('Pläne offen/gesamt', String(plans.open || 0) + '/' + String(plans.total || 0)),
          ...kv('Findings offen', String(bh.open_findings || 0)),
        ] }),
      }),
      jsxs(Card, {
        title: 'Pläne',
        badge: jsx(Badge, { text: String(planDetail.total || 0) + ' gesamt' }),
        children: planItems.length === 0
          ? jsx('div', { className: 'text-xs opacity-70', children: 'Keine Pläne.' })
          : jsx('div', { className: 'flex flex-col gap-1 text-xs', children: planItems.map((pl) => jsxs('div', { className: 'flex items-center gap-2', children: [
              jsx(Badge, { text: pl.finished ? 'fertig' : 'offen' }),
              jsx('span', { className: 'flex-1', children: pl.goal || pl.plan_id }),
              jsx('span', { className: 'opacity-60', children: String(pl.done || 0) + '/' + String(pl.total_tasks || 0) }),
            ] }, pl.plan_id)) }),
      }),
      jsxs(Card, {
        title: 'Bughunt-Sessions',
        badge: jsx(Badge, { text: String(sessionDetail.total || 0) + ' gesamt' }),
        children: sessionItems.length === 0
          ? jsx('div', { className: 'text-xs opacity-70', children: 'Keine Sessions.' })
          : jsx('div', { className: 'flex flex-col gap-1 text-xs', children: sessionItems.map((se) => jsxs('div', { className: 'flex items-center gap-2', children: [
              jsx(Badge, { text: se.status || 'session' }),
              jsx('span', { className: 'font-mono flex-1', children: se.session_id }),
              jsx('span', { className: 'opacity-60', children: String(se.open_findings || 0) + '/' + String(se.findings || 0) + ' offen' }),
            ] }, se.session_id)) }),
      }),
    ] });
  }

  const cards = projects.map((p) => jsxs(Card, {
    title: (p.name || p.slug) + (p.active ? ' ★' : ''),
    badge: p.archived ? jsx(Badge, { text: 'archiviert' }) : null,
    children: jsxs('div', { className: 'flex flex-col gap-1', children: [
      jsxs('div', { className: 'grid grid-cols-2 gap-x-4 gap-y-1 text-xs', children: [
        ...kv('Slug', p.slug),
        ...kv('Pfad', p.path),
        ...kv('Version', p.version),
        ...kv('Branch', p.branch),
        ...kv('Sprachen', (p.languages || []).join(', ')),
        ...kv('Index', String(p.index_mb || 0) + ' MB'),
        ...kv('Pläne offen', p.plans_open),
        ...kv('Findings offen', p.findings_open),
      ] }),
      jsxs('div', { className: 'flex gap-2', children: [
        jsx('button', {
          type: 'button',
          className: 'px-2 py-1 rounded border text-xs',
          onClick: () => openDetail(p.slug),
          children: 'Details',
        }),
        p.active
          ? null
          : jsx('button', {
              type: 'button',
              className: 'px-2 py-1 rounded border text-xs',
              onClick: () => activate(p.slug),
              children: 'Aktiv setzen',
            }),
      ] }),
    ] }),
  }, p.slug || p.id));

  const createCard = jsxs(Card, { title: 'Projekt anlegen', children: jsxs('div', { className: 'flex flex-col gap-1', children: [
    formError ? jsx('div', { className: 'text-xs', children: 'Fehler: ' + formError }) : null,
    jsxs('div', { className: 'flex gap-2 flex-wrap', children: [
      jsx('input', {
        className: 'rounded border px-2 py-1 text-xs w-44',
        placeholder: 'Name',
        value: formName,
        onChange: (ev) => setFormName(ev.target.value),
      }),
      jsx('input', {
        className: 'rounded border px-2 py-1 text-xs w-64',
        placeholder: 'Pfad (Ordner)',
        value: formPath,
        onChange: (ev) => setFormPath(ev.target.value),
      }),
      jsx('button', {
        type: 'button',
        className: 'px-2 py-1 rounded border text-xs',
        onClick: () => createProject(),
        children: 'Anlegen',
      }),
    ] }),
  ] }) });

  const discoverCard = jsxs(Card, { title: 'Discovery', children: jsxs('div', { className: 'flex flex-col gap-1 text-xs', children: [
    jsx('button', {
      type: 'button',
      className: 'px-2 py-1 rounded border text-xs self-start',
      onClick: () => runDiscover(),
      children: 'Discovery starten',
    }),
    discover
      ? jsx('div', { className: 'opacity-70', children: String(discover.count || 0) + ' Kandidaten' + (discover.truncated ? ' (gekürzt)' : '') })
      : null,
    discover && discover.candidates && discover.candidates.length
      ? jsx('div', { className: 'flex flex-col gap-1', children: discover.candidates.slice(0, 20).map((c) => jsxs('div', { className: 'flex items-center gap-2', children: [
          jsx('span', { className: 'font-mono flex-1', children: c.path }),
          c.already_registered
            ? jsx(Badge, { text: 'registriert' })
            : jsx('button', {
                type: 'button',
                className: 'px-2 py-1 rounded border text-xs',
                onClick: () => registerCandidate(c),
                children: 'Registrieren',
              }),
        ] }, c.path)) })
      : null,
  ] }) });

  const cleanupCard = jsxs(Card, { title: 'Cache-Cleanup', children: jsxs('div', { className: 'flex flex-col gap-1 text-xs', children: [
    jsx('button', {
      type: 'button',
      className: 'px-2 py-1 rounded border text-xs self-start',
      onClick: () => previewCleanup(),
      children: 'Vorschau',
    }),
    cleanup
      ? jsx('div', { children: 'Kandidaten: ' + String(cleanup.count || 0) + ' (' + String(cleanup.bytes || 0) + ' B)' + (cleanup.dry_run ? '' : ' — gelöscht: ' + String(cleanup.deleted || 0)) })
      : null,
    cleanup && cleanup.dry_run && cleanup.count > 0
      ? jsx('button', {
          type: 'button',
          className: 'px-2 py-1 rounded border text-xs self-start',
          onClick: () => runCleanup(),
          children: 'Wirklich löschen',
        })
      : null,
    cleanup && cleanup.items && cleanup.items.length
      ? jsx('div', { className: 'flex flex-col gap-0.5', children: cleanup.items.slice(0, 10).map((it) => jsx('div', { className: 'font-mono', children: String(it.reason) + ' ' + String(it.path) }, it.path)) })
      : null,
  ] }) });

  return jsxs('div', { className: 'flex h-full flex-col gap-2 p-3 text-sm overflow-auto', children: [
    head,
    error ? jsx('div', { className: 'text-xs', children: 'Fehler: ' + error }) : null,
    detailError ? jsx('div', { className: 'text-xs', children: 'Detail-Fehler: ' + detailError }) : null,
    message ? jsx('div', { className: 'text-xs opacity-70', children: message }) : null,
    actionError ? jsx('div', { className: 'text-xs', children: 'Fehler: ' + actionError }) : null,
    createCard,
    discoverCard,
    cleanupCard,
    projects.length === 0
      ? jsx('div', { className: 'text-xs opacity-70', children: 'Keine Projekte registriert.' })
      : jsx('div', { className: 'flex flex-col gap-2', children: cards }),
  ] });
}

function register(ctx) {
  const disposers = [];
  disposers.push(ctx.registerMany([
    {
      id: 'page',
      area: ROUTES_AREA,
      data: { path: '/code-intel' },
      render: () => jsx(CodeIntelPage, { ctx }),
    },
    {
      id: 'nav',
      area: SIDEBAR_NAV_AREA,
      data: { path: '/code-intel', label: 'Code Intel', codicon: 'pulse' },
    },
    {
      id: 'projects-page',
      area: ROUTES_AREA,
      data: { path: '/projects' },
      render: () => jsx(ProjectsPage, { ctx }),
    },
    {
      id: 'projects-nav',
      area: SIDEBAR_NAV_AREA,
      data: { path: '/projects', label: 'Projekte', codicon: 'repo' },
    },
  ]));
  if (typeof ctx.registerSettingsPage === 'function') {
    disposers.push(ctx.registerSettingsPage({
      id: 'settings',
      title: 'Code Intel',
      icon: 'settings-gear',
      order: 0,
      render: () => jsx(CodeIntelSettings, { ctx }),
    }));
  }
  if (typeof ctx.onDispose === 'function') {
    ctx.onDispose(() => {
      disposers.forEach((d) => { if (typeof d === 'function') d(); });
    });
  }
}

export default {
  id: PLUGIN_ID,
  name: 'Code Intel',
  register,
};
