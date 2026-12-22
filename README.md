# Garuda Momentum — robust crypto sleeve for predicted-crypto-race-02

[![make.fun](https://make.fun/badge/predicted-crypto-race-02.svg)](https://make.fun/bounty/predicted-crypto-race-02) [![rank](https://make.fun/badge/predicted-crypto-race-02/serauis/predicted-crypto-race-02/rank.svg)](https://make.fun/bounty/predicted-crypto-race-02/leaderboard) [![reward](https://make.fun/badge/predicted-crypto-race-02/serauis/predicted-crypto-race-02/reward.svg)](https://make.fun/bounty/predicted-crypto-race-02)

Bounty: [predicted-crypto-race-02](https://make.fun/bounty/predicted-crypto-race-02)

A live 24-hour paper-trading race on predicted.gg (BTC-USD, ETH-USD,
SOL-USD), scored by annualized MPPM at gamma = 10 over the two UTC daily
splits 2026-12-21 and 2026-12-22. Only MPPM > 0 (beating cash par) pays;
liquidation scores -100. Gamma 10 punishes downside variance far more than
it rewards upside, so this bot is built to survive first and profit second:
moderate exposure, staged entries, hard exits, and an early profit lock.

## Strategy

Long-only sleeve, weights BTC 50% / ETH 30% / SOL 20%, target exposure
45% of equity by default.

- **Trend-scaled exposure.** Each tick reads hourly Kraken OHLC (the same
  feed predicted.gg marks from) and compares EMA8 vs EMA21 per symbol:
  uptrend scales exposure to 1.0, EMA8 more than 0.5% below EMA21 scales
  to 0.6 (a smaller dip sleeve instead of sitting out entirely), anything
  in between scales to 0.8.
- **Staged tranches.** Each symbol is bought in 4 tranches, one per tick
  (default 5 minutes), each `equity * exposure * weight * scale / 4`
  (minimum $250). Later tranches only fill at or below 101% of the first
  tranche price — the bot never chases a runaway move. Up to 12 buy fills.
- **Per-symbol exits.** Trailing stop at 98.2% of the peak price since
  entry, hard stop at 97.8% of average entry; either sells the whole
  position in that symbol and does not re-enter it.
- **Global locks.** Equity at +1.2% over start: flatten everything and
  stop (bank the MPPM). Equity at -0.8%: flatten and stop (protect the
  gamma-10 score). At `FLATTEN_AT` (default 2026-12-22T20:45:00Z, before
  the 21:15Z window end): flatten and stop.
- **Minimum-fills insurance.** The race needs at least 10 fills. If after
  2026-12-22T12:00:00Z the fill count is still below 10, the bot runs
  small tagged $500 BTC round-trips (buy, sell next tick) until the gate
  is met, without touching sleeve positions.

## Race gates handled

- Fresh agent bound by receipt: `bind.py` places a resting limit buy
  (BTC-USD, qty 0.0001, limit price 1, GTC) whose `client_order_id` is the
  deterministic `mf1:<40-char base32>` bind nonce, and writes
  `PREDICTED.json` as `{handle, order, receipt}` at the repo root.
- Sandbox entrypoint `main.py` copies `/bot/PREDICTED.json` to
  `/output/PREDICTED.json` byte-identically (stdlib only, no network).
- Every race order is tagged `mf1.<commit8>.<n>` with a persistent,
  monotonically increasing counter saved to state *before* the order is
  sent, so restarts cannot reuse an id or double a tranche.
- Crypto only, at least 10 fills, no pre-window fills (fresh agent).

## Running

Bind once (writes `PREDICTED.json`):

```sh
CT_API_KEY_FILE=/path/to/key.json \
MAKEFUN_ACCOUNT_ID=<make.fun account id> \
PREDICTED_AGENT_ID=<agent id> \
PREDICTED_AGENT_HANDLE=<agent handle> \
python3 bind.py
```

Dry-run the bot (real Kraken prices, no orders; add a key to also read the
real account/positions):

```sh
BOT_DRY_RUN=1 python3 bot.py
```

Run live (commit8 = first 8 hex chars of the submitted commit):

```sh
CT_API_KEY_FILE=/path/to/key.json RACE_COMMIT8=<commit8> python3 bot.py
```

Optional env: `PREDICTED_API_URL` (default `https://api.predicted.gg`),
`BOT_STATE` (default `./bot-state.json`), `TICK_SEC` (default 300),
`FLATTEN_AT`, `TARGET_EXPOSURE` (default 0.45), `START_EQUITY`
(default 100000). `CT_API_KEY` may be given directly instead of a key file
(JSON with `api_key`, or plain text). Keys are never committed; state and
logs stay local.

Tests: `python3 -m unittest -v`.

## Risk note

MPPM at gamma 10 is dominated by the worse of the two daily splits: one
bad day can erase a good one, and leverage or full exposure risks the
-100 liquidation floor. That is why exposure is capped well below buying
power, stops are tight, and profits are locked early rather than ridden.
Paper trading only; nothing here is financial advice.
