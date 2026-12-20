"""Pair backtest trades with live trades and attribute the P&L gap.

Part of backtest-vs-live by Viprasol Tech Private Limited (https://viprasol.com).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import fsum, inf
from statistics import median
from typing import Any

from .trades import Trade

DEFAULT_TOLERANCE = timedelta(minutes=5)
SHIFT_STEP = timedelta(minutes=30)
MAX_SHIFT_STEPS = 28  # 14 hours each way covers every time zone
CAUSES = ("missed", "extra", "size", "entry_price", "exit_price", "costs")


@dataclass(frozen=True, slots=True)
class Pair:
    """A backtest trade and the live trade that carried it out."""

    backtest: Trade
    live: Trade

    @property
    def delay(self) -> timedelta:
        """How much later the live trade was entered (negative means earlier)."""
        return self.live.entry_time - self.backtest.entry_time

    @property
    def gap(self) -> float:
        """Live net P&L minus backtest net P&L."""
        return self.live.net - self.backtest.net

    @property
    def effects(self) -> dict[str, float]:
        """Split ``gap`` into causes. The parts add up to the gap."""
        bt, live = self.backtest, self.live
        return {
            "size": bt.side * (bt.exit_price - bt.entry_price) * (live.units - bt.units),
            "entry_price": bt.side * (bt.entry_price - live.entry_price) * live.units,
            "exit_price": bt.side * (live.exit_price - bt.exit_price) * live.units,
            "costs": bt.fees - live.fees,
        }


@dataclass(frozen=True, slots=True)
class Comparison:
    """Result of :func:`compare`."""

    pairs: tuple[Pair, ...]
    missed: tuple[Trade, ...]
    extra: tuple[Trade, ...]

    @property
    def backtest_net(self) -> float:
        return fsum([p.backtest.net for p in self.pairs] + [t.net for t in self.missed])

    @property
    def live_net(self) -> float:
        return fsum([p.live.net for p in self.pairs] + [t.net for t in self.extra])

    @property
    def gap(self) -> float:
        """Live net P&L minus backtest net P&L."""
        return self.live_net - self.backtest_net

    @property
    def gap_ratio(self) -> float:
        """Size of the gap relative to the backtest net P&L (``inf`` when that is zero)."""
        if self.gap == 0:
            return 0.0
        return abs(self.gap / self.backtest_net) if self.backtest_net else inf

    @property
    def match_rate(self) -> float:
        """Pairs divided by all distinct trades (pairs + missed + extra)."""
        total = len(self.pairs) + len(self.missed) + len(self.extra)
        return len(self.pairs) / total if total else 1.0

    @property
    def median_delay(self) -> timedelta | None:
        """Median live entry delay, or None when nothing was paired."""
        if not self.pairs:
            return None
        return timedelta(seconds=median(p.delay.total_seconds() for p in self.pairs))

    @property
    def effects(self) -> dict[str, float]:
        """P&L effect of each cause in ``CAUSES``. They add up to ``gap``."""
        split = [pair.effects for pair in self.pairs]
        return {
            "missed": fsum(-t.net for t in self.missed),
            "extra": fsum(t.net for t in self.extra),
            **{cause: fsum(e[cause] for e in split) for cause in CAUSES[2:]},
        }

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready summary with every pair, missed trade and extra trade."""
        delay = self.median_delay
        return {
            "backtest_net": self.backtest_net,
            "live_net": self.live_net,
            "gap": self.gap,
            "gap_ratio": None if self.gap_ratio == inf else self.gap_ratio,
            "match_rate": self.match_rate,
            "median_delay_seconds": None if delay is None else delay.total_seconds(),
            "effects": self.effects,
            "pairs": [
                {
                    "backtest": _trade_dict(p.backtest),
                    "live": _trade_dict(p.live),
                    "delay_seconds": p.delay.total_seconds(),
                    "gap": p.gap,
                    "effects": p.effects,
                }
                for p in self.pairs
            ],
            "missed": [_trade_dict(t) for t in self.missed],
            "extra": [_trade_dict(t) for t in self.extra],
        }


def _trade_dict(trade: Trade) -> dict[str, Any]:
    return {
        "symbol": trade.symbol,
        "side": "long" if trade.side == 1 else "short",
        "entry_time": trade.entry_time.isoformat(),
        "exit_time": trade.exit_time.isoformat(),
        "entry_price": trade.entry_price,
        "exit_price": trade.exit_price,
        "qty": trade.qty,
        "fees": trade.fees,
        "multiplier": trade.multiplier,
        "net": trade.net,
    }


def _order(trade: Trade) -> tuple[datetime, datetime]:
    return trade.entry_time, trade.exit_time


def _groups(
    backtest: Iterable[Trade], live: Iterable[Trade]
) -> Iterator[tuple[list[Trade], list[Trade]]]:
    """Yield time-sorted (backtest, live) lists for each symbol and side."""
    groups: defaultdict[tuple[str, int], tuple[list[Trade], list[Trade]]] = defaultdict(
        lambda: ([], [])
    )
    for which, trades in enumerate((backtest, live)):
        for trade in sorted(trades, key=_order):
            groups[trade.symbol, trade.side][which].append(trade)
    yield from groups.values()


def _clusters(
    bt: Sequence[Trade], live: Sequence[Trade], tolerance: timedelta
) -> Iterator[tuple[list[Trade], list[Trade]]]:
    """Cut a group wherever the entry-time gap is too wide for any pair to cross it."""
    merged = sorted(
        [(t.entry_time, 0, t) for t in bt] + [(t.entry_time, 1, t) for t in live],
        key=lambda item: item[:2],
    )
    cluster: tuple[list[Trade], list[Trade]] = ([], [])
    previous: datetime | None = None
    for time, which, trade in merged:
        if previous is not None and time - previous > tolerance:
            yield cluster
            cluster = ([], [])
        cluster[which].append(trade)
        previous = time
    yield cluster


def _pair_cluster(
    bt: list[Trade], live: list[Trade], tolerance: timedelta
) -> list[tuple[int, int]]:
    """Index pairs: most pairs possible, and among those the smallest total entry-time difference.

    Both lists are sorted by time, so an optimal pairing never crosses itself and an
    alignment table finds it.
    """
    # ponytail: O(n*m) per cluster; band the table if dense high-frequency logs get slow.
    none = (0, 0.0)
    best = [[none] * (len(live) + 1) for _ in range(len(bt) + 1)]
    for i, b in enumerate(bt, 1):
        for j, v in enumerate(live, 1):
            score = max(best[i - 1][j], best[i][j - 1])
            distance = abs(v.entry_time - b.entry_time)
            if distance <= tolerance:
                count, closeness = best[i - 1][j - 1]
                score = max(score, (count + 1, closeness - distance.total_seconds()))
            best[i][j] = score
    pairs = []
    i, j = len(bt), len(live)
    while i and j:
        if best[i][j] == best[i - 1][j]:
            i -= 1
        elif best[i][j] == best[i][j - 1]:
            j -= 1
        else:
            i, j = i - 1, j - 1
            pairs.append((i, j))
    return pairs


def compare(
    backtest: Iterable[Trade], live: Iterable[Trade], tolerance: timedelta = DEFAULT_TOLERANCE
) -> Comparison:
    """Pair trades of the same symbol and side entered within ``tolerance`` of each other."""
    if tolerance < timedelta(0):
        raise ValueError("tolerance must not be negative")
    pairs: list[Pair] = []
    missed: list[Trade] = []
    extra: list[Trade] = []
    for group in _groups(backtest, live):
        for bt, lv in _clusters(*group, tolerance):
            found = _pair_cluster(bt, lv, tolerance)
            used_bt = {i for i, _ in found}
            used_live = {j for _, j in found}
            pairs += [Pair(bt[i], lv[j]) for i, j in found]
            missed += [t for i, t in enumerate(bt) if i not in used_bt]
            extra += [t for j, t in enumerate(lv) if j not in used_live]
    return Comparison(
        pairs=tuple(sorted(pairs, key=lambda p: _order(p.backtest))),
        missed=tuple(sorted(missed, key=_order)),
        extra=tuple(sorted(extra, key=_order)),
    )


def _count_pairs(
    groups: list[tuple[list[datetime], list[datetime]]], shift: timedelta, tolerance: timedelta
) -> int:
    count = 0
    for bt, live in groups:
        i = j = 0
        while i < len(bt) and j < len(live):
            difference = live[j] + shift - bt[i]
            if abs(difference) <= tolerance:
                count, i, j = count + 1, i + 1, j + 1
            elif difference > tolerance:
                i += 1
            else:
                j += 1
    return count


def suggest_shift(
    backtest: Iterable[Trade], live: Iterable[Trade], tolerance: timedelta = DEFAULT_TOLERANCE
) -> timedelta | None:
    """Find a clock offset to add to live times that pairs at least twice as many trades.

    Broker exports often use server time while the backtest uses UTC. Tries every
    half hour up to 14 hours each way and returns None when no offset clearly helps.
    """
    groups = [
        ([t.entry_time for t in bt], [t.entry_time for t in lv])
        for bt, lv in _groups(backtest, live)
        if bt and lv
    ]
    shifts = [n * SHIFT_STEP for n in range(-MAX_SHIFT_STEPS, MAX_SHIFT_STEPS + 1)]
    counts = {shift: _count_pairs(groups, shift, tolerance) for shift in shifts}
    best = max(shifts, key=lambda shift: (counts[shift], -abs(shift)))
    clearly_better = counts[best] >= max(3, 2 * counts[timedelta(0)])
    return best if best and clearly_better else None
