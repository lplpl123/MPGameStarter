# -*- coding: utf-8 -*-
"""存档快照管理对话框：备份、恢复、导入、删除与自动备份开关。"""

import os
import re
import zipfile

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout,
)

from Src.Services.SaveSnapshotService import (
    SnapshotError, format_size, is_game_running,
)
from Src.FeishuAPI.DjangoClient import (
    upload_snapshot, list_snapshots, download_snapshot, delete_snapshot,
)


class SaveSnapshotDialog(QDialog):
    """针对单个游戏的快照管理窗口。"""

    def __init__(self, service, item, save_callback=None,
                 edit_callback=None, parent=None):
        super().__init__(parent)
        self._service = service
        self._item = item
        self._save_callback = save_callback
        self._edit_callback = edit_callback

        self.setWindowTitle(f"存档快照 · {item.get('name', '')}")
        self.resize(760, 560)
        self.setMinimumSize(640, 460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(10)
        title = QLabel("💾 存档快照")
        title.setObjectName("snapshotTitle")
        head.addWidget(title)
        self.game_label = QLabel(item.get("name", "") or "未命名游戏")
        self.game_label.setObjectName("mutedLabel")
        head.addWidget(self.game_label)
        head.addStretch(1)
        self.auto_check = QCheckBox("自动备份（启动前 + 退出后）")
        self.auto_check.setChecked(service.auto_enabled(item))
        self.auto_check.setCursor(Qt.PointingHandCursor)
        head.addWidget(self.auto_check)
        layout.addLayout(head)

        dir_row = QHBoxLayout()
        dir_row.setSpacing(8)
        self.dirs_label = QLabel()
        self.dirs_label.setObjectName("snapshotHint")
        dir_row.addWidget(self.dirs_label, 1)
        self.btn_config = QPushButton("⚙ 设置存档目录")
        self.btn_config.setObjectName("accentBtn")
        self.btn_config.setMinimumHeight(32)
        self.btn_config.setCursor(Qt.PointingHandCursor)
        dir_row.addWidget(self.btn_config)
        layout.addLayout(dir_row)

        self.list = QListWidget()
        self.list.setObjectName("snapshotList")
        self.list.setSelectionMode(QListWidget.SingleSelection)
        self.list.itemSelectionChanged.connect(self._update_buttons)
        layout.addWidget(self.list, 1)

        self.status_label = QLabel("")
        self.status_label.setObjectName("snapshotStatus")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        hint = QLabel(
            f"快照保存在：{os.path.join(service.root, item.get('id', ''))}\n"
            "换机：把旧电脑的快照 zip 拷到新电脑，用「导入快照」加入列表后恢复，"
            "目标路径会自动适配新用户目录。")
        hint.setObjectName("snapshotHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.btn_backup = QPushButton("💾 立即备份")
        self.btn_backup.setObjectName("primaryBtn")
        self.btn_import = QPushButton("📥 导入快照…")
        self.btn_import.setObjectName("accentBtn")
        self.btn_restore = QPushButton("↺ 恢复选中")
        self.btn_restore.setObjectName("accentBtn")
        self.btn_delete = QPushButton("🗑 删除")
        self.btn_delete.setObjectName("accentBtn")
        self.btn_folder = QPushButton("📂 快照文件夹")
        self.btn_folder.setObjectName("accentBtn")
        self.btn_upload_cloud = QPushButton("☁ 上传到云端")
        self.btn_upload_cloud.setObjectName("accentBtn")
        self.btn_cloud_restore = QPushButton("☁ 云端恢复…")
        self.btn_cloud_restore.setObjectName("accentBtn")
        self.btn_close = QPushButton("关闭")
        for button in (self.btn_backup, self.btn_import, self.btn_restore,
                       self.btn_delete, self.btn_folder,
                       self.btn_upload_cloud, self.btn_cloud_restore,
                       self.btn_close):
            button.setMinimumHeight(36)
            button.setCursor(Qt.PointingHandCursor)
            bar.addWidget(button)
        bar.insertStretch(0)
        layout.addLayout(bar)

        self.btn_backup.clicked.connect(self._backup_now)
        self.btn_import.clicked.connect(self._import_snapshot)
        self.btn_restore.clicked.connect(self._restore_selected)
        self.btn_delete.clicked.connect(self._delete_selected)
        self.btn_folder.clicked.connect(self._open_folder)
        self.btn_upload_cloud.clicked.connect(self._upload_selected_to_cloud)
        self.btn_cloud_restore.clicked.connect(self._cloud_restore)
        self.btn_close.clicked.connect(self.close)
        self.btn_config.clicked.connect(self._edit_dirs)
        self.auto_check.toggled.connect(self._on_auto_toggled)

        self._refresh_dirs_label()
        self.reload()

    # ------------------------------------------------------------ 刷新
    def reload(self):
        self.list.clear()
        snapshots = self._service.list_snapshots(self._item)
        if not snapshots:
            empty = QListWidgetItem("还没有快照。点击「立即备份」创建第一份。")
            empty.setFlags(Qt.NoItemFlags)
            self.list.addItem(empty)
        else:
            for meta in snapshots:
                label = meta.get("label", "手动")
                text = (f"{meta.get('created_at', '')}    [{label}]    "
                        f"{meta.get('file_count', 0)} 个文件    "
                        f"{format_size(meta.get('size', 0))}")
                entry = QListWidgetItem(text)
                entry.setData(Qt.UserRole, meta)
                entry.setToolTip(self._meta_tooltip(meta))
                self.list.addItem(entry)
        self._refresh_dirs_label()
        self._update_buttons()

    def _meta_tooltip(self, meta):
        lines = [f"游戏：{meta.get('game_name', '')}",
                 f"时间：{meta.get('created_at', '')}",
                 f"类型：{meta.get('label', '')}"]
        for entry in meta.get("dirs") or []:
            lines.append(f"目录：{entry.get('path', '')}")
            lines.append(
                f"　{entry.get('files', 0)} 个文件，"
                f"{format_size(entry.get('bytes', 0))}")
        return "\n".join(lines)

    def _refresh_dirs_label(self):
        dirs = self._service.dirs_for(self._item)
        if not dirs:
            self.dirs_label.setText("尚未设置存档目录，请先点击右侧「设置存档目录」。")
        else:
            existing = [d for d in dirs if os.path.isdir(d)]
            self.dirs_label.setText(
                f"已配置 {len(dirs)} 个存档目录（{len(existing)} 个存在），"
                "备份会打包这些目录。")
        self.dirs_label.setToolTip("\n".join(dirs))

    def _update_buttons(self):
        current = self.list.currentItem()
        meta = current.data(Qt.UserRole) if current is not None else None
        has_selection = isinstance(meta, dict)
        self.btn_restore.setEnabled(has_selection)
        self.btn_delete.setEnabled(has_selection)
        self.btn_backup.setEnabled(bool(self._service.dirs_for(self._item)))

    def _set_status(self, text, error=False):
        self.status_label.setText(text)
        self.status_label.setStyleSheet(
            "color: #f87171;" if error else "color: #22d3ee;")

    # ------------------------------------------------------------ 操作
    def _backup_now(self):
        if not self._service.dirs_for(self._item):
            QMessageBox.information(
                self, "提示", "请先设置该游戏的存档目录。")
            self._edit_dirs()
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            meta = self._service.create_snapshot(self._item, label="手动")
        except (SnapshotError, OSError) as e:
            QApplication.restoreOverrideCursor()
            self._set_status(f"备份失败：{e}", error=True)
            return
        QApplication.restoreOverrideCursor()
        self._set_status(
            f"备份完成：{os.path.basename(meta['archive'])}"
            f"（{meta.get('file_count', 0)} 个文件，"
            f"{format_size(meta.get('size', 0))}）")
        self.reload()

    def _import_snapshot(self):
        """导入从其他电脑拷来的快照 zip。"""
        start_dir = os.path.expanduser("~")
        archive, _ = QFileDialog.getOpenFileName(
            self, "选择要导入的快照文件", start_dir, "快照文件 (*.zip)")
        if not archive:
            return
        try:
            manifest = self._service.read_manifest(archive)
        except SnapshotError as e:
            self._set_status(f"导入失败：{e}", error=True)
            return
        other_name = manifest.get("game_name", "")
        current_name = self._item.get("name", "")
        if other_name and current_name and other_name != current_name:
            ret = QMessageBox.question(
                self, "确认导入",
                f"该快照属于「{other_name}」，当前游戏是「{current_name}」。\n"
                "确定把它导入到当前游戏的快照列表吗？")
            if ret != QMessageBox.Yes:
                return
        try:
            meta = self._service.import_snapshot(self._item, archive)
        except (SnapshotError, OSError) as e:
            self._set_status(f"导入失败：{e}", error=True)
            return
        self._set_status(
            f"已导入快照：{os.path.basename(meta.get('archive', ''))}"
            f"（原游戏：{other_name or '未知'}）")
        self.reload()

    def _restore_selected(self):
        current = self.list.currentItem()
        meta = current.data(Qt.UserRole) if current is not None else None
        if not isinstance(meta, dict):
            return
        if is_game_running(self._item):
            QMessageBox.warning(
                self, "无法恢复",
                "检测到游戏正在运行，请先完全退出游戏再恢复存档。")
            return
        plans = self._service.plan_restore(self._item, meta)
        lines = []
        steam_hint = False
        for plan in plans:
            state = ("已存在，覆盖同名文件" if plan["exists"]
                     else "不存在，将自动创建")
            lines.append(
                f"• {plan['target']}（{plan['source']}，{state}）")
            if re.search(r"userdata[\\/]\d+", plan["target"] or "",
                         re.IGNORECASE):
                steam_hint = True
        warning = ("\n\n⚠ 目标路径包含 Steam userdata 数字账号 ID，"
                   "换机后该 ID 可能不同，请确认路径属于当前账号。"
                   if steam_hint else "")
        ret = QMessageBox.question(
            self, "恢复存档",
            f"将用以下快照覆盖当前存档：\n\n"
            f"时间：{meta.get('created_at', '')}\n"
            f"类型：{meta.get('label', '')}\n\n"
            "写入目录：\n" + "\n".join(lines) +
            "\n\n恢复前会自动创建一份「恢复前」快照。是否继续？" + warning)
        if ret != QMessageBox.Yes:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            targets = self._service.restore_snapshot(self._item, meta)
        except (SnapshotError, OSError) as e:
            QApplication.restoreOverrideCursor()
            self._set_status(f"恢复失败：{e}", error=True)
            return
        QApplication.restoreOverrideCursor()
        self._set_status(
            "恢复完成，已写入：\n" + "\n".join(targets))
        self.reload()

    def _delete_selected(self):
        current = self.list.currentItem()
        meta = current.data(Qt.UserRole) if current is not None else None
        if not isinstance(meta, dict):
            return
        ret = QMessageBox.question(
            self, "删除快照",
            f"确定删除这份快照吗？\n\n{meta.get('created_at', '')}  "
            f"[{meta.get('label', '')}]\n"
            "此操作不可撤销，但不会影响当前存档。")
        if ret != QMessageBox.Yes:
            return
        try:
            self._service.delete_snapshot(meta)
        except OSError as e:
            self._set_status(f"删除失败：{e}", error=True)
            return
        self._set_status("已删除快照。")
        self.reload()

    def _open_folder(self):
        folder = self._service.ensure_root(self._item)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    # ------------------------------------------------------------ 云端操作
    def _selected_meta(self):
        """取当前列表选中项的本地快照 meta。"""
        current = self.list.currentItem()
        meta = current.data(Qt.UserRole) if current is not None else None
        return meta if isinstance(meta, dict) else None

    def _upload_selected_to_cloud(self):
        """把选中的本地快照上传到云端 Django 后端。"""
        meta = self._selected_meta()
        if not meta:
            QMessageBox.information(
                self, "提示", "请先在列表里选中一份本地快照，再上传到云端。")
            return
        archive = meta.get("archive")
        if not archive or not os.path.isfile(archive):
            self._set_status("快照文件不存在，无法上传。", error=True)
            return

        game_id = self._item.get("id", "")
        game_name = self._item.get("name", "") or meta.get("game_name", "")
        label = meta.get("label", "手动")
        # manifest 原文随 zip 一起传，列表时免下载即可读元数据
        manifest = ""
        import json
        try:
            with zipfile.ZipFile(archive) as zf:
                manifest = zf.read("_manifest.json").decode("utf-8")
        except Exception:
            manifest = json.dumps(meta, ensure_ascii=False)

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            result = upload_snapshot(
                game_id=game_id, game_name=game_name, zip_path=archive,
                label=label, manifest=manifest)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            self._set_status(f"上传云端失败：{e}", error=True)
            return
        QApplication.restoreOverrideCursor()
        snap = result.get("snapshot", {})
        self._set_status(
            f"已上传云端：id={snap.get('id')} "
            f"{format_size(snap.get('file_size', 0))}（云端每游戏保留最近 3 份）")

    def _cloud_restore(self):
        """从云端 Django 拉取快照列表，选一份下载到本地并导入。"""
        game_id = self._item.get("id", "")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            items = list_snapshots(game_id)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            self._set_status(f"拉取云端列表失败：{e}", error=True)
            return
        QApplication.restoreOverrideCursor()

        if not items:
            QMessageBox.information(
                self, "云端快照", "云端还没有该游戏的快照。请先在本地备份后点「上传到云端」。")
            return

        # 构造云端列表供用户选择
        options = [
            f"{s.get('created_at', '')}  [{s.get('label', '')}]  "
            f"{format_size(s.get('file_size', 0))}  (id={s.get('id')})"
            for s in items
        ]
        choice, ok = QFileDialog.getItem(
            self, "云端恢复", "选择要恢复的云端快照：", options, 0, False)
        if not ok:
            return
        idx = options.index(choice)
        snap = items[idx]

        # 下载到本地临时目录，再走现成的 import_snapshot 流程
        download_dir = os.path.join(
            os.path.expanduser("~"), "MPGameSaves", "cloud_downloads")
        os.makedirs(download_dir, exist_ok=True)
        target = os.path.join(download_dir, f"cloud_{snap.get('id')}.zip")

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            download_snapshot(snap["id"], target)
            meta = self._service.import_snapshot(self._item, target)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            self._set_status(f"云端恢复失败：{e}", error=True)
            return
        QApplication.restoreOverrideCursor()

        self._set_status(
            f"已从云端下载并导入：{os.path.basename(meta.get('archive', ''))}，"
            "现在可在列表里选中它并点「↺ 恢复选中」写入游戏目录。")
        self.reload()

    def _edit_dirs(self):
        if self._edit_callback is None:
            return
        if self._edit_callback():
            self.reload()
            self._set_status("存档目录已更新。")

    def _on_auto_toggled(self, checked):
        self._item["auto_snapshot"] = bool(checked)
        if self._save_callback is not None:
            self._save_callback()
