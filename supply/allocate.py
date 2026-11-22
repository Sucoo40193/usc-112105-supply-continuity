"""本周保留名额分配。

排队依据项目约定的风险口径：确定缺口（中断风险）优先，同一确定性
按预计缺口出现先后，再按缺口长度（长在前），最后按授权编号保证
确定顺序。待核对风险只进入核实队列，不占用名额。

分配约束：

- 每件名额对应一家一项授权；能跨两家领取的家庭只保留一次；
- 药房必须在家庭允许的联络范围内，品项必须是授权品项；
- 唯一能服务某个家庭的名额不能被另一家也能覆盖的家庭抢走：
  按优先级顺序处理，每位候选人入队时在相同风险政策下搜索
  可兑现的整体安排（已入座者只被改签到其他可行药房，不被请出）。
"""


def order_candidates(candidates):
    """确定缺口按预计缺口出现先后、缺口长度、授权编号排序。"""
    return sorted(
        candidates,
        key=lambda c: (c["gap_start"], -c["gap_days"], c["authorization"]),
    )


def allocate(week, candidates, slots):
    """把候选人分配到 (药房, 品项) 名额。

    candidates 需已按 order_candidates 排序，每人携带
    authorization/household/item/preferred/scope/summary。
    返回 (assignments, unserved)：assignments 为 authorization -> pharmacy，
    unserved 为带原因的列表。
    """
    capacity = {}
    for row in slots:
        if row["week"] == week:
            capacity[(row["pharmacy"], row["item"])] = row["slots"]

    used = {}
    assignment = {}
    by_authorization = {c["authorization"]: c for c in candidates}
    served_households = set()
    unserved = []

    def preference_order(candidate):
        rest = sorted(p for p in candidate["scope"] if p != candidate["preferred"])
        if candidate["preferred"] in candidate["scope"]:
            return [candidate["preferred"], *rest]
        return rest

    def feasible(candidate, excluded=frozenset()):
        return [
            p
            for p in preference_order(candidate)
            if p not in excluded and capacity.get((p, candidate["item"]), 0) > 0
        ]

    def take(candidate, pharmacy):
        assignment[candidate["authorization"]] = pharmacy
        key = (pharmacy, candidate["item"])
        used[key] = used.get(key, 0) + 1

    def release(candidate, pharmacy):
        del assignment[candidate["authorization"]]
        key = (pharmacy, candidate["item"])
        used[key] -= 1

    def try_place(candidate, visiting, excluded=frozenset()):
        """为 candidate 搜索可兑现安排；成功返回所在药房，失败保持原状。

        excluded 记录本次增广链上已被预留的药房：被改签者让出的位置
        只留给链条上游，链内任何人不得回占，否则名额会被重复计数。
        """
        options = feasible(candidate, excluded)
        for pharmacy in options:
            key = (pharmacy, candidate["item"])
            if used.get(key, 0) < capacity[key]:
                take(candidate, pharmacy)
                return pharmacy
        # 名额已满：尝试把已入座者改签到其他可行药房，腾出位置
        for pharmacy in options:
            for other_id in list(assignment):
                if assignment[other_id] != pharmacy:
                    continue
                other = by_authorization[other_id]
                if other["item"] != candidate["item"] or other_id in visiting:
                    continue
                visiting.add(other_id)
                release(other, pharmacy)
                moved = try_place(other, visiting, excluded | {pharmacy})
                visiting.discard(other_id)
                if moved is not None:
                    take(candidate, pharmacy)
                    return pharmacy
                take(other, pharmacy)  # 改签失败，恢复原位
        return None

    for candidate in candidates:
        if candidate["household"] in served_households:
            continue  # 同一家庭本周只保留一次
        if not feasible(candidate):
            unserved.append({**candidate["summary"], "reason": "no_feasible_pharmacy"})
            continue
        placed = try_place(candidate, {candidate["authorization"]})
        if placed is None:
            unserved.append({**candidate["summary"], "reason": "capacity_exhausted"})
        else:
            served_households.add(candidate["household"])

    return assignment, unserved
