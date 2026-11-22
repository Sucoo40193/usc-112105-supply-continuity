"""每人每项授权的覆盖台账。

以授权的覆盖期间 [start, stop) 为起点，把每一天归为：

- ``pause``               暂停窗口，不属于供应责任；
- ``proven``              已证实的覆盖（联盟发放流水，按批次结转）；
- ``external_confirmed``  只能由已核实家庭外购回执支持的覆盖；
- ``external_reported``   只能由未核实家庭自报回执支持的覆盖；
- ``unknown``             仍然未知的日期。

知识截止（known_at）之前的记录才参与台账：发放/退回按 received_on，
外购回执按 seen_on。未来收到的回执不会补进过去的台账。
"""
from .util import add_days, clip_interval, covers, day_count, each_day, parse, union_intervals

DAY_CATEGORIES = ("pause", "proven", "external_confirmed", "external_reported", "unknown")


def resolve_code(codes, code, on_day):
    """发放日有效的核准品项映射。

    同一编码存在多条映射时取 from_on 最晚的一条；发放日不在任何
    有效区间内的编码（例如更名后的旧包装识别码）返回 None，不能
    映射为已授权品。
    """
    best = None
    for row in codes:
        if row["code"] != code:
            continue
        valid_from = parse(row["from_on"])
        valid_until = parse(row["until_on"])
        if valid_from <= on_day and (valid_until is None or on_day < valid_until):
            if best is None or valid_from > parse(best["from_on"]):
                best = row
    return best["item"] if best is not None else None


def build_batches(authorization_id, item, movements, codes, known_at):
    """汇总知识截止前已知的发放批次，并把退回抵减到对应批次。

    退回 target 指向具体发放批次，退回天数从该批尚未使用的尾部扣减，
    因此可以按批次回看受影响日期。返回 (batches, warnings)。
    """
    batches = []
    by_movement = {}
    returns = []
    warnings = []
    for row in movements:
        if row["authorization"] != authorization_id:
            continue
        if parse(row["received_on"]) > known_at:
            continue
        if row["kind"] == "issued":
            happened = parse(row["happened_on"])
            mapped = resolve_code(codes, row["approved_code"], happened)
            if mapped is None:
                warnings.append(
                    {
                        "movement": row["movement"],
                        "reason": "unrecognized_code",
                        "detail": f"{row['approved_code']} 在 {row['happened_on']} 无有效核准映射",
                    }
                )
                continue
            if mapped != item:
                warnings.append(
                    {
                        "movement": row["movement"],
                        "reason": "item_mismatch",
                        "detail": f"{row['approved_code']} 映射为 {mapped}，与授权品项 {item} 不符",
                    }
                )
                continue
            batch = {
                "movement": row["movement"],
                "start": happened,
                "days": row["days"],
                "returned_days": 0,
                "returns": [],
            }
            batches.append(batch)
            by_movement[row["movement"]] = batch
        elif row["kind"] == "returned":
            returns.append(row)
    for row in returns:
        target = by_movement.get(row["target"])
        if target is None:
            warnings.append(
                {
                    "movement": row["movement"],
                    "reason": "unknown_target",
                    "detail": f"退回目标 {row['target']} 在知识截止前不可见",
                }
            )
            continue
        target["returned_days"] += row["days"]
        target["returns"].append(row["movement"])
    for batch in batches:
        if batch["returned_days"] > batch["days"]:
            warnings.append(
                {
                    "movement": batch["movement"],
                    "reason": "return_exceeds_issue",
                    "detail": "退回天数超过发放天数，超出部分按 0 处理",
                }
            )
        batch["effective_days"] = max(0, batch["days"] - batch["returned_days"])
    batches.sort(key=lambda b: (b["start"], b["movement"]))
    return batches, warnings


def stack_batches(batches, carry_days):
    """按时间顺序结转批次覆盖。

    重叠发放不会让同一天得到两次覆盖：新批次发放时，先前的余量
    （covered_until 超出发放日的部分）最多结转 carry_days 个自然日，
    超出授权允许期限的余量不予结转。结转后覆盖止日为
    发放日 + 本批有效天数 + 结转天数。
    """
    intervals = []
    end = None
    for batch in batches:
        days = batch["effective_days"]
        if days <= 0:
            continue
        start = batch["start"]
        batch_end = add_days(start, days)
        if end is None or start >= end:
            intervals.append((start, batch_end))
            end = batch_end
            continue
        surplus = day_count(start, end)
        carried = min(surplus, carry_days)
        end = add_days(start, days + carried)
        intervals[-1] = (intervals[-1][0], end)
    return intervals


def build_ledger(auth, tables, known_at):
    """构建单项授权在知识截止 known_at 时的覆盖台账。"""
    start = parse(auth["start"])
    stop = parse(auth["stop"])
    pause = None
    if auth["pause_start"] is not None:
        pause = (parse(auth["pause_start"]), parse(auth["pause_stop"]))

    batches, warnings = build_batches(
        auth["authorization"], auth["item"], tables["movements"], tables["codes"], known_at
    )
    proven = stack_batches(batches, auth["carry_days"])

    confirmed = []
    reported = []
    receipt_refs = {"confirmed": [], "reported": []}
    for row in tables["outside"]:
        if row["authorization"] != auth["authorization"]:
            continue
        if parse(row["seen_on"]) > known_at:
            continue
        span = clip_interval(parse(row["start"]), parse(row["stop"]), start, stop)
        if span is None:
            continue
        if row["state"] == "confirmed":
            confirmed.append(span)
            receipt_refs["confirmed"].append(row["receipt"])
        else:
            reported.append(span)
            receipt_refs["reported"].append(row["receipt"])
    confirmed = union_intervals(confirmed)
    reported = union_intervals(reported)

    days = {}
    for day in each_day(start, stop):
        if pause is not None and pause[0] <= day < pause[1]:
            category = "pause"
        elif covers(proven, day):
            category = "proven"
        elif covers(confirmed, day):
            category = "external_confirmed"
        elif covers(reported, day):
            category = "external_reported"
        else:
            category = "unknown"
        days[day] = category

    return {
        "authorization": auth["authorization"],
        "household": auth["household"],
        "item": auth["item"],
        "start": start,
        "stop": stop,
        "pause": pause,
        "known_at": known_at,
        "batches": batches,
        "proven": proven,
        "external_confirmed": confirmed,
        "external_reported": reported,
        "receipts": receipt_refs,
        "days": days,
        "warnings": warnings,
    }


def responsibility_days(ledger, win_start, win_stop):
    """窗口内的供应责任日（授权期内、非暂停）及其类别。"""
    for day in each_day(max(ledger["start"], win_start), min(ledger["stop"], win_stop)):
        category = ledger["days"][day]
        if category != "pause":
            yield day, category


def summarize_intervals(ledger):
    """把逐日类别压缩成区间，便于报告与查询。"""
    out = {name: [] for name in DAY_CATEGORIES}
    ordered = sorted(ledger["days"].items())
    for day, category in ordered:
        bucket = out[category]
        if bucket and bucket[-1][1] == day:
            bucket[-1] = (bucket[-1][0], add_days(day, 1))
        else:
            bucket.append((day, add_days(day, 1)))
    return out
