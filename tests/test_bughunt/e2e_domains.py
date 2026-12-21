"""Frischprozess-E2E fuer die Bughunt-Domain-Persistenz.

Wird von ``tests/test_memory_persist.py::test_domains_persist_end_to_end``
gestartet — nicht von pytest gesammelt (kein ``test_``-Praefix).

Beweist die Nahtstellen nach dem Research-Abgang (0.6.71):
  B1  bughunt: Session unter SCOUT_DATA_DIR, Persistenz schreibt scope=bughunt.
  B2  Hooks: ``_register_hooks`` verdrahtet bughunt; die Memory-Persistenz haengt
      an ``on_session_finalize`` (nicht an das Turn-Ende on_session_end).

Exit 0 = alle Checks gruen.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

DATA = Path(os.environ["SCOUT_DATA_DIR"])
DATA.mkdir(parents=True, exist_ok=True)
os.environ["SCOUT_MEMORY_BACKEND"] = "fts5"

import scout  # noqa: E402
from code_intel.bughunt._compat import memory  # noqa: E402
from code_intel.bughunt.tools import session as session_tools  # noqa: E402
from fts5_memory.store import Store  # noqa: E402

failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if not cond:
        failures.append(f"{name} [{detail}]")


# ── B1: bughunt startet und persistiert ─────────────────────────────────
project = DATA / "rr-e2e-projekt"
project.mkdir(parents=True, exist_ok=True)
started = json.loads(session_tools.bug_hunt_start({"project": str(project)}))
sid = started.get("session_id") or (started.get("data") or {}).get("session_id")
check("B1 Session gestartet", bool(sid), str(started)[:200])
check("B1 Session unter SCOUT_DATA_DIR",
      any(DATA.rglob(f"*{sid}*")) if sid else False)

db2 = DATA / "bughunt.db"
store = Store(db_path=db2)
try:
    check("B1 persist_bughunt schreibt", memory.persist_bughunt(store=store) is True)
finally:
    store.close()
rows = Store(db_path=db2).search("rr-e2e-projekt", limit=10, scope="bughunt")
check("B1 mindestens 1 Zeile in scope=bughunt", len(rows) >= 1, f"{len(rows)}")
check("B1 Zeile nennt die Session", bool(rows) and bool(sid) and str(sid) in rows[0]["content"])


# ── B2: Hooks ────────────────────────────────────────────────────────────
class FakeCtx:
    def __init__(self):
        self.hooks: dict[str, list] = {}

    def register_hook(self, name, fn):
        self.hooks.setdefault(name, []).append(fn)


ctx = FakeCtx()
scout._register_hooks(ctx)
post = ctx.hooks.get("post_tool_call", [])
end = ctx.hooks.get("on_session_end", [])
fin = ctx.hooks.get("on_session_finalize", [])
modules = " ".join(getattr(f, "__module__", "") for f in post)
check("B2 bughunt-Hook registriert", "bughunt_hooks" in modules)

# Turn-Semantik: on_session_end feuert pro Turn — die Persistenz darf dort NICHT
# haengen, sonst schreibt jeder Turn einen Zwischenstand.
check("B2 memory-Persistenz auf on_session_finalize",
      memory.on_session_end in fin and memory.on_session_end not in end)
check("B2 kein research-Hook mehr",
      not any("research" in getattr(f, "__module__", "") for f in post))

if failures:
    print("FAIL:")  # noqa: T201 — E2E-Skript, Ausgabe ist der Vertrag
    for f in failures:
        print("  -", f)  # noqa: T201
    sys.exit(1)
print("PASS: alle Domain-Nahtstellen gruen")  # noqa: T201
