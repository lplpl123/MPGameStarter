
import os
import sys

# ---------------------------------------------------------------- 数据文件
DATA_FILE = os.path.join(os.path.expanduser("~"), ".game_manager.json")

# 时长记录与 settings 一样放在用户主目录，程序移动 / 重新打包后数据不丢失
PLAY_TIME_FILE = os.path.join(os.path.expanduser("~"), ".game_manager_playtime.json")
SETTINGS_FILE = os.path.join(os.path.expanduser("~"), ".game_manager_settings.json")

DEFAULT_BG_OPACITY = 0.62     # 背景图片默认不透明度
BG_VEIL_OPACITY = 0.30        # 背景之上的暗色蒙版强度（保证前景可读）
ACCENT = "#22d3ee"

# ---------------------------------------------------------------- 截图相册
# 截图默认保存在用户「图片」目录下的 MPGameScreenshots 文件夹
SCREENSHOT_DIR = os.path.join(
    os.path.expanduser("~"), "Pictures", "MPGameScreenshots")


# ---------------------------------------------------------------- 录屏
# 录屏默认保存在用户「视频」目录下的 MPGameRecordings 文件夹
RECORDING_DIR = os.path.join(
    os.path.expanduser("~"), "Videos", "MPGameRecordings")
RECORDING_FPS = 20        # 采集帧率
RECORDING_CRF = 23        # H.264 质量（越小越清晰、文件越大）

# 游戏进程监视器：轮询间隔（秒）。仅在结果变化时才发信号，避免频繁刷新 UI
GAME_MONITOR_INTERVAL = 1.5


# ---------------------------------------------------------------- 存档快照
# 快照统一存放在用户主目录的 MPGameSaves 下；每个游戏一个子目录
SAVE_SNAPSHOT_DIR = os.path.join(
    os.path.expanduser("~"), "MPGameSaves", "snapshots")
SAVE_SNAPSHOT_KEEP = 10   # 每个游戏最多保留的快照份数


# ---------------------------------------------------------------- Steam 背景
# Steam AppID 与本地背景缓存：键为游戏 exe 文件名（小写）
STEAM_APPIDS_FILE = os.path.join(os.path.expanduser("~"), ".game_manager_steam_appids.json")
STEAM_MEDIA_DIR = os.path.join(os.path.expanduser("~"), ".game_manager_backgrounds")


# ---------------------------------------------------------------- 可执行程序扩展名
PROGRAM_EXTS = {
    ".exe", ".bat", ".cmd", ".com", ".lnk", ".msi",
    ".app",
    ".sh", ".run", ".bin", ".AppImage",
}

PROGRAM_EXTS_LOWER = {ext.lower() for ext in PROGRAM_EXTS}


# ---------------------------------------------------------------- 日志
# 日志目录：开发时为项目根目录 Logs/，打包后为 exe 同级 Logs/
def _resolve_log_dir():
    if getattr(sys, "frozen", False):
        # 打包后：exe 所在目录
        base = os.path.dirname(os.path.abspath(sys.executable))
    else:
        # 开发时：项目根目录（Config.py 在 Src/ 下，向上一级）
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "Logs")

LOG_DIR = _resolve_log_dir()


# ================================================================ 资源与图标
def resource_path(relative_path):
    """返回资源文件的绝对路径；打包后指向 sys._MEIPASS 临时目录。"""
    if hasattr(sys, "_MEIPASS"):
        base_path = sys._MEIPASS
    else:
        # 本文件在 Src/ 下，而 Resources/ 在项目根目录，需向上一级
        base_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)


APP_ICON = resource_path(os.path.join("Resources", "logo.png"))
