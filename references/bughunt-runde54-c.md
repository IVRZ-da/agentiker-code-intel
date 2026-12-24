# Bughunt Runde 54 — Achse C (Grenzargumente) — code_intel 0.6.163 (Commit 8466c8e)

Hunt-only-Runde: kein Produktcode geaendert, kein `git add`/`commit`/`checkout`.
Geprueft wurde der Stand `8466c8e` (Version 0.6.163) in Frischprozessen mit
`env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d)`.
Alle Buphunt-Faelle liefen mit eigener `BUGHUNT_DATA_DIR` (nie Live-Store),
FIFO/Binary in separatem Prozess mit `timeout 20`.

Schwerpunkt: neue Ops seit 0.6.154 (`code_search op=find`, `code_meta op=repo_map`,
`op=advanced`/`help`, `framework`, `ui_gap`, `bughunt`) sowie Klassiker
(`max_results`/`limit`, `line`/`character`, `path`, leere/Binaerdateien,
`format`-Wechsel, `cap_output`, Zaehler gegen Listenlaenge).

## Befunde

### P1 (1)

#### R54-C-01 — `find` zerlegt Umlaut-Queries falsch und liefert still 0 Treffer
- **Severity:** P1
- **Ort:** `tools/search_index.py:45` (`_TOKEN_RE`), `tools/search_index.py:350-360` (`_query_tokens`)
- **Root Cause:** `_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")` ist rein ASCII.
  Der FTS5-Index tokenisiert mit `unicode61 remove_diacritics 2` (Zeile 102-103),
  also wird Inhalt `fördern` als `fordern` und `überprüfen` als `uberprufen`
  indexiert. Die Query wird dagegen an `ö`/`ü` zerschnitten: `fördern` -> Token
  `rdern`, `überprüfen` -> `berpr`, `fen`. Der Stopword-Eintrag `für` in
  `_STOPWORDS` (Zeile 50) ist mit diesem Regex ueberhaupt nicht erreichbar.
  Ergebnis: bestehende Treffer werden mit `status: ok` und `hits: []` verschluckt.
- **Repro:** `~/.hermes/cache/scratch/r54/c/probe_a` (Log `out_a.txt` Zeilen 67-70, 78-79)
  - `code_search op=find path=<proj_basic> query="fördern"` -> `status: ok`, `tokens: ["rdern"]`, `n_hits: 0`
  - `query="überprüfen"` -> `status: ok`, `tokens: ["berpr", "fen"]`, `n_hits: 0`
  - `query="Fördern"` -> `status: ok`, `tokens: ["rdern"]`, `n_hits: 0`
  - Docs-only-Projekt (`proj_docs/notes.txt` enthaelt `fördern überprüfen`): ebenfalls 0 Treffer.
  - Gegenprobe `query="token"` -> 8 Treffer; `query="rate-limit_token"` wird korrekt zu `["rate","limit_token"]`.
- **Beobachtet vs. erwartet:** beobachtet still 0 Treffer bei vorhandenem Inhalt;
  erwartet Token, die mit dem FTS5-Tokenizer zusammenpassen (Diakritika entfernen
  bzw. Unicode-Wortzeichen nutzen) und damit Treffer fuer `fördern`/`überprüfen`.
- **Fix-Skizze:** `_query_tokens` auf Unicode umstellen (`re.compile(r"[^\W_]+", re.UNICODE)`
  oder NFKD + Combining-Zeichen entfernen + casefold) und dieselbe Normalisierung wie
  FTS5 (`remove_diacritics 2`) verwenden; zusaetzlich Test mit Umlaut-Query auf
  Umlaut-Inhalt.

### P2 (5)

#### R54-C-02 — `find`-Sprachfilter unvalidiert und case-sensitiv: `ok` + 0 Treffer, `candidate_count` fehlt
- **Severity:** P2
- **Ort:** `tools/search_index.py:458-460` (SQL `AND c.lang = ?`), `tools/search_index.py:572-575` (Schema), `tools/search_index.py:467-475` (Early-Return ohne `candidate_count`)
- **Root Cause:** `language` ist ein freier String ohne Normalisierung/Validierung.
  Der Index speichert `lang` lowercase (`python`, `typescript`). `"Python"`, `"PYTHON"`,
  `"ts"` oder `"banana"` laufen ungeprueft in `WHERE c.lang = ?` und liefern
  `status: ok` mit `hits: []`; der Early-Return bei `not rows` laesst ausserdem
  `candidate_count` weg (der Nicht-leer-Pfad hat es, Zeile 529).
- **Repro:** `~/.hermes/cache/scratch/r54/c/probe_a` (`out_a.txt` Zeilen 35-41, 74-77, 83)
  - `path=proj_basic query=token language=banana|PYTHON|Python|ts` -> `status: ok`, `n_hits: 0`, kein `candidate_count`
  - Legacy `code_find` mit `language=banana` identisch (`out_a.txt` Zeile 83)
  - `language=python` -> 6 Treffer, `language=typescript` -> 1 Treffer.
- **Beobachtet vs. erwartet:** unbekannte/anders geschriebene Sprache sieht wie
  "nichts gefunden" aus; erwartet entweder Normalisierung (`lower`), Validierung
  gegen bekannte Sprachen mit Fehlerliste oder mindestens ein Hinweis bei 0 Treffern
  mit Filter; `candidate_count: 0` auch im Early-Return.
- **Fix-Skizze:** `language = str(language or "").strip().lower()`; bekannte Sprachen
  aus `_EXT_TO_LANG.values()` validieren (unbekannt -> `fmt_err`); leeres Ergebnis
  immer mit `candidate_count: 0` und Filter-Echo zurueckgeben.

#### R54-C-03 — `repo_map`: Output-Cap zerschneidet die Map auf 81 Zeichen, Zaehler bleiben auf Vollwert
- **Severity:** P2
- **Ort:** `namespaces.py:1565-1578` (Op-Caps), `tools/op_meta.py:118` (`repo_map` => `max_items=1500, max_tokens=2000`), `_limits.py:45-48,422-426` (`MAX_OUTPUT_BYTES=8192`, `MIN_STRING_CHARS=80`, `str_max=80`), `tools/repo_map.py:385-399`
- **Root Cause:** Der Namespace-Deckel fuer `repo_map` ist `min(8192, op_meta.max_tokens*4=8000)`.
  Die eigentliche Nutzlast ist ein einziger String `map`; sobald die JSON-Antwort
  8000 Byte uebersteigt, schrumpft `cap_output` Stufe 2 alle Strings auf 80 Zeichen
  + `…`. Zurueck kommt `status: partial` mit `map` = 81 Zeichen, aber
  `estimated_tokens`/`included_files`/`dropped_files`/`elided_files` bleiben auf den
  Werten von vor der Kappung. `truncated` nennt nur `{"strings":["map"]}` ohne
  `of`/`dropped`/Byte-Angabe. Zusaetzlich widerspricht `op=help query=repo_map`
  (`limits: max_items=1500, max_tokens=2000`, siehe `out_c.txt` Zeilen 52-58) dem
  Tool-Schema, das `max_tokens` bis 20000 bewirbt (`tools/repo_map.py:427-430`).
- **Repro:** `~/.hermes/cache/scratch/r54/c/probe_b` (`out_b.txt` Zeilen 27-29, 63) und `probe_f2` (`out_f2.txt` Abschnitt f2i)
  - `proj_big` (20 Dateien, 600 Funktionen):
    - `max_tokens=2000` -> `status: partial`, `map_len=81`, `estimated_tokens=1986`, `included_files=10`, `dropped_files=10`, `truncated={"strings":["map"]}`
    - `max_tokens=5000` -> `map_len=81`, `estimated_tokens=4320`, `included_files=20`, `dropped_files=0`
    - `max_tokens=20000` -> `map_len=81`, `estimated_tokens=6060`
  - Legacy `code_repo_map` mit `max_tokens=5000` auf `proj_big` identisch (`out_b.txt` Zeile 63).
- **Beobachtet vs. erwartet:** beobachtet 81 Zeichen Map trotz Vollzaehlern und
  beworbenem 20000er-Budget; erwartet entweder eine vollstaendige, dem `max_tokens`
  entsprechende Map (Cap muss zum Parameter passen) oder ehrliche, konsistente
  Zaehler plus `truncated.of/dropped`/Byte-Groesse und keinen 80-Zeichen-Schnitt der
  Hauptnutzlast.
- **Fix-Skizze:** `repo_map`-Caps in `op_meta.py` an den Parameter koppeln (z.B.
  `max_tokens` fuer Antwortgrenze nicht 2000, oder `map` von der generischen
  80-Zeichen-String-Kappung ausnehmen und groessenbudgetiert kuerzen); nach dem Cap
  `estimated_tokens`/`included_files`/`dropped_files` neu berechnen (oder
  `*_before_truncation` ergaenzen); `truncated` fuer Strings um `of`/`dropped`
  erweitern.

#### R54-C-04 — `framework categories` unvalidiert: unbekannte Kategorie liefert `ok` ohne Frameworks
- **Severity:** P2
- **Ort:** `tools/framework_op.py:82-86` (nur `isinstance(list)` + `str(c).strip()`),
  `tools/framework_detect/loader.py:100-101` und `:135-137` (Filter `d.category in categories`)
- **Root Cause:** Gueltige Kategorien sind laut Schema/Doku backend, frontend,
  ui_library, database, language, testing, infra, ci, package_manager
  (`framework_detect/base.py:94`), aber `categories` wird nicht gegen diese Menge
  geprueft; `[1]` wird sogar zu `"1"` umgewandelt. Unbekannte Werte filtern schlicht
  alle Detektoren weg; die Antwort ist `status: ok` mit leerem Profil und
  `summary: "Keine Frameworks erkannt."` -- nicht von einem echten Projekt ohne
  Frameworks zu unterscheiden.
- **Repro:** `~/.hermes/cache/scratch/r54/c/probe_verify` (`out_verify.txt` Zeilen 11-13)
  - `code_meta op=framework path=proj_basic categories=['bogus']` -> `status: ok`, keine Frameworks, "Keine Frameworks erkannt."
  - `categories=[1]` -> `status: ok`, keine Frameworks, "Keine Frameworks erkannt."
  - `categories=[]` -> `status: ok`, erkennt `language: 2`.
- **Beobachtet vs. erwartet:** beobachtet stille Leermenge; erwartet Fehler
  "unbekannte Kategorie(n), erlaubt: ..." (oder mindestens Warnung/Filter-Echo).
- **Fix-Skizze:** erlaubte Kategorien zentral definieren; in `code_framework_tool`
  unbekannte Eintraege mit `fmt_err` ablehnen und Nicht-Strings ablehnen (nicht
  coercen); `categories=[]` weiter als "alle" behandeln.

#### R54-C-05 — `_reconcile_count` deckt Buphunt-`pattern`/`history` und Export-Zaehler nicht ab
- **Severity:** P2
- **Ort:** `namespaces.py:581-705` (insbesondere `:592-605` nur `files`/`count`),
  `bughunt/tools/patterns.py:29-32` (`count=len(patterns)` vor Cap),
  `bughunt/tools/history.py:39,51-52` (`limit=min(limit,50)`, `count=min(len(sessions),limit)`),
  `tools/export.py:264-269` (`total_symbols`, `total_files`, `symbols_by_file`)
- **Root Cause:** `_reconcile_count` korrigiert nur `files`/`count`, `ok_count`,
  `failed_count`, `symbols`/`symbol_count`, `results`/changes, `duplicates`.
  Listen mit anderem Schluessel bleiben nach `cap_output` auf dem Vor-Cap-Stand:
  `pattern` (`patterns` + `count`), `history` (`sessions` + `count`),
  `export` (`symbols_by_file` + `total_symbols`/`total_files`). Zusaetzlich kappt
  `history` `limit` intern still auf 50 (`min(limit, 50)`) und meldet `of: 50` statt
  der tatsaechlichen Sessionzahl.
- **Repro:** `~/.hermes/cache/scratch/r54/c/probe_h` (`out_h.txt` Zeilen 12-14, 28-32), `probe_verify` (`out_verify.txt` Zeilen 25-26, 40, 45)
  - `bughunt op=pattern` -> `status: partial`, `count: 67` (nach Custom-Pattern 68), gelieferte `patterns`: 36, `truncated: {dropped: 31, of: 67}`; `full=True` -> `count: 67`, geliefert 9, `dropped: 58 of 67`.
  - `60` Sessions angelegt, `bughunt op=history limit=1e9` -> `status: partial`, `count: 50`, gelieferte `sessions`: 29, `truncated: {dropped: 21, of: 50}` (tatsaechlich existieren 61 Sessions; `limit=1e9` wird still auf 50 gekappt).
  - `code_meta op=export path=proj_big fmt=json` -> `status: partial`, `total_symbols: 600`, `total_files: 20`, aber nur 4 Schluessel in `symbols_by_file` und 20 gelieferte Symbole; `truncated: {dropped: 16, of: 20}` bezieht sich nur auf Datei-Map-Eintraege.
- **Beobachtet vs. erwartet:** beobachtet `count`/`total_*` = Vor-Cap-Werte
  neben gekuerzter Liste; erwartet wie bei `overview` (`count` = gelieferte Laenge,
  `count_before_truncation` fuer den alten Wert) bzw. `total_symbols/total_files`
  auf gelieferte Daten abgestimmt oder als Vor-Cap-Wert benannt.
- **Fix-Skizze:** `_reconcile_count` um `patterns`/`count`, `sessions`/`count`,
  `symbols_by_file`/`total_files`/`total_symbols` erweitern; in `history`
  `limit_capped`/`truncated` mit tatsaechlicher Sessionzahl ausweisen.

#### R54-C-06 — `workspace_symbols`: Leer-Query `"   "` umgeht Pflichtfeld und liefert alle Symbole
- **Severity:** P2
- **Ort:** `namespaces.py:1418-1419` (`missing = payload.get(r) in (None, "")`),
  `lsp/tools_handler.py:425-458,492` (keine Query-Validierung/Normalisierung)
- **Root Cause:** Der zentrale Required-Check prueft nur exakt `None`/`""`; ein
  Whitespace-String passiert. `code_workspace_symbols_tool` strippt `query` nicht und
  schickt `"   "` an LSP `workspace/symbol`; der Server liefert alle Symbole
  (`symbols: 3`), waehrend `query=""` korrekt mit `missing_field` abgelehnt wird.
- **Repro:** `~/.hermes/cache/scratch/r54/c/probe_verify` (`out_verify.txt` Zeilen 20-22)
  - `code_meta op=workspace_symbols path=proj_basic query="   "` -> `status: ok`, 3 Symbole (ungefiltert)
  - `query="Token"` -> `status: ok`, 2 Symbole
  - `query=""` -> `status: error`, `reason_code: missing_field`.
- **Beobachtet vs. erwartet:** beobachtet ungefilterte Volltrefferliste bei
  Whitespace-Query; erwartet Fehler wie bei `query=""` (oder Query strippen und
  ablehnen, wenn leer).
- **Fix-Skizze:** Required-Check fuer Strings auf `.strip()` umstellen (zentral,
  `payload.get(r)` fuer `str` trimmen); zusaetzlich im Handler `query.strip()` und
  leer ablehnen.

### P3 (8)

#### R54-C-07 — `repo_map`: `max_tokens<50` still auf 50 gehoben, Footer verfaelscht `estimated_tokens`/Budget
- **Severity:** P3
- **Ort:** `tools/repo_map.py:327` (`budget = max(50, int(max_tokens))`), `:378-393` (Footer wird nach `used` angehaengt und nicht gezaehlt), `:385-400`
- **Root Cause:** `max_tokens=1` wird ohne Hinweis auf Budget 50 gebogen
  (`budget_tokens: 50`). Der Omission-Footer (`... N more files omitted ...`) wird erst
  nach der Budgetrechnung an `lines` gehaengt und in `estimated_tokens` nicht
  mitgezaehlt; das gelieferte `map` kann das Budget dadurch ueberschreiten.
- **Repro:** `~/.hermes/cache/scratch/r54/c/probe_b` (`out_b.txt` Zeilen 13-14, 26)
  - `proj_basic max_tokens=1` -> `status: ok`, `budget_tokens: 50`, `estimated_tokens: 43`, `map_len: 257`, tatsaechliche Map ~65 Tokens (Ueberschreitung)
  - `proj_big max_tokens=50` -> `status: ok`, `budget_tokens: 50`, `estimated_tokens: 0`, `included_files: 0`, `dropped_files: 20`, `map_len: 90` (~23 Tokens Footer).
- **Beobachtet vs. erwartet:** beobachtet unangekuendigte 50er-Untergrenze und
  `estimated_tokens`/Budget, die die gelieferte Map nicht abbilden; erwartet
  klare Ablehnung/Notiz fuer zu kleine Budgets und Zaehlung inklusive Footer/Newlines.
- **Fix-Skizze:** `max_tokens < 50` ablehnen oder mit `clamped: true`/Hinweis
  ausweisen; `estimated_tokens` aus dem finalen `map_text` (`len(map_text)/4`)
  berechnen und Footer vor der Budgetpruefung/Abzug einrechnen.

#### R54-C-08 — `repo_map focus`: unbekannter/absoluter Pfad bleibt wirkungslos, `personalized=true`
- **Severity:** P3
- **Ort:** `tools/repo_map.py:157-178` (`_focus_vector` matcht nur Substrings der relativen `file`-Pfade), `:318-324`, `:392-395` (`personalized = bool(focus.strip())`)
- **Root Cause:** `focus` wird nur als Substring gegen relative Pfade/Symbolnamen
  geprueft. Ein absoluter Pfad (z. B. `/.../proj_big/mod_20.py`) oder ein unbekanntes
  Wort matcht nichts; alle Dateien bekommen Basisgewicht 0.01, `personalized` ist
  trotzdem `true` und `focus` wird nur durchgereicht. Die Reihenfolge bleibt wie ohne
  Focus (auf `proj_big`: `mod_01` vor `mod_20`).
- **Repro:** `~/.hermes/cache/scratch/r54/c/probe_verify` (`out_verify.txt` Zeilen 28-32)
  - `focus=unknown_gibberish` -> `personalized: true`, Top3 `mod_01, mod_02` (Scores 0.0505)
  - `focus=/.../proj_big/mod_20.py` -> `personalized: true`, Top3 unveraendert `mod_01, mod_02`
  - `focus=mod_20.py` (relativ) -> `personalized: true`, Top3 `mod_20.py` (2.75), `mod_01.py`.
- **Beobachtet vs. erwartet:** beobachtet irrefuehrendes `personalized: true` ohne
  Treffer; erwartet absoluten Pfad relativ zur Projektwurzel aufzuloesen, Terms
  gegen Dateipfade/Symbole zu matchen und bei 0 Treffern `personalized: false` +
  Warnung/Hinweis zu liefern.
- **Fix-Skizze:** `focus` gegen `root` aufloesen/normalisieren (absolut -> relative
  Pfade), Trefferzahl der Terms zurueckgeben; `personalized` nur setzen, wenn
  mindestens ein Term matcht, sonst `focus_unmatched` melden.

#### R54-C-09 — Zentrale `max_*`/`limit`-Meldung behauptet "0 means unlimited", Handler lehnen 0 ab
- **Severity:** P3
- **Ort:** `namespaces.py:1067-1076` (generischer Check fuer `max_results`, `limit`,
  `top_n`, `max_*`), `tools/repo_map.py:452-453` (`max_tokens must be >= 1`),
  `bughunt/tools/history.py:37-38` (`limit muss >= 1 sein`)
- **Root Cause:** Die zentrale Validierung lehnt nur negative Werte ab und schreibt
  in der Fehlermeldung "0 means unlimited" fuer alle `max_*`/`limit`-Felder. Fuer
  `repo_map.max_tokens` und `bughunt history.limit` ist 0 aber ungueltig und wird im
  Handler mit einer anderen Meldung abgelehnt.
- **Repro:** `~/.hermes/cache/scratch/r54/c/probe_b` (`out_b.txt` Zeilen 11-12),
  `probe_h` (`out_h.txt` Zeilen 33-34)
  - `code_meta op=repo_map max_tokens=0` -> `error: max_tokens must be >= 1`
  - `max_tokens=-1` -> `error: ... expects max_tokens >= 0 ... 0 means unlimited ...`
  - `bughunt op=history limit=0` -> `error: limit muss >= 1 sein (war 0)`
  - `limit=-1` -> `error: ... expects limit >= 0 ... 0 means unlimited ...`
- **Beobachtet vs. erwartet:** beobachtet widerspruechliche Validierungsmeldungen;
  erwartet `0` entweder akzeptieren oder die Meldung feldbezogen korrigieren
  (`>= 1` fuer Budget-/Limit-Felder, `0 means unlimited` nur wo zutreffend).
- **Fix-Skizze:** Metadaten fuer Mindestwerte je Feld einfuehren (z.B. `min_value=1`
  fuer `max_tokens`/`history.limit`) und die Meldung daraus bauen; zentrale
  Textformel nur fuer `max_results`/`limit` mit 0=unbegrenzt verwenden.

#### R54-C-10 — `find kind='function'`: Gruppen-Enum laesst Symbolkinds durch, Legacy-Fassade lehnt mit falschem Op-Namen + `ignored_fields`-Hinweis ab
- **Severity:** P3
- **Ort:** `namespaces.py:1133,1461` (Validierung gegen Union `group_props`),
  `tools/search_index.py:440-441` (`kind must be one of: all, code, doc`),
  `_legacy_facade.py:285-309` (validiert `code_find` gegen Op-Schema),
  `namespaces.py:1549-1554` (`ignored`-Berechnung auch bei Fehlerantwort)
- **Root Cause:** Das Gruppenschema `code_search` vereinigt `kind`-Enums aller
  Kern-Ops (u.a. Symbol-Enums `function`, `class`, ... aus `search`). `kind='function'`
  passiert die Gruppenpruefung, der als Legacy-Fassade registrierte `code_find`-Handler
  validiert erneut gegen sein engeres Schema und lehnt mit
  `op 'code_find' does not accept kind='function' (valid: all, code, doc)` ab.
  Zusaetzlich meldet der Dispatcher `ignored_fields: ["kind"]` / `hint: "this op does
  not read: kind"`, obwohl `kind` gelesen und gerade wegen seines Wertes abgelehnt
  wurde.
- **Repro:** `~/.hermes/cache/scratch/r54/c/probe_a` (`out_a.txt` Zeile 32)
  - `code_search op=find path=proj_basic query=token kind=function` ->
    `status: error`, Fehler nennt `code_find`, `ignored_fields: ["kind"]`.
  - `kind=banana` wird dagegen korrekt auf Gruppenebene abgelehnt (`out_a.txt` Zeile 30).
- **Beobachtet vs. erwartet:** beobachtet grosses Enum in der Gruppenvalidierung,
  enges Enum im Handler und irrefuehrende "nicht gelesen"-Meldung; erwartet
  Validierung gegen das Ziel-Op-Schema bei Konflikten oder konsistente Enums, und
  kein `ignored_fields` auf Fehlerantworten.
- **Fix-Skizze:** `_validate_params` fuer Enums gegen das Ziel-Op-Schema pruefen
  (bzw. Konflikt-Merge nur fuer Typen, nicht fuer Enums); Fehlerantworten vom
  `ignored_fields`-Pfad ausnehmen; Legacy-Fassade fuer bereits validierte
  Namespace-Aufrufe markieren (`_skip_validate`).

#### R54-C-11 — `advanced`-Sentinel nicht erzwungen; Op-Fehlerliste laesst `help`/`advanced` weg
- **Severity:** P3
- **Ort:** `namespaces.py:1139,1230-1401` (`op not in ops`, `ops` enthaelt alle
  Nicht-Editor-Ops), `:1377` (`subop`/`op_name`-Pop), `:1392-1401` (Fehlerliste
  `list(ops)+['batch']`), `:1591-1603` (Enum enthaelt nur Kern + `help`, `batch`, `advanced`)
- **Root Cause:** `ops` im Handler ist `all_ops` (Kern + Advanced, ohne Editor-Ops),
  nicht das sichtbare Enum. Deshalb sind `op=complexity`, `op=ui_gap`, `op=export`
  usw. direkt aufrufbar, obwohl Schema/CHANGELOG/ADR sagen, Advanced-Ops erfordern
  `op="advanced", subop="<op>"`. Die "One of:"-Fehlerliste fuer leere/unbekannte ops
  (`list(ops) + ['batch']`) enthaelt `help` und `advanced` nicht, obwohl beide im
  Enum stehen. Bei `op=advanced` mit gleichzeitig `subop` und `op_name` bleibt
  `op_name` im Payload und wird als `ignored_fields` gemeldet.
- **Repro:** `~/.hermes/cache/scratch/r54/c/probe_c` (`out_c.txt` Zeilen 29, 32, 59-70)
  - `code_graph op=complexity path=app.py` -> `status: ok, total: 1`
  - `code_graph op=advanced subop=complexity op_name=complexity` -> `status: ok`, `ignored_fields: ["op_name"]`, `hint: "this op does not read: op_name"`
  - `code_search op=banana` -> `error: unknown op 'banana'. One of: search, find, ..., batch` (ohne `help`, `advanced`)
  - `code_search op=help` ist gueltig, fehlt aber in der Liste; `code_search op=advanced` ebenso.
- **Beobachtet vs. erwartet:** beobachtet tolerante Direktaufrufe + unvollstaendige
  Fehlerliste; erwartet Durchsetzung des Sentinels (oder Doku anpassen, dass Direktaufruf
  erlaubt ist) und vollstaendige "One of:"-Liste (inkl. `help`, `advanced`); `op_name`
  nicht als ungelesen melden, wenn als Alias benutzt.
- **Fix-Skizze:** im Handler `op`-Akzeptanz auf `core_ops + ['help','batch','advanced']`
  begrenzen (oder bewusst dokumentieren); Fehlerliste aus `op_enum` bauen;
  `payload.pop("op_name", "")` immer entfernen, wenn `subop` vorhanden.

#### R54-C-12 — `bughunt op=pattern`: `pattern`-Objekt loest falsches `ignored_fields: ["action"]` aus
- **Severity:** P3
- **Ort:** `bughunt/tools/patterns.py:217-221`
- **Root Cause:** Bei verschachteltem `pattern`-Objekt ersetzt der Handler `args` durch
  ein neues Plain-Dict (`merged = {...}; args = merged`). Der vom Dispatcher
  uebergebene `_ReadTrackingDict` ist damit weg; `args.get("action")` wird nicht mehr
  in `read_keys` registriert. `namespaces.py:1549-1554` meldet `action` deshalb als
  ungelesen, obwohl es ausgefuehrt wurde.
- **Repro:** `~/.hermes/cache/scratch/r54/c/probe_verify` (`out_verify.txt` Zeilen 39) / `probe_g`
  - `bughunt op=pattern action=save pattern={name:..., scan_type:grep, scan_query:TODO}` -> `status: ok`, `ignored_fields: ["action"]`, `hint: "this op does not read: action"`.
- **Beobachtet vs. erwartet:** beobachtet irrefuehrenden Hinweis auf erfolgreichem
  Save; erwartet kein `ignored_fields` (bzw. Tracking bleibt erhalten).
- **Fix-Skizze:** `args` in-place mutieren (`args.pop("pattern"); ...; args.update(...)`)
  oder `read_keys` manuell uebernehmen; Tracking-Objekt nicht ersetzen.

#### R54-C-13 — `ui_gap`: existierende Datei wird als "Path not found" gemeldet
- **Severity:** P3
- **Ort:** `tools/ui_gap.py:47-50`
- **Root Cause:** `if not os.path.isdir(path): return fmt_err(f"Path not found: {path}")`
  unterscheidet nicht zwischen nicht existent und regulaerer Datei. Fuer eine Datei
  (die existiert) ist die Fehlermeldung falsch; andere Tools (repo_map,
  workspace_summary) melden korrekt "Not a directory".
- **Repro:** `~/.hermes/cache/scratch/r54/c/probe_verify` (`out_verify.txt` Zeilen 15-17)
  - `code_review op=advanced subop=ui_gap path=proj_basic/src/app.py` ->
    `status: error`, `error: "Path not found: .../app.py"` (Datei existiert)
  - `path=proj_empty` -> `status: warning`, "Keine UI-Layer in ... gefunden." (korrekt).
- **Beobachtet vs. erwartet:** beobachtet irrefuehrende Pfad-Fehlermeldung; erwartet
  "Not a directory: <path>" bei existierender Datei.
- **Fix-Skizze:** `Path(path)` + `exists()`/`is_dir()` trennen:
  nicht existent -> `Path not found`, Datei -> `Not a directory`.

#### R54-C-14 — `bughunt finding`: Zeilen-Fehlermeldungen nennen `code_finding` und Widerspruechlichen Bereich `[-1, 10000000]`
- **Severity:** P3
- **Ort:** `namespaces.py:1522-1527` (ruft `_line_range_problem(op, ...)`),
  `_guards.py:94-96` (formatiert `code_{op}`), `bughunt/tools/session.py:251-252`
  (`value < -1 or value > 10_000_000`, Text `[-1, 10000000]`)
- **Root Cause:** Der Namespace-Guard fuer optionale `line`-Felder baut den Tool-Namen
  als `code_{op}`; bei `bughunt op=finding` wird daraus `code_finding` (weder
  Dispatcher- noch Legacy-Name `bug_hunt_finding`). Fuer `line=1e9` greift der
  Handler-Guard und meldet einen Bereich `[-1, 10000000]`, obwohl `line=-1` vom
  Dispatcher-Guard mit `line must be >= 1` abgelehnt wird. (Der Handler selbst
  erlaubt -1 in `_line_error`, der Dispatcher nicht.)
- **Repro:** `~/.hermes/cache/scratch/r54/c/probe_verify` (`out_verify.txt` Zeilen 35-37)
  - `bughunt op=finding session_id=<sid> title=L line=-1` -> `error: code_finding: line must be >= 1 (got -1) ...`
  - `line=0` -> `error: code_finding: line must be >= 1 (got 0) ...`
  - `line=1000000000` -> `error: finding abgelehnt: line ausserhalb des Bereichs [-1, 10000000]: 1000000000`
- **Beobachtet vs. erwartet:** beobachtet falschen Tool-Namen und Bereichstext, der -1
  als erlaubt ausweist; erwartet `bughunt op='finding'`/`bug_hunt_finding` und
  konsistente Grenzen (`[0, 10000000]` bzw. `[1, 10000000]`).
- **Fix-Skizze:** Guard-Toolnamen aus Gruppe+Op bilden (`bughunt op='finding'`) oder
  Gruppe an `_line_range_problem` durchreichen; Handler- und Guard-Grenzen
  vereinheitlichen (eine Funktion fuer beide Pfade).

## WIDERLEGT / ohne Befund

- **7 Editor-Ops** (`document_links`, `inlay_hints`, `inline_values`,
  `selection_range`, `folding_range`, `code_lens`, `linked_editing`): im
  Namespace-Dispatcher erwartungsgemaess `unknown op` (`out_c.txt` Zeilen 10-17);
  `op=advanced subop=<editor-op>` lehnt mit "is not an advanced op" ab (`out_c.txt`
  Zeilen 21, 50-51). Im Legacy-Einzelmodus (`CODE_INTEL_NAMESPACES=0`) sind alle 7
  registriert und liefern `status: ok/info` (`out_legacy.txt` Zeilen 3-9). Damit ist
  die CHANGELOG-0.6.162-Aussage "nur ueber Legacy erreichbar" bestaetigt; kein
  neuer Befund.
- **Query-Syntax FTS5** (`"token"`, `AND/OR/NOT`, `*`, `()`, `-token`, `token:rate`,
  `""`): werden sicher tokenisiert oder mit klarer Meldung abgelehnt, keine
  FTS5-SQL-Fehler (`out_a.txt` Zeilen 57-66); lange Query 100k -> `status: partial`
  mit `truncated` (`out_a.txt` Zeile 72).
- **find-Grenzwerte** `max_results`/`limit` 0/-1/1e9/abc/float/bool/None: 0 unlimited,
  negativ/typ falsch -> klare `invalid_param`-Fehler, Alias `limit` gewinnt ueber
  `max_results` (`out_a.txt` Zeilen 11-25); Legacy identisch (`out_a.txt` 81-86).
- **find-Pfade** leer/whitespace/nicht existent/broken Symlink -> Fehler; Verzeichnis,
  Datei, Symlink auf Datei/Verzeichnis -> ok; `path` fehlt -> cwd (`out_a.txt`
  Zeilen 43-51). Docs-only-Projekt `kind=all/doc` liefert 2 Doku-Treffer,
  `kind=code` 0 (`out_a.txt` 74-77) — erwartbare Filter-Leermenge.
- **repo_map Pfade/Projekte**: leer/fehlend/Datei/Symlink-Datei/broken Symlink ->
  klare Fehler; leeres/Binary-only/Doku-only-Projekt -> "No source files found";
  Symlink-Verzeichnis ok (`out_b.txt` Zeilen 40-51). Binary-`.py`-Projekt liefert
  `status: ok` mit leerer Map ohne Parser-Hinweis (Beobachtung notiert, kein
  Vertragsbruch belegt). `include_tests` falscher Typ -> `invalid_param`
  (`out_b.txt` 56-57). `max_tokens=1e9` -> dokumentierter Cap 20000
  (`budget_tokens: 20000`, `out_b.txt` 20).
- **advanced/help/format**: fehlender/unbekannter subop und `subop=core/help/advanced`
  -> klare Fehler (`out_c.txt` 19-33); `op=help` query leer/fehlt -> Gruppenhilfe,
  unbekannt -> Fehler mit Hilfe, gueltige Kern-/Advanced-Ops -> Detailhilfe
  (`out_c.txt` 35-58); `op=FIND/.../123/['find']` -> `unknown op` (`out_c.txt`
  59-70). `format` json/text/panel funktionieren, markdown/tree/unbekannt werden
  fuer Ops ohne eigenes `format` klar abgelehnt (`out_c.txt` 72-106); `fmt` bei
  `export` json/markdown/summary ok, bogus -> Fehler.
- **Call-Hierarchy `format=text` / Dependency-Graph `direction=both`**: gemaess
  Vorgabe Testmatrix ausserhalb Schema, nicht gemeldet.
- **framework** Pfade (leer/Datei/fehlend/Symlinks/leer/Binary/Doku) liefern klare
  Fehler oder ok-Leerprofil; `fast` falscher Typ -> `invalid_param`;
  `categories` nicht-Liste -> Fehler (`out_f2.txt` Abschnitt f2a; `probe_verify`
  Zeilen 11-13). Nur unbekannte Kategorien sind ein Befund (R54-C-04).
- **ui_gap**: leer/whitespace/fehlend/Symlink-broken -> Fehler, leeres/Binary/Doku-
  Projekt -> `status: warning` "Keine UI-Layer ..."; `output_format` Enum validiert
  (bogus -> `invalid_param`). Datei-Pfad ist der Befund R54-C-13. `op=ui_gap` direkt
  ist wegen R54-C-11 erreichbar.
- **workspace_summary**: leeres Projekt -> `ok` mit `project_root`-Marker (leere
  apps/packages); Datei/fehlend -> klare Fehler; `depth` -1/0/1e9/abc/bool werden
  zentral validiert (negativ -> Fehler, 0 -> leere Scanliste) (`out_f2.txt` f2b).
- **export**: leere/Binary/Doku-Projekte -> "No symbols found" (Fehler, kein
  Voll-Erfolg); Pfade inkl. Symlinks ok; `fmt=markdown/MARKDOWN/summary` auch im
  Legacy-Pfad ok (`out_verify.txt` 54-56, R53-12-Fix wirkt). Zaehlerproblem siehe
  R54-C-05.
- **workspace_symbols** Pfade/Leerprojekte: klare Fehler bzw. AST-Fallback mit
  `degraded: true`/`files_skipped`; `max_results` 0/-1/1e9/abc zentral behandelt.
  Nur Whitespace-Query ist R54-C-06.
- **code_lsp line/character** (definition/references/hover/diagnostics sowie
  advanced document_symbols/completion/signatures/highlight/semantic_tokens/
  prepare_rename): line 0/-1/1e9/ausserhalb/abc und character 0/-1/1e9/ausserhalb
  liefern Fehler (R53-33 haelt); `rename` mit symbol+char=1e9 endet in einem
  sichtbaren LSP-Fehler, kein stiller Erfolg (`out_f1.txt` Abschnitt f1).
- **code_edit** (rename/replace_body/insert_before/safe_delete/format/refactor) mit
  `dry_run=True`, unbekanntem Symbol/line 0/-1/1e9/abc: sichtbare Fehler, keine
  Schreibwirkung (`out_f1.txt` f1d).
- **code_git git_blame**: `line=0` ist dokumentiert "ganze Datei"
  (`_guards.py:10,25,136-138`, `tools/blame.py:143-144`); `line=-1` -> Fehler;
  `line=1e9` -> "outside _fmt.py (1..424)"; `limit=0` -> 200er-Deckel mit
  `truncated {dropped, of}`; `limit=1e9` -> Cap 200 mit Metadaten
  (`out_verify.txt` 49-51, `out_f1.txt` f1e). Kein Widerspruch.
- **FIFO/Binary** (separater Lauf `probe_fifo`, `timeout 20`, Log `out_fifo.txt`):
  FIFO-Pfad wird von overview/symbols/search/find/diagnostics klar als "not a
  regular file" abgelehnt; Verzeichnis-Scans haengen nicht (`find` ok 0,
  `export` Fehler mit "1 nicht-regulaere Datei ... NICHT vollstaendig", `repo_map`
  "No source files found"); Binary-Quelldatei liefert Parser-Hinweis (overview/
  symbols) bzw. klare Fehler (export) — kein Absturz, kein Hang.
- **bughunt**: fehlende/falsche `session_id` (leer, whitespace, unbekannt,
  Pfad-Traversal, int/list, 400 Zeichen) werden in allen Pflicht-Ops abgelehnt
  (`out_e.txt` Abschnitt e3); unbekannter op/leerer op, fehlende Pflichtfelder,
  Enum-Fehler (scope/severity/status/action/format/pattern preset), `patterns`
  leer/`[BOGUS]`/String/nicht-Liste, `limits`/`filter` falsche Typen,
  `max_files<=0`, `timeout` ungueltig -> sichtbare, konsistente Fehler
  (`out_e.txt` e1-e6). Scan mit gueltigem Pattern auf nicht existentem Pfad bzw.
  Datei -> klare Fehler (`out_h.txt` 20-21); Scan auf gemischtem Projekt schliesst
  geschlossene Sessions aus (Guard vorhanden, `out_g.txt`). `start` mit
  `/etc/passwd` liefert `status: ok` plus `warning` "project ist kein Verzeichnis"
  (dokumentiertes Warn-Design R9-30, kein stiller Fehler; `out_verify.txt` 34).
  `pattern action=bogus`, `full='yes'` -> `invalid_param`;
  `scan patterns='security'` (Skalar) wird vom Dispatcher-Schema als Array
  abgelehnt (klarer Fehler; die Handler-Normalisierung R11/S2-03 gilt nur fuer
  Direkt-/Legacy-Aufrufe, kein stiller Fehler).
- **format-Wechsel** ueber alle geprueften Dispatcher: json/text/panel liefern
  JSON bzw. Panel-Text; markdown/tree/bogus werden fuer Ops ohne eigenes
  `format`-Schema abgelehnt; `dependency_graph` mermaid/tree/json und
  `call_hierarchy` json/tree funktionieren; `code_search overview format=text/panel`
  liefert Panel-Text statt JSON (dokumentierter Ausgabemodus) (`out_c.txt` 72-106).

## Testumfang / Reproduktion

- **807 dokumentierte Faelle**: 739 `CASE`-Labels in den Hauptlogs
  (`out_a.txt` 71, `out_b.txt` 48, `out_c.txt` 85, `out_e.txt` 188,
  `out_f1.txt` 155, `out_f2.txt` 152, `out_g.txt` 40) plus 41 gezielte
  Verifikationsfaelle (`out_verify.txt`), 19 FIFO/Binary-Faelle (`out_fifo.txt`),
  7 Legacy-Editor-Ops + 2 Mode-Zeilen (`out_legacy.txt`) und 1 Smoke
  (`probe_smoke`).
- **Fixtures:** `~/.hermes/cache/scratch/r54/c/fixtures/` (`proj_basic`,
  `proj_big` 20x30 Funktionen, `proj_docs`, `proj_empty`, `proj_binary_only`,
  `proj_bin_src`, `symlink_dir/file/broken`, `fifo_dir/pipe`).
- **Harness je Lauf:**
  `cd /home/jo && env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d) BUGHUNT_DATA_DIR=$(mktemp -d) timeout 180 ~/.hermes/hermes-agent/venv/bin/python3 ~/.hermes/cache/scratch/r54/c/probe_<x>`
  (FIFO mit `timeout 20`; Legacy mit `CODE_INTEL_NAMESPACES=0`).
- **Logs:** `~/.hermes/cache/scratch/r54/c/out_{a,b,c,e,f1,f2,g,h,verify,fifo,legacy}.txt`.
- Repo-Status vor dem Bericht: `8466c8e`, nur fremde/unsere Referenzdatei
  `references/bughunt-runde54-c.md` kommt hinzu; kein Produktcode veraendert.
