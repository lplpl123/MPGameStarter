# -*- coding: utf-8 -*-
"""截图服务：dxcam 抓屏 + PIL 保存 PNG。

架构：
  - dxcam (DXGI Desktop Duplication) 能捕获全屏独占游戏的 GPU 画面；
  - 抓帧后立即 release camera + gc.collect() 释放所有 COM 对象；
  - numpy 数组直接交给 PIL 生成 PNG，不创建 QPixmap/QImage；
  - dxcam 不可用时降级 ctypes GDI 抓帧 + PIL 转 PNG。
"""

import ctypes
import gc
import os
from ctypes import wintypes
from datetime import datetime

from PIL import Image

from Src.Config import SCREENSHOT_DIR

IMAGE_EXTS = (".png", ".jpg", ".jpeg")

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

try:
    user32.SetProcessDPIAware()
except Exception:
    pass


def ensure_screenshot_dir():
    os.makedirs(SCREENSHOT_DIR, exist_ok=True)
    return SCREENSHOT_DIR


# ---------------------------------------------------------------------------
# dxcam 抓帧 → numpy array
# ---------------------------------------------------------------------------
def _grab_frame_dxcam():
    """dxcam 抓一帧，返回 numpy RGB 数组；失败返回 None。

    抓帧后立即 release camera + gc.collect()，确保 COM 对象被回收。
    """
    try:
        import dxcam
    except ImportError:
        return None

    cam = None
    frame = None
    try:
        cam = dxcam.create(output_color="RGB")
        if cam is None:
            return None
        frame = cam.grab()
        if frame is None:
            frame = cam.get_latest_frame()
    except Exception:
        return None
    finally:
        if cam is not None:
            try:
                cam.release()
            except Exception:
                pass
        # 强制回收 dxcam 模块级 COM 对象
        gc.collect()

    return frame


# ---------------------------------------------------------------------------
# GDI 降级抓帧 → PIL Image
# ---------------------------------------------------------------------------
def _grab_image_via_gdi():
    """ctypes GDI 抓屏，返回 PIL.Image；失败返回 None。"""
    w = user32.GetSystemMetrics(0)
    h = user32.GetSystemMetrics(1)
    if w <= 0 or h <= 0:
        return None

    hdc_screen = user32.GetDC(0)
    if not hdc_screen:
        return None

    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
    old_bmp = gdi32.SelectObject(hdc_mem, hbmp)
    gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, 0, 0, 0x00CC0020)

    class BITMAPINFOHEADER(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    bih = BITMAPINFOHEADER()
    bih.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bih.biWidth = w
    bih.biHeight = h
    bih.biPlanes = 1
    bih.biBitCount = 32
    bih.biCompression = 0

    buf_size = w * h * 4
    buf = (ctypes.c_ubyte * buf_size)()
    gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bih), 0)

    gdi32.SelectObject(hdc_mem, old_bmp)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc_mem)
    user32.ReleaseDC(0, hdc_screen)

    try:
        raw = bytes(buf)
        row_size = w * 4
        flipped = bytearray(buf_size)
        for row in range(h):
            src_start = (h - 1 - row) * row_size
            flipped[row * row_size:(row + 1) * row_size] = \
                raw[src_start:src_start + row_size]
        return Image.frombytes("RGBA", (w, h), bytes(flipped), "raw", "BGRA")
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 对外主接口
# ---------------------------------------------------------------------------
def _slug(name):
    """游戏名转文件安全前缀：小写、空格→下划线、去特殊字符。"""
    import re
    s = re.sub(r'[^\w\s-]', '', name.lower())
    s = re.sub(r'[\s_-]+', '_', s).strip('_')
    return s or "game"


def save_screenshot_now(game_name=""):
    """抓屏并保存为 PNG，返回文件路径；失败返回 None。"""
    img = None

    # 1. 优先 dxcam（能捕获全屏独占游戏）
    frame = _grab_frame_dxcam()
    if frame is not None:
        try:
            import numpy as np
            img = Image.fromarray(np.ascontiguousarray(frame))
        except Exception:
            img = None

    # 2. 降级 GDI
    if img is None:
        img = _grab_image_via_gdi()

    if img is None:
        return None

    try:
        ensure_screenshot_dir()
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        prefix = _slug(game_name) if game_name else "Screenshot"
        path = os.path.join(SCREENSHOT_DIR, f"{prefix}_{stamp}.png")
        index = 1
        while os.path.exists(path):
            path = os.path.join(SCREENSHOT_DIR, f"{prefix}_{stamp}_{index}.png")
            index += 1
        img.convert("RGB").save(path, "PNG")
        return path
    except Exception:
        return None


def list_screenshots():
    ensure_screenshot_dir()
    paths = []
    try:
        for name in os.listdir(SCREENSHOT_DIR):
            if name.lower().endswith(IMAGE_EXTS):
                paths.append(os.path.join(SCREENSHOT_DIR, name))
    except OSError:
        return []
    paths.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return paths
