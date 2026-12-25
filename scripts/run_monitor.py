"""CLI orchestrator for BTC ATH & Crash Monitor.

Usage:
  python scripts/run_monitor.py [--offline] [--no-increment] [--out-file state/latest_report.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from scripts.analyzer import AUDIT_CUTOFF_DAY, build_full_report
from scripts.collectors import (
    UNAVAILABLE,
    fetch_binance_spot_1m_for_day,
    fetch_binance_vision_futures_metrics_latest,
    fetch_okx_derivatives_proxy,
    update_spot_store,
)
from scripts.render_dashboard import render_all
from scripts.timeutil import fmt_dual_date_ts, next_scheduled_run, utc_now


def _load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run BTC ATH & Crash Monitor")
    parser.add_argument("--offline", action="store_true", help="Skip all network calls and use local frozen/stored data")
    parser.add_argument("--no-increment", action="store_true", help="Do not increment pack_number")
    parser.add_argument("--out-file", default="state/latest_report.json", help="Output path for latest report JSON")
    args = parser.parse_args()

    state_path = BASE_DIR / "state" / "state.json"
    out_path = BASE_DIR / args.out_file
    baseline_dir = BASE_DIR / "data" / "baseline"
    spot_store_path = BASE_DIR / "data" / "spot_daily.json"

    prev_state: Dict[str, Any] = _load_json(state_path, default={}) or {}
    prev_pack = int(prev_state.get("pack_number", 0))
    pack_number = prev_pack if args.no_increment else prev_pack + 1
    extra_same_day_map: Dict[str, Any] = dict(prev_state.get("extra_same_day_dip", {}))

    now_utc = utc_now()
    evaluated_ts = fmt_dual_date_ts(now_utc)
    next_run_ts = fmt_dual_date_ts(next_scheduled_run(now_utc, hour=0, minute=10))

    # 1. Update closed UTC daily spot candles
    spot_rows, spot_status = update_spot_store(
        spot_store_path,
        baseline_dir / "spot.json",
        offline=args.offline,
    )

    # 2. Load frozen baseline datasets
    oi_data = _load_json(baseline_dir / "open_interest.json")
    intraday_data = _load_json(baseline_dir / "intraday.json")
    crosscheck_data = _load_json(baseline_dir / "crosscheck.json")
    study_meta = _load_json(baseline_dir / "record_high_study_meta.json")

    # 3. Check if any NEW record days happened after 2026-12-23 -> fetch 1m same-day dip
    if not args.offline:
        running_max = Decimal(spot_rows[0][2])
        for row in spot_rows[1:]:
            d_iso, hi = row[0], Decimal(row[2])
            if hi > running_max:
                if d_iso > AUDIT_CUTOFF_DAY and d_iso not in extra_same_day_map:
                    res_1m = fetch_binance_spot_1m_for_day(d_iso, running_max)
                    if res_1m["ok"]:
                        extra_same_day_map[d_iso] = res_1m["same_day_dip"]
                running_max = hi

    # 4. Collect live derivatives context
    if args.offline:
        derivatives_live = {
            "binance_vision_metrics": {"ok": False, "source": "data.binance.vision", "date_utc": None, "error": f"{UNAVAILABLE} (offline mode)"},
            "okx_proxy": {"ok": False, "oi_ok": False, "funding_ok": False, "source": "OKX BTC-USDT-SWAP (proxy)", "error": f"{UNAVAILABLE} (offline mode)"},
        }
    else:
        bv_metrics = fetch_binance_vision_futures_metrics_latest(now_utc.date())
        okx_proxy = fetch_okx_derivatives_proxy()
        derivatives_live = {
            "binance_vision_metrics": bv_metrics,
            "okx_proxy": okx_proxy,
        }

    feed_status = {
        "spot": spot_status,
        "binance_vision_metrics_ok": bool(derivatives_live["binance_vision_metrics"].get("ok")),
        "okx_oi_ok": bool(derivatives_live["okx_proxy"].get("oi_ok")),
        "okx_funding_ok": bool(derivatives_live["okx_proxy"].get("funding_ok")),
    }

    # 5. Run full dual-study analysis
    report = build_full_report(
        spot_rows=spot_rows,
        oi_data=oi_data,
        intraday_data=intraday_data,
        crosscheck_data=crosscheck_data,
        study_meta=study_meta,
        derivatives_live=derivatives_live,
        feed_status=feed_status,
        pack_number=pack_number,
        evaluated_ts=evaluated_ts,
        next_run_ts=next_run_ts,
        extra_same_day_map=extra_same_day_map,
    )

    # 6. Persist state, report, and render dashboard/README
    _save_json(out_path, report)
    new_state = {
        "pack_number": pack_number,
        "last_run_utc": evaluated_ts["iso_utc"],
        "last_closed_day_utc": report["live"]["latest_day_utc"],
        "posture_code": report["live"]["posture"]["code"],
        "sources_ok": {
            "spot": bool(spot_status["ok"]),
            "binance_vision_metrics": feed_status["binance_vision_metrics_ok"],
            "okx_oi_proxy": feed_status["okx_oi_ok"],
            "okx_funding_proxy": feed_status["okx_funding_ok"],
        },
        "extra_same_day_dip": extra_same_day_map,
    }
    _save_json(state_path, new_state)
    render_all(report, base_dir=BASE_DIR)

    print(
        f"Pack #{pack_number} | {evaluated_ts['dual']} | "
        f"last_day={report['live']['latest_day_utc']} (+{spot_status['new_days_added']} new) | "
        f"close=${float(report['live']['latest_close']):,.2f} | "
        f"posture={report['live']['posture']['code']} | "
        f"BV_OI={feed_status['binance_vision_metrics_ok']} | "
        f"OKX_OI={feed_status['okx_oi_ok']} OKX_FR={feed_status['okx_funding_ok']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
