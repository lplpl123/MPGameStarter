# -*- coding: utf-8 -*-
"""按钮点击音效：全局事件过滤器 + QMediaPlayer 播放 Resources/button_clip.mp3。"""

import os

from PyQt5.QtCore import QEvent, QObject, Qt, QUrl
from PyQt5.QtWidgets import QAbstractButton

from Src.Config import resource_path


class ClickSoundPlayer:
    """懒加载的点击音效播放器；QtMultimedia 不可用时静默降级。"""

    def __init__(self, filename="button_clip.mp3",
                 card_filename="hover_clip.mp3",
                 start_filename="game_start_button.mp3"):
        self._path = resource_path(os.path.join("Resources", filename))
        self._card_path = resource_path(
            os.path.join("Resources", card_filename))
        self._start_path = resource_path(
            os.path.join("Resources", start_filename))
        self._player = None
        self._card_player = None
        self._start_player = None

    def preload(self):
        """提前创建播放器并载入音频，降低首次点击的延迟。"""
        self._ensure_player()
        self._ensure_card_player()
        self._ensure_start_player()

    @staticmethod
    def _create_player(path):
        try:
            from PyQt5.QtMultimedia import QMediaContent, QMediaPlayer
            player = QMediaPlayer()
            player.setMedia(QMediaContent(QUrl.fromLocalFile(path)))
            return player
        except Exception:
            return None

    def _ensure_player(self):
        if self._player is None:
            self._player = self._create_player(self._path)
        return self._player is not None

    def _ensure_card_player(self):
        if self._card_player is None:
            self._card_player = self._create_player(self._card_path)
        return self._card_player is not None

    def _ensure_start_player(self):
        if self._start_player is None:
            self._start_player = self._create_player(self._start_path)
        return self._start_player is not None

    @staticmethod
    def _restart(player, volume):
        player.setVolume(volume)
        player.setPosition(0)
        player.play()

    def play(self, volume=60):
        """普通按钮点击音效。"""
        if not self._ensure_player():
            return
        try:
            self._restart(self._player, volume)
        except Exception:
            pass

    def play_card(self, volume=60):
        """游戏卡片点击音效（hover_clip.mp3）。"""
        if not self._ensure_card_player():
            return
        try:
            self._restart(self._card_player, volume)
        except Exception:
            pass

    def play_start(self, volume=60):
        """启动按钮专用音效（game_start_button.mp3）。"""
        if not self._ensure_start_player():
            return
        try:
            self._restart(self._start_player, volume)
        except Exception:
            pass


click_sound = ClickSoundPlayer()


class ClickSoundFilter(QObject):
    """监听鼠标左键按下所有按钮，统一播放点击音效。"""

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.MouseButtonPress
                and event.button() == Qt.LeftButton
                and isinstance(obj, QAbstractButton)
                and obj.isEnabled()):
            # 启动按钮（objectName="primaryBtn"）使用专用音效
            if obj.objectName() == "primaryBtn":
                click_sound.play_start()
            else:
                click_sound.play()
        return False
