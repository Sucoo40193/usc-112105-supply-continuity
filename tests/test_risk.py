import unittest
from datetime import date

from supply.risk import (
    assess_authorization,
    contact_scope,
    evaluate_window,
    observability_windows,
)
from supply.util import parse

CODES = [{"code": "code-a", "item": "supply-A", "from_on": "2026-01-01", "until_on": None}]
PHARMACIES = ["east", "west"]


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


def issued(movement, auth, on, days, received=None):
    return {
        "movement": movement,
        "authorization": auth,
        "approved_code": "code-a",
        "pharmacy": "east",
        "kind": "issued",
        "happened_on": on,
        "received_on": received or on,
        "days": days,
        "target": None,
    }


def receipt(rid, auth, start, stop, seen, state):
    return {
        "receipt": rid,
        "authorization": auth,
        "item": "supply-A",
        "start": start,
        "stop": stop,
        "seen_on": seen,
        "state": state,
    }


def base_tables(**overrides):
    tables = {
        "authorizations": [],
        "movements": [],
        "outside": [],
        "observability": [
            {"record": "o1", "scope": "outside", "start": "2026-06-01", "stop": "2026-06-23", "available": True},
            {"record": "o2", "scope": "outside", "start": "2026-06-23", "stop": "2026-07-05", "available": False},
            {"record": "o3", "scope": "outside", "start": "2026-07-05", "stop": "2026-08-10", "available": True},
        ],
        "codes": CODES,
        "contact_changes": [],
        "slots": [],
        "supplier_followups": [],
        "risk_windows": [],
        "prior_reservations": [],
    }
    tables.update(overrides)
    return tables


class AssessTests(unittest.TestCase):
    def test_uncovered_observable_day_is_interruption(self):
        auth = make_auth()
        tables = base_tables()
        result = assess_authorization(auth, tables, date(2026, 6, 15), date(2026, 6, 15), date(2026, 6, 22))
        self.assertEqual(result["level"], "interruption")
        self.assertEqual(result["gap_days"], 7)
        # 无任何发放记录时，缺口自授权起点延续至今
        self.assertEqual(result["gap_start"], date(2026, 6, 1))

    def test_uncovered_day_during_observability_gap_is_review(self):
        # 联盟外观测中断期间，不能把无记录当作确实中断
        auth = make_auth()
        tables = base_tables()
        result = assess_authorization(auth, tables, date(2026, 6, 24), date(2026, 6, 24), date(2026, 7, 1))
        self.assertEqual(result["level"], "review")
        self.assertEqual(result["interruption_days"], [])
        self.assertEqual(set(result["review_reasons"].values()), {"observability_gap"})

    def test_reported_receipt_only_is_review(self):
        auth = make_auth()
        tables = base_tables(
            outside=[receipt("r1", "a1", "2026-06-15", "2026-06-22", "2026-06-14", "reported")]
        )
        result = assess_authorization(auth, tables, date(2026, 6, 15), date(2026, 6, 15), date(2026, 6, 22))
        self.assertEqual(result["level"], "review")
        self.assertEqual(set(result["review_reasons"].values()), {"reported_receipt"})

    def test_confirmed_receipt_covers(self):
        auth = make_auth()
        tables = base_tables(
            outside=[receipt("r1", "a1", "2026-06-15", "2026-06-22", "2026-06-14", "confirmed")]
        )
        result = assess_authorization(auth, tables, date(2026, 6, 15), date(2026, 6, 15), date(2026, 6, 22))
        self.assertEqual(result["level"], "none")

    def test_future_receipt_does_not_backfill_past_alert(self):
        # 未来收到的回执不能给过去的预警补上已知证据
        auth = make_auth()
        tables = base_tables(
            outside=[receipt("r1", "a1", "2026-06-15", "2026-06-22", "2026-06-20", "confirmed")]
        )
        result = assess_authorization(auth, tables, date(2026, 6, 15), date(2026, 6, 15), date(2026, 6, 22))
        self.assertEqual(result["level"], "interruption")

    def test_pause_days_excluded_from_window(self):
        auth = make_auth(pause_start="2026-06-15", pause_stop="2026-06-22")
        tables = base_tables()
        result = assess_authorization(auth, tables, date(2026, 6, 15), date(2026, 6, 15), date(2026, 6, 22))
        self.assertEqual(result["level"], "none")

    def test_days_outside_authorization_ignored(self):
        auth = make_auth(stop="2026-06-18")
        tables = base_tables()
        result = assess_authorization(auth, tables, date(2026, 6, 15), date(2026, 6, 15), date(2026, 6, 22))
        self.assertEqual(result["gap_days"], 3)

    def test_gap_start_reaches_back_to_run_start(self):
        auth = make_auth()
        tables = base_tables(movements=[issued("m1", "a1", "2026-06-01", 10)])
        result = assess_authorization(auth, tables, date(2026, 6, 15), date(2026, 6, 15), date(2026, 6, 22))
        # 覆盖到 06-11，缺口自 06-11 起延续
        self.assertEqual(result["gap_start"], date(2026, 6, 11))


class ContactScopeTests(unittest.TestCase):
    def test_single_shop_scope(self):
        auth = make_auth(contact="single-shop", preferred="west")
        scope, change = contact_scope(auth, base_tables(), date(2026, 7, 13), date(2026, 7, 13), PHARMACIES)
        self.assertEqual(scope, {"west"})
        self.assertIsNone(change)

    def test_flex_scope(self):
        auth = make_auth(contact="flex")
        scope, _ = contact_scope(auth, base_tables(), date(2026, 7, 13), date(2026, 7, 13), PHARMACIES)
        self.assertEqual(scope, {"east", "west"})

    def test_change_overrides_when_known_and_effective(self):
        auth = make_auth(contact="flex")
        change = {"change": "c1", "household": "h1", "effective": "2026-07-02",
                  "received": "2026-07-04", "permitted": ["west"]}
        tables = base_tables(contact_changes=[change])
        scope, applied = contact_scope(auth, tables, date(2026, 7, 13), date(2026, 7, 13), PHARMACIES)
        self.assertEqual(scope, {"west"})
        self.assertEqual(applied["change"], "c1")

    def test_change_unknown_at_cutoff_not_applied(self):
        auth = make_auth(contact="flex")
        change = {"change": "c1", "household": "h1", "effective": "2026-07-02",
                  "received": "2026-07-04", "permitted": ["west"]}
        tables = base_tables(contact_changes=[change])
        scope, applied = contact_scope(auth, tables, date(2026, 7, 3), date(2026, 7, 3), PHARMACIES)
        self.assertEqual(scope, {"east", "west"})
        self.assertIsNone(applied)

    def test_change_not_yet_effective_not_applied(self):
        auth = make_auth(contact="flex")
        change = {"change": "c1", "household": "h1", "effective": "2026-07-20",
                  "received": "2026-07-04", "permitted": ["west"]}
        tables = base_tables(contact_changes=[change])
        scope, _ = contact_scope(auth, tables, date(2026, 7, 13), date(2026, 7, 13), PHARMACIES)
        self.assertEqual(scope, {"east", "west"})


class EvaluateWindowTests(unittest.TestCase):
    def make_tables(self):
        # a1 覆盖良好，a2 在观测可用期间有确定缺口，a3 只有观测中断期缺口
        movements = [
            issued("m1", "a1", "2026-06-01", 60),
            issued("m2", "a3", "2026-06-01", 22),
        ]
        auths = [
            make_auth(authorization="a1", household="h1", preferred="east"),
            make_auth(authorization="a2", household="h2", preferred="west"),
            make_auth(authorization="a3", household="h3", preferred="west"),
        ]
        followups = [
            {"check": "f1", "week": "2026-06-20", "authorization": "a1",
             "outcome": "interruption", "confirmed_on": "2026-07-01"},
            {"check": "f2", "week": "2026-06-20", "authorization": "a2",
             "outcome": "fulfilled", "confirmed_on": "2026-07-01"},
            {"check": "f3", "week": "2026-06-20", "authorization": "a3",
             "outcome": "unresolved", "confirmed_on": "2026-07-01"},
            {"check": "f4", "week": "2026-06-20", "authorization": "a2",
             "outcome": "interruption", "confirmed_on": "2026-07-20"},  # 超过评价截止
        ]
        return base_tables(authorizations=auths, movements=movements, supplier_followups=followups)

    def window(self):
        return {"window": "h-test", "cutoff": "2026-06-20", "lookahead_days": 7,
                "evidence_deadline": "2026-07-10"}

    def test_confusion_counts_and_deadline(self):
        result = evaluate_window(self.window(), self.make_tables(), PHARMACIES)
        all_groups = result["groups"]["all"]
        # a1 未预警却确认中断 -> 漏报；a2 预警但核对成功 -> 误报；a3 待核对+unresolved -> 未能评价
        self.assertEqual((all_groups["fn"], all_groups["fp"], all_groups["tp"]), (1, 1, 0))
        self.assertEqual(all_groups["unevaluable"], 1)
        # 截止后入库的协查结果不得用于评价
        self.assertEqual(result["excluded_followups"], ["f4"])
        by_auth = {r["authorization"]: r for r in result["records"]}
        self.assertEqual(by_auth["a2"]["outcome"], "fulfilled")

    def test_service_groups_split(self):
        result = evaluate_window(self.window(), self.make_tables(), PHARMACIES)
        self.assertEqual(result["groups"]["east"]["fn"], 1)
        self.assertEqual(result["groups"]["west"]["fp"], 1)
        self.assertEqual(result["groups"]["west"]["unevaluable"], 1)


if __name__ == "__main__":
    unittest.main()
