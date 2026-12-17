import time
import types
from datetime import date, datetime

from stocks import shioaji_client as shioaji_client_module
from stocks.config import Config
from stocks.shioaji_client import ShioajiClient


def make_config() -> Config:
    return Config(
        shioaji_api_key="key",
        shioaji_secret_key="secret",
        telegram_bot_token="",
        telegram_chat_id="",
        market_open="09:00",
        market_close="13:30",
        bar_interval_minutes=5,
        batch_pacing_seconds=0,
        strategy_params={},
        db_path=":memory:",
    )


def test_ensure_connected_returns_true_immediately_when_already_connected(monkeypatch):
    client = ShioajiClient(make_config())
    client._connected = True
    monkeypatch.setattr(client, "connect", lambda: (_ for _ in ()).throw(AssertionError("shouldn't reconnect")))

    assert client.ensure_connected() is True


def test_ensure_connected_retries_with_backoff_then_succeeds(monkeypatch):
    client = ShioajiClient(make_config())
    client._connected = False
    attempts = []

    def fake_connect():
        attempts.append(1)
        if len(attempts) < 3:
            raise ConnectionError("still down")
        client._connected = True

    monkeypatch.setattr(client, "connect", fake_connect)
    sleeps = []
    monkeypatch.setattr("stocks.shioaji_client.time.sleep", lambda s: sleeps.append(s))

    result = client.ensure_connected(max_retries=5, base_delay=1, max_delay=60)

    assert result is True
    assert len(attempts) == 3
    assert sleeps == [1, 2, 4], "exponential backoff: 1s, 2s, 4s before each retry"


def test_ensure_connected_gives_up_after_max_retries(monkeypatch):
    client = ShioajiClient(make_config())
    client._connected = False
    monkeypatch.setattr(client, "connect", lambda: (_ for _ in ()).throw(ConnectionError("still down")))
    monkeypatch.setattr("stocks.shioaji_client.time.sleep", lambda s: None)

    result = client.ensure_connected(max_retries=3, base_delay=1, max_delay=60)

    assert result is False


def test_ensure_connected_backoff_caps_at_max_delay(monkeypatch):
    client = ShioajiClient(make_config())
    client._connected = False
    monkeypatch.setattr(client, "connect", lambda: (_ for _ in ()).throw(ConnectionError("still down")))
    sleeps = []
    monkeypatch.setattr("stocks.shioaji_client.time.sleep", lambda s: sleeps.append(s))

    client.ensure_connected(max_retries=6, base_delay=1, max_delay=10)

    assert sleeps == [1, 2, 4, 8, 10, 10]


def test_on_session_down_flips_connected_flag():
    client = ShioajiClient(make_config())
    client._connected = True
    client._on_session_down()
    assert client._connected is False


class FakeShioajiApi:
    def __init__(self, login_delay: float = 0.0):
        self._login_delay = login_delay
        self.login_called_with = None
        self.session_down_callback = None

    def login(self, api_key, secret_key):
        self.login_called_with = (api_key, secret_key)
        if self._login_delay:
            time.sleep(self._login_delay)

    def on_session_down(self, callback):
        self.session_down_callback = callback


def test_connect_succeeds_and_sets_connected_flag_when_login_returns_quickly(monkeypatch):
    # 2026-08-17新增：connect()本來完全沒有直接測試過(其他測試都monkeypatch整個connect
    # 方法繞過它)，現在改成背景執行緒+逾時包裝，要驗證正常情況下行為不變。
    fake_api = FakeShioajiApi()
    monkeypatch.setattr(shioaji_client_module.sj, "Shioaji", lambda simulation: fake_api)
    client = ShioajiClient(make_config())

    client.connect()

    assert client._connected is True
    assert fake_api.login_called_with == ("key", "secret")
    assert fake_api.session_down_callback == client._on_session_down


def test_connect_raises_connection_error_when_login_hangs_past_timeout(monkeypatch):
    # 2026-08-17發現的bug：sj.Shioaji.login()網路異常時可能無限期卡住不回傳也不拋例外，
    # 這裡用一個「login會睡超過逾時時間」的假api模擬，驗證connect()改成拋
    # ConnectionError而不是讓呼叫端整個卡死——逾時時間設得很短，測試不用真的等15秒。
    fake_api = FakeShioajiApi(login_delay=1.0)
    monkeypatch.setattr(shioaji_client_module.sj, "Shioaji", lambda simulation: fake_api)
    monkeypatch.setattr(shioaji_client_module, "CONNECT_TIMEOUT_SECONDS", 0.05)
    client = ShioajiClient(make_config())

    try:
        client.connect()
        assert False, "應該要拋出ConnectionError，不是正常回傳"
    except ConnectionError as exc:
        assert "逾時" in str(exc)

    assert client._connected is False


def test_fetch_daily_quotes_parses_whole_market_into_bars():
    client = ShioajiClient(make_config())
    fake_quotes = {
        "Date": ["2026-08-05", "2026-08-05"],
        "Code": ["2330", "2317"],
        "Open": [2385.0, 100.0],
        "High": [2415.0, 105.0],
        "Low": [2370.0, 99.0],
        "Close": [2405.0, 102.0],
        "Volume": [36782301, 1000],
        "Transaction": [1, 1],
        "Amount": [1, 1],
    }
    client.api = types.SimpleNamespace(daily_quotes=lambda date: fake_quotes)

    bars = client.fetch_daily_quotes(date(2026, 8, 5))

    assert len(bars) == 2
    tsmc = next(b for b in bars if b.symbol == "2330")
    assert tsmc.close == 2405.0
    assert tsmc.volume == 36782301
    assert tsmc.ts == datetime(2026, 8, 5)


def test_fetch_daily_quotes_skips_rows_with_missing_ohlc():
    # 全天暫停交易的股票，Shioaji的daily_quotes會回傳缺值的OHLC(這裡用None模擬)，
    # 不是真正成交出來的K棒，插進bars_daily會讓rsi()等指標的.diff()整欄變成object dtype而crash
    client = ShioajiClient(make_config())
    fake_quotes = {
        "Date": ["2026-08-05", "2026-08-05"],
        "Code": ["2330", "1234"],
        "Open": [2385.0, None],
        "High": [2415.0, None],
        "Low": [2370.0, None],
        "Close": [2405.0, None],
        "Volume": [36782301, 0],
        "Transaction": [1, 1],
        "Amount": [1, 1],
    }
    client.api = types.SimpleNamespace(daily_quotes=lambda date: fake_quotes)

    bars = client.fetch_daily_quotes(date(2026, 8, 5))

    assert [b.symbol for b in bars] == ["2330"], "暫停交易(缺OHLC)的1234不該被當成一根K棒插進去"


def test_fetch_daily_quotes_returns_empty_list_when_market_closed():
    client = ShioajiClient(make_config())
    client.api = types.SimpleNamespace(daily_quotes=lambda date: {k: [] for k in ["Date", "Code", "Open", "High", "Low", "Close", "Volume"]})

    assert client.fetch_daily_quotes(date(2026, 8, 8)) == []


def test_fetch_today_kbars_skips_symbols_that_fail_but_keeps_others():
    client = ShioajiClient(make_config())

    def fake_fetch_kbars(symbol, start, end):
        if symbol == "9999":
            raise RuntimeError("bad symbol")
        return [{"fake": "bar"}] if symbol == "2330" else []

    client.fetch_kbars = fake_fetch_kbars

    result = client.fetch_today_kbars(["2330", "9999", "2317"])

    assert list(result.keys()) == ["2330"], "the failing symbol and the empty-bars symbol are both dropped"


def test_fetch_today_kbars_stops_once_total_budget_exceeded(monkeypatch):
    # 2026-08-26發現：即使每一檔的KBARS_TIMEOUT_SECONDS各自都有上限，fetch_today_kbars()
    # 逐檔sequential呼叫整個觀察清單(28~29檔)的總耗時完全沒有上限，最差情況(多檔連線
    # 品質差或某支股票停止交易導致遲遲不回應，例如6696)要等將近10分鐘，跟dashboard
    # 每30秒就要刷新一次的節奏完全對不上，使用者實測感受是「整個dashboard卡住」。這裡
    # 驗證超過TODAY_KBARS_TOTAL_BUDGET_SECONDS後，還沒抓到的symbol會被直接放棄，不再
    # 逐檔硬等到底。
    client = ShioajiClient(make_config())
    monkeypatch.setattr(shioaji_client_module, "TODAY_KBARS_TOTAL_BUDGET_SECONDS", 10)

    clock = {"now": 0.0}
    monkeypatch.setattr(shioaji_client_module.time, "monotonic", lambda: clock["now"])

    calls = []

    def fake_fetch_kbars(symbol, start, end):
        calls.append(symbol)
        clock["now"] += 6  # 每檔假裝花6秒，兩檔後(12秒)就超過10秒預算
        return [{"fake": "bar"}]

    client.fetch_kbars = fake_fetch_kbars

    result = client.fetch_today_kbars(["2330", "2317", "3189", "6696"])

    assert calls == ["2330", "2317"], "第三檔開始前累計耗時已經超過預算，該直接放棄，不再繼續嘗試"
    assert list(result.keys()) == ["2330", "2317"]


def test_fetch_kbars_raises_connection_error_when_kbars_call_hangs_past_timeout(monkeypatch):
    # 2026-08-17發現的第二個卡死點：修完login()逾時後dashboard仍然完全卡死，查證是
    # fetch_today_kbars()逐檔呼叫kbars()這裡沒有任何逾時保護——同一種SDK缺陷，這裡驗證
    # fetch_kbars()改成拋ConnectionError而不是讓呼叫端卡死。
    client = ShioajiClient(make_config())

    def hanging_kbars(contract, start, end):
        time.sleep(1.0)
        return {}

    client.api = types.SimpleNamespace(
        Contracts=types.SimpleNamespace(Stocks={"2330": "fake-contract"}),
        kbars=hanging_kbars,
    )
    monkeypatch.setattr(shioaji_client_module, "KBARS_TIMEOUT_SECONDS", 0.05)

    try:
        client.fetch_kbars("2330", start="2026-08-01", end="2026-08-05")
        assert False, "應該要拋出ConnectionError，不是正常回傳"
    except ConnectionError as exc:
        assert "逾時" in str(exc)


class HangingStocksLookup:
    """模擬Contracts.Stocks[symbol]這個查詢本身卡住不回應(不是kbars()/subscribe()呼叫
    本身卡住)——2026-08-26發現的第三個卡死點：這個查詢原本寫在逾時保護範圍外面。"""

    def __init__(self, delay: float):
        self._delay = delay

    def __getitem__(self, symbol):
        time.sleep(self._delay)
        return "fake-contract"


def test_fetch_kbars_raises_connection_error_when_contract_lookup_hangs(monkeypatch):
    # 2026-08-26發現的第三個卡死點：不是kbars()呼叫本身卡住(上一個測試那種)，是
    # self.api.Contracts.Stocks[symbol]這個合約查詢本身卡住——這行原本寫在
    # executor.submit()外面，完全沒有逾時保護，dashboard「今日走勢」小圖因此每30秒
    # 卡住將近1分鐘都沒完成。這裡驗證合約查詢也被同一個逾時保護到。
    client = ShioajiClient(make_config())
    client.api = types.SimpleNamespace(
        Contracts=types.SimpleNamespace(Stocks=HangingStocksLookup(delay=1.0)),
        kbars=lambda contract, start, end: {},
    )
    monkeypatch.setattr(shioaji_client_module, "KBARS_TIMEOUT_SECONDS", 0.05)

    try:
        client.fetch_kbars("2330", start="2026-08-01", end="2026-08-05")
        assert False, "應該要拋出ConnectionError，不是正常回傳"
    except ConnectionError as exc:
        assert "逾時" in str(exc)


def test_subscribe_ticks_skips_symbol_when_contract_lookup_hangs(monkeypatch):
    # 同上，subscribe_ticks()裡的合約查詢也要被逾時保護到，卡住的那一檔跳過、
    # 不影響其他symbol的訂閱，也不會讓run_live.py整支在啟動階段卡死。
    subscribed = []
    client = ShioajiClient(make_config())
    client.api = types.SimpleNamespace(
        Contracts=types.SimpleNamespace(Stocks=HangingStocksLookup(delay=1.0)),
        subscribe=lambda contract, quote_type: subscribed.append(contract),
        on_tick_stk_v1=lambda: (lambda fn: fn),
    )
    monkeypatch.setattr(shioaji_client_module, "KBARS_TIMEOUT_SECONDS", 0.05)

    client.subscribe_ticks(["2330"], on_tick=lambda *a: None)

    assert subscribed == [], "合約查詢卡住逾時，這一檔該被跳過，不會訂閱成功"


def test_subscribe_ticks_skips_symbol_with_missing_contract_but_subscribes_rest():
    # 2026-08-20發現：run_live.py啟動時整支crash，查出來是Contracts.Stocks查不到某支
    # 股票的合約(KeyError)，原本沒有任何try/except，導致當天29檔股票的即時監控全部
    # 停擺。這裡驗證單一symbol查不到合約時跳過繼續，不影響其他symbol的訂閱。
    subscribed = []
    client = ShioajiClient(make_config())
    client.api = types.SimpleNamespace(
        Contracts=types.SimpleNamespace(Stocks={"2330": "contract-2330", "2317": "contract-2317"}),
        subscribe=lambda contract, quote_type: subscribed.append(contract),
        on_tick_stk_v1=lambda: (lambda fn: fn),
    )

    client.subscribe_ticks(["2330", "6696", "2317"], on_tick=lambda *a: None)

    assert subscribed == ["contract-2330", "contract-2317"], "查不到合約的6696該被跳過，不影響其他兩檔訂閱"


def test_subscribe_ticks_callback_forwards_total_volume_not_single_tick_volume():
    # 2026-09-09發現：原本傳給呼叫端的是tick.volume(這一筆成交的單筆量)，呼叫端自己
    # 累加，漏接一筆tick那筆量就永遠消失。改傳tick.total_volume(交易所算好的今天
    # 累計總量)，讓呼叫端改用前後差值計算——這裡驗證callback真的是轉發total_volume，
    # 不是volume(刻意讓兩個值不同，volume=1不會被誤認成total_volume=999)。
    captured = {}
    client = ShioajiClient(make_config())
    client.api = types.SimpleNamespace(
        Contracts=types.SimpleNamespace(Stocks={"2330": "contract-2330"}),
        subscribe=lambda contract, quote_type: None,
        on_tick_stk_v1=lambda: (lambda fn: captured.setdefault("callback", fn) or fn),
    )

    received = []
    client.subscribe_ticks(["2330"], on_tick=lambda *args: received.append(args))

    fake_tick = types.SimpleNamespace(
        code="2330", datetime=datetime(2026, 1, 5, 9, 30), close=105.5, volume=1, total_volume=999
    )
    captured["callback"](fake_tick)

    assert received == [("2330", datetime(2026, 1, 5, 9, 30), 105.5, 999)]


def test_fetch_kbars_parses_per_symbol_history_into_bars():
    client = ShioajiClient(make_config())
    fake_kbars = {
        "ts": [1785700000000000000, 1785700060000000000],
        "Open": [2385.0, 2390.0],
        "High": [2390.0, 2395.0],
        "Low": [2380.0, 2385.0],
        "Close": [2390.0, 2392.0],
        "Volume": [100, 200],
    }
    client.api = types.SimpleNamespace(
        Contracts=types.SimpleNamespace(Stocks={"2330": "fake-contract"}),
        kbars=lambda contract, start, end: fake_kbars,
    )

    bars = client.fetch_kbars("2330", start="2026-08-01", end="2026-08-05")

    assert len(bars) == 2
    assert bars[0].symbol == "2330"
    assert bars[0].close == 2390.0
    assert bars[1].volume == 200
