# 專案筆記

台股訊號監控/模擬交易系統。Streamlit dashboard(`dashboard/app.py`) + 策略引擎
(`src/stocks/strategies/`) + 排程腳本(`scripts/run_live.py`盤中、`scripts/run_batch.py`
收盤後)。commit message已經寫得很詳細(這個專案的慣例)，想知道某個決定的來龍去脈，
`git log`本身就是最完整的文件，這裡只記「git本身看不出來、容易漏掉」的事。

## 每台電腦拉新commit後要做的事

**`data/*.db`(SQLite資料庫)是`.gitignore`排除的，每台電腦各自獨立、不會透過git同步。**
這代表：
- 觀察清單股票、K線/籌碼歷史資料、`signal_events`歷史訊號——各機器本來就該有自己的，
  正常跑`run_live.py`/`run_batch.py`/`daily_update`就會累積起來，不用特別處理。
- 但`symbols.disabled_strategies`(每支股票每個策略要不要推播的排除清單)是用
  **當時的策略參數**backtest算出來、寫進這台電腦的DB——如果pull到的commit改了策略的
  預設參數(例如調整RSI門檻、停損%、連續天數這類)，這台電腦的排除清單並不會自動跟著變，
  因為那是`scripts/recompute_strategy_selection.py`手動跑出來的結果，不是git同步的內容。

**所以：只要pull到的commit改了`config.json`裡任何策略的`strategy_params`(或
`strategy_selection.py`的門檻)，都要在這台電腦上重跑一次：**

```bash
python scripts/recompute_strategy_selection.py
```

不跑的話，這台電腦的通知/模擬交易紀錄會繼續用「舊參數當時算出的排除清單」在跑，
即使程式碼裡的策略邏輯已經是新的了。

2026-08-15這批commit(`521d60b`..`2989fd1`)全部都動到了策略參數或排除門檻(背離抄底
RSI/確認機制、外資買超動能連續天數、投信買超動能視窗、投信轉買超搶進整支移除)，pull完
一定要重跑一次上面那行指令。

## 其他這批commit裡值得注意的變化

- `chip_reversal_fast`(投信轉買超搶進)整支被移除——程式碼、STRATEGY_REGISTRY、
  config.json都拿掉了。如果這台電腦的DB裡有股票的`disabled_strategies`還留著這個
  字串殘留，重跑上面那行recompute就會順便清乾淨(不影響任何行為，NOTIFIABLE_STRATEGIES
  已經不含它)。
- 新增了`CIRCUIT_BREAKER_EXEMPT_STRATEGIES`(目前只有`bullish_divergence`)——這支策略
  進場條件本身就是要在股票跌破自己月線時買，跟斷路器的「自己也跌破月線」擋單條件天生
  衝突，已經讓它完全跳過斷路器檢查(`src/stocks/circuit_breaker.py`)。

## 2026-08-16這批commit：bullish_divergence/capitulation_reversal改用兩三階段出場

**這批動到`bullish_divergence`跟`capitulation_reversal`的`strategy_params`(rsi_ceiling/
stop_mode等)，pull完一定要重跑一次`python scripts/recompute_strategy_selection.py`。**

- `bullish_divergence`(背離抄底)正式改用：`rsi_ceiling`30→35(全觀察清單10年回測驗證：
  加總報酬+22%，勝率/平均報酬幾乎不變)；出場從固定15%移動停損改成
  `stop_mode="structural"` + `enable_tiered_profit`三階段架構(進場K棒低點-5%緩衝防
  接刀→獲利12%或觸及季線先賣半倉、剩餘部位停損上移保本→剩餘部位改15%寬幅移動停損)。
  這是使用者明確要的取捨：勝率45.3%→56.9%、最大回撤大幅收斂，代價是總報酬跟獲利因子
  都比固定15%版本差不少(這個codebase其他策略平常是獲利因子+總報酬優先，這支是使用者
  特意選的例外，不是判斷標準本身變了)。
- `capitulation_reversal`(爆量急殺止穩)正式改用：`stop_mode="structural"`(停損=爆量
  急殺當天最低點-5%緩衝，不是進場當天) + `enable_tiered_profit`兩階段架構(反彈觸及
  20日均線先賣半倉、剩餘部位停損上移保本後改15%寬幅移動停損)，同時加入
  `CIRCUIT_BREAKER_EXEMPT_STRATEGIES`。這支策略啟用兩階段出場後獲利因子不降反升
  (5.82→7.62)、MDD大幅收斂(-110.1→-68.6)，跟其他策略「提早鎖利就系統性犧牲總報酬」
  的結論不同(推測是這支策略的優勢本來就是快狠準吃反彈、不是抱大波段)，代價是總報酬
  下滑、且有幾檔個股從正報酬變負報酬——使用者確認接受。斷路器部分：實測「同產業
  ≥60%也跌破月線」AND「自己也跌破月線」同時成立、真正擋下BUY的比例只有2.2%(不是
  結構性衝突，遠低於bullish_divergence的近100%)，但使用者認為這2.2%剛好是最劇烈的
  恐慌轉折點，寧可不設這道防線，故仍加入豁免清單。
- 兩支策略現在都是一買配兩賣的scaleout形狀，新增了共用的`is_scaleout_strategy()`
  (`src/stocks/strategy_stats.py`)判斷函式——`strategy_selection.py`(排除清單邏輯)、
  `dashboard/app.py`的策略歷史勝率表格、`watchlist_view.py`的模擬交易紀錄表格三處
  都已經改用它動態決定要用`simulate_round_trips`還是`simulate_scaleout_trades`配對，
  不是只在backtest腳本裡驗證過而已。模擬交易紀錄表格會把一筆scaleout交易拆成
  「(半倉)」「(剩餘半倉)」兩列各自的真實買賣價位顯示，不是合併成一個平均數字。
  如果之後新增第三支scaleout策略，記得也要在`is_scaleout_strategy()`裡加判斷。
- 這批commit同時把所有策略檔案(`src/stocks/strategies/*.py`)的docstring/inline註解
  大幅簡化，只保留「現行規則是什麼」的條列說明+斷路器適用與否，原本落落長的backtest
  历史/使用者建議討論過程都拿掉了(那些內容`git log`本身找得到，不需要留在程式碼裡)。
  如果之後想查某個參數當初為什麼改，去查這批commit附近的對話記錄或問使用者，不是
  在程式碼註解裡找。
- `trend_following`/`breakout`/`atr_breakout`裡新增了幾個目前config.json**沒有**
  啟用的研究參數(`entry_trigger`、`stop_mode="trailing_atr"`/`"two_stage"`、
  `volume_multiplier`、`ma_break_confirm_days`等)——這些是backtest過但證實沒有比
  現行設定好(反覆驗證出同一個結論：這幾支策略靠少數幾筆抱到滿的大波段撐報酬，任何
  提早鎖利/收緊停損的機制幾乎都會系統性砍掉這個獲利來源)，只是保留起來方便以後測試用，
  不是待完成的功能，不用理它們。
- **`chip_momentum`(外資買超動能)正式改用`entry_mode="ratio"`(`ratio_window_days=5`、
  `ratio_threshold=0.10`)**：近5日外資淨買超加總為正、且加總/近5日總成交量加總>10%，
  用集中度取代原本「連續剛好N天買超」的頻率判斷。這是`config.json`的
  `strategy_params`變更，**pull到這個commit要在這台電腦重跑一次
  `python scripts/recompute_strategy_selection.py`**(已在做這個決定的那台電腦上跑過)。
  全觀察清單10年回測(`scripts/backtest_chip_momentum_ratio_entry.py`，baseline要用
  `config.strategy_params["chip_momentum"]`而不是程式碼裡的hardcoded預設值——兩者
  不一樣，第一次跑這支腳本時baseline誤用了空dict、讓chip_streak_days掉回程式碼裡的
  預設值3而非config.json實際的5，算出來的比較是錯的，後來修正過)結果：原本(連續
  剛好5天)410筆、加總報酬6758.6、獲利因子3.78；ratio 10%門檻530筆、加總報酬7061.7、
  獲利因子3.25——10年獲利因子略輸原本版本(原本優勢部分來自少數幾檔股票的超高獲利
  因子，如2330台積電10.13、2454聯發科13.97、3661世芯-KY 12.03，跟這codebase其他
  策略「靠少數大波段撐報酬」的既有模式一致)，但2026年較近期區間(YTD/7月)ratio 10%
  全面優於原本版本(YTD勝率48.3% vs 38.7%、獲利因子2.92 vs 1.70、最大回撤-138.3 vs
  -138.4打平；7月最大回撤-37.2 vs -44.6)。在ratio 6/8/10/12%四個門檻裡，10%在三個
  時間窗口的綜合表現(獲利因子、最大回撤、近期表現)都優於8%——8%雖然10年加總報酬
  略高，但獲利因子更低、回撤更大，近期表現也輸10%。使用者確認採用10%，是接受10年
  獲利因子小幅下降、換取近期表現與風控改善的取捨。原本的`entry_mode="streak"`(連續
  剛好`chip_streak_days`天買超)保留在程式碼裡當備援，`config.json`的`chip_streak_days`
  也還留著(現在entry_mode="ratio"不會讀到它，純參考值，之後要切回streak模式可以用)。
- `trust_momentum`(投信買超動能)新增`cooldown_days`研究參數(停損出場後N天內不重新
  進場)，**config.json沒有啟用(預設0，即現行:level-triggered，條件仍成立就立刻
  重新進場)**。起因是使用者質疑投信「左側攤平」+ level-triggered進場可能造成連續
  停損的死亡螺旋，提議加冷卻期或價格確認(收盤價>5MA/20MA，這個用現有的
  `require_uptrend`+`trend_ma_period`參數就能測，不用新增程式碼)。全觀察清單10年
  回測(`scripts/backtest_trust_momentum_confirm_cooldown.py`)結果：兩個方向都沒有
  幫助——冷卻5/10天、5MA/20MA確認、以及兩兩組合，7種變體在10年、2026 YTD、甚至
  2026-07這種全月虧損的區間，加總報酬跟獲利因子全部都比現行設定差(10年現行7090.5/
  3.08 vs 最好的變體也只有6453.7/3.04；連理論上該幫上忙的極端虧損月份，現行的
  -254.7也優於5MA確認的-305.8)。判斷是投信連續買超的訊號雖然理論上有「左側攤平」
  風險，但實際上continuation(而非死亡螺旋)才是常態，過濾掉重新進場反而系統性
  砍掉這個獲利來源，跟`trend_following`那組研究參數的結論同一個道理。維持現行
  `cooldown_days=0`、`require_uptrend=False`，這個研究參數保留起來但不用理它。
  另外提醒：config.json裡`trust_momentum`的`chip_window_days`/`chip_min_buy_days`
  是舊`entry_mode="default"`用的參數，現在active的是`entry_mode="window10_3"`
  (用`cum_window_days`/`recent_window_days`/`recent_min_buy_days`)，前兩個key
  目前完全沒被讀到——不是bug(不影響行為)，但容易讓人誤以為那是現行邏輯，之後如果
  要切回`entry_mode="default"`要記得這兩個key還在。

## 2026-08-16：K線圖拿掉融資融券子圖、改成成交量子圖，整支融資融券資料來源移除

使用者確認融資融券餘額圖表沒在用，整條資料管線都拿掉了，不是只藏起來不顯示：

- `dashboard/charts.py`的`price_and_chip_chart()`拿掉`margin_df`參數跟融資/融券
  雙y軸子圖，改成K線正下方(row 2)加一個成交量子圖(紅漲綠跌配色跟K棒一致)。
- 資料抓取全部拿掉：`src/stocks/db.py`的`margin_balances`表(CREATE TABLE)/
  `insert_margin_balances`/`fetch_margin_balances`、`daily_update.py`(TWSE逐日
  路徑+TPEx FinMind路徑+新增股票時的10年回補，三處都有)、
  `scripts/fetch_market_data.py`的歷史回補、`finmind_client.py`的
  `fetch_margin_balances_for_range`/`MARGIN_DATASET`、`twse_client.py`的
  `fetch_margin_balances_for_date`。`tpex_client.py`的`fetch_margin_balances_latest`
  原本就已經是死碼(2026-08-13 TPEx路徑改用FinMind後就沒人呼叫了)，這次一併清掉。
- **`data/*.db`裡舊有的`margin_balances`表不會被砍掉**(這裡只拿掉`CREATE TABLE IF
  NOT EXISTS`那行schema，不是主動DROP TABLE)——沒有殺傷力，就是留著不再寫入，之後
  真的要清也可以手動`DROP TABLE margin_balances`，不影響任何現行邏輯。
- 這份資料从來沒被任何策略讀過(只有dashboard顯示用)，所以這次移除對策略邏輯/
  `recompute_strategy_selection.py`完全沒有影響，不用重跑。

## 2026-08-16：發現yfinance會在真的休市那天塞一根假K棒(量能掛零)，已修正+清過本機DB

加成交量子圖之後意外曝光的bug：使用者發現K線圖最右邊那根K棒被裁到一半、某天成交量
異常掛零。兩個各自獨立的問題：

- **最右邊K棒被裁到**：`dashboard/charts.py`的x軸range右端點原本剛好卡在`last_date`，
  但candlestick是以K棒為中心往兩側展開寬度，最後一根的右半邊會超出繪圖區被裁掉。
  已修正：range右端點多留1天緩衝(`last_date + 1天`，那天本來就沒有K棒，不影響
  rangebreaks)。
- **2026-07-10全觀察清單每一檔都出現open=high=low=close+volume=0的假K棒**：查證
  是市場真的休市(可能是颱風假)那天，yfinance沒有直接跳過，而是回傳前一天收盤價
  當佔位K棒。`src/stocks/yfinance_client.py`的`_bars_from_dataframe()`已經加上
  `volume==0`就跳過不插入的防護(真實交易日成交量幾乎不可能剛好是0，這個判斷很安全)——
  這樣以後(不管是`_refresh_price_data`每日增量、還是新增股票時的10年回補)遇到同樣
  情況都不會再把假K棒寫進`bars_daily`。
  **但這只防得住「以後」，這台電腦`bars_daily`裡已經存在的舊假K棒不會自動消失**——
  已經在這台電腦手動跑過`DELETE FROM bars_daily WHERE volume = 0`清掉1208筆(跨774個
  不同日期，不是只有2026-07-10這天，過去10年偶爾都會有零星1、2檔股票單獨中招)。
  **`data/*.db`是每台電腦各自獨立的，這個DELETE只清了這台電腦——如果另一台電腦的
  K線圖也看到同樣詭異的平盤零成交量K棒，要在那台電腦上執行同樣的SQL清一次**：
  ```sql
  DELETE FROM bars_daily WHERE volume = 0;
  ```
  清掉之後，dashboard的rangebreaks邏輯會自動把這些日期當成缺資料的假日整批跳過
  (不需要额外處理)。這個bug也代表過去的回測/`chip_momentum`新的ratio進場模式(除以
  滾動成交量加總)如果剛好把這種假K棒算進rolling window，分母會被輕微低估——影響
  應該很小(1208筆對全部76572筆bars_daily只占1.6%，且大多是單一股票單一天零星
  出現)，沒有重新驗證過所有backtest數字，如果之後重新回測發現數字有小幅變動，
  這就是原因。

  使用者要求確認「以後真的遇到平日休市，圖表要正確跳過、不留空白」這件事有被驗證到，
  不是只靠「應該會生效」的推論——查過`dashboard/charts.py`原本就有的rangebreaks邏輯
  (`missing_days`/`holiday_days`那段)本來就是設計來處理這個情境的：只要某個交易日
  在`bars_daily`裡完全沒有那一列資料(不是像yfinance假K棒那樣有資料但是假的)，就會被
  歸進`missing_days`，過濾出平日(`weekday < 5`)後加進`rangebreaks`的`values`，
  plotly就會把那天完全壓縮掉，不會留空白也不會畫K棒——這段邏輯本來就存在、不是這次
  新寫的，這次只是驗證它跟「跳過假K棒」的修正接起來後仍然正確運作。已經補上
  `tests/test_charts.py`鎖住這個行為(模擬拿掉一個平日當作holiday，驗證確實被抓進
  rangebreaks)，避免以後改壞。

## 2026-08-16：chip_momentum/trust_momentum新增出場量能濾網(volume_alert_scaleout)

起因是使用者檢討8299(群聯)/2313(華通)今年虧損時，發現多支策略完全沒有量能濾網，找了
Gemini一起提案。總共測了4組量能濾網提案(2支AI各提2組)，全觀察清單10年+2026 YTD
回測後**只有1組確認有效並採用為正式預設**，其他3組都測過但沒有採用，程式碼留著當研究
參數：

- **採用(已寫進config.json，pull到這個commit要重跑`recompute_strategy_selection.py`)**：
  `chip_momentum`/`trust_momentum`新增`stop_mode="volume_alert_scaleout"`——高檔跌破
  `alert_ma_period`(現行:10)日均線且成交量>`alert_volume_multiplier`(現行:1.5)倍
  `alert_volume_avg_period`(現行:20)日均量時，觸發賣出一半("爆量出貨警示")，剩餘半倉
  改用`stop_pct`(15%)移動停損出場，不用傻等單一停損才反應。這是一買配兩賣的scaleout
  形狀，`strategy_stats.is_scaleout_strategy()`已經加入判斷(`stop_mode=="volume_alert_scaleout"`
  時回傳True，跟`golden_cross_scaleout`的`ma_scaleout`同一個機制)，不用另外處理三個呼叫端
  (`strategy_selection.py`/`dashboard/app.py`策略歷史表格/`watchlist_view.py`模擬交易
  紀錄表格都共用同一個判斷函式)。回測結果(vs 現行單一15%移動停損)：trust_momentum
  10年獲利因子3.09→5.19、加總報酬還小贏(7421.0→8085.7)、最大回撤砍到-352.6(原
  -571.9)；chip_momentum 10年獲利因子3.03→4.24、回撤-553.8→-292.0，總報酬小輸12%
  換回撤砍半，全面比現行好。5MA vs 10MA兩個版本都測過：10年樣本10MA全面較好，
  2026 YTD單獨看5MA較好但樣本小(trust_momentum YTD只有23~28筆)，使用者最後選10MA
  (10年樣本較穩健，不是單看近期表現)。
- **測過沒採用**：
  - `chip_momentum`/`trust_momentum`進場加量能濾網(`require_entry_volume`，"帶量點火"，
    要求進場當天量>1.3~1.5倍均量)——10年跟YTD筆數都腰斬(568→335~377)，總報酬明顯下滑，
    獲利因子沒有穩定變好。跟`trust_momentum`之前測過的「進場加5MA/20MA價格確認」
    (2026-08-15那次研究)結論一樣：這類策略靠緩慢累積的法人買超訊號，額外疊加稀有事件
    門檻(不管是價格確認還是量能點火)都會系統性砍掉延續性訊號，不是單一次巧合。
  - `bullish_divergence`加爆量確認(`require_capitulation_volume`：創新低當天要求爆量；
    `require_reversal_volume`：確認訊號當天要求爆量，兩者都已寫進程式碼但預設False)——
    兩者都是用大砍筆數(622→225或607)換一點點勝率/獲利因子，總報酬腰斬，沒有乾淨的贏；
    且`require_capitulation_volume`會把8299/2313今年的訊號全部濾掉(不是把虧的那筆變賺，
    是整支策略今年對這兩支股票完全不出手)。跟`capitulation_reversal`訊號重疊率不高
    (<5%)，這點原本的疑慮不成立，但不影響「總報酬掉太多」這個結論。
  - `long_swing`重新進場加量能濾網(`require_reentry_volume`：回踩期間量縮+重新站回
    20MA當天微幅放量，已寫進程式碼但預設False)——10年加總報酬9148.5→7879.9(-14%)、
    獲利因子4.22→4.08，全部指標都變差；8299今年這3筆交易筆數沒變少，但因為濾網延後
    進場日、買在更差價位，虧損從-17.4惡化成-43.4。全面劣化，不是取捨。
  - `atr_breakout`進場加量能濾網(`require_entry_volume`+`volume_multiplier`，跟姊妹
    策略`breakout`同一套命名，已寫進程式碼但預設False)——幾乎是no-op：10年筆數只少
    3~5%，獲利因子/回撤幾乎沒變化。推測是現行已啟用的`require_weekly_trend`(週線趨勢
    確認)已經先把「量縮盤整後假突破」濾掉大半，量能濾網疊上去篩不出額外雜訊。而且
    8299/2313今年完全沒有觸發過這支策略的訊號(0筆)，跟這兩支個股今年的問題無關。

以上4支策略檔案(`chip_momentum.py`/`trust_momentum.py`/`bullish_divergence.py`/
`long_swing.py`)裡沒被採用的研究參數，全部保留在程式碼裡但預設False/`stop_mode`
維持原值，不影響現行行為；對應的回測腳本(`scripts/backtest_chip_trust_momentum_volume_filter.py`/
`backtest_bullish_divergence_volume_confirm.py`/`backtest_long_swing_reentry_volume.py`/
`backtest_atr_breakout_volume_filter.py`)也留著，之後要重新驗證或調整門檻可以直接跑。

## 2026-08-16：chip_momentum/trust_momentum/golden_cross_scaleout/atr_breakout/breakout
新增長期regime濾網(require_long_regime)

起因：使用者新加了幾支這幾年一路下跌的股票(2314台揚2021年見頂後跌95%、4763材料*-KY
2023年見頂後腰斬)進觀察清單，質疑「這幾支策略是不是設計有問題，見頂反轉後會一路撿一路
停損」。查證後確認**是策略設計本身的缺口，不只是排除清單反應太慢的問題**：這5支策略的
進場條件全部是5~20天級別的短線技術型態(均線交叉、法人近5~15日買超、20日新高突破)，
完全沒有檢查「這支股票現在是不是已經進入長期空頭」，空頭市場裡的假反彈一樣容易觸發這些
短線條件。反證：`long_swing`是全部NOTIFIABLE_STRATEGIES裡唯一原本就有長期regime濾網
(`regime_active = MA60 > MA120`)的策略，在2314/4763見頂後撐得明顯比其他策略好(4763見頂後
獲利因子37.37，其他策略只有golden_cross_scaleout以外全部轉負)——`trend_following`用
20/60日這個較短的regime窗口，效果就明顯不如long_swing的60/120日，證實「regime確認窗口
越長，抵抗空頭假反彈的能力越強」這個機制推論。

**已採用(config.json這5支策略都加上`require_long_regime: true`、
`regime_fast_period: 60`、`regime_slow_period: 120`，pull到這個commit要重跑
`recompute_strategy_selection.py`)**：`scripts/backtest_long_regime_filter.py`全觀察
清單10年回測，5支策略全部同一個方向——獲利因子/最大回撤全面大幅改善(獲利因子普遍
+20%~+65%，最大回撤普遍砍半)，總報酬多數只小輸10%~21%(`chip_momentum`幾乎沒差：
6205.1→6154.2)，不是像某些量能濾網那種腰斬式犧牲。2314/4763見頂後窗口驗證：
**`golden_cross_scaleout`在4763上直接從獲利因子0.90(淨虧-7.8%)翻正變成獲利因子2.57
(淨賺+37.4%)**，這正是「10年整體數字還很漂亮、排除清單還沒抓到、但這支股票已經在
賠錢」的活案例，加濾網直接解決。2314因為崩跌幅度太極端(高點跌95%)，濾網沒辦法完全
消除虧損(空頭市場偶爾60日均線還是會短暫爬回120日均線之上)，但5支策略的虧損全部明顯
縮小(例如golden_cross_scaleout -130.9%→-51.0%、atr_breakout -68.4%→-17.4%)，
`chip_momentum`是效果最弱的一支(2314上總損失只小幅改善，但在4763上濾網讓策略整段
見頂期間完全不出手，避開原本的虧損)。

重跑`recompute_strategy_selection.py`後，**很多股票的`trust_momentum`新被排除**，
主因不是表現變差，是這個濾網讓交易頻率下降(全觀察清單10年406→290筆，-29%)，不少股票
的交易筆數因此掉到`MIN_TRADES_FOR_RANKING`(15筆)門檻以下——這是預期中的副作用，跟
`atr_breakout`(2026-08-16加`require_weekly_trend`後降到8筆)、`chip_momentum`(連續
買超天數3→5後降到10筆)當初交易頻率下降時的處理是同一個模式，之後累積更多交易後
會自然解除排除，不代表這些股票的訊號品質變差了。目前`trust_momentum`還沒有像
`atr_breakout`/`chip_momentum`一樣調整`MIN_TRADES_OVERRIDES`，如果之後覺得太多股票
長期安靜可以考慮調降門檻，暫時先觀察。

`long_swing`本身已經有這套regime濾網(不用重複加)，`bullish_divergence`/
`capitulation_reversal`的進場前提是「自己正在破底/急殺」，跟長期多頭regime濾網天生
衝突(這兩支本來就是要在股票走弱時進場)，故沒有加這個濾網。

## 2026-08-16：新增18支近年跌很兇的股票當基本面濾網研究樣本

為了驗證regime濾網、以後的基本面濾網有沒有真的抓對「見頂反轉後避免一路接刀」這件事，
樣本只有2314/4763兩支太少，容易overfitting到這兩支個案的巧合。使用者從一份10年累計
跌幅-85%~-97%的股票清單裡挑了18支加進觀察清單：8444/2929/4426/8437/4174/8044/1340/
2239/3552/4529/8429/2726/1338/1565/4552/4416/8450(公司)+00664R(國泰臺灣加權反1，
反向ETF)。加入後跑過一次`recompute_strategy_selection.py`，這18支幾乎都是9支
NOTIFIABLE_STRATEGIES全部被排除的狀態，符合預期(10年報酬這麼差，動能/突破類策略的
門檻本來就該全滅)。

**00664R是反向ETF，不是公司**：它的漲跌方向刻意跟大盤相反、還有正反向ETF每日結算的
複利耗損效應，這是結構性特性、不是「基本面轉弱」，之後做月營收/EPS類的基本面濾網
它不會有任何資料(FinMind的財報類dataset只涵蓋公司)——已經實測確認：`fetch_market_data.py`
補資料時00664R的估值/月營收都是0筆，這是預期中的正常結果，不是抓取失敗，這支股票留著
測技術面策略但基本面研究樣本要自動排除它。

## 2026-08-16：新增monthly_revenue月營收資料管線(基本面濾網研究第一步)

使用者想在現有策略上疊加基本面判斷(避開「基本面開始走弱」的公司)，經討論決定先做
月營收(比EPS更即時：FinMind的`TaiwanStockMonthRevenue`逐月更新，EPS的
`TaiwanStockFinancialStatements`是季報、且17種財報科目混在同一個dataset裡要另外篩
`type=='EPS'`，時效性跟資料乾淨度都不如月營收，先不做)。**目前這份資料完全沒有被
任何策略讀取**，純粹是資料管線+歷史回補，濾網規則設計跟回測是下一步。

- 新表`monthly_revenue`(symbol, date, revenue_year, revenue_month, revenue)，
  primary key是(symbol, revenue_year, revenue_month)而不是(symbol, date)——`date`
  是FinMind回傳的「營收所屬月份的下個月1號」，不是公司實際公告日期(公司法規公告期限
  是次月10日前)，拿它當實際可用日期會有大約9天內的look-ahead，之後設計進場濾網時
  要處理這個時間差，不能假設`date`當天就查得到這筆資料。
- `finmind_client.fetch_monthly_revenue_for_range()`不分上市/上櫃，兩個市場共用同一個
  dataset，不像三大法人/估值要分TWSE官方API/TPEx FinMind兩條路。
- `add_symbol_to_watchlist()`新增股票時，三大法人/估值/月營收現在是三個各自獨立的
  try/except，任一個失敗不影響其他兩個(也不影響新增流程本身)。
- `daily_update.check_and_update()`新增`_refresh_monthly_revenue()`，對整個觀察清單
  (不分市場)用跟TPEx增量更新同一套`_fetch_range_per_symbol`——這個函式本來就是「查
  上次抓到的日期+1~今天」，同一個月內重複執行、還沒有新月份資料時FinMind回傳空結果，
  沒有额外做「這個月是否已經抓過」的節流，多跑幾次沒有副作用。
- `scripts/fetch_market_data.py`(既有股票的批次回補腳本)一併加上月營收，已經對全部
  51檔觀察清單股票(含上面新加的18支)跑過一次，大多數股票拿到120筆(10年×12個月)，
  上市較晚的股票筆數較少符合預期，00664R(ETF)是0筆(見上一則說明)。

## 2026-08-16：月營收年增率濾網回測結果——4/6策略有效，2支沒用/變差

用`db.attach_monthly_revenue_growth()`(已處理FinMind公告日+10天緩衝的look-ahead)對
`chip_momentum`/`trust_momentum`/`golden_cross_scaleout`/`atr_breakout`/`breakout`/
`long_swing`這6支「事後過濾」BUY訊號(月營收年增率<0%就擋掉，不修改策略檔案，見
`scripts/backtest_revenue_growth_filter.py`)，全觀察清單10年+20支已知近年下跌很兇的
股票(2314/4763+2026-08-16新加的18支，00664R反向ETF排除，理由是它沒有月營收/財報
資料)兩個範圍回測：

- **trust_momentum/golden_cross_scaleout/atr_breakout/breakout明確變好**(20支下跌股上
  獲利因子：2.22→3.12、0.79→0.96、0.89→1.11轉正、1.11→1.53)
- **chip_momentum幾乎沒用**(0.56→0.46，還變差一點)
- **long_swing明確變差**(獲利因子打平但加總報酬507.7→289.4，跌43%)——推測是long_swing
  本身已經有60/120日regime濾網，疊加營收濾網等於兩道獨立趨勢確認互相打架，濾掉了
  regime濾網已經確認沒問題、但營收剛好短期波動(例如認列一次性費用)的正常交易。

門檻測試：「最近月營收年增率<0%」和「近3月年增率均值<0%」效果幾乎一樣，都明顯優於
寬鬆的「<-10%」——真正有效的訊號在「營收由正轉負」這條線附近，不用等營收重摔兩位數。

## 2026-08-16：3個Macro Regime Filter(Gemini建議)回測結果

使用者質疑「前面幾年大漲、後面幾年連續崩跌超過80%」的股票(產業結構性衰退/主力出貨
完畢的超級大循環結束，例如台股常見的宏達電、被動元件、末代面板股型態)，每次短線反彈
都會誘發策略買進然後迅速破底(Value Trap/千刀萬剮)，轉述Gemini提了3個總體位階濾網，
用`scripts/backtest_macro_regime_filters.py`驗證：

- **120日均線斜率向上，套用在抄底類(bullish_divergence/capitulation_reversal)**：
  `bullish_divergence`在20支下跌股上沒有明確幫助(獲利因子0.79→0.54，交易砍到剩1/3但
  品質沒變好)，不採用。`capitulation_reversal`在20支下跌股上明確有效(獲利因子
  0.65→0.98，接近打平)，但代價是全觀察清單總報酬砍71%(1975.2→567.7)，比
  `enable_tiered_profit`當初的取捨還激烈，使用者質疑代價太大、要求找更精準的替代方案，
  **後來改用`loss_cooldown_days`解決(見下一則)，這個120MA斜率濾網最終沒有採用**，
  程式碼裡`require_long_uptrend_intact`還留著但`config.json`沒有開啟。

## 2026-08-16：capitulation_reversal改用loss_cooldown_days(失敗冷卻期)取代120MA斜率濾網

上一則的120MA斜率濾網(全面性擋掉「120MA沒有上揚」的股票)雖然能讓`capitulation_
reversal`在20支已知下跌股上獲利因子從0.65拉到0.98，但因為是不分青紅皂白地擋掉所有
120MA走平的股票(連正常盤整的健康股票也一起濾掉)，全觀察清單總報酬砍71%，使用者
認為代價太大，要求找更精準的替代方案——核心原則(已存進memory：大賺小賠優先於總報酬
最大化，但重點是「可以賠、不能在同一支股票上一路撿一路賠」)。

改用`loss_cooldown_days`：不看均線位階，只看**這支股票自己**上一次進場是否觸發
「跌破結構停損(恐慌未止穩，全部出場)」——如果有，代表這支股票的恐慌沒有真的止穩，
對這支股票暫停loss_cooldown_days天再重新進場；沒觸發全部出場(正常止穩獲利出場)的話
完全不受影響。這是stock-specific的懲罰機制，不是全面性的regime判斷，不會誤傷正常
運作的其他股票、也不影響同一支股票下一次表現正常的訊號。

用`scripts/backtest_capitulation_loss_cooldown.py`測過30/60/90/180/365天，**180天是
甜蜜點**：20支下跌股上獲利因子0.65→0.94(幾乎跟120MA斜率濾網的0.98一樣好)，但全觀察
清單總報酬只掉7%(1975.2→1839.4)，獲利因子甚至還小幅變好(3.62→3.66)——效果差不多、
代價只有120MA斜率濾網的十分之一。365天反而變差(可能冷卻太久錯過真正的轉機反彈)；
60天冷卻疊加120MA斜率的組合數字幾乎跟純120MA斜率一樣，代表兩者疊加沒有增量效益，
不需要同時使用。

**已採用：config.json的`capitulation_reversal`加上`loss_cooldown_days: 180`**，
pull到這個commit要重跑`recompute_strategy_selection.py`。`trust_momentum`之前研究過
的`cooldown_days`(2026-08-15，效果不好、未採用)是不分青紅皂白對所有停損都冷卻，跟這裡
「只在真正的結構性失敗(全部出場，不是正常止穩)才冷卻」不是同一回事，兩支策略的
cooldown設計精神不同，不要混淆。
- **52週高點回撤>40%擋新BUY，套用在chip_momentum/long_swing**：兩支都沒有明顯幫助——
  `long_swing`加了以後數字幾乎沒變(跟MA240疊加後數字完全一樣，代表這道濾網對
  long_swing是no-op，本身的60/120regime已經先把該擋的都擋掉)；`chip_momentum`在
  20支下跌股上獲利因子維持在0.42~0.61打轉，**這是這一輪測過的第5種濾網(量能/regime/
  drawdown/MA240/營收)都沒能讓chip_momentum在已知下跌股上轉正**，判斷是這支策略
  (外資短線買超訊號)在結構性空頭股票上本質上就是弱勢，不是缺一道濾網的問題，之後
  不再繼續為它找新濾網，交給`recompute_strategy_selection.py`的排除清單機制處理。
- **收盤價>240日均線(年線)的絕對位階濾網，跟既有60/120日regime濾網比較**：MA240單獨
  取代60/120regime全面略差，但**兩者疊加(都要通過)在3支上有明確增量效益**：
  `golden_cross_scaleout`(獲利因子0.79→0.92，虧損收斂74%)、`atr_breakout`(0.89→
  1.01轉正)、`breakout`(1.11→1.24)。`trust_momentum`疊加後打平(2.22→2.24，沒有
  明顯增量，這支已經靠營收濾網達到明確改善，不需要再加MA240)。

**已採用(config.json的`golden_cross_scaleout`/`atr_breakout`/`breakout`都加上
`require_above_long_ma: true`、`long_ma_period: 240`，疊加在既有的`require_long_
regime`之上、不是取代，pull到這個commit要重跑`recompute_strategy_selection.py`)**。
`chip_momentum`/`long_swing`維持現狀不加任何新濾網，`bullish_divergence`不採用120MA
斜率濾網，`capitulation_reversal`的120MA斜率濾網取捨還沒決定，程式碼已經加好(`require_
long_uptrend_intact`)但`config.json`尚未啟用。

**更新(見下方2026-08-16「月營收年增率濾網正式接進策略」)：這一則寫的時候營收濾網還
只是事後過濾的驗證，後來已經正式寫進策略程式碼+config.json生效，不要被這段舊敘述
誤導。**

## 2026-08-16：驗證這一輪濾網對「原始觀察清單」(這次對話開始前的28支)有沒有意外傷害

使用者質疑：今天這一輪所有回測都是用「全觀察清單」(混雜了2026-08-16新加的18支+使用者
自己在這次對話前就加的6806/2314/4763，共21支「已知近年很爛」的股票)或「20支已知下跌
很兇的股票」，從來沒有單獨驗證過這次對話開始前git已經commit的原始28支(1303/2308/2313/
2330/2337/2383/2408/2454/3037/3141/3189/3363/3443/3450/3526/3595/3661/3680/3711/
6187/6239/6491/6531/6640/6903/7769/8046/8299)有沒有被今天這些濾網意外傷到。用
`scripts/backtest_original_watchlist_impact.py`補測(改動前config vs 現行config，
只跑這28支)，結果整體正面，跟全觀察清單看到的模式一致：

| 策略 | 10年獲利因子(改動前→後) | 10年總報酬變化 |
|---|---|---|
| atr_breakout | 4.52→4.95 | -22% |
| chip_momentum | 3.26→6.71 | -13% |
| trust_momentum | 3.07→6.30 | -4% |
| golden_cross_scaleout | 3.34→3.49 | -31% |
| breakout | 3.56→3.79 | -16% |

全部獲利因子提升、回撤大幅收斂(這裡沒列，普遍-30%~-73%)，總報酬取捨幅度合理。

**唯一要注意的例外：`trust_momentum`在原始28支股票上的2026 YTD單獨看不太妙**——交易
筆數75→16(砍掉79%)，加總報酬487.5→84.0(掉83%)。這不代表策略壞了(10年數字證明長期
是賺的、且總報酬只小輸4%)，是regime濾網(60/120日均線)讓今年市場狀態下這些原始股票
符合條件的訊號大幅減少，是濾網生效的直接後果，不是bug——但代表2026年這一年`trust_
momentum`在原始清單上會變得比較安靜，通知頻率會明顯下降，不要以為裝了濾網後今年活躍度
會跟以前一樣。其他4支策略的YTD數字都還算穩定(atr_breakout/breakout幾乎沒變，
golden_cross_scaleout今年甚至更好)。

## 2026-08-16：regime/MA240濾網讓交易頻率大減，同步調降MIN_TRADES_OVERRIDES

使用者發現套用今天這一輪regime/MA240濾網後，很多策略的個股交易筆數掉到個位數，質疑
「濾網是不是設太嚴了」。查證後確認是真的：用現行config vs 「今天regime/MA240濾網
之前」的params在全觀察清單(51檔)10年上比較，交易筆數縮減30%~46%：

| 策略 | regime/MA240之前 | 現行 | 縮減比例 |
|---|---|---|---|
| chip_momentum | 711筆 | 396筆 | -44% |
| trust_momentum | 479筆 | 320筆 | -33% |
| golden_cross_scaleout | 1358筆 | 738筆 | -46% |
| atr_breakout | 508筆 | 363筆 | -29% |
| breakout | 734筆 | 498筆 | -32% |

`strategy_selection.py`的`MIN_TRADES_OVERRIDES`(判斷「樣本夠不夠可信」的門檻，不是
策略參數本身)沒有跟著同步調整，導致大量個股(尤其`trust_momentum`51檔裡41檔、
`breakout`35檔)純粹因為樣本跌到門檻以下被排除，不是表現變差——這是機制上的假警報。
按上面的縮減比例，對現有門檻同比例調降：`chip_momentum`10→6、`atr_breakout`8→6、
`trust_momentum`新增override 15→10、`golden_cross_scaleout`新增override 15→8、
`breakout`新增override 15→10。跟`atr_breakout`(2026-08-16加`require_weekly_trend`後
461→274筆調降15→8)、`chip_momentum`(連續買超天數3→5後567→331筆調降15→10)當初的調整
邏輯完全一樣，只是這次是疊加在既有override之上再進一步調降。**已採用**，pull到這個
commit要重跑`recompute_strategy_selection.py`。

## 2026-08-16：驗證regime/MA240濾網移除的交易，是不是多殺賠錢單、少殺賺錢單

使用者追問：交易筆數減少，是賠錢的筆數減少比較多，還是賺錢的？用「before參數的每一筆
交易」vs「after參數還剩下哪些」，用(股票代號,進場日期)當key找出「被移除的那些交易」，
直接統計這些被移除交易本身的輸贏(不是看整體統計數字)：

| 策略 | 移除筆數 | 賺錢(筆數/合計%) | 賠錢(筆數/合計%) |
|---|---|---|---|
| chip_momentum | 476 | 191筆 / +5409.8% | 285筆(60%) / -2678.4% |
| trust_momentum | 281 | 115筆 / +4605.6% | 166筆(59%) / -1633.7% |
| golden_cross_scaleout | 887 | 316筆 / +11474.0% | 571筆(64%) / -6568.0% |
| atr_breakout | 241 | 94筆 / +3584.0% | 147筆(61%) / -1672.8% |
| breakout | 290 | 101筆 / +1598.6% | 189筆(65%) / -1019.4% |

**按筆數看，濾網判斷方向是對的**——5支策略被移除的交易裡59%~65%都是賠錢的，不是隨機
亂砍，代表regime/MA240濾網真的在辨識「這筆該不該進場」。**但按總報酬金額看，移除的
賺錢交易合計金額反而比賠錢交易還大**(例如chip_momentum移除的191筆賺錢交易加起來
+5409.8%，比285筆賠錢交易的-2678.4%還多超過一倍)——原因是這幾支策略「靠少數幾筆大
波段撐報酬」(CLAUDE.md裡反覆記錄過的既有模式)，濾網雖然多殺賠錢單(筆數上)，但也不
可避免會誤殺少數幾筆貢獻巨大的win(金額上)，這就是為什麼獲利因子/回撤變好、但總報酬
會往下掉的真正原因——不是濾網判斷錯了，是頻率換品質的必然取捨。

## 2026-08-16：斷路器拿掉「自己也跌破均線」的AND條件(config.circuit_breaker_own_ma_period=None)

起因是使用者發現「隊長」群組(2454聯發科/2408南亞科/3450聯鈞/3189景碩/3037欣興/3443創意/
6239力成/6531愛普/7769鴻勁/8046南電/3680家登/6187萬潤/6640均華/6903巨漢/3595山太士這
15檔，多數同屬產業代碼24半導體設備/封測/基板)2026年5月起幾乎每支策略都在賠錢。查證後
發現這15檔集中在同一個產業，2026年6-7月這個產業經歷了同步性劇烈修正(產業寬度從5月的
30%飆升到7月底97%~98%，斷路器持續啟動6/8~6/17跟7/9~8/7)，多數股票其實5月至今是大漲的
(南亞科+117%、景碩+63%等)，8月已經回升——是主升段中的一次同步性中繼修正，不是結構性
反轉。

**量化斷路器實際擋下率發現了一個結構性問題**：`golden_cross_scaleout`/`trend_
following`/`long_swing`/`atr_breakout`/`breakout`這5支策略在隊長組上的斷路器擋下率
是**0%**(146筆BUY訊號只擋掉8筆，且那8筆全部是chip_momentum/trust_momentum貢獻的)。
原因是斷路器原本的AND條件("全市場同產業≥60%跌破月線" AND "這支股票自己也跌破月線")
要求股票自己也跌破均線，但這5支策略的進場條件本身就要求「站上」某條均線(創新高/均線
交叉)才會觸發BUY——等到訊號真的觸發時，股價通常已經站回去了，兩個條件幾乎互斥。這
跟`atr_breakout`舊docstring早就記錄過的個別案例(10年355次BUY、擋下率0%)是同一個問題，
只是這次發現不只atr_breakout一支，是整組價格/均線類策略共通的結構性盲點。

**測過的兩個方案**：
- **拉長own_ma_period(例如60/120日)**：沒用，擋下率只從0%爬到0.2%~3.5%，見
  `scripts/backtest_circuit_breaker_own_ma.py`。原因同上——不管均線拉多長，這幾支策略
  「動能確認」型的進場條件觸發時，股價幾乎都已經站上均線了。
- **乾脆拿掉own MA這道AND條件，純看產業寬度(own_ma_period=None)**：有效——隊長組
  擋下率從0%升到38.3%，`long_swing`獲利因子從0.79(淨虧)翻正到1.39，`trend_following`
  虧損減半；全觀察清單10年整體只犧牲3~4%總報酬，獲利因子幾乎沒變。**但代價真實存在**：
  查了3711日月光投控2026-04-02的trend_following訊號(斷路器加AND條件時最初要保護的
  原始案例：全市場半導體寬度觸發但3711自己沒破月線)，在純寬度版本下會被誤擋，而這筆
  實際賺了**+30.7%**——使用者看過這個具體代價後，仍確認接受(隊產業性系統重挫的整體
  保護 > 少數逆勢股好單被誤殺)。

**已採用**：`config.json`的`circuit_breaker.own_ma_period`改成`null`(對應`config.
circuit_breaker_own_ma_period: int | None`，None代表拿掉AND條件)，`config.py`/
`circuit_breaker.py`(`is_buy_suppressed`)/`watchlist_view.py`(`build_paper_trades_
for_symbol`)都已經改成讀這個獨立參數(原本跟`breadth_ma_period`共用同一個20日均線，
2026-08-16拆開)。`run_live.py`兩處呼叫`is_buy_suppressed`的地方也已經改用新參數。
`bullish_divergence`/`capitulation_reversal`本來就在`CIRCUIT_BREAKER_EXEMPT_
STRATEGIES`裡完全跳過檢查，不受這次改動影響。

**這次也順便補了一個發現的文件缺口**：`atr_breakout`/`breakout`/`golden_cross_
scaleout`/`chip_momentum`/`trust_momentum`/`long_swing`這6支策略的class docstring
(dashboard「策略邏輯」頁籤顯示的說明文字)只有inline參數註解提到`require_long_regime`/
`require_above_long_ma`/`volume_alert_scaleout`，docstring本身完全沒提到——而且docstring
裡的「斷路器」段落全部還在描述舊的AND條件行為，這次AND條件拿掉後這幾段描述變成錯的，
不只是不完整。已經一併更新這6支的docstring，補上regime/MA240/volume_alert_scaleout
的說明，並修正斷路器描述成現行的「純看產業寬度」。`capitulation_reversal`補上`loss_
cooldown_days`說明。之後每次改動策略邏輯或斷路器機制，記得同步檢查class docstring
(不是只改inline註解)，這是使用者這次發現的一個容易漏掉的地方。

## 2026-08-16：月營收年增率濾網正式接進策略(require_revenue_growth)

前面幾則記錄的營收年增率濾網一直只是`scripts/backtest_revenue_growth_filter.py`裡
「事後過濾BUY事件」的驗證方式，沒有真正寫進策略程式碼。使用者用全觀察清單(51檔，
不是挑過的20支下跌股樣本)重新確認效果後，正式接進來了：

- **`chip_momentum`/`trust_momentum`/`golden_cross_scaleout`/`atr_breakout`/
  `breakout`這5支策略新增`require_revenue_growth`參數**(現行config.json:True)+
  `revenue_growth_min_pct`(現行:0.0)——額外要求月營收年增率(`revenue_yoy_growth`)
  >=這個門檻才准進場，缺資料時當NaN一律「未知不擋」。`long_swing`維持不加(理由：
  20支已知下跌股樣本上這個濾網反而讓它變差，它已經有自己的regime濾網處理這個場景，
  詳見前面「2026-08-16：月營收年增率濾網回測結果」那則)。
- **全觀察清單10年重新驗證(config現行參數，即疊加了regime/MA240/volume_alert_
  scaleout之後再加營收濾網)，5支全部獲利因子提升**：chip_momentum 3.47→4.06、
  trust_momentum 5.37→5.49(總報酬只小輸24%)、golden_cross_scaleout 2.59→2.81、
  atr_breakout 3.29→3.65、breakout 3.00→3.69(總報酬幾乎沒掉，-9%)、long_swing
  3.19→3.73(但這支決定不採用，見上)。全觀察清單數字比只看20支下跌股樣本更有說服力，
  是這次改變推薦範圍的原因(原本只推薦4支，現在5支都採用)。
- **資料管線**：新增`db.attach_monthly_revenue_growth()`(月營收年增率接到bars上，
  已處理FinMind公告日+10天緩衝的look-ahead，2026-08-16稍早那批已經寫好)這次接進所有
  會實際跑`STRATEGY_REGISTRY[name].evaluate()`的production呼叫點：`daily_update.
  add_symbol_to_watchlist`(新股票立刻算排除清單)、`watchlist_view.
  build_strategy_recommendations_for_symbol`(買進/賣出策略訊號表格)、`watchlist_
  view.build_paper_trades_for_symbol`(模擬交易紀錄)、`scripts/recompute_strategy_
  selection.py`、`scripts/backtest.py`、`scripts/run_live.py`的`build_daily_bars_
  with_today`(盤中即時通知，`run_batch.py`因為本來就跳過全部`NOTIFIABLE_STRATEGIES`
  不需要接)、`dashboard/app.py`的`_compute_track_record_for_symbol`(策略歷史勝率
  參考表格)。`build_overview_row_for_symbol`(總覽表格的RSI/MACD/KD等指標)不需要，
  它不呼叫任何策略的`evaluate()`。
- 已重跑`recompute_strategy_selection.py`，17檔股票的排除清單有變化(疊加營收濾網後
  交易頻率進一步下降，跟regime/MA240那次同樣的「樣本掉到門檻以下」副作用，不代表
  這17檔表現突然變差)——後續處理見下一則。

## 2026-08-16：MIN_TRADES_OVERRIDES拿掉，統一改用MIN_TRADES_FOR_RANKING=5

使用者看到8299群聯的`breakout`明明89%勝率、獲利因子52.3、幾乎不虧損，10年只有9筆
(後來因為加了營收濾網掉到6筆)卻被排除，質疑「樣本筆數被壓得太低，十年才六筆有點扯」，
要求乾脆拿掉樣本門檻。

**查證後發現完全拿掉有具體風險**：只看平均報酬/加總報酬/獲利因子三個數值門檻、不管
筆數的話，全觀察清單有3組策略/股票組合**只有1筆交易**就會通過數值門檻(atr_breakout
on 7769鴻勁+66.2%、capitulation_reversal on 6903巨漢+90.3%、trust_momentum on
3552同致+96.0%)——這些是單筆歷史巧合，不是驗證過的優勢，完全拿掉門檻等於讓系統拿
丟硬幣等級的證據當推播依據，這正是當初設樣本門檻要避免的事。另外還有10組是2~5筆的
邊緣案例。

使用者看過這個風險後，選擇**統一降到5筆**(不是完全拿掉)——理由：這是`capitulation_
reversal`當初就驗證過合理的下限(「單日重挫+爆量」是罕見事件，5筆門檻讓22檔裡有10檔
通過、合併勝率62.7%/獲利因子6.67，是目前所有策略生效後數字最好的一支)，比15筆(或
2026-08-16之前累積出來的個別6~10筆override)寬鬆很多，但仍保留最基本的統計防線，
不會讓1~2筆巧合的案例通過。

**已採用**：`strategy_selection.py`的`MIN_TRADES_FOR_RANKING`從15改成5，**拿掉整個
`MIN_TRADES_OVERRIDES`字典**(原本long_swing 8、capitulation_reversal 5、
atr_breakout/chip_momentum 6、trust_momentum/breakout 10、golden_cross_scaleout
8這些per-strategy設定全部刪除，統一用5)。`should_disable()`的簽名也跟著簡化，不再
接受`strategy_name`參數(這個參數存在的唯一目的就是查per-strategy override，拿掉
override後這個參數變成死碼，一併移除，呼叫端`compute_disabled_strategies()`/
`scripts/recompute_strategy_selection.py`都已同步更新)。已重跑`recompute_strategy_
selection.py`，18檔股票的排除清單有變化(多數是原本因樣本不足被排除的策略現在重新
被納入評估，8299的breakout確認已經不再排除)。

**這是這次濾網疊加後重新校準的結果，不是「以後每次濾網一改就無限調降下去」的先例**——
下次如果又疊加新濾網、交易頻率又進一步下降，要重新評估「5筆」這個下限還適不適合，
不是理所當然繼續往下降；如果哪次評估發現5筆已經開始出現不可靠的雜訊案例，也要有
心理準備往上調，不是只會單向放寬。

## 2026-08-16：使用者質疑「整體報酬掉很多」——量化這一整輪濾網疊加的真實代價

用`scripts/backtest_full_session_impact.py`把這次session開始前(commit 6743428)的
5支策略(chip_momentum/trust_momentum/golden_cross_scaleout/atr_breakout/breakout)
params vs 現行params，套用在完整51檔觀察清單上重新回測：**10年5支加總報酬
+32188.5%→+26104.0%(-18.9%)**，但交易筆數同時砍了56%(4282→1867)，每支策略的獲利
因子全面提升(例如chip_momentum 1.71→3.63)、最大回撤全面腰斬或更多——是用頻率換
品質。**2026 YTD加總報酬+3051.4%→+3119.8%(+2.2%，反而沒變差)**，唯一今年真的
變差的是trust_momentum(regime濾網讓交易頻率下降的副作用，前面已記錄過)。

## 2026-08-16：營收年增率濾網能不能取代regime濾網——沒有比較過，測了之後確認不能

使用者問「營收濾網取代regime濾網，有比較過嗎」——之前的營收濾網backtest(見前面
「月營收年增率濾網回測結果」那則)一直只測「regime已經疊加之上，營收濾網再加上去有
沒有增量效益」，沒有單獨測過「只用營收、完全不開regime」。用`scripts/backtest_
regime_vs_revenue_filter.py`(現行params為base，只切換require_long_regime/
require_above_long_ma/require_revenue_growth三個開關做四組對照)測了：

**不能乾淨取代，分兩種情況**——用20支已知下跌很兇股票的獲利因子當標準(這就是regime
濾網原本要解決的場景)：
- `chip_momentum`/`trust_momentum`/`golden_cross_scaleout`這3支，regime做了大部分
  防護工作，只開營收效果差很多(`golden_cross_scaleout`只開營收0.64幾乎跟完全不濾
  0.68一樣爛，等於沒防到；只開regime有0.92)。這3支拿營收換掉regime會讓「見頂反轉
  後一路撿一路賠」的問題重新跑回來，不能取代。
- `atr_breakout`/`breakout`這2支剛好相反，只開營收在下跌股樣本上跟只開regime差不多
  甚至略好(atr_breakout: 1.03 vs 1.01；breakout: 1.24 vs 1.24)，全觀察清單10年代價
  也更低(atr_breakout只開營收5227.9 vs 只開regime4786.5)——這2支如果真要精簡成
  只用一種濾網，營收確實更便宜。但即使如此，兩者疊加還是全面最好的一組(獲利因子最高、
  回撤最小)，不是regime跟營收互相打架，是兩道濾網各自抓到不同案例，疊加沒有白費。
  **沒有調整config.json**，這純粹是回答使用者的比較問題，不是要精簡濾網的決定。

## 2026-08-16：進場濾網加嚴後，出場放寬能不能換更高報酬——9支策略全部測過

使用者提議「進場設這麼多濾網了，出場是不是可以放寬一點」。第一輪(`scripts/backtest_
wider_exit_stops.py`)只測了這次session有新增regime/MA240/營收濾網的5支，使用者
質疑「不是有九個策略，怎麼沒有全測」——查證後確認9支NOTIFIABLE_STRATEGIES(見
`notifier.py`)只測了5支是漏測，不是這5支以外真的不需要測，補了第二輪
(`scripts/backtest_wider_exit_stops_remaining4.py`)涵蓋剩下的`trend_following`/
`long_swing`/`bullish_divergence`/`capitulation_reversal`。全觀察清單10年+2026YTD
兩個範圍比較，固定進場條件不動，只拉寬出場停損寬度：

**已採用(config.json已更新，pull到這個commit要重跑`recompute_strategy_selection.py`)**：
- `atr_breakout`：`stop_pct` 0.15→**0.25**。10年15%→20%→25%加總報酬4242→5578→8057、
  獲利因子3.82→4.23→5.40同步變好，是乾淨的贏(不是單純放大波動)。
- `breakout`：`atr_multiplier` 2→**3**。10年2→2.5→3倍總報酬3555→3618→3709、獲利因子
  3.60→3.66→3.79同步小幅變好，回撤幾乎沒惡化，YTD也沒變差。
- `trust_momentum`：剩餘半倉`stop_pct` 0.15→**0.20**。10年獲利因子5.63→6.73、YTD
  1.50→2.09都變好；25%就過頭(YTD轉虧、樣本剩7筆)，只採用20%這一檔。
- `long_swing`：`atr_multiplier` 3.5→**4.5**。10年加總報酬9173.2→10806.6、獲利因子
  3.19→3.99；YTD同向(獲利因子4.33→5.59)，回撤還收斂(-156.1→-112.4)，沒有拉鋸。
- `bullish_divergence`：剩餘半倉`stop_pct` 0.15→**0.25**。10年加總報酬3394.6→5331.8、
  獲利因子1.71→2.34；**更關鍵的是現行15%在2026YTD其實是虧損中(加總報酬-81.0%、
  PF0.78)，拉寬到25%讓YTD轉正(+40.6%、PF1.13)**，兩個時間窗口方向一致。

**測過沒採用**：
- `golden_cross_scaleout`：10年拉寬到25%總報酬7062→10604、獲利因子2.83→4.42看起來
  很賺，但**2026YTD反而明顯變差**(718.5→547.1→129.0，25%那檔獲利因子還跌到1.55)——
  10年長期是贏的，但今年這種比較震盪的行情下寬停損讓獲利回吐更多。
- `chip_momentum`：剩餘半倉拉寬到25%10年小賺(4905.1→5167.2)但YTD明顯變差
  (379.0→74.1)，同樣的「10年贏YTD輸」拉鋸。拉高`alert_volume_multiplier`(讓爆量
  警示更晚觸發)兩支動能策略10年/YTD一致變差，未採用。
- `capitulation_reversal`：10年15%→25%加總報酬1839.4→2904.8、獲利因子3.66→5.31
  方向一致變好，但**2026YTD反而變差**(30.7→13.9)——不過YTD只有13~14筆，樣本小到
  可能只是雜訊，跟golden_cross_scaleout那種幾十筆的穩定反轉不是同一個可信度，先
  觀望不採用。
- `trend_following`：停損是「進場價-N倍ATR固定不動」(不是移動停損)，拉寬2→3倍ATR
  10年/YTD總報酬跟獲利因子完全打平(7488.9→7485.7、2.21→2.22)，這個停損機制本來
  就不太受寬度影響，沒有調整的價值。

拉寬停損能不能真的換報酬，不是「放寬就一定更好」的單向結論——同一個機制在同一支
策略上，10年跟今年(2026 YTD)常常方向不一致，是否採用要兩個時間窗口一起看，不能
只看10年數字好看就決定。已重跑`recompute_strategy_selection.py`，16檔股票的排除
清單有變化。

## 2026-08-16：模擬交易紀錄頁籤crash修正——own_ma_period=None沒有處理乾淨

dashboard「訊號紀錄」頁籤的「模擬交易紀錄」表格丟`ValueError: window must be an
integer 0 or greater`整個壞掉。原因：2026-08-16較早把斷路器`circuit_breaker.
own_ma_period`改成`None`(拿掉「自己也跌破均線」AND條件、純看產業寬度)時，
`circuit_breaker.is_buy_suppressed()`有正確處理`None`，但`watchlist_view.py`的
`build_paper_trades_for_symbol()`裡有一份獨立重寫的同類邏輯(要回放歷史上「當時」
的斷路器狀態，不能直接呼叫只看「當下最新一天」的`is_buy_suppressed()`)，沒有跟著
更新，直接執行`merged["close"].rolling(None).mean()`——pandas看到`None`當window
直接丟例外。只要股票有掛產業代碼(絕大多數都有)就會觸發，不是特定股票的問題，也不是
暫時性的。

**已修正**(`src/stocks/watchlist_view.py`)：`own_ma_period`是`None`時完全跳過自己
均線這道檢查，`_buy_suppressed()`只要產業寬度斷路器on就直接判定擋下，跟
`circuit_breaker.is_buy_suppressed()`的邏輯一致，不是繞過crash的權宜之計。補了
`tests/test_watchlist_view.py`的`test_build_paper_trades_own_ma_period_none_
suppresses_on_breadth_alone`——用一支從未跌破自己均線的股票驗證：不只是不crash，
BUY確實被純產業寬度擋下來(證明修好的是純看寬度的邏輯本身)。

## 2026-08-16：Gemini建議放寬排除門檻(平均報酬>2% AND 獲利因子>1.5)——查證後採用

使用者轉述Gemini建議「把門檻放寬為平均報酬>2% AND 獲利因子>1.5(現行:4.0%/2.0)，
這個區間內的策略上線實戰時績效最不容易變形(robust)」。這個說法本身沒有針對這份
資料驗證過，不能只憑聽起來合理就採用，用`scripts/backtest_looser_ranking_
thresholds.py`對現行觀察清單全部459個(策略,股票)組合實測：

- **現行4%/2.0排除291個、保留168個。放寬到2%/1.5後，有27個組合會從排除變保留**，
  全部樣本數都>=11筆(最小的是chip_momentum n=11、breakout n=12)，不是之前
  MIN_TRADES_OVERRIDES查證時發現的1~2筆巧合等級，沒有重新引入雜訊風險。
- **但這27個裡17個集中在`trend_following`一支策略**(該策略51檔裡從10檔保留變
  27檔保留，接近三倍)——查看這17檔的數字，多半獲利因子已經是2.0以上(甚至到
  3.20)，只是平均報酬卡在2%~4%之間被現行門檻擋下，樣本數也是全表現裡最大的一批
  (n=50~75)。判斷是`trend_following`本身的樣貌就是「靠大量中等勝率(26%~39%)、
  中等單筆報酬堆出總報酬」，4%平均報酬門檻對這種樣貌天生不利，不是這些股票真的
  比較差。其餘10個(golden_cross_scaleout/long_swing/bullish_divergence各幾檔)
  樣本數15~30筆，看起來是真實但相對溫和的邊緣案例。
- 效果高度集中在單一策略、不是均勻分散在9支策略上，使用者看過這個集中效應後
  仍確認採用。

**已採用**：`strategy_selection.py`的`MIN_AVG_RETURN_PCT`4.0→2.0、
`MIN_PROFIT_FACTOR`2.0→1.5，`MIN_TOTAL_RETURN_PCT`(50.0)跟`MIN_TRADES_FOR_
RANKING`(5)維持不變。已重跑`recompute_strategy_selection.py`，19檔股票的排除
清單有變化。

## 2026-08-16：atr_breakout十年只剩204筆——拆解濾網疊加+停損拉寬各自的影響，停用MA240

使用者質疑「atr_breakout十年筆數少的不合理，肯定是濾網太緊」。用`scripts/backtest_
atr_breakout_entry_ablation.py`拆解，發現筆數變少其實是兩個各自獨立的原因疊加，
不是單一問題：

- **完全不設任何進場濾網時基準是532筆**(只留唐奇安通道突破本身，固定現行stop_pct=
  0.25)。四道進場濾網(require_weekly_trend/require_long_regime/require_above_
  long_ma/require_revenue_growth)疊加式加上去：532→319(+週線趨勢，-40%)→267
  (+regime，再-16%)→245(+MA240，再-8%)→204(+營收，再-17%)。單獨拆開看每道各自
  的殺傷力(相對於532)：週線趨勢確認自己就砍40%，其次regime(-37%)、MA240(-30%)、
  營收(-24%)——四道濾網高度重疊(本質上都在問「是不是長期多頭」)，疊加時邊際效果
  遞減，不是1+1+1+1直接相加。
- **這輪剛採用的停損拉寬(0.15→0.25)又獨立砍掉一批**：286→204(-29%，四項進場濾網
  固定不動)，這跟進場濾網完全無關，是停損放寬讓每筆抱更久、同一段10年時間裡能
  進場的次數自然變少的機制性副作用，不是訊號變嚴——而且這段總報酬是明顯變好的
  (4242→8057，+90%)，不是筆數換來的代價。
- 532筆(不設濾網)→204筆(現行)的-62%，是進場濾網(532→286，-46%)跟停損拉寬
  (286→204，再-29%)兩個原因加總，不是單一原因。

**已採用**：`atr_breakout`停用`require_above_long_ma`(MA240)——這是四道進場濾網裡
邊際貢獻最薄弱的一道：疊加時只多貢獻8%的筆數縮減(267→245)換取獲利因子4.86→5.01
這一點提升；單獨開啟時總報酬11604.9還輸給單獨開regime的11550.4，PF卻明顯較差
(3.94 vs 4.49)，本質上跟`require_long_regime`高度重疊，是同一種「長期多頭位階」
判斷。已重跑`recompute_strategy_selection.py`。`require_weekly_trend`/
`require_long_regime`/`require_revenue_growth`維持開啟，沒有停用理由(各自邊際
貢獻都比MA240明顯)。

## 2026-08-17：prune_signal_events()時區不一致bug——本機時間vs SQLite UTC時間對不上

驗證前一批改動時測試意外抓到：`test_prune_signal_events_deletes_only_records_older_
than_retention`突然失敗(該刪的90天前舊訊號沒被刪掉)，跟這次改動完全無關，是`db.py`
的`prune_signal_events()`本來就有的潛藏bug，剛好被系統換日期(2026-08-17)踩到。

原因：寫入`signal_events.ts`用Python的`datetime.now()`(本機時區，台灣UTC+8)，但
`prune_signal_events()`刪除門檻用SQLite的`datetime('now', '-90 days')`——SQLite的
`'now'`是UTC時間，兩邊時鐘差8小時。多數時候8小時的落差被90天門檻蓋過去沒事，但當
兩邊算出來的「日期」剛好落在同一天時(這次踩到的狀況)，比較會退化成單純比字串：
Python寫入的ts用`'T'`分隔日期跟時間(`2026-05-18T00:20:42`)，SQLite算出來的門檻用
空白分隔(`2026-05-18 16:20:42`)，`'T'`(ASCII 84)比空白(ASCII 32)大，導致該視為
「比較舊」的ts被誤判成「沒有比較舊」，不會被刪除。實際影響：`signal_events`(訊號
歷史紀錄)的3個月保留機制在特定時間點執行`daily_update`時可能不會準時清掉超過90天的
舊紀錄，不影響任何交易邏輯或通知內容，純粹是清資料表機制沒有100%準時生效。

**已修正**：`prune_signal_events()`改成用Python的`datetime.now() - timedelta(days=
retention_days)`算門檻(跟寫入ts用同一個時鐘、同一種isoformat()字串格式)，不再依賴
SQLite的`datetime('now', ...)`，兩邊統一用本機時間，不會再有時區或分隔字元不一致的
問題。

## 2026-08-17：觀察清單股票數變多後dashboard變慢——9支「策略」的evaluate()迴圈改成
numpy位置索引，減少4~6倍時間

使用者反應股票數變多後dashboard明顯變慢。cProfile量測`build_strategy_recommendations`
(49檔)找到根本原因：`chip_momentum`/`trust_momentum`/`golden_cross_scaleout`/
`atr_breakout`/`breakout`/`trend_following`/`long_swing`/`bullish_divergence`/
`capitulation_reversal`這9支需要逐bar維護部位狀態(position/stop等)的策略，內部迴圈
全部寫成`for t in bars.index: ... series[t] ...`——`series[t]`是label-based lookup
(`DatetimeIndex.get_loc()`)，逐bar呼叫十幾次、乘上2400+個bar、乘上9支策略，profiling
量到這類lookup占了`evaluate()`總時間將近8成(734743次呼叫、13秒中的絕大部分)。

**已修正**：全部9支策略改成迴圈前用`.to_numpy()`把用得到的Series轉成array，迴圈內
改用`for i, t in enumerate(bars.index): ... arr[i] ...`位置索引——邏輯完全不變，只是
indexing方式從label-based改成positional，兩者理論上該給出完全相同的結果。**每一支
修改後都寫了獨立的old-vs-new比對腳本**(從git HEAD取出修改前的版本、對同一組合成
K棒資料、跑過該策略所有stop_mode/entry_mode組合，逐筆event—by—event比對tuple完全
相等)，涵蓋了原本測試覆蓋不到的分支(例如atr_breakout的tiered_pct/two_stage、
bullish_divergence跟capitulation_reversal的structural+enable_tiered_profit)——不是
只靠現有單元測試碰運氣，是每個stop_mode組合都對過。全套295個單元測試也全部通過。

實測結果(全觀察清單49檔)：`build_strategy_recommendations`(買進/賣出策略訊號，
每30秒自動刷新)4.72s→1.12s，`build_paper_trades`(模擬交易紀錄)7.61s→1.20s，
`recompute_strategy_selection.py`(49檔×9策略全跑)2.9s。重跑`recompute_strategy_
selection.py`確認排除清單結果**完全沒變**(0個變動、48個維持不變)——不只是自己寫的
合成測試資料驗證過，連真實資料庫套用完整策略參數也是100%行為不變，不是巧合通過測試
而已。

其餘10支「指標訊號」類策略(bollinger/ma_crossover/macd_strategy/rsi_strategy/
kd_strategy/ma_trend/ma_alignment/volume_anomaly/institutional_streak/price_alert/
rsi_mean_reversion)也是同樣的`series[t]`寫法，但這些不在dashboard最常呼叫的
`build_strategy_recommendations`/`build_paper_trades`熱路徑上(只在批次/即時指標
tier才會跑到)，這次沒有一併優化——如果之後這幾支也覺得慢，可以用同一套手法(numpy
array位置索引+old-vs-new比對驗證)處理。

## 2026-08-17：dashboard整個卡死不動——sj.Shioaji.login()網路異常時會無限期卡住，無timeout

使用者反映dashboard很多頁面show不出來，一開始以為是前端渲染問題(切頁籤/點群組後畫面
變空白)，但使用者確認「重新整理也沒用，感覺被什麼卡住了」——這代表整個process真的卡死，
不是單一session的前端狀態問題(新的session/瀏覽器分頁會撞到同一個卡住的呼叫，一樣沒用)。
使用者去看實際跑dashboard的terminal，發現完全停住不再輸出任何東西(不是報錯，是真的沒有
新的log行)。

**根因**：查`shioaji`套件`sj.Shioaji.login()`的簽名，**完全沒有timeout參數**(`kbars()`
倒是有內建`timeout=30000`ms)。`ShioajiClient.connect()`裡直接同步呼叫這個`login()`——
如果網路/Shioaji伺服器端有任何異常，這個呼叫可能無限期卡住不回傳也不拋例外。這個呼叫
在dashboard的`_fetch_today_intraday()`(「今日走勢」小圖，每次cache miss都會現場連線)
跟`run_live.py`的`ensure_connected()`重試迴圈裡都是**同步呼叫、卡在主執行緒**——一旦
卡住，整個dashboard/整個即時監控程式就會完全停住，沒有任何錯誤訊息或log，因為Python
根本還在等待那個從未回傳的函式呼叫，連例外都還沒發生。重新整理網頁沒用，是因為新的
session一樣會呼叫到同一個(可能仍然異常的)Shioaji連線，重新卡住一次。

**已修正**：`ShioajiClient.connect()`改成用`concurrent.futures.ThreadPoolExecutor`把
`self.api.login(...)`包進背景執行緒，`future.result(timeout=CONNECT_TIMEOUT_SECONDS)`
(現行:15秒)逾時就拋`ConnectionError`，不再無限期等待——`executor.shutdown(wait=False)`
確保就算背景那個執行緒真的卡住不回來，這裡也不會跟著等它，卡住的執行緒變成一個
不影響任何人的孤兒執行緒，換到的是「呼叫端最多等15秒就能拿到明確的失敗」而不是「整個
process永遠卡死」。這個修正是在`ShioajiClient`這一層做，不是個別呼叫端各自加timeout，
所以三個呼叫點都自動受益：`run_live.py`的`ensure_connected()`本來就有`except Exception:
continue`重試迴圈(現在才真的能被觸發，不然卡住的話連exception都等不到)、dashboard的
`_fetch_today_intraday`呼叫端本來就有`except Exception`降級成「今日走勢欄位暫時顯示
尚無盤中資料」的警告(同樣是有這層防護、但卡住的話一樣永遠等不到例外觸發)、
`run_batch.py`本來完全沒有try/except，改完後頂多是清楚的崩潰+traceback，不是無聲卡死。

新增`tests/test_shioaji_client.py`兩個測試：`connect()`在login正常快速回傳時行為不變
(這是第一個真正測試`connect()`本體邏輯的測試，之前的測試都是monkeypatch整個`connect`
方法繞過它)，以及login卡住超過逾時時間會正確拋出`ConnectionError`(用極短的逾時時間
0.05秒測試，不用真的等15秒)。297個單元測試全過。

**這個bug只有在網路/Shioaji伺服器端真的出現異常時才會觸發**，不是每次都會卡——這個
修正是為了「以後再遇到同樣的網路異常時，不會整個卡死，而是逾時後優雅降級」，不是保證
網路異常本身不會再發生。

**後續：只修login()還是卡，第二個卡死點是`fetch_kbars()`**——上面的修正上線後，使用者
重啟process，dashboard**仍然**完全卡死(process CPU時間趨近於0且不再增加，代表卡在某個
系統呼叫在等，不是在算東西；`Get-CimInstance`確認process command line正常、port也還在
監聽，只是這個session的執行緒卡住)。查證卡住當下是盤中(09:00-13:30內)，dashboard的
`_render_watchlist_table_live`每30秒會呼叫`_fetch_today_intraday()`→
`client.fetch_today_kbars(list(symbols))`([shioaji_client.py](src/stocks/shioaji_client.py))，
這個函式**逐檔**對觀察清單(50+檔)呼叫`self.api.kbars(...)`，只有`except Exception:
continue`——**跟`login()`同一種SDK缺陷**：文件上`kbars()`宣稱有`timeout=30000`ms內建
逾時，但這次證實網路異常時這個逾時不保證被遵守，只要其中一檔卡住不回應，整個迴圈(進而
整個session、讓看到同一個process的所有使用者)就會無限期卡死，不會如文件宣稱的最多等
30秒。

**已修正**：`fetch_kbars()`本身也包上同一套`ThreadPoolExecutor` + `future.result(timeout=
KBARS_TIMEOUT_SECONDS)`(現行:20秒)逾時保護，逾時拋`ConnectionError`，讓`fetch_today_
kbars()`既有的`except Exception: continue`能正常跳過這一檔、繼續下一檔，不會卡死整個
迴圈。修在`fetch_kbars()`這個底層方法上(不是只包`fetch_today_kbars`外層)，之後如果有
其他呼叫端用到`fetch_kbars`也會自動受益，跟`connect()`當初的修法同一個設計原則。新增
`tests/test_shioaji_client.py`的`test_fetch_kbars_raises_connection_error_when_kbars_
call_hangs_past_timeout`測試(用`login()`那個測試同一套手法：monkeypatch極短逾時時間，
不用真的等20秒)。298個單元測試全過。

**這次的教訓**：Shioaji SDK文件宣稱的`timeout`參數(不管是`login()`沒有、還是`kbars()`
宣稱有)在網路異常的情況下都不能單方面信任——`ShioajiClient`裡任何一個會實際打網路的
方法，只要還沒包過`ThreadPoolExecutor`逾時保護，都可能是下一個卡死點。目前
`subscribe_ticks()`(訂閱tick)、`disconnect()`(`api.logout()`)還沒有包這層保護——
`subscribe_ticks`只在`run_live.py`啟動時呼叫一次(不在每30秒的熱路徑上，衝擊範圍小)，
`disconnect()`調用頻率也低，兩者風險都遠低於`fetch_kbars`(dashboard每30秒對50+檔跑一次)，
這次沒有動，但如果之後又遇到類似的無聲卡死，先檢查這兩個是不是下一個未上鎖的缺口。

## 2026-08-17：觀察清單移除23支未分組股票+發現本機月營收資料是0筆

順手把觀察清單裡從沒被分進任何自訂群組的23支股票移除(2026-08-16那批基本面濾網研究樣本
8444/2929/4426/8437/4174/8044/1340/2239/3552/4529/8429/2726/1338/1565/4552/4416/8450+
00664R反向ETF+更早加的6806/2314/4763/5904/6763)，軟刪除(is_watchlist=0，歷史資料保留)，
只留原本已分組的28支核心持股，`data/watchlist_shared.json`已重新匯出同步。

順便查了這28支在這台電腦上的`monthly_revenue`/`industry_code`覆蓋率，**發現一個這次才
浮出來的資料缺口**：這28支股票的`monthly_revenue`表**是0筆，一支都沒有**。原因跟三大法人
歷史回補當初踩過的坑類似——**`import_watchlist_snapshot()`(跨機器透過`watchlist_shared.
json`同步觀察清單)只同步代號/名稱/市場/排序/群組，完全不會觸發任何歷史資料回補**(價格/
籌碼/估值/月營收/產業代號)。這28支股票會出現在這台電腦的觀察清單裡，是透過git同步
`watchlist_shared.json`進來的，不是在這台電腦上用`add_symbol_to_watchlist()`親自新增
的——後者(`daily_update.add_symbol_to_watchlist()`)才會自動觸發三大法人/估值/月營收/
產業代號的完整回補，前者不會。而月營收這個管線是2026-08-16才加的(比這28支股票加入觀察
清單的時間晚)，所以就算某支股票當初真的是在這台電腦上用`add_symbol_to_watchlist()`加的，
也不會回溯補上月營收——只有「加入當下管線已經存在」的資料才會自動回補。

`config.json`現在`chip_momentum`/`trust_momentum`/`golden_cross_scaleout`/
`atr_breakout`/`breakout`這5支策略都設了`require_revenue_growth: true`，但程式碼是
「缺資料時NaN一律未知不擋」——**代表這台電腦上這道濾網這段時間等於完全沒在生效**，
不是策略邏輯錯，是本機資料沒補齊，跟程式碼行為不一致的地方在資料層，不在邏輯層。

**已修正**：跑`scripts/fetch_market_data.py`幫這28支補齊月營收(0→28支全有)，
`scripts/populate_industry_codes.py`補產業代號(27/28→仍27/28——3595山太士這1支
當時查證(誤)以為是「同產業公司數<10家時該腳本刻意跳過」，**2026-08-19重新查證發現
這個說法是錯的**：`populate_industry_codes.py`的原始碼裡根本沒有這種依樣本數跳過的
邏輯，實際條件只是單純的`info is None or not info.get("industry_code")`——3595
是**整支都不在TWSE/TPEx官方公司名錄(`t187ap03_L`/`mopsfin_t187ap03_O`)裡**，不是
「在名錄裡但同業太少」。詳見下面2026-08-19那則，同一個根因後來在6696身上再次確認)，
並重跑`scripts/recompute_strategy_selection.py`同步月營收濾網真的生效後的排除清單
結果。

**這是一個一般性的規則，不是只有這28支的個案**：**之後只要有新股票是透過
`watchlist_shared.json`跨機器同步(git pull)方式出現在觀察清單裡的(而不是在這台電腦上
親自用dashboard「新增股票」功能加的)，都要記得手動跑`scripts/fetch_market_data.py`+
`scripts/populate_industry_codes.py`幫它補齊三大法人/估值/月營收/產業代號歷史，不能
假設同步進來的股票資料是完整的。**跟本檔案最上面「每台電腦拉新commit後要做的事」
是同一類「git本身看不出來、容易漏掉」的坑，只是這次的觸發條件是「觀察清單股票」而不是
「策略參數」。

**同一批發現：12支股票在這台電腦上`bars_daily`只有5~7筆(2026-08-05才開始累積)**——
3141/6491/2337/3443/3680/6187/6239/6531/6903/7769/3595/6640，正常應該是10年
~2433筆。根因是同一件事的另一面：這12支是透過`watchlist_shared.json`同步進來、
`is_watchlist`已經是1，沒辦法再呼叫`add_symbol_to_watchlist()`補(會被「已經在觀察
清單裡了」擋掉)，需要另外用`detect_market_and_fetch_bars(code, period="10y")` +
`insert_bars_daily()`手動回補。已補完(這12支現在都有完整多年歷史，6903/7769因為
上市較晚分別只有982/433筆，這是正常現象不是回補失敗)。**這12支同時暴露了一個顯示層的
連帶問題**：總覽表格「10日/月線/季線」需要對應天數的資料才算得出來，資料不夠時顯示"—"
是正確行為(不是bug)，只是使用者一開始以為是顯示邏輯壞了，實際上是資料層缺口。

**這批backfill當時聲稱「已重跑`recompute_strategy_selection.py`」，實際上沒有真的
生效**——之後使用者發現`6531`的`atr_breakout`(6筆、100%勝率、+84.1%平均、+504.4%
加總、獲利因子∞無虧損，數字明顯很好)卻被排除，查證後確認：DB裡`6531`的
`disabled_strategies`當時還是9支全部排除(用backfill前只有7筆bars_daily算出來的舊
結果)，不是backfill後應該有的`['capitulation_reversal', 'chip_momentum']`(只有這
兩支樣本<5筆真的該排除)。教訓：**backfill完歷史資料後，一定要實際重新執行
`recompute_strategy_selection.py`並查證結果、不能只是在回覆裡宣稱做了**——已補跑
確認`6531`(及這12支其他股票)的排除清單現在正確反映新的10年歷史。

## 2026-08-17：「今日走勢」小圖跟「目前價位/漲跌」資料來源不一致，會顯示自相矛盾的畫面

使用者發現2383台光電的「今日走勢」小圖看起來在漲，但「漲跌」欄位卻顯示是跌的(綠色)。
查證：小圖(`intraday_line_chart`)是`_fetch_today_intraday()`現場直連Shioaji抓的即時
分K；但「漲跌」/「目前價位」/RSI/MACD/布林通道(`build_overview_row_for_symbol`)讀的
是`bars_5min`表——這張表原本完全依賴`run_live.py`整天掛著背景累積。查`bars_5min`發現
2383今天最後一筆停在10:00，之後就沒有新資料，代表`run_live.py`當時已經停止運作(見下一則)，
兩個欄位各自新鮮度不一致，才會出現視覺矛盾。

**已修正**(`dashboard/app.py`)：`_fetch_today_intraday()`抓到即時分K後，現在會**同時
寫回`bars_5min`**，並把`_render_watchlist_table_body()`裡「先算overview_rows、再抓
intraday_bars」的順序對調成「先抓intraday_bars(順便寫入bars_5min)、再算overview_rows」，
同一次render就能吃到最新資料。這樣兩個欄位真正共用同一份資料來源，不會再互相矛盾；
額外的好處是就算`run_live.py`沒在跑，只要dashboard開著、盤中每30秒自己就會維持
`bars_5min`新鮮，不再完全依賴`run_live.py`這個背景程序。

## 2026-08-17：run_live.py被中止3小時多沒人發現——新增心跳監控機制

上一則發現`run_live.py`在今天10點左右停止運作，一路到使用者13:20自己發現「怎麼沒收到
通知」才注意到。查`logs/run_live.log`：09:29有一次全新連線+訂閱記錄，`bars_5min`最後
寫入10:00，之後log完全沒有輸出。原本懷疑是又踩到Shioaji SDK卡死的bug(跟login()/
kbars()同一類)，但查Windows排程任務`TWStocks-RunLive`的執行結果，**`LastTaskResult`
是`0xC000013A`(STATUS_CONTROL_C_EXIT)**——這個結束碼專指process收到Ctrl+C(或等同的
中止訊號)而終止，不是crash也不是逾時卡死，代表是被手動停掉的，不是bug造成的(使用者
沒有印象自己按過，確切原因不明，但排除了是bug)。

**問題本質**：不管是被中止、crash、還是踩到未來還沒修過的網路卡死bug，`run_live.py`
一旦停止運作，沒有任何機制會主動告知使用者——收不到通知這件事，只能靠使用者自己發現
「今天怎麼這麼安靜」，這次足足晚了3個多小時才發現。

**已新增心跳監控**：
- `run_live.py`主迴圈每個5分K bucket(不管Shioaji連線正不正常，只要迴圈還在跑)都會把
  現在時間寫進`app_settings`表的`run_live_last_heartbeat`這個key(`stocks.notifier.
  RUN_LIVE_HEARTBEAT_KEY`)。跟Shioaji連線狀態(`notify_connectivity("lost"/"restored")`)
  是兩件獨立的事——連線斷線已經有自己的通知，這裡要抓的是「process整支還在不在跑」。
- 新增`scripts/check_run_live_heartbeat.py`：獨立的輕量腳本，跟`run_live.py`生命週期
  完全無關，才能在`run_live.py`真的停止/卡死時還能正常運作去偵測它。只在盤中
  (`is_market_open_now`)才檢查；心跳超過10分鐘沒更新(`STALE_AFTER_MINUTES`，留1個
  bucket的緩衝空間避免單次延遲誤報)就發`notify_connectivity(config,
  "run_live_stalled", ...)`警告，用`run_live_stall_alerted`旗標避免同一次停止期間
  每10分鐘重複轟炸；心跳恢復新鮮時發一次`"run_live_recovered"`並解除旗標，下次真的
  又停止才會再警告。純函式`evaluate_heartbeat()`(不碰DB/Telegram)獨立測試過7種情境
  (從沒收到心跳/已警告過不重複/新鮮心跳/超過門檻/門檻邊界值/恢復通知)。
- 新增Windows排程任務`TWStocks-CheckRunLiveHeartbeat`：每天09:10開始，每10分鐘跑一次
  `check_run_live_heartbeat.bat`，重複4.5小時(涵蓋到13:40，比收盤13:30多留緩衝)。
  09:10(不是09:00)才開始是刻意的：`TWStocks-RunLive`08:55啟動、09:00才會寫下第一筆
  心跳，如果檢查任務比這更早跑，會誤把「昨天的舊心跳」當成「今天停止了」而誤報。
  收盤後(`is_market_open_now`為False)呼叫直接return，不會誤報。
- 305個單元測試全過。

這個機制只能偵測「process整支不在跑」，偵測不到「process還在跑但邏輯錯誤/漏抓某支
股票」這類問題——如果之後想加更細緻的健康檢查(例如「這一輪有沒有實際處理到所有觀察
清單股票」)，這是下一步可以擴充的方向，這次沒有做。

## 2026-08-17：新增scripts/backfill_missing_watchlist_data.py，自動補齊跨機器同步進來
但資料不完整的股票，背景執行不卡dashboard UI

前面幾則(月營收0筆、12支股票bars_daily只有5~7筆)發現的坑，一直是靠人類記得手動跑
`fetch_market_data.py`+`populate_industry_codes.py`——使用者問「兩台電腦增減股票，
另一邊會自動補完嗎」，答案是不會，這次把它自動化。

**設計取捨**：使用者明確要求不要卡UI("在後面慢慢補")——回補歷史資料要花真實網路時間，
接在dashboard載入流程(`daily_update.check_and_update()`)裡的話，剛同步進新股票那一次
打開dashboard會卡住等它補完，等於重蹈今天一整天在修的「卡死」問題。改成完全獨立的排程
腳本(跟`run_live.py`/`run_batch.py`/`check_run_live_heartbeat.py`同一套模式)，跟
dashboard/Streamlit完全無關。

**已新增**：
- `scripts/backfill_missing_watchlist_data.py`：掃描觀察清單每一支股票，`bars_daily`
  筆數<200(`MIN_BARS_DAILY`，正常10年該有~2400筆)才觸發`detect_market_and_fetch_bars(
  period="10y")`回補；三大法人/估值/月營收三項各自獨立檢查是不是0筆，只有真的0筆的
  項目才呼叫對應的FinMind函式(跟`add_symbol_to_watchlist()`同一套容錯慣例，任一個
  失敗不影響其他兩個)。**已經完整的股票不會重新打任何API**，所以排程頻繁執行也不會
  造成額外負擔或觸發FinMind rate limit——大多數時候每一支都已經補過，這次執行幾乎是
  no-op，這是刻意的設計(不是每次全部重抓)。
- 產業代碼部分直接重跑`populate_industry_codes.py`的`main()`(import後呼叫，不是另外
  複製一份邏輯)——這支腳本本身已經是idempotent，成本是2次公司名錄抓取(不是逐檔API
  呼叫)，天天背景跑可以接受，也讓「新同步進來的股票剛好是觀察清單裡第一支這個產業的」
  這種情境自動補上全市場同業覆蓋(供斷路器算產業寬度用)，不用再手動重跑。
- 新增Windows排程任務`TWStocks-BackfillMissingWatchlistData`：每天07:30跑一次(在
  `TWStocks-RunLive`08:55啟動之前)，`backfill_missing_watchlist_data.bat`。
- 實測對這台電腦現有觀察清單跑過一次：正確判斷「價格/三大法人/估值/月營收資料完整，
  沒有需要回補的股票」(因為今天稍早已經手動補過)，產業代碼部分正常重新整理785檔同業
  覆蓋——不是只在測試資料上驗證過，真實DB也跑過確認行為正確。
- 新增`tests/test_backfill_missing_watchlist_data.py`5個測試，鎖住「只補真的缺資料的
  股票、已經完整的不會重新呼叫API」這個核心行為(用`monkeypatch`裝一個一被呼叫就
  `AssertionError`的假函式，證明真的沒有被呼叫，不是只驗證回傳值)。310個單元測試全過。

**這支腳本解決的是「新增」股票的資料缺口，不處理「移除」**——移除是軟刪除
(`is_watchlist=0`)，歷史資料留著沒事，不需要清理，兩者不是對稱的問題。

## 2026-08-17：五個排程任務改成S4U登入方式+StartWhenAvailable，並幫心跳檢查加緩衝期

使用者問「我只要有開機不用登入對吧」——查證後發現不對：`TWStocks-RunLive`/
`TWStocks-RunBatch`/`TWStocks-CheckRunLiveHeartbeat`/`TWStocks-BackfillMissingWatchlist
Data`/`TWStocks-RecomputeStrategySelection`全部五個排程任務的`Principal.LogonType`都是
`Interactive`——這代表只開機、卡在登入畫面不算，一定要實際登入(輸入密碼/PIN/Windows
Hello)才會觸發，不只是這次新增的兩個任務，連原本就有的run_live.py/run_batch.py排程
也是。**已改成`LogonType=S4U`**(不需要存密碼，帳號登入過一次即可在未登入狀態下執行)，
需要系統管理員權限才能改(這個環境本身沒有admin權限，是使用者自己在系統管理員PowerShell
視窗跑指令改的)。

順便查到另一個落差：這次新增的兩個任務(`TWStocks-CheckRunLiveHeartbeat`/`TWStocks-
BackfillMissingWatchlistData`)的`StartWhenAvailable`是`False`，跟原本就有的`RunLive`/
`RunBatch`(`True`)不一致——`StartWhenAvailable=False`代表如果排程觸發時間電腦剛好是
關著的，這次觸發會直接跳過、不會等開機後補跑，要等到明天同一個時間才會再觸發。**已改成
`True`**(同樣需要admin權限，使用者手動執行)，跟另外三個任務一致，開機比平常晚也不會平白
跳過一整天。

**改完之後意外浮出的新問題**：`RunLive`/`CheckRunLiveHeartbeat`都設`StartWhenAvailable=
True`後，開機比平常晚(例如10點才開機)時兩個任務幾乎同時被觸發補跑——但`run_live.py`
啟動需要一點時間(載入設定/連線Shioaji/訂閱報價)，這幾分鐘的空窗如果剛好被心跳檢查
碰到，會誤判成「已經停止」馬上發一次「心跳中斷」警告，等`run_live.py`真正寫下第一筆
心跳、下一輪檢查又馬上發「心跳恢復」——兩則訊息都是誤報，不是真的出問題。

**已修正**(`scripts/check_run_live_heartbeat.py`)：`evaluate_heartbeat()`加一段緩衝期
(`GRACE_PERIOD_MINUTES=10`)——第一次發現心跳不新鮮時只記錄「從現在開始不新鮮」
(新增`app_settings`的`run_live_stale_since`這個key，`stocks.notifier.
RUN_LIVE_STALE_SINCE_KEY`)，不馬上警告；只有再過一輪檢查(約10分鐘後)還是不新鮮，才真的
發`alert_stalled`警告。開機延遲的空窗通常一兩分鐘就會被`run_live.py`自己補上，撐不過
一輪緩衝期就會恢復新鮮，直接判定正常(不會先alert再alert_recovered，是完全不觸發任何
訊息)；真正停止的話會連續兩輪都不新鮮，一樣能在10~20分鐘內抓到，跟沒有緩衝期比只是多等
一輪，跟今天3小時多才發現比起來差距很小。8個單元測試涵蓋新行為(含「開機延遲但心跳準時
恢復，完全不觸發任何警告」這個關鍵情境)，311個單元測試全過。

## 2026-08-17：golden_cross_scaleout改名為golden_cross，這台電腦已跑過DB migration

使用者發現這支策略雖然叫`golden_cross_scaleout`，但`config.json`現行`stop_mode`是
`"pct"`(單一15%移動停損全出)，根本沒有在分批(scaleout)出場，名字誤導。確認後改名：
**內部識別名`golden_cross_scaleout`→`golden_cross`**(類別`GoldenCrossScaleOutStrategy`
→`GoldenCrossStrategy`，檔案`src/stocks/strategies/golden_cross_scaleout.py`→
`golden_cross.py`)，程式碼裡引用的地方(`STRATEGY_REGISTRY`/`STRATEGY_LABELS`/
`NOTIFIABLE_STRATEGIES`/`is_scaleout_strategy()`/`config.json`的`strategy_params`
key/所有backtest腳本/測試)全部同步改名，311個單元測試全過。`stop_mode="ma_scaleout"`
這個分批出場模式本身沒有拿掉，只是現在沒有啟用，這是策略內部的一個參數選項，跟策略
自己的名字是兩件事。

**這支策略歷史已經累積的資料庫紀錄要手動migration，git pull不會自動處理**——
`signal_events.strategy`欄位跟`symbols.disabled_strategies`(JSON陣列文字)裡舊字串
`golden_cross_scaleout`不會自動變成`golden_cross`，這台電腦已經手動跑過：
```sql
UPDATE signal_events SET strategy = 'golden_cross' WHERE strategy = 'golden_cross_scaleout';
UPDATE symbols SET disabled_strategies = REPLACE(disabled_strategies, 'golden_cross_scaleout', 'golden_cross') WHERE disabled_strategies LIKE '%golden_cross_scaleout%';
```
**如果另一台電腦的`data/*.db`也有這支策略的歷史紀錄，pull到這個commit後要在那台電腦上
執行同樣的兩行SQL**——不跑的話，那台電腦上：舊的`signal_events`紀錄的策略欄位還是
`golden_cross_scaleout`(不會跟`STRATEGY_LABELS`等新程式碼對得起來，顯示會出問題)，
`disabled_strategies`裡如果有殘留舊字串，也不會被新程式碼的排除邏輯正確識別(等於
"golden_cross"這個新名字的排除狀態會被當成從沒排除過，下次跑`recompute_strategy_
selection.py`才會覆蓋掉重新算對)。

## 2026-08-18：除權息預告表改用FinMind完整歷史，取代TWSE/TPEx官方「預告表」API

使用者問「近期除權息資料現在有正確嗎」，查證後發現落差比想像中大：`ex_dividend_
schedule`表(2026-08-15新增的除息假停損修正功能用來判斷「今天是不是除息日」)裡當時
只有2筆現行觀察清單股票的紀錄。根因是TWSE/TPEx的「除權息預告表」API(`TWT48U_ALL`/
`tpex_exright_prepost`)**只列出「已公告但還沒發生」的除權息，事件一過期就從清單上
消失，不是歷史紀錄**——這個功能2026-08-15才新增，代表任何除息日早於那天的股票，從
開始抓的那一刻起就已經不在預告表上了，永遠不會被抓到。用FinMind的完整歷史dataset
(`TaiwanStockDividend`)比對，發現觀察清單當時其實已經有26筆2026年的除權息事件，
只捕捉到2筆(6491剛好在功能上線後、除息日之前抓到；2383是還沒發生的未來排定)。

同時查證還發現：CLAUDE.md原本記錄「除權息預告表繼續走TPEx官方API(這個endpoint沒
觀察到SSL問題)」這個假設也不成立——實測連續呼叫`tpex_exright_prepost`時第一次就
撞到跟三大法人/估值當初棄用TPEx官方API同一個已知的SSL憑證問題(Missing Subject Key
Identifier)，只是間歇性的，第二次才成功。

**已採用：`ex_dividend_schedule`的資料來源全面改用`finmind_client.fetch_ex_dividend_
schedule_for_range()`(`TaiwanStockDividend`dataset)**，取代`twse_client`/`tpex_client`
的`fetch_ex_dividend_schedule()`(兩個函式已經整支刪除，不再使用官方預告表API)：
- `daily_update._refresh_ex_dividend_schedule()`：新函式，取代原本分散在
  `_refresh_market_data_twse`(只有上市)跟`_refresh_market_data_tpex`(上櫃)裡的預告表
  呼叫，改成`check_and_update()`裡對整個觀察清單(不分市場，跟月營收同一個模式)呼叫
  一次。**不用**`_fetch_range_per_symbol`那套「上次抓到的日期+1」書籤機制——那個機制
  假設書籤欄位只會往過去累積，但這裡的書籤候選欄位(ex_date)常常是還沒發生的未來
  日期，用它當下次查詢的起點會跳過決議公告時間更早、但除權息日期還沒到的下一輪
  公告(FinMind的start_date/end_date過濾的是決議/公告日期，不是ex_date本身)。改成
  每次都重查整段股價歷史涵蓋的範圍——`check_and_update()`一天最多真的觸發兩次，
  全觀察清單成本很低，INSERT OR REPLACE本身就是idempotent。
- `daily_update.add_symbol_to_watchlist()`：新增股票時原本完全沒有回補除權息(這是
  之前就有的漏洞，不是這次才出現)，這次一併補上，跟三大法人/估值/月營收同一套
  try/except容錯、同樣回補近10年歷史。
- `scripts/fetch_market_data.py`：原本除權息只backfill上市(`twse_symbols`)，上櫃
  股票完全沒有這份資料；改用FinMind後上市/上櫃都補、且能回補過去已發生的歷史事件。
  已經對全觀察清單29檔跑過一次，`ex_dividend_schedule`從3筆補到307筆(10年)，
  2026年的紀錄從2筆補到30筆(含幾筆之前沒注意到的純股票股利事件，例如2313/3189/3363
  在現金股利之外還各有一次股票股利，date跟前面查現金股利時看到的不同)。

**這台電腦已經跑過這次的回補**，如果另一台電腦的`data/*.db`也在用這個除息假停損修正
功能，pull到這個commit後要在那台電腦上執行一次`python scripts/fetch_market_data.py`
補齊(或至少讓下次`check_and_update()`自然跑到——`_refresh_ex_dividend_schedule`
每次都是全範圍重查，不需要额外的一次性腳本，但`fetch_market_data.py`可以立刻補齊
不用等)。這不是`recompute_strategy_selection.py`要處理的範圍(除權息資料沒有任何
策略讀取，只有`run_live.py`的除息假停損修正跟dashboard的「近期除權息」表格用到)。

回補後`ex_dividend_schedule`累積了10年歷史，dashboard的「近期除權息」表格原本沒有
日期下限、會被10年前的舊紀錄洗版，不符合「近期」的標題語意——已加上
`dashboard/app.py`的`EX_DIVIDEND_DISPLAY_SINCE = "2024-01-01"`常數，只在**顯示**
時過濾(2024年至今，含已發生+未來排定)，資料庫本身不截斷、仍保留完整10年歷史。

## 2026-08-19：6696仁新透過watchlist_shared.json同步進來後價格歷史沒真的回補到，
跑`scripts/backfill_missing_watchlist_data.py`補齊；順便修正3595的錯誤根因記錄

pull到c67c71b(觀察清單新增6696仁新)之後，這台電腦的`bars_daily`裡6696只有很少筆
(跨機器同步進來的股票不會自動觸發`add_symbol_to_watchlist()`那套回補，是本檔案最上面
「每台電腦拉新commit後要做的事」同一類坑，只是這次的資料類型是股價本身，不是策略排除
清單)。跑`scripts/backfill_missing_watchlist_data.py`後已補到1787筆(2018-10-08~今天)。
三大法人(842筆)/月營收(97筆)/除權息(4筆)這台電腦本來就有，只有股價這塊當時真的缺——
用`MIN_BARS_DAILY=200`判斷「明顯不足」的門檻，200這個數字對6696這種2018年才有的
股票也適用(不到10年的股票本來就不會有~2400筆，但1787遠遠超過200，不會被誤判成缺)。

**同時發現去年(2026-08-17)記錄的3595山太士「產業代碼查不到」根因寫錯了**：當時記錄
「populate_industry_codes.py本身的設計限制，同產業公司數<10家時刻意跳過」，這次
直接查程式碼原始碼加上實際呼叫TWSE/TPEx公司名錄API驗證，發現**根本沒有這種依同業
數量跳過的邏輯**——`populate_industry_codes.py`的條件只是單純「這支股票代號完全不在
TWSE/TPEx官方公司名錄回應裡」(`info is None or not info.get("industry_code")`)。
6696這次也踩到同一個「跳過」訊息，直接呼叫`twse_client.fetch_company_directory()`+
`tpex_client.fetch_company_directory()`確認：6696、3595都完全不在這兩份官方名錄裡
(不是名錄裡有這支股票但industry_code欄位剛好是空的)。**根因查證確認：查FinMind的
`TaiwanStockInfo`發現兩支的`type`欄位都是`"emerging"`(興櫃股票)，不是正式上市/上櫃**
——TWSE/TPEx的官方公司名錄(`t187ap03_L`/`mopsfin_t187ap03_O`)本來就只涵蓋正式上市/
上櫃公司，興櫃股票不在裡面是預期行為，不是抓取異常。這也一併解釋了另一個這次順便
發現的缺口：這兩支股票的`valuations`表也是0筆——FinMind的`TaiwanStockPER`跟TWSE/TPEx
官方每日估值快照同樣都不涵蓋興櫃股票，這不是backfill腳本的bug，是興櫃股票本來就沒有
官方本益比/殖利率/股價淨值比這類資料可抓，`dashboard`的「目前估值」區塊對這兩支股票
會顯示「沒有估值資料」是正確行為，不用當成待修的缺口。三大法人/月營收/股價這三項
FinMind跟yfinance都有涵蓋興櫃股票，才會補得起來。**這代表這兩支股票的產業代碼、
估值資料都永遠無法補上**，不是「資料還沒準備好，之後重跑會生效」——`circuit_breaker.
is_buy_suppressed()`對`industry_code is None`的處理本來就是直接回傳False(不觸發
斷路器擋單，不是crash)，所以這兩支股票等於永久沒有產業寬度斷路器保護，這是已知、
可接受的限制，不是bug。之後如果又有新股票同樣「查得到公司名錄産業別卻標記失敗」或
「估值一直是0筆」，先查FinMind的`TaiwanStockInfo`的`type`是不是`"emerging"`，不用
假設是抓取失敗或樣本數問題。

## 2026-08-25：新增candlestick_pattern策略(K線組合型態)，新依賴ta-lib——pull後要
`pip install ta-lib`+重跑`recompute_strategy_selection.py`

使用者想把TA-Lib的K線組合型態接進系統當新策略，全過程走了完整的「先驗證、再設計」：
`scripts/backtest_candlestick_patterns.py`對TA-Lib全部61種型態，逐一比對「觸發後
5/10/20天遠期報酬」vs「隨便一天買進」的基準，篩出這批股票上真的有edge的型態(標準：
樣本數>=30、三個天期方向一致、10天edge>=0.4%)——結果跟這個專案一貫的經驗一致，多數
教科書型態(鎚子、吞噬、晨星/暮星、吊人、烏雲罩頂)在這批股票上完全沒有edge甚至方向
猜反，只有4種看漲(**CDLPIERCING**刺透線/CDLXSIDEGAP3METHODS/CDL3OUTSIDE/
CDLGAPSIDESIDEWHITE)+6種看跌(**CDL3BLACKCROWS**三烏鴉/CDLINNECK/CDLTRISTAR/
CDLSEPARATINGLINES/CDLTHRUSTING/CDL2CROWS)通過篩選。

`src/stocks/strategies/candlestick_pattern.py`：進場=4種看漲型態任一觸發，出場=
6種看跌型態任一觸發**或**跌破停損(兩者先到者為準，不是純粹等看跌型態才賣，避免
虧損無限擴大)。`scripts/backtest_candlestick_pattern_strategy.py`掃過停損寬度後
採用`stop_pct=0.25`(全觀察清單10年+2026YTD兩個時間窗口一致顯示25%最好，不是常見的
「10年贏YTD拉鋸」)；同一支腳本也驗證過「拿掉看跌型態出場、只靠停損」這個對照組——
10年數字看起來更漂亮，但2026YTD直接由賺轉虧，證實看跌型態出場機制本身有實質價值、
不是可以省略的裝飾，跟這個系統一貫「10年贏但今年市況轉虧就不採用」的判斷準則一致。

**斷路器**：沒有加入`CIRCUIT_BREAKER_EXEMPT_STRATEGIES`，正常套用產業寬度規則——
這支策略的進場條件不像`bullish_divergence`那樣天生跟斷路器衝突，維持預設。已加進
`NOTIFIABLE_STRATEGIES`，會實際推播通知。

**新依賴**：這支策略用`talib`(PyPI套件名稱`ta-lib`)做型態辨識，這台電腦已確認
Windows+Python 3.13有現成的prebuilt wheel(`ta_lib-0.7.1-cp313-cp313-win_amd64.whl`)，
不用裝C編譯工具鏈。**pull到這個commit後，另一台電腦要先跑`pip install ta-lib`
(或`pip install -r requirements.txt`)，不然`import talib`會直接ModuleNotFoundError，
`STRATEGY_REGISTRY`整個匯入都會失敗、不是只有這支策略壞掉**。

**這個commit改了`config.json`的`strategy_params`(新增`candlestick_pattern`區塊)也
改了`NOTIFIABLE_STRATEGIES`，照本檔案最上面的規則，pull到這個commit後要重跑一次
`python scripts/recompute_strategy_selection.py`，讓每支股票各自算出`candlestick_
pattern`的排除清單，不然這支策略在其他機器上會對所有股票都不設限地通知。

## 2026-08-25：`run_batch.py`排程時間14:00太早，Shioaji模擬帳號當天資料還沒齊全，
`industry_closes`近3週沒有累積任何資料——這是每台電腦各自要檢查的Windows排程設定，
不是git能同步的東西

加`candlestick_pattern`要不要豁免斷路器時，backtest需要`industry_closes`(產業寬度
斷路器用的同業收盤價，`run_batch.py`收盤後批次寫入)歷史資料，查證發現這台電腦這張表
是0筆——查`logs/run_batch.log`發現2026-08-07~08-25**每個交易日**排程執行都印出「今天
沒有資料（非交易日？）」，但這些都是平日不是真的休市。根因：`run_batch.py`原本
14:00執行(收盤13:30後30分鐘)，這時候`api.daily_quotes(date=today)`「今天」的全市場
資料在Shioaji模擬帳號上還沒齊全，回傳空結果——不是帳號權限、也不是流量限制，直接手動
在15:34呼叫同一天的日期就正常拿到1981檔資料，證實純粹是時間點問題。程式碼把「沒資料」
當成「今天休市」直接乾淨結束(不是crash)，Windows工作排程器看到的是「成功」(exit code
0)，這個問題因此完全沒被察覺。

**已修正**：`scripts/setup_scheduled_tasks.ps1`裡`TWStocks-RunBatch`的排程時間
14:00→15:40(記錄在程式碼裡，供之後重灌機器/新機器參考)，並在`run_batch.py`平日
「沒資料」的分支補上Telegram通知(`notify_connectivity(config, "run_batch_no_data",
...)`)，以後這個情況再發生會馬上被通知到，不用再靠人工發現`industry_closes`是空的
才回頭查。同時新增了`notifier.run_with_crash_alert()`，包裝住`run_live.py`/
`run_batch.py`/`refresh_daily_data.py`/`backfill_missing_watchlist_data.py`/
`recompute_strategy_selection.py`/`check_run_live_heartbeat.py`這6支排程腳本的
`main()`，任何未捕捉例外都會先發Telegram通知再正常往外拋。

**但`scripts/setup_scheduled_tasks.ps1`裡的時間只是文件/新機器安裝用，不會自動套用到
已經註冊過的Windows工作排程器任務**——如果另一台電腦也有註冊`TWStocks-RunBatch`這個
排程任務，pull到這個commit後要在那台電腦的系統管理員PowerShell執行：
```powershell
$newTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "15:40"
Set-ScheduledTask -TaskName "TWStocks-RunBatch" -Trigger $newTrigger
```
(用`Set-ScheduledTask`只換觸發時間，不要整支重跑`setup_scheduled_tasks.ps1`，會把
S4U登入設定重置回預設，見2026-08-17那則S4U相關記錄)。

同一批也順手修了`6696`仁新的股票分割價格斷層(2026-05-19→05-20收盤價出現剛好10倍的
斷層，是`_refresh_price_data`只重抓最近5天、股票除權後舊資料沒被重新調整過)——
**這是`data/*.db`本身的問題，每台電腦要各自檢查**：如果另一台電腦的`bars_daily`裡
`6696`也有類似的價格斷層(或之後任何股票除權除息後出現類似斷層)，直接對那支股票重跑
`detect_market_and_fetch_bars(code, period="10y")`整批覆蓋寫入即可(yfinance會自動
把整段歷史調整到最新的除權除息基準，不用自己算調整係數)。

## 2026-09-01：golden_cross加loss_cooldown_days=30，出場改用分數判斷測過但沒用

起因是使用者發現3037欣興跌破移動停損出場(8/31跌停鎖死999)、隔天(9/1)股價續跌到942卻又
立刻觸發新的golden_cross買進——查證是`stop_mode="pct"`完全沒有冷卻機制，打分制的6項
指標(MA5>MA20等)大多是短線落後指標，股價破底時均線可能還沒跟上，隔天分數照樣可能
達標就重新BUY。

**已採用：`config.json`的`golden_cross`加上`loss_cooldown_days: 30`**(跌破停損出場後
30天內不重新進場，跟`capitulation_reversal`的`loss_cooldown_days`同一套機制)——
`scripts/backtest_golden_cross_loss_cooldown.py`測過5/10/20/30/60天，全觀察清單10年+
2026YTD兩個時間窗口一致在30天最好：10年獲利因子3.64→4.96、最大回撤-314.4→-180.8
(收斂42%)、總報酬只小輸12%；YTD獲利因子2.34→5.97、總報酬幾乎打平(767.0→755.8)。
60天冷卻太久，兩個窗口都變差。也測過「冷卻30天+停損收緊到10%」，比單獨冷卻30天
(維持15%停損不動)明顯更差(10年獲利因子4.96→3.73)，不採用——收緊停損本身單獨測就先
讓正常回檔被洗出場、變成雜訊增加，不是往好的方向疊加。

**測過沒採用**：出場改成「打分跌破score_threshold(5分)」取代或搭配15%移動停損
(`exit_on_score_below_threshold`，已寫進程式碼但預設False)——6項指標裡有幾項
(成交量>均量、RSI<70)幾乎每天都在來回跳動，用它當出場條件讓同一支股票一路頻繁
「達標買進→隔天分數掉出場→後天又達標買進」，10年交易筆數從466筆暴增到2114筆，
勝率跟獲利因子雙雙下滑(3.64→2.01)，兩個時間窗口都變差，見
`scripts/backtest_golden_cross_score_exit.py`。

已重跑`recompute_strategy_selection.py`，29檔股票排除清單沒有變化。

## 2026-09-01：run_live.py的tick累加成交量備援在連線大範圍不穩時仍會失真，加合理性檢查

上一則3037的案例往下追，使用者發現同一天3189景碩/6640均華的`trend_following`訊號
明明成立(收盤後用官方資料重新評估確認)，但盤中完全沒有推播。查`logs/run_live.log`
發現當天Shioaji反覆斷線重連(22次)、資料查詢大量失敗(338次)，比平常嚴重很多。

`build_today_bar()`([run_live.py](scripts/run_live.py:141))本來就有2026-08-19修過的
機制：官方`kbars()`查詢優先，失敗才退回tick累加(tick累加在斷線空窗期會漏接，是已知
會失真的備援)。但這次連`kbars()`本身也頻繁失敗，逼系統整天都在用失真的tick累加——
實測3189/6640當天tick累加量能分別只有官方真實量能的**0.2%/0.17%**，導致`trend_
following`的「成交量>均量」整天判斷為False，訊號從未生成。

**已修正**：`build_today_bar()`新增`recent_avg_volume`參數，退回tick累加時額外做一次
合理性檢查——用「近20日均量*今天已經過的交易時間佔比(09:00~13:30)」當預期基準，
tick累加量能低於這個基準的5%(`MIN_TODAY_VOLUME_RATIO`，留20倍安全邊際，抓的是
3189/6640這種500倍量級的離譜異常，不會誤判單純「今天量縮」或「開盤沒多久量本來就低」
的正常情況)就回傳`None`——`build_daily_bars_with_today()`收到`None`會退回只用歷史
資料(不含今天)，寧可這次評估先跳過，也不要拿失真的量能誤判「量能條件不成立」卡住
整天。官方`kbars()`查詢成功時的資料一律信任，不做這個檢查。

`build_daily_bars_with_today()`已改成傳入`history["volume"].tail(20).mean()`當基準。
新增`tests/test_run_live.py`兩個測試(離譜偏低該被拒絕、開盤沒多久量能本來就低不該被
誤判)，363個單元測試全過。這個修正只影響「kbars()失敗+連線不穩」這個罕見組合下的
行為，正常連線穩定的日子完全不受影響。

## 2026-09-08：trend_following新增require_up_day(進場當天收盤>前一天收盤)

起因是使用者發現6531愛普2026-09-03的`trend_following`進場，當天其實是根K(open967>
close912)，隔天20日均線就跌破60日均線出場(見前面golden_cross那類「進場當天已經在
被摜壓」的同一種疑慮)。質疑加一道「進場當天收紅K」的濾網能不能濾掉這種訊號。

用`scripts/backtest_trend_following_bullish_candle_filter.py`事後過濾BUY事件(不改動
策略檔案，跟`backtest_revenue_growth_filter.py`同一種驗證手法)，測了兩種「收紅」定義
(使用者原話沒有指定是哪一種)：
- **當天陽線(close>open)**：10年筆數-22%、加總報酬-23%(7377.4→5659.4)、獲利因子
  2.73→2.69(幾乎沒變)、回撤收斂20%；YTD筆數-25%、加總報酬-15%、獲利因子2.97→3.24、
  回撤收斂25%。
- **當天收漲(close>前一天close)**：10年筆數-11%、加總報酬-6%(7377.4→6943.6)、獲利
  因子2.73→2.80、回撤收斂6%；YTD筆數-15%、加總報酬-8%、獲利因子2.97→3.09、回撤收斂
  18%。

兩種定義同方向(頻率換品質)，但「收漲」代價明顯比「收紅」小很多，使用者選擇採用
**收漲(close>前一天close)**。逐檔看效果不是均勻分散但多數正面：3595山太士(這支策略
貢獻最大的一檔)獲利因子10.60→11.91、2330台積電2.66→3.22、2308台達電3.01→3.45都
提升，3141晶宏/3189景碩等少數幾檔略降。

**已採用**：`src/stocks/strategies/trend_following.py`新增`require_up_day`參數(程式碼
預設False，`config.json`設為`true`)，進場條件從3項加到4項(20MA>60MA、站上20MA、
爆量、收盤>前一天收盤)。新增`tests/test_strategies.py`的
`test_trend_following_require_up_day_blocks_entry_on_down_day`測試(用一個「均線/量能
條件剛好在下跌日才首次成立」的案例，驗證不開啟時會進場、開啟後完全不進場)，364個
單元測試全過。已重跑`recompute_strategy_selection.py`——**這次28檔股票的排除清單
完全沒有變化**(所有股票的`trend_following`交易筆數雖然減少，但沒有任何一檔因此跨過
5筆的排除門檻)。

## 2026-09-09：6491晶碩9/8跌破20日均線完全沒收到通知，查出盤中tick量能加總本身
有先天缺陷——改用total_volume取代自己累加

使用者發現6531的9/7「賣出訊號已解除」通知後，質疑「6491隔天(9/8)好像也跌破了，怎麼
沒收到通知」。查證後確認：用現行策略參數對`bars_daily`確認資料重算，9/8收盤(376.0)
確實跌破20日均線(377.2)，是一筆全新、獨立的SELL(9/7收盤379.5其實沒有真的跌破，
是盤中09:45短暫探到377才觸發、後來收盤前又回升，13:20的「已解除」通知說的就是那筆)。
但`signal_events`跟`logs/run_live.log`裡9/8整天完全沒有6491的任何紀錄——盤中監控
從頭到尾都沒偵測到這筆。

**根因跟量能有關，但不是2026-09-01那次修的「連線不穩時退回tick累加」問題本身，是
tick累加這個備援機制的設計就有先天缺陷**：[shioaji_client.py](src/stocks/shioaji_client.py)
原本的tick callback只轉發`tick.volume`(這一筆成交的單筆量)，交給
[bar_aggregator.py](src/stocks/bar_aggregator.py)的`BarAggregator`自己把收到的每筆
tick累加——只要漏接任何一筆tick(連線短暫延遲、reconnect空窗)，那筆的量就永遠消失，
沒辦法自動校正。查`bars_5min`發現6491這天用tick累加出來的量能到收盤只有315股，官方
量能(`bars_daily`)卻是123,125股，只有0.26%——比2026-09-01記錄的3189/6640(0.2%/
0.17%)還誇張，而且**這次連線全天沒有任何斷線紀錄**，代表根因不是「連線不穩偶爾漏接」，
是這支股票本身當天真實成交筆數就很少(全天大概一百多張)，只要漏接其中幾筆，累加出來
的總量就會差到離譜——`MIN_TODAY_VOLUME_RATIO`(2026-09-01加的5%合理性檢查)因此判定
「這天不可信」直接把整根K棒(不只是量能，連收盤價一起)丟掉不評估，導致`trend_following`
整天都只看得到9/7以前的舊資料，完全沒機會發現9/8已經跌破均線。

查`shioaji`套件的`TickSTKv1`結構(`.venv/Lib/site-packages/shioaji/_core.pyi`)發現
每筆tick其實還帶了`total_volume`——交易所自己算好的「今天累計到目前為止」總量，不是
我們自己加總的。這個欄位天生對漏接免疫：就算中間漏接幾筆tick，只要之後還有任何一筆
新tick進來，它的`total_volume`本身就是正確的最新累計值，用「這次收到的total_volume
減掉上次記住的total_volume」當作這段時間的量，差值一樣正確，不會被漏接的空窗拖累。

**已採用**：
- `shioaji_client.py`的tick callback改傳`tick.total_volume`(原本傳`tick.volume`)。
- `bar_aggregator.py`的`BarAggregator`新增`_last_total_volume`(每個symbol記住上次
  收工時的累計值)，`flush_bucket()`的量能改成「這個bucket最後一筆tick的total_volume
  減掉上一次記住的total_volume」，不再自己加總每筆tick的單筆量。
- 新增`tests/test_bar_aggregator.py`的
  `test_flush_bucket_volume_unaffected_by_missed_ticks_between_buckets`(故意跳過
  中間應該存在的tick，模擬漏接，驗證量能還是抓得到完整差值)，`tests/
  test_shioaji_client.py`的
  `test_subscribe_ticks_callback_forwards_total_volume_not_single_tick_volume`
  (驗證callback轉發的是`total_volume`不是`volume`，兩個值刻意設不同避免誤判)。
  既有的`test_bar_aggregator.py`兩個測試也同步改成用遞增的累計值。366個單元測試
  全過。
- 這次沒有動`MIN_TODAY_VOLUME_RATIO`那道5%合理性檢查——理論上換成`total_volume`
  之後這道檢查應該很少再被觸發(因為量能不會再無故失真)，但檢查本身留著沒有壞處，
  之後如果發現這道檢查已經完全沒用到，可以考慮拿掉或觀察一陣子再說，這次沒有做這個
  判斷。
- 這是資料收集層的修正，不影響任何策略的進出場邏輯或`config.json`參數，不需要重跑
  `recompute_strategy_selection.py`。

## 2026-12-16：盤中不再推播策略訊號，只在13:20收盤前評估並通知一次

使用者要求「盤中訊號不要再提醒我了，直接給我收盤前的通知就好」。`scripts/run_live.py`
原本每個5分K都用「歷史日線+今天partial日K」重新評估全部NOTIFIABLE_STRATEGIES並即時
推播(同方向一天一次)，13:20再補「還沒解除/已解除」提醒；現在改成：
- 5分K迴圈照常累積`bars_5min`、寫心跳、跑`price_alert`(本來就不在NOTIFIABLE，不推播)，
  但**NOTIFIABLE_STRATEGIES只在`CLOSE_CHECK_HHMM`(13:20)那一個bucket評估一次**，
  有新觸發的訊號(經斷路器過濾後)就通知，一天最多一次。
- 拿掉的東西：每tick評估、`notified_direction_today`同方向節流、13:20的
  `notify_reminder`/`notify_resolved`區塊、`DEFERRED_TO_CLOSE_STRATEGIES`(candlestick_
  pattern原本獨立延後到13:20，現在跟其他策略一起，不需要特例)。`notifier.py`的
  `notify_reminder`/`notify_resolved`函式跟`tests/test_notifier.py`對應測試還留著，
  `run_live.py`已經不再呼叫它們。

**已知風險(單次評估的代價)**：13:20這一格如果剛好Shioaji斷線(`ensure_connected()`
失敗)、或`run_live.py`在13:20之後才啟動(開機太晚)，當天就完全沒有策略通知——
`run_batch.py`收盤後不會補評估觀察清單的NOTIFIABLE策略。心跳監控
(`check_run_live_heartbeat.py`)只能抓到「process整支沒在跑」，抓不到這兩種情況。

## 2026-12-16：四支策略加均線破位停損(ma_break_stop)，已在config.json啟用

起因是檢討2026下半年崩盤(整個觀察清單9/16~12/15平均-35%，10/7見高點後回落-43%)：126筆
持股在高點平均浮盈+27.4%、之後平均再跌-18.5%、中位數23天才出場，80筆要從自己的高點
回落20%以上才出。慢的集中在**chip_momentum/trust_momentum/atr_breakout/
candlestick_pattern**這四支(15~25%移動停損，中位27天、離高點-22~-25%才出場)，
trend_following(跌破20日線，8天、-8.6%)反而最快。

**已採用**：這四支新增`ma_break_stop`/`ma_break_period`/`ma_break_slow_period`參數
(程式碼預設關閉，`config.json`四支都設`true`/20/60)——收盤跌破20日均線，或20日均線跌破
60日均線就出場，**站上均線後才啟動**(`armed`：持有期間收盤至少站上過一次才算，進場
當下已在均線下方的部位——例如看漲反轉型態、外資買超——不會隔天就被洗掉)。判斷共用
`stocks.indicators.ma_break_condition()`/`ma_break_label()`。只適用現行的出場分支
(atr_breakout的pct/atr、chip/trust的volume_alert_scaleout、candlestick的pct/
structural)，其他research模式不處理。chip/trust是一買配兩賣的scaleout形狀，全倉時遇到
均線破位會同一天發兩筆SELL(第一筆文字「全部出場」，第二筆「賣出剩餘一半」)——
`insert_signal_events()`會把連續同方向的第二筆略過不寫進signal_events，所以通知只看到
第一筆，是既有行為，不是這次新增的問題。

**驗證**：(1)新舊對照：關閉時對六組隨機K棒×各種stop_mode/entry_mode共252組組合，
逐筆事件(方向/價位/時間/文字)和HEAD版本完全一致；(2)production程式碼經模擬交易管線
跑出的結果，跟測試用的程式碼複本相同(四支共2298筆、勝率48.4%、十年加總11776)；
(3)新增tests/test_strategies.py五個測試、tests/test_indicators.py三個測試，373個單元
測試全過。

**回測結果**(觀察清單十年，含出場後重新進場；單位是每筆報酬百分點加總)：四支合計交易
1083→2298筆、勝率54%→48%、獲利因子5.67→2.87；這季整體損益-1406→-649左右、高點到出場
中位數27天→8天、從10/7價位到出場平均跌幅-22%→-11%；十年整體52,057→約38,900(少25%)；
2026年初空手開始進場4,853→約6,200。**限制很重要**：(1)這些全是樣本內，觀察清單是事後
挑的；(2)只有一次崩盤；(3)單位加總假設每筆交易資金無限，高估了快出場的代價——模擬
「同時最多抱8檔、依淨值固定比例配置」的整體帳戶，快出場版本十年報酬沒有比現行差，但
**最大回落兩者幾乎一樣**(滿倉約-35%，總投入約30%資金才壓得進15%)，也就是說這個改動能
縮短崩盤時的出場時間、少賠一些，但**不能取代部位大小控制**，使用者2026-12-16決定先不管
部位大小。

**重算排除清單的副作用**：換了出場方式，這四支的每筆平均報酬/獲利因子都變差(筆數變多、
每筆變小)，已經重跑`recompute_strategy_selection.py`，27檔裡被排除的(股票,策略)組合
從67→82組，四支各自被排除的股票數：atr_breakout 5→9、chip_momentum 6→12、
candlestick_pattern 2→8、trust_momentum 7→7——代表這四支的通知會比以前少，不是壞掉。
(這次重算同時吃進其他session同一時段改的golden_cross/trend_following設定跟新增資料，
不是全部都來自這次改動。)

**pull到這個commit後要在每台電腦重跑**`python scripts/recompute_strategy_selection.py`
(照本檔案最上面的規則，`config.json`的`strategy_params`變了)。
