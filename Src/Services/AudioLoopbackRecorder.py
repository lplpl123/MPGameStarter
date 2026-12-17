# -*- coding: utf-8 -*-
"""系统声音录制 — 基于 pyaudiowpatch 的 WASAPI loopback

移植自 RecordScreen_v0.1.1 项目：
  1. 取 WASAPI 默认扬声器
  2. 在 get_loopback_device_info_generator() 里找同名的 [Loopback] 设备
  3. 以 paInt16 打开输入流采集到 WAV

注意：WASAPI loopback 在无声音播放时不会送数据（阻塞 read 会永久卡住），
也不支持回调模式，因此用 get_read_available() 轮询 + 按真实时长补静音。

录制完成后由 RecorderService 用 ffmpeg 把 WAV 与视频合并成最终 mp4。
"""

import os
import platform
import threading
import time
import wave

import pyaudiowpatch as pyaudio

IS_WINDOWS = platform.system() == "Windows"


def find_loopback_device():
    """返回默认扬声器对应的 WASAPI loopback 设备信息

    返回 dict: {"index", "name", "rate", "channels"}
    找不到抛 RuntimeError
    """
    pa = pyaudio.PyAudio()
    try:
        wasapi_info = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        default_speakers = pa.get_device_info_by_index(
            wasapi_info["defaultOutputDevice"]
        )
        if not default_speakers["isLoopbackDevice"]:
            for loopback in pa.get_loopback_device_info_generator():
                if default_speakers["name"] in loopback["name"]:
                    default_speakers = loopback
                    break
            else:
                raise RuntimeError("未找到默认扬声器的 WASAPI 环回设备")
        return {
            "index": int(default_speakers["index"]),
            "name": default_speakers["name"],
            "rate": int(default_speakers["defaultSampleRate"]),
            "channels": int(default_speakers["maxInputChannels"]) or 2,
        }
    finally:
        pa.terminate()


class AudioLoopbackRecorder:
    """把默认扬声器的 loopback 音频直接录成 WAV 文件"""

    def __init__(self, wav_path, sample_rate=48000, channels=2, chunk_frames=1024):
        self._wav_path = wav_path
        self._chunk_frames = chunk_frames
        self._thread = None
        self._stream = None
        self._stop_event = threading.Event()
        # 暂停标志：置位后 _record_loop 停止补静音，冻结时间线
        self._paused_event = threading.Event()
        # 暂停累计时长（秒），用于恢复时把 t0 平移
        self._paused_accum = 0.0
        self._t0 = 0.0
        self._pause_started = 0.0

        self.sample_rate = sample_rate
        self.channels = channels

        self._total_frames = 0
        self._error = None

    @property
    def total_frames(self):
        return self._total_frames

    @property
    def error(self):
        return self._error

    @property
    def paused(self):
        return self._paused_event.is_set()

    # --------------------------------------------------------
    def start(self):
        """启动后台线程录音，立即返回。设备不可用会在这里抛 RuntimeError"""
        if not IS_WINDOWS:
            raise RuntimeError("AudioLoopbackRecorder 仅支持 Windows")
        # 同步预检：找不到环回设备直接抛，让上层降级为纯视频
        self._device = find_loopback_device()
        self._stop_event.clear()
        self._paused_event.clear()
        self._paused_accum = 0.0
        self._stream = None
        self._t0 = time.time()      # 以调用 start() 的时刻计时，弥补设备打开耗时
        self._pause_started = 0.0
        self._thread = threading.Thread(target=self._record_loop, daemon=True)
        self._thread.start()

    def stop(self):
        """通知停止，等线程写完 WAV 后返回

        ★ 禁止从外部线程调 stream.stop_stream()：
        pyaudio/WASAPI native 层非线程安全，跨线程操作 stream 会段错误闪退。
        _record_loop 用 get_read_available() 轮询（非阻塞 read），
        设 _stop_event 后循环最多 20ms 内自行退出，无需外部干预。
        """
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=8)
            self._thread = None

    def pause(self):
        """暂停录音：冻结 t0 时间线，暂停期间补静音停止累计。"""
        if self._paused_event.is_set():
            return
        self._pause_started = time.time()
        self._paused_event.set()

    def resume(self):
        """恢复录音：把 t0 向后平移暂停时长，保持后续补静音节奏正确。"""
        if not self._paused_event.is_set():
            return
        paused_dur = time.time() - getattr(self, "_pause_started", time.time())
        if self._t0:
            self._t0 += paused_dur
        self._paused_event.clear()

    # -------------------------------------------------------- 核心
    def _record_loop(self):
        """非阻塞轮询采集 + 按真实时长补静音

        没有声音播放时 loopback 不会送数据（阻塞 read 会卡死），
        因此改为 get_read_available() 轮询，并按已过时间补齐静音，
        保证 WAV 时长与视频一致、音画同步。
        """
        pa = None
        stream = None
        frames = []
        try:
            dev = self._device
            rate = dev["rate"]
            channels = dev["channels"]
            frame_bytes = 2 * channels

            pa = pyaudio.PyAudio()
            stream = pa.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=rate,
                frames_per_buffer=self._chunk_frames,
                input=True,
                input_device_index=dev["index"],
            )
            self._stream = stream
            stream.start_stream()

            buf = bytearray()
            t0 = getattr(self, "_t0", None) or time.time()

            def _pad_to_now():
                target = int((time.time() - t0) * rate) * frame_bytes
                if target > len(buf):
                    buf.extend(b"\x00" * (target - len(buf)))

            while not self._stop_event.is_set():
                # 暂停期间不采集、不补静音，冻结时间线
                if self._paused_event.is_set():
                    time.sleep(0.02)
                    continue
                avail = stream.get_read_available()
                if avail > 0:
                    try:
                        buf.extend(stream.read(avail, exception_on_overflow=False))
                    except Exception:
                        break
                else:
                    time.sleep(0.02)
                _pad_to_now()

            _pad_to_now()
            frames = [bytes(buf)]
            self._total_frames = len(buf) // max(frame_bytes, 1)
        except Exception as e:
            self._error = e
        finally:
            self._stream = None
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass

        # 落盘（放在 finally 之后，保证正常停止时一定写文件）
        try:
            data = b"".join(frames)
            if not data:
                return
            channels = self._device["channels"]
            os.makedirs(os.path.dirname(self._wav_path) or ".", exist_ok=True)
            with wave.open(self._wav_path, "wb") as wf:
                wf.setnchannels(channels)
                wf.setsampwidth(2)          # paInt16 = 2 字节
                wf.setframerate(self._device["rate"])
                wf.writeframes(data)
        except Exception as e:
            self._error = e
        finally:
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:
                    pass
