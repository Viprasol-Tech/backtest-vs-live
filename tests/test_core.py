import random
from datetime import UTC, datetime, timedelta
from itertools import combinations, permutations

import pytest

from backtest_vs_live import Trade, compare, suggest_shift

T0 = datetime(2026, 3, 2, 9, 30, tzinfo=UTC)


def trade(minute=0.0, *, symbol="AAPL", side=1, entry=100.0, exit=110.0, qty=10.0, fees=0.0, **kw):
    start = T0 + timedelta(minutes=minute)
    return Trade(symbol, side, start, start + timedelta(hours=1), entry, exit, qty, fees, **kw)


def test_identical_logs_have_no_gap():
    trades = [trade(0), trade(60, side=-1), trade(120, symbol="MSFT")]
    result = compare(trades, trades)
    assert (result.match_rate, result.gap, result.gap_ratio) == (1.0, 0.0, 0.0)
    assert result.missed == result.extra == ()
    assert set(result.effects.values()) == {0.0}


def test_each_cause_is_attributed_for_a_long():
    result = compare(
        [trade(entry=100, exit=110, qty=10, fees=1)],
        [trade(entry=101, exit=109, qty=5, fees=3)],
    )
    assert result.effects == {
        "missed": 0,
        "extra": 0,
        "size": -50,
        "entry_price": -5,
        "exit_price": -5,
        "costs": -2,
    }
    assert (result.backtest_net, result.live_net, result.gap) == (99, 37, -62)


def test_short_side_reverses_price_effects():
    result = compare([trade(side=-1, entry=110, exit=100)], [trade(side=-1, entry=109, exit=101)])
    assert result.effects["entry_price"] == -10
    assert result.effects["exit_price"] == -10


def test_missed_loser_helps_and_extra_loser_hurts():
    result = compare([trade(0, exit=90)], [trade(600, exit=95)])
    assert (result.effects["missed"], result.effects["extra"]) == (100, -50)
    assert result.match_rate == 0


def test_multiplier_scales_profit():
    assert trade(exit=101, qty=2, multiplier=50).net == 100


@pytest.mark.parametrize("seed", range(40))
def test_effects_always_add_up_to_the_gap(seed):
    rng = random.Random(seed)

    def log():
        return [
            trade(
                rng.uniform(0, 120),
                side=rng.choice((1, -1)),
                symbol=rng.choice("AB"),
                entry=rng.uniform(50, 150),
                exit=rng.uniform(50, 150),
                qty=rng.uniform(1, 9),
                fees=rng.uniform(-1, 3),
                multiplier=rng.choice((1, 50)),
            )
            for _ in range(rng.randint(0, 25))
        ]

    backtest, live = log(), log()
    result = compare(backtest, live)
    assert sum(result.effects.values()) == pytest.approx(result.gap, abs=1e-6)
    assert result.backtest_net == pytest.approx(sum(t.net for t in backtest), abs=1e-6)
    assert result.live_net == pytest.approx(sum(t.net for t in live), abs=1e-6)
    assert len(result.pairs) + len(result.missed) == len(backtest)
    assert len(result.pairs) + len(result.extra) == len(live)


@pytest.mark.parametrize("seed", range(60))
def test_pairing_matches_brute_force(seed):
    rng = random.Random(seed)
    backtest = [trade(rng.randint(0, 25)) for _ in range(rng.randint(1, 5))]
    live = [trade(rng.randint(0, 25)) for _ in range(rng.randint(1, 5))]
    tolerance = timedelta(minutes=5)

    def cost(chosen):
        gaps = [abs(b.entry_time - v.entry_time) for b, v in chosen]
        return sum(gaps, timedelta()) if all(g <= tolerance for g in gaps) else None

    best = (0, timedelta())
    for size in range(1, min(len(backtest), len(live)) + 1):
        for left in combinations(backtest, size):
            for right in permutations(live, size):
                total = cost(zip(left, right, strict=True))
                if total is not None:
                    best = min(best, (-size, total))

    pairs = compare(backtest, live, tolerance).pairs
    assert (-len(pairs), sum((abs(p.delay) for p in pairs), timedelta())) == best


def test_symbol_and_side_must_agree():
    assert not compare([trade()], [trade(side=-1)]).pairs
    assert not compare([trade()], [trade(symbol="MSFT")]).pairs


def test_tolerance_is_inclusive():
    assert compare([trade(0)], [trade(5)]).pairs
    assert not compare([trade(0)], [trade(5.01)]).pairs
    with pytest.raises(ValueError, match="negative"):
        compare([], [], timedelta(seconds=-1))


def test_same_object_used_twice_in_a_log():
    one = trade()
    result = compare([one, one], [trade(1)])
    assert (len(result.pairs), len(result.missed)) == (1, 1)


def test_zero_backtest_profit_gives_infinite_ratio_and_json_null():
    result = compare([trade(exit=100)], [trade(exit=101)])
    assert result.gap_ratio == float("inf")
    assert result.to_dict()["gap_ratio"] is None


def test_empty_logs():
    result = compare([], [])
    assert (result.match_rate, result.gap, result.median_delay) == (1.0, 0.0, None)


@pytest.mark.parametrize("hours", [-5.5, 2, 3])
def test_suggest_shift_finds_server_time(hours):
    minutes = [0, 47, 133, 390, 555, 1290, 2001]
    backtest = [trade(m) for m in minutes]
    live = [trade(m + hours * 60 + 0.2) for m in minutes]
    assert suggest_shift(backtest, live) == timedelta(hours=-hours)


def test_suggest_shift_stays_quiet_when_clocks_agree():
    trades = [trade(m) for m in (0, 47, 133, 390, 555)]
    assert suggest_shift(trades, trades) is None
    assert suggest_shift(trades, []) is None


@pytest.mark.parametrize(
    "bad",
    [{"side": 0}, {"qty": 0}, {"qty": -1}, {"entry": float("nan")}, {"multiplier": 0}],
)
def test_invalid_trades_are_rejected(bad):
    with pytest.raises(ValueError):
        trade(**bad)


def test_trade_times_are_checked():
    with pytest.raises(ValueError, match="timezone"):
        Trade("A", 1, datetime(2026, 1, 1), datetime(2026, 1, 1), 1, 1, 1)
    with pytest.raises(ValueError, match="before"):
        Trade("A", 1, T0, T0 - timedelta(seconds=1), 1, 1, 1)
