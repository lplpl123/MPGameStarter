# -*- coding: utf-8 -*-
"""已切换为 Django 后端：保留原函数签名，内部改为调用 DjangoClient。"""
from Src.FeishuAPI.DjangoClient import query_all


def create_client():
    """兼容旧调用：Django 后端无需客户端对象，返回 None 即可。"""
    return None


def SearchTable(client=None):
    """下载：返回 {游戏名称: 时长秒数}。"""
    return query_all()


def SearchTableRecords(client=None):
    """上传前比对用：返回 {小写游戏名: (record_id, 时长秒数)}。

    Django 后端无 record_id 概念，用游戏名本身充当主键占位。
    """
    records = {}
    for name, seconds in query_all().items():
        if name:
            records[name.lower()] = (name, seconds)
    return records
