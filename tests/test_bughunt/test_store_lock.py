"""R1-A2/A3: Locking, Merge und Pfadvalidierung im Session-Store.

Vorher: kein Locking, ``load -> add -> save`` auf der ganzen Datei. Zwei
Aufrufer mit demselben Ausgangsstand ueberschrieben sich (Last-Write-Wins);
``session_id`` landete ungeprueft im Dateipfad.
"""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

WRITER = r'''
import os, sys, time
from pathlib import Path
sys.path.insert(0, os.environ["PLUGIN_PARENT"])
import code_intel.bughunt.core.persistence as P
from code_intel.bughunt.core.model import Finding
P.SESSIONS_DIR = Path(os.environ["TEST_SESSIONS_DIR"])
go = Path(os.environ["TEST_GO"])
for _ in range(2000):
    if go.exists():
        break
    time.sleep(0.005)
s = P.load_session("proc")
s.add_finding(Finding(title=os.environ["TEST_TITLE"], file="p.py", line=1))
P.save_session(s)
'''


def _session(bh, sid: str = "race"):
    s = bh.BugHuntSession(project="/p")
    s.session_id = sid
    bh.save_session(s)
    return s


def test_two_threads_keep_both_findings(bh):
    """Der Kern-Repro: zwei Threads laden denselben Stand, beide speichern."""
    _session(bh)
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def worker(title: str) -> None:
        try:
            ses = bh.load_session("race")
            barrier.wait(timeout=10)
            ses.add_finding(bh.Finding(title=title, file="f.py", line=1))
            bh.save_session(ses)
        except BaseException as e:  # noqa: BLE001 - im Test sammeln
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(t,)) for t in ("A", "B")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert errors == []
    disk = json.loads((bh.SESSIONS_DIR / "race.json").read_text(encoding="utf-8"))
    assert sorted(f["title"] for f in disk["findings"]) == ["A", "B"]


def test_merge_keeps_concurrent_triage(bh):
    """Statusaenderung des einen und neues Finding des anderen gehen beide durch."""
    s = _session(bh, "mixed")
    fid, _ = s.add_finding_unique(bh.Finding(title="alt", file="a.py", line=1))
    bh.save_session(s)

    # Thread 1 triagiert das bestehende Finding ...
    t1_state = bh.load_session("mixed")
    # ... Thread 2 fuegt gleichzeitig ein neues hinzu
    t2_state = bh.load_session("mixed")
    t2_state.add_finding(bh.Finding(title="neu", file="b.py", line=2))

    t1_state.update_finding(fid, {"status": "triaged"})
    bh.save_session(t1_state)
    bh.save_session(t2_state)

    disk = json.loads((bh.SESSIONS_DIR / "mixed.json").read_text(encoding="utf-8"))
    by_id = {f["id"]: f for f in disk["findings"]}
    assert by_id[fid]["status"] == "triaged"
    assert sorted(f["title"] for f in disk["findings"]) == ["alt", "neu"]


def test_closed_status_survives_merge(bh):
    s = _session(bh, "closing")
    s.close(summary="fertig")
    bh.save_session(s)

    stale = bh.load_session("closing")
    stale.status = "open"
    stale.summary = ""
    bh.save_session(stale)

    disk = json.loads((bh.SESSIONS_DIR / "closing.json").read_text(encoding="utf-8"))
    assert disk["status"] == "closed"
    assert disk["summary"] == "fertig"


def test_scan_count_takes_maximum(bh):
    s = _session(bh, "counts")
    s.scan_count = 2
    bh.save_session(s)
    other = bh.load_session("counts")
    other.scan_count = 5
    bh.save_session(other)
    disk = json.loads((bh.SESSIONS_DIR / "counts.json").read_text(encoding="utf-8"))
    assert disk["scan_count"] == 5


@pytest.mark.parametrize("bad", ["../evil", "a/b", "/etc/passwd", "..", "x" * 65, ""])
def test_invalid_session_ids_are_rejected(bh, bad):
    assert bh.load_session(bad) is None
    assert bh.delete_session(bad) is False
    with pytest.raises(ValueError):
        bh.save_session(_raw_session(bh, bad))


def _raw_session(bh, sid: str):
    s = bh.BugHuntSession(project="/p")
    s.session_id = sid
    return s


def test_valid_ids_are_accepted(bh):
    for sid in ("abc", "6614cf08-dd7", "A_1-2", "0" * 64):
        _session(bh, sid)
        assert bh.load_session(sid) is not None
        assert bh.delete_session(sid) is True


def test_traversal_cannot_delete_outside_files(bh, tmp_path):
    # Koeder liegt genau dort, wo '../outside' landen wuerde: <sessions>/../outside.json
    outside = bh.SESSIONS_DIR.parent / "outside.json"
    outside.write_text('{"session_id": "outside"}', encoding="utf-8")
    assert bh.delete_session("../outside") is False
    assert outside.exists()


def test_padded_id_shares_file_and_lock(bh):
    """' abc ' und 'abc' muessen dieselbe Datei UND denselben Lock nutzen."""
    bh.save_session(_raw_session(bh, "  abc  "))
    assert (bh.SESSIONS_DIR / "abc.json").exists()
    locks = sorted(p.name for p in bh.SESSIONS_DIR.glob("*.lock"))
    assert locks == ["abc.lock"]


def test_legacy_findings_without_id_survive(bh):
    """Eine handgeschriebene Session ohne id darf ihr Finding nicht verlieren."""
    legacy = bh.SESSIONS_DIR / "legacy.json"
    legacy.write_text(json.dumps({
        "session_id": "legacy", "project": "/p", "status": "open",
        "findings": [{"title": "alt ohne id", "severity": "P2"}],
    }), encoding="utf-8")
    s = bh.load_session("legacy")
    s.add_finding(bh.Finding(title="neu", file="a.py", line=1))
    bh.save_session(s)
    disk = json.loads(legacy.read_text(encoding="utf-8"))
    assert sorted(f["title"] for f in disk["findings"]) == ["alt ohne id", "neu"]


@pytest.mark.parametrize("garbage", ["[]", '"x"', "null", "42"])
def test_non_object_json_blocks_save(bh, garbage):
    """B-05 (Runde 8): Nicht-Objekt-JSON ist ein beschaedigter Bestand.

    Runde 7 ersetzte ihn still ("not fatal"). Jetzt bricht save_session ab und
    die Datei bleibt unveraendert — der Aufrufer entscheidet, ob er sie
    verwirft (delete_session) oder rettet.
    """
    from code_intel.bughunt.core.persistence import SessionUnreadableError

    path = bh.SESSIONS_DIR / "junk.json"
    path.write_text(garbage, encoding="utf-8")
    with pytest.raises(SessionUnreadableError):
        bh.save_session(_raw_session(bh, "junk"))
    assert path.read_text(encoding="utf-8") == garbage


def test_scan_count_as_string_is_tolerated(bh):
    (bh.SESSIONS_DIR / "weird.json").write_text(json.dumps({
        "session_id": "weird", "project": "/p", "status": "open",
        "scan_count": "abc", "findings": [],
    }), encoding="utf-8")
    bh.save_session(_raw_session(bh, "weird"))
    disk = json.loads((bh.SESSIONS_DIR / "weird.json").read_text(encoding="utf-8"))
    assert disk["scan_count"] == 0


def test_two_processes_keep_both_findings(bh, tmp_path):
    """flock wirkt ueber Prozessgrenzen — zwei Writer duerfen sich nicht verlieren."""
    _session(bh, "proc")
    script = tmp_path / "writer.py"
    script.write_text(WRITER, encoding="utf-8")
    go = tmp_path / "go"
    plugin_parent = str(Path(__file__).resolve().parents[3])

    procs = []
    for title in ("proc-A", "proc-B"):
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env.update(
            TEST_SESSIONS_DIR=str(bh.SESSIONS_DIR),
            TEST_GO=str(go),
            TEST_TITLE=title,
            PLUGIN_PARENT=plugin_parent,
        )
        procs.append(subprocess.Popen(
            [sys.executable, str(script)], env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ))

    time.sleep(0.3)
    go.write_text("go", encoding="utf-8")
    for p in procs:
        out, err = p.communicate(timeout=60)
        assert p.returncode == 0, f"{err[:400]}"

    disk = json.loads((bh.SESSIONS_DIR / "proc.json").read_text(encoding="utf-8"))
    assert sorted(f["title"] for f in disk["findings"]) == ["proc-A", "proc-B"]
