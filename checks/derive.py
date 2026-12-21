"""Extract only portable task metadata from the published, frozen synthetic study."""

import json
from pathlib import Path

from tool_adoption import record


def derive(root: Path, out: Path) -> None:
    data = json.loads((root / "study" / "results.json").read_text())
    for name in data["conditions"]:
        with (out / (name + ".jsonl")).open("w", encoding="utf8") as stream:
            for r in data["runs"]:
                if r["condition"] != name:
                    continue
                record(
                    stream,
                    case=r["case"],
                    seed=r["seed"],
                    passed=r["grounded"],
                    tools=[e["action"] for e in r["trace"] if "evidence" in e],
                    available=["read", "search"]
                    + ([] if name == "search" else ["symbol"]),
                    seconds=r["seconds"],
                    tokens=r["tokens"],
                    status="ok" if r["status"] == "answered" else r["status"],
                )


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    derive(root, root / "tool_adoption" / "examples")
