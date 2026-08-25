"""研究用一次性腳本：phase 3——把scripts/backtest_candlestick_patterns.py篩選出的
4種看漲+6種看跌K線型態(見src/stocks/strategies/candlestick_pattern.py docstring)組成
一支真正的策略(CandlestickPatternStrategy)，用round-trip回測驗證整支策略(進場+出場)
的實際表現，不是只看單一天K線型態的遠期報酬相關性。

出場停損掃過幾個變體(固定%/結構性)，全觀察清單10年+2026YTD比較，決定哪一種比較適合
拿去phase 4正式採用(寫進NOTIFIABLE_STRATEGIES)。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pandas as pd

from stocks.config import load_config
from stocks.db import bars_to_dataframe, connect, fetch_bars_daily, fetch_watchlist
from stocks.strategies import STRATEGY_REGISTRY
from stocks.strategy_stats import simulate_round_trips, summarize_trades

YTD_START = pd.Timestamp("2026-01-01")

VARIANTS = [
    ("固定10%移動停損", {"stop_mode": "pct", "stop_pct": 0.10}),
    ("固定15%移動停損(現行預設)", {"stop_mode": "pct", "stop_pct": 0.15}),
    ("固定20%移動停損", {"stop_mode": "pct", "stop_pct": 0.20}),
    ("固定25%移動停損", {"stop_mode": "pct", "stop_pct": 0.25}),
    ("結構停損(進場K棒低點-5%)", {"stop_mode": "structural", "structural_stop_buffer_pct": 0.05}),
    # 對照組：拿掉看跌型態出場，只靠停損——驗證「看跌型態觸發就賣」這個機制本身
    # 有沒有真的增加價值，而不是假設它有用。
    ("15%停損，無看跌型態出場(只靠停損)", {"stop_mode": "pct", "stop_pct": 0.15, "bearish_patterns": []}),
    ("25%停損，無看跌型態出場(只靠停損)", {"stop_mode": "pct", "stop_pct": 0.25, "bearish_patterns": []}),
]


def summarize(trades):
    s = summarize_trades(trades)
    if s is None:
        return {"筆數": 0, "勝率": None, "平均報酬": None, "加總報酬": 0.0, "獲利因子": None, "最大回撤": 0.0}
    return {
        "筆數": s["n"],
        "勝率": round(s["win_rate"], 1),
        "平均報酬": round(s["avg_return_pct"], 1),
        "加總報酬": round(s["total_return_pct"], 1),
        "獲利因子": round(s["profit_factor"], 2) if s["profit_factor"] is not None else None,
        "最大回撤": round(-s["max_drawdown_pct"], 1),
    }


def run_scope(bars_by_symbol, start):
    strategy_obj = STRATEGY_REGISTRY["candlestick_pattern"]
    rows = []
    for label, params in VARIANTS:
        all_trades = []
        for code, bars in bars_by_symbol.items():
            if bars.empty:
                continue
            events = strategy_obj.evaluate(code, bars, params)
            if start is not None:
                events = [e for e in events if e.ts >= start]
            trades, _ = simulate_round_trips(events)
            all_trades.extend(trades)
        rows.append({"設定": label, **summarize(all_trades)})
    return rows


def main():
    config = load_config()
    with connect(config.db_path) as conn:
        symbols = [row["code"] for row in fetch_watchlist(conn)]
        bars_by_symbol = {code: bars_to_dataframe(fetch_bars_daily(conn, code), ts_field="date") for code in symbols}

    for scope_label, start in [("全觀察清單10年", None), ("全觀察清單2026YTD", YTD_START)]:
        rows = run_scope(bars_by_symbol, start)
        print(f"\n--- {scope_label} ---")
        print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
