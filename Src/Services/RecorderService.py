# -*- coding: utf-8 -*-
"""录屏服务：dxcam (DXGI Desktop Duplication) 抓屏 + WASAPI loopback 录系统声音 → ffmpeg 编码合并。

架构（解决全屏独占游戏黑屏问题）：
  1. dxcam 子线程通过 DXGI Desktop Duplication 抓帧（GPU 直接拿帧，绕开 GDI 桌面 DC）
     → 原始 RGB24 字节流喂给 ffmpeg stdin → 编码为临时纯视频 mp4
  2. AudioLoopbackRecorder 录系统声音 → 临时 WAV（独立线程，与抓屏并行）
  3. 停止后 → ffmpeg merge（视频 copy + 音频 aac）→ 最终 mp4

设计约束：
  - dxcam camera 的 create / start / get_latest_frame / stop 全部在子线程内完成，
    不跨线程共享，避免 DXGI 接口的线程安全问题
  - 不录麦克风，只录系统声音
  - ffmpeg 仅做编码与合并（不再负责抓屏）
  - 优先使用项目内置 Resources/ffmpeg，其次 PATH，最后 imageio-ffmpeg
"""

import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime

from PyQt5.QtCore import QObject, pyqtSignal

from Src.Config import RECORDING_CRF, RECORDING_DIR, RECORDING_FPS
from Src.Services.AudioLoopbackRecorder import AudioLoopbackRecorder

logger = logging.getLogger(__name__)

# 打包后无控制台窗口，避免 ffmpeg 子进程弹出黑框
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".avi")

# 项目内置 ffmpeg 的相对路径（相对 Resources/）
_FFMPEG_BIN_REL = os.path.join(
    "ffmpeg-9.0.2-essentials_build", "ffmpeg-9.0.2-essentials_build", "bin", "ffmpeg.exe")


def _resource_dir():
    """返回 Resources 目录（兼容打包模式）。"""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, "Resources")


def find_ffmpeg():
    """返回可用的 ffmpeg 路径：项目内置 → PATH → imageio-ffmpeg。"""
    bundled = os.path.join(_resource_dir(), _FFMPEG_BIN_REL)
    if os.path.isfile(bundled):
        return bundled
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return ""


def ensure_recording_dir():
    os.makedirs(RECORDING_DIR, exist_ok=True)
    return RECORDING_DIR


def list_recordings():
    ensure_recording_dir()
    paths = []
    try:
        for name in os.listdir(RECORDING_DIR):
            if name.lower().endswith(VIDEO_EXTS):
                paths.append(os.path.join(RECORDING_DIR, name))
    except OSError:
        return []
    paths.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return paths


def _unique_path():
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    path = os.path.join(RECORDING_DIR, f"Recording_{stamp}.mp4")
    index = 1
    while os.path.exists(path):
        path = os.path.join(RECORDING_DIR, f"Recording_{stamp}_{index}.mp4")
        index += 1
    return path


# ---------------------------------------------------------------------------
# dxcam 抓屏子线程
# ---------------------------------------------------------------------------
class _DxcamCaptureThread(threading.Thread):
    """dxcam 抓屏线程：创建 camera、start 抓帧、把 RGB24 字节流写入 ffmpeg stdin。

    全部 dxcam 操作都在本线程内完成（create/start/get_latest_frame/stop），
    不跨线程共享 camera 对象，避免 DXGI 接口的线程安全问题。
    暂停时只停止喂帧，camera 保持存活，恢复后继续喂帧。
    """

    def __init__(self, frame_size, fps, stdin_fd, stop_event, ready_event,
                 pause_event=None):
        """
        Args:
            frame_size: (W, H) 物理像素尺寸，与 ffmpeg rawvideo -video_size 一致
            fps: 目标帧率
            stdin_fd: ffmpeg 进程的 stdin 管道（PIPE）
            stop_event: threading.Event，set 后退出循环
            ready_event: threading.Event，camera 成功启动后 set，通知主线程可以开始
            pause_event: threading.Event，set 后暂停喂帧（不写 stdin）
        """
        super().__init__(daemon=True)
        self._w, self._h = frame_size
        self._fps = fps
        self._stdin = stdin_fd
        self._stop_event = stop_event
        self._ready_event = ready_event
        self._pause_event = pause_event
        self.error = ""

    def run(self):
        try:
            import dxcam
        except ImportError:
            self.error = ("dxcam 未安装。请先执行 `pip install dxcam`，"
                          "再重新启动录屏。")
            self._ready_event.set()
            return

        try:
            camera = dxcam.create(output_color="RGB")
        except Exception as e:
            self.error = f"dxcam 初始化失败：{e}"
            self._ready_event.set()
            return

        if camera is None:
            self.error = "dxcam 无法创建抓屏设备（显卡不支持 DXGI Desktop Duplication）。"
            self._ready_event.set()
            return

        try:
            camera.start(target_fps=self._fps, video_mode=True)
        except Exception as e:
            self.error = f"dxcam 启动抓帧失败：{e}"
            self._ready_event.set()
            return

        # 通知主线程 camera 已就绪，可以开始喂帧
        self._ready_event.set()

        try:
            while not self._stop_event.is_set():
                # 暂停期间：不抓帧、不写管道，避免空帧污染视频时间线
                if self._pause_event is not None and self._pause_event.is_set():
                    time.sleep(0.02)
                    continue
                frame = camera.get_latest_frame()
                if frame is None:
                    # 没有新帧（桌面无变化），短暂休眠避免空转
                    time.sleep(0.005)
                    continue
                # frame shape: (H, W, 3) uint8 RGB
                try:
                    self._stdin.write(frame.tobytes())
                    self._stdin.flush()
                except (BrokenPipeError, OSError, ValueError):
                    # ffmpeg 管道已关闭（stop 时主动关闭）→ 正常退出
                    break
        finally:
            try:
                camera.stop()
            except Exception:
                pass
            try:
                camera.release()
            except Exception:
                pass
            try:
                del camera
            except Exception:
                pass


# ---------------------------------------------------------------------------
# 对外录制器
# ---------------------------------------------------------------------------
class ScreenRecorder(QObject):
    """整屏录制器（带系统声音）；start / stop 可在 UI 线程直接调用。

    信号契约（与主窗口绑定，零改动）：
      started(str)        → 输出文件路径
      stopped(str, float) → 输出文件路径、时长（秒）
      failed(str)         → 错误信息
    """

    started = pyqtSignal(str)
    stopped = pyqtSignal(str, float)
    failed = pyqtSignal(str)
    paused_changed = pyqtSignal(bool)      # 录制期间暂停状态变化

    def __init__(self, fps=RECORDING_FPS, crf=RECORDING_CRF, parent=None):
        super().__init__(parent)
        self._fps = max(1, int(fps))
        self._crf = crf
        self._recording = False
        self._ffmpeg = ""
        self._proc = None               # ffmpeg 视频编码进程（rawvideo stdin → temp mp4）
        self._audio_recorder = None      # AudioLoopbackRecorder
        self._capture_thread = None       # _DxcamCaptureThread
        self._capture_stop_event = None
        self._capture_ready_event = None
        self._capture_pause_event = None  # 暂停喂帧
        self._paused = False
        self._paused_total = 0.0          # 暂停累计时长（秒），用于修正最终时长
        self._pause_started_ts = 0.0
        self._path = ""                 # 最终输出 mp4
        self._temp_video = ""           # 临时纯视频 mp4
        self._temp_audio = ""           # 临时系统声音 wav
        self._start_ts = 0.0

    @property
    def is_recording(self):
        return self._recording

    @property
    def is_paused(self):
        return self._paused

    # ------------------------------------------------------------ 公共 API
    def start(self):
        """开始录制（视频 + 系统声音）；成功返回 True。"""
        if self._recording:
            return False

        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            self.failed.emit(
                "未找到 ffmpeg。请确认 Resources/ffmpeg 已就位，"
                "或安装 ffmpeg 并加入 PATH。")
            return False
        self._ffmpeg = ffmpeg

        # 探测 dxcam 物理分辨率（在主线程创建一次性 probe camera 读取尺寸）
        try:
            import dxcam
            probe = dxcam.create(output_color="RGB")
            if probe is None:
                self.failed.emit(
                    "dxcam 无法创建抓屏设备。请确认显卡支持 DXGI Desktop Duplication"
                    "（Win8+ 且支持 WDDM 驱动）。")
                return False
            frame_w, frame_h = probe.width, probe.height
            del probe
        except ImportError:
            self.failed.emit(
                "dxcam 未安装。请先执行 `pip install dxcam`，再按 F7 录屏。")
            return False
        except Exception as e:
            self.failed.emit(f"dxcam 初始化失败：{e}")
            return False

        ensure_recording_dir()
        self._path = _unique_path()
        prefix = os.path.splitext(os.path.basename(self._path))[0]
        out_dir = os.path.dirname(self._path)
        self._temp_video = os.path.join(out_dir, f"._{prefix}_video.mp4")
        self._temp_audio = os.path.join(out_dir, f"._{prefix}_audio.wav")

        # 启动 ffmpeg 编码进程：从 stdin 读 rawvideo → 编码为临时 mp4
        video_cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-pixel_format", "rgb24",
            "-video_size", f"{frame_w}x{frame_h}",
            "-framerate", str(self._fps),
            "-i", "-",
            "-an",
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v", "libx264", "-preset", "ultrafast",
            "-crf", str(self._crf), "-pix_fmt", "yuv420p",
            self._temp_video,
        ]
        try:
            self._proc = subprocess.Popen(
                video_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
        except Exception as e:
            self.failed.emit(f"录屏启动失败：{e}")
            self._cleanup_temps()
            return False

        # 启动 dxcam 抓屏线程
        self._capture_stop_event = threading.Event()
        self._capture_ready_event = threading.Event()
        self._capture_pause_event = threading.Event()
        self._paused = False
        self._paused_total = 0.0
        self._capture_thread = _DxcamCaptureThread(
            frame_size=(frame_w, frame_h),
            fps=self._fps,
            stdin_fd=self._proc.stdin,
            stop_event=self._capture_stop_event,
            ready_event=self._capture_ready_event,
            pause_event=self._capture_pause_event,
        )
        self._capture_thread.start()

        # 等 camera 就绪（最多 3 秒），超时则视为启动失败
        if not self._capture_ready_event.wait(timeout=3.0):
            self._capture_stop_event.set()
            self._capture_thread.join(timeout=2.0)
            self._kill_ffmpeg()
            self._cleanup_temps()
            self.failed.emit("dxcam 启动超时（3 秒）。")
            return False

        if self._capture_thread.error:
            # camera 创建失败 / dxcam 未安装 → 透传错误
            self._capture_stop_event.set()
            self._capture_thread.join(timeout=2.0)
            self._kill_ffmpeg()
            self._cleanup_temps()
            self.failed.emit(self._capture_thread.error)
            return False

        # 启动系统声音录制（WASAPI loopback → WAV）
        self._audio_recorder = None
        try:
            self._audio_recorder = AudioLoopbackRecorder(self._temp_audio)
            self._audio_recorder.start()
        except Exception as e:
            logger.warning("系统声音录制启动失败，降级为纯视频：%s", e)
            self._audio_recorder = None

        self._recording = True
        self._start_ts = time.monotonic()
        self.started.emit(self._path)
        return True

    # ------------------------------------------------------------ 暂停 / 恢复
    def pause(self):
        """暂停录制：停止喂帧 + 冻结音频时间线。已暂停则忽略。"""
        if not self._recording or self._paused:
            return
        self._paused = True
        self._pause_started_ts = time.monotonic()
        if self._capture_pause_event is not None:
            self._capture_pause_event.set()
        if self._audio_recorder is not None:
            try:
                self._audio_recorder.pause()
            except Exception:
                pass
        self.paused_changed.emit(True)

    def resume(self):
        """恢复录制：继续喂帧 + 平移音频时间线。未暂停则忽略。"""
        if not self._recording or not self._paused:
            return
        paused_dur = time.monotonic() - self._pause_started_ts
        self._paused_total += paused_dur
        self._paused = False
        if self._capture_pause_event is not None:
            self._capture_pause_event.clear()
        if self._audio_recorder is not None:
            try:
                self._audio_recorder.resume()
            except Exception:
                pass
        self.paused_changed.emit(False)

    def stop(self, wait=10.0):
        """停止录制：先停 dxcam 抓屏线程 → 关闭 ffmpeg stdin → 等 ffmpeg 封盘 → 停声音 → 合并。"""
        if not self._recording:
            return ""
        self._recording = False

        # 1. 通知 dxcam 抓屏线程退出，并等待其结束（让它自然写完最后几帧）
        if self._capture_stop_event is not None:
            self._capture_stop_event.set()
        if self._capture_thread is not None:
            self._capture_thread.join(timeout=wait)
            self._capture_thread = None

        # 2. 关闭 ffmpeg stdin → ffmpeg 收到 EOF 后自动结束编码并封盘
        proc = self._proc
        if proc is not None:
            try:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=wait)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:
                    pass
            self._proc = None

        # 3. 停止系统声音录制（同步等 WAV 落盘）
        if self._audio_recorder is not None:
            try:
                self._audio_recorder.stop()
            except Exception as e:
                logger.warning("系统声音停止异常：%s", e)
            self._audio_recorder = None

        duration = max(0.0, time.monotonic() - self._start_ts - self._paused_total)

        # 4. 合并视频 + 音频
        has_audio = (os.path.isfile(self._temp_audio)
                     and os.path.getsize(self._temp_audio) > 0)
        if not has_audio:
            self._finalize_video_only(duration)
            return self._path

        merge_cmd = [
            self._ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-i", self._temp_video, "-i", self._temp_audio,
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest",
            "-movflags", "+faststart",
            self._path,
        ]
        try:
            ret = subprocess.run(
                merge_cmd, capture_output=True, timeout=120,
                stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
            if ret.returncode == 0 and os.path.isfile(self._path):
                self._cleanup_temps()
                self.stopped.emit(self._path, duration)
            else:
                detail = ret.stderr.decode("utf-8", "ignore").strip()[-300:]
                logger.warning("合并失败，降级为纯视频：%s", detail)
                self._finalize_video_only(duration)
        except Exception as e:
            logger.warning("合并异常，降级为纯视频：%s", e)
            self._finalize_video_only(duration)

        return self._path

    # ------------------------------------------------------------ 内部
    def _kill_ffmpeg(self):
        if self._proc is not None:
            try:
                if self._proc.stdin and not self._proc.stdin.closed:
                    self._proc.stdin.close()
            except Exception:
                pass
            try:
                self._proc.kill()
                self._proc.wait(timeout=3)
            except Exception:
                pass
            self._proc = None

    def _finalize_video_only(self, duration):
        """音频不可用 / 合并失败时，直接用临时视频作为输出。"""
        if self._temp_video and os.path.isfile(self._temp_video):
            try:
                shutil.move(self._temp_video, self._path)
            except Exception as e:
                logger.warning("移动视频失败：%s", e)
        self._cleanup_temps()
        if os.path.isfile(self._path):
            self.stopped.emit(self._path, duration)
        else:
            self.failed.emit("录屏文件未生成")

    def _cleanup_temps(self):
        for f in (self._temp_video, self._temp_audio):
            if f and os.path.isfile(f):
                try:
                    os.remove(f)
                except Exception:
                    pass
        self._temp_video = ""
        self._temp_audio = ""
