# -*- coding: utf-8 -*-
"""Windows 系统主音量读取与调节。

直接通过 ctypes 调用 Core Audio COM 接口（IMMDeviceEnumerator /
IAudioEndpointVolume），不依赖 pycaw / comtypes，源码与 PyInstaller
打包环境下行为一致。
"""

import ctypes
import logging
import uuid
from ctypes import wintypes

logger = logging.getLogger(__name__)

_CLSID_MM_DEVICE_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
_IID_IMM_DEVICE_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
_IID_IAUDIO_ENDPOINT_VOLUME = "{5CDF2C82-841E-4546-9722-0CF74078229A}"

_CLSCTX_INPROC_SERVER = 0x1
_CLSCTX_ALL = 0x17
_COINIT_MULTITHREADED = 0x0

_E_RENDER = 0          # 输出设备
_E_MULTIMEDIA = 1      # 默认多媒体设备（与系统音量条一致）

_VTBL_RELEASE = 2
# IMMDeviceEnumerator 方法顺序：EnumAudioEndpoints(3)、GetDefaultAudioEndpoint(4)
_VTBL_GET_DEFAULT_ENDPOINT = 4
_VTBL_ACTIVATE = 3               # IMMDevice.Activate
_VTBL_SET_MASTER_SCALAR = 7      # IAudioEndpointVolume.SetMasterVolumeLevelScalar
_VTBL_GET_MASTER_SCALAR = 9      # IAudioEndpointVolume.GetMasterVolumeLevelScalar


def _guid(text):
    return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _invoke(com_ptr, index, argtypes, *args):
    """按 vtable 序号调用 COM 方法，返回 HRESULT。"""
    vtable = ctypes.cast(
        com_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    prototype = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_void_p, *argtypes)
    return prototype(vtable[index])(com_ptr, *args)


def _release(com_ptr):
    if com_ptr:
        _invoke(com_ptr, _VTBL_RELEASE, ())


class SystemVolume:
    """默认输出设备主音量，取值 0-100；接口不可用时返回 None / False。"""

    def __init__(self):
        self._endpoint = None
        self._failed = False

    # ---------------------------------------------------------- COM 初始化
    def _get_endpoint(self):
        if self._endpoint is not None:
            return self._endpoint
        if self._failed:
            return None
        try:
            self._endpoint = self._create_endpoint()
        except Exception:
            logger.warning("系统音量接口初始化失败", exc_info=True)
            self._endpoint = None
        if self._endpoint is None:
            self._failed = True
        return self._endpoint

    @staticmethod
    def _create_endpoint():
        ole32 = ctypes.windll.ole32
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoCreateInstance.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        ole32.CoCreateInstance.restype = ctypes.c_long
        ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)

        enumerator = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(
            _guid(_CLSID_MM_DEVICE_ENUMERATOR), None, _CLSCTX_INPROC_SERVER,
            _guid(_IID_IMM_DEVICE_ENUMERATOR), ctypes.byref(enumerator))
        if hr != 0 or not enumerator:
            logger.warning("创建音频设备枚举器失败，HRESULT=0x%08X", hr & 0xFFFFFFFF)
            return None

        device = ctypes.c_void_p()
        endpoint = ctypes.c_void_p()
        try:
            hr = _invoke(enumerator, _VTBL_GET_DEFAULT_ENDPOINT,
                         (ctypes.c_int, ctypes.c_int,
                          ctypes.POINTER(ctypes.c_void_p)),
                         _E_RENDER, _E_MULTIMEDIA, ctypes.byref(device))
            if hr != 0 or not device:
                logger.warning("获取默认音频设备失败，HRESULT=0x%08X", hr & 0xFFFFFFFF)
                return None

            hr = _invoke(device, _VTBL_ACTIVATE,
                         (ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                          ctypes.POINTER(ctypes.c_void_p)),
                         ctypes.byref(_guid(_IID_IAUDIO_ENDPOINT_VOLUME)),
                         _CLSCTX_ALL, None, ctypes.byref(endpoint))
            if hr != 0 or not endpoint:
                logger.warning("激活音量接口失败，HRESULT=0x%08X", hr & 0xFFFFFFFF)
                return None
            return endpoint
        finally:
            _release(device)
            _release(enumerator)

    # ---------------------------------------------------------- 读写音量
    def get(self):
        """当前音量 0-100；不可用时返回 None。"""
        endpoint = self._get_endpoint()
        if endpoint is None:
            return None
        level = ctypes.c_float()
        hr = _invoke(endpoint, _VTBL_GET_MASTER_SCALAR,
                     (ctypes.POINTER(ctypes.c_float),), ctypes.byref(level))
        if hr != 0:
            logger.warning("读取系统音量失败，HRESULT=0x%08X", hr & 0xFFFFFFFF)
            return None
        return int(round(level.value * 100))

    def set(self, value):
        """设置音量（自动截断到 0-100）。"""
        endpoint = self._get_endpoint()
        if endpoint is None:
            return False
        value = max(0, min(100, int(value)))
        hr = _invoke(endpoint, _VTBL_SET_MASTER_SCALAR,
                     (ctypes.c_float, ctypes.c_void_p),
                     ctypes.c_float(value / 100.0), None)
        if hr != 0:
            logger.warning("设置系统音量失败，HRESULT=0x%08X", hr & 0xFFFFFFFF)
            return False
        return True

    def close(self):
        _release(self._endpoint)
        self._endpoint = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
