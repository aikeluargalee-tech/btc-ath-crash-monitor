"""Render BTC ATH & Crash Monitor report into:
- docs/index.html (Dark Telemetry Dashboard with Copy Data Packet, Live Browser Spot, SVG chart, Sortable tables)
- docs/data/latest.json (Compact public JSON snapshot)
- docs/.nojekyll
- README.md live status block (<!-- LIVE_STATUS_START/END -->)
- GITHUB_STEP_SUMMARY (when running in GitHub Actions)
"""
from __future__ import annotations

import html
import json
import os
from pathlib import Path
from typing import Any, Dict, List

BASE_DIR = Path(__file__).resolve().parent.parent
REPO_URL = "https://github.com/aikeluargalee-tech/btc-ath-crash-monitor"
PAGES_URL = "https://aikeluargalee-tech.github.io/btc-ath-crash-monitor/"
WORKFLOW_URL = f"{REPO_URL}/actions/workflows/ath_monitor.yml"

README_START = "<!-- LIVE_STATUS_START -->"
README_END = "<!-- LIVE_STATUS_END -->"


def _esc(val: Any) -> str:
    return html.escape(str(val), quote=True)


def _fmt_usd(val: Any, decimals: int = 2) -> str:
    if val is None or val == "":
        return "—"
    return f"${float(val):,.{decimals}f}"


def _fmt_signed_pct(val: Any, decimals: int = 2) -> str:
    if val is None or val == "":
        return "—"
    return f"{float(val):+.{decimals}f}%"


def _fmt_billions(val: Any) -> str:
    if val is None or val == "":
        return "DATA UNAVAILABLE — unverified"
    return f"${float(val) / 1e9:.2f}B"


def _sev_class(sev: str) -> str:
    return {
        "high": "sev-bad",
        "bad": "sev-bad",
        "warn": "sev-warn",
        "ok": "sev-ok",
        "info": "sev-info",
    }.get(sev, "sev-muted")


def build_price_chart_svg(live: Dict[str, Any]) -> str:
    """Build accessible inline SVG chart of last 180 closed UTC daily candles."""
    series = live.get("chart_series_180d") or []
    if len(series) < 2:
        return '<p class="muted">Insufficient candle history to draw chart.</p>'

    w, h = 960, 290
    pad_l, pad_r, pad_t, pad_b = 70, 22, 22, 34
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    lows = [p["l"] for p in series]
    highs = [p["h"] for p in series]
    y_min = min(lows)
    y_max = max(highs)
    prior_cycle = float(live["prior_cycle_ath_usd"])
    post_ath_low = float(live["post_ath_low"])
    ath_high = float(live["ath_high"])

    # Include reference lines only if within 35% of the visible window so y-scale stays crisp
    for ref in (prior_cycle, post_ath_low, ath_high):
        if ref >= y_min * 0.65 and ref <= y_max * 1.35:
            y_min = min(y_min, ref)
            y_max = max(y_max, ref)

    span = max(y_max - y_min, 1.0)
    y_min -= span * 0.06
    y_max += span * 0.08
    span = y_max - y_min

    def x_at(idx: int) -> float:
        return pad_l + (idx / (len(series) - 1)) * plot_w

    def y_at(price: float) -> float:
        return pad_t + (1.0 - (price - y_min) / span) * plot_h

    # Grid lines (4 ticks)
    grid_parts: List[str] = []
    for k in range(5):
        frac = k / 4
        price = y_min + frac * span
        y = y_at(price)
        grid_parts.append(
            f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w - pad_r}" y2="{y:.1f}" '
            f'stroke="var(--border)" stroke-width="1" stroke-dasharray="3,4" />'
            f'<text x="{pad_l - 8}" y="{y + 4:.1f}" text-anchor="end" '
            f'fill="var(--muted)" font-size="11" font-family="ui-monospace,Consolas,monospace">'
            f'${price / 1000:.0f}k</text>'
        )

    # X-axis labels (start, quarter, mid, 3/4, end)
    x_labels: List[str] = []
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        idx = int(round(frac * (len(series) - 1)))
        x = x_at(idx)
        d_short = series[idx]["d"]
        anchor = "start" if frac == 0 else ("end" if frac == 1 else "middle")
        x_labels.append(
            f'<text x="{x:.1f}" y="{h - 10}" text-anchor="{anchor}" '
            f'fill="var(--muted)" font-size="11" font-family="ui-monospace,Consolas,monospace">'
            f'{_esc(d_short)}</text>'
        )

    # High-low shaded band
    upper = [f"{x_at(i):.1f},{y_at(p['h']):.1f}" for i, p in enumerate(series)]
    lower = [f"{x_at(i):.1f},{y_at(series[i]['l']):.1f}" for i in range(len(series) - 1, -1, -1)]
    band_d = "M " + " L ".join(upper + lower) + " Z"
    close_pts = " ".join(f"{x_at(i):.1f},{y_at(p['c']):.1f}" for i, p in enumerate(series))

    # Reference lines
    ref_lines: List[str] = []
    for label, val, color in (
        (f"Prior Cycle ATH ${prior_cycle:,.0f}", prior_cycle, "var(--amber)"),
        (f"Post-ATH Low ${post_ath_low:,.0f}", post_ath_low, "var(--red)"),
        (f"Standing ATH ${ath_high:,.0f}", ath_high, "var(--green)"),
    ):
        if y_min <= val <= y_max:
            y = y_at(val)
            ref_lines.append(
                f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w - pad_r}" y2="{y:.1f}" '
                f'stroke="{color}" stroke-width="1.5" stroke-dasharray="6,4" opacity="0.85" />'
                f'<text x="{w - pad_r - 4}" y="{max(pad_t + 12, y - 5):.1f}" text-anchor="end" '
                f'fill="{color}" font-size="11" font-weight="600" '
                f'font-family="ui-monospace,Consolas,monospace">{_esc(label)}</text>'
            )

    # Pivot markers
    markers: List[str] = []
    for i, p in enumerate(series):
        if p["is_pivot"]:
            markers.append(
                f'<circle cx="{x_at(i):.1f}" cy="{y_at(p["h"]):.1f}" r="4.5" '
                f'fill="var(--amber)" stroke="var(--bg)" stroke-width="1.5">'
                f'<title>25d Pivot {_esc(p["d"])}: {_fmt_usd(p["h"])}</title></circle>'
            )
        if p["is_ath"]:
            markers.append(
                f'<circle cx="{x_at(i):.1f}" cy="{y_at(p["h"]):.1f}" r="5" '
                f'fill="var(--green)" stroke="var(--bg)" stroke-width="1.5">'
                f'<title>New ATH {_esc(p["d"])}: {_fmt_usd(p["h"])}</title></circle>'
            )

    # Latest close dot
    last_x = x_at(len(series) - 1)
    last_y = y_at(series[-1]["c"])
    last_dot = (
        f'<circle cx="{last_x:.1f}" cy="{last_y:.1f}" r="4" '
        f'fill="var(--blue)" stroke="var(--bg)" stroke-width="1.5" />'
    )

    desc = (
        f"Binance BTC/USDT daily high-low band and close line from {series[0]['d']} "
        f"to {series[-1]['d']} UTC. Latest close {_fmt_usd(live['latest_close'])}."
    )
    return (
        f'<svg class="chart-svg" viewBox="0 0 {w} {h}" role="img" '
        f'aria-labelledby="chart-title chart-desc" xmlns="http://www.w3.org/2000/svg">'
        f'<title id="chart-title">BTC/USDT 180-Day Daily Close &amp; Range (UTC)</title>'
        f'<desc id="chart-desc">{_esc(desc)}</desc>'
        + "".join(grid_parts)
        + f'<path d="{band_d}" fill="rgba(56,189,248,0.14)" />'
        + f'<polyline points="{close_pts}" fill="none" stroke="var(--blue)" stroke-width="2" stroke-linejoin="round" />'
        + "".join(ref_lines)
        + "".join(markers)
        + last_dot
        + "".join(x_labels)
        + "</svg>"
    )


def build_data_packet(report: Dict[str, Any]) -> str:
    """Build structured Markdown + compact JSON AI Data Packet for interactive Q&A."""
    pack_no = report["pack_number"]
    ev = report["evaluated_at"]
    nxt = report["next_scheduled_run"]
    live = report["live"]
    base = report["baseline_audit"]
    ret = report["return_study"]
    feeds = report["feeds"]
    t = live["rule1_timer"]
    bv = live["derivatives"]["binance_vision_metrics"]
    okx = live["derivatives"]["okx_proxy"]

    bv_line = (
        f"Peak {_fmt_billions(bv['peak_value_usdt'])} ({float(bv['peak_qty_btc']):,.0f} BTC) on {bv['date_utc']} UTC "
        f"({_fmt_signed_pct(live['derivatives']['binance_vision_vs_hist_peak_pct'], 1)} vs hist peak {_fmt_billions(live['derivatives']['hist_peak_oi_usdt'])} on {live['derivatives']['hist_peak_oi_day']})"
        if bv.get("ok")
        else bv.get("error", "DATA UNAVAILABLE — unverified")
    )
    okx_oi_str = (
        f"{_fmt_billions(okx['oi_usd'])} ({float(okx['oi_coin_btc']):,.0f} BTC, 24h {_fmt_signed_pct(okx['oi_change_24h_pct'], 2)}) on {okx['oi_date_utc']} UTC"
        if okx.get("oi_ok")
        else "DATA UNAVAILABLE — unverified"
    )
    okx_fr_str = (
        f"{_fmt_signed_pct(okx['latest_funding_pct'], 4)}/8h (positive={okx['funding_positive']}) at {okx['latest_funding_time_utc']}"
        if okx.get("funding_ok")
        else "DATA UNAVAILABLE — unverified"
    )

    last7 = live["recent_candles_30d"][:7]
    last7_lines = [
        f"  {c['day']} | O={float(c['open']):,.2f} H={float(c['high']):,.2f} L={float(c['low']):,.2f} C={float(c['close']):,.2f} ({_fmt_signed_pct(c['change_pct'], 2)}, vs ATH {_fmt_signed_pct(c['vs_ath_pct'], 2)})"
        for c in last7
    ]

    rule_lines = [
        f"- [{r['verdict']}] {r['id']} ({r['name']}): {r['live_status']} | Audit: {r['audit_evidence']}"
        for r in live["rule_matrix"]
    ]

    split = ret["by_breakout_close"]
    machine_json = {
        "pack_number": pack_no,
        "snapshot_utc": ev["iso_utc"],
        "snapshot_dual": ev["dual"],
        "last_closed_day_utc": live["latest_day_utc"],
        "spot_source": feeds["spot"]["source"],
        "posture_code": live["posture"]["code"],
        "latest_close": float(live["latest_close"]),
        "daily_change_pct": live["daily_change_pct"],
        "ath_day_utc": live["ath_day_utc"],
        "ath_high": float(live["ath_high"]),
        "ath_close": float(live["ath_close"]),
        "drawdown_from_ath_close_pct": live["drawdown_from_ath_close_pct"],
        "pct_to_ath": live["pct_to_ath"],
        "days_since_ath": live["days_since_ath"],
        "prior_cycle_ath_day": live["prior_cycle_ath_day"],
        "prior_cycle_ath_usd": float(live["prior_cycle_ath_usd"]),
        "latest_vs_prior_cycle_ath_pct": live["latest_vs_prior_cycle_ath_pct"],
        "post_ath_low": float(live["post_ath_low"]),
        "post_ath_low_date": live["post_ath_low_date"],
        "breach_below_prior_cycle_pct": live["breach_below_prior_cycle_pct"],
        "cycle_day500_date": live["cycle_day500_date"],
        "days_to_day500": live["days_to_day500"],
        "rule1_timer": {
            "active": t["active"],
            "days_elapsed": t["days_elapsed"],
            "close_10pct_level": float(t["close_10pct_level"]),
            "wick_17pct_level": float(t["wick_17pct_level"]),
            "wick_44pct_level": float(t["wick_44pct_level"]),
            "first_10_close_day": t["first_10_close_day"],
            "close_timed_hit": t["close_timed_hit"],
            "low_timed_hit": t["low_timed_hit"],
        },
        "active_4pct_orders": len(live["active_4pct_orders"]),
        "failed_breakout_recent": live["failed_breakout_recent"],
        "derivatives": {
            "binance_vision_oi_date": bv.get("date_utc"),
            "binance_vision_peak_oi_usdt": float(bv["peak_value_usdt"]) if bv.get("ok") else None,
            "okx_oi_usd": float(okx["oi_usd"]) if okx.get("oi_ok") else None,
            "okx_oi_coin_btc": float(okx["oi_coin_btc"]) if okx.get("oi_ok") else None,
            "okx_funding_8h_pct": okx.get("latest_funding_pct"),
            "okx_funding_positive": okx.get("funding_positive"),
        },
        "audit_baselines": {
            "ath_records_orig": base["rates"]["ath"]["n"],
            "close_timed_ath": base["rates"]["ath"]["close_timed"],
            "close_timed_other": base["rates"]["other"]["close_timed"],
            "other_days": base["rates"]["other"]["n"],
            "both_timed_ath": base["rates"]["ath"]["combined"],
            "both_timed_other": base["rates"]["other"]["combined"],
            "both_capped_ath": base["rates"]["ath"]["combined_capped"],
            "oi_pos_funding_close_timed": base["leverage"]["daily_value_pos"]["close_timed"],
            "oi_pos_funding_both": base["leverage"]["daily_value_pos"]["combined"],
            "oi_pos_funding_n": base["leverage"]["daily_value_pos"]["n"],
            "rotation_end_btc_0_1": {
                "7d": round(float(base["close_scenarios"]["7"]["end_from_0_1_btc"]), 6),
                "14d": round(float(base["close_scenarios"]["14"]["end_from_0_1_btc"]), 6),
                "21d": round(float(base["close_scenarios"]["21"]["end_from_0_1_btc"]), 6),
            },
            "study2_return_total": ret["total_records"],
            "study2_returned_eventually": ret["returned_eventually"],
            "study2_returned_21d": ret["returned_21d"],
            "study2_over_1y": ret["over_1y_count"],
            "study2_max_wait_days": ret["max_wait"]["wait_days"] if ret.get("max_wait") else None,
            "study2_failed_close_21d": f"{split['closed_below_old_high']['lower_trade_21d']}/{split['closed_below_old_high']['n']}",
            "study2_held_close_21d": f"{split['closed_above_old_high']['lower_trade_21d']}/{split['closed_above_old_high']['n']}",
        },
    }

    lines = [
        "You are reviewing a live BTC/USDT ATH & Crash Monitor Data Packet (risk-monitoring framework, NOT a validated auto-sell strategy).",
        "Rules for your analysis:",
        "- Display all timestamps strictly in UTC and SGT (UTC+8). Never use generic 'local' time or other timezones.",
        "- Zero fabrication: treat any DATA UNAVAILABLE — unverified item as unknown (never $0 or guessed).",
        "- Keep audit caveats front and center: major tops are obvious only in hindsight; 106/106 Binance return-below-prior-ATH has 6 waits >1 year (max 549d) and an older Bitstamp 2017-05-01 $1,374.00 counterexample.",
        "- Distinguish closed UTC daily candle metrics from intraday live browser spot.",
        "",
        "Suggested Interactive Q&A Tasks:",
        "1. Summarize current posture, distance from standing ATH, and status vs the prior cycle ATH ($69,000) in 3 crisp bullets.",
        "2. Explain whether the Rule 1 10-day timer or any +4% / failed-breakout watch is active, and list exact price triggers to monitor next.",
        "3. Compare current OI/funding context against the audited historical peak ($12.77B on 2025-10-05) and base rates.",
        "4. Outline key risks to avoid (hindsight bias, premature selling/chasing, >1-year wait risk) and what to ask next.",
        "",
        f"--- BTC ATH & CRASH MONITOR DATA PACKET (Pack #{pack_no}) ---",
        f"Pack: Pack #{pack_no}",
        f"Snapshot Time: {ev['dual']}",
        f"Copied At: {ev['dual']} (updated on copy)",
        "Intraday Live Spot (Browser): DATA UNAVAILABLE — using closed UTC daily candle",
        f"Next Scheduled Run: {nxt['dual']}",
        f"Last Closed Daily Candle (UTC): {live['latest_day_utc']} | Total Days: {live['total_live_days']}",
        f"Posture: {live['posture']['code']} ({live['posture']['label']}) — {live['posture']['summary']}",
        "",
        "Key Levels & Cycle State:",
        f"- Closed Spot (UTC): {_fmt_usd(live['latest_close'])} (day {_fmt_signed_pct(live['daily_change_pct'], 2)})",
        f"- Standing ATH: {_fmt_usd(live['ath_high'])} on {live['ath_day_utc']} UTC (close {_fmt_usd(live['ath_close'])}, {live['days_since_ath']}d ago)",
        f"- Drawdown from ATH: -{live['drawdown_from_ath_close_pct']:.2f}% (need {_fmt_signed_pct(live['pct_to_ath'], 1)} to reclaim ATH)",
        f"- Post-ATH Trough: {_fmt_usd(live['post_ath_low'])} on {live['post_ath_low_date']} UTC (-{live['post_ath_max_drawdown_pct']:.2f}% from ATH)",
        f"- Prior Cycle ATH ({live['prior_cycle_ath_day']}): {_fmt_usd(live['prior_cycle_ath_usd'])} | Closed Spot vs it: {_fmt_signed_pct(live['latest_vs_prior_cycle_ath_pct'], 2)} | Trough breach: -{live['breach_below_prior_cycle_pct']:.2f}%",
        f"- Day-500 Cycle Horizon: {live['cycle_day500_date']} UTC ({live['days_to_day500']}d remaining)" if live['days_to_day500'] >= 0 else f"- Day-500 Cycle Horizon: {live['cycle_day500_date']} UTC (completed)",
        f"- Rule 1 Timer: {'ACTIVE Day ' + str(t['days_elapsed']) + '/10' if t['active'] else 'STANDBY'} | -10% close ≤ {_fmt_usd(t['close_10pct_level'])} | -17% wick ≤ {_fmt_usd(t['wick_17pct_level'])} | -44% cap ≤ {_fmt_usd(t['wick_44pct_level'])}",
        f"- 25d Pivots (Live): {live['pivots_live_count']} confirmed | Unconfirmed peak: {live['unconfirmed_candidate_peak']['day']} {_fmt_usd(live['unconfirmed_candidate_peak']['high'])} ({live['unconfirmed_candidate_peak']['days_until_confirmed']}d left)",
        f"- Active +4% Orders: {len(live['active_4pct_orders'])} | Pending Return-Below-Prior-ATH: {ret['pending_count']}",
        "",
        "Derivatives Context:",
        f"- Binance Vision Futures OI (daily archive): {bv_line}",
        f"- OKX BTC-USDT-SWAP OI (proxy): {okx_oi_str}",
        f"- OKX 8H Funding (proxy): {okx_fr_str}",
        "",
        "Feed Health:",
        f"- Spot ({feeds['spot']['source']}): {'OK' if feeds['spot']['ok'] else 'ERR'} (last={feeds['spot']['last_day']}, +{feeds['spot']['new_days_added']} new)",
        f"- Binance Vision Futures Metrics: {'OK' if bv.get('ok') else 'UNAVAILABLE'}",
        f"- OKX OI Proxy: {'OK' if okx.get('oi_ok') else 'UNAVAILABLE'} | OKX Funding Proxy: {'OK' if okx.get('funding_ok') else 'UNAVAILABLE'}",
        "",
        "Rule Matrix (Live + Audited):",
        *rule_lines,
        "",
        "Last 7 Closed UTC Daily Candles:",
        *last7_lines,
        "",
        "Audited Historical Baselines (2017-08-17 to 2026-12-23 UTC):",
        f"- First -10% close D3-8: {base['rates']['ath']['close_timed']}/{base['rates']['ath']['n']} (25.5%) vs {base['rates']['other']['close_timed']}/{base['rates']['other']['n']} (11.1%) other days",
        f"- Both timed (D3-8 close & D4-9 >=17% low): {base['rates']['ath']['combined']}/{base['rates']['ath']['n']} (17.0%) vs {base['rates']['other']['combined']}/{base['rates']['other']['n']} (5.7%)",
        f"- Rotation from 0.10 BTC (0.10% fee/side, 11 cycles): 7d={float(base['close_scenarios']['7']['end_from_0_1_btc']):.4f} (-0.5%) | 14d={float(base['close_scenarios']['14']['end_from_0_1_btc']):.4f} (-27.1%) | 21d={float(base['close_scenarios']['21']['end_from_0_1_btc']):.4f} (-33.6%)",
        f"- Study 2 Return Below Prior ATH: {ret['returned_eventually']}/{ret['total_records']} Binance (next day {ret['returned_next_day']}, 7d {ret['returned_7d']}, 21d {ret['returned_21d']}, 365d {ret['returned_365d']}, >1yr {ret['over_1y_count']}; max {ret['max_wait']['wait_days']}d)",
        f"- Study 2 Breakout Close Split: closed below={split['closed_below_old_high']['lower_trade_21d']}/{split['closed_below_old_high']['n']} (21d trade) vs closed above={split['closed_above_old_high']['lower_trade_21d']}/{split['closed_above_old_high']['n']}",
        "",
        "machine_snapshot_json:",
        "```json",
        json.dumps(machine_json, indent=2),
        "```",
    ]
    return "\n".join(lines)


def _sort_th(table_id: str, label: str, dtype: str = "text") -> str:
    return (
        f'<th scope="col" data-type="{dtype}">'
        f'<button type="button" commandfor="{table_id}" command="--sort" aria-description="Sortable">'
        f'<span>{_esc(label)}</span>'
        f'<span class="sort-icon" aria-hidden="true"></span>'
        f'</button></th>'
    )


def _build_record_days_table(ret: Dict[str, Any]) -> str:
    rows_html: List[str] = []
    for r in reversed(ret["records"]):
        b_label = "FAILED" if r["closed_below_old_high"] else "HELD"
        b_cls = "sev-warn" if r["closed_below_old_high"] else "sev-ok"
        sd = "Yes" if r["same_day_dip"] is True else ("No" if r["same_day_dip"] is False else "—")
        wait_val = r["wait_days"] if r["wait_days"] is not None else 999999
        wait_txt = f"{r['wait_days']}d" if r["wait_days"] is not None else "Pending"
        wait_cls = "text-warn" if (r["wait_days"] is not None and r["wait_days"] > 21) else ""
        low21_val = float(r["low_21d"]) if r["low_21d"] is not None else -1
        low21_txt = _fmt_usd(r["low_21d"]) if r["low_21d"] is not None else "—"
        if r["rule1_status"] == "PENDING":
            r1_txt, r1_val = "Pending", 0
        elif r["rule1_combined"]:
            r1_txt, r1_val = f"BOTH (D{r['rule1_first_10_close_day']}/D{r['rule1_lowest_day']})", 3
        elif r["rule1_close_timed"]:
            r1_txt, r1_val = f"−10% Close D{r['rule1_first_10_close_day']}", 2
        elif r["rule1_first_10_close_day"] is not None:
            r1_txt, r1_val = f"Late D{r['rule1_first_10_close_day']}", 1
        else:
            r1_txt, r1_val = "None", 0
        rows_html.append(
            f"<tr>"
            f'<th scope="row" data-value="{_esc(r["day"])}"><code>{_esc(r["day"])}</code></th>'
            f'<td data-value="{float(r["old_high"])}">{_fmt_usd(r["old_high"])}</td>'
            f'<td data-value="{float(r["new_high"])}">{_fmt_usd(r["new_high"])}</td>'
            f'<td data-value="{float(r["close"])}">{_fmt_usd(r["close"])}</td>'
            f'<td data-value="{b_label}"><span class="badge {b_cls}">{b_label}</span></td>'
            f'<td data-value="{sd}">{sd}</td>'
            f'<td data-value="{wait_val}" class="{wait_cls}">{wait_txt}</td>'
            f'<td data-value="{low21_val}">{low21_txt}</td>'
            f'<td data-value="{r1_val}">{_esc(r1_txt)}</td>'
            f"</tr>"
        )
    return (
        f'<div tabindex="0" role="region" aria-labelledby="cap-records" class="table-wrapper">'
        f'<table id="tbl-records" class="data-table tbl-records">'
        f'<caption id="cap-records">All Binance BTC/USDT Record Days ({ret["total_records"]}) — Sorted newest first</caption>'
        f'<thead><tr>'
        + _sort_th("tbl-records", "Record Date", "text")
        + _sort_th("tbl-records", "Old High", "number")
        + _sort_th("tbl-records", "New High", "number")
        + _sort_th("tbl-records", "Close", "number")
        + _sort_th("tbl-records", "Day-0 Close", "text")
        + _sort_th("tbl-records", "Same-Day Dip", "text")
        + _sort_th("tbl-records", "Return Wait", "number")
        + _sort_th("tbl-records", "21d Low", "number")
        + _sort_th("tbl-records", "Rule 1 Result", "number")
        + f'</tr></thead><tbody>{"".join(rows_html)}</tbody></table></div>'
    )


def _build_pairs_table(base: Dict[str, Any]) -> str:
    rows_html: List[str] = []
    for p in reversed(base["pairs"]):
        cat = "FLAT (1–6%)" if p["flat"] else ("WIDE (≥13%)" if p["wide"] else "MID")
        cat_cls = "sev-bad" if p["flat"] else ("sev-ok" if p["wide"] else "sev-muted")
        t_seen = "Yes" if p["target_seen"] else "No"
        d90 = p["after90"]["depth_pct"]
        d500 = p["updated500"]["depth_pct"]
        rows_html.append(
            f"<tr>"
            f'<th scope="row" data-value="{_esc(p["first"])}"><code>{_esc(p["first"])}</code></th>'
            f'<td data-value="{_esc(p["second"])}"><code>{_esc(p["second"])}</code></td>'
            f'<td data-value="{p["gap"]}">{p["gap"]}d</td>'
            f'<td data-value="{p["depth_pct"]}">−{p["depth_pct"]:.1f}%</td>'
            f'<td data-value="{p["rise_pct"]}">+{p["rise_pct"]:.2f}%</td>'
            f'<td data-value="{cat}"><span class="badge {cat_cls}">{cat}</span></td>'
            f'<td data-value="{t_seen}">{t_seen}</td>'
            f'<td data-value="{d90 if d90 is not None else -1}">{"−" + f"{d90:.1f}%" if d90 is not None else "—"}</td>'
            f'<td data-value="{d500 if d500 is not None else -1}">{"−" + f"{d500:.1f}%" if d500 is not None else "—"}</td>'
            f"</tr>"
        )
    return (
        f'<div tabindex="0" role="region" aria-labelledby="cap-pairs" class="table-wrapper">'
        f'<table id="tbl-pairs" class="data-table tbl-pairs">'
        f'<caption id="cap-pairs">25-Day Pivot Double-Top Pairs ({base["pairs_count"]}) — Audited Baseline</caption>'
        f'<thead><tr>'
        + _sort_th("tbl-pairs", "1st Peak", "text")
        + _sort_th("tbl-pairs", "2nd Peak", "text")
        + _sort_th("tbl-pairs", "Gap", "number")
        + _sort_th("tbl-pairs", "Trough Fall", "number")
        + _sort_th("tbl-pairs", "2nd Rise", "number")
        + _sort_th("tbl-pairs", "Category", "text")
        + _sort_th("tbl-pairs", "+4% Hit", "text")
        + _sort_th("tbl-pairs", "90d Fall", "number")
        + _sort_th("tbl-pairs", "500d Fall (upd)", "number")
        + f'</tr></thead><tbody>{"".join(rows_html)}</tbody></table></div>'
    )


def _build_rotations_and_targets_html(base: Dict[str, Any]) -> str:
    rot_blocks: List[str] = []
    for h in ("7", "14", "21"):
        sc = base["close_scenarios"][h]
        rows = base["rotations"][h]
        t_rows = "".join(
            f"<tr>"
            f'<th scope="row"><code>{_esc(r["sale"])}</code></th>'
            f'<td>{_fmt_usd(r["sell_open"])}</td>'
            f'<td><code>{_esc(r["repurchase"])}</code></td>'
            f'<td>{_fmt_usd(r["buy_close"])}</td>'
            f'<td class="{"text-ok" if r["btc_change_pct"] > 0 else "text-bad"}">{_fmt_signed_pct(r["btc_change_pct"], 2)}</td>'
            f"</tr>"
            for r in rows
        )
        rot_blocks.append(
            f'<div class="sub-card">'
            f'<div class="sub-head"><strong>{h}-Day Wait</strong> · {sc["wins"]}/{sc["n"]} wins · '
            f'End: <code>{float(sc["end_from_0_1_btc"]):.4f} BTC</code> '
            f'({_fmt_signed_pct(sc["compounded_btc_pct"], 1)} vs hold)</div>'
            f'<div tabindex="0" role="region" aria-label="{h}-day rotation trades" class="table-wrapper compact">'
            f'<table class="data-table tbl-rot"><thead><tr>'
            f'<th scope="col">Sale Date</th><th scope="col">Sell Open</th>'
            f'<th scope="col">Buy Date</th><th scope="col">Buy Close</th><th scope="col">BTC Δ</th>'
            f'</tr></thead><tbody>{t_rows}</tbody></table></div></div>'
        )

    fwd_rows = "".join(
        f"<tr>"
        f'<th scope="row"><code>{_esc(x["touch"])}</code></th>'
        f'<td><code>{_esc(x["anchor"])}</code></td>'
        f'<td>{_fmt_usd(x["limit"])}</td>'
        f'<td>−{x["depth_next90_pct"]:.1f}%</td>'
        f'<td class="{"text-ok" if x["price_return_day90_pct"] > 0 else "text-bad"}">{_fmt_signed_pct(x["price_return_day90_pct"], 2)}</td>'
        f'<td class="{"text-ok" if x["btc_day21_pct"] > 0 else "text-bad"}">{_fmt_signed_pct(x["btc_day21_pct"], 2)}</td>'
        f'<td>{"Yes" if x["first_close_timed"] else "No"}</td>'
        f"</tr>"
        for x in base["forward_targets"]["one_per_date"]
    )
    fwd_html = (
        '<div class="sub-card" style="margin-block-start:1rem;">'
        '<div class="sub-head"><strong>Forward +4% Limit Order Test (5 Distinct Dates, No Hindsight Peak)</strong> · '
        'Only 2/5 dropped &gt;20% in 90d (both in 2021)</div>'
        '<div tabindex="0" role="region" aria-label="Forward +4% order test" class="table-wrapper compact">'
        '<table class="data-table tbl-fwd"><thead><tr>'
        '<th scope="col">Touch Date</th><th scope="col">Anchor Peak</th><th scope="col">+4% Limit</th>'
        '<th scope="col">90d Low vs Sale</th><th scope="col">D90 Close</th><th scope="col">BTC Δ D21</th><th scope="col">R1 Hit</th>'
        f'</tr></thead><tbody>{fwd_rows}</tbody></table></div></div>'
    )
    return '<div class="rot-grid">' + "".join(rot_blocks) + "</div>" + fwd_html


def _build_recent_candles_table(live: Dict[str, Any]) -> str:
    ath_badge = ' <span class="badge sev-ok">ATH</span>'
    rows_html = "".join(
        f"<tr>"
        f'<th scope="row"><code>{_esc(c["day"])}</code>{ath_badge if c["is_ath"] else ""}</th>'
        f'<td>{_fmt_usd(c["open"])}</td>'
        f'<td>{_fmt_usd(c["high"])}</td>'
        f'<td>{_fmt_usd(c["low"])}</td>'
        f'<td><strong>{_fmt_usd(c["close"])}</strong></td>'
        f'<td class="{"text-ok" if c["change_pct"] >= 0 else "text-bad"}">{_fmt_signed_pct(c["change_pct"], 2)}</td>'
        f'<td>{_fmt_signed_pct(c["vs_ath_pct"], 2)}</td>'
        f"</tr>"
        for c in live["recent_candles_30d"]
    )
    return (
        '<div tabindex="0" role="region" aria-labelledby="cap-candles" class="table-wrapper">'
        '<table class="data-table tbl-candles">'
        '<caption id="cap-candles">Last 30 Closed UTC Daily Candles (Binance BTC/USDT)</caption>'
        '<thead><tr>'
        '<th scope="col">UTC Date</th><th scope="col">Open</th><th scope="col">High</th>'
        '<th scope="col">Low</th><th scope="col">Close</th><th scope="col">Daily Δ</th><th scope="col">vs ATH</th>'
        f'</tr></thead><tbody>{rows_html}</tbody></table></div>'
    )


def build_html(report: Dict[str, Any]) -> str:
    pack_no = report["pack_number"]
    ev = report["evaluated_at"]
    nxt = report["next_scheduled_run"]
    live = report["live"]
    base = report["baseline_audit"]
    ret = report["return_study"]
    feeds = report["feeds"]
    t = live["rule1_timer"]
    bv = live["derivatives"]["binance_vision_metrics"]
    okx = live["derivatives"]["okx_proxy"]
    posture = live["posture"]
    packet_text = build_data_packet(report)
    chart_svg = build_price_chart_svg(live)

    # Rule Matrix rows
    rule_rows = "".join(
        f"<tr>"
        f'<th scope="row"><code>{_esc(r["id"])}</code></th>'
        f'<td>{_esc(r["name"])}</td>'
        f'<td><span class="badge {_esc(r["verdict_class"])}">{_esc(r["verdict"])}</span></td>'
        f'<td>{_esc(r["audit_evidence"])}</td>'
        f'<td>{_esc(r["live_status"])}</td>'
        f"</tr>"
        for r in live["rule_matrix"]
    )

    # Study 2 timing bars
    tot = max(ret["total_records"], 1)
    s2_bars = [
        ("Next UTC Day", ret["returned_next_day"]),
        ("Within 7 Days", ret["returned_7d"]),
        ("Within 21 Days", ret["returned_21d"]),
        ("Within 365 Days", ret["returned_365d"]),
        ("Eventually (by latest)", ret["returned_eventually"]),
    ]
    s2_bar_html = "".join(
        f'<div class="bar-row">'
        f'<span class="bar-label">{_esc(lbl)}</span>'
        f'<span class="bar-track"><span class="bar-fill" style="inline-size:{(cnt / tot) * 100:.1f}%"></span></span>'
        f'<span class="bar-val">{cnt}/{ret["total_records"]} ({(cnt / tot) * 100:.1f}%)</span>'
        f'</div>'
        for lbl, cnt in s2_bars
    )

    # Feed pills
    feed_pills = "".join(
        f'<span class="pill {"feed-ok" if ok else "feed-bad"}">{"✓" if ok else "✕"} {_esc(name)}</span>'
        for name, ok in (
            (f"Spot ({feeds['spot']['source']})", bool(feeds["spot"]["ok"])),
            ("Binance Vision Futures OI", bool(bv.get("ok"))),
            ("OKX OI Proxy", bool(okx.get("oi_ok"))),
            ("OKX 8H Funding Proxy", bool(okx.get("funding_ok"))),
        )
    )

    split = ret["by_breakout_close"]
    bv_summary = (
        f'{_fmt_billions(bv["peak_value_usdt"])} ({bv["date_utc"]})'
        if bv.get("ok")
        else "UNAVAILABLE"
    )
    okx_fr_short = (
        f'{_fmt_signed_pct(okx["latest_funding_pct"], 4)}/8h'
        if okx.get("funding_ok")
        else "UNAVAILABLE"
    )

    # Audit comparison rows
    ath_r = base["rates"]["ath"]
    oth_r = base["rates"]["other"]
    comp_rows = (
        f'<tr><th scope="row">Any −10% close in 10d</th><td>{ath_r["close_10d"]}/{ath_r["n"]} ({ath_r["close_10d"]/ath_r["n"]*100:.1f}%)</td><td>{oth_r["close_10d"]}/{oth_r["n"]} ({oth_r["close_10d"]/oth_r["n"]*100:.1f}%)</td></tr>'
        f'<tr><th scope="row">First −10% close D3–8</th><td>{ath_r["close_timed"]}/{ath_r["n"]} ({ath_r["close_timed"]/ath_r["n"]*100:.1f}%)</td><td>{oth_r["close_timed"]}/{oth_r["n"]} ({oth_r["close_timed"]/oth_r["n"]*100:.1f}%)</td></tr>'
        f'<tr><th scope="row">Any ≥17% low in 10d</th><td>{ath_r["low_10d"]}/{ath_r["n"]} ({ath_r["low_10d"]/ath_r["n"]*100:.1f}%)</td><td>{oth_r["low_10d"]}/{oth_r["n"]} ({oth_r["low_10d"]/oth_r["n"]*100:.1f}%)</td></tr>'
        f'<tr><th scope="row">Deepest low ≥17% D4–9</th><td>{ath_r["low_timed"]}/{ath_r["n"]} ({ath_r["low_timed"]/ath_r["n"]*100:.1f}%)</td><td>{oth_r["low_timed"]}/{oth_r["n"]} ({oth_r["low_timed"]/oth_r["n"]*100:.1f}%)</td></tr>'
        f'<tr><th scope="row">Both timing tests</th><td>{ath_r["combined"]}/{ath_r["n"]} ({ath_r["combined"]/ath_r["n"]*100:.1f}%)</td><td>{oth_r["combined"]}/{oth_r["n"]} ({oth_r["combined"]/oth_r["n"]*100:.1f}%)</td></tr>'
        f'<tr><th scope="row">Both + strict 44% cap</th><td>{ath_r["combined_capped"]}/{ath_r["n"]} ({ath_r["combined_capped"]/ath_r["n"]*100:.1f}%)</td><td>{oth_r["combined_capped"]}/{oth_r["n"]} ({oth_r["combined_capped"]/oth_r["n"]*100:.1f}%)</td></tr>'
    )

    cfg_js = json.dumps(
        {
            "athHigh": float(live["ath_high"]),
            "priorCycleAth": float(live["prior_cycle_ath_usd"]),
            "closedClose": float(live["latest_close"]),
            "lastClosedDay": live["latest_day_utc"],
            "snapshotDual": ev["dual"],
        }
    )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark">
  <title>BTC ATH &amp; Crash Monitor — Pack #{pack_no}</title>
  <style>
    :root {{
      color-scheme: dark;
      --bg: #0b0f14;
      --surface: #121821;
      --surface-alt: #19222f;
      --border: #273244;
      --text: #e6edf3;
      --muted: #8b99ad;
      --amber: #f59e0b;
      --green: #22c55e;
      --red: #ef4444;
      --blue: #38bdf8;
      --track: #121821;
      --thumb: #4b5c74;
      scrollbar-color: var(--thumb) var(--track);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    a {{ color: var(--blue); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    code, .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
    .container {{
      max-inline-size: 1200px;
      margin: 0 auto;
      padding: 1.25rem 1rem 3rem;
    }}
    header {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.75rem 1.25rem;
      align-items: center;
      justify-content: space-between;
      border-block-end: 1px solid var(--border);
      padding-block-end: 1rem;
      margin-block-end: 1rem;
    }}
    h1 {{ font-size: 1.45rem; margin: 0; letter-spacing: -0.02em; }}
    h2 {{ font-size: 1.05rem; margin: 0 0 0.75rem; letter-spacing: -0.01em; }}
    .subtitle {{ font-size: 0.85rem; color: var(--muted); margin-block-start: 0.15rem; }}
    .header-actions {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.6rem 0.75rem;
    }}
    .ts {{ font-size: 0.82rem; color: var(--muted); }}
    .pill {{
      display: inline-flex;
      align-items: center;
      gap: 0.35rem;
      padding: 0.25rem 0.6rem;
      border-radius: 999px;
      font-size: 0.78rem;
      border: 1px solid var(--border);
      background: var(--surface-alt);
      white-space: nowrap;
    }}
    .feed-ok {{ border-color: rgba(34,197,94,0.45); color: #4ade80; }}
    .feed-bad {{ border-color: rgba(239,68,68,0.45); color: #f87171; }}
    .badge {{
      display: inline-block;
      padding: 0.18rem 0.5rem;
      border-radius: 6px;
      font-size: 0.74rem;
      font-weight: 700;
      letter-spacing: 0.03em;
      border: 1px solid transparent;
      white-space: nowrap;
    }}
    .sev-ok {{ background: rgba(34,197,94,0.14); color: #4ade80; border-color: rgba(34,197,94,0.42); }}
    .sev-warn {{ background: rgba(245,158,11,0.15); color: #fbbf24; border-color: rgba(245,158,11,0.45); }}
    .sev-bad {{ background: rgba(239,68,68,0.14); color: #f87171; border-color: rgba(239,68,68,0.42); }}
    .sev-info {{ background: rgba(56,189,248,0.14); color: #7dd3fc; border-color: rgba(56,189,248,0.42); }}
    .sev-muted {{ background: var(--surface-alt); color: var(--muted); border-color: var(--border); }}
    .text-ok {{ color: #4ade80; }}
    .text-bad {{ color: #f87171; }}
    .text-warn {{ color: #fbbf24; }}
    .muted {{ color: var(--muted); }}
    .copy {{ position: relative; display: inline-flex; align-items: center; }}
    .copy-button, .btn-secondary {{
      display: inline-flex;
      align-items: center;
      gap: 0.45rem;
      min-inline-size: 24px;
      min-block-size: 38px;
      padding: 0.45rem 0.9rem;
      border-radius: 8px;
      font: 600 0.85rem/1 ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      cursor: pointer;
      transition: background-color 0.15s ease, border-color 0.15s ease;
    }}
    .copy-button {{
      border: 1px solid rgba(245,158,11,0.7);
      background: rgba(245,158,11,0.18);
      color: #fde68a;
    }}
    .copy-button:hover {{ background: rgba(245,158,11,0.28); }}
    .btn-secondary {{
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
    }}
    .btn-secondary:hover {{ background: var(--surface-alt); }}
    .copy-button:focus-visible, .btn-secondary:focus-visible, summary:focus-visible, button[command="--sort"]:focus-visible {{
      outline: 2px solid var(--blue);
      outline-offset: 2px;
    }}
    .copy-button[data-copied] {{ border-color: var(--green); background: rgba(34,197,94,0.2); color: #86efac; }}
    .copy-button[data-failed] {{ border-color: var(--red); background: rgba(239,68,68,0.2); color: #fca5a5; }}
    .copy-button .icon-check {{ display: none; }}
    .copy-button[data-copied] .icon-copy {{ display: none; }}
    .copy-button[data-copied] .icon-check {{ display: inline; }}
    .tip {{
      position: absolute;
      inset-block-start: calc(100% + 6px);
      inset-inline-end: 0;
      padding: 0.25rem 0.55rem;
      border-radius: 6px;
      font-size: 0.75rem;
      font-weight: 600;
      white-space: nowrap;
      background: var(--surface-alt);
      color: var(--text);
      border: 1px solid var(--border);
      opacity: 0;
      pointer-events: none;
      transform: translateY(-2px);
      transition: opacity 0.15s ease, transform 0.15s ease;
      z-index: 20;
    }}
    .copy-button[data-copied] + .tip,
    .copy-button[data-failed] + .tip {{ opacity: 1; transform: translateY(0); }}
    @media (prefers-reduced-motion: reduce) {{
      .copy-button, .btn-secondary, .tip {{ transition: opacity 0.15s ease; transform: none; }}
    }}
    .schedule-bar {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.4rem 1.25rem;
      align-items: center;
      justify-content: space-between;
      font-size: 0.83rem;
      color: var(--muted);
      margin-block-end: 1rem;
      padding: 0.65rem 0.9rem;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(215px, 1fr));
      gap: 0.85rem;
      margin-block-end: 1rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 0.95rem 1rem;
    }}
    .kpi-label {{
      font-size: 0.72rem;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--muted);
      margin-block-end: 0.35rem;
    }}
    .kpi-value {{
      font-size: 1.25rem;
      font-weight: 700;
      margin: 0;
      line-height: 1.25;
    }}
    .kpi-sub {{ font-size: 0.8rem; color: var(--muted); margin-block-start: 0.35rem; }}
    section {{ margin-block-end: 1.25rem; }}
    .two-col {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
      gap: 0.85rem;
    }}
    .chart-svg {{
      width: 100%;
      height: auto;
      display: block;
    }}
    .bar-row {{
      display: grid;
      grid-template-columns: 140px 1fr 118px;
      gap: 0.65rem;
      align-items: center;
      margin-block-end: 0.45rem;
      font-size: 0.82rem;
    }}
    .bar-track {{
      display: block;
      block-size: 10px;
      background: var(--surface-alt);
      border-radius: 999px;
      overflow: hidden;
      border: 1px solid var(--border);
    }}
    .bar-fill {{
      display: block;
      block-size: 100%;
      background: linear-gradient(90deg, var(--amber), var(--green));
    }}
    .bar-val {{ text-align: end; font-family: ui-monospace, Consolas, monospace; font-size: 0.78rem; color: var(--muted); }}
    .table-wrapper {{
      overflow: auto;
      max-inline-size: 100%;
      max-block-size: min(520px, 75vh);
      container-type: inline-size;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
    }}
    .table-wrapper.compact {{ max-block-size: 300px; }}
    table {{
      width: 100%;
      border-collapse: separate;
      border-spacing: 0;
      font-size: 0.83rem;
    }}
    caption {{
      text-align: left;
      font-weight: 700;
      font-size: 0.92rem;
      padding: 0.75rem 0.9rem 0.5rem;
      background: var(--surface);
    }}
    thead {{
      position: sticky;
      inset-block-start: 0;
      z-index: 2;
    }}
    thead th {{
      background: var(--surface-alt);
      text-align: left;
      font-size: 0.72rem;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
      padding: 0.6rem 0.75rem;
      border-block: 1px solid var(--border);
      white-space: nowrap;
    }}
    thead th:has(> button) {{ padding: 0; }}
    thead th > button {{
      width: 100%;
      min-block-size: 34px;
      padding: 0.55rem 0.75rem;
      display: inline-flex;
      align-items: center;
      gap: 0.35rem;
      background: transparent;
      border: 0;
      color: inherit;
      font: inherit;
      text-transform: inherit;
      letter-spacing: inherit;
      cursor: pointer;
    }}
    thead th > button:hover {{ color: var(--text); }}
    .sort-icon::before {{ content: "↕"; opacity: 0.45; font-size: 0.78rem; }}
    th[aria-sort="ascending"] .sort-icon::before {{ content: "▲"; opacity: 1; color: var(--amber); }}
    th[aria-sort="descending"] .sort-icon::before {{ content: "▼"; opacity: 1; color: var(--amber); }}
    tbody th, tbody td {{
      padding: 0.55rem 0.75rem;
      border-block-end: 1px solid var(--border);
      vertical-align: top;
      text-align: left;
      white-space: nowrap;
    }}
    .tbl-matrix tbody td {{ white-space: normal; }}
    tbody th {{
      position: sticky;
      inset-inline-start: 0;
      z-index: 1;
      background: var(--surface);
    }}
    tbody tr:hover th, tbody tr:hover td {{ background: rgba(255,255,255,0.025); }}
    tbody tr:last-child th, tbody tr:last-child td {{ border-block-end: none; }}
    .tbl-matrix {{ --l2: "Pattern / Rule"; --l3: "Audit Verdict"; --l4: "Audited Evidence"; --l5: "Live Status"; }}
    .tbl-records {{ --l2: "Old High"; --l3: "New High"; --l4: "Close"; --l5: "Day-0 Close"; --l6: "Same-Day Dip"; --l7: "Return Wait"; --l8: "21d Low"; --l9: "Rule 1 Result"; }}
    .tbl-pairs {{ --l2: "2nd Peak"; --l3: "Gap"; --l4: "Trough Fall"; --l5: "2nd Rise"; --l6: "Category"; --l7: "+4% Hit"; --l8: "90d Fall"; --l9: "500d Fall"; }}
    @container (width < 640px) {{
      .tbl-matrix, .tbl-records, .tbl-pairs,
      .tbl-matrix thead, .tbl-records thead, .tbl-pairs thead,
      .tbl-matrix tbody, .tbl-records tbody, .tbl-pairs tbody,
      .tbl-matrix tr, .tbl-records tr, .tbl-pairs tr,
      .tbl-matrix th, .tbl-records th, .tbl-pairs th,
      .tbl-matrix td, .tbl-records td, .tbl-pairs td {{ display: block; }}
      .tbl-matrix thead, .tbl-records thead, .tbl-pairs thead {{ display: none; }}
      .tbl-matrix tr, .tbl-records tr, .tbl-pairs tr {{
        margin: 0.65rem;
        border: 1px solid var(--border);
        border-radius: 8px;
        overflow: hidden;
      }}
      .tbl-matrix tbody th, .tbl-records tbody th, .tbl-pairs tbody th {{
        position: static;
        background: var(--surface-alt);
        border-block-end: 1px solid var(--border);
      }}
      .tbl-matrix td, .tbl-records td, .tbl-pairs td {{
        white-space: normal;
        padding: 0.4rem 0.75rem;
      }}
      .data-table td:nth-child(2)::before {{ content: var(--l2) ": "; font-weight: 600; color: var(--muted); }}
      .data-table td:nth-child(3)::before {{ content: var(--l3) ": "; font-weight: 600; color: var(--muted); }}
      .data-table td:nth-child(4)::before {{ content: var(--l4) ": "; font-weight: 600; color: var(--muted); }}
      .data-table td:nth-child(5)::before {{ content: var(--l5) ": "; font-weight: 600; color: var(--muted); }}
      .data-table td:nth-child(6)::before {{ content: var(--l6) ": "; font-weight: 600; color: var(--muted); }}
      .data-table td:nth-child(7)::before {{ content: var(--l7) ": "; font-weight: 600; color: var(--muted); }}
      .data-table td:nth-child(8)::before {{ content: var(--l8) ": "; font-weight: 600; color: var(--muted); }}
      .data-table td:nth-child(9)::before {{ content: var(--l9) ": "; font-weight: 600; color: var(--muted); }}
    }}
    details.packet-box, .accordion > details {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      margin-block-end: 0.7rem;
      overflow: hidden;
    }}
    details > summary {{
      list-style: none;
      display: flex;
      align-items: center;
      gap: 0.55rem;
      cursor: pointer;
      padding: 0.75rem 1rem;
      font-weight: 600;
      font-size: 0.9rem;
      background: var(--surface-alt);
      user-select: none;
    }}
    details > summary::before {{
      content: "";
      inline-size: 0.65em;
      block-size: 0.65em;
      border-inline-end: 2px solid currentColor;
      border-block-end: 2px solid currentColor;
      rotate: -45deg;
      flex-shrink: 0;
      margin-inline-end: 0.15rem;
    }}
    details[open] > summary::before {{ rotate: 45deg; }}
    @media (prefers-reduced-motion: no-preference) {{
      details > summary::before {{ transition: rotate 0.2s ease; }}
      details::details-content {{
        interpolate-size: allow-keywords;
        overflow: clip;
        contain: layout;
        transition: block-size, content-visibility, display;
        transition-duration: 0.25s;
        transition-timing-function: ease-in-out;
        transition-behavior: allow-discrete;
      }}
      details:not([open])::details-content {{ block-size: 0; }}
    }}
    .details-body {{ padding: 0.9rem; }}
    .packet-pre {{
      margin: 0;
      padding: 1rem;
      overflow: auto;
      max-block-size: 400px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 0.78rem;
      line-height: 1.45;
      white-space: pre-wrap;
      word-break: break-word;
      border-block-start: 1px solid var(--border);
      background: #0a0e14;
    }}
    .rot-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
      gap: 0.85rem;
    }}
    .sub-card {{ background: var(--bg); border: 1px solid var(--border); border-radius: 8px; padding: 0.7rem; }}
    .sub-head {{ font-size: 0.82rem; margin-block-end: 0.5rem; color: var(--muted); }}
    .sub-head strong {{ color: var(--text); }}
    .pills {{ display: flex; flex-wrap: wrap; gap: 0.45rem; }}
    .sr-only {{
      position: absolute;
      inline-size: 1px;
      block-size: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }}
    .caveat-box {{
      background: rgba(245,158,11,0.08);
      border: 1px solid rgba(245,158,11,0.35);
      border-radius: 10px;
      padding: 0.75rem 1rem;
      font-size: 0.82rem;
      color: #fde68a;
      margin-block-end: 1rem;
    }}
    footer {{
      border-block-start: 1px solid var(--border);
      padding-block-start: 1rem;
      margin-block-start: 1.5rem;
      font-size: 0.8rem;
      color: var(--muted);
    }}
    @supports not (scrollbar-color: auto) {{
      .table-wrapper::-webkit-scrollbar, .packet-pre::-webkit-scrollbar {{ width: 10px; height: 10px; }}
      .table-wrapper::-webkit-scrollbar-thumb, .packet-pre::-webkit-scrollbar-thumb {{ background: var(--thumb); }}
      .table-wrapper::-webkit-scrollbar-track, .packet-pre::-webkit-scrollbar-track {{ background: var(--track); }}
    }}
  </style>
</head>
<body>
  <div class="container">
    <div id="sort-status" role="status" class="sr-only"></div>
    <header>
      <div>
        <h1>BTC ATH &amp; Crash Monitor</h1>
        <div class="subtitle">Dual-Study Risk Dashboard · Binance BTC/USDT Spot (Closed UTC Candles) + Live Browser Ticker</div>
      </div>
      <div class="header-actions">
        <span class="pill" aria-label="Snapshot pack number"><strong>Pack #{pack_no}</strong></span>
        <span class="ts mono">{_esc(ev["dual"])}</span>
        <button type="button" class="btn-secondary" id="refresh-spot-btn">Refresh Spot</button>
        <span class="copy">
          <button type="button" class="copy-button" command="--copy" commandfor="data-packet">
            <svg class="icon-copy" aria-hidden="true" width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
              <rect x="5" y="5" width="9" height="9" rx="1.5"></rect>
              <path d="M3 11H2.5A1.5 1.5 0 0 1 1 9.5v-7A1.5 1.5 0 0 1 2.5 1h7A1.5 1.5 0 0 1 11 2.5V3"></path>
            </svg>
            <svg class="icon-check" aria-hidden="true" width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M3 8.5l3 3 7-7"></path>
            </svg>
            <span>Copy Data Packet</span>
          </button>
          <span class="tip" role="status"></span>
        </span>
      </div>
    </header>

    <div class="schedule-bar" role="region" aria-label="Update schedule">
      <div><strong>Next scheduled update:</strong> <code>{_esc(nxt["dual"])}</code> <span class="muted">(daily after UTC close)</span></div>
      <div><a href="{WORKFLOW_URL}" target="_blank" rel="noopener noreferrer">Run workflow manually →</a> · <a href="data/latest.json" target="_blank" rel="noopener noreferrer">JSON</a></div>
    </div>

    <div class="caveat-box">
      <strong>Risk-monitoring framework — NOT a validated automated sell strategy.</strong>
      Major tops look obvious only in hindsight (5/5 last records in clusters matched vs 1/5 first records).
      All timestamps are pinned strictly to <code>UTC</code> and <code>SGT (UTC+8)</code>.
    </div>

    <section class="kpi-grid" aria-label="Key telemetry metrics">
      <div class="card">
        <div class="kpi-label">Monitoring Posture</div>
        <p class="kpi-value"><span class="badge {_sev_class(posture['severity'])}">{_esc(posture["label"])}</span></p>
        <div class="kpi-sub">{_esc(posture["summary"])}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Closed UTC Spot ({_esc(live["latest_day_utc"])})</div>
        <p class="kpi-value mono">{_fmt_usd(live["latest_close"])}</p>
        <div class="kpi-sub">Day: <span class="{"text-ok" if live["daily_change_pct"] >= 0 else "text-bad"}">{_fmt_signed_pct(live["daily_change_pct"], 2)}</span> · Live browser: <span id="live-spot-value" class="mono muted">loading…</span></div>
        <div class="kpi-sub" id="live-spot-ts">Waiting for data-api.binance.vision…</div>
      </div>
      <div class="card">
        <div class="kpi-label">Standing ATH &amp; Cycle Floor</div>
        <p class="kpi-value mono">{_fmt_usd(live["ath_high"])}</p>
        <div class="kpi-sub">{_esc(live["ath_day_utc"])} UTC ({live["days_since_ath"]}d ago) · Now <strong>−{live["drawdown_from_ath_close_pct"]:.2f}%</strong></div>
        <div class="kpi-sub">Trough: <code>{_fmt_usd(live["post_ath_low"])}</code> ({_esc(live["post_ath_low_date"])}) · <strong>−{live["breach_below_prior_cycle_pct"]:.2f}%</strong> vs {_fmt_usd(live["prior_cycle_ath_usd"], 0)} · D500: {_esc(live["cycle_day500_date"])}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Rule 1: 10-Day Flush Timer</div>
        <p class="kpi-value"><span class="badge {"sev-warn" if t["active"] else "sev-muted"}">{"ACTIVE Day " + str(t["days_elapsed"]) + "/10" if t["active"] else "STANDBY"}</span></p>
        <div class="kpi-sub">−10% close: <code>{_fmt_usd(t["close_10pct_level"])}</code> · −17% low: <code>{_fmt_usd(t["wick_17pct_level"])}</code></div>
        <div class="kpi-sub">Audit base: 27/106 close D3–8 · 18/106 both · 17/106 capped</div>
      </div>
      <div class="card">
        <div class="kpi-label">Return Below Prior ATH &amp; OI</div>
        <p class="kpi-value mono">{ret["returned_eventually"]}/{ret["total_records"]} <span class="muted" style="font-size:0.85rem;font-weight:500;">({ret["returned_21d"]}/{ret["total_records"]} in 21d)</span></p>
        <div class="kpi-sub">BV OI: <code>{_esc(bv_summary)}</code> · OKX FR: <code>{_esc(okx_fr_short)}</code></div>
        <div class="kpi-sub">Bitstamp 2017-05-01 ($1,374) exception · max wait {ret["max_wait"]["wait_days"]}d</div>
      </div>
    </section>

    <section class="card" aria-label="Public feed health">
      <div class="kpi-label">Public Feed Health (Keyless, Zero fapi.binance.com)</div>
      <div class="pills">{feed_pills}</div>
    </section>

    <section class="card" aria-label="180-day price and pivot chart">
      <h2>BTC/USDT Last 180 Closed UTC Days</h2>
      {chart_svg}
      <div class="kpi-sub">Blue line: daily close · Shaded band: daily high–low · Amber dots: confirmed 25-day pivots · Green dots: new ATHs · Dashed lines shown when within visible range.</div>
    </section>

    <section aria-label="Rule matrix">
      <div tabindex="0" role="region" aria-labelledby="cap-matrix" class="table-wrapper">
        <table class="data-table tbl-matrix">
          <caption id="cap-matrix">Combined Rule Audit &amp; Live Status Matrix</caption>
          <thead>
            <tr>
              <th scope="col">ID</th>
              <th scope="col">Pattern / Rule</th>
              <th scope="col">Audit Verdict</th>
              <th scope="col">Audited Evidence</th>
              <th scope="col">Live Status ({_esc(live["latest_day_utc"])} UTC)</th>
            </tr>
          </thead>
          <tbody>{rule_rows}</tbody>
        </table>
      </div>
    </section>

    <section class="two-col" aria-label="Audited study comparisons">
      <div class="card">
        <h2>Study 1: Post-ATH Flush vs Ordinary Days</h2>
        <div tabindex="0" role="region" aria-label="Post-ATH vs ordinary days" class="table-wrapper compact">
          <table class="data-table">
            <thead><tr><th scope="col">Event (excl. Day 0)</th><th scope="col">Record Days</th><th scope="col">Other Days</th></tr></thead>
            <tbody>{comp_rows}</tbody>
          </table>
        </div>
        <div class="kpi-sub" style="margin-block-start:0.6rem;">
          OI + positive funding (66 covered ATHs since Nov 2020): <strong>11/40</strong> timed close, <strong>4/40</strong> both (notional); <strong>0</strong> in BTC-unit OI.
        </div>
      </div>

      <div class="card">
        <h2>Study 2: Return Below Previous ATH (Binance)</h2>
        {s2_bar_html}
        <div class="kpi-sub" style="margin-block-start:0.75rem;">
          <strong>Day-0 Close Split (21d follow-up):</strong><br>
          Closed <em>below</em> old ATH: <strong>{split["closed_below_old_high"]["lower_trade_21d"]}/{split["closed_below_old_high"]["n"]}</strong> ({split["closed_below_old_high"]["lower_trade_21d_pct"]}%) traded lower · {split["closed_below_old_high"]["lower_close_21d"]} closed lower<br>
          Closed <em>above</em> old ATH: <strong>{split["closed_above_old_high"]["lower_trade_21d"]}/{split["closed_above_old_high"]["n"]}</strong> ({split["closed_above_old_high"]["lower_trade_21d_pct"]}%) traded lower · {split["closed_above_old_high"]["lower_close_21d"]} closed lower
        </div>
        <div class="kpi-sub" style="margin-block-start:0.45rem;">
          <strong>6 cases waited &gt;1 year</strong> (longest: 2020-12-16, 549d). Older Bitstamp 2017-05-01 ($1,374.00) never revisited.
        </div>
      </div>
    </section>

    <section aria-label="Copyable AI data packet">
      <details class="packet-box">
        <summary>Preview AI Data Packet (Pack #{pack_no} — Markdown + Compact JSON)</summary>
        <pre tabindex="0" class="packet-pre"><code id="data-packet">{_esc(packet_text)}</code></pre>
      </details>
    </section>

    <section class="accordion" aria-labelledby="registers-heading">
      <h2 id="registers-heading">Historical Evidence Registers &amp; Recent Candles</h2>
      <details>
        <summary>All Binance Record Days ({ret["total_records"]}) — Sortable</summary>
        <div class="details-body">{_build_record_days_table(ret)}</div>
      </details>
      <details>
        <summary>25-Day Pivot Double-Top Pairs ({base["pairs_count"]}) — Sortable</summary>
        <div class="details-body">{_build_pairs_table(base)}</div>
      </details>
      <details>
        <summary>Spot Rotation Backtests (7d / 14d / 21d) &amp; Forward +4% Order Test</summary>
        <div class="details-body">{_build_rotations_and_targets_html(base)}</div>
      </details>
      <details>
        <summary>Last 30 Closed UTC Daily Candles</summary>
        <div class="details-body">{_build_recent_candles_table(live)}</div>
      </details>
    </section>

    <footer>
      Source: <a href="{REPO_URL}" target="_blank" rel="noopener noreferrer">aikeluargalee-tech/btc-ath-crash-monitor</a> ·
      Daily GitHub Actions update at <code>00:10 UTC | 08:10 SGT</code> ·
      Offline Python 3.10+ stdlib audit + live keyless feeds. Timestamps strictly in <code>UTC</code> and <code>SGT (UTC+8)</code>.
    </footer>
  </div>

  <script>
    const CFG = {cfg_js};
    const timers = new WeakMap();
    let lastMessage = '';
    let liveSpotState = null;

    function fmtDualNow(dateObj = new Date()) {{
      const opts = {{ year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }};
      const u = new Intl.DateTimeFormat('en-CA', {{ ...opts, timeZone: 'UTC' }}).format(dateObj).replace(',', '');
      const s = new Intl.DateTimeFormat('en-CA', {{ ...opts, timeZone: 'Asia/Singapore' }}).format(dateObj).replace(',', '');
      return `${{u}} UTC | ${{s}} SGT`;
    }}

    function updatePacketDynamicLines() {{
      const el = document.getElementById('data-packet');
      if (!el) return;
      const nowDual = fmtDualNow();
      let text = el.textContent || '';
      text = text.replace(/^Copied At: .*$/m, `Copied At: ${{nowDual}}`);
      if (liveSpotState) {{
        text = text.replace(
          /^Intraday Live Spot \\(Browser\\): .*$/m,
          `Intraday Live Spot (Browser): $${{liveSpotState.price.toLocaleString('en-US', {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }})}} (24h ${{liveSpotState.chg >= 0 ? '+' : ''}}${{liveSpotState.chg.toFixed(2)}}%, vs ATH -${{liveSpotState.ddAth.toFixed(2)}}%, vs Prior Cycle ATH ${{liveSpotState.vsPrior >= 0 ? '+' : ''}}${{liveSpotState.vsPrior.toFixed(2)}}%) at ${{liveSpotState.tsDual}}`
        );
      }}
      el.textContent = text;
    }}

    function report(button, ok) {{
      const tip = button.nextElementSibling;
      clearTimeout(timers.get(button));
      button.removeAttribute('data-copied');
      button.removeAttribute('data-failed');
      let message = ok ? 'Copied' : 'Copy failed';
      if (message === lastMessage) message += '\\u00A0';
      lastMessage = message;
      tip.textContent = '';
      void button.offsetWidth;
      button.setAttribute(ok ? 'data-copied' : 'data-failed', '');
      requestAnimationFrame(() => {{ tip.textContent = message; }});
      timers.set(button, setTimeout(() => {{
        button.removeAttribute('data-copied');
        button.removeAttribute('data-failed');
        tip.textContent = '';
      }}, 2000));
    }}

    function legacyCopy(text) {{
      const previousFocus = document.activeElement;
      const field = Object.assign(document.createElement('textarea'), {{ value: text }});
      field.setAttribute('readonly', '');
      field.style.cssText = 'position:fixed;inset-block-start:0;opacity:0';
      document.body.append(field);
      field.select();
      try {{
        return document.execCommand('copy');
      }} finally {{
        field.remove();
        previousFocus?.focus({{ preventScroll: true }});
      }}
    }}

    async function copy(button, target) {{
      if (target.id === 'data-packet') updatePacketDynamicLines();
      const text = (target.textContent || '').trim();
      if (!text) return;
      try {{
        await navigator.clipboard.writeText(text);
        report(button, true);
      }} catch {{
        if (legacyCopy(text)) report(button, true);
        else report(button, false);
      }}
    }}

    // Sortable tables (Modern Web Guidance pattern)
    const collator = new Intl.Collator(undefined, {{ numeric: true, sensitivity: 'base' }});
    const sortStatus = document.getElementById('sort-status');

    function sortBy(button) {{
      const th = button.closest('th');
      const table = button.closest('table');
      if (!th || !table || !table.tBodies.length) return;
      const tbody = table.tBodies[0];
      const direction = th.getAttribute('aria-sort') === 'ascending' ? 'descending' : 'ascending';
      for (const header of table.tHead.rows[0].cells) header.removeAttribute('aria-sort');
      th.setAttribute('aria-sort', direction);
      const idx = th.cellIndex;
      const type = th.dataset.type || 'text';
      const factor = direction === 'ascending' ? 1 : -1;
      const rows = [...tbody.rows].map((row) => ({{
        row,
        val: row.cells[idx].dataset.value ?? row.cells[idx].textContent.trim()
      }}));
      rows.sort((a, b) => factor * (type === 'number' ? Number(a.val) - Number(b.val) : collator.compare(String(a.val), String(b.val))));
      for (const item of rows) {{
        if (typeof tbody.moveBefore === 'function') tbody.moveBefore(item.row, null);
        else tbody.appendChild(item.row);
      }}
      if (sortStatus) {{
        sortStatus.textContent = `Sorted by ${{button.textContent.trim()}}, ${{direction}}, ${{rows.length}} rows`;
      }}
    }}

    if ('CommandEvent' in window) {{
      document.addEventListener('command', (event) => {{
        if (event.command === '--copy') copy(event.source, event.target);
        if (event.command === '--sort') sortBy(event.source);
      }}, true);
    }} else {{
      document.addEventListener('click', (event) => {{
        if (event.defaultPrevented) return;
        const copyBtn = event.target.closest('button[command="--copy"]');
        if (copyBtn) {{
          const target = document.getElementById(copyBtn.getAttribute('commandfor'));
          if (target) copy(copyBtn, target);
          return;
        }}
        const sortBtn = event.target.closest('button[command="--sort"]');
        if (sortBtn) sortBy(sortBtn);
      }});
    }}

    // Progressive enhancement: live intraday BTC/USDT spot ticker from data-api.binance.vision
    async function refreshLiveSpot() {{
      const valEl = document.getElementById('live-spot-value');
      const tsEl = document.getElementById('live-spot-ts');
      const btn = document.getElementById('refresh-spot-btn');
      if (btn) btn.textContent = 'Refreshing…';
      try {{
        const res = await fetch('https://data-api.binance.vision/api/v3/ticker/24hr?symbol=BTCUSDT', {{ cache: 'no-store' }});
        if (!res.ok) throw new Error(`HTTP ${{res.status}}`);
        const d = await res.json();
        const price = Number(d.lastPrice);
        const chg = Number(d.priceChangePercent);
        if (!Number.isFinite(price) || price <= 0) throw new Error('Invalid price');
        const ddAth = (1 - price / CFG.athHigh) * 100;
        const vsPrior = (price / CFG.priorCycleAth - 1) * 100;
        const tsDual = fmtDualNow(new Date());
        liveSpotState = {{ price, chg, ddAth, vsPrior, tsDual }};
        if (valEl) {{
          valEl.textContent = `$${{price.toLocaleString('en-US', {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }})}} (${{chg >= 0 ? '+' : ''}}${{chg.toFixed(2)}}%)`;
          valEl.classList.remove('muted');
        }}
        if (tsEl) tsEl.textContent = `Intraday ticker: ${{tsDual}} (vs ATH -${{ddAth.toFixed(2)}}%)`;
        updatePacketDynamicLines();
      }} catch {{
        if (valEl) valEl.textContent = 'Unavailable';
        if (tsEl) tsEl.textContent = 'Live spot unavailable — showing closed UTC candle';
      }} finally {{
        if (btn) btn.textContent = 'Refresh Spot';
      }}
    }}

    document.getElementById('refresh-spot-btn')?.addEventListener('click', refreshLiveSpot);
    refreshLiveSpot();
  </script>
</body>
</html>
"""


def build_readme_status_block(report: Dict[str, Any]) -> str:
    pack_no = report["pack_number"]
    ev = report["evaluated_at"]
    nxt = report["next_scheduled_run"]
    live = report["live"]
    ret = report["return_study"]
    t = live["rule1_timer"]
    bv = live["derivatives"]["binance_vision_metrics"]
    okx = live["derivatives"]["okx_proxy"]
    feeds = report["feeds"]

    bv_str = f"`{_fmt_billions(bv['peak_value_usdt'])}` ({bv['date_utc']})" if bv.get("ok") else "`UNAVAILABLE`"
    okx_str = (
        f"OI `{_fmt_billions(okx['oi_usd'])}` · FR `{_fmt_signed_pct(okx['latest_funding_pct'], 4)}/8h`"
        if (okx.get("oi_ok") or okx.get("funding_ok"))
        else "`UNAVAILABLE`"
    )

    lines = [
        README_START,
        f"## Live Status — `Pack #{pack_no}` (`{live['posture']['label']}`)",
        "",
        "| Metric | Value |",
        "| :--- | :--- |",
        f"| **Pack #** | **`Pack #{pack_no}`** |",
        f"| **Updated** | `{ev['dual']}` |",
        f"| **Next Scheduled Update** | `{nxt['dual']}` ([Run manually]({WORKFLOW_URL})) |",
        f"| **Closed UTC Daily Spot** | **`{_fmt_usd(live['latest_close'])}`** (`{live['latest_day_utc']} UTC`, `{_fmt_signed_pct(live['daily_change_pct'], 2)}`) |",
        f"| **Standing ATH** | `{_fmt_usd(live['ath_high'])}` (`{live['ath_day_utc']} UTC`, `{live['days_since_ath']}d` ago · now `−{live['drawdown_from_ath_close_pct']:.2f}%`) |",
        f"| **Post-ATH Trough** | `{_fmt_usd(live['post_ath_low'])}` (`{live['post_ath_low_date']} UTC` · `−{live['breach_below_prior_cycle_pct']:.2f}%` vs `{_fmt_usd(live['prior_cycle_ath_usd'], 0)}`) |",
        f"| **Rule 1 (10-Day Timer)** | `{'ACTIVE Day ' + str(t['days_elapsed']) + '/10' if t['active'] else 'STANDBY'}` (−10% close `{_fmt_usd(t['close_10pct_level'])}` · −17% low `{_fmt_usd(t['wick_17pct_level'])}`) |",
        f"| **Return Below Prior ATH** | `{ret['returned_eventually']}/{ret['total_records']}` Binance UTC days (`{ret['returned_21d']}/{ret['total_records']}` in 21d · `{ret['pending_count']}` pending) |",
        f"| **Derivatives Context** | BV Daily OI: {bv_str} · OKX Proxy: {okx_str} |",
        f"| **Feed Status** | Spot (`{feeds['spot']['source']}`): `{'OK' if feeds['spot']['ok'] else 'ERR'}` · BV OI: `{'OK' if bv.get('ok') else 'ERR'}` · OKX: `{'OK' if okx.get('ok') else 'ERR'}` |",
        README_END,
    ]
    return "\n".join(lines)


def build_full_readme(report: Dict[str, Any]) -> str:
    status_block = build_readme_status_block(report)
    return f"""# BTC ATH & Crash Monitor

Automated, zero-key **Bitcoin (`BTC/USDT`) ATH & Crash Risk Monitor** and **Return-Below-Previous-ATH Tracker** hosted on GitHub Actions + GitHub Pages.

- **Live Dashboard:** [{PAGES_URL}]({PAGES_URL})
- **Manual Refresh:** [Run GitHub Actions Workflow]({WORKFLOW_URL})
- **Public JSON Snapshot:** [`docs/data/latest.json`](docs/data/latest.json)
- **Schedule:** Daily at `00:10 UTC | 08:10 SGT` (after UTC daily candle close)

{status_block}

## What This Monitors

1. **Study 1 — ATH & Crash Validation Audit (24 Dec 2026 UTC)**
   - First `−10%` closing drop on days 3–8 post-ATH: **27/106 (25.5%)** vs **358/3,224 (11.1%)** on other days (~2.3× elevated risk)
   - Both timing rules (days 3–8 close & days 4–9 deepest low `≥17%`): **18/106 (17.0%)** vs **184/3,224 (5.7%)**
   - Record notional OI + positive funding (66 covered ATHs since Nov 2020): **11/40** timed close, **4/40** both (0 in BTC-unit OI)
   - 25-day pivot double tops (38 pivots / 61 pairs), `+4%` order feasibility (**2/7** reached; **2/5** forward >20% 90d drops)
   - Illustrative spot rotation (0.10 BTC, 0.10% fee/side, 11 cycles): 7d **0.0995 BTC (−0.5%)**, 14d **0.0729 BTC (−27.1%)**, 21d **0.0664 BTC (−33.6%)**
   - Cycle downside floor (16–22% below `$69,000` prior ATH): **Invalidated** on `2026-12-03 UTC` (low `$40,832.87` on `2026-12-05 UTC`)
2. **Study 2 — Return Below Previous ATH (24 Dec 2026 UTC)**
   - **106/106 (100%)** Binance `BTC/USDT` record days eventually traded strictly below the previous ATH on a later UTC day
   - **75/106** next day · **92/106** within 7d · **95/106** within 21d · **100/106** within 365d · **6** waited >1 year (max **549 days** from `2020-12-16`)
   - Day-0 breakout close split (21d follow-up): closed *below* old ATH = **49/49** traded lower (43 closed lower) vs closed *above* = **46/57** traded lower (37 closed lower)
   - Counterexample: **Bitstamp `BTC/USD` `2017-05-01`** intraday record of **`$1,374.00`** was never revisited
3. **One-Click AI Data Packet**
   - Every dashboard build increments **`Pack #N`** and stamps **`UTC | SGT (UTC+8)`** timestamps.
   - Click **`Copy Data Packet`** to copy a structured Markdown summary + compact JSON block (including live browser intraday spot if reachable) ready to paste into any AI chat for interactive Q&A.

## Important Caveats

- This is a **risk-monitoring framework**, not a validated automated selling strategy.
- All timestamps are strictly pinned to **`UTC`** and **`SGT (UTC+8)`**.
- Missing or unreachable feeds are explicitly labeled `DATA UNAVAILABLE — unverified`.
- Zero API keys or exchange credentials are used; `fapi.binance.com` is intentionally avoided in favor of `data-api.binance.vision`, `data.binance.vision`, and OKX public proxies.

## Run Locally (Python 3.10+ stdlib only)

```bash
python -m unittest discover -s tests -v
python scripts/run_monitor.py --offline   # reproduce without network access
python scripts/run_monitor.py             # fetch latest closed UTC candles & rebuild docs/
```
"""


def _build_compact_public_json(report: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "schema_version": report["schema_version"],
        "pack_number": report["pack_number"],
        "evaluated_at": report["evaluated_at"],
        "next_scheduled_run": report["next_scheduled_run"],
        "feeds": report["feeds"],
        "live": report["live"],
        "baseline_summary": {
            "input_days": report["baseline_audit"]["input_days"],
            "total_days": report["baseline_audit"]["total_days"],
            "by_year": report["baseline_audit"]["by_year"],
            "rates": report["baseline_audit"]["rates"],
            "pivots_count": report["baseline_audit"]["pivots_count"],
            "pairs_count": report["baseline_audit"]["pairs_count"],
            "pair_groups": report["baseline_audit"]["pair_groups"],
            "target_test": report["baseline_audit"]["target_test"],
            "close_scenarios": report["baseline_audit"]["close_scenarios"],
            "cycles": report["baseline_audit"]["cycles"],
            "leverage": report["baseline_audit"]["leverage"],
            "oi_coverage": report["baseline_audit"]["oi_coverage"],
        },
        "return_study_summary": {
            k: v
            for k, v in report["return_study"].items()
            if k != "records"
        },
    }


def render_all(report: Dict[str, Any], base_dir: Path = BASE_DIR) -> None:
    docs_dir = base_dir / "docs"
    data_dir = docs_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    (docs_dir / ".nojekyll").write_text("", encoding="utf-8")
    (docs_dir / "index.html").write_text(build_html(report), encoding="utf-8")
    (data_dir / "latest.json").write_text(
        json.dumps(_build_compact_public_json(report), indent=2) + "\n", encoding="utf-8"
    )

    readme_path = base_dir / "README.md"
    if readme_path.exists():
        content = readme_path.read_text(encoding="utf-8")
        if README_START in content and README_END in content:
            head = content.split(README_START)[0]
            tail = content.split(README_END)[1]
            readme_path.write_text(head + build_readme_status_block(report) + tail, encoding="utf-8")
        else:
            readme_path.write_text(build_full_readme(report), encoding="utf-8")
    else:
        readme_path.write_text(build_full_readme(report), encoding="utf-8")

    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        with open(gh_summary, "a", encoding="utf-8") as fh:
            fh.write(build_readme_status_block(report).replace(README_START, "").replace(README_END, "") + "\n")
