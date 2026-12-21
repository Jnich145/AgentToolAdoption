"""Offline output. Only allowlisted, validated metadata enters reports."""

import json
from pathlib import Path
from typing import Any


def count(n: int, what: str) -> str:
    return str(n) + " " + what + ("" if n == 1 else "s")


def summary(d: dict[str, Any]) -> str:
    lines = []
    if d["kind"] == "sessions":
        lines.append("### Tool usage across " + count(d["sessions"], "session"))
        lines.extend(
            [
                "",
                f"{count(d['calls'], 'call')}, {count(d['errors'], 'reported error')}, {count(d['unknown'], 'result')} without a clear status, {count(d['missing'], 'missing result')}.",
                f"{count(d['unmatched'], 'unmatched result')}, {count(d['duplicates'], 'duplicate')}, {count(d['conflicts'], 'conflict')}, {count(d['unsupported'], 'unsupported call')}.",
                "",
                f"Skipped {count(d['skipped_files'], 'metadata file')}, {count(d['sidechain'], 'sidechain event')} and {count(d['truncated'], 'truncated tail')}.",
                "",
                "| Tool | Calls | Sessions | First | Errors | Missing | Unknown | Use when available |",
                "|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for t in d["tools"]:
            fraction = (
                str(t["adopted"]) + "/" + str(t["eligible"]) if t["eligible"] else "—"
            )
            lines.append(
                f"| `{t['name']}` | {t['calls']} | {t['sessions']} | {t['first']} | {t['error']} | {t['missing']} | {t['unknown']} | {fraction} |"
            )
        lines.extend(
            [
                "",
                "Only explicitly declared tools have availability counts. Outcomes describe tool responses. Task quality requires an external test.",
            ]
        )
    else:
        a, b, o = d["baseline"], d["candidate"], d["outcomes"]
        lines.extend(
            [
                f"### Matched comparison · {d['verdict'].upper()}",
                "",
                f"{count(d['n'], 'pair')}. Baseline passed {a['passed']}. Candidate passed {b['passed']}.",
                f"{count(o['regression'], 'regression')}, {count(o['gain'], 'gain')}, {o['both_pass']} passed both, {o['both_fail']} failed both.",
                f"Candidate errors, timeouts and incomplete trials combined = {b['unsuccessful']}.",
                "",
            ]
        )
        for gate in d["checks"]:
            actual = gate["actual"] if gate["actual"] is not None else "unavailable"
            lines.append(
                f"- {'PASS' if gate['passed'] else 'FAIL'} · {gate['metric']} {gate['operator']} {gate['limit']} (observed {actual})"
            )
        for k, m in d["matched_cost"].items():
            lines.append(
                f"- Median extra {k} on {count(m['n'], 'passing pair')} = {m['median'] if m['n'] else 'unavailable'}"
            )
        for p in [p for p in d["pairs"] if p["result"] == "regression"][:10]:
            lines.append(f"- Regression in `{p['case']}` at seed {p['seed']}")
        lines.extend(
            [
                "",
                "| Candidate tool | Calls | Trials | First | Use when available |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        for t in b["tools"]:
            use = str(t["adopted"]) + "/" + str(t["eligible"]) if t["eligible"] else "—"
            lines.append(
                f"| `{t['name']}` | {t['calls']} | {t['runs']} | {t['first']} | {use} |"
            )
    return "\n".join(lines) + "\n"


def write_report(data: dict[str, Any], out: Path) -> None:
    raw = json.dumps(data, ensure_ascii=True, sort_keys=True, allow_nan=False)
    template = Path(__file__).with_name("report.html").read_text(encoding="utf-8")
    encoded = (
        raw.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    )
    html = template.replace("__ADOPTION_PAYLOAD__", encoded)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, content in [
        ("report.json", raw + "\n"),
        ("index.html", html),
        ("summary.md", summary(data)),
    ]:
        with (out / name).open("x", encoding="utf-8") as f:
            f.write(content)
