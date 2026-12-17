import math

import pandas as pd

from stocks.models import Direction
from stocks.strategies import STRATEGY_LABELS, STRATEGY_REGISTRY, strategy_label
from stocks.strategies.atr_breakout import ATRBreakoutStrategy
from stocks.strategies.bollinger import BollingerStrategy
from stocks.strategies.breakout import BreakoutStrategy
from stocks.strategies.bullish_divergence import BullishDivergenceStrategy
from stocks.strategies.candlestick_pattern import CandlestickPatternStrategy
from stocks.strategies.chip_momentum import ChipMomentumStrategy
from stocks.strategies.golden_cross import GoldenCrossStrategy
from stocks.strategies.institutional_streak import InstitutionalStreakStrategy
from stocks.strategies.kd_strategy import KDStrategy
from stocks.strategies.long_swing import LongSwingStrategy
from stocks.strategies.ma_alignment import MAAlignmentStrategy
from stocks.strategies.ma_crossover import MACrossoverStrategy
from stocks.strategies.ma_trend import MATrendStrategy
from stocks.strategies.macd_strategy import MACDStrategy
from stocks.strategies.price_alert import PriceAlertStrategy
from stocks.strategies.rsi_mean_reversion import RSIMeanReversionStrategy
from stocks.strategies.rsi_strategy import RSIStrategy
from stocks.strategies.trend_following import TrendFollowingStrategy
from stocks.strategies.trust_momentum import TrustMomentumStrategy
from stocks.strategies.volume_anomaly import VolumeAnomalyStrategy


def make_bars(closes, volumes=None, opens=None, highs=None, lows=None):
    n = len(closes)
    index = pd.date_range("2026-01-02", periods=n, freq="D")
    return pd.DataFrame(
        {
            "open": opens or closes,
            "high": highs or closes,
            "low": lows or closes,
            "close": closes,
            "volume": volumes or [1000] * n,
        },
        index=index,
    )


def test_ma_crossover_fires_once_per_direction():
    closes = [10, 10, 10, 10, 12, 14, 16, 18, 16, 12, 8, 4, 2]
    bars = make_bars(closes)
    events = MACrossoverStrategy().evaluate("2330", bars, {"fast": 2, "slow": 4})

    buys = [e for e in events if e.direction == Direction.BUY]
    sells = [e for e in events if e.direction == Direction.SELL]
    assert len(buys) == 1, "flat-to-uptrend should fire exactly one golden cross"
    assert len(sells) == 1, "uptrend-to-downtrend should fire exactly one death cross"
    assert buys[0].ts < sells[0].ts


def test_rsi_fires_buy_then_sell_on_trend_reversal():
    # oscillates near neutral first (RSI ~33-66, not already extreme), then a decline pushes
    # RSI below 30 once, then a climb pushes it above 70 once.
    closes = [50, 51, 50, 51, 50, 51, 50, 49, 47, 44, 40, 35, 40, 48, 58, 70, 82]
    bars = make_bars(closes)
    events = RSIStrategy().evaluate("2330", bars, {"period": 3, "oversold": 30, "overbought": 70})

    buys = [e for e in events if e.direction == Direction.BUY]
    sells = [e for e in events if e.direction == Direction.SELL]
    assert len(buys) == 1, "RSI should cross below 30 exactly once, not re-fire while it stays low"
    assert len(sells) == 1, "RSI should cross above 70 exactly once"
    assert buys[0].ts < sells[0].ts


def test_macd_fires_bullish_then_bearish_on_trend_reversal():
    uptrend = list(range(1, 20))
    downtrend = list(range(20, 1, -1))
    bars = make_bars(uptrend + downtrend)
    events = MACDStrategy().evaluate("2330", bars, {"fast": 3, "slow": 6, "signal": 3})

    buys = [e for e in events if e.direction == Direction.BUY]
    sells = [e for e in events if e.direction == Direction.SELL]
    assert len(buys) >= 1
    assert len(sells) >= 1
    assert buys[0].ts < sells[-1].ts


def test_bollinger_fires_on_spike_above_and_plunge_below():
    # a rolling window always partly absorbs its own outlier into mean/std, so a spike needs a
    # long, stable baseline behind it to still clear the band it helped compute -- and the edge
    # check needs the *previous* bar's band to already be valid (past the period-20 warmup).
    closes = [10] * 25 + [100] + [10] * 5 + [-80] + [10] * 3
    bars = make_bars(closes)
    events = BollingerStrategy().evaluate("2330", bars, {"period": 20, "num_std": 2})

    sells = [e for e in events if e.direction == Direction.SELL]
    buys = [e for e in events if e.direction == Direction.BUY]
    assert len(sells) >= 1, "spike above upper band should fire a sell (mean-reversion) signal"
    assert len(buys) >= 1, "plunge below lower band should fire a buy signal"


def test_volume_anomaly_direction_follows_price_move():
    volumes = [100] * 6 + [500] + [100] * 6 + [500]
    closes = [50, 50, 50, 50, 50, 50, 60] + [60, 60, 60, 60, 60, 60, 50]
    bars = make_bars(closes, volumes=volumes)
    events = VolumeAnomalyStrategy().evaluate("2330", bars, {"avg_period": 5, "multiplier": 2})

    buys = [e for e in events if e.direction == Direction.BUY]
    sells = [e for e in events if e.direction == Direction.SELL]
    assert len(buys) == 1, "volume spike on an up day should be a buy signal"
    assert len(sells) == 1, "volume spike on a down day should be a sell signal"


def test_price_alert_fires_on_cross_up_and_cross_down():
    closes = [90, 95, 99, 105, 110, 105, 99, 95, 90]
    bars = make_bars(closes)
    events = PriceAlertStrategy().evaluate("2330", bars, {"target_price": 100})

    buys = [e for e in events if e.direction == Direction.BUY]
    sells = [e for e in events if e.direction == Direction.SELL]
    assert len(buys) == 1, "crossing above the target price fires exactly one buy alert"
    assert len(sells) == 1, "crossing back below fires exactly one sell alert"


def test_price_alert_returns_nothing_without_target():
    bars = make_bars([90, 95, 105])
    assert PriceAlertStrategy().evaluate("2330", bars, {}) == []


def test_ma_alignment_buy_once_and_sell_per_broken_ma():
    # below all MAs, rises above all three (single buy), then falls, breaking each MA in turn
    closes = [5, 5, 5, 5, 5] + [10, 12, 14, 16] + [8, 6, 4, 2]
    bars = make_bars(closes)
    events = MAAlignmentStrategy().evaluate("2330", bars, {"fast": 2, "mid": 3, "slow": 4})

    buys = [e for e in events if e.direction == Direction.BUY]
    sells = [e for e in events if e.direction == Direction.SELL]
    assert len(buys) == 1, "the AND-condition of being above all 3 MAs should be a single edge event"
    assert len(sells) == 3, "each of the 3 MAs being broken should fire its own independent sell event"
    assert {e.detail for e in sells} == {"跌破2日線", "跌破3日線", "跌破4日線"}


def test_kd_fires_golden_in_oversold_then_death_in_overbought():
    # a sine wave naturally cycles K/D through oversold and overbought zones with real crossings
    closes = [100 + 30 * math.sin(i / 6) for i in range(60)]
    bars = make_bars(closes)
    events = KDStrategy().evaluate("2330", bars, {"rsv_period": 9, "k_smooth": 3, "d_smooth": 3})

    buys = [e for e in events if e.direction == Direction.BUY]
    sells = [e for e in events if e.direction == Direction.SELL]
    assert len(buys) == 1, "golden cross only counts while K and D are both under the oversold threshold"
    assert len(sells) == 1, "death cross only counts while K and D are both over the overbought threshold"
    assert buys[0].ts < sells[0].ts


def test_kd_ignores_crossings_outside_the_extreme_zones():
    # a small wiggle around the midline crosses K/D repeatedly but never enters <20 or >80
    closes = [100 + 3 * math.sin(i / 2) for i in range(40)]
    bars = make_bars(closes)
    events = KDStrategy().evaluate("2330", bars, {"rsv_period": 9, "k_smooth": 3, "d_smooth": 3})
    assert events == []


def test_institutional_streak_fires_once_when_threshold_first_reached():
    closes = [100] * 10
    bars = make_bars(closes)
    bars["foreign_net"] = [100, 100, -50, 200, 200, 200, 200, -10, -10, -10]
    bars["trust_net"] = [0] * 10

    events = InstitutionalStreakStrategy().evaluate("2330", bars, {"threshold_days": 3})

    foreign_buys = [e for e in events if e.detail == "外資連續3日買超"]
    assert len(foreign_buys) == 1, "streak of exactly 3 positive days should fire once, not keep re-firing"
    assert foreign_buys[0].ts == bars.index[5], "index 3,4,5 are the 1st/2nd/3rd positive day of that streak"


def test_institutional_streak_tracks_foreign_and_trust_independently():
    closes = [100] * 6
    bars = make_bars(closes)
    bars["foreign_net"] = [100, 100, 100, 100, 100, 100]  # foreign never breaks its buy streak
    bars["trust_net"] = [-50, -50, -50, 50, 50, 50]  # trust flips from selling to buying

    events = InstitutionalStreakStrategy().evaluate("2330", bars, {"threshold_days": 3})

    assert {(e.detail, e.direction) for e in events} == {
        ("外資連續3日買超", Direction.BUY),
        ("投信連續3日賣超", Direction.SELL),
        ("投信連續3日買超", Direction.BUY),
    }


def test_ma_trend_fires_once_when_price_and_slow_ma_slope_both_confirm():
    # flat around 5 (slow MA flat), then a sustained rise lifts price above both MAs and
    # turns the slow MA's own slope positive -- single edge event, no re-fire while it holds
    closes = [5, 5, 5, 5, 5] + [10, 12, 14, 16, 18, 20]
    bars = make_bars(closes)
    events = MATrendStrategy().evaluate("2330", bars, {"fast": 2, "slow": 4})

    assert len(events) == 1, "the AND-condition should be a single edge event, not one per day it holds"
    assert events[0].direction == Direction.BUY
    assert all(e.direction == Direction.BUY for e in events), "只定義了進場條件，不該出現SELL"


def test_ma_trend_waits_for_slow_ma_slope_even_if_price_already_above_both_mas():
    # a sharp bounce puts price back above both MAs a step before the slow (longer-lookback)
    # MA's own slope actually turns positive -- price position alone isn't enough
    closes = [30, 26, 22, 18, 14, 20, 21, 25]
    bars = make_bars(closes)
    events = MATrendStrategy().evaluate("2330", bars, {"fast": 2, "slow": 4})

    assert len(events) == 1
    assert events[0].ts == bars.index[7], "價格站上均線是在index6，但慢線斜率要到index7才轉正"


def test_institutional_streak_returns_nothing_without_institutional_columns():
    bars = make_bars([100, 101, 102])
    assert InstitutionalStreakStrategy().evaluate("2330", bars, {"threshold_days": 3}) == []


def test_atr_breakout_enters_on_donchian_breakout_and_trails_stop_up_before_exiting():
    # flat first 3 days establish the donchian channel + ATR baseline, then a breakout
    # above the prior 3-day high buys in; price keeps rising (stop ratchets up: 7 -> 8 -> 13)
    # before a sharp drop finally breaches the trailing stop and exits.
    closes = [10, 10, 10, 15, 18, 20, 8]
    highs = [c + 1 for c in closes]
    lows = [c - 1 for c in closes]
    bars = make_bars(closes, highs=highs, lows=lows)

    events = ATRBreakoutStrategy().evaluate(
        "2330", bars, {"donchian_period": 3, "stop_mode": "atr", "atr_period": 2, "atr_multiplier": 2}
    )

    assert len(events) == 2
    buy, sell = events
    assert buy.direction == Direction.BUY
    assert buy.price == 15
    assert sell.direction == Direction.SELL
    assert sell.price == 8
    assert buy.ts < sell.ts


def test_atr_breakout_stays_flat_generates_no_signal():
    closes = [10] * 8
    bars = make_bars(closes, highs=[11] * 8, lows=[9] * 8)
    events = ATRBreakoutStrategy().evaluate(
        "2330", bars, {"donchian_period": 3, "atr_period": 2, "atr_multiplier": 2}
    )
    assert events == []


def test_bullish_divergence_reversal_confirm_waits_for_close_above_ma5_or_prior_high():
    # idx8創5日新低(50)且RSI背離(前段跌勢比較猛，這段比較溫和)，原本訊號當天(idx8)就直接
    # 進場；2026-08-15使用者建議加require_reversal_confirm——不該猜底部，要等到「收盤站上
    # 5日均線」或「收盤價站上前一天最高價(破底翻)」這兩個確認條件其中之一真的出現才進場。
    # idx9收57，站上idx8的最高價(51)，屬於後者，確認後才進場，價格也因此從50變成57。
    closes = [100, 90, 80, 70, 60, 65, 68, 55, 50, 57, 52, 58]
    bars = make_bars(closes, highs=[c + 1 for c in closes], lows=[c - 1 for c in closes])
    params = {"lookback_days": 5, "rsi_period": 3, "rsi_ceiling": 90}

    baseline = BullishDivergenceStrategy().evaluate("2454", bars, params)
    assert baseline[0].direction == Direction.BUY
    assert baseline[0].price == 50

    confirmed = BullishDivergenceStrategy().evaluate("2454", bars, {**params, "require_reversal_confirm": True})
    assert confirmed[0].direction == Direction.BUY
    assert confirmed[0].price == 57
    assert confirmed[0].ts > baseline[0].ts


def test_bullish_divergence_reversal_confirm_keeps_waiting_across_multiple_days():
    # 2026-08-15使用者發現：原本require_reversal_confirm只看訊號隔天一次，隔天沒確認就
    # 永遠放棄——但實測案例顯示真正的反轉常常要等好幾天MACD/KD才轉正，隔天不confirm不
    # 代表這次低點是假的。這裡驗證：idx8創新低(50)後，idx9(45)、idx10(40)持續破底(RSI已經
    # 探底到0，不再滿足背離不會產生新訊號)，直到idx11(55)才真的站上前高——距離idx8已經
    # 3個交易日，reversal_confirm_max_wait_days預設10天內都算數，該進場；但如果把
    # max_wait_days調到2(等不到3天後才出現的確認)，這次訊號就該直接放棄，不進場。
    closes = [100, 90, 80, 70, 60, 65, 68, 55, 50, 45, 40, 55, 60]
    bars = make_bars(closes, highs=[c + 1 for c in closes], lows=[c - 1 for c in closes])
    params = {"lookback_days": 5, "rsi_period": 3, "rsi_ceiling": 90, "require_reversal_confirm": True}

    patient = BullishDivergenceStrategy().evaluate("2454", bars, params)
    assert patient[0].direction == Direction.BUY
    assert patient[0].price == 55

    impatient = BullishDivergenceStrategy().evaluate(
        "2454", bars, {**params, "reversal_confirm_max_wait_days": 2}
    )
    assert impatient == []


def test_bullish_divergence_structural_stop_stays_fixed_at_entry_bar_low():
    # 進場K棒(idx8)最低點49，結構停損固定在49*(1-2%)=48.02，之後價格衝高到70再拉回55
    # (55還在48.02之上)不該出場——如果是pct/atr那種逐日往上墊高的移動停損，70衝高後停損
    # 會墊到59.5，55反而會先觸發出場；這裡刻意驗證結構停損不會這樣往上移動，只有真的
    # 跌破48.02(idx15收47)才出場，因為它保護的是「進場當時的結構是否還成立」，不是拿來
    # 鎖定後續獲利用的移動停損。
    closes = [100, 90, 80, 70, 60, 65, 68, 55, 50, 57, 52, 58, 65, 70, 55, 47]
    bars = make_bars(closes, highs=[c + 1 for c in closes], lows=[c - 1 for c in closes])
    params = {"lookback_days": 5, "rsi_period": 3, "rsi_ceiling": 90, "stop_mode": "structural"}

    events = BullishDivergenceStrategy().evaluate("2454", bars, params)

    assert len(events) == 2
    buy, sell = events
    assert buy.direction == Direction.BUY and buy.price == 50
    assert sell.direction == Direction.SELL and sell.price == 47


def test_chip_momentum_enters_on_foreign_buy_streak_and_exits_on_atr_stop():
    # 前5天10/9交錯震盪(RSI維持中性，不會被「未超買」濾網擋掉)，外資在idx2-4連續3天買超
    # (streak在idx4達到3天門檻)觸發進場；之後價格急漲又急跌，ATR停損線跟著往上拉再被跌破出場。
    closes = [10, 9, 10, 9, 10, 15, 18, 20, 8]
    highs = [c + 1 for c in closes]
    lows = [c - 1 for c in closes]
    foreign_net = [0, 0, 5, 5, 5, 0, 0, 0, 0]
    bars = make_bars(closes, highs=highs, lows=lows)
    bars["foreign_net"] = foreign_net

    events = ChipMomentumStrategy().evaluate(
        "2330",
        bars,
        {"chip_streak_days": 3, "rsi_period": 2, "rsi_overbought": 70, "stop_mode": "atr", "atr_period": 2, "atr_multiplier": 2},
    )

    assert len(events) == 2
    buy, sell = events
    assert buy.direction == Direction.BUY
    assert buy.price == 10
    assert buy.ts == bars.index[4]
    assert sell.direction == Direction.SELL
    assert sell.price == 8
    assert sell.ts == bars.index[8]


def test_chip_momentum_returns_nothing_without_institutional_columns():
    bars = make_bars([10, 11, 12])
    assert ChipMomentumStrategy().evaluate("2330", bars, {}) == []


def test_trust_momentum_enters_on_flexible_buy_window_and_exits_on_atr_stop():
    # 2026-08-08主訊號條件改成「近5日內至少3天買超、且5日淨額加總為正」(不要求連續)，
    # 用回測驗證過比原本的「連續3天」表現更好才採用。這組trust_net在idx2-4買超、idx0-1
    # 沒買超：idx4時「近5日(idx0-4)」有3天買超(idx2,3,4)、淨額加總15>0，條件第一次成立
    # (idx3時只有2天買超，還不到3天)，所以idx4是第一次進場。
    closes = [10, 9, 10, 9, 10, 15, 18, 20, 8]
    highs = [c + 1 for c in closes]
    lows = [c - 1 for c in closes]
    trust_net = [0, 0, 5, 5, 5, 0, 0, 0, 0]
    bars = make_bars(closes, highs=highs, lows=lows)
    bars["trust_net"] = trust_net

    events = TrustMomentumStrategy().evaluate(
        "2330",
        bars,
        {
            "chip_window_days": 5,
            "chip_min_buy_days": 3,
            "rsi_period": 2,
            "rsi_overbought": 70,
            "stop_mode": "atr",
            "atr_period": 2,
            "atr_multiplier": 2,
        },
    )

    assert len(events) == 2
    buy, sell = events
    assert buy.direction == Direction.BUY
    assert buy.price == 10
    assert buy.ts == bars.index[4]
    assert sell.direction == Direction.SELL
    assert sell.price == 8
    assert sell.ts == bars.index[8]


def test_trust_momentum_returns_nothing_without_institutional_columns():
    bars = make_bars([10, 11, 12])
    assert TrustMomentumStrategy().evaluate("2330", bars, {}) == []


def test_trust_momentum_reenters_immediately_after_stop_out_while_streak_still_active():
    # 2026-08-08改成level-triggered：trust_buy_streak全程維持True(trust_net全部是5，
    # 買超動能一直沒斷過)，進場後急漲又急跌觸發ATR停損出場，但停損那天(idx5)之後的
    # 隔天(idx6)訊號條件依然為True，應該要能立刻重新進場，不用等條件重新False→True
    # 轉一輪——這正是修正前edge-triggered版本會卡住進不了場的情境(long_swing一開始也
    # 踩過同一種bug)。
    closes = [10, 9, 10, 11, 20, 6, 9, 15, 20, 9]
    highs = [c + 1 for c in closes]
    lows = [c - 1 for c in closes]
    trust_net = [5] * len(closes)
    bars = make_bars(closes, highs=highs, lows=lows)
    bars["trust_net"] = trust_net

    events = TrustMomentumStrategy().evaluate(
        "2330",
        bars,
        {
            "chip_window_days": 3,
            "chip_min_buy_days": 2,
            "rsi_period": 2,
            "rsi_overbought": 90,
            "stop_mode": "atr",
            "atr_period": 2,
            "atr_multiplier": 2,
        },
    )

    assert len(events) == 3
    first_buy, sell, second_buy = events
    assert first_buy.direction == Direction.BUY
    assert first_buy.ts == bars.index[2]
    assert sell.direction == Direction.SELL
    assert sell.ts == bars.index[5]
    assert second_buy.direction == Direction.BUY
    assert second_buy.ts == bars.index[6], "停損隔天訊號仍為True，應該立刻重新進場，不用等條件重新觸發一次edge"


def test_long_swing_enters_on_regime_start_and_exits_on_ma_break():
    # 前14天10/11交錯震盪，建立RSI(14)歷史(讓RSI在進場當下維持中性50，不會被超買濾網擋掉)，
    # 不影響進出場判斷(外資淨額全0，籌碼條件不成立，regime即使中途亂跳也進不了場)。
    # 接著5天持平、再連漲3天，3日均線在idx19第一次穿越5日均線(regime啟動)且股價站上3日均線，
    # 同時外資最近2天(idx18-19)累計買超為正，構成首次進場的完整條件。
    # 之後急跌，連續2天收盤跌破3日均線觸發出場(atr_multiplier設100讓ATR停損不會提前介入，
    # 單獨驗證均線出場這條件)。
    closes = [10, 11, 10, 11, 10, 11, 10, 11, 10, 11, 10, 11, 10, 11, 10, 10, 10, 10, 10, 11, 12, 13, 8, 7, 6]
    highs = [c + 1 for c in closes]
    lows = [c - 1 for c in closes]
    foreign_net = [0] * 18 + [5, 5] + [0] * 5
    bars = make_bars(closes, highs=highs, lows=lows)
    bars["foreign_net"] = foreign_net

    events = LongSwingStrategy().evaluate(
        "2330",
        bars,
        {
            "trend_fast": 3,
            "trend_slow": 5,
            "atr_period": 2,
            "atr_multiplier": 100,
            "chip_lookback_days": 2,
            "exit_confirm_days": 2,
            "rsi_overbought": 70,
        },
    )

    assert len(events) == 2
    buy, sell = events
    assert buy.direction == Direction.BUY
    assert buy.price == 11
    assert buy.ts == bars.index[19]
    assert "首次進場" in buy.detail
    assert sell.direction == Direction.SELL
    assert sell.price == 7
    assert sell.ts == bars.index[23]
    assert "連續2天跌破3日均線" in sell.detail


def test_long_swing_returns_nothing_without_institutional_columns():
    bars = make_bars([10, 11, 12])
    assert LongSwingStrategy().evaluate("2330", bars, {}) == []


def test_trend_following_enters_on_ma_alignment_plus_volume_and_exits_on_ma_break():
    # 前4天持平(2/4日均線都還是10，尚未多頭排列)，接著價格連漲3天且量放大，2日均線
    # 站上4日均線且爆量觸發進場；最後急跌，收盤跌破2日均線(13)觸發出場(還沒跌破停損7)。
    closes = [10, 10, 10, 10, 12, 14, 16, 10]
    highs = [c + 1 for c in closes]
    lows = [c - 1 for c in closes]
    volumes = [1000, 1000, 1000, 1000, 3000, 3000, 3000, 1000]
    bars = make_bars(closes, volumes, highs=highs, lows=lows)

    events = TrendFollowingStrategy().evaluate(
        "2330", bars, {"fast": 2, "slow": 4, "volume_avg_period": 2, "atr_period": 2, "atr_multiplier": 2}
    )

    assert len(events) == 2
    buy, sell = events
    assert buy.direction == Direction.BUY
    assert buy.price == 12
    assert sell.direction == Direction.SELL
    assert sell.price == 10
    assert "跌破2日均線" in sell.detail
    assert buy.ts < sell.ts


def test_trend_following_require_up_day_blocks_entry_on_down_day():
    # 前5天持平建立均線基準，接著漲兩天(20/22)但量能還沒滿足門檻，第8天(21.5)雖然收盤
    # 比前一天(22)還低(下跌)，但均線排列/量能條件剛好在這天才首次成立(edge)——沒有
    # require_up_day時會照樣進場，加上require_up_day=True後應該完全不進場。
    closes = [10, 10, 10, 10, 10, 20, 22, 21.5, 10]
    volumes = [1000, 1000, 1000, 1000, 1000, 1000, 1000, 3000, 1000]
    bars = make_bars(closes, volumes)
    params = {"fast": 3, "slow": 5, "volume_avg_period": 3, "atr_period": 2, "atr_multiplier": 2}

    events = TrendFollowingStrategy().evaluate("2330", bars, params)
    assert len(events) == 2
    assert events[0].direction == Direction.BUY

    events_filtered = TrendFollowingStrategy().evaluate("2330", bars, {**params, "require_up_day": True})
    assert events_filtered == []


def test_trend_following_stays_flat_generates_no_signal():
    closes = [10] * 8
    bars = make_bars(closes, highs=[11] * 8, lows=[9] * 8)
    events = TrendFollowingStrategy().evaluate(
        "2330", bars, {"fast": 2, "slow": 4, "volume_avg_period": 2, "atr_period": 2, "atr_multiplier": 2}
    )
    assert events == []


def test_rsi_mean_reversion_enters_on_oversold_bounce_and_exits_on_reverting_above_ma():
    # 前4天持平建立均線/布林基準，接著急跌到RSI(2)<10且跌破布林下軌觸發進場，之後反彈
    # 收盤站回4日均線觸發出場(用+-3的高低點確保近2日最低/ATR停損都還沒被跌破，單獨驗證
    # 均值回歸出場這條件)。
    closes = [20, 20, 20, 20, 18, 15, 12, 16, 20, 22]
    highs = [c + 3 for c in closes]
    lows = [c - 3 for c in closes]
    bars = make_bars(closes, highs=highs, lows=lows)

    events = RSIMeanReversionStrategy().evaluate(
        "2330",
        bars,
        {
            "rsi_period": 2,
            "rsi_oversold": 10,
            "rsi_overbought": 70,
            "bollinger_period": 4,
            "bollinger_num_std": 1,
            "ma_period": 4,
            "low_lookback_days": 2,
            "atr_period": 2,
            "atr_multiplier": 2,
        },
    )

    assert len(events) == 2
    buy, sell = events
    assert buy.direction == Direction.BUY
    assert buy.price == 18
    assert sell.direction == Direction.SELL
    assert sell.price == 16
    assert "站回4日均線" in sell.detail
    assert buy.ts < sell.ts


def test_rsi_mean_reversion_stays_flat_generates_no_signal():
    closes = [20] * 8
    bars = make_bars(closes, highs=[23] * 8, lows=[17] * 8)
    events = RSIMeanReversionStrategy().evaluate("2330", bars, {"rsi_period": 2, "bollinger_period": 4})
    assert events == []


def test_breakout_enters_on_donchian_high_plus_volume_and_exits_on_donchian_low():
    # 前3天持平建立唐奇安通道基準，第4天爆量創3日新高觸發進場；後面急漲又急跌，
    # 最後跌破前3日最低(14)出場(還沒跌破停損7)。
    closes = [10, 10, 10, 15, 18, 20, 8]
    highs = [c + 1 for c in closes]
    lows = [c - 1 for c in closes]
    volumes = [1000, 1000, 1000, 3000, 1000, 1000, 1000]
    bars = make_bars(closes, volumes, highs=highs, lows=lows)

    events = BreakoutStrategy().evaluate(
        "2330",
        bars,
        {"high_lookback_days": 3, "low_lookback_days": 3, "volume_avg_period": 3, "volume_multiplier": 1.5, "atr_period": 2, "atr_multiplier": 2},
    )

    assert len(events) == 2
    buy, sell = events
    assert buy.direction == Direction.BUY
    assert buy.price == 15
    assert sell.direction == Direction.SELL
    assert sell.price == 8
    assert "跌破前3日最低" in sell.detail
    assert buy.ts < sell.ts


def test_breakout_stays_flat_generates_no_signal():
    closes = [10] * 8
    bars = make_bars(closes, highs=[11] * 8, lows=[9] * 8)
    events = BreakoutStrategy().evaluate(
        "2330", bars, {"high_lookback_days": 3, "low_lookback_days": 3, "volume_avg_period": 3, "volume_multiplier": 1.5}
    )
    assert events == []


SCALEOUT_PARAMS = {
    "fast": 3,
    "mid": 5,
    "slow": 7,
    "chip_lookback_days": 5,
    "high_lookback_days": 5,
    "volume_avg_period": 3,
    "stop_mode": "ma_scaleout",  # 2026-08-15後預設改成單一15%停損全出，這批測試專門驗證
    # 原本的均線分批出場行為，要明確指定，不能依賴預設值。
}


def test_golden_cross_enters_on_full_score_then_exits_in_two_stages_on_separate_days():
    # 前7天持平建立均線/唐奇安通道基準，第8天5個打分條件全部到齊(MA3>MA7、站上MA7、
    # 近5日籌碼淨買超、突破前5日新高、量能放大)，滿分8分遠超過門檻5分觸發進場；之後
    # 價格衝高反轉緩跌：先放量跌破3日均線賣一半，隔一天才跌破5日均線賣掉剩餘一半。
    closes = [10, 10, 10, 10, 10, 10, 10, 12, 14, 16, 18, 20, 18, 16, 14, 12, 10, 8]
    volumes = [1000] * 7 + [3000, 1000, 1000, 1000, 1000, 3000, 1000, 1000, 1000, 1000, 1000]
    bars = make_bars(closes, volumes)
    bars["foreign_net"] = [0, 0, 0, 0, 50, 50, 50] + [0] * 11
    bars["trust_net"] = [0] * len(closes)

    events = GoldenCrossStrategy().evaluate("2330", bars, SCALEOUT_PARAMS)

    assert len(events) == 3
    buy, sell_half, sell_rest = events
    assert buy.direction == Direction.BUY
    assert buy.price == 12
    assert "打分8分" in buy.detail
    assert sell_half.direction == Direction.SELL
    assert sell_half.price == 18
    assert "跌破3日均線且量能放大" in sell_half.detail
    assert "賣出一半" in sell_half.detail
    assert sell_rest.direction == Direction.SELL
    assert sell_rest.price == 16
    assert "跌破5日均線" in sell_rest.detail
    assert "賣出剩餘一半" in sell_rest.detail
    assert buy.ts < sell_half.ts < sell_rest.ts


def test_golden_cross_enters_on_partial_score_reaching_threshold():
    # 沒有爆量、也沒有創新高(highs設得很高讓突破永遠不成立)，但MA3>MA7(+2)+站上MA7(+1)+
    # 籌碼買超(+2)=5分剛好達標，證明打分制不需要5個條件同時到齊，跟舊版4條件AND邏輯不同。
    closes = [10, 10, 10, 10, 10, 10, 10, 12, 14, 16, 18, 20, 18, 16, 14, 12, 10, 8]
    volumes = [1000] * len(closes)
    bars = make_bars(closes, volumes, highs=[50] * len(closes))
    bars["foreign_net"] = [0, 0, 0, 0, 50, 50, 50] + [0] * 11
    bars["trust_net"] = [0] * len(closes)

    events = GoldenCrossStrategy().evaluate("2330", bars, SCALEOUT_PARAMS)

    buys = [e for e in events if e.direction == Direction.BUY]
    assert len(buys) == 1
    assert buys[0].price == 12
    assert "打分5分" in buys[0].detail
    assert "量增" not in buys[0].detail
    assert "突破" not in buys[0].detail


def test_golden_cross_blocked_when_score_below_threshold():
    # 同上但完全沒有籌碼支撐，只剩MA3>MA7(+2)+站上MA7(+1)=3分，沒到5分門檻，不該進場。
    closes = [10, 10, 10, 10, 10, 10, 10, 12, 14, 16, 18, 20, 18, 16, 14, 12, 10, 8]
    bars = make_bars(closes, [1000] * len(closes), highs=[50] * len(closes))
    bars["foreign_net"] = [0] * len(closes)
    bars["trust_net"] = [0] * len(closes)

    events = GoldenCrossStrategy().evaluate("2330", bars, SCALEOUT_PARAMS)
    assert events == []


def test_golden_cross_sells_both_halves_same_day_on_gap_down():
    # 進場後價格直接跳空崩跌，同一天就跌破3日線跟5日線兩條均線，兩次出場事件應該同一天觸發。
    closes = [10, 10, 10, 10, 10, 10, 10, 12, 14, 16, 18, 20, 2]
    volumes = [1000] * 7 + [3000, 1000, 1000, 1000, 1000, 3000]
    bars = make_bars(closes, volumes)
    bars["foreign_net"] = [0, 0, 0, 0, 50, 50, 50] + [0] * 6
    bars["trust_net"] = [0] * len(closes)

    events = GoldenCrossStrategy().evaluate("2330", bars, SCALEOUT_PARAMS)

    assert len(events) == 3
    sells = [e for e in events if e.direction == Direction.SELL]
    assert len(sells) == 2
    assert sells[0].ts == sells[1].ts == bars.index[-1]
    assert sells[0].price == sells[1].price == 2
    assert "賣出剩餘一半" in sells[1].detail


def test_golden_cross_reenters_next_bar_after_full_exit_while_score_still_qualifies():
    # 2026-08-17程式碼review發現的bug，跟trust_momentum/long_swing踩過的同一種問題：改成
    # level-triggered之前，進場條件是edge-triggered(entry_state從False變True的第一天才
    # 觸發)。這裡用score_threshold=3把門檻降低，讓「MA3>MA7(+2)+RSI未超買(+1)」這兩項
    # 從第一次進場(idx7)之後就一路維持>=3分沒有掉下來過，即使idx12出現一次量能確認的
    # 真跌破觸發分批出場全部賣光——entry_state在idx7~idx13全程都是True(見下方數值
    # 驗證)，代表舊版edge-triggered邏輯的entry_edge會在這整段期間全部是False(因為
    # prev_entry_state也一直是True)，出場後永遠不會重新進場，卡死在旁邊。
    #
    # 2026-08-17使用者後來又發現：一開始的修法是用position==0(而不是position_before==0)
    # 判斷能不能進場，導致idx12「今天才把剩餘半倉出清完畢」同一天又重新達標，會在同一天
    # 既賣又買，訊息看起來自相矛盾——使用者認為這不合理，不應該有同一天同一策略又買又賣
    # 的情況。改成用position_before(這根bar開盤前的部位狀態)判斷後，重新進場延後到隔天
    # (idx13)，跟trust_momentum的atr模式/long_swing等策略用elif達到的效果一致：出場後
    # 最快隔天條件還成立就能重新進場，不會卡死，但也不會同一天又賣又買。
    closes = [10, 10, 10, 10, 10, 10, 10, 12, 14, 16, 18, 20, 16, 19, 21]
    volumes = [1000] * 7 + [3000, 1000, 1000, 1000, 1000, 3000, 1000, 1000]
    bars = make_bars(closes, volumes, highs=[c + 1 for c in closes], lows=[c - 1 for c in closes])
    params = {**SCALEOUT_PARAMS, "score_threshold": 3}

    events = GoldenCrossStrategy().evaluate("2330", bars, params)

    buys = [e for e in events if e.direction == Direction.BUY]
    sells = [e for e in events if e.direction == Direction.SELL]
    assert len(sells) == 2, "idx12量能確認跌破3日線+同時跌破5日線，分批出場兩階段應該同一天出清"
    assert len(buys) == 2, "出場後score從未跌破門檻，應該最快隔天就重新進場，不用等條件重新False→True轉一輪"
    assert buys[0].ts == bars.index[7]
    assert sells[-1].ts == bars.index[12], "兩階段出場應該同一天(idx12)出清完畢"
    assert buys[1].ts == bars.index[13], "第二次進場應該是完全出清的隔天，不是同一天——同一天又賣又買會讓通知看起來自相矛盾"


def test_golden_cross_returns_nothing_without_institutional_columns():
    # 沒有籌碼欄位時chip_backed整段是False，缺了+2分；把突破也擋掉(highs設高)的話剩下
    # MA3>MA7(+2)+站上MA7(+1)+量增(+1)=4分不到5分門檻，不該進場。
    closes = [10, 10, 10, 10, 10, 10, 10, 12, 14, 16, 18, 20, 18, 16, 14, 12, 10, 8]
    volumes = [1000] * 7 + [3000, 1000, 1000, 1000, 1000, 3000, 1000, 1000, 1000, 1000, 1000]
    bars = make_bars(closes, volumes, highs=[50] * len(closes))
    events = GoldenCrossStrategy().evaluate("2330", bars, SCALEOUT_PARAMS)
    assert events == []


def test_golden_cross_rsi_filter_blocks_entry_when_overbought():
    # 20天持平後單邊上漲，量能在黃金交叉當天放大：MA3>MA7(+2)+站上MA7(+1)+量增(+1)=4分，
    # 沒有籌碼、也沒有突破(highs設高擋掉)，剛好卡在門檻前一分——這一分要靠RSI濾網補。
    # 這段單邊漲勢的RSI(14)算出來是100(超買)，用預設rsi_overbought=70會被擋住，但如果
    # 把rsi_overbought調高到200(等於這條濾網永遠算過)，同一筆資料就能補上第5分進場——
    # 證明RSI濾網真的在影響進場，不是擺著沒用的參數。
    closes = [10] * 20 + [10.5, 11, 11.5, 12, 12.5, 13, 13.5, 14]
    volumes = [1000] * 20 + [3000] + [1000] * 7
    bars = make_bars(closes, volumes, highs=[50] * len(closes))
    params = dict(SCALEOUT_PARAMS)

    blocked = GoldenCrossStrategy().evaluate("2330", bars, {**params, "rsi_overbought": 70})
    assert blocked == [], "RSI(14)在這段單邊漲勢算出來是100，超買濾網該擋住這筆進場"

    allowed = GoldenCrossStrategy().evaluate("2330", bars, {**params, "rsi_overbought": 200})
    buys = [e for e in allowed if e.direction == Direction.BUY]
    assert len(buys) == 1, "把超買門檻拉高到RSI永遠過關，同一筆資料應該能補上第5分進場"
    assert buys[0].price == 10.5
    assert "RSI未超買" in buys[0].detail


def test_golden_cross_loss_cooldown_blocks_reentry_until_days_elapse():
    # 2026-09-01使用者質疑：3037欣興跌破移動停損出場、隔天股價繼續破底卻又觸發golden_cross
    # 重新買進，覺得不合理——根因是stop_mode="pct"完全沒有冷卻機制，6項打分指標都是短線
    # 落後指標，均線可能還沒跟上股價破底就又重新達標。這裡用score_threshold=3+
    # loss_cooldown_days=2驗證：停損出場(idx12)後，即使分數在idx13/14仍然達標(用
    # loss_cooldown_days=0的對照組確認idx13本來就會立刻重新進場)，也要等滿2天才能在
    # idx15重新進場，不是隔天立刻重新買進。
    closes = [10, 10, 10, 10, 10, 10, 10, 12, 14, 16, 18, 20, 16, 19, 21, 23, 25]
    volumes = [1000] * 7 + [3000, 1000, 1000, 1000, 1000, 3000, 1000, 1000, 1000, 1000]
    bars = make_bars(closes, volumes, highs=[c + 1 for c in closes], lows=[c - 1 for c in closes])
    bars["foreign_net"] = [0, 0, 0, 0, 50, 50, 50] + [0] * 10
    bars["trust_net"] = [0] * len(closes)
    params = {
        "fast": 3, "mid": 5, "slow": 7, "chip_lookback_days": 5, "high_lookback_days": 5,
        "volume_avg_period": 3, "score_threshold": 3, "stop_mode": "pct", "stop_pct": 0.15,
    }

    no_cooldown = GoldenCrossStrategy().evaluate("2330", bars, {**params, "loss_cooldown_days": 0})
    no_cooldown_buys = [e for e in no_cooldown if e.direction == Direction.BUY]
    assert len(no_cooldown_buys) == 2 and no_cooldown_buys[1].ts == bars.index[13], (
        "對照組：沒有冷卻期時，出場隔天分數仍達標就該立刻重新進場"
    )

    events = GoldenCrossStrategy().evaluate("2330", bars, {**params, "loss_cooldown_days": 2})
    buys = [e for e in events if e.direction == Direction.BUY]
    sells = [e for e in events if e.direction == Direction.SELL]
    assert len(sells) == 1 and sells[0].ts == bars.index[12]
    assert len(buys) == 2
    assert buys[0].ts == bars.index[7]
    assert buys[1].ts == bars.index[15], "冷卻2天：idx13、idx14該被擋下，滿2天後idx15才能重新進場"


def test_candlestick_pattern_enters_on_bullish_pattern_and_exits_on_bearish_pattern():
    # 下跌趨勢後接一組刺透線(CDLPIERCING，看漲反轉)在index16觸發BUY，接著一段上漲後
    # 接三根黑烏鴉(CDL3BLACKCROWS，看跌)在index39觸發SELL——兩個型態都先用talib直接
    # 驗證過真的會在這個資料上觸發，不是憑感覺編的K棒。
    opens = [
        100, 100, 99, 98, 97, 96, 95, 94, 93, 92, 91, 90, 89, 88, 87, 86, 78, 84, 86, 88,
        90, 92, 94, 96, 98, 100, 102, 104, 106, 108, 110, 112, 114, 116, 118, 120, 122, 124, 115, 105,
    ]
    closes = [
        100, 99, 98, 97, 96, 95, 94, 93, 92, 91, 90, 89, 88, 87, 86, 80, 84, 86, 88, 90,
        92, 94, 96, 98, 100, 102, 104, 106, 108, 110, 112, 114, 116, 118, 120, 122, 124, 114, 104, 94,
    ]
    highs = [max(o, c) + 0.2 for o, c in zip(opens, closes)]
    lows = [min(o, c) - 0.2 for o, c in zip(opens, closes)]
    bars = make_bars(closes, opens=opens, highs=highs, lows=lows)

    # stop_pct刻意設寬(30%)：三根黑烏鴉本身跌幅就有16%，用現行預設15%移動停損會在
    # 型態走完前就先被停損搶走出場，這裡要驗證的是「型態觸發」這條路徑本身，停損寬度
    # 另外在test_candlestick_pattern_exits_on_stop_loss_when_no_bearish_pattern_fires測。
    events = CandlestickPatternStrategy().evaluate("2330", bars, {"stop_mode": "pct", "stop_pct": 0.30})

    buys = [e for e in events if e.direction == Direction.BUY]
    sells = [e for e in events if e.direction == Direction.SELL]
    assert len(buys) == 1, "刺透線只該在index16觸發一次BUY"
    assert buys[0].price == 84
    assert "刺透線" in buys[0].detail, "通知/detail要顯示中文型態名稱，不是TA-Lib的英文函式名稱"
    assert len(sells) == 1, "三根黑烏鴉觸發一次SELL，不該被停損搶先出場(價格一路上漲，停損沒被觸及)"
    assert sells[0].price == 94
    assert "三烏鴉" in sells[0].detail, "通知/detail要顯示中文型態名稱，不是TA-Lib的英文函式名稱"
    assert buys[0].ts < sells[0].ts


def test_candlestick_pattern_default_patterns_all_have_chinese_labels():
    from stocks.strategies.candlestick_pattern import DEFAULT_BEARISH_PATTERNS, DEFAULT_BULLISH_PATTERNS, PATTERN_LABELS

    missing = set(DEFAULT_BULLISH_PATTERNS + DEFAULT_BEARISH_PATTERNS) - set(PATTERN_LABELS)
    assert missing == set(), f"這些型態還沒補中文標籤，通知會直接顯示TA-Lib英文函式名稱：{missing}"


def test_candlestick_pattern_exits_on_stop_loss_when_no_bearish_pattern_fires():
    # 進場後改成每天小跌1(平滑下跌，經talib驗證過不會觸發任何一種看跌型態)，只能靠
    # 停損出場——驗證看跌型態出場不是唯一出口，不會讓虧損部位死等一個永遠不會出現的訊號。
    opens = [100, 100, 99, 98, 97, 96, 95, 94, 93, 92, 91, 90, 89, 88, 87, 86, 78, 84]
    closes = [100, 99, 98, 97, 96, 95, 94, 93, 92, 91, 90, 89, 88, 87, 86, 80, 84, 86]
    prev = 84
    grind_opens, grind_closes = [], []
    for _ in range(20):
        grind_opens.append(prev)
        prev -= 1
        grind_closes.append(prev)
    opens = opens[:-1] + grind_opens
    closes = closes[:-1] + grind_closes
    highs = [max(o, c) + 0.2 for o, c in zip(opens, closes)]
    lows = [min(o, c) - 0.2 for o, c in zip(opens, closes)]
    bars = make_bars(closes, opens=opens, highs=highs, lows=lows)

    events = CandlestickPatternStrategy().evaluate("2330", bars, {"stop_mode": "pct", "stop_pct": 0.15})

    buys = [e for e in events if e.direction == Direction.BUY]
    sells = [e for e in events if e.direction == Direction.SELL]
    assert len(buys) == 1 and buys[0].price == 84
    assert len(sells) == 1, "平滑下跌不會觸發任何看跌型態，只能靠停損出場"
    assert "停損" in sells[0].detail
    assert sells[0].price < 84 * 0.85, "跌破15%移動停損才該出場"


def test_candlestick_pattern_stays_flat_generates_no_signal():
    closes = [100 + (i % 3) for i in range(30)]  # 窄幅盤整，不該觸發任何看漲/看跌型態
    bars = make_bars(closes)
    events = CandlestickPatternStrategy().evaluate("2330", bars, {})
    assert events == []


def test_every_registered_strategy_has_a_chinese_label():
    # notifier.py的Telegram通知跟dashboard都靠STRATEGY_LABELS把英文鍵值轉成中文，
    # 漏掉一個新策略沒補標籤，畫面/通知就會直接顯示英文鍵值(strategy_label的fallback)
    missing = set(STRATEGY_REGISTRY) - set(STRATEGY_LABELS)
    assert missing == set(), f"這些策略還沒加中文標籤：{missing}"


def test_strategy_label_strips_parenthetical_explanation():
    assert strategy_label("atr_breakout") == "ATR動態通道突破"
    assert strategy_label("unknown_strategy") == "unknown_strategy", "沒有標籤的鍵值原樣顯示，不該爆錯"


def test_strategy_label_translates_scaleout_leg_suffix():
    # watchlist_view.py的分批出場策略會組出"bullish_divergence(半倉)"這種字串，
    # 要能正確翻成"背離抄底(半倉)"，不是掉回英文鍵值
    assert strategy_label("bullish_divergence(半倉)") == "背離抄底(半倉)"
    assert strategy_label("capitulation_reversal(剩餘半倉)") == "爆量急殺止穩(剩餘半倉)"


# ---- 均線破位停損(ma_break_stop)：atr_breakout/chip_momentum/trust_momentum/candlestick_pattern ----


def test_atr_breakout_ma_break_stop_exits_before_percent_stop_when_enabled():
    # 突破後一路上漲到20，再回落：收盤17跌破3日均線(18.67)就出場，但距離高點20只跌15%，
    # 還遠遠沒碰到50%移動停損——不開ma_break_stop的話整段都不會有出場訊號。
    closes = [10, 10, 10, 10, 10, 15, 18, 20, 19, 17, 14, 12]
    bars = make_bars(closes, highs=[c + 1 for c in closes], lows=[c - 1 for c in closes])
    base = {"donchian_period": 3, "stop_mode": "pct", "stop_pct": 0.5}

    off = ATRBreakoutStrategy().evaluate("2330", bars, base)
    on = ATRBreakoutStrategy().evaluate("2330", bars, {**base, "ma_break_stop": True, "ma_break_period": 3})

    assert [e.direction for e in off] == [Direction.BUY], "沒開ma_break_stop時，50%停損沒被碰到，不該有出場"
    assert [e.direction for e in on] == [Direction.BUY, Direction.SELL]
    assert on[1].price == 17
    assert "均線破位" in on[1].detail


def test_chip_momentum_ma_break_stop_waits_until_price_has_closed_above_the_ma_then_sells_everything():
    # 外資連3天買超在價格還在下跌、收盤低於3日均線時進場——進場當下就已經「在均線下方」，
    # 不能因此隔天就被均線破位停損洗掉(站上均線後才啟動)。價格先跌2根、再反彈站上均線，
    # 最後回落跌破3日均線才出場：從全倉直接出清，同一天兩筆賣出。
    closes = [20, 19, 18, 17, 16, 15, 14, 13, 12, 13, 15, 17, 19, 21, 20, 18, 16, 14]
    bars = make_bars(closes)
    bars["foreign_net"] = [0, 0, 0, 0, 0, 100, 100, 100] + [0] * 10
    bars["trust_net"] = [0] * len(closes)
    params = {
        "entry_mode": "streak", "chip_streak_days": 3, "rsi_period": 3, "stop_mode": "volume_alert_scaleout",
        "stop_pct": 0.6, "alert_ma_period": 3, "alert_volume_avg_period": 3, "alert_volume_multiplier": 100,
    }

    off = ChipMomentumStrategy().evaluate("2330", bars, params)
    on = ChipMomentumStrategy().evaluate("2330", bars, {**params, "ma_break_stop": True, "ma_break_period": 3})

    assert [e.direction for e in off] == [Direction.BUY], "沒開的話，60%停損跟爆量警示都沒觸發，不該有出場"
    assert on[0].direction == Direction.BUY and on[0].ts == bars.index[7] and on[0].price == 13
    sells = on[1:]
    assert len(sells) == 2, "全倉遇到均線破位要把兩半一起出清(兩筆賣出，配對scaleout交易用)"
    assert sells[0].ts == sells[1].ts == bars.index[15], "要等站上均線後(index9起)再跌破才出場，不是進場隔天就被洗掉"
    assert sells[0].price == sells[1].price == 18
    assert "全部出場" in sells[0].detail
    assert "賣出剩餘一半" in sells[1].detail


def test_trust_momentum_ma_break_stop_sells_both_halves_on_the_same_day():
    closes = [10, 10, 10, 10, 10, 11, 12, 13, 14, 15, 16, 17, 18, 17, 15, 13, 11]
    bars = make_bars(closes)
    bars["trust_net"] = [0, 0, 0, 0, 0, 50, 50, 50] + [0] * 9
    bars["foreign_net"] = [0] * len(closes)
    params = {
        "entry_mode": "window10_3", "cum_window_days": 3, "recent_window_days": 3, "recent_min_buy_days": 2,
        "rsi_period": 3, "rsi_overbought": 101, "stop_mode": "volume_alert_scaleout", "stop_pct": 0.6,
        "alert_ma_period": 3, "alert_volume_avg_period": 3, "alert_volume_multiplier": 100,
    }

    off = TrustMomentumStrategy().evaluate("2330", bars, params)
    on = TrustMomentumStrategy().evaluate("2330", bars, {**params, "ma_break_stop": True, "ma_break_period": 5})

    assert [e.direction for e in off] == [Direction.BUY]
    assert [e.direction for e in on] == [Direction.BUY, Direction.SELL, Direction.SELL]
    assert on[1].ts == on[2].ts == bars.index[14]
    assert on[1].price == on[2].price == 15
    assert "均線破位" in on[1].detail and "均線破位" in on[2].detail


def test_candlestick_pattern_ma_break_stop_exits_before_the_bearish_pattern_shows_up():
    # 同test_candlestick_pattern_enters_on_bullish_pattern_and_exits_on_bearish_pattern的K棒：
    # 原本要等三根黑烏鴉(index39，收94)才出場；開了均線破位後，價格從高點124開始回落、
    # 在index37(收114)就跌破5日均線出場，比型態早兩根K棒。進場(index16，收84)當下在5日均線
    # 下方，但隔天就反彈站上均線，之後一路上漲，沒有被進場瞬間的「在均線下方」洗掉。
    opens = [
        100, 100, 99, 98, 97, 96, 95, 94, 93, 92, 91, 90, 89, 88, 87, 86, 78, 84, 86, 88,
        90, 92, 94, 96, 98, 100, 102, 104, 106, 108, 110, 112, 114, 116, 118, 120, 122, 124, 115, 105,
    ]
    closes = [
        100, 99, 98, 97, 96, 95, 94, 93, 92, 91, 90, 89, 88, 87, 86, 80, 84, 86, 88, 90,
        92, 94, 96, 98, 100, 102, 104, 106, 108, 110, 112, 114, 116, 118, 120, 122, 124, 114, 104, 94,
    ]
    highs = [max(o, c) + 0.2 for o, c in zip(opens, closes)]
    lows = [min(o, c) - 0.2 for o, c in zip(opens, closes)]
    bars = make_bars(closes, opens=opens, highs=highs, lows=lows)
    params = {"stop_mode": "pct", "stop_pct": 0.30, "ma_break_stop": True, "ma_break_period": 5}

    events = CandlestickPatternStrategy().evaluate("2330", bars, params)

    assert [e.direction for e in events] == [Direction.BUY, Direction.SELL]
    assert events[0].price == 84
    assert events[1].price == 114
    assert events[1].ts == bars.index[37]
    assert "均線破位" in events[1].detail
