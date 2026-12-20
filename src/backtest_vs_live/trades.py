"""The trade record and the CSV loader.

Part of backtest-vs-live by Viprasol Tech Private Limited (https://viprasol.com).
"""

from __future__ import annotations

import csv
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

# Accepted header names for each field, after lower-casing and replacing spaces with "_".
COLUMNS: dict[str, tuple[str, ...]] = {
    "symbol": ("symbol", "ticker", "instrument", "pair"),
    "side": ("side", "direction", "type"),
    "entry_time": ("entry_time", "open_time", "entry_date", "open_date"),
    "exit_time": ("exit_time", "close_time", "exit_date", "close_date"),
    "entry_price": ("entry_price", "open_price", "open_rate"),
    "exit_price": ("exit_price", "close_price", "close_rate"),
    "qty": ("qty", "quantity", "size", "volume", "amount", "lots"),
    "fees": ("fees", "fee", "commission", "costs"),
    "multiplier": ("multiplier", "contract_size", "point_value"),
}
OPTIONAL = {"fees": 0.0, "multiplier": 1.0}
SIDES = {"long": 1, "buy": 1, "short": -1, "sell": -1}
MT5_DATE = re.compile(r"^(\d{4})\.(\d{2})\.(\d{2})")


@dataclass(frozen=True, slots=True)
class Trade:
    """One closed round trip. ``side`` is +1 for long and -1 for short."""

    symbol: str
    side: int
    entry_time: datetime
    exit_time: datetime
    entry_price: float
    exit_price: float
    qty: float
    fees: float = 0.0
    multiplier: float = 1.0

    def __post_init__(self) -> None:
        if self.side not in (1, -1):
            raise ValueError("side must be 1 (long) or -1 (short)")
        if self.entry_time.tzinfo is None or self.exit_time.tzinfo is None:
            raise ValueError("entry_time and exit_time must be timezone-aware")
        numbers = (self.entry_price, self.exit_price, self.qty, self.fees, self.multiplier)
        if not all(map(math.isfinite, numbers)):
            raise ValueError("prices, qty, fees and multiplier must be finite numbers")
        if self.qty <= 0 or self.multiplier <= 0:
            raise ValueError("qty and multiplier must be above zero (use side for direction)")
        if self.exit_time < self.entry_time:
            raise ValueError("exit_time is before entry_time")

    @property
    def units(self) -> float:
        """Quantity times contract multiplier: P&L per 1.0 of price movement."""
        return self.qty * self.multiplier

    @property
    def net(self) -> float:
        """Profit or loss after fees."""
        return self.side * (self.exit_price - self.entry_price) * self.units - self.fees


def parse_time(text: str) -> datetime:
    """Parse ISO 8601 or MetaTrader (2026.01.31 10:00) time. No offset means UTC."""
    value = datetime.fromisoformat(MT5_DATE.sub(r"\1-\2-\3", text.strip()))
    try:
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    except OverflowError:
        raise ValueError(f"time out of range: {text!r}") from None


def _find_columns(header: list[str], path: Path) -> dict[str, int]:
    names = [name.strip().lower().replace(" ", "_") for name in header]
    found: dict[str, int] = {}
    for field, aliases in COLUMNS.items():
        hits = [i for i, name in enumerate(names) if name in aliases]
        if len(hits) > 1:
            clash = ", ".join(header[i] for i in hits)
            raise ValueError(f"{path}: more than one column for {field}: {clash}")
        if hits:
            found[field] = hits[0]
        elif field not in OPTIONAL:
            raise ValueError(f"{path}: no {field} column (accepted names: {', '.join(aliases)})")
    return found


def _number(field: str, text: str) -> float:
    if not text and field in OPTIONAL:
        return OPTIONAL[field]
    try:
        return float(text)
    except ValueError:
        raise ValueError(f"{field} is not a plain number: {text!r}") from None


def _parse_row(cells: Mapping[str, str], symbol_map: Mapping[str, str]) -> Trade:
    side = SIDES.get(cells["side"].lower())
    if side is None:
        raise ValueError(f"side must be long, short, buy or sell, not {cells['side']!r}")
    if not cells["exit_time"]:
        raise ValueError("exit_time is empty (remove trades that are still open)")
    symbol = cells["symbol"].upper()
    return Trade(
        symbol=symbol_map.get(symbol, symbol),
        side=side,
        entry_time=parse_time(cells["entry_time"]),
        exit_time=parse_time(cells["exit_time"]),
        entry_price=_number("entry_price", cells["entry_price"]),
        exit_price=_number("exit_price", cells["exit_price"]),
        qty=_number("qty", cells["qty"]),
        fees=_number("fees", cells.get("fees", "")),
        multiplier=_number("multiplier", cells.get("multiplier", "")),
    )


def load_trades(path: str | Path, symbol_map: Mapping[str, str] | None = None) -> list[Trade]:
    """Read closed trades from a CSV with a header row (comma, semicolon or tab separated).

    ``symbol_map`` renames symbols, for example ``{"EURUSD.m": "EURUSD"}``.
    Raises ``ValueError`` naming the file and line when a row cannot be used.
    """
    path = Path(path)
    renames = {old.strip().upper(): new.strip().upper() for old, new in (symbol_map or {}).items()}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{path}: not a UTF-8 text file (save it as CSV UTF-8)") from None
    lines = text.splitlines(keepends=True)
    delimiter = max(",;\t", key=lines[0].count) if lines else ","
    reader = csv.reader(lines, delimiter=delimiter)
    columns = _find_columns(next(reader, []), path)
    trades = []
    try:
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            if len(row) <= max(columns.values()):
                raise ValueError("row has fewer cells than the header")
            cells = {field: row[i].strip() for field, i in columns.items()}
            trades.append(_parse_row(cells, renames))
    except (ValueError, csv.Error) as error:
        raise ValueError(f"{path}, line {reader.line_num}: {error}") from None
    return trades
