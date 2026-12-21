#!/usr/bin/env python3
"""Garuda Momentum — robust long-only sleeve for predicted-crypto-race-02.

Stdlib only. Strategy: staged tranches into BTC/ETH/SOL, exposure scaled
by hourly EMA trend (dip sleeve when trend is down), trailing + hard stops,
global profit-lock / equity-stop / time-stop flatten. See README.md.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
WEIGHTS = {"BTC-USD": 0.5, "ETH-USD": 0.3, "SOL-USD": 0.2}
KRAKEN_PAIR = {"BTC-USD": "XBTUSD", "ETH-USD": "ETHUSD", "SOL-USD": "SOLUSD"}
KRAKEN_KEY = {"BTC-USD": "XXBTZUSD", "ETH-USD": "XETHZUSD", "SOL-USD": "SOLUSD"}
TRANCHES = 4
MIN_TRANCHE_USD = 250.0
CHASE_LIMIT = 1.01
TRAIL_STOP = 0.982
HARD_STOP = 0.978
PROFIT_LOCK = 1.012
EQUITY_STOP = 0.992
MIN_FILLS = 10
MIN_FILLS_DEADLINE = "2026-12-22T12:00:00Z"
ROUNDTRIP_USD = 500.0


def log(msg):
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{ts}] {msg}", flush=True)


def parse_time(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def ema(values, period):
    if not values:
        return None
    k = 2.0 / (period + 1)
    out = float(values[0])
    for v in values[1:]:
        out = float(v) * k + out * (1 - k)
    return out


def exposure_scale(closes):
    """1.0 uptrend, 0.6 dip sleeve (EMA8 well below EMA21), else 0.8."""
    if not closes or len(closes) < 5:
        return 0.8
    e8, e21 = ema(closes, 8), ema(closes, 21)
    if e8 is None or e21 is None or e21 <= 0:
        return 0.8
    if e8 < e21 * (1 - 0.005):
        return 0.6
    if e8 > e21:
        return 1.0
    return 0.8


def tranche_notional(equity, target_exposure, weight, scale):
    """One tranche size; 4 tranches never exceed the symbol target."""
    target = equity * target_exposure * weight * scale
    return target / TRANCHES


def symbol_target(equity, target_exposure, weight, scale):
    return equity * target_exposure * weight * scale


def stop_triggered(price, peak, avg_entry):
    if price is None or price <= 0:
        return False
    if peak and price < peak * TRAIL_STOP:
        return True
    if avg_entry and price < avg_entry * HARD_STOP:
        return True
    return False


def order_tag(commit8, seq):
    return f"mf1.{commit8}.{seq}"


def valid_commit8(s):
    return bool(s and re.fullmatch(r"[0-9a-f]{8}", s))


def load_api_key():
    key = os.environ.get("CT_API_KEY", "").strip()
    if key:
        return key
    path = os.environ.get("CT_API_KEY_FILE", "").strip()
    if path:
        text = Path(path).read_text(encoding="utf-8").strip()
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                return str(data.get("api_key") or data.get("key") or "").strip()
        except json.JSONDecodeError:
            pass
        return text
    return ""


def http_json(url, method="GET", body=None, api_key="", timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"user-agent": UA, "accept": "application/json"}
    if data is not None:
        headers["content-type"] = "application/json"
    if api_key:
        headers["authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
    return json.loads(raw) if raw.strip() else {}


def get_json_retry(url, api_key=""):
    last = None
    for attempt in range(3):
        try:
            return http_json(url, api_key=api_key)
        except Exception as exc:  # noqa: BLE001 - retry any transport error
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise last


def kraken_prices():
    pairs = ",".join(KRAKEN_PAIR[s] for s in WEIGHTS)
    data = get_json_retry(f"https://api.kraken.com/0/public/Ticker?pair={pairs}")
    result = data.get("result") or {}
    prices = {}
    for sym, key in KRAKEN_KEY.items():
        row = result.get(key) or {}
        c = row.get("c") or [None]
        if c[0] is not None:
            prices[sym] = float(c[0])
    return prices


def kraken_closes(symbol):
    pair = KRAKEN_PAIR[symbol]
    data = get_json_retry(
        f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=60")
    result = data.get("result") or {}
    rows = []
    for key, val in result.items():
        if key != "last" and isinstance(val, list):
            rows = val
            break
    return [float(r[4]) for r in rows if len(r) > 4]


class Bot:
    def __init__(self):
        self.dry = os.environ.get("BOT_DRY_RUN") == "1"
        self.api_url = os.environ.get(
            "PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
        self.api_key = load_api_key()
        self.commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
        self.state_path = Path(os.environ.get("BOT_STATE", "./bot-state.json"))
        self.tick_sec = float(os.environ.get("TICK_SEC", "300"))
        self.flatten_at = parse_time(
            os.environ.get("FLATTEN_AT", "2026-12-22T20:45:00Z"))
        self.target_exposure = float(os.environ.get("TARGET_EXPOSURE", "0.45"))
        self.start_equity = float(os.environ.get("START_EQUITY", "100000"))
        self.state = self.load_state()
        if not self.dry:
            if not self.api_key:
                raise SystemExit("CT_API_KEY / CT_API_KEY_FILE required")
            if not valid_commit8(self.commit8):
                raise SystemExit("RACE_COMMIT8 must be 8 lowercase hex chars")

    def load_state(self):
        default = {
            "seq": 0, "tranche_done": {}, "first_price": {}, "peak": {},
            "avg_entry": {}, "qty_bought": {}, "notional_bought": {},
            "done": False, "reason": None, "start_equity_observed": None,
            "fills_observed": 0, "orders_filled": 0,
            "roundtrip_qty": 0.0, "roundtrip_pending_sell": False,
            "exited": {},
        }
        if self.state_path.exists():
            try:
                saved = json.loads(self.state_path.read_text(encoding="utf-8"))
                default.update(saved)
            except (json.JSONDecodeError, OSError) as exc:
                log(f"state unreadable ({exc}); starting fresh")
        return default

    def save_state(self):
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2), encoding="utf-8")
        tmp.replace(self.state_path)

    def next_tag(self):
        self.state["seq"] = int(self.state.get("seq", 0)) + 1
        self.save_state()  # persist BEFORE sending: restart cannot reuse id
        return order_tag(self.commit8 or "dryrun00", self.state["seq"])

    def place_order(self, symbol, side, notional=None, qty=None):
        tag = self.next_tag()
        body = {
            "client_order_id": tag, "symbol": symbol,
            "asset_class": "crypto", "side": side, "type": "market",
            "time_in_force": "gtc",
        }
        if notional is not None:
            body["notional"] = f"{notional:.2f}"
        if qty is not None:
            body["qty"] = f"{qty:.8f}".rstrip("0").rstrip(".")
        log(f"order {side} {symbol} notional={body.get('notional')} "
            f"qty={body.get('qty')} tag={tag}" + (" [dry-run]" if self.dry else ""))
        if self.dry:
            return {"order": body, "dry_run": True}
        try:
            resp = http_json(f"{self.api_url}/v1/orders", method="POST",
                             body=body, api_key=self.api_key)
        except (urllib.error.URLError, TimeoutError) as exc:
            # Idempotent retry once with the SAME client_order_id.
            log(f"order transport error ({exc}); retrying same tag once")
            resp = http_json(f"{self.api_url}/v1/orders", method="POST",
                             body=body, api_key=self.api_key)
        self.state["orders_filled"] = int(self.state.get("orders_filled", 0)) + 1
        self.save_state()
        return resp

    def account_equity(self):
        if self.dry and not self.api_key:
            return self.start_equity
        data = get_json_retry(f"{self.api_url}/v1/account", self.api_key)
        acct = data.get("account") or data
        return float(acct.get("equity") or self.start_equity)

    def positions(self):
        if self.dry and not self.api_key:
            return {}
        data = get_json_retry(f"{self.api_url}/v1/positions", self.api_key)
        out = {}
        for item in data.get("items") or []:
            sym = item.get("symbol")
            qty = float(item.get("qty") or 0)
            if sym and qty != 0:
                out[sym] = qty
        return out

    def fills_count(self):
        if self.api_key and not (self.dry and not self.api_key):
            try:
                data = get_json_retry(f"{self.api_url}/v1/fills", self.api_key)
                items = data.get("items")
                if isinstance(items, list):
                    self.state["fills_observed"] = len(items)
                    return len(items)
            except Exception as exc:  # noqa: BLE001
                log(f"fills read failed ({exc}); using state count")
        return int(self.state.get("orders_filled", 0))

    def flatten(self, reason):
        log(f"flatten: {reason}")
        for sym, qty in sorted(self.positions().items()):
            if sym in WEIGHTS and qty > 0:
                self.place_order(sym, "sell", qty=qty)
        self.state["done"] = True
        self.state["reason"] = reason
        self.save_state()

    def record_buy(self, symbol, notional, price, resp):
        order = (resp or {}).get("order") or {}
        filled_qty = order.get("filled_qty") or order.get("qty_filled")
        avg_price = order.get("avg_fill_price") or order.get("average_price")
        qty = float(filled_qty) if filled_qty else (
            notional / price if price else 0.0)
        spent = qty * float(avg_price) if avg_price else notional
        st = self.state
        st["qty_bought"][symbol] = float(st["qty_bought"].get(symbol, 0)) + qty
        st["notional_bought"][symbol] = (
            float(st["notional_bought"].get(symbol, 0)) + spent)
        total_qty = st["qty_bought"][symbol]
        if total_qty > 0:
            st["avg_entry"][symbol] = st["notional_bought"][symbol] / total_qty
        if symbol not in st["first_price"] and price:
            st["first_price"][symbol] = price
        st["tranche_done"][symbol] = int(st["tranche_done"].get(symbol, 0)) + 1
        self.save_state()

    def tick(self):
        now = datetime.now(timezone.utc)
        if self.state.get("done"):
            log(f"already done ({self.state.get('reason')}); nothing to do")
            return False
        equity = self.account_equity()
        if self.state.get("start_equity_observed") is None:
            self.state["start_equity_observed"] = equity
            self.save_state()
        prices = kraken_prices()
        log(f"equity={equity:.2f} prices=" +
            " ".join(f"{s}={prices.get(s)}" for s in WEIGHTS))
        # Global locks first.
        if equity >= self.start_equity * PROFIT_LOCK:
            self.flatten("take_profit")
            return False
        if equity <= self.start_equity * EQUITY_STOP:
            self.flatten("equity_stop")
            return False
        if now >= self.flatten_at:
            self.flatten("time_stop")
            return False
        positions = self.positions()
        # Round-trip sell leg (min-fills insurance) before sleeve logic.
        if self.state.get("roundtrip_pending_sell"):
            qty = float(self.state.get("roundtrip_qty") or 0)
            if qty > 0:
                self.place_order("BTC-USD", "sell", qty=qty)
            self.state["roundtrip_pending_sell"] = False
            self.state["roundtrip_qty"] = 0.0
            self.save_state()
            positions = self.positions()
        # Per-symbol exits, then staged entries.
        for sym, weight in WEIGHTS.items():
            price = prices.get(sym)
            if not price:
                continue
            peak = self.state["peak"].get(sym)
            if sym in positions:
                peak = max(peak or price, price)
                self.state["peak"][sym] = peak
            avg_entry = self.state["avg_entry"].get(sym)
            if sym in positions and stop_triggered(price, peak, avg_entry):
                log(f"stop {sym} price={price} peak={peak} avg={avg_entry}")
                self.place_order(sym, "sell", qty=positions[sym])
                self.state["exited"][sym] = True
                self.save_state()
                continue
            if self.state["exited"].get(sym):
                continue
            done_n = int(self.state["tranche_done"].get(sym, 0))
            if done_n >= TRANCHES:
                continue
            try:
                scale = exposure_scale(kraken_closes(sym))
            except Exception as exc:  # noqa: BLE001
                log(f"OHLC {sym} failed ({exc}); scale=0.8")
                scale = 0.8
            notional = tranche_notional(
                equity, self.target_exposure, weight, scale)
            first = self.state["first_price"].get(sym)
            log(f"{sym} scale={scale} tranche {done_n + 1}/{TRANCHES} "
                f"notional={notional:.2f} first={first}")
            if notional < MIN_TRANCHE_USD:
                continue
            if first and price > first * CHASE_LIMIT:
                log(f"{sym} price above chase limit; skipping tranche")
                continue
            resp = self.place_order(sym, "buy", notional=notional)
            self.record_buy(sym, notional, price, resp)
        # Min-fills insurance after midday UTC.
        fills = self.fills_count()
        log(f"fills={fills}")
        if (now > parse_time(MIN_FILLS_DEADLINE) and fills < MIN_FILLS
                and not self.state.get("roundtrip_pending_sell")):
            price = prices.get("BTC-USD")
            resp = self.place_order("BTC-USD", "buy", notional=ROUNDTRIP_USD)
            order = (resp or {}).get("order") or {}
            filled = order.get("filled_qty") or order.get("qty_filled")
            qty = float(filled) if filled else (
                ROUNDTRIP_USD / price if price else 0.0)
            self.state["roundtrip_qty"] = qty
            self.state["roundtrip_pending_sell"] = True
            self.save_state()
        self.save_state()
        return True

    def run(self):
        log(f"start dry={self.dry} exposure={self.target_exposure} "
            f"flatten_at={self.flatten_at.isoformat()}")
        if self.dry:
            self.tick()
            log("dry-run tick complete")
            return 0
        while True:
            try:
                if not self.tick():
                    return 0
            except Exception as exc:  # noqa: BLE001 - keep racing
                log(f"tick error: {exc!r}")
            time.sleep(self.tick_sec)


def main():
    return Bot().run()


if __name__ == "__main__":
    sys.exit(main())
