"""排程執行`daily_update.check_and_update()`(股價/三大法人/估值/月營收/除權息預告表)，
取代原本「打開dashboard才順便檢查」的方式——2026-08-25使用者反映每次打開dashboard都要
卡在spinner等這些外部API跑完，改成獨立排程(Windows排程TWStocks-RefreshDailyData，每天
19:05跑一次，配合`daily_update.should_check_for_updates()`原本就假設的cutoff_hour=19：
三大法人/估值通常要到晚上才齊)先在背景做完。

dashboard/app.py不用改：它本來就是靠DB裡的`last_data_check`這個setting判斷「今天檢查過了
沒」，這裡跑完後把同一個setting寫進去，dashboard打開時`should_check_for_updates()`就會
判斷已經檢查過、直接跳過。如果哪天這個排程沒跑到(電腦關機)，dashboard還是會像以前一樣
自動補跑一次當備援，不會漏資料。
"""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from stocks.config import load_config
from stocks.daily_update import check_and_update
from stocks.db import connect, set_setting
from stocks.notifier import run_with_crash_alert


def main():
    config = load_config()
    now = datetime.now()
    result = check_and_update(config)

    with connect(config.db_path) as conn:
        set_setting(conn, "last_data_check", now.isoformat())

    if result["watchlist_empty"]:
        print("觀察清單是空的，跳過")
        return

    print(f"股價新增 {result['new_price_days']} 天、上市籌碼新增 {result['new_market_days']} 天、"
          f"上櫃籌碼{'已同步最新一天' if result['otc_synced'] else '沒有新資料'}")
    for error in result["errors"]:
        print(f"警告：{error}")


if __name__ == "__main__":
    run_with_crash_alert("refresh_daily_data.py", main)
