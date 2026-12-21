"""Command line interface. Input errors are distinct from a failed CI policy."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .common import InputError
from .pairs import compare, load, record
from .render import summary, write_report
from .sessions import recent, scan

EXAMPLES = Path(__file__).parent / "examples"


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="tool-adoption",
        description="Inspect coding agent sessions or compare scored tasks locally.",
    )
    p.add_argument("--version", action="version", version="%(prog)s 0.1.0")
    sub = p.add_subparsers(dest="mode", required=True)
    init = sub.add_parser("init", help="copy six synthetic inputs into a new directory")
    init.add_argument("directory", type=Path)
    a = sub.add_parser(
        "scan", help="summarize selected Claude Code or Codex JSONL files"
    )
    a.add_argument("files", type=Path, nargs="*", help="one session per file")
    a.add_argument(
        "--recent",
        type=int,
        metavar="N",
        help="select the N most recently modified session files",
    )
    a.add_argument(
        "--agent", choices=("codex", "claude"), help="required with --recent"
    )
    a.add_argument("--root", type=Path, help="override the session root for --recent")
    a.add_argument(
        "--available",
        action="append",
        default=[],
        metavar="NAME",
        help="NAME for all sessions or claude=NAME, codex=NAME or codex-exec=NAME. Repeatable.",
    )
    a.add_argument(
        "--group-shell",
        action="store_true",
        help="group Bash, exec_command and other supported shell labels",
    )
    a.add_argument(
        "--allow-partial",
        action="store_true",
        help="report and skip a malformed last JSON fragment in an active log",
    )
    r = sub.add_parser(
        "record",
        help="combine one session with an external grade and emit one trial on stdout",
    )
    r.add_argument("session", type=Path, help="one supported session for a single task")
    r.add_argument("--case", required=True, help="non-sensitive task identifier")
    r.add_argument(
        "--seed", type=int, required=True, help="matched seed or repetition number"
    )
    r.add_argument(
        "--outcome",
        required=True,
        choices=("pass", "fail", "timeout", "error", "incomplete"),
        help="grade from your tests or evaluator",
    )
    r.add_argument(
        "--available",
        action="append",
        metavar="NAME",
        help="full inventory, one flag per tool, or omit if unknown",
    )
    r.add_argument("--tokens", type=int, help="total tokens measured by your runner")
    r.add_argument(
        "--seconds", type=float, help="elapsed seconds measured by your runner"
    )
    b = sub.add_parser(
        "compare", help="match two externally scored JSONL datasets by case and seed"
    )
    b.add_argument(
        "files", nargs="*", type=Path, metavar="JSONL", help="baseline then candidate"
    )
    b.add_argument("--min-pairs", type=int, help="minimum number of matched trials")
    b.add_argument("--min-passes", type=int, help="minimum number of candidate passes")
    b.add_argument(
        "--max-regressions", type=int, help="maximum baseline passes that now fail"
    )
    b.add_argument(
        "--max-errors",
        type=int,
        help="maximum candidate errors, timeouts and incomplete trials combined",
    )
    b.add_argument(
        "--max-extra-calls",
        type=float,
        help="cap the median extra calls on passing pairs",
    )
    b.add_argument(
        "--max-extra-tokens",
        type=float,
        help="cap median extra tokens on passing pairs, requiring complete token data",
    )
    b.add_argument(
        "--require-tool", help="fail if the candidate never invokes this tool"
    )
    for cmd in (a, b):
        cmd.add_argument(
            "--demo",
            action="store_true",
            help="use bundled synthetic files instead of private logs",
        )
        cmd.add_argument(
            "--mask",
            action="store_true",
            help="replace case and tool identifiers with local aliases",
        )
        cmd.add_argument(
            "--json",
            action="store_true",
            dest="json_output",
            help="print machine-readable JSON",
        )
        cmd.add_argument(
            "--out",
            type=Path,
            help="new directory for index.html, report.json and summary.md",
        )
    return p


def execute(args: argparse.Namespace) -> dict[str, Any]:
    if args.demo and args.files:
        raise InputError("choose --demo or explicit files")
    if args.mode == "scan":
        files = args.files
        if args.recent is not None:
            if not args.agent or files or args.demo:
                raise InputError(
                    "use --recent only with --agent and without input files or --demo"
                )
            files = recent(args.agent, args.recent, args.root)
        elif args.agent or args.root:
            raise InputError("--agent and --root require --recent")
        elif args.demo:
            files = [EXAMPLES / (n + ".jsonl") for n in ("claude", "codex", "exec")]
        if not files:
            raise InputError("choose files, --recent N with --agent, or --demo")
        result = scan(
            files,
            available=args.available,
            mask=args.mask,
            group_shell=args.group_shell,
            allow_partial=args.allow_partial,
            skip_empty=args.recent is not None,
        )
    else:
        files = (
            [EXAMPLES / "search.jsonl", EXAMPLES / "first.jsonl"]
            if args.demo
            else args.files
        )
        if len(files) != 2:
            raise InputError("provide a baseline and a candidate JSONL file, or --demo")
        result = compare(
            load(files[0], 1),
            load(files[1], 2),
            max_regressions=args.max_regressions,
            min_pairs=args.min_pairs,
            min_passes=args.min_passes,
            max_errors=args.max_errors,
            max_extra_calls=args.max_extra_calls,
            max_extra_tokens=args.max_extra_tokens,
            require_tool=args.require_tool,
            mask=args.mask,
        )
    result["demo"] = args.demo
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.mode == "record":
            complete = args.outcome in ("pass", "fail")
            session = scan([args.session])
            if complete and any(
                session[k] for k in ("missing", "unmatched", "conflicts", "unsupported")
            ):
                raise InputError(
                    "session has missing, unmatched, conflicting or unsupported events. Inspect with scan or record an incomplete run."
                )
            record(
                sys.stdout,
                case=args.case,
                seed=args.seed,
                passed=args.outcome == "pass",
                status="ok" if complete else args.outcome,
                tools=[name for name, _ in session["details"][0]["sequence"]],
                available=args.available,
                tokens=args.tokens,
                seconds=args.seconds,
            )
            return 0
        if args.mode == "init":
            args.directory.mkdir(parents=True, mode=0o700, exist_ok=False)
            for p in sorted(EXAMPLES.glob("*.jsonl")):
                with (args.directory / p.name).open("xb") as f:
                    f.write(p.read_bytes())
            print(
                "Copied six examples. Compare search.jsonl with first.jsonl, or scan claude.jsonl, codex.jsonl and exec.jsonl."
            )
            return 0
        result = execute(args)
        if args.out:
            write_report(result, args.out)
        if args.json_output:
            print(
                json.dumps(result, ensure_ascii=True, allow_nan=False, sort_keys=True)
            )
        else:
            print(summary(result), end="")
            if args.out:
                print(
                    "Saved index.html, report.json and summary.md in the chosen directory."
                )
        return 1 if result.get("verdict") == "fail" else 0
    except InputError as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
    except FileExistsError:
        print(
            "Destination already exists. Use a new directory to preserve existing data.",
            file=sys.stderr,
        )
    except BrokenPipeError:
        return 0
    except OSError as exc:
        print(
            f"File access failed ({type(exc).__name__}). Check the selected paths.",
            file=sys.stderr,
        )
    return 2
