"""命令行入口：每周运行与运行后查询。

用法（从项目根目录）：

    python3 -m supply run                          执行本周运行并留存报告
    python3 -m supply list --week 2026-07-13       本周名单
    python3 -m supply gaps --week 2026-07-13       无人能供的缺口
    python3 -m supply queue --week 2026-07-13      待核对队列
    python3 -m supply adjustments --week 2026-07-13  既往保留的调整判断
    python3 -m supply evaluate                     风险规则在历史周的表现
    python3 -m supply history                      前几周曾发出的安排
    python3 -m supply explain --authorization a01  单项授权台账解释
"""
import argparse
import json
import sys
from pathlib import Path

from inspect_inputs import read_tables

from . import report as reporting
from .risk import evaluate_history


def _emit(payload):
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _load(args):
    return read_tables(Path(args.data))


def cmd_run(args):
    tables = _load(args)
    report = reporting.run_week(tables, week=args.week)
    path = reporting.save_report(report, args.runs)
    _emit(
        {
            "week": report["week"],
            "report": str(path),
            "reservations": len(report["reservations"]),
            "verification_queue": len(report["verification_queue"]),
            "unservable_gaps": len(report["unservable_gaps"]),
            "adjustments": len(report["adjustments"]),
        }
    )
    return 0


def cmd_list(args):
    _emit(reporting.load_report(args.runs, args.week)["reservations"])
    return 0


def cmd_gaps(args):
    _emit(reporting.load_report(args.runs, args.week)["unservable_gaps"])
    return 0


def cmd_queue(args):
    _emit(reporting.load_report(args.runs, args.week)["verification_queue"])
    return 0


def cmd_adjustments(args):
    _emit(reporting.load_report(args.runs, args.week)["adjustments"])
    return 0


def cmd_evaluate(args):
    tables = _load(args)
    evaluations = evaluate_history(tables, reporting.pharmacy_universe(tables))
    if args.window is not None:
        evaluations = [e for e in evaluations if e["window"] == args.window]
        if not evaluations:
            raise ValueError(f"未知历史窗口 {args.window}")
    _emit(evaluations)
    return 0


def cmd_history(args):
    tables = _load(args)
    current = reporting.run_week(tables, week=args.week)
    stored = reporting.list_reports(args.runs)
    arrangements = []
    for week in stored:
        if week == current["week"]:
            continue
        past = reporting.load_report(args.runs, week)
        arrangements.append({"week": week, "reservations": past["reservations"]})
    _emit(
        {
            "prior_arrangements": current["adjustments"],
            "stored_runs": stored,
            "past_weeks": arrangements,
        }
    )
    return 0


def cmd_explain(args):
    tables = _load(args)
    _emit(reporting.explain_authorization(tables, args.authorization, week=args.week))
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="supply", description="授权续配供应工具")
    parser.add_argument("--data", default="data", help="资料目录（默认 data）")
    parser.add_argument("--runs", default="runs", help="运行报告目录（默认 runs）")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="执行一周运行并留存报告")
    run.add_argument("--week", default=None, help="预警基准日（默认取 current 窗口）")
    run.set_defaults(func=cmd_run)

    for name, help_text, handler in (
        ("list", "本周名单", cmd_list),
        ("gaps", "无人能供的缺口", cmd_gaps),
        ("queue", "待核对队列", cmd_queue),
        ("adjustments", "既往保留的调整判断", cmd_adjustments),
    ):
        sub_parser = sub.add_parser(name, help=help_text)
        sub_parser.add_argument("--week", required=True)
        sub_parser.set_defaults(func=handler)

    evaluate = sub.add_parser("evaluate", help="风险规则在历史周的表现")
    evaluate.add_argument("--window", default=None)
    evaluate.set_defaults(func=cmd_evaluate)

    history = sub.add_parser("history", help="前几周曾发出的安排")
    history.add_argument("--week", default=None, help="作为参照的运行周（默认 current）")
    history.set_defaults(func=cmd_history)

    explain = sub.add_parser("explain", help="单项授权台账解释")
    explain.add_argument("--authorization", required=True)
    explain.add_argument("--week", default=None, help="知识截止所属周（默认 current）")
    explain.set_defaults(func=cmd_explain)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError, FileNotFoundError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
