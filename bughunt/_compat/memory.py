"""Persistenz der Scout-Sessions in das lokale fts5-memory.

gate-allow-honcho: Dieses Modul dokumentiert, was es ersetzt.

Beim Session-Ende wird die Bughunt-Zusammenfassung geschrieben.

Warum der Weg ueber den direkten Import geht
--------------------------------------------
Das Vorgaengermodul holte seinen Handler per ``registry.get_entry(...)``.
Diese Registry kennt nur die **lokalen** Plugin-Tools; Host-Tools liegen
woanders. Der Handler war deshalb immer ``None`` und die Persistenz kehrte
still zurueck. Hier wird ``fts5_memory.store.Store`` direkt importiert;
schlaegt Import oder Oeffnen fehl, wird das **einmal pro Prozess als Warnung**
geloggt und die Persistenz faellt aus (kein Crash, kein stiller Erfolg).

Der Hermes-Plugin-Loader importiert Plugins ueber eigene Specs und legt ihren
Ordner **nicht** in ``sys.path``. Im laufenden Gateway scheiterte
``import fts5_memory`` deshalb, obwohl das Plugin enabled war (R3-25). Der
Import wird darum notfalls mit ``HERMES_HOME/plugins`` bzw.
``~/.hermes/plugins`` als Suchpfad wiederholt (``_load_store_cls``).

Schalter: ``SCOUT_MEMORY_BACKEND`` = ``fts5`` (Default) oder ``off``.
"""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("scout.memory")

BACKEND_ENV = "SCOUT_MEMORY_BACKEND"
DEFAULT_BACKEND = "fts5"
VALID_BACKENDS = ("fts5", "off")

#: Domains, die beim Session-Ende persistiert werden.
DOMAINS = ("bughunt",)

_warned: set[str] = set()


def _warn_once(message: str) -> None:
    """Einmal pro Prozess warnen — ein Fehlschlag pro Aufruf waere Rauschen."""
    if message in _warned:
        return
    _warned.add(message)
    logger.warning("scout.memory: %s", message)


def backend() -> str:
    """Aktiver Backend-Name. Unbekannte Werte werden gemeldet und als fts5 genutzt."""
    value = (os.environ.get(BACKEND_ENV) or DEFAULT_BACKEND).strip().lower()
    if not value:
        return DEFAULT_BACKEND
    if value not in VALID_BACKENDS:
        _warn_once(f"unbekannter {BACKEND_ENV}={value!r} — nutze {DEFAULT_BACKEND}")
        return DEFAULT_BACKEND
    return value


def _plugin_roots() -> list[Path]:
    """Kandidaten fuer das Plugin-Verzeichnis, das ``fts5_memory`` enthaelt.

    ``HERMES_HOME/plugins`` gewinnt, ``~/.hermes/plugins`` ist der Fallback.
    Nur existierende Verzeichnisse werden geliefert.
    """
    roots: list[Path] = []
    home = os.environ.get("HERMES_HOME")
    if home:
        roots.append(Path(home) / "plugins")
    roots.append(Path.home() / ".hermes" / "plugins")
    return [root for root in roots if root.is_dir()]


def _drop_broken_module() -> None:
    """Ein halb geladenes ``fts5_memory`` aus ``sys.modules`` entfernen (R4-23).

    Scheitert ``from fts5_memory.store import Store``, weil das Paket an einem
    falschen Ort liegt, bleibt der Paket-Eintrag trotzdem in ``sys.modules`` —
    mit dem ``__path__`` des abgelehnten Verzeichnisses. Jeder weitere Versuch
    scheitert dann auch mit korrektem ``sys.path`` (gemessen: zweiter Import
    ``ModuleNotFoundError`` trotz vorhandenem ``store.py``). Nur ein Eintrag
    ohne ``store``-Submodul wird verworfen; ein gesundes Paket bleibt stehen.
    """
    import importlib

    mod = sys.modules.get("fts5_memory")
    if mod is None or "fts5_memory.store" in sys.modules:
        return
    sys.modules.pop("fts5_memory", None)
    for name in [n for n in sys.modules if n.startswith("fts5_memory.")]:
        sys.modules.pop(name, None)
    importlib.invalidate_caches()


def _store_kwargs() -> dict:
    """Store-Parameter; die DB folgt ``HERMES_HOME`` (R4-24).

    Ohne diese Bindung nutzte ein Lauf mit fremdem Profil den hartkodierten
    ``DEFAULT_DB`` des Default-Profils — also die Produktions-DB.
    """
    home = os.environ.get("HERMES_HOME")
    if not home:
        return {}
    return {"db_path": str(Path(home) / "fts5_memory" / "memory.db")}


def _load_store_cls() -> Any:
    """``fts5_memory.store.Store`` importieren, notfalls ueber den Plugin-Pfad.

    Der Gateway-Plugin-Loader legt den Plugin-Ordner nicht in ``sys.path``
    (R3-25) — ohne den Zweitversuch faellt die Persistenz dort komplett aus,
    obwohl das Plugin enabled ist.
    """
    first_error: Optional[ImportError] = None
    try:
        from fts5_memory.store import Store

        return Store
    except ImportError as exc:
        # Auf eine aeussere Variable zuweisen: Python loescht die
        # except-Variable am Blockende (PEP 3110).
        first_error = exc

    _drop_broken_module()
    added_entries: list[str] = []
    try:
        for root in _plugin_roots():
            entry = str(root)
            if entry not in sys.path:
                sys.path.insert(0, entry)
                added_entries.append(entry)
            try:
                from fts5_memory.store import Store

                logger.debug("scout.memory: fts5_memory ueber %s geladen", entry)
                return Store
            except ImportError:
                continue
        raise ImportError(f"fts5_memory nicht importierbar: {first_error}")
    finally:
        # R4-17: nur die Pfade zuruecknehmen, die wir selbst gesetzt haben und
        # die nicht gebraucht wurden. Bei Erfolg bleibt der Pfad stehen — das
        # geladene Paket kann spaeter weitere Submodule importieren.
        for entry in added_entries:
            if "fts5_memory" not in sys.modules and entry in sys.path:
                sys.path.remove(entry)


def _open_store(read_only: bool = False) -> Any:
    """Store-Instanz oder ``None``.

    Bewusst ohne ``registry.get_entry``: das war der Fehler, der die alte
    Persistenz lautlos abgeschaltet hat (Host-Tools sind dort nicht zu finden).
    """
    if backend() == "off":
        return None
    try:
        Store = _load_store_cls()
    except Exception as exc:  # noqa: BLE001 - Plugin darf fehlen
        _warn_once(f"fts5_memory nicht importierbar: {exc}")
        return None
    try:
        kwargs = _store_kwargs()
        if read_only:
            return Store(**kwargs, read_only=True)
        return Store(**kwargs)
    except Exception as exc:  # noqa: BLE001 - DB gesperrt/kaputt
        _warn_once(f"Store nicht oeffenbar: {exc}")
        return None


def _close_store(store: Any) -> None:
    try:
        store.close()
    except Exception as exc:  # noqa: BLE001
        _warn_once(f"close fehlgeschlagen: {exc}")


def memory_available() -> bool:
    """True nur, wenn der Store tatsaechlich lesbar ist.

    A5: ``Store.__init__`` oeffnet keine Verbindung (lazy in ``_connect``) —
    der frueher pruefungslose Aufruf meldete ``True`` auch bei unlesbarer DB.
    ``stats()`` erzwingt die Verbindung und wirft, wenn sie scheitert.
    """
    if backend() == "off":
        return False
    store = _open_store(read_only=True)
    if store is None:
        return False
    try:
        store.stats()
        return True
    except Exception as exc:  # noqa: BLE001
        logger.debug("scout.memory: Store nicht lesbar: %s", exc)
        return False
    finally:
        _close_store(store)


def _session_key(payload: dict) -> str:
    """Stabile Kennung fuer den Origin: Session-ID, sonst der Aufrufzeitpunkt.

    Ohne eigene Kennung landeten alle Analysis-/Research-Laeufe in einem
    gemeinsamen Origin; ``forget_origin`` haette dann die ganze Domain-Historie
    auf einmal geloescht.
    """
    for key in ("session_id", "research_id", "id"):
        value = str(payload.get(key) or "").strip()
        if value:
            return value[:80]
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")


def persist(domain: str, payload: dict, *, store: Any = None) -> bool:
    """Eine Zusammenfassung schreiben. True = neuer Eintrag angelegt.

    Der Payload enthaelt keinen Zeitstempel: erst dadurch greift die
    Idempotenz des Stores (Hash ueber den Inhalt); das Schreibdatum steht in
    der ``created_at``-Spalte.
    """
    if backend() == "off":
        return False
    own_store = store is None
    if own_store:
        store = _open_store()
    if store is None:
        _warn_once("kein fts5-Store verfuegbar — Persistenz faellt aus")
        return False

    content = None
    try:
        # R4-29: serialisieren IM try. Ein nicht serialisierbarer Payload warf
        # vorher am finally vorbei — der Store blieb offen (fd-Leak).
        content = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        origin = f"scout/{domain}/{_session_key(payload)}"
        # R4-21: ein Origin ist ein DOKUMENT (eine Session/ein Lauf), kein
        # Append-Log. `add()` dedupliziert nur ueber (hash, origin) — ein
        # geaenderter Stand auf demselben Origin legte eine ZWEITE gueltige
        # Zeile an (gemessen: 'open' und 'closed' nebeneinander). Der Store
        # verlangt fuer Dokument-Origins ausdruecklich replace_origins.
        stats = store.replace_origins(
            {origin: [{"content": content, "source": "memory", "scope": domain}]})
        changed = sum(int(stats.get(k, 0) or 0)
                      for k in ("added", "removed", "superseded", "reactivated"))
        if not changed:
            logger.debug("scout.memory: %s unveraendert (Stand bereits gespeichert)", origin)
        # Kein Delta heisst: der Stand IST bereits gespeichert. Das ist Erfolg,
        # kein Fehlschlag — `False` hier haette on_session_end ewig retrien
        # lassen, ohne dass ein Retry etwas aendern koennte.
        written = True
    except Exception as exc:  # noqa: BLE001 - Persistenz darf nichts kippen
        _warn_once(f"write fuer {domain} fehlgeschlagen: {exc}")
        written = None
    finally:
        if own_store:
            _close_store(store)
    return written is not None


def persist_outcome(written: dict[str, bool]) -> str:
    """Ausgang einer Session-Persistenz als gemeinsame Form (R3, 0.6.33).

    ``on_session_end`` schrieb den Ausgang bisher nur als Debug-Log; ein
    halber Lauf (eine Domain geschrieben, eine gescheitert) war von aussen
    nicht zu sehen und hatte ueber die vier Stellen hinweg keine gemeinsame
    Gestalt. ``fmt_partial`` ist diese Gestalt — ``status``/``ok``/``message``
    bleiben unveraendert lesbar, ``reason`` und ``written``/``failed`` kommen
    dazu.

    Rueckgabe ``""``, wenn keine Domain geschrieben wurde: dann gibt es
    keinen Teilerfolg zu melden (ein leerer Session-Lauf ist kein Fehler).
    """
    from code_intel.bughunt._compat import _fmt

    ok = [domain for domain in DOMAINS if written.get(domain)]
    failed = [domain for domain in DOMAINS if not written.get(domain)]
    if not ok:
        return ""
    if failed:
        return _fmt.fmt_partial(
            f"Persistenz teilweise: {len(ok)}/{len(DOMAINS)} Domains geschrieben",
            {"written": ok, "failed": failed},
        )
    return _fmt.fmt_ok({"written": ok}, f"{len(ok)} Domains persistiert")


def search_memory(query: str, scope: str = "", limit: int = 6) -> list[dict]:
    """Volltextsuche im Store (leere Liste, wenn kein Backend verfuegbar)."""
    if backend() == "off":
        return []
    # Lesepfad: read_only, sonst checkpointet close() die WAL des laufenden
    # Gateways (store.py R14-04) und fremde Handles laufen auf disk I/O error.
    store = _open_store(read_only=True)
    if store is None:
        return []
    try:
        return store.search(query, limit=limit, scope=scope) or []
    except Exception as exc:  # noqa: BLE001
        logger.debug("scout.memory: search fehlgeschlagen: %s", exc)
        return []
    finally:
        _close_store(store)


# ---------------------------------------------------------------------------
# Aktive Sessions einsammeln (Semantik aus dem Vorgaengermodul uebernommen)
# ---------------------------------------------------------------------------

def _bughunt_summary(obj: Any) -> Optional[dict]:
    """Bughunt-Session-Objekt → kompakte Zusammenfassung."""
    if obj is None:
        return None
    try:
        data = obj.to_dict() if hasattr(obj, "to_dict") else {}
    except Exception:  # noqa: BLE001
        data = {}
    findings = data.get("findings") or []
    order = {"P0": 0, "P1": 1, "P2": 2, "P3": 3, "P4": 4}
    severities = [str(f.get("severity")) for f in findings
                  if isinstance(f, dict) and f.get("severity")]
    return {
        "session_id": str(data.get("session_id") or ""),
        "project": str(data.get("project") or ""),
        "findings_count": len(findings),
        "severity": min(severities, key=lambda s: order.get(s, 9)) if severities else "unknown",
        # A4: ohne status/summary war der DB-Eintrag nicht vom Zwischenstand
        # einer offenen Session zu unterscheiden.
        "status": str(data.get("status") or "open"),
        "summary": str(data.get("summary") or ""),
        "closed_at": str(data.get("closed_at") or ""),
    }


def _get_bughunt_session() -> Optional[dict]:
    """Aktive Bughunt-Session (``bughunt_core`` hat keinen ``get_active_session``)."""
    return _bughunt_summary(_get_bughunt_session_obj())


def _get_bughunt_session_obj() -> Any:
    try:
        from code_intel.bughunt.bughunt_core import list_sessions, load_session

        # R9-40: der Tracker ist prozessweit und bei parallelen Hermes-Sessions
        # beliebig — die juengste offene Session auf der Platte ist eindeutig.
        for entry in list_sessions():
            if not isinstance(entry, dict):
                continue
            if str(entry.get("status") or "open") != "open":
                continue
            session = load_session(str(entry.get("session_id") or ""))
            if session is not None:
                return session
    except Exception:  # noqa: BLE001
        logger.debug("scout.memory: kein Bughunt-Session-Objekt")
    return None



def persist_bughunt(store: Any = None, session: Any = None) -> bool:
    """Bughunt-Session persistieren; die Session wird nur einmal geladen.

    ``session`` erlaubt ``bug_hunt_close``, den Endstand (status/summary) zu
    schreiben, bevor der Tracker zurueckgesetzt wird (A4).
    """
    session_obj = session if session is not None else _get_bughunt_session_obj()
    written = False
    summary = _bughunt_summary(session_obj)
    if summary:
        written = persist("bughunt", {"type": "bughunt", **summary}, store=store)

    # Muster-Ableitung lief bisher im Hook mit — hier bleibt sie, nach dem
    # Schreiben und in try/except (sie darf die Persistenz nicht kippen).
    if session_obj:
        try:
            from code_intel.bughunt.bughunt_hooks import _auto_deduce_patterns
            _auto_deduce_patterns(session_obj)
        except Exception as exc:  # noqa: BLE001
            logger.debug("scout.memory: Muster-Ableitung fehlgeschlagen: %s", exc)
    return written



def on_post_tool_call(**kwargs: Any) -> None:
    """Leichtgewichtiges Tracking: Tool-Name → Domain, nur als Debug-Log.

    R5-50: Der Hook war nur fuer die Legacy-Einzelnamen (``analysis_*`` …)
    verdrahtet; im Namespace-Modus heissen dieselben Aufrufe ``analysis``,
    ``bughunt``, ``research`` — der Dispatcher wurde nie erkannt. Die
    Registrierung in ``__init__.py`` bleibt unangetastet, deshalb hier die
    minimale Variante: Dispatcher-Namen werden mitgemappt.
    """
    tool_name = kwargs.get("tool_name", "")
    if not tool_name:
        return
    if tool_name in DOMAINS:
        logger.debug("scout: %s → %s", tool_name, tool_name)
        return
    prefixes = {
        "bug_hunt_": "bughunt",
    }
    for prefix, domain in prefixes.items():
        if tool_name.startswith(prefix):
            logger.debug("scout: %s → %s", tool_name, domain)
            return


def on_session_end(**kwargs: Any) -> None:
    """Beim Session-Ende alle aktiven Sessions persistieren.

    Wird als ``on_session_finalize`` registriert (Session-Ende), nicht als
    ``on_session_end`` — der Host feuert letzteres nach jedem Turn.
    """
    if backend() == "off":
        logger.debug("scout.memory: Backend off — nichts zu persistieren")
        return
    store = _open_store()
    if store is None:
        return  # _open_store hat bereits gewarnt
    # A8: DOMAINS ist die einzige Quelle — die Aufrufe standen hier hart kodiert.
    _persisters = {
        "bughunt": persist_bughunt,
    }
    written: dict[str, bool] = {}
    try:
        for domain in DOMAINS:
            try:
                written[domain] = bool(_persisters[domain](store=store))
            except Exception as exc:  # noqa: BLE001 — eine Domain darf die anderen nicht kippen
                written[domain] = False
                logger.debug("scout.memory: persist(%s) fehlgeschlagen: %s", domain, exc)
    finally:
        _close_store(store)
    outcome = persist_outcome(written)
    if outcome:
        logger.debug("scout.memory: %s", outcome)
    # S3-07: der Ausfall war im Tool-Ergebnis unsichtbar. Ohne Warnung blieb
    # ``persist() == False`` eine debug-Zeile; der Endstand liegt nur auf Platte.
    for domain in DOMAINS:
        if not written.get(domain, False):
            _warn_once(f"{domain}-Persistenz fehlgeschlagen — Endstand nur auf Platte")
    logger.debug("scout.memory: on_session_end abgeschlossen")
