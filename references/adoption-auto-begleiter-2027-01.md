# Adoption Auto-Begleiter — Stand 0.6.168 (Plan codeintel-auto-begleiter, 2026-12-29)

Ausgangslage (Analyse 29.12.2026): 14 von 88 Ops in 30 Tagen benutzt; 45 advanced Ops
waren im Schema unsichtbar; 6 von 8 Dispatchern deferred; 7 Editor-Ops standen im
Prompt, waren aber nicht aufrufbar. Leitentscheidung Johannes (29.12.): Token-Limits
sind nachrangig — Ziel ist Vollnutzung der sinnvollen Ops.

## Was gebaut ist (0.6.168, uncommittet in /home/jo/dev/plugins/code_intel)

| Baustein | Ort | Wirkung |
|---|---|---|
| transform_tool_result-Geruest | hooks.on_transform_tool_result, Setting transform_enabled | Haken vor der Modell-Uebernahme |
| Post-Edit-Begleiter | hooks._auto_diagnostics_line/_auto_unused_line | nach patch/write_file auf Source: Diagnostics + unused_finder-Zeile |
| callers-Anhang | policy._impact_line/_compute_impact | read_file-Ersatz endet mit `callers: sym=N — code_graph op=callers` (1 s Budget, DB-Gate) |
| Ticket-Pflicht fuer Zeilenbereiche | hooks._range_source_read_unlicensed | head/tail/sed -n auf Source blockt ohne Ticket (wie read_file offset/limit) |
| Schema voll | namespaces.build_tool_specs (core_set=all_ops) | alle 81 Ops (ohne 7 Editor-Ops) im Enum + Param-Merge; op=advanced leer |
| Prompt bereinigt | __init__._ops_uebersicht | Editor-Ops raus; bughunt-Workflow-Bullet neu |
| Alle 8 Dispatcher eager | __init__._EAGER_DEFAULT/_eager_tools/_mark_tools_eager | Default alle 8; Setting eager_tools / CODE_INTEL_EAGER_TOOLS |
| Session-Op-Tracking | usage._SESSION_OPS, usage.on_session_finalize | Bilanz-Zeile ops_distinct je Session in plugin-usage.jsonl |
| Commit-Gate | hooks.on_commit_gate | git commit mit Source-Aenderungen ohne code_review in Session -> Block |
| Merge-Konflikt-Anhang | hooks.on_transform_terminal_output | Terminal-Output mit `<<<<<<<` + Dateien + finder-Zahl |
| Auto-Index | hooks.auto_index_hint (aus policy._read_file_replacement) | Callgraph-DB bauen/aktualisieren beim ersten Repo-Kontakt je Session |
| bughunt-Trigger | hooks._INTENT_OPS Eintrag | Bug-Hunt-Auftraege -> bughunt op=start -> scan -> … |
| Nudge-Zaehler | hooks.on_nudge_post_tool_call + _nudge_take | 3 code-lose Calls in Folge -> eine Nudge-Zeile am naechsten Ergebnis, Drossel 5, max 6/Session |
| Adoption-Report | ~/.hermes/scripts/code_intel_adoption.py | ops_distinct + Reportzeile "Ops-Abdeckung" |

Budget-Zahlen (Stand t5): 8 Tools 26.817 Zeichen ~6.704 Tok (alle eager).
Limits in scripts/pre-commit-hook: chars code_edit<4.500, code_search<3.900;
Tokens eager/total<7.200, code_edit<1.100 — bewusst angehoben, Beschluss 29.12.:
Vollnutzung vor Token-Sparen.

## Schalter

- `transform_enabled` (Env CODE_INTEL_TRANSFORM, Default an) — Post-Edit-Begleiter.
- `policy_enforce` (Env CODE_INTEL_POLICY, Default an) — Policy-Middleware + Commit-Gate.
  CODE_INTEL_POLICY=0 = Ausweg fuer Policy und Commit-Gate.
- `CODE_INTEL_GREP_GUARD=0` — Shell-Guard (grep + Lese-Kommandos) aus.
- `eager_tools` (Env CODE_INTEL_EAGER_TOOLS, CSV) — Eager-Liste; Default alle 8;
  wirkt nach Gateway-Neustart.
- `ticket_ttl_min` (Env CODE_INTEL_TICKET_TTL_MIN, Default 60) — Ticket-Laufzeit.

## Bekannte Grenzen

- Session-Ops und Nudge-Zaehler leben prozessweit im Gateway; Gateway-Neustart setzt
  sie zurueck (Session-Ops nur fuer Commit-Gate und Telemetrie relevant).
- Auto-Index baut max. 1x je (Session, Repo), Budget 5 s + 0,5 s; bei Timeout kein
  Hinweis und keine Wiederholung.
- Commit-Gate prueft `git status --porcelain` im Session-cwd (2 s); kein Repo -> frei.
- Merge-Konflikt-Hinweis findet Pfade aus git-Output; unbekannter Pfad ->
  "(Datei im Output ungenannt)".
- `_ALLOWED` des Shell-Guards enthaelt `\bpytest\b` — Pfade mit "pytest" im Namen
  umgehen den Guard (Altbefund, nicht Teil dieses Plans).
- Nudge-Zeile ist eine Zeile ohne Zustellung an ein Modell, das bereits bessere
  Daten hat — bewusst weich (kein Block).

## Messplan (7 Tage, Wiedervorlage 2027-01-06)

Folgende Groessen aus ~/.hermes/scripts/code_intel_adoption.py --last 7 --json:
- `code_intel.ops_distinct` — verschiedene Ops im Fenster (Ziel: deutlich ueber 14,
  Abdeckung der 81 sichtbaren Ops).
- `code_intel.by_tool` — alle 8 Dispatcher > 0 Calls (Eager-Effekt).
- `code_near_share` / Source-grep-Anteile (`terminal.source_grep`,
  `source_search.cat_sed_source`) — Rueckgang der Umwege.
- `sessions_ohne_code` (Code-Sessions ohne code_*-Call) — Rueckgang.
- Eager-A/B: Tokens pro Turn gegen 0.6.167 (eager 1.443 Tok) vs. 0.6.168 (alle eager
  6.704 Tok) — Entscheidung Voll-eager vs. Teil-Ruecknahme ueber Setting
  eager_tools (z.B. "code_search,code_lsp,code_graph,code_edit").
- Guard-Telemetrie: Zeilen "code_intel guard blocked" je Kategorie im Journal.
- Session-Bilanzen: `event=session_ops`-Zeilen mit ops_distinct in plugin-usage.jsonl.

## Wiedervorlage

2027-01-06: 7-Tage-Messung ziehen, mit 0.6.167-Baseline vergleichen, Entscheidung
Voll-eager beibehalten / Teil-Ruecknahme per eager_tools, und ueberlegen, ob
Nudge-Schwelle (3), Drossel (5) und max/Session (6) anzupassen sind.

## Offen aus dem Plan

- t11 Release 0.6.168 (VERSION/CHANGELOG/README/SKILL, Commit, Tag, GitHub-Release).
- t12 Deploy + Aktivierung: plugin-deploy, Gateway-Neustart durch Johannes von aussen
  (Restart aus Gateway-Session ist geblockt); Aktivierungs-Check ueber
  `systemctl --user show -p ActiveEnterTimestamp --value hermes-gateway` > Commit-Zeit.
- t13 7-Tage-Messung + A/B-Entscheid (Wiedervorlage 2027-01-06).

## Release + Deploy Stand 2026-12-30 01:45 CET

- Release-Commit dd2d27f "release: 0.6.168 — Adoption: Schema voll (81 Ops), alle 8
  Dispatcher eager, Auto-Begleiter/Gates"; Tag v0.6.168 (annotiert) auf origin UND
  github gepusht; GitHub-Release:
  https://github.com/IVRZ-da/agentiker-code-intel/releases/tag/v0.6.168
- Pre-commit-Hook voll gruen: Ruft: Ruff ok, Schema-Budget 6.704 Tok / Token-Gate ok,
  validate ok, 13/14 Testdateien 215 passed, Coverage 91 %, Laufzeit-Env Python
  3.14.9 Release-Suite ok.
- `plugin-deploy code_intel`: live 0.6.167 -> 0.6.168, source @ dd2d27f112a8,
  doctor: 8 Tools / 14 Hooks, swapped, reloaded 69 Plugins.
- Live-Dir VERSION = 0.6.168; `hermes-gateway` active, aber ActiveEnterTimestamp
  2026-12-29 22:49:51 CET = VOR dem Commit. Modul-Logik (Hooks/Schema/Prompt)
  ist deshalb noch nicht aktiv.
- OFFEN (Johannes): `hermes gateway restart` von aussen (Restart aus
  Gateway-Session ist geblockt). Danach Smoke:
  1) `systemctl --user show -p ActiveEnterTimestamp --value hermes-gateway` > Commit-Zeit
     (2026-12-30 01:40 CET)
  2) code_search op=overview ok
  3) patch auf eine Source-Datei haengt `code_intel diagnostics:` an
  4) `cat <source>` im terminal wird geblockt (cat-Guard)
  5) alle 8 Dispatcher direkt im Tool-Set (kein tool_search/tool_call noetig)
  6) erster read_file-Ersatz nennt `code_intel auto-index: …`

## Release + Deploy 0.6.170 (Adoption P1+P2, 12 Tasks)

- Plan `2026-12-30-code-intel-adoption-p1-p2-6-defekte-stee` 12/12 committet
  (5c0b104 … ced05f3 + Release-Commit); Aenderungen je Task in CHANGELOG 0.6.170.
- Neu: t1 Steering, t2 Commit-Gate, t3 workspace_symbols, t4 callers, t5 Hint,
  t6 Arbeitsbaum-Diff, t7 symbol=, t8 todo_finder, t9 hot_paths, t10 Laufzeit-Importe,
  t11 Nudge nach Tool-Art, t12 grep-Guard Mehrfach/Pipeline/Loop.
- Aktivierung: Modul-Logik/Hooks gelten erst nach einem Gateway-Neustart (ausserhalb
  der Gateway-Session), Smoke-Liste wie beim 0.6.168-Abschnitt, plus:
  1) Subagenten-Steering nennt „All eight dispatchers are direct tools" (kein tool_call),
  2) `cd <repo> && git commit` blockt ohne code_review (Gate blind war D2),
  3) `grep -rn foo src/ | grep -v x` blockt (t12),
  4) `patch`-Streak (3) → Nudge nennt `code_edit op="replace_body"` (t11),
  5) `code_lsp op=definition path=… symbol=guard_write` liefert Zielzeile (t7).
- 7d-Nachmessung (Adoption, op=explain-Fehler, grep-Guard-Quote) am 2027-01-06.
