# -*- coding: utf-8 -*-
"""背景选择内联页面：按游戏名过滤截图/录屏，单击设为背景。"""

import os

from PyQt5.QtCore import Qt, QSize, pyqtSignal
from PyQt5.QtGui import QColor, QImageReader, QPixmap, QPainter, QPen
from PyQt5.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from Src.Services.ScreenshotService import SCREENSHOT_DIR, _slug
from Src.Services.RecorderService import VIDEO_EXTS
from Src.Config import RECORDING_DIR

THUMB_SIZE = QSize(232, 130)
TILE_WIDTH = 248
TILE_HEIGHT = 186
GRID_SPACING = 14

_THUMB_CACHE = {}


def _load_thumbnail(path):
    """生成/缓存缩略图。"""
    if path in _THUMB_CACHE:
        return _THUMB_CACHE[path]
    try:
        reader = QImageReader(path)
        reader.setScaledSize(THUMB_SIZE)
        img = reader.read()
        pix = QPixmap.fromImage(img)
    except Exception:
        pix = QPixmap(THUMB_SIZE)
        pix.fill(QColor("#0d1319"))
    _THUMB_CACHE[path] = pix
    return pix


class _Tile(QFrame):
    """单个缩略图卡片。"""

    clicked = pyqtSignal(str)

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.path = path
        self.setFixedSize(TILE_WIDTH, TILE_HEIGHT)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("""
            QFrame {
                background-color: rgba(15, 22, 30, 0.6);
                border: 1px solid #1e2a38;
                border-radius: 8px;
            }
            QFrame:hover {
                border-color: #22d3ee;
                background-color: rgba(34, 211, 238, 0.08);
            }
        """)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)

        lbl_img = QLabel()
        lbl_img.setAlignment(Qt.AlignCenter)
        lbl_img.setPixmap(_load_thumbnail(path))
        lbl_img.setFixedSize(THUMB_SIZE)
        lay.addWidget(lbl_img)

        name = os.path.basename(path)
        lbl_name = QLabel(name)
        lbl_name.setAlignment(Qt.AlignCenter)
        lbl_name.setStyleSheet("color: #8899aa; font-size: 11px;")
        lbl_name.setWordWrap(True)
        lay.addWidget(lbl_name)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.path)
        super().mousePressEvent(event)


class BackgroundPickerPage(QWidget):
    """背景选择页面：只显示当前游戏的截图和录屏。"""

    background_selected = pyqtSignal(str)
    back_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._game_name = ""
        self._rows = []
        self._build_ui()

    # ------------------------------------------------------------ UI
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        # 顶部栏
        top = QHBoxLayout()
        top.setSpacing(10)
        self.lbl_title = QLabel("选择背景")
        self.lbl_title.setStyleSheet("color: #e0e8f0; font-size: 18px; font-weight: 600;")
        top.addWidget(self.lbl_title)
        top.addStretch(1)

        btn_back = QPushButton("← 返回")
        btn_back.setFixedHeight(34)
        btn_back.setCursor(Qt.PointingHandCursor)
        btn_back.setStyleSheet("""
            QPushButton {
                background-color: rgba(15, 22, 30, 0.85);
                color: #c8d6e0;
                border: 1px solid #26313d;
                border-radius: 6px;
                padding: 4px 16px;
            }
            QPushButton:hover { color: #22d3ee; border-color: #22d3ee; }
        """)
        btn_back.clicked.connect(self.back_requested.emit)
        top.addWidget(btn_back)
        root.addLayout(top)

        # 滚动网格
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        self._grid_host = QWidget()
        self._grid_host.setStyleSheet("background: transparent;")
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(GRID_SPACING)
        self.scroll.setWidget(self._grid_host)
        root.addWidget(self.scroll, 1)

        # 空状态
        self.lbl_empty = QLabel("该游戏还没有截图或录屏\n按 F6 截图后再来这里选择背景")
        self.lbl_empty.setAlignment(Qt.AlignCenter)
        self.lbl_empty.setStyleSheet("color: #556677; font-size: 15px;")
        self.lbl_empty.hide()
        root.addWidget(self.lbl_empty)

    # ------------------------------------------------------------ 数据
    def set_game(self, game_name):
        """设置当前游戏名并刷新列表。"""
        self._game_name = game_name
        self.lbl_title.setText(f"选择背景 — {game_name}")
        self.reload()

    def reload(self):
        """从截图目录和录屏目录按游戏名前缀过滤文件。"""
        self._clear_grid()
        self._rows = []

        slug = _slug(self._game_name) if self._game_name else ""
        exts_img = (".png", ".jpg", ".jpeg", ".bmp", ".webp")
        exts_vid = tuple(e.lower() for e in VIDEO_EXTS)

        candidates = []
        # 截图目录
        if os.path.isdir(SCREENSHOT_DIR):
            for f in os.listdir(SCREENSHOT_DIR):
                if not slug or f.startswith(slug + "_") or f.startswith(slug):
                    candidates.append(os.path.join(SCREENSHOT_DIR, f))
        # 录屏目录
        if os.path.isdir(RECORDING_DIR):
            for f in os.listdir(RECORDING_DIR):
                if f.lower().endswith(exts_vid):
                    if not slug or slug in f.lower():
                        candidates.append(os.path.join(RECORDING_DIR, f))

        # 过滤有效文件
        for path in candidates:
            ext = os.path.splitext(path)[1].lower()
            if ext in exts_img or ext in exts_vid:
                if os.path.isfile(path):
                    self._rows.append(path)

        self._rows.sort(key=lambda p: os.path.getmtime(p), reverse=True)

        # 渲染网格
        if not self._rows:
            self.scroll.hide()
            self.lbl_empty.show()
            return
        self.lbl_empty.hide()
        self.scroll.show()

        columns = self._calc_columns()
        for i, path in enumerate(self._rows):
            tile = _Tile(path)
            tile.clicked.connect(self._on_tile_clicked)
            self._grid.addWidget(tile, i // columns, i % columns)

    # ------------------------------------------------------------ 内部
    def _clear_grid(self):
        while self._grid.count():
            item = self._grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

    def _calc_columns(self):
        avail = self.scroll.viewport().width() - GRID_SPACING * 2
        cols = max(1, avail // (TILE_WIDTH + GRID_SPACING))
        return cols

    def _on_tile_clicked(self, path):
        self.background_selected.emit(path)
