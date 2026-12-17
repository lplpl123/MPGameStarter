# -*- coding: utf-8 -*-
"""大屏模式（类似 Steam Big Picture）"""

import os
import sys
import math
import time
import ctypes
import logging
import subprocess

import psutil

from PyQt5.QtCore import (
    Qt, QObject, QTimer, QDateTime, QPointF, pyqtSignal,
    QPropertyAnimation, QEasingCurve, QPoint,
)

from PyQt5.QtGui import (
    QRegion, QPixmap, QPainter, QPen, QColor, QPolygonF, QCursor,
)

from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QScrollArea, QFrame, QDialog, QMessageBox, QSlider,
)

from Src.Config import DEFAULT_BG_OPACITY
from Src.GUI.BackgroundWidget import BackgroundWidget
from Src.Tools.FormatTools import format_playtime
from Src.Tools.SoundPlayer import click_sound
from Src.Services.SystemVolume import SystemVolume

logger = logging.getLogger(__name__)


def _force_foreground(widget):
    """Windows 下把窗口强行提到前台，绕过后台焦点窃取限制。

    大屏从隐藏态被手柄唤醒时，activateWindow 偶尔会被系统拦截；
    这里用 AllowSetForegroundWindow + SetForegroundWindow 兜底。
    """
    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
        user32 = ctypes.windll.user32
        user32.AllowSetForegroundWindow(-1)   # ASFW_ANY
        user32.ShowWindow(hwnd, 9)            # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
    except Exception:
        pass


# ---------------------------------------------------------------- Windows 电源
_EWX_POWEROFF = 0x0008
_TOKEN_ADJUST_PRIVILEGES = 0x0020
_TOKEN_QUERY = 0x0008
_SE_PRIVILEGE_ENABLED = 0x0002


def _win_error_text():
    """把当前线程的 Windows 错误码转成可读文本。"""
    try:
        code = ctypes.windll.kernel32.GetLastError()
        try:
            return f"{ctypes.FormatError(code)}（错误码 {code}）"
        except Exception:
            return f"错误码 {code}"
    except Exception:
        return "未知错误"


def _enable_shutdown_privilege():
    """为当前进程启用 SeShutdownPrivilege（关机 / 待机 API 要求）。"""
    if sys.platform != "win32":
        return False
    try:
        from ctypes import wintypes

        advapi32 = ctypes.windll.advapi32
        kernel32 = ctypes.windll.kernel32

        class _LUID(ctypes.Structure):
            _fields_ = [("LowPart", wintypes.DWORD),
                        ("HighPart", wintypes.LONG)]

        class _LUID_AND_ATTRIBUTES(ctypes.Structure):
            _fields_ = [("Luid", _LUID), ("Attributes", wintypes.DWORD)]

        class _TOKEN_PRIVILEGES(ctypes.Structure):
            _fields_ = [("PrivilegeCount", wintypes.DWORD),
                        ("Privileges", _LUID_AND_ATTRIBUTES * 1)]

        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        advapi32.OpenProcessToken.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.LookupPrivilegeValueW.argtypes = [
            wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(_LUID)]
        advapi32.LookupPrivilegeValueW.restype = wintypes.BOOL
        advapi32.AdjustTokenPrivileges.argtypes = [
            wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(_TOKEN_PRIVILEGES),
            wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
        advapi32.AdjustTokenPrivileges.restype = wintypes.BOOL

        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(
                kernel32.GetCurrentProcess(),
                _TOKEN_ADJUST_PRIVILEGES | _TOKEN_QUERY,
                ctypes.byref(token)):
            logger.warning("获取进程令牌失败：%s", _win_error_text())
            return False
        try:
            luid = _LUID()
            if not advapi32.LookupPrivilegeValueW(
                    None, "SeShutdownPrivilege", ctypes.byref(luid)):
                logger.warning("查询关机权限失败：%s", _win_error_text())
                return False
            privileges = _TOKEN_PRIVILEGES()
            privileges.PrivilegeCount = 1
            privileges.Privileges[0].Luid = luid
            privileges.Privileges[0].Attributes = _SE_PRIVILEGE_ENABLED
            advapi32.AdjustTokenPrivileges(
                token, False, ctypes.byref(privileges), 0, None, None)
            # 该 API 失败时不返回 0，只能通过 GetLastError 判断是否真正生效
            return kernel32.GetLastError() == 0
        finally:
            kernel32.CloseHandle(token)
    except Exception:
        logger.warning("启用关机权限异常", exc_info=True)
        return False


def shutdown_windows():
    """关闭计算机，返回 (是否成功, 失败原因)。"""
    if sys.platform != "win32":
        return False, "仅支持 Windows 系统"
    error = ""
    if _enable_shutdown_privilege():
        try:
            # EWX_POWEROFF：关闭系统并切断电源
            if ctypes.windll.user32.ExitWindowsEx(_EWX_POWEROFF, 0):
                return True, ""
            error = _win_error_text()
        except Exception:
            logger.warning("调用 ExitWindowsEx 失败", exc_info=True)
            error = "调用系统关机接口失败"
    else:
        error = "未能获取关机权限"

    # 兜底：使用系统 shutdown 命令，部分环境只对该命令放行
    try:
        result = subprocess.run(
            ["shutdown", "/s", "/t", "0"],
            creationflags=0x08000000,       # CREATE_NO_WINDOW
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if result.returncode == 0:
            return True, ""
        error = f"{error}；shutdown 命令返回码 {result.returncode}"
    except Exception as exc:
        error = f"{error}；{exc}"
    return False, error


def sleep_windows():
    """让计算机进入待机（睡眠）状态，返回 (是否成功, 失败原因)。"""
    if sys.platform != "win32":
        return False, "仅支持 Windows 系统"
    _enable_shutdown_privilege()   # 失败也继续尝试，部分系统无需该权限
    try:
        # bHibernate=False（睡眠）、bForce=True、bWakeupEventsDisabled=False
        if ctypes.windll.powrprof.SetSuspendState(False, True, False):
            return True, ""
        return False, _win_error_text()
    except Exception as exc:
        logger.warning("调用 SetSuspendState 失败", exc_info=True)
        return False, str(exc)


ACCENT = "#22d3ee"

QSS = f"""
QWidget#bigPictureRoot {{
    background-color: qlineargradient(spread:pad, x1:0, y1:0, x2:1, y2:1,
        stop:0 #0b0f14, stop:0.6 #0a141c, stop:1 #071018);
}}

QLabel#bpTitle {{
    color: #f0f6fc;
    font-size: 26px;
    font-weight: 700;
    letter-spacing: 4px;
}}
QLabel#bpClock {{
    color: #5f7080;
    font-size: 18px;
    font-family: "Consolas", "Microsoft YaHei UI", monospace;
}}
QLabel#bpEmpty {{
    color: #5f7080;
    font-size: 20px;
}}
QLabel#bpDetailName {{
    color: #eaf9ff;
    font-size: 22px;
    font-weight: 600;
}}
QLabel#bpDetailPath {{
    color: #6b7b8c;
    font-size: 13px;
}}
QLabel#bpDetailDesc {{
    color: #8b9bab;
    font-size: 13px;
}}
QLabel#bpHint {{
    color: #5f7080;
    font-size: 13px;
}}

QPushButton#bpExit {{
    background-color: transparent;
    color: #8b9bab;
    border: 1px solid #26313d;
    border-radius: 6px;
    padding: 8px 18px;
    font-size: 15px;
}}
QPushButton#bpExit:hover {{
    color: {ACCENT};
    border-color: {ACCENT};
}}
QPushButton#bpPower, QPushButton#bpPowerDanger, QPushButton#bpVolume {{
    background-color: transparent;
    color: #8b9bab;
    border: 1px solid #26313d;
    border-radius: 6px;
    padding: 8px 18px;
    font-size: 15px;
}}
QPushButton#bpPower:hover, QPushButton#bpVolume:hover {{
    color: {ACCENT};
    border-color: {ACCENT};
}}
QPushButton#bpPowerDanger:hover {{
    color: #fca5a5;
    border-color: #ef4444;
    background-color: rgba(127, 29, 29, 0.28);
}}

QFrame#bpBackdrop {{
    background-color: rgba(4, 8, 12, 0.74);
}}
QFrame#bpConfirmPanel {{
    background-color: #0f161e;
    border: 1px solid #26313d;
    border-radius: 14px;
}}
QLabel#bpConfirmTitle {{
    color: #eaf9ff;
    font-size: 20px;
    font-weight: 700;
    letter-spacing: 2px;
}}
QLabel#bpConfirmText {{
    color: #8b9bab;
    font-size: 14px;
}}
QPushButton#bpConfirmCancel, QPushButton#bpConfirmOk,
QPushButton#bpConfirmOkDanger {{
    border-radius: 8px;
    padding: 9px 26px;
    font-size: 15px;
}}
QPushButton#bpConfirmCancel {{
    background-color: transparent;
    color: #8b9bab;
    border: 1px solid #26313d;
}}
QPushButton#bpConfirmCancel:hover {{
    color: #e2e8f0;
    border-color: #3b4a5a;
    background-color: #141d26;
}}
QPushButton#bpConfirmOk {{
    background-color: #0e7490;
    color: #ecfeff;
    border: 1px solid {ACCENT};
}}
QPushButton#bpConfirmOk:hover {{
    background-color: #0891b2;
    border-color: #67e8f9;
    color: #67e8f9;
}}
QPushButton#bpConfirmOkDanger {{
    background-color: #7f1d1d;
    color: #fee2e2;
    border: 1px solid #ef4444;
}}
QPushButton#bpConfirmOkDanger:hover {{
    background-color: #991b1b;
    border-color: #f87171;
    color: #ffffff;
}}
QPushButton#bpLaunch {{
    background-color: #0e7490;
    color: #ecfeff;
    border: 1px solid {ACCENT};
    border-radius: 10px;
    padding: 14px 36px;
    font-size: 18px;
    font-weight: 600;
}}
QPushButton#bpLaunch:hover {{
    background-color: #0891b2;
    border-color: #67e8f9;
    color: #67e8f9;
}}
QPushButton#bpLaunch:pressed {{
    background-color: #155e75;
    border-color: #0e7490;
    color: #a5f3fc;
}}
QFrame#gameCard {{
    background-color: #0f161e;
    border: 2px solid #1f2a35;
    border-radius: 14px;
}}
QFrame#gameCard:hover,
QFrame#gameCard[hover="true"] {{
    border: 2px solid rgba(34, 211, 238, 0.85);
    background-color: #142833;
}}
QFrame#gameCard[selected="true"] {{
    border: 2px solid {ACCENT};
    background-color: #122e36;
}}
QFrame#gameCard[running="true"] {{
    border: 2px solid #34d399;
    background-color: #0f2a22;
}}
QFrame#gameCard[running="true"][selected="true"] {{
    border: 2px solid #34d399;
    background-color: #123327;
}}
QLabel#cardRunning {{
    color: #34d399;
    font-size: 12px;
    font-weight: 600;
}}
QLabel#cardName {{
    color: #eaf2f8;
    font-size: 15px;
    font-weight: 600;
}}
QLabel#cardTime {{
    color: {ACCENT};
    font-size: 14px;
    font-weight: 600;
}}
QFrame#gameCard:hover QLabel#cardName,
QFrame#gameCard[hover="true"] QLabel#cardName {{
    color: #ffffff;
}}
QFrame#gameCard:hover QLabel#cardTime,
QFrame#gameCard[hover="true"] QLabel#cardTime {{
    color: #67e8f9;
}}

QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
}}
QScrollBar::handle:vertical {{
    background: #26313d;
    border-radius: 5px;
    min-height: 40px;
}}
QScrollBar::handle:vertical:hover {{
    background: {ACCENT};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
"""

def trim_transparent(pm):
    if pm.isNull() or not pm.toImage().hasAlphaChannel():
        return pm
    mask = pm.mask()
    if mask.isNull():
        return pm
    rect = QRegion(mask).boundingRect()
    if rect.isEmpty():
        return pm
    rect = rect.adjusted(-1, -1, 1, 1).intersected(pm.rect())
    return pm.copy(rect)


_CURSORS = {}


def big_picture_cursor(kind):
    """生成与大屏深色霓虹风格一致的自绘光标。

    kind="arrow": 普通指针（深色实心 + 青色描边）
    kind="pointer": 可点击元素（青色圆环准星）
    """
    if kind in _CURSORS:
        return _CURSORS[kind]

    if kind == "pointer":
        size = 26
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        center = QPointF(size / 2, size / 2)

        p.setBrush(Qt.NoBrush)
        # 外圈微光
        p.setPen(QPen(QColor(34, 211, 238, 60), 4))
        p.drawEllipse(center, 7, 7)
        # 主圆环
        p.setPen(QPen(QColor(ACCENT), 1.6))
        p.drawEllipse(center, 7, 7)
        # 四向准星刻度
        p.setPen(QPen(QColor(34, 211, 238, 170), 1.2))
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            p.drawLine(
                QPointF(center.x() + dx * 9, center.y() + dy * 9),
                QPointF(center.x() + dx * 12, center.y() + dy * 12),
            )
        # 中心点
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ACCENT))
        p.drawEllipse(center, 1.8, 1.8)
        p.end()

        cursor = QCursor(pm, size // 2, size // 2)
    else:
        size = 24
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        poly = QPolygonF([
            QPointF(2.0, 1.5),
            QPointF(2.0, 18.6),
            QPointF(6.4, 14.4),
            QPointF(9.2, 21.2),
            QPointF(12.2, 19.9),
            QPointF(9.4, 13.2),
            QPointF(15.2, 12.9),
        ])
        # 深色外描边，保证浅色背景上也清晰
        p.setPen(QPen(QColor(0, 0, 0, 170), 3))
        p.setBrush(QColor("#0b0f14"))
        p.drawPolygon(poly)
        # 青色描边主体
        p.setPen(QPen(QColor(ACCENT), 1.4))
        p.setBrush(QColor("#0b0f14"))
        p.drawPolygon(poly)
        p.end()

        cursor = QCursor(pm, 2, 2)

    _CURSORS[kind] = cursor
    return cursor


class GamepadManager(QObject):
    """手柄输入管理。

    - 始终监听组合键 LB + RB + LT + RT（同时按住四个键），用于主窗口切换大屏模式
    - 光标控制开启时：左摇杆移动鼠标，A 键左键单击
    - 缺少 pygame / pynput 或未连接手柄时自动禁用；手柄热插拔后会自动重连
    """

    combo_pressed = pyqtSignal()
    home_pressed = pyqtSignal()       # Home 键按下（游戏中唤回大屏用）
    x_pressed = pyqtSignal()          # X 键按下（大屏中关闭运行中的游戏）
    navigated = pyqtSignal(int, int)   # 数字方向（上/右为正），供音量弹窗等控件使用

    MOVE_SPEED = 30      # 摇杆灵敏度
    DEAD_ZONE = 0.25     # 径向死区：原始轴值未经校准，需覆盖手柄回中偏移
    NAV_THRESHOLD = 0.6  # 摇杆判定为方向输入的阈值
    NAV_REPEAT = 0.2     # 按住方向时的重复间隔（秒）
    CALIBRATION_FRAMES = 15   # 零位采样帧数（约 0.5 秒）
    CALIBRATION_TICKS = 90    # 零位采样最长时间（约 3 秒），防止按住摇杆时卡住
    BASELINE_LIMIT = 0.3      # 零位补偿上限，避免误补偿正常操作

    # Xbox 布局按键 / 轴编号
    BUTTON_LB = 4
    BUTTON_RB = 5
    # 扳机轴的两种常见布局：2/5 与 4/5，取任一满足即可
    AXIS_LT_CANDIDATES = (2, 4)
    AXIS_RT = 5
    TRIGGER_THRESHOLD = 0.5   # 扳机按下判定阈值

    # SDL GameController 按钮 / 轴编号（更通用，优先使用）
    SDL_LB = 9
    SDL_RB = 10
    SDL_LT = 4
    SDL_RT = 5
    SDL_HOME = 5          # SDL_CONTROLLER_BUTTON_GUIDE（Home 键）
    SDL_X = 2             # SDL_CONTROLLER_BUTTON_X（X 键）

    # 原始 joystick 模式下 Home / X 键的常见编号（Xbox 类手柄）
    RAW_HOME_CANDIDATES = (8,)
    RAW_X_CANDIDATES = (2,)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pygame = None
        self._joystick = None
        self._controller = None
        self._mouse = None
        self._left_button = None

        self._cursor_enabled = False
        self._movement_enabled = True
        self._prev_a = False
        self._prev_combo = False
        self._prev_home = False
        self._prev_x = False
        self._retry = 0
        self._timer = None

        # 摇杆零位校准：抵消回中偏移导致的持续漂移
        self._baseline = (0.0, 0.0)
        self._calib_samples = []
        self._calib_ticks = 0
        self._calibrated = False

        # 数字方向（摇杆/十字键）状态，用于带重复的导航事件
        self._nav_dir = (0, 0)
        self._nav_time = 0.0

        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        try:
            import pygame
            pygame.init()
        except Exception:
            logger.info("未检测到 pygame，手柄功能不可用")
            return
        self._pygame = pygame

        # 光标控制依赖 pynput；缺失时组合键仍可正常使用
        try:
            from pynput.mouse import Button, Controller
            self._mouse = Controller()
            self._left_button = Button.left
        except Exception:
            logger.info("pynput 不可用，手柄无法模拟鼠标点击")
            self._mouse = None

        self._open_device()

        # 约 30 FPS 轮询手柄，光标移动体验足够，CPU 占用约为 60 FPS 方案的一半
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._timer.start(33)

    def set_cursor_enabled(self, enabled):
        self._cursor_enabled = bool(enabled)
        if not enabled:
            self._prev_a = False
            self._nav_dir = (0, 0)

    def set_movement_enabled(self, enabled):
        """单独开关光标移动（A 键点击不受影响）。

        音量弹窗打开时关闭移动，避免推杆调音量时光标跟着跑。
        """
        self._movement_enabled = bool(enabled)

    def _open_device(self):
        """打开 0 号手柄；SDL 能识别时额外创建 GameController 以统一按键/扳机映射。"""
        pygame = self._pygame
        if pygame is None:
            return False
        try:
            pygame.joystick.init()
            if pygame.joystick.get_count() == 0:
                return False
            self._joystick = pygame.joystick.Joystick(0)
            self._joystick.init()
        except Exception:
            logger.debug("打开手柄失败，稍后重试", exc_info=True)
            self._joystick = None
            return False

        self._controller = None
        try:
            from pygame._sdl2 import controller as sdl
            sdl.init()
            if sdl.is_controller(0):
                self._controller = sdl.Controller(0)
        except Exception:
            logger.debug("SDL 手柄映射不可用，使用原始按键编号", exc_info=True)
            self._controller = None

        self._prev_a = False
        self._prev_combo = False
        self._prev_home = False
        self._prev_x = False
        self._baseline = (0.0, 0.0)
        self._calib_samples = []
        self._calib_ticks = 0
        self._calibrated = False

        # 数字方向（摇杆/十字键）状态，用于带重复的导航事件
        self._nav_dir = (0, 0)
        self._nav_time = 0.0
        return True

    def _close_device(self):
        self._controller = None
        self._joystick = None

    @staticmethod
    def _trigger_down(value):
        """兼容不同后端的扳机取值范围：-1..1 或 -32768..32767。"""
        try:
            value = float(value)
        except (TypeError, ValueError):
            return False
        if abs(value) <= 1.5:
            return value > GamepadManager.TRIGGER_THRESHOLD
        return value > 16384

    # 控制光标移动
    def _poll(self):
        if self._pygame is None:
            return

        # 未检测到手柄时每秒重试一次，支持热插拔
        if self._joystick is None:
            self._retry += 1
            if self._retry % 60 == 0 and self._open_device():
                self._retry = 0
            return

        try:
            self._pygame.event.pump()

            axis_x = self._joystick.get_axis(0)
            axis_y = self._joystick.get_axis(1)
            a_pressed = bool(self._joystick.get_button(0))

            # 十字键（部分手柄没有 hat，读不到时保持 0）
            hat_x = hat_y = 0
            if self._joystick.get_numhats() > 0:
                hat_x, hat_y = self._joystick.get_hat(0)

            # 组合键：LB + RB + LT + RT 同时处于按下状态
            if self._controller is not None:
                lb = bool(self._controller.get_button(self.SDL_LB))
                rb = bool(self._controller.get_button(self.SDL_RB))
                lt = self._trigger_down(self._controller.get_axis(self.SDL_LT))
                rt = self._trigger_down(self._controller.get_axis(self.SDL_RT))
            else:
                lb = bool(self._joystick.get_button(self.BUTTON_LB))
                rb = bool(self._joystick.get_button(self.BUTTON_RB))
                lt = any(
                    self._trigger_down(self._joystick.get_axis(i))
                    for i in self.AXIS_LT_CANDIDATES
                )
                rt = self._trigger_down(self._joystick.get_axis(self.AXIS_RT))
            combo = lb and rb and lt and rt
        except Exception:
            # 手柄被拔出或 pygame 状态异常，等待下次重连
            logger.warning("手柄读取异常，等待重新连接", exc_info=True)
            self._close_device()
            return

        # 组合键：检测上升沿，四个键同时按下时触发一次
        if combo and not self._prev_combo:
            self.combo_pressed.emit()
        self._prev_combo = combo

        # Home 键：检测上升沿，游戏中按 Home 唤回大屏（始终生效，不受光标开关影响）
        if self._controller is not None:
            home_down = bool(self._controller.get_button(self.SDL_HOME))
        else:
            home_down = any(
                self._joystick.get_button(btn)
                for btn in self.RAW_HOME_CANDIDATES
                if btn < self._joystick.get_numbuttons()
            )
        if home_down and not self._prev_home:
            self.home_pressed.emit()
        self._prev_home = home_down

        # X 键：检测上升沿，大屏可见时关闭选中的运行中游戏
        if self._controller is not None:
            x_down = bool(self._controller.get_button(self.SDL_X))
        else:
            x_down = any(
                self._joystick.get_button(btn)
                for btn in self.RAW_X_CANDIDATES
                if btn < self._joystick.get_numbuttons()
            )
        if x_down and not self._prev_x:
            self.x_pressed.emit()
        self._prev_x = x_down

        if not self._cursor_enabled or self._mouse is None:
            self._prev_a = a_pressed
            return

        if not self._update_baseline(axis_x, axis_y):
            self._prev_a = a_pressed
            return

        # 抵消摇杆静止偏移，避免未操作时光标持续漂移
        axis_x -= self._baseline[0]
        axis_y -= self._baseline[1]

        # 径向死区：只有超过死区才移动，并按比例缩放速度
        magnitude = math.hypot(axis_x, axis_y)
        if self._movement_enabled and magnitude > self.DEAD_ZONE:
            scale = ((magnitude - self.DEAD_ZONE)
                     / (1.0 - self.DEAD_ZONE) / magnitude)
            dx = int(round(axis_x * scale * self.MOVE_SPEED))
            dy = int(round(axis_y * scale * self.MOVE_SPEED))
            if dx or dy:
                self._mouse.move(dx, dy)

        # A 键：检测上升沿，按下瞬间单击
        if a_pressed and not self._prev_a:
            self._mouse.click(self._left_button, 1)
        self._prev_a = a_pressed

        # 数字方向事件：音量弹窗等控件使用（上/右为正）
        self._poll_navigation(axis_x, axis_y, hat_x, hat_y)

    def _poll_navigation(self, axis_x, axis_y, hat_x, hat_y):
        """把摇杆/十字键转换为带 0.2 秒重复的数字方向事件。"""
        threshold = self.NAV_THRESHOLD
        dx = hat_x or (1 if axis_x > threshold
                       else -1 if axis_x < -threshold else 0)
        # 摇杆向下为正值，统一转换为「上为正」
        dy = hat_y or (1 if axis_y < -threshold
                       else -1 if axis_y > threshold else 0)
        direction = (dx, dy)
        if direction == (0, 0):
            self._nav_dir = direction
            return
        now = time.monotonic()
        if direction != self._nav_dir or now - self._nav_time >= self.NAV_REPEAT:
            self._nav_time = now
            self.navigated.emit(dx, dy)
        self._nav_dir = direction

    def _update_baseline(self, axis_x, axis_y):
        """采样摇杆静止零位；完成前不移动光标。"""
        if self._calibrated:
            return True
        self._calib_ticks += 1
        # 明显在推动摇杆时不采样，避免把操作误当零位
        if (abs(axis_x) < 0.6 and abs(axis_y) < 0.6):
            self._calib_samples.append((axis_x, axis_y))
        if (len(self._calib_samples) < self.CALIBRATION_FRAMES
                and self._calib_ticks < self.CALIBRATION_TICKS):
            return False
        if self._calib_samples:
            count = float(len(self._calib_samples))
            bx = sum(x for x, _ in self._calib_samples) / count
            by = sum(y for _, y in self._calib_samples) / count
            bx = max(-self.BASELINE_LIMIT, min(self.BASELINE_LIMIT, bx))
            by = max(-self.BASELINE_LIMIT, min(self.BASELINE_LIMIT, by))
            self._baseline = (bx, by)
            self._calib_samples = []
        self._calibrated = True
        return True

    def stop(self):
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        self._cursor_enabled = False
        self._close_device()
        if self._pygame is not None:
            try:
                self._pygame.quit()
            except Exception:
                logger.debug("关闭 pygame 失败", exc_info=True)
            self._pygame = None


class GameCard(QFrame):
    clicked = pyqtSignal()
    doubleClicked = pyqtSignal()

    def __init__(self, item, seconds, get_icon, parent=None):
        super().__init__(parent)
        self.setObjectName("gameCard")
        self.setFixedWidth(210)
        self.setMinimumHeight(250)
        self.setCursor(big_picture_cursor("pointer"))
        self.setAttribute(Qt.WA_Hover, True)
        self.setProperty("selected", "false")
        self.setProperty("hover", "false")
        self.setProperty("running", "false")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 18, 16, 16)
        layout.setSpacing(10)

        # 图标统一放入 120x120 固定显示框，按比例缩放，避免大小不一/拉伸变形
        icon = get_icon(item.get("path", ""))
        pm = icon.pixmap(256, 256)          # 取最大可用图源，保证清晰
        if not pm.isNull():
            pm = trim_transparent(pm)  # 关键：先裁掉透明边
            pm = pm.scaled(112, 112, Qt.KeepAspectRatio, Qt.SmoothTransformation)

        icon_label = QLabel()
        icon_label.setFixedSize(120, 120)
        icon_label.setAlignment(Qt.AlignCenter)
        if not pm.isNull():
            icon_label.setPixmap(pm)
        layout.addWidget(icon_label, 0, Qt.AlignCenter)

        name = QLabel(item.get("name", ""))
        name.setObjectName("cardName")
        name.setAlignment(Qt.AlignCenter)
        name.setWordWrap(True)
        name.setMaximumHeight(44)
        layout.addWidget(name)

        self.time_label = QLabel(format_playtime(seconds))
        self.time_label.setObjectName("cardTime")
        self.time_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.time_label)

        # 运行标识：默认隐藏，set_running(True) 时显示
        self.running_label = QLabel("● 运行中")
        self.running_label.setObjectName("cardRunning")
        self.running_label.setAlignment(Qt.AlignCenter)
        self.running_label.setVisible(False)
        layout.addWidget(self.running_label)

        # 子控件不拦截鼠标，保证整张卡片的悬浮高亮与点击始终生效
        for label in (icon_label, name, self.time_label, self.running_label):
            label.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def set_seconds(self, seconds):
        """游戏结束后就地刷新卡片上的游玩时长，无需重建整张卡片。"""
        self.time_label.setText(format_playtime(seconds))

    def _set_state(self, name, enabled):
        """切换 selected / hover 动态属性并立即重新应用样式。"""
        val = "true" if enabled else "false"
        if self.property(name) != val:
            self.setProperty(name, val)
            self.style().unpolish(self)
            self.style().polish(self)

    def set_selected(self, selected):
        self._set_state("selected", selected)

    def set_running(self, running):
        """切换运行状态标识：绿色边框 + "● 运行中" 标签。"""
        self._set_state("running", running)
        self.running_label.setVisible(running)

    def _set_hover(self, hovered):
        self._set_state("hover", hovered)

    def enterEvent(self, event):
        self._set_hover(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._set_hover(False)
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


class PowerConfirmDialog(QDialog):
    """大屏风格的电源操作确认框：全屏半透明遮罩 + 居中卡片。"""

    def __init__(self, parent, title, message, ok_text, danger=True):
        super().__init__(parent)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setStyleSheet(QSS)
        self.setFont(QFont("Microsoft YaHei UI", 11))
        self.setCursor(big_picture_cursor("arrow"))

        backdrop = QFrame(self)
        backdrop.setObjectName("bpBackdrop")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(backdrop)

        center = QVBoxLayout(backdrop)
        center.setContentsMargins(0, 0, 0, 0)
        center.addStretch(1)

        panel = QFrame()
        panel.setObjectName("bpConfirmPanel")
        panel.setFixedWidth(480)
        center.addWidget(panel, 0, Qt.AlignHCenter)
        center.addStretch(1)

        body = QVBoxLayout(panel)
        body.setContentsMargins(32, 28, 32, 24)
        body.setSpacing(16)

        title_label = QLabel(title)
        title_label.setObjectName("bpConfirmTitle")
        text_label = QLabel(message)
        text_label.setObjectName("bpConfirmText")
        text_label.setWordWrap(True)
        body.addWidget(title_label)
        body.addWidget(text_label)

        buttons = QHBoxLayout()
        buttons.setSpacing(12)
        buttons.addStretch(1)

        cancel_btn = QPushButton("取消")
        cancel_btn.setObjectName("bpConfirmCancel")
        cancel_btn.setCursor(big_picture_cursor("pointer"))
        cancel_btn.clicked.connect(self.reject)

        ok_btn = QPushButton(ok_text)
        ok_btn.setObjectName("bpConfirmOkDanger" if danger else "bpConfirmOk")
        ok_btn.setCursor(big_picture_cursor("pointer"))
        ok_btn.clicked.connect(self.accept)

        buttons.addWidget(cancel_btn)
        buttons.addWidget(ok_btn)
        body.addLayout(buttons)

        # 默认聚焦“取消”，避免误按回车直接关机（Esc 同样取消）
        cancel_btn.setDefault(True)
        cancel_btn.setFocus()

        # 遮罩覆盖整个大屏，避免下层卡片仍响应悬浮高亮
        self.setGeometry(parent.geometry())

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Escape, Qt.Key_Back):
            self.reject()
            return
        super().keyPressEvent(event)


# 学习中
class _VolumePopup(QFrame):
    """音量弹窗：隐藏时发信号，便于及时清理引用并恢复手柄光标。"""

    hidden = pyqtSignal()

    def hideEvent(self, event):
        self.hidden.emit()
        super().hideEvent(event)


# 学习中
class BigPictureWindow(QWidget):
    def __init__(self, parent, items, playtime, get_icon, on_launch,
                 gamepad=None, background_api=None, playtime_loader=None):
        super().__init__(parent)
        self.items = list(items)
        self.playtime = playtime or {}
        self.get_icon = get_icon
        self.on_launch = on_launch
        self.background_api = background_api
        self.playtime_loader = playtime_loader   # 重新读取时长（游戏退出后刷新卡片）

        self.cards = []
        self.selected_index = -1
        self._hover_pos = None        # 上次处理时的光标位置，位置没变则跳过计算
        self.cols = 5
        self._power_busy = False      # 电源操作进行中，避免重复触发
        self._running_exes = set()     # 当前正在运行的游戏 exe 名称（小写）

        # 大屏默认使用主界面的全局背景作为兜底
        self._fallback_image = ""
        self._fallback_opacity = DEFAULT_BG_OPACITY
        if background_api is not None:
            try:
                self._fallback_image, self._fallback_opacity = \
                    background_api.get_global_background()
                background_api.background_updated.connect(
                    self._on_background_updated)
            except Exception:
                logger.warning("读取全局背景设置失败，使用默认值", exc_info=True)
                self._fallback_image = ""
                self._fallback_opacity = DEFAULT_BG_OPACITY

        self.setObjectName("bigPictureRoot")
        self.setWindowTitle("大屏模式")
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint  # 关键：等价于 SetWindowPos(HWND_TOPMOST)
            | Qt.Window
        )
        self.setStyleSheet(QSS)
        self.setFont(QFont("Microsoft YaHei UI", 11))
        self.setFocusPolicy(Qt.StrongFocus)

        self._init_ui()
        # 手柄沿用原来的光标控制：左摇杆移动鼠标，A 键单击
        self._owns_gamepad = gamepad is None
        self._gamepad = GamepadManager(self) if gamepad is None else gamepad
        self._gamepad.set_cursor_enabled(True)
        self._gamepad.navigated.connect(self._on_gamepad_navigated)
        self._gamepad.x_pressed.connect(self._on_gamepad_x)
        # 初始化运行状态集合，供 _build_grid 和后续轮询使用
        self._running_exes = self._get_running_exes()
        self._build_grid()
        if self.cards:
            self.set_selected(0)
        else:
            self._apply_game_background()
        self._update_clock()
        self.showFullScreen()
        self.raise_()  # 顶到同级窗口最前
        self.activateWindow()  # 拿到焦点（可选，会抢走其它程序的焦点）
        self.setFocus(Qt.OtherFocusReason)

    # ------------------------------------------------------------ UI
    def _init_ui(self):
        self._volume = SystemVolume()
        self._volume_popup = None
        self._volume_slider = None

        # 背景层：铺满整个窗口并置于所有内容之下
        self.bg_widget = BackgroundWidget(
            self, gradient=("#0b0f14", "#0a141c", "#071018"))
        self.bg_widget.setGeometry(self.rect())
        self.bg_widget.lower()

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(16)

        # 全局使用与界面风格一致的自绘光标
        self.setCursor(big_picture_cursor("arrow"))

        # 顶栏
        top = QHBoxLayout()
        title = QLabel("GAME LIBRARY")
        title.setObjectName("bpTitle")
        self.clock_label = QLabel()
        self.clock_label.setObjectName("bpClock")

        self.volume_btn = QPushButton("🔊 音量")
        self.volume_btn.setObjectName("bpVolume")
        self.volume_btn.setToolTip("调节系统音量")
        self.volume_btn.setFocusPolicy(Qt.NoFocus)
        self.volume_btn.setCursor(big_picture_cursor("pointer"))
        self.volume_btn.clicked.connect(self._toggle_volume_popup)

        exit_btn = QPushButton("✕ 退出")                    # 大屏退出按钮
        exit_btn.setObjectName("bpExit")
        exit_btn.setFocusPolicy(Qt.NoFocus)
        exit_btn.setCursor(big_picture_cursor("pointer"))
        exit_btn.clicked.connect(self.close)

        windows_sleep_btn = QPushButton("待机")
        windows_sleep_btn.setObjectName("bpPower")
        windows_sleep_btn.setToolTip("让计算机进入待机（睡眠）状态")
        windows_sleep_btn.setFocusPolicy(Qt.NoFocus)
        windows_sleep_btn.setCursor(big_picture_cursor("pointer"))
        windows_sleep_btn.clicked.connect(self._confirm_sleep)

        windows_close_btn = QPushButton("关机")
        windows_close_btn.setObjectName("bpPowerDanger")
        windows_close_btn.setToolTip("关闭计算机")
        windows_close_btn.setFocusPolicy(Qt.NoFocus)
        windows_close_btn.setCursor(big_picture_cursor("pointer"))
        windows_close_btn.clicked.connect(self._confirm_shutdown)

        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(self.clock_label)
        top.addSpacing(16)
        top.addWidget(self.volume_btn)
        top.addWidget(exit_btn)
        top.addWidget(windows_sleep_btn)
        top.addWidget(windows_close_btn)

        root.addLayout(top)

        # 内容区
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setFocusPolicy(Qt.NoFocus)
        self.scroll.viewport().setAutoFillBackground(False)
        # 注意：不要在这里再设置无选择器的样式表，否则会覆盖卡片自身的背景/边框；
        # 也不要给容器设 WA_TranslucentBackground，否则滚动区域不会随背景层重绘
        self.grid_container = QWidget()
        self.grid = QGridLayout(self.grid_container)
        self.grid.setContentsMargins(6, 6, 6, 6)
        self.grid.setHorizontalSpacing(20)
        self.grid.setVerticalSpacing(20)
        # 卡片块整体水平居中（垂直保持顶部，内容超出时从上往下滚动）
        self.grid.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        self.scroll.setWidget(self.grid_container)
        # QScrollArea.setWidget() 会把内容控件设为自动填充背景（浅灰底），这里关掉
        # 使其无色透明，直接透出下层背景图
        self.grid_container.setAutoFillBackground(False)
        root.addWidget(self.scroll, 1)

        # 底栏
        bottom = QFrame()
        bottom.setObjectName("bpBottom")
        self.detail_bar = bottom
        # 用 ID 选择器限定范围，避免无选择器样式表级联覆盖内部按钮样式
        bottom.setStyleSheet(
            "QFrame#bpBottom { background-color: rgba(15, 22, 30, 0.85);"
            " border: 1px solid #1f2a35; border-radius: 12px; }"
        )
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(20, 14, 20, 14)
        bl.setSpacing(16)

        info = QVBoxLayout()
        info.setSpacing(4)
        self.detail_name = QLabel("—")
        self.detail_name.setObjectName("bpDetailName")
        self.detail_desc = QLabel("备注：—")
        self.detail_desc.setObjectName("bpDetailDesc")
        self.detail_hint = QLabel(
            "手柄：左摇杆移动光标 · A 键单击 · 音量弹窗内摇杆/十字键调节"
            "　｜　键盘：方向键选择 · Enter 启动 · Esc 退出")
        self.detail_hint.setObjectName("bpHint")
        info.addWidget(self.detail_name)
        info.addWidget(self.detail_desc)
        info.addWidget(self.detail_hint)
        bl.addLayout(info, 1)

        self.launch_btn = QPushButton("▶  启动游戏")
        self.launch_btn.setObjectName("bpLaunch")
        self.launch_btn.setMinimumHeight(56)
        self.launch_btn.setFocusPolicy(Qt.NoFocus)
        self.launch_btn.setCursor(big_picture_cursor("pointer"))
        self.launch_btn.clicked.connect(self._launch_selected)
        bl.addWidget(self.launch_btn, 0, Qt.AlignVCenter)
        root.addWidget(bottom)

        # 时钟
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_clock)
        self._timer.start(1000)

        # 手柄推动光标时系统不会产生鼠标移动消息，这里按光标实际位置同步卡片高亮
        self._hover_timer = QTimer(self)
        self._hover_timer.timeout.connect(self._sync_hover)
        self._hover_timer.start(90)

        # 每 3 秒检测一次正在运行的游戏进程，更新卡片运行标识
        self._running_timer = QTimer(self)
        self._running_timer.timeout.connect(self._refresh_running_state)
        self._running_timer.start(3000)

    def _sync_hover(self):
        """根据光标位置刷新卡片悬浮高亮（鼠标与手柄模拟光标都适用）。"""
        if not self.cards:
            return
        pos = QCursor.pos()
        if pos == self._hover_pos:
            return
        self._hover_pos = pos
        viewport = self.scroll.viewport()
        inside = viewport.rect().contains(viewport.mapFromGlobal(pos))
        for card in self.cards:
            card._set_hover(inside and card.isVisible()
                            and card.rect().contains(card.mapFromGlobal(pos)))

    @staticmethod
    def _get_running_exes():
        """扫描当前所有进程名，返回小写 exe 名称的集合。"""
        names = set()
        try:
            for p in psutil.process_iter(['name']):
                try:
                    n = p.info.get('name')
                    if n:
                        names.add(n.lower())
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
        except Exception:
            logger.debug("扫描进程列表失败", exc_info=True)
        return names

    def _refresh_running_state(self):
        """检测正在运行的游戏并更新卡片的运行标识（绿色边框 + "运行中"）。"""
        running = self._get_running_exes()
        changed = running != self._running_exes
        self._running_exes = running
        if not changed:
            return
        for index, card in enumerate(self.cards):
            if index >= len(self.items):
                break
            path = self.items[index].get("path", "") or ""
            exe = path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1].lower()
            card.set_running(exe in running)
        # 运行状态变化时，同步刷新启动按钮文字（启动 ↔ 返回游戏）
        self._update_launch_button_text()

    def _update_clock(self):
        self.clock_label.setText(
            QDateTime.currentDateTime().toString("yyyy-MM-dd  HH:mm:ss"))

    # ------------------------------------------------------------ 背景
    def _item_at(self, index):
        if 0 <= index < len(self.items):
            return self.items[index]
        return None

    def _selected_item(self):
        return self._item_at(self.selected_index)

    def _apply_game_background(self, index=None):
        """把指定游戏（默认当前选中游戏）的背景应用到整窗背景层。"""
        video, image = "", ""
        item = self._selected_item() if index is None else self._item_at(index)
        if self.background_api is not None:
            try:
                # 同步最新的全局背景设置，作为无单游戏背景时的兜底
                self._fallback_image, self._fallback_opacity = \
                    self.background_api.get_global_background()
            except Exception:
                logger.warning("同步全局背景失败", exc_info=True)
            if item is not None:
                try:
                    video, image = self.background_api.get_game_background(item)
                except Exception:
                    logger.warning("读取游戏背景失败: %s",
                                   item.get("name", item), exc_info=True)
                    video, image = "", ""
        if video and self.bg_widget.play_video(
                video, image or self._fallback_image):
            return
        if image:
            self.bg_widget.set_background(image, self._fallback_opacity)
            return
        self.bg_widget.stop_video()
        self.bg_widget.set_background(self._fallback_image,
                                      self._fallback_opacity)

    def _toggle_volume_popup(self):
        """右上角音量按钮：弹出系统音量滑条，再次点击或点击外部关闭。"""
        if self._volume_popup is not None:
            was_visible = self._volume_popup.isVisible()
            self._close_volume_popup()
            if was_visible:
                return
            # 残留的隐藏弹窗已被清理，继续创建新的

        popup = _VolumePopup(self, Qt.Popup | Qt.FramelessWindowHint)
        popup.setObjectName("bpVolumePopup")
        popup.setAttribute(Qt.WA_DeleteOnClose, True)
        popup.setStyleSheet(f"""
            QFrame#bpVolumePopup {{
                background-color: #0f161e;
                border: 1px solid #26313d;
                border-radius: 10px;
            }}
            QLabel {{ color: #eaf9ff; font-size: 15px; }}
            QSlider::groove:horizontal {{
                height: 6px; background: #1b2733; border-radius: 3px;
            }}
            QSlider::sub-page:horizontal {{
                background: {ACCENT}; border-radius: 3px;
            }}
            QSlider::handle:horizontal {{
                width: 16px; margin: -6px 0;
                border-radius: 8px; background: #eaf9ff;
            }}
        """)

        layout = QHBoxLayout(popup)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)
        layout.addWidget(QLabel("🔊"))

        slider = QSlider(Qt.Horizontal)
        slider.setRange(0, 100)
        slider.setFixedWidth(220)
        value = self._volume.get()
        if value is None:
            # 接口不可用时明确提示，避免停留在 50% 造成"能调但没效果"的假象
            slider.setEnabled(False)
            percent = QLabel("不可用")
        else:
            slider.setValue(value)
            percent = QLabel(f"{value}%")
        percent.setMinimumWidth(44)
        layout.addWidget(slider)
        layout.addWidget(percent)

        slider.valueChanged.connect(lambda v: percent.setText(f"{v}%"))
        slider.valueChanged.connect(self._volume.set)
        # 点击外部只会让弹窗隐藏，这里立即清理引用并恢复光标
        popup.hidden.connect(self._on_volume_popup_hidden)

        popup.adjustSize()
        popup.move(self.volume_btn.mapToGlobal(QPoint(
            self.volume_btn.width() - popup.width(),
            self.volume_btn.height() + 8)))
        popup.show()
        slider.setFocus(Qt.OtherFocusReason)
        self._volume_popup = popup
        self._volume_slider = slider
        # 弹窗期间摇杆只调音量，不再移动光标（A 键点击仍可用）
        self._gamepad.set_movement_enabled(False)

    def _close_volume_popup(self):
        """关闭并销毁弹窗；已隐藏的弹窗 close() 无效，需 deleteLater 兜底。"""
        popup = self._volume_popup
        self._volume_popup = None
        self._volume_slider = None
        self._gamepad.set_movement_enabled(True)
        if popup is not None:
            popup.close()
            popup.deleteLater()

    def _on_volume_popup_hidden(self):
        """弹窗一旦隐藏（点击外部 / 大屏隐藏 / 主动关闭）立即释放引用。"""
        popup = self._volume_popup
        self._volume_popup = None
        self._volume_slider = None
        self._gamepad.set_movement_enabled(True)
        if popup is not None:
            popup.deleteLater()

    def _on_gamepad_navigated(self, dx, dy):
        """音量弹窗打开时，手柄摇杆/十字键调节系统音量（每格 5%）。"""
        slider = self._volume_slider
        if slider is None or self._volume_popup is None:
            return
        step = dx + dy
        if not step:
            return
        try:
            slider.setValue(slider.value() + step * 5)
        except RuntimeError:
            # 弹窗刚被销毁，丢弃本次输入并清理引用
            self._volume_popup = None
            self._volume_slider = None
            self._gamepad.set_movement_enabled(True)

    def _on_background_updated(self, item):
        """主界面完成背景变更后，大屏同步刷新当前选中游戏的背景。"""
        if self._selected_item() is item:
            self._apply_game_background()

    # ------------------------------------------------------------ 关闭运行游戏
    def _on_gamepad_x(self):
        """手柄 X 键：关闭当前选中且正在运行的游戏（终止 exe 进程）。"""
        if not self.isVisible():
            return
        item = self._selected_item()
        if item is None:
            return
        path = item.get("path", "") or ""
        exe = path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1].lower()
        if not exe or exe not in self._running_exes:
            return
        ok = self._terminate_game_process(exe)
        if ok:
            # 立即刷新运行状态，不等 3 秒轮询
            QTimer.singleShot(800, self._refresh_running_state)

    @staticmethod
    def _terminate_game_process(exe_name):
        """终止所有匹配 exe 名称的进程，返回是否成功。"""
        targets = []
        try:
            for p in psutil.process_iter(['name', 'pid']):
                try:
                    n = (p.info.get('name') or '').lower()
                    if n == exe_name:
                        targets.append(p)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
        except Exception:
            logger.warning("扫描进程列表失败: %s", exe_name, exc_info=True)
            return False
        if not targets:
            return False
        # 先发 terminate（优雅退出），等待 2 秒后仍存活则强杀
        for p in targets:
            try:
                p.terminate()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        gone, alive = psutil.wait_procs(targets, timeout=2)
        for p in alive:
            try:
                p.kill()
            except Exception:
                pass
        return True

    # ------------------------------------------------------------ 网格
    CARD_MIN_WIDTH = 240   # 卡片宽 210 + 间距 20 + 余量

    def _calc_cols(self):
        """按滚动区域可用宽度计算列数。"""
        if not self.items:
            return 1
        width = self.scroll.viewport().width()
        if width < 200:            # 首次构建时布局尚未完成，退回窗口宽度
            width = self.width()
        return max(1, min(len(self.items), width // self.CARD_MIN_WIDTH))

    def _build_grid(self):

        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w:
                w.hide()
                w.deleteLater()
        self.cards.clear()
        self._hover_pos = None

        if not self.items:
            empty = QLabel("暂无已登记的游戏")
            empty.setObjectName("bpEmpty")
            empty.setAlignment(Qt.AlignCenter)
            self.grid.addWidget(empty, 0, 0)
            self.launch_btn.setEnabled(False)
            return

        self.cols = self._calc_cols()
        self.launch_btn.setEnabled(True)

        for i, it in enumerate(self.items):
            path = it.get("path", "") or ""
            exe = path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1]
            seconds = self.playtime.get(exe.lower(), 0)
            card = GameCard(it, seconds, self.get_icon)
            card.clicked.connect(lambda idx=i: self.set_selected(idx))
            card.doubleClicked.connect(self._launch_selected)
            # 初始化运行状态标识
            card.set_running(exe.lower() in self._running_exes)
            self.cards.append(card)
            r, c = divmod(i, self.cols)
            self.grid.addWidget(card, r, c)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, "grid"):
            return
        self.bg_widget.setGeometry(self.rect())
        # 卡片是固定宽度，只有列数变化时才需要重建网格。
        # viewport 尺寸在布局完成后才准确，因此在下一轮事件循环再校验一次。
        self._relayout()
        QTimer.singleShot(0, self._relayout)

    def _relayout(self):
        if self._calc_cols() == self.cols:
            return
        self._build_grid()
        self._restore_selection()

    def _restore_selection(self):
        """重建卡片后恢复选中高亮（不重复触发背景切换）。"""
        if not self.cards:
            return
        index = max(0, min(self.selected_index, len(self.cards) - 1))
        self.selected_index = index
        for i, card in enumerate(self.cards):
            card.set_selected(i == index)

    def refresh_playtime(self):
        """重新读取时长并就地刷新卡片文字（游戏退出后调用）。"""
        if self.playtime_loader is None:
            return
        try:
            self.set_playtime(self.playtime_loader())
        except Exception:
            logger.warning("刷新大屏游戏时长失败", exc_info=True)

    def set_playtime(self, playtime):
        """更新时长数据并同步到已有卡片，不重建网格、不打断选中。"""
        self.playtime = playtime or {}
        for index, card in enumerate(self.cards):
            if index >= len(self.items):
                break
            path = self.items[index].get("path", "") or ""
            exe = path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1]
            card.set_seconds(self.playtime.get(exe.lower(), 0))

    def showEvent(self, event):
        # 大屏可见时才允许手柄控制鼠标
        self._gamepad.set_cursor_enabled(True)
        super().showEvent(event)

    def hideEvent(self, event):
        # 大屏隐藏（F11 切换、启动游戏）后立即停用手柄鼠标控制
        self._gamepad.set_cursor_enabled(False)
        self._close_volume_popup()
        super().hideEvent(event)

    def closeEvent(self, event):
        self._timer.stop()
        self._hover_timer.stop()
        self._running_timer.stop()
        if self.background_api is not None:
            try:
                self.background_api.background_updated.disconnect(
                    self._on_background_updated)
            except (TypeError, RuntimeError):
                pass
        self.bg_widget.stop_video()
        self._gamepad.set_cursor_enabled(False)
        try:
            self._gamepad.navigated.disconnect(self._on_gamepad_navigated)
        except (TypeError, RuntimeError):
            pass
        try:
            self._gamepad.x_pressed.disconnect(self._on_gamepad_x)
        except (TypeError, RuntimeError):
            pass
        if self._owns_gamepad:
            self._gamepad.stop()
        super().closeEvent(event)
        # 真正关闭后通知主窗口清掉引用，避免复用已停掉定时器的实例
        parent = self.parent()
        if hasattr(parent, "_big_picture_closed"):
            try:
                parent._big_picture_closed(self)
            except RuntimeError:
                pass

    # ------------------------------------------------------------ 选中
    def set_selected(self, index):
        if not self.cards:
            return
        index = max(0, min(index, len(self.cards) - 1))
        if index == self.selected_index and self.selected_index >= 0:
            return
        self.selected_index = index
        for i, card in enumerate(self.cards):
            card.set_selected(i == index)
        self.scroll.ensureWidgetVisible(self.cards[index], 30, 30)
        self._update_detail()
        self._apply_game_background()

    def _move_selection(self, dx, dy):
        if not self.cards:
            return
        idx = max(0, self.selected_index)
        _, col = divmod(idx, self.cols) if self.cols else (0, 0)
        if dx < 0:
            idx = idx - 1 if col > 0 else idx
        elif dx > 0:
            can_move = col < self.cols - 1 and idx + 1 < len(self.cards)
            idx = idx + 1 if can_move else idx
        elif dy < 0:
            idx = max(0, idx - self.cols)
        elif dy > 0:
            idx = min(len(self.cards) - 1, idx + self.cols)
        self.set_selected(idx)

    def _update_detail(self):
        it = self._item_at(self.selected_index)
        if it is None:
            return
        self.detail_name.setText(it.get("name", "—"))
        path_text = "路径：" + (it.get("path", "") or "—")
        self.detail_name.setToolTip(path_text)
        self.detail_bar.setToolTip(path_text)
        self.detail_desc.setText("备注：" + (it.get("desc", "") or "—"))
        self._update_launch_button_text()

    def _update_launch_button_text(self):
        """根据选中游戏的运行状态切换启动按钮文字。"""
        it = self._selected_item()
        if it is None:
            return
        path = it.get("path", "") or ""
        exe = path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1].lower()
        if exe in self._running_exes:
            self.launch_btn.setText("▶  返回游戏")
        else:
            self.launch_btn.setText("▶  启动游戏")

    def _launch_selected(self):
        it = self._item_at(self.selected_index)
        if it is None:
            return
        self._animate_launch_button()

        # 如果该游戏已在运行，不重复启动，而是把它的窗口切回前台
        path = it.get("path", "") or ""
        exe = path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1].lower()
        if exe and exe in self._running_exes:
            self._focus_game_window(exe)
            return

        ok = self.on_launch(it)
        # 仅启动成功时：标记退出后回大屏，并隐藏大屏把前台让给游戏
        if ok:
            parent = self.parent()
            if hasattr(parent, "_request_bp_return_after_exit"):
                parent._request_bp_return_after_exit()
            self.hide_for_game()

    @staticmethod
    def _focus_game_window(exe_name):
        """把已运行游戏的主窗口切到前台（按进程名匹配窗口标题）。"""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32

            # 遍历所有顶层可见窗口，找进程名匹配的窗口
            found_hwnd = None
            pid_buffer = wintypes.DWORD()

            WNDENUMPROC = ctypes.WINFUNCTYPE(
                wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

            def _enum_callback(hwnd, lparam):
                nonlocal found_hwnd
                # 只看可见的窗口（跳过隐藏的后台窗口）
                if not user32.IsWindowVisible(hwnd):
                    return True
                user32.GetWindowThreadProcessId(
                    hwnd, ctypes.byref(pid_buffer))
                try:
                    p = psutil.Process(pid_buffer.value)
                    name = (p.name() or "").lower()
                    if name == exe_name:
                        found_hwnd = hwnd
                        return False   # 找到了，停止枚举
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
                return True

            user32.EnumWindows(WNDENUMPROC(_enum_callback), 0)

            if found_hwnd is not None:
                user32.ShowWindow(found_hwnd, 9)       # SW_RESTORE
                user32.SetForegroundWindow(found_hwnd)
                user32.BringWindowToTop(found_hwnd)
        except Exception:
            logger.debug("切回游戏窗口失败: %s", exe_name, exc_info=True)

    def hide_for_game(self):
        """启动游戏后隐藏大屏（保留实例，便于手柄唤醒 / 退出后自动回来）。

        稍作延迟，给游戏进程拿到前台焦点的时间，避免焦点落在空窗口上。
        """
        def _safe_hide():
            try:
                if not self.isHidden():
                    self.hide()
            except RuntimeError:
                pass
        QTimer.singleShot(120, _safe_hide)

    def bring_to_front(self):
        """显示并置顶激活大屏：手柄后台唤醒 / 游戏退出自动回大屏共用。"""
        # 游戏退出后回到大屏时，先刷新卡片上的游玩时长
        self.refresh_playtime()
        # 立即刷新运行状态（不等 3 秒轮询），刚启动/退出的游戏马上有标识变化
        self._refresh_running_state()
        if self.isVisible():
            self.raise_()
        else:
            self.show()
            self.raise_()
        self.activateWindow()
        self.setFocus(Qt.OtherFocusReason)
        _force_foreground(self)

    def _animate_launch_button(self):
        """启动按钮按压回弹动画：先缩后弹回原位。"""
        btn = self.launch_btn
        geo = btn.geometry()
        shrink = geo.adjusted(6, 4, -6, -4)

        anim_down = QPropertyAnimation(btn, b"geometry", self)
        anim_down.setDuration(90)
        anim_down.setStartValue(geo)
        anim_down.setEndValue(shrink)
        anim_down.setEasingCurve(QEasingCurve.InQuad)

        anim_up = QPropertyAnimation(btn, b"geometry", self)
        anim_up.setDuration(220)
        anim_up.setStartValue(shrink)
        anim_up.setEndValue(geo)
        anim_up.setEasingCurve(QEasingCurve.OutBack)

        anim_down.finished.connect(anim_up.start)
        # 保留引用，防止动画对象被 GC
        self._launch_anims = (anim_down, anim_up)
        anim_down.start()

    # ------------------------------------------------------------ 电源操作
    def _confirm_sleep(self):
        if self._ask_power_confirm(
                "系统待机",
                "确定要让计算机进入待机状态吗？\n"
                "正在运行的游戏请先在游戏内保存进度。",
                "立即待机", danger=False):
            self._run_power_action("sleep")

    def _confirm_shutdown(self):
        if self._ask_power_confirm(
                "关闭计算机",
                "确定要关闭计算机吗？\n"
                "正在运行的程序将被关闭，未保存的进度可能丢失。",
                "立即关机", danger=True):
            self._run_power_action("shutdown")

    def _ask_power_confirm(self, title, message, ok_text, danger):
        dlg = PowerConfirmDialog(self, title, message, ok_text, danger=danger)
        return dlg.exec_() == QDialog.Accepted

    def _run_power_action(self, action):
        """执行关机 / 待机；失败时回到大屏并提示原因。"""
        if self._power_busy:
            return
        self._power_busy = True

        if action == "sleep":
            # 暂停背景视频，避免睡眠期间解码器占用设备导致唤醒后黑屏
            self.bg_widget.stop_video()
            action_fn = sleep_windows
        else:
            # 关机前隐藏全屏置顶窗口，让系统的关机提示正常显示
            self.hide()
            action_fn = shutdown_windows

        def _execute():
            ok, error = action_fn()
            if ok:
                if action == "sleep":
                    # 唤醒后恢复背景；睡眠期间定时器会挂起，返回时立即触发
                    QTimer.singleShot(800, self._after_sleep_resume)
                return
            self._power_busy = False
            if action == "shutdown":
                self.bring_to_front()
            QMessageBox.warning(
                self, "操作失败",
                "无法{}：\n{}".format(
                    "待机" if action == "sleep" else "关机", error))

        # 留出一帧时间让确认框先消失，再发起系统调用
        QTimer.singleShot(200, _execute)

    def _after_sleep_resume(self):
        self._power_busy = False
        self._apply_game_background()

    # ------------------------------------------------------------ 键盘
    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Escape, Qt.Key_F11):
            self.close()
            return
        if key in (Qt.Key_Return, Qt.Key_Enter):
            self._launch_selected()
            return
        moves = {
            Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0),
            Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1),
        }
        if key in moves:
            self._move_selection(*moves[key])
            return
        super().keyPressEvent(event)
