# -*- coding: utf-8 -*-
"""受支持游戏清单。

只有出现在本清单里的游戏 exe 才允许被添加到主界面列表。
匹配规则：**按 exe 文件名（小写不敏感）**，与 TimeRecord /
GameProcessMonitor 的进程名匹配口径保持一致。

后续要新增游戏支持时，只需在 ``SUPPORTED_EXE_NAMES`` 里追加小写 exe 名。
"""

import os

# ---------------------------------------------------------------- 受支持 exe 清单
# 与 TechDocs.txt 中已登记的 8 个游戏对应（不区分大小写，写法随意）
SUPPORTED_EXE_NAMES = {
    "kingdom rush genesis.exe",   # Kingdom Rush Genesis
    "davethediver.exe",          # Dave The Diver
    "afterimage.exe",            # Afterimage
    "hollow_knight.exe",         # Hollow Knight
    "savagewind.exe",            # The Legend of Zelda: BotW (Cemu/CEMU 模拟器入口)
    "nioh.exe",                  # Nioh
    "balatro.exe",               # Balatro
    "bdsp.exe",                  # Pokémon Brilliant Diamond / Shining Pearl
    "astroduel2_eos.exe",        # Astro Duel 2 (EOS)
}


# ---------------------------------------------------------------- 查询接口
def is_supported(exe_path_or_name: str) -> bool:
    """判断一个游戏 exe 是否在受支持清单内（大小写不敏感）。

    参数可以是完整路径，也可以只是 exe 文件名本身；内部都会
    取 basename 后转小写，与清单转小写后的集合比对。
    """
    if not exe_path_or_name:
        return False
    name = os.path.basename(str(exe_path_or_name).strip().strip('"')).lower()
    # 实时把清单转小写集合，避免清单里混大小写导致漏判
    normalized = {n.lower() for n in SUPPORTED_EXE_NAMES}
    return name in normalized


def supported_exe_names() -> list:
    """返回当前受支持 exe 名的排序列表（用于 UI 提示 / 调试）。"""
    return sorted(SUPPORTED_EXE_NAMES)
