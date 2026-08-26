import numpy as np
import pandas as pd
import talib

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
    """K線組合型態策略(2026-08-25已加入NOTIFIABLE_STRATEGIES，會實際推播Telegram通知)。

    進場：bullish_patterns清單裡任何一種型態當天出現(TA-Lib該型態函式回傳>0)就買進。
    出場：跌破停損，或bearish_patterns清單裡任何一種型態當天出現(TA-Lib回傳<0)，
    兩者哪個先發生就先出場——不是純粹等看跌型態才賣，避免看跌型態遲遲不出現時
    虧損無限擴大。

    停損：
    - stop_mode="pct"(現行)：固定stop_pct移動停損。用scripts/backtest_candlestick_pattern_strategy.py
      掃過10%/15%/20%/25%/結構停損，全觀察清單10年+2026YTD兩個時間窗口一致顯示25%
      全面最好(獲利因子/加總報酬/勝率最高，回撤反而最小)，不是常見的「10年贏YTD拉鋸」，
      故採用25%當預設(不是這個系統常見的15%預設)。
    - stop_mode="structural"：進場K棒最低點-structural_stop_buffer_pct緩衝，固定不動
      (跟bullish_divergence/capitulation_reversal的structural停損同一套邏輯)——backtest
      過但表現介於20%~25%固定停損之間，勝率還最低，未採用。

    型態清單特意用「型態+方向」配對，不是「型態出現就雙向都用」——例如CDL3OUTSIDE只有
    看漲方向backtest驗證過有edge，看跌方向(同一支函式回傳<0時)沒有驗證過、不放進
    bearish_patterns；CDLTRISTAR反過來只有看跌方向驗證過。

    斷路器：**沒有**加入CIRCUIT_BREAKER_EXEMPT_STRATEGIES，正常套用產業寬度斷路器。
    這支策略的進場條件(4種看漲型態)不像bullish_divergence那樣「進場前提就是自己正在
    破底」，兩者沒有結構性衝突的明確理由，維持這個系統的預設(套用斷路器，除非有具體
    backtest證據支持豁免)。2026-08-25嘗試backtest擋下率驗證過，但這台電腦的
    `industry_closes`表當時是空的(`run_batch.py`同一批修的排程時間bug，導致這張表近3週
    沒有累積任何資料)——用chip_momentum/trust_momentum(已知真的被斷路器擋過的策略)反向
    驗證，同樣測出0%擋下率，確認是資料缺口不是這支策略特別安全。之後`industry_closes`
    累積足夠歷史後，可以用`scripts/backtest_candlestick_pattern_circuit_breaker.py`
    重新驗證要不要調整這個決定。"""

    name = "candlestick_pattern"

    def evaluate(self, symbol: str, bars: pd.DataFrame, params: dict) -> list[SignalEvent]:
        bullish_patterns = params.get("bullish_patterns", DEFAULT_BULLISH_PATTERNS)
        bearish_patterns = params.get("bearish_patterns", DEFAULT_BEARISH_PATTERNS)
        stop_mode = params.get("stop_mode", "pct")
        stop_pct = params.get("stop_pct", 0.15)
        structural_stop_buffer_pct = params.get("structural_stop_buffer_pct", 0.05)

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

        events: list[SignalEvent] = []
        in_position = False
        stop = None
        peak = None

        for i, t in enumerate(bars.index):
            price = close_arr[i]
            if in_position:
                if stop_mode == "pct":
                    peak = max(peak, price)
                    stop = max(stop, peak * (1 - stop_pct))
                if price < stop:
                    label = f"{stop_pct * 100:.0f}%移動停損" if stop_mode == "pct" else "結構停損"
                    events.append(SignalEvent(symbol, self.name, Direction.SELL, price, t, f"跌破{label} {stop:.2f}"))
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
                peak = price
                stop = price * (1 - stop_pct) if stop_mode == "pct" else low_arr[i] * (1 - structural_stop_buffer_pct)
                events.append(
                    SignalEvent(symbol, self.name, Direction.BUY, price, t, f"出現看漲型態{pattern_label(bullish_detail[i])}")
                )

        return events
