# -*- coding: utf-8 -*-
"""已切换为 Django 后端：保留原函数签名，内部改为调用 DjangoClient。"""
from Src.FeishuAPI.DjangoClient import add_game


def AddRecord(game_name, game_time, client=None):
    """新增一条游戏时长记录，成功返回 True。"""
    return add_game(game_name, game_time)
