"""研究用一次性腳本：驗證「trend_following進場當天要求收紅K」這個濾網構想的效果——
使用者發現6531 2026-09-03那筆進場當天其實是根K(open967>close912)，隔天20MA就跌破60MA
出場，質疑「加一個進場當天收紅K」的條件是否能濾掉這種進場當天已經在被摜壓的訊號。

事後過濾(不修改策略檔案本身，只是drop掉不符合條件的BUY事件，跟backtest_revenue_growth_
filter.py同一種做法)，全觀察清單10年+2026 YTD兩個範圍比較。測兩種「收紅」定義，因為
使用者原話沒有指定是哪一種：
1. 當天陽線：close > open(同一天開盤/收盤比較，最常見的「紅K」定義)
2. 當天收漲：close > 前一天close(不管當天K棒本身漲跌，只看有沒有比昨天高)
不動STRATEGY_REGISTRY的預設params，也不修改trend_following.py。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pandas as pd

from stocks.config import load_config
from stocks.db import bars_to_dataframe, connect, fetch_bars_daily, fetch_watchlist
from stocks.models import Direction
from stocks.strategies.trend_following import TrendFollowingStrategy
from stocks.strategy_stats import simulate_round_trips, summarize_trades

YTD_START = pd.Timestamp("2026-01-01")

FILTERS = [
    ("現行(無濾網)", None),
    ("進場當天收紅(close>open)", "same_day_bullish"),
    ("進場當天收漲(close>前一天close)", "up_vs_prev_close"),
]


def summarize(trades):
    s = summarize_trades(trades)
    if s is None:
        return {"筆數": 0}
    return {
        "筆數": s["n"],
        "勝率": round(s["win_rate"], 1),
        "平均報酬": round(s["avg_return_pct"], 1),
        "加總報酬": round(s["total_return_pct"], 1),
        "獲利因子": round(s["profit_factor"], 2) if s["profit_factor"] is not None else None,
        "最大回撤": round(-s["max_drawdown_pct"], 1),
    }


def ok_series(bars: pd.DataFrame, mode: str | None) -> pd.Series:
    """回傳布林Series：True代表這天可以BUY(濾網沒有擋)。"""
    if mode is None:
        return pd.Series(True, index=bars.index)
    if mode == "same_day_bullish":
        return bars["close"] > bars["open"]
    if mode == "up_vs_prev_close":
        return bars["close"] > bars["close"].shift(1)
    raise ValueError(mode)


def filter_buy_events(events, ok: pd.Series):
    return [e for e in events if e.direction != Direction.BUY or ok.get(e.ts, True)]


def main():
    config = load_config()
    strategy = TrendFollowingStrategy()
    params = config.strategy_params["trend_following"]

    with connect(config.db_path) as conn:
        symbols = [(row["code"], row["name"]) for row in fetch_watchlist(conn)]
        bars_by_symbol = {code: bars_to_dataframe(fetch_bars_daily(conn, code), ts_field="date") for code, _ in symbols}

    per_symbol_rows = []
    for scope_label, start in [("全觀察清單10年", None), ("2026 YTD", YTD_START)]:
        rows = []
        for label, mode in FILTERS:
            all_trades = []
            for code, name in symbols:
                bars = bars_by_symbol[code]
                if bars.empty:
                    continue
                events = strategy.evaluate(code, bars, params)
                ok = ok_series(bars, mode)
                events = filter_buy_events(events, ok)
                if start is not None:
                    events = [e for e in events if e.ts >= start]
                trades, _ = simulate_round_trips(events)
                all_trades.extend(trades)
                if scope_label == "全觀察清單10年":
                    per_symbol_rows.append({"代號": code, "名稱": name, "設定": label, **summarize(trades)})
            rows.append({"設定": label, **summarize(all_trades)})
        print(f"\n=== {scope_label} ===")
        print(pd.DataFrame(rows).to_string(index=False))

    print("\n=== 逐檔明細(10年，加總報酬/獲利因子) ===")
    df = pd.DataFrame(per_symbol_rows)
    pivot = df.pivot(index=["代號", "名稱"], columns="設定", values=["筆數", "加總報酬", "獲利因子"])
    print(pivot.to_string())


if __name__ == "__main__":
    main()
