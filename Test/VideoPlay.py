import sys
from PyQt5.QtCore import QUrl, Qt
from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QSlider, QLabel, QFileDialog
)
from PyQt5.QtMultimedia import QMediaPlayer, QMediaContent
from PyQt5.QtMultimediaWidgets import QVideoWidget


class VideoPlayer(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PyQt5 视频播放器")
        self.resize(900, 600)

        # --- 播放器 & 视频输出 ---
        self.player = QMediaPlayer(None, QMediaPlayer.VideoSurface)
        self.video_widget = QVideoWidget()
        self.player.setVideoOutput(self.video_widget)

        # --- 控制控件 ---
        self.btn_open = QPushButton("打开")
        self.btn_play = QPushButton("播放")
        self.btn_play.setEnabled(False)

        self.slider_progress = QSlider(Qt.Horizontal)
        self.slider_progress.setRange(0, 0)

        self.slider_volume = QSlider(Qt.Horizontal)
        self.slider_volume.setRange(0, 100)
        self.slider_volume.setValue(80)
        self.slider_volume.setFixedWidth(100)
        self.player.setVolume(80)

        self.label_time = QLabel("00:00 / 00:00")

        # --- 布局 ---
        bottom = QHBoxLayout()
        bottom.addWidget(self.btn_open)
        bottom.addWidget(self.btn_play)
        bottom.addWidget(self.slider_progress, 1)   # 进度条占满剩余空间
        bottom.addWidget(self.label_time)
        bottom.addWidget(QLabel("音量"))
        bottom.addWidget(self.slider_volume)

        layout = QVBoxLayout(self)
        layout.addWidget(self.video_widget, 1)
        layout.addLayout(bottom)

        # --- 信号连接 ---
        self.btn_open.clicked.connect(self.open_file)
        self.btn_play.clicked.connect(self.toggle_play)
        self.slider_progress.sliderMoved.connect(self.player.setPosition)
        self.slider_volume.valueChanged.connect(self.player.setVolume)

        self.player.positionChanged.connect(self.on_position_changed)
        self.player.durationChanged.connect(self.on_duration_changed)
        self.player.stateChanged.connect(self.on_state_changed)
        self.player.error.connect(self.on_error)

        self._is_dragging = False
        self.slider_progress.sliderPressed.connect(lambda: setattr(self, "_is_dragging", True))
        self.slider_progress.sliderReleased.connect(self.on_slider_released)

    # ---------- 槽函数 ----------
    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择视频", "",
            "视频文件 (*.mp4 *.avi *.mkv *.mov *.wmv *.flv);;所有文件 (*)"
        )
        if path:
            self.player.setMedia(QMediaContent(QUrl.fromLocalFile(path)))
            self.btn_play.setEnabled(True)
            self.player.play()

    def toggle_play(self):
        if self.player.state() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def on_position_changed(self, pos):
        if not self._is_dragging:
            self.slider_progress.setValue(pos)
        self.update_time_label(pos, self.player.duration())

    def on_duration_changed(self, dur):
        self.slider_progress.setRange(0, dur)
        self.update_time_label(self.player.position(), dur)

    def on_slider_released(self):
        self._is_dragging = False
        self.player.setPosition(self.slider_progress.value())

    def on_state_changed(self, state):
        if state == QMediaPlayer.PlayingState:
            self.btn_play.setText("暂停")
        else:
            self.btn_play.setText("播放")

    def on_error(self, *_):
        self.label_time.setText("播放出错：" + self.player.errorString())

    @staticmethod
    def fmt(ms):
        s = max(ms, 0) // 1000
        return f"{s // 60:02d}:{s % 60:02d}"

    def update_time_label(self, pos, dur):
        self.label_time.setText(f"{self.fmt(pos)} / {self.fmt(dur)}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    w = VideoPlayer()
    w.show()
    sys.exit(app.exec_())