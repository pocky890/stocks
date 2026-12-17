from datetime import datetime, timedelta

from stocks.models import Bar


class BarAggregator:
    """把tick緩衝成K棒。每個symbol各自累積(ts, price, total_volume)，flush_bucket()把
    緩衝內ts早於bucket_end的tick聚合成一根K棒(open=第一筆,high=max,low=min,
    close=最後一筆)後清空對應緩衝；沒有tick的symbol這輪就不出現在回傳結果裡（不補
    K棒），呼叫端(run_live.py)自然就不會為它跑signal_engine。

    2026-09-09發現：量能原本是自己把每筆tick的單筆成交量加總，只要漏接任何一筆tick
    (連線短暫延遲、reconnect空窗)，那一筆的量就永遠消失、不會自動校正——對成交清淡的
    股票(例如6491單日只有一百多張)，漏接幾筆就足以讓加總量能只剩官方真實量能的
    0.26%(2026-09-01記錄的3189/6640也是同一種失真，只是程度較輕)。改成用tick自帶的
    total_volume(交易所自己算好的「今天累計到目前為止」總量，不是我們自己加的)：
    這個bucket的量=這個bucket最後一筆tick的total_volume - 上一個bucket收工時記住的
    total_volume。就算bucket之間漏接幾筆tick，只要之後還有任何一筆新tick進來，它的
    total_volume本身就是正確的最新累計值，差值一樣對，不會被漏接的空窗拖累。"""

    def __init__(self):
        self._buffers: dict[str, list[tuple[datetime, float, int]]] = {}
        self._last_total_volume: dict[str, int] = {}

    def on_tick(self, symbol: str, ts: datetime, price: float, total_volume: int) -> None:
        self._buffers.setdefault(symbol, []).append((ts, price, total_volume))

    def flush_bucket(self, bucket_end: datetime) -> dict[str, Bar]:
        bars: dict[str, Bar] = {}
        for symbol, ticks in list(self._buffers.items()):
            in_bucket = [t for t in ticks if t[0] < bucket_end]
            if not in_bucket:
                continue

            prices = [p for _, p, _ in in_bucket]
            total_volume_now = in_bucket[-1][2]
            baseline = self._last_total_volume.get(symbol, 0)
            bars[symbol] = Bar(
                symbol=symbol,
                ts=bucket_end,
                open=prices[0],
                high=max(prices),
                low=min(prices),
                close=prices[-1],
                volume=max(0, total_volume_now - baseline),
            )
            self._last_total_volume[symbol] = total_volume_now

            remaining = [t for t in ticks if t[0] >= bucket_end]
            if remaining:
                self._buffers[symbol] = remaining
            else:
                del self._buffers[symbol]

        return bars


def market_hour_boundaries(date, open_time="09:00", close_time="13:30", interval_minutes=5):
    """回傳當天從第一個滿interval_minutes的邊界到收盤的K棒邊界時間點
    (預設09:05, 09:10, ..., 13:30)。"""
    open_hour, open_minute = (int(x) for x in open_time.split(":"))
    close_hour, close_minute = (int(x) for x in close_time.split(":"))
    start = datetime(date.year, date.month, date.day, open_hour, open_minute) + timedelta(minutes=interval_minutes)
    end = datetime(date.year, date.month, date.day, close_hour, close_minute)

    boundaries = []
    current = start
    while current <= end:
        boundaries.append(current)
        current += timedelta(minutes=interval_minutes)
    return boundaries
