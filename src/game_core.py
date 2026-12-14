# -*- coding: utf-8 -*-
"""
game_core.py —— 纯规则运算，不含任何界面代码

规则：
  1. 显示占用率 = 真实占用率 + 累计偏移
  2. 每次刷新掷一次方向：向上随机 +1~10 个百分点，或向下随机 -1~5 个百分点
  3. 向上封顶 1000%（股价 2000），向下不设下限
  4. 股价 = 显示占用率 × 2；股价 ≤ 0 时禁止买入，卖出按 0 结算
  5. 只能做多，股数为正整数，买卖都收 1% 手续费（最低 1 元）
"""

import random


class Target:
    """单个可交易标的（CPU / 内存 / GPU / MOD 新增的）"""

    def __init__(self, key, name, base, cfg, rng=None):
        self.key = key
        self.name = name
        self.base = float(base)          # 真实占用率（来自 hardware.py）
        self.off = 0.0                   # 累计随机偏移
        self.usage = float(base)         # 显示占用率 = base + off
        self.prev = round(self.usage * cfg["price_multiplier"], 1)
        self.history = [round(self.usage * cfg["price_multiplier"], 1)]
        self.step_value = 0.0            # 本步涨跌（个百分点），用于界面提示
        self.cfg = cfg
        self.rng = rng or random.Random()

    # ---------------------------------------------------------------- 计算
    @property
    def price(self):
        return round(self.usage * self.cfg["price_multiplier"], 1)

    @property
    def trade_price(self):
        """实际成交价：跌破 0 时按 0 结算"""
        return max(0.0, self.price)

    @property
    def delta(self):
        return round(self.price - self.prev, 1)

    # ---------------------------------------------------------------- 刷新一步
    def step(self, real_usage=None):
        if real_usage is not None:
            try:
                self.base = max(0.0, min(self.cfg["usage_cap"], float(real_usage)))
            except (TypeError, ValueError):
                pass

        up_lo, up_hi = self.cfg["up_step"]
        dn_lo, dn_hi = self.cfg["down_step"]
        if self.rng.random() < self.cfg["up_probability"]:
            delta = self.rng.uniform(up_lo, up_hi)
        else:
            delta = -self.rng.uniform(dn_lo, dn_hi)

        self.step_value = round(delta, 1)
        self.off = round(self.off + delta, 1)
        self.prev = self.price

        usage = self.base + self.off
        cap = self.cfg["usage_cap"]
        if usage > cap:                  # 向上封顶
            usage = cap
            self.off = round(cap - self.base, 1)

        self.usage = round(usage, 1)
        self.history.append(self.price)
        limit = self.cfg["history_limit"]
        if len(self.history) > limit:
            self.history = self.history[-limit:]
        return self.usage


class GameCore:
    """整个游戏的状态机：资金、持仓、刷新、买卖、胜负"""

    def __init__(self, cfg, targets):
        self.cfg = cfg
        self.targets = targets                # dict: key -> Target
        self.current = list(targets.keys())[0] if targets else None
        self.reset()

    # ---------------------------------------------------------------- 重置
    def reset(self):
        self.cash = float(self.cfg["initial_money"])
        self.shares = 0
        self.ticks = 0
        self.fee_paid = 0.0
        self.win_shown = False
        self.win_dismissed = False
        self.lose_shown = False
        self.lose_dismissed = False
        for t in self.targets.values():
            t.off = 0.0
            t.usage = t.base
            t.prev = round(t.usage * self.cfg["price_multiplier"], 1)
            t.history = [round(t.usage * self.cfg["price_multiplier"], 1)]

    # ---------------------------------------------------------------- 标的
    @property
    def target(self):
        return self.targets.get(self.current)

    def switch(self, key):
        if key in self.targets:
            self.current = key
            return True
        return False

    def add_target(self, target):
        self.targets[target.key] = target
        if self.current is None:
            self.current = target.key

    # ---------------------------------------------------------------- 刷新
    def tick(self, readings=None):
        """readings: {'cpu': 12.3, 'ram': 60.1, 'gpu': None}"""
        readings = readings or {}
        self.ticks += 1
        for key, t in self.targets.items():
            t.step(readings.get(key))
        return self.state()

    # ---------------------------------------------------------------- 交易
    def fee_of(self, amount):
        return max(self.cfg["min_fee"], amount * self.cfg["fee_rate"])

    def max_buy(self):
        t = self.target
        if t is None or t.price <= 0:
            return 0
        p = t.price
        q = int(self.cash / (p * (1 + self.cfg["fee_rate"])))
        while q > 0 and q * p + self.fee_of(q * p) > self.cash + 1e-9:
            q -= 1
        return max(0, q)

    def buy(self, qty):
        t = self.target
        if t is None:
            return False, "当前没有可交易标的"
        if t.price <= 0:
            return False, "股价 %.1f 已跌破 0，禁止买入" % t.price
        try:
            qty = int(qty)
        except (TypeError, ValueError):
            return False, "股数必须是整数"
        if qty <= 0:
            return False, "股数必须大于 0"
        amount = t.price * qty
        fee = self.fee_of(amount)
        if self.cash < amount + fee:
            return False, "资金不足：需要 %.2f，现金 %.2f" % (amount + fee, self.cash)
        self.cash -= amount + fee
        self.shares += qty
        self.fee_paid += fee
        return True, "买入 %d 股 @%.1f，手续费 %.2f，余额 %.2f" % (qty, t.price, fee, self.cash)

    def sell(self, qty):
        t = self.target
        if t is None:
            return False, "当前没有可交易标的"
        try:
            qty = int(qty)
        except (TypeError, ValueError):
            return False, "股数必须是整数"
        if qty <= 0:
            return False, "股数必须大于 0"
        if qty > self.shares:
            return False, "持仓不足：当前只有 %d 股" % self.shares
        price = t.trade_price
        amount = price * qty
        fee = self.fee_of(amount)
        income = max(0.0, amount - fee)
        self.cash += income
        self.shares -= qty
        self.fee_paid += fee
        extra = "（破位按 0 结算）" if t.price < 0 else ""
        return True, "卖出 %d 股 @%.1f%s，到账 %.2f" % (qty, price, extra, income)

    # ---------------------------------------------------------------- 结算
    @property
    def market_value(self):
        t = self.target
        return round(self.shares * (t.trade_price if t else 0.0), 2)

    @property
    def total_asset(self):
        return round(self.cash + self.market_value, 2)

    @property
    def profit(self):
        return round(self.total_asset - self.cfg["initial_money"], 2)

    @property
    def is_win(self):
        return self.total_asset >= self.cfg["win_asset"]

    @property
    def is_bankrupt(self):
        return self.cash < 1 and self.shares == 0

    def should_prompt_win(self):
        """胜利只弹一次；选了继续玩就不再弹"""
        if self.win_dismissed or self.win_shown:
            return False
        if self.is_win:
            self.win_shown = True
            return True
        return False

    def should_prompt_lose(self):
        if self.lose_dismissed or self.lose_shown:
            return False
        if self.is_bankrupt:
            self.lose_shown = True
            return True
        return False

    # ---------------------------------------------------------------- 存档
    def dump(self):
        return {
            "cash": self.cash,
            "shares": self.shares,
            "ticks": self.ticks,
            "fee_paid": self.fee_paid,
            "current": self.current,
            "targets": {
                k: {"base": t.base, "off": t.off, "usage": t.usage, "history": t.history[-200:]}
                for k, t in self.targets.items()
            },
            "win_shown": self.win_shown, "win_dismissed": self.win_dismissed,
            "lose_shown": self.lose_shown, "lose_dismissed": self.lose_dismissed,
        }

    def load(self, data):
        try:
            self.cash = float(data.get("cash", self.cash))
            self.shares = int(data.get("shares", 0))
            self.ticks = int(data.get("ticks", 0))
            self.fee_paid = float(data.get("fee_paid", 0))
            if data.get("current") in self.targets:
                self.current = data["current"]
            for k, td in (data.get("targets") or {}).items():
                if k in self.targets:
                    t = self.targets[k]
                    t.base = float(td.get("base", t.base))
                    t.off = float(td.get("off", 0))
                    t.usage = float(td.get("usage", t.base))
                    t.history = list(td.get("history") or t.history)[-200:]
            self.win_shown = bool(data.get("win_shown", False))
            self.win_dismissed = bool(data.get("win_dismissed", False))
            self.lose_shown = bool(data.get("lose_shown", False))
            self.lose_dismissed = bool(data.get("lose_dismissed", False))
            return True
        except Exception:
            return False

    # ---------------------------------------------------------------- 状态
    def state(self):
        t = self.target
        return {
            "cash": self.cash,
            "shares": self.shares,
            "market_value": self.market_value,
            "total": self.total_asset,
            "profit": self.profit,
            "ticks": self.ticks,
            "usage": t.usage if t else 0.0,
            "base": t.base if t else 0.0,
            "off": t.off if t else 0.0,
            "step": t.step_value if t else 0.0,
            "price": t.price if t else 0.0,
            "price_prev": t.prev if t else 0.0,
            "name": t.name if t else "--",
        }
