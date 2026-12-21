# Does a code index improve answers?

A small, fully local experiment on tool adoption and evidence quality. The assistant gets a task, a file inventory and read-only tools. It chooses every lookup. A separate scorer checks the final answer against the source lines the assistant actually saw.

[Open the report](study/report.html) · [Read the decision](decision.md) · [Frozen protocol](PROTOCOL.md) · [Structured results](study/results.json)

Download and open `study/report.html` in a browser. The file contains every trace, case, source file and aggregate. Choose **Fewer calls** to see a definition lookup work, then **More calls** to see what happens when a dependency is missing. Select **Missing evidence** to inspect a failed request and a correct answer with incomplete citations. Click any mark in the matrix or use the arrow keys and Enter.

## Result

| Tool instruction | Exact answer | Exact answer with complete references | Index used |
|---|---:|---:|---:|
| Search and read | 33/36 | 27/36 | Unavailable |
| Index available | 29/36 | 18/36 | 0/36 |
| Try index first | 33/36 | 24/36 | 16/36 |

With the explicit instruction, 14 of 36 trials started with the index. The 30 matched correct-answer pairs showed a median change of zero calls compared with search. I would keep search and reads as the default on these fixtures.

## Replay offline

Use Python 3.12 on Linux. Replay and the unit tests need only the standard library. Run these commands in the project root.

```sh
python3 -m unittest -v
python3 trial.py replay
```

Replay checks fixture and runner hashes, execution order, raw actions, accepted calls, returned evidence, recorded token counts and grades. It regenerates `study/results.json` and `study/report.html`. Both files are deterministic for this capture. The three human-readable trace notes are keyed to the recorded batch digest. A fresh batch gets its own aggregates without those conclusions.

The optional offline browser test uses Node 24 and Playwright 1.63 with Chromium. From a directory where those are available, run `node checks/offline.mjs`. It exercises four widths, the three comparison presets, score filters, source viewer, file download and network isolation.

## Run a new batch

Live capture requires a running local Ollama service at `127.0.0.1:11434` with the exact model digest in `study/manifest.json`. The runner does not fetch weights. The original capture used Ollama 0.21.1, Qwen 3.5 9B Q4_K_M and an RTX 5080. Use a new directory to protect the original data.

```sh
python3 trial.py pilot --dir runs/second
# Inspect the nine records and budget before continuing
python3 trial.py continue --dir runs/second
python3 trial.py replay --dir runs/second
```

Each invocation of `continue` checks the saved prefix and resumes at the next record. A change in the frozen runner, questions, source trees, model digest, options or schedule stops the run. The total allowance conservatively includes the earlier interface checks. A fresh model run can produce different outputs and timings. Replay is the reproducible path.

## How a trial works

1. Select a question, paired seed and shuffled condition. Start a new conversation. Only the question and names of the fixture files enter the user message.
2. Accept JSON requests for literal search, full-file reads, or exact Python symbol definitions in indexed conditions. Read from an in-memory fixture map. Model text never enters a shell or an unrestricted file path.
3. Give the model numbered lines and the number of calls left. After five calls the next response must be an answer. Count a further tool request as an error.
4. Compare the exact value and required lines with `questions.json`. Report correctness, citation accuracy and their intersection. Pair by question and seed before computing effort deltas.

The two synthetic fixture trees include intentionally unresolved functions and repeated constant names. Their numbered lines are evidence. Keep their content stable. The raw append-only records are in `study/runs.jsonl`, with nine pilot records followed by 99 continuations. Both earlier protocol checks remain available in `protocol-check/` and `protocol-check-2/`. All material is synthetic. This recorded study runs locally. The published CLI can also analyze other sessions and scored trials.
