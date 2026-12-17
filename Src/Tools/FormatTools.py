# -*- coding: utf-8 -*-
"""通用格式化工具。"""


def format_playtime(seconds):
    """把秒数格式化为「x.xx 小时」。"""
    try:
        hours = float(seconds) / 3600
    except (TypeError, ValueError):
        hours = 0.0
    return f"{hours:.2f} 小时"
