# -*- coding: utf-8 -*-
"""游戏存档快照服务：打包、列举、恢复、导入与保留策略。

快照以 zip 保存，zip 内 `_manifest.json` 记录每个存档目录的原始路径
与可迁移路径模板（如 %USERPROFILE%），换机恢复时按模板展开到新用户目录。
"""

import json
import os
import re
import shutil
import tempfile
import zipfile
from datetime import datetime

import psutil

from Src.Config import SAVE_SNAPSHOT_DIR, SAVE_SNAPSHOT_KEEP

MANIFEST_NAME = "_manifest.json"

_ENV_TOKENS = (
    ("%USERPROFILE%", lambda: os.path.expanduser("~")),
    ("%APPDATA%", lambda: os.environ.get("APPDATA", "")),
    ("%LOCALAPPDATA%", lambda: os.environ.get("LOCALAPPDATA", "")),
    ("%ONEDRIVE%", lambda: os.environ.get("OneDrive", "")),
    ("%DOCUMENTS%", lambda: os.path.join(os.path.expanduser("~"), "Documents")),
    ("%SAVEDGAMES%", lambda: os.path.join(os.path.expanduser("~"), "Saved Games")),
)


class SnapshotError(Exception):
    """快照创建 / 恢复失败。"""


def format_size(num_bytes):
    value = float(num_bytes or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} GB"


def tokenize_path(path):
    """把绝对路径中的用户目录替换为可迁移的环境变量占位符。"""
    result = os.path.normpath(path)
    for token, getter in _ENV_TOKENS:
        value = getter()
        if value:
            result = re.sub(
                re.escape(os.path.normpath(value)), token,
                result, flags=re.IGNORECASE)
    return result


def detokenize_path(text):
    """把占位符展开成本机绝对路径。"""
    result = text or ""
    for token, getter in _ENV_TOKENS:
        value = getter()
        if not value:
            continue
        result = re.sub(
            re.escape(token), lambda _m, v=value: v, result, flags=re.IGNORECASE)
    result = os.path.expandvars(os.path.expanduser(result))
    return os.path.normpath(result) if result else ""


def is_game_running(item):
    """按可执行文件名判断游戏进程是否仍在运行。"""
    exe_name = os.path.basename(item.get("path", "") or "").lower()
    if not exe_name:
        return False
    try:
        for proc in psutil.process_iter(["name"]):
            name = proc.info.get("name")
            if name and name.lower() == exe_name:
                return True
    except Exception:
        pass
    return False


class SaveSnapshotService:
    """按游戏维护存档快照；不依赖 Qt。"""

    def __init__(self, root=SAVE_SNAPSHOT_DIR, keep=SAVE_SNAPSHOT_KEEP):
        self.root = root
        self.keep = max(1, int(keep or 1))

    # ------------------------------------------------------------ 配置读取
    def dirs_for(self, item):
        dirs = []
        for raw in (item.get("save_dirs") or []):
            if not isinstance(raw, str):
                continue
            raw = raw.strip()
            if raw:
                dirs.append(os.path.normpath(
                    os.path.expandvars(os.path.expanduser(raw))))
        return dirs

    def auto_enabled(self, item):
        return item.get("auto_snapshot", True) is not False

    def game_root(self, item):
        game_id = item.get("id") or "unnamed"
        return os.path.join(self.root, game_id)

    def ensure_root(self, item):
        path = self.game_root(item)
        os.makedirs(path, exist_ok=True)
        return path

    # ------------------------------------------------------------ 创建快照
    def create_snapshot(self, item, label="手动", dirs=None):
        """把 item 的存档目录打包成 zip，返回快照信息 dict。

        dirs: 可选，显式指定要备份的目录（恢复前备份用）。
        """
        raw_dirs = self.dirs_for(item) if dirs is None else [
            os.path.normpath(os.path.expandvars(os.path.expanduser(d)))
            for d in dirs if isinstance(d, str) and d.strip()]
        dirs = [d for d in raw_dirs if os.path.isdir(d)]
        if not dirs:
            raise SnapshotError(
                "没有可备份的存档目录，请先设置存档目录（且目录必须存在）。")

        game_dir = self.ensure_root(item)
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        archive = os.path.join(game_dir, f"{stamp}.zip")
        index = 1
        while os.path.exists(archive):
            archive = os.path.join(game_dir, f"{stamp}_{index}.zip")
            index += 1
        part_path = archive + ".part"

        entries = []
        total_files = 0
        total_bytes = 0
        try:
            with zipfile.ZipFile(
                    part_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for dir_index, directory in enumerate(dirs):
                    file_count = 0
                    byte_count = 0
                    for root, _dirs, files in os.walk(directory):
                        for name in files:
                            src = os.path.join(root, name)
                            try:
                                size = os.path.getsize(src)
                            except OSError:
                                continue
                            rel = os.path.relpath(src, directory)
                            arcname = f"dir{dir_index}/{rel}".replace(
                                os.sep, "/")
                            try:
                                zf.write(src, arcname)
                            except OSError:
                                continue
                            file_count += 1
                            byte_count += size
                    entries.append({
                        "index": dir_index,
                        "path": directory,
                        "template": tokenize_path(directory),
                        "files": file_count,
                        "bytes": byte_count,
                    })
                    total_files += file_count
                    total_bytes += byte_count

                if total_files == 0:
                    raise SnapshotError("存档目录里没有可备份的文件。")

                created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                manifest = {
                    "version": 1,
                    "game_id": item.get("id", ""),
                    "game_name": item.get("name", ""),
                    "created_at": created_at,
                    "label": label,
                    "dirs": entries,
                    "file_count": total_files,
                    "total_bytes": total_bytes,
                }
                zf.writestr(
                    MANIFEST_NAME,
                    json.dumps(manifest, ensure_ascii=False, indent=2))
        except Exception:
            if os.path.exists(part_path):
                try:
                    os.remove(part_path)
                except OSError:
                    pass
            raise

        os.replace(part_path, archive)
        self._prune(game_dir)
        manifest["archive"] = archive
        manifest["size"] = os.path.getsize(archive)
        return manifest

    def _prune(self, game_dir):
        """只保留最近 keep 份快照。"""
        archives = []
        try:
            for name in os.listdir(game_dir):
                if name.lower().endswith(".zip"):
                    path = os.path.join(game_dir, name)
                    try:
                        archives.append((os.path.getmtime(path), path))
                    except OSError:
                        pass
        except OSError:
            return
        archives.sort()
        for _mtime, path in archives[:max(0, len(archives) - self.keep)]:
            try:
                os.remove(path)
            except OSError:
                pass

    # ------------------------------------------------------------ 列举 / 删除
    def list_snapshots(self, item):
        """按时间倒序返回该游戏的快照信息列表。"""
        game_dir = self.game_root(item)
        if not os.path.isdir(game_dir):
            return []
        result = []
        for name in os.listdir(game_dir):
            if not name.lower().endswith(".zip"):
                continue
            path = os.path.join(game_dir, name)
            try:
                with zipfile.ZipFile(path) as zf:
                    manifest = json.loads(
                        zf.read(MANIFEST_NAME).decode("utf-8"))
            except Exception:
                continue
            manifest["archive"] = path
            try:
                manifest["size"] = os.path.getsize(path)
            except OSError:
                manifest["size"] = 0
            result.append(manifest)
        result.sort(key=lambda m: m.get("created_at", ""), reverse=True)
        return result

    def delete_snapshot(self, meta):
        archive = meta.get("archive")
        if archive and os.path.isfile(archive):
            os.remove(archive)

    # ------------------------------------------------------------ 导入（换机）
    def read_manifest(self, archive_path):
        """读取并校验外部快照 zip 的清单。"""
        if not archive_path or not os.path.isfile(archive_path):
            raise SnapshotError("快照文件不存在。")
        try:
            with zipfile.ZipFile(archive_path) as zf:
                manifest = json.loads(
                    zf.read(MANIFEST_NAME).decode("utf-8"))
        except (KeyError, ValueError, zipfile.BadZipFile):
            raise SnapshotError("不是有效的存档快照文件（缺少清单）。")
        if not manifest.get("dirs"):
            raise SnapshotError("快照清单缺少存档目录信息。")
        return manifest

    def import_snapshot(self, item, archive_path):
        """把外部快照复制到当前游戏的快照库，返回导入后的快照信息。"""
        manifest = self.read_manifest(archive_path)
        source = os.path.abspath(archive_path)
        game_dir = self.ensure_root(item)
        base = os.path.splitext(os.path.basename(source))[0]
        target = os.path.join(game_dir, base + ".zip")
        counter = 1
        while os.path.exists(target):
            target = os.path.join(game_dir, f"{base}_imported{counter}.zip")
            counter += 1
        shutil.copyfile(source, target)
        self._prune(game_dir)
        manifest["archive"] = target
        try:
            manifest["size"] = os.path.getsize(target)
        except OSError:
            manifest["size"] = 0
        return manifest

    # ------------------------------------------------------------ 恢复规划
    def plan_restore(self, item, meta):
        """计算恢复目标：本机已存在的配置目录优先，否则按清单模板展开。"""
        manifest_dirs = meta.get("dirs") or []
        configured = self.dirs_for(item)
        plans = []
        for entry in manifest_dirs:
            index = int(entry.get("index", 0) or 0)
            configured_target = (
                configured[index]
                if 0 <= index < len(configured) else "")
            template_target = detokenize_path(
                entry.get("template") or entry.get("path", ""))
            if configured_target and os.path.isdir(configured_target):
                target = configured_target
                source = "本机配置"
            elif template_target:
                target = template_target
                source = "清单模板"
            else:
                target = configured_target
                source = "本机配置"
            plans.append({
                "index": index,
                "target": target,
                "exists": bool(target) and os.path.isdir(target),
                "configured": configured_target,
                "template": template_target,
                "source": source,
            })
        return plans

    # ------------------------------------------------------------ 恢复
    def restore_snapshot(self, item, meta):
        """恢复指定快照，返回实际写入的目录列表。

        换机时若旧电脑的配置路径在新电脑不存在，会自动按清单里的
        %USERPROFILE% 等模板展开到新用户目录。
        恢复前会先对当前存档做一份「恢复前」快照；若当前目录为空则跳过。
        """
        archive = meta.get("archive")
        if not archive or not os.path.isfile(archive):
            raise SnapshotError("快照文件不存在，可能已被删除。")

        manifest_dirs = meta.get("dirs") or []
        if not manifest_dirs:
            raise SnapshotError("快照清单损坏，缺少存档目录信息。")

        plans = self.plan_restore(item, meta)
        if not any(plan["target"] for plan in plans):
            raise SnapshotError("无法确定恢复目标目录，请先设置存档目录。")

        try:
            self.create_snapshot(
                item, label="恢复前",
                dirs=[plan["target"] for plan in plans if plan["target"]])
        except SnapshotError:
            # 当前没有可备份内容（例如首次还原），继续恢复
            pass

        temp_dir = tempfile.mkdtemp(prefix="mp_save_restore_")
        restored = []
        try:
            with zipfile.ZipFile(archive) as zf:
                zf.extractall(temp_dir)
            for plan in plans:
                index = plan["index"]
                target = plan["target"]
                source_dir = os.path.join(temp_dir, f"dir{index}")
                if not target or not os.path.isdir(source_dir):
                    continue
                os.makedirs(target, exist_ok=True)
                shutil.copytree(source_dir, target, dirs_exist_ok=True)
                restored.append(target)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
        return restored
