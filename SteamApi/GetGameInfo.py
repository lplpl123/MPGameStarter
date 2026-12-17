"""Steam 商店接口：按 AppID 查询游戏信息，并下载背景图 / 背景视频。"""
import os
import shutil
from typing import Any, Dict, List, Optional

import requests

STORE_API = "https://store.steampowered.com/api/appdetails"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    )
}


def get_game_info(
    appid,
    cc: str = "CN",
    language: str = "schinese",
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """按 AppID 获取 Steam 商店页面数据；失败返回 None。"""
    appid = str(appid).strip()
    params = {"appids": appid, "cc": cc, "l": language}
    resp = requests.get(STORE_API, params=params, headers=HEADERS, timeout=timeout)
    resp.raise_for_status()
    entry = resp.json().get(appid)
    if not entry or not entry.get("success"):
        return None
    return entry.get("data")


def _pick_movie_url(data: Dict[str, Any]) -> str:
    """从商店数据的宣传视频中取一个 mp4 直链（优先最高清晰度）。"""
    movies = data.get("movies") or []
    if not movies:
        return ""
    mp4 = movies[0].get("mp4") or {}
    return mp4.get("max") or mp4.get("480") or ""


def _collect_image_candidates(data: Dict[str, Any]) -> List[Dict[str, str]]:
    """收集商店返回的全部背景类图片，去重后按展示顺序返回。"""
    candidates: List[Dict[str, str]] = []
    seen = set()

    def add(url: str, label: str):
        url = url or ""
        key = url.split("?", 1)[0]
        if not url or key in seen:
            return
        seen.add(key)
        candidates.append({"url": url, "label": label})

    add(data.get("background_raw"), "商店背景原图")
    add(data.get("background"), "商店背景")
    for idx, movie in enumerate(data.get("movies") or [], 1):
        add(movie.get("thumbnail"), f"宣传视频封面 {idx}")
    for idx, shot in enumerate(data.get("screenshots") or [], 1):
        add(shot.get("path_full"), f"游戏截图 {idx}")
    add(data.get("header_image"), "商店横幅")
    return candidates


def get_game_media(
    appid,
    cc: str = "CN",
    language: str = "schinese",
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """获取游戏名称、背景图直链与背景视频直链。"""
    data = get_game_info(appid, cc=cc, language=language, timeout=timeout)
    if not data:
        return None
    movies = data.get("movies") or []
    movie_thumb = (movies[0].get("thumbnail") or "") if movies else ""
    # 优先级：商店原始背景大图 -> 宣传视频封面 -> 合成背景 -> 顶部横幅
    image_url = (
        data.get("background_raw")
        or movie_thumb
        or data.get("background")
        or data.get("header_image")
        or ""
    )
    return {
        "appid": int(str(appid)) if str(appid).isdigit() else appid,
        "name": data.get("name", ""),
        "image_url": image_url,
        "video_url": _pick_movie_url(data),
        "image_candidates": _collect_image_candidates(data),
    }


def _image_ext(url: str) -> str:
    ext = os.path.splitext(url.split("?", 1)[0])[1].lower()
    return ext if ext in (".jpg", ".jpeg", ".png", ".webp") else ".jpg"


def _download(url: str, dest: str, timeout: int = 60):
    """流式下载到本地，先写临时文件再替换，避免留下半截文件。"""
    tmp = dest + ".part"
    with requests.get(url, headers=HEADERS, stream=True, timeout=timeout) as resp:
        resp.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in resp.iter_content(chunk_size=64 * 1024):
                if chunk:
                    f.write(chunk)
    os.replace(tmp, dest)


def download_game_media(
    appid,
    out_dir: str,
    cc: str = "CN",
    language: str = "schinese",
    timeout: int = 10,
) -> Dict[str, Any]:
    """查询并下载全部背景图 / 背景视频，返回包含本地路径的字典。

    返回键：appid、name、image_url、video_url、image、video、images
    images 为 [{"path": 本地路径, "label": 图片说明}, ...]，供界面挑选。
    单张图片下载失败会跳过；全部资源都失败时抛出异常。
    """
    media = get_game_media(appid, cc=cc, language=language, timeout=timeout)
    if not media:
        raise RuntimeError(f"未找到 AppID {appid} 的 Steam 商店信息")

    os.makedirs(out_dir, exist_ok=True)
    appid = media["appid"]

    candidates = media.get("image_candidates") or []
    gallery_dir = os.path.join(out_dir, f"{appid}_gallery")
    shutil.rmtree(gallery_dir, ignore_errors=True)
    os.makedirs(gallery_dir, exist_ok=True)

    images = []
    url_to_path = {}
    seen_urls = set()
    for candidate in candidates:
        url = candidate.get("url") or ""
        url_key = url.split("?", 1)[0]
        if not url or url_key in seen_urls:
            continue
        seen_urls.add(url_key)
        dest = os.path.join(gallery_dir, f"{len(images) + 1:02d}{_image_ext(url)}")
        try:
            _download(url, dest)
        except Exception:
            continue
        images.append({"path": dest, "label": candidate.get("label", "")})
        url_to_path[url] = dest

    video_path = ""
    video_url = media.get("video_url", "")
    if video_url:
        dest = os.path.join(out_dir, f"{appid}.mp4")
        try:
            _download(video_url, dest)
            video_path = dest
        except Exception:
            video_path = ""

    if not images and not video_path:
        raise RuntimeError(f"AppID {appid} 未下载到任何背景资源")

    # 默认背景图优先使用优先级最高的那张（与 image_url 对应）
    image_path = url_to_path.get(media.get("image_url", ""), "")
    if not image_path and images:
        image_path = images[0]["path"]

    media["image"] = image_path
    media["video"] = video_path
    media["images"] = images
    return media
