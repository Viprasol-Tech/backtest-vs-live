# Changelog

All notable changes to this project are documented here. Format based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versioning follows
[SemVer](https://semver.org/).

## [0.1.0] - 2026-12-20

### Added
- `compare()`: pairs backtest and live trades one to one by symbol, side and
  entry time, and splits the P&L gap into missed trades, extra trades, position
  size, entry price, exit price and costs.
- `suggest_shift()`: spots a clock offset between the two logs.
- `load_trades()`: CSV loader with common column names, MetaTrader dates and
  errors that name the line.
- `backtest-vs-live` CLI with text and JSON output, symbol renaming, fee
  sign flipping, a date window, and `--min-match-rate` and `--max-gap` limits for CI.
- Example trade logs in `examples/`.
