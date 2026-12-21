"""Bounded input, identifiers and errors safe to show in a terminal."""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from secrets import SystemRandom
from typing import Any

MAX_LINE = 32 * 1024 * 1024
NAME = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.:-]{0,383}\Z")


class InputError(ValueError):
    """Validation error containing no source text or paths."""


def label(value: object) -> str:
    if (
        not isinstance(value, str)
        or not NAME.fullmatch(value)
        or ".." in value
        or value.startswith(("./", "../"))
    ):
        raise InputError(
            "expected a short identifier without spaces or leading punctuation"
        )
    return value


def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for name, v in pairs:
        if name in result:
            raise InputError("duplicate field")
        result[name] = v
    return result


def aliases(names: set[str], prefix: str) -> dict[str, str]:
    pool = sorted(names)
    SystemRandom().shuffle(pool)
    return {name: f"{prefix}-{i}" for i, name in enumerate(pool, 1)}


def lines(
    path: Path,
    index: int = 1,
    *,
    strict: bool = False,
    partial: list[int] | None = None,
) -> Iterator[tuple[int, dict[str, Any]]]:
    if not path.is_file() or path.is_symlink():
        raise InputError(f"input {index} must be a regular file, not a symbolic link")
    with path.open("rb") as f:
        line = 0
        while raw := f.readline(MAX_LINE + 1):
            line += 1
            if len(raw) > MAX_LINE:
                raise InputError(f"input {index}, line {line} exceeds 32 MiB")
            if not raw.strip():
                continue
            try:
                rec = json.loads(
                    raw.decode("utf-8-sig"),
                    object_pairs_hook=unique if strict else None,
                )
                if not isinstance(rec, dict):
                    raise TypeError
            except (TypeError, ValueError, RecursionError) as exc:
                if (
                    partial is not None
                    and not raw.endswith(b"\n")
                    and isinstance(exc, (json.JSONDecodeError, UnicodeDecodeError))
                ):
                    partial.append(line)
                    break
                raise InputError(
                    f"input {index}, line {line} must be a valid JSON object with unique fields"
                ) from None
            yield line, rec
