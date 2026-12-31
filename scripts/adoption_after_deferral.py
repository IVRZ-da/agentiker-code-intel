#!/usr/bin/env python3
"""Adoptions-Messung nach der Deferral-Umstellung (t4/t9, 0.6.176).

Liest ``~/.hermes/logs/plugin-usage.jsonl`` (eine Zeile je Tool-Aufruf:
ts, plugin, tool, op, session_id, error, status) und vergleicht zwei Fenster:
VOR dem Stichtag (Default: die 14/30 Tage davor) und NACH dem Stichtag (Default:
ab Stichtag bis jetzt). Gemessen werden Aufrufe, Sessions, Tool-Breite
(distinct Tools gesamt und je Session), Eager-/Deferred-Anteil und Fehlerquote.

``--min-distinct N`` ist das Reife-Gate fuer die 14-Tage-Nachmessung: erst wenn
das Nachher-Fenster voll ist (Stichtag + ``--days``), muss die Tool-Breite im
Nachher-Fenster mindestens N distinct Tools erreichen, sonst Exit 1. Vor
Fensterende laeuft der Zwischenstand mit Exit 0 und einem Status-Hinweis.

Aufruf:
    python3 scripts/adoption_after_deferral.py [--log PATH] [--since ISO]
                                               [--days 30] [--min-distinct N]
                                               [--json OUT]
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

EAGER_TOOLS = {"code_search", "code_symbols", "code_overview", "code_diagnostics"}
PLUGIN_NAMES = {"code_intel", "agentiker-code-intel"}
DEFAULT_LOG = Path.home() / ".hermes" / "logs" / "plugin-usage.jsonl"
DEFAULT_SINCE = "2026-12-31T00:00:00+00:00"


def _parse_ts(value: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def load_rows(log_path: Path) -> list[dict]:
    rows: list[dict] = []
    if not log_path.is_file():
        return rows
    for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("plugin") not in PLUGIN_NAMES:
            continue
        ts = _parse_ts(row.get("ts", ""))
        if ts is None:
            continue
        row["_ts"] = ts
        rows.append(row)
    return rows


def window_stats(rows: list[dict]) -> dict:
    calls = len(rows)
    by_tool = Counter(r.get("tool", "?") for r in rows)
    sessions: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        sid = r.get("session_id") or ""
        if sid:
            sessions[sid].add(r.get("tool", "?"))
    errors = sum(1 for r in rows if r.get("error") is True or r.get("status") == "error")
    deferred_calls = sum(1 for r in rows if (r.get("tool") or "") not in EAGER_TOOLS)
    tools_per_session = [len(v) for v in sessions.values()]
    return {
        "calls": calls,
        "sessions": len(sessions),
        "distinct_tools": len(by_tool),
        "tools_per_session_avg": round(
            sum(tools_per_session) / len(tools_per_session), 2
        ) if tools_per_session else 0.0,
        "tools_per_session_max": max(tools_per_session) if tools_per_session else 0,
        "deferred_share_pct": round(100.0 * deferred_calls / calls, 1) if calls else 0.0,
        "error_rate_pct": round(100.0 * errors / calls, 1) if calls else 0.0,
        "top_tools": by_tool.most_common(10),
    }


def comparable(pre: dict, post: dict) -> dict:
    """Nur die Felder, die sich fair vergleichen lassen (Raten und Mittel)."""
    keys = ("distinct_tools", "tools_per_session_avg", "deferred_share_pct",
            "error_rate_pct")
    out = {}
    for k in keys:
        a, b = pre.get(k, 0), post.get(k, 0)
        out[k] = {"before": a, "after": b,
                  "delta": round(b - a, 2) if isinstance(a, (int, float)) else None}
    return out


def evaluate(log_path: Path, since: datetime, days: int) -> dict:
    rows = load_rows(log_path)
    start = since - timedelta(days=days)
    before_rows = [r for r in rows if start <= r["_ts"] < since]
    after_rows = [r for r in rows if r["_ts"] >= since]
    before = window_stats(before_rows)
    after = window_stats(after_rows)
    now = datetime.now(timezone.utc)
    window_end = since + timedelta(days=days)
    window_complete = now >= window_end
    return {
        "log": str(log_path),
        "since": since.isoformat(),
        "days_before": days,
        "window_end": window_end.isoformat(),
        "window_complete": window_complete,
        "window_day": min(days, max(0, (now - since).days)),
        "before": before,
        "after": after,
        "delta": comparable(before, after),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", default=str(DEFAULT_LOG))
    parser.add_argument("--since", default=DEFAULT_SINCE,
                        help="ISO-Zeitpunkt des Umbaus (Default 2026-12-31T00:00:00+00:00)")
    parser.add_argument("--days", type=int, default=30, help="Fenster VOR dem Stichtag (und Laenge des Nachher-Fensters)")
    parser.add_argument("--min-distinct", type=int, default=0,
                        help="Reife-Gate: ab Fensterende mindestens N distinct Tools im Nachher-Fenster (sonst Exit 1)")
    parser.add_argument("--json", dest="json_out", default="")
    args = parser.parse_args(argv)

    since = _parse_ts(args.since)
    if since is None:
        print(f"ungueltiger --since-Zeitpunkt: {args.since}")
        return 2
    result = evaluate(Path(args.log).expanduser(), since, args.days)
    b, a, d = result["before"], result["after"], result["delta"]
    print("=== Adoptions-Messung nach Deferral ===")
    print(f"Log: {result['log']}  Stichtag: {result['since']}  Vorher-Fenster: {args.days} Tage")
    print(f"Fenster: Tag {result['window_day']}/{args.days}  Ende: {result['window_end']}  "
          f"{'vollstaendig' if result['window_complete'] else 'Zwischenstand'}")
    print(f"{'Kennzahl':28s} {'vorher':>12s} {'nachher':>12s} {'delta':>10s}")
    print(f"{'Aufrufe':28s} {b['calls']:>12d} {a['calls']:>12d}")
    print(f"{'Sessions':28s} {b['sessions']:>12d} {a['sessions']:>12d}")
    print(f"{'distinct Tools':28s} {b['distinct_tools']:>12d} {a['distinct_tools']:>12d} {d['distinct_tools']['delta']:>+10.2f}")
    print(f"{'Tools je Session (avg)':28s} {b['tools_per_session_avg']:>12.2f} {a['tools_per_session_avg']:>12.2f} {d['tools_per_session_avg']['delta']:>+10.2f}")
    print(f"{'Tools je Session (max)':28s} {b['tools_per_session_max']:>12d} {a['tools_per_session_max']:>12d}")
    print(f"{'Deferred-Anteil %':28s} {b['deferred_share_pct']:>12.1f} {a['deferred_share_pct']:>12.1f} {d['deferred_share_pct']['delta']:>+10.2f}")
    print(f"{'Fehlerquote %':28s} {b['error_rate_pct']:>12.1f} {a['error_rate_pct']:>12.1f} {d['error_rate_pct']['delta']:>+10.2f}")
    if a["top_tools"]:
        print("Top-Tools nachher: " + ", ".join(f"{t}={n}" for t, n in a["top_tools"]))
    else:
        print("Nachher-Fenster: noch keine Aufrufe (Deploy steht aus — t9 misst nach 14 Tagen).")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(result, indent=2, ensure_ascii=False),
                                       encoding="utf-8")
        print(f"JSON: {args.json_out}")
    if args.min_distinct > 0:
        threshold = args.min_distinct
        if not result["window_complete"]:
            print(f"Reife-Gate: --min-distinct {threshold} wird erst ab Fensterende "
                  f"({result['window_end'][:10]}) geprueft — aktuell Zwischenstand "
                  f"({a['distinct_tools']} distinct Tools).")
        elif a["distinct_tools"] < threshold:
            print(f"Reife-Gate VERFEHLT: {a['distinct_tools']} distinct Tools "
                  f"< {threshold} im Nachher-Fenster.")
            return 1
        else:
            print(f"Reife-Gate erfuellt: {a['distinct_tools']} >= {threshold} distinct Tools.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
