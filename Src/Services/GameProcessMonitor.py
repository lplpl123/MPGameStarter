# -*- coding: utf-8 -*-
"""游戏进程监视器：统一回答"当前是否有登记游戏在跑/在前台"。

设计目的：
  - F6 截图 / F7 录屏的统一门禁（只有登记游戏 exe 在跑才允许）
  - 录制期间的自动暂停/恢复（游戏切回 Windows 桌面则暂停，切回游戏则恢复）

实现要点：
  - 每 GAME_MONITOR_INTERVAL 秒轮询 psutil 一次；
  - 进程名匹配逻辑与 track_playtime / 大屏一致：从登记路径提取 exe 文件名，
    小写不敏感比对（复用项目统一约定）；
  - 前台窗口通过 ctypes GetForegroundWindow + GetWindowThreadProcessId 反查；
  - 仅在运行列表 / 前台状态发生变化时才发信号，避免不必要的信号风暴。
"""

import os
from ctypes import wintypes

import psutil
from PyQt5.QtCore import QObject, QTimer, pyqtSignal

from Src.Config import GAME_MONITOR_INTERVAL
from Src.Logger import get_logger

_log = get_logger("GameMonitor")


def _extract_exe_name(item):
    """从一条登记记录提取 exe 小写名。"""
    path = (item or {}).get("path", "").strip().strip('"')
    if not path:
        return ""
    return os.path.basename(path).lower()


class GameProcessMonitor(QObject):
    """后台轮询：登记游戏进程是否在运行、是否处于前台。

    信号：
      running_changed(exe_names: list)  — 当前正在运行的登记游戏 exe 名列表变化时发出
      focus_changed(is_game: bool)     — 前台窗口是否为登记游戏 变化时发出
    """

    running_changed = pyqtSignal(list)
    focus_changed = pyqtSignal(bool)

    def __init__(self, load_items, parent=None):
        super().__init__(parent)
        self._load_items = load_items
        self._running_exes = []
        self._is_game_focused = False

        self._timer = QTimer(self)
        self._timer.setInterval(int(GAME_MONITOR_INTERVAL * 1000))
        self._timer.timeout.connect(self._poll)

    def start(self):
        """开始轮询（立即先跑一次）。"""
        self._poll()
        self._timer.start()

    def stop(self):
        self._timer.stop()

    @property
    def running_exes(self):
        return list(self._running_exes)

    @property
    def is_any_game_running(self):
        return bool(self._running_exes)

    @property
    def is_game_focused(self):
        return self._is_game_focused

    def _poll(self):
        # 1. 拿到所有登记 exe 名
        try:
            items = self._load_items() or []
        except Exception:
            items = []
        target_exes = {n for n in (_extract_exe_name(it) for it in items) if n}

        # 2. 拿到当前所有进程名，与登记列表比对
        try:
            running_names = set()
            for p in psutil.process_iter(["name"]):
                name = (p.info.get("name") or "").lower()
                if name:
                    running_names.add(name)
        except Exception:
            running_names = set()

        running = sorted(target_exes & running_names)
        if running != self._running_exes:
            _log.info("运行列表变化: %s -> %s", self._running_exes, running)
            self._running_exes = running
            self.running_changed.emit(list(running))

        # 3. 前台窗口是否为登记游戏
        focused = self._foreground_is_game(running)
        if focused != self._is_game_focused:
            _log.info("前台焦点变化: is_game=%s", focused)
            self._is_game_focused = focused
            self.focus_changed.emit(focused)

    @staticmethod
    def _foreground_is_game(running_exes):
        """当前前台窗口进程名是否在 running_exes（登记游戏）中。"""
        if not running_exes:
            return False
        try:
            import ctypes
            user32 = ctypes.WinDLL("user32", use_last_error=True)

            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return False

            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId.argtypes = [
                wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if not pid.value:
                return False

            try:
                proc = psutil.Process(pid.value)
                name = (proc.name() or "").lower()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                return False

            return name in set(running_exes)
        except Exception:
            return False
