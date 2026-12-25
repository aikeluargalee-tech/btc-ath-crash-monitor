"""Exact Decimal analysis engine combining:
1) Baseline ATH & Crash Validation Audit (matching audit.py / check.py & 1.2.1 PDF)
2) Return-Below-Previous-ATH Study (matching 5. BTC-Record-High-Study-2026-12-24.pdf)
3) Live Rolling Monitor across all closed UTC daily candles.

Python 3.10+ standard library only. All dates are UTC.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D, ROUND_CEILING
from math import prod
from statistics import median
from typing import Any, Dict, List, Optional, Tuple

ORIGINAL_CUTOFF_DAY = "2026-10-09"
AUDIT_CUTOFF_DAY = "2026-12-23"
CYCLE_2017_DAY = "2017-12-17"
CYCLE_2021_DAY = "2021-11-10"
CYCLE_2025_DAY = "2025-10-06"
CYCLE_2021_HIGH = D("69000.00")


def _pct(x: D | float) -> float:
    return round(float(D(100) * D(str(x))), 6)


def _ret(x: D, y: D) -> float:
    return _pct(x / y - D(1))


def _depth(x: D, y: D) -> float:
    return _pct(D(1) - x / y)


def _utc_iso(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _day_ms(d_iso: str) -> int:
    return int(datetime.fromisoformat(d_iso).replace(tzinfo=timezone.utc).timestamp() * 1000)


def _first_le(i: int, series: List[D], thresh: D, max_k: int = 10) -> Optional[int]:
    end = min(len(series) - 1, i + max_k)
    return next((k for k in range(1, end - i + 1) if series[i + k] <= thresh), None)


def _record_window_metrics(
    i: int,
    days: List[str],
    H: List[D],
    L: List[D],
    C: List[D],
    prior: List[Optional[D]],
    is_ath: bool,
) -> Dict[str, Any]:
    """Compute Rule 1 (10-day post-ATH flush) metrics for index i when 10 subsequent days exist."""
    cl = _first_le(i, C, C[i] * D(".90"), 10)
    wi = _first_le(i, L, H[i] * D(".83"), 10)
    worst = min(range(1, 11), key=lambda k: L[i + k])
    a = cl is not None and 3 <= cl <= 8
    b = 4 <= worst <= 9 and L[i + worst] <= H[i] * D(".83")
    ac = any(C[i + k] <= C[i] * D(".90") for k in range(3, 9))
    aw = any(L[i + k] <= H[i] * D(".83") for k in range(4, 10))
    fw = wi is not None and 4 <= wi <= 9
    return {
        "day": days[i],
        "is_ath": is_ath,
        "high": str(H[i]),
        "close": str(C[i]),
        "prior_high": str(prior[i]) if prior[i] is not None else None,
        "first_10_close_day": cl,
        "first_10_close_from_high_day": _first_le(i, C, H[i] * D(".90"), 10),
        "first_17_low_day": wi,
        "lowest_day": worst,
        "low": str(L[i + worst]),
        "low_date": days[i + worst],
        "depth_pct": _depth(L[i + worst], H[i]),
        "first_close_date": days[i + cl] if cl is not None else None,
        "close_10d": cl is not None,
        "low_10d": wi is not None,
        "close_timed": a,
        "low_timed": b,
        "combined": a and b,
        "combined_capped": a and b and L[i + worst] >= H[i] * D(".56"),
        "any_close_window": ac,
        "any_low_window": aw,
        "both_any_window": ac and aw,
        "first_low_timed": fw,
        "both_first": a and fw,
        "both_10d": wi is not None and cl is not None,
        "close_4to8": a and cl >= 4,
    }


def _find_pivots(H: List[D], n: int, full_left: bool = True, full_right: bool = True) -> List[int]:
    start = 25 if full_left else 1
    end = n - 25 if full_right else n - 1
    out: List[int] = []
    for i in range(start, end):
        left = H[max(0, i - 25) : i]
        right = H[i + 1 : min(n, i + 26)]
        if left and right and H[i] > max(left) and H[i] > max(right):
            out.append(i)
    return out


def _forward_window(
    j: int,
    horizon: int,
    n: int,
    price: D,
    days: List[str],
    L: List[D],
) -> Dict[str, Any]:
    end = min(n, j + 1 + horizon)
    if end <= j + 1:
        return {
            "observed_days": 0,
            "full": False,
            "min_date": None,
            "low": None,
            "depth_pct": None,
            "breach50": False,
            "first50": None,
        }
    lo = min(range(j + 1, end), key=L.__getitem__)
    cross = next((k for k in range(j + 1, end) if 2 * L[k] <= price), None)
    return {
        "observed_days": end - j - 1,
        "full": (end - j - 1) == horizon,
        "min_date": days[lo],
        "low": str(L[lo]),
        "depth_pct": _depth(L[lo], price),
        "breach50": cross is not None,
        "first50": days[cross] if cross is not None else None,
    }


def _pair_detail(
    i: int,
    j: int,
    days: List[str],
    H: List[D],
    L: List[D],
    events_set: set[int],
    n_orig: int,
    n_ext: int,
) -> Dict[str, Any]:
    trough = min(range(i + 1, j), key=L.__getitem__)
    a = H[i]
    b = H[j]
    t = L[trough]
    return {
        "first": days[i],
        "second": days[j],
        "both_records": (i in events_set) and (j in events_set),
        "second_record": j in events_set,
        "first_high": str(a),
        "second_high": str(b),
        "gap": j - i,
        "trough": days[trough],
        "trough_low": str(t),
        "depth_pct": _depth(t, a),
        "rise_pct": _ret(b, a),
        "flat": a * D("1.01") <= b <= a * D("1.06"),
        "wide": b >= a * D("1.13"),
        "listed": a * D("1.02") <= b <= a * D("1.06"),
        "shakeout": a * D(".45") <= t <= a * D(".70"),
        "target": str(a * D("1.04")),
        "target_seen": max(H[i + 1 : j + 1]) >= a * D("1.04"),
        "after90": _forward_window(j, 90, n_orig, b, days, L),
        "after500": _forward_window(j, 500, n_orig, b, days, L),
        "updated500": _forward_window(j, 500, n_ext, b, days, L),
    }


def _parse_spot(spot_rows: List[List[str]]) -> Tuple[List[str], List[D], List[D], List[D], List[D], List[Optional[D]]]:
    days, O, H, L, C = map(list, zip(*[(r[0], *map(D, r[1:5])) for r in spot_rows]))
    prior: List[Optional[D]] = [None]
    for i in range(1, len(days)):
        prev_max = prior[-1] if prior[-1] is not None else H[0]
        prior.append(max(H[i - 1], prev_max))
    return days, O, H, L, C, prior


def compute_baseline_audit(
    spot_rows: List[List[str]],
    oi_data: Dict[str, Any],
    intraday_data: Dict[str, Any],
    crosscheck_data: Dict[str, Any],
) -> Dict[str, Any]:
    """Reproduce the frozen 24 Dec 2026 audit (1.2.1 PDF / audit.py / check.py) identically."""
    days_all, O_all, H_all, L_all, C_all, prior_all = _parse_spot(spot_rows)
    N = days_all.index(ORIGINAL_CUTOFF_DAY) + 1
    E = days_all.index(AUDIT_CUTOFF_DAY) + 1
    days, O, H, L, C, prior = (
        days_all[:E],
        O_all[:E],
        H_all[:E],
        L_all[:E],
        C_all[:E],
        prior_all[:E],
    )
    assert N == 3341 and E == 3416

    events = [i for i in range(1, N) if prior[i] is not None and H[i] > prior[i]]
    events_set = set(events)
    extra = [i for i in range(N, E) if prior[i] is not None and H[i] > prior[i]]

    R = {i: _record_window_metrics(i, days, H, L, C, prior, i in events_set) for i in range(1, N - 10)}
    count_fields = (
        "close_10d close_timed low_10d low_timed combined combined_capped "
        "any_close_window any_low_window both_any_window first_low_timed "
        "both_first both_10d close_4to8"
    ).split()

    def counts(group: List[int]) -> Dict[str, int]:
        return {"n": len(group), **{k: sum(1 for i in group if R[i][k]) for k in count_fields}}

    clusters: List[List[int]] = []
    for i in events:
        if not clusters or i - clusters[-1][-1] > 180:
            clusters.append([])
        clusters[-1].append(i)

    thin: List[int] = []
    for i in events:
        if not thin or i > thin[-1] + 10:
            thin.append(i)

    groups = {
        "ath": events,
        "other": [i for i in R if i not in events_set],
        "within5": [i for i in R if i not in events_set and prior[i] is not None and H[i] >= prior[i] * D(".95")],
        "last_in_cluster": [a[-1] for a in clusters],
        "first_in_cluster": [a[0] for a in clusters],
        "deoverlap": thin,
        "after_2017": events[40:],
        "recent": [i for i in events if days[i] >= "2024"],
    }

    piv = _find_pivots(H, N, True, True)

    def scan(p: List[int]) -> List[Dict[str, Any]]:
        return [
            _pair_detail(i, j, days, H, L, events_set, N, E)
            for i in p
            for j in p
            if 0 < j - i <= 330 and H[j] >= H[i] and min(L[i + 1 : j]) <= H[i] * D(".88")
        ]

    pairs = scan(piv)

    def dedup(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return list({r["second"]: r for r in rows}.values())

    def agg(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not rows:
            return {"n": 0}
        full = [r for r in rows if r["after500"]["full"]]
        return {
            "n": len(rows),
            "dates": len(dedup(rows)),
            "min_rise": min(r["rise_pct"] for r in rows),
            "max_rise": max(r["rise_pct"] for r in rows),
            "median_rise": median(r["rise_pct"] for r in rows),
            "seen50": sum(1 for r in rows if r["after500"]["breach50"]),
            "days50": sum(1 for r in dedup(rows) if r["after500"]["breach50"]),
            "full500": len(full),
            "full50": sum(1 for r in full if r["after500"]["breach50"]),
            "full_dates": len(dedup(full)),
            "full_dates50": sum(1 for r in dedup(full) if r["after500"]["breach50"]),
            "records": len([r for r in dedup(rows) if r["second_record"]]),
            "targets": sum(1 for r in rows if r["target_seen"]),
            "median_observed500": median(r["after500"]["depth_pct"] for r in rows),
            "median_observed90": median(r["after90"]["depth_pct"] for r in rows),
            "over20_90": sum(
                1 for r in rows if r["after90"]["full"] and D(r["after90"]["low"]) < D(".8") * D(r["second_high"])
            ),
        }

    pool = {
        "all": pairs,
        "down50": [r for r in pairs if r["after500"]["breach50"]],
        "no50": [r for r in pairs if not r["after500"]["breach50"]],
        "flat": [r for r in pairs if r["flat"]],
        "wide": [r for r in pairs if r["wide"]],
        "listed": [r for r in pairs if r["listed"]],
        "joint_ath": [r for r in pairs if r["flat"] and r["shakeout"] and r["both_records"]],
    }

    fee = D(".001")

    def unit_ret(sell: D, buy: D) -> float:
        return _pct(sell * (D(1) - fee) ** 2 / buy - D(1))

    touches: List[Dict[str, Any]] = []
    for i in piv:
        if i not in events_set:
            continue
        target = (H[i] * D("1.04")).quantize(D("0.01"), rounding=ROUND_CEILING)
        k = next((k for k in range(i + 26, min(i + 331, N)) if H[k] >= target), None)
        if k is None or prior[k] is None or prior[k] >= target or min(L[i + 1 : k]) > H[i] * D(".88"):
            continue
        touches.append(
            {
                "anchor": days[i],
                "known_after": days[i + 25],
                "touch": days[k],
                "limit": str(target),
                "open": str(O[k]),
                "initial_drop_pct": _depth(min(L[i + 1 : k]), H[i]),
                "depth_next90_pct": _depth(min(L[k + 1 : k + 91]), target),
                "price_return_day90_pct": _ret(C[k + 90], target),
                "first_close_timed": R[k]["close_timed"],
                "btc_day21_pct": unit_ret(target, C[k + 21]),
            }
        )
    touches.sort(key=lambda r: (r["touch"], D(r["limit"])))
    selected: Dict[str, Dict[str, Any]] = {}
    for r in touches:
        selected.setdefault(r["touch"], r)
    one_per_date = list(selected.values())

    by_sig: Dict[int, List[str]] = {}
    for i in events:
        if R[i]["close_timed"]:
            by_sig.setdefault(i + R[i]["first_10_close_day"] + 1, []).append(days[i])

    def follow(h: int) -> List[Dict[str, Any]]:
        res: List[Dict[str, Any]] = []
        ready = 0
        for idx in sorted(by_sig):
            if idx < ready or idx + h > N:
                continue
            ready = idx + h
            res.append(
                {
                    "anchors": by_sig[idx],
                    "signal": days[idx - 1],
                    "sale": days[idx],
                    "sell_open": str(O[idx]),
                    "repurchase": days[idx + h - 1],
                    "buy_close": str(C[idx + h - 1]),
                    "btc_change_pct": unit_ret(O[idx], C[idx + h - 1]),
                }
            )
        return res

    rotations = {str(h): follow(h) for h in (7, 14, 21)}
    close_scenarios: Dict[str, Dict[str, Any]] = {}
    for k, rows in rotations.items():
        vals = [e["btc_change_pct"] for e in rows]
        factor = prod(D(r["sell_open"]) * (D(1) - fee) ** 2 / D(r["buy_close"]) for r in rows)
        close_scenarios[k] = {
            "n": len(vals),
            "end_from_0_1_btc": str(factor * D(".1")),
            "compounded_btc_pct": _pct(factor - D(1)),
            "wins": sum(1 for x in vals if x > 0),
            "median_pct": median(vals),
            "worst_pct": min(vals),
            "best_pct": max(vals),
        }

    # Cycles
    cycle_events: Dict[str, Dict[str, Any]] = {}
    for d in (CYCLE_2017_DAY, CYCLE_2021_DAY, CYCLE_2025_DAY):
        idx = days.index(d)
        cycle_events[d] = {
            "high": str(H[idx]),
            "original500": _forward_window(idx, 500, N, H[idx], days, L),
            "updated500": _forward_window(idx, 500, E, H[idx], days, L),
        }
    a_h, b_h, c_h = [H[days.index(d)] for d in (CYCLE_2017_DAY, CYCLE_2021_DAY, CYCLE_2025_DAY)]
    first_b22 = next(j for j in range(days.index(CYCLE_2025_DAY) + 1, E) if L[j] < b_h * D(".78"))

    # Leverage / Open Interest
    peak_q = D(0)
    peak_v = D(0)
    peak_v_day = ""
    peak_q_day = ""
    derivatives: Dict[int, Dict[str, Any]] = {}
    for d in sorted(oi_data):
        x = oi_data[d]
        q = D(x["peak_qty"][1])
        v = D(x["peak_value"][2])
        if d in intraday_data:
            info = intraday_data[d]
            t0 = info["first_record_minute_ms"]
            settlements = info["settlements"]
            positive = D(settlements[-1][1]) > 0
            cq, cv = peak_q, peak_v
            first_val = first_qty = None
            for minute, qty_s, val_s in x["series"]:
                when = _day_ms(d) + minute * 60000
                paid = [D(f) for k, f in settlements if k <= when]
                if when >= t0 + 60000 and paid and paid[-1] > 0:
                    if D(val_s) > cv and first_val is None:
                        first_val = _utc_iso(when)
                    if D(qty_s) > cq and first_qty is None:
                        first_qty = _utc_iso(when)
                cq = max(cq, D(qty_s))
                cv = max(cv, D(val_s))
            i = days.index(d)
            derivatives[i] = {
                "d": d,
                "valid": x["valid"],
                "breakout_minute": _utc_iso(t0),
                "latest_rate": str(D(settlements[-1][1])),
                "latest_positive": positive,
                "peak_qty": str(q),
                "prior_qty": str(peak_q),
                "peak_value": str(v),
                "prior_value": str(peak_v),
                "record_value": v > peak_v,
                "record_qty": q > peak_q,
                "daily_value_pos": v > peak_v and positive,
                "daily_qty_pos": q > peak_q and positive,
                "after_cross_value": first_val,
                "after_cross_qty": first_qty,
                "close_day": R[i]["first_10_close_day"],
                "close_timed": R[i]["close_timed"],
                "combined": R[i]["combined"],
            }
        if v > peak_v:
            peak_v = v
            peak_v_day = d
        if q > peak_q:
            peak_q = q
            peak_q_day = d

    span = (date(2025, 10, 6) - date(2020, 9, 1)).days + 1
    lev_summary = {
        k: counts([i for i, x in derivatives.items() if x[k]])
        for k in (
            "latest_positive",
            "record_value",
            "record_qty",
            "daily_value_pos",
            "daily_qty_pos",
            "after_cross_value",
            "after_cross_qty",
        )
    }
    lev_summary["without_daily_filter_match"] = counts([i for i, x in derivatives.items() if not x["daily_value_pos"]])

    return {
        "input_days": N,
        "total_days": E,
        "original_cutoff": ORIGINAL_CUTOFF_DAY,
        "audit_cutoff": AUDIT_CUTOFF_DAY,
        "new_ath_after_cut": [days[i] for i in extra],
        "by_year": dict(Counter(days[i][:4] for i in events)),
        "clusters": [{"first": days[a[0]], "last": days[a[-1]], "n": len(a)} for a in clusters],
        "rates": {g: counts(v) for g, v in groups.items()},
        "pivots_count": len(piv),
        "pivots": [
            {"day": days[i], "high": str(H[i]), "confirmed_after_close": days[i + 25], "record": i in events_set}
            for i in piv
        ],
        "pairs_count": len(pairs),
        "pairs": pairs,
        "pair_groups": {k: agg(v) for k, v in pool.items()},
        "listed_seven": pool["listed"],
        "pivot_sensitivity": [
            {
                "require_left25": rl,
                "require_right25": rr,
                "pivots": len(_find_pivots(H, N, rl, rr)),
                "pairs": len(scan(_find_pivots(H, N, rl, rr))),
            }
            for rl in (True, False)
            for rr in (True, False)
        ],
        "target_test": {
            "candidates": len(touches),
            "dates": len(one_per_date),
            "down20_90": sum(1 for x in one_per_date if x["depth_next90_pct"] > 20),
            "btc_gains_21": sum(1 for x in one_per_date if x["btc_day21_pct"] > 0),
            "timer_hits": sum(1 for x in one_per_date if x["first_close_timed"]),
        },
        "forward_targets": {"crossings": touches, "one_per_date": one_per_date},
        "distinct_close_signals": len(by_sig),
        "close_scenarios": close_scenarios,
        "rotations": rotations,
        "cycles": {
            "events": cycle_events,
            "growth_pct": [_ret(b_h, a_h), _ret(c_h, b_h)],
            "extrapolations": [str(c_h * c_h / b_h), str(c_h * b_h / a_h)],
            "past_breach_pct": _depth(D(cycle_events[CYCLE_2021_DAY]["original500"]["low"]), a_h),
            "asof_breach_pct": _depth(D(cycle_events[CYCLE_2025_DAY]["original500"]["low"]), b_h),
            "updated_breach_pct": _depth(D(cycle_events[CYCLE_2025_DAY]["updated500"]["low"]), b_h),
            "first_beyond22": days[first_b22],
            "day500": (date(2025, 10, 6) + timedelta(days=500)).isoformat(),
            "original_close": str(C[N - 1]),
            "updated_close": str(C[E - 1]),
        },
        "leverage": lev_summary,
        "oi_coverage": {
            "days": len(oi_data),
            "expected": span,
            "valid_intervals": sum(x["valid"] for x in oi_data.values()),
            "possible_intervals": 288 * span,
            "complete_days": sum(1 for x in oi_data.values() if x["valid"] == 288),
            "peak_value_usdt": str(peak_v),
            "peak_value_day": peak_v_day,
            "peak_qty_btc": str(peak_q),
            "peak_qty_day": peak_q_day,
        },
        "crosscheck": crosscheck_data,
        "record_days": [R[i] for i in events],
    }


def compute_return_below_prior_ath(
    spot_rows: List[List[str]],
    study_meta: Dict[str, Any],
    extra_same_day_map: Optional[Dict[str, Optional[bool]]] = None,
) -> Dict[str, Any]:
    """Compute Study 2 (5. BTC-Record-High-Study-2026-12-24.pdf) across the FULL live dataset."""
    days, O, H, L, C, prior = _parse_spot(spot_rows)
    E = len(days)
    rec_indices = [i for i in range(1, E) if prior[i] is not None and H[i] > prior[i]]
    rec_set = set(rec_indices)
    no_same_day = set(study_meta.get("no_same_day_dip_after_first_break", []))
    baseline_cutoff = study_meta.get("baseline_cutoff_utc", AUDIT_CUTOFF_DAY)
    extra_map = extra_same_day_map or {}

    records: List[Dict[str, Any]] = []
    for i in rec_indices:
        old_high = prior[i]
        assert old_high is not None
        new_high = H[i]
        close = C[i]
        d_iso = days[i]
        closed_below = close < old_high

        later_idx = next((k for k in range(i + 1, E) if L[k] < old_high), None)
        wait_days = (later_idx - i) if later_idx is not None else None
        later_date = days[later_idx] if later_idx is not None else None

        win_end = min(E, i + 22)
        low_21d = min(L[i + 1 : win_end]) if i + 1 < E else None
        lower_trade_21d = any(L[k] < old_high for k in range(i + 1, win_end))
        lower_close_21d = any(C[k] < old_high for k in range(i + 1, win_end))

        if d_iso <= baseline_cutoff:
            same_day_dip: Optional[bool] = d_iso not in no_same_day
        else:
            same_day_dip = extra_map.get(d_iso)

        if i + 10 < E:
            r1 = _record_window_metrics(i, days, H, L, C, prior, True)
            r1_status = "COMPLETED"
            r1_close_day = r1["first_10_close_day"]
            r1_close_timed = r1["close_timed"]
            r1_low_day = r1["lowest_day"]
            r1_low_timed = r1["low_timed"]
            r1_combined = r1["combined"]
            r1_depth = r1["depth_pct"]
        else:
            r1_status = "PENDING"
            r1_close_day = None
            r1_close_timed = None
            r1_low_day = None
            r1_low_timed = None
            r1_combined = None
            r1_depth = None

        records.append(
            {
                "day": d_iso,
                "old_high": str(old_high),
                "new_high": str(new_high),
                "close": str(close),
                "closed_below_old_high": closed_below,
                "same_day_dip": same_day_dip,
                "wait_days": wait_days,
                "later_date": later_date,
                "low_21d": str(low_21d) if low_21d is not None else None,
                "lower_trade_21d": lower_trade_21d,
                "lower_close_21d": lower_close_21d,
                "window_21d_full": (i + 21) < E,
                "rule1_status": r1_status,
                "rule1_first_10_close_day": r1_close_day,
                "rule1_close_timed": r1_close_timed,
                "rule1_lowest_day": r1_low_day,
                "rule1_low_timed": r1_low_timed,
                "rule1_combined": r1_combined,
                "rule1_depth_pct": r1_depth,
                "is_new_post_audit": d_iso > baseline_cutoff,
            }
        )

    total = len(records)
    returned_rows = [r for r in records if r["wait_days"] is not None]
    pending_rows = [r for r in records if r["wait_days"] is None]
    closed_below_rows = [r for r in records if r["closed_below_old_high"]]
    closed_above_rows = [r for r in records if not r["closed_below_old_high"]]
    max_wait_row = max(returned_rows, key=lambda r: r["wait_days"]) if returned_rows else None
    same_day_known = [r for r in records if r["same_day_dip"] is not None]

    def _split_stats(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        n = len(rows)
        lt = sum(1 for r in rows if r["lower_trade_21d"])
        lc = sum(1 for r in rows if r["lower_close_21d"])
        return {
            "n": n,
            "lower_trade_21d": lt,
            "lower_trade_21d_pct": round(100 * lt / n, 1) if n else 0.0,
            "lower_close_21d": lc,
            "lower_close_21d_pct": round(100 * lc / n, 1) if n else 0.0,
        }

    return {
        "total_records": total,
        "returned_next_day": sum(1 for r in returned_rows if r["wait_days"] == 1),
        "returned_7d": sum(1 for r in returned_rows if r["wait_days"] <= 7),
        "returned_21d": sum(1 for r in returned_rows if r["wait_days"] <= 21),
        "returned_365d": sum(1 for r in returned_rows if r["wait_days"] <= 365),
        "returned_eventually": len(returned_rows),
        "pending_count": len(pending_rows),
        "pending_records": pending_rows,
        "over_1y_count": sum(1 for r in returned_rows if r["wait_days"] > 365),
        "over_1y_records": [r for r in returned_rows if r["wait_days"] > 365],
        "same_day_dip_count": sum(1 for r in same_day_known if r["same_day_dip"]),
        "same_day_dip_known": len(same_day_known),
        "max_wait": (
            {"day": max_wait_row["day"], "old_high": max_wait_row["old_high"], "wait_days": max_wait_row["wait_days"], "later_date": max_wait_row["later_date"]}
            if max_wait_row
            else None
        ),
        "by_breakout_close": {
            "closed_below_old_high": _split_stats(closed_below_rows),
            "closed_above_old_high": _split_stats(closed_above_rows),
            "all": _split_stats(records),
        },
        "bitstamp_counterexample": study_meta.get("bitstamp_counterexample", {}),
        "records": records,
    }


def compute_live_monitor(
    spot_rows: List[List[str]],
    derivatives_live: Dict[str, Any],
    baseline_audit: Dict[str, Any],
    return_study: Dict[str, Any],
) -> Dict[str, Any]:
    """Compute live rolling ATH & Crash monitoring state through the latest closed UTC candle."""
    days, O, H, L, C, prior = _parse_spot(spot_rows)
    E = len(days)
    last_i = E - 1
    rec_indices = [i for i in range(1, E) if prior[i] is not None and H[i] > prior[i]]
    rec_set = set(rec_indices)

    ath_i = rec_indices[-1] if rec_indices else 0
    ath_day = days[ath_i]
    ath_high = H[ath_i]
    ath_close = C[ath_i]
    ath_prior_high = prior[ath_i]
    days_since_ath = last_i - ath_i

    latest_close = C[last_i]
    prev_close = C[last_i - 1] if last_i > 0 else O[last_i]
    daily_change_pct = _ret(latest_close, prev_close)

    # Prior cycle ATH reference (2021-11-10 $69,000 unless a newer >180d cycle cluster completed above it)
    prior_cycle_day = CYCLE_2021_DAY
    prior_cycle_high = CYCLE_2021_HIGH
    if ath_day > "2026-04-04" and ath_high > D("126199.63"):
        # If BTC starts a new cycle >180d after 2025-10-06, prior cycle ATH becomes 2025-10-06
        prior_cycle_day = CYCLE_2025_DAY
        prior_cycle_high = H[days.index(CYCLE_2025_DAY)]

    post_ath_slice_idx = list(range(ath_i + 1, E))
    if post_ath_slice_idx:
        lo_idx = min(post_ath_slice_idx, key=L.__getitem__)
        post_ath_low = L[lo_idx]
        post_ath_low_date = days[lo_idx]
        post_ath_max_dd_pct = _depth(post_ath_low, ath_high)
        breach_below_prior_cycle_pct = _depth(post_ath_low, prior_cycle_high)
        first_below_22 = next((j for j in post_ath_slice_idx if L[j] < prior_cycle_high * D(".78")), None)
    else:
        post_ath_low = L[last_i]
        post_ath_low_date = days[last_i]
        post_ath_max_dd_pct = _depth(L[last_i], ath_high)
        breach_below_prior_cycle_pct = _depth(L[last_i], prior_cycle_high)
        first_below_22 = None

    day500_date = (date.fromisoformat(ath_day) + timedelta(days=500)).isoformat()
    days_to_day500 = (date.fromisoformat(day500_date) - date.fromisoformat(days[last_i])).days

    # Rule 1 live 10-day timer anchored on standing ATH day
    close_10_level = (ath_close * D(".90")).quantize(D("0.01"))
    wick_17_level = (ath_high * D(".83")).quantize(D("0.01"))
    wick_44_level = (ath_high * D(".56")).quantize(D("0.01"))
    timer_active = 0 <= days_since_ath <= 10
    elapsed_end = min(10, days_since_ath)
    first_10_close_day = None
    first_17_low_day = None
    deepest_10d_day = None
    deepest_10d_low = None
    deepest_10d_depth = None
    if elapsed_end >= 1:
        first_10_close_day = _first_le(ath_i, C, ath_close * D(".90"), elapsed_end)
        first_17_low_day = _first_le(ath_i, L, ath_high * D(".83"), elapsed_end)
        d_idx = min(range(1, elapsed_end + 1), key=lambda k: L[ath_i + k])
        deepest_10d_day = d_idx
        deepest_10d_low = L[ath_i + d_idx]
        deepest_10d_depth = _depth(deepest_10d_low, ath_high)

    close_timed_hit = first_10_close_day is not None and 3 <= first_10_close_day <= 8
    low_timed_hit = (
        deepest_10d_day is not None
        and 4 <= deepest_10d_day <= 9
        and deepest_10d_low is not None
        and deepest_10d_low <= ath_high * D(".83")
    )

    # Live 25-day pivots & active +4% resting order watch
    piv_live = _find_pivots(H, E, True, True)
    recent_pivots = [
        {
            "day": days[i],
            "high": str(H[i]),
            "confirmed_after_close": days[i + 25],
            "is_record": i in rec_set,
        }
        for i in piv_live[-5:]
    ]
    trailing_start = max(0, E - 25)
    trailing_peak_idx = max(range(trailing_start, E), key=H.__getitem__)
    unconfirmed_candidate = {
        "day": days[trailing_peak_idx],
        "high": str(H[trailing_peak_idx]),
        "days_until_confirmed": 25 - (last_i - trailing_peak_idx),
        "is_record": trailing_peak_idx in rec_set,
    }

    active_4pct_orders: List[Dict[str, Any]] = []
    for i in piv_live:
        if i not in rec_set or (last_i - i) > 330:
            continue
        target = (H[i] * D("1.04")).quantize(D("0.01"), rounding=ROUND_CEILING)
        if target <= ath_high:
            continue
        min_since = min(L[i + 1 : E])
        dipped_12 = min_since <= H[i] * D(".88")
        active_4pct_orders.append(
            {
                "anchor_day": days[i],
                "anchor_high": str(H[i]),
                "target_4pct": str(target),
                "dipped_12pct": dipped_12,
                "min_since_depth_pct": _depth(min_since, H[i]),
                "expires_day": (date.fromisoformat(days[i]) + timedelta(days=330)).isoformat(),
            }
        )

    # Latest record day failed breakout check
    latest_rec = return_study["records"][-1] if return_study["records"] else None
    failed_breakout_recent = bool(
        latest_rec and latest_rec["closed_below_old_high"] and days_since_ath <= 21
    )

    # Posture classification
    dd_close_pct = _depth(latest_close, ath_high)
    if timer_active and close_timed_hit:
        posture = {
            "code": "ATH_FLUSH_ALERT",
            "label": "ATH FLUSH ALERT",
            "severity": "high",
            "summary": (
                f"Active Day {days_since_ath}/10 post-ATH window: a −10% closing drop already printed on Day {first_10_close_day}. "
                "Heightened leverage-flush risk; note this is a risk warning, not a validated auto-sell signal."
            ),
        }
    elif timer_active:
        posture = {
            "code": "ATH_TIMER_WATCH",
            "label": "10D TIMER ACTIVE",
            "severity": "warn",
            "summary": (
                f"Standing ATH ({ath_day} UTC, ${ath_high:,.2f}) is within the 10-day post-ATH flush window (Day {days_since_ath}/10). "
                f"Watch −10% close ≤ ${close_10_level:,.2f} (days 3–8) and −17% wick ≤ ${wick_17_level:,.2f} (days 4–9)."
            ),
        }
    elif failed_breakout_recent:
        posture = {
            "code": "FAILED_BREAKOUT_WATCH",
            "label": "FAILED BREAKOUT WATCH",
            "severity": "warn",
            "summary": (
                f"Recent record day ({ath_day} UTC) closed below prior ATH (${ath_prior_high:,.2f}). "
                "Historically 49/49 such days traded below the prior ATH within 21 days (43/49 closed below)."
            ),
        }
    elif H[last_i] >= ath_high * D(".95"):
        posture = {
            "code": "ATH_APPROACH",
            "label": "ATH APPROACH (<5%)",
            "severity": "info",
            "summary": (
                f"Price is within 5% of the standing ATH (${ath_high:,.2f} on {ath_day} UTC). "
                "Prepare to monitor the 10-day flush timer and breakout-day close if a new record prints."
            ),
        }
    elif dd_close_pct >= 50.0:
        posture = {
            "code": "POST_ATH_DEEP_DRAWDOWN",
            "label": "DEEP DRAWDOWN (≥50%)",
            "severity": "warn",
            "summary": (
                f"Spot close ${latest_close:,.2f} is −{dd_close_pct:.2f}% below the {ath_day} UTC ATH (${ath_high:,.2f}); "
                f"timer is STANDBY. Post-ATH trough ${post_ath_low:,.2f} ({post_ath_low_date} UTC) breached "
                f"the prior cycle ATH (${prior_cycle_high:,.2f}) by −{breach_below_prior_cycle_pct:.2f}%."
            ),
        }
    else:
        posture = {
            "code": "POST_ATH_DRAWDOWN",
            "label": "MONITORING / STANDBY",
            "severity": "info",
            "summary": (
                f"Spot close ${latest_close:,.2f} is −{dd_close_pct:.2f}% below the {ath_day} UTC ATH (${ath_high:,.2f}); "
                "10-day timer is STANDBY until a new daily high exceeds the standing record."
            ),
        }

    # Historical peak OI comparison
    hist_peak_oi_val = D(baseline_audit["oi_coverage"]["peak_value_usdt"])
    bv_metrics = derivatives_live.get("binance_vision_metrics", {})
    okx_proxy = derivatives_live.get("okx_proxy", {})
    bv_vs_peak_pct = None
    if bv_metrics.get("ok") and bv_metrics.get("peak_value_usdt") and hist_peak_oi_val > 0:
        bv_vs_peak_pct = _ret(D(bv_metrics["peak_value_usdt"]), hist_peak_oi_val)

    # 7-row Rule Matrix combining Study 1 (1.2.1 PDF) + Study 2 (5. PDF)
    rule_matrix = [
        {
            "id": "R1-CLOSE",
            "name": "−10% close in days 3–8 post-ATH",
            "verdict": "UNRELIABLE",
            "verdict_class": "sev-bad",
            "audit_evidence": "27/106 (25.5%) vs 358/3,224 (11.1%) other days (~2.3× elevated risk)",
            "live_status": (
                f"ACTIVE Day {days_since_ath}/10 · trigger ≤ ${close_10_level:,.2f}"
                if timer_active
                else f"STANDBY (Day {days_since_ath}; last ATH {ath_day}: D{first_10_close_day})"
            ),
        },
        {
            "id": "R1-BOTH",
            "name": "−10% close (D3–8) + ≥17% low (D4–9)",
            "verdict": "UNRELIABLE",
            "verdict_class": "sev-bad",
            "audit_evidence": "18/106 (17.0%) vs 184/3,224 (5.7%); 17/106 with strict 44% cap",
            "live_status": (
                f"ACTIVE · low ≤ ${wick_17_level:,.2f} (cap ${wick_44_level:,.2f})"
                if timer_active
                else f"STANDBY (last ATH {ath_day} hit D5/D4 −19.2%)"
            ),
        },
        {
            "id": "R1-OI",
            "name": "Record notional OI + positive funding",
            "verdict": "UNRELIABLE",
            "verdict_class": "sev-bad",
            "audit_evidence": "11/40 (27.5%) timed close; 4/40 (10.0%) both; 0 cases in BTC-unit OI",
            "live_status": (
                f"BV OI {bv_metrics['date_utc']}: ${float(bv_metrics['peak_value_usdt'])/1e9:.2f}B ({bv_vs_peak_pct:+.1f}% vs $12.77B peak)"
                if bv_metrics.get("ok")
                else "DATA UNAVAILABLE — unverified"
            ),
        },
        {
            "id": "R2-PIVOT",
            "name": "Rounded / multiple tops (25-day pivots)",
            "verdict": "PARTIAL",
            "verdict_class": "sev-warn",
            "audit_evidence": "38 pivots / 61 pairs; 25 future days needed to confirm peak",
            "live_status": (
                f"Latest confirmed: {recent_pivots[-1]['day']} (${float(recent_pivots[-1]['high']):,.2f}); "
                f"trailing peak {unconfirmed_candidate['day']} ({unconfirmed_candidate['days_until_confirmed']}d left)"
                if recent_pivots
                else "No confirmed pivots"
            ),
        },
        {
            "id": "R3-FLAT",
            "name": "Flat double top (+1–6%) / +4% partial sell",
            "verdict": "FAILED +4%",
            "verdict_class": "sev-bad",
            "audit_evidence": "Only 2/7 listed peaks reached +4%; 5 forward dates had 2/5 >20% 90d drops",
            "live_status": (
                f"{len(active_4pct_orders)} active +4% watch order(s)"
                if active_4pct_orders
                else "0 active +4% watch orders above standing ATH"
            ),
        },
        {
            "id": "R4-DIM",
            "name": "Diminishing cycle returns",
            "verdict": "INSUFFICIENT",
            "verdict_class": "sev-warn",
            "audit_evidence": "+248.5% (2017→2021), +82.9% (2021→2025); n = 2 cycles",
            "live_status": "Reference only — cannot anchor $175K / $230K / $265K / $440K",
        },
        {
            "id": "R5-FLOOR",
            "name": "16–22% floor below prior cycle ATH",
            "verdict": "INVALIDATED",
            "verdict_class": "sev-bad",
            "audit_evidence": f"Implied $53,820–$57,960 floor broke on {baseline_audit['cycles']['first_beyond22']} UTC",
            "live_status": (
                f"BREACHED −{breach_below_prior_cycle_pct:.2f}% below ${prior_cycle_high:,.0f} "
                f"(low ${post_ath_low:,.2f} on {post_ath_low_date} UTC)"
            ),
        },
        {
            "id": "S2-RET",
            "name": "Eventually falls below previous ATH",
            "verdict": "STRONG EMPIRICAL",
            "verdict_class": "sev-ok",
            "audit_evidence": (
                f"{return_study['returned_eventually']}/{return_study['total_records']} Binance UTC days "
                f"({return_study['returned_21d']}/{return_study['total_records']} in 21d; max {return_study['max_wait']['wait_days']}d); "
                "Bitstamp 2017-05-01 $1,374 exception"
            ),
            "live_status": (
                f"{return_study['pending_count']} pending record(s)"
                if return_study["pending_count"]
                else f"0 pending (latest {ath_day} returned in {latest_rec['wait_days']}d)"
            ),
        },
        {
            "id": "S2-FAIL",
            "name": "Confirmed failed breakout (close < old ATH)",
            "verdict": "HIGH INTEREST",
            "verdict_class": "sev-info",
            "audit_evidence": (
                f"{return_study['by_breakout_close']['closed_below_old_high']['lower_trade_21d']}/"
                f"{return_study['by_breakout_close']['closed_below_old_high']['n']} traded lower in 21d "
                f"({return_study['by_breakout_close']['closed_below_old_high']['lower_close_21d']} closed lower)"
            ),
            "live_status": (
                "ACTIVE — recent record closed below prior ATH"
                if failed_breakout_recent
                else f"Inactive (last record {ath_day} closed below prior ATH, returned D{latest_rec['wait_days']})"
                if latest_rec and latest_rec["closed_below_old_high"]
                else "Inactive"
            ),
        },
    ]

    # Chart series (last 180 closed UTC days)
    chart_start = max(0, E - 180)
    piv_set = set(piv_live)
    chart_series = [
        {
            "d": days[i],
            "o": float(O[i]),
            "h": float(H[i]),
            "l": float(L[i]),
            "c": float(C[i]),
            "is_pivot": i in piv_set,
            "is_ath": i in rec_set,
        }
        for i in range(chart_start, E)
    ]

    recent_candles = [
        {
            "day": days[i],
            "open": str(O[i]),
            "high": str(H[i]),
            "low": str(L[i]),
            "close": str(C[i]),
            "change_pct": _ret(C[i], C[i - 1]) if i > 0 else 0.0,
            "vs_ath_pct": -_depth(C[i], ath_high),
            "is_ath": i in rec_set,
        }
        for i in range(max(0, E - 30), E)
    ]
    recent_candles.reverse()

    new_ath_after_audit = [days[i] for i in rec_indices if days[i] > AUDIT_CUTOFF_DAY]

    return {
        "latest_day_utc": days[last_i],
        "latest_open": str(O[last_i]),
        "latest_high": str(H[last_i]),
        "latest_low": str(L[last_i]),
        "latest_close": str(latest_close),
        "daily_change_pct": daily_change_pct,
        "ath_day_utc": ath_day,
        "ath_high": str(ath_high),
        "ath_close": str(ath_close),
        "ath_prior_high": str(ath_prior_high) if ath_prior_high is not None else None,
        "drawdown_from_ath_close_pct": dd_close_pct,
        "drawdown_from_ath_low_pct": _depth(L[last_i], ath_high),
        "pct_to_ath": _ret(ath_high, latest_close),
        "days_since_ath": days_since_ath,
        "prior_cycle_ath_day": prior_cycle_day,
        "prior_cycle_ath_usd": str(prior_cycle_high),
        "latest_vs_prior_cycle_ath_pct": _ret(latest_close, prior_cycle_high),
        "post_ath_low": str(post_ath_low),
        "post_ath_low_date": post_ath_low_date,
        "post_ath_max_drawdown_pct": post_ath_max_dd_pct,
        "breach_below_prior_cycle_pct": breach_below_prior_cycle_pct,
        "first_below_prior_cycle_22_date": days[first_below_22] if first_below_22 is not None else None,
        "cycle_day500_date": day500_date,
        "days_to_day500": days_to_day500,
        "new_ath_since_audit_cutoff": new_ath_after_audit,
        "rule1_timer": {
            "active": timer_active,
            "days_elapsed": days_since_ath,
            "window_days": 10,
            "anchor_day": ath_day,
            "anchor_high": str(ath_high),
            "anchor_close": str(ath_close),
            "close_10pct_level": str(close_10_level),
            "wick_17pct_level": str(wick_17_level),
            "wick_44pct_level": str(wick_44_level),
            "first_10_close_day": first_10_close_day,
            "first_10_close_date": days[ath_i + first_10_close_day] if first_10_close_day is not None else None,
            "first_17_low_day": first_17_low_day,
            "deepest_10d_day": deepest_10d_day,
            "deepest_10d_low": str(deepest_10d_low) if deepest_10d_low is not None else None,
            "deepest_10d_depth_pct": deepest_10d_depth,
            "close_timed_hit": close_timed_hit,
            "low_timed_hit": low_timed_hit,
        },
        "pivots_live_count": len(piv_live),
        "recent_pivots": recent_pivots,
        "unconfirmed_candidate_peak": unconfirmed_candidate,
        "active_4pct_orders": active_4pct_orders,
        "failed_breakout_recent": failed_breakout_recent,
        "derivatives": {
            "binance_vision_metrics": bv_metrics,
            "binance_vision_vs_hist_peak_pct": bv_vs_peak_pct,
            "hist_peak_oi_usdt": str(hist_peak_oi_val),
            "hist_peak_oi_day": baseline_audit["oi_coverage"]["peak_value_day"],
            "okx_proxy": okx_proxy,
        },
        "posture": posture,
        "rule_matrix": rule_matrix,
        "chart_series_180d": chart_series,
        "recent_candles_30d": recent_candles,
        "total_live_days": E,
    }


def build_full_report(
    spot_rows: List[List[str]],
    oi_data: Dict[str, Any],
    intraday_data: Dict[str, Any],
    crosscheck_data: Dict[str, Any],
    study_meta: Dict[str, Any],
    derivatives_live: Dict[str, Any],
    feed_status: Dict[str, Any],
    pack_number: int,
    evaluated_ts: Dict[str, str],
    next_run_ts: Dict[str, str],
    extra_same_day_map: Optional[Dict[str, Optional[bool]]] = None,
) -> Dict[str, Any]:
    baseline = compute_baseline_audit(spot_rows, oi_data, intraday_data, crosscheck_data)
    return_study = compute_return_below_prior_ath(spot_rows, study_meta, extra_same_day_map=extra_same_day_map)
    live = compute_live_monitor(spot_rows, derivatives_live, baseline, return_study)
    return {
        "schema_version": "1.0.0",
        "pack_number": pack_number,
        "evaluated_at": evaluated_ts,
        "next_scheduled_run": next_run_ts,
        "feeds": feed_status,
        "live": live,
        "baseline_audit": baseline,
        "return_study": return_study,
    }
