# Bughunt Runde 39 — Gegenproben im Hauptprozess

Regel: ein P2 gilt erst als Befund, wenn die Zahl hier steht. Alle Läufe im
Frischprozess (`cd /tmp && env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins
/home/jo/.hermes/hermes-agent/venv/bin/python3 …`), nie im laufenden Gateway
(dort sind die Plugin-Module gecacht).

## probe04_schreibpfade.py (A1, A2, B1, B2, B3, C1, C2)

    === A1: batch_refactor(path=<Einzeldatei>) ===
      files_changed: 3 | actually: 3
      inhalt target/other/deep: ['console.info(t)', 'console.info(o)', 'console.info(d)']
    === B1: doppeltes BOM ===
      status: [{'file': '.../b1.py', 'edits': 1, 'status': 'ok'}] | BOM-Anzahl: 2
      bytes: b'\xef\xbb\xbf\xef\xbb\xbfprint(2)\n'
    === B2: documentChanges rename (resource operation) ===
      status: [] | new.py existiert: False
    === B3: URI mit Prozent-Kodierung ===
      uri: file:///.../b3/x%20y.py
      status: [{'file': '.../x%20y.py', 'status': "error: [Errno 2] No such file or directory"}]
      inhalt: 'alpha\n'
    === C1: write_source auf FIFO (6s-Timeout) ===
      HAENGT (Timeout 6s) — FIFO blockiert
    === C2: write_source auf Symlink ===
      link ist noch Symlink: False | real: 'orig = 1\n'
    === A2: ast-grep-Midrun-Fehler, Payload ohne backups ===
      status: error | backups_created im Payload: None | backup_files: None
      Error: ast-grep rewrite failed — keine Datei wurde geaendert. Ursache: rc=6: Permission denied
      auf Platte: [..., '20261209-145706-a.ts', '20261209-145706-b.ts']

Erwartung je Fall: A1 → 1 Datei; B1 → 1 BOM; B2 → Status-Eintrag oder Fehler;
B3 → Datei geändert; C1 → OSError, kein Blockieren; C2 → Link bleibt Link;
A2 → `backups_created: 2` im Payload. **Alle sieben Erwartungen verletzt.**

## probe05_queries_live.py (F1/F2, F3, F4, F5, F6, F8, F9, F10, F11, F12)

    registrierte AST-Tools: 43
    === F1/F2: search_by_error auf .ts ===
      ts : {'total': 0, 'files_scanned': 0, 'results': {'raise/throw': [], 'catch/except': [], 'custom_classes': []}}
      py : {'total': 0, 'files_scanned': 1, ...}
    === F3/F4: Import-Graph rust/java ===
      f3.rs: []        (use std::collections::HashMap;)
      f4.java: []      (import java.util.List;)
    === F5/F6: Presets ===
      py : Invalid tree-sitter query: Invalid field name at row 0, column 27: attr
      tsx: Invalid tree-sitter query: Invalid syntax at row 0, column 0
    === F8/F9/F10: type_hierarchy supertypes ===
      ts L1 class A implements Store<Product>   -> None
      ts L2 interface B extends BaseT<string>   -> None
      ts L3 interface C extends a.b.Base        -> None
      ts L4 abstract class D extends Base       -> None
      ts L5 const E = class extends Base {};    -> None
      py L1 class A(Generic[T])                 -> None
      py L3 class B(*bases)                     -> None

## probe06_rest.py + Nachlauf (F11, F12, F13, P2-21)

    === P2-21: dependency_graph direction ===
      direction=incoming  -> graph incoming
      direction=LR        -> graph LR
      direction=outgoing  -> graph outgoing

    === F11/F12: subtypes (korrekte Signatur (path, line, stats)) ===
     subtypes interface Root: None      (Kid implementiert Root)
     subtypes Kid (mjs-Kind) : None     (Kid2 extends Kid in kid2.mjs)

    === F13 Budget ===
     dauer 0.07s stats: {'limit_reached': True, 'files_scanned': 2000,
                         'elapsed_s': 0.06, 'max_files': 2000, 'time_budget_s': 2.0}
     result: None      (2100 .py + target.ts im selben Verzeichnis)

## diff-Audit (probe01, probe02, probe03)

    probe01 kwargs-Form : args-dict line=5 -> OK; kwargs line=5 -> "got None" (P3-08)
    probe02 R38-05      : path="src" relativ -> backups_created 1, Backup-Datei vorhanden
    probe03 R38-Queries : python/typescript/javascript KOMPILIERT;
                          ts: extends, ns.D, implements, interface-extends, Generic-Typ
                          js: extends, ns.D
                          py: B, collections.abc.Sized, (B, Mixin), metaclass=

## Was die Proben NICHT zeigen

- Kein echter LSP-Server im Loop (Stub-Bridge wie Lane A) — die Payload-Logik ist
  dieselbe, die Übertragung von `workspace/applyEdit` nicht.
- Kein Dauertest über 2000+ Dateien (F13 nur mit leerem `.py`-Füllmaterial).
- Die LSP-Tool-Registrierung ist im nackten Frischprozess nicht ladbar
  (`register()` → `ModuleNotFoundError: hermes_yaml`); P2-19/P2-20 stehen daher
  auf Code-Lesen + Lane-Live-Beleg, nicht auf meiner eigenen Zahl.
