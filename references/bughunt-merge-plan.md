# Phase 2: bughunt → code_intel — Merge-Plan

Stand: 2026-12-21 · Basis: code_intel **0.6.153**, scout **0.6.72**
Plan: `scout-konsolidierung` (Task `bughunt-merge-konzept`)

Ziel: Die letzte verbliebene Scout-Domain (`bughunt`, 14 Ops, 1 Dispatcher) wird
als **8. Namespace-Dispatcher `bughunt`** in `agentiker-code-intel` integriert.
Danach ist Scout leer und das Plugin wird archiviert/entfernt. Das ist das
Gegenstueck zur Phase 1 (`analysis` → code_intel, `research` → Firecrawl +
fts5_memory).

---

## 1. Namen (Dispatcher, Ops, Legacy-Tools, Toolset)

| Gegenstand | Entscheidung |
|---|---|
| Dispatcher-Tool | `bughunt` (unveraendert; Doku/Beispiele in Skills bleiben gueltig) |
| Ops (14, unveraendert) | `start`, `finding`, `list`, `close`, `delete`, `scan`, `triage`, `verify`, `fix`, `report`, `export`, `history`, `pattern`, `stats` |
| Toolset | `agentiker_code_intel` (derselbe wie die 7 Dispatcher; ein Plugin = ein Toolset) |
| Legacy-Einzel-Tools | `bug_hunt_<op>` (mit Unterstrich, exakt wie bisher), nur mit `CODE_INTEL_NAMESPACES=0` zusammen mit den 70 `code_*`-Legacy-Tools registriert |
| Namespace-Gruppe | `namespaces.GROUPS["bughunt"]` mit `ops=[...]`; `op`→Legacy-Name ueber Gruppen-Praefix-Tabelle (`bughunt`→`bug_hunt_`), NICHT ueber die `code_<op>`-Regel |
| Manifest `provides_tools` | + `bughunt` (8 Eintraege) |
| `usage.py` | `is_code_intel_tool`: `bughunt` exakt + Praefix `bug_hunt_`; Firecrawl bleibt; Legacy-Zeilen mit `plugin=scout` bleiben historisch stehen |
| Skill-/Doku-Namen | Skill-Bundling bleibt `agentiker-code-intel`; bughunt-Inhalt kommt als Abschnitt/Referenz dazu (kein zweiter Plugin-Skill) |

Begruendung: Der Dispatcher-Name `bughunt` und alle `op`-Werte bleiben gleich —
alle Kuratierungen, Skills, Erinnerungen und Log-Auswertungen, die `bughunt(op=…)`
nennen, funktionieren ohne Umschreibung weiter. Nur die Plugin-Zuordnung
(Scout → code_intel) und toolset-interne Legacy-Namen sind neu.

**Nicht** uebernommen: alte Scout-Sektion `[SCOUT]` im Prompt (siehe §4),
`research`-/`analysis`-Bezuege, `SCOUT_NAMESPACES`-Schalter (nur noch
`CODE_INTEL_NAMESPACES`).

---

## 2. Hooks

Scout registriert heute (plugin.yaml): `on_session_finalize`, `post_tool_call`,
`pre_llm_call`. Code_intel hat: `on_session_end`, `pre_llm_call`,
`post_tool_call`, `pre_tool_call`.

| Hook | Verhalten im Merge | Begruendung |
|---|---|---|
| `pre_tool_call` | unveraendert code_intel-Guard; bughunt bringt keinen mit | Scout hatte keinen |
| `post_tool_call` | code_intel-Usage bleibt; **bughunt_post_hook zusaetzlich** in derselben Registrierung (Reihenfolge: Usage zuerst, dann bughunt) | Auto-Pattern-Deduktion (`bughunt_hooks.on_post_tool_call`) und Auto-Findings aus `code_review(op="security_scan")` muessen weiter laufen |
| `pre_llm_call` | **kein zweiter Hook-Handler**: die bughunt-Intent-/Steuerungslogik wandert in den bestehenden `hooks.py`-Pfad (`on_pre_llm_call`, Intent-Hinweis + Steering) | Der Host ruft pro Hook-Name alle Handler; ein zweiter Handler riskiert doppelte/konkurrierende Hinweise. Ein Hint-Pipeline bleibt |
| `on_session_end` | nicht benutzen (feuert laut Scout-Befund nach JEDEM Turn) | Persistenz-Snapshot nur einmal bei Session-Ende |
| `on_session_finalize` | **+** `bughunt_memory.on_session_end` (Persistenz in fts5_memory) | Neuer Hook in `provides_hooks` deklarieren; Host akzeptiert ihn (Scout nutzt ihn live) |

- `plugin.yaml` `provides_hooks`: `on_session_end`, `pre_llm_call`,
  `post_tool_call`, `pre_tool_call`, **`on_session_finalize`**.
- Kein `SCOUT_TOOL_TIMEOUT` mehr; code_intel-Tool-Aufrufe aus bughunt nutzen
  weiter `scout.shared.tool_call`-Logik (→ `bughunt/_compat/tool_call.py`),
  Timeout-Env `ANALYSIS_TOOL_TIMEOUT` / `SCOUT_TOOL_TIMEOUT` bleiben als
  Alias lesbar (Rueckwaertskompatibilitaet fuer bestehende verify-Skripte).
- **Uebergangsfenster (wichtig):** solange Scout UND code_intel beide geladen
  sind, wuerden `pre_llm_call`/`post_tool_call`/`on_session_finalize` doppelt
  laufen (doppelte Usage-Zeilen, doppelte Persistenz). Reihenfolge beim
  Release: code_intel mit bughunt deployen **waehrend Scout deaktiviert ist**
  (`hermes plugins disable agentiker-scout` → code_intel reloaden →
  Live-Probe → Scout-Verzeichnis entfernen). Ein paralleler Doppelbetrieb ist
  zu vermeiden, nicht per Flag zu entschaerfen.

---

## 3. Store und Pfade

| Was | Alt (Scout) | Neu (code_intel) | Kompatibilitaet |
|---|---|---|---|
| Plugin-Daten-Wurzel | `~/.hermes/plugin-data/agentiker-scout/bughunt/` | `~/.hermes/plugin-data/agentiker-code-intel/bughunt/` (via `_paths.plugin_data_dir("bughunt")`) | Einmalige Kopie (kein Move) durch Migrationsskript; Altordner bleibt bis Scout-Entfernung als Archiv |
| Sessions | `…/bughunt/sessions/<sid>.json` + `.lock` (200 Dateien, ~11 MB gesamt inkl. exports) | gleich, unter neuer Wurzel | Dateiformat unveraendert |
| Patterns | `…/bughunt/patterns/custom_patterns.json` (+ `.lock`) | gleich | Datei kopieren; Built-in-Patterns sind im Paket (`bughunt/data/patterns_data.json`, 67 Patterns) |
| Exports | `…/bughunt/exports/` (20 Dateien) | gleich | mitkopieren |
| Env-Override | `SCOUT_DATA_DIR` | `BUGHUNT_DATA_DIR` neu; `SCOUT_DATA_DIR` wird **weiter als Fallback gelesen** | Tests/`conftest.py` und verify-Skripte laufen zunaechst unveraendert; spaeter auf `BUGHUNT_DATA_DIR` umstellen |
| Pfadmodul | `scout/shared/paths.py` | `_paths.py`-Familie + `bughunt/_compat/paths.py` (HERMES_HOME bevorzugt, Host-Modul, sonst `~/.hermes`) | `HERMES_HOME` muss wie bei code_intel Vorrang haben (Profil-/Testisolation) |
| fts5-Memory | `scope="bughunt"`, bisherige `origin`-Form, DB `~/.hermes/fts5_memory/memory.db` | unveraendert | Kein Migrationsschritt; bestehende bughunt-Eintraege bleiben auffindbar. Schalter `SCOUT_MEMORY_BACKEND=fts5|off` bleibt als Alias (zusaetzlich `BUGHUNT_MEMORY_BACKEND`) |
| Usage-Log | `~/.hermes/logs/plugin-usage.jsonl`, Format `{ts,plugin,tool,op,status}` | gleiche Datei, `plugin="code_intel"` fuer neue bughunt-Aufrufe | Historische `plugin="scout"`-Zeilen bleiben; `plugin_adoption.py` zaehlt beide (Update in `bughunt-release`) |
| Session-CWD-Aufloesung | relativ zum Prozess-cwd | code_intel `_paths.resolve_session_relative_path` (state.db `sessions.cwd`) nutzen | Verbessert relative Pfade in `bughunt(op="scan", path="src/…")` |

Migrationsskript (neu, unter `~/.hermes/scripts/bughunt_store_migrate.py`):
- kopiert `plugin-data/agentiker-scout/bughunt/{sessions,patterns,exports}`
  nach `plugin-data/agentiker-code-intel/bughunt/…` (idempotent, `--dry-run`,
  keine Loeschung), prueft Dateizahlen (200 sessions, 2 patterns, 20 exports);
- laeuft im Deploy-Schritt von `bughunt-release` **vor** dem Scout-Abbau und
  wird danach read-only gegengeprueft.

---

## 4. Code-Zuschnitt, Skill, Doku und Memory

### Code
- `scout/bughunt/` → `code_intel/bughunt/` (Modulnamen `bughunt/core/*`,
  `bughunt/tools/*`, `bughunt/data/*` unveraendert; interne relative Importe
  bleiben).
- Abhaengige Scout-Shared-Module (`scout.bughunt` importiert derzeit
  `scout.shared.{paths,patterns,grep_batch,registry,result,regex_scan,
  scan_paths,framework_detector,tool_call}` sowie `scout._fmt` und
  `scout.bughunt.core.tracking`) → `code_intel/bughunt/_compat/`
  (paths, patterns, registry, result, grep_batch, regex_scan, scan_paths,
  tool_call, fmt). Keine neue Top-Level-Kollision mit code_intel-Modulen.
- **Framework-Erkennung nicht doppeln:** `scout/shared/framework_detector.py`
  wird durch einen duennen Adapter auf `code_intel/tools/framework_detect/`
  (bzw. `code_meta op=framework`) ersetzt; der Scout-Detektor-Code wird nicht
  mitkopiert. Die 30+ YAML-Regeln liegen in code_intel (`data/rules/`) bereits
  vor; falls eine Regel fehlt, in code_intel ergaenzen statt Second Copy.
- Registry/Schema: `bughunt/data/tool_schemas.json` bleibt Quelle der
  14 Op-Schemas; der Dispatcher wird ueber `namespaces.GROUPS["bughunt"]`
  gebaut (Union-Schema wie die 7 bestehenden Gruppen, `op`-Enum aus der
  JSON). `scripts/gen_tool_registry.py`-Aequivalente/README/Manifest in
  code_intel nachziehen.
- Intent-Hinweis (`bughunt`-Schluesselwoerter: bug/fehler/scan/pattern/
  triage/verify/fix…): in `hooks.py` (bestehende `_CODE_INTENT`/
  `_ANALYSIS_INTENT`-Regexe) ergaenzen; kein separates Intent-Modul.

### Skills / Referenzen
- `code_intel/skills/SKILL.md` bekommt einen Abschnitt „bughunt (Dispatcher
  `bughunt`)“ mit den 14 Ops + Beispielen (`bughunt(op="start"|"scan"|…)`).
- `scout/skills/SKILL.md` (Bughunt-Content, ~1.300 Zeilen) und
  `scout/skills/framework-detection.md` werden nach `code_intel/skills/references/`
  uebernommen und entstaubt (Scout→code_intel, keine `[SCOUT]`-/research-
  Reste); die 30+ Rundenberichte `scout/skills/references/bughunt-runde*.md`
  wandern als Archiv nach `code_intel/references/bughunt-legacy/` (oder
  bleiben im archivierten Scout-Repo; nicht im aktiven Skill-Bundle).
- Kuratierte Host-Skills unter `~/.hermes/skills/` (z.B.
  `software-development/bug-hunt`, `general/agentiker-scout` falls vorhanden)
  werden auf „code_intel, Dispatcher `bughunt`“ umgeschrieben; die Tool-Aufrufe
  selbst (`bughunt(op=…)`) bleiben textgleich. `.archive` bleibt unberuehrt.
- Erinnerungs-Eintraege (fts5_memory, SOUL/MEMORY-Zeiger) mit
  `agentiker-scout`/`Scout-Plugin` werden im Task `bughunt-scout-entfernen`
  auf code_intel umgeschrieben; `scope="bughunt"`-Eintraege bleiben.

### System-Prompt / Steering
- Die Scout-Sektion `register_system_prompt_section("scout", _STEERING_TEXT)`
  wird nicht uebernommen; ihr bughunt-relevanter Inhalt (Hinweis auf
  `bughunt(op=…)`, Presets, `scan`/`triage`/`verify`-Kette) wird in die
  bestehende code_intel-Steering-Sektion (`_register_steering_section`)
  integriert. Kein zweiter Fremd-Namespace-Name `[SCOUT]` mehr im Prompt.

### Memory
- `persist_bughunt` + `search_memory`/`memory_available` + `on_session_end`
  (Session-Finalize) nach `code_intel/bughunt/_compat/memory.py` (oder in
  code_intel-Memory-Modul), Scope/Origin wie bisher (§3).
- Die Persistent-Write-Pfade bleiben direkt ueber
  `from fts5_memory.store import Store` (kein Honcho) und damit unabhaengig
  davon, dass code_intel das Schwester-Plugin ist.

---

## 5. Schema-/Token-Budget (Entscheidung)

Gemessen (Audit, Stand 0.6.153):

| Plugin | Dispatcher | Zeichen | Tokens (chars/4) | Gate |
|---|---:|---:|---:|---|
| code_intel | 7 | 19.397 | 4.849 | `--max-eager 4900` |
| scout (bughunt) | 1 | 5.759 | 1.440 | 1 Tool |
| **Summe (Plan)** | **8** | **25.156** | **6.289** | — |
| **Implementierung 0.6.154 (gemessen)** | **8** | **25.826** | **6.456** | **`--max-eager 6600`** |

**Entscheidung (umgesetzt):** Das harte Token-Gate in `scripts/pre-commit-hook`
und die Doku defaults in `scripts/assert_audit.py` wurden auf **6.600 Tokens**
angehoben (Headroom 144 Tokens ≈ 2,2 %). Die Messung nach dem Merge ergab
25.826 Zeichen / 6.456 Tokens: das Dispatcher-Union-Schema (14 Ops, geerbte
Params) ist 670 Zeichen groesser als das fruehere Scout-Single-Schema
(5.759 → 6.429 Zeichen). Begruendung: Die Konsolidierung veraendert das
Gesamt-Envelope (code_intel + scout) nicht — 6.456 Tokens sind die Summe beider
Plugins im Kontext; ein 8. Dispatcher muss in dieses Budget passen. Alternativen
(Schema-Kompression oder bughunt-Schema ohne Param-Metadaten) wurden verworfen,
weil sie Parameter-/Fehlermeldungsqualitaet kosten und der Gewinn (zweites
Plugin weg) gerade im nicht doppelten Schema liegt.
- Tests/Asserts, die `7 Tools`/`4.900` nennen, werden auf 8/6.400 nachgezogen
  (`tests/test_*schema*`, `scripts/assert_audit.py`-Beispiele, Skill-Text).
- Nach dem Merge: `scripts/tool_schema_audit.py` prueft 8 Dispatcher,
  `total_tokens ≤ 6.600`, `eager_tokens` sinkt (mehr Deferred? nein: alle
  Dispatcher bleiben eager-faehig wie bisher).

---

## 6. Tests / Gates

- `scout/tests/test_bughunt/` (komplett, ~40 Dateien) wandert nach
  `code_intel/tests/test_bughunt/`; `conftest.py`-Fixtures fuer
  `SCOUT_DATA_DIR`-Isolation werden in die code_intel-`conftest.py` uebernommen
  (weiter ueber `BUGHUNT_DATA_DIR`/`SCOUT_DATA_DIR` in tmp-Dirs).
- `scripts/pre-commit-hook` `MODULE_TEST_MAP`: bughunt-Module → Tests;
  code_intel-Gates bleiben (Ruff, Manifest, Schema-Budget 6.400, Coverage
  ≥90 %; bughunt-Code muss die 90 % erreichen, sonst gezielt Tests ergaenzen).
- Manifest-/Katalog-Tests: 8 Dispatcher, 72+14=86 Ops, `provides_tools`
  enthaelt `bughunt`; `CODE_INTEL_NAMESPACES=0`-Modus: 70+14 Legacy-Tools.
- Namens-/Kollisionstests: keine zwei Dispatcher/Handler mit gleichem Namen;
  `bughunt`-Ops decken `tool_schemas.json` 1:1 ab (Drift-Test).
- E2E-Frischprozess (wie `tests/test_bughunt/e2e_domains.py`): Start → Scan →
  Finding → Triage → Report → Persistenz `scope=bughunt`.

---

## 7. Risiken / offene Punkte

1. **Doppel-Hooks im Uebergang** → Deaktivierungsreihenfolge in §2; keine
   parallele Dauerloesung.
2. **Store-Kopie vs. Live-Schreibzugriff:** Waehrend des Kopierens duerfen
   keine Scans laufen (kurzes Wartungsfenster; Lock-Dateien nicht mitkopieren).
   Kopie verifizieren (Dateizahl), erst dann Scout entfernen.
3. **Coverage-Gate 90 %:** bughunt-Code ist gross (~350 KB); die bestehenden
   Tests deckten in Scout eine niedrigere Schwelle. Falls 90 % nicht sofort
   erreichbar: keine xfail/fail_under-Absenkung, sondern Tests fuer die
   ungedeckten Zweige nachziehen (Runden→Welle in `bughunt-code-intel`).
4. **`packaging`-Dependency:** Scout deklariert `packaging>=23.0,<27`; pruefen,
   ob bughunt es nach dem Merge noch importiert, sonst in code_intel
   `python_dependencies`/`pyproject.toml` aufnehmen.
5. **FR/EN-Doku:** README/SKILL von Scout duerfen nicht in code_intel
   uebernommen werden, ohne die research-/analysis-Reste zu entfernen.
6. **Archiv:** Scout-Repo bleibt als Git-Archiv bestehen; Live-Ordner und
   Plugin-Registrierung werden in `bughunt-release` entfernt.

---

## 8. Task-Zerlegung (Plan `scout-konsolidierung`, Phase 2)

| Task | Inhalt |
|---|---|
| `bughunt-merge-konzept` (dieser) | Entscheidungen Namen/Hooks/Store/Skill/Budget festhalten; Scout-SKILL-Hinweis auf Merge |
| `bughunt-code-intel` | Paket kopieren/adaptieren, 8. Dispatcher + Hook-Registrierung, Compat-Pfade, Tests, Manifest/Katalog, Budget 6.400, Deploy-Bereitschaft (Version/CHANGELOG) |
| `bughunt-scout-entfernen` | bughunt + Reste aus Scout entfernen, Skills/References/Memory-Verweise umschreiben, Scout-Repo-Archivstand taggen |
| `bughunt-release` | code_intel-Release/Deploy, Store-Kopie ausfuehren, Scout-Plugin deaktivieren + Live-Ordner entfernen, Live-Verify Katalog/Probe, Adoption-Nachmessung |
