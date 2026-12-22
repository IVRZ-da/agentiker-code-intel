# Hybridsuche-Spec — code_search op=find (Task t4, Plan codeintel-verbesserung-2026-12-22)

Datum: 2026-12-22. Stand nach t2: Schema gesamt 5.277 Tok (Gate 6.600), eager 1.268.
Ziel: eine natuerlichsprachige/keyword-Suche ("wo wird Rate-Limiting behandelt?",
"login token refresh") ueber Code- und Doku-Chunks, lokal ohne API-Key, mit Graph-Rerank.

## 1. Entwurf in einem Satz

SQLite-Datei je Projekt mit FTS5-BM25-Index ueber AST-Chunks; Abfrage = BM25-Top-N,
danach Rerank per Reciprocal Rank Fusion (RRF) aus BM25-, Graph-Naehe- und
Name/Pfad-Signalen; Ergebnis sind Pfad + Zeilenbereich + Snippet.

## 2. Ablage und Schema

Datei: `~/.hermes/plugin-data/agentiker-code-intel/search/<project_hash>.db` (SQLite,
WAL); Hash = sha256(realpath(project_root))[:12]. Projektwurzel = wie `_find_project_root`
(cache.py) bzw. `path`-Argument.

Tabellen:
- `files(path TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER, lang TEXT, sha TEXT NULL)`
  (sha nur optional; Inkrement entscheidet ueber mtime_ns+size)
- `chunks(id INTEGER PRIMARY KEY, path TEXT, start_line INTEGER, end_line INTEGER,
  kind TEXT, name TEXT, text TEXT, tokens INTEGER)`
  kind: function | class | method | block | doc | file
- `chunks_fts` (FTS5 virtual, content='chunks' ODER standalone): Spalten
  `text, name, path`; tokenize `unicode61 remove_diacritics 2` (deutsch/englisch
  gemischt: keine Stemming-Pflicht; optional porter fuer Englisch verworfen, weil
  deutsche Woerter sonst ungleich behandelt werden). `bm25(chunks_fts, 1.0, 3.0, 1.5)`
  (name zaehlt staerker, path leicht).

Kein Server, keine neuen Pflicht-Dependencies (sqlite3 ist stdlib; FTS5 ist in der
Python-Runtime vorhanden — Probe im Test: `PRAGMA compile_options` / CREATE VIRTUAL TABLE).

## 3. Chunking

Quelle: vorhandene tree-sitter-Symbolextraktion (tools/symbols_extractor.py).
- Funktion/Klasse/Methode = ein Chunk (`kind`, `name`, Zeilen von start_line bis
  end_line); > 120 Zeilen: an Top-Level-Bloecken/Leerzeilen in <= 60-Zeilen-Stuecke
  teilen, Name bleibt, `part i/n` im text-Praefix.
- Rest einer Datei ohne Symbol (Modulkopf, Konstanten) = ein `block`-Chunk, max 60 Zeilen.
- Doku (t6): `.md`, `.rst`, `.txt` -> `doc`-Chunks an Ueberschriften/Leerzeilen, max 40
  Zeilen; FTS-Spalte name = erste Ueberschrift/Dateiname.
- Ausschluesse: .git, node_modules, dist, build, .next, .venv, venv, __pycache__,
  .code_intel.prev/.bak, binaere Dateien, Dateien > 1 MB; nur Dateien unterhalb der
  Projektwurzel (realpath-Check gegen Symlink-Ausbruch wie beim Write-Guard).
- Chunk-Text wird begrenzt (<= 1.200 Zeichen) — der Snippet-Rueckgabe nutzt
  Ausschnitt + Zeilenangaben; kein ganzes File in die Antwort.

## 4. Index-Aufbau / Inkrementalitaet

- `ensure_index(project_root)`: scannt Dateiliste (SPRACHE: nur unterstuetzte
  Endungen aus language.py + .md/.rst/.txt), vergleicht mtime_ns+size mit `files`.
  Geaenderte/neue Dateien: chunk + FTS-Delete/Insert (old rows per path), entfernte
  Dateien: loeschen. Update ist ein einzelner SQLite-Commit.
- Budget: max. 4.000 Dateien / 2.000 Chunks pro Lauf, Zeitlimit 1,5 s; bei Ueberschreitung
  `scan_truncated: true` + `hint` ("index incomplete; rerun later") und `status: partial`.
- Kein auto-daemon; Bau passiert lazy im ersten op=find (Variante wie symbols-Cache).
  `code_meta op=index` kann kuenftig zusaetzlich den Suchindex bauen (offen fuer t5).
- Fehlerfall (FTS5 fehlt/SQLite-Fehler): `status: error` mit Reparatur-Hinweis
  (kein stiller Fallback auf leere Treffer; konsistent mit degraded-Kennzeichnung 0.6.161).

## 5. Abfrage und Ranking (RRF)

Eingabe: `query` (Pflicht), `path` (Projektanker, optional), `max_results`/`limit`
(Default 8, 0 = unbegrenzt wie ueberall), `kind` optional (`code|doc|all`, Default all).

1. Query normalisieren: Kleinschreibung, Stopwoerter entfernen (de/en, kurz), Tokens
   >= 3 Zeichen; FTS5-MATCH aus OR-verknuepften, gequoteten Tokens (Anfuehrungszeichen
   im Token verdoppeln — kein Syntax-Injection; ein einzelnes Token-Set).
2. BM25-Top 40 (`bm25()` aufsteigend = besserer Score).
3. Graph-Signal: Import-Kanten aus dem vorhandenen Projekt-Graph
   (`tools/knowledge_graph.py`, graph_<hash>.db) bzw. _import_graph. Anker = `path`-
   Parameter, sonst die Dateien der Top-5-BM25-Treffer. Score pro Datei = 1 /
   (1 + Distanz zur naechsten Ankerdatei) (Distanz 0 = 1,1 Hop = 0,5, sonst 0).
4. Name/Pfad-Signal: Query-Token als Substring im Symbolnamen (name) oder Pfad.
5. RRF: `score(d) = w_bm25/(60+rank_bm25) + w_graph/(60+rank_graph)
   + w_name/(60+rank_name)`; Gewichte 1,0 / 0,5 / 0,5 (konstant, dokumentiert).
   Sortierung absteigend; Top max_results.
6. Ausgabe:
```
{"status":"ok","mode":"bm25+graph","query":"…","index":{"files":N,"chunks":M,"updated":K},
 "hits":[{"path":"…","start_line":12,"end_line":48,"kind":"function","name":"…",
          "score":0.83,"snippet":"…"}],"truncated":{…}}
```
Snippet = erste 6 Zeilen des Chunks mit `line`-Praefix (spart Tokens gegenueber Volltext).

## 6. Op-Verdrahtung / Budget

- Neuer Op `find` in `code_search` (GROUPS["code_search"]["ops"]); kein neues Tool.
  Enum-Kosten: "find" ~3 Tok. Args `query/path/limit` existieren im Schema bereits;
  `kind` ggf. neu (Enum code|doc|all) -> via _param_meta nur wenn deklariert (~10-15 Tok).
- Beispiele in der Gruppen-Description (1 Satz, ~10 Tok): "find: keyword/NL search over
  code+doc chunks (BM25+graph rerank)." — Budget: 5.277 + < 40 Tok (Gate 6.600 hat Luft;
  assert_audit --max-eager 6600 + ein neues --max-total 6600 in t2-Doku empfohlen).
- Modul: `tools/search_index.py` (Index+Query, ~300 Zeilen) + Dispatcher-Zweig in
  tools/search_extractor? Nein: eigener Handler `_handle_find` in tools/search.py
  waere Vermischung; Empfehlung: eigener Handler im neuen Modul, Dispatch in
  namespaces via catalog (Legacy-Name `code_find` existiert nicht -> catalog-Eintrag
  in __init__._register_ast_tools als Tool `code_find`? Pruefen in t5: dann `_op_tool_name`
  = code_find, Handler registrieren. Alternativ im search-Handler als Sonderzweig —
  t5 entscheidet anhand build_catalog).

## 7. Optionales Embedding (Opt-in, Stufe 2)

- Nur per Setting `search_embeddings: true` (config_schema) + lokal vorliegendem Modell
  (FastEmbed/ONNX all-MiniLM-L6-v2 ~150 MB in plugin-data, kein Download zur Laufzeit
  ohne Zustimmung). Kein API-Key.
- Tabelle `chunk_vec(id, vec BLOB float32)`; Query-Vektor per cosinus; Signal als
  vierter RRF-Term (w_emb 0.7). Fehlt Modell/Tabelle -> `degraded: true` + hint
  "embeddings unavailable; BM25+graph only" (nie still).
- Standard bleibt aus; BM25+Graph ist die Pflicht-Stufe (t5).

## 8. Grenzen / Risiken (ehrlich)

- BM25 ist lexikalisch: Synonyme/Paraphrasen ("Authentifizierung" vs "login") treffen
  nur, wenn das Wort im Text/Kommentar/Symbol steht. Genau dafuer ist Stufe 2 da.
- Kommentare/Prosa sind schwaecher als Symbolnamen; viele Codebasen haben wenig
  Prosa -> Symbol- und Pfad-Signal im RRF wichtig.
- Chunks zerschneiden Zusammenhaenge an Funktionsgrenzen bewusst; fuer Kontext danach
  code_search op=capsule/overview auf den Treffer.
- Index ist pro Projekt; Multi-Repo/Cross-Repo ist nicht Teil dieses Entwurfs.
- Stale-Erkennung nur mtime_ns+size (kein sha im heissen Pfad); ein `touch` ohne
  Inhaltsaenderung kostet Re-Chunking, ein Inhaltswechsel mit identischer Groesse und
  manipulierter mtime wird nicht bemerkt (dokumentiert; SHA optional via Option).
- Keine Stemming-Magie, kein Ranking-Lernen; Schwellen sind konstant und testbar.

## 9. Abnahme fuer t5 (Tests)

tests/test_hybrid_search.py (neu):
- Index auf tmp-Repo mit 2 Dateien: "def login(user)" + Kommentar "rate limit token";
  query "rate limit" findet die Datei mit Zeilenbereich; query "login" findet Funktion.
- Re-Index nach Dateiaenderung: neuer Inhalt ist sofort auffindbar, alter weg.
- Loeschen einer Datei entfernt Chunks; unlesbare Datei -> status partial/error ehrlich.
- kind=doc nur Doku (t6), kind=code nur Code; max_results/limit; query mit `"`/`AND`/`-`
  wird sicher gequotet (kein FTS-Syntaxfehler); leerer/zu kurzer Query -> error mit hint.
- Pfad-Check: Datei ausserhalb des Projekt-Roots (../) wird ignoriert.
- Fehlendes FTS5/Index-Fehler -> status error (monkeypatch) statt stiller 0 Treffer.
- Index-Datei waechst nicht bei unveraendertem Zweitaufruf (updated=0).

## 10. Offene Entscheidungen (t5)

- Chunk-Groesse final (60 vs 80 Zeilen) anhand Plugin-Repo messen.
- Ob `code_meta op=index` den Suchindex mitbaut (beibehalten: lazy in op=find).
- Legacy-Toolname `code_find` in den Katalog aufnehmen oder Zweig im code_search-Handler.
