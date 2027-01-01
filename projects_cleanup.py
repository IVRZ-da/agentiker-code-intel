"""Projekt-Cache-Cleanup — findet tote/Junk-Cache-Dateien und loescht sie nur auf Wunsch (t09).

Read-only Klassifikation (dry_run=True ist Default):
- symidx_<h>.json: project_root unter Junk-Praefixen/-Markern, nicht mehr vorhanden oder
  JSON unlesbar
- search_/callgraph_/graph_<h>.db: zugehoeriger Root junk/fehlend oder gar kein
  symidx-Mapping vorhanden ("ohne symidx-Root")

Dateien von registrierten Projektordnern (bridge.list_projects) werden nie gemeldet.
Stdlib-only, keine relativen Importe (Dashboard laedt per ``_load_module``).
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Optional

PLUGIN_ID = "agentiker-code-intel"

#: Praefixe/Marker fuer Wegwerf-Wurzeln (Tests koennen die Konstanten ersetzen).
JUNK_PREFIXES = ("/tmp/", "/var/tmp/", "/dev/shm/", "/usr/lib/")
JUNK_MARKERS = ("/.hermes/cache/scratch", "/pytest-of-", "/.pytest_cache/")


def hermes_home() -> Path:
    raw = os.environ.get("HERMES_HOME", "").strip()
    return Path(raw) if raw else (Path.home() / ".hermes")


def plugin_data_dir() -> Path:
    return hermes_home() / "plugin-data" / PLUGIN_ID


def _search_dir() -> Path:
    raw = os.environ.get("CODE_INTEL_SEARCH_DIR", "").strip()
    return Path(raw).expanduser() if raw else plugin_data_dir() / "search"


def _callgraph_dir() -> Path:
    raw = os.environ.get("CODE_INTEL_CALLGRAPH_DIR", "").strip()
    return Path(raw).expanduser() if raw else plugin_data_dir() / "callgraph"


def _hash12(path: Any) -> str:
    root = Path(str(path)).expanduser()
    try:
        resolved = root.resolve()
    except OSError:
        resolved = root
    return hashlib.sha256(str(resolved).encode("utf-8", "replace")).hexdigest()[:12]


def _owns(folder: str, path: str) -> bool:
    f = str(folder or "").rstrip("/\\")
    t = str(path or "").rstrip("/\\")
    if not f or not t:
        return False
    return t == f or t.startswith(f + os.sep) or t.startswith(f + "/")


def _registered_folders(bridge: Any) -> list[str]:
    if bridge is None:
        return []
    try:
        projects = bridge.list_projects(include_archived=True)
    except Exception:  # noqa: BLE001 — Cleanup darf an der Bridge nicht scheitern
        return []
    folders: list[str] = []
    for project in projects or []:
        if not isinstance(project, dict):
            continue
        for entry in project.get("folders") or []:
            if isinstance(entry, dict):
                path = str(entry.get("path") or "").strip()
                if path:
                    folders.append(path)
    return folders


def _junk_reason(root: Optional[str]) -> Optional[str]:
    """Grund, warum ein Root Wegwerf ist (None = behalten)."""
    if not root:
        return "root fehlt"
    if root.startswith(JUNK_PREFIXES) or any(marker in root for marker in JUNK_MARKERS):
        return "junk-root"
    try:
        if not Path(root).is_dir():
            return "root fehlt"
    except OSError:
        return "root fehlt"
    return None


def _size(path: Path) -> int:
    try:
        return int(path.stat().st_size)
    except OSError:
        return 0


def cleanup_cache(*, dry_run: bool = True, bridge: Any = None) -> dict[str, Any]:
    """Cache-Kandidaten finden; nur bei ``dry_run=False`` wirklich loeschen."""
    protected = _registered_folders(bridge)
    protected_hashes = set()
    for folder in protected:
        try:
            protected_hashes.add(_hash12(folder))
        except Exception:  # noqa: BLE001
            continue

    def _is_protected(file_hash: str, root: Optional[str]) -> bool:
        if file_hash and file_hash in protected_hashes:
            return True
        return bool(root) and any(_owns(folder, root) for folder in protected)

    items: list[dict[str, Any]] = []
    roots_by_hash: dict[str, str] = {}

    cache_dir = plugin_data_dir() / "cache"
    try:
        symidx_files = sorted(cache_dir.glob("symidx_*.json")) if cache_dir.is_dir() else []
    except OSError:
        symidx_files = []
    for path in symidx_files:
        stem = path.name[:-len(".json")] if path.name.endswith(".json") else path.name
        file_hash = stem.split("_", 1)[1] if "_" in stem else ""
        root: Optional[str] = None
        reason: Optional[str] = None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            reason = "symidx unlesbar"
        else:
            if isinstance(data, dict) and isinstance(data.get("project_root"), str):
                root = data["project_root"]
            else:
                reason = "symidx unlesbar"
        if root is not None:
            roots_by_hash[file_hash] = root
            if reason is None:
                reason = _junk_reason(root)
        if _is_protected(file_hash, root):
            continue
        if reason is not None:
            items.append({"path": str(path), "bytes": _size(path), "reason": reason})

    db_groups = (
        (_search_dir().glob("search_*.db"), "search"),
        (_callgraph_dir().glob("callgraph_*.db"), "callgraph"),
        ((plugin_data_dir() / "code_graph").glob("graph_*.db"), "graph"),
    )
    for pattern, _kind in db_groups:
        try:
            files = sorted(pattern)
        except OSError:
            files = []
        for path in files:
            name = path.name
            stem = name[:-3] if name.endswith(".db") else name
            file_hash = stem.rsplit("_", 1)[-1] if "_" in stem else ""
            root = roots_by_hash.get(file_hash)
            if _is_protected(file_hash, root):
                continue
            reason = _junk_reason(root) if root is not None else "ohne symidx-root"
            if reason is not None:
                items.append({"path": str(path), "bytes": _size(path), "reason": reason})
                # R56-09: SQLite legt im WAL-Modus -wal/-shm neben der .db an.
                # Sie gehoerten zum geloeschten Kandidaten; sonst blieben sie
                # als Waisen liegen (der Glob matcht sie nie wieder) und ihre
                # Bytes fehlten in der Summe.
                for suffix in ("-wal", "-shm"):
                    side = path.with_name(path.name + suffix)
                    try:
                        exists = side.exists()
                    except OSError:
                        exists = False
                    if exists:
                        items.append({
                            "path": str(side),
                            "bytes": _size(side),
                            "reason": reason + " (Seitendatei)",
                        })

    # R57-03: verwaiste SQLite-Seitendateien (-wal/-shm/-journal) ohne Basis-.db.
    # Sie entstehen, wenn die .db fehlt/entfernt wurde; der *.db-Glob der
    # Schleife oben matcht sie nie, deshalb blieben sie fuer immer liegen.
    listed_paths = {item["path"] for item in items}
    for base_glob, folder in (
        ("search_*.db", _search_dir()),
        ("callgraph_*.db", _callgraph_dir()),
        ("graph_*.db", plugin_data_dir() / "code_graph"),
    ):
        for suffix in ("-wal", "-shm", "-journal"):
            try:
                sides = sorted(folder.glob(base_glob + suffix))
            except OSError:
                sides = []
            for side in sides:
                base = side.with_name(side.name[: -len(suffix)])
                try:
                    if base.exists():
                        continue
                except OSError:
                    continue
                if str(side) in listed_paths:
                    continue
                stem = base.name[:-3] if base.name.endswith(".db") else base.name
                file_hash = stem.rsplit("_", 1)[-1] if "_" in stem else ""
                root = roots_by_hash.get(file_hash)
                if _is_protected(file_hash, root):
                    continue
                reason = (
                    (_junk_reason(root) if root is not None else "ohne symidx-root")
                    or "ohne .db"
                )
                items.append({
                    "path": str(side),
                    "bytes": _size(side),
                    "reason": reason + " (verwaiste Seitendatei)",
                })

    items.sort(key=lambda item: item["path"])
    result: dict[str, Any] = {
        "dry_run": bool(dry_run),
        "count": len(items),
        "bytes": sum(int(item["bytes"]) for item in items),
        "items": items,
        "deleted": 0,
        "errors": 0,
    }
    if not dry_run:
        deleted = 0
        errors = 0
        for item in items:
            try:
                Path(item["path"]).unlink()
                deleted += 1
            except OSError:
                errors += 1
        result["deleted"] = deleted
        result["errors"] = errors
    return result
