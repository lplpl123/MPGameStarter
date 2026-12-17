import requests
from typing import List, Dict, Any

def fetch_all_steam_appids(
    api_key: str,
    include_dlc: bool = False,
    include_software: bool = False,
    include_videos: bool = False,
    include_hardware: bool = False,
    page_size: int = 50000,
    timeout: int = 30
) -> List[Dict[str, Any]]:
    """
    分页拉取 Steam 全量应用列表（AppID + Name）。

    参数:
        api_key: Steam Web API Key。
        include_dlc/software/videos/hardware: 是否包含对应类型，默认只含游戏。
        page_size: 单次请求数量，最大 50000。
        timeout: 单次请求超时时间。

    返回:
        包含所有应用的列表，每项含 appid、name 等字段。
    """
    url = "https://api.steampowered.com/IStoreService/GetAppList/v1/"
    all_apps = []
    last_appid = None

    while True:
        params = {
            "key": api_key,
            "max_results": page_size,
            "include_games": True,
            "include_dlc": include_dlc,
            "include_software": include_software,
            "include_videos": include_videos,
            "include_hardware": include_hardware,
        }
        if last_appid is not None:
            params["last_appid"] = last_appid

        try:
            resp = requests.get(url, params=params, timeout=timeout)
            resp.raise_for_status()
            data = resp.json()

            apps = data.get("response", {}).get("apps", [])
            if not apps:
                break  # 没有更多数据了

            all_apps.extend(apps)
            last_appid = apps[-1]["appid"]

            # 如果返回数量小于 page_size，说明已经到最后一页
            if len(apps) < page_size:
                break

        except requests.exceptions.RequestException as e:
            print(f"请求异常: {e}")
            break

    return all_apps


all_apps = fetch_all_steam_appids()