<div align="center">

<img src="docs/assets/logo.png" alt="Viprasol Tech logo" width="120" />

# backtest-vs-live

**The backtest made money and the live account did not. See exactly where the difference went.**

_Built and maintained by [Viprasol Tech](https://viprasol.com) — Fintech Experts. Full-Stack Builders._

[![CI](https://img.shields.io/github/actions/workflow/status/Viprasol-Tech/backtest-vs-live/ci.yml?branch=main&style=flat-square&label=CI)](https://github.com/Viprasol-Tech/backtest-vs-live/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-black?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue?style=flat-square)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/dependencies-0-brightgreen?style=flat-square)](pyproject.toml)
[![Code style: ruff](https://img.shields.io/badge/code%20style-ruff-261230?style=flat-square)](https://github.com/astral-sh/ruff)
[![Telegram](https://img.shields.io/badge/Telegram-help-26A5E4?style=flat-square)](https://t.me/viprasol_help)

</div>

---

You run the same strategy live, and the result is worse than the backtest. Was it slippage? Trades the bot never took? Wrong position size? Fees?

`backtest-vs-live` takes two trade logs, pairs each backtest trade with the live trade that carried it out, and **splits the P&L gap into six causes that add up to the whole**: missed trades, extra trades, position size, entry price, exit price and costs.

It is a `backtest-vs-live` CLI and a typed Python library with **zero dependencies**.

> ## ⚠️ Disclaimer
> This software is for **educational and research purposes only** and is **not financial advice**. Use at your own risk.

## ✨ Features

- 🧮 **A full account of the gap:** the six causes sum to live P&L minus backtest P&L, with nothing left over.
- 🔗 **Best one-to-one pairing** by symbol, side and entry time: the most pairs possible, then the closest in time.
- 🕒 **Spots clock offsets:** if the live log is in broker server time, it suggests the `--shift-live` value that lines the logs up.
- 🏷️ **Symbol renaming** for broker suffixes such as `EURUSD.m`.
- 🔎 **Biggest differences first,** so you know which trades to look at.
- 📥 **Flexible CSV reader:** comma, semicolon or tab, common column names, ISO or MetaTrader dates. A bad row stops the run with its line number; nothing is skipped silently.
- 🚦 **Limits for CI or a nightly job:** `--min-match-rate` and `--max-gap` set the exit code.
- 📄 **`--json`** output with every pair.

## 🚀 Quickstart

```bash
git clone https://github.com/Viprasol-Tech/backtest-vs-live.git
cd backtest-vs-live
python -m pip install .
backtest-vs-live examples/backtest.csv examples/live.csv
```

```text
Paired 21, missed 3, extra 1 (match rate 84.0%)
Median live entry delay: +18s

  Backtest net P&L        1,646.00
  Missed trades            -127.50  (3)
  Extra trades             -126.35  (1)
  Position size             +99.00
  Entry price              -108.00
  Exit price               -132.00
  Costs                      -7.35
  Live net P&L            1,243.80  (gap -402.20, 24.4% of backtest P&L)

Biggest differences (live minus backtest)
         -126.50  missed  2026-03-09 12:30  MSFT long
         -126.35  extra   2026-03-11 11:10  NVDA long
          +94.15  paired  2026-03-06 09:30  MSFT short  entered +19s
          -45.50  missed  2026-03-12 12:30  NVDA long
          +44.50  missed  2026-03-04 09:30  AAPL short
```

Read it from top to bottom: start at the backtest P&L, apply each cause, arrive at the live P&L. The example data is made up.

More options:

```bash
backtest-vs-live examples/backtest.csv examples/live.csv --start 2026-03-04 --end 2026-03-12 --top 3
backtest-vs-live examples/backtest.csv examples/live.csv --tolerance 30s --json
python -m backtest_vs_live examples/backtest.csv examples/live.csv --min-match-rate 0.8 --max-gap 0.3
```

| Option | Meaning |
|---|---|
| `--tolerance 5m` | Largest entry-time difference within a pair. Keep it below the time between two signals. |
| `--shift-live=-2h` | Add this to live times. Use `-2h` when the broker server runs at UTC+2. |
| `--symbol-map EURUSD.m=EURUSD` | Rename a live symbol. Repeat for more. |
| `--negate-fees live` | Flip the sign of fees when a log writes costs as negative numbers, as MetaTrader does (`backtest`, `live` or `both`). |
| `--start`, `--end` | Only use trades entered from `--start` up to, but not including, `--end`. |
| `--min-match-rate 0.9` | Exit `1` when the match rate (pairs / (pairs + missed + extra)) is below 90%. |
| `--max-gap 0.2` | Exit `1` when the gap is more than 20% of backtest P&L, in either direction. |

Exit codes: `0` fine, `1` a limit failed, `2` bad input.

## 📥 Trade logs

One row per closed trade, with a header. Column names are not case-sensitive.

| Field | Accepted names |
|---|---|
| symbol | `symbol`, `ticker`, `instrument`, `pair` |
| side | `side`, `direction`, `type`, holding `long`, `buy`, `short` or `sell` |
| entry time | `entry_time`, `open_time`, `entry_date`, `open_date` |
| exit time | `exit_time`, `close_time`, `exit_date`, `close_date` |
| entry price | `entry_price`, `open_price`, `open_rate` |
| exit price | `exit_price`, `close_price`, `close_rate` |
| quantity | `qty`, `quantity`, `size`, `volume`, `amount`, `lots` |
| fees (optional) | `fees`, `fee`, `commission`, `costs`. Total for the trade in money; **a cost is positive** (otherwise use `--negate-fees`). |
| multiplier (optional) | `multiplier`, `contract_size`, `point_value`. For futures and forex lots. |

Times without an offset are read as UTC. Numbers must be plain, such as `1234.5`, without thousands separators.

## 🐍 Library use

```python
from backtest_vs_live import compare, load_trades

result = compare(load_trades("examples/backtest.csv"), load_trades("examples/live.csv"))
print(result.match_rate)  # 0.84
print(round(result.gap, 2))  # -402.2
print(round(result.effects["exit_price"], 2))  # -132.0

for trade in result.missed:
    print(trade.symbol, trade.entry_time, trade.net)
```

`compare()` accepts any iterable of `Trade` objects, so you can skip the CSV. `suggest_shift()` returns the clock offset hint.

## 📐 How it works

For a paired trade, with `s` = +1 long or -1 short, `E` entry, `X` exit, `Q` quantity times multiplier and `F` fees:

| Cause | Formula |
|---|---|
| Position size | `s * (X_bt - E_bt) * (Q_live - Q_bt)` |
| Entry price | `s * (E_bt - E_live) * Q_live` |
| Exit price | `s * (X_live - X_bt) * Q_live` |
| Costs | `F_bt - F_live` |

These sum to the live net P&L minus the backtest net P&L of that pair. An unpaired backtest trade is **missed** and contributes minus its P&L; an unpaired live trade is **extra** and contributes its P&L. So a missed loser shows up as a positive number.

## 🚧 Limits

- **Entry time decides the pairing.** If your bot enters several times within the tolerance, lower `--tolerance`.
- **One row per round trip.** Merge partial fills and scale-outs first, or the extra rows count as extra trades.
- **Swap and funding** are only included if you add them to the fees column.
- P&L is in the quote currency. Do not mix symbols quoted in different currencies in one run.
- Pairing time grows with the square of the number of same-symbol trades that sit closer together than the tolerance. Logs with thousands of such trades in a row are slow.

## 🗺️ Roadmap

- [ ] Breakdown per symbol and per month
- [ ] Merge partial fills into round trips
- [ ] Loaders for common broker and backtester exports

## 🤝 Contributing

Issues and PRs are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## 📬 Contact — Viprasol Tech Private Limited

- 🌐 Website: [viprasol.com](https://viprasol.com)
- ✉️ Email: [support@viprasol.com](mailto:support@viprasol.com)
- 💬 Telegram: [t.me/viprasol_help](https://t.me/viprasol_help) · 📱 WhatsApp: +91 96336 52112
- 🐙 GitHub: [@Viprasol-Tech](https://github.com/Viprasol-Tech) · 💼 [LinkedIn](https://www.linkedin.com/in/viprasol/) · 𝕏 [@viprasol](https://twitter.com/viprasol)

> *Viprasol Tech — fintech software, algorithmic trading systems, MT4/MT5 bots,
> AI voice agents, and B2B SaaS. Need a custom build? [Get in touch](mailto:support@viprasol.com).*

## 📄 License

[MIT](LICENSE) © 2025 Viprasol Tech Private Limited
