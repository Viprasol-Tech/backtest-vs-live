import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from backtest_vs_live import load_trades
from backtest_vs_live.cli import main

EXAMPLES = Path(__file__).parents[1] / "examples"
BACKTEST, LIVE = str(EXAMPLES / "backtest.csv"), str(EXAMPLES / "live.csv")
HEADER = "symbol,side,entry_time,exit_time,entry_price,exit_price,qty,fees\n"
ROW = "AAPL,long,2026-03-02 09:30,2026-03-02 10:30,100,110,10,1\n"


@pytest.fixture
def write(tmp_path):
    def _write(text, name="log.csv", encoding="utf-8"):
        path = tmp_path / name
        path.write_text(text, encoding=encoding)
        return str(path)

    return _write


def test_text_report(capsys):
    assert main([BACKTEST, LIVE]) == 0
    out = capsys.readouterr().out
    assert "Paired 21, missed 3, extra 1 (match rate 84.0%)" in out
    assert "Biggest differences" in out
    assert "Note:" not in out


def test_json_effects_add_up(capsys):
    assert main([BACKTEST, LIVE, "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert sum(data["effects"].values()) == pytest.approx(data["gap"])
    assert (len(data["pairs"]), len(data["missed"]), len(data["extra"])) == (21, 3, 1)


def test_limits_set_the_exit_code(capsys):
    assert main([BACKTEST, LIVE, "--min-match-rate", "0.8"]) == 0
    assert main([BACKTEST, LIVE, "--min-match-rate", "0.9", "--max-gap", "0.01"]) == 1
    err = capsys.readouterr().err
    assert "match rate 84.0% is below 90.0%" in err
    assert "is above 1.0%" in err


def test_metatrader_export_with_server_time_and_suffix(write, capsys):
    rows = [(d, h) for d in (2, 3, 4) for h in (8, 13)]
    backtest = HEADER + "".join(
        f"EURUSD,buy,2026-03-0{d}T{h:02}:00Z,2026-03-0{d}T{h + 1:02}:00Z,1.1,1.2,1,0\n"
        for d, h in rows
    )
    live = "Symbol;Type;Open Time;Close Time;Open Price;Close Price;Volume\n" + "".join(
        f"EURUSD.m;Buy;2026.03.0{d} {h + 2:02}:00:05;2026.03.0{d} {h + 3:02}:00:05;1.1;1.2;1\n"
        for d, h in rows
    )
    files = [write(backtest, "b.csv"), write(live, "l.csv", "utf-8-sig")]
    main(files)
    assert "Live symbols not in the backtest: EURUSD.M" in capsys.readouterr().out
    main([*files, "--symbol-map", "eurusd.m=EURUSD"])
    assert "--shift-live=-120m" in capsys.readouterr().out
    main([*files, "--symbol-map", "EURUSD.m=EURUSD", "--shift-live=-2h"])
    out = capsys.readouterr().out
    assert "Paired 6, missed 0, extra 0" in out
    assert "Note:" not in out


def test_window_and_outside_note(write, capsys):
    early = ROW.replace("03-02", "01-05")
    files = [write(HEADER + early + ROW, "b.csv"), write(HEADER + ROW, "l.csv")]
    main(files)
    assert "1 backtest trade(s) fall before the first" in capsys.readouterr().out
    main([*files, "--start", "2026-03-01", "--end", "2026-03-03"])
    assert "Paired 1, missed 0, extra 0" in capsys.readouterr().out
    assert main([*files, "--start", "2027-01-01"]) == 2


def test_one_empty_log_is_reported(write, capsys):
    assert main([write(HEADER + ROW, "b.csv"), write(HEADER, "l.csv")]) == 0
    out = capsys.readouterr().out
    assert "missed 1" in out
    assert "One file has no trades" in out


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "no symbol column"),
        ("symbol,side\n", "no entry_time column"),
        (HEADER.replace("\n", ",commission\n"), "more than one column for fees"),
        (HEADER + ROW + ROW.replace("long", "flat"), "line 3: side must be"),
        (HEADER + ROW.replace(",110,", ',"1,100",'), "line 2: exit_price is not a plain number"),
        (HEADER + ROW.replace("2026-03-02 10:30", ""), "line 2: exit_time is empty"),
        (HEADER + ROW.replace("2026-03-02 09:30", "yesterday"), "line 2: Invalid isoformat"),
        (HEADER + ROW.replace(",10,", ",nan,"), "line 2: prices, qty"),
        (HEADER + "AAPL,long\n", "line 2: row has fewer cells"),
    ],
)
def test_bad_input_names_the_problem(write, capsys, text, message):
    assert main([write(text), LIVE]) == 2
    assert message in capsys.readouterr().err


def test_unreadable_files(write, tmp_path, capsys):
    assert main([str(tmp_path / "none.csv"), LIVE]) == 2
    assert main([write(HEADER + ROW, encoding="utf-16"), LIVE]) == 2
    err = capsys.readouterr().err
    assert "none.csv" in err
    assert "log.csv: not a UTF-8 text file" in err


@pytest.mark.parametrize(
    "option",
    [
        "--tolerance=5",
        "--tolerance=-5m",
        "--tolerance=99999999999999d",
        "--shift-live=x",
        "--start=soon",
        "--max-gap=-1",
        "--max-gap=nan",
        "--min-match-rate=high",
        "--symbol-map=EURUSD",
    ],
)
def test_bad_options_exit_2(option):
    with pytest.raises(SystemExit) as stop:
        main([BACKTEST, LIVE, option])
    assert stop.value.code == 2


def test_offsets_blank_lines_and_missing_optional_columns(write):
    text = (
        HEADER.replace(",fees", "")
        + "\naapl,SHORT,2026-03-02T15:00+05:30,2026-03-02T12:00Z,9,8,2\n"
    )
    (trade,) = load_trades(write(text))
    assert (trade.symbol, trade.side, trade.fees, trade.net) == ("AAPL", -1, 0.0, 2.0)
    assert trade.entry_time == datetime(2026, 3, 2, 9, 30, tzinfo=UTC)


def test_module_entry_point():
    run = subprocess.run(
        [sys.executable, "-m", "backtest_vs_live", BACKTEST, LIVE], capture_output=True, text=True
    )
    assert run.returncode == 0, run.stderr


def test_negative_commission_is_flagged_and_can_be_flipped(write, capsys):
    files = [write(HEADER + ROW, "b.csv"), write(HEADER + ROW.replace(",1\n", ",-1\n"), "l.csv")]
    main(files)
    assert "Fees in the live log are negative" in capsys.readouterr().out
    main([*files, "--negate-fees", "live"])
    out = capsys.readouterr().out
    assert "gap +0.00" in out
    assert "Note:" not in out
    assert "-0.00" not in out


def test_max_gap_message_when_backtest_made_nothing(write, capsys):
    flat = ROW.replace(",110,10,1", ",100,10,0")
    files = [write(HEADER + flat, "b.csv"), write(HEADER + ROW, "l.csv")]
    assert main([*files, "--max-gap", "0.1"]) == 1
    assert "gap +99.00 on a backtest P&L of zero is above 10.0%" in capsys.readouterr().err


def test_out_of_range_time_is_a_clean_error():
    with pytest.raises(SystemExit) as stop:
        main([BACKTEST, LIVE, "--start=0001-01-01T00:00+05:00"])
    assert stop.value.code == 2
