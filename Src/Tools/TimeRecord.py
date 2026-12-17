import psutil
import time
import json
import os

from Src.Config import PLAY_TIME_FILE


def track_playtime(refresh_table, process_name, db_path=PLAY_TIME_FILE,
                   interval=5, on_exit=None):
    """监控游戏进程，累计时长写入 JSON，返回本次会话时长（秒）。

    on_exit: 可选回调，游戏退出并结算时长后触发（用于自动存档快照）。
    """
    # 1. 读取历史累计
    data = {}
    time_count = 0
    if os.path.exists(db_path):
        with open(db_path, "r", encoding="utf-8") as f:
            data = json.load(f)

    session_start = None
    while True:
        running = any(
            p.info['name'] and p.info['name'].lower() == process_name.lower()
            for p in psutil.process_iter(['name'])
        )

        if not running:
            time_count += 1
            if time_count >= 50:
                return

        if running and session_start is None:
            session_start = time.time()          # 游戏刚启动，记下起点
            time_count = 0
        elif not running and session_start is not None:
            # 游戏退出，结算本次会话
            duration = time.time() - session_start
            data[process_name] = data.get(process_name, 0.0) + duration
            with open(db_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)

            session_start = None
            print(f"本次游玩 {duration / 60:.1f} 分钟")
            refresh_table()
            if on_exit is not None:
                try:
                    on_exit()
                except Exception as e:
                    print(f"on_exit 回调失败: {e}")


        time.sleep(interval)
        print("running")



