# -*- coding: utf-8 -*-
"""游戏数据 / 设置持久化层：不依赖 Qt，便于复用与测试。"""

import json
import os
import uuid

from Src.Config import (
    DATA_FILE, PLAY_TIME_FILE, SETTINGS_FILE, STEAM_APPIDS_FILE,
    DEFAULT_BG_OPACITY,
)
from Src.Tools.PathTools import looks_like_program


class GameDataStore:
    """统一管理登记列表、外观设置、Steam 记录与本地时长。"""

    def __init__(self, data_file=DATA_FILE, playtime_file=PLAY_TIME_FILE,
                 settings_file=SETTINGS_FILE, steam_file=STEAM_APPIDS_FILE):
        self.data_file = data_file
        self.playtime_file = playtime_file
        self.settings_file = settings_file
        self.steam_file = steam_file

    # ------------------------------------------------------------ 登记列表
    def load_items(self):
        """读取游戏列表；文件损坏时抛出异常，由调用方提示。"""
        if not os.path.exists(self.data_file):
            return []
        with open(self.data_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        items = [
            it for it in data
            if isinstance(it, dict) and looks_like_program(it.get("path", ""))
        ]
        for it in items:
            if "id" not in it:
                it["id"] = uuid.uuid4().hex
            # 老数据兼容：无 last_played_at 字段时兜底为 0（=从未游玩），
            # 用于按最近游玩倒序时自然沉到列表末尾。
            if "last_played_at" not in it:
                it["last_played_at"] = 0
        return items

    def save_items(self, items):
        with open(self.data_file, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)

    # ------------------------------------------------------------ 外观设置
    def load_settings(self):
        """返回 (背景路径, 不透明度)；读取失败时使用默认值。"""
        path = ""
        opacity = DEFAULT_BG_OPACITY
        try:
            if not os.path.exists(self.settings_file):
                return path, opacity
            with open(self.settings_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                raw_path = data.get("background_path", "") or ""
                if raw_path and os.path.isfile(raw_path):
                    path = raw_path
                opacity = max(0.0, min(1.0, float(
                    data.get("background_opacity", DEFAULT_BG_OPACITY))))
        except (OSError, ValueError, TypeError):
            return "", DEFAULT_BG_OPACITY
        return path, opacity

    def save_settings(self, path, opacity):
        with open(self.settings_file, "w", encoding="utf-8") as f:
            json.dump({
                "background_path": path or "",
                "background_opacity": opacity,
            }, f, ensure_ascii=False, indent=2)

    # ------------------------------------------------------------ Steam 记录
    def load_steam_entries(self):
        """读取 AppID / 背景缓存记录；文件损坏时抛出异常。"""
        if not os.path.exists(self.steam_file):
            return {}
        with open(self.steam_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}

    def save_steam_entries(self, entries):
        with open(self.steam_file, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False, indent=2)

    # ------------------------------------------------------------ 本地时长
    def read_playtime(self):
        """读取原始记录；文件缺失 / 损坏时返回空 dict。"""
        try:
            with open(self.playtime_file, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def load_playtime(self):
        """读取时长并统一为小写进程名作为键。"""
        return {str(k).lower(): v for k, v in self.read_playtime().items()}

    def merge_playtime(self, cloud):
        """把云端时长合并进本地：同名取较大值；写入失败抛 OSError。"""
        local = self.read_playtime()
        index = {str(k).lower(): k for k in local}
        updated = 0
        for name, seconds in (cloud or {}).items():
            if not name:
                continue
            try:
                value = float(seconds)
            except (TypeError, ValueError):
                continue
            key = index.get(str(name).lower())
            if key is None:
                local[name] = value
                index[str(name).lower()] = name
                updated += 1
                continue
            try:
                current = float(local.get(key, 0) or 0)
            except (TypeError, ValueError):
                current = 0.0
            if value > current:
                local[key] = value
                updated += 1

        os.makedirs(os.path.dirname(self.playtime_file), exist_ok=True)
        with open(self.playtime_file, "w", encoding="utf-8") as f:
            json.dump(local, f, indent=2, ensure_ascii=False)
        return updated
