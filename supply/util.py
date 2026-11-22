"""日期与区间工具。区间一律为起日含、止日不含的 [start, stop)。"""
from datetime import date, timedelta


def parse(text):
    """把 YYYY-MM-DD 文本解析为日期；None 原样返回。"""
    if text is None:
        return None
    return date.fromisoformat(text)


def fmt(day):
    return day.isoformat()


def add_days(day, count):
    return day + timedelta(days=count)


def day_count(start, stop):
    """[start, stop) 覆盖的自然日数。"""
    return (stop - start).days


def each_day(start, stop):
    day = start
    while day < stop:
        yield day
        day += timedelta(days=1)


def clip_interval(start, stop, win_start, win_stop):
    """把 [start, stop) 裁剪到 [win_start, win_stop) 内；不相交返回 None。"""
    lo = max(start, win_start)
    hi = min(stop, win_stop)
    if lo >= hi:
        return None
    return (lo, hi)


def union_intervals(intervals):
    """合并重叠或相接的区间，返回排序后的不相交区间列表。"""
    ordered = sorted(intervals)
    merged = []
    for start, stop in ordered:
        if merged and start <= merged[-1][1]:
            if stop > merged[-1][1]:
                merged[-1] = (merged[-1][0], stop)
        else:
            merged.append((start, stop))
    return merged


def covers(intervals, day):
    """day 是否落在任一区间内。区间数量小，线性判断即可。"""
    return any(start <= day < stop for start, stop in intervals)


def covered_until(intervals):
    """所有区间中最晚的止日；无区间返回 None。"""
    stops = [stop for _, stop in intervals]
    return max(stops) if stops else None
