# Restpunkte nach 0.6.142 — Diagnose (2026-12-19)

## 1. TS/JS-Diagnostics: nur Heuristik

- `typescript-language-server` kann kein Pull: `textDocument/diagnostic` → JSON-RPC
  `-32601 Unhandled method` (live in `code_lsp op=diagnostics`).
- Er pusht auch kein `textDocument/publishDiagnostics`:
  - Bridge-Probe: `open_document` auf `/home/jo/unitos-planer/src/config.ts` → 10 s kein
    `_diagnostics_cache`-Eintrag.
  - Fehler-Datei `/tmp/tsprobe/a.ts` (tsconfig mit `include: ["."]`, `const y: number = 'a'`)
    → 10 s kein Publish.
  - Client-Dispatch funktioniert nachweislich: eingehende Notifications
    `window/logMessage` + `$/typescriptVersion` kommen an; kein `publishDiagnostics`.
- Fazit (Stand 0.6.143): echte TS-Diagnostics waren mit diesem Server nicht zu holen
  (weder Pull noch Push). In 0.6.144 umgesetzt: `_tsc_diagnostics()` laeuft
  `tsc --noEmit --pretty false -p tsconfig.json` (lokales node_modules/.bin/tsc zuerst),
  gefiltert auf die angefragte Datei, Antwort `method: "tsc"`. Die AST-Heuristik bleibt
  nur als Fallback, wo tsconfig oder tsc fehlen (dann weiter `ast_heuristic` + Warnung).

## 2. code_edit rename: Referenzen in test/ fehlen im Workspace-Edit

- `unitos-planer/tsconfig.json`: `"include": ["src"]` → `test/` liegt außerhalb des
  TS-Programms. `test/r5-r4-reste.ts` importiert `../src/config.js` und ruft
  `scryptHashProblem` 12× (Zeilen 71–94). tsserver kennt die Datei nicht → kein Edit
  im `workspace/applyEdit`, der Abwehr-Check bricht korrekt ab.
- Fix: Fehlertext/Hinweis nennen, dass die Datei außerhalb des TS-Programms liegt
  („nicht im tsconfig include") + `code_edit op=refactor` (Text-Level) als Weg.

## 3. base_ref: hart "main"

- `tools/diff_analysis.py:105` `base: str = "main"` (Schema-Default `"main"`),
  `review_assistant.py:137` `base="main"`, `impact.py:699` `base_branch="main"` hat
  bereits Auto-Erkennung (`git branch --list main master develop release`).
- `unitos-planer`: Branch `master`, kein `origin/HEAD` → live
  `unknown base ref 'main' — not found in /home/jo/unitos-planer`.
- Fix: gemeinsamer Helper `_default_base_ref(repo)`: explizit übergebener Wert bleibt;
  sonst `git symbolic-ref --short refs/remotes/origin/HEAD` → aktueller Branch
  (`rev-parse --abbrev-ref HEAD`) → Fallback `main`.
