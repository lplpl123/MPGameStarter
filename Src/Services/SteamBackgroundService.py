# -*- coding: utf-8 -*-
"""Steam 背景服务：维护 AppID / 背景记录，并在后台线程下载媒体。"""

import os
import threading

from PyQt5.QtCore import QObject, pyqtSignal

from Src.Config import STEAM_MEDIA_DIR
from Src.Data.GameDataStore import GameDataStore
from SteamApi.GetGameInfo import download_game_media


class SteamBackgroundService(QObject):
    """单个游戏的背景来源（Steam 下载 / 本地文件）与下载任务。"""

    # (游戏 id, 下载结果 dict, 错误信息)
    fetched = pyqtSignal(str, object, str)

    def __init__(self, store=None, parent=None):
        super().__init__(parent)
        self.store = store or GameDataStore()
        self.entries = {}
        self._fetching = {}

    # ------------------------------------------------------------ 记录读写
    def load_entries(self):
        """读取 AppID / 背景记录；失败时抛出异常由 UI 层提示。"""
        self.entries = self.store.load_steam_entries()

    def save_entries(self):
        self.store.save_steam_entries(self.entries)

    @staticmethod
    def exe_key(item):
        return os.path.basename(item.get("path", "").strip().strip('"')).lower()

    def entry(self, item):
        """返回该游戏的背景记录（只读用途，兼容简化格式）。"""
        raw = self.entries.get(self.exe_key(item))
        if isinstance(raw, (str, int)):
            return {"appid": raw}
        return raw if isinstance(raw, dict) else {}

    def ensure_entry(self, item):
        """返回可修改的记录（不存在时创建），修改后需调用 save_entries。"""
        return self.entries.setdefault(self.exe_key(item), {})

    @staticmethod
    def entry_media(entry):
        """返回 (视频路径, 图片路径)，只返回本地确实存在的文件。"""
        video = entry.get("video") or ""
        image = entry.get("image") or ""
        return (video if video and os.path.isfile(video) else "",
                image if image and os.path.isfile(image) else "")

    def get_game_background(self, item):
        """返回单个游戏的 (视频路径, 图片路径)。"""
        return self.entry_media(self.entry(item))

    # ------------------------------------------------------------ 背景来源
    def set_local_background(self, item, path):
        """把本地图片 / mp4 记录为该游戏的背景。"""
        entry = self.ensure_entry(item)
        if os.path.splitext(path)[1].lower() == ".mp4":
            entry["video"] = path
            entry["image"] = ""
        else:
            entry["image"] = path
            entry["video"] = ""
        entry.setdefault("name", item.get("name", ""))
        self.save_entries()

    def set_appid(self, item, appid):
        """更新 AppID，并清除旧 AppID 下载到本地的背景。"""
        entry = self.ensure_entry(item)
        entry["appid"] = int(appid)
        media_root = os.path.abspath(STEAM_MEDIA_DIR).lower()
        for key in ("image", "video"):
            path = entry.get(key) or ""
            if path and os.path.abspath(path).lower().startswith(media_root):
                entry[key] = ""
        self.save_entries()

    # ------------------------------------------------------------ 后台下载
    def is_fetching(self, item_id):
        return item_id in self._fetching

    def pending(self, item_id):
        return self._fetching.get(item_id) or {}

    def take_pending(self, item_id):
        return self._fetching.pop(item_id, None)

    def start_fetch(self, item_id, appid, parent=None):
        """启动后台下载；parent 为弹窗父窗口（大屏模式下需覆盖在其上）。"""
        self._fetching[item_id] = {"appid": str(appid), "parent": parent}
        threading.Thread(
            target=self._worker, args=(item_id, appid), daemon=True
        ).start()

    def _worker(self, item_id, appid):
        try:
            result = download_game_media(appid, STEAM_MEDIA_DIR)
            self.fetched.emit(item_id, result, "")
        except Exception as e:
            self.fetched.emit(item_id, {"appid": appid}, str(e))
