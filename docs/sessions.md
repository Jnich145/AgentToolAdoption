# Reading local agent sessions

Start with `tool-adoption scan --demo`. Use `tool-adoption scan --help` to list options. Only `--recent` searches a configured folder. With explicit paths, files appear in argument order. No session files are edited. No network service is started.

## Select the right input

| Source | Accepted records | How to select |
| --- | --- | --- |
| Codex CLI rollout | `response_item` function and custom calls and outputs, plus local shell calls | `--agent codex --recent 5` or explicit rollout files |
| Codex non-interactive JSON | `item.started` and `item.completed` for commands, MCP calls, file changes, web searches and collaboration items | Supply an existing JSONL file explicitly |
| Claude Code | Top-level `assistant` message blocks with `tool_use` and `user` blocks with `tool_result` | `--agent claude --recent 5` or explicit transcripts |

Codex defaults to `$CODEX_HOME/sessions` or `~/.codex/sessions`. Claude Code defaults to `$CLAUDE_CONFIG_DIR/projects` or `~/.claude/projects`. Choose `--root PATH` to override the sessions or projects root. Recent files are selected by modification time, newest first, up to 1,000 files per invocation. The loader processes one JSONL record at a time with a 32 MiB line limit and retains compact call metadata for the report. Use explicit files when you need to tie a session number to a particular path.

Each input represents one top-level session. The importer excludes legacy Claude `agent-*.jsonl` files from discovery and skips sidechain records. Metadata-only files found by `--recent` are counted as skipped. Unsupported tool variants are outside the coverage of this importer. New client versions may introduce different formats. These adapters handle the fixtures in [the examples folder](../tool_adoption/examples/). They do not claim to recover every possible model-side operation.

Implementation references include [Codex response items](https://github.com/openai/codex/blob/main/codex-rs/protocol/src/models.rs), [Claude Code transcript locations](https://code.claude.com/docs/en/hooks) and [Claude tool results](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls).

## What counts

- One call ID counts once per file. Result order does not matter. A second call with the same ID and a different tool is rejected. Copied sessions with the same supplied session identifier are rejected. Missing session IDs limit copy detection to file identity.
- A session counts for a tool once, regardless of call frequency. First-use counts the first recorded invocation in the file. Parallel calls use recorded order. “Again” counts adjacent invocations of the same tool when the preceding one reported an error. Arguments are never compared.
- **Reported OK** and **error** reflect recognized signals such as a Claude tool result flag, an exit code or a Codex wrapper status. A successful wrapper can contain a failing inner command. Plain text with no recognized envelope remains unknown. The importer does not grade result content. Missing means the call had no matching result. Unmatched results have no corresponding call. Conflicts are counted separately.
- `--available Read` asserts availability in every selected session. `--available claude=Read` limits the denominator to Claude sessions. You can also scope declarations to `codex` and `codex-exec`. The fraction counts sessions where the tool was observed within the declared scope divided by sessions in scope. Unspecified or zero exposure has no fraction. A name that looks similar to another is still a different tool.
- `--group-shell` intentionally combines Bash, exec_command, shell, shell_command, command_execution and local_shell as `shell`. Only enable it when those names have that meaning in your data.
- `--allow-partial` tolerates a malformed final fragment that lacks a trailing newline. A bad complete line or an invalid earlier line is an error. Each tolerated fragment is counted. This option is unavailable for scored CI data.

## Privacy boundary

Run against trusted local files. The scanner reads JSON to find structural metadata and recognized status signals. Local data is never submitted to a model. The output stores session ordinals, agent format, tool identifiers, sequence order, status and aggregate counts. Paths, argument strings, transcripts and raw outputs stay out of the report. Unsupported names receive opaque labels. Reports use local HTML and JavaScript and contain their data inline.

`--mask` assigns fresh, random aliases to tool and case labels within one report. This is pseudonymization. Patterns, counts, formats, metrics and seed numbers may still identify workloads. Do not publish an internal report without reviewing it. A masked report is unsuitable as a persistent join key. Keep private input files outside your checkout and use a private output directory. Include only minimal synthetic examples in issues.
