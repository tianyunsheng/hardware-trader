# -*- coding: utf-8 -*-
"""
main.py —— 硬件操盘手 v1.0 主程序

界面全部由 ui_canvas.GlassUI 自绘；本文件只管：数据采集、游戏循环、MOD、存档、窗口。

启动：python main.py
"""

import json
import os
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

from defaults import DEFAULTS
from game_core import GameCore, Target
from hardware import HardwareMonitor
from mod_loader import ModManager
from ui_canvas import GlassUI

BG = "#070b12"
FONT = "Microsoft YaHei UI"
PANEL2 = "#131f30"
LINE = "#1b2a3d"
TEXT = "#e9f1fb"
MUTED = "#7c8da6"
ACCENT = "#2ee6b0"
DOWN = "#ff5f6d"


def base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


BASE = base_dir()
MOD_DIR = os.path.join(BASE, "mods")
SAVE_PATH = os.path.join(BASE, "save.json")


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("硬件操盘手 v1.0")
        self.geometry("1200x800")
        self.minsize(1020, 700)
        self.configure(bg=BG)

        # ---------- 数据层 ----------
        self.cfg = dict(DEFAULTS)
        self.hw = HardwareMonitor(sample_interval=float(self.cfg["sample_interval"]),
                                 ema_alpha=float(self.cfg["ema_alpha"]))
        self.mods = ModManager(MOD_DIR, DEFAULTS, log=self._mod_log)
        self.mods.scan()
        try:
            self.mods.load()
            self.cfg = dict(self.mods.cfg)
        except Exception:
            self.cfg = dict(DEFAULTS)

        self.readings = {}
        self._pending = None
        self.sampling = False
        self.paused = False
        self.interval = int(self.cfg["refresh_interval"])
        self.next_at = time.time() + self.interval / 1000.0
        self.logs = []
        self.qty_var = tk.StringVar(value="10")

        self.targets = {}
        self._build_targets()
        self.core = GameCore(self.cfg, self.targets)
        self.load_save()

        # ---------- 界面 ----------
        self.ui = GlassUI(self)
        self.ui.set_state(self.core.state())
        self.bind("<space>", self._on_space)
        self.bind("<Escape>", self._on_esc)

        self.add_log("游戏启动 · MOD 共 %d 个，启用 %d 个" % (
            len(self.mods.mods), sum(1 for m in self.mods.mods if m.enabled)))
        if self.mods.conflicts:
            self.add_log("检测到 %d 处 MOD 冲突，可在 MOD 管理里查看" % len(self.mods.conflicts), "warn")
        for f, reason in self.mods.errors:
            self.add_log("MOD 加载失败：%s → %s" % (f, reason), "down")
        self.mods.call("on_game_start", {"cash": self.core.cash, "target": self.core.current})

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(120, self.loop)
        self.sample_once()
        self.after(700, self._auto_tutorial)

    # ================================================================ 数据
    def _build_targets(self):
        self.targets = {}
        names = self.hw.detect()
        base = {"cpu": 20.0, "ram": 45.0, "gpu": 15.0}
        try:
            first = self.hw.read_all()
            self.readings = first
        except Exception:
            first = {}
        for key, name in names.items():
            b = first.get(key)
            self.targets[key] = Target(key, name, b if b is not None else base.get(key, 10.0), self.cfg)
        for key, name, read_fn in self.mods.extra_targets:
            b = 10.0
            try:
                if read_fn:
                    v = read_fn()
                    b = float(v) if v is not None else 10.0
            except Exception:
                b = 10.0
            self.targets[key] = Target(key, name, b, self.cfg)

    def sample_once(self):
        """后台线程只读数据写属性，主线程取走（tkinter 不能跨线程调用）"""
        if self.sampling:
            return
        self.sampling = True

        def work():
            try:
                data = self.hw.read_all()
            except Exception:
                data = {}
            self._pending = data or {}

        threading.Thread(target=work, daemon=True).start()

    def _drain_pending(self):
        if self._pending is not None:
            self.readings = self._pending
            self._pending = None
            self.sampling = False

    # ================================================================ 存档
    def load_save(self):
        try:
            if os.path.exists(SAVE_PATH):
                with open(SAVE_PATH, "r", encoding="utf-8") as f:
                    self.core.load(json.load(f))
        except Exception:
            try:
                os.replace(SAVE_PATH, SAVE_PATH + ".bak")
            except Exception:
                pass

    def save_game(self):
        try:
            with open(SAVE_PATH, "w", encoding="utf-8") as f:
                json.dump(self.core.dump(), f, ensure_ascii=False)
        except Exception:
            pass

    def _mod_log(self, msg):
        pass

    # ================================================================ 主循环
    def loop(self):
        try:
            self._drain_pending()
            now = time.time()
            remain = max(0.0, self.next_at - now)
            span = self.interval / 1000.0
            self.ui.set_countdown(remain, 1.0 - remain / span if span else 1.0)
            if not self.paused and self.ui.modal is None and remain <= 0:
                self.next_at = now + span
                self.do_tick()
        except Exception:
            pass
        self.after(120, self.loop)

    def do_tick(self):
        try:
            self.core.tick(self.readings)
            self.sample_once()
            self.mods.call("on_price_update", self.core.state())
            st = self.core.state()
            self.ui.set_state(st)
            self.add_log("第 %d 次 · %s 基准 %.1f%% %s → 显示 %.1f%% / 股价 %.1f" % (
                st["ticks"], st["name"], st["base"],
                ("%+.1f" % st["step"]) if st["step"] else "—", st["usage"], st["price"]))
            self.check_end()
        except Exception as e:
            self.add_log("刷新异常：%s" % e, "down")

    # ================================================================ 操作
    def set_interval(self, ms):
        self.interval = int(ms)
        self.next_at = time.time() + self.interval / 1000.0
        self.add_log("刷新间隔 → %d 秒" % (ms // 1000))

    def toggle_pause(self):
        self.paused = not self.paused
        if not self.paused:
            self.next_at = time.time() + self.interval / 1000.0
        self.add_log("已暂停" if self.paused else "已继续", "warn")
        self.ui.touch()

    def switch_target(self, key):
        if key == self.core.current:
            return
        self.core.switch(key)
        self.ui.set_state(self.core.state())
        self.add_log("切换标的 → %s" % self.core.target.name)

    def set_qty(self, val):
        if val == -1:
            self.qty_var.set(str(max(1, self.core.max_buy())))
        else:
            self.qty_var.set(str(val))

    def do_buy(self):
        try:
            qty = int(float(self.qty_var.get() or 0))
        except Exception:
            self.add_log("买入失败：股数必须是整数", "down")
            return
        if not self.mods.call("on_before_trade", {"side": "buy", "qty": qty}):
            return
        ok, msg = self.core.buy(qty)
        self.add_log(msg, "up" if ok else "down")
        if ok:
            self.mods.call("on_after_trade", self.core.state())
        self.ui.set_state(self.core.state())
        self.check_end()

    def do_sell(self):
        try:
            qty = int(float(self.qty_var.get() or 0))
        except Exception:
            self.add_log("卖出失败：股数必须是整数", "down")
            return
        if not self.mods.call("on_before_trade", {"side": "sell", "qty": qty}):
            return
        ok, msg = self.core.sell(qty)
        self.add_log(msg, "up" if ok else "down")
        if ok:
            self.mods.call("on_after_trade", self.core.state())
        self.ui.set_state(self.core.state())
        self.check_end()

    def confirm_restart(self):
        if messagebox.askyesno("重新开始", "清空当前进度，重新开一局？", parent=self):
            self.restart()

    def restart(self):
        self.core.reset()
        self.ui.set_state(self.core.state())
        self.add_log("新开一局，资金 %.2f" % self.core.cash, "up")

    # ================================================================ 结算
    def check_end(self):
        if self.core.should_prompt_win():
            self.ui.show_end(True)
            self.add_log("★ 挑战成功", "up")
        elif self.core.should_prompt_lose():
            self.ui.show_end(False)
            self.add_log("✖ 破产清算", "down")

    def end_modal(self, restart=False):
        if restart:
            self.restart()
        else:
            self.core.win_dismissed = True
            self.core.lose_dismissed = True
            self.add_log("继续玩：本局不再弹结算", "warn")
        self.next_at = time.time() + self.interval / 1000.0
        self.ui.set_state(self.core.state())

    # ================================================================ 日志
    def add_log(self, msg, tag=None):
        self.logs.append((time.strftime("%H:%M:%S"), msg, tag))
        self.logs = self.logs[-200:]
        if getattr(self, "ui", None):
            self.ui.touch()

    # ================================================================ 教程
    def tutorial_steps(self):
        cur = self.core.current
        return [
            ("card:" + str(cur), "① 先认识「股价」",
             "三张卡片就是三只股票，点一下就能切换。股价 = 显示占用率 × 2，绿框那张是当前标的。"),
            ("price", "② 盯住这个大数字",
             "它每几秒自己变一次：涨了变绿、跌了变红、跌破 0 变紫。低位买入、高位卖出。"),
            ("usage", "③ 每次刷新都是掷骰子",
             "一半概率向上 +1~10 个点，一半概率向下 -1~5 个点。走满 1000% 封顶，往下不设底。"),
            ("interval", "④ 节奏你说了算",
             "1 / 3 / 5 / 10 秒随便切，进度条走完就变一次价。想让它停住，点「暂停」。"),
            ("chart", "⑤ 看走势再下手",
             "曲线往上爬可以拿着，掉头往下就该考虑卖。0 是破位线，2000 是封顶线。"),
            ("asset", "⑥ 这里是你的钱包",
             "总资产到 5 万就赢；现金归零又没有股票，就破产了。"),
            ("qty", "⑦ 填你要买几股",
             "直接输数字，或者点「最大」让它自动算你能买多少（已经算进手续费了）。"),
            ("buy", "⑧ 点这里买入",
             "每笔收 1% 手续费。股价跌破 0 时这个按钮会变灰，点不动。"),
            ("sell", "⑨ 点这里卖出",
             "涨了就卖，差价进现金。破位时按 0 结算，别硬扛。"),
            ("log", "⑩ 每笔操作都有记录",
             "基准、浮动、成交价全写在这。教程结束，去玩吧！"),
        ]

    def start_tutorial(self):
        self.ui.start_tutorial(self.tutorial_steps())

    def on_tutorial_end(self):
        self.add_log("新手教程已结束，祝你好运", "up")

    def _auto_tutorial(self):
        try:
            flag = os.path.join(BASE, "tutorial_done.flag")
            if not os.path.exists(flag) and self.core.ticks == 0:
                self.start_tutorial()
        except Exception:
            pass

    def _on_space(self, e):
        try:
            if self.focus_get() is self.ui.entry:
                return
        except Exception:
            pass
        if self.ui.modal is None:
            self.toggle_pause()

    def _on_esc(self, e):
        if self.ui.modal is not None:
            self.ui.close_modal()
            self.end_modal(restart=False)

    # ================================================================ MOD 窗口
    def open_mod_window(self):
        top = tk.Toplevel(self)
        top.title("MOD 管理")
        top.configure(bg=BG)
        top.geometry("660x680")
        top.transient(self)

        tk.Label(top, text="MOD 管理", bg=BG, fg=TEXT,
                 font=(FONT, 13, "bold")).pack(anchor="w", padx=16, pady=(14, 2))
        tk.Label(top, text="目录：%s" % MOD_DIR, bg=BG, fg=MUTED,
                 font=(FONT, 8)).pack(anchor="w", padx=16)

        btns = tk.Frame(top, bg=BG)
        btns.pack(side="bottom", fill="x", padx=16, pady=(6, 14))
        for text, cmd, side in (("打开 mods 文件夹", self.open_mods_folder, "left"),
                                ("刷新列表", lambda: (top.destroy(), self.open_mod_window()), "left"),
                                ("关闭", top.destroy, "right")):
            tk.Button(btns, text=text, bg=PANEL2, fg=TEXT, relief="flat", font=(FONT, 8),
                      bd=0, highlightthickness=0, activebackground="#1d2b3a",
                      activeforeground=ACCENT, padx=10, pady=5,
                      command=cmd).pack(side=side, padx=(0, 6))

        if self.mods.conflicts:
            box = tk.Frame(top, bg="#2a1418", highlightbackground=DOWN, highlightthickness=1)
            box.pack(side="bottom", fill="x", padx=16, pady=(0, 8))
            tk.Label(box, text="⚠ 检测到 %d 处 MOD 冲突（后加载的覆盖先加载的）" % len(self.mods.conflicts),
                     bg="#2a1418", fg="#ffb3b9",
                     font=(FONT, 10, "bold")).pack(anchor="w", padx=12, pady=(8, 4))
            holder = tk.Frame(box, bg="#2a1418")
            holder.pack(fill="x", padx=12)
            txt = "\n\n".join(self.mods.conflict_text(c) for c in self.mods.conflicts)
            t = tk.Text(holder, height=min(7, 2 + 3 * len(self.mods.conflicts)), bg="#1d0e12",
                        fg="#d6c3c6", font=(FONT, 8), relief="flat", wrap="word",
                        cursor="arrow", highlightthickness=0, bd=0)
            sb = tk.Scrollbar(holder, command=t.yview)
            t.config(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            t.pack(side="left", fill="x", expand=True)
            t.insert("1.0", txt)
            t.config(state="disabled")

            fix = tk.Frame(box, bg="#2a1418")
            fix.pack(fill="x", padx=12, pady=(8, 10))
            tk.Label(fix, text="修复方案：", bg="#2a1418", fg="#c9a7ac",
                     font=(FONT, 8)).pack(side="left")
            tk.Button(fix, text="A 按顺序覆盖", bg=ACCENT, fg="#03150f", relief="flat",
                      font=(FONT, 8), bd=0, highlightthickness=0,
                      command=lambda: (self.add_log("冲突处理：后加载的生效"),
                                       top.destroy())).pack(side="left", padx=3)
            tk.Button(fix, text="B 禁用一个", bg=PANEL2, fg=TEXT, relief="flat", font=(FONT, 8),
                      bd=0, highlightthickness=0,
                      command=lambda: self.add_log("冲突处理：关掉其中一个再重开", "warn")).pack(side="left", padx=3)
            tk.Button(fix, text="C 退出手动改", bg=PANEL2, fg=TEXT, relief="flat", font=(FONT, 8),
                      bd=0, highlightthickness=0, command=self.on_close).pack(side="left", padx=3)

        listbox = tk.Frame(top, bg=BG)
        listbox.pack(fill="both", expand=True, padx=16, pady=(10, 0))
        for m in self.mods.mods:
            row = tk.Frame(listbox, bg=PANEL2, highlightbackground=LINE, highlightthickness=1)
            row.pack(fill="x", pady=3)
            btn = tk.Button(row, text="已启用" if m.enabled else "已禁用",
                            bg=ACCENT if m.enabled else "#2a3442",
                            fg="#03150f" if m.enabled else MUTED, relief="flat",
                            font=(FONT, 8), width=8, bd=0, highlightthickness=0,
                            command=(lambda mm=m: self.toggle_mod(mm, None)))
            btn.pack(side="right", padx=10, pady=8)
            m._btn = btn
            inner = tk.Frame(row, bg=PANEL2)
            inner.pack(side="left", fill="x", expand=True, padx=12, pady=8)
            tk.Label(inner, text=m.name, bg=PANEL2, fg=TEXT,
                     font=(FONT, 10, "bold")).pack(anchor="w")
            desc = m.description or ("配置文件" if m.type == "config" else "功能模块")
            if m.error:
                desc += "　［加载失败：%s］" % m.error
            tk.Label(inner, text="%s · v%s · %s" % (m.file, m.version, desc), bg=PANEL2,
                     fg=DOWN if m.error else MUTED, font=(FONT, 8), wraplength=470,
                     justify="left").pack(anchor="w")

    def toggle_mod(self, mod, btn=None):
        mod.enabled = not mod.enabled
        self.mods.set_enabled(mod.id, mod.enabled)
        try:
            b = btn or getattr(mod, "_btn", None)
            if b:
                b.config(text="已启用" if mod.enabled else "已禁用",
                         bg=ACCENT if mod.enabled else "#2a3442",
                         fg="#03150f" if mod.enabled else MUTED)
        except Exception:
            pass
        self.add_log("MOD %s %s（重启后生效）" % (mod.file, "已启用" if mod.enabled else "已禁用"), "warn")

    def open_mods_folder(self):
        try:
            if sys.platform.startswith("win"):
                os.startfile(MOD_DIR)
            elif sys.platform == "darwin":
                os.system('open "%s"' % MOD_DIR)
            else:
                os.system('xdg-open "%s"' % MOD_DIR)
        except Exception:
            self.add_log("无法打开 mods 文件夹", "down")

    # ================================================================ 关闭
    def on_close(self):
        try:
            self.save_game()
        except Exception:
            pass
        try:
            open(os.path.join(BASE, "tutorial_done.flag"), "w").close()
        except Exception:
            pass
        try:
            self.mods.call("on_game_end", {"result": "quit", "asset": self.core.total_asset})
        except Exception:
            pass
        self.destroy()


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
