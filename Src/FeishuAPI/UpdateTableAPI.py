# -*- coding: utf-8 -*-
"""已切换为 Django 后端：保留原函数签名，内部改为调用 DjangoClient。"""
from Src.FeishuAPI.DjangoClient import update_game


def UpdateTable(record_id, game_name, game_time, client=None):
    """更新已有记录的时长，成功返回 True。

    Django 后端按游戏名定位，record_id 参数保留仅为兼容旧调用，不再使用。
    """
    return update_game(game_name, game_time)
