"""Keyless public market telemetry collectors (zero fapi.binance.com usage)."""
from __future__ import annotations

import csv
import io
import json
import urllib.parse
import urllib.request
import zipfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

USER_AGENT = "btc-ath-crash-monitor/1.0 (public-data-only)"
UNAVAILABLE = "DATA UNAVAILABLE — unverified"
SPOT_START_DATE = date(2017, 8, 17)
BASELINE_LAST_DAY = "2026-12-23"


def _http_get_bytes(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json,*/*"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _http_get_json(url: str, timeout: int = 20) -> Any:
    return json.loads(_http_get_bytes(url, timeout=timeout).decode("utf-8"))


def _day_ms(day_iso: str) -> int:
    return int(datetime.fromisoformat(day_iso).replace(tzinfo=timezone.utc).timestamp() * 1000)


def _ms_to_day(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).date().isoformat()


def fetch_okx_spot_daily_utc(start_date_iso: str, now_ms: Optional[int] = None) -> Dict[str, Any]:
    """Fallback spot daily bars using OKX 1Dutc (NOT 1D, which opens at 16:00 UTC / 00:00 UTC+8)."""
    if now_ms is None:
        now_ms = int(datetime.now(tz=timezone.utc).timestamp() * 1000)
    params = urllib.parse.urlencode({"instId": "BTC-USDT", "bar": "1Dutc", "limit": 100})
    url = f"https://www.okx.com/api/v5/market/candles?{params}"
    try:
        payload = _http_get_json(url)
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        if str(payload.get("code", "")) != "0" or not rows:
            return {"ok": False, "source": "okx_spot_1Dutc_fallback", "rows": [], "error": UNAVAILABLE}
        parsed: List[List[str]] = []
        for r in rows:
            confirm = str(r[8]) if len(r) > 8 else "1"
            ts_ms = int(r[0])
            close_ms = ts_ms + 86400000 - 1
            if confirm != "1" or close_ms > now_ms:
                continue
            d_iso = _ms_to_day(ts_ms)
            if d_iso < start_date_iso:
                continue
            parsed.append([d_iso, str(r[1]), str(r[2]), str(r[3]), str(r[4])])
        parsed.sort(key=lambda x: x[0])
        return {
            "ok": True,
            "source": "okx_spot_1Dutc_fallback",
            "rows": parsed,
            "error": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "source": "okx_spot_1Dutc_fallback",
            "rows": [],
            "error": f"{UNAVAILABLE} ({type(exc).__name__}: {exc})",
        }


def fetch_binance_spot_daily_since(start_date_iso: str, now_ms: Optional[int] = None) -> Dict[str, Any]:
    """Fetch completed UTC daily spot candles from data-api.binance.vision starting at start_date_iso."""
    if now_ms is None:
        now_ms = int(datetime.now(tz=timezone.utc).timestamp() * 1000)
    cursor_ms = _day_ms(start_date_iso)
    collected: List[List[str]] = []
    try:
        for _ in range(10):
            params = urllib.parse.urlencode(
                {"symbol": "BTCUSDT", "interval": "1d", "startTime": cursor_ms, "limit": 1000}
            )
            url = f"https://data-api.binance.vision/api/v3/klines?{params}"
            batch = _http_get_json(url)
            if not isinstance(batch, list):
                raise ValueError("Unexpected klines response type")
            if not batch:
                break
            added = 0
            last_open_ms = cursor_ms
            for r in batch:
                open_ms = int(r[0])
                close_ms = int(r[6])
                last_open_ms = open_ms
                if close_ms > now_ms:
                    continue
                d_iso = _ms_to_day(open_ms)
                collected.append([d_iso, str(r[1]), str(r[2]), str(r[3]), str(r[4])])
                added += 1
            if len(batch) < 1000 or added == 0:
                break
            cursor_ms = last_open_ms + 86400000
        dedup = {row[0]: row for row in collected if row[0] >= start_date_iso}
        rows = [dedup[k] for k in sorted(dedup)]
        return {
            "ok": True,
            "source": "data-api.binance.vision",
            "rows": rows,
            "error": None,
        }
    except Exception as exc:
        fb = fetch_okx_spot_daily_utc(start_date_iso, now_ms=now_ms)
        if fb["ok"]:
            fb["primary_error"] = f"{UNAVAILABLE} (binance_vision {type(exc).__name__}: {exc})"
            return fb
        return {
            "ok": False,
            "source": "data-api.binance.vision",
            "rows": [],
            "error": f"{UNAVAILABLE} (binance_vision {type(exc).__name__}: {exc}; okx_fallback={fb['error']})",
        }


def fetch_binance_spot_1m_for_day(day_iso: str, old_high: Decimal) -> Dict[str, Any]:
    """Fetch 1m spot candles for a single new record UTC day to check same-day dip below old_high."""
    start_ms = _day_ms(day_iso)
    end_ms = start_ms + 86400000 - 1
    bars: List[Any] = []
    try:
        for chunk_start in (start_ms, start_ms + 1000 * 60000):
            chunk_end = min(chunk_start + 1000 * 60000 - 1, end_ms)
            if chunk_start > chunk_end:
                continue
            params = urllib.parse.urlencode(
                {
                    "symbol": "BTCUSDT",
                    "interval": "1m",
                    "startTime": chunk_start,
                    "endTime": chunk_end,
                    "limit": 1000,
                }
            )
            url = f"https://data-api.binance.vision/api/v3/klines?{params}"
            batch = _http_get_json(url, timeout=25)
            if not isinstance(batch, list):
                raise ValueError("Unexpected 1m klines payload")
            bars.extend(batch)
        if not bars:
            return {"ok": False, "day": day_iso, "same_day_dip": None, "first_record_minute_ms": None, "error": UNAVAILABLE}
        first_break_ms: Optional[int] = None
        same_day_dip = False
        for r in bars:
            ts_ms = int(r[0])
            hi = Decimal(str(r[2]))
            lo = Decimal(str(r[3]))
            if first_break_ms is None and hi > old_high:
                first_break_ms = ts_ms
                continue
            if first_break_ms is not None and lo < old_high:
                same_day_dip = True
                break
        return {
            "ok": first_break_ms is not None,
            "day": day_iso,
            "same_day_dip": same_day_dip if first_break_ms is not None else None,
            "first_record_minute_ms": first_break_ms,
            "bars": len(bars),
            "error": None if first_break_ms is not None else "Breakout minute not located in 1m bars",
        }
    except Exception as exc:
        return {
            "ok": False,
            "day": day_iso,
            "same_day_dip": None,
            "first_record_minute_ms": None,
            "error": f"{UNAVAILABLE} ({type(exc).__name__}: {exc})",
        }


def fetch_binance_vision_futures_metrics_latest(target_date: date) -> Dict[str, Any]:
    """Fetch latest available daily Binance futures metrics ZIP from data.binance.vision (T+1/T+2)."""
    last_err = UNAVAILABLE
    for offset in (0, 1, 2, 3):
        d = target_date - timedelta(days=offset)
        d_iso = d.isoformat()
        url = f"https://data.binance.vision/data/futures/um/daily/metrics/BTCUSDT/BTCUSDT-metrics-{d_iso}.zip"
        try:
            raw = _http_get_bytes(url, timeout=20)
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                if not zf.namelist():
                    raise ValueError("Empty ZIP")
                text = zf.read(zf.namelist()[0]).decode("utf-8-sig")
            reader = csv.reader(io.StringIO(text))
            header = next(reader, None)
            if not header or header[:4] != ["create_time", "symbol", "sum_open_interest", "sum_open_interest_value"]:
                raise ValueError(f"Unexpected metrics header: {header}")
            valid_rows: List[Tuple[str, Decimal, Decimal]] = []
            for r in reader:
                if len(r) < 4:
                    continue
                k, sym, q_s, v_s = r[:4]
                if sym != "BTCUSDT" or not q_s or not v_s:
                    continue
                q = Decimal(q_s)
                v = Decimal(v_s)
                if q <= 0 or v <= 0:
                    continue
                valid_rows.append((k, q, v))
            if not valid_rows:
                raise ValueError("No valid OI intervals")
            valid_rows.sort(key=lambda x: x[0])
            peak_qty_row = max(valid_rows, key=lambda x: x[1])
            peak_val_row = max(valid_rows, key=lambda x: x[2])
            latest_row = valid_rows[-1]
            return {
                "ok": True,
                "source": "data.binance.vision",
                "date_utc": d_iso,
                "url": url,
                "valid_intervals": len(valid_rows),
                "expected_intervals": 288,
                "peak_qty_btc": str(peak_qty_row[1]),
                "peak_value_usdt": str(peak_val_row[2]),
                "latest_qty_btc": str(latest_row[1]),
                "latest_value_usdt": str(latest_row[2]),
                "latest_create_time_utc": latest_row[0],
                "error": None,
            }
        except urllib.error.HTTPError as err:
            last_err = f"{UNAVAILABLE} (HTTP {err.code} for {d_iso})"
            if err.code == 404:
                continue
        except Exception as exc:
            last_err = f"{UNAVAILABLE} ({type(exc).__name__}: {exc})"
    return {
        "ok": False,
        "source": "data.binance.vision",
        "date_utc": None,
        "error": last_err,
    }


def fetch_okx_derivatives_proxy() -> Dict[str, Any]:
    """Fetch keyless OKX BTC-USDT-SWAP daily OI and 8H funding rate as a live derivatives proxy."""
    out: Dict[str, Any] = {
        "ok": False,
        "oi_ok": False,
        "funding_ok": False,
        "source": "OKX BTC-USDT-SWAP (proxy)",
        "oi_usd": None,
        "oi_coin_btc": None,
        "oi_date_utc": None,
        "oi_prev_usd": None,
        "oi_change_24h_pct": None,
        "latest_funding_rate": None,
        "latest_funding_pct": None,
        "latest_funding_time_utc": None,
        "funding_positive": None,
        "error": None,
    }
    errors: List[str] = []

    try:
        oi_url = "https://www.okx.com/api/v5/rubik/stat/contracts/open-interest-history?instId=BTC-USDT-SWAP&period=1D&limit=30"
        payload = _http_get_json(oi_url, timeout=15)
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        if str(payload.get("code", "")) != "0" or not rows:
            raise ValueError("Empty OKX OI response")
        parsed = []
        for r in rows:
            if isinstance(r, list) and len(r) >= 4:
                parsed.append((int(r[0]), Decimal(str(r[2])), Decimal(str(r[3]))))
        parsed.sort(key=lambda x: x[0])
        if parsed:
            ts_ms, oi_coin, oi_usd = parsed[-1]
            out["oi_ok"] = True
            out["oi_coin_btc"] = str(oi_coin)
            out["oi_usd"] = str(oi_usd)
            out["oi_date_utc"] = _ms_to_day(ts_ms)
            if len(parsed) >= 2 and parsed[-2][2] > 0:
                prev_usd = parsed[-2][2]
                out["oi_prev_usd"] = str(prev_usd)
                out["oi_change_24h_pct"] = round(float((oi_usd / prev_usd - 1) * 100), 4)
    except Exception as exc:
        errors.append(f"okx_oi: {type(exc).__name__}: {exc}")

    try:
        fr_url = "https://www.okx.com/api/v5/public/funding-rate-history?instId=BTC-USDT-SWAP&limit=30"
        payload = _http_get_json(fr_url, timeout=15)
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        if str(payload.get("code", "")) != "0" or not rows:
            raise ValueError("Empty OKX funding response")
        parsed_fr = []
        for r in rows:
            fr_val = r.get("realizedRate") or r.get("fundingRate")
            if fr_val in (None, ""):
                continue
            parsed_fr.append((int(r["fundingTime"]), Decimal(str(fr_val))))
        parsed_fr.sort(key=lambda x: x[0])
        if parsed_fr:
            ts_ms, rate = parsed_fr[-1]
            out["funding_ok"] = True
            out["latest_funding_rate"] = str(rate)
            out["latest_funding_pct"] = round(float(rate * 100), 6)
            out["latest_funding_time_utc"] = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")
            out["funding_positive"] = rate > 0
    except Exception as exc:
        errors.append(f"okx_funding: {type(exc).__name__}: {exc}")

    out["ok"] = bool(out["oi_ok"] or out["funding_ok"])
    if errors:
        out["error"] = f"{UNAVAILABLE} ({'; '.join(errors)})"
    return out


def validate_spot_rows(rows: List[List[str]]) -> None:
    """Validate contiguous UTC daily OHLC rows from 2017-08-17 onward."""
    if not rows:
        raise ValueError("Spot rows cannot be empty")
    for idx, r in enumerate(rows):
        expected_day = (SPOT_START_DATE + timedelta(days=idx)).isoformat()
        if r[0] != expected_day:
            raise ValueError(f"Non-contiguous UTC date at index {idx}: got {r[0]}, expected {expected_day}")
        o, h, l, c = map(Decimal, r[1:5])
        if not (l <= min(o, c) <= max(o, c) <= h):
            raise ValueError(f"Invalid OHLC bounds on {r[0]}: {r[1:5]}")


def update_spot_store(
    store_path: Path,
    baseline_path: Path,
    offline: bool = False,
    now_ms: Optional[int] = None,
) -> Tuple[List[List[str]], Dict[str, Any]]:
    """Load spot_daily.json (seeding from baseline), append completed UTC days, validate, and save."""
    if not store_path.exists():
        rows: List[List[str]] = json.loads(baseline_path.read_text(encoding="utf-8"))
        store_path.parent.mkdir(parents=True, exist_ok=True)
        store_path.write_text(json.dumps(rows, separators=(",", ":")) + "\n", encoding="utf-8")
    else:
        rows = json.loads(store_path.read_text(encoding="utf-8"))

    validate_spot_rows(rows)
    baseline_rows: List[List[str]] = json.loads(baseline_path.read_text(encoding="utf-8"))
    by_day = {r[0]: r for r in rows}
    # Preserve frozen baseline rows verbatim
    for br in baseline_rows:
        if br[0] <= BASELINE_LAST_DAY:
            by_day[br[0]] = br

    status: Dict[str, Any] = {
        "ok": True,
        "offline": offline,
        "source": "frozen_local_store",
        "previous_last_day": rows[-1][0],
        "new_days_added": 0,
        "error": None,
    }

    if not offline:
        last_d = date.fromisoformat(max(by_day))
        fetch_from = (last_d + timedelta(days=1)).isoformat()
        if now_ms is None:
            now_ms = int(datetime.now(tz=timezone.utc).timestamp() * 1000)
        today_utc = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).date()
        if date.fromisoformat(fetch_from) < today_utc:
            res = fetch_binance_spot_daily_since(fetch_from, now_ms=now_ms)
            status["source"] = res["source"]
            status["ok"] = res["ok"]
            status["error"] = res.get("error")
            if res.get("primary_error"):
                status["primary_error"] = res["primary_error"]
            if res["ok"] and res["rows"]:
                prev_count = len(by_day)
                for nr in res["rows"]:
                    if nr[0] > BASELINE_LAST_DAY:
                        by_day[nr[0]] = nr
                merged = [by_day[k] for k in sorted(by_day)]
                # Only commit merged rows if strictly contiguous
                try:
                    validate_spot_rows(merged)
                    rows = merged
                    status["new_days_added"] = len(by_day) - prev_count
                    store_path.write_text(json.dumps(rows, separators=(",", ":")) + "\n", encoding="utf-8")
                except Exception as exc:
                    status["ok"] = False
                    status["error"] = f"{UNAVAILABLE} (contiguity check failed: {exc})"
        else:
            status["source"] = "data-api.binance.vision (up_to_date)"
            status["ok"] = True

    status["last_day"] = rows[-1][0]
    status["total_days"] = len(rows)
    return rows, status
