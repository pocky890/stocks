import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from stocks.indicators import bollinger_bands, macd, sma, stochastic_kd
from stocks.watchlist_view import MA_NAMES


def _ma_label(window: int) -> str:
    return f"{MA_NAMES[window]}線" if window in MA_NAMES else f"{window}日均線"


def _add_signal_markers(fig: go.Figure, bars: pd.DataFrame, signal_markers: list[dict]) -> None:
    """在K線圖(row=1)疊買/賣訊號三角形——signal_markers是dashboard/app.py先合併過的
    [{"date": pd.Timestamp(當天午夜), "direction": "buy"/"sell",
    "entries": [{"label": "策略中文名", "price": float}, ...]}, ...]，同一天同方向已經
    合併成一筆(entries可能有多支策略，各自的價位分開列，大多數情況會一樣，因為都是當天
    收盤價，但不假設一定相同)，這裡不用再處理合併邏輯。買進畫在當天低點下方、賣出畫在
    高點上方，各自留一點offset(視覺範圍的2%)才不會蓋住K棒本身——這個offset遠小於後面
    y軸範圍的8%padding，不會被裁到。"""
    if not signal_markers or bars.empty:
        return
    price_range = bars["high"].max() - bars["low"].min()
    offset = price_range * 0.02 if price_range > 0 else 0

    for direction, marker_symbol, color, anchor_col, sign, trace_name in [
        ("buy", "triangle-up", "red", "low", -1, "買進訊號"),
        ("sell", "triangle-down", "green", "high", 1, "賣出訊號"),
    ]:
        rows = [m for m in signal_markers if m["direction"] == direction and m["date"] in bars.index]
        if not rows:
            continue
        xs = [m["date"] for m in rows]
        ys = [bars.loc[m["date"], anchor_col] + sign * offset for m in rows]
        texts = ["<br>".join(f"{e['label']} {e['price']:.2f}" for e in m["entries"]) for m in rows]
        fig.add_trace(
            go.Scatter(
                x=xs,
                y=ys,
                mode="markers",
                marker=dict(symbol=marker_symbol, size=11, color=color, line=dict(width=1, color="white")),
                name=trace_name,
                text=texts,
                hovertemplate="%{text}<extra></extra>",
            ),
            row=1,
            col=1,
        )


def price_and_chip_chart(
    bars: pd.DataFrame,
    flow_df: pd.DataFrame | None = None,
    ma_windows: list[int] = (5, 10, 20, 60),
    signal_markers: list[dict] | None = None,
) -> go.Figure:
    """K線圖+均線+布林通道，下面依序疊成交量、三大法人買賣超、KD、MACD——
    2026-08-15使用者要求把籌碼面資料搬到K線圖下方一起比對，不要分開頁籤來回切換，
    後續又加碼要布林通道疊在K線上、KD/MACD各自一個子圖；2026-08-16改成K線正下方加成交量
    子圖、拿掉融資融券(使用者確認用不到，資料來源也一併停止抓取，見daily_update.py/
    scripts/fetch_market_data.py)。用make_subplots(shared_xaxes=True)疊成一張圖而不是
    好幾張獨立的圖，這樣拖曳/縮放任一段時間軸，其他段會跟著對齊，才能直接對照「這段價格
    走勢的當下，籌碼/技術指標在做什麼」。flow_df是可選的(可能沒資料)，沒給或是空的就不畫
    那一段；成交量/KD/MACD只需要bars本身就能算，一定會畫。

    x軸預設只框住最近3個月，不是拉滿整段歷史——資料本身還是完整的(季線等長週期均線才算得準)，
    使用者可以直接在圖上拖曳/縮放看更長的區間。用rangebreaks把「這段歷史裡實際沒有交易
    資料的日期」(週末/國定假日)整批跳過不畫，K棒之間才會緊接在一起，不是拉滿整段日曆時間
    留一堆空白。K線/成交量/KD/MACD/籌碼每一段的y軸範圍都跟著這個可視窗口算，不是套用
    plotly對「整段歷史資料」的預設autorange(那樣會被10年前的極端值拉爆比例，近3個月的細節
    被壓成一條線)——KD例外，固定[0,100]範圍，那本來就是它的定義域，不需要動態算。

    signal_markers(見_add_signal_markers)可選——2026-08-26新增，dashboard/app.py先把
    NOTIFIABLE_STRATEGIES的歷史BUY/SELL訊號(已套用斷路器過濾，跟實際收到的通知一致)
    合併成「每天每個方向一筆」，這裡只負責畫在K棒上，不做資料層的合併/過濾。"""
    has_flow = flow_df is not None and not flow_df.empty

    row_specs = [{"secondary_y": False}]  # row 1: K線+均線+布林通道
    row_heights = [0.4]
    row_specs.append({"secondary_y": False})  # 成交量
    row_heights.append(0.15)
    if has_flow:
        row_specs.append({"secondary_y": False})
        row_heights.append(0.15)
    row_specs.append({"secondary_y": False})  # KD
    row_heights.append(0.15)
    row_specs.append({"secondary_y": False})  # MACD
    row_heights.append(0.15)
    rows = len(row_specs)

    fig = make_subplots(
        rows=rows,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.03,
        row_heights=row_heights,
        specs=[[spec] for spec in row_specs],
    )

    close = bars["close"]

    fig.add_trace(
        go.Candlestick(
            x=bars.index,
            open=bars["open"],
            high=bars["high"],
            low=bars["low"],
            close=close,
            name="K線",
            # 台股慣例紅漲綠跌，跟plotly預設的西方配色(綠漲紅跌)相反
            increasing_line_color="red",
            increasing_fillcolor="red",
            decreasing_line_color="green",
            decreasing_fillcolor="green",
        ),
        row=1,
        col=1,
    )
    for window in ma_windows:
        fig.add_trace(
            go.Scatter(x=bars.index, y=sma(close, window), mode="lines", name=_ma_label(window), line=dict(width=1.5)),
            row=1,
            col=1,
        )

    bb_upper, bb_middle, bb_lower = bollinger_bands(close)
    for series, label in [(bb_upper, "布林上軌"), (bb_middle, "布林中軌"), (bb_lower, "布林下軌")]:
        fig.add_trace(
            go.Scatter(
                x=bars.index,
                y=series,
                mode="lines",
                name=label,
                line=dict(width=1, color="rgba(180,180,180,0.7)", dash="dot"),
            ),
            row=1,
            col=1,
        )

    _add_signal_markers(fig, bars, signal_markers or [])

    volume_row = 2
    volume_colors = ["red" if c >= o else "green" for o, c in zip(bars["open"], close)]
    fig.add_trace(go.Bar(x=bars.index, y=bars["volume"], name="成交量", marker_color=volume_colors, showlegend=False), row=volume_row, col=1)
    fig.update_yaxes(title_text="成交量", row=volume_row, col=1)

    flow_row = None
    next_row = 3
    if has_flow:
        for col, label in [("foreign_net", "外資"), ("trust_net", "投信"), ("dealer_net", "自營商")]:
            fig.add_trace(go.Bar(x=flow_df["date"], y=flow_df[col], name=label), row=next_row, col=1)
        fig.update_yaxes(title_text="買賣超(股)", row=next_row, col=1)
        flow_row = next_row
        next_row += 1

    kd_row = next_row
    k, d = stochastic_kd(bars["high"], bars["low"], close)
    fig.add_trace(go.Scatter(x=bars.index, y=k, mode="lines", name="K", line=dict(color="orange", width=1.5)), row=kd_row, col=1)
    fig.add_trace(go.Scatter(x=bars.index, y=d, mode="lines", name="D", line=dict(color="dodgerblue", width=1.5)), row=kd_row, col=1)
    fig.add_hline(y=20, line=dict(color="gray", width=1, dash="dot"), row=kd_row, col=1)
    fig.add_hline(y=80, line=dict(color="gray", width=1, dash="dot"), row=kd_row, col=1)
    fig.update_yaxes(title_text="KD", range=[0, 100], row=kd_row, col=1)
    next_row += 1

    macd_row = next_row
    macd_line, signal_line, histogram = macd(close)
    hist_colors = ["red" if v >= 0 else "green" for v in histogram.fillna(0)]
    fig.add_trace(go.Bar(x=bars.index, y=histogram, name="MACD柱狀圖", marker_color=hist_colors), row=macd_row, col=1)
    fig.add_trace(go.Scatter(x=bars.index, y=macd_line, mode="lines", name="MACD", line=dict(color="orange", width=1.5)), row=macd_row, col=1)
    fig.add_trace(
        go.Scatter(x=bars.index, y=signal_line, mode="lines", name="訊號線", line=dict(color="dodgerblue", width=1.5)),
        row=macd_row,
        col=1,
    )
    fig.update_yaxes(title_text="MACD", row=macd_row, col=1)

    fig.update_layout(
        xaxis_rangeslider_visible=False,
        # barmode="relative"：外資/投信/自營商三根bar疊在同一個x位置(正的疊上面、負的疊
        # 下面)，不是plotly預設的"group"(會把三根bar在同一天並排開，跟K棒對不上、看起來
        # 一天有三根柱子)——2026-08-15使用者發現這個問題，這是原本institutional_flow_chart
        # 就有設的參數，合併成一張圖時漏加了。MACD柱狀圖用單一trace自己指定marker_color紅綠
        # (不受barmode影響)，跟法人buy/sell三個trace共用同一個barmode沒有衝突。
        barmode="relative",
        height=300 + 180 * (rows - 1),
        margin=dict(l=10, r=10, t=30, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
    )

    if not bars.empty:
        # 用「日期」當x軸，週末/國定假日這些沒有交易的日子在bars.index裡本來就不存在，
        # 但plotly預設還是會把整段日曆時間都畫出來，變成K棒之間留著一段一段的空白——
        # 2026-08-15使用者反映這樣很奇怪，改用rangebreaks直接把「這段歷史裡實際沒有交易
        # 資料的日期」整批跳過，不畫出來，K棒之間才會緊接在一起，不看行事曆只看有沒有資料。
        all_days = pd.date_range(bars.index.min(), bars.index.max(), freq="D")
        missing_days = all_days.difference(bars.index)
        if not missing_days.empty:
            # 用bounds=["sat","mon"]這個內建的星期模式一次擋掉所有週六日(佔缺漏日期的
            # 大宗，10年約1000多天)，比把每一天都塞進values陣列快很多——2026-08-15使用者
            # 反映K線圖頁面要等10秒才跑出來，原因就是values塞進上千筆日期，plotly.js在
            # 6個子圖共用同一條x軸的情況下要逐一比對，是主要的效能瓶頸。換成內建星期模式後，
            # 只剩下真正的國定假日(10年約一兩百筆，遠少於週末數量)還需要另外用values列出來。
            holiday_days = missing_days[missing_days.weekday < 5]
            rangebreaks = [dict(bounds=["sat", "mon"])]
            if not holiday_days.empty:
                rangebreaks.append(dict(values=holiday_days))
            fig.update_xaxes(rangebreaks=rangebreaks)

        last_date = bars.index.max()
        x_start = last_date - pd.DateOffset(months=3)
        # 2026-08-16使用者發現最右邊那根K棒被切到一半——candlestick的寬度是以K棒
        # 為中心往兩側展開，range右端點如果剛好卡在last_date，最後一根K棒右半邊會超出
        # 繪圖區被裁掉。往右多留1天當緩衝，不影響rangebreaks(那1天本來就沒有K棒)。
        x_end = last_date + pd.Timedelta(days=1)
        fig.update_xaxes(range=[x_start, x_end])  # shared_xaxes讓這個範圍套用到全部子圖
        visible_mask = bars.index >= x_start

        visible = bars.loc[visible_mask]
        if not visible.empty:
            y_low = visible["low"].min()
            y_high = visible["high"].max()
            for series in [sma(close, w) for w in ma_windows] + [bb_upper, bb_lower]:
                visible_series = series.loc[visible_mask].dropna()
                if not visible_series.empty:
                    y_low = min(y_low, visible_series.min())
                    y_high = max(y_high, visible_series.max())
            pad = (y_high - y_low) * 0.08
            fig.update_yaxes(range=[max(0, y_low - pad), y_high + pad], row=1, col=1)

        # 成交量/籌碼/MACD的y軸範圍也比照K線那段，只用可視窗口內的資料抓高低點——不然
        # 會套用plotly對「整段10年歷史」的預設autorange，近3個月的波動會被十年份的極端值
        # 壓成一條線，看不出細節。KD本身定義域就是[0,100]，不需要動態算，範圍固定就好。
        visible_volume = bars.loc[visible_mask, "volume"]
        if not visible_volume.empty:
            y_high = visible_volume.max()
            if y_high > 0:
                fig.update_yaxes(range=[0, y_high * 1.08], row=volume_row, col=1)
        if has_flow:
            flow_dates = pd.to_datetime(flow_df["date"])
            visible_flow = flow_df.loc[flow_dates >= x_start, ["foreign_net", "trust_net", "dealer_net"]]
            if not visible_flow.empty:
                y_high = visible_flow.clip(lower=0).sum(axis=1).max()
                y_low = visible_flow.clip(upper=0).sum(axis=1).min()
                if y_high > y_low:
                    pad = (y_high - y_low) * 0.08
                    fig.update_yaxes(range=[y_low - pad, y_high + pad], row=flow_row, col=1)

        visible_macd_values = pd.concat(
            [macd_line.loc[visible_mask], signal_line.loc[visible_mask], histogram.loc[visible_mask]]
        ).dropna()
        if not visible_macd_values.empty:
            y_low, y_high = visible_macd_values.min(), visible_macd_values.max()
            if y_high > y_low:
                pad = (y_high - y_low) * 0.08
                fig.update_yaxes(range=[y_low - pad, y_high + pad], row=macd_row, col=1)

    return fig


def intraday_line_chart(
    df: pd.DataFrame, prev_close: float, height: int = 90, market_open: str = "09:00", market_close: str = "13:30"
) -> go.Figure:
    """總覽表格「今日走勢」欄位用的分時走勢圖，仿券商APP的分時圖：價格線以昨收為基準紅漲綠跌
    （用兩條trace各自遮蓋掉基準線另一側的區段，接起來就是隨走勢變色的單一條線），
    下方疊一段淡黃色成交量長條，中間畫一條昨收虛線當參考。來源是bars_5min今天的資料
    （run_live.py沒開的日子這裡不會有資料，呼叫端要自己檢查df是否為空）。

    x軸固定拉滿整個交易時段(09:00-13:30)，不是只框住現有的幾筆資料——盤中資料還很少時
    (例如只有1-2筆)，線才不會被硬撐滿整個小圖寬度。"""
    close = df["close"]
    above = close.where(close >= prev_close)
    below = close.where(close <= prev_close)

    fig = go.Figure()
    fig.add_trace(
        go.Bar(x=df.index, y=df["volume"], yaxis="y2", marker_color="rgba(255,215,0,0.6)", showlegend=False)
    )
    fig.add_trace(go.Scatter(x=df.index, y=above, mode="lines", line=dict(color="red", width=1.5), showlegend=False))
    fig.add_trace(go.Scatter(x=df.index, y=below, mode="lines", line=dict(color="green", width=1.5), showlegend=False))
    fig.add_hline(y=prev_close, line=dict(color="gray", width=1, dash="dot"))

    day = df.index[0].normalize()
    open_h, open_m = (int(x) for x in market_open.split(":"))
    close_h, close_m = (int(x) for x in market_close.split(":"))
    x_range = [day + pd.Timedelta(hours=open_h, minutes=open_m), day + pd.Timedelta(hours=close_h, minutes=close_m)]

    fig.update_layout(
        height=height,
        margin=dict(l=0, r=0, t=0, b=0),
        xaxis=dict(visible=False, range=x_range),
        yaxis=dict(visible=False, domain=[0.3, 1]),
        yaxis2=dict(visible=False, domain=[0, 0.25]),
        showlegend=False,
        bargap=0,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )
    return fig


def kd_chart(df: pd.DataFrame, height: int = 70, oversold: int = 20, overbought: int = 80) -> go.Figure:
    """觀察清單「KD」欄位用的迷你線圖，df有k/d兩欄(indicators.stochastic_kd()算出來的序列，
    只留最近一段)。KD要看線的走勢跟交叉位置，不是看單一數字，所以畫線圖不是文字。
    畫超買超賣參考線(20/80)方便一眼看黃金/死亡交叉發生在哪個區間。"""
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=df.index, y=df["k"], mode="lines", name="K", line=dict(color="orange", width=1.5)))
    fig.add_trace(go.Scatter(x=df.index, y=df["d"], mode="lines", name="D", line=dict(color="dodgerblue", width=1.5)))
    fig.add_hline(y=oversold, line=dict(color="gray", width=1, dash="dot"))
    fig.add_hline(y=overbought, line=dict(color="gray", width=1, dash="dot"))
    fig.update_layout(
        height=height,
        margin=dict(l=0, r=0, t=0, b=0),
        xaxis=dict(visible=False),
        yaxis=dict(visible=False, range=[0, 100]),
        showlegend=False,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )
    return fig


