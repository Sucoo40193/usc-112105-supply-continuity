import unittest
from datetime import date

from supply.ledger import (
    build_batches,
    build_ledger,
    resolve_code,
    stack_batches,
)
from supply.util import add_days, each_day, parse

CODES = [
    {"code": "code-a", "item": "supply-A", "from_on": "2026-01-01", "until_on": None},
    {"code": "old-b", "item": "supply-B", "from_on": "2026-01-01", "until_on": "2026-06-25"},
    {"code": "new-b", "item": "supply-B", "from_on": "2026-06-25", "until_on": None},
]


def make_auth(**overrides):
    auth = {
        "authorization": "a1",
        "household": "h1",
        "item": "supply-A",
        "start": "2026-06-01",
        "stop": "2026-08-10",
        "carry_days": 7,
        "pause_start": None,
        "pause_stop": None,
        "contact": "flex",
        "preferred": "east",
    }
    auth.update(overrides)
    return auth


def issued(movement, auth, code, on, days, received=None):
    return {
        "movement": movement,
        "authorization": auth,
        "approved_code": code,
        "pharmacy": "east",
        "kind": "issued",
        "happened_on": on,
        "received_on": received or on,
        "days": days,
        "target": None,
    }


def returned(movement, auth, on, days, target, received=None):
    return {
        "movement": movement,
        "authorization": auth,
        "approved_code": "code-a",
        "pharmacy": "east",
        "kind": "returned",
        "happened_on": on,
        "received_on": received or on,
        "days": days,
        "target": target,
    }


def tables(movements=(), receipts=(), observability=()):
    return {
        "authorizations": [],
        "movements": list(movements),
        "outside": list(receipts),
        "observability": list(observability),
        "codes": CODES,
        "contact_changes": [],
        "slots": [],
        "supplier_followups": [],
        "risk_windows": [],
        "prior_reservations": [],
    }


class ResolveCodeTests(unittest.TestCase):
    def test_maps_code_valid_on_dispense_day(self):
        self.assertEqual(resolve_code(CODES, "old-b", date(2026, 6, 24)), "supply-B")
        self.assertEqual(resolve_code(CODES, "new-b", date(2026, 6, 25)), "supply-B")

    def test_renamed_old_code_not_valid_after_cutover(self):
        # 旧包装识别码不能自动抵销新规格的缺口
        self.assertIsNone(resolve_code(CODES, "old-b", date(2026, 6, 25)))
        self.assertIsNone(resolve_code(CODES, "old-b", date(2026, 7, 1)))

    def test_open_ended_mapping(self):
        self.assertEqual(resolve_code(CODES, "code-a", date(2027, 1, 1)), "supply-A")

    def test_unknown_code(self):
        self.assertIsNone(resolve_code(CODES, "nope", date(2026, 6, 1)))


class BuildBatchesTests(unittest.TestCase):
    def test_return_truncates_target_batch(self):
        movements = [
            issued("m1", "a1", "code-a", "2026-06-03", 9),
            returned("m2", "a1", "2026-06-05", 4, "m1"),
        ]
        batches, warnings = build_batches("a1", "supply-A", movements, CODES, date(2026, 7, 1))
        self.assertEqual(warnings, [])
        self.assertEqual(batches[0]["effective_days"], 5)
        self.assertEqual(batches[0]["returns"], ["m2"])

    def test_return_with_unknown_target_warns(self):
        movements = [returned("m2", "a1", "2026-06-05", 4, "missing")]
        _, warnings = build_batches("a1", "supply-A", movements, CODES, date(2026, 7, 1))
        self.assertEqual([w["reason"] for w in warnings], ["unknown_target"])

    def test_unrecognized_code_excluded_with_warning(self):
        movements = [issued("m1", "a1", "old-b", "2026-06-30", 9)]
        batches, warnings = build_batches("a1", "supply-B", movements, CODES, date(2026, 7, 1))
        self.assertEqual(batches, [])
        self.assertEqual([w["reason"] for w in warnings], ["unrecognized_code"])

    def test_item_mismatch_excluded(self):
        movements = [issued("m1", "a1", "code-a", "2026-06-03", 9)]
        batches, warnings = build_batches("a1", "supply-B", movements, CODES, date(2026, 7, 1))
        self.assertEqual(batches, [])
        self.assertEqual([w["reason"] for w in warnings], ["item_mismatch"])

    def test_movement_received_after_known_at_is_invisible(self):
        movements = [issued("m1", "a1", "code-a", "2026-06-03", 9, received="2026-06-10")]
        batches, _ = build_batches("a1", "supply-A", movements, CODES, date(2026, 6, 5))
        self.assertEqual(batches, [])

    def test_return_exceeding_issue_clamped_with_warning(self):
        movements = [
            issued("m1", "a1", "code-a", "2026-06-03", 3),
            returned("m2", "a1", "2026-06-04", 5, "m1"),
        ]
        batches, warnings = build_batches("a1", "supply-A", movements, CODES, date(2026, 7, 1))
        self.assertEqual(batches[0]["effective_days"], 0)
        self.assertEqual([w["reason"] for w in warnings], ["return_exceeds_issue"])


class StackBatchesTests(unittest.TestCase):
    def batch(self, start, days, returned=0):
        return {
            "movement": f"m-{start}",
            "start": parse(start),
            "days": days,
            "returned_days": returned,
            "returns": [],
            "effective_days": days - returned,
        }

    def test_disjoint_batches_plain_union(self):
        intervals = stack_batches([self.batch("2026-06-01", 5), self.batch("2026-06-10", 5)], 7)
        self.assertEqual(
            intervals,
            [(date(2026, 6, 1), date(2026, 6, 6)), (date(2026, 6, 10), date(2026, 6, 15))],
        )

    def test_overlap_carries_up_to_limit(self):
        intervals = stack_batches([self.batch("2026-06-01", 10), self.batch("2026-06-08", 10)], 7)
        # 余量 3 天全部结转：06-08 + 10 + 3
        self.assertEqual(intervals, [(date(2026, 6, 1), date(2026, 6, 21))])

    def test_surplus_beyond_carry_limit_not_carried(self):
        intervals = stack_batches([self.batch("2026-06-01", 20), self.batch("2026-06-10", 5)], 3)
        # 余量 9 天，只允许结转 3 天：06-10 + 5 + 3
        self.assertEqual(intervals, [(date(2026, 6, 1), date(2026, 6, 18))])

    def test_no_double_counting_of_same_day(self):
        intervals = stack_batches([self.batch("2026-06-01", 10), self.batch("2026-06-05", 10)], 7)
        days = set()
        for start, stop in intervals:
            for day in each_day(start, stop):
                self.assertNotIn(day, days)
                days.add(day)

    def test_zero_effective_batch_skipped(self):
        intervals = stack_batches(
            [self.batch("2026-06-01", 5, returned=5), self.batch("2026-06-10", 4)], 7
        )
        self.assertEqual(intervals, [(date(2026, 6, 10), date(2026, 6, 14))])


class BuildLedgerTests(unittest.TestCase):
    def test_pause_days_not_responsibility(self):
        auth = make_auth(pause_start="2026-06-10", pause_stop="2026-06-12")
        ledger = build_ledger(auth, tables(), date(2026, 7, 1))
        self.assertEqual(ledger["days"][date(2026, 6, 10)], "pause")
        self.assertEqual(ledger["days"][date(2026, 6, 11)], "pause")
        self.assertEqual(ledger["days"][date(2026, 6, 12)], "unknown")

    def test_receipt_categories_and_knowledge_cutoff(self):
        receipts = [
            {"receipt": "r1", "authorization": "a1", "item": "supply-A",
             "start": "2026-06-05", "stop": "2026-06-08", "seen_on": "2026-06-09", "state": "confirmed"},
            {"receipt": "r2", "authorization": "a1", "item": "supply-A",
             "start": "2026-06-10", "stop": "2026-06-12", "seen_on": "2026-06-20", "state": "reported"},
        ]
        ledger = build_ledger(make_auth(), tables(receipts=receipts), date(2026, 6, 15))
        self.assertEqual(ledger["days"][date(2026, 6, 5)], "external_confirmed")
        # r2 在知识截止后才进入联盟，不能补进过去的台账
        self.assertEqual(ledger["days"][date(2026, 6, 10)], "unknown")
        later = build_ledger(make_auth(), tables(receipts=receipts), date(2026, 6, 21))
        self.assertEqual(later["days"][date(2026, 6, 10)], "external_reported")

    def test_receipt_clipped_to_authorization_window(self):
        receipts = [
            {"receipt": "r1", "authorization": "a1", "item": "supply-A",
             "start": "2026-05-01", "stop": "2026-06-05", "seen_on": "2026-06-05", "state": "confirmed"},
        ]
        ledger = build_ledger(make_auth(), tables(receipts=receipts), date(2026, 7, 1))
        self.assertEqual(ledger["external_confirmed"], [(date(2026, 6, 1), date(2026, 6, 5))])

    def test_proven_beats_external_on_same_day(self):
        movements = [issued("m1", "a1", "code-a", "2026-06-03", 5)]
        receipts = [
            {"receipt": "r1", "authorization": "a1", "item": "supply-A",
             "start": "2026-06-03", "stop": "2026-06-06", "seen_on": "2026-06-05", "state": "confirmed"},
        ]
        ledger = build_ledger(make_auth(), tables(movements, receipts), date(2026, 7, 1))
        self.assertEqual(ledger["days"][date(2026, 6, 3)], "proven")


class IndependentSimulationTests(unittest.TestCase):
    """用逐日库存模拟独立复核全部真实授权的结转结果。"""

    def simulate(self, auth, batches):
        issues = {}
        for batch in batches:
            if batch["effective_days"] > 0:
                issues.setdefault(batch["start"], []).append(batch["effective_days"])
        carry = auth["carry_days"]
        start, stop = parse(auth["start"]), parse(auth["stop"])
        stock = 0
        covered = set()
        day = min([start, *issues.keys()])
        while day < stop:
            for eff in issues.pop(day, []):
                stock = min(stock, carry) + eff if stock > 0 else eff
            if day >= start and stock > 0:
                covered.add(day)
            stock = max(0, stock - 1)
            day = add_days(day, 1)
        return covered

    def test_real_data_matches_day_by_day_simulation(self):
        from pathlib import Path

        from inspect_inputs import read_tables

        tables_ = read_tables(Path("data"))
        for known_at_text in ("2026-06-15", "2026-06-22", "2026-06-29", "2026-07-13"):
            known_at = parse(known_at_text)
            for auth in tables_["authorizations"]:
                with self.subTest(known_at=known_at_text, auth=auth["authorization"]):
                    ledger = build_ledger(auth, tables_, known_at)
                    expected = self.simulate(auth, ledger["batches"])
                    actual = set()
                    for start, stop in ledger["proven"]:
                        actual.update(each_day(start, stop))
                    self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
