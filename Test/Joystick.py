import sys
import pygame
from pynput.mouse import Button, Controller
from PyQt5.QtWidgets import QApplication, QWidget, QLabel, QVBoxLayout
from PyQt5.QtCore import QTimer, Qt

class GamepadMouseController(QWidget):
    def __init__(self):
        super().__init__()
        self.mouse = Controller()
        self.speed_factor = 15  # 摇杆灵敏度，可根据需要调整

        # 初始化 pygame 和手柄
        pygame.init()
        pygame.joystick.init()
        if pygame.joystick.get_count() == 0:
            raise RuntimeError("未检测到手柄，请连接后重试。")
        self.joystick = pygame.joystick.Joystick(0)
        self.joystick.init()

        self.prev_a_state = False  # 用于检测按钮的"按下"瞬间

        self._setup_ui()

        # 创建定时器，约 60 FPS 轮询手柄
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll_joystick)
        self.timer.start(16)

    def _setup_ui(self):
        self.setWindowTitle("手柄控制鼠标 (PyQt + pygame + pynput)")
        layout = QVBoxLayout()
        self.label = QLabel("左摇杆移动光标，A 键左键点击")
        self.label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.label)
        self.setLayout(layout)
        self.resize(300, 120)

    def _poll_joystick(self):
        pygame.event.pump()

        # --- 读取左摇杆轴值 ---
        axis_x = self.joystick.get_axis(0)
        axis_y = self.joystick.get_axis(1)

        # 应用死区（Dead Zone），防止摇杆漂移
        dead_zone = 0.15
        if abs(axis_x) < dead_zone:
            axis_x = 0.0
        if abs(axis_y) < dead_zone:
            axis_y = 0.0

        # --- 移动光标 ---
        if axis_x != 0.0 or axis_y != 0.0:
            dx = int(axis_x * self.speed_factor)
            dy = int(axis_y * self.speed_factor)
            self.mouse.move(dx, dy)

        # --- 处理 A 键点击（按钮索引 0）---
        current_a_state = self.joystick.get_button(0) == 1
        if current_a_state and not self.prev_a_state:  # 检测上升沿（按下瞬间）
            self.mouse.click(Button.left, 1)
        self.prev_a_state = current_a_state

    def closeEvent(self, event):
        self.timer.stop()
        pygame.quit()
        event.accept()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = GamepadMouseController()
    window.show()
    sys.exit(app.exec_())