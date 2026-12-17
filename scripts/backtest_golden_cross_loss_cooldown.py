"""研究用一次性腳本：使用者質疑3037欣興2026-08-31跌破移動停損出場、隔天(9/1)股價繼續下跌
卻又觸發golden_cross重新買進，覺得不合理。查證後確認是stop_mode="pct"完全沒有冷卻機制——
6項打分指標(MA5>MA20等)都是短線落後指標，股價破底時均線可能還沒跟上，隔天分數照樣可能
達標。這裡測試新增的loss_cooldown_days(停損出場後N天內不重新進場，跟capitulation_reversal
的loss_cooldown_days同一種stock-specific機制，不是全面性擋掉所有股票)，全觀察清單10年+
2026YTD兩個時間窗口比較。不動config.json，只是驗證。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pandas as pd

from stocks.config import load_config
from stocks.db import (
    attach_institutional_flows,
    attach_monthly_revenue_growth,
    bars_to_dataframe,
    connect,
    fetch_bars_daily,
    fetch_institutional_flows,
    fetch_monthly_revenue,
    fetch_watchlist,
)
from stocks.strategies.golden_cross import GoldenCrossStrategy
from stocks.strategy_stats import simulate_round_trips, summarize_trades

YTD_START = pd.Timestamp("2026-01-01")


def summarize(trades):
    s = summarize_trades(trades)
    if s is None:
        return {"筆數": 0, "勝率": None, "加總報酬": 0.0, "獲利因子": None, "最大回撤": 0.0}
    return {
        "筆數": s["n"],
        "勝率": round(s["win_rate"], 1),
        "加總報酬": round(s["total_return_pct"], 1),
        "獲利因子": round(s["profit_factor"], 2) if s["profit_factor"] is not None else None,
        "最大回撤": round(-s["max_drawdown_pct"], 1),
    }


def run_scope(strategy, variants, bars_by_symbol, start):
    rows = []
    for label, params in variants:
        all_trades = []
        for code, bars in bars_by_symbol.items():
            events = strategy.evaluate(code, bars, params)
            if start is not None:
                events = [e for e in events if e.ts >= start]
            trades, _ = simulate_round_trips(events)
            all_trades.extend(trades)
        rows.append({"設定": label, **summarize(all_trades)})
    return rows


def main():
    config = load_config()
    strategy = GoldenCrossStrategy()
    base_params = config.strategy_params["golden_cross"]

    with connect(config.db_path) as conn:
        symbols = [(row["code"], row["name"]) for row in fetch_watchlist(conn)]
        bars_by_symbol = {}
        for code, name in symbols:
            bars = bars_to_dataframe(fetch_bars_daily(conn, code), ts_field="date")
            if bars.empty:
                continue
            bars = attach_institutional_flows(bars, fetch_institutional_flows(conn, code))
            bars = attach_monthly_revenue_growth(bars, [dict(r) for r in fetch_monthly_revenue(conn, code)])
            bars_by_symbol[code] = bars
    print(f"全觀察清單: {len(bars_by_symbol)}檔\n")

    variants = [
        ("現行(無冷卻)", base_params),
        ("+冷卻5天", {**base_params, "loss_cooldown_days": 5}),
        ("+冷卻10天", {**base_params, "loss_cooldown_days": 10}),
        ("+冷卻20天", {**base_params, "loss_cooldown_days": 20}),
        ("+冷卻30天", {**base_params, "loss_cooldown_days": 30}),
        ("+冷卻60天", {**base_params, "loss_cooldown_days": 60}),
    ]

    for scope_label, start in [("全觀察清單10年", None), ("全觀察清單2026YTD", YTD_START)]:
        rows = run_scope(strategy, variants, bars_by_symbol, start)
        print(f"\n--- {scope_label} ---")
        print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
