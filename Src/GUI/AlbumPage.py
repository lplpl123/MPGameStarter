# -*- coding: utf-8 -*-
"""相册内联页面：嵌入主窗口的截图/录屏浏览网格（非弹窗）。

从 AlbumDialog 提取核心逻辑，改为 QWidget 以适配 QStackedWidget 页面切换。
"""

import os
import subprocess

from PyQt5.QtCore import Qt, QSize, QPoint, QUrl, pyqtSignal
from PyQt5.QtGui import (
    QColor, QDesktopServices, QImageReader, QPainter, QPen, QPixmap,
    QPolygon,
)
from PyQt5.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from Src.Services.ScreenshotService import SCREENSHOT_DIR, list_screenshots
from Src.Services.RecorderService import (
    CREATE_NO_WINDOW, VIDEO_EXTS, find_ffmpeg, list_recordings,
)

THUMB_SIZE = QSize(232, 130)
TILE_WIDTH = 248
TILE_HEIGHT = 186
GRID_SPACING = 14


_THUMB_CACHE = {}


def _placeholder_thumbnail():
    """视频缩略图抽取失败时的播放占位图。"""
    pix = QPixmap(THUMB_SIZE)
    pix.fill(QColor("#0d1319"))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    center = QPoint(THUMB_SIZE.width() // 2, THUMB_SIZE.height() // 2)
    painter.setPen(QPen(QColor("#22d3ee"), 3))
    painter.setBrush(QColor(34, 211, 238, 45))
    painter.drawEllipse(center, 26, 26)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#22d3ee"))
    painter.drawPolygon(QPolygon([
        QPoint(center.x() - 8, center.y() - 12),
        QPoint(center.x() - 8, center.y() + 12),
        QPoint(center.x() + 14, center.y()),
    ]))
    painter.end()
    return pix


def _video_thumbnail(path):
    """用 ffmpeg 抽取首帧作为缩略图（按路径 + 修改时间缓存）。"""
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return _placeholder_thumbnail()
    cached = _THUMB_CACHE.get(key)
    if cached is not None:
        return cached

    pix = QPixmap()
    exe = find_ffmpeg()
    if exe:
        cmd = [
            exe, "-hide_banner", "-loglevel", "error",
            "-ss", "0.3", "-i", path, "-frames:v", "1",
            "-vf", f"scale={THUMB_SIZE.width()}:-2",
            "-f", "image2pipe", "-vcodec", "png", "-",
        ]
        try:
            result = subprocess.run(
                cmd, capture_output=True, timeout=8,
                creationflags=CREATE_NO_WINDOW)
            if result.returncode == 0 and result.stdout:
                pix.loadFromData(result.stdout, "PNG")
        except Exception:
            pass

    if pix.isNull():
        pix = _placeholder_thumbnail()
    else:
        pix = pix.scaled(
            THUMB_SIZE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    _THUMB_CACHE[key] = pix
    return pix


class AlbumTile(QFrame):
    """单个相册条目（截图缩略图 / 录屏首帧，双击打开原文件）。"""

    clicked = pyqtSignal(str)
    activated = pyqtSignal(str)

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.path = path
        self.is_video = path.lower().endswith(VIDEO_EXTS)
        self.setObjectName("albumTile")
        self.setProperty("selected", False)
        self.setFixedSize(TILE_WIDTH, TILE_HEIGHT)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(path)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        thumb = QLabel()
        thumb.setObjectName("albumThumb")
        thumb.setAlignment(Qt.AlignCenter)
        thumb.setFixedSize(THUMB_SIZE)

        if self.is_video:
            thumb.setPixmap(_video_thumbnail(path))
        else:
            reader = QImageReader(path)
            reader.setAutoTransform(True)
            if reader.size().isValid():
                scaled = reader.size()
                scaled.scale(THUMB_SIZE, Qt.KeepAspectRatio)
                reader.setScaledSize(scaled)
            image = reader.read()
            if image.isNull():
                thumb.setText("无法预览")
            else:
                thumb.setPixmap(QPixmap.fromImage(image))
        layout.addWidget(thumb, 0, Qt.AlignHCenter)

        name_label = QLabel()
        name_label.setObjectName("albumName")
        name_label.setFixedWidth(THUMB_SIZE.width())
        text = os.path.splitext(os.path.basename(path))[0]
        if self.is_video:
            text = "🎬 " + text
        name_label.setText(name_label.fontMetrics().elidedText(
            text, Qt.ElideMiddle, THUMB_SIZE.width()))
        name_label.setToolTip(os.path.basename(path))
        layout.addWidget(name_label, 0, Qt.AlignHCenter)

    def set_selected(self, selected):
        if self.property("selected") == selected:
            return
        self.setProperty("selected", selected)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.path)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.activated.emit(self.path)
        super().mouseDoubleClickEvent(event)


class AlbumPage(QWidget):
    """相册内联页面：嵌入主窗口 QStackedWidget，非弹窗。

    保留全部原有功能：浏览、打开、删除、打开文件夹、刷新。
    """

    back_requested = pyqtSignal()   # 用户点击「返回」时发出

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("albumPage")
        self.setAutoFillBackground(False)

        self._selected_path = ""
        self._tiles = []
        self._columns = 4
        self._paths = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # ---- 页头：返回 + 标题 + 按钮 ----
        head = QHBoxLayout()
        head.setContentsMargins(18, 8, 18, 4)
        head.setSpacing(12)

        self.btn_back = QPushButton("← 返回")
        self.btn_back.setCursor(Qt.PointingHandCursor)
        self.btn_back.setToolTip("返回游戏架（Esc）")
        self.btn_back.clicked.connect(self.back_requested.emit)
        head.addWidget(self.btn_back)

        title = QLabel("📷 我的相册")
        title.setObjectName("albumTitle")
        head.addWidget(title)

        self.count_label = QLabel("")
        self.count_label.setObjectName("mutedLabel")
        head.addWidget(self.count_label)
        head.addStretch(1)

        self.btn_open = QPushButton("🔍 打开")
        self.btn_folder = QPushButton("📂 打开文件夹")
        self.btn_delete = QPushButton("🗑 删除")
        self.btn_refresh = QPushButton("⟳ 刷新")
        for button in (self.btn_open, self.btn_folder,
                       self.btn_delete, self.btn_refresh):
            button.setMinimumHeight(32)
            button.setCursor(Qt.PointingHandCursor)
            button.setObjectName("accentBtn")
            head.addWidget(button)
        layout.addLayout(head)

        # ---- 网格滚动区 ----
        self.scroll = QScrollArea()
        self.scroll.setObjectName("albumScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.viewport().setAutoFillBackground(False)

        self.grid_host = QWidget()
        self.grid_host.setObjectName("albumGrid")
        self.grid_host.setAutoFillBackground(False)
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(18, 8, 18, 18)
        self.grid.setSpacing(GRID_SPACING)
        self.grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.scroll.setWidget(self.grid_host)
        self.grid_host.setAutoFillBackground(False)
        layout.addWidget(self.scroll, 1)

        # ---- 信号绑定 ----
        self.btn_open.clicked.connect(self.open_selected)
        self.btn_folder.clicked.connect(self.open_folder)
        self.btn_delete.clicked.connect(self.delete_selected)
        self.btn_refresh.clicked.connect(self.reload)

        # 首次数据加载延迟到 showEvent（确保 viewport 宽度已渲染）

    def showEvent(self, event):
        """每次显示时刷新数据，此时 viewport 宽度已正确渲染。"""
        super().showEvent(event)
        self.reload()

    # ------------------------------------------------------------ 数据刷新
    def reload(self):
        """重新读取相册目录并重建缩略图网格。"""
        selected = self._selected_path
        self._selected_path = ""
        while self.grid.count():
            item = self.grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._tiles = []
        self._paths = self._collect_paths()

        shot_count = sum(
            1 for p in self._paths
            if p.lower().endswith((".png", ".jpg", ".jpeg")))
        video_count = len(self._paths) - shot_count
        self.count_label.setText(
            f"共 {len(self._paths)} 项（截图 {shot_count} · 录屏 {video_count}）"
            " · 双击打开")
        if not self._paths:
            empty = QLabel(
                "还没有截图或录屏。按 F6 截屏，F7 录屏，"
                "文件会自动保存到相册。")
            empty.setObjectName("albumEmpty")
            empty.setAlignment(Qt.AlignCenter)
            self.grid.addWidget(empty, 0, 0, 1, 4)
            self._update_buttons()
            return

        self._columns = self._calc_columns()
        for index, path in enumerate(self._paths):
            tile = AlbumTile(path, self.grid_host)
            tile.clicked.connect(self._select_tile)
            tile.activated.connect(self._open_path)
            self.grid.addWidget(
                tile, index // self._columns, index % self._columns)
            self._tiles.append(tile)
            if path == selected:
                self._selected_path = path
                tile.set_selected(True)
        self._update_buttons()

    @staticmethod
    def _collect_paths():
        """合并截图与录屏文件，按修改时间倒序。"""
        paths = list_screenshots() + list_recordings()
        paths.sort(
            key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0,
            reverse=True)
        return paths

    def _calc_columns(self):
        available = self.scroll.viewport().width() - 36
        return max(1, (available + GRID_SPACING) // (TILE_WIDTH + GRID_SPACING))

    def _relayout(self):
        columns = self._calc_columns()
        if columns == self._columns:
            return
        self._columns = columns
        for index, tile in enumerate(self._tiles):
            self.grid.addWidget(tile, index // columns, index % columns)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout()

    # ------------------------------------------------------------ 交互
    def _select_tile(self, path):
        self._selected_path = path
        for tile in self._tiles:
            tile.set_selected(tile.path == path)
        self._update_buttons()

    def _update_buttons(self):
        has_selection = bool(self._selected_path)
        self.btn_open.setEnabled(has_selection)
        self.btn_delete.setEnabled(has_selection)
        self.btn_folder.setEnabled(bool(self._paths))

    def open_selected(self):
        if self._selected_path:
            self._open_path(self._selected_path)

    def _open_path(self, path):
        if path and os.path.isfile(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def open_folder(self):
        folder = (os.path.dirname(self._selected_path)
                  if self._selected_path else SCREENSHOT_DIR)
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def delete_selected(self):
        path = self._selected_path
        if not path:
            return
        ret = QMessageBox.question(
            self, "删除文件",
            f"确定要删除这个文件吗？\n{os.path.basename(path)}")
        if ret != QMessageBox.Yes:
            return
        try:
            os.remove(path)
        except OSError as e:
            QMessageBox.warning(self, "删除失败", str(e))
            return
        self._selected_path = ""
        self.reload()
