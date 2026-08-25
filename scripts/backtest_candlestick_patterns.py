"""研究用一次性腳本：TA-Lib 61種K線組合型態，逐一驗證在這個觀察清單10年歷史上有沒有
真的具備統計edge，而不是把61種全部照單全收當訊號用。這是使用者2026-08-25提出「想把
K線組合型態加進系統當新策略」討論後決定的第一階段(先驗證、再設計進出場規則)。

方法(對應討論時說的「approach 4」)：不用round-trip策略回測(還沒有停損/停利規則可以套)，
改用最基本的「訊號出現後遠期報酬」比對基準——
- 進場價：訊號那根K棒(index i)收盤後才知道有這個型態，用隔天開盤價open[i+1]當進場價，
  避免look-ahead。
- 出場價：進場後第N個交易日的收盤價close[i+N]，N測5/10/20三個天期(短/中/長)。
- 基準(baseline)：同一支股票「任何一天」(不分有沒有型態訊號)的同一種遠期報酬，代表
  「什麼都不做、隨機挑一天買」的參考組——型態訊號要打贏這個基準，才算有edge，不是看
  絕對報酬是不是正的(多頭市場隨便買都容易正報酬)。
- edge：看漲型態(TA-Lib回傳+100)比較「型態觸發日的平均遠期報酬 - 基準平均遠期報酬」，
  正值代表型態訊號比隨機買進更好；看跌型態(回傳-100)則是反過來比較「基準 - 型態觸發日」，
  正值代表型態觸發後價格確實比隨機情況更容易走弱(驗證這個型態拿來當「現有部位出場警示」
  有沒有道理)。

MIN_SAMPLES門檻設30(不是這個專案其他地方常見的5)：這裡驗證的是單一天K線型態的相關性，
不是完整進出場配對的交易紀錄，雜訊天生比較大，門檻故意抓寬一點，避免把巧合當成規律。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np
import pandas as pd
import talib

from stocks.config import load_config
from stocks.db import bars_to_dataframe, connect, fetch_bars_daily, fetch_watchlist

HORIZONS = [5, 10, 20]
MIN_SAMPLES = 30
PATTERN_NAMES = talib.get_function_groups()["Pattern Recognition"]


def forward_returns_all_days(bars: pd.DataFrame, horizon: int) -> np.ndarray:
    """每一天i(有足夠未來資料可算的話)的「隔天開盤買進、N天後收盤賣出」報酬率，當這支
    股票在這個天期下的基準分佈。"""
    open_ = bars["open"].to_numpy(dtype=float)
    close = bars["close"].to_numpy(dtype=float)
    n = len(bars)
    returns = []
    for i in range(n - horizon - 1):
        entry = open_[i + 1]
        exit_ = close[i + horizon]
        returns.append((exit_ - entry) / entry * 100)
    return np.array(returns)


def pattern_trigger_returns(bars: pd.DataFrame, pattern_values: np.ndarray, horizon: int) -> tuple[list[float], list[float]]:
    """回傳(bullish觸發日的遠期報酬list, bearish觸發日的遠期報酬list)。"""
    open_ = bars["open"].to_numpy(dtype=float)
    close = bars["close"].to_numpy(dtype=float)
    n = len(bars)
    bullish, bearish = [], []
    for i in range(n - horizon - 1):
        val = pattern_values[i]
        if val == 0:
            continue
        entry = open_[i + 1]
        exit_ = close[i + horizon]
        ret = (exit_ - entry) / entry * 100
        (bullish if val > 0 else bearish).append(ret)
    return bullish, bearish


def summarize(returns: list[float]) -> dict | None:
    if not returns:
        return None
    arr = np.array(returns)
    return {"n": len(arr), "avg_return": arr.mean(), "win_rate": (arr > 0).mean() * 100}


def main():
    config = load_config()
    with connect(config.db_path) as conn:
        symbols = [row["code"] for row in fetch_watchlist(conn)]
        bars_by_symbol = {code: bars_to_dataframe(fetch_bars_daily(conn, code), ts_field="date") for code in symbols}

    # baseline跟每支股票的OHLC陣列只算一次，61種型態共用
    ohlc_by_symbol = {}
    baseline_by_horizon = {h: [] for h in HORIZONS}
    for code, bars in bars_by_symbol.items():
        if bars.empty:
            continue
        ohlc_by_symbol[code] = (
            bars["open"].to_numpy(dtype=float),
            bars["high"].to_numpy(dtype=float),
            bars["low"].to_numpy(dtype=float),
            bars["close"].to_numpy(dtype=float),
        )
        for h in HORIZONS:
            baseline_by_horizon[h].extend(forward_returns_all_days(bars, h).tolist())

    baseline_summary = {h: summarize(baseline_by_horizon[h]) for h in HORIZONS}
    print("=== 基準(任何一天買進的遠期報酬，不分型態) ===")
    for h in HORIZONS:
        s = baseline_summary[h]
        print(f"  {h}天：平均報酬 {s['avg_return']:.2f}%，勝率 {s['win_rate']:.1f}%，樣本數 {s['n']}")

    bullish_rows, bearish_rows = [], []
    for pattern_name in PATTERN_NAMES:
        fn = getattr(talib, pattern_name)
        bullish_agg = {h: [] for h in HORIZONS}
        bearish_agg = {h: [] for h in HORIZONS}
        for code, bars in bars_by_symbol.items():
            if bars.empty or code not in ohlc_by_symbol:
                continue
            o, h_, l, c = ohlc_by_symbol[code]
            values = fn(o, h_, l, c)
            for horizon in HORIZONS:
                bull, bear = pattern_trigger_returns(bars, values, horizon)
                bullish_agg[horizon].extend(bull)
                bearish_agg[horizon].extend(bear)

        bull_row = {"型態": pattern_name}
        bear_row = {"型態": pattern_name}
        for horizon in HORIZONS:
            bull_summary = summarize(bullish_agg[horizon])
            bear_summary = summarize(bearish_agg[horizon])
            base = baseline_summary[horizon]
            if bull_summary:
                bull_row[f"{horizon}天_n"] = bull_summary["n"]
                bull_row[f"{horizon}天_勝率"] = round(bull_summary["win_rate"], 1)
                bull_row[f"{horizon}天_edge"] = round(bull_summary["avg_return"] - base["avg_return"], 2)
            if bear_summary:
                bear_row[f"{horizon}天_n"] = bear_summary["n"]
                bear_row[f"{horizon}天_勝率(下跌)"] = round(100 - bear_summary["win_rate"], 1)
                bear_row[f"{horizon}天_edge"] = round(base["avg_return"] - bear_summary["avg_return"], 2)
        if any(k.endswith("_n") for k in bull_row):
            bullish_rows.append(bull_row)
        if any(k.endswith("_n") for k in bear_row):
            bearish_rows.append(bear_row)

    pd.set_option("display.width", 200)
    pd.set_option("display.max_rows", 200)

    print(f"\n=== 看漲型態(依10天edge排序，n>={MIN_SAMPLES}才算數，樣本不足的仍列出但排在後面標註) ===")
    bull_df = pd.DataFrame(bullish_rows)
    if not bull_df.empty:
        bull_df["樣本足夠"] = bull_df.get("10天_n", 0) >= MIN_SAMPLES
        bull_df = bull_df.sort_values(["樣本足夠", "10天_edge"], ascending=[False, False])
        print(bull_df.to_string(index=False))

    print(f"\n=== 看跌型態(依10天edge排序，n>={MIN_SAMPLES}才算數) ===")
    bear_df = pd.DataFrame(bearish_rows)
    if not bear_df.empty:
        bear_df["樣本足夠"] = bear_df.get("10天_n", 0) >= MIN_SAMPLES
        bear_df = bear_df.sort_values(["樣本足夠", "10天_edge"], ascending=[False, False])
        print(bear_df.to_string(index=False))


if __name__ == "__main__":
    main()
