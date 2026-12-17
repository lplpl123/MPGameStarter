# -*- coding: utf-8 -*-
"""Windows 全局热键封装（默认 F6）。

使用 RegisterHotKey + 独立消息循环线程，不阻塞 Qt 主线程；
非 Windows 平台或注册失败时 start() 返回 False，由调用方回退到窗口内快捷键。
"""

import sys
import ctypes
import threading
from ctypes import wintypes

from PyQt5.QtCore import QObject, pyqtSignal

_MOD_CONTROL = 0x0002
_MOD_NOREPEAT = 0x4000
_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012
_HOTKEY_ID = 0x4D50  # "MP"


class GlobalHotkey(QObject):
    """注册一个系统级热键，触发时发出 activated 信号。"""

    activated = pyqtSignal()

    def __init__(self, vk=0x75, modifiers=0, hotkey_id=_HOTKEY_ID, parent=None):
        super().__init__(parent)
        self._vk = vk
        self._modifiers = modifiers
        # 每个实例使用不同 ID，多个全局热键可同时存在（如 F6 / F7）
        self._hotkey_id = hotkey_id
        self._thread = None
        self._thread_id = None
        self._ready = threading.Event()
        self._ok = False

    def start(self):
        """启动监听线程；成功注册返回 True。"""
        if sys.platform != "win32" or self._thread is not None:
            return False
        self._ready.clear()
        self._ok = False
        self._thread = threading.Thread(
            target=self._run, name="GlobalHotkey", daemon=True)
        self._thread.start()
        self._ready.wait(2.0)
        return self._ok

    def _run(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._thread_id = kernel32.GetCurrentThreadId()

        user32.RegisterHotKey.argtypes = [
            wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG), wintypes.HWND,
            wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = wintypes.BOOL

        try:
            self._ok = bool(user32.RegisterHotKey(
                None, self._hotkey_id, self._modifiers | _MOD_NOREPEAT, self._vk))
        except Exception:
            self._ok = False
        self._ready.set()
        if not self._ok:
            return

        msg = wintypes.MSG()
        try:
            while True:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == _WM_HOTKEY and msg.wParam == self._hotkey_id:
                    self.activated.emit()
        finally:
            user32.UnregisterHotKey(None, self._hotkey_id)

    def stop(self):
        """注销热键并结束监听线程。"""
        if self._thread is None:
            return
        if self._thread_id and sys.platform == "win32":
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.PostThreadMessageW.argtypes = [
                wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
        self._thread.join(1.0)
        self._thread = None
        self._ok = False
