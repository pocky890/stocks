"""研究用一次性腳本：phase 4——candlestick_pattern要不要加進CIRCUIT_BREAKER_EXEMPT_STRATEGIES。

跟watchlist_view.build_paper_trades_for_symbol同一套斷路器回放邏輯(compute_breadth_series+
replay_active_state+shift(1))，量測全觀察清單10年裡斷路器對這支策略的BUY訊號實際擋下率，
並比較「套用斷路器」vs「不套用(視同豁免)」兩種情況下的策略表現，決定要不要豁免。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pandas as pd

from stocks.circuit_breaker import compute_breadth_series, replay_active_state
from stocks.config import load_config
from stocks.db import (
    attach_institutional_flows,
    attach_monthly_revenue_growth,
    bars_to_dataframe,
    connect,
    fetch_all_industry_codes,
    fetch_bars_daily,
    fetch_institutional_flows,
    fetch_monthly_revenue,
    fetch_watchlist,
)
from stocks.models import Direction
from stocks.strategies import STRATEGY_REGISTRY
from stocks.strategy_stats import simulate_round_trips, summarize_trades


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


def main():
    config = load_config()
    strategy_obj = STRATEGY_REGISTRY["candlestick_pattern"]
    params = config.strategy_params["candlestick_pattern"]

    with connect(config.db_path) as conn:
        symbols = [(row["code"], row["name"]) for row in fetch_watchlist(conn)]
        industry_codes = fetch_all_industry_codes(conn)
        bars_by_symbol = {}
        active_state_by_industry = {}
        for code, name in symbols:
            bars = bars_to_dataframe(fetch_bars_daily(conn, code), ts_field="date")
            bars = attach_institutional_flows(bars, fetch_institutional_flows(conn, code))
            bars = attach_monthly_revenue_growth(bars, [dict(r) for r in fetch_monthly_revenue(conn, code)])
            bars_by_symbol[code] = bars

            industry_code = industry_codes.get(code)
            if industry_code is not None and industry_code not in active_state_by_industry:
                breadth_pct = compute_breadth_series(conn, industry_code, config.circuit_breaker_ma_period)
                active_state = replay_active_state(
                    breadth_pct, config.circuit_breaker_enter_threshold, config.circuit_breaker_exit_threshold
                )
                active_state_by_industry[industry_code] = active_state.shift(1).fillna(False)

    total_buys = 0
    suppressed_buys = 0
    trades_with_breaker, trades_without_breaker = [], []

    for code, name in symbols:
        bars = bars_by_symbol[code]
        if bars.empty:
            continue
        events = strategy_obj.evaluate(code, bars, params)
        buys = [e for e in events if e.direction == Direction.BUY]
        total_buys += len(buys)

        industry_code = industry_codes.get(code)
        active_state = active_state_by_industry.get(industry_code) if industry_code is not None else None

        def buy_suppressed(ts) -> bool:
            if active_state is None or ts not in active_state.index:
                return False
            return bool(active_state.loc[ts])

        suppressed_buys += sum(1 for e in buys if buy_suppressed(e.ts))

        events_with_breaker = [e for e in events if not (e.direction == Direction.BUY and buy_suppressed(e.ts))]
        trades, _ = simulate_round_trips(events_with_breaker)
        trades_with_breaker.extend(trades)

        trades_all, _ = simulate_round_trips(events)
        trades_without_breaker.extend(trades_all)

    print(f"全觀察清單10年BUY訊號總數={total_buys}，斷路器擋下={suppressed_buys}({suppressed_buys/total_buys*100:.1f}%)")
    print("\n--- 套用斷路器 ---")
    print(pd.DataFrame([summarize(trades_with_breaker)]).to_string(index=False))
    print("\n--- 不套用斷路器(視同豁免) ---")
    print(pd.DataFrame([summarize(trades_without_breaker)]).to_string(index=False))


if __name__ == "__main__":
    main()
