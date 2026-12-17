"""统一日志模块。

所有日志输出到 ~/MPGameLogs/ 目录下：
  - app_YYYYMMDD.log      主程序运行日志（按天滚动）
  - crash_YYYYMMDD.log    faulthandler 崩溃日志

用法：
    from Src.Logger import get_logger
    log = get_logger(__name__)
    log.info("xxx")
    log.error("xxx", exc_info=True)
"""

import logging
import os
import sys
from logging.handlers import TimedRotatingFileHandler

from Src.Config import LOG_DIR


_initialized = False


def _ensure_init():
    """全局只初始化一次：创建目录、配置根 logger。"""
    global _initialized
    if _initialized:
        return
    os.makedirs(LOG_DIR, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)

    # 文件 handler：按天滚动，保留 7 天
    today = _today()
    log_path = os.path.join(LOG_DIR, f"app_{today}.log")
    fh = TimedRotatingFileHandler(
        log_path, when="midnight", interval=1,
        backupCount=7, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s"))

    # 控制台 handler（开发时可见，打包后无控制台不影响）
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(logging.Formatter(
        "%(levelname)s %(name)s: %(message)s"))

    root.addHandler(fh)
    root.addHandler(ch)
    _initialized = True


def _today():
    import datetime
    return datetime.datetime.now().strftime("%Y%m%d")


def get_logger(name=None):
    """获取配置好的 logger。name 一般传 __name__。"""
    _ensure_init()
    return logging.getLogger(name or "MPGameStarter")


def setup_faulthandler():
    """开启 faulthandler，崩溃堆栈写入 Logs/crash_YYYYMMDD.log。"""
    try:
        import faulthandler
        os.makedirs(LOG_DIR, exist_ok=True)
        crash_path = os.path.join(LOG_DIR, f"crash_{_today()}.log")
        fh = open(crash_path, "a", encoding="utf-8")
        faulthandler.enable(fh)
        return crash_path
    except Exception:
        return None
