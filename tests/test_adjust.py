import unittest
from datetime import date

from supply.adjust import adjust_prior_reservations

PHARMACIES = ["east", "west"]


def make_tables():
    return {
        "authorizations": [
            {"authorization": "a-held-ok", "household": "h1", "item": "supply-A",
             "start": "2026-06-01", "stop": "2026-08-10", "carry_days": 7,
             "pause_start": None, "pause_stop": None, "contact": "flex", "preferred": "east"},
            {"authorization": "a-moved", "household": "h2", "item": "supply-A",
             "start": "2026-06-01", "stop": "2026-08-10", "carry_days": 7,
             "pause_start": None, "pause_stop": None, "contact": "single-shop", "preferred": "east"},
            {"authorization": "a-collected", "household": "h3", "item": "supply-A",
             "start": "2026-06-01", "stop": "2026-08-10", "carry_days": 7,
             "pause_start": None, "pause_stop": None, "contact": "flex", "preferred": "east"},
        ],
        "movements": [
            {"movement": "m-collected", "authorization": "a-collected", "approved_code": "code-a",
             "pharmacy": "east", "kind": "issued", "happened_on": "2026-06-30",
             "received_on": "2026-06-30", "days": 9, "target": None},
        ],
        "outside": [],
        "observability": [],
        "codes": [],
        "contact_changes": [
            {"change": "chg", "household": "h2", "effective": "2026-07-02",
             "received": "2026-07-04", "permitted": ["west"]},
        ],
        "slots": [],
        "supplier_followups": [],
        "risk_windows": [],
        "prior_reservations": [
            {"reservation": "r-keep", "week": "2026-06-29", "authorization": "a-held-ok",
             "pharmacy": "east", "state": "held", "movement": None},
            {"reservation": "r-cancel", "week": "2026-06-29", "authorization": "a-moved",
             "pharmacy": "east", "state": "held", "movement": None},
            {"reservation": "r-collected", "week": "2026-06-29", "authorization": "a-collected",
             "pharmacy": "east", "state": "collected", "movement": "m-collected"},
            {"reservation": "r-released", "week": "2026-06-29", "authorization": "a-held-ok",
             "pharmacy": "west", "state": "released", "movement": None},
        ],
    }


class AdjustTests(unittest.TestCase):
    def setUp(self):
        self.tables = make_tables()
        self.known_at = date(2026, 7, 13)
        self.as_of = date(2026, 7, 13)

    def decisions(self, risk_levels):
        return {
            d["reservation"]: d
            for d in adjust_prior_reservations(
                self.tables, self.known_at, self.as_of, PHARMACIES, risk_levels
            )
        }

    def test_held_with_unchanged_scope_is_adjustable(self):
        result = self.decisions({"a-held-ok": "interruption"})
        self.assertEqual(result["r-keep"]["decision"], "adjustable")

    def test_held_with_scope_change_must_cancel(self):
        result = self.decisions({"a-moved": "interruption"})
        cancel = result["r-cancel"]
        self.assertEqual(cancel["decision"], "cancel")
        self.assertIn("chg", cancel["evidence"]["sources"])

    def test_held_releasable_when_gap_confirmed_gone(self):
        result = self.decisions({"a-held-ok": "none"})
        self.assertEqual(result["r-keep"]["decision"], "releasable")

    def test_collected_recounted_as_supply(self):
        result = self.decisions({})
        collected = result["r-collected"]
        self.assertEqual(collected["decision"], "recount_as_supply")
        self.assertIn("m-collected", collected["evidence"]["sources"])

    def test_released_needs_nothing(self):
        result = self.decisions({})
        self.assertEqual(result["r-released"]["decision"], "released")

    def test_collected_with_invisible_movement_is_pending(self):
        self.tables["movements"][0]["received_on"] = "2026-07-20"
        result = self.decisions({})
        self.assertEqual(result["r-collected"]["decision"], "recount_pending")


if __name__ == "__main__":
    unittest.main()
