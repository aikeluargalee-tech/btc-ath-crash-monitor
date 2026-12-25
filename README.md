# BTC ATH & Crash Monitor

Automated, zero-key **Bitcoin (`BTC/USDT`) ATH & Crash Risk Monitor** and **Return-Below-Previous-ATH Tracker** hosted on GitHub Actions + GitHub Pages.

- **Live Dashboard:** [https://aikeluargalee-tech.github.io/btc-ath-crash-monitor/](https://aikeluargalee-tech.github.io/btc-ath-crash-monitor/)
- **Complete Research Paper:** [`docs/P23.2-BTC-ATH-Crash-Complete-Paper.md`](docs/P23.2-BTC-ATH-Crash-Complete-Paper.md)
- **Manual Refresh:** [Run GitHub Actions Workflow](https://github.com/aikeluargalee-tech/btc-ath-crash-monitor/actions/workflows/ath_monitor.yml)
- **Public JSON Snapshot:** [`docs/data/latest.json`](docs/data/latest.json)
- **Schedule:** Daily at `00:10 UTC | 08:10 SGT` (after UTC daily candle close)

<!-- LIVE_STATUS_START -->
## Live Status — `Pack #2` (`DEEP DRAWDOWN (≥50%)`)

| Metric | Value |
| :--- | :--- |
| **Pack #** | **`Pack #2`** |
| **Updated** | `2026-12-25 03:07 UTC | 2026-12-25 11:07 SGT` |
| **Next Scheduled Update** | `2026-12-26 00:10 UTC | 2026-12-26 08:10 SGT` ([Run manually](https://github.com/aikeluargalee-tech/btc-ath-crash-monitor/actions/workflows/ath_monitor.yml)) |
| **Closed UTC Daily Spot** | **`$49,212.94`** (`2026-12-24 UTC`, `+4.56%`) |
| **Standing ATH** | `$126,199.63` (`2025-10-06 UTC`, `444d` ago · now `−61.00%`) |
| **Post-ATH Trough** | `$40,832.87` (`2026-12-05 UTC` · `−40.82%` vs `$69,000`) |
| **Rule 1 (10-Day Timer)** | `STANDBY` (−10% close `$112,192.69` · −17% low `$104,745.69`) |
| **Return Below Prior ATH** | `106/106` Binance UTC days (`95/106` in 21d · `0` pending) |
| **Derivatives Context** | BV Daily OI: `$5.55B` (2026-12-23) · OKX Proxy: OI `$1.66B` · FR `+0.0021%/8h` |
| **Feed Status** | Spot (`data-api.binance.vision (up_to_date)`): `OK` · BV OI: `OK` · OKX: `OK` |
<!-- LIVE_STATUS_END -->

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
