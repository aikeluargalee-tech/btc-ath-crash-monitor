"""Comprehensive unit tests for btc-ath-crash-monitor.

Verifies exact parity with:
- 1.2.1 ATH-Crash-Validation-2026-12-24.pdf / audit.py / check.py
- 5. BTC-Record-High-Study-2026-12-24.pdf
- Live edge cases (new ATH timer, flush alert, failed breakout)
- Strict UTC / SGT (UTC+8) formatting & HTML/Copy-Data-Packet contracts
"""
from __future__ import annotations

import html
import json
import re
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from scripts.analyzer import (
    build_full_report,
    compute_baseline_audit,
    compute_live_monitor,
    compute_return_below_prior_ath,
)
from scripts.render_dashboard import build_data_packet, build_html
from scripts.timeutil import fmt_dual_date_ts, fmt_dual_ts, next_scheduled_run


def _load(rel: str):
    return json.loads((BASE_DIR / rel).read_text(encoding="utf-8"))


class TestBaselineParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.spot = _load("data/baseline/spot.json")
        cls.oi = _load("data/baseline/open_interest.json")
        cls.intraday = _load("data/baseline/intraday.json")
        cls.crosscheck = _load("data/baseline/crosscheck.json")
        cls.meta = _load("data/baseline/record_high_study_meta.json")
        cls.audit = compute_baseline_audit(cls.spot, cls.oi, cls.intraday, cls.crosscheck)
        cls.ret_study = compute_return_below_prior_ath(cls.spot, cls.meta)

    def test_study1_record_counts_and_timing_rates(self) -> None:
        a = self.audit
        self.assertEqual(a["input_days"], 3341)
        self.assertEqual(a["total_days"], 3416)
        self.assertEqual(a["new_ath_after_cut"], [])
        self.assertEqual(a["by_year"], {"2017": 40, "2020": 11, "2021": 23, "2024": 20, "2025": 12})

        ath = a["rates"]["ath"]
        oth = a["rates"]["other"]
        self.assertEqual((ath["n"], ath["close_timed"], ath["low_timed"], ath["combined"], ath["combined_capped"]), (106, 27, 22, 18, 17))
        self.assertEqual((ath["close_10d"], ath["low_10d"]), (33, 32))
        self.assertEqual((oth["n"], oth["close_timed"], oth["low_timed"], oth["combined"], oth["combined_capped"]), (3224, 358, 253, 184, 176))
        self.assertEqual((a["rates"]["deoverlap"]["n"], a["rates"]["deoverlap"]["combined"]), (27, 4))
        self.assertEqual((a["rates"]["within5"]["n"], a["rates"]["within5"]["close_timed"], a["rates"]["within5"]["combined"]), (255, 23, 8))
        self.assertEqual((a["rates"]["first_in_cluster"]["combined"], a["rates"]["last_in_cluster"]["combined"]), (1, 5))
        self.assertEqual((a["rates"]["recent"]["n"], a["rates"]["recent"]["combined"]), (32, 4))

    def test_study1_pivots_pairs_targets_and_rotations(self) -> None:
        a = self.audit
        self.assertEqual(a["pivots_count"], 38)
        self.assertEqual(a["pairs_count"], 61)
        self.assertEqual(a["pair_groups"]["all"]["dates"], 26)
        self.assertEqual(a["pair_groups"]["flat"]["n"], 10)
        self.assertEqual(a["pair_groups"]["flat"]["full500"], 8)
        self.assertEqual(a["pair_groups"]["flat"]["full50"], 4)

        listed = a["pair_groups"]["listed"]
        self.assertEqual(listed["n"], 7)
        self.assertEqual(listed["targets"], 2)
        self.assertEqual(listed["over20_90"], 5)
        self.assertEqual(listed["seen50"], 4)

        tt = a["target_test"]
        self.assertEqual((tt["candidates"], tt["dates"], tt["down20_90"], tt["btc_gains_21"], tt["timer_hits"]), (7, 5, 2, 2, 2))

        self.assertEqual(a["distinct_close_signals"], 15)
        for delay, wins, expected_end in [("7", 7, 0.0995109), ("14", 4, 0.0728892), ("21", 6, 0.0663960)]:
            sc = a["close_scenarios"][delay]
            self.assertEqual(sc["n"], 11)
            self.assertEqual(sc["wins"], wins)
            self.assertAlmostEqual(float(sc["end_from_0_1_btc"]), expected_end, places=6)

    def test_study1_leverage_and_cycle_breach(self) -> None:
        a = self.audit
        self.assertEqual(a["oi_coverage"]["days"], 1862)
        self.assertEqual(a["oi_coverage"]["valid_intervals"], 535235)
        self.assertEqual(a["oi_coverage"]["peak_value_day"], "2025-10-05")
        self.assertEqual(a["leverage"]["latest_positive"]["n"], 66)
        self.assertEqual((a["leverage"]["daily_value_pos"]["n"], a["leverage"]["daily_value_pos"]["close_timed"], a["leverage"]["daily_value_pos"]["combined"]), (40, 11, 4))
        self.assertEqual(a["leverage"]["daily_qty_pos"]["n"], 0)
        self.assertEqual(a["leverage"]["after_cross_value"]["n"], 39)

        cyc = a["cycles"]
        self.assertEqual(cyc["first_beyond22"], "2026-12-03")
        self.assertEqual(cyc["events"]["2025-10-06"]["updated500"]["min_date"], "2026-12-05")
        self.assertEqual(Decimal(cyc["events"]["2025-10-06"]["updated500"]["low"]), Decimal("40832.87000000"))
        self.assertAlmostEqual(cyc["updated_breach_pct"], 40.821928, places=4)
        self.assertAlmostEqual(cyc["events"]["2025-10-06"]["updated500"]["depth_pct"], 67.644224, places=4)

    def test_study2_return_below_prior_ath_parity(self) -> None:
        r = self.ret_study
        self.assertEqual(r["total_records"], 106)
        self.assertEqual(r["returned_next_day"], 75)
        self.assertEqual(r["returned_7d"], 92)
        self.assertEqual(r["returned_21d"], 95)
        self.assertEqual(r["returned_365d"], 100)
        self.assertEqual(r["returned_eventually"], 106)
        self.assertEqual(r["pending_count"], 0)
        self.assertEqual(r["over_1y_count"], 6)
        self.assertEqual(r["same_day_dip_count"], 101)
        self.assertEqual(r["max_wait"]["day"], "2020-12-16")
        self.assertEqual(r["max_wait"]["wait_days"], 549)

        split = r["by_breakout_close"]
        self.assertEqual((split["closed_below_old_high"]["n"], split["closed_below_old_high"]["lower_trade_21d"], split["closed_below_old_high"]["lower_close_21d"]), (49, 49, 43))
        self.assertEqual((split["closed_above_old_high"]["n"], split["closed_above_old_high"]["lower_trade_21d"], split["closed_above_old_high"]["lower_close_21d"]), (57, 46, 37))


class TestLiveEdgeCasesAndRendering(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.spot = _load("data/baseline/spot.json")
        cls.oi = _load("data/baseline/open_interest.json")
        cls.intraday = _load("data/baseline/intraday.json")
        cls.crosscheck = _load("data/baseline/crosscheck.json")
        cls.meta = _load("data/baseline/record_high_study_meta.json")
        cls.audit = compute_baseline_audit(cls.spot, cls.oi, cls.intraday, cls.crosscheck)

    def _extend_spot(self, extra_rows):
        rows = [list(r) for r in self.spot]
        rows.extend(extra_rows)
        return rows

    def test_synthetic_new_ath_timer_and_flush_alert(self) -> None:
        # Day 0: new ATH at 130,000, close 128,000 (held above prior 126,199.63)
        extended = self._extend_spot([
            ["2026-12-24", "125000.00", "130000.00", "124000.00", "128000.00"],
            ["2026-12-25", "128000.00", "128500.00", "126500.00", "127000.00"],
        ])
        ret = compute_return_below_prior_ath(extended, self.meta)
        deriv = {"binance_vision_metrics": {"ok": False}, "okx_proxy": {"ok": False, "oi_ok": False, "funding_ok": False}}
        live = compute_live_monitor(extended, deriv, self.audit, ret)
        self.assertEqual(live["posture"]["code"], "ATH_TIMER_WATCH")
        self.assertTrue(live["rule1_timer"]["active"])
        self.assertEqual(live["rule1_timer"]["days_elapsed"], 1)
        self.assertEqual(Decimal(live["rule1_timer"]["close_10pct_level"]), Decimal("115200.00"))
        self.assertEqual(Decimal(live["rule1_timer"]["wick_17pct_level"]), Decimal("107900.00"))
        self.assertEqual(Decimal(live["rule1_timer"]["wick_44pct_level"]), Decimal("72800.00"))
        self.assertEqual(ret["pending_count"], 1)

        # Add Day 3 close <= 115,200 -> ATH_FLUSH_ALERT
        extended2 = self._extend_spot([
            ["2026-12-24", "125000.00", "130000.00", "124000.00", "128000.00"],
            ["2026-12-25", "128000.00", "128500.00", "125000.00", "126000.00"],
            ["2026-12-26", "126000.00", "126500.00", "120000.00", "122000.00"],
            ["2026-12-27", "122000.00", "122500.00", "113000.00", "114000.00"],
        ])
        ret2 = compute_return_below_prior_ath(extended2, self.meta)
        live2 = compute_live_monitor(extended2, deriv, self.audit, ret2)
        self.assertEqual(live2["posture"]["code"], "ATH_FLUSH_ALERT")
        self.assertTrue(live2["rule1_timer"]["close_timed_hit"])
        self.assertEqual(live2["rule1_timer"]["first_10_close_day"], 3)

    def test_synthetic_failed_breakout_after_day10(self) -> None:
        base_d = date(2026, 12, 24)
        extra = [[base_d.isoformat(), "125000.00", "127000.00", "123000.00", "124000.00"]]
        for k in range(1, 13):
            extra.append([(base_d + timedelta(days=k)).isoformat(), "124000.00", "126500.00", "123500.00", "125000.00"])
        extended = self._extend_spot(extra)
        ret = compute_return_below_prior_ath(extended, self.meta)
        deriv = {"binance_vision_metrics": {"ok": False}, "okx_proxy": {"ok": False, "oi_ok": False, "funding_ok": False}}
        live = compute_live_monitor(extended, deriv, self.audit, ret)
        self.assertFalse(live["rule1_timer"]["active"])
        self.assertTrue(live["failed_breakout_recent"])
        self.assertEqual(live["posture"]["code"], "FAILED_BREAKOUT_WATCH")

    def test_timezone_helpers_strict_utc_and_sgt(self) -> None:
        dt = datetime(2026, 12, 25, 2, 30, tzinfo=timezone.utc)
        dual = fmt_dual_ts(dt)
        self.assertEqual(dual, "2026-12-25 02:30 UTC | 2026-12-25 10:30 SGT")
        nxt = next_scheduled_run(dt, hour=0, minute=10)
        self.assertEqual(nxt, datetime(2026, 12, 26, 0, 10, tzinfo=timezone.utc))

    def test_rendered_html_and_data_packet_contracts(self) -> None:
        now = datetime(2026, 12, 25, 3, 0, tzinfo=timezone.utc)
        report = build_full_report(
            spot_rows=self.spot,
            oi_data=self.oi,
            intraday_data=self.intraday,
            crosscheck_data=self.crosscheck,
            study_meta=self.meta,
            derivatives_live={"binance_vision_metrics": {"ok": False, "error": "DATA UNAVAILABLE — unverified"}, "okx_proxy": {"ok": False, "oi_ok": False, "funding_ok": False}},
            feed_status={"spot": {"ok": True, "source": "test", "last_day": "2026-12-23", "new_days_added": 0}},
            pack_number=1,
            evaluated_ts=fmt_dual_date_ts(now),
            next_run_ts=fmt_dual_date_ts(next_scheduled_run(now, 0, 10)),
        )
        packet = build_data_packet(report)
        self.assertIn("Pack #1", packet)
        self.assertIn("2026-12-25 03:00 UTC | 2026-12-25 11:00 SGT", packet)
        m = re.search(r"```json\s*(\{.*?\})\s*```", packet, flags=re.S)
        self.assertIsNotNone(m, "Data packet must include fenced JSON block")
        parsed = json.loads(m.group(1))
        self.assertEqual(parsed["pack_number"], 1)
        self.assertEqual(parsed["audit_baselines"]["study2_returned_eventually"], 106)

        doc = build_html(report)
        for token in (
            'meta name="color-scheme" content="dark"',
            "Pack #1",
            'command="--copy"',
            'commandfor="data-packet"',
            'id="data-packet"',
            'role="status"',
            'command="--sort"',
            'aria-description="Sortable"',
            "Asia/Singapore",
            "gho_" not in doc and "Copy Data Packet" or "MISSING",
        ):
            self.assertIn(token, doc)
        self.assertNotIn("local time", doc.lower())
        self.assertNotIn("gho_", doc)
        # Ensure HTML-escaped packet decodes cleanly
        code_m = re.search(r'<code id="data-packet">(.*?)</code>', doc, flags=re.S)
        self.assertIsNotNone(code_m)
        self.assertIn("BTC ATH & CRASH MONITOR DATA PACKET (Pack #1)", html.unescape(code_m.group(1)))


if __name__ == "__main__":
    unittest.main()
