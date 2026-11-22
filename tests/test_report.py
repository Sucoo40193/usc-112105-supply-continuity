import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from inspect_inputs import read_tables
from supply.report import load_report, run_week, save_report


def run_cli(*args, runs=None):
    command = [sys.executable, "-m", "supply", "--data", "data"]
    if runs is not None:
        command += ["--runs", str(runs)]
    command += list(args)
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True)


class WeeklyRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = read_tables(ROOT / "data")
        cls.report = run_week(cls.tables)

    def test_reservations_never_exceed_slots(self):
        used = Counter(
            (r["pharmacy"], r["item"]) for r in self.report["reservations"]
        )
        capacity = {
            (row["pharmacy"], row["item"]): row["slots"]
            for row in self.tables["slots"]
            if row["week"] == self.report["week"]
        }
        for key, count in used.items():
            self.assertLessEqual(count, capacity[key])
        self.assertEqual(sum(used.values()), 10)

    def test_every_candidate_served_or_explained(self):
        served = {r["authorization"] for r in self.report["reservations"]}
        gaps = {g["authorization"] for g in self.report["unservable_gaps"]}
        self.assertEqual(len(served & gaps), 0)
        self.assertEqual(len(served) + len(gaps), 35)

    def test_unique_slot_protection_on_real_data(self):
        # a25 只能去 west；flex 的 a33 被改签到 east，把 west 留给 a25
        assignment = {r["authorization"]: r["pharmacy"] for r in self.report["reservations"]}
        self.assertEqual(assignment["a25"], "west")
        self.assertEqual(assignment["a33"], "east")
        self.assertEqual(assignment["a26"], "east")
        self.assertEqual(assignment["a16"], "west")

    def test_contact_changes_shape_assignments(self):
        # a09/a27 变更后只能去 east，a18 只能去 west，均未抢到名额
        gaps = {g["authorization"]: g for g in self.report["unservable_gaps"]}
        self.assertEqual(gaps["a09"]["scope"], ["east"])
        self.assertEqual(gaps["a27"]["scope"], ["east"])
        self.assertEqual(gaps["a18"]["scope"], ["west"])

    def test_adjustments_of_prior_reservations(self):
        decisions = {d["reservation"]: d["decision"] for d in self.report["adjustments"]}
        self.assertEqual(decisions, {
            "r1": "cancel",            # h00 联络范围改为 west，原 east 保留必须取消
            "r2": "recount_as_supply",  # 已领用，只能作为实际供应重新计入
            "r3": "cancel",            # h15 联络范围改为 east，原 west 保留必须取消
            "r4": "released",
        })

    def test_evaluation_covers_finished_windows(self):
        weeks = [e["window"] for e in self.report["evaluation"]]
        self.assertEqual(weeks, ["h1", "h2", "h3"])
        for entry in self.report["evaluation"]:
            self.assertIn("evidence_deadline", entry)
            self.assertIn("all", entry["groups"])

    def test_verification_queue_empty_but_present(self):
        self.assertEqual(self.report["verification_queue"], [])

    def test_report_is_deterministic(self):
        again = run_week(self.tables)
        self.assertEqual(again, self.report)


class CliTests(unittest.TestCase):
    def test_run_then_query(self):
        with tempfile.TemporaryDirectory() as temp:
            runs = Path(temp)
            result = run_cli("run", runs=runs)
            self.assertEqual(result.returncode, 0, result.stderr)
            summary = json.loads(result.stdout)
            week = summary["week"]
            self.assertTrue((runs / f"{week}.json").exists())

            for command in ("list", "gaps", "queue", "adjustments"):
                with self.subTest(command=command):
                    result = run_cli(command, "--week", week, runs=runs)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIsInstance(json.loads(result.stdout), list)

            result = run_cli("history", runs=runs)
            self.assertEqual(result.returncode, 0, result.stderr)
            history = json.loads(result.stdout)
            self.assertEqual(len(history["prior_arrangements"]), 4)
            self.assertIn(week, history["stored_runs"])

            result = run_cli("explain", "--authorization", "a03", runs=runs)
            self.assertEqual(result.returncode, 0, result.stderr)
            explained = json.loads(result.stdout)
            self.assertEqual(explained["assessment"]["level"], "interruption")
            self.assertIn("d3-21r", [r for b in explained["batches"] for r in b["returns"]])

    def test_evaluate_command(self):
        result = run_cli("evaluate")
        self.assertEqual(result.returncode, 0, result.stderr)
        evaluations = json.loads(result.stdout)
        self.assertEqual([e["window"] for e in evaluations], ["h1", "h2", "h3"])

    def test_missing_week_report_is_error(self):
        with tempfile.TemporaryDirectory() as temp:
            result = run_cli("list", "--week", "2026-07-13", runs=Path(temp))
            self.assertEqual(result.returncode, 2)
            self.assertIn("run", result.stderr)

    def test_unknown_authorization_is_error(self):
        result = run_cli("explain", "--authorization", "nope")
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
