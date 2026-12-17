# MPGameStarter · 项目结构说明

> 版本：v0.1.6 · 更新：2026-12-16  
> 语言：Python 3.14 · UI：PyQt5 · 打包：PyInstaller  
> 入口：`GUIMain_v0.1.1.py`

---

## 1. 总体架构

```
┌──────────────────────────────────────────────────────────┐
│  GUIMain_v0.1.1.py （主窗口 + 入口）                      │
│    ├─ Src/BigPicture.py        大屏模式                    │
│    │    └─ Src/Services/GlobalHotkey.py / pygame          │
│    ├─ Src/GUI/BackgroundWidget.py  背景层（图片/视频）       │
│    ├─ Src/GUI/AlbumPage.py     相册页（嵌入主窗口页面栈）   │
│    ├─ Src/GUI/BackgroundPickerPage.py  背景选择页（按游戏过滤截图/录屏）│
│    ├─ Src/GUI/SaveSnapshotDialog.py  存档快照弹窗          │
│    ├─ Src/GUI/QSSStyle.py       全局 QSS 样式（含透明规则）  │
│    ├─ Src/Logger.py             统一日志（按天滚动 + crash） │
│    ├─ Src/Services/ScreenshotService.py                    │
│    │    └─ Src/Services/dxcam_snap_worker.py  独立子进程抓屏│
│    ├─ Src/Services/RecorderService.py                    │
│    │    └─ Src/Services/AudioLoopbackRecorder.py  WASAPI 回环采音│
│    ├─ Src/Services/SaveSnapshotService.py                  │
│    ├─ Src/Services/SteamBackgroundService.py               │
│    ├─ Src/Services/GameProcessMonitor.py  进程/前台统一门禁 │
│    ├─ Src/Services/SystemVolume.py    系统音量（ctypes）    │
│    ├─ Src/FeishuAPI/*          云同步                      │
│    └─ Src/Data/GameDataStore.py   持久化                    │
│         └─ 数据落在 ~/ 下的 JSON 文件                      │
│  SteamApi/*                   旧版 Steam API 封装（遗留）     │
└──────────────────────────────────────────────────────────┘
```

三层职责：

| 层次 | 位置 | 职责 |
| --- | --- | --- |
| UI 层 | `GUIMain_v0.1.1.py`、`Src/GUI/`、`Src/BigPicture.py` | 事件循环、控件交互、视觉样式 |
| 服务层 | `Src/Services/`、`Src/FeishuAPI/`、`SteamApi/` | 截图、录屏、存档、后台下载、云同步、系统音量 |
| 数据层 | `Src/Data/GameDataStore.py`、`Src/Config.py` | JSON 读写、文件路径常量 |

---

## 2. 目录树

```
GameTimeRecordTool_v0.1.6/
├── GUIMain_v0.1.1.py          # 主入口（单文件主窗口 + 子组件）
├── MPGameStarter.spec          # PyInstaller 打包规格（入口已指向 GUIMain_v0.1.1.py）
├── Resources/                  # 图标、按钮图片、音效（打包资源）
├── Notes/                      # 设计/需求/结构文档（本文件所在）
│   ├── notes.txt               # 版本迭代 TODO 清单
│   ├── TechDocs.txt            # 技术笔记
│   └── code.txt
├── Src/                        # ★ 现行主代码树
│   ├── Config.py               # 全局常量（数据路径、主题色、扩展名）
│   ├── Logger.py               # 统一日志（按天滚动 + faulthandler crash）
│   ├── BigPicture.py           # 大屏模式（含手柄管理、电源操作）
│   ├── GUI/
│   │   ├── BackgroundWidget.py  # 主界面与大屏共用的背景层（图片/MP4 淡入淡出 + OpenCV 视频循环）
│   │   ├── AlbumPage.py        # 相册页（嵌入主窗口 QStackedWidget，截图 + 录屏网格）
│   │   ├── BackgroundPickerPage.py  # 背景选择页（按游戏过滤截图/录屏，单击设为背景）
│   │   ├── SaveSnapshotDialog.py # 存档快照管理弹窗
│   │   └── QSSStyle.py         # 全局 QSS 样式（含透明背景统一定义，禁止代码内联透明）
│   ├── Services/
│   │   ├── GlobalHotkey.py     # 全局热键（F11 / F6 / F7 等）
│   │   ├── GameProcessMonitor.py # 登记游戏进程/前台统一门禁（信号驱动，仅变化时发信号）
│   │   ├── ScreenshotService.py# 截屏（优先 dxcam 子进程抓屏，回退 Win+Shift+S / 全屏位图）
│   │   ├── dxcam_snap_worker.py # dxcam 抓屏独立子进程（输出 PPM，主进程零 COM 残留）
│   │   ├── RecorderService.py  # 录屏（mss 采集 + ffmpeg 管道编码 MP4）
│   │   ├── AudioLoopbackRecorder.py # WASAPI loopback 采系统声音（pyaudiowpatch），与视频合并
│   │   ├── SystemVolume.py     # Windows 系统主音量读写（ctypes 直调 Core Audio，无第三方依赖）
│   │   ├── SaveSnapshotService.py # 存档快照（自动 + 手动）
│   │   └── SteamBackgroundService.py # Steam 背景后台下载 + 记录管理（依赖 SteamApi）
│   ├── FeishuAPI/              # 云端时长同步（PyQt5 版本）
│   │   ├── SearchTableAPI.py   # 查询
│   │   ├── AddRecordAPI.py     # 新增
│   │   ├── UpdateTableAPI.py    # 更新
│   │   └── DjangoClient.py     # 共享 HTTP 客户端
│   ├── Data/
│   │   ├── GameDataStore.py    # 纯 Python 持久化层（不依赖 Qt）
│   │   └── SupportedGames.py   # 受支持游戏 exe 清单（新增游戏时校验）
│   └── Tools/
│       ├── FormatTools.py       # 时长秒 → "h:mm" 文本
│       ├── PathTools.py         # 路径/扩展名辅助
│       ├── SoundPlayer.py        # 按钮点击/悬浮音效（全局事件过滤器 + QMediaPlayer）
│       └── TimeRecord.py         # 游戏进程时长累计（psutil）
├── SteamApi/                   # Steam 媒体下载封装（现行依赖，被 SteamBackgroundService 使用）
├── Logs/                       # 运行日志（app_YYYYMMDD.log + crash_YYYYMMDD.log）
├── Test/                       # 零散测试脚本（Joystick.py / VideoPlay.py）
├── build/                      # PyInstaller 中间产物
└── dist/MPGameStarter/         # 打包输出目录
```

> **开发中应修改的只有** `GUIMain_v0.1.1.py`、`Src/`、`Notes/`、`Resources/`、`SteamApi/`。  
> `build/`、`dist/`、`.idea/`、`__pycache__/` 都属于运行时/打包/IDE 产物，不应手动编辑。

---

## 3. 关键模块速览

### 3.1 启动链路

```
python GUIMain_v0.1.1.py
  └─ __main__ → QApplication
       └─ MainWindow.__init__
            ├─ load_data()     → GameDataStore.load_items()  # 读取 ~/.game_manager.json
            ├─ load_playtime() → TimeRecord / playtime.json
            ├─ load_settings() → GameDataStore.load_settings()   # ~/.game_manager_settings.json
            ├─ SteamBackgroundService.load_entries()
            ├─ 构建 UI（Switch 风格卡片架 + 底栏详情 + 页面栈）
            └─ 进入 event loop
```

### 3.2 `GUIMain_v0.1.1.py`（主窗口）

> 约 2000 行的单文件窗口类，同时承载：
> - 顶部工具栏（排序、同步、上传、截图、相册、新闻、存档、启动大屏）
> - 游戏卡片横架（最多 10 张，末尾固定「全部游戏」入口 `AllGamesTile`；点击后通过 `QStackedWidget` 在原窗口内切换为网格页，单击选中、双击启动、右键菜单，返回按钮或 Esc 回到横架）
> - **页面栈**：横架页 / 全部游戏网格页 / 相册页（`AlbumPage` 嵌入，不再是独立弹窗）
> - 详情条（备注、Steam AppID、Steam/本地背景、存档、启动）
> - 托盘 + 全局热键 + 进程监控线程
> - 视频背景生命周期由显式调用管理：最小化/关托盘时 `stop_video()` 释放 `VideoCapture`，还原/恢复时 `apply_game_background()` 重播，**禁止依赖 Qt Show/Hide 事件**

**对外依赖**：
| 符号 | 来源 | 用途 |
| --- | --- | --- |
| `track_playtime` | `Src/Tools/TimeRecord.py` | 启动游戏后在后台线程累计时长 |
| `format_playtime` | `Src/Tools/FormatTools.py` | 卡片时长文本 |
| `GameDataStore` | `Src/Data/GameDataStore.py` | 所有本地 JSON 持久化 |
| `BigPictureWindow` / `GamepadManager` | `Src/BigPicture.py` | 大屏模式 |
| `BackgroundWidget` | `Src/GUI/BackgroundWidget.py` | 主界面背景（图片/OpenCV 视频循环） |
| `AlbumPage` | `Src/GUI/AlbumPage.py` | 相册页（嵌入页面栈） |
| `BackgroundPickerPage` | `Src/GUI/BackgroundPickerPage.py` | 背景选择页（按游戏过滤截图/录屏） |
| `SaveSnapshotDialog` | `Src/GUI/SaveSnapshotDialog.py` | 存档快照管理 |
| `GameProcessMonitor` | `Src/Services/GameProcessMonitor.py` | 登记游戏进程/前台门禁 |
| `SteamBackgroundService` | `Src/Services/SteamBackgroundService.py` | 后台下载 |
| `GlobalHotkey` | `Src/Services/GlobalHotkey.py` | 全局热键 |
| `ScreenRecorder` | `Src/Services/RecorderService.py` | 录屏（F7） |
| `SystemVolume` | `Src/Services/SystemVolume.py` | 系统音量 |
| `SearchTableAPI / AddRecordAPI / UpdateTableAPI` | `Src/FeishuAPI/` | 云端同步 |

### 3.3 `Src/BigPicture.py`（大屏模式）

| 组件 | 职责 |
| --- | --- |
| `_force_foreground` | Windows 下 `SetForegroundWindow` 兜底，解决焦点窃取 |
| `_enable_shutdown_privilege` / `shutdown_windows` / `sleep_windows` | 通过 `ctypes` 调用 `AdjustTokenPrivileges` + `ExitWindowsEx` / `SetSuspendState`，含降级 `shutdown /s` 命令 |
| `GamepadManager` | pygame 摇杆 + pynput 鼠标模拟；兼容 SDL GameController 与原始 joystick 模式，按钮数量边界保护；监听 LB+RB+LT+RT 组合键；30 FPS 轮询；摇杆零位校准 + 0.25 径向死区防漂移；摇杆/十字键转带重复的数字方向 `navigated` 信号（音量弹窗调节用）；大屏隐藏即停用；热插拔自动重连。**手柄输入层仅发送按键信号，业务决策由大屏主控层处理** |
| `GameCard` | 自绘卡片；悬浮/选中双态；子控件 `WA_TransparentForMouseEvents` 保证整张卡片可点 |
| `PowerConfirmDialog` | 大屏风格电源确认框（全屏遮罩 + 居中卡片），危险操作用红色 OK 按钮 |
| `BigPictureWindow` | 全屏无边框置顶窗口；背景复用 `BackgroundWidget`（视频/图片 + 暗色蒙版）；时钟、网格、卡片悬浮高亮、右上角系统音量弹窗（滑条 0-100，鼠标拖动 / 手柄摇杆·十字键 ±5%）、键盘导航（方向键/Enter/Esc）、启动后隐藏大屏让前台给游戏、手柄唤醒回大屏；显示/隐藏时开关手柄鼠标控制；游戏结束时长更新后由 `refresh_playtime()` 就地刷新卡片文字（`playtime_loader` 重新读盘，不重建网格）；**运行状态标识每 3 秒轮询一次，仅进程列表变化时更新 UI**；**关闭游戏优先 `terminate()` 优雅退出，2 秒后仍存活则 `kill()` 强杀** |

### 3.4 `Src/GUI/`

| 模块 | 职责 |
| --- | --- |
| `BackgroundWidget` | 主界面与大屏共用背景层。图片走 `QRunnable` 线程池异步加载 + 淡入淡出；MP4 用 OpenCV `VideoCapture` + **主线程 QTimer** 读帧（禁止子线程，FFmpeg 并发会 C++ 段错误），无音频、循环播放、暗色蒙版压底；提供 `play_video / stop_video / pause_video / resume_video` 显式接口 |
| `AlbumPage` | 相册页（嵌入主窗口 `QStackedWidget`），网格展示截图 + 录屏缩略图，支持选中、打开、删除、打开目录；**进入相册时切回系统默认纯色背景，返回时恢复选中游戏背景** |
| `BackgroundPickerPage` | 背景选择内联页（嵌入页面栈），按当前选中游戏名过滤其截图/录屏文件，网格展示缩略图，单击即设为该游戏背景 |
| `SaveSnapshotDialog` | 存档快照管理弹窗（列表、恢复、删除） |
| `QSSStyle` | 全局 QSS 样式表。**透明背景规则统一定义在此**，代码中禁止 `setStyleSheet("background: transparent;")` 内联，避免覆盖子控件边框/悬浮高亮 |

### 3.5 `Src/Services/`

| 服务 | 入口 | 输出 |
| --- | --- | --- |
| `SteamBackgroundService` | `ensure_entry` / `request` | `fetched` 信号 → UI 更新；媒体落盘 `~/.game_manager_backgrounds/` |
| `GameProcessMonitor` | 启动后主窗口持有 | `running_changed` / `foreground_changed` 信号；F6/F7 门禁 + 切出桌面自动暂停录制 |
| `ScreenshotService` | 全局热键或按钮 | `~ Pictures/MPGameScreenshots/` 下 PNG；优先 dxcam 子进程抓屏，失败回退 |
| `dxcam_snap_worker` | 由 `ScreenshotService` 以 subprocess 启动 | 输出 PPM 到临时路径；子进程退出后 dxcam COM 对象随进程死亡被 OS 回收，主进程零残留 |
| `RecorderService` | 全局热键 F7 | `~ Videos/MPGameRecordings/` 下 MP4；mss 采视频 + ffmpeg 管道编码 |
| `AudioLoopbackRecorder` | `RecorderService` 录制期间并行启动 | WASAPI loopback 采系统声音到 WAV，录制结束由 ffmpeg 与视频合并为最终 MP4 |
| `SaveSnapshotService` | 启动前自动 / 退出后自动 / 手动按钮 | `~ MPGameSaves/snapshots/<game>/` 下 zip 包 |
| `GlobalHotkey` | `QShortcut` + 系统级（pynput / keyboard） | 触发截图、切换大屏 |
| `SystemVolume` | `get()` / `set(0-100)` | 读写 Windows 默认输出设备主音量（ctypes 直调 Core Audio COM，无第三方依赖），供大屏音量弹窗使用 |

### 3.6 `Src/Tools/TimeRecord.py`

独立线程 + `psutil.process_iter` 轮询：
- 检测目标游戏 exe 是否仍在运行（进程名从游戏登记路径提取 exe 文件名，小写不敏感比对）；
- 连续 50 次（约 250 秒）未运行则退出监控；
- 退出时把本次会话时长累加到 `playtime.json`；
- 调用方传入 `refresh_table` 回调刷新主界面，`on_exit` 回调用于自动存档。

### 3.7 `Src/Data/GameDataStore.py`

纯 Python 类，不依赖 Qt，便于后续单元测试：
- `save_items / load_items`：登记列表（含 `id`、`name`、`path`、`desc`）；
- `save_settings / load_settings`：背景路径 + 不透明度；
- Steam AppID 映射、Steam 背景条目、时长 JSON 也集中在这里，避免 `Config.py` 之外出现散落的 `open()`。

---

## 4. 数据文件位置

全部放在用户主目录（`~`），**避免打包/移动后数据丢失**：

| 文件 | 内容 | 写入者 |
| --- | --- | --- |
| `~/.game_manager.json` | 游戏登记列表（数组） | `GameDataStore.save_items` |
| `~/.game_manager_playtime.json` | `{ "game.exe": 秒数 }` | `TimeRecord` |
| `~/.game_manager_settings.json` | `{ background_path, opacity }` | `GameDataStore.save_settings` |
| `~/.game_manager_steam_appids.json` | Steam AppID / 背景条目 | `GameDataStore.save_steam_entries` |
| `~/.game_manager_backgrounds/` | Steam 下载的 mp4 / jpg | `SteamBackgroundService` |
| `~Pictures/MPGameScreenshots/` | 截图 | `ScreenshotService` |
| `~Videos/MPGameRecordings/` | 录屏 MP4 | `RecorderService` |
| `~MPGameSaves/snapshots/<game>/` | 存档 zip | `SaveSnapshotService` |

---

## 5. 主题与视觉约定

- 主色调 `ACCENT = "#22d3ee"`（霓虹青），深色渐变底 `#0b0f14 → #0a141c → #071018`；
- `BackgroundWidget` 统一负责「图片淡入淡出 / MP4 循环 + 暗色蒙版」；主界面和大屏共享，避免两套背景行为不一致；
- 自绘光标（`big_picture_cursor`）在大屏使用，深色实心 + 青色描边；
- **透明背景样式统一在 `QSSStyle.py` 定义**，禁止代码内联 `setStyleSheet("background: transparent;")`，防止覆盖子控件边框/悬浮高亮；
- 上层容器（`QStackedWidget` / `QScrollArea` / `QWidget`）默认不透明会遮挡视频背景，需按 QSS 规则统一设置透明属性。

---

## 6. 打包与发布

```bash
pyinstaller MPGameStarter.spec
# 输出：dist/MPGameStarter/
# 入口脚本：GUIMain_v0.1.1.py
```

**注意**：录屏优先调用系统 `ffmpeg`（需在 PATH），缺失时使用 `imageio-ffmpeg` 自带的二进制；两者都没有会提示安装。

`resource_path()`（`Src/Config.py`）负责在打包模式下走 `sys._MEIPASS`，否则回退到项目根的 `Resources/`。

---

## 7. 打包产物说明（请勿误删 / 误改）

| 路径 | 说明 |
| --- | --- |
| `build/`、`dist/` | PyInstaller 运行时展开产物，每次打包会覆盖 |
| `.idea/` | JetBrains IDE 配置 |
| `__pycache__/` | Python 解释器字节码缓存，自动重建 |

> 注：`SteamApi/` 是**现行依赖**（被 `SteamBackgroundService.py` 引用），不是遗留产物。

---

## 8. 新增模块放置规则

- **需要 UI 的窗口 / 弹窗 / 页面** → `Src/GUI/`；入口文件 `GUIMain_v0.1.1.py` 里只实例化它们；
- **后台服务（截图、录屏、下载、同步、全局热键、系统音量）** → `Src/Services/`；对外暴露信号，UI 层只连信号；
- **纯数据读写** → 要么并入 `GameDataStore`，要么新建 `Src/Data/<Name>Store.py`；**禁止**在 UI 代码里直接 `open()` JSON；
- **小工具 / 算法函数** → `Src/Tools/`；
- **云 / 第三方 API 封装** → `Src/FeishuAPI/`；**禁止**在 UI 层直接 `requests.post(...)`；
- **全局常量（路径、颜色、默认值）** → 必须进 `Src/Config.py`；

**保持主窗口单文件的边界**：`GUIMain_v0.1.1.py` 目前约 2000 行；新增功能如果超过 300 行、且包含独立业务（例如新的下载器、新的弹窗/页面），应先抽文件再写逻辑。
