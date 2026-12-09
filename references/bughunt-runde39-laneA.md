# Lane A — Schreibpfade code_intel 0.6.102 (HEAD c2c9d98), Bughunt-Runde 39

Alle Messungen im Frischprozess:
`cd /tmp && env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins /home/jo/.hermes/hermes-agent/venv/bin/python3 <script>`
Skripte: `/home/jo/.hermes/cache/scratch/r39/laneA/t1…t9.py`, Ausgaben `t4.out`, `t5.out`, `t6.out`, `t7.out`, `t8.out`.
Nichts im Repo geändert.

---

## A1 — P2 — `code_batch_refactor(path=<einzelne Datei>)` schreibt das **ganze Verzeichnis** um
**Datei:** `tools/batch.py:738` (`directory = str(target) if target.is_dir() else str(target.parent)`), Schema `tools/batch.py:1054` („Directory or file path").

**Root-Cause:** Der Einzeldatei-Fall wird nur zum *Verzeichnis* verbreitert; `path` fließt danach nirgends mehr in Scan/Apply ein. `--update-all` läuft über `directory` mit `file_glob` → alle Geschwisterdateien werden mitgeschrieben. Der Payload meldet sogar `"path": <Verzeichnis>`.

**Beleg (t6.py, H1):** Verzeichnis mit `target.ts`, `other.ts`, `sub/deep.ts`; Aufruf `code_batch_refactor_tool(path="…/h1/target.ts", … dry_run=False)` →
`files_changed 3`, `files_actually_changed 3`, `backups_created 3`, danach
`target: 'console.info(t)'`, `other: 'console.info(o)'`, `deep: 'console.info(d)'`.
Erwartet: nur `target.ts`.

**Fix-Skizze:** Bei `target.is_file()` Scan/Apply auf genau diese Datei beschränken — entweder `_ast_grep_scan`/`_ast_grep_apply` mit `directory=str(target)` + `file_glob=durchreichen` (ast-grep akzeptiert Dateipfade) oder Preview auf `Path(candidate) == target` filtern und nach `_ast_grep_apply` auf eine dateibasierte Variante ausweichen.

---

## A2 — P2 — ast-grep-Midrun-Fehler: Backups existieren, Payload nennt sie nicht
**Datei:** `tools/batch.py:808-818` (Backups), Early-Return `tools/batch.py:828-846` (Payload ohne `backups_created`).

**Root-Cause:** `backups` wird vor dem Apply gefüllt; der Fehlerzweig baut sein eigenes `fmt_ok({...})` ohne die Backup-Keys. Der Agent liest „partial" + „files_changed_by_failed_run" und weiß nicht, dass 2 Sicherungen im Backup-Verzeichnis liegen (und wo).

**Beleg (t5.py, G3):** `b.ts` auf 0444, `a.ts` schreibbar, `dry_run=False` → ast-grep `rc=6 … Permission denied`;
Payload enthält `status: partial`, `files_actually_changed 1`, `error`, `hint` — **kein** `backups_created`/`backup_files`.
Auf Platte: `backups3/` = `['20261209-145016-a.ts', '20261209-145016-b.ts']` (2 Dateien). `a.ts` == `console.info(a)`.

**Fix-Skizze:** Im Fehlerzweig `"backups_created": len(backups)` und `"backup_files": backups[:50]` mitschreiben (identisch zum Erfolgszweig) — die Information liegt bereits vor.

---

## A3 — P3 — `backups_created` zählt Preview-Kandidaten, nicht tatsächlich geschriebene Dateien
**Datei:** `tools/batch.py:808-818` (Backup über `preview`, nicht über `_files_changed_since`).

**Root-Cause:** Backup-Schleife läuft über die Scan-Kandidaten; scheitert ast-grep für eine Datei, existiert trotzdem ein Backup, und `backups_created` ist um diese Datei zu hoch (Aussage „Anzahl gesicherter Originale" stimmt, Aussage „Anzahl geänderter Dateien mit Backup" nicht).

**Beleg (t5.py, G3):** 2 Backups auf Platte (`a.ts` + `b.ts`), aber nur **1** Datei geändert (`a.ts` → `console.info(a)`, `b.ts` unverändert `console.log(b)`). `backups_created` folgt in diesem Zweig ohnehin nicht (A2), im Erfolgszweig wäre die Zahl 2 bei 1 Änderung.

**Fix-Skizze:** Nach dem Apply `backups_created` aus `len(_files_changed_since(pre_state)) ∩ preview` bilden oder das Feld in `backups_created` (vorher) und `backups_for_changed_files` (nachher) trennen.

---

## B1 — P2 — `_apply_workspace_edit` schreibt **doppeltes BOM** (R10-5 nur in `server.py` gefixt)
**Datei:** `lsp/extra/actions.py:94` (`write_source(fp, new_content, encoding)`) vs. `lsp/bridge/server.py:400-402` (BOM-Strip, R10-5).

**Root-Cause:** Die zweite, unabhängige Kopie des Apply-Pfads hat den BOM-Abzug nicht mitbekommen. `write_source` mit `encoding="utf-8-sig"` schreibt selbst ein BOM; ein Volltext-Edit, dessen `newText` das BOM aus dem `didOpen`-Text enthält, ergibt zwei.

**Beleg (t5.py, G1):** Datei `b"\xef\xbb\xbfprint(1)\n"`, Edit `0:0..1:0` mit `newText="\ufeffprint(2)\n"` →
`status: [{'status': 'ok'}]`, Bytes `b'\xef\xbb\xbf\xef\xbb\xbfprint(2)\n'`, BOM-Zahl **2**.
Erwartet: 1 BOM (wie `server.py`).

**Fix-Skizze:** Den BOM-Strip aus `server.py` in eine gemeinsame Funktion ziehen (beide Pfade nutzen `_apply_edits_by_file` bzw. `_apply_workspace_edit`; besser: `actions._apply_workspace_edit` durch `server._apply_edits_by_file` ersetzen — die Datei ist funktional ein Duplikat).

---

## B2 — P2 — Resource-Ops (`create`/`rename`/`delete`) werden **stillschweigend verworfen**, Payload ohne Hinweis
**Datei:** `lsp/extra/actions.py:52-57` (`if "textDocument" in doc_change` — alles andere fällt weg); identisch `lsp/bridge/server.py:252-256`.

**Root-Cause:** `documentChanges` kennt vier Formen; nur die TextEdit-Form wird gelesen. Ein Rename/Create/Delete erzeugt weder Status-Eintrag noch Fehler. `code_action_tool` meldet dann `applied: False`, `edits_applied: []`, `failed_files: []` — von „Aktion hatte nichts zu tun" nicht unterscheidbar.

**Beleg (t3.py, E1 + t8.py, J2):** Action mit nur `{"kind":"rename", oldUri→newUri}` →
`applied False, edits_applied [], applied_files [], failed_files [], command_result None`; `n.py existiert: False`, Original unverändert. Kein Fehlertext.
(t5.py, G2, direkt auf `_apply_workspace_edit`: `[]` — nicht einmal ein Status-Eintrag; `created.py existiert: False`.)

**Fix-Skizze:** Unbekannte `kind`-Werte als `{"file": uri, "status": "error: resource operation 'rename' not supported"}` in `applied` aufnehmen (dann greift R38-04 und der Aufruf endet als `fmt_err`), oder Rename/Create/Delete implementieren (`os.replace`, `touch`, `unlink`) — mit `guard_write` vor jedem Schritt.

---

## B3 — P2 — URIs werden nicht prozent-dekodiert: Edits an Pfaden mit Leerzeichen scheitern komplett
**Datei:** `lsp/extra/actions.py:56` (`fp = uri[7:]`), `lsp/bridge/server.py:250` und `:255` (gleiche Zeile).

**Root-Cause:** Kein `urllib.parse.unquote`. LSP-Server liefern `file:///tmp/x%20y.py`; der Code schreibt `%20` wörtlich in den Pfad.

**Beleg (t3.py, E3):** Datei `…/e3/x y.py`, URI `file://…/x%20y.py`, ein Edit →
`❌ Error: Kein Edit uebernommen — …/x%20y.py: error: [Errno 2] No such file or directory`. Datei bleibt unverändert. Jeder Code-Action-Apply auf Pfaden mit Leerzeichen, `#`, `%`, Umlauten ist damit unmöglich.

**Fix-Skizze:** `from urllib.parse import unquote, urlparse`; `fp = unquote(urlparse(uri).path)` in *einer* gemeinsamen `_uri_to_path()` (die drei Stellen zusammenführen).

---

## B4 — P3 — Keine Overlap-/Range-Validierung: korrupter Inhalt mit `status: ok`
**Datei:** `lsp/extra/actions.py:90-93` (Sortierung nur nach `start_off`, kein `start_off <= end_off`, keine Overlap-Prüfung); `server.py:389-394` gleich.

**Root-Cause:** Edits werden von hinten nach vorn verkettet; überlappende oder invertierte Ranges erzeugen Doppel-/Verschluck-Texte, ohne dass irgendetwas anschlägt.

**Beleg (t3.py, E4/E5):**
- Zwei Edits auf `0:0-0:10` und `0:5-0:8` in `"alpha beta gamma\n"` → Inhalt `'Xamma\n'`, `status: ok`, `applied: True`.
- Edit `start 0:9 → end 0:5` (invertiert) → `'alpha bet beta gamma\n'`, `status: ok`.
Erwartet: `fmt_err` bzw. Reject der Datei.

**Fix-Skizze:** `if start_off > end_off: raise ValueError(...)` und Overlap-Check der sortierten Liste (`prev_start < cur_end` → Fehler). Zusätzlich `content[start_off:end_off]` gegen `edit.get("expected")` prüfen, wo vorhanden.

---

## B5 — P3 — Aktion mit `command` und JSON-`null`-Result meldet `applied: False`; server-seitiges `applyEdit` wird hart abgelehnt
**Datei:** `lsp/extra/actions.py:208` (`bool(ok_files) or cmd_result is not None`), `lsp/bridge/server.py:1402` (`"workspace/applyEdit": lambda params: {"applied": False}`).

**Root-Cause:** `applied` hängt am Wahrheitswert des Command-*Results*. Viele Server liefern `null` (erfolgreich ausgeführt) → Payload behauptet „nichts passiert", obwohl der Command lief. Server, die den Fix ausschließlich per `workspace/applyEdit` anwenden, verlieren ihn komplett (Bridge antwortet „applied: false") — ohne dass der Payload das benennt.

**Beleg (t3.py, E6):** Stub-Bridge, Action nur mit `command`; `execute_command` → `None` (JSON-null) →
`applied False`, `edits_applied []`, **aber** `command ausgefuehrt: [('stub.organize', ['file://…/m.py'])]`.

**Fix-Skizze:** Getrennte Felder `command_sent: True` und `command_result`; `applied` = `bool(ok_files) or command_sent`. Bei `applyEdit`-Ablehnung einen Hinweis in den Payload (`"note": "server-side applyEdit refused by bridge"`), damit der Agent den Fix per TextEdit nachziehen kann.

---

## B6 — P3 — Irreführende Fehlermeldung „Path not found" für zwei andere Ursachen
**Datei:** `lsp/extra/actions.py:174-175` (`apply_index` außerhalb des Bereichs), `:146` (Bridge fehlt / nicht initialisiert).

**Root-Cause:** Copy-Paste derselbe String; der Pfad existiert in beiden Fällen.

**Beleg (t3.py, E7):** Eine Action, `apply_index=5` →
`❌ Error: Path not found: /home/jo/.hermes/cache/scratch/r39/laneA/e7/m.py` (Datei existiert).
**Fix-Skizze:** `f"apply_index {apply_index} out of range (0..{len(actions)-1}; {len(actions)} Aktionen)"` bzw. `f"Kein LSP-Bridge fuer {lang} — Server installiert?"`.

---

## C1 — P2 — `write_source` hat **keinen** Dateiart-Guard und blockiert unbegrenzt auf einer FIFO
**Datei:** `_offsets.py:231-234` (`existing = target.read_bytes()`), Guard existiert nur im Lesepfad (`_offsets.py:175-182`, `_limits.file_problem`).

**Root-Cause:** `read_source` prüft `file_problem()` (R33-C1a), `write_source` liest die Vorbelegung ungeprüft — eine FIFO blockiert im `read_bytes()` ohne Timeout. Der Rest von `write_source` (mkstemp + fsync + replace) ist korrekt, aber er wird nie erreicht.

**Beleg (t2_write.py, B/C):** `os.mkfifo()` → `write_source(fifo, "hello")` in einem Kindprozess mit 6-s-Timeout:
`B HAENGT (timeout 6s) — write_source blockiert auf FIFO, dauer 6.01s`;
`read_source(fifo)` dagegen: `OSError: not a regular file: …/fifo1`.
Erreichbarkeit: aktuell reicht kein Aufrufer eine FIFO durch (alle lesen vorher: `lsp/*`, `ast_edit_tools/*`, `migration`, `batch`-Fallback filtert per `is_file()`) — Lücke ist Guard-Asymmetrie, kein Live-Crash. Deshalb P2 und nicht P1.

**Fix-Skizze:** In `write_source` vor `read_bytes()`:
`if target.exists() and not stat.S_ISREG(os.lstat(target).st_mode): raise OSError("not a regular file: …")` — oder `_limits.file_problem(target)` mit „nicht existiert = ok".

---

## C2 — P2 — Symlinks werden beim atomaren Ersatz **zerstört**, `code_refactor`/`batch`-Fallback prüfen sie nicht
**Datei:** `tools/pattern.py:107-128` (nur `guard_write`, kein `reject_symlink_target`), `tools/batch.py:951` (nur `guard_write_in_root`), `_offsets.py:257` (`os.replace` ersetzt den Link selbst).

**Root-Cause:** `os.replace(tmp, target)` ersetzt das Verzeichnisobjekt; ein Symlink wird zum regulären File, das Ziel behält den alten Inhalt. Die LSP-Pfade haben dafür `reject_symlink_target` (`actions.py:64`, `server.py:358`), die Refactor-Pfade nicht — inkonsistente Policy (R8-07).

**Beleg:**
- t4.py, F6 (Verzeichnismodus `code_refactor_tool`): `link.py → real.py`; danach `link noch Symlink? False`, beide Dateien `bar(1)`; der Link wurde als eigene „geänderte Datei" gezählt.
- t7.py, I3 (`code_batch_refactor`, Fallback): `link is_symlink: False`, `files_scanned 2 / files_changed 2 / backups_created 2` für **eine** logische Datei.
- t2_write.py, D: direkter `write_source`-Aufruf auf einen Link → `link is_symlink: False`, `real` behält `orig`.

**Fix-Skizze:** `reject_symlink_target()` in `_apply_refactor_changes` (pattern.py) und in der Batch-Fallback-Schleife ergänzen (wie in den LSP-Pfaden) — oder in `write_source` selbst `target.is_symlink()` ablehnen, damit kein künftiger Aufrufer die Regel vergessen kann.

---

## C3 — P3 — Neue Dateien werden mit 0644 angelegt, `chmod` umgeht die umask
**Datei:** `_offsets.py:241` (`mode = 0o644`) + `:256` (`os.chmod(tmp_name, mode)`).

**Root-Cause:** Der Default ist hart kodiert und wird per `chmod` gesetzt; `mkstemp` legt 0600 an, das anschließende `chmod` hebt die umask auf. In einem 0700-Verzeichnis entsteht so eine weltlesbare Datei.

**Beleg (t9.py, K2):** `umask(0o077)`, `write_source` auf eine neue Datei → `mode 0o644` (erwartet `0o600`). Bestehende Datei: `0o640` bleibt erhalten (korrekt).

**Fix-Skizze:** Für neue Dateien `0o666 & ~umask` verwenden (`os.umask` temporär lesen ist racey → besser: `mode = 0o600` als Default für neu erzeugte Dateien, analog `mkstemp`).

---

## C4 — P3 — Hardlinks werden gebrochen (Daten divergieren still)
**Datei:** `_offsets.py:257` (`os.replace`).

**Root-Cause:** Ersatz des Inodes; andere Namen desselben Inodes behalten den alten Inhalt. Bei `nlink > 1` ist das ein stiller Datenverlust.

**Beleg (t7.py, I1):** `b.py` hardlink auf `a.py`; `write_source(a, "x = 2\n")` → `a: 'x = 2'`, `b: 'x = 1'`, `nlink a: 1, b: 1`.

**Fix-Skizze:** Bei `st_nlink > 1` entweder in-place schreiben (kein `os.replace`) oder die Operation mit Hinweis ablehnen; mindestens im Result vermerken.

---

## C5 — INFO — `backup_file` folgt Symlinks; der Kommentar in `batch.py` behauptet `O_NOFOLLOW`
**Datei:** `_offsets.py:283` (`dest.write_bytes(payload)`), Kommentar `tools/batch.py:959` („dort mit O_NOFOLLOW").

**Root-Cause:** Kein `O_NOFOLLOW`/`O_EXCL` in `backup_file`; `root.mkdir(exist_ok=True)` folgt einem Symlink auf das Backup-Verzeichnis. Der Kommentar ist falsch (irreführend für den nächsten Reviewer).

**Beleg (t9.py, K3):** `CODE_INTEL_BACKUP_DIR` als Symlink auf ein anderes Verzeichnis → `backup_file` liefert `…/bk_link/20261209-145217-a.py`, die Datei landet im Linkziel (kein Fehler, kein Hinweis).

**Fix-Skizze:** Kommentar korrigieren oder `os.open(dest, O_CREAT|O_EXCL|O_NOFOLLOW|O_WRONLY)` + `os.write` implementieren.

---

# Widerlegt (geprüfte Nicht-Befunde)

1. **R38-05 Pfadformat (Auftrag 1) — Fix wirkt.** `ast-grep run --json=compact <dir>` spiegelt das übergebene Präfix: absolut → `'/…/proj/b.ts'`, relativ → `'proj/b.ts'`, `'.'` → `'b.ts'` (t1.py, Messung oben). `code_batch_refactor_tool` normalisiert aber **immer** per `os.path.abspath` (`batch.py:735`), daher sind die Preview-Pfade absolut und `Path(_fp).is_file()` greift.
   End-to-End: relativer `path`-Parameter `"j1"` bei `cwd=…/laneA`, `dry_run=False` → `backups_created 1`, `backup_files ['…/20261209-145153-a.ts']` (t8.py, J1); absoluter Pfad aus fremdem cwd → `backups_created 2` (t1.py). Kein stiller Backup-Verlust. *Latent:* ein künftiger Aufrufer mit relativem `directory` würde 0 Backups bekommen (dann ist `Path(rel).is_file()` cwd-abhängig) — deshalb nur INFO, kein Befund.

2. **Doppelzählung `backups` ast-grep + Fallback (Auftrag 2) — nein.** `backups` ist eine lokale Liste je Aufruf (`batch.py:770`); die beiden Zweige sind über `used_fallback` exklusiv (ast-grep-Fehler vor dem Apply → früher Return `batch.py:783/825`; `used_fallback` wird nur gesetzt, wenn `matches is None` oder `sg_path is None`, `batch.py:853-860`). Gemessen: Fallback-Lauf 1 Backup pro Datei (t7.py, I4: `backups_created 1`, `changes_applied 2`), ast-grep-Lauf 2 Backups für 2 Dateien (t1.py). Keine Dubletten, keine Wiederverwendung zwischen Pfaden. Die *einzige* echte Störung in diesem Bereich ist A2 (Liste wird im Fehlerzweig nicht berichtet).

3. **`write_source` Kodierung/Zeilenenden/Atomarität (Auftrag 3) — korrekt.** CRLF bleibt CRLF (`t4.py F5`: `b'bar(1)\r\nkeep\r\nbar(2)\r\n'`); UTF-8-Reinschrift wird als `utf-8` erkannt, ein Nicht-ASCII-Insert gelingt (`t9.py K1`); Modus bestehender Dateien bleibt (`0o640`, K2); kein tmp-Rest bei Fehler (`_offsets.py:258-263`, `except BaseException` + `unlink`); `is_too_large` ist im Schreibpfad irrelevant, weil die Aufrufer vorher lesen/filtern.
   Größen-Risiko `_snapshot_files` (`batch.py:49` liest ganze Dateien): nicht real — ast-grep liefert für eine 40,8-MB-`.ts`-Datei **keine** Treffer (`[]`), RSS-Zuwachs gemessen **0 MB**; `_probe_candidate_files` meldet sie als „file too large" (>5 MB).

4. **R38-04 `applied` im TextEdit-Zweig — wirkt.** Scheitert jede Datei, kommt `fmt_err("Kein Edit uebernommen — …")` (`actions.py:201-205`), Beleg t3.py E3 (alle Dateien im Fehler → `❌ Error`). Teilfehler setzen `partial` + `warning` (`:215-220`). Verbleibende Lücken sind B2/B3/B5, nicht der R38-04-Zweig selbst.

5. **`code_refactor` (Auftrag 5): `dry_run`-Default, Rollback, Überschreibschutz.** Default `dry_run=True` schreibt nichts (`t4.py F2`: Datei bleibt `'foo(1)\nfoo(2)\n'`); `dry_run=False` schreibt korrekt (`F3`: `'bar(1)\nbar(2)\n'`). Kein Rollback im Verzeichnismodus ist bewusst und wird als `status: partial` + `error_details` gemeldet (`refactor_extractor.py:168-170`) — kein stiller Erfolg. Überschreibschutz: `guard_write` in `_apply_refactor_changes` (`pattern.py:115`) greift; Denylist-Verstoß → `{"error": …}` → `errors` → partial.

6. **ast-grep-Spalten bei Mehrbyte-Zeichen — kein Byte-Drift.** `Pos.column` ist zeichenbasiert: Zeile `s = "äöü"; foo(x)` → Startspalte 17, `_build_refactor_changes` liefert `original == 'foo(x)'`; echter Write ergibt `s = "äöü"; bar(x); t = 1` (t4.py F1/F4). Die Multi-Line-Normalisierung (`R10-C8`) ist damit ebenfalls sauber.

7. **`file_glob=""` (Handler-Default) — kein Wildwuchs.** ast-grep beschränkt auf die Sprach-Endungen (`h2`: nur `a.ts`, `.bin`/`.txt` ignoriert) (t6.py, H2).

# Nicht geprüft / Grenzen
- Kein echter LSP-Server im Loop: `_apply_workspace_edit`/`code_action_tool` wurden mit einer Stub-Bridge gemessen (Payload-Logik 1:1 real, `actions.py:181-221`). Die WorkspaceEdit-Inhalte entsprechen dem, was pylsp/pyright senden (Volltext-Edit mit BOM, Rename-`documentChanges`, percent-kodierte URIs).
- `workspace/applyEdit`-Ablehnung (B5) ist per Code + Stub belegt, nicht gegen einen echten Server, der diesen Weg nutzt.
