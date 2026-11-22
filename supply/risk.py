"""风险规则与历史周表现评价。

项目约定的风险口径：

- 中断风险（interruption）：预警窗口内存在供应责任日，既无已证实覆盖、
  也无已核实外购回执覆盖，且该日处于联盟外回执查验可用期间——
  无记录才能视为可能中断。
- 待核对风险（review）：未知日只出现在观测中断期间（不能把无记录
  当作确实中断），或仅由未核实的家庭自报回执覆盖。
- 两者都没有则视为无风险（none）。

评价历史周时，台账只使用当周 cutoff 之前已知的记录，协查结果只采用
evidence_deadline 前入库的记录；未来收到的回执不会给过去的预警补上
已知证据。
"""
from .ledger import build_ledger, responsibility_days
from .util import add_days, fmt, parse

LEVELS = ("interruption", "review", "none")


def observability_windows(tables, scope="outside"):
    """联盟外观测不可用期间列表。"""
    blocked = []
    for row in tables["observability"]:
        if row["scope"] != scope or row["available"]:
            continue
        blocked.append((parse(row["start"]), parse(row["stop"])))
    return blocked


def is_observable(day, blocked):
    return not any(start <= day < stop for start, stop in blocked)


def assess_authorization(auth, tables, known_at, win_start, win_stop, blocked=None):
    """评价单项授权在预警窗口 [win_start, win_stop) 的风险。"""
    if blocked is None:
        blocked = observability_windows(tables)
    ledger = build_ledger(auth, tables, known_at)
    interruption_days = []
    review_days = []
    review_reasons = {}
    for day, category in responsibility_days(ledger, win_start, win_stop):
        if category in ("proven", "external_confirmed"):
            continue
        if category == "external_reported":
            review_days.append(day)
            review_reasons[fmt(day)] = "reported_receipt"
            continue
        # unknown：观测中断期间不能把无记录当作确实中断
        if is_observable(day, blocked):
            interruption_days.append(day)
        else:
            review_days.append(day)
            review_reasons[fmt(day)] = "observability_gap"

    if interruption_days:
        level = "interruption"
    elif review_days:
        level = "review"
    else:
        level = "none"

    gap_start = None
    if interruption_days:
        # 预计缺口出现日：包含首个窗口内中断日的连续未知责任日段的起点，
        # 可能早于 cutoff（缺口已经出现）。
        first = interruption_days[0]
        day = first
        while True:
            previous = add_days(day, -1)
            if ledger["days"].get(previous) == "unknown":
                day = previous
            else:
                break
        gap_start = day

    return {
        "authorization": auth["authorization"],
        "household": auth["household"],
        "item": auth["item"],
        "level": level,
        "interruption_days": interruption_days,
        "review_days": review_days,
        "review_reasons": review_reasons,
        "gap_start": gap_start,
        "gap_days": len(interruption_days),
        "ledger": ledger,
    }


def contact_scope(auth, tables, known_at, as_of, pharmacies):
    """家庭在 as_of 日允许联络的药房集合。

    初始范围来自授权（single-shop 仅首选店，flex 两店均可）；知识截止
    前已知悉、且 as_of 日已生效的联络变更覆盖初始范围。
    返回 (scope, applied_change)。
    """
    if auth["contact"] == "single-shop":
        scope = {auth["preferred"]}
    else:
        scope = set(pharmacies)
    applied = None
    for row in tables["contact_changes"]:
        if row["household"] != auth["household"]:
            continue
        if parse(row["received"]) > known_at:
            continue
        if parse(row["effective"]) > as_of:
            continue
        if applied is None or parse(row["effective"]) > parse(applied["effective"]):
            applied = row
    if applied is not None:
        scope = set(applied["permitted"])
    return scope, applied


def evaluate_window(window, tables, pharmacies):
    """用当周 cutoff 已知的信息重放风险规则，并与协查结果对照。

    返回该历史周的逐授权记录与按服务群（首选门店）汇总的
    误报、漏报、未能评价规模。
    """
    cutoff = parse(window["cutoff"])
    deadline = parse(window["evidence_deadline"])
    win_stop = add_days(cutoff, window["lookahead_days"])
    blocked = observability_windows(tables)

    outcomes = {}
    excluded_followups = []
    for row in tables["supplier_followups"]:
        if row["week"] != window["cutoff"]:
            continue
        if parse(row["confirmed_on"]) > deadline:
            excluded_followups.append(row["check"])
            continue
        kept = outcomes.get(row["authorization"])
        if kept is None or parse(row["confirmed_on"]) > parse(kept["confirmed_on"]):
            outcomes[row["authorization"]] = row

    records = []
    groups = {}

    def bucket(name):
        return groups.setdefault(
            name, {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "unevaluable": 0, "review_alerts": 0}
        )

    for auth in tables["authorizations"]:
        assessment = assess_authorization(auth, tables, cutoff, cutoff, win_stop, blocked)
        level = assessment["level"]
        followup = outcomes.get(auth["authorization"])
        outcome = followup["outcome"] if followup else None
        predicted = level == "interruption"
        if outcome == "interruption":
            category = "tp" if predicted else "fn"
        elif outcome == "fulfilled":
            category = "fp" if predicted else "tn"
        else:
            # unresolved 或预警后无协查记录：到期仍无法判断
            category = "unevaluable" if (predicted or outcome == "unresolved") else None
        record = {
            "authorization": auth["authorization"],
            "service_group": auth["preferred"],
            "predicted": level,
            "outcome": outcome,
            "category": category,
            "check": followup["check"] if followup else None,
        }
        records.append(record)
        if category is not None:
            bucket(auth["preferred"])[category] += 1
            bucket("all")[category] += 1
        if level == "review":
            bucket(auth["preferred"])["review_alerts"] += 1
            bucket("all")["review_alerts"] += 1

    return {
        "window": window["window"],
        "cutoff": window["cutoff"],
        "lookahead": {"start": window["cutoff"], "stop": fmt(win_stop)},
        "evidence_deadline": window["evidence_deadline"],
        "knowledge_cutoff": window["cutoff"],
        "groups": groups,
        "excluded_followups": sorted(excluded_followups),
        "records": records,
    }


def evaluate_history(tables, pharmacies):
    """对已结束的历史回看周期逐周评价。"""
    return [
        evaluate_window(window, tables, pharmacies)
        for window in tables["risk_windows"]
        if window["window"] != "current"
    ]
