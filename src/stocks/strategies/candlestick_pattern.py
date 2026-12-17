import numpy as np
import pandas as pd
import talib

from stocks.indicators import ma_break_condition, ma_break_label
from stocks.models import Direction, SignalEvent

# 2026-08-25用scripts/backtest_candlestick_patterns.py對TA-Lib全部61種K線組合型態，
# 逐一比對「型態觸發後5/10/20天遠期報酬」vs「隨便一天買進」的基準，篩出這批股票上
# 真的有edge的型態(標準：樣本數>=30、三個天期方向一致、10天edge>=0.4%)——不是61種
# 照單全收，多數教科書型態(鎚子/吞噬/晨星/暮星/吊人等)在這批股票上backtest後沒有edge，
# 細節見對話記錄。
DEFAULT_BULLISH_PATTERNS = ["CDLPIERCING", "CDLXSIDEGAP3METHODS", "CDL3OUTSIDE", "CDLGAPSIDESIDEWHITE"]
DEFAULT_BEARISH_PATTERNS = ["CDL3BLACKCROWS", "CDLINNECK", "CDLTRISTAR", "CDLSEPARATINGLINES", "CDLTHRUSTING", "CDL2CROWS"]

# TA-Lib函式名稱沒有中文，Telegram通知/dashboard要顯示的話得自己對照——只列這10種
# 目前會用到的型態，不是61種全部都翻譯。
PATTERN_LABELS: dict[str, str] = {
    "CDLPIERCING": "刺透線",
    "CDLXSIDEGAP3METHODS": "上升缺口三法",
    "CDL3OUTSIDE": "三外側線",
    "CDLGAPSIDESIDEWHITE": "跳空並列陽線",
    "CDL3BLACKCROWS": "三烏鴉",
    "CDLINNECK": "頸內線",
    "CDLTRISTAR": "三星",
    "CDLSEPARATINGLINES": "分離線",
    "CDLTHRUSTING": "插入線",
    "CDL2CROWS": "二烏鴉",
}


def pattern_label(name: str) -> str:
    """型態的英文鍵值(例如"CDLPIERCING")只在程式內部跟TA-Lib溝通用，通知/畫面上一律
    顯示中文——沒有對照到的型態(例如之後擴充清單忘了補中文)原樣顯示英文鍵值，不會
    crash，跟strategies/__init__.py的strategy_label()同一個fallback慣例。"""
    return PATTERN_LABELS.get(name, name)


class CandlestickPatternStrategy:
    """K線組合型態策略。

    進場條件：
    1. bullish_patterns裡任一種看漲型態當天出現(預設：刺透線、上升缺口三法、三外側線、
       跳空並列陽線)

    出場條件：
    1. 跌破25%移動停損(stop_pct)
    2. bearish_patterns裡任一種看跌型態當天出現(預設：三烏鴉、頸內線、三星、分離線、
       插入線、二烏鴉)
    3. 收盤跌破20日均線，或20日均線跌破60日均線(ma_break_stop)——站上均線後才啟動，
       進場時已在均線下方(看漲反轉型態常見)不會立刻出場
    以上先到者為準。

    支援模式(回測用)：
    - stop_mode="structural"：進場K棒最低點-緩衝%，固定不動

    斷路器：ON — 全市場同產業≥60%跌破月線時暫停BUY(純看產業寬度)"""

    name = "candlestick_pattern"

    def evaluate(self, symbol: str, bars: pd.DataFrame, params: dict) -> list[SignalEvent]:
        bullish_patterns = params.get("bullish_patterns", DEFAULT_BULLISH_PATTERNS)
        bearish_patterns = params.get("bearish_patterns", DEFAULT_BEARISH_PATTERNS)
        stop_mode = params.get("stop_mode", "pct")
        stop_pct = params.get("stop_pct", 0.15)
        structural_stop_buffer_pct = params.get("structural_stop_buffer_pct", 0.05)
        ma_break_stop = params.get("ma_break_stop", False)  # 均線破位出場，見class docstring
        ma_break_period = params.get("ma_break_period", 20)
        ma_break_slow_period = params.get("ma_break_slow_period", None)

        if len(bars) < 30:
            return []

        open_arr = bars["open"].to_numpy(dtype=float)
        high_arr = bars["high"].to_numpy(dtype=float)
        low_arr = bars["low"].to_numpy(dtype=float)
        close_arr = bars["close"].to_numpy(dtype=float)
        n = len(bars)

        def combined_trigger(pattern_names: list[str], want_positive: bool) -> tuple[np.ndarray, list]:
            trigger = np.zeros(n, dtype=bool)
            detail = [None] * n
            for pattern_name in pattern_names:
                values = getattr(talib, pattern_name)(open_arr, high_arr, low_arr, close_arr)
                fires = (values > 0) if want_positive else (values < 0)
                for i in np.where(fires & ~trigger)[0]:
                    detail[i] = pattern_name
                trigger |= fires
            return trigger, detail

        bullish_trigger, bullish_detail = combined_trigger(bullish_patterns, want_positive=True)
        bearish_trigger, bearish_detail = combined_trigger(bearish_patterns, want_positive=False)

        ma_below_arr = (
            ma_break_condition(bars["close"], ma_break_period, ma_break_slow_period).to_numpy()
            if ma_break_stop
            else np.zeros(n, dtype=bool)
        )
        ma_break_text = ma_break_label(ma_break_period, ma_break_slow_period)
        armed = False  # 持有期間收盤站上過均線才啟動均線破位出場

        events: list[SignalEvent] = []
        in_position = False
        stop = None
        peak = None

        for i, t in enumerate(bars.index):
            price = close_arr[i]
            if in_position:
                if not ma_below_arr[i]:
                    armed = True
                if stop_mode == "pct":
                    peak = max(peak, price)
                    stop = max(stop, peak * (1 - stop_pct))
                if price < stop:
                    label = f"{stop_pct * 100:.0f}%移動停損" if stop_mode == "pct" else "結構停損"
                    events.append(SignalEvent(symbol, self.name, Direction.SELL, price, t, f"跌破{label} {stop:.2f}"))
                    in_position = False
                    stop = None
                    peak = None
                elif armed and ma_below_arr[i]:
                    events.append(SignalEvent(symbol, self.name, Direction.SELL, price, t, f"均線破位停損({ma_break_text})"))
                    in_position = False
                    stop = None
                    peak = None
                elif bearish_trigger[i]:
                    events.append(
                        SignalEvent(symbol, self.name, Direction.SELL, price, t, f"出現看跌型態{pattern_label(bearish_detail[i])}")
                    )
                    in_position = False
                    stop = None
                    peak = None
            elif bullish_trigger[i]:
                in_position = True
                armed = not ma_below_arr[i]
                peak = price
                stop = price * (1 - stop_pct) if stop_mode == "pct" else low_arr[i] * (1 - structural_stop_buffer_pct)
                events.append(
                    SignalEvent(symbol, self.name, Direction.BUY, price, t, f"出現看漲型態{pattern_label(bullish_detail[i])}")
                )

        return events
