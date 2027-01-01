# SPDX-License-Identifier: MIT
"""Shared fail-closed overlay helpers for Mu-owned offline NT5 CSM profiles."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path

FORBIDDEN_SMC_TOKENS = ("Ftst", "F0Md", "F1Md", "F0Tg", "F1Tg", "smc_write")


def check_dir(path: Path, label: str, err_cls: type[ValueError] = ValueError) -> Path:
    path = Path(path)
    if path.is_symlink() or not path.is_dir():
        raise err_cls(f"{label} must be a non-symlink directory: {path.name}")
    return path


def read_regular_utf8(
    path: Path,
    label: str,
    err_cls: type[ValueError] = ValueError,
) -> tuple[bytes, str]:
    if path.is_symlink() or not path.is_file():
        raise err_cls(f"missing regular {label}")
    raw = path.read_bytes()
    if b"\r" in raw:
        raise err_cls(f"{label} has unexpected CR/CRLF line endings")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise err_cls(f"{label} is not valid UTF-8: {exc}") from exc
    return raw, text


def read_inc(path: Path, err_cls: type[ValueError] = ValueError) -> tuple[bytes, str]:
    return read_regular_utf8(path, f"{path.name} alongside {path.parent.name}", err_cls)


def replace_exact(
    text: str,
    old: str,
    new: str,
    label: str,
    err_cls: type[ValueError] = ValueError,
) -> str:
    hits = text.count(old)
    if hits != 1:
        raise err_cls(f"anchor mismatch for {label}: expected 1 match, found {hits}")
    return text.replace(old, new)


def replace_span(
    text: str,
    start_anchor: str,
    end_anchor: str | None,
    expected_sha256: str,
    replacement: str,
    label: str,
    err_cls: type[ValueError] = ValueError,
) -> str:
    """Replace an exact verified upstream C span with a native include block."""
    start_hits = text.count(start_anchor)
    if start_hits != 1:
        raise err_cls(f"span start mismatch for {label}: expected 1 match, found {start_hits}")
    start_idx = text.index(start_anchor)
    if end_anchor is None:
        end_idx = len(text)
    else:
        end_hits = text.count(end_anchor)
        if end_hits != 1:
            raise err_cls(f"span end mismatch for {label}: expected 1 match, found {end_hits}")
        end_idx = text.index(end_anchor)
        if end_idx <= start_idx:
            raise err_cls(f"span order mismatch for {label}")
    actual_sha = sha256(text[start_idx:end_idx].encode("utf-8")).hexdigest()
    if actual_sha != expected_sha256:
        raise err_cls(f"unexpected upstream preimage for {label}")
    return text[:start_idx] + replacement + text[end_idx:]


def check_postconditions(
    label: str,
    orig: str,
    text: str,
    err_cls: type[ValueError] = ValueError,
) -> None:
    if text.count("{") - text.count("}") != orig.count("{") - orig.count("}"):
        raise err_cls(f"internal check failed: brace balance changed in {label}")
    if text.count("(") - text.count(")") != orig.count("(") - orig.count(")"):
        raise err_cls(f"internal check failed: parenthesis balance changed in {label}")
    for token in FORBIDDEN_SMC_TOKENS:
        if token in text and token not in orig:
            raise err_cls(f"safety check failed: forbidden SMC token {token!r} introduced in {label}")


def write_batch(
    updates: dict[Path, bytes],
    err_cls: type[ValueError] = ValueError,
) -> dict[Path, bytes | None]:
    """Write staged overlay files with rollback on error; return pre-write snapshot."""
    snapshot: dict[Path, bytes | None] = {}
    for path in updates:
        if path.is_symlink():
            raise err_cls(f"refusing symlink destination: {path.name}")
        snapshot[path] = path.read_bytes() if path.exists() else None
    try:
        for path, data in updates.items():
            path.write_bytes(data)
    except Exception:
        restore_snapshot(snapshot)
        raise
    return snapshot


def restore_snapshot(snapshot: dict[Path, bytes | None]) -> None:
    for path, prev in snapshot.items():
        if prev is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(prev)
