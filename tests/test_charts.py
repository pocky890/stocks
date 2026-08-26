import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))

import pandas as pd

from charts import price_and_chip_chart


def _make_bars(dates: pd.DatetimeIndex) -> pd.DataFrame:
    n = len(dates)
    return pd.DataFrame(
        {"open": range(n), "high": range(n), "low": range(n), "close": range(n), "volume": [1000] * n},
        index=dates,
    ).astype(float)


def test_price_and_chip_chart_skips_missing_weekday_via_rangebreaks():
    """2026-08-16使用者要求驗證：未來如果平日真的休市(颱風假等)，bars_daily那天完全
    沒有資料(不是yfinance塞的假K棒)，圖表要能判斷出這是缺資料的假日、整批跳過不留
    空白——不是只靠週末的bounds=["sat","mon"]，平日的缺口要進rangebreaks的values。
    這裡模擬一個平日缺口(拿掉一個週三)，驗證它確實被抓進rangebreaks，plotly才會把
    這天完全壓縮掉，不會畫出空白或詭異的K棒。"""
    dates = pd.bdate_range("2026-08-03", "2026-08-14")
    holiday = pd.Timestamp("2026-08-05")
    dates = dates[dates != holiday]
    bars = _make_bars(dates)

    fig = price_and_chip_chart(bars, None)

    rangebreaks = fig.layout.xaxis.rangebreaks
    weekday_breaks = [rb for rb in rangebreaks if getattr(rb, "values", None)]
    assert len(weekday_breaks) == 1
    assert list(weekday_breaks[0].values) == [holiday]


def test_price_and_chip_chart_no_weekday_rangebreak_when_no_gaps():
    """完全沒有平日缺口時(每個交易日都有資料)，不該多加一個空的values斷點。"""
    dates = pd.bdate_range("2026-08-03", "2026-08-14")
    bars = _make_bars(dates)

    fig = price_and_chip_chart(bars, None)

    rangebreaks = fig.layout.xaxis.rangebreaks
    weekday_breaks = [rb for rb in rangebreaks if getattr(rb, "values", None)]
    assert weekday_breaks == []


def test_price_and_chip_chart_draws_buy_and_sell_markers_below_low_above_high():
    dates = pd.bdate_range("2026-08-03", "2026-08-07")
    bars = _make_bars(dates)  # close/high/low/open都是0..4這種遞增小數字
    buy_date, sell_date = dates[1], dates[3]
    signal_markers = [
        {"date": buy_date, "direction": "buy", "entries": [{"label": "K線組合型態", "price": 1.0}]},
        {"date": sell_date, "direction": "sell", "entries": [{"label": "外資買超動能", "price": 3.0}]},
    ]

    fig = price_and_chip_chart(bars, None, signal_markers=signal_markers)

    buy_trace = next(t for t in fig.data if t.name == "買進訊號")
    sell_trace = next(t for t in fig.data if t.name == "賣出訊號")
    assert list(buy_trace.x) == [buy_date]
    assert buy_trace.y[0] < bars.loc[buy_date, "low"], "買進標記要畫在低點下方，不能蓋住K棒"
    assert "K線組合型態" in buy_trace.text[0] and "1.00" in buy_trace.text[0]
    assert list(sell_trace.x) == [sell_date]
    assert sell_trace.y[0] > bars.loc[sell_date, "high"], "賣出標記要畫在高點上方，不能蓋住K棒"
    assert "外資買超動能" in sell_trace.text[0] and "3.00" in sell_trace.text[0]


def test_price_and_chip_chart_merges_same_day_same_direction_signals_into_one_marker():
    dates = pd.bdate_range("2026-08-03", "2026-08-07")
    bars = _make_bars(dates)
    buy_date = dates[2]
    signal_markers = [
        {
            "date": buy_date,
            "direction": "buy",
            "entries": [{"label": "K線組合型態", "price": 2.0}, {"label": "外資買超動能", "price": 2.0}],
        }
    ]

    fig = price_and_chip_chart(bars, None, signal_markers=signal_markers)

    buy_trace = next(t for t in fig.data if t.name == "買進訊號")
    assert len(buy_trace.x) == 1, "同一天同方向合併成一個標記，不是兩個三角形疊在一起"
    assert "K線組合型態" in buy_trace.text[0]
    assert "外資買超動能" in buy_trace.text[0]


def test_price_and_chip_chart_skips_markers_for_dates_outside_bars():
    dates = pd.bdate_range("2026-08-03", "2026-08-07")
    bars = _make_bars(dates)
    signal_markers = [{"date": pd.Timestamp("2026-01-01"), "direction": "buy", "entries": [{"label": "x", "price": 1.0}]}]

    fig = price_and_chip_chart(bars, None, signal_markers=signal_markers)

    assert not any(t.name == "買進訊號" for t in fig.data), "不在bars範圍內的日期不該畫出標記或crash"


def test_price_and_chip_chart_no_markers_when_signal_markers_omitted():
    dates = pd.bdate_range("2026-08-03", "2026-08-07")
    bars = _make_bars(dates)

    fig = price_and_chip_chart(bars, None)

    assert not any(t.name in ("買進訊號", "賣出訊號") for t in fig.data)
