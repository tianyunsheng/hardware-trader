# -*- coding: utf-8 -*-
"""defaults.py —— 全部默认数值（MOD 可以覆盖这里的键）"""

DEFAULTS = {
    # ---------- 资金 / 交易 ----------
    "initial_money": 10000.0,     # 初始资金
    "fee_rate": 0.01,             # 手续费率 1%
    "min_fee": 1.0,               # 最低手续费 1 元

    # ---------- 股价 ----------
    "price_multiplier": 2.0,      # 股价 = 显示占用率 × 2
    "usage_cap": 1000.0,          # 占用率上限 1000%（= 股价 2000 封顶）
    "price_cap": 2000.0,          # 股价封顶（与 usage_cap 对应）

    # ---------- 随机浮动（核心玩法） ----------
    "up_step": [1.0, 10.0],       # 向上：随机 +1~10 个百分点
    "down_step": [1.0, 5.0],      # 向下：随机 -1~5 个百分点
    "up_probability": 0.5,        # 上下方向概率（0.5 = 各一半）

    # ---------- 胜负 ----------
    "win_asset": 50000.0,         # 总资产 ≥ 此值胜利

    # ---------- 刷新 ----------
    "refresh_interval": 5000,     # 毫秒，默认 5 秒
    "interval_options": [1000, 3000, 5000, 10000],
    "sample_interval": 0.5,       # 硬件采样窗口（秒）
    "ema_alpha": 0.5,             # 真实值平滑系数
    "history_limit": 200,         # 历史价格保留条数
    "chart_points": 30,           # 走势图显示点数

    # ---------- 其他 ----------
    "color_scheme": "green_up",   # green_up=涨绿跌红；red_up=涨红跌绿
    "demo_mode": False,           # 演示模式：默认关闭，开启时界面有黄色角标
}
