"""盤中即時5分K訊號監控主迴圈。平日08:55由Windows排程任務(TWStocks-RunLive)自動啟動，
也可以手動執行/Ctrl+C停止。連線走Shioaji模擬模式（報價/K棒是真實市場資料，只有下單/
成交是模擬帳本，這個系統本來就不下單）。策略訊號只在收盤前(CLOSE_CHECK_HHMM)評估並
通知一次，盤中不推播。"""
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from stocks.bar_aggregator import BarAggregator, market_hour_boundaries
from stocks.circuit_breaker import CIRCUIT_BREAKER_EXEMPT_STRATEGIES, is_buy_suppressed, load_active_state
from stocks.config import load_config
from stocks.daily_update import check_and_update
from stocks.db import (
    attach_institutional_flows,
    attach_monthly_revenue_growth,
    bars_to_dataframe,
    connect,
    fetch_all_industry_codes,
    fetch_bars_5min,
    fetch_bars_5min_today,
    fetch_bars_daily,
    fetch_ex_dividend_schedule,
    fetch_institutional_flows,
    find_last_entry_event,
    fetch_monthly_revenue,
    fetch_watchlist,
    get_disabled_strategies,
    init_db,
    insert_bars_5min,
    insert_signal_events,
    set_setting,
)
from stocks.models import Direction, Tier
from stocks.notifier import (
    NOTIFIABLE_STRATEGIES,
    RUN_LIVE_HEARTBEAT_KEY,
    notify_connectivity,
    notify_ex_dividend_today,
    notify_symbol_signals,
    run_with_crash_alert,
)
from stocks.shioaji_client import ShioajiClient
from stocks.signal_engine import evaluate_all
from stocks.strategies import STRATEGY_REGISTRY

# atr_breakout/trend_following/breakout/golden_cross是用「N日」概念設計、只拿
# 日線資料驗證過──直接餵5分K的話「10日均線」其實變成10根5分K(~50分鐘)算出來的均線，
# 跟真正的10日均線是兩個不同的數字(曾經導致通知內容自相矛盾：訊號說「跌破10日均線」，
# 趨勢那行卻說「站上10日線」)。chip_momentum/trust_momentum/long_swing則是需要
# foreign_net/trust_net(三大法人日資料，只有日線join得到)，餵5分K會直接優雅降級回傳
# 空清單。NOTIFIABLE_STRATEGIES因此都用「歷史日線(已接上三大法人資料)+今天累積到
# 目前的partial日K」評估(見build_daily_bars_with_today)，只在CLOSE_CHECK_HHMM那一次
# 評估並通知(盤中不評估、不推播，見該常數說明)。run_batch.py收盤後對觀察清單股票不再
# 重複評估這幾個策略，避免跟收盤前這次通知重複。
DAILY_CONCEPT_STRATEGIES = NOTIFIABLE_STRATEGIES
INTRADAY_STRATEGIES = set(STRATEGY_REGISTRY) - DAILY_CONCEPT_STRATEGIES  # 日線尺度檢查要跳過的集合

# 2026-08-14發現：其他單一指標策略(ma_crossover/rsi/macd/bollinger/volume_anomaly/
# ma_alignment/kd/ma_trend)的期數(5/10/20/60)也是校準給日線用的，一樣被塞進5分K即時
# 迴圈算會失真——「5/10/20日均線」變成「5/10/20根5分K(25/50/100分鐘)均線」，盤中小幅
# 震盪就會頻繁誤觸發(例如多空排列在20分鐘內來回觸發好幾次買賣，看起來莫名其妙)。
# chip_momentum/trust_momentum/long_swing需要foreign_net(只有日線join到三大法人資料)，
# 餵5分K會直接優雅降級回傳空清單，也不該留在這裡跑。5分K即時迴圈只留price_alert：它是
# 「有沒有跨過某個固定價格」，跟granularity無關，任何頻率算都是同一個意思，是唯一真正
# 適合5分K即時評估的策略。其他NOTIFIABLE_STRATEGIES正確的評估路徑是CLOSE_CHECK_HHMM
# 那次日線尺度檢查，純指標訊號(ma_crossover/rsi/macd/...)則是run_batch.py/dashboard
# 分析裡用真正的日K。
INTRADAY_LIVE_STRATEGIES = {"price_alert"}

# 2026-12-16使用者要求：盤中訊號不要再即時推播(partial K棒盤中來回穿越觸發線太雜)，
# 全部NOTIFIABLE_STRATEGIES改成只在這個時間(離收盤剩10分鐘，K棒形狀幾乎定案)評估一次，
# 有新觸發的訊號就通知，一天最多一次。
CLOSE_CHECK_HHMM = "13:20"


def sleep_until(target: datetime) -> None:
    remaining = (target - datetime.now()).total_seconds()
    if remaining > 0:
        time.sleep(remaining)


def build_today_partial_bar(rows) -> dict | None:
    """把今天已經累積的5分K聚合成一根「今天到目前為止」的日K
    (open=今天開盤、high/low=至今最高最低、close=最新價、volume=至今總量)。"""
    if not rows:
        return None
    return {
        "open": rows[0]["open"],
        "high": max(r["high"] for r in rows),
        "low": min(r["low"] for r in rows),
        "close": rows[-1]["close"],
        "volume": sum(r["volume"] for r in rows),
    }


# 2026-09-01發現：2026-08-19那次修法(kbars()優先、tick累加當備援)沒有完全根治問題——
# 遇到當天Shioaji連線大範圍不穩(不是單一次重連，是整天反覆斷線)時，連kbars()查詢本身
# 也頻繁失敗，逼系統整天都在用已知不可靠的tick累加備援。實際案例：3189景碩/6640均華
# 當天tick累加量能分別只有官方真實量能的0.2%/0.17%，導致trend_following的「量能>均量」
# 整天判斷為False、訊號從未生成，收盤後用官方資料重新評估才發現訊號其實成立。
# MIN_TODAY_VOLUME_RATIO：tick累加量能低於「20日均量*今天已經過的交易時間佔比」的
# 這個比例，就視為斷線漏接ticks造成失真，不可信。5%留了20倍安全邊際——正常盤中量能
# 分布本來就不均勻(開盤/收盤量大)，這個門檻只用來抓3189/6640這種500倍量級的離譜異常，
# 不會誤判單純「今天量縮」的正常情況。
MIN_TODAY_VOLUME_RATIO = 0.05


def _expected_volume_so_far(recent_avg_volume: float, now: datetime, open_time="09:00", close_time="13:30") -> float:
    open_hour, open_minute = (int(x) for x in open_time.split(":"))
    close_hour, close_minute = (int(x) for x in close_time.split(":"))
    open_dt = now.replace(hour=open_hour, minute=open_minute, second=0, microsecond=0)
    close_dt = now.replace(hour=close_hour, minute=close_minute, second=0, microsecond=0)
    total_minutes = (close_dt - open_dt).total_seconds() / 60
    elapsed_minutes = max(0.0, min((now - open_dt).total_seconds() / 60, total_minutes))
    return recent_avg_volume * elapsed_minutes / total_minutes


def build_today_bar(client, conn, symbol: str, recent_avg_volume: float | None = None, now: datetime | None = None) -> dict | None:
    """建立「今天到目前為止」的partial日K，成交量優先用Shioaji的kbars()查詢(伺服器端
    算好的官方累計量)，不用我們自己的tick訂閱累加——2026-08-19發現breakout/trend_
    following這類要求「成交量>N倍均量」的策略，只要當天訂閱中途斷線重連過一次(這個
    專案已經記錄過好幾次連線不穩定)，重連空窗期的tick就會漏接，全天累加下來的成交量
    可能只有官方數字的1/300~1/500(3450聯鈞/6187萬潤兩個實際案例)，遠低於門檻，導致
    量能濾網整天不成立、訊號從未生成過，收盤後用官方資料重跑才會發現訊號其實在。
    kbars()查詢失敗/逾時(見shioaji_client.fetch_today_kbars本身的try/except)時，退回
    原本的tick累加partial K，不能讓整支股票的評估直接中斷。

    recent_avg_volume(近20日均量，不含今天)給的話，會對tick累加備援的結果做一次
    合理性檢查(見上面MIN_TODAY_VOLUME_RATIO)——離譜偏低就回傳None(退回只用歷史資料，
    不含今天)，寧可這次評估先跳過，也不要拿失真的量能誤判「量能條件不成立」卡住整天。
    kbars()查詢成功時的官方資料一律信任，不做這個檢查。"""
    kbars = client.fetch_today_kbars([symbol]).get(symbol)
    if kbars:
        return {
            "open": kbars[0].open,
            "high": max(b.high for b in kbars),
            "low": min(b.low for b in kbars),
            "close": kbars[-1].close,
            "volume": sum(b.volume for b in kbars),
        }
    partial = build_today_partial_bar(fetch_bars_5min_today(conn, symbol))
    if partial is None or not recent_avg_volume:
        return partial
    expected = _expected_volume_so_far(recent_avg_volume, now or datetime.now())
    if expected > 0 and partial["volume"] < expected * MIN_TODAY_VOLUME_RATIO:
        return None
    return partial


def todays_cash_dividend(conn, symbol: str, today) -> float:
    """今天如果剛好是這支股票的除息日，回傳現金股利金額，否則回傳0——2026-08-15使用者
    發現：除息當天交易所會把參考價機制性扣掉股利金額(除息參考價=前一天收盤-股利)，
    這不是公司真的下跌，但即時監控用的bars_daily歷史高點/停損線是「除息前」算的，
    今天的即時報價(Shioaji原始報價，不像bars_daily是yfinance還原過的)卻已經反映了
    除息後的價格，兩者基準對不上，會讓停損誤判成跌破。這裡只處理現金股利，股票股利
    (配股)牽涉股數變動，先不處理(範圍縮小，之後真的要做再另外處理)。"""
    today_str = today.isoformat()
    for row in fetch_ex_dividend_schedule(conn, symbol):
        if row["ex_date"] == today_str and row["cash_dividend"]:
            return float(row["cash_dividend"])
    return 0.0


def build_daily_bars_with_today(conn, symbol: str, client) -> pd.DataFrame:
    """給DAILY_CONCEPT_STRATEGIES用的日線序列：歷史日K(已接上三大法人資料，跟
    run_batch.py同樣的接法) + 今天的partial日K。如果run_batch.py已經跑過、bars_daily
    裡已經有今天正式的日K了，就不用補partial的，直接用正式資料。

    今天如果剛好是除息日(見todays_cash_dividend)，「今天」這根K棒的open/high/low/close
    全部加回股利金額，讓它跟歷史資料(除息前)站在同一個價格基準比較，不會被除息造成的
    機制性下跌誤判成真的跌破停損——隔天bars_daily會被_refresh_price_data用yfinance重新
    抓一次，屆時「今天」就會變成正式的還原後歷史資料，不再需要這裡的補償，所以這個
    加回去的動作只需要做在「今天」這一根，不用往回處理更早的資料。"""
    history = bars_to_dataframe(fetch_bars_daily(conn, symbol), ts_field="date")
    history = attach_institutional_flows(history, fetch_institutional_flows(conn, symbol))
    history = attach_monthly_revenue_growth(history, [dict(r) for r in fetch_monthly_revenue(conn, symbol)])

    today = datetime.now().date()
    dividend_addback = todays_cash_dividend(conn, symbol, today)

    if not history.empty and history.index[-1].date() >= today:
        if dividend_addback:
            history = history.copy()
            today_mask = history.index.date == today
            for col in ("open", "high", "low", "close"):
                history.loc[today_mask, col] += dividend_addback
        return history

    recent_avg_volume = history["volume"].tail(20).mean() if not history.empty else None
    today_bar = build_today_bar(client, conn, symbol, recent_avg_volume)
    if today_bar is None:
        return history
    if dividend_addback:
        today_bar = {
            **today_bar,
            **{col: today_bar[col] + dividend_addback for col in ("open", "high", "low", "close")},
        }
    today_row = pd.DataFrame([today_bar], index=[pd.Timestamp(today)])
    return pd.concat([history, today_row])


def main():
    config = load_config()
    init_db(config.db_path)

    # 08:55排程啟動時不一定有人剛好開過dashboard，除權息預告表(跟股價/籌碼一樣)可能是
    # 好幾天前的舊資料——這裡主動跑一次check_and_update確保今天要用的除權息清單是新的，
    # 不依賴使用者剛好開過dashboard才會更新。
    check_and_update(config)

    with connect(config.db_path) as conn:
        watchlist_rows = fetch_watchlist(conn)
        today_str = datetime.now().date().isoformat()
        ex_dividend_today = []
        for row in watchlist_rows:
            for sched in fetch_ex_dividend_schedule(conn, row["code"]):
                if sched["ex_date"] == today_str:
                    ex_dividend_today.append({**dict(sched), "name": row["name"]})
        # 產業代碼/斷路器開關狀態一整個盤中時段內不會變(industry_code只在新增股票時變，
        # 斷路器狀態只有run_batch.py收盤後才會更新)，這裡讀一次存在記憶體裡整場重複用，
        # 不用每個5分K tick、每支股票都重新查一次DB。
        industry_codes = fetch_all_industry_codes(conn)
        circuit_breaker_state = load_active_state(conn)
    watchlist = [row["code"] for row in watchlist_rows]
    symbol_names = {row["code"]: row["name"] for row in watchlist_rows}
    if not watchlist:
        print("觀察清單是空的，先在dashboard新增股票")
        return
    print(f"觀察清單: {watchlist}")

    if ex_dividend_today:
        notify_ex_dividend_today(config, ex_dividend_today)
        print(f"今日除權息 {len(ex_dividend_today)} 檔，已發送提醒")

    client = ShioajiClient(config)
    client.connect()
    print("Shioaji連線成功（模擬模式）")

    aggregator = BarAggregator()
    client.subscribe_ticks(watchlist, aggregator.on_tick)
    print(f"已訂閱 {len(watchlist)} 檔即時報價")

    was_connected = True
    for bucket_end in market_hour_boundaries(datetime.now().date()):
        if bucket_end < datetime.now():
            continue  # 程式是盤中才啟動的，跳過已經過去的邊界
        sleep_until(bucket_end)

        # 2026-08-17新增：不管這次iteration連線正不正常都先寫心跳——只要主迴圈還在跑就
        # 代表process本身沒有被中止/卡死(跟下面Shioaji連線狀態是兩件獨立的事，連線斷線
        # 已經有notify_connectivity處理)，scripts/check_run_live_heartbeat.py靠這個判斷
        # process整支是不是已經停止。
        with connect(config.db_path) as conn:
            set_setting(conn, RUN_LIVE_HEARTBEAT_KEY, datetime.now().isoformat())

        connected = client.ensure_connected()
        if not connected:
            if was_connected:
                notify_connectivity(config, "lost", "Shioaji無回應，正在自動重試")
            was_connected = False
            continue
        if not was_connected:
            notify_connectivity(config, "restored")
        was_connected = True

        new_bars = aggregator.flush_bucket(bucket_end)
        for symbol, bar in new_bars.items():
            with connect(config.db_path) as conn:
                insert_bars_5min(conn, [bar])
                bars = bars_to_dataframe(fetch_bars_5min(conn, symbol, limit=200), ts_field="ts")
                skip = (set(STRATEGY_REGISTRY) - INTRADAY_LIVE_STRATEGIES) | set(get_disabled_strategies(conn, symbol))
                events = evaluate_all(symbol, bars, config.strategy_params, tier=Tier.REALTIME, skip_strategies=skip)
                new_events = insert_signal_events(conn, events)
            if new_events:
                with connect(config.db_path) as conn:
                    daily_bars = bars_to_dataframe(fetch_bars_daily(conn, symbol), ts_field="date")
                    ex_dividend_dates = {r["ex_date"] for r in fetch_ex_dividend_schedule(conn, symbol)}
                notify_symbol_signals(config, symbol, symbol_names.get(symbol, ""), new_events, daily_bars, ex_dividend_dates)
                print(f"  {symbol} {bucket_end.strftime('%H:%M')} 觸發 {len(new_events)} 個訊號")

        if bucket_end.strftime("%H:%M") != CLOSE_CHECK_HHMM:
            continue

        # NOTIFIABLE_STRATEGIES(日線尺度)只在收盤前這一次評估整個觀察清單(不看new_bars，
        # 即使某檔這個時段沒有成交也照樣檢查)，有新觸發的訊號就通知。
        now = datetime.now()
        for symbol in watchlist:
            with connect(config.db_path) as conn:
                daily_bars_with_today = build_daily_bars_with_today(conn, symbol, client)
                skip = INTRADAY_STRATEGIES | set(get_disabled_strategies(conn, symbol))
                raw_events = evaluate_all(
                    symbol, daily_bars_with_today, config.strategy_params, tier=Tier.REALTIME, skip_strategies=skip
                )
                # 2026-08-13發現：daily_bars_with_today是對整段歷史重新跑一次edge-trigger，
                # 一旦「今天」這筆日K的加入讓ATR/唐奇安通道之類的滾動窗口跟昨天算的不一樣，
                # 會回頭冒出幾筆日期是前幾天、但資料庫裡還沒有的「新」事件(不是真的今天發生)
                # ——只留日期真的是今天的，且時間戳記換成現在真正檢查的時間(不是bars index
                # 構造出來的午夜0點)，通知上才會顯示合理的觸發時間。
                events = [replace(e, ts=now) for e in raw_events if e.ts.date() == now.date()]
                new_events = insert_signal_events(conn, events)
                # 斷路器只擋「要不要推播」，不影響signal_events寫入——訊號紀錄頁籤要看得到
                # 完整歷史，被擋掉的BUY一樣算「這個策略真的觸發過」，只是不推播Telegram。
                # CIRCUIT_BREAKER_EXEMPT_STRATEGIES裡的策略完全跳過斷路器檢查——見
                # circuit_breaker.py同名常數的說明。
                circuit_allowed_events = [
                    e
                    for e in new_events
                    if e.direction != Direction.BUY
                    or e.strategy in CIRCUIT_BREAKER_EXEMPT_STRATEGIES
                    or not is_buy_suppressed(symbol, industry_codes, circuit_breaker_state, daily_bars_with_today, config.circuit_breaker_own_ma_period)
                ]
            if circuit_allowed_events:
                with connect(config.db_path) as conn:
                    daily_bars = bars_to_dataframe(fetch_bars_daily(conn, symbol), ts_field="date")
                    ex_dividend_dates = {r["ex_date"] for r in fetch_ex_dividend_schedule(conn, symbol)}
                    # 使用者要求出場通知要看得到進場日期/價位跟報酬率，這裡在connection
                    # 還沒關閉時先查好，只查SELL用到的策略。
                    entry_events = {
                        e.strategy: find_last_entry_event(conn, symbol, e.strategy)
                        for e in circuit_allowed_events
                        if e.direction == Direction.SELL
                    }
                notify_symbol_signals(
                    config,
                    symbol,
                    symbol_names.get(symbol, ""),
                    circuit_allowed_events,
                    daily_bars,
                    ex_dividend_dates,
                    entry_events,
                )
                print(f"  {symbol} {bucket_end.strftime('%H:%M')} 觸發 {len(circuit_allowed_events)} 個訊號(收盤前)")
            if new_events and not circuit_allowed_events:
                print(f"  {symbol} {bucket_end.strftime('%H:%M')} 觸發 {len(new_events)} 個訊號(收盤前)，全部被產業斷路器擋下(只記錄不推播)")

    client.disconnect()
    print("收盤，連線已關閉")


if __name__ == "__main__":
    run_with_crash_alert("run_live.py", main)
