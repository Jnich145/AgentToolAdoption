# Agent Tool Adoption

[![Verify](https://github.com/Jnich145/AgentToolAdoption/actions/workflows/verify.yml/badge.svg)](https://github.com/Jnich145/AgentToolAdoption/actions/workflows/verify.yml)
[![MIT](https://img.shields.io/badge/license-MIT-00695c)](LICENSE)

**Did your coding agent use the new tool? Did the change help?** Inspect tool use in local Codex and Claude Code sessions, then compare externally graded tasks before and after a change.

For example, you added a documentation server. Did anyone call it? Did calls fail? Did the new workflow still pass the tasks that worked before? Use these commands together or on their own.

| Command | What you provide | What you learn |
| --- | --- | --- |
| `scan` | Local session files and, optionally, a list of available tools | Which tools appeared, went unused, ran first, returned errors or had no matching result |
| `record` | One session and a grade from your tests | A portable trial row for your evaluation dataset |
| `compare` | Baseline and candidate trials from your own tests | Which tasks regressed, which improved and how effort changed on matched successes |

Python 3.11+ · MIT · No runtime dependencies, API keys or telemetry. Reports open offline. The CLI never executes a command from a transcript.

## Try it in a minute

```bash
git clone https://github.com/Jnich145/AgentToolAdoption.git
cd AgentToolAdoption
python3 -m tool_adoption scan --demo --available claude=Read --available claude=Edit --out runs/sessions
python3 -m tool_adoption compare --demo --out runs/comparison
```

Open `runs/sessions/index.html` and `runs/comparison/index.html`. Each report includes a searchable tool table and clickable outcomes. Choose a tool to see its invocation order, or inspect a regression side by side. Each folder also contains `summary.md` and `report.json`. Use a new output directory each time.

![Offline session report, including calls, errors and missing results](docs/images/sessions.png)

To put the command on your PATH, use `uv tool install .` or `pipx install .` from the checkout. For a virtual environment use `python -m pip install .`. The examples below use the installed command. You can also substitute `python3 -m tool_adoption` from the repository root.

## Inspect your own sessions

```bash
tool-adoption scan --agent codex --recent 10 --allow-partial --out runs/codex
tool-adoption scan --agent claude --recent 10 --available Read --available Edit --out runs/claude
```

Use a file list instead of auto-selection to audit a particular workflow. This example uses synthetic data so you can run it unchanged.

```bash
tool-adoption init runs/example
tool-adoption scan runs/example/claude.jsonl runs/example/codex.jsonl \
  --available claude=Read --available codex=exec_command --group-shell
```

**Look for a specific failure mode.** An installed MCP tool with zero calls may have a discovery problem. A tool called again after a reported error deserves a closer look. Repetition alone cannot establish a retry. Raw sessions rarely tell you which tools were available, so availability fractions require explicit declarations. A tool that returned successfully can still have produced a wrong answer.

**Keep work logs local.** Reports omit prompts, source paths, raw call IDs, tool arguments and result bodies. Tool names, case labels and call order can still reveal sensitive context. Use `--mask` for fresh aliases and review before sharing. See the [input formats and privacy guide](docs/sessions.md).

## Connect a session to your tests

Use one session per task. Run your tests, then pass the grade to `record`. This example uses the synthetic file from `init` above and an illustrative passing grade.

```bash
tool-adoption record runs/example/claude.jsonl --case docs_lookup --seed 7 --outcome pass
```

The command prints a single JSONL row with the ordered tool names, case, seed and result. Save one row per trial for each version of your workflow. The [walkthrough](docs/ci.md) takes a pair of sessions all the way to a CI decision.

## Catch a regression in CI

The demo compares the same 36 tasks and seeds with two tool instructions. The candidate lost six passing trials and gained three. Net scores hide half of the losses. Try the stricter check below. It **intentionally exits 1** and writes the report before returning.

```bash
tool-adoption compare --demo --require-tool symbol --max-regressions 0 --out runs/gate
```

![A failed review policy exposes six lost passes despite three gains](docs/images/comparison.png)

Use the same command with your own results. The [integration guide](docs/ci.md) includes the JSONL schema, a Python recorder and a pinned GitHub Action. No agent provider integration is required.

```bash
tool-adoption compare baseline.jsonl candidate.jsonl \
  --min-pairs 30 --max-regressions 0 --max-errors 0 --max-extra-calls 1 --mask
```

| Exit | Meaning |
| --- | --- |
| `0` | Valid report, or all requested checks passed |
| `1` | Valid comparison failed at least one policy check |
| `2` | Invalid input, unmatched trials, bad arguments or a file access error |

Without thresholds, `compare` is descriptive. A cost gate fails if the required measurement is unavailable. The CLI never silently discards a missing pair.

## Where the example came from

The original [108-run local study](STUDY.md) tested file search, an optional symbol index and an instruction to try the index first. The model used the optional index in **0 of 36** trials. After the instruction it used the index in **16 of 36**. Fully supported answers fell from 27 with search alone to 24 with the instruction. These are results for one model and twelve questions, with three seeds per question.

[Read the decision](decision.md) · [Inspect the grading rules](PROTOCOL.md) · [Download or open the original offline report](study/report.html) · [Run tests and contribute](CONTRIBUTING.md)

The shipped example records come from the synthetic study and synthetic session fixtures. No private sessions are included.
