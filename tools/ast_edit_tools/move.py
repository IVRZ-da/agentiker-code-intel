"""ast-edit/ — AST-based code editing tools."""

import logging
import re
from pathlib import Path
from typing import Optional

from ..._fmt import fmt_err, fmt_ok
from ..._offsets import detect_encoding
from .base import (
    _detect_newline,
    _edit_encoding_problem,
    _expand_symbol_span,
    _find_symbol_in_ast,
    _parse_check,
    _splice_out,
    _write_bytes,
)
from ..._write_guard import guard_write, reject_symlink_target

logger = logging.getLogger("agentiker_code_intel")

def _validate_move_inputs(
    source: str, target: str, symbol: str, lang_key: str
) -> tuple:
    """Validate inputs for code_move_tool. Returns (source_path, target_path, lang_key, symbol_info, error)."""
    try:
        import tree_sitter  # noqa: F401
    except ImportError:
        return (None, None, None, None, fmt_err("Tree-sitter not available."))

    _symlink_denied = reject_symlink_target(source)
    if _symlink_denied:
        return (None, None, None, None, fmt_err(_symlink_denied))
    source_path = Path(source).expanduser().resolve()
    _denied = guard_write(source_path)
    if _denied:
        return (None, None, None, None, fmt_err(_denied))
    if not source_path.exists():
        return (None, None, None, None, fmt_err(f"Source file not found: {source}"))
    if not source_path.is_file():
        return (None, None, None, None, fmt_err(f"Not a file: {source}"))

    _symlink_denied = reject_symlink_target(target)
    if _symlink_denied:
        return (None, None, None, None, fmt_err(_symlink_denied))
    target_path = Path(target).expanduser().resolve()
    _denied = guard_write(target_path)
    if _denied:
        return (None, None, None, None, fmt_err(_denied))
    if not target_path.exists():
        return (None, None, None, None, fmt_err(f"Target file not found: {target}"))
    if not target_path.is_file():
        return (None, None, None, None, fmt_err(f"Not a file: {target}"))

    if lang_key is None:
        return (None, None, None, None, fmt_err(
            f"Cannot detect language for source file: {source}. Set 'language' explicitly."
        ))

    symbol_info = _find_symbol_in_ast(str(source_path), symbol, lang_key)
    if symbol_info is None:
        return (None, None, None, None, fmt_err(f"Symbol '{symbol}' not found in {source}"))

    return (source_path, target_path, lang_key, symbol_info, None)


def _read_source_bytes(source_path: Path) -> tuple:
    """Read source file bytes. Returns (bytes, error_str)."""
    try:
        return (source_path.read_bytes(), None)
    except (OSError, IOError) as e:
        return (None, fmt_err(f"Cannot read source file: {e}"))


def _read_target_bytes(target_path: Path) -> tuple:
    """Read target file bytes. Returns (bytes, error_str)."""
    try:
        return (target_path.read_bytes(), None)
    except (OSError, IOError) as e:
        return (None, fmt_err(f"Cannot read target file: {e}"))


def _compute_new_file_contents(
    source_bytes: bytes, symbol_info: dict, target_bytes: bytes,
    language: str = "",
) -> tuple:
    """Compute new source and target content after the move. Returns (new_source, new_target, name).

    R32-A6/A7/A16: Symbolspanne inklusive Dekoratoren, Quell- und Ziel-Kodierung
    getrennt, Ziel-Zeilenenden uebernommen, Naht in der Quelle zusammengezogen.
    """
    src_enc = detect_encoding(source_bytes)
    tgt_enc = detect_encoding(target_bytes)
    src_nl = _detect_newline(source_bytes)
    tgt_nl = _detect_newline(target_bytes)

    span_start, _indent = _expand_symbol_span(
        source_bytes, symbol_info["start_byte"], language or "",
        symbol_info.get("decorator_start_byte"),
    )
    end_byte = symbol_info["end_byte"]
    symbol_code = source_bytes[span_start:end_byte].decode(src_enc, errors="replace")
    symbol_code = symbol_code.replace("\r\n", "\n").replace("\r", "\n")
    if tgt_nl != "\n":
        symbol_code = symbol_code.replace("\n", tgt_nl)

    target_text = target_bytes.decode(tgt_enc, errors="replace")
    # R53-28: ``rstrip("\r\n")`` schnitt vorhandene Leerzeilen am Dateiende
    # still ab (unbeteiligte Bytes aenderten sich). Zieltext bleibt jetzt
    # unveraendert; nur der Trennabstand vor dem Symbol wird sichergestellt.
    if not target_text:
        _sep = ""
    elif target_text.endswith(tgt_nl * 2):
        _sep = ""
    elif target_text.endswith(tgt_nl):
        _sep = tgt_nl
    else:
        _sep = tgt_nl * 2
    new_target = (
        target_text + _sep + symbol_code.rstrip("\r\n") + tgt_nl
    ).encode(tgt_enc)

    new_source = _splice_out(source_bytes, span_start, end_byte, src_nl)
    leaf_name = symbol_info.get("name", symbol_info.get("_name", "")).strip().split("/")[-1]
    leaf_name_final = symbol_info.get("_name", leaf_name) or leaf_name
    return (new_source, new_target, leaf_name_final)


def _module_imports(text: str) -> dict:
    """Modulweite Importe einer Python-Datei als ``Name -> Import-Statement``."""
    import ast

    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {}
    bound: dict = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[0]
                bound[local] = f"import {alias.name}" + (f" as {alias.asname}" if alias.asname else "")
        elif isinstance(node, ast.ImportFrom):
            module = "." * (node.level or 0) + (node.module or "")
            for alias in node.names:
                local = alias.asname or alias.name
                bound[local] = (
                    f"from {module} import {alias.name}"
                    + (f" as {alias.asname}" if alias.asname else "")
                )
    return bound


def _missing_imports(
    source_text: str, moved_text: str, target_text: str, lang_key: Optional[str]
) -> list:
    """R35-W3: Namen, die das verschobene Symbol braucht und das Ziel nicht importiert.

    ``move`` verschiebt nur die Symbolspanne. Ein Import, den nur dieses Symbol
    benutzt, bleibt in der Quelle zurueck; das Ziel kompiliert und scheitert
    erst zur Laufzeit mit ``NameError``. Die Antwort nennt die Luecke jetzt,
    statt ``success: true`` ohne Hinweis zu melden. Nur fuer Python — bei
    anderen Sprachen waere die Namensaufloesung geraten.
    """
    if lang_key not in (None, "", "python"):
        return []
    src_imports = _module_imports(source_text)
    tgt_imports = _module_imports(target_text)
    missing = []
    for name, statement in sorted(src_imports.items()):
        if name in tgt_imports:
            continue
        if re.search(rf"\b{re.escape(name)}\b", moved_text):
            missing.append({"name": name, "import": statement})
    return missing


def _build_move_diff(
    source_path: Path, target_path: Path,
    source_bytes: bytes, new_source_bytes: bytes,
    target_bytes: bytes, new_target_bytes: bytes,
) -> str:
    """Build a unified diff string for both files."""
    import difflib as _dl

    # R43-W4-P3-06: beide Diff-Seiten wurden als utf-8 gelesen — in einer
    # latin-1-Datei stand im Diff "def gr??e(x)". Jetzt mit der erkannten
    # Kodierung, damit der Diff zeigt, was wirklich geschrieben wird.
    def _dec(data: bytes) -> str:
        try:
            from .base import detect_encoding

            enc = detect_encoding(data) if data else "utf-8"
            return data.decode(enc, errors="replace")
        except Exception:
            return data.decode("utf-8", errors="replace")

    source_old = _dec(source_bytes)
    source_new = _dec(new_source_bytes)
    source_diff = list(_dl.unified_diff(
        source_old.splitlines(keepends=True),
        source_new.splitlines(keepends=True),
        fromfile=f"a/{source_path.name}",
        tofile=f"b/{source_path.name}",
        n=3,
    ))
    target_old = _dec(target_bytes)
    target_new = _dec(new_target_bytes)
    target_diff = list(_dl.unified_diff(
        target_old.splitlines(keepends=True),
        target_new.splitlines(keepends=True),
        fromfile=f"a/{target_path.name}",
        tofile=f"b/{target_path.name}",
        n=3,
    ))
    return "".join(source_diff) + "\n" + "".join(target_diff)


def _write_pair_atomic(
    source_path: Path,
    source_bytes: bytes,
    new_source: bytes,
    target_path: Path,
    target_bytes: bytes,
    new_target: bytes,
) -> Optional[str]:
    """Schreibt beide Dateien atomar; bei Teilfehler wird zurueckgerollt.

    R32-A5/A14: kein ``.bak`` neben der Datei mehr (das blieb im Fehlerfall
    liegen und umging den Symlink-Schutz). ``write_source`` schreibt
    temporaere Datei + ``os.replace`` und erhaelt den Dateimodus, damit ist
    ein Teilzustand ausgeschlossen; der Rollback haelt die Originalbytes im
    Speicher.
    """
    plan = [
        (source_path, source_bytes, new_source),
        (target_path, target_bytes, new_target),
    ]
    written: list[tuple[Path, bytes]] = []

    def _rollback() -> list[str]:
        failures: list[str] = []
        for fpath, original in written:
            err = _write_bytes(fpath, original, detect_encoding(original))
            if err:
                failures.append(f"{fpath}: {err}")
        return failures

    for fpath, original, new_bytes in plan:
        err = _write_bytes(fpath, new_bytes, detect_encoding(original))
        if err:
            rollback_failures = _rollback()
            if rollback_failures:
                return (
                    f"Cannot write {fpath}: {err} — Rollback fehlgeschlagen: "
                    f"{'; '.join(rollback_failures)}"
                )
            return f"Cannot write {fpath}: {err} — bereits geschriebene Dateien zurückgerollt"
        written.append((fpath, original))

    return None


def code_move_tool(
    source: str,
    symbol: str,
    target: str,
    language: str = "",
    dry_run: bool = True,
) -> str:
    """Move a symbol between files. AST-based extraction + insertion."""
    from ...code_tools import _invalidate_cache, detect_language

    lang_key = language if language else detect_language(source)
    source_path, target_path, _, symbol_info, err = _validate_move_inputs(
        source, target, symbol, lang_key
    )
    if err:
        return err

    source_bytes, src_err = _read_source_bytes(source_path)
    if src_err:
        return src_err

    target_bytes, tgt_err = _read_target_bytes(target_path)
    if tgt_err:
        return tgt_err

    for _candidate in (source_path, target_path):
        _enc_problem = _edit_encoding_problem(_candidate)
        if _enc_problem:
            return fmt_err(_enc_problem)

    if source_path == target_path:
        return fmt_err(
            "source and target are the same file — moving a symbol within its own "
            "file is not supported (use code_edit op=insert_* instead)."
        )

    # R35-W2: eine zweite Definition desselben Namens im Ziel ueberschreibt die
    # bestehende still (die letzte gewinnt). Vorher kam status: ok/success: true.
    leaf = ((symbol_info.get("_name") or symbol_info.get("name") or "").strip().split("/")[-1])
    if leaf:
        clash = _find_symbol_in_ast(str(target_path), leaf, lang_key)
        if clash is not None:
            return fmt_err(
                f"Target {target_path.name} already defines '{leaf}' "
                f"(line {clash.get('start_line')}). Moving would add a second definition "
                f"and silently shadow the existing one — rename one of them or pick "
                f"another target file."
            )

    try:
        new_source, new_target, leaf_name = _compute_new_file_contents(
            source_bytes, symbol_info, target_bytes, lang_key or ""
        )
    except UnicodeEncodeError as exc:
        # R35-W6: seit detect_encoding den PEP-263-Cookie respektiert, kann ein
        # Zeichen im Ziel-Codec fehlen. Vorher lief das als roher Codec-Fehler
        # durch den Dispatcher.
        tgt_enc = detect_encoding(target_bytes)
        bad = exc.object[exc.start:exc.end] if exc.object else "?"
        return fmt_err(
            f"Cannot move into {target_path.name}: the file declares {tgt_enc} and "
            f"cannot represent {bad!r}. Convert the target to UTF-8 first."
        )

    # R35-W3: Importe, die nur das verschobene Symbol braucht, bleiben in der
    # Quelle. Lieber nennen als "success" ohne Hinweis.
    src_enc = detect_encoding(source_bytes)
    tgt_enc = detect_encoding(target_bytes)
    span_start, _ = _expand_symbol_span(source_bytes, symbol_info["start_byte"], lang_key or "")
    moved_text = source_bytes[span_start:symbol_info["end_byte"]].decode(src_enc, errors="replace")
    missing_imports = _missing_imports(
        source_bytes.decode(src_enc, errors="replace"),
        moved_text,
        target_bytes.decode(tgt_enc, errors="replace"),
        lang_key,
    )

    parse_err = _parse_check(source_bytes, new_source, str(source_path), lang_key)
    if parse_err:
        return fmt_err(f"Source: {parse_err}")
    parse_err = _parse_check(target_bytes, new_target, str(target_path), lang_key)
    if parse_err:
        return fmt_err(f"Target: {parse_err}")

    if dry_run:
        diff = _build_move_diff(source_path, target_path,
                                source_bytes, new_source, target_bytes, new_target)
        return fmt_ok({
            "dry_run": True,
            "symbol": leaf_name,
            "kind": symbol_info["kind"],
            "source_line": symbol_info["start_line"],
            "source": str(source_path),
            "target": str(target_path),
            "missing_imports": missing_imports,
            "diff": diff,
            "message": (
                f"Dry-run mode. Would move {symbol_info['kind']} '{leaf_name}' "
                f"from {source_path.name}:{symbol_info['start_line']} "
                f"to {target_path.name}. Set dry_run=False to apply."
            ),
        })

    # Apply: write both files — atomar, mit Rollback bei Teilfehler
    write_err = _write_pair_atomic(
        source_path, source_bytes, new_source,
        target_path, target_bytes, new_target,
    )
    if write_err:
        return fmt_err(write_err)

    _invalidate_cache(str(source_path))
    _invalidate_cache(str(target_path))

    payload = {
        "success": True,
        "symbol": leaf_name,
        "kind": symbol_info["kind"],
        "source": str(source_path),
        "source_line": symbol_info["start_line"],
        "target": str(target_path),
        "missing_imports": missing_imports,
        "message": (
            f"Moved {symbol_info['kind']} '{leaf_name}' "
            f"from {source_path.name}:{symbol_info['start_line']} "
            f"to {target_path.name}."
        ),
    }
    if missing_imports:
        names = ", ".join(entry["name"] for entry in missing_imports)
        payload["status"] = "partial"
        payload["message"] += f" Target lacks imports: {names}."
        payload["hint"] = (
            "Das Ziel benutzt Namen, die es nicht importiert — vor dem Aufruf "
            f"ergaenzen: {'; '.join(entry['import'] for entry in missing_imports)}"
        )
    return fmt_ok(payload)


def _handle_code_move(args, **kw):
    return code_move_tool(
        source=args.get("source", ""),
        symbol=args.get("symbol", ""),
        target=args.get("target", ""),
        language=args.get("language", ""),
        dry_run=args.get("dry_run", True),
    )
