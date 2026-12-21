"""Replay the local experiment without a model. Audit the raw actions before display."""

import json
from collections import Counter
from statistics import mean, median

from trial import (
    CASES,
    CONDITIONS,
    FILES,
    LIMITS,
    ROOT,
    SEEDS,
    lookup,
    schedule,
    schema,
    start_messages,
)

FIELDS = ("correct", "references", "grounded", "used", "first")
COSTS = ("calls", "tokens", "seconds")


def counts(rows):
    return {
        "n": len(rows),
        **{k: sum(r[k] for r in rows) for k in FIELDS},
        "status": dict(Counter(r["status"] for r in rows)),
        "medians": {k: round(median(r[k] for r in rows), 5) for k in COSTS},
        "totals": {
            k: round(sum(r[k] for r in rows), 4) for k in (*COSTS, "prompt", "output")
        },
        "mean_precision": round(mean(r["precision"] for r in rows), 6),
        "mean_coverage": round(mean(r["coverage"] for r in rows), 6),
    }


def paired(rows, condition, metric):
    base = {(r["case"], r["seed"]): r for r in rows if r["condition"] == "search"}
    pairs = [
        (base[(r["case"], r["seed"])], r) for r in rows if r["condition"] == condition
    ]
    both = [(a, b) for a, b in pairs if a[metric] and b[metric]]
    diffs = [
        {
            "case": a["case"],
            "seed": a["seed"],
            **{k: round(b[k] - a[k], 4) for k in COSTS},
        }
        for a, b in both
    ]
    return {
        "condition": condition,
        "metric": metric,
        "matched": len(pairs),
        "both": len(both),
        "baseline_only": sum(a[metric] and not b[metric] for a, b in pairs),
        "variant_only": sum(b[metric] and not a[metric] for a, b in pairs),
        "neither": sum(not a[metric] and not b[metric] for a, b in pairs),
        "median_delta": {
            k: round(median(d[k] for d in diffs), 5) if diffs else None for k in COSTS
        },
        "deltas": diffs,
    }


def audit(r):
    for key in ["prompt", "output"]:
        if sum(s[key] for s in r["trace"]) != r[key]:
            raise ValueError("Malformed token accounting")
    if len(r["trace"]) > LIMITS["tools"] + 1 or r["calls"] > LIMITS["tools"]:
        raise ValueError("Too many turns")
    for i, step in enumerate(r["trace"]):
        last = i + 1 == len(r["trace"])
        if "action" not in step:
            if not last or r["status"] != "error":
                raise ValueError("Missing action")
            continue
        obj = json.loads(step["raw"])
        if (step["action"], step["value"]) != (obj["action"], obj["value"]):
            raise ValueError("Raw action mismatch")
        if (
            obj["action"]
            not in schema(r["condition"], i == LIMITS["tools"])["properties"]["action"][
                "enum"
            ]
        ):
            raise ValueError("Unexpected action")
        if obj["action"] == "answer":
            if (
                not last
                or r["status"] != "answered"
                or obj["value"] != r["answer"]
                or obj.get("citations", []) != r["citations"]
            ):
                raise ValueError("Raw answer mismatch")
        elif step.get("evidence") != lookup(
            CASES[r["case"]]["repo"], obj["action"], obj["value"], r["condition"]
        ):
            raise ValueError("Source lines changed")
    if r["status"] == "answered" and (
        not r["trace"] or r["trace"][-1].get("action") != "answer"
    ):
        raise ValueError("No final answer")


def assemble(dest, rows):
    if len(rows) != len(schedule()):
        raise ValueError(
            "Incomplete batch. Preserve the JSONL and finish the planned trials first."
        )
    for r in rows:
        audit(r)
    setup = [
        json.loads(line)
        for n in ("protocol-check", "protocol-check-2")
        for line in (ROOT / n / "runs.jsonl").read_text().splitlines()
    ]
    return {
        "manifest": json.loads((dest / "manifest.json").read_text()),
        "cases": CASES,
        "seeds": list(SEEDS),
        "conditions": list(CONDITIONS),
        "files": FILES,
        "system_prompts": {
            k: start_messages(CASES["F1"], k)[0]["content"] for k in CONDITIONS
        },
        "overall": counts(rows),
        "conditions_summary": {
            k: counts([r for r in rows if r["condition"] == k]) for k in CONDITIONS
        },
        "paired": [
            paired(rows, c, m) for m in ["correct", "grounded"] for c in CONDITIONS[1:]
        ],
        "runs": rows,
        "setup": counts(setup),
        "setup_attempts": setup,
        "including_setup": counts(rows + setup),
        "reviewed": dest.resolve() == (ROOT / "study").resolve()
        and (ROOT / "study" / "review.json").is_file(),
    }


def render(dest, rows):
    data = assemble(dest, rows)
    if data["reviewed"]:
        import hashlib

        review = json.loads((dest / "review.json").read_text())
        if (
            review["sha256"]
            == hashlib.sha256((dest / "runs.jsonl").read_bytes()).hexdigest()
        ):
            data["examples"] = review["examples"]
            data["finding"] = review["finding"]
        else:
            data["reviewed"] = False
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True)
    (dest / "results.json").write_text(encoded + "\n")
    template = (ROOT / "viewer.html").read_text()
    (dest / "report.html").write_text(
        template.replace(
            "__STUDY_DATA__",
            encoded.replace("<", r"\u003c")
            .replace(">", r"\u003e")
            .replace("&", r"\u0026"),
        )
    )
    print(f"Verified {len(rows)} trials. Wrote report.html and results.json in {dest}.")
