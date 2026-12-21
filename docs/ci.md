# Compare a tool change in CI

Say you have added a documentation tool to a coding agent. Keep the model, task checkout, grader, time limits and repetition schedule fixed. Run the old and new configurations in clean environments. Use the same test suite or scoring rubric for both. Keep execution failures in the data. Choose a tolerance before looking at the candidate.

## From one session to a graded row

Use one fresh top-level session per task. Have your existing runner grade the result. For each run, `record` combines the recorded calls with the grade you supply. This example uses the bundled synthetic sessions and illustrative grades. It needs no agent or network.

```bash
set -eu
tool-adoption init runs/tutorial
cd runs/tutorial
tool-adoption record claude.jsonl --case docs_lookup --seed 7 --outcome pass > baseline.jsonl
tool-adoption record exec.jsonl --case docs_lookup --seed 7 --outcome pass > candidate.jsonl
tool-adoption compare baseline.jsonl candidate.jsonl --min-pairs 1 \
  --require-tool mcp__docs__search --max-regressions 0 --out check
```

The shell writes each row to a file. For additional tasks append with `>>` to an initially empty file per variant. Avoid concurrent writers. The command returns 0 for a valid row, including an externally graded failure. An invalid record returns 2. Use `set -e` so the runner stops instead of losing that case.

- `pass` and `fail` mean the grader reached a decision. An individual tool error can occur in a passing trial.
- `error`, `timeout` and `incomplete` mean execution did not finish normally. They are always scored as failures. A well-formed transcript with missing, conflicting, unsupported or unmatched tool events cannot be recorded as a completed trial.
- Use `--tokens` and `--seconds` when measured. If you provide any `--available` flags to `record`, supply the **entire** tool inventory. Omit this flag when exposure is unknown. This is stricter than the watchlist accepted by `scan`.
- The row preserves the case name, seed, tool names, call order and supplied metrics. Keep it local if these are sensitive. Use one consistent set of opaque identifiers in both datasets before sharing. Never commit transcripts.

### Already have a runner?

Emit one UTF-8 JSON object per line directly from any language. For a failure before a session exists, use an empty call list and the appropriate status.

```jsonl
{"case":"doc_lookup","seed":7,"status":"ok","passed":true,"tools":["search","read","read"],"available":["search","read"],"tokens":607,"seconds":0.78}
{"case":"patch_parser","seed":7,"passed":false,"tools":[],"status":"timeout"}
```

| Field | Contract |
| --- | --- |
| `case` | Required identifier. The pair of case and seed must be unique within a file. |
| `seed` | Required nonnegative integer. Use a repetition index if your runner lacks seeds. |
| `passed` | Required JSON boolean from an external test. |
| `tools` | Required array of called tool names in order, including repeats. Use `[]` for none. |
| `available` | Optional distinct identifiers including all called tools. Unknown inventory and a known empty inventory differ. |
| `status` | Defaults to `ok`. Other choices are `error`, `timeout` and `incomplete`. Only `ok` can pass. |
| `tokens`, `seconds` | Optional nonnegative integer token count and finite nonnegative duration. Keep accounting consistent across variants. |

Use 1–384 character identifiers matching `[a-zA-Z0-9_][a-zA-Z0-9_.:-]{0,383}` without `..`. Numbers have a maximum of 2⁵³ − 1. Extra fields, duplicate keys, empty files, duplicate pairs and mismatched case sets are rejected.

The Python package includes the same validation. Connect this function to your evaluator after each run.

```python
from tool_adoption import record


def save_result(stream, case_id, repetition, test_exit_code, called_tools):
    record(
        stream,
        case=case_id,
        seed=repetition,
        passed=test_exit_code == 0,
        tools=list(called_tools),
    )
```

For in-memory evaluation, `compare(before_rows, after_rows, max_regressions=0)` accepts two iterables of dictionaries and returns the same structure as `tool-adoption compare ... --json`. The top-level fields include `schema`, `verdict`, `checks`, `outcomes`, `pairs` and `matched_cost`. See the [real study adapter](../checks/derive.py) and [tests](../tests/test_adoption.py).

## Use the GitHub Action

This pull request example compares an approved `eval/trials.jsonl` from the base revision with the same file in the proposed revision. Commit only reviewed, shareable evaluation rows. If your trusted runner creates this file as a build artifact, replace the two checkout steps with artifact retrieval. Protect the grader and baseline independently. Rows submitted by a contributor can be fabricated. The action compares records and cannot attest to how they were produced.

```yaml
name: Check agent trials
on: pull_request
permissions:
  contents: read
jobs:
  compare:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          ref: ${{ github.event.pull_request.base.sha }}
          path: before
          persist-credentials: false
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          path: after
          persist-credentials: false
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0
        with:
          python-version: '3.12'
      - uses: Jnich145/AgentToolAdoption@ce6940e92ace85459ab72a01e62ac263d1a5887d
        with:
          baseline: before/eval/trials.jsonl
          candidate: after/eval/trials.jsonl
          min-pairs: '30'
          min-passes: '24'
          max-regressions: '0'
          max-errors: '0'
          max-extra-calls: '1'
          require-tool: mcp__docs__search
```

The action uses Bash and Python 3.11+. It writes a Markdown summary to the job and its log. It masks tool and case labels by default. Set `mask: 'false'` only for public data. The action needs no model keys or third-party packages. It never executes tools in trial rows.

## Read the decision

| Check | Action default | What it controls |
| --- | --- | --- |
| `min-pairs` | 1 | Prevent a tiny or accidentally truncated evaluation from passing. Set this to your scheduled count. |
| `min-passes` | 1 | Minimum number of candidate passes across all trials. |
| `max-regressions` | 0 | Previously passing trials that now fail. Gains never cancel a regression. |
| `max-errors` | 0 | Total candidate errors, timeouts and incomplete runs. A finished task with a failing grade is a separate outcome. |
| `require-tool` | Off | At least one candidate trial invoked this identifier. This checks use, without attributing a gain to it. |
| `max-extra-calls`, `max-extra-tokens` | Off | Upper limit on the median of candidate minus baseline for tasks that passed on both sides. |

The standalone CLI enables checks only when requested. A requested cost check fails if there are no common passes or any of those pairs lack the metric. Inspect individual pairs as well as medians. Use the HTML view to see calls on each side of a specific regression. To reproduce the job locally, pass the same thresholds to `compare` with a leading `--` on each flag.

Exit 0 means the report was valid and all requested checks passed. Exit 1 means a policy failed. Exit 2 means the inputs or invocation need attention. These counts describe your schedule. Repeated seeds on the same task do not create independent tasks.
