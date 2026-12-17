# -*- coding: utf-8 -*-
"""
游戏登记管理器（仅登记游戏可执行程序）
--------------------------------------------------
功能:
  1. 登记本机游戏程序（exe / bat / cmd / lnk / app 等）
  2. 双击列表即可启动游戏
  3. 右键菜单：启动、打开所在文件夹、编辑、删除
  4. 数据自动保存到 JSON，下次打开自动加载
  5. 关闭窗口时最小化到系统托盘，双击托盘图标恢复
  6. 图标资源兼容 PyInstaller 打包环境，任务栏图标分组正确
  7. ★ 改动：主界面改为 Switch 风格横向卡片架，所有游戏始终位于窗口垂直中间；
     「排序」菜单支持按名称 / 时长排序或恢复登记顺序
  8. ★ 新增：主界面支持自定义背景图片，可调整背景不透明度并自动记住设置
  9. ★ 新增：「同步」按钮可从云端（飞书多维表格）拉取游戏时长并合并到本地
  10. ★ 新增：「上传」按钮可把本地最新时长写入云端表格（已有记录更新，缺失记录新增）
  11. ★ 改动：playtime.json 移至用户主目录（~/.game_manager_playtime.json），
      与设置文件同位置
  12. ★ 新增：全局 F6 随时截屏，自动保存到相册；左上角「相册」按钮可查看
  13. ★ 新增：存档快照——每个游戏可配置多个存档目录，启动前 / 退出后自动打包快照，
       支持手动备份、按时间点恢复、导入旧电脑快照并自动适配新用户目录
       （详情条「💾 存档」进入）
  14. ★ 新增：全局 F7 录屏，再按一次停止并保存到 ~/Videos/MPGameRecordings/

依赖:
  pip install PyQt5 lark-oapi psutil mss imageio-ffmpeg
"""
import sys
import os
import time
import shlex
import uuid
import subprocess
import threading
import ctypes

#   确保 Windows 任务栏和系统托盘图标按本程序分组，而不是显示 Python 图标
if sys.platform == "win32":
    _APP_USER_MODEL_ID = "mycompany.myproduct.subproduct.version"
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(_APP_USER_MODEL_ID)
    except Exception:
        pass

from Src.Tools.TimeRecord import track_playtime
from Src.Tools.FormatTools import format_playtime
from Src.Tools.PathTools import *
from Src.Tools.SoundPlayer import ClickSoundFilter, click_sound
from Src.Data.GameDataStore import GameDataStore
from Src.Data.SupportedGames import is_supported as is_supported_game
from Src.Services.SteamBackgroundService import SteamBackgroundService
from Src.BigPicture import BigPictureWindow, GamepadManager, trim_transparent
from Src.GUI.BackgroundWidget import (
    BackgroundWidget, cover_pixmap, draw_center_crop,
)
from Src.GUI.AlbumPage import AlbumPage
from Src.GUI.BackgroundPickerPage import BackgroundPickerPage
from Src.GUI.SaveSnapshotDialog import SaveSnapshotDialog
from Src.GUI.QSSStyle import STYLE_SHEET
from Src.Services.GlobalHotkey import GlobalHotkey
from Src.Services.SaveSnapshotService import SaveSnapshotService, SnapshotError
from Src.Services.ScreenshotService import (
    ensure_screenshot_dir, save_screenshot_now,
)
from Src.Config import SCREENSHOT_DIR
from Src.Services.RecorderService import ScreenRecorder
from Src.Services.GameProcessMonitor import GameProcessMonitor

from PyQt5.QtCore import (
    Qt, QSize, QFileInfo, QTimer, QDateTime,
    pyqtSignal, QRect, QEvent, QPoint,
)
from PyQt5.QtGui import (
    QIcon, QColor, QKeySequence, QFont, QPalette, QPixmap, QPainter,
)
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLineEdit, QLabel,
    QFileDialog, QMessageBox, QDialog, QFormLayout, QDialogButtonBox,
    QFileIconProvider, QMenu, QShortcut,
    QFrame, QSlider, QInputDialog, QListWidget, QListWidgetItem,
    QSystemTrayIcon, QScrollArea, QGridLayout, QStackedWidget,
    QStyle,
)


if sys.platform == "win32":
    BROWSE_FILTER = "游戏程序 (*.exe *.bat *.cmd *.com *.lnk)"
elif sys.platform == "darwin":
    BROWSE_FILTER = "应用程序 (*.app)"
else:
    BROWSE_FILTER = "可执行程序 (*)"


def _get_clean_qt_env():
    """返回一个移除了 PyInstaller 注入的 Qt 污染的环境变量副本。"""
    env = os.environ.copy()

    # 1. 移除 Qt 插件路径相关的变量，这是导致冲突的直接原因
    qt_vars_to_remove = (
        "QT_PLUGIN_PATH",
        "QT_QPA_PLATFORM_PLUGIN_PATH",
        "QML2_IMPORT_PATH",
    )
    for var in qt_vars_to_remove:
        env.pop(var, None)

    # 2. 从 PATH 中剔除 PyInstaller 的临时解压目录 (_MEIPASS)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        path_entries = env.get("PATH", "").split(os.pathsep)
        clean_path = [p for p in path_entries if meipass not in p]
        env["PATH"] = os.pathsep.join(clean_path)

    return env

# 已理解
def get_app_icon():
    icon = QIcon(APP_ICON)
    if not icon.isNull():
        return icon
    app = QApplication.instance()
    if app is not None:
        return app.style().standardIcon(QStyle.SP_ComputerIcon)
    return QIcon()


def apply_theme(app):
    """应用深色科技风调色板 + 样式表。"""
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))

    pal = QPalette()
    pal.setColor(QPalette.Window, QColor("#0b0f14"))
    pal.setColor(QPalette.WindowText, QColor("#d7e2ea"))
    pal.setColor(QPalette.Base, QColor("#0d1319"))
    pal.setColor(QPalette.AlternateBase, QColor("#0f161e"))
    pal.setColor(QPalette.Text, QColor("#d7e2ea"))
    pal.setColor(QPalette.Button, QColor("#121820"))
    pal.setColor(QPalette.ButtonText, QColor("#d7e2ea"))
    pal.setColor(QPalette.Highlight, QColor("#122e36"))
    pal.setColor(QPalette.HighlightedText, QColor("#a5f3fc"))
    pal.setColor(QPalette.ToolTipBase, QColor("#121820"))
    pal.setColor(QPalette.ToolTipText, QColor("#d7e2ea"))
    if hasattr(QPalette, "PlaceholderText"):
        pal.setColor(QPalette.PlaceholderText, QColor("#4f6070"))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor("#4a5866"))

    app.setPalette(pal)
    app.setStyleSheet(STYLE_SHEET)


class ElidedLabel(QLabel):
    """单行文本标签：宽度不足时自动省略中间部分，避免撑开布局。"""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full_text = ""
        self.setFullText(text)

    def setFullText(self, text):
        self._full_text = text or ""
        self.setToolTip(self._full_text)
        self._refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh()

    def minimumSizeHint(self):
        # 只保留文字高度，宽度允许任意收缩（实际显示时按宽度省略）
        return QSize(0, super().minimumSizeHint().height())

    def _refresh(self):
        width = max(0, self.width() - 2)
        self.setText(self.fontMetrics().elidedText(
            self._full_text, Qt.ElideMiddle, width))


class ShelfScrollArea(QScrollArea):
    """Switch 风格游戏架：隐藏滚动条，滚轮直接横向浏览。"""

    def wheelEvent(self, event):
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - event.angleDelta().y())
        event.accept()


class GameTile(QFrame):
    """Switch 风格的游戏卡片：方形图标 + 名称 + 游玩时长。"""

    clicked = pyqtSignal()
    doubleClicked = pyqtSignal()
    contextMenuRequested = pyqtSignal(object)      # 全局坐标 QPoint

    WIDTH = 180
    HEIGHT = 228
    ICON_BOX = 120

    def __init__(self, item, seconds, icon, parent=None):
        super().__init__(parent)
        self.setObjectName("gameTile")
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setProperty("selected", "false")
        self.setProperty("hover", "false")
        self.setProperty("missing", "false")

        path = item.get("path", "") or ""
        missing = bool(path) and not os.path.exists(path)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 16, 14, 10)
        layout.setSpacing(6)

        icon_label = QLabel()
        icon_label.setFixedSize(self.ICON_BOX, self.ICON_BOX)
        icon_label.setAlignment(Qt.AlignCenter)
        pixmap = icon.pixmap(256, 256) if icon is not None else QPixmap()
        if not pixmap.isNull():
            pixmap = trim_transparent(pixmap).scaled(
                self.ICON_BOX - 8, self.ICON_BOX - 8,
                Qt.KeepAspectRatio, Qt.SmoothTransformation)
            icon_label.setPixmap(pixmap)
        layout.addWidget(icon_label, 0, Qt.AlignHCenter)

        # 名称 + 时长单独用一个内层布局，便于独立控制两者间距（不受外层图标间距影响）
        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        text_layout.setContentsMargins(0, 0, 0, 0)

        name_label = QLabel(item.get("name", "") or "未命名游戏")
        name_label.setObjectName("tileName")
        # 底部对齐：单行名称不会在框内留下大块底部空白，与时长贴得更自然
        name_label.setAlignment(Qt.AlignBottom | Qt.AlignHCenter)
        name_label.setWordWrap(True)
        name_label.setFixedHeight(34)
        text_layout.addWidget(name_label)

        time_label = QLabel(format_playtime(seconds))
        time_label.setObjectName("tileTime")
        time_label.setAlignment(Qt.AlignCenter)
        text_layout.addWidget(time_label)

        layout.addLayout(text_layout)

        # 子控件不拦截鼠标，保证卡片整体的悬浮 / 点击判定始终生效
        for widget in (icon_label, name_label, time_label):
            widget.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        if missing:
            self._set_property("missing", True)

    def _set_property(self, name, enabled):
        value = "true" if enabled else "false"
        if self.property(name) != value:
            self.setProperty(name, value)
            self.style().unpolish(self)
            self.style().polish(self)

    def set_selected(self, selected):
        self._set_property("selected", selected)

    def _set_hovered(self, hovered):
        self._set_property("hover", hovered)

    def enterEvent(self, event):
        self._set_hovered(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._set_hovered(False)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            click_sound.play_card()
            self.clicked.emit()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.doubleClicked.emit()
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event):
        self.contextMenuRequested.emit(event.globalPos())
        event.accept()


SHELF_MAX_TILES = 10      # 横架最多展示的游戏卡片数，其余从「全部游戏」进入


class AllGamesTile(QFrame):
    """横架末尾的「全部游戏」入口卡片，尺寸与游戏卡片一致。"""

    clicked = pyqtSignal()

    def __init__(self, count, parent=None):
        super().__init__(parent)
        self.setObjectName("gameTile")
        self.setFixedSize(GameTile.WIDTH, GameTile.HEIGHT)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setProperty("selected", "false")
        self.setProperty("hover", "false")
        self.setToolTip("以网格展示全部游戏")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 16, 14, 10)
        layout.setSpacing(6)

        icon_label = QLabel("⊞")
        icon_label.setFixedSize(GameTile.ICON_BOX, GameTile.ICON_BOX)
        icon_label.setAlignment(Qt.AlignCenter)
        icon_label.setStyleSheet("font-size: 64px; color: #66d9ff;")
        layout.addWidget(icon_label, 0, Qt.AlignHCenter)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        text_layout.setContentsMargins(0, 0, 0, 0)
        name_label = QLabel("全部游戏")
        name_label.setObjectName("tileName")
        name_label.setAlignment(Qt.AlignBottom | Qt.AlignHCenter)
        name_label.setFixedHeight(34)
        text_layout.addWidget(name_label)
        count_label = QLabel(f"共 {count} 个")
        count_label.setObjectName("tileTime")
        count_label.setAlignment(Qt.AlignCenter)
        text_layout.addWidget(count_label)
        layout.addLayout(text_layout)

        for widget in (icon_label, name_label, count_label):
            widget.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def _set_hovered(self, hovered):
        value = "true" if hovered else "false"
        if self.property("hover") != value:
            self.setProperty("hover", value)
            self.style().unpolish(self)
            self.style().polish(self)

    def enterEvent(self, event):
        self._set_hovered(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._set_hovered(False)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            click_sound.play_card()
            self.clicked.emit()
        super().mousePressEvent(event)


class TitleBar(QWidget):
    """自绘标题栏：拖动移动窗口，双击最大化 / 还原。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._drag_offset = None

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            win = self.window()
            if getattr(win, "_title_maximized", False):
                # 最大化时直接拖动：先还原，再按鼠标横向比例定位
                ratio = event.globalPos().x() / max(1, win.width())
                win.toggle_maximize()
                self._drag_offset = QPoint(
                    int(win.width() * ratio),
                    event.globalPos().y() - win.y())
            else:
                self._drag_offset = (event.globalPos()
                                     - win.frameGeometry().topLeft())
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.window().move(event.globalPos() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            win = self.window()
            if hasattr(win, "toggle_maximize"):
                win.toggle_maximize()
            event.accept()


"""主界面"""
class GameManager(QMainWindow):

    playtime_updated = pyqtSignal()
    # ★ [新增] 云同步完成信号：(云端数据 dict, 错误信息 str)
    cloud_sync_finished = pyqtSignal(object, str)
    # ★ [新增] 云端上传完成信号：(更新条数, 新增条数, 错误信息 str)
    cloud_upload_finished = pyqtSignal(int, int, str)
    # ★ [新增] 单个游戏背景变更完成（本地选择 / Steam 下载 / 修改 AppID）
    background_updated = pyqtSignal(object)
    # ★ [新增] 自动存档快照完成 / 失败：(游戏名, 快照路径或错误信息)
    snapshot_saved = pyqtSignal(str, str)
    snapshot_failed = pyqtSignal(str, str)
    # ★ [新增] 从大屏启动的游戏退出后触发：参数为游戏名，用于自动回到大屏
    game_exited = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("MP游戏启动器")
        self.resize(1180, 660)
        self.setMinimumSize(1120, 560)
        self.setWindowIcon(get_app_icon())
        # 去掉 Windows 原生边框：标题栏和最小化 / 最大化 / 关闭按钮由 UI 自绘
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self._title_maximized = False
        self._restore_geo = None

        self.items = []
        self._rows = []
        self._tiles = []
        self._row_seconds = []
        self._selected_index = -1
        self.icon_provider = QFileIconProvider()
        self._icon_cache = {}

        # 默认按「最近游玩时间」倒序：最近玩的游戏排到最前
        # column: None=登记顺序, 0=名称, 1=时长, 2=最近游玩时间
        self._sort_column = 2
        self._sort_order = Qt.DescendingOrder

        self.tray = None
        self._tray_tip_shown = False
        self._big_picture = None
        # 标记：游戏是从大屏启动的，退出后自动回到大屏（仅一次）
        self._bp_return_after_exit = False
        self._syncing = False
        self._uploading = False
        self._quitting = False
        self._snapshot_dialog = None
        self._running_exes = set()
        self._launching_exe = ""

        # 数据持久化与 Steam 背景服务（大屏模式也复用同一套接口）
        self.store = GameDataStore()
        self.bg_service = SteamBackgroundService(self.store, self)
        self.save_snapshots = SaveSnapshotService()

        self.load_data()
        # 加载已有背景配置（Steam 下载的旧缓存 + 本地背景设置）
        try:
            self.bg_service.load_entries()
        except Exception:
            pass
        self.init_ui()

        # 手柄：同时按住 LB + RB + LT + RT 切换大屏模式
        self.gamepad = GamepadManager(self)
        self.gamepad.combo_pressed.connect(self.toggle_big_picture)
        # 手柄 Home 键：游戏中按 Home 唤回大屏（大屏已隐藏时才生效）
        self.gamepad.home_pressed.connect(self._on_gamepad_home)
        # 从大屏启动的游戏退出后，自动把大屏唤回前台
        self.game_exited.connect(self._on_game_exited)

        self.playtime_updated.connect(self.refresh_games)
        self.playtime_updated.connect(self.refresh_big_picture_playtime)
        self.cloud_sync_finished.connect(self.on_cloud_synced)
        self.cloud_upload_finished.connect(self.on_cloud_uploaded)
        self.snapshot_saved.connect(self.on_snapshot_saved)
        self.snapshot_failed.connect(self.on_snapshot_failed)

        self.init_tray()
        self.init_game_monitor()
        self.init_screenshot()
        self.init_recording()
        self.init_click_sound()
        self.refresh_games()

    # ------------------------------------------------------------ 界面
    def init_ui(self):
        # ★ [改动] 中央容器改为自绘背景 + 半透明内容控件的 BackgroundWidget
        central = BackgroundWidget()
        self.bg_widget = central
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- 自绘标题栏：替代系统边框（拖动 / 双击最大化 + 最小化 / 最大化 / 关闭） ----
        self.title_bar = TitleBar(central)
        self.title_bar.setObjectName("titleBar")
        self.title_bar.setAttribute(Qt.WA_StyledBackground, True)
        self.title_bar.setFixedHeight(36)
        tb = QHBoxLayout(self.title_bar)
        tb.setContentsMargins(14, 0, 6, 0)
        tb.setSpacing(8)

        app_logo = QLabel()
        app_logo.setPixmap(get_app_icon().pixmap(16, 16))
        app_logo.setFixedSize(16, 16)
        app_title = QLabel("MP游戏启动器")
        app_title.setObjectName("windowTitle")
        tb.addWidget(app_logo)
        tb.addWidget(app_title)
        tb.addStretch(1)

        self.btn_min = QPushButton("—")
        self.btn_min.setObjectName("winMinBtn")
        self.btn_max = QPushButton("□")
        self.btn_max.setObjectName("winMaxBtn")
        self.btn_close = QPushButton("✕")
        self.btn_close.setObjectName("winCloseBtn")
        for win_btn in (self.btn_min, self.btn_max, self.btn_close):
            win_btn.setFixedSize(36, 26)
            win_btn.setCursor(Qt.PointingHandCursor)
            win_btn.setFocusPolicy(Qt.NoFocus)
            tb.addWidget(win_btn)
        self.btn_min.setToolTip("最小化")
        self.btn_max.setToolTip("最大化")
        self.btn_close.setToolTip("关闭")
        self.btn_min.clicked.connect(self.showMinimized)
        self.btn_max.clicked.connect(self.toggle_maximize)
        self.btn_close.clicked.connect(self.close)
        root.addWidget(self.title_bar)

        # 内容区：保留原来的四周留白
        content = QVBoxLayout()
        content.setContentsMargins(26, 10, 26, 12)
        content.setSpacing(12)
        root.addLayout(content, 1)

        # ---- 顶栏：Switch 风格状态栏（大屏 + 相册 + 标题 + 时钟） ----
        # ★ 左上角大屏入口（使用图片图标）
        self.btn_big = QPushButton()
        self.btn_big.setObjectName("bigScreenBtn")
        self.btn_big.setIcon(QIcon(resource_path(
            os.path.join("Resources", "bigpicture_button.png"))))
        self.btn_big.setIconSize(QSize(32, 32))
        self.btn_big.setFixedSize(42, 42)
        self.btn_big.setCursor(Qt.PointingHandCursor)
        # 悬浮放大 / 按下缩小：图片图标的点击反馈
        self.btn_big.installEventFilter(self)

        # ★ [新增] 左上角相册入口（使用图片图标）
        self.btn_album = QPushButton()
        self.btn_album.setObjectName("albumBtn")
        self.btn_album.setIcon(QIcon(resource_path(
            os.path.join("Resources", "album_button.png"))))
        self.btn_album.setIconSize(QSize(32, 32))
        self.btn_album.setFixedSize(42, 42)
        self.btn_album.setCursor(Qt.PointingHandCursor)
        self.btn_album.clicked.connect(self.open_album)
        # 悬浮放大 / 按下缩小：图片图标的点击反馈
        self.btn_album.installEventFilter(self)

        # 悬浮说明：不用 Tooltip，直接在图标下方浮层显示文字
        self.hover_hint = QLabel(central)
        self.hover_hint.setObjectName("hoverHint")
        self.hover_hint.hide()
        self._btn_hints = {
            self.btn_big: "大屏模式",
            self.btn_album: "相册",
        }

        self.clock_label = QLabel()
        self.clock_label.setObjectName("clockLabel")
        title_row = QHBoxLayout()
        title_row.setSpacing(12)
        title_row.addWidget(self.btn_big)
        title_row.addWidget(self.btn_album)
        title_row.addStretch(1)
        title_row.addWidget(self.clock_label)
        content.addLayout(title_row)

        accent_line = QFrame()
        accent_line.setObjectName("accentLine")
        accent_line.setFixedHeight(2)
        content.addWidget(accent_line)

        # ---- 游戏架：单行横向卡片，始终位于窗口垂直中间 ----
        self.shelf_scroll = ShelfScrollArea()
        self.shelf_scroll.setObjectName("shelfScroll")
        self.shelf_scroll.setWidgetResizable(True)
        self.shelf_scroll.setFrameShape(QFrame.NoFrame)
        self.shelf_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.shelf_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.shelf_scroll.setFocusPolicy(Qt.NoFocus)
        self.shelf_scroll.viewport().setAutoFillBackground(False)

        self.shelf = QWidget()
        self.shelf.setObjectName("shelfContent")
        self.shelf.setAutoFillBackground(False)
        self.shelf_layout = QHBoxLayout(self.shelf)
        self.shelf_layout.setContentsMargins(18, 24, 18, 24)
        self.shelf_layout.setSpacing(18)
        self.shelf_layout.setAlignment(Qt.AlignCenter)
        self.shelf_scroll.setWidget(self.shelf)
        # setWidget() 会把内容控件设为自动填充背景（浅灰底），这里再次关闭以透出背景层
        self.shelf.setAutoFillBackground(False)
        # 点击 shelf 空白区域（非卡片）清除选中
        self.shelf.installEventFilter(self)

        # ---- 全部游戏页：与横架共用同一个窗口区域，用堆叠页切换 ----
        self.all_games_page = QWidget()
        self.all_games_page.setObjectName("allGamesPage")
        self.all_games_page.setAutoFillBackground(False)
        page_layout = QVBoxLayout(self.all_games_page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(8)

        page_header = QHBoxLayout()
        page_header.setSpacing(12)
        self.all_games_back = QPushButton("← 返回")
        self.all_games_back.setCursor(Qt.PointingHandCursor)
        self.all_games_back.setToolTip("返回游戏架（Esc）")
        self.all_games_back.clicked.connect(self.show_shelf)
        page_header.addWidget(self.all_games_back)
        self.all_games_title = QLabel("全部游戏")
        self.all_games_title.setStyleSheet("font-size: 18px; font-weight: bold;")
        page_header.addWidget(self.all_games_title)
        page_header.addStretch(1)
        page_hint = QLabel("单击选中 · 双击启动 · 右键更多操作")
        page_hint.setStyleSheet("color: #8b9bab;")
        page_header.addWidget(page_hint)
        page_layout.addLayout(page_header)

        self.all_games_scroll = QScrollArea()
        self.all_games_scroll.setObjectName("allGamesScroll")
        self.all_games_scroll.setWidgetResizable(True)
        self.all_games_scroll.setFrameShape(QFrame.NoFrame)
        self.all_games_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.all_games_scroll.viewport().setAutoFillBackground(False)
        self.all_games_container = QWidget()
        self.all_games_container.setObjectName("allGamesContainer")
        self.all_games_container.setAutoFillBackground(False)
        self.all_games_grid = QGridLayout(self.all_games_container)
        self.all_games_grid.setContentsMargins(18, 8, 18, 18)
        self.all_games_grid.setSpacing(18)
        self.all_games_scroll.setWidget(self.all_games_container)
        self.all_games_container.setAutoFillBackground(False)
        page_layout.addWidget(self.all_games_scroll, 1)

        # ---- 相册页：嵌入主窗口，不弹窗 ----
        self.album_page = AlbumPage()
        self.album_page.back_requested.connect(self.show_shelf)

        # ---- 背景选择页：嵌入主窗口，按游戏名过滤截图/录屏 ----
        self.bg_picker_page = BackgroundPickerPage()
        self.bg_picker_page.background_selected.connect(self._on_bg_picked)
        self.bg_picker_page.back_requested.connect(self.show_shelf)

        self.view_stack = QStackedWidget()
        self.view_stack.setAutoFillBackground(False)
        self.view_stack.addWidget(self.shelf_scroll)       # 页 0：横架
        self.view_stack.addWidget(self.all_games_page)     # 页 1：全部游戏
        self.view_stack.addWidget(self.album_page)         # 页 2：相册
        self.view_stack.addWidget(self.bg_picker_page)     # 页 3：背景选择
        content.addWidget(self.view_stack, 1)

        # ---- 详情条：选中游戏的名称 / 时长 / 背景操作 ----
        detail = QFrame()
        detail.setObjectName("detailBar")
        self.detail_bar = detail
        detail.setFixedHeight(58)
        detail_layout = QHBoxLayout(detail)
        detail_layout.setContentsMargins(20, 12, 14, 12)
        detail_layout.setSpacing(14)

        # 左侧信息组：游戏名（最重要，最左）+ 游戏时长（其次，紧邻其右）
        info = QHBoxLayout()
        info.setSpacing(12)
        self.detail_name = QLabel("未选择游戏")
        self.detail_name.setObjectName("detailName")
        info.addWidget(self.detail_name)

        self.detail_time = QLabel("")
        self.detail_time.setObjectName("detailTime")
        info.addWidget(self.detail_time)

        detail_layout.addLayout(info, 1)

        self.detail_local_btn = QPushButton("🖼 本地背景")
        self.detail_local_btn.setObjectName("accentBtn")
        self.detail_local_btn.setToolTip("选择本地图片或 mp4 视频作为该游戏的背景")
        # ★ [新增] 存档快照管理
        self.detail_save_btn = QPushButton("💾 存档")
        self.detail_save_btn.setObjectName("accentBtn")
        self.detail_save_btn.setToolTip("管理该游戏的存档快照（备份 / 恢复）")
        for button in (self.detail_local_btn, self.detail_save_btn):
            button.setMinimumHeight(34)
            button.setMinimumWidth(100)
            button.setFocusPolicy(Qt.NoFocus)
            button.setCursor(Qt.PointingHandCursor)
        self.detail_local_btn.clicked.connect(self.choose_selected_background)
        self.detail_save_btn.clicked.connect(self.open_snapshots)
        detail_layout.addWidget(self.detail_local_btn)
        detail_layout.addWidget(self.detail_save_btn)
        content.addWidget(detail)

        # ---- 分隔线（详情条与底部操作栏之间） ----
        separator = QFrame()
        separator.setFixedHeight(1)
        separator.setStyleSheet("background-color: #26313d;")
        content.addWidget(separator)

        # ---- 底部操作栏（包成 widget 方便切页时隐藏） ----
        self._bottom_bar = QWidget()
        bar = QHBoxLayout(self._bottom_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)
        self.btn_add = QPushButton("＋ 登记游戏")
        self.btn_add.setObjectName("accentBtn")
        self.btn_edit = QPushButton("✎ 编辑")
        self.btn_del = QPushButton("🗑 删除")
        self.btn_open = QPushButton("▶ 启动")
        self.btn_open.setObjectName("primaryBtn")
        # ★ [新增] 从云端（飞书多维表格）同步游戏时长
        self.btn_sync = QPushButton("☁ 同步")
        self.btn_sync.setObjectName("accentBtn")
        # ★ [新增] 把本地最新时长上传到云端表格
        self.btn_upload = QPushButton("⬆ 上传")
        self.btn_upload.setObjectName("accentBtn")
        self.btn_sort = QPushButton("⇅ 排序")
        for b in (self.btn_add, self.btn_edit, self.btn_del, self.btn_open,
                  self.btn_sync, self.btn_upload,
                  self.btn_sort):
            b.setMinimumHeight(38)
            b.setMinimumWidth(86)
            b.setCursor(Qt.PointingHandCursor)
        self.btn_add.clicked.connect(self.add_item)
        self.btn_edit.clicked.connect(self.edit_selected)
        self.btn_del.clicked.connect(self.delete_selected)
        self.btn_open.clicked.connect(self.launch_selected_row)
        self.btn_big.clicked.connect(self.open_big_picture)
        self.btn_sync.clicked.connect(self.sync_cloud)
        self.btn_upload.clicked.connect(self.upload_cloud)
        self.btn_sort.clicked.connect(self.show_sort_menu)

        bar.addWidget(self.btn_add)
        bar.addWidget(self.btn_edit)
        bar.addWidget(self.btn_del)
        bar.addWidget(self.btn_open)
        bar.addWidget(self.btn_sync)
        bar.addWidget(self.btn_upload)
        bar.addStretch(1)
        bar.addWidget(self.btn_sort)
        content.addWidget(self._bottom_bar)

        QShortcut(QKeySequence("F11"), self, self.open_big_picture)
        QShortcut(QKeySequence("Return"), self, self._launch_from_shortcut)

        # 顶栏时钟
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start(1000)
        self._update_clock()

    def _update_clock(self):
        self.clock_label.setText(
            QDateTime.currentDateTime().toString("yyyy-MM-dd  HH:mm"))

    def show_sort_menu(self):
        """点击「排序」按钮：选择排序方式（替代原表头点击排序）。"""
        menu = QMenu(self)
        options = (
            ("最近游玩（新 → 旧）", 2, Qt.DescendingOrder),
            ("最近游玩（旧 → 新）", 2, Qt.AscendingOrder),
            ("登记顺序", None, Qt.AscendingOrder),
            ("名称 A → Z", 0, Qt.AscendingOrder),
            ("名称 Z → A", 0, Qt.DescendingOrder),
            ("时长 少 → 多", 1, Qt.AscendingOrder),
            ("时长 多 → 少", 1, Qt.DescendingOrder),
        )
        for label, column, order in options:
            action = menu.addAction(label)
            action.setCheckable(True)
            checked = self._sort_column == column
            if checked and column is not None:
                checked = self._sort_order == order
            action.setChecked(checked)
            action.triggered.connect(
                lambda _checked=False, c=column, o=order: self.set_sort(c, o))
        menu.exec_(self.btn_sort.mapToGlobal(self.btn_sort.rect().bottomLeft()))

    def set_sort(self, column, order):
        self._sort_column = column
        if column is not None:
            self._sort_order = order
        self.refresh_games()

    # ------------------------------------------------------------ 系统托盘
    def init_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            return

        self.tray = QSystemTrayIcon(self)
        self.tray.setIcon(get_app_icon())
        self.tray.setToolTip("MP游戏启动器（双击恢复）")

        menu = QMenu(self)
        act_show = menu.addAction("显示主窗口")
        act_show.triggered.connect(self.show_window)
        menu.addSeparator()
        act_quit = menu.addAction("退出程序")
        act_quit.triggered.connect(self.quit_app)
        self.tray.setContextMenu(menu)

        self.tray.activated.connect(self.on_tray_activated)
        self.tray.show()

    # ------------------------------------------------------------ 截图 / 相册
    def init_game_monitor(self):
        """初始化游戏进程监视器：登记游戏在跑/前台状态的统一信号源。"""
        self.game_monitor = GameProcessMonitor(
            load_items=lambda: self.store.load_items(),
            parent=self,
        )
        # 录制期间：游戏切回桌面 → 自动暂停；切回游戏 → 自动恢复
        self.game_monitor.focus_changed.connect(self._on_game_focus_changed)
        # 录制期间：所有登记游戏退出 → 自动停止保存（避免录到空桌面）
        self.game_monitor.running_changed.connect(self._on_game_running_changed)
        self.game_monitor.start()

    def init_screenshot(self):
        """注册全局 F6 截屏；失败时退化为窗口内快捷键。"""
        ensure_screenshot_dir()
        self.hotkey = GlobalHotkey(parent=self)                       # VK_F6
        self.hotkey.activated.connect(self.capture_screenshot)
        if not self.hotkey.start():
            # 非 Windows 或热键被占用：仅在启动器窗口内可用
            self._shot_shortcut = QShortcut(
                QKeySequence("F6"), self, self.capture_screenshot)

    def capture_screenshot(self):
        """截图：仅在登记游戏运行且未录屏时生效。"""
        from Src.Logger import get_logger
        log = get_logger("Screenshot")
        # 录屏进行中跳过截图，避免两个 dxcam camera 争抢 DXGI 接口
        recorder = getattr(self, "recorder", None)
        if recorder is not None and recorder.is_recording:
            log.info("跳过截图：录屏进行中")
            return
        if not self.game_monitor.is_any_game_running:
            log.info("跳过截图：无登记游戏运行")
            if self.tray is not None and self.tray.isVisible():
                self.tray.showMessage(
                    "截图未生效", "请先启动游戏再按 F6",
                    QSystemTrayIcon.Information, 2000)
            return
        item = self._selected_item()
        game_name = item.get("name", "") if item else ""
        log.info("开始截图 game=%s", game_name)
        path = save_screenshot_now(game_name=game_name)
        if path is None:
            log.warning("截图失败 path=None")
            return
        log.info("截图已保存 %s", path)
        if self.tray is not None and self.tray.isVisible():
            self.tray.showMessage(
                "截图已保存", os.path.basename(path),
                QSystemTrayIcon.Information, 2000)

    # ------------------------------------------------------------ 录屏门禁回调
    def _on_game_focus_changed(self, is_game):
        """前台焦点变化：录制时自动暂停/恢复。"""
        recorder = getattr(self, "recorder", None)
        if recorder is None or not recorder.is_recording:
            return
        if is_game:
            recorder.resume()
        else:
            recorder.pause()

    def _on_game_running_changed(self, running_exes):
        """登记游戏运行列表变化：启动中状态结束 / 录制时全部退出自动停止。"""
        self._running_exes = set(running_exes)
        # 启动中的游戏已被 monitor 检测到 → 清除启动中状态
        if self._launching_exe and self._launching_exe in self._running_exes:
            self._launching_exe = ""
        self._update_launch_button_text()
        recorder = getattr(self, "recorder", None)
        if recorder is None or not recorder.is_recording:
            return
        if not running_exes:
            self.statusBar().showMessage("游戏已退出，自动停止录屏", 3000)
            recorder.stop()

    # ------------------------------------------------------------ 点击音效
    def init_click_sound(self):
        """全局监听按钮左键按下，播放 Resources/button_clip.mp3。"""
        self.click_sound_filter = ClickSoundFilter(self)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self.click_sound_filter)
        click_sound.preload()

    # ------------------------------------------------------------ 录屏
    def init_recording(self):
        """注册全局 F7 录屏；失败时退化为窗口内快捷键。"""
        self.recorder = ScreenRecorder(parent=self)
        self.recorder.started.connect(self.on_recording_started)
        self.recorder.stopped.connect(self.on_recording_stopped)
        self.recorder.failed.connect(self.on_recording_failed)

        self.record_hotkey = GlobalHotkey(
            vk=0x76, modifiers=0, hotkey_id=0x4D51, parent=self)  # VK_F7
        self.record_hotkey.activated.connect(self.toggle_recording)
        if not self.record_hotkey.start():
            # 非 Windows 或热键被占用：仅在启动器窗口内可用
            self._record_shortcut = QShortcut(
                QKeySequence("F7"), self, self.toggle_recording)

    def toggle_recording(self):
        """F7：未录制时开始，录制中则停止。仅登记游戏进程在跑时可开始。"""
        from Src.Logger import get_logger
        log = get_logger("Recorder")
        if self.recorder.is_recording:
            log.info("停止录屏（F7）")
            self.recorder.stop()
            return
        if not self.game_monitor.is_any_game_running:
            log.info("跳过录屏：无登记游戏运行")
            if self.tray is not None and self.tray.isVisible():
                self.tray.showMessage(
                    "录屏未生效", "请先启动游戏再按 F7",
                    QSystemTrayIcon.Information, 2000)
            return
        log.info("开始录屏（F7）")
        self.recorder.start()

    def on_recording_started(self, path):
        from Src.Logger import get_logger
        get_logger("Recorder").info("录屏已开始 %s", path)
        self.statusBar().showMessage("正在录屏，再次按 F7 停止", 4000)
        if self.tray is not None and self.tray.isVisible():
            self.tray.showMessage(
                "开始录屏", "再次按 F7 停止并保存",
                QSystemTrayIcon.Information, 2000)

    def on_recording_stopped(self, path, duration):
        name = os.path.basename(path)
        self.statusBar().showMessage(f"录屏已保存：{name}", 5000)
        if self.tray is not None and self.tray.isVisible():
            self.tray.showMessage(
                "录屏已保存", f"{name}（{duration:.1f} 秒）",
                QSystemTrayIcon.Information, 3000)
        # ★ 不在这里刷新相册：self._album 可能是野指针（C++ 对象已销毁），
        #   任何方法调用（isVisible / isdeleted）都会解引用已释放内存 → 段错误闪退。
        #   用户打开相册时会自动加载最新文件。

    def on_recording_failed(self, message):
        if self._quitting:
            # 退出时封盘失败不再弹窗，避免阻塞关闭流程
            return
        QMessageBox.warning(self, "录屏失败", message)

    def eventFilter(self, obj, event):
        """顶栏图片按钮悬浮效果 + 点击 shelf 空白区域清除选中。"""
        # 点击 shelf 空白区域（非卡片）清除选中
        if obj is getattr(self, "shelf", None) and event.type() == QEvent.MouseButtonPress:
            if event.button() == Qt.LeftButton:
                child = obj.childAt(event.pos())
                if child is None:
                    self.clear_selection()
        buttons = getattr(self, "_btn_hints", {})
        if obj in buttons:
            if event.type() == QEvent.Enter:
                obj.setIconSize(QSize(36, 36))
                self._show_hint(obj)
            elif event.type() == QEvent.Leave:
                obj.setIconSize(QSize(32, 32))
                self.hover_hint.hide()
            elif event.type() == QEvent.MouseButtonPress:
                obj.setIconSize(QSize(28, 28))
                self.hover_hint.hide()
            elif event.type() == QEvent.MouseButtonRelease:
                obj.setIconSize(
                    QSize(36, 36) if obj.underMouse() else QSize(32, 32))
                if obj.underMouse():
                    self._show_hint(obj)
        return super().eventFilter(obj, event)

    def _show_hint(self, btn):
        """把说明文字浮层放在图标正下方（替代 Tooltip）。"""
        text = self._btn_hints.get(btn)
        if not text:
            return
        hint = self.hover_hint
        hint.setText(text)
        hint.adjustSize()
        # 以按钮中心水平对齐，并把位置限制在窗口内
        center_x = btn.mapTo(self.bg_widget, btn.rect().center()).x()
        top = btn.mapTo(self.bg_widget, QPoint(0, btn.height())).y() + 4
        x = center_x - hint.width() // 2
        x = max(4, min(x, self.bg_widget.width() - hint.width() - 4))
        hint.move(x, top)
        hint.raise_()
        hint.show()

    def open_album(self):
        """切换到相册页（内嵌，不弹窗），隐藏底部操作栏和详情条。"""
        self.bg_widget.set_background("", DEFAULT_BG_OPACITY)
        self._bottom_bar.hide()
        self.detail_bar.hide()
        self.view_stack.setCurrentWidget(self.album_page)

    # ------------------------------------------------------------ 存档快照
    def open_snapshots(self, _checked=False):
        """打开当前选中游戏的存档快照管理窗口。"""
        item = self._selected_item()
        if item is None:
            QMessageBox.information(self, "提示", "请先选择要管理存档的游戏。")
            return
        if not item.get("id"):
            item["id"] = uuid.uuid4().hex
            self.save_data()
        self._snapshot_dialog = SaveSnapshotDialog(
            self.save_snapshots, item,
            save_callback=self.save_data,
            edit_callback=lambda: self.edit_game(item),
            parent=self)
        self._snapshot_dialog.exec_()
        self._snapshot_dialog = None

    def edit_game(self, item):
        """编辑指定游戏并保存，返回是否有改动。"""
        dlg = GameDialog(self, item)
        if dlg.exec_() != QDialog.Accepted:
            return False
        item.update(dlg.result_data)
        self.save_data()
        self.refresh_games()
        return True

    def _snapshot_after_exit(self, item):
        """游戏退出后（在监控线程里）创建自动快照。"""
        if not self.save_snapshots.auto_enabled(item):
            return
        if not self.save_snapshots.dirs_for(item):
            return
        name = item.get("name", "")

        def job():
            try:
                meta = self.save_snapshots.create_snapshot(
                    item, label="退出后")
                self.snapshot_saved.emit(name, meta.get("archive", ""))
            except Exception as e:
                self.snapshot_failed.emit(name, str(e))

        threading.Thread(target=job, name="AutoSaveSnapshot", daemon=True).start()

    def on_snapshot_saved(self, name, archive):
        """自动快照完成：更新状态栏，已打开的存档窗口同步刷新。"""
        if archive:
            self.statusBar().showMessage(
                f"已自动备份「{name}」存档：{os.path.basename(archive)}", 5000)
        if self._snapshot_dialog is not None and self._snapshot_dialog.isVisible():
            self._snapshot_dialog.reload()

    def on_snapshot_failed(self, name, error):
        self.statusBar().showMessage(f"「{name}」自动备份失败：{error}", 6000)

    def on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_window()

    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        # 从托盘恢复时显式重新播放选中游戏的视频背景
        item = self._selected_item()
        if item is not None:
            self.apply_game_background(item)

    def quit_app(self):
        self._quitting = True
        # 先停止录屏，确保 mp4 正常封盘
        if getattr(self, "recorder", None) is not None:
            self.recorder.stop()
        if getattr(self, "record_hotkey", None) is not None:
            self.record_hotkey.stop()
        if getattr(self, "hotkey", None) is not None:
            self.hotkey.stop()
        if getattr(self, "game_monitor", None) is not None:
            self.game_monitor.stop()
        if self.tray is not None:
            self.tray.hide()
        QApplication.quit()

    # ------------------------------------------------------------ 无边框窗口
    def toggle_maximize(self):
        """最大化 / 还原（最大化用可用工作区，避免盖住任务栏）。"""
        if self._title_maximized:
            if self._restore_geo is not None:
                self.setGeometry(self._restore_geo)
            self._title_maximized = False
        else:
            self._restore_geo = self.geometry()
            screen = self.screen() or QApplication.primaryScreen()
            if screen is not None:
                self.setGeometry(screen.availableGeometry())
            self._title_maximized = True
        self._sync_max_button()

    def _sync_max_button(self):
        btn = getattr(self, "btn_max", None)
        if btn is None:
            return
        btn.setText("❐" if self._title_maximized else "□")
        btn.setToolTip("还原" if self._title_maximized else "最大化")

    def nativeEvent(self, event_type, message):
        """无边框窗口下用系统命中测试恢复四周拖拽缩放。"""
        if sys.platform == "win32" and not self._title_maximized:
            try:
                import ctypes.wintypes as wt
                msg = wt.MSG.from_address(int(message))
            except Exception:
                return super().nativeEvent(event_type, message)
            if msg.message == 0x0084:              # WM_NCHITTEST
                x = ctypes.c_short(msg.lParam & 0xFFFF).value
                y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                # 标题栏按钮区域不参与缩放，避免误触
                for win_btn in (getattr(self, "btn_min", None),
                                getattr(self, "btn_max", None),
                                getattr(self, "btn_close", None)):
                    if win_btn is None:
                        continue
                    rect = QRect(win_btn.mapToGlobal(QPoint(0, 0)),
                                 win_btn.size())
                    if rect.contains(x, y):
                        return super().nativeEvent(event_type, message)
                b = 6
                g = self.geometry()
                on_left = x < g.left() + b
                on_right = x >= g.right() - b + 1
                on_top = y < g.top() + b
                on_bottom = y >= g.bottom() - b + 1
                if on_top and on_left:
                    return True, 13                # HTTOPLEFT
                if on_top and on_right:
                    return True, 14                # HTTOPRIGHT
                if on_bottom and on_left:
                    return True, 16                # HTBOTTOMLEFT
                if on_bottom and on_right:
                    return True, 17                # HTBOTTOMRIGHT
                if on_left:
                    return True, 10                # HTLEFT
                if on_right:
                    return True, 11                # HTRIGHT
                if on_top:
                    return True, 12                # HTTOP
                if on_bottom:
                    return True, 15                # HTBOTTOM
        return super().nativeEvent(event_type, message)

    def changeEvent(self, event):
        """窗口状态变化：最小化/隐藏时停止视频背景，还原时重新播放。"""
        if event.type() == QEvent.WindowStateChange:
            old_state = event.oldState()
            if self.isMinimized():
                self.bg_widget.stop_video()
            elif old_state & Qt.WindowMinimized:
                item = self._selected_item()
                if item is not None:
                    self.apply_game_background(item)
        elif event.type() == QEvent.Hide:
            self.bg_widget.stop_video()
        super().changeEvent(event)

    def closeEvent(self, event):
        if self.tray is not None and self.tray.isVisible():
            event.ignore()
            self.bg_widget.stop_video()
            self.hide()
            if not self._tray_tip_shown:
                self._tray_tip_shown = True
                self.tray.showMessage(
                    "仍在后台运行",
                    "程序已最小化到系统托盘，双击托盘图标可重新打开。",
                    QSystemTrayIcon.Information,
                    3000,
                )
        else:
            event.accept()
            QTimer.singleShot(0, QApplication.quit)

    # ------------------------------------------------------------ 图标
    def get_icon(self, path):
        if path in self._icon_cache:
            return self._icon_cache[path]
        icon = QIcon()
        fi = QFileInfo(path)
        if fi.exists():
            try:
                icon = self.icon_provider.icon(fi)
            except Exception:
                pass
        self._icon_cache[path] = icon
        return icon

    # ------------------------------------------------------------ 数据读写
    def load_data(self):
        try:
            self.items = self.store.load_items()
        except Exception as e:
            QMessageBox.warning(self, "读取失败", f"配置文件读取失败：\n{e}")
            self.items = []

    def save_data(self):
        try:
            self.store.save_items(self.items)
        except Exception as e:
            QMessageBox.warning(self, "保存失败", f"配置写入失败：\n{e}")

    # ------------------------------------------------------------ 背景
    def get_global_background(self):
        """返回主界面全局背景设置，供大屏模式作为兜底背景使用。

        全局自定义背景功能已移除，返回空背景 + 默认不透明度。
        """
        return "", DEFAULT_BG_OPACITY

    def get_game_background(self, item):
        """返回单个游戏的 (视频路径, 图片路径)，供大屏模式复用。"""
        return self.bg_service.get_game_background(item)

    def _selected_item(self):
        if 0 <= self._selected_index < len(self._rows):
            return self._rows[self._selected_index]
        return None

    def select_index(self, index, apply_background=False, scroll=True):
        """选中游戏架中的第 index 张卡片，并同步详情条。"""
        if not (0 <= index < len(self._rows)):
            return
        self._selected_index = index
        for i, tile in enumerate(self._tiles):
            tile.set_selected(i == index)
        self._update_detail()
        self._update_launch_button_text()
        if scroll and index < len(self._tiles):
            self.shelf_scroll.ensureWidgetVisible(self._tiles[index], 60, 0)
        if apply_background:
            self.apply_game_background(self._rows[index])

    def clear_selection(self):
        """取消所有卡片选中状态，隐藏详情条，恢复默认背景。"""
        self._selected_index = -1
        for tile in self._tiles:
            tile.set_selected(False)
        self._update_detail()
        self._update_launch_button_text()
        self.bg_widget.set_background("", DEFAULT_BG_OPACITY)

    def select_relative(self, delta):
        """键盘左右方向键在当前游戏架可见卡片中移动选中项。"""
        if not self._tiles:
            return
        index = (self._selected_index
                 if 0 <= self._selected_index < len(self._tiles) else 0)
        self.select_index(max(0, min(len(self._tiles) - 1, index + delta)))

    def show_all_games(self):
        """在原窗口内切换到「全部游戏」网格页，不再弹出独立窗口。"""
        if not self._rows:
            return
        self._rebuild_all_games_grid()
        self.all_games_title.setText(f"全部游戏 · 共 {len(self._rows)} 个")
        self.view_stack.setCurrentWidget(self.all_games_page)
        self.all_games_scroll.verticalScrollBar().setValue(0)

    def show_shelf(self):
        """返回横架页，恢复底部操作栏和详情条。"""
        self._bottom_bar.show()
        self.detail_bar.show()
        self.view_stack.setCurrentWidget(self.shelf_scroll)
        item = self._selected_item()
        if item is not None:
            self.apply_game_background(item)
        else:
            self.bg_widget.set_background("", DEFAULT_BG_OPACITY)

    def _rebuild_all_games_grid(self):
        """按当前窗口宽度重排全部游戏卡片。"""
        while self.all_games_grid.count():
            layout_item = self.all_games_grid.takeAt(0)
            widget = layout_item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

        width = self.view_stack.width() or (self.width() - 80)
        columns = max(1, (width - 40) // (GameTile.WIDTH + 18))
        for index, item in enumerate(self._rows):
            seconds = (self._row_seconds[index]
                       if index < len(self._row_seconds) else 0.0)
            tile = GameTile(item, seconds, self.get_icon(item.get("path", "")))
            tile.clicked.connect(lambda i=index: self._select_from_all_games(i))
            tile.doubleClicked.connect(lambda i=index: self.launch_row(i))
            tile.contextMenuRequested.connect(
                lambda pos, it=item: self.show_menu(it, pos))
            self.all_games_grid.addWidget(
                tile, index // columns, index % columns,
                Qt.AlignTop | Qt.AlignLeft)

    def _select_from_all_games(self, index):
        """网格页单击：同步详情条与背景，停留在网格页继续浏览。"""
        self.select_index(index, apply_background=True)

    def _update_detail(self):
        """刷新详情条：选中游戏的名称 / 时长 / 背景按钮状态。无选中时清空内容并透明。"""
        item = self._selected_item()
        if item is None:
            self.detail_name.setText("")
            self.detail_time.setText("")
            self.detail_name.setToolTip("")
            self.detail_bar.setToolTip("")
            self.detail_local_btn.hide()
            self.detail_save_btn.hide()
            # 无选中：详情条完全透明
            self.detail_bar.setStyleSheet("background: transparent; border: none;")
            return
        # 有选中：恢复默认 QSS 样式
        self.detail_bar.setStyleSheet("")
        self.detail_local_btn.show()
        self.detail_save_btn.show()

        path = item.get("path", "") or ""
        text = path or "未设置程序路径"
        if path and not os.path.exists(path):
            text = f"文件不存在：{path}"
        self.detail_name.setText(item.get("name", "") or "未命名游戏")
        self.detail_name.setToolTip(text)
        self.detail_bar.setToolTip(text)
        seconds = (self._row_seconds[self._selected_index]
                   if self._selected_index < len(self._row_seconds) else 0.0)
        self.detail_time.setText("⏱ " + format_playtime(seconds))

    def choose_selected_background(self, _checked=False):
        item = self._selected_item()
        if item is not None:
            self.choose_custom_background(item)

    def apply_game_background(self, item):
        # 大屏正在显示时由大屏自己的背景层渲染，避免同一视频被解码两次
        if self._big_picture is not None and self._big_picture.isVisible():
            return
        video, image = self.bg_service.get_game_background(item)
        if video and self.bg_widget.play_video(video, image or ""):
            self.statusBar().showMessage(f"背景：{item.get('name', '')}", 3000)
            return
        if image:
            self.bg_widget.set_background(image, DEFAULT_BG_OPACITY)
            self.statusBar().showMessage(f"背景：{item.get('name', '')}", 3000)
            return
        # 该游戏没有背景 → 恢复系统默认原色背景
        self.bg_widget.set_background("", DEFAULT_BG_OPACITY)
        self.statusBar().showMessage(
            "该游戏还没有背景，点击「本地背景」选择图片或视频", 4000)

    def choose_custom_background(self, item, parent=None):
        """详情条「本地背景」按钮：切换到背景选择页（内嵌，按游戏名过滤）。"""
        game_name = item.get("name", "")
        self.bg_picker_page.set_game(game_name)
        self.bg_widget.set_background("", DEFAULT_BG_OPACITY)
        self._bottom_bar.hide()
        self.detail_bar.hide()
        self.view_stack.setCurrentWidget(self.bg_picker_page)

    def _on_bg_picked(self, path):
        """从背景选择页选中一个文件，设为当前游戏背景。"""
        item = self._selected_item()
        if not item:
            return
        self.bg_service.set_local_background(item, path)
        self.apply_game_background(item)
        self.background_updated.emit(item)
        self.statusBar().showMessage(f"已使用背景：{os.path.basename(path)}", 4000)
        self.show_shelf()

    @staticmethod
    def _alive_widget(widget, fallback):
        """弹窗父窗口可能在大屏关闭后被销毁 / 隐藏，此时回退到主窗口。"""
        if widget is None:
            return fallback
        try:
            if widget.isVisible():
                return widget
        except RuntimeError:
            pass
        return fallback

    def read_local_playtime(self):
        """读取本地时长原始记录（保留原始进程名大小写）。"""
        return self.store.read_playtime()

    def load_playtime(self):
        return self.store.load_playtime()

    # ------------------------------------------------------------ 云同步
    def sync_cloud(self):
        """点击「同步」：后台线程拉取飞书多维表格中的游戏时长。"""
        if self._syncing:
            return
        self._syncing = True
        self.btn_sync.setEnabled(False)
        self.btn_sync.setText("☁ 同步中…")
        self.statusBar().showMessage("正在从云端同步游戏时长…")
        threading.Thread(target=self._fetch_cloud_playtime, daemon=True).start()

    def _fetch_cloud_playtime(self):
        """子线程：调用 SearchTableAPI，结果通过信号回到主线程。"""
        try:
            from Src.FeishuAPI.SearchTableAPI import SearchTable
            data = SearchTable() or {}
            if not isinstance(data, dict):
                raise ValueError("云端返回的数据格式不正确")
            self.cloud_sync_finished.emit(data, "")
        except Exception as e:
            self.cloud_sync_finished.emit({}, str(e))

    def on_cloud_synced(self, data, error):
        """主线程：恢复按钮并合并云端时长到本地 playtime.json。"""
        self._syncing = False
        self.btn_sync.setEnabled(True)
        self.btn_sync.setText("☁ 同步")

        if error:
            self.statusBar().showMessage("云同步失败", 4000)
            QMessageBox.warning(self, "云同步失败", f"无法获取云端数据：\n{error}")
            return
        if not data:
            self.statusBar().showMessage("云端暂无时长数据", 4000)
            return

        updated = self.merge_playtime(data)
        self.refresh_games()
        self.statusBar().showMessage(
            f"云同步完成：云端 {len(data)} 条记录，更新本地 {updated} 条", 5000)

    def merge_playtime(self, cloud):
        """把云端时长合并进本地记录：同名游戏取较大值，保留本地独有记录。"""
        try:
            return self.store.merge_playtime(cloud)
        except OSError as e:
            QMessageBox.warning(self, "保存失败", f"本地时长写入失败：\n{e}")
            return 0

    # ------------------------------------------------------------ 云端上传
    def upload_cloud(self):
        """点击「上传」：确认后把本地时长写入云端表格。"""
        if self._uploading:
            return
        local = self.read_local_playtime()
        if not local:
            QMessageBox.information(self, "提示", "本地暂无可上传的时长记录。")
            return
        ret = QMessageBox.question(
            self, "确认上传",
            f"把本地 {len(local)} 条游戏时长上传到云端表格？\n\n"
            "云端已有同名游戏会被更新为本地时长，本地独有的游戏会新增记录。")
        if ret != QMessageBox.Yes:
            return

        self._uploading = True
        self.btn_upload.setEnabled(False)
        self.btn_upload.setText("⬆ 上传中…")
        self.statusBar().showMessage("正在上传本地时长到云端表格…")
        threading.Thread(target=self._do_upload, args=(local,), daemon=True).start()

    def _do_upload(self, local):
        """子线程：比对云端记录后逐条更新 / 新增，结果通过信号回到主线程。"""
        updated = 0
        added = 0
        try:
            from Src.FeishuAPI.SearchTableAPI import create_client, SearchTableRecords
            from Src.FeishuAPI.UpdateTableAPI import UpdateTable
            from Src.FeishuAPI.AddRecordAPI import AddRecord

            client = create_client()
            cloud = SearchTableRecords(client)

            for name, raw in local.items():
                try:
                    value = float(raw)
                except (TypeError, ValueError):
                    continue

                exist = cloud.get(str(name).lower())
                if exist:
                    record_id, cloud_value = exist
                    try:
                        unchanged = abs(float(cloud_value) - value) < 1e-6
                    except (TypeError, ValueError):
                        unchanged = False
                    if unchanged:
                        continue
                    if UpdateTable(record_id, name, value, client):
                        updated += 1
                elif AddRecord(name, value, client):
                    added += 1

            self.cloud_upload_finished.emit(updated, added, "")
        except Exception as e:
            self.cloud_upload_finished.emit(updated, added, str(e))

    def on_cloud_uploaded(self, updated, added, error):
        """主线程：恢复按钮并提示上传结果。"""
        self._uploading = False
        self.btn_upload.setEnabled(True)
        self.btn_upload.setText("⬆ 上传")

        if error:
            self.statusBar().showMessage("云端上传失败", 4000)
            QMessageBox.warning(
                self, "云端上传失败",
                f"上传过程中出现问题：\n{error}\n\n"
                f"已更新 {updated} 条，新增 {added} 条。")
            return

        self.statusBar().showMessage(
            f"上传完成：更新 {updated} 条，新增 {added} 条", 5000)

    # ------------------------------------------------------------ 刷新游戏架
    def refresh_games(self):
        """按排序条件重建 Switch 风格横向游戏架。"""
        playtime = self.load_playtime()

        # 收集所有游戏（含原始秒数）
        display = []                          # [(item, seconds), ...]
        for item in self.items:
            path = item.get("path", "")

            exe_name = os.path.basename(path.strip().strip('"')).lower()
            raw = playtime.get(exe_name, 0)
            # playtime.json 中若存了字符串数字，统一转成 float
            try:
                seconds = float(raw)
            except (TypeError, ValueError):
                seconds = 0.0

            display.append((item, seconds))

        # 第二步：按当前排序状态排序（时长按数值排序）
        if self._sort_column is not None:
            reverse = (self._sort_order == Qt.DescendingOrder)
            if self._sort_column == 1:
                display.sort(key=lambda x: x[1], reverse=reverse)
            elif self._sort_column == 0:
                display.sort(
                    key=lambda x: str(x[0].get("name", "")).lower(),
                    reverse=reverse,
                )
            elif self._sort_column == 2:
                # ★ [新增] 按「上次游玩时间」排序
                # 老数据无 last_played_at 字段 → 用 0 兜底，倒序时自然沉到末尾
                display.sort(
                    key=lambda x: float(x[0].get("last_played_at") or 0),
                    reverse=reverse,
                )

        # 记录刷新前的选中项，重建后按 id 恢复
        previous = self._selected_item()
        previous_id = previous.get("id", "") if previous else ""

        # 第三步：清空旧卡片并重建
        while self.shelf_layout.count():
            layout_item = self.shelf_layout.takeAt(0)
            widget = layout_item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

        self._rows = []
        self._tiles = []
        self._row_seconds = []

        if not display:
            empty = QLabel("暂无已登记的游戏\n点击下方「＋ 登记游戏」开始")
            empty.setObjectName("shelfEmpty")
            empty.setAlignment(Qt.AlignCenter)
            self.shelf_layout.addWidget(empty, 0, Qt.AlignCenter)
            self._selected_index = -1
            self._update_detail()
        else:
            # _rows / _row_seconds 始终保存完整排序结果，供「全部游戏」和启动使用；
            # 横架上只放前 SHELF_MAX_TILES 张卡片，末尾追加「全部游戏」入口。
            self._rows = [item for item, _ in display]
            self._row_seconds = [seconds for _, seconds in display]
            for index, (item, seconds) in enumerate(display[:SHELF_MAX_TILES]):
                tile = GameTile(item, seconds, self.get_icon(item.get("path", "")))
                tile.clicked.connect(
                    lambda i=index: self.select_index(i, apply_background=True))
                tile.doubleClicked.connect(lambda i=index: self.launch_row(i))
                tile.contextMenuRequested.connect(
                    lambda pos, it=item: self.show_menu(it, pos))
                self.shelf_layout.addWidget(tile, 0, Qt.AlignCenter)
                self._tiles.append(tile)

            more = AllGamesTile(len(display))
            more.clicked.connect(self.show_all_games)
            self.shelf_layout.addWidget(more, 0, Qt.AlignCenter)

            # 记录刷新前的选中项；首次进入（无 previous_id）时不选中任何卡片
            restore = -1
            for index, item in enumerate(self._rows):
                if item.get("id") == previous_id:
                    restore = index
                    break
            self._selected_index = -1
            if restore >= 0:
                self.select_index(restore, scroll=False)
            else:
                self._update_detail()

        self.statusBar().showMessage(
            f"共 {len(self.items)} 个游戏，横架显示 {len(self._tiles)} 个，"
            "其余见末尾「全部游戏」"
        )

    # ------------------------------------------------------------ 增 / 改 / 删
    # 已完成学习
    def add_item(self):
        dlg = GameDialog(self)
        if dlg.exec_() == QDialog.Accepted:
            data = dict(dlg.result_data)
            data["id"] = uuid.uuid4().hex
            self.items.append(data)
            self.save_data()
            self.refresh_games()

    def _selected_rows(self):
        return [self._selected_index] if self._selected_item() is not None else []

    def edit_selected(self):
        rows = self._selected_rows()
        if not rows:
            QMessageBox.information(self, "提示", "请先选择要编辑的游戏。")
            return
        item = self._rows[rows[0]]
        self.edit_game(item)

    def delete_selected(self):
        rows = self._selected_rows()
        if not rows:
            QMessageBox.information(self, "提示", "请先选择要删除的游戏。")
            return
        names = "、".join(self._rows[r].get("name", "") for r in rows)
        ret = QMessageBox.question(
            self, "确认删除", f"确定要删除以下登记项吗？\n\n{names}")
        if ret != QMessageBox.Yes:
            return
        del_ids = {self._rows[r]["id"] for r in rows}
        self.items = [it for it in self.items if it["id"] not in del_ids]
        self.save_data()
        self.refresh_games()

    # ------------------------------------------------------------ 启动
    def _update_launch_button_text(self):
        """根据选中游戏的运行状态切换启动按钮文字。"""
        # 启动中状态：按钮显示"启动中"并禁用
        if self._launching_exe:
            self.btn_open.setText("⏳ 启动中…")
            self.btn_open.setEnabled(False)
            return
        item = self._selected_item()
        if item is None:
            self.btn_open.setText("▶ 启动")
            self.btn_open.setEnabled(True)
            return
        path = item.get("path", "") or ""
        exe = path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1].lower()
        if exe in self._running_exes:
            self.btn_open.setText("▶ 返回游戏")
        else:
            self.btn_open.setText("▶ 启动")
        self.btn_open.setEnabled(True)

    def _focus_game_window(self, exe_name):
        """把已运行游戏的主窗口切到前台（按进程名匹配窗口标题）。"""
        if sys.platform != "win32":
            return
        try:
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            found_hwnd = None
            pid_buffer = wintypes.DWORD()
            WNDENUMPROC = ctypes.WINFUNCTYPE(
                wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

            def _enum_callback(hwnd, _lp):
                nonlocal found_hwnd
                if not user32.IsWindowVisible(hwnd):
                    return True
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_buffer))
                try:
                    import psutil
                    p = psutil.Process(pid_buffer.value)
                    if (p.name() or "").lower() == exe_name:
                        found_hwnd = hwnd
                        return False
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
                return True

            user32.EnumWindows(WNDENUMPROC(_enum_callback), 0)
            if found_hwnd is not None:
                user32.AllowSetForegroundWindow(-1)
                user32.ShowWindow(found_hwnd, 9)       # SW_RESTORE
                user32.SetForegroundWindow(found_hwnd)
                user32.BringWindowToTop(found_hwnd)
        except Exception:
            pass

    def _clear_launching_if_still(self, exe_lower):
        """超时兜底：启动 5 秒后若 monitor 仍未检测到进程，清除启动中状态。"""
        if self._launching_exe == exe_lower and exe_lower not in self._running_exes:
            self._launching_exe = ""
            self._update_launch_button_text()

    def launch_selected_row(self):
        rows = self._selected_rows()
        if not rows:
            return
        self.launch_row(rows[0])

    def launch_row(self, row):
        from Src.Logger import get_logger
        log = get_logger("Launch")
        if row < 0 or row >= len(self._rows):
            return
        item = self._rows[row]
        path = item.get("path", "") or ""
        exe = path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1].lower()
        # 已运行的游戏：切回前台而非重复启动
        if exe and exe in self._running_exes:
            log.info("切回运行中的游戏 exe=%s", exe)
            self._focus_game_window(exe)
            return
        log.info("启动游戏 name=%s path=%s", item.get("name", ""), path)
        self.launch(item)

    # ------------------------------------------------------------ 大屏模式
    def open_big_picture(self):
        win = self._big_picture
        # 实例存在且只是被隐藏（未关闭）→ 直接唤回前台，不重复创建
        if win is not None:
            win.bring_to_front()
            return
        playtime = self.load_playtime()
        win = BigPictureWindow(
            self, self.items, playtime, self.get_icon, self.launch,
            gamepad=self.gamepad, background_api=self,
            playtime_loader=self.load_playtime)
        self._big_picture = win

    def toggle_big_picture(self):
        """手柄组合键 / F11 切换：可见则隐藏（保活），否则唤回或新建。"""
        win = self._big_picture
        if win is not None and win.isVisible():
            win.hide()
        else:
            self.open_big_picture()

    def _on_gamepad_home(self):
        """手柄 Home 键：大屏已隐藏时（游戏中）唤回大屏，不影响大屏可见时的行为。"""
        win = self._big_picture
        if win is not None and not win.isVisible():
            try:
                win.bring_to_front()
            except RuntimeError:
                self._big_picture = None

    def _request_bp_return_after_exit(self):
        """大屏启动游戏时调用：标记游戏退出后自动回到大屏。"""
        self._bp_return_after_exit = True

    def _big_picture_closed(self, win):
        """大屏被真正关闭（Esc）时清掉引用，下次唤醒需重建。"""
        if self._big_picture is win:
            self._big_picture = None

    def refresh_big_picture_playtime(self):
        """时长更新后同步刷新大屏卡片，避免游戏结束后大屏显示旧时长。"""
        win = self._big_picture
        if win is None:
            return
        try:
            win.refresh_playtime()
        except RuntimeError:
            # 大屏的 C++ 对象已销毁，清掉悬空引用
            self._big_picture = None

    def _on_game_exited(self, _name):
        """从大屏启动的游戏退出后，自动把隐藏的大屏唤回前台。"""
        from Src.Logger import get_logger
        get_logger("Launch").info("游戏退出 name=%s", _name)
        if not self._bp_return_after_exit:
            return
        self._bp_return_after_exit = False
        win = self._big_picture
        if win is None or win.isVisible():
            return
        try:
            win.bring_to_front()
        except RuntimeError:
            self._big_picture = None


    def launch(self, item):
        path = item.get("path", "").strip().strip('"')
        exe_name = os.path.basename(path)
        args = item.get("args", "").strip()
        if not path:
            return
        if not os.path.exists(path):
            QMessageBox.warning(
                self, "无法启动",
                f"文件不存在：\n{path}\n\n请检查游戏是否已被移动或卸载。")
            return
        if not is_program_file(path):
            QMessageBox.warning(
                self, "无法启动",
                f"该路径不是可执行程序：\n{path}")
            return

        cwd = os.path.dirname(path) or None
        _log = self._launch_log  # 下面定义
        _log(f"=== launch() called ===")
        _log(f"  path       = {path}")
        _log(f"  exe_name   = {exe_name}")
        _log(f"  args       = {args!r}")
        _log(f"  cwd        = {cwd}")
        _log(f"  sys.executable = {sys.executable}")
        _log(f"  frozen?    = {getattr(sys, 'frozen', False)}")
        _log(f"  platform   = {sys.platform}")
        _log(f"  os.path.exists(path) = {os.path.exists(path)}")
        _log(f"  os.path.exists(cwd)  = {os.path.exists(cwd) if cwd else 'N/A'}")
        _log(f"  os.path.isfile(path) = {os.path.isfile(path)}")

        # ★ [新增] 启动前自动备份存档（同步执行，保证备份的是开玩前的状态）
        if self.save_snapshots.auto_enabled(item) and \
                self.save_snapshots.dirs_for(item):
            try:
                self.save_snapshots.create_snapshot(item, label="启动前")
                self.statusBar().showMessage(
                    f"已自动备份「{item.get('name', '')}」存档", 3000)
            except (SnapshotError, OSError) as e:
                _log(f"  [快照] 启动前备份失败: {e}")

        try:
            threading.Thread(
                target=track_playtime,
                args=(self.playtime_updated.emit, exe_name, PLAY_TIME_FILE, 5),
                kwargs={"on_exit": lambda: self._on_launched_game_exit(item)},
                daemon=True,
            ).start()

            launched_via_shell = False
            if sys.platform == "win32":
                try:
                    extra = shlex.split(args) if args else []
                    proc = subprocess.Popen(
                        [path] + extra,
                        cwd=cwd,
                        shell=False,
                        creationflags=0x00000000,
                        env=_get_clean_qt_env(),  # <--- 关键：传入清理过的环境
                    )
                    _log(f"  Popen succeeded, pid={proc.pid}, returncode={proc.returncode}")
                except OSError as e:
                    # ★ [新增] WinError 740: ERROR_ELEVATION_REQUIRED
                    # 目标 exe 在 manifest 里标记 requireAdministrator，普通权限 Popen 会直接拒绝。
                    # 回退到 ShellExecuteW(verb="runas")：这是 Windows 唯一能在普通权限进程里
                    # 拉起管理员权限进程的官方路径，会弹 UAC 框由用户授权。
                    # 注意：cmd /c start 不会触发 UAC（cmd 本身普通权限，子进程继承普通权限）；
                    #       os.startfile() 不支持显式设置 cwd，游戏会因找不到相对路径资源卡住。
                    winerror = getattr(e, "winerror", None)
                    if winerror == 740:
                        _log(f"  [740] 需要 UAC 提权，回退到 ShellExecuteW(runas) path={path!r}, cwd={cwd}")
                        try:
                            import ctypes
                            extra_str = " ".join(extra) if extra else ""
                            # ShellExecuteW 的第 5 个参数 lpDirectory 即工作目录，
                            # 第 2 个参数 verb="runas" 触发 UAC 提权弹窗。
                            res = ctypes.windll.shell32.ShellExecuteW(
                                None, "runas", path, extra_str or None, cwd, 1)
                            # 返回值 <= 32 表示失败；> 32 表示成功
                            if res <= 32:
                                raise OSError(
                                    f"ShellExecuteW(runas) 失败，返回码={res} "
                                    f"（用户可能取消了 UAC，或游戏路径无效）")
                            launched_via_shell = True
                            _log(f"  ShellExecuteW(runas) 已调用，返回码={res}（UAC 授权后由系统拉起进程）")
                        except Exception as se:
                            _log(f"  [740 回退失败] {type(se).__name__}: {se}")
                            QMessageBox.critical(
                                self, "启动失败",
                                f"游戏需要管理员权限，但 UAC 授权失败：\n{se}\n\n"
                                f"请确认在 UAC 弹窗中点击「是」。")
                            return False
                    else:
                        raise
            elif args:
                subprocess.Popen([path] + shlex.split(args), cwd=cwd)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path], cwd=cwd)
            else:
                subprocess.Popen(["xdg-open", path], cwd=cwd)

            tip = "已启动（UAC 授权后生效）：" if launched_via_shell else "已启动："
            self.statusBar().showMessage(f"{tip}{item.get('name', '')}", 4000)

            # ★ [新增] 记录「上次游玩时间」：启动时立即写入，
            #   用于默认按最近游玩倒序排列。启动成功即代表用户真的要玩了。
            try:
                item["last_played_at"] = time.time()
                self.save_data()
                # 启动后重建游戏架，让最近玩的游戏立即排到最前
                self.refresh_games()
            except Exception as _e:
                _log(f"  [last_played_at] 写入失败: {_e}")

            # 设置"启动中"状态，等 monitor 检测到进程后自动切换
            exe_lower = exe_name.lower()
            self._launching_exe = exe_lower
            self._update_launch_button_text()
            # 超时兜底：5 秒后若 monitor 仍未检测到进程，清除启动中状态
            QTimer.singleShot(5000, lambda: self._clear_launching_if_still(exe_lower))
            return True
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            _log(f"  [EXCEPTION] {type(e).__name__}: {e}\n{tb}")
            QMessageBox.critical(self, "启动失败", f"无法启动该游戏：\n{e}")
            return False

    def _on_launched_game_exit(self, item):
        """游戏退出后的统一回调（运行在计时线程中）。

        先做退出后存档快照，再通过信号通知 GUI 线程：若是从大屏启动的，
        自动把隐藏的大屏唤回前台。
        """
        try:
            self._snapshot_after_exit(item)
        except Exception:
            pass
        try:
            self.game_exited.emit(item.get("name", ""))
        except Exception:
            pass

    def _launch_log(self, msg):
        """统一日志：写入 ~/MPGameLogs/app_YYYYMMDD.log。"""
        from Src.Logger import get_logger
        try:
            get_logger("Launch").info(msg)
        except Exception:
            pass

    # ------------------------------------------------------------ 右键菜单
    def show_menu(self, item, global_pos):
        try:
            index = next(i for i, it in enumerate(self._rows) if it is item)
        except StopIteration:
            return
        self.select_index(index)

        menu = QMenu(self)
        act_open = menu.addAction("▶ 启动")
        act_folder = menu.addAction("📂 打开所在文件夹")
        act_snapshot = menu.addAction("💾 存档快照…")
        menu.addSeparator()
        act_edit = menu.addAction("✎ 编辑")
        act_del = menu.addAction("🗑 删除")

        action = menu.exec_(global_pos)

        if action == act_open:
            self.launch_row(index)
        elif action == act_folder:
            self.open_folder(item.get("path", ""))
        elif action == act_snapshot:
            self.open_snapshots()
        elif action == act_edit:
            self.edit_selected()
        elif action == act_del:
            self.delete_selected()

    def keyPressEvent(self, event):
        """键盘操作：左右方向键在当前游戏架中移动选中项。"""
        if isinstance(QApplication.focusWidget(), QLineEdit):
            super().keyPressEvent(event)
            return
        key = event.key()
        if (key == Qt.Key_Escape
                and self.view_stack.currentWidget() in
                (self.all_games_page, self.album_page)):
            self.show_shelf()
            return
        if key == Qt.Key_Left:
            self.select_relative(-1)
            return
        if key == Qt.Key_Right:
            self.select_relative(1)
            return
        super().keyPressEvent(event)

    def _launch_from_shortcut(self):
        """Enter 启动选中游戏；输入框聚焦时不触发。"""
        if isinstance(QApplication.focusWidget(), QLineEdit):
            return
        self.launch_selected_row()

    def open_folder(self, path):
        if not path or not os.path.exists(path):
            QMessageBox.warning(self, "提示", "文件不存在，无法定位。")
            return
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", path])
            else:
                subprocess.Popen(["xdg-open", os.path.dirname(path)])
        except Exception as e:
            QMessageBox.warning(self, "打开失败", str(e))

"""游戏登记对话框"""
class GameDialog(QDialog):
    """新增 / 编辑游戏信息（仅允许选择程序）"""

    def __init__(self, parent=None, data=None):
        super().__init__(parent)
        self.result_data = {}
        self._is_edit = bool(data)   # 编辑已有游戏时不强制校验支持清单
        self.setWindowTitle("编辑游戏" if data else "登记游戏")
        self.setMinimumWidth(540)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)

        self.name_edit = QLineEdit((data or {}).get("name", ""))
        self.name_edit.setPlaceholderText("例如：原神、赛博朋克2077")

        self.path_edit = QLineEdit((data or {}).get("path", ""))
        self.path_edit.setPlaceholderText(r"例如：D:\Games\xxx\xxx.exe")
        browse_btn = QPushButton("浏览…")
        browse_btn.clicked.connect(self.browse)
        path_row = QHBoxLayout()
        path_row.setContentsMargins(0, 0, 0, 0)
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(browse_btn)
        path_widget = QWidget()
        path_widget.setLayout(path_row)

        self.args_edit = QLineEdit((data or {}).get("args", ""))
        self.args_edit.setPlaceholderText("可选，例如：-windowed -novid")

        self.desc_edit = QLineEdit((data or {}).get("desc", ""))
        self.desc_edit.setPlaceholderText("可选，例如：Steam 版 / 单机 / 联机")

        # ★ [新增] 多存档目录配置（快照备份用）
        self.save_list = QListWidget()
        self.save_list.setObjectName("saveDirList")
        self.save_list.setFixedHeight(76)
        self.save_list.setToolTip(
            "该游戏的存档所在目录，可添加多个；快照备份会打包这些目录。")
        for directory in (data or {}).get("save_dirs", []) or []:
            if isinstance(directory, str) and directory.strip():
                self.save_list.addItem(directory)
        add_dir_btn = QPushButton("添加目录…")
        remove_dir_btn = QPushButton("移除选中")
        add_dir_btn.clicked.connect(self.browse_save_dir)
        remove_dir_btn.clicked.connect(self.remove_save_dir)
        save_row = QHBoxLayout()
        save_row.setContentsMargins(0, 0, 0, 0)
        save_row.setSpacing(6)
        save_row.addWidget(add_dir_btn)
        save_row.addWidget(remove_dir_btn)
        save_row.addStretch(1)
        save_widget = QWidget()
        save_layout = QVBoxLayout(save_widget)
        save_layout.setContentsMargins(0, 0, 0, 0)
        save_layout.setSpacing(4)
        save_layout.addWidget(self.save_list)
        save_layout.addLayout(save_row)

        form.addRow("游戏名称：", self.name_edit)
        form.addRow("程序路径：", path_widget)
        form.addRow("启动参数：", self.args_edit)
        form.addRow("备注说明：", self.desc_edit)
        form.addRow("存档目录：", save_widget)
        layout.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("确定")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def browse_save_dir(self):
        """添加一个存档目录。"""
        start_dir = os.path.expanduser("~")
        directory = QFileDialog.getExistingDirectory(
            self, "选择游戏存档目录", start_dir)
        if not directory:
            return
        directory = os.path.normpath(directory)
        existing = {self.save_list.item(i).text()
                    for i in range(self.save_list.count())}
        if directory not in existing:
            self.save_list.addItem(directory)

    def remove_save_dir(self):
        """移除选中的存档目录。"""
        row = self.save_list.currentRow()
        if row >= 0:
            self.save_list.takeItem(row)

    def browse(self):
        start_dir = os.path.expanduser("~")
        cur = self.path_edit.text().strip()
        if cur and os.path.isdir(os.path.dirname(cur)):
            start_dir = os.path.dirname(cur)

        path, _ = QFileDialog.getOpenFileName(
            self, "选择要登记的游戏程序", start_dir, BROWSE_FILTER)
        if not path:
            return
        path = os.path.normpath(path)
        if not is_program_file(path):
            QMessageBox.warning(
                self, "不是游戏程序",
                "请选择游戏可执行程序（如 .exe / .bat / .lnk 等），"
                "不要选择普通文档或文件夹。")
            return
        self.path_edit.setText(path)
        if not self.name_edit.text().strip():
            self.name_edit.setText(os.path.splitext(os.path.basename(path))[0])

    def accept(self):
        name = self.name_edit.text().strip()
        path = self.path_edit.text().strip().strip('"')
        if not name:
            QMessageBox.warning(self, "提示", "请填写游戏名称！")
            return
        if not path:
            QMessageBox.warning(self, "提示", "请选择游戏程序路径！")
            return

        if os.path.exists(path):
            if not is_program_file(path):
                QMessageBox.warning(
                    self, "不是游戏程序",
                    f"该路径不是可执行程序：\n{path}\n\n"
                    "本工具只登记游戏程序，不登记普通文件。")
                return
        else:
            ret = QMessageBox.question(
                self, "提示", f"该路径当前不存在：\n{path}\n\n仍然保存吗？")
            if ret != QMessageBox.Yes:
                return

        # ★ 新增游戏必须命中受支持清单（编辑已有游戏时不拦截）
        if not self._is_edit and not is_supported_game(path):
            exe_name = os.path.basename(path)
            QMessageBox.warning(
                self, "暂不支持该游戏",
                f"该游戏暂不在本工具的支持清单内：\n{exe_name}\n\n"
                "如需新增支持，请将其 exe 文件名加入 "
                "Src/Data/SupportedGames.py。")
            return

        self.result_data = {
            "name": name,
            "path": path,
            "args": self.args_edit.text().strip(),
            "desc": self.desc_edit.text().strip(),
            "save_dirs": [
                self.save_list.item(i).text()
                for i in range(self.save_list.count())],
        }
        super().accept()




"""Main"""
def Main():
    from Src.Logger import get_logger, setup_faulthandler

    # faulthandler 崩溃日志 → ~/MPGameLogs/crash_YYYYMMDD.log
    setup_faulthandler()

    log = get_logger("Main")
    log.info("=" * 50)
    log.info("MPGameStarter 启动")
    log.info("  python=%s  frozen=%s", sys.executable, getattr(sys, "frozen", False))

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setWindowIcon(get_app_icon())
    app.setQuitOnLastWindowClosed(False)
    apply_theme(app)
    win = GameManager()
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    Main()