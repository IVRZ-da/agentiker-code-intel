"""Regression: ``code_move`` rollt bei Teilfehler zurück (Bughunt Runde 5, F6).

0.6.38 schrieb den Source zuerst und löschte dessen ``.bak`` sofort. Scheiterte
der Target-Write, war das Symbol aus dem Source verschwunden — dauerhaft.
"""

from __future__ import annotations

from pathlib import Path

from code_intel.tools.ast_edit_tools.move import code_move_tool

SOURCE = "def helper():\n    return 1\n\n\ndef keep():\n    return 2\n"


def _setup(tmp_path):
    src = tmp_path / "a.py"
    src.write_text(SOURCE, encoding="utf-8")
    tgt = tmp_path / "b.py"
    tgt.write_text("def existing():\n    return 0\n", encoding="utf-8")
    return src, tgt


def test_target_write_failure_rolls_source_back(tmp_path, monkeypatch):
    """R32-A5: kein ``.bak`` — der Rollback haelt die Originalbytes im Speicher."""
    import code_intel.tools.ast_edit_tools.move as movemod

    src, tgt = _setup(tmp_path)
    src_bytes = src.read_bytes()
    tgt_bytes = tgt.read_bytes()
    real_write = movemod._write_bytes

    def exploding_write(path, data, encoding):
        if Path(path).resolve() == tgt.resolve():
            return "Cannot write file: [Errno 28] No space left on device"
        return real_write(path, data, encoding)

    monkeypatch.setattr(movemod, "_write_bytes", exploding_write)

    err = movemod._write_pair_atomic(
        src, src_bytes, b"def keep():\n    return 2\n",
        tgt, tgt_bytes, b"def existing():\n    return 0\n\n\ndef helper():\n    return 1\n",
    )

    assert err and ("zurückgerollt" in err or "Rollback" in err), err
    assert src.read_bytes() == src_bytes
    assert not (src.parent / "a.py.bak").exists()


def test_successful_move_writes_both_files(tmp_path):
    src, tgt = _setup(tmp_path)
    code_move_tool(source=str(src), symbol="helper", target=str(tgt), dry_run=False)
    assert "helper" not in src.read_text(encoding="utf-8")
    assert "def helper()" in tgt.read_text(encoding="utf-8")
    assert not (src.parent / "a.py.bak").exists()
    assert not (src.parent / "b.py.bak").exists()


def test_dry_run_touches_nothing(tmp_path):
    src, tgt = _setup(tmp_path)
    code_move_tool(source=str(src), symbol="helper", target=str(tgt), dry_run=True)
    assert src.read_text(encoding="utf-8") == SOURCE
    assert tgt.read_text(encoding="utf-8") == "def existing():\n    return 0\n"
