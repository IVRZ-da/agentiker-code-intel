# Bug-Hunt Runde 6 — code_intel 0.6.42 (2026-11-23)

Session: `a9d759a5-05c` · 19 Findings in der Session, 22 gezählt (3 P3/P4 nur hier dokumentiert)
Stand: Arbeitsbaum 0.6.42 **uncommitted** (HEAD = 132c4b7, 0.6.41)

---

## 0. Messumgebung — zuerst lesen

Die Tool-Shell exportiert ein `PYTHONPATH` auf ein 3.14-venv, während `python3` 3.13 ist.
Erster Lauf damit: **231 failed** — reines Artefakt (`ModuleNotFoundError: tree_sitter._binding`,
`ast_grep_py.ast_grep_py`). Kein einziger dieser Fehler war real.

Richtig gemessen:

```bash
cd /home/jo/.hermes/plugins/code_intel
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python -m pytest tests -q
```

**Baseline (wiederholt gemessen):** 3407–3409 passed, 41 skipped, 4 xfailed, ~88 s (xdist).
Nach allen Läufen: der Arbeitsbaum ist grün, sobald man `-n0` fährt — die zwei roten Tests
sind reihenfolgeabhängig (§2.2).

---

## 1. P1 — falsches Ergebnis, das wie ein richtiges aussieht

### 1.1 LSP-Server sieht nie `didChange` (ae9010be)

`lsp/bridge/server.py:1140-1142`. `open_document` sendet genau **einmal** `textDocument/didOpen`
und trägt die URI in `_open_documents` ein; der zweite Aufruf kehrt sofort zurück. Nirgends im
Produktionscode wird `textDocument/didChange` gesendet, und `close_document()` hat **null Aufrufer**.

Folge: Der Server arbeitet für die gesamte Bridge-Lebensdauer (bis Idle-Timeout 300 s) auf dem
Dateistand des ersten Aufrufs. Nach jeder Bearbeitung liefern `code_definition`,
`code_references`, `code_highlight`, `code_diagnostics` falsche Zeilennummern, Referenzen auf
gelöschten Code, „0 locations" nach einem Rename. Kein Hinweis für den Nutzer.

Fix: Versionszähler pro URI; vor dem Early-Return `mtime`/`size`/`sha1` prüfen und bei
Abweichung `didChange` mit `version+=1` senden. `_open_documents` an die Prozess-Generation binden.

### 1.2 Dispatcher poppt `format` — `dependency_graph` verliert seinen Baum (f97c5809, P2→P1)

`namespaces.py:298-300` poppt `format`/`_raw` aus **jedem** Payload. `dependency_graph`
(`tools/graph_analysis.py:237-250`) hat einen eigenen Parameter `format` (enum `mermaid|tree`)
und liest `args.get("format","mermaid")`.

Beweis (`/tmp/r6_fmtprobe2.py`):

```
{'op':'dependency_graph','path':'/tmp','format':'tree'}     -> Handler sah {'path': '/tmp'}
{'op':'dependency_graph','path':'/tmp','format':'mermaid'}  -> Handler sah {'path': '/tmp'}
{'op':'dependency_graph','path':'/tmp'}                     -> Handler sah {'path': '/tmp'}
```

Dreifacher Widerspruch: (a) Tree-Ausgabe zu 100 % unerreichbar, stiller Fallback auf Mermaid;
(b) `namespaces.py:375` überschreibt die Op-Property mit `enum [json,panel]`, ein
schema-validierender Client darf `tree` gar nicht senden; (c) `op_meta.py:81` und `op=help`
nennen weiter `format` als Op-Parameter (mermaid/tree). `jsonschema.validate(..., format='tree')`
→ REJECTED.

Fix: Steuerfeld umbenennen (`output`/`view`) **oder** nur poppen, wenn das Op-Schema keine eigene
Property `format` hat. Schema-Override und `op_meta` synchron halten.

---

## 2. P2 — stille Ausfälle

| ID | Befund | Ort |
|---|---|---|
| ae9010be → s. §1.1 | didChange fehlt | server.py:1140 |
| 8e4d0cd0 | Env-Allowlist zu eng (23 Namen): GOPRIVATE, GOFLAGS, SSL_CERT_FILE, NODE_EXTRA_CA_CERTS, SSH_AUTH_SOCK, Proxy, PYTHONPATH fehlen | server.py:24-31 |
| 97d1e7f7 | Heartbeat kann nie fehlschlagen — `except`-Zweig toter Code, hängende Server bleiben `alive` | server.py:512 |
| fdec5d73 | JSON-RPC-`error` wird verworfen → Serverfehler = „0 Treffer" | server.py:1011 |
| 80dabc8a | Pool-Lock über 60–120 s dauernde Auto-Install-Subprozesse | pool.py:102 |
| 3e578d4e | Reader-`finally` killt den **neu gestarteten** Prozess (K6 bestätigt, P3→P2) | server.py:967 |
| 2fc91a53 | `RLIMIT_AS` 4 GB verhindert JVM-Server, widerspricht `maxTsServerMemory=8192` | server.py:601 |
| 9059f012 | `format='panel'` für ~14 Ops wirkungslos (unbedingtes `fmt_json`) | export.py:162 u. a. |
| 833cef71 | `format='json'` liefert rohen Mermaid-Text statt JSON | graph_analysis.py:220 |
| 6a15a201 | Mock erfindet `status:'ok'` — 119 Assertions prüfen den Mock | conftest.py:35 |
| 8d027750 | Coverage-Gate läuft nie (`--timeout` ohne pytest-timeout, exit 4), Schwelle 60, non-blocking | pre-commit-hook:753 |
| 959e6553 | Coverage-Attribution falsch: `_fmt.py` 0 % statt 92 % | .coveragerc:2 |
| 9f9e0795 | conftest-`reset_output_mode` ist No-Op → Modus-Leak (nicht deterministisch) | conftest.py:100 |
| 42d46c4c | `_glob_to_extensions` ohne Brace-Globs: `**/*.{ts,tsx}` findet 0 Dateien | batch.py |
| 9a88fff4 | `_fmt`-Mock ersetzt jedes Panel durch JSON — Vertrag unsichtbar | conftest.py:29 |

### 2.1 K1-Korrektur: es ist SIGKILL, nicht SIGXCPU (5d3919c5)

`RLIMIT_CPU=(60,60)` setzt Soft- **und** Hard-Limit gleich. Der Kernel prüft das Hard-Limit
zuerst: `(1,1)` → **rc=-9 (SIGKILL)** nach 1,1 s; `(1,5)` → rc=-24 (SIGXCPU). Der Kommentar an
`server.py:605` ist falsch, und der Aufrufer kann Timeout / Prozess-Tod / JSON-RPC-Fehler nicht
unterscheiden, weil alle drei als `None` ankommen.

### 2.2 Der Modus-Leak ist nicht deterministisch

Drei identische Gesamtläufe: **2 failed / 0 / 0**. Unter `-n0` immer grün (3409 passed, 239 s).

Ursache: `conftest.py:88-103` implementiert den Ausgabe-Modus als **globales** Modulattribut
`_MODE`; `reset_output_mode` ist `lambda token=None: None`. Der Dispatcher setzt bei jedem Aufruf
`format=None` → `'json'` und „resettet" wirkungslos. Betroffen ist **nur**
`tests/test_code_overview.py` — weil nur `tools/overview.py:282` selbst `json_mode()` abfragt.
Ob die zwei Tests rot werden, hängt davon ab, ob xdist (`--dist loadfile`) die Datei auf einen
Worker legt, der vorher eine Dispatcher-Datei ausgeführt hat. Poison-Lauf (Modus suiteweit json)
erzeugt exakt dieselben zwei Failures, sonst keine.

Minimalbeleg:

```bash
pytest tests/test_output_mode.py::test_control_fields_do_not_reach_the_op_handler \
       tests/test_code_overview.py::TestOverviewPython::test_empty_file -q -n0 --no-cov
# -> 1 failed, 1 passed
```

---

## 3. P3 / P4 — gesammelt (nicht einzeln in der Session erfasst)

### P3
- **Verspätete Antworten sammeln sich unbegrenzt** (`server.py:1010`): Antwort nach Timeout landet
  in `_responses`, niemand holt sie ab. Reproduziert: 5 verwaiste Antworten = 5 Einträge.
- **`shutdown()` bei `_alive=False` lässt Prozess + stderr-FD zurück** (`server.py:724`): Guard steht
  vor dem Terminate-Teil; `pool.py:113` löscht den Eintrag ohne `shutdown()`. Repro: Prozess nicht
  beendet, `_process` noch gesetzt.
- **Reader-`finally` nicht exception-sicher** (`server.py:970`): Iteration über `_pending` ohne Lock
  kann werfen; der Reap (letzte Anweisung) fällt dann aus → Orphan-Prozess.
- **`cleanup_stale_bridges` ist ein garantierter No-op** (e2264654): `_last_used` wird nie
  geschrieben, `age` immer 0. Repro: `entfernt=0 (erwartet 1)`.
- **`preexec_fn` ist bei laufenden Bridge-Threads nicht fork-sicher** (`server.py:599-610`): kann
  den Start eines zweiten Language-Servers sporadisch hängen lassen.
- **`_compact_result` kann alle Daten verlieren** (`namespaces.py:283`): `{'formatted': ...}` → `{}`.
- **6000-Schwellen-Inversion** (`namespaces.py:285`): geprüft wird `len(compact)`, zurückgegeben
  `indent=2`; 5993 → 7957 Zeichen.
- **Intent-Hint ignoriert den Legacy-Modus** (`hooks.py:214`): nennt `code_search`/`code_lsp`/
  `code_graph`, die mit `CODE_INTEL_NAMESPACES=0` nicht registriert sind. `_child_steering_text`
  macht es richtig.
- **Intent-Hint als einziger Hook-Teil ohne `try/except`** (`hooks.py:252`): `reversed(messages)` auf
  einem Generator → TypeError bricht den Turn, obwohl der Code daneben „steering must never break a
  turn" vorgibt.
- **Steering behauptet pauschal „Output is JSON unless format=panel"** (`hooks.py:266`): falsch für
  die `fmt_json`-Ops und für `dependency_graph`.
- **`_param_meta` merged geteilte Parameter nach Beschreibungslänge** (`namespaces.py:226`):
  `code_graph` erbt `depth`-Beschreibung von `call_hierarchy` (Default 3), obwohl
  `dependency_graph`/`metrics` 5 meinen.
- **Testlücke**: `tests/test_output_mode.py` hat keinen Fall mit einem Op, das selbst `format`
  deklariert — und `test_unknown_format_value_does_not_break_dispatch` schreibt das Fehlverhalten
  (unbekannter Wert → still json) als Soll fest.
- **`test_fmt.py`-Docstring behauptet eine Attribution, die nicht stattfindet** (0 % im Report).
- **Mock-Signatur-Drift** (`conftest.py:35-73`): `fmt_ok(data, msg)` vs. echt `fmt_ok(data, title)`;
  `fmt_info(msg, data)` vs. `fmt_info(msg, title)`; `fmt_table` liefert `''` statt JSON-Liste;
  `fmt_markdown` strippt, echt nicht.

### P4
- **`logging.raiseExceptions = False` global** (`server.py:55`): prozessweiter Seiteneffekt,
  verschluckt Log-Fehler aller Komponenten.
- **Writer-Sentinel wird nie gesendet** (`server.py:873-878`): `put(None)` existiert nicht, der
  Writer-Thread blockiert dauerhaft auf `q.get()`.
- **`formatted` wird nur auf Top-Level entfernt** (`namespaces.py:283`).
- **Dispatcher-Schema ohne `default` für `format`** (`namespaces.py:375`); `_raw: true` ist
  schema-invalid, wird aber akzeptiert.
- **`reset_output_mode` verschluckt Fehler; `set_output_mode` steht außerhalb des `try`**
  (`_fmt.py:66`, `namespaces.py:300`).
- **Dritte `_fmt`-Mock-Kopie in `tests/test_symbols.py:190-199`**.

---

## 4. Reihenfolge für die Fix-Wellen

**Welle 1 (P1, je ein Commit):**
1. `didChange` in `open_document` (ae9010be) — größter Nutzerschaden.
2. Steuerfeld-Kollision (f97c5809) — entweder `format` nicht poppen, wenn das Op es deklariert,
   oder Schema-Override entfernen und `op_meta` korrigieren.

**Welle 2 (P2, LSP-Bridge):**
3. `RLIMIT_CPU` soft<hard + `RLIMIT_AS` anheben (5d3919c5, 2fc91a53).
4. `_send_request` unterscheidet Timeout/Tod/JSON-RPC-Fehler; Heartbeat wertet aus
   (fdec5d73, 97d1e7f7).
5. Generationszähler im Reader (3e578d4e) + `shutdown()`-Guard und `cleanup_stale_bridges`
   (P3-Sammelposten).
6. Env-Allowlist erweitern (8e4d0cd0).
7. Pool-Lock auf Dict-Operationen begrenzen (80dabc8a).

**Welle 3 (P2, Ausgabe-Modus + Tests):**
8. `fmt_json` modusabhängig, `dependency_graph` im JSON-Modus als Feld liefern (9059f012, 833cef71).
9. conftest-Mock: echter ContextVar + Reset, `status:'ok'` entfernen (9f9e0795, 6a15a201).
10. Coverage: `.coveragerc` auf auflösbare Quelle, Gate reparieren (959e6553, 8d027750).
11. `_compact_result`-Schwächen (`{}`-Verlust, Schwellen-Inversion).

**Welle 4 (P3/P4):** Sammelposten aus §3, nach Nutzen sortiert.

---

## 5. Was diese Runde nicht geleistet hat

- **Nichts gefixt.** Der Arbeitsbaum ist unverändert (0.6.42 uncommitted, HEAD 0.6.41). Alle
  Subagenten liefen mit Analyse-Auftrag.
- **Keine Absicherung durch Tests für die neuen Befunde** — jeder Fix braucht einen Test, der
  ohne den Fix rot ist (insbesondere didChange, format-Kollision, Heartbeat).
- **Der Live-Prozess fährt 0.6.41**: `code_graph format=panel` erzeugt dort noch
  „Unknown format: panel" (Beleg, dass `format` beim Handler ankommt). Live-Tests gegen 0.6.42
  sind erst nach einem Neustart aussagekräftig.
- **P0: keine gefunden.** Kein Sicherheitsleck, kein Datenverlust an Nutzerdaten.
