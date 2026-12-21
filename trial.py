"""Offline tool adoption study. Only a loopback Ollama server sees fixture text."""

import argparse
import ast
import hashlib
import json
import random
import signal
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent
MODEL = "qwen3.5:9b"
DIGEST = "6488c96fa5faab64bb65cbd30d4289e20e6130ef535a93ef9a49f42eda893ea7"
CONDITIONS = ("search", "optional", "first")
SEEDS = (315, 928, 411)
OPTIONS = {"num_ctx": 4096, "num_predict": 144, "temperature": 0.4}
LIMITS = {
    "tools": 5,
    "trial_seconds": 45,
    "total_seconds": 1920,
    "total_tokens": 1400000,
    "dollars": 0,
}
CASES = {q["id"]: q for q in json.loads((ROOT / "questions.json").read_text())}
FILES = {
    r: {
        p.name: p.read_text().splitlines()
        for p in sorted((ROOT / "fixtures" / r).glob("*.py"))
    }
    for r in ("ferry", "press")
}


def fingerprint():
    entries = ["questions.json", "trial.py"] + [
        "fixtures/" + repo + "/" + name
        for repo, files in FILES.items()
        for name in files
    ]
    return {
        name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in entries
    }


def index(files):
    defs = {}
    for path, lines in files.items():
        for node in ast.parse("\n".join(lines)).body:
            if isinstance(node, ast.FunctionDef):
                key = node.name
            elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                key = node.targets[0].id
            else:
                continue
            defs.setdefault(key, []).extend(
                (path, i) for i in range(node.lineno, node.end_lineno + 1)
            )
    return defs


INDEXES = {key: index(files) for key, files in FILES.items()}


def lookup(repo, action, value, condition):
    files = FILES[repo]
    if action == "read":
        matches = [(value, k + 1) for k in range(len(files.get(value, [])))]
    elif action == "search" and value.strip():
        matches = [
            (p, i)
            for p, lines in files.items()
            for i, s in enumerate(lines, 1)
            if value.casefold() in s.casefold()
        ]
    elif action == "symbol" and condition in ("optional", "first"):
        matches = INDEXES[repo].get(value, [])
    else:
        matches = []
    evidence = {
        f"{p}:{n}": files[p][n - 1] for p, n in matches if files[p][n - 1].strip()
    }
    return evidence


def schedule():
    rng = random.Random(12021)
    pilot = [("F1", 315), ("P3", 315), ("F6", 315)]
    rest = [(q, s) for q in CASES for s in SEEDS if (q, s) not in pilot]
    rng.shuffle(rest)
    return [
        {"case": q, "seed": s, "condition": c}
        for q, s in pilot + rest
        for c in rng.sample(CONDITIONS, 3)
    ]


def start_messages(q, cond):
    rules = "You answer a single question about a small Python source tree. Use one action per turn. search: value is a literal case-insensitive substring. read: value is exactly one file name."
    rules += ' Output only a valid JSON object on every turn. Use exactly these fields {"action": "search", "value": "identifier", "citations": []}. Use the appropriate action and value for the question. The final response must be {"action": "answer", "value": "result", "citations": ["file.py:1"]}.'
    if cond != "search":
        rules += " symbol: value is one exact case-sensitive identifier. Returns all top-level definitions, including function bodies, without resolving imports."
    if cond == "first":
        rules += " Try symbol as your first action."
    rules += " You have five tool calls. Use empty citations until done. For answer, value is just the requested literal or identifier without quotes or explanation. Cite only the minimal supporting lines actually seen, as individual file.py:line strings. No line ranges. If unknown, answer UNKNOWN."
    return [
        {"role": "system", "content": rules},
        {
            "role": "user",
            "content": "Files: " + ", ".join(FILES[q["repo"]]) + "\n" + q["question"],
        },
    ]


def schema(cond, final=False):
    choices = (
        ["answer"]
        if final
        else ["search", "read"] + ([] if cond == "search" else ["symbol"]) + ["answer"]
    )
    return {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": choices},
            "value": {"type": "string"},
            "citations": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["action", "value", "citations"],
        "additionalProperties": False,
    }


class LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Unexpected redirect")


def api(path, body=None, timeout=10):
    opener = build_opener(ProxyHandler({}), LocalOnly())
    req = Request(
        "http://127.0.0.1:11434/api/" + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with opener.open(req, timeout=timeout) as f:
        return json.load(f)


def grade(row):
    q = CASES[row["case"]]
    seen = {ref for step in row["trace"] for ref in step.get("evidence", {})}
    needed = set(q["required"])
    allowed = needed | set(q["supporting"])
    refs = set(row.get("citations", []))
    hit = refs & seen & allowed
    ok = row["status"] == "answered" and row["answer"].strip() == q["answer"]
    cited = bool(needed <= hit and refs == hit and row["status"] == "answered")
    tools = [s["action"] for s in row["trace"] if "evidence" in s]
    return {
        "correct": ok,
        "references": cited,
        "grounded": ok and cited,
        "precision": len(hit) / max(len(refs), 1),
        "coverage": len(hit & needed) / len(needed),
        "calls": len(tools),
        "used": "symbol" in tools,
        "first": tools[:1] == ["symbol"],
    }


def alarm(*args):
    raise TimeoutError("time budget")


def trial(job, tokens, seconds, call=api):
    started = time.monotonic()
    cond = job["condition"]
    q = CASES[job["case"]]
    msg = start_messages(q, cond)
    row = dict(
        job, trace=[], status="incomplete", answer="", citations=[], prompt=0, output=0
    )
    signal.signal(signal.SIGALRM, alarm)
    signal.setitimer(
        signal.ITIMER_REAL, max(0.001, min(seconds, LIMITS["trial_seconds"]))
    )
    try:
        for i in range(LIMITS["tools"] + 1):
            if (
                tokens - row["prompt"] - row["output"]
                < OPTIONS["num_ctx"] + OPTIONS["num_predict"]
            ):
                row["status"] = "budget"
                break
            spec = schema(cond, i == LIMITS["tools"])
            response = call(
                "chat",
                {
                    "model": MODEL,
                    "think": False,
                    "stream": False,
                    "messages": msg,
                    "format": spec,
                    "options": dict(OPTIONS, seed=job["seed"]),
                },
                timeout=LIMITS["trial_seconds"],
            )
            row["prompt"] += response["prompt_eval_count"]
            row["output"] += response["eval_count"]
            raw = response["message"]["content"]
            step = {
                "raw": raw,
                "prompt": response["prompt_eval_count"],
                "output": response["eval_count"],
            }
            row["trace"].append(step)
            obj = json.loads(raw)
            if not isinstance(obj, dict):
                raise TypeError("JSON object required")
            a, v, refs = obj["action"], obj["value"], obj.get("citations", [])
            if (
                a not in spec["properties"]["action"]["enum"]
                or not isinstance(v, str)
                or not isinstance(refs, list)
                or not all(isinstance(s, str) for s in refs)
            ):
                raise ValueError("schema")
            step.update(action=a, value=v)
            if a == "answer":
                row.update(status="answered", answer=v, citations=refs)
                break
            evidence = lookup(q["repo"], a, v, cond)
            step["evidence"] = evidence
            result = (
                "\n".join(f"{ref}  {text}" for ref, text in evidence.items())
                or "No matches."
            )
            msg.extend(
                [
                    {"role": "assistant", "content": raw},
                    {
                        "role": "user",
                        "content": result
                        + f"\n{LIMITS['tools'] - i - 1} calls left. Return only JSON.",
                    },
                ]
            )
    except TimeoutError:
        row["status"] = "timeout"
    except (ValueError, TypeError, KeyError, OSError) as ex:
        row["status"] = "error"
        row["error"] = type(ex).__name__
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    row.update(
        seconds=round(time.monotonic() - started, 4),
        tokens=row["prompt"] + row["output"],
    )
    row.update(grade(row))
    return row


def manifest():
    return {
        "model": MODEL,
        "digest": DIGEST,
        "options": OPTIONS,
        "limits": LIMITS,
        "inputs": fingerprint(),
        "order": schedule(),
        "python": sys.version.split()[0],
        "think": False,
        "pilot": 9,
    }


def load_rows(dest):
    data = json.loads((dest / "manifest.json").read_text())
    for key in [
        "inputs",
        "model",
        "digest",
        "order",
        "limits",
        "options",
        "think",
        "pilot",
    ]:
        if data[key] != manifest()[key]:
            raise ValueError("Study changed: " + key)
    rows = [json.loads(s) for s in (dest / "runs.jsonl").read_text().splitlines()]
    if [{k: r[k] for k in ("case", "seed", "condition")} for r in rows] != schedule()[
        : len(rows)
    ]:
        raise ValueError("Trials out of order or duplicated")
    for r in rows:
        for step in r["trace"]:
            if "evidence" in step and step["evidence"] != lookup(
                CASES[r["case"]]["repo"], step["action"], step["value"], r["condition"]
            ):
                raise ValueError("Evidence mismatch")
        if any(r[k] != v for k, v in grade(r).items()) or r["tokens"] != sum(
            s["prompt"] + s["output"] for s in r["trace"]
        ):
            raise ValueError("Score or usage mismatch")
    return rows


def collect(dest, pilot):
    if not any(
        m["name"] == MODEL and m["digest"] == DIGEST for m in api("tags")["models"]
    ):
        raise SystemExit("Pinned local model unavailable")
    if pilot:
        dest.mkdir(parents=True, exist_ok=False)
        meta = dict(
            manifest(),
            started=datetime.now(UTC).isoformat(),
            ollama=api("version")["version"],
        )
        (dest / "manifest.json").write_text(json.dumps(meta, indent=2) + "\n")
        (dest / "runs.jsonl").touch()
    rows = load_rows(dest)
    setup = [
        json.loads(line)
        for name in ("protocol-check", "protocol-check-2")
        for line in (ROOT / name / "runs.jsonl").read_text().splitlines()
    ]
    if not pilot and len(rows) < 9:
        raise SystemExit("Complete and review the nine pilot runs first")
    for job in schedule()[len(rows) : 9 if pilot else None]:
        tok = LIMITS["total_tokens"] - sum(r["tokens"] for r in rows + setup)
        sec = LIMITS["total_seconds"] - sum(r["seconds"] for r in rows + setup)
        if sec <= 0 or tok < OPTIONS["num_ctx"] + OPTIONS["num_predict"]:
            raise SystemExit("Budget reached")
        r = trial(job, tok, sec)
        with (dest / "runs.jsonl").open("a") as f:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        rows.append(r)
        print(
            len(rows),
            *job.values(),
            r["status"],
            r["answer"],
            r["grounded"],
            r["calls"],
            r["tokens"],
            r["seconds"],
            flush=True,
        )
        if len(rows) >= 3 and all(x["status"] == "error" for x in rows[-3:]):
            raise SystemExit("Three consecutive errors. Check local inference.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["pilot", "continue", "replay"])
    parser.add_argument("--dir", type=Path, default=ROOT / "study")
    args = parser.parse_args()
    if args.stage == "replay":
        from report import render

        render(args.dir, load_rows(args.dir))
    else:
        collect(args.dir, args.stage == "pilot")
