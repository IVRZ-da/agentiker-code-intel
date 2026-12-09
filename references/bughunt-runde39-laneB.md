# Lane B — Verträge, Guard, Fehlerkanäle (Runde 39)

Repo: /home/jo/dev/plugins/code_intel @ c2c9d98 (0.6.102), Python 3.13.5.
Alle Messungen im Frischprozess: `env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins /home/jo/.hermes/hermes-agent/venv/bin/python3 <probe>`.
Probes: `~/.hermes/cache/scratch/r39/laneB/probe_*.py`, `classify_pnf.py`, `regress_line.py`.
Aufrufweg in allen Probes = echte Registrierung (`_register_ast_tools` + `register_lsp_tools` in eine
FakeCtx) bzw. die echten Namespace-Handler aus `ns.build_tool_specs` — also Host-Sicht, nicht Live-Gateway-Cache.

---

## B1 — `type_hierarchy`: beide Fehlermeldungen vertauscht (Existenz ↔ Sprache)

- **Severity:** P2
- **Datei:** `lsp/tools_core.py:848-853`
- **Root-Cause:**
  ```
  848  if not target.exists():
  849      return fmt_err("Could not auto-detect language")     # Pfad fehlt -> Sprachfehler
  ...
  852  if not lang:
  853      return fmt_err(f"Path not found: {path}")            # Pfad existiert -> "nicht gefunden"
  ```
  Die zwei `if`-Zweige tragen die jeweils andere Meldung. Der Aufrufer bekommt in beiden
  Fällen eine Diagnose, die ihn auf die falsche Fährte schickt (Tippfehler suchen vs.
  Sprache/LSP prüfen).
- **Fix-Skizze:** Zweige tauschen; für `not lang` analog `lsp/extra/completion.py:73`
  (`"Could not auto-detect language"`) plus `language=`-Hinweis, für den Existenzfall
  `tools/path_hints.path_error(path)` (liefert Kandidaten) statt nacktem `fmt_err`.
  Historie: R23 (Zeile 114) hat das Spiegelbild notiert (`path=<Verzeichnis>` →
  „Could not auto-detect language"), die Umkehrung für einen *fehlenden* Pfad ist neu.
- **Beleg (live, format=json):**
  ```
  [A] type_hierarchy /scratch/.../does_not_exist.py (fehlt)
      -> {"status":"error","error":"Could not auto-detect language"}
  [B] type_hierarchy /scratch/.../sample.unk (existiert, Endung unbekannt)
      -> {"status":"error","error":"Path not found: /home/jo/.hermes/cache/scratch/r39/laneB/sample.unk"}
  ```

## B2 — `code_action apply_index` außerhalb des Bereichs → `Path not found`

- **Severity:** P3, **seit R8-36/R9B-06 offen** (0.6.102 unverändert; hier erstmals live belegt)
- **Datei:** `lsp/extra/actions.py:174-175`
- **Root-Cause:** `if apply_index < 0 or apply_index >= len(actions): return fmt_err(f"Path not found: {path}")`.
  Ein Indexfehler des Aufrufers (0-basiert, `len(actions)` bekannt) wird als Pfadproblem
  gemeldet; der Pfad existiert und wurde eine Zeile vorher schon geprüft.
- **Fix-Skizze:** `f"apply_index {apply_index} out of range (0..{len(actions)-1}); re-run without apply_index to list actions"`, Klasse `invalid_argument` statt `path`.
- **Beleg (live, mit gestubbter Bridge, die genau 1 Action liefert — sonst greift der
  `not actions`-Zweig vorher):**
  ```
  apply_index=5  -> "Path not found: /home/jo/dev/plugins/code_intel/_fmt.py"
  apply_index=-1 -> "Path not found: /home/jo/dev/plugins/code_intel/_fmt.py"
  ```
  (Datei existiert, `code_action` listet für dieselbe Datei `found:false` sauber.)

## B3 — `Path not found` als Sammelmeldung: 5 falsche von 60 Fundstellen

- **Severity:** P2 (Klasse), **seit R8-36 bekannt/offen** (R8-36 nannte LSP-Ausfall und
  `apply_index`, nicht `not lang`); Zählung hier erstmals über den ganzen Baum.
- **Dateien (falsch klassifiziert, Pfad existiert nachweislich):**
  | Datei:Zeile | Bedingung | echte Ursache |
  |---|---|---|
  | `lsp/extra/actions.py:146` | `bridge is None or not bridge.ensure_initialized()` | kein LSP-Server / Init-Fehler |
  | `lsp/extra/actions.py:175` | `apply_index < 0 or >= len(actions)` | Indexfehler (B2) |
  | `lsp/call_hierarchy.py:538` | `not bridge or not bridge.ensure_initialized()` | kein LSP-Server |
  | `lsp/tools_handler.py:968` | `bridge is None or not bridge.ensure_initialized()` | kein LSP-Server |
  | `lsp/tools_core.py:853` | `not lang` | Sprache unbekannt (B1) |
- **Zählung (AST-Klassifikation aller String-Konstanten, `classify_pnf.py`):**
  60 Treffer in Produktivcode; **50** stehen hinter `exists()/is_file()/is_dir()` (echt),
  **5** hinter einer anderen Bedingung (falsch), 5 sind Doku/Formatter
  (`hooks.py:157` Docstring, `tools/graph_analysis.py:33` korrekt gespiegelter Helper,
  `tools/path_hints.py:1/135/136` Message-Builder). Zusätzlich 1 *invertierter* Fall: B1.
  Per `search_files` (Rohzahl inkl. Tests): 92 Treffer, davon 28 in `tests/`.
- **Zusatz:** Keine der 5 falschen Stellen nutzt `tools/path_hints.path_error()`
  (Kandidaten + Tipp) — der Aufrufer bekommt weder Kandidaten noch nächsten Schritt.
- **Fix-Skizze:** Drei eigene Meldungen einführen (`no_lsp_server:<lang>`,
  `lsp_init_failed:<lang>`, `unknown_language:<path>`), `path_error()` nur im
  `exists()`-Zweig; Test der die 5 Stellen gegen den Existenz-Guard prüft (AST-Test).
- **Belege (live):** B1/B2 oben; zusätzlich `lsp/tools_core.py:853` über B1[B].
  `actions.py:146`/`call_hierarchy.py:538`/`tools_handler.py:968` sind auf dieser Box
  nicht live erreichbar (pyright + typescript-language-server installiert) — Beleg dort
  über die Guard-Bedingung im Quelltext, nicht über einen Aufruf.

## B4 — Enum-Union leakt Fremdwerte: `direction=incoming` erzeugt kaputtes Mermaid

- **Severity:** P2
- **Datei:** `namespaces.py:268-276` (`_param_meta` vereinigt Enums), `_validate_params` prüft
  danach gegen die **Gruppen**-Properties (`namespaces.py:603-646`), nicht gegen das Ziel-Op.
- **Root-Cause:** `code_graph.direction` ist für `op=dependency_graph` `LR|TD`, für
  `op=call_hierarchy` `incoming|outgoing|both`. Das ausgelieferte Schema bewirbt die Union
  `[LR, TD, incoming, outgoing, both]`; die Validierung akzeptiert deshalb für **jedes** Op
  jeden der fünf Werte. `call_hierarchy` fängt das selbst ab (explizite Prüfung, gute
  Meldung), `dependency_graph` nicht: es schreibt den Wert ungeprüft ins Diagramm.
- **Fix-Skizze:** In `_validate_params` zusätzlich gegen das Op-eigene Schema prüfen, wenn
  das Feld dort deklariert ist (Union nur für die Anzeige, nicht für die Prüfung) — oder
  `direction` in `dependency_graph` gegen `{"LR","TD"}` absichern.
  Historie: R28 hat `callers direction=LR` als „bewusst akzeptiert + als ignoriert gemeldet"
  abgehakt; `call_hierarchy` prüft inzwischen selbst (gut), `dependency_graph` benutzt den
  Fremdwert aber aktiv — der Kompromiss deckt diesen Fall nicht.
- **Beleg (live, `code_graph op=dependency_graph path=tools/ format=mermaid`):**
  ```
  direction=incoming -> {"status":"ok","text":"graph incoming\n    __init__.py --> di..."}
  direction=LR       -> {"status":"ok","text":"graph LR\n    __init__.py --> diagram..."}
  ```
  `graph incoming` ist kein gültiges Mermaid-Statement; Status ist trotzdem `ok`.
  (Gegenprobe: `op=call_hierarchy direction=LR` → `status:error`,
  `"invalid direction 'LR' — expected one of incoming, outgoing, both"`.)

## B5 — `line_guard` prüft nur `< 1`, nicht den Typ (Modus-abhängiger Vertrag)

- **Severity:** P3
- **Datei:** `_guards.py:47-55` (`value = int(raw or 0)`).
- **Root-Cause:** `int()` schluckt `True`→1, `"5"`→5, `5.9`→5 und reicht den Rohwert
  unverändert an den Handler weiter. Der Namespace-Pfad prüft dagegen `_TYPE_CHECKS[int]`
  (`namespaces.py:620-625`) und lehnt dieselben Werte ab. Derselbe Aufruf ist also im
  Legacy-Modus (`CODE_INTEL_NAMESPACES=0`) gültig und im Namespace-Modus ein Fehler.
- **Fix-Skizze:** Im Guard `isinstance(raw, int) and not isinstance(raw, bool)` verlangen,
  sonst `fmt_err("line must be an integer (got bool True)")`; kein stilles `int()`.
- **Beleg (live, `code_prepare_rename`/`code_lsp op=hover`, beide auf existierender Datei):**
  ```
  legacy  line=True  -> Success (Zeile 1)      | namespace line=True  -> error "expects line to be integer — got bool"
  legacy  line="5"   -> Success (Zeile 5)      | namespace line="5"   -> error "expects line to be integer — got str"
  legacy  line=5.9   -> Success (Zeile 5)      | namespace line=5.9   -> error "expects line to be integer — got float"
  ```

## B6 — `line_guard` bricht `**kwargs`-only-Handler und verwirft kwargs-Aufrufe

- **Severity:** P3 (latent — kein Handler der 70 hat heute eine kwargs-only-Signatur)
- **Datei:** `_guards.py:44-56`
- **Root-Cause:** `_wrapped(args=None, **kw)` liest `line` ausschließlich aus `args` und ruft
  `handler(args, **kw)` **positional**. Zwei Folgen:
  1. `handler(**kwargs)`-Form (`def h(**kwargs)`) → `TypeError: h() takes 0 positional arguments but 1 was given`.
  2. `handler(None, line=5, path=...)` → `"line is 1-based and required (got None)"`, obwohl
     `line` mitgegeben wurde.
  Die Host-Form `entry.handler(args, **kwargs)` (`tools/registry.py:1085`) ist **nicht**
  betroffen (args ist immer das Dict) — deshalb latent, aber der Wrapper deklariert die
  kwargs-Form und bricht sie.
- **Fix-Skizze:** `raw = plain.get("line", kw.get("line"))`; `return handler(args, **kw)` nur
  wenn der Handler positionale Parameter hat, sonst `handler(**{**plain, **kw})`
  (Signatur via `inspect.signature(handler)` entscheiden).
- **Beleg (live, synthetischer Handler, identische Wrapper-Benutzung wie die Registrierung):**
  ```
  def kwonly(**kwargs): ...
  line_guard({"name":"code_x","parameters":{"required":["line"]}}, kwonly)({"line":3})
     -> EXC TypeError: kwonly() takes 0 positional arguments but 1 was given
  guarded({"path":F,"line":5}) mit ctx-kwargs (task_id/session_id) -> Success   # Host-Form ok
  ```

## B7 — `_LINE_ZERO_OK` ist toter Code; Wrapper verliert `async`

- **Severity:** INFO
- **Datei:** `_guards.py:19`, `:36-42`, `:44`
- **Root-Cause:** `git_blame` steht in der Ausnahmeliste, wird aber nie erreicht: das Schema
  führt nur `path` in `required` (`code_git_blame required: ['path']`), der Guard kehrt schon
  in Zeile 36 zurück (`guarded? False` bei der echten Registrierung). `line=0` funktioniert
  bei `git_blame` also aus dem *anderen* Grund — die Ausnahme ist unbelegt und schützt nichts.
  Zweitens: `functools.wraps` + sync-Wrapper macht aus einem `async def`-Handler einen
  sync-Handler; `entry.is_async` wäre False und `dispatch` bekäme ein Coroutine-Objekt
  (`_normalize_handler_result` → `tool_result_contract`). Heute ist keiner der 70 Handler
  async (`inspect.iscoroutinefunction`: 0 Treffer) → latent.
- **Fix-Skizze:** Ausnahmeliste entfernen oder als Test gegen ein *verpflichtendes*
  `git_blame.line`-Schema absichern; async-Handler im Guard per `asyncio`-Wrapper
  weiterreichen (`if inspect.iscoroutinefunction(handler): async def _wrapped(...)`).

## B8 — Fehlerhinweis nennt im Legacy-Modus einen unbrauchbaren Aufruf

- **Severity:** P3
- **Datei:** `_guards.py:21-24` (`_LINE_HINT = '... code_search op="symbols" ...'`)
- **Root-Cause:** Der Guard feuert in beiden Modi. Im Namespace-Modus läuft vorher die
  Namespace-Prüfung (`namespaces.py:858-869`) mit demselben, dort **korrekten** Hinweis — der
  Guard-Text ist dort unerreichbar. Erreichbar ist er nur im Legacy-Modus, wo `code_search`
  das AST-Suchtool ohne `op`-Semantik ist: der Hinweis führt zu einem Tree-sitter-Fehler.
- **Fix-Skizze:** Hint abhängig vom Registrierungsmodus setzen
  (`code_symbols path=...` im Legacy-Modus) oder den Text neutral halten
  ("list declarations with the symbols op of this toolset").
- **Beleg (live, Legacy-Handler `code_search` aus der echten Registrierung):**
  ```
  code_search({"path": F, "op": "symbols"})
  -> "Invalid tree-sitter query: Invalid syntax at row 0, column 0. Fuer einen Symbolnamen
      in dieser Datei: op="symbols" path="..." pattern=""."
  ```
  (Namespace-Modus `code_search op=symbols path=F` → korrekte Symbolliste.)

## B9 — `status: ok` ohne Ergebnisfeld bei unbekannter Sprache

- **Severity:** P3, **seit R32-C5 bekannt/offen** (dort für `path=<Verzeichnis>`; hier für
  eine existierende Datei mit unbekannter Endung reproduziert)
- **Dateien:** `lsp/heuristics.py:256` und `:338` (Quelle der Fallback-Antwort)
- **Root-Cause:** Die Fallback-Zweige liefern `fmt_ok({path, method:"fallback", warning:...})`
  ohne das Feld, das der Op-Name verspricht (`references`/`definitions`/`symbols`). Ein Agent,
  der `data["references"]` liest, bekommt `KeyError`/`None` — und `ok` sagt "hat geklappt".
- **Fix-Skizze:** Im Fallback `fmt_ok({..., "references": [], "count": 0, "unsupported": true})`
  oder `status:"unsupported"` statt `ok`.
- **Beleg (live, existierende Datei `sample.unk`):**
  ```
  code_lsp op=references  -> {"status":"ok","path":".../sample.unk","method":"fallback",
                              "warning":"Unsupported language for ..."}     # kein "references"
  code_lsp op=definition  -> {"status":"ok","path":".../sample.unk","method":"fallback",
                              "warning":"Unsupported language for ..."}     # kein "definitions"
  ```

## B10 — `code_index`: 0 indizierte Dateien meldet `ok` ohne Hinweis

- **Severity:** P3
- **Datei:** `tools/knowledge_graph.py:153-160`
- **Root-Cause:** Nach dem Datei-vs-Verzeichnis-Guard (R33-A4) wird `files_indexed: 0` als
  Erfolg zurückgegeben. Ein Verzeichnis, das nur nicht unterstützte Endungen enthält, ist
  von einem leeren Projekt nicht zu unterscheiden; `rescan`/`edges` helfen nicht.
- **Fix-Skizze:** Bei `files_indexed == 0`: `status:"partial"` (oder `warning`), plus
  `files_seen`/`unsupported_extensions` aus dem Scanner.
- **Beleg (live):** Verzeichnis mit einer `a.txt`:
  ```
  {"status":"ok","project":".../txtonly","cache":"...","files_indexed":0,"edges":0,"rescan":false}
  ```
  (leeres Verzeichnis liefert exakt dieselbe Antwort.)

## B11 — `call_hierarchy`: `max_depth` wird still auf 5 gekappt

- **Severity:** P3
- **Datei:** `lsp/call_hierarchy.py:533` (`max_depth = min(max_depth, 5)`)
- **Root-Cause:** Die Kappung ist weder im Ergebnis noch als Warnung sichtbar. Ein Aufruf mit
  `max_depth=10` sieht aus wie ein Aufruf mit `max_depth=2`; der Aufrufer glaubt, die Tiefe
  sei eingehalten worden.
- **Fix-Skizze:** `cap`-Objekt wie bei `code_search` (`truncated: {"of":10,"applied":5,"hint":...}`)
  oder mindestens `warnings: ["max_depth capped at 5"]` + `max_depth` im Payload.
- **Beleg (live, `code_graph op=call_hierarchy path=namespaces.py line=879`):**
  ```
  max_depth=2  -> status=partial, keys=[status,path,line,direction,incoming,outgoing,rendered,warnings], kein max_depth
  max_depth=10 -> identische Antwort (kein Hinweis auf Kappung)
  ```

## B12 — Regression R38-04: `applied: false` mit Status-Success, keine Warnung

- **Severity:** P3 (bekannt, hier nur Regressionszahl)
- **Datei:** `lsp/extra/actions.py:174-200`
- **Beleg (live, gestubbte Bridge liefert eine Action ohne `edit`/`command`, `apply_index=0`):**
  ```
  ✅ Success | applied: False | action: {'title': 'organize imports', 'kind': 'source.organizeImports'}
  ```
  Kein `warning`, kein `applied_count`, kein `status: partial` — der Aufrufer sieht "Success"
  und muss selbst erkennen, dass nichts geschrieben wurde.

---

## Widerlegt (gemessen, kein Befund)

| Behauptung | Messung | Ergebnis |
|---|---|---|
| Ein gültiger Host-Aufruf wird vom Guard abgewiesen | 17 guarded tools, `handler(args_dict, task_id=…, session_id=…)` | 17/17 Success — Host-Form (`registry.py:1085`) unbetroffen |
| Doppeltes Wrappen stapelt Guards | `line_guard(schema, line_guard(schema, h)) is h` | `True` (Flag `_line_guarded` greift) |
| `required`-Felder werden nicht validiert | 68 von 70 Tools haben `required`; Aufruf mit leerem Payload je Op | 0 Ops ohne Fehler — alle melden das fehlende Feld |
| Das Gruppen-Schema bewirbt Felder, die kein Op deklariert | `_param_meta`-Provenienz über alle 7 Gruppen, 105 Properties | 0 Ghost-Properties |
| Ein `required`-Feld fehlt im Gruppen-Schema | Vergleich Op-`required` vs. Gruppen-`properties` | 0 Treffer |
| Typkonflikte zwischen Ops (verschiedene `type` bei gleichem Feldnamen) | alle Gruppen, alle Properties | 0 Konflikte |
| Gekappte Suche ohne Hinweis | `code_search op=search query=def limit=0` (5643 B) | `status: partial`, `truncated: {dropped:10, of:50, hint:…}` — sichtbar |
| `format` als Ausgabemodus kollidiert mit Op-eigenem `format` | `format=panel` auf allen 7 Gruppen | 7/7 wirkt (Panel-Ausgabe); `format=json` bleibt an `dependency_graph` durchgereicht |
| Merged-Enum leakt grundsätzlich still | `call_hierarchy direction=LR` | abgelehnt mit präziser Meldung (nur `dependency_graph` ungeschützt, s. B4) |
| R38-03 (line=0/negativ) ist zurück | 17 guarded tools mit `line=0`; 17 Ops mit `required:line` im Namespace | 17/17 bzw. 17/17 abgewiesen (`needs a 1-based line`) |
| Async-Handler werden vom Guard gebrochen (aktuell) | `inspect.iscoroutinefunction` über alle 70 registrierten Handler | 0 async → nur latent (B7) |

Hinweis zu B4/B9: `_ensure_status` stuft `truncated` korrekt auf `partial` hoch
(`namespaces.py:404-418`) — die Statuskanäle, die *kappen*, sind sauber; offen sind die
Fälle, in denen gar nichts passiert (B9-B12).
