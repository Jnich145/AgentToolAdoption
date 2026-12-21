"""Run with python3 -m unittest. All model traffic is stubbed."""

import copy
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import report
import trial as t


class TestStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dest = t.ROOT / "study"
        cls.rows = t.load_rows(cls.dest)
        cls.data = report.assemble(cls.dest, cls.rows)

    def test_fixed_blocks(self):
        self.assertEqual(
            Counter(q["repo"] for q in t.CASES.values()), {"ferry": 6, "press": 6}
        )
        self.assertEqual(len(t.schedule()), 108)
        for k in range(0, 108, 3):
            block = t.schedule()[k : k + 3]
            self.assertEqual(len({(r["case"], r["seed"]) for r in block}), 1)
            self.assertEqual({r["condition"] for r in block}, set(t.CONDITIONS))
        self.assertEqual(len({(r["case"], r["seed"]) for r in t.schedule()}), 36)

    def test_source_and_keys(self):
        for q in t.CASES.values():
            for ref in q["required"] + q["supporting"]:
                file, number = ref.split(":")
                self.assertTrue(t.FILES[q["repo"]][file][int(number) - 1].strip())
        self.assertIn("schedule.py:6", t.lookup("ferry", "symbol", "hold", "first"))
        self.assertEqual(len(t.lookup("press", "symbol", "SATIN", "optional")), 2)
        self.assertEqual(t.lookup("press", "symbol", "void_run", "first"), {})
        self.assertEqual(t.lookup("press", "symbol", "satin", "first"), {})

    def test_isolation(self):
        for query in (
            "../questions.json",
            "/etc/passwd",
            "board.py",
            "../ferry/board.py",
            "",
        ):
            self.assertFalse(t.lookup("press", "read", query, "search"))
        self.assertFalse(t.lookup("ferry", "symbol", "hold", "search"))
        self.assertFalse(t.lookup("press", "execute", "ink.py", "first"))
        self.assertFalse(t.lookup("press", "search", "[.*]", "first"))
        self.assertIn("stock.py:1", t.lookup("press", "search", "fold", "search"))

    def test_single_instruction_change(self):
        for q in t.CASES.values():
            s, a = t.start_messages(q, "first")
            v, b = t.start_messages(q, "optional")
            self.assertEqual(a, b)
            self.assertEqual(
                v["content"],
                s["content"].replace(" Try symbol as your first action.", ""),
            )
            self.assertEqual(t.schema("first"), t.schema("optional"))
            self.assertEqual(
                t.schema("optional", True)["properties"]["action"]["enum"], ["answer"]
            )
            self.assertNotIn(
                "symbol", t.schema("search")["properties"]["action"]["enum"]
            )

    def test_no_unseen_or_extra_citations(self):
        r = copy.deepcopy(self.rows[0])
        self.assertTrue(t.grade(r)["grounded"])
        r["citations"].append("schedule.py:3")
        self.assertTrue(t.grade(r)["correct"])
        self.assertFalse(t.grade(r)["references"])
        r["trace"] = []
        self.assertFalse(t.grade(r)["grounded"])

    def test_answers_and_citations_separate(self):
        r = copy.deepcopy(self.rows[0])
        r["answer"] = "24"
        self.assertTrue(t.grade(r)["references"])
        self.assertFalse(t.grade(r)["correct"])
        r.update(status="timeout", answer=t.CASES[r["case"]]["answer"])
        self.assertFalse(t.grade(r)["grounded"])
        self.assertFalse(t.grade(r)["correct"])

    def test_protocol_caps(self):
        def invalid(*_, **kwargs):
            return {
                "eval_count": 3,
                "prompt_eval_count": 10,
                "message": {"content": '{"action":"read","value":"board.py"}'},
            }

        job = t.schedule()[0]
        r = t.trial(job, 50000, 3, invalid)
        self.assertEqual((r["calls"], len(r["trace"]), r["status"]), (5, 6, "error"))
        self.assertFalse(r["correct"])
        self.assertNotIn("evidence", r["trace"][-1])
        self.assertEqual(t.trial(job, 20, 3, invalid)["status"], "budget")

    def test_timeouts_count(self):
        def timeout(*_, **kwargs):
            raise TimeoutError

        r = t.trial(t.schedule()[0], 20000, 3, timeout)
        self.assertEqual(r["status"], "timeout")
        self.assertEqual(report.counts([r])["grounded"], 0)
        self.assertEqual(report.counts([r])["n"], 1)

    def test_complete_only(self):
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            report.assemble(self.dest, self.rows[:-1])

    def test_corruption_rejected(self):
        r = copy.deepcopy(self.rows[0])
        r["trace"][-1]["raw"] = '{"action":"answer","value":"none"}'
        with self.assertRaisesRegex(ValueError, "Raw action"):
            report.audit(r)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "manifest.json").write_bytes(
                (self.dest / "manifest.json").read_bytes()
            )
            (p / "runs.jsonl").write_text(json.dumps(self.rows[1]))
            with self.assertRaisesRegex(ValueError, "order"):
                t.load_rows(p)
            r = copy.deepcopy(self.rows[0])
            r["trace"][0]["evidence"] = {"fake.py:1": "fabrication"}
            (p / "runs.jsonl").write_text(json.dumps(r))
            with self.assertRaisesRegex(ValueError, "Evidence"):
                t.load_rows(p)

    def test_recompute_and_failures(self):
        captured = self.data["conditions_summary"]
        self.assertEqual([captured[c]["grounded"] for c in t.CONDITIONS], [27, 18, 24])
        self.assertEqual([captured[c]["used"] for c in t.CONDITIONS], [0, 0, 16])
        self.assertEqual(self.data["overall"]["status"], {"answered": 103, "error": 5})
        self.assertEqual(self.data["including_setup"]["n"], 116)
        self.assertEqual(self.data["including_setup"]["grounded"], 71)
        for r in self.rows:
            if r["status"] == "error":
                self.assertEqual(r["calls"], 5)
                self.assertIn(
                    json.loads(r["trace"][-1]["raw"])["action"], ["read", "search"]
                )

    def test_paired_costs(self):
        for p in self.data["paired"]:
            self.assertEqual(
                sum(p[k] for k in ("both", "baseline_only", "variant_only", "neither")),
                36,
            )
            self.assertEqual(len(p["deltas"]), p["both"])
        a = report.paired(self.rows, "first", "correct")
        b = report.paired(self.rows, "first", "grounded")
        self.assertEqual((a["both"], a["median_delta"]["tokens"]), (30, 16))
        self.assertEqual((b["both"], b["median_delta"]["tokens"]), (21, -66))

    def test_replay_without_inference(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(t, "api", side_effect=AssertionError),
        ):
            p = Path(d)
            (p / "manifest.json").write_bytes(
                (self.dest / "manifest.json").read_bytes()
            )
            snapshot = []
            for _ in range(2):
                report.render(p, self.rows)
                snapshot.append((p / "report.html").read_bytes())
            self.assertEqual(*snapshot)
            self.assertNotIn(b"__STUDY_DATA__", snapshot[0])
            data = json.loads((p / "results.json").read_text())
            self.assertFalse(data["reviewed"])
            self.assertEqual(data["overall"]["grounded"], 69)


if __name__ == "__main__":
    unittest.main()
