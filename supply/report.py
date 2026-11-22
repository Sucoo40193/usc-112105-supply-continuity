"""每周运行：汇总风险、分配名额、留存报告，供负责人事后查询。"""
import json
from pathlib import Path

from .adjust import adjust_prior_reservations
from .allocate import allocate, order_candidates
from .ledger import build_ledger, summarize_intervals
from .risk import (
    assess_authorization,
    contact_scope,
    evaluate_history,
    observability_windows,
)
from .util import add_days, fmt, parse


def pharmacy_universe(tables):
    return sorted({row["pharmacy"] for row in tables["slots"]})


def current_window(tables):
    for row in tables["risk_windows"]:
        if row["window"] == "current":
            return row
    raise ValueError("risk_windows 缺少 current 预警基准")


def find_window(tables, week):
    for row in tables["risk_windows"]:
        if row["cutoff"] == week:
            return row
    raise ValueError(f"risk_windows 中没有 cutoff 为 {week} 的窗口")


def _evidence(assessment, change, known_at):
    ledger = assessment["ledger"]
    sources = [b["movement"] for b in ledger["batches"]]
    sources += ledger["receipts"]["confirmed"] + ledger["receipts"]["reported"]
    if change is not None:
        sources.append(change["change"])
    return {"known_at": fmt(known_at), "sources": sources}


def run_week(tables, week=None):
    """执行一周运行，返回可 JSON 序列化的报告。"""
    window = current_window(tables) if week is None else find_window(tables, week)
    cutoff = parse(window["cutoff"])
    win_stop = add_days(cutoff, window["lookahead_days"])
    known_at = cutoff
    pharmacies = pharmacy_universe(tables)
    blocked = observability_windows(tables)

    candidates = []
    verification = []
    risk_levels = {}
    details = {}
    for auth in tables["authorizations"]:
        assessment = assess_authorization(auth, tables, known_at, cutoff, win_stop, blocked)
        scope, change = contact_scope(auth, tables, known_at, cutoff, pharmacies)
        level = assessment["level"]
        risk_levels[auth["authorization"]] = level
        evidence = _evidence(assessment, change, known_at)
        details[auth["authorization"]] = {"assessment": assessment, "scope": scope, "evidence": evidence}
        if level == "interruption":
            summary = {
                "authorization": auth["authorization"],
                "household": auth["household"],
                "item": auth["item"],
                "gap_start": fmt(assessment["gap_start"]),
                "gap_days": assessment["gap_days"],
                "scope": sorted(scope),
                "evidence": evidence,
            }
            candidates.append(
                {
                    "authorization": auth["authorization"],
                    "household": auth["household"],
                    "item": auth["item"],
                    "preferred": auth["preferred"],
                    "scope": scope,
                    "gap_start": assessment["gap_start"],
                    "gap_days": assessment["gap_days"],
                    "summary": summary,
                }
            )
        elif level == "review":
            verification.append(
                {
                    "authorization": auth["authorization"],
                    "household": auth["household"],
                    "item": auth["item"],
                    "days": [fmt(d) for d in assessment["review_days"]],
                    "reasons": assessment["review_reasons"],
                    "queue": "verification",
                    "evidence": evidence,
                }
            )

    ordered = order_candidates(candidates)
    assignments, unserved = allocate(window["cutoff"], ordered, tables["slots"])

    reservations = []
    for rank, candidate in enumerate(ordered, 1):
        pharmacy = assignments.get(candidate["authorization"])
        if pharmacy is None:
            continue
        entry = dict(candidate["summary"])
        entry.update({"pharmacy": pharmacy, "rank": rank})
        reservations.append(entry)
    reservations.sort(key=lambda r: r["rank"])

    gaps = []
    for entry in unserved:
        gaps.append(entry)
    gaps.sort(key=lambda g: (g["gap_start"], g["authorization"]))

    adjustments = adjust_prior_reservations(tables, known_at, cutoff, pharmacies, risk_levels)
    evaluation = evaluate_history(tables, pharmacies)

    return {
        "week": window["cutoff"],
        "knowledge_cutoff": fmt(known_at),
        "lookahead": {"start": window["cutoff"], "stop": fmt(win_stop)},
        "reservations": reservations,
        "verification_queue": sorted(verification, key=lambda v: v["authorization"]),
        "unservable_gaps": gaps,
        "adjustments": adjustments,
        "evaluation": evaluation,
    }


def explain_authorization(tables, authorization_id, week=None):
    """单项授权的台账解释：各类覆盖区间、批次、退回与当时所知事实。"""
    window = current_window(tables) if week is None else find_window(tables, week)
    cutoff = parse(window["cutoff"])
    win_stop = add_days(cutoff, window["lookahead_days"])
    matches = [a for a in tables["authorizations"] if a["authorization"] == authorization_id]
    if not matches:
        raise ValueError(f"未知授权 {authorization_id}")
    auth = matches[0]
    pharmacies = pharmacy_universe(tables)
    blocked = observability_windows(tables)
    ledger = build_ledger(auth, tables, cutoff)
    assessment = assess_authorization(auth, tables, cutoff, cutoff, win_stop, blocked)
    scope, change = contact_scope(auth, tables, cutoff, cutoff, pharmacies)
    intervals = summarize_intervals(ledger)
    return {
        "authorization": authorization_id,
        "household": auth["household"],
        "item": auth["item"],
        "known_at": fmt(cutoff),
        "lookahead": {"start": window["cutoff"], "stop": fmt(win_stop)},
        "coverage_intervals": {
            name: [[fmt(s), fmt(t)] for s, t in spans] for name, spans in intervals.items()
        },
        "batches": [
            {
                "movement": b["movement"],
                "start": fmt(b["start"]),
                "days": b["days"],
                "returned_days": b["returned_days"],
                "effective_days": b["effective_days"],
                "returns": b["returns"],
                "returned_window": [
                    fmt(add_days(b["start"], b["effective_days"])),
                    fmt(add_days(b["start"], b["days"])),
                ]
                if b["returned_days"] > 0
                else None,
            }
            for b in ledger["batches"]
        ],
        "receipts": ledger["receipts"],
        "warnings": ledger["warnings"],
        "contact_scope": sorted(scope),
        "applied_change": change["change"] if change else None,
        "assessment": {
            "level": assessment["level"],
            "gap_start": fmt(assessment["gap_start"]) if assessment["gap_start"] else None,
            "gap_days": assessment["gap_days"],
            "interruption_days": [fmt(d) for d in assessment["interruption_days"]],
            "review_days": [fmt(d) for d in assessment["review_days"]],
            "review_reasons": assessment["review_reasons"],
        },
    }


def save_report(report, runs_dir):
    runs_dir = Path(runs_dir)
    runs_dir.mkdir(parents=True, exist_ok=True)
    path = runs_dir / f"{report['week']}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def load_report(runs_dir, week):
    path = Path(runs_dir) / f"{week}.json"
    if not path.exists():
        raise FileNotFoundError(f"没有 {week} 的运行报告，请先执行 run")
    return json.loads(path.read_text(encoding="utf-8"))


def list_reports(runs_dir):
    runs_dir = Path(runs_dir)
    if not runs_dir.exists():
        return []
    return sorted(p.stem for p in runs_dir.glob("*.json"))
