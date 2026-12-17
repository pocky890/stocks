import pandas as pd
import pytest

from stocks.indicators import atr, bollinger_bands, ema, macd, rolling_avg_volume, rsi, sma, stochastic_kd


def test_sma_basic():
    series = pd.Series([1, 2, 3, 4, 5])
    result = sma(series, period=3)
    assert result.iloc[:2].isna().all()
    assert result.iloc[2] == pytest.approx(2.0)
    assert result.iloc[3] == pytest.approx(3.0)
    assert result.iloc[4] == pytest.approx(4.0)


def test_rsi_pure_uptrend_hits_100():
    series = pd.Series(range(1, 20))  # strictly increasing => no losses at all
    result = rsi(series, period=14)
    assert result.iloc[-1] == pytest.approx(100.0)


def test_rsi_pure_downtrend_hits_0():
    series = pd.Series(range(20, 1, -1))  # strictly decreasing => no gains at all
    result = rsi(series, period=14)
    assert result.iloc[-1] == pytest.approx(0.0)


def test_ema_matches_hand_computed_values():
    series = pd.Series([1.0, 2.0, 3.0])
    result = ema(series, period=2)  # alpha = 2/3
    assert result.iloc[0] == pytest.approx(1.0)
    assert result.iloc[1] == pytest.approx(5 / 3)
    assert result.iloc[2] == pytest.approx(23 / 9)


def test_macd_positive_on_accelerating_uptrend():
    series = pd.Series(range(1, 60))
    macd_line, signal_line, histogram = macd(series, fast=12, slow=26, signal=9)
    assert macd_line.iloc[-1] > 0, "fast EMA should sit above slow EMA in a steady uptrend"


def test_bollinger_bands_hand_computed():
    series = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    upper, middle, lower = bollinger_bands(series, period=3, num_std=2)
    assert middle.iloc[2] == pytest.approx(2.0)
    assert upper.iloc[2] == pytest.approx(4.0)
    assert lower.iloc[2] == pytest.approx(0.0)


def test_rolling_avg_volume_basic():
    volume = pd.Series([100, 200, 300, 400, 500])
    result = rolling_avg_volume(volume, period=3)
    assert result.iloc[2] == pytest.approx(200.0)
    assert result.iloc[4] == pytest.approx(400.0)


def test_atr_uses_true_range_including_gaps():
    high = pd.Series([10.0, 12.0, 11.0])
    low = pd.Series([8.0, 9.0, 9.0])
    close = pd.Series([9.0, 11.0, 10.0])
    result = atr(high, low, close, period=2)

    # TR[0] = high-low (no prev close) = 2
    # TR[1] = max(high-low=3, |high-prev_close|=3, |low-prev_close|=0) = 3
    # TR[2] = max(high-low=2, |high-prev_close|=0, |low-prev_close|=2) = 2
    assert pd.isna(result.iloc[0])
    assert result.iloc[1] == pytest.approx(2.5)
    assert result.iloc[2] == pytest.approx(2.5)


def test_stochastic_kd_matches_hand_computed_values():
    # high=low=close simplifies RSV to (close-min)/(max-min)*100 over the window
    closes = pd.Series([10.0, 12.0, 11.0, 15.0, 14.0, 20.0])
    k, d = stochastic_kd(closes, closes, closes, rsv_period=3, k_smooth=2, d_smooth=2)

    assert k.iloc[:2].isna().all()
    assert k.iloc[2] == pytest.approx(50.0)  # first valid RSV seeds K
    assert k.iloc[3] == pytest.approx(75.0)  # 0.5*50 + 0.5*100
    assert k.iloc[5] == pytest.approx(87.5)
    assert d.iloc[2] == pytest.approx(50.0)
    assert d.iloc[3] == pytest.approx(62.5)  # 0.5*50 + 0.5*75
    assert d.iloc[5] == pytest.approx(78.125)


def test_ma_break_condition_flags_close_below_fast_ma_and_ignores_warmup():
    from stocks.indicators import ma_break_condition

    close = pd.Series([10, 10, 10, 12, 8])
    result = ma_break_condition(close, period=3)
    assert list(result) == [False, False, False, False, True], "均線還算不出來的前兩根不能當成破位"


def test_ma_break_condition_with_slow_period_also_flags_death_cross_while_close_is_above_fast_ma():
    from stocks.indicators import ma_break_condition

    # 最後一根收盤13.7站在2日均線(13.6)之上，只看收盤跌破均線不算破位；但2日均線已經
    # 跌到4日均線之下(多頭排列瓦解)，有給slow_period就要算破位。
    close = pd.Series([10, 11, 12, 13, 14, 13.9, 13.8, 13.7, 13.6, 13.5, 13.7])
    assert not ma_break_condition(close, 2).iloc[-1]
    assert ma_break_condition(close, 2, 4).iloc[-1]


def test_ma_break_label_describes_both_conditions():
    from stocks.indicators import ma_break_label

    assert ma_break_label(20) == "收盤跌破20日均線"
    assert ma_break_label(20, 60) == "收盤跌破20日均線，或20日均線跌破60日均線"
