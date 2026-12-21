"""An agent-neutral contract for externally graded tasks and paired comparisons."""

import json
import math
from collections.abc import Iterable, Mapping
from pathlib import Path
from statistics import median
from typing import Any, TextIO

from .common import InputError, aliases, label, lines

Row = dict[str, Any]
Key = tuple[str, int]
STATUSES = ("ok", "error", "timeout", "incomplete")


def _names(names: Any) -> list[str]:
    if not isinstance(names, list) or len(names) > 100000:
        raise InputError("tools and available must be arrays of identifiers")
    return [label(n) for n in names]


def normalize(value: Mapping[str, Any]) -> Row:
    """Validate types and strip fields outside the portable result format."""
    allowed = {
        "case",
        "seed",
        "status",
        "passed",
        "tools",
        "available",
        "tokens",
        "seconds",
    }
    if set(value) - allowed:
        raise InputError("unknown trial field, see the trial schema")
    if not {"case", "seed", "passed", "tools"} <= set(value):
        raise InputError("expected case, seed, passed and tools")
    task = label(value["case"])
    seed = value["seed"]
    if type(seed) is not int or not 0 <= seed <= 2**53 - 1:
        raise InputError("seed must be a nonnegative safe integer")
    status = value.get("status", "ok")
    passed = value["passed"]
    if (
        status not in STATUSES
        or type(passed) is not bool
        or (status != "ok" and passed)
    ):
        raise InputError("passed must be boolean and only ok trials may pass")
    tools = _names(value["tools"])
    row = {
        "case": task,
        "seed": seed,
        "status": status,
        "passed": passed,
        "tools": tools,
    }
    if "available" in value:
        inventory = _names(value["available"])
        if len(inventory) != len(set(inventory)) or set(tools) - set(inventory):
            raise InputError(
                "inventory must contain each available tool once and cover every call"
            )
        row["available"] = sorted(inventory)
    if "tokens" in value:
        v = value["tokens"]
        if type(v) is not int or not 0 <= v <= 2**53 - 1:
            raise InputError("tokens must be a nonnegative safe integer")
        row["tokens"] = v
    if "seconds" in value:
        v = value["seconds"]
        if (
            type(v) not in (float, int)
            or not 0 <= v <= 2**53 - 1
            or not math.isfinite(v)
        ):
            raise InputError("seconds must be finite and nonnegative")
        row["seconds"] = v
    return row


def record(
    stream: TextIO,
    *,
    case: str,
    seed: int,
    passed: bool,
    tools: list[str],
    status: str = "ok",
    available: list[str] | None = None,
    tokens: int | None = None,
    seconds: float | None = None,
) -> None:
    """Write a validated, content-free trial after the caller's own tests run."""
    row = {
        "case": case,
        "seed": seed,
        "passed": passed,
        "tools": tools,
        "status": status,
        "available": available,
        "tokens": tokens,
        "seconds": seconds,
    }
    stream.write(
        json.dumps(
            normalize({k: v for k, v in row.items() if v is not None}), sort_keys=True
        )
        + "\n"
    )
    stream.flush()


def load(path: Path, index: int) -> Iterable[Row]:
    for n, obj in lines(path, index, strict=True):
        try:
            yield normalize(obj)
        except InputError as exc:
            raise InputError(f"input {index}, line {n}: {exc}") from None


def _index(rows: Iterable[Mapping[str, Any]], name: str) -> dict[Key, Row]:
    out = {}
    for i, value in enumerate(rows, 1):
        r = normalize(value)
        key = r["case"], r["seed"]
        if key in out:
            raise InputError(f"{name} trial {i} duplicates a case and seed")
        out[key] = r
    if not out:
        raise InputError(f"empty {name} dataset")
    return out


def _stats(rows: list[Row]) -> Row:
    names = sorted(
        {n for r in rows for n in (r["available"] if "available" in r else r["tools"])}
    )
    metrics = []
    for name in names:
        used = [r for r in rows if name in r["tools"]]
        exposed = [r for r in rows if name in r.get("available", [])]
        uses = sum(name in r["tools"] for r in exposed)
        metrics.append(
            {
                "name": name,
                "calls": sum(r["tools"].count(name) for r in used),
                "runs": len(used),
                "first": sum(r["tools"][0] == name for r in used),
                "eligible": len(exposed),
                "adopted": uses,
                "passed_with": sum(r["passed"] for r in used),
            }
        )
    return {
        "passed": sum(r["passed"] for r in rows),
        "unsuccessful": sum(r["status"] != "ok" for r in rows),
        "timeouts": sum(r["status"] == "timeout" for r in rows),
        "calls": sum(len(r["tools"]) for r in rows),
        "tools": metrics,
        "inventory_known": sum("available" in r for r in rows),
    }


def compare(
    baseline: Iterable[Mapping[str, Any]],
    candidate: Iterable[Mapping[str, Any]],
    *,
    max_regressions: int | None = None,
    min_pairs: int | None = None,
    max_extra_calls: float | None = None,
    max_extra_tokens: float | None = None,
    max_errors: int | None = None,
    min_passes: int | None = None,
    require_tool: str | None = None,
    mask: bool = False,
) -> Row:
    """Reject mismatched samples. Apply optional budgets to matched passing pairs."""
    a = _index(baseline, "baseline")
    b = _index(candidate, "candidate")
    if a.keys() != b.keys():
        raise InputError(
            f"unpaired cases: {len(a.keys() - b.keys())} missing in candidate, {len(b.keys() - a.keys())} missing in baseline"
        )
    for bound in (max_regressions, min_pairs, max_errors, min_passes):
        if bound is not None and (
            type(bound) is not int or not 0 <= bound <= 2**53 - 1
        ):
            raise InputError("invalid count threshold")
    for limit in (max_extra_calls, max_extra_tokens):
        if limit is not None and (
            type(limit) not in (float, int)
            or not 0 <= limit <= 2**53 - 1
            or not math.isfinite(limit)
        ):
            raise InputError("cost thresholds must be nonnegative and finite")
    if require_tool is not None:
        label(require_tool)
    required_uses = sum(require_tool in r["tools"] for r in b.values())
    if mask:
        ids = aliases({k[0] for k in a}, "case")
        names = sorted(
            {
                n
                for data in [a, b]
                for r in data.values()
                for n in (r["available"] if "available" in r else r["tools"])
            }
        )
        mapping = aliases(set(names), "tool")
        for data in [a, b]:
            for row in data.values():
                row["case"] = ids[row["case"]]
                for field in ("tools", "available"):
                    if field in row:
                        row[field] = [mapping[x] for x in row[field]]
                        if field == "available":
                            row[field].sort()
    pairs = []
    for key in sorted(a, key=lambda key: (a[key]["case"], key[1])):
        before, after = a[key], b[key]
        category = (
            ("both_pass" if after["passed"] else "regression")
            if before["passed"]
            else ("gain" if after["passed"] else "both_fail")
        )
        delta = {"calls": len(after["tools"]) - len(before["tools"])}
        for k in ("tokens", "seconds"):
            if k in before and k in after:
                delta[k] = round(after[k] - before[k], 6)
        pairs.append(
            {
                "case": before["case"],
                "seed": key[1],
                "result": category,
                "baseline": before,
                "candidate": after,
                "delta": delta,
            }
        )
    outcomes = {
        k: sum(p["result"] == k for p in pairs)
        for k in ("regression", "gain", "both_pass", "both_fail")
    }
    passing = [p for p in pairs if p["result"] == "both_pass"]
    costs = {}
    for k in ("calls", "tokens", "seconds"):
        values = [p["delta"][k] for p in passing if k in p["delta"]]
        costs[k] = {
            "n": len(values),
            "median": round(median(values), 6) if values else None,
        }
    candidate_stats = _stats(list(b.values()))
    checks = []

    def gate(
        name: str,
        value: float | None,
        bound: float | None,
        *,
        minimum: bool = False,
    ) -> None:
        if bound is not None:
            checks.append(
                {
                    "metric": name,
                    "actual": value,
                    "limit": bound,
                    "operator": ">=" if minimum else "<=",
                    "passed": value is not None
                    and (value >= bound if minimum else value <= bound),
                }
            )

    gate("pairs", len(pairs), min_pairs, minimum=True)
    gate("candidate passes", candidate_stats["passed"], min_passes, minimum=True)
    if require_tool is not None:
        gate(
            "runs using " + ("required tool" if mask else require_tool),
            required_uses,
            1,
            minimum=True,
        )
    gate("regressions", outcomes["regression"], max_regressions)
    gate(
        "candidate errors, timeouts or incomplete",
        candidate_stats["unsuccessful"],
        max_errors,
    )
    for k, threshold in (("calls", max_extra_calls), ("tokens", max_extra_tokens)):
        gate(
            "median extra " + k,
            costs[k]["median"] if costs[k]["n"] == len(passing) else None,
            threshold,
        )
    return {
        "schema": 1,
        "kind": "comparison",
        "masked": mask,
        "n": len(pairs),
        "pairs": pairs,
        "outcomes": outcomes,
        "baseline": _stats(list(a.values())),
        "candidate": candidate_stats,
        "matched_cost": costs,
        "checks": checks,
        "verdict": ("pass" if all(x["passed"] for x in checks) else "fail")
        if checks
        else "report",
    }
