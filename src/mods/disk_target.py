# -*- coding: utf-8 -*-
"""
disk_target.py —— 功能类 MOD 示例：给游戏加一个「磁盘」标的

放置位置：mods/disk_target.py
重启游戏后，行情条会多出第四只标的。

功能类 MOD 的约定：
  MOD_INFO  必填，描述自己
  CONFIG    可选，要覆盖的数值（和 JSON 配置 MOD 同一套键名）
  TARGETS   可选，新增标的；每项 {"id", "name", "read"}，read() 返回 0~100 的浮点数
  on_xxx()  可选，钩子函数（见 MOD设计规范.md）
"""

import psutil

MOD_INFO = {
    "id": "disk_target",
    "name": "磁盘标的",
    "version": "1.0",
    "author": "官方示例",
    "description": "把磁盘使用率当成第四只股票，喜欢换标的的可以试试",
}

CONFIG = {
    # 加个标的会分散注意力，稍微松一点手续费平衡一下
    "fee_rate": 0.008,
}


def read_disk():
    """返回磁盘使用率（0~100）。读不到就返回 None，游戏会自动跳过。"""
    try:
        return float(psutil.disk_usage("/").percent)
    except Exception:
        return None


TARGETS = [
    {"id": "disk", "name": "磁盘 使用率", "read": read_disk},
]


def on_game_start(ctx):
    """游戏开始时的钩子：可以在这里做初始化

    注意：游戏用 pythonw 启动时没有控制台，print 会报错，所以这里不打印。
    """
    _ = read_disk()


def on_after_trade(ctx):
    """每笔成交后调用，ctx 是完整状态字典"""
    if ctx.get("shares", 0) == 0 and ctx.get("cash", 0) < 1000:
        pass  # 想加提示可以在这里改 ctx 或改窗口标题
