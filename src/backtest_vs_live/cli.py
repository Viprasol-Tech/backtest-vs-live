"""Command line interface.

Part of backtest-vs-live by Viprasol Tech Private Limited (https://viprasol.com).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta

from .core import Comparison, compare, suggest_shift
from .trades import Trade, load_trades, parse_time

UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
LABELS = {
    "missed": "Missed trades",
    "extra": "Extra trades",
    "size": "Position size",
    "entry_price": "Entry price",
    "exit_price": "Exit price",
    "costs": "Costs",
}


def _duration(text: str) -> timedelta:
    match = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)([smhd])", text.strip())
    if not match:
        raise argparse.ArgumentTypeError(f"{text!r} is not a duration such as 90s, 5m, 2h or 1d")
    try:
        return timedelta(seconds=float(match[1]) * UNIT_SECONDS[match[2]])
    except OverflowError:
        raise argparse.ArgumentTypeError(f"{text!r} is too long") from None


def _tolerance(text: str) -> timedelta:
    value = _duration(text)
    if value < timedelta(0):
        raise argparse.ArgumentTypeError("must not be negative")
    return value


def _time(text: str) -> datetime:
    try:
        return parse_time(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a date or time") from None


def _ratio(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not 0 <= value < math.inf:
        raise argparse.ArgumentTypeError(f"{text!r} is not a ratio such as 0.2")
    return value


def _rename(text: str) -> tuple[str, str]:
    old, separator, new = text.partition("=")
    if not (separator and old.strip() and new.strip()):
        raise argparse.ArgumentTypeError(f"{text!r} is not LIVE=BACKTEST")
    return old, new


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="backtest-vs-live",
        description="Explain the P&L gap between a backtest and live trading.",
        epilog="Exit codes: 0 fine, 1 a --min-match-rate or --max-gap limit failed, 2 bad input.",
    )
    parser.add_argument("backtest", help="CSV of closed backtest trades")
    parser.add_argument("live", help="CSV of closed live trades")
    parser.add_argument(
        "--tolerance",
        type=_tolerance,
        default="5m",
        metavar="TIME",
        help="largest entry-time difference within a pair (default 5m)",
    )
    parser.add_argument(
        "--shift-live",
        type=_duration,
        default="0s",
        metavar="TIME",
        help="add this to live times, e.g. --shift-live=-2h for a UTC+2 broker server",
    )
    parser.add_argument(
        "--symbol-map",
        type=_rename,
        action="append",
        default=[],
        metavar="LIVE=BACKTEST",
        help="rename a live symbol, e.g. EURUSD.m=EURUSD (repeatable)",
    )
    parser.add_argument(
        "--negate-fees",
        choices=("backtest", "live", "both"),
        help="flip the sign of fees in logs that write costs as negative numbers (MetaTrader)",
    )
    parser.add_argument("--start", type=_time, help="ignore trades entered before this time")
    parser.add_argument("--end", type=_time, help="ignore trades entered at or after this time")
    parser.add_argument("--top", type=int, default=5, help="trades to list (default 5)")
    parser.add_argument("--json", action="store_true", help="print everything as JSON")
    parser.add_argument(
        "--min-match-rate", type=_ratio, metavar="RATIO", help="exit 1 below this, e.g. 0.9"
    )
    parser.add_argument(
        "--max-gap",
        type=_ratio,
        metavar="RATIO",
        help="exit 1 when the gap exceeds this share of backtest P&L, e.g. 0.2",
    )
    return parser


def _shifted(trade: Trade, shift: timedelta) -> Trade:
    return replace(trade, entry_time=trade.entry_time + shift, exit_time=trade.exit_time + shift)


def _window(trades: list[Trade], start: datetime | None, end: datetime | None) -> list[Trade]:
    return [
        t
        for t in trades
        if (start is None or t.entry_time >= start) and (end is None or t.entry_time < end)
    ]


def _notes(backtest: list[Trade], live: list[Trade], tolerance: timedelta) -> list[str]:
    """Hints about input problems that would make the comparison misleading."""
    notes = [
        f"Fees in the {name} log are negative overall, so they count as income. "
        f"If they are costs, use --negate-fees {name} (or both)."
        for name, trades in (("backtest", backtest), ("live", live))
        if sum(t.fees for t in trades) < 0
    ]
    if not backtest or not live:
        return [*notes, "One file has no trades in the chosen period."]
    unknown = sorted({t.symbol for t in live} - {t.symbol for t in backtest})
    if unknown:
        notes.append(
            f"Live symbols not in the backtest: {', '.join(unknown)}. "
            "If only the name differs, use --symbol-map LIVE=BACKTEST."
        )
    shift = suggest_shift(backtest, live, tolerance)
    if shift:
        minutes = int(shift.total_seconds() // 60)
        notes.append(
            f"The clocks may differ: --shift-live={minutes}m would pair far more trades. "
            "Check the broker's server time."
        )
    first = min(t.entry_time for t in live) - tolerance
    last = max(t.entry_time for t in live) + tolerance
    outside = sum(not first <= t.entry_time <= last for t in backtest)
    if outside and not shift:
        notes.append(
            f"{outside} backtest trade(s) fall before the first or after the last live trade "
            "and count as missed. Use --start and --end if live was not running then."
        )
    return notes


def _delay(value: timedelta) -> str:
    return f"{value.total_seconds():+,.0f}s"


def _biggest(result: Comparison, top: int) -> list[str]:
    rows = [(p.gap, "paired", p.backtest, f"  entered {_delay(p.delay)}") for p in result.pairs]
    rows += [(-t.net, "missed", t, "") for t in result.missed]
    rows += [(t.net, "extra", t, "") for t in result.extra]
    rows = sorted((r for r in rows if r[0]), key=lambda r: -abs(r[0]))[: max(top, 0)]
    return [
        f"  {gap:>+14,.2f}  {kind:<6}  {t.entry_time:%Y-%m-%d %H:%M}  {t.symbol} "
        f"{'long' if t.side == 1 else 'short'}{detail}"
        for gap, kind, t, detail in rows
    ]


def render(result: Comparison, notes: Sequence[str] = (), top: int = 5) -> str:
    """Format a comparison as plain text."""
    effects = result.effects
    counts = {"missed": len(result.missed), "extra": len(result.extra)}
    lines = [
        f"Paired {len(result.pairs)}, missed {len(result.missed)}, extra {len(result.extra)} "
        f"(match rate {result.match_rate:.1%})",
    ]
    if result.median_delay is not None:
        lines.append(f"Median live entry delay: {_delay(result.median_delay)}")
    lines += ["", f"  {'Backtest net P&L':<18}{result.backtest_net:>14,.2f}"]
    for cause, label in LABELS.items():
        suffix = f"  ({counts[cause]})" if cause in counts else ""
        lines.append(f"  {label:<18}{effects[cause]:>+14,.2f}{suffix}")
    share = "" if result.gap_ratio == math.inf else f", {result.gap_ratio:.1%} of backtest P&L"
    lines.append(
        f"  {'Live net P&L':<18}{result.live_net:>14,.2f}  (gap {result.gap:+,.2f}{share})"
    )
    biggest = _biggest(result, top)
    if biggest:
        lines += ["", "Biggest differences (live minus backtest)", *biggest]
    if notes:
        lines += ["", *(f"Note: {note}" for note in notes)]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return the exit code."""
    args = build_parser().parse_args(argv)
    try:
        backtest = load_trades(args.backtest)
        live = [_shifted(t, args.shift_live) for t in load_trades(args.live, dict(args.symbol_map))]
    except (OSError, ValueError, OverflowError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if args.negate_fees in ("backtest", "both"):
        backtest = [replace(t, fees=-t.fees) for t in backtest]
    if args.negate_fees in ("live", "both"):
        live = [replace(t, fees=-t.fees) for t in live]
    backtest = _window(backtest, args.start, args.end)
    live = _window(live, args.start, args.end)
    if not backtest and not live:
        print("error: no trades to compare", file=sys.stderr)
        return 2

    result = compare(backtest, live, args.tolerance)
    notes = _notes(backtest, live, args.tolerance)
    if args.json:
        print(json.dumps({**result.to_dict(), "notes": notes}, indent=2))
    else:
        print(render(result, notes, args.top))

    failures = []
    if args.min_match_rate is not None and result.match_rate < args.min_match_rate:
        failures.append(f"match rate {result.match_rate:.1%} is below {args.min_match_rate:.1%}")
    if args.max_gap is not None and result.gap_ratio > args.max_gap:
        size = (
            f"{result.gap:+,.2f} on a backtest P&L of zero"
            if result.gap_ratio == math.inf
            else f"{result.gap_ratio:.1%}"
        )
        failures.append(f"gap {size} is above {args.max_gap:.1%}")
    for failure in failures:
        print(f"FAIL: {failure}", file=sys.stderr)
    return 1 if failures else 0
