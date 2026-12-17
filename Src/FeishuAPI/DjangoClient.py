# -*- coding: utf-8 -*-
"""Django 后端客户端：替代原飞书多维表格，直接调用本地 Django 接口。

接口约定（与 MPWeb_0.0.1 项目一致）：
  GET  /api/game/query          -> {"count": n, "items": {游戏名: 时长秒数}}
  POST /api/game/add            -> {"game_name":..., "play_seconds":..., "created": bool}
  POST /api/game/update         -> {"game_name":..., "play_seconds":..., "created": bool}
  POST /api/snapshot/upload     -> multipart 上传存档快照 zip
  GET  /api/snapshot/list       -> {"game_id":..., "count": n, "items": [...]}
  GET  /api/snapshot/download/<id> -> 下载 zip 文件（二进制）
  POST /api/snapshot/delete/<id>   -> 删除快照
请求头需带：X-Api-Token
"""
import json
import os
import urllib.parse
import urllib.request
import urllib.error
import uuid

# Django 服务地址（部署后改成服务器公网地址）
BASE_URL = "http://127.0.0.1:8000"
API_TOKEN = "demo-token-8f3k2j9x"

_TIMEOUT = 30


def _headers(extra=None):
    h = {"X-Api-Token": API_TOKEN}
    if extra:
        h.update(extra)
    return h


def _request(method, path, body=None):
    """统一发起 JSON HTTP 请求，返回解析后的 dict；失败抛异常。"""
    url = BASE_URL.rstrip("/") + path
    data = None
    headers = _headers()
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")
        raise RuntimeError(f"Django API {method} {path} 失败: HTTP {e.code} {detail}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"无法连接 Django 后端 {url}: {e.reason}")


# ============================================================ 游戏时长

def query_all():
    """查询全部，返回 {游戏名: 时长秒数}。"""
    result = _request("GET", "/api/game/query")
    items = result.get("items", {})
    return items if isinstance(items, dict) else {}


def add_game(game_name, play_seconds):
    """新增（同名后端会取较大值）。返回是否成功。"""
    try:
        _request("POST", "/api/game/add",
                 {"game_name": game_name, "play_seconds": float(play_seconds)})
        return True
    except Exception:
        return False


def update_game(game_name, play_seconds):
    """按游戏名覆盖更新。返回是否成功。"""
    try:
        _request("POST", "/api/game/update",
                 {"game_name": game_name, "play_seconds": float(play_seconds)})
        return True
    except Exception:
        return False


# ============================================================ 存档快照

def _multipart(fields, file_field, file_path):
    """构造 multipart/form-data body。返回 (body_bytes, content_type)。"""
    boundary = "----DjangoClientBoundary" + uuid.uuid4().hex
    body = bytearray()

    for name, value in fields.items():
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        body.extend(str(value).encode("utf-8"))
        body.extend(b"\r\n")

    filename = os.path.basename(file_path)
    body.extend(f"--{boundary}\r\n".encode())
    body.extend(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'.encode()
    )
    body.extend(b"Content-Type: application/octet-stream\r\n\r\n")
    with open(file_path, "rb") as f:
        body.extend(f.read())
    body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())

    return bytes(body), f"multipart/form-data; boundary={boundary}"


def upload_snapshot(game_id, game_name, zip_path, label="手动", manifest=""):
    """上传一个本地 zip 快照到云端。返回后端返回的 snapshot dict。

    zip_path  : 本地快照 zip 路径（SaveSnapshotService.create_snapshot 的产出）
    game_id   : 游戏 id（必填）
    game_name : 游戏名（可选）
    label     : 快照标签（默认「手动」）
    manifest  : _manifest.json 原文（字符串，可选；列表时免下载直接可读）
    """
    if not os.path.isfile(zip_path):
        raise FileNotFoundError(f"快照文件不存在: {zip_path}")

    fields = {
        "game_id": game_id,
        "game_name": game_name,
        "label": label,
        "manifest": manifest,
    }
    body, content_type = _multipart(fields, "file", zip_path)

    url = BASE_URL.rstrip("/") + "/api/snapshot/upload"
    req = urllib.request.Request(
        url, data=body,
        headers=_headers({"Content-Type": content_type}),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")
        raise RuntimeError(f"上传快照失败: HTTP {e.code} {detail}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"无法连接 Django 后端 {url}: {e.reason}")


def list_snapshots(game_id):
    """列出某游戏的云端快照元数据。返回 items 列表。"""
    result = _request("GET", f"/api/snapshot/list?game_id={urllib.parse.quote(game_id)}")
    return result.get("items", [])


def download_snapshot(snapshot_id, save_to_path):
    """下载某个云端快照到本地路径。返回保存路径。"""
    url = BASE_URL.rstrip("/") + f"/api/snapshot/download/{snapshot_id}"
    req = urllib.request.Request(url, headers=_headers(), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            data = resp.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")
        raise RuntimeError(f"下载快照失败: HTTP {e.code} {detail}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"无法连接 Django 后端 {url}: {e.reason}")

    with open(save_to_path, "wb") as f:
        f.write(data)
    return save_to_path


def delete_snapshot(snapshot_id):
    """删除某个云端快照。返回是否成功。"""
    try:
        _request("POST", f"/api/snapshot/delete/{snapshot_id}")
        return True
    except Exception:
        return False
