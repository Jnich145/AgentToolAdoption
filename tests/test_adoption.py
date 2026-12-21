import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from checks.derive import derive
from tool_adoption import compare, record, scan
from tool_adoption.cli import EXAMPLES, main
from tool_adoption.common import InputError
from tool_adoption.pairs import load, normalize
from tool_adoption.sessions import recent


def row(task="case", passed=True, **kwargs):
    return {"case": task, "passed": passed, "seed": 1, "tools": ["search"], **kwargs}


def call(uid="1", name="read", **kwargs):
    return {
        "type": "response_item",
        "payload": {"type": "function_call", "call_id": uid, "name": name, **kwargs},
    }


def result(uid="1", body="unspecified status"):
    return {
        "type": "response_item",
        "payload": {"type": "function_call_output", "call_id": uid, "output": body},
    }


def invoke(*args):
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = main([str(x) for x in args])
    return code, stdout.getvalue(), stderr.getvalue()


class Files(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def log(self, *events, name="file.jsonl"):
        f = self.root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("".join(json.dumps(e) + "\n" for e in events))
        return f


class NativeFiles(Files):
    def test_claude_parallel_and_repeat(self):
        r = scan([EXAMPLES / "claude.jsonl"], available=["Read", "Edit"])
        self.assertEqual((r["calls"], r["errors"], r["missing"]), (3, 1, 0))
        self.assertEqual(
            r["details"][0]["sequence"],
            [
                ["Read", "ok"],
                ["mcp__docs__search", "error"],
                ["mcp__docs__search", "ok"],
            ],
        )
        self.assertEqual(r["tools"][0]["adjacent"], 1)
        self.assertEqual(r["unused"], ["Edit"])

    def test_codex_native(self):
        r = scan([EXAMPLES / "codex.jsonl"])
        self.assertEqual(
            (r["calls"], r["errors"], r["missing"], r["unknown"]), (3, 0, 1, 0)
        )
        self.assertEqual(r["tools"][0]["first"], 1)

    def test_exec_pairs_lifecycle_once(self):
        r = scan([EXAMPLES / "exec.jsonl"])
        self.assertEqual((r["calls"], r["errors"], r["duplicates"]), (3, 1, 0))
        self.assertEqual(r["tools"][0]["adjacent"], 1)

    def test_out_of_order_and_duplicates(self):
        f = self.log(result(), call(), call(), result(), result("2"), result(None))
        r = scan([f])
        self.assertEqual(
            (r["calls"], r["unknown"], r["duplicates"], r["unmatched"]), (1, 1, 2, 2)
        )

    def test_conflicting_outcomes(self):
        r = scan(
            [
                self.log(
                    call(), result(body={"exit_code": 0}), result(body={"exit_code": 2})
                )
            ]
        )
        self.assertEqual((r["unknown"], r["conflicts"]), (1, 1))

    def test_distinguish_status_from_stdout(self):
        cases = [
            ("Output:\nExit code: 0", "unknown"),
            ({"metadata": {"exit_code": 3}}, "error"),
            ("Exit code: 0\nOutput:\nExit code: 1", "ok"),
            ([{"text": "Script failed\nElapsed 1s\nOutput:\n"}], "error"),
            ({"isError": True}, "error"),
            ([{"text": "Wall time: 1 second\nOutput:\nhello"}], "unknown"),
        ]
        for value, expected in cases:
            r = scan([self.log(call(), result(body=value))])
            self.assertEqual(r["details"][0]["sequence"][0][1], expected)

    def test_side_events_are_not_invocations(self):
        r = scan(
            [
                self.log(
                    {"type": "session_meta", "payload": {"id": "Z"}},
                    {
                        "type": "event_msg",
                        "payload": {"type": "exec_command_end", "call_id": "A"},
                    },
                    {"type": "response_item", "payload": {"type": "web_search_call"}},
                )
            ]
        )
        self.assertEqual((r["calls"], r["unsupported"]), (0, 1))

    def test_unrecognized_mixed_and_duplicate_files(self):
        a = self.log(call())
        self.assertRaises(InputError, scan, [a, a])
        self.assertRaises(InputError, scan, [self.log({"type": "other"})])
        self.assertRaises(
            InputError, scan, [self.log(call(), {"type": "assistant", "message": {}})]
        )
        self.assertRaises(InputError, scan, [self.log(call(), call(name="edit"))])
        self.assertRaises(InputError, scan, [self.log(call(uid=None))])

    def test_same_id_different_files(self):
        meta = {"type": "session_meta", "payload": {"id": "same-session"}}
        self.assertRaises(
            InputError,
            scan,
            [self.log(meta, call()), self.log(meta, call(), name="other")],
        )

    def test_line_limits_and_bad_lines(self):
        f = self.log(call())
        with patch("tool_adoption.common.MAX_LINE", 5):
            self.assertRaises(InputError, scan, [f])
        f.write_bytes(b'{"type":"assistant"}\n\xffsecret')
        code, out, err = invoke("scan", f)
        self.assertEqual((code, out), (2, ""))
        self.assertNotIn("secret", err)
        self.assertIn("line 2", err)

    def test_selection_by_mtime(self):
        first = self.log(call(), name="2026/rollout-older.jsonl")
        last = self.log(call(), name="2026/rollout-newer.jsonl")
        os.utime(first, (10, 10))
        self.log(call(), name="other/other.jsonl")
        self.assertEqual(recent("codex", 1, self.root), [last])
        self.assertEqual(
            invoke("scan", "--agent", "codex", "--root", self.root, "--recent", 2)[0], 0
        )
        self.assertEqual(invoke("scan", "--recent", 2)[0], 2)
        self.assertEqual(
            invoke("scan", "--demo", "--recent", 2, "--agent", "claude")[0], 2
        )

    def test_symlink(self):
        f = self.log(call(), name="root/real.jsonl")
        other = self.root / "root/rollout-link.jsonl"
        other.symlink_to(f)
        self.assertEqual(recent("codex", 10, self.root), [])
        self.assertRaises(InputError, scan, [other])

    def test_mask_private_fields(self):
        v = "sensitive-canary"
        f = self.log(call(v, v, arguments=v), result(v, body=v), name=v)
        target = self.root / "out"
        code, out, err = invoke("scan", f, "--mask", "--available", v, "--out", target)
        self.assertEqual(code, 0)
        for value in [out, err, *(p.read_text() for p in target.iterdir())]:
            self.assertNotIn(v, value)
            self.assertNotIn(str(self.root), value)
        self.assertIn("tool-1", out)

    def test_unmasked_writes_only_allowed_metadata(self):
        f = self.log(
            call("secret-a", name="good", arguments="secret-b"),
            result("secret-a", body="secret-c"),
        )
        r = json.dumps(scan([f]))
        self.assertNotIn("secret", r)
        self.assertIn("good", r)

    def test_malformed_names_are_never_rendered(self):
        f = self.log(call(name="</script><script>alert(1)</script>"))
        self.assertTrue(scan([f])["tools"][0]["name"].startswith("unlabeled-"))
        self.assertEqual(invoke("scan", f, "--available", "</script>")[0], 2)

    def test_scope_for_mixed_agents(self):
        r = scan(
            [
                EXAMPLES / "claude.jsonl",
                EXAMPLES / "codex.jsonl",
                EXAMPLES / "exec.jsonl",
            ],
            available=[
                "claude=Read",
                "codex=Read",
                "claude=Edit",
                "codex-exec=Missing",
            ],
            group_shell=True,
        )
        by_name = {t["name"]: t for t in r["tools"]}
        self.assertEqual(
            (by_name["Read"]["adopted"], by_name["Read"]["eligible"]), (1, 2)
        )
        self.assertEqual(by_name["Edit"]["eligible"], 1)
        self.assertEqual(set(r["unused"]), {"Missing", "Edit"})
        self.assertEqual(by_name["shell"]["calls"], 4)
        self.assertRaises(
            InputError, scan, [EXAMPLES / "claude.jsonl"], available=["other=Edit"]
        )

    def test_json_encoded_codex_result(self):
        f = self.log(
            call(),
            result(
                body=json.dumps(
                    {"metadata": {"exit_code": 12}, "output": "not displayed"}
                )
            ),
        )
        self.assertEqual(scan([f])["errors"], 1)

    def test_partial_requires_opt_in_and_only_unterminated_tail(self):
        f = self.log(call())
        good = f.read_bytes()
        f.write_bytes(good + b'{"type":')
        self.assertRaises(InputError, scan, [f])
        self.assertEqual(scan([f], allow_partial=True)["truncated"], 1)
        f.write_bytes(good + b'{"type":\n' + good)
        self.assertRaises(InputError, scan, [f], allow_partial=True)

    def test_legacy_sidechain_and_metadata(self):
        side = {
            "isSidechain": True,
            "type": "assistant",
            "message": {"content": [{"type": "tool_use", "id": "a", "name": "Edit"}]},
        }
        self.log(side, name="proj/agent-child.jsonl")
        self.log({"type": "summary"}, name="proj/metadata.jsonl")
        self.log(
            side,
            {"type": "user", "message": {"content": "no tools"}},
            name="proj/main.jsonl",
        )
        files = recent("claude", 4, self.root)
        self.assertEqual(len(files), 2)
        result = scan(files, skip_empty=True)
        self.assertEqual(
            (
                result["calls"],
                result["sessions"],
                result["sidechain"],
                result["skipped_files"],
            ),
            (0, 1, 1, 1),
        )

    def test_long_mcp_names_keep_distinct_identities(self):
        f = self.log(
            call("a", "mcp__" + "x" * 190),
            call("b", "mcp__" + "y" * 190),
            call("c", "invalid name"),
            call("d", "another invalid name"),
        )
        self.assertEqual(len(scan([f])["tools"]), 4)


class Comparisons(Files):
    def test_no_cross_pair_credit(self):
        d = compare(
            [row("a"), row("b", False)], [row("b"), row("a", False)], max_regressions=0
        )
        self.assertEqual(
            d["outcomes"], {"regression": 1, "gain": 1, "both_fail": 0, "both_pass": 0}
        )
        self.assertEqual(d["verdict"], "fail")

    def test_no_silent_drops(self):
        for left, right in [
            ([], []),
            ([row()], [row(seed=6)]),
            ([row()], [row("a")]),
            ([row(), row()], [row()]),
        ]:
            self.assertRaises(InputError, compare, left, right)

    def test_fails_closed_when_measurement_missing(self):
        self.assertEqual(
            compare([row()], [row()], max_extra_tokens=3)["verdict"], "fail"
        )
        d = compare(
            [row(tokens=13), row("b")], [row(tokens=10), row("b")], max_extra_tokens=0
        )
        self.assertEqual(d["verdict"], "fail")
        self.assertEqual(d["matched_cost"]["tokens"], {"n": 1, "median": -3})
        self.assertIsNone(d["checks"][0]["actual"])

    def test_only_cost_of_passing_pairs(self):
        a = [row(tokens=5), row("b", tokens=5000)]
        b = [row(tokens=7), row("b", False, tokens=0)]
        d = compare(a, b, max_extra_tokens=1)
        self.assertEqual(d["matched_cost"]["tokens"], {"n": 1, "median": 2})
        self.assertEqual(d["verdict"], "fail")

    def test_abstention_and_error(self):
        r = [
            row("slow", False, status="timeout"),
            row("stopped", False, status="incomplete"),
        ]
        d = compare(r, r, max_errors=0, min_passes=1, max_extra_calls=1)
        self.assertEqual(d["candidate"]["timeouts"], 1)
        self.assertEqual(d["outcomes"]["both_fail"], 2)
        self.assertFalse(any(c["passed"] for c in d["checks"]))

    def test_availability_denominator(self):
        r = [
            row("one", available=["search", "index"]),
            row("two", tools=["index", "index"], available=["index"]),
            row("unknown", tools=["index"]),
        ]
        t = compare(r, r)["candidate"]["tools"][0]
        self.assertEqual(
            (t["name"], t["runs"], t["adopted"], t["eligible"], t["calls"]),
            ("index", 2, 1, 2, 3),
        )

    def test_bad_input(self):
        for x in [
            row(seed=True),
            row(passed="yes"),
            row(tools="tool"),
            row(prompt="no"),
            row(case="bad name"),
            row(available=[]),
            row(tokens=-1),
            row(status="timeout"),
            row(seconds=float("nan")),
            row(seconds=float("inf")),
            row(seed=-1),
            row(tokens=True),
        ]:
            self.assertRaises(InputError, normalize, x)
        self.assertRaises(
            InputError, compare, [row()], [row()], max_extra_tokens=float("nan")
        )

    def test_duplicate_key(self):
        f = self.log()
        f.write_text('{"case":"a","case":"b","passed":true,"tools":[],"seed":0}')
        self.assertEqual(invoke("compare", f, f)[0], 2)

    def test_masked_comparison(self):
        r = [row("private-task", tools=["secret"])]
        data = compare(r, r, mask=True, require_tool="secret")
        self.assertEqual(data["verdict"], "pass")
        self.assertNotIn("private-task", json.dumps(data))
        self.assertNotIn("secret", json.dumps(data))
        self.assertEqual(r[0]["tools"], ["secret"])

    def test_sdk(self):
        stream = io.StringIO()
        record(stream, case="t", seed=2, tools=["read"], passed=True)
        self.assertEqual(
            json.loads(stream.getvalue()), normalize(row("t", seed=2, tools=["read"]))
        )

    def test_portable_demo_matches_study(self):
        derive(EXAMPLES.parents[1], self.root)
        for name in ("search", "first", "optional"):
            self.assertEqual(
                (self.root / (name + ".jsonl")).read_bytes(),
                (EXAMPLES / (name + ".jsonl")).read_bytes(),
            )
        d = compare(
            load(EXAMPLES / "search.jsonl", 1), load(EXAMPLES / "first.jsonl", 2)
        )
        self.assertEqual(
            d["outcomes"], {"regression": 6, "gain": 3, "both_pass": 21, "both_fail": 6}
        )
        self.assertEqual(d["matched_cost"]["tokens"]["median"], -66)

    def test_cli_report_and_failure_modes(self):
        code, out, err = invoke(
            "compare",
            "--demo",
            "--json",
            "--max-regressions",
            "0",
            "--out",
            self.root / "new",
        )
        data = json.loads(out)
        self.assertEqual((code, err, data["verdict"]), (1, "", "fail"))
        self.assertEqual(json.loads((self.root / "new/report.json").read_text()), data)
        self.assertIn("Regression in", (self.root / "new/summary.md").read_text())
        self.assertEqual(invoke("compare", "--demo", "--out", self.root / "new")[0], 2)
        self.assertEqual(
            invoke(
                "compare",
                "--demo",
                "--min-pairs",
                36,
                "--min-passes",
                24,
                "--require-tool",
                "symbol",
                "--max-regressions",
                6,
            )[0],
            0,
        )
        self.assertEqual(invoke("compare", "--demo", "--require-tool", "absent")[0], 1)
        self.assertEqual(invoke("compare", "bad", "path")[0], 2)
        self.assertEqual(invoke("scan")[0], 2)

    def test_init_preserves_files(self):
        new = self.root / "data"
        self.assertEqual(invoke("init", new)[0], 0)
        self.assertEqual(len(list(new.glob("*.jsonl"))), 6)
        self.assertEqual(invoke("init", new)[0], 2)


class FromSession(Files):
    def grade(self, path, outcome, *extra):
        return invoke(
            "record",
            path,
            "--case",
            "task_A",
            "--seed",
            "12",
            "--outcome",
            outcome,
            *extra,
        )

    def test_complete_session_to_matched_trials(self):
        for side, grade in (("baseline", "pass"), ("candidate", "fail")):
            code, row, err = self.grade(
                EXAMPLES / "exec.jsonl", grade, "--seconds", "0.25", "--tokens", "140"
            )
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(row.count("\n"), 1)
            (self.root / side).write_text(row)
        results = compare(
            load(self.root / "baseline", 1),
            load(self.root / "candidate", 2),
            max_regressions=0,
        )
        self.assertEqual(
            (results["verdict"], results["outcomes"]["regression"]), ("fail", 1)
        )
        trial = results["pairs"][0]["baseline"]
        self.assertEqual(
            trial["tools"],
            ["command_execution", "command_execution", "mcp__docs__search"],
        )
        self.assertEqual((trial["tokens"], trial["seconds"]), (140, 0.25))

    def test_partial_cannot_be_silently_scored(self):
        for outcome in ("pass", "fail"):
            self.assertEqual(self.grade(EXAMPLES / "codex.jsonl", outcome)[:2], (2, ""))
        for outcome in ("incomplete", "timeout", "error"):
            code, row, _ = self.grade(EXAMPLES / "codex.jsonl", outcome)
            self.assertEqual(
                (code, json.loads(row)["passed"], json.loads(row)["status"]),
                (0, False, outcome),
            )

    def test_inventory_must_be_complete_if_supplied(self):
        path = EXAMPLES / "claude.jsonl"
        self.assertEqual(self.grade(path, "pass", "--available", "Read")[:2], (2, ""))
        code, row, _ = self.grade(
            path, "pass", "--available", "Read", "--available", "mcp__docs__search"
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(row)["available"], ["Read", "mcp__docs__search"])

    def test_row_excludes_sensitive_input(self):
        path = self.log(
            call(arguments="PRIVATE"), result(body="PRIVATE"), name="PRIVATE.jsonl"
        )
        code, row, err = self.grade(path, "pass")
        self.assertEqual(code, 0)
        self.assertNotIn("PRIVATE", row + err)
        self.assertNotIn("available", json.loads(row))
        self.assertEqual(self.grade(path, "fail", "--tokens", "-1")[:2], (2, ""))

    def test_reject_completed_trials_with_ambiguous_calls(self):
        for events in (
            (result(),),
            (call(), result(body="Exit code: 0"), result(body="Exit code: 1")),
            ({"type": "response_item", "payload": {"type": "new_call"}},),
        ):
            with self.subTest(events=events):
                self.assertEqual(self.grade(self.log(*events), "pass")[:2], (2, ""))
