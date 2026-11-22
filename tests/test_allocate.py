import unittest

from supply.allocate import allocate, order_candidates


def candidate(auth, item="A", preferred="east", scope=("east", "west"), household=None,
              gap_start="2026-07-01", gap_days=7):
    return {
        "authorization": auth,
        "household": household or f"h-{auth}",
        "item": item,
        "preferred": preferred,
        "scope": set(scope),
        "gap_start": gap_start,
        "gap_days": gap_days,
        "summary": {"authorization": auth},
    }


def slots(*entries):
    return [
        {"week": "w", "pharmacy": pharmacy, "item": item, "slots": count}
        for pharmacy, item, count in entries
    ]


class OrderTests(unittest.TestCase):
    def test_priority_order(self):
        ordered = order_candidates(
            [
                candidate("c-late", gap_start="2026-07-10"),
                candidate("b-long", gap_start="2026-07-05", gap_days=5),
                candidate("a-short", gap_start="2026-07-05", gap_days=2),
                candidate("a-first", gap_start="2026-07-01"),
            ]
        )
        self.assertEqual(
            [c["authorization"] for c in ordered],
            ["a-first", "b-long", "a-short", "c-late"],
        )


class AllocateTests(unittest.TestCase):
    def test_capacity_respected(self):
        assignment, unserved = allocate(
            "w",
            [candidate("c1", scope=("east",)), candidate("c2", scope=("east",))],
            slots(("east", "A", 1)),
        )
        self.assertEqual(assignment, {"c1": "east"})
        self.assertEqual([u["reason"] for u in unserved], ["capacity_exhausted"])

    def test_no_feasible_pharmacy(self):
        assignment, unserved = allocate(
            "w",
            [candidate("c1", item="B", scope=("east",))],
            slots(("east", "A", 1)),
        )
        self.assertEqual(assignment, {})
        self.assertEqual(unserved[0]["reason"], "no_feasible_pharmacy")

    def test_one_reservation_per_household(self):
        first = candidate("c1", household="same")
        second = candidate("c2", household="same")
        assignment, _ = allocate("w", [first, second], slots(("east", "A", 2), ("west", "A", 2)))
        self.assertEqual(len(assignment), 1)

    def test_unique_slot_not_stolen_by_flex_family(self):
        # 唯一可服务 c2（仅 west）的名额不能被可跨店的 c1 抢走：
        # c1 先到占了 west，c2 入队时 c1 应被改签到 east
        assignment, unserved = allocate(
            "w",
            [
                candidate("c1", preferred="west", scope=("east", "west"), gap_start="2026-07-01"),
                candidate("c2", preferred="west", scope=("west",), gap_start="2026-07-02"),
            ],
            slots(("east", "A", 1), ("west", "A", 1)),
        )
        self.assertEqual(assignment, {"c1": "east", "c2": "west"})
        self.assertEqual(unserved, [])

    def test_relocation_chain_two_hops(self):
        # c3（仅 east）需要 east：c1 从 east 改签到 west，c2 从 west 改签到 south
        assignment, unserved = allocate(
            "w",
            [
                candidate("c1", preferred="east", scope=("east", "west"), gap_start="2026-07-01"),
                candidate("c2", preferred="west", scope=("west", "south"), gap_start="2026-07-02"),
                candidate("c3", preferred="east", scope=("east",), gap_start="2026-07-03"),
            ],
            slots(("east", "A", 1), ("west", "A", 1), ("south", "A", 1)),
        )
        self.assertEqual(assignment, {"c1": "west", "c2": "south", "c3": "east"})

    def test_higher_priority_keeps_seat_when_no_arrangement(self):
        # 两位仅 east 的候选人竞争一个名额，先到者保留
        assignment, unserved = allocate(
            "w",
            [
                candidate("c1", scope=("east",), gap_start="2026-07-01"),
                candidate("c2", scope=("east",), gap_start="2026-07-02"),
            ],
            slots(("east", "A", 1)),
        )
        self.assertEqual(assignment, {"c1": "east"})
        self.assertEqual([u["authorization"] for u in unserved], ["c2"])

    def test_never_exceeds_capacity_under_relocation_pressure(self):
        # 高优先级 flex 已入座且无法改签时，低优先级单店候选人不能将其请出
        candidates = [
            candidate("c1", preferred="east", gap_start="2026-07-01"),
            candidate("c2", preferred="west", gap_start="2026-07-02"),
            candidate("c3", scope=("east",), gap_start="2026-07-03"),
            candidate("c4", scope=("west",), gap_start="2026-07-04"),
            candidate("c5", preferred="east", gap_start="2026-07-05"),
        ]
        assignment, unserved = allocate("w", candidates, slots(("east", "A", 1), ("west", "A", 1)))
        from collections import Counter

        used = Counter(assignment.values())
        self.assertLessEqual(used["east"], 1)
        self.assertLessEqual(used["west"], 1)
        self.assertEqual(assignment, {"c1": "east", "c2": "west"})
        self.assertEqual(
            [u["authorization"] for u in unserved], ["c3", "c4", "c5"]
        )

    def test_constrained_family_served_when_flex_can_relocate(self):
        # 低优先级 flex 占了单店候选人唯一可用的位置时，应被改签而非霸占
        assignment, _ = allocate(
            "w",
            [
                candidate("c1", preferred="west", scope=("east", "west"), gap_start="2026-07-01"),
                candidate("c2", preferred="west", scope=("west",), gap_start="2026-07-05"),
            ],
            slots(("east", "A", 1), ("west", "A", 1)),
        )
        self.assertEqual(assignment, {"c1": "east", "c2": "west"})

    def test_item_capacity_is_separate(self):
        assignment, _ = allocate(
            "w",
            [candidate("c1", item="A", scope=("east",)), candidate("c2", item="B", scope=("east",))],
            slots(("east", "A", 1), ("east", "B", 1)),
        )
        self.assertEqual(assignment, {"c1": "east", "c2": "east"})


if __name__ == "__main__":
    unittest.main()
