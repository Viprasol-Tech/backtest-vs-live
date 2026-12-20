"""Explain the P&L gap between a backtest and live trading.

Part of backtest-vs-live by Viprasol Tech Private Limited (https://viprasol.com).
"""

from .core import Comparison, Pair, compare, suggest_shift
from .trades import Trade, load_trades

__version__ = "0.1.0"
__all__ = ["Comparison", "Pair", "Trade", "compare", "load_trades", "suggest_shift"]
