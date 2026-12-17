
ACCENT = "#22d3ee"

STYLE_SHEET = f"""
QMainWindow, QDialog {{
    background-color: #0b0f14;
}}

QWidget {{
    color: #d7e2ea;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}}

QLabel {{
    color: #d7e2ea;
}}
QLabel#mutedLabel {{
    color: #5f7080;
    font-size: 12px;
}}
QLabel#clockLabel {{
    color: #5f7080;
    font-size: 15px;
    font-family: "Consolas", "Microsoft YaHei UI", monospace;
    letter-spacing: 1px;
}}
/* 顶栏图标按钮的悬浮说明浮层 */
QLabel#hoverHint {{
    background-color: rgba(8, 47, 73, 0.96);
    border: 1px solid rgba(34, 211, 238, 0.75);
    border-radius: 6px;
    color: #cffafe;
    font-size: 12px;
    padding: 3px 10px;
}}

/* ★ 自绘标题栏（替代 Windows 原生边框） */
QWidget#titleBar {{
    background-color: rgba(9, 13, 18, 0.96);
    border-bottom: 1px solid #16202a;
}}
QLabel#windowTitle {{
    color: #8fa3b5;
    font-size: 12px;
    letter-spacing: 1px;
}}
QPushButton#winMinBtn,
QPushButton#winMaxBtn {{
    background: transparent;
    border: none;
    border-radius: 4px;
    color: #9fb0c0;
    font-size: 14px;
}}
QPushButton#winMinBtn:hover,
QPushButton#winMaxBtn:hover {{
    background-color: rgba(255, 255, 255, 0.10);
    color: #e6f1f8;
}}
QPushButton#winMinBtn:pressed,
QPushButton#winMaxBtn:pressed {{
    background-color: rgba(255, 255, 255, 0.18);
}}
QPushButton#winCloseBtn {{
    background: transparent;
    border: none;
    border-radius: 4px;
    color: #9fb0c0;
    font-size: 13px;
}}
QPushButton#winCloseBtn:hover {{
    background-color: #e81123;
    color: #ffffff;
}}
QPushButton#winCloseBtn:pressed {{
    background-color: #b30d1a;
    color: #ffffff;
}}

/* ★ [新增] Switch 风格横向游戏架 */
QStackedWidget, QWidget#allGamesPage, QWidget#albumPage {{
    background: transparent;
}}
QScrollArea#shelfScroll, QScrollArea#allGamesScroll {{
    background: transparent;
    border: none;
}}
QWidget#shelfContent, QWidget#allGamesContainer {{
    background: transparent;
}}
QFrame#gameTile {{
    background-color: rgba(15, 22, 30, 188);
    border: 2px solid #1f2a35;
    border-radius: 18px;
}}
QFrame#gameTile[hover="true"] {{
    background-color: rgba(20, 40, 51, 212);
    border: 2px solid rgba(34, 211, 238, 0.72);
}}
QFrame#gameTile[selected="true"] {{
    background-color: rgba(18, 46, 54, 232);
    border: 2px solid {ACCENT};
}}
QLabel#tileName {{
    color: #eaf2f8;
    font-size: 13px;
    font-weight: 600;
}}
QLabel#tileTime {{
    color: {ACCENT};
    font-size: 12px;
    font-weight: 600;
}}
QFrame#gameTile[missing="true"] QLabel#tileName {{
    color: #7a8896;
}}
QFrame#gameTile[missing="true"] QLabel#tileTime {{
    color: #6b7b8c;
}}
QLabel#shelfEmpty {{
    color: #5f7080;
    font-size: 16px;
}}

/* ★ [新增] 选中游戏详情条 */
QFrame#detailBar {{
    background-color: rgba(15, 22, 30, 178);
    border: 1px solid #1f2a35;
    border-radius: 12px;
}}
QLabel#detailName {{
    color: #f0f6fc;
    font-size: 20px;
    font-weight: 700;
}}
QLabel#detailPath {{
    color: #5f7080;
    font-size: 12px;
}}
QLabel#detailTime {{
    color: {ACCENT};
    font-size: 15px;
    font-weight: 600;
}}
QFrame#accentLine {{
    border: none;
    background-color: qlineargradient(spread:pad, x1:0, y1:0, x2:1, y2:0,
        stop:0 {ACCENT}, stop:0.35 #0e7490, stop:1 rgba(34, 211, 238, 0));
}}

QPushButton {{
    background-color: #121820;
    color: #c6d4e0;
    border: 1px solid #26313d;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 500;
}}
QPushButton:hover {{
    background-color: #17202b;
    border-color: {ACCENT};
    color: #eaf9ff;
}}
QPushButton:pressed {{
    background-color: #0d1319;
}}
QPushButton:disabled {{
    color: #4a5866;
    border-color: #1c252f;
}}
QPushButton#primaryBtn {{
    background-color: #0e7490;
    border: 1px solid {ACCENT};
    color: #ecfeff;
    font-weight: 600;
}}
QPushButton#primaryBtn:hover {{
    background-color: #0891b2;
    border-color: #67e8f9;
}}
QPushButton#accentBtn {{
    background-color: transparent;
    border: 1px solid #155e75;
    color: {ACCENT};
}}
QPushButton#accentBtn:hover {{
    background-color: rgba(34, 211, 238, 0.10);
    border-color: {ACCENT};
}}
QPushButton#rowBtn {{
    background-color: transparent;
    border: 1px solid #155e75;
    color: {ACCENT};
    border-radius: 4px;
    padding: 3px 8px;
    font-size: 12px;
}}
QPushButton#rowBtn:hover {{
    background-color: rgba(34, 211, 238, 0.10);
    border-color: {ACCENT};
}}
QPushButton#rowBtn:disabled {{
    color: #4a5866;
    border-color: #1c252f;
}}

QLineEdit {{
    background-color: #0d1319;
    border: 1px solid #26313d;
    border-radius: 6px;
    padding: 6px 12px;
    color: #eaf2f8;
    selection-background-color: #155e75;
    selection-color: #ecfeff;
}}
QLineEdit:focus {{
    border-color: {ACCENT};
    background-color: #0f161e;
}}

/* ★ [改动] 表格改为半透明，让自定义背景透出到主内容区 */
QTableWidget {{
    background-color: rgba(11, 16, 22, 168);
    alternate-background-color: rgba(15, 22, 30, 140);
    border: 1px solid #1f2a35;
    border-radius: 8px;
    gridline-color: transparent;
    selection-background-color: #122e36;
    selection-color: #a5f3fc;
    outline: none;
}}
QTableWidget::item {{
    padding: 4px 8px;
    border: none;
}}
QTableWidget::item:hover {{
    background-color: rgba(34, 211, 238, 0.06);
}}
QTableWidget::item:selected {{
    background-color: #123039;
    color: #a5f3fc;
}}
QHeaderView::section {{
    background-color: rgba(11, 16, 22, 210);
    color: #5f7080;
    border: none;
    border-bottom: 1px solid #1f2a35;
    padding: 8px 10px;
    font-size: 11px;
    font-weight: 600;
}}
QHeaderView::section:hover {{
    color: {ACCENT};
}}
QTableCornerButton::section {{
    background-color: rgba(11, 16, 22, 210);
    border: none;
}}

QLabel#bgPreview {{
    background-color: #0d1319;
    border: 1px solid #26313d;
    border-radius: 8px;
    color: #5f7080;
    font-size: 12px;
}}

QSlider::groove:horizontal {{
    height: 4px;
    background: #1f2a35;
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: qlineargradient(spread:pad, x1:0, y1:0, x2:1, y2:0,
        stop:0 #0e7490, stop:1 {ACCENT});
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    width: 14px;
    margin: -6px 0;
    border-radius: 7px;
    background: {ACCENT};
}}
QSlider::handle:horizontal:hover {{
    background: #67e8f9;
}}

QStatusBar {{
    background-color: #0b0f14;
    color: #5f7080;
    border-top: 1px solid #1a232d;
    font-size: 12px;
}}
QStatusBar::item {{
    border: none;
}}

QMenu {{
    background-color: #121820;
    border: 1px solid #26313d;
    border-radius: 6px;
    padding: 5px;
}}
QMenu::item {{
    padding: 7px 20px;
    border-radius: 4px;
    color: #c6d4e0;
}}
QMenu::item:selected {{
    background-color: #122e36;
    color: #a5f3fc;
}}
QMenu::separator {{
    height: 1px;
    background-color: #1f2a35;
    margin: 4px 8px;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #26313d;
    border-radius: 4px;
    min-height: 32px;
}}
QScrollBar::handle:vertical:hover {{
    background: {ACCENT};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #26313d;
    border-radius: 4px;
    min-width: 32px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {ACCENT};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
}}

QToolTip {{
    background-color: #121820;
    color: #d7e2ea;
    border: 1px solid #26313d;
    padding: 4px 8px;
}}

/* ★ 截图相册 / 大屏：图片图标按钮（无文字，透明底） */
QPushButton#albumBtn,
QPushButton#bigScreenBtn {{
    background: transparent;
    border: none;
    border-radius: 10px;
    padding: 0;
}}
QPushButton#albumBtn:hover,
QPushButton#bigScreenBtn:hover {{
    background-color: rgba(34, 211, 238, 0.14);
    border: 1px solid rgba(34, 211, 238, 0.65);
}}
QPushButton#albumBtn:pressed,
QPushButton#bigScreenBtn:pressed {{
    background-color: rgba(34, 211, 238, 0.28);
    border: 1px solid {ACCENT};
}}

QScrollArea#albumScroll {{
    background: transparent;
    border: none;
}}
QWidget#albumGrid {{
    background: transparent;
}}
QFrame#albumTile {{
    background-color: rgba(15, 22, 30, 200);
    border: 1px solid #1f2a35;
    border-radius: 12px;
}}
QFrame#albumTile:hover {{
    border-color: rgba(34, 211, 238, 0.60);
    background-color: rgba(20, 40, 51, 220);
}}
QFrame#albumTile[selected="true"] {{
    border: 2px solid {ACCENT};
    background-color: rgba(18, 46, 54, 235);
}}
QLabel#albumThumb {{
    background-color: #0d1319;
    border-radius: 6px;
    color: #4f6070;
    font-size: 12px;
}}
QLabel#albumName {{
    color: #c6d4e0;
    font-size: 11px;
}}
QLabel#albumTitle {{
    color: #f0f6fc;
    font-size: 18px;
    font-weight: 600;
}}
QLabel#albumEmpty {{
    color: #5f7080;
    font-size: 14px;
    padding: 40px 0;
}}

/* ★ 存档快照 */
QListWidget#saveDirList {{
    background-color: #0d1319;
    border: 1px solid #26313d;
    border-radius: 6px;
    padding: 4px;
    color: #c6d4e0;
    font-size: 12px;
}}
QLabel#snapshotTitle {{
    color: #f0f6fc;
    font-size: 18px;
    font-weight: 600;
}}
QLabel#snapshotHint {{
    color: #5f7080;
    font-size: 12px;
}}
QLabel#snapshotStatus {{
    color: {ACCENT};
    font-size: 12px;
}}
QListWidget#snapshotList {{
    background-color: rgba(13, 19, 25, 200);
    border: 1px solid #1f2a35;
    border-radius: 8px;
    padding: 4px;
}}
QListWidget#snapshotList::item {{
    padding: 9px 10px;
    border-bottom: 1px solid #1a232d;
    color: #c6d4e0;
    font-size: 12px;
}}
QListWidget#snapshotList::item:hover {{
    background-color: rgba(34, 211, 238, 0.06);
}}
QListWidget#snapshotList::item:selected {{
    background-color: #123039;
    color: #a5f3fc;
}}
"""