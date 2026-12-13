# Bughunt Runde 49 — P3-Triage aus Runde 45

Basis: `0.6.131` (Commit `6926a03`), alle 20 P3 aus den drei Sammelposten
einzeln nachgestellt. Probe-Skripte unter `/dev/shm/r49probe/`.

## Behoben in 0.6.132

| ID | Befund | Fix |
|---|---|---|
| R45-A-07 | `write_errors` fehlen im Early-Return des Parse-Fehler-Zweigs | Payload nimmt `write_errors`/`write_error_count` mit |
| R45-A-08 | „Der Rewrite ist so nicht anwendbar" trotz geschriebener Dateien | beide Rollback-Zweige unterscheiden „nichts" von „teilweise" |
| R45-A-09 | `refactor`: `match_count` je Datei 0 trotz `changes` | `match_count or len(changes)` |
| R45-C-11 | 13 Legacy-Ops ohne `status`-Feld | `_legacy_facade` ergänzt `status: ok`, wenn weder `status` noch `error` |
| R45-C-13 | `git_blame limit=0` → `limit_requested: 200` | Wert wird vor dem Default gemerkt |
| R45-C-16 | `symbols` mit `pattern`: „File may be empty or language not supported" | Meldung nennt das Muster und den Ausweg |
| R45-C-17 | `raw_code: null` in jeder insert-Antwort | Feld fehlt, wenn kein Code übergeben wurde |

**R45-B-13** (`git_blame` auf leerer Datei) ist **nicht mehr reproduzierbar**:
`blame.py:241` liefert `{"message": "No blame information available (empty file
or no commits)", "blamed_lines": 0}`; der rohe lokalisierte git-Fehler ist weg
(vermutlich mit R44-14 in 0.6.126 erledigt).

## Offen (12) — als Einzelbefunde im Store

| ID | Befund | Warum nicht jetzt |
|---|---|---|
| R45-A-10 | `CODE_INTEL_NO_AST_GREP` von `refactor`/`migration` ignoriert | braucht Entscheidung: Schalter respektieren oder abschaffen |
| R45-A-11 | `migration` ohne `ast_grep_py`: `partial` statt `error`, Dry-Run ohne Vorschau | eigenes Modul, eigene Testachse |
| R45-A-12 | Testlücke: r44-Suite fährt `_ast_grep_apply` 0× | Test braucht CLI-Fixture |
| R45-B-11 | `insert_after`: mehrzeiliger String wird mit-eingerückt | Einrückungslogik (vgl. B-09/Welle 7) |
| R45-B-12 | Tab-Vorindent bleibt als Tab im Rumpf | dito |
| R45-B-14 | `_module_only_reference` filtert f-String-Treffer | Heuristik, braucht Gegenproben |
| R45-B-15 | Batch: `new_is_template` trotz berechnetem Ergebnis | Reproduktion im Fallback nicht sauber isoliert |
| R45-B-17 | zwei 15-s-LSP-Timeouts: `blast_radius` 31 s, `definition` verschweigt Timeout | LSP-Bridge, eigenes Budget |
| R45-B-18 | Sammel-Scans melden übersprungene FIFO nicht | vier Tools, je eigener Pfad |
| R45-C-12 | `cap_output` (8 KB) nur im ns-Pfad, Legacy liefert 186 KB | Kürzen kann Nutzlast zerstören (bekannter Fallstrick) |
| R45-C-14 | `fmt`-Enum nur im ns geprüft, Legacy ignoriert `fmt=bogus` | Schema-Frage |
| R45-C-15 | `batch_refactor` nach Restore: Zähler widersprüchlich | braucht den vollen Mixed-Apply-Aufbau |

## Lehre

Die drei Sammelposten waren als „20 P3" notiert, aber nur sieben waren
tatsächlich Vertragsbrüche im Payload; einer war schon behoben (B-13), und
zwölf brauchen eigene Achsen. Das Sammeln war richtig (nichts ging verloren),
aber die Sammelüberschrift („Payload-Lücken, Fehlertexte, Testlücken")
verdeckte, wie unterschiedlich der Aufwand ist.
