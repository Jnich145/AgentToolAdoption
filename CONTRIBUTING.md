# Contributing

A useful issue includes the Python version, CLI version, expected counts and the smallest **synthetic** JSONL that reproduces the problem. Replace all identifiers with invented values. Leave private sessions, screenshots of work data and raw API responses off the issue tracker.

Run the standard library tests from the checkout on Python 3.11 or later.

```bash
python3 -m unittest discover
python3 trial.py replay
git diff --exit-code -- study/
```

Replay uses the captured synthetic traces. It needs no model. Preserve the frozen study, fixture line numbers and evidence when changing the CLI. If a new evaluation needs a different task or scoring rule, give it its own version and new outputs. The package examples must round-trip through `checks/derive.py`.

Check formatting and types using the versions in [CI](.github/workflows/verify.yml). Use a dedicated virtual environment.

```bash
python3 -m pip install ruff==0.17.8 mypy==1.20.2
ruff check .
ruff format --check .
mypy --strict tool_adoption
```

For changes affecting either HTML report, run the browser suites with Node 24. Installation needs the network. The tests themselves keep their pages offline.

```bash
npm install --no-save --no-package-lock --ignore-scripts playwright@1.63.0
./node_modules/.bin/playwright install chromium
node checks/offline.mjs
node checks/reports.mjs
```

For an importer change, include a redacted synthetic fixture, expected counts, an ambiguous or malformed input test and an assertion that sensitive content never reaches a report. For a comparison change, cover a pass, a rejected policy and a bad input. Keep the CLI usable without runtime dependencies. Contributions are distributed under the [MIT license](LICENSE).
