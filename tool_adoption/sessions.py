"""Read explicit Codex rollout / exec and Claude Code files without retaining text."""

import json
import os
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from .common import InputError, aliases, label, lines


@dataclass
class Call:
    name: str
    outcome: str = "missing"


def recent(agent: str, count: int, root: Path | None = None) -> list[Path]:
    if agent not in ("claude", "codex") or not 1 <= count <= 1000:
        raise InputError("select codex or claude and between 1 and 1000 files")
    if agent == "codex":
        base = (
            root
            or Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "sessions"
        )
        pattern = "**/rollout-*.jsonl"
    else:
        base = (
            root
            or Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
            / "projects"
        )
        pattern = "*/*.jsonl"
    if not base.is_dir() or base.is_symlink():
        raise InputError("session root must be an existing directory")
    candidates = [
        p
        for p in base.glob(pattern)
        if (agent != "claude" or not p.name.startswith("agent-"))
        and p.is_file()
        and not p.is_symlink()
        and p.resolve().is_relative_to(base.resolve())
    ]
    return sorted(
        candidates, key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True
    )[:count]


def _status(result: Any) -> str:
    if isinstance(result, list) and result and isinstance(result[0], dict):
        result = result[0].get("text")
    if isinstance(result, dict):
        if (
            isinstance(result.get("metadata"), dict)
            and "exit_code" in result["metadata"]
        ):
            return _status({"exit_code": result["metadata"]["exit_code"]})
        for key in ("isError", "is_error"):
            if type(result.get(key)) is bool:
                return "error" if result[key] else "ok"
        if type(result.get("success")) is bool:
            return "ok" if result["success"] else "error"
        if type(result.get("exit_code")) is int:
            return "ok" if result["exit_code"] == 0 else "error"
        if result.get("status") in ("failed", "error", "cancelled") or result.get(
            "error"
        ):
            return "error"
        if result.get("status") == "completed":
            return "ok"
    if isinstance(result, str):
        if len(result) <= 1048576 and result.startswith("{"):
            try:
                decoded = json.loads(result)
            except (ValueError, RecursionError):
                decoded = None
            if (
                isinstance(decoded, dict)
                and isinstance(decoded.get("metadata"), dict)
                and "output" in decoded
            ):
                return _status(decoded)
        # Read exit metadata only in the envelope, never search the command's stdout.
        header = result[:512].partition("\nOutput:")[0]
        if header.startswith("Script failed") and "\nOutput:" in result[:512]:
            return "error"
        if header.startswith("Script completed") and "\nOutput:" in result[:512]:
            return "ok"
        match = re.match(
            r"^(?:Chunk ID: [^\n]{1,120}\n)?(?:Wall time: [^\n]{1,80}\n)?(?:Process exited with code |Exit code: )(-?\d{1,9})(?:\n|$)",
            header,
        )
        if match:
            return "ok" if int(match[1]) == 0 else "error"
    return "unknown"


def _name(v: Any) -> str:
    try:
        s = label(v)
        if "/" not in s:
            return s
    except InputError:
        pass
    return (
        "unlabeled-" + sha256(str(v).encode("utf8", errors="replace")).hexdigest()[:10]
    )


def _read(path: Path, index: int, partial: bool, allow_skips: bool) -> dict[str, Any]:
    calls: dict[str, Call] = {}
    results: dict[str, str] = {}
    recognized: set[str] = set()
    session_ids: set[str] = set()
    duplicates = invalid = conflicts = unsupported = orphaned = 0

    def add(uid: Any, name: Any) -> None:
        nonlocal duplicates, invalid
        if (
            not isinstance(uid, str)
            or not uid
            or len(uid) > 512
            or not isinstance(name, str)
        ):
            invalid += 1
            return
        if uid in calls:
            if calls[uid].name != _name(name):
                raise InputError(f"input {index} reuses a call ID for different tools")
            duplicates += 1
            return
        calls[uid] = Call(_name(name))

    def done(uid: Any, status: str) -> None:
        nonlocal duplicates, orphaned, conflicts
        if not isinstance(uid, str) or not uid or len(uid) > 512:
            orphaned += 1
            return
        if uid in results:
            if results[uid] != status:
                conflicts += 1
                results[uid] = "unknown"
            else:
                duplicates += 1
            return
        results[uid] = status

    skipped = 0
    omitted: list[int] = []
    metadata_only = True
    for _, r in lines(path, index, partial=omitted if partial else None):
        if r.get("isSidechain") is True:
            skipped += 1
            continue
        if r.get("type") not in (
            "summary",
            "file-history-snapshot",
            "queue-operation",
            "attachment",
            "progress",
            "system",
            "custom-title",
            "last-prompt",
            "ai-title",
            "agent-name",
            "agent-color",
            "mode",
            "permission-mode",
        ):
            metadata_only = False
        kind = r.get("type")
        pl = r.get("payload")
        if kind in (
            "session_meta",
            "response_item",
            "turn_context",
            "event_msg",
        ) and isinstance(pl, dict):
            recognized.add("codex")
            if kind == "session_meta" and isinstance(pl.get("id"), str):
                session_ids.add(pl["id"])
            if kind != "response_item":
                continue
            what = pl.get("type")
            key = pl.get("call_id")
            if what in ("function_call", "custom_tool_call"):
                add(key, pl.get("name"))
            elif what in ("custom_tool_call_output", "function_call_output"):
                done(key, _status(pl.get("output")))
            elif what == "local_shell_call":
                add(key or pl.get("id"), "local_shell")
            elif isinstance(what, str) and what.endswith("_call"):
                unsupported += 1
        elif kind in ("user", "assistant") and isinstance(r.get("message"), dict):
            recognized.add("claude")
            if isinstance(r.get("sessionId"), str):
                session_ids.add(r["sessionId"])
            content = r["message"].get("content")
            if not isinstance(content, list):
                continue
            for b in content:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use" and kind == "assistant":
                    add(b.get("id"), b.get("name"))
                elif b.get("type") == "tool_result" and kind == "user":
                    flag = b.get("is_error", False)
                    done(
                        b.get("tool_use_id"),
                        ("error" if flag else "ok")
                        if type(flag) is bool
                        else "unknown",
                    )
                elif b.get("type") == "server_tool_use":
                    unsupported += 1
        elif kind in (
            "item.started",
            "item.completed",
            "thread.started",
            "turn.started",
            "turn.completed",
            "turn.failed",
        ):
            recognized.add("codex-exec")
            if kind == "thread.started" and isinstance(r.get("thread_id"), str):
                session_ids.add(r["thread_id"])
            item = r.get("item")
            if not isinstance(item, dict) or item.get("type") not in (
                "command_execution",
                "mcp_tool_call",
                "file_change",
                "web_search",
                "collab_tool_call",
            ):
                continue
            uid = item.get("id")
            name = item["type"]
            if name == "mcp_tool_call":
                name = (
                    "mcp__" + _name(item.get("server")) + "__" + _name(item.get("tool"))
                )
            if kind == "item.started" or not isinstance(uid, str) or uid not in calls:
                add(uid, name)
            if kind == "item.completed":
                done(uid, _status(item))
    if allow_skips and metadata_only and not recognized:
        return {}
    if len(recognized) != 1 or len(session_ids) > 1:
        raise InputError(
            f"input {index} must contain one supported session. Check the log format or split the file."
        )
    if invalid:
        raise InputError(
            f"input {index} contains {invalid} tool events without usable names or IDs"
        )
    for uid, call in calls.items():
        call.outcome = results.get(uid, "missing")
    return {
        "format": recognized.pop(),
        "sidechain": skipped,
        "truncated": len(omitted),
        "sequence": list(calls.values()),
        "duplicates": duplicates,
        "conflicts": conflicts,
        "unsupported": unsupported,
        "unmatched": orphaned + len(results.keys() - calls.keys()),
        "_identity": next(iter(session_ids), None),
    }


def scan(
    paths: Iterable[Path],
    *,
    available: Iterable[str] = (),
    mask: bool = False,
    group_shell: bool = False,
    allow_partial: bool = False,
    skip_empty: bool = False,
) -> dict[str, Any]:
    """One top-level session per file. Only declared tools get availability denominators."""
    inventory: dict[str, set[str]] = {}
    formats = {"claude", "codex", "codex-exec"}

    def rename(name: str) -> str:
        return (
            "shell"
            if group_shell
            and name
            in (
                "Bash",
                "exec_command",
                "shell",
                "shell_command",
                "command_execution",
                "local_shell",
            )
            else name
        )

    for spec in available:
        side, split, tool = spec.partition("=")
        if split and side not in formats:
            raise InputError("invalid availability scope")
        inventory.setdefault(rename(label(tool if split else side)), set()).update(
            {side} if split else formats
        )
    excluded = 0
    sessions = []
    identities = set()
    inodes = set()
    for idx, p in enumerate(paths, 1):
        p = Path(p)
        info = p.stat()
        inode = info.st_dev, info.st_ino
        if inode in inodes:
            raise InputError("the same input file was selected twice")
        inodes.add(inode)
        row = _read(p, idx, allow_partial, skip_empty)
        if not row:
            excluded += 1
            continue
        row["ordinal"] = idx
        for call in row["sequence"]:
            call.name = rename(call.name)
        ident = (row["format"], row.pop("_identity"))
        if ident[1] and ident in identities:
            raise InputError(f"input {idx} repeats a session ID. Select one copy.")
        identities.add(ident)
        sessions.append(row)
    if not sessions:
        raise InputError("no session files selected or found")
    names = set(inventory) | {c.name for row in sessions for c in row["sequence"]}
    display = aliases(names, "tool") if mask else {n: n for n in names}
    metrics: dict[str, Counter[str]] = {n: Counter() for n in names}
    details = []
    for s in sessions:
        seq = s["sequence"]
        observed = set()
        for j, c in enumerate(seq):
            entry = metrics[c.name]
            entry["calls"] += 1
            entry[c.outcome] += 1
            if not j:
                entry["first"] += 1
            if c.name not in observed:
                entry["sessions"] += 1
            if j and seq[j - 1].outcome == "error" and seq[j - 1].name == c.name:
                entry["adjacent"] += 1
            observed.add(c.name)
        for tool, scopes in inventory.items():
            if s["format"] in scopes:
                metrics[tool]["eligible"] += 1
                metrics[tool]["adopted"] += int(tool in observed)
        details.append(
            {
                "id": s["ordinal"],
                "format": s["format"],
                "calls": len(seq),
                "sequence": [[display[c.name], c.outcome] for c in seq],
            }
        )
    tools = []
    for name in sorted(names, key=lambda n: (-metrics[n]["calls"], display[n])):
        m = metrics[name]
        tools.append(
            {
                "name": display[name],
                "declared": name in inventory,
                "scope": sorted(inventory.get(name, set())),
                "adopted": m["adopted"],
                "eligible": m["eligible"],
                **{
                    k: m[k]
                    for k in (
                        "calls",
                        "sessions",
                        "first",
                        "error",
                        "ok",
                        "missing",
                        "unknown",
                        "adjacent",
                    )
                },
            }
        )
    return {
        "schema": 1,
        "kind": "sessions",
        "skipped_files": excluded,
        "grouped_shell": group_shell,
        "sessions": len(sessions),
        "masked": mask,
        "tools": tools,
        "details": details,
        "calls": sum(m["calls"] for m in metrics.values()),
        "errors": sum(m["error"] for m in metrics.values()),
        "missing": sum(m["missing"] for m in metrics.values()),
        "unknown": sum(m["unknown"] for m in metrics.values()),
        "unused": [t["name"] for t in tools if not t["adopted"] and t["eligible"]],
        **{
            k: sum(s[k] for s in sessions)
            for k in (
                "unmatched",
                "duplicates",
                "conflicts",
                "unsupported",
                "truncated",
                "sidechain",
            )
        },
    }
