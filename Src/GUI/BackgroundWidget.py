# -*- coding: utf-8 -*-
"""可复用的背景层：图片交叉淡入淡出、mp4 视频循环、暗色蒙版。

主界面与大屏模式共用本模块，避免两套背景实现行为不一致。
"""

import os
import logging
from collections import OrderedDict

from PyQt5.QtCore import (
    Qt, QSize, QElapsedTimer, QTimer, QRect,
    QObject, QRunnable, QThreadPool, pyqtSignal,
    QThread,
)
from PyQt5.QtGui import (
    QPixmap, QImage, QPainter, QColor, QLinearGradient,
)
from PyQt5.QtWidgets import (
    QWidget,
)

from Src.Config import DEFAULT_BG_OPACITY, BG_VEIL_OPACITY

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------- 图片异步解码
# QPixmap 只能在 GUI 线程创建，因此后台线程用 QImage 解码，回到主线程再转换。
# 最近使用的图片按路径缓存，悬浮切换背景时避免重复读盘 + 解码。
_CACHE_LIMIT = 8
_IMAGE_CACHE = OrderedDict()
_LOADING = set()
_POOL = None
_BUS = None


class _ImageLoadBus(QObject):
    """跨线程回传解码结果（模块级单例，避免控件销毁后丢失缓存写入）。"""

    loaded = pyqtSignal(str, object)   # path, QImage


class _ImageLoadTask(QRunnable):
    def __init__(self, path, bus):
        super().__init__()
        self._path = path
        self._bus = bus

    def run(self):
        try:
            image = QImage(self._path)
        except Exception:
            logger.warning("背景图解码失败: %s", self._path, exc_info=True)
            image = QImage()
        self._bus.loaded.emit(self._path, image)


def _bus():
    global _BUS
    if _BUS is None:
        _BUS = _ImageLoadBus()
    return _BUS


def _pool():
    global _POOL
    if _POOL is None:
        _POOL = QThreadPool()
        _POOL.setMaxThreadCount(2)
    return _POOL


def _cached_image(path):
    image = _IMAGE_CACHE.get(path)
    if image is not None:
        _IMAGE_CACHE.move_to_end(path)
    return image


def _request_image(path):
    """把图片加入后台解码队列（已加载或正在加载时跳过）。"""
    if path in _LOADING or path in _IMAGE_CACHE:
        return
    _LOADING.add(path)
    _pool().start(_ImageLoadTask(path, _bus()))


def _store_image(path, image):
    _LOADING.discard(path)
    if image is None or image.isNull():
        return
    _IMAGE_CACHE[path] = image
    while len(_IMAGE_CACHE) > _CACHE_LIMIT:
        _IMAGE_CACHE.popitem(last=False)


# ------------------------------------------------------------ 视频异步打开
# 设计约束（项目血泪教训）：OpenCV FFmpeg 后端禁止子线程【持续】read()，会段错误。
# 本方案仅让子线程做【一次性】打开 + 读首帧，随后线程退出、capture 移交主线程独占，
# 主线程用 QTimer 从第 2 帧起继续 read() —— 两个线程在时间上不重叠访问 FFmpeg。
#
# ★ 关键：bus 必须是【每实例独立】的，不能用模块级单例。
#   主窗口与大屏各有一个 BackgroundWidget，若共用单例 bus，
#   emit ready 会同时触发两个实例的槽函数，导致 capture 被其中一个 release()，
#   另一个拿到已释放的对象（黑屏 / 退大屏后切一次卡片就不播）。


class _VideoOpenBus(QObject):
    """跨线程回传视频打开结果（每个 BackgroundWidget 实例各持一份）。"""

    ready = pyqtSignal(object, float, object, str)   # capture, fps, first_rgb(numpy), path
    failed = pyqtSignal(str)                         # path


class _VideoOpenTask(QRunnable):
    """在后台线程一次性完成：打开视频 + 读取首帧；run() 结束即退出，不做循环读帧。"""

    def __init__(self, path, bus):
        super().__init__()
        self._path = path
        self._bus = bus

    def run(self):
        try:
            import cv2
        except ImportError:
            logger.warning("OpenCV 未安装，无法打开视频: %s", self._path)
            self._bus.failed.emit(self._path)
            return
        cap = None
        try:
            cap = cv2.VideoCapture(self._path)
            if not cap.isOpened():
                logger.warning("无法打开视频文件: %s", self._path)
                self._bus.failed.emit(self._path)
                return
            fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
            ret, frame = cap.read()
            if not ret or frame is None:
                logger.warning("视频首帧读取失败: %s", self._path)
                cap.release()
                self._bus.failed.emit(self._path)
                return
            # 只转一次 BGR→RGB，主线程直接用，避免主线程再做颜色转换
            first_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            # ★ 关键：这里不再 read()，capture 移交主线程，线程随即退出
            self._bus.ready.emit(cap, float(fps), first_rgb, self._path)
        except Exception:
            logger.warning("视频打开异常: %s", self._path, exc_info=True)
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
            self._bus.failed.emit(self._path)


def cover_pixmap(pixmap, size):
    """按 cover 方式等比缩放图片，返回不小于 size 的图（供居中裁剪绘制）。"""
    if pixmap.isNull() or size.isEmpty():
        return QPixmap()
    return pixmap.scaled(size, Qt.KeepAspectRatioByExpanding,
                         Qt.SmoothTransformation)


def draw_center_crop(painter, pixmap, rect, opacity=1.0):
    """把已按 cover 缩放的图片从中心裁剪并绘制到 rect。"""
    if pixmap.isNull() or rect.isEmpty():
        return
    src = QRect(
        max(0, (pixmap.width() - rect.width()) // 2),
        max(0, (pixmap.height() - rect.height()) // 2),
        min(pixmap.width(), rect.width()),
        min(pixmap.height(), rect.height()),
    )
    painter.setOpacity(opacity)
    painter.drawPixmap(rect, pixmap, src)
    painter.setOpacity(1.0)


class BackgroundWidget(QWidget):
    """在最底层绘制自定义背景（图片或视频），并叠加暗色蒙版。"""

    FADE_DURATION_MS = 360

    def __init__(self, parent=None, gradient=None):
        super().__init__(parent)
        self.setAutoFillBackground(False)
        # 无背景时绘制的底色 / 渐变（大屏模式使用渐变）
        self._gradient = gradient
        self._pixmap = QPixmap()
        self._cover = QPixmap()          # 缓存已缩放的背景，避免每次重绘都缩放
        self._cover_size = QSize()
        self._image_opacity = DEFAULT_BG_OPACITY
        self._image_path = ""

        # 背景图交叉淡入淡出
        self._old_pixmap = QPixmap()
        self._old_cover = QPixmap()
        self._old_cover_size = QSize()
        self._old_opacity = self._image_opacity
        self._fade_progress = 1.0
        self._fade_clock = QElapsedTimer()
        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(16)
        self._fade_timer.timeout.connect(self._on_fade_tick)

        # 视频背景（主线程 QTimer 方案，无声音）
        self._video_capture = None       # cv2.VideoCapture（由异步打开任务移交）
        self._video_timer = QTimer(self)
        self._video_timer.setInterval(33)
        self._video_timer.timeout.connect(self._read_video_frame)
        self._video_frame = QPixmap()
        self._video_path = ""
        self._video_playing = False

        # 异步打开状态：后台线程正在 open + 读首帧，期间 UI 用旧背景兜底
        self._pending_path = ""          # 正在异步打开中的视频路径
        self._pending_fallback = ""     # 打开失败时回退的图片路径
        self._video_timer_on = False     # ready 到达后才启动，期间不读帧

        # 每实例独立的异步打开信号总线（禁止共用，否则多个实例会互相 release 对方的 capture）
        self._video_bus = _VideoOpenBus()

        # 静止画面合成缓存：背景 + 蒙版只合成一次，重绘时直接贴图
        self._static_cache = QPixmap()
        self._static_key = None

        _bus().loaded.connect(self._on_image_loaded)

        # 视频异步打开结果（跨线程 queued 信号，自动投递回本实例主线程）
        self._video_bus.ready.connect(self._on_video_ready)
        self._video_bus.failed.connect(self._on_video_failed)

    def set_background(self, path, opacity=None):
        """设置背景图片路径与不透明度；切换图片时交叉淡入淡出。

        图片解码在后台线程完成，首次加载会有短暂延迟，命中缓存时立即生效。
        """
        path = path or ""
        old_opacity = self._image_opacity
        if opacity is not None:
            try:
                self._image_opacity = max(0.0, min(1.0, float(opacity)))
            except (TypeError, ValueError):
                logger.debug("背景不透明度非法: %r", opacity)

        # 视频正在播放时，切换到图片/清空必须先停止视频
        if self._video_capture is not None:
            self.stop_video()

        # 同一图片仅调整不透明度时直接重绘
        if path == self._image_path and (not path or not self._pixmap.isNull()):
            self.update()
            return

        self._image_path = path
        if not path:
            self._apply_image(QPixmap(), old_opacity)
            return

        image = _cached_image(path)
        if image is not None:
            self._apply_image(QPixmap.fromImage(image), old_opacity)
            return
        # 未命中缓存：交给后台解码，完成后由 _on_image_loaded 应用
        _request_image(path)

    def _on_image_loaded(self, path, image):
        _store_image(path, image)
        if path != self._image_path:
            return                      # 期间已切换到别的背景，丢弃结果
        if image is None or image.isNull():
            logger.warning("背景图无法读取: %s", path)
            self._apply_image(QPixmap(), self._image_opacity)
            return
        self._apply_image(QPixmap.fromImage(image), self._image_opacity)

    def _apply_image(self, pixmap, old_opacity):
        """应用新图片并开始交叉淡入淡出。"""
        self._old_pixmap = self._pixmap
        self._old_cover = QPixmap()
        self._old_cover_size = QSize()
        self._old_opacity = old_opacity

        self._pixmap = pixmap
        self._cover = QPixmap()
        self._cover_size = QSize()
        self._static_cache = QPixmap()
        self._static_key = None

        if self._old_pixmap.isNull() and self._pixmap.isNull():
            self._fade_timer.stop()
            self._fade_progress = 1.0
        else:
            self._fade_progress = 0.0
            self._fade_clock.start()
            self._fade_timer.start()
        self.update()

    def _on_fade_tick(self):
        elapsed = self._fade_clock.elapsed()
        self._fade_progress = min(1.0, elapsed / float(self.FADE_DURATION_MS))
        if self._fade_progress >= 1.0:
            self._fade_timer.stop()
            self._old_pixmap = QPixmap()
            self._old_cover = QPixmap()
            self._old_cover_size = QSize()
        self.update()

    # ------------------------------------------------------------ 视频背景（异步打开 + 主线程 QTimer）
    def play_video(self, path, fallback_image=""):
        """异步打开并播放背景视频（无声音）。

        打开文件 + 读首帧的重活全部丢到后台线程（_VideoOpenTask），
        本方法立即返回 True，UI 不阻塞；期间用旧背景兜底，首帧就绪后无缝衔接。
        打开失败时回退到 fallback_image 图片背景。
        """
        if not path or not os.path.isfile(path):
            self.set_background(fallback_image)
            return False

        # 停止旧视频 / 清空旧 pending，避免多个打开任务交叉
        self.stop_video()

        # 进入“正在异步打开”状态：UI 保持旧画面，不立即切空
        self._pending_path = path
        self._pending_fallback = fallback_image or ""
        self._video_timer_on = False

        # 清空图片态（视频即将接管），但不立刻清 _video_frame，
        # 这样 paintEvent 仍可暂用旧视频帧或纯色过渡
        self._fade_timer.stop()

        # 发起后台一次性打开任务（只回传到本实例的 bus）
        _pool().start(_VideoOpenTask(path, self._video_bus))
        return True

    def _on_video_ready(self, capture, fps, first_rgb, path):
        """后台线程打开视频 + 读完首帧后回调（主线程执行）。"""
        # 过期校验：期间用户已切到别的背景 / 已 stop，丢弃结果并释放移交来的 capture
        if not self._pending_path or path != self._pending_path:
            try:
                capture.release()
            except Exception:
                pass
            return

        fallback = self._pending_fallback
        self._pending_path = ""
        self._pending_fallback = ""

        # 清空图片 / 旧视频状态
        self._old_pixmap = QPixmap()
        self._old_cover = QPixmap()
        self._old_cover_size = QSize()
        self._pixmap = QPixmap()
        self._cover = QPixmap()
        self._cover_size = QSize()
        self._static_cache = QPixmap()
        self._static_key = None
        self._image_path = ""

        # 先用移交来的首帧显示（无黑屏、无打开延迟）
        try:
            h, w, ch = first_rgb.shape
            img = QImage(first_rgb.data, w, h, ch * w, QImage.Format_RGB888)
            self._video_frame = QPixmap.fromImage(img.copy())
        except Exception:
            logger.warning("视频首帧转换失败: %s", path, exc_info=True)
            try:
                capture.release()
            except Exception:
                pass
            self.set_background(fallback)
            return

        # 接管 capture：此时后台线程已退出，主线程独占
        self._video_capture = capture
        self._video_path = path
        self._video_playing = True

        # 按视频 fps 调整定时器间隔
        if fps and fps > 0:
            self._video_timer.setInterval(int(1000 / min(fps, 60)))
        else:
            self._video_timer.setInterval(33)

        self._video_timer.start()
        self._video_timer_on = True
        self.update()

    def _on_video_failed(self, path):
        """后台线程打开视频失败（主线程执行）：回退到图片背景。"""
        if not self._pending_path or path != self._pending_path:
            return
        fallback = self._pending_fallback
        self._pending_path = ""
        self._pending_fallback = ""
        self.set_background(fallback)

    def _read_video_frame(self):
        """从 OpenCV 读取一帧并转为 QPixmap；循环播放。（主线程执行）"""
        if self._video_capture is None or not self._video_playing:
            return
        import cv2
        ret, frame = self._video_capture.read()
        if not ret:
            self._video_capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ret, frame = self._video_capture.read()
            if not ret:
                return
        # BGR → RGB → QImage → QPixmap
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        img = QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888)
        self._video_frame = QPixmap.fromImage(img.copy())
        self._static_cache = QPixmap()
        self._static_key = None
        self.update()

    def stop_video(self):
        """停止视频播放并释放资源（保留 _video_path 供 resume_video 复用）。"""
        # 取消未完成的异步打开（其 ready/failed 回来时会因 pending 不匹配而丢弃）
        self._pending_path = ""
        self._pending_fallback = ""
        self._video_timer_on = False

        self._video_playing = False
        self._video_timer.stop()
        if self._video_capture is not None:
            self._video_capture.release()
            self._video_capture = None
        self._video_frame = QPixmap()
        # 保留 _video_path，供 resume_video() 重新启动

    def pause_video(self):
        """暂停视频播放（释放 VideoCapture），用于窗口最小化/隐藏。"""
        self.stop_video()

    def resume_video(self):
        """恢复视频播放（窗口恢复显示时调用），重新异步打开文件。"""
        if self._video_playing or not self._video_path:
            return
        self.play_video(self._video_path)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._static_cache = QPixmap()
        self._static_key = None

    def _paint_placeholder(self, painter, rect):
        """无图片时绘制的底色 / 渐变。"""
        if self._gradient:
            grad = QLinearGradient(0, 0, rect.width(), rect.height())
            grad.setColorAt(0.0, QColor(self._gradient[0]))
            grad.setColorAt(0.6, QColor(self._gradient[1]))
            grad.setColorAt(1.0, QColor(self._gradient[2]))
            painter.fillRect(rect, grad)
        else:
            painter.fillRect(rect, QColor("#0b0f14"))

    def _build_static(self, rect):
        """把背景图 / 视频帧与暗色蒙版合成为整窗 pixmap，供静止状态直接贴图。"""
        if rect.isEmpty():
            return QPixmap()
        canvas = QPixmap(rect.size())
        canvas.fill(Qt.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        self._paint_placeholder(painter, canvas.rect())

        # 优先绘制视频帧，其次图片
        source = self._video_frame if not self._video_frame.isNull() else self._pixmap
        if not source.isNull():
            if self._cover.isNull() or self._cover_size != rect.size():
                self._cover = cover_pixmap(source, rect.size())
                self._cover_size = rect.size()
            draw_center_crop(painter, self._cover, canvas.rect(),
                             self._image_opacity)
            painter.fillRect(canvas.rect(),
                             QColor(7, 11, 15, int(BG_VEIL_OPACITY * 255)))
        painter.end()
        return canvas

    def paintEvent(self, event):
        rect = self.rect()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        # 视频播放中：直接绘制视频帧（cover 缩放 + 暗色蒙版）
        if self._video_playing and not self._video_frame.isNull():
            self._paint_placeholder(painter, rect)
            cover = cover_pixmap(self._video_frame, rect.size())
            draw_center_crop(painter, cover, rect, self._image_opacity)
            painter.fillRect(rect, QColor(7, 11, 15, int(BG_VEIL_OPACITY * 255)))
            return

        fading = self._fade_timer.isActive() and self._fade_progress < 1.0
        if not fading:
            key = (rect.size(), self._image_path, self._image_opacity)
            if self._static_cache.isNull() or self._static_key != key:
                self._static_cache = self._build_static(rect)
                self._static_key = key
            if not self._static_cache.isNull():
                painter.drawPixmap(0, 0, self._static_cache)
            return

        # 淡入过程：逐帧绘制新旧图
        self._paint_placeholder(painter, rect)
        progress = self._fade_progress

        # 旧背景淡出
        if not self._old_pixmap.isNull():
            if self._old_cover.isNull() or self._old_cover_size != rect.size():
                self._old_cover = cover_pixmap(self._old_pixmap, rect.size())
                self._old_cover_size = rect.size()
            old_alpha = self._old_opacity * (1.0 - progress)
            if old_alpha > 0.0:
                draw_center_crop(painter, self._old_cover, rect, old_alpha)

        # 新背景淡入
        if not self._pixmap.isNull():
            if self._cover.isNull() or self._cover_size != rect.size():
                self._cover = cover_pixmap(self._pixmap, rect.size())
                self._cover_size = rect.size()
            new_alpha = self._image_opacity * progress
            if new_alpha > 0.0:
                draw_center_crop(painter, self._cover, rect, new_alpha)

        # 暗色蒙版：压暗背景，保证前景文字 / 内容清晰
        if not self._old_pixmap.isNull() or not self._pixmap.isNull():
            painter.fillRect(rect, QColor(7, 11, 15, int(BG_VEIL_OPACITY * 255)))
