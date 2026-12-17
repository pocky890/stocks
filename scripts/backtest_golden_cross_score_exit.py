"""研究用一次性腳本：使用者提議golden_cross的出場改成「打分跌破score_threshold(現行5分)」，
取代或搭配現行的15%移動停損。查證疑慮：進場用的6項指標(MA5>MA20、法人買超等)大多是短線
落後指標，3037欣興2026-08-31~09-01那次案例已經證明股價崩盤時分數可能還撐在5分以上不會
掉——如果出場也改用同一套分數，可能完全沒有價格面防線、放任虧損擴大到均線終於跟上為止。

測3種設定，全觀察清單10年+2026YTD兩個時間窗口比較：
  1. 現行(15%移動停損，不看分數)
  2. 純分數出場(stop_pct拉到0.99讓價格停損實質上永遠不觸發，只看分數<5是否先出場)
  3. 兩者取交集(15%停損+分數<5，哪個先到用哪個)
不動config.json，也不影響golden_cross.py的預設行為(exit_on_score_below_threshold預設False)。"""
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
    # 這次比較的是「出場機制本身」，不要讓上一輪還沒確認採用的loss_cooldown_days混進來
    # 干擾——固定用它的預設值0(不冷卻)。
    base_params = {**base_params, "loss_cooldown_days": 0}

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
        ("現行(15%移動停損)", base_params),
        ("純分數出場(<5分)", {**base_params, "stop_pct": 0.99, "exit_on_score_below_threshold": True}),
        ("交集(15%停損 or <5分，先到先出)", {**base_params, "exit_on_score_below_threshold": True}),
    ]

    for scope_label, start in [("全觀察清單10年", None), ("全觀察清單2026YTD", YTD_START)]:
        rows = run_scope(strategy, variants, bars_by_symbol, start)
        print(f"\n--- {scope_label} ---")
        print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
