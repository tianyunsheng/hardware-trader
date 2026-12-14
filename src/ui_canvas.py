# -*- coding: utf-8 -*-
"""
ui_canvas.py —— 全自绘界面（Canvas 绘制，不用任何原生控件外观）

为什么要自绘：
  1. tkinter 原生按钮/输入框在 Windows 上是白色 3D 边，跟深色主题格格不入
  2. 自绘可以做圆角卡片、发光描边、渐变背景、数字滚动这些"灵动"的效果
  3. 所有平台长得一样，方便预览与截图

分层：
  bg 层（背景渐变 + 点阵）只在窗口尺寸变化时重画；
  ui 层（卡片、文字、曲线）每次数据变化重画；
  cd 层（倒计时条）单独重画，避免频繁全量刷新吃掉 CPU 影响游戏数值。
"""

import math
import time
import tkinter as tk

FONT = "Microsoft YaHei UI"
NUM = "Segoe UI"

C = {
    "bg": "#070b12",
    "bg2": "#0a1524",
    "card": "#0f1826",
    "card2": "#131f30",
    "card_on": "#10241f",
    "line": "#1b2a3d",
    "line_soft": "#162233",
    "text": "#e9f1fb",
    "muted": "#7c8da6",
    "dim": "#4f6076",
    "accent": "#2ee6b0",
    "accent_dim": "#0f6b56",
    "up": "#3ddc84",
    "down": "#ff5f6d",
    "warn": "#ffc857",
    "purple": "#b18cff",
}


# ---------------------------------------------------------------- 绘图小工具
def _hx(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _rgb(t):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(v))) for v in t)


def mix(c1, c2, t):
    a, b = _hx(c1), _hx(c2)
    return _rgb(tuple(a[i] + (b[i] - a[i]) * t for i in range(3)))


def rr(cv, x0, y0, x1, y1, r=12, **kw):
    """圆角矩形（用平滑多边形模拟，跨平台一致）"""
    r = max(0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    pts = [
        x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r,
        x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
        x0, y1, x0, y1 - r, x0, y0 + r, x0, y0,
    ]
    return cv.create_polygon(pts, smooth=True, **kw)


class GlassUI:
    def __init__(self, app):
        self.app = app
        self.cv = tk.Canvas(app, bg=C["bg"], highlightthickness=0, bd=0, takefocus=1)
        self.cv.pack(fill="both", expand=True)

        self.state = None
        self.zones = []            # [(name, x0, y0, x1, y1)]
        self.zone_rect = {}
        self.hover = None
        self.pressed = None
        self.tut = None
        self.modal = None
        self.cd = (0.0, 1.0)
        self.cd_rect = None
        self.flash = {}
        self.anim_v = {"price": 0.0, "usage": 0.0}
        self.anim_t = {"price": 0.0, "usage": 0.0}
        self.anim_on = False
        self._size = (0, 0)

        self.qty_var = app.qty_var
        self.entry = tk.Entry(self.cv, textvariable=self.qty_var, bg=C["card2"], fg=C["text"],
                              insertbackground=C["accent"], relief="flat", bd=0,
                              justify="center", font=(NUM, 17, "bold"))
        self.entry.configure(highlightthickness=0)

        self.cv.bind("<Configure>", self._on_configure)
        self.cv.bind("<Motion>", self._on_motion)
        self.cv.bind("<Button-1>", self._on_click)
        self.cv.bind("<ButtonRelease-1>", self._on_release)
        self.cv.bind("<Leave>", self._on_leave)

    # ================================================================ 对外
    def set_state(self, st):
        if not st:
            return
        first = self.state is None
        self.state = st
        self.anim_t["price"] = float(st["price"])
        self.anim_t["usage"] = float(st["usage"])
        if first:
            self.anim_v["price"] = self.anim_t["price"]
            self.anim_v["usage"] = self.anim_t["usage"]
        self.flash[st.get("name", "?")] = time.time()
        self._anim_start()

    def touch(self):
        self.draw()

    def set_countdown(self, remain, ratio):
        self.cd = (remain, ratio)
        self._draw_cd()

    # ================================================================ 动画
    def _anim_start(self):
        if self.anim_on:
            return
        self.anim_on = True
        self.cv.after(16, self._anim_tick)

    def _anim_tick(self):
        done = True
        for k in ("price", "usage"):
            cur = self.anim_v[k]
            tgt = self.anim_t[k]
            nv = cur + (tgt - cur) * 0.28
            if abs(tgt - nv) < 0.08:
                nv = tgt
            else:
                done = False
            self.anim_v[k] = nv
        self.draw()
        if done:
            self.anim_on = False
        else:
            self.cv.after(24, self._anim_tick)

    # ================================================================ 布局
    def _layout(self):
        w = max(960, self.cv.winfo_width())
        h = max(660, self.cv.winfo_height())
        m = 18
        self.W, self.H, self.M = w, h, m

        self.r_top = (m, 12, w - m, 58)

        keys = list(self.app.targets.keys())
        n = max(1, len(keys))
        gap = 12
        cw = (w - 2 * m - gap * (n - 1)) / n
        cy, chh = 72, 138
        self.r_cards = []
        for i, k in enumerate(keys):
            x0 = m + i * (cw + gap)
            self.r_cards.append((k, x0, cy, x0 + cw, cy + chh))

        my = cy + chh + 14
        rw = 340
        lx0, lx1 = m, w - m - rw - 14
        rx0, rx1 = lx1 + 14, w - m
        self.r_price = (lx0, my, lx1, my + 184)
        self.r_chart = (lx0, my + 196, lx1, h - 36)
        self.r_asset = (rx0, my, rx1, my + 192)
        self.r_order = (rx0, my + 204, rx1, my + 204 + 172)
        self.r_log = (rx0, my + 388, rx1, h - 36)
        self.r_footer = (m, h - 30, w - m, h - 8)

    # ================================================================ 绘制入口
    def draw(self):
        self._layout()
        w, h = self.W, self.H
        if (w, h) != self._size:
            self._size = (w, h)
            self._draw_bg()
        self.cv.delete("ui")
        self.zones = []
        self.zone_rect = {}

        self._draw_topbar()
        self._draw_cards()
        self._draw_price()
        self._draw_chart()
        self._draw_asset()
        self._draw_order()
        self._draw_log()
        self._draw_footer()
        self._draw_cd()

        if self.tut:
            try:
                self.entry.place_forget()
            except Exception:
                pass
            self._draw_tut()
        elif self.modal:
            try:
                self.entry.place_forget()
            except Exception:
                pass
            self._draw_modal()

    def _T(self, *tag):
        return ("ui",) + tag

    def _txt(self, x, y, s, size=11, color=None, anchor="w", bold=False, num=False, width=None, tags=()):
        font = ((NUM if num else FONT), size, "bold") if bold else ((NUM if num else FONT), size)
        return self.cv.create_text(x, y, text=s, fill=color or C["text"], anchor=anchor,
                                   font=font, width=width, tags=self._T(*tags))

    def _zone(self, name, x0, y0, x1, y1):
        self.zones.append((name, x0, y0, x1, y1))
        self.zone_rect[name] = (x0, y0, x1, y1)

    # ================================================================ 背景
    def _draw_bg(self):
        cv = self.cv
        cv.delete("bg")
        w, h = self.W, self.H
        steps = 26
        for i in range(steps):
            t = i / (steps - 1)
            y0 = int(h * i / steps)
            y1 = int(h * (i + 1) / steps) + 1
            cv.create_rectangle(0, y0, w, y1, fill=mix(C["bg2"], C["bg"], t ** 0.7),
                                outline="", tags=("bg",))
        # 顶部一抹极淡的青光
        for i in range(10):
            t = i / 9
            cv.create_rectangle(0, 0, w, 90 + i * 14, fill="", outline="",
                                tags=("bg",))
        # 点阵
        step = 44
        dot = "#101b2a"
        for y in range(96, h, step):
            for x in range(28, w, step):
                cv.create_rectangle(x, y, x + 2, y + 2, fill=dot, outline="", tags=("bg",))

    # ================================================================ 顶栏
    def _draw_topbar(self):
        x0, y0, x1, y1 = self.r_top
        cv = self.cv
        # logo 光点
        cv.create_oval(x0 + 8, y0 + 20, x0 + 18, y0 + 30, fill=C["accent"],
                       outline=mix(C["accent"], C["bg"], 0.5), tags=self._T())
        self._txt(x0 + 26, y0 + 25, "硬件操盘手", 15, C["text"], anchor="w", bold=True)
        # 版本 chip
        cv_x = x0 + 132
        rr(cv, cv_x, y0 + 15, cv_x + 42, y0 + 35, 8, fill="#16232f", outline="", tags=self._T())
        self._txt(cv_x + 21, y0 + 25, "v1.0", 8, C["muted"], anchor="center")

        ticks = self.state["ticks"] if self.state else 0
        self._txt(x0 + 190, y0 + 25, "已刷新 %d 次" % ticks, 10, C["dim"], anchor="w")

        # 刷新间隔分段控件
        sx = x0 + 310
        opts = self.app.cfg["interval_options"]
        seg_w = 50
        rr(cv, sx - 4, y0 + 12, sx + seg_w * len(opts) + 4, y0 + 38, 13,
           fill="#0e1a28", outline=C["line"], width=1, tags=self._T())
        self._zone("interval", sx - 6, y0 + 8, sx + seg_w * len(opts) + 6, y0 + 42)
        for i, ms in enumerate(opts):
            px0 = sx + i * seg_w
            on = int(self.app.interval) == int(ms)
            hov = self.hover == "itv%d" % i
            if on:
                rr(cv, px0, y0 + 14, px0 + seg_w, y0 + 36, 11, fill=C["accent_dim"],
                   outline="", tags=self._T())
            elif hov:
                rr(cv, px0, y0 + 14, px0 + seg_w, y0 + 36, 11, fill="#18283a",
                   outline="", tags=self._T())
            self._txt(px0 + seg_w / 2, y0 + 25, "%d 秒" % (ms // 1000), 9,
                      C["text"] if on else C["muted"], anchor="center",
                      bold=on)
            self._zone("itv%d" % i, px0, y0 + 14, px0 + seg_w, y0 + 36)

        # 暂停
        bx = sx + seg_w * len(opts) + 14
        paused = self.app.paused
        hov = self.hover == "pause"
        rr(cv, bx, y0 + 12, bx + 74, y0 + 38, 13,
           fill="#3a2f13" if paused else ("#18283a" if hov else "#0e1a28"),
           outline=C["warn"] if paused else C["line"], width=1, tags=self._T())
        self._txt(bx + 37, y0 + 25, "▶ 继续" if paused else "⏸ 暂停", 9,
                  C["warn"] if paused else C["muted"], anchor="center")
        self._zone("pause", bx, y0 + 12, bx + 74, y0 + 38)

        # 倒计时
        self.cd_rect = (bx + 88, y0 + 21, bx + 218, y0 + 29)

        # 右侧图标按钮
        btn = 34
        rx = x1 - btn
        self._icon_btn(rx, y0 + 7, btn, "?", "tut")
        self._zone("tut", rx, y0 + 7, rx + btn, y0 + 7 + btn)
        rx -= btn + 8
        self._icon_btn(rx, y0 + 7, btn, "◈", "mods")
        self._zone("mods", rx, y0 + 7, rx + btn, y0 + 7 + btn)
        rx -= btn + 8
        self._icon_btn(rx, y0 + 7, btn, "↻", "restart")
        self._zone("restart", rx, y0 + 7, rx + btn, y0 + 7 + btn)

    def _icon_btn(self, x, y, size, glyph, name):
        hov = self.hover == name
        rr(self.cv, x, y, x + size, y + size, 10,
           fill="#18283a" if hov else "#0f1a28", outline=C["line"], width=1, tags=self._T())
        self._txt(x + size / 2, y + size / 2 + 1, glyph, 13,
                  C["accent"] if hov else C["muted"], anchor="center", bold=True)

    # ================================================================ 行情卡
    def _draw_cards(self):
        cv = self.cv
        now = time.time()
        for (key, x0, y0, x1, y1) in self.r_cards:
            t = self.app.targets[key]
            on = key == self.app.core.current
            hov = self.hover == "card:" + key

            fl = self.flash.get(t.name, 0)
            k = max(0.0, 1 - (now - fl) / 0.45) if fl else 0.0
            base = C["card_on"] if on else (C["card2"] if hov else C["card"])
            up = t.price >= t.prev
            flash_col = mix(base, C["up"] if up else C["down"], 0.10 * k)
            fill = mix(base, flash_col, 1)

            if on:
                for i in (2, 1):
                    rr(cv, x0 - i, y0 - i, x1 + i, y1 + i, 16 + i,
                       fill="", outline=mix(C["accent"], C["bg"], 0.72 + i * 0.07),
                       width=1, tags=self._T())
            rr(cv, x0, y0, x1, y1, 16, fill=fill,
               outline=C["accent"] if on else C["line"], width=2 if on else 1, tags=self._T())

            # 名称 + 状态角标
            self._txt(x0 + 16, y0 + 22, t.name, 11, C["muted"] if not on else "#9fb4c9")
            st_txt, st_col = "●", C["accent"] if on else C["dim"]
            if t.usage >= self.app.cfg["usage_cap"] - 0.5:
                st_txt, st_col = "封顶", C["down"]
            elif t.usage < 0:
                st_txt, st_col = "破位", C["purple"]
            self._txt(x1 - 16, y0 + 22, st_txt, 9, st_col, anchor="e", bold=True)

            # 股价
            pcol = C["purple"] if t.price < 0 else (C["down"] if t.usage >= 999 else
                                                   (C["text"] if not on else "#eafff8"))
            self._txt(x0 + 16, y0 + 52, "%.1f" % t.price, 24, pcol, bold=True, num=True)
            self._txt(x0 + 16, y0 + 74, "显示 %.1f%%   ·   基准 %.1f%%" % (t.usage, t.base),
                      8, C["dim"])

            # sparkline
            hist = t.history[-26:]
            if len(hist) > 2:
                gx0, gy0 = x0 + 16, y0 + 86
                gx1, gy1 = x1 - 16, y1 - 14
                lo, hi = min(hist), max(hist)
                if hi - lo < 2:
                    mid = (hi + lo) / 2
                    lo, hi = mid - 1, mid + 1
                else:
                    pad_ = (hi - lo) * 0.15
                    lo, hi = lo - pad_, hi + pad_
                pts = []
                for i, v in enumerate(hist):
                    px = gx0 + (gx1 - gx0) * i / (len(hist) - 1)
                    py = gy1 - (gy1 - gy0) * (v - lo) / (hi - lo)
                    pts.extend([px, py])
                col = C["purple"] if t.price < 0 else (C["down"] if t.usage >= 999 else C["accent"])
                area = [gx0, gy1]
                for i, v in enumerate(hist):
                    area.extend([gx0 + (gx1 - gx0) * i / (len(hist) - 1),
                                 gy1 - (gy1 - gy0) * (v - lo) / (hi - lo)])
                area.extend([gx1, gy1])
                cv.create_polygon(*area, fill=mix(fill, col, 0.10), outline="", tags=self._T())
                cv.create_line(*pts, fill=mix(col, C["bg"], 0.35), width=2, smooth=True,
                               tags=self._T())
            self._zone("card:" + key, x0, y0, x1, y1)

    # ================================================================ 大价格卡
    def _draw_price(self):
        st = self.state
        if not st:
            return
        cv = self.cv
        x0, y0, x1, y1 = self.r_price
        rr(cv, x0, y0, x1, y1, 16, fill=C["card"], outline=C["line"], width=1, tags=self._T())

        price = self.anim_v["price"]
        usage = self.anim_v["usage"]
        prev = st.get("price_prev") or 0
        delta = st["price"] - prev
        up = delta >= 0
        dcol = C["up"] if up else C["down"]
        pcol = C["purple"] if price < -0.05 else (C["down"] if usage >= 999 else "#dff8ee")

        # ---- 左：股价 ----
        self._txt(x0 + 24, y0 + 24, "当前股价", 9, C["dim"])
        self._txt(x0 + 86, y0 + 24, "＝ 显示占用率 × 2", 9, mix(C["accent"], C["dim"], 0.5))

        txt = "%.1f" % price
        size = 46 if len(txt) <= 6 else (38 if len(txt) <= 8 else 30)
        self._txt(x0 + 24, y0 + 80, "￥", 15, mix(C["accent"], C["dim"], 0.35), bold=True)
        for dx, dy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            self._txt(x0 + 50 + dx, y0 + 70 + dy, txt, size, mix(pcol, C["bg"], 0.75),
                      bold=True, num=True)
        self._txt(x0 + 50, y0 + 70, txt, size, pcol, bold=True, num=True)

        # 涨跌 chip
        pct = (delta / prev * 100) if prev else 0
        chip = "%s %.1f    %+.1f%%" % ("▲" if up else "▼", abs(delta), pct)
        chip_w = 22 + len(chip) * 7
        cx0, cy0 = x0 + 24, y0 + 104
        rr(cv, cx0, cy0, cx0 + chip_w, cy0 + 26, 13,
           fill=mix(C["bg"], dcol, 0.18), outline=mix(C["bg"], dcol, 0.45), width=1,
           tags=self._T())
        self._txt(cx0 + chip_w / 2, cy0 + 13, chip, 10, dcol, anchor="center", bold=True, num=True)

        # ---- 右：占用率 ----
        rx1 = x1 - 24
        self._txt(rx1, y0 + 24, "显示占用率", 9, C["dim"], anchor="e")
        ucol = C["purple"] if usage < 0 else (C["down"] if usage >= 999 else C["accent"])
        utxt = "%.1f%%" % usage
        for dx, dy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            self._txt(rx1 + dx, y0 + 66 + dy, utxt, 27, mix(ucol, C["bg"], 0.72),
                      anchor="e", bold=True, num=True)
        self._txt(rx1, y0 + 66, utxt, 27, ucol, anchor="e", bold=True, num=True)
        self._txt(rx1, y0 + 96,
                  "基准 %.1f%%  ·  偏移 %+.1f" % (st["base"], st["off"]), 9, C["dim"],
                  anchor="e")

        # ---- 底部：0~cap 进度条 ----
        cap = float(self.app.cfg["usage_cap"])
        ratio = max(0.0, min(1.0, usage / cap)) if cap else 0
        bx0, bx1 = x0 + 24, x1 - 24
        by = y0 + 146
        rr(cv, bx0, by, bx1, by + 8, 4, fill="#0a1420", outline="", tags=self._T())
        for i in range(1, 10):
            px = bx0 + (bx1 - bx0) * i / 10
            cv.create_line(px, by + 1, px, by + 7, fill="#16232f", tags=self._T())
        if ratio > 0.004:
            fill_w = (bx1 - bx0) * ratio
            rr(cv, bx0, by, bx0 + fill_w, by + 8, 4, fill=ucol, outline="", tags=self._T())
            rr(cv, bx0, by, bx0 + fill_w, by + 8, 4, fill=mix(ucol, "#ffffff", 0.18),
               outline="", tags=self._T())
        self._txt(bx0, y0 + 168, "0", 8, C["dim"])
        self._txt(bx1, y0 + 168, "%d%% 封顶" % int(cap), 8, C["down"], anchor="e")
        self._txt((bx0 + bx1) / 2, y0 + 168,
                  "本步 %s" % (("%+.1f 个点" % st["step"]) if st["step"] else "—"),
                  8, C["muted"], anchor="center")

        self._zone("price", x0, y0, x1, y1)
        self._zone("usage", rx1 - 200, y0 + 40, rx1, y0 + 110)

    # ================================================================ 走势图
    def _draw_chart(self):
        cv = self.cv
        t = self.app.core.target
        if t is None:
            return
        x0, y0, x1, y1 = self.r_chart
        rr(cv, x0, y0, x1, y1, 16, fill=C["card"], outline=C["line"], width=1, tags=self._T())

        self._txt(x0 + 18, y0 + 22, "近 30 次刷新", 10, C["muted"])
        # 图例
        lx = x1 - 18
        self._txt(lx, y0 + 22, "封顶 2000", 8, C["down"], anchor="e")
        self._txt(lx - 78, y0 + 22, "破位 0", 8, C["dim"], anchor="e")

        px0, py0 = x0 + 52, y0 + 40
        px1, py1 = x1 - 18, y1 - 22
        hist = t.history[-int(self.app.cfg["chart_points"]):]
        if len(hist) < 2:
            return
        lo = min(min(hist), 0)
        hi = max(max(hist), 200)
        pad = max(20.0, (hi - lo) * 0.12)
        lo, hi = lo - pad, hi + pad
        if hi - lo < 160:
            hi = lo + 160

        def Y(v):
            v = max(lo, min(hi, v))
            return py1 - (py1 - py0) * (v - lo) / (hi - lo)

        def X(i):
            return px0 + (px1 - px0) * i / (len(hist) - 1)

        # 网格
        for i in range(5):
            v = lo + (hi - lo) * i / 4
            y = Y(v)
            cv.create_line(px0, y, px1, y, fill=C["line_soft"], dash=(1, 5), tags=self._T())
            self._txt(px0 - 10, y, "%d" % int(round(v)), 8, C["dim"], anchor="e")
        for i in range(1, 6):
            x = px0 + (px1 - px0) * i / 6
            cv.create_line(x, py0, x, py1, fill="#101a28", dash=(1, 6), tags=self._T())

        col = C["purple"] if t.price < 0 else (C["down"] if t.usage >= 999 else C["accent"])

        # 面积（多层，模拟渐变）
        base_y = Y(max(lo, min(hi, 0)))
        for layer, alpha in ((1.0, 0.10), (0.55, 0.08), (0.25, 0.07)):
            poly = [X(0), base_y]
            for i, v in enumerate(hist):
                yy = Y(v)
                poly.extend([X(i), yy + (base_y - yy) * (1 - layer)])
            poly.extend([X(len(hist) - 1), base_y])
            cv.create_polygon(*poly, fill=mix(C["card"], col, alpha), outline="", tags=self._T())

        # 曲线
        pts = []
        for i, v in enumerate(hist):
            pts.extend([X(i), Y(v)])
        cv.create_line(*pts, fill=mix(col, C["bg"], 0.55), width=5, smooth=True, tags=self._T())
        cv.create_line(*pts, fill=col, width=2, smooth=True, tags=self._T())

        # 0 线 / 2000 线
        if lo < 0 < hi:
            y = Y(0)
            cv.create_line(px0, y, px1, y, fill=mix(C["purple"], C["bg"], 0.55), dash=(4, 5),
                           width=1, tags=self._T())
            self._txt(px1 - 4, y - 9, "0 破位", 8, C["purple"], anchor="e")
        if hi > 2000 > lo:
            y = Y(2000)
            cv.create_line(px0, y, px1, y, fill=mix(C["down"], C["bg"], 0.45), dash=(4, 5),
                           width=1, tags=self._T())
            self._txt(px1 - 4, y - 9, "2000 封顶", 8, C["down"], anchor="e")

        # 末端点 + 数值气泡
        lx_, ly_ = X(len(hist) - 1), Y(hist[-1])
        for r, a in ((9, 0.16), (6, 0.3)):
            cv.create_oval(lx_ - r, ly_ - r, lx_ + r, ly_ + r,
                           fill=mix(C["card"], col, a), outline="", tags=self._T())
        cv.create_oval(lx_ - 4, ly_ - 4, lx_ + 4, ly_ + 4, fill=col, outline=C["card"],
                       width=2, tags=self._T())
        label = "%.1f" % hist[-1]
        bw = 16 + len(label) * 7
        bx = min(lx_ + 10, px1 - bw)
        by = max(py0, ly_ - 30)
        rr(cv, bx, by, bx + bw, by + 22, 8, fill=mix(C["bg"], col, 0.18),
           outline=mix(C["bg"], col, 0.5), width=1, tags=self._T())
        self._txt(bx + bw / 2, by + 11, label, 9, col, anchor="center", bold=True, num=True)
        self._zone("chart", x0, y0, x1, y1)

    # ================================================================ 资产卡
    def _draw_asset(self):
        st = self.state
        if not st:
            return
        cv = self.cv
        x0, y0, x1, y1 = self.r_asset
        rr(cv, x0, y0, x1, y1, 16, fill=C["card"], outline=C["line"], width=1, tags=self._T())
        self._txt(x0 + 18, y0 + 22, "资金概况", 10, C["muted"])

        rows = [
            ("现金", "%.2f" % st["cash"], C["text"]),
            ("持股", "%d 股" % st["shares"], C["text"]),
            ("持仓市值", "%.2f" % st["market_value"], C["text"]),
            ("总资产", "%.2f" % st["total"], C["accent"] if st["total"] >= self.app.cfg["initial_money"] else C["text"]),
            ("累计盈亏", "%+.2f" % st["profit"], C["up"] if st["profit"] >= 0 else C["down"]),
        ]
        for i, (k, v, c) in enumerate(rows):
            ry = y0 + 42 + i * 24
            self._txt(x0 + 18, ry, k, 9, C["dim"])
            self._txt(x1 - 18, ry, v, 11, c, anchor="e", bold=True, num=True)

        # 胜利目标进度
        goal = float(self.app.cfg["win_asset"])
        prog = max(0.0, min(1.0, st["total"] / goal)) if goal else 0
        gy = y0 + 156
        self._txt(x0 + 18, gy, "胜利目标", 8, C["dim"])
        self._txt(x1 - 18, gy, "%.0f / %.0f" % (st["total"], goal), 8, C["muted"], anchor="e",
                  num=True)
        bar_y = y0 + 170
        rr(cv, x0 + 18, bar_y, x1 - 18, bar_y + 6, 3, fill="#0a1420", outline="", tags=self._T())
        if prog > 0.003:
            gcol = C["accent"] if prog < 1 else C["warn"]
            rr(cv, x0 + 18, bar_y, x0 + 18 + (x1 - x0 - 36) * prog, bar_y + 6, 3,
               fill=gcol, outline="", tags=self._T())
        self._zone("asset", x0, y0, x1, y1)

    # ================================================================ 下单卡
    def _draw_order(self):
        cv = self.cv
        x0, y0, x1, y1 = self.r_order
        rr(cv, x0, y0, x1, y1, 16, fill=C["card"], outline=C["line"], width=1, tags=self._T())
        self._txt(x0 + 18, y0 + 22, "下单", 10, C["muted"])
        self._txt(x1 - 18, y0 + 22, "每笔收 1% 手续费", 8, C["dim"], anchor="e")

        # 输入框（真正的 Entry，place 在 canvas 上）
        ex0, ey0, ex1, ey1 = x0 + 18, y0 + 34, x1 - 18, y0 + 72
        rr(cv, ex0, ey0, ex1, ey1, 11, fill=C["card2"], outline=C["line"], width=1, tags=self._T())
        self.entry.place(x=ex0 + 2, y=ey0 + 6, width=ex1 - ex0 - 4, height=ey1 - ey0 - 12)
        self.entry.lift()
        self._zone("qty", ex0, ey0, ex1, ey1)

        # 快捷
        labels = [("10 股", "q10"), ("50 股", "q50"), ("最大", "qmax")]
        bw = (ex1 - ex0 - 16) / 3
        for i, (lab, name) in enumerate(labels):
            bx0 = ex0 + i * (bw + 8)
            hov = self.hover == name
            rr(cv, bx0, y0 + 82, bx0 + bw, y0 + 106, 9,
               fill="#18283a" if hov else C["card2"], outline=C["line"], width=1,
               tags=self._T())
            self._txt(bx0 + bw / 2, y0 + 94, lab, 9,
                      C["accent"] if hov else C["muted"], anchor="center")
            self._zone(name, bx0, y0 + 82, bx0 + bw, y0 + 106)

        # 买 / 卖
        by0, by1 = y0 + 118, y0 + 160
        half = (ex1 - ex0 - 10) / 2
        can_buy = (self.state and self.state["price"] > 0)
        hov = self.hover == "buy"
        bcol = C["accent"] if can_buy else "#2b3a44"
        if can_buy and hov:
            bcol = "#5cf3c8"
        rr(cv, ex0, by0, ex0 + half, by1, 12, fill=bcol, outline="", tags=self._T())
        self._txt(ex0 + half / 2, (by0 + by1) / 2, "买 入", 13,
                  "#03150f" if can_buy else "#5d6c7a", anchor="center", bold=True)
        self._zone("buy", ex0, by0, ex0 + half, by1)

        sx0 = ex0 + half + 10
        hov = self.hover == "sell"
        rr(cv, sx0, by0, ex1, by1, 12, fill="#f25c6b" if hov else "#d9485a",
           outline="", tags=self._T())
        self._txt(sx0 + half / 2, (by0 + by1) / 2, "卖 出", 13, "#fff", anchor="center",
                  bold=True)
        self._zone("sell", sx0, by0, ex1, by1)

    # ================================================================ 日志
    def _draw_log(self):
        cv = self.cv
        x0, y0, x1, y1 = self.r_log
        if y1 - y0 < 60:
            return
        rr(cv, x0, y0, x1, y1, 16, fill=C["card"], outline=C["line"], width=1, tags=self._T())
        self._txt(x0 + 18, y0 + 22, "成交日志", 10, C["muted"])

        max_rows = max(1, int((y1 - y0 - 44) / 21))
        rows = self.app.logs[-max_rows:][::-1]
        if not rows:
            self._txt(x0 + 18, y0 + 52, "还没有记录，先买一手试试", 9, C["dim"])
        for i, (stamp, msg, tag) in enumerate(rows):
            ry = y0 + 44 + i * 21
            col = {"up": C["up"], "down": C["down"], "warn": C["warn"],
                   "purple": C["purple"]}.get(tag, "#8fa2b8")
            cv.create_oval(x0 + 18, ry - 3, x0 + 24, ry + 3,
                           fill=mix(col, C["bg"], 0.45), outline="", tags=self._T())
            self._txt(x0 + 32, ry, msg[:26] + ("…" if len(msg) > 26 else ""), 8, col)
        self._zone("log", x0, y0, x1, y1)

    # ================================================================ 底部提示
    def _draw_footer(self):
        x0, y0, x1, y1 = self.r_footer
        self._txt(x0, (y0 + y1) / 2, "点卡片切换标的   ·   空格 暂停   ·   真实数据来自本机硬件",
                  8, C["dim"])

    # ================================================================ 倒计时
    def _draw_cd(self):
        if not self.cd_rect:
            return
        cv = self.cv
        cv.delete("cd")
        x0, y0, x1, y1 = self.cd_rect
        remain, ratio = self.cd
        rr(cv, x0, y0, x1, y1, 4, fill="#0b1622", outline="", tags=("ui", "cd"))
        w = (x1 - x0) * max(0.0, min(1.0, ratio))
        if w > 2:
            rr(cv, x0, y0, x0 + w, y1, 4, fill=self.app.cfg and C["accent_dim"], outline="",
               tags=("ui", "cd"))
            rr(cv, x0, y0, x0 + w, y1, 4, fill=mix(C["accent_dim"], C["accent"], 0.55),
               outline="", tags=("ui", "cd"))
        self._txt(x1 + 8, (y0 + y1) / 2,
                  "%.1fs" % remain if not self.app.paused else "暂停", 8,
                  C["warn"] if self.app.paused else C["dim"], anchor="w", tags=("ui", "cd"))

    # ================================================================ 教程
    def start_tutorial(self, steps):
        self.tut = {"steps": steps, "i": 0}
        self.draw()

    def tut_next(self):
        if not self.tut:
            return
        self.tut["i"] += 1
        if self.tut["i"] >= len(self.tut["steps"]):
            self.end_tutorial()
        else:
            self.draw()

    def tut_prev(self):
        if self.tut and self.tut["i"] > 0:
            self.tut["i"] -= 1
            self.draw()

    def end_tutorial(self):
        self.tut = None
        self.app.on_tutorial_end()
        self.draw()

    def _draw_tut(self):
        cv = self.cv
        steps = self.tut["steps"]
        i = self.tut["i"]
        if i >= len(steps):
            return
        zone, title, body = steps[i]
        rect = self.zone_rect.get(zone)
        if not rect:
            self.tut["i"] += 1
            if self.tut["i"] >= len(steps):
                self.end_tutorial()
            else:
                self._draw_tut()
            return
        zx0, zy0, zx1, zy1 = rect
        pad = 8
        zx0, zy0, zx1, zy1 = zx0 - pad, zy0 - pad, zx1 + pad, zy1 + pad

        # 压暗四周
        for (ax0, ay0, ax1, ay1) in ((0, 0, self.W, zy0), (0, zy1, self.W, self.H),
                                     (0, zy0, zx0, zy1), (zx1, zy0, self.W, zy1)):
            if ax1 > ax0 and ay1 > ay0:
                cv.create_rectangle(ax0, ay0, ax1, ay1, fill="#000000", outline="",
                                    stipple="gray50", tags=self._T())

        # 高亮框
        for w_, c_ in ((5, mix(C["accent"], C["bg"], 0.72)), (2, C["accent"])):
            rr(cv, zx0, zy0, zx1, zy1, 12, fill="", outline=c_, width=w_, tags=self._T())

        # 气泡
        bw = 392
        bh = 138
        if zy1 < 120:                                  # 目标在顶栏：气泡放底部，别挡内容
            by = self.H - bh - 34
            bx = (self.W - bw) / 2
        else:
            bx = min(max(16, zx0), self.W - bw - 16)
            by = zy1 + 14
            if by + bh > self.H - 16:
                by = max(16, zy0 - bh - 14)
        rr(cv, bx, by, bx + bw, by + bh, 14, fill="#12202e",
           outline=mix(C["accent"], C["bg"], 0.55), width=1, tags=self._T())
        self._txt(bx + 18, by + 20, "第 %d 步 / 共 %d 步" % (i + 1, len(steps)), 8, C["accent"])
        self._txt(bx + 18, by + 42, title, 12, C["text"], bold=True)
        self._txt(bx + 18, by + 58, body, 9, "#a8bacf", width=bw - 36, anchor="nw")

        # 按钮
        byy = by + bh - 34
        self._txt(bx + 18, byy + 10, "跳过", 9, C["dim"])
        self._zone("tut_skip", bx + 8, byy, bx + 56, byy + 22)
        nxt = "完成" if i == len(steps) - 1 else "下一步 →"
        nbw = 92 if len(nxt) > 3 else 62
        rr(cv, bx + bw - 18 - nbw, byy, bx + bw - 18, byy + 28, 10, fill=C["accent"],
           outline="", tags=self._T())
        self._txt(bx + bw - 18 - nbw / 2, byy + 14, nxt, 9, "#03150f", anchor="center", bold=True)
        self._zone("tut_next", bx + bw - 18 - nbw, byy, bx + bw - 18, byy + 28)
        if i > 0:
            rr(cv, bx + bw - 18 - nbw - 74, byy, bx + bw - 18 - nbw - 8, byy + 28, 10,
               fill="#1a2b3c", outline=C["line"], width=1, tags=self._T())
            self._txt(bx + bw - 18 - nbw - 41, byy + 14, "上一步", 9, C["muted"], anchor="center")
            self._zone("tut_prev", bx + bw - 18 - nbw - 74, byy, bx + bw - 18 - nbw - 8, byy + 28)

    # ================================================================ 结算弹窗
    def show_end(self, win):
        self.modal = {"win": win}
        self.draw()

    def close_modal(self):
        self.modal = None
        self.draw()

    def _draw_modal(self):
        cv = self.cv
        win = self.modal["win"]
        cv.create_rectangle(0, 0, self.W, self.H, fill="#000000", outline="",
                            stipple="gray75", tags=self._T())
        w, h = 420, 268
        x0 = (self.W - w) / 2
        y0 = (self.H - h) / 2
        x1, y1 = x0 + w, y0 + h
        col = C["accent"] if win else C["down"]

        for i in (4, 2):
            rr(cv, x0 - i, y0 - i, x1 + i, y1 + i, 20 + i, fill="",
               outline=mix(col, C["bg"], 0.78), width=1, tags=self._T())
        rr(cv, x0, y0, x1, y1, 20, fill="#0d1724", outline=mix(col, C["bg"], 0.5),
           width=1, tags=self._T())

        self._txt(x0 + w / 2, y0 + 46, "★" if win else "✖", 22, col, anchor="center")
        self._txt(x0 + w / 2, y0 + 82, "挑战成功" if win else "破产清算", 17,
                  C["text"], anchor="center", bold=True)
        self._txt(x0 + w / 2, y0 + 106,
                  ("总资产突破 %.0f" % self.app.cfg["win_asset"]) if win else "现金归零且没有持仓",
                  9, C["dim"], anchor="center")

        st = self.state or {}
        rows = [("最终总资产", "%.2f" % st.get("total", 0)),
                ("刷新次数", str(st.get("ticks", 0))),
                ("手续费累计", "%.2f" % self.app.core.fee_paid)]
        for i, (k, v) in enumerate(rows):
            ry = y0 + 134 + i * 22
            self._txt(x0 + 48, ry, k, 9, C["dim"])
            self._txt(x1 - 48, ry, v, 10, C["text"], anchor="e", bold=True, num=True)

        by0, by1 = y1 - 54, y1 - 20
        half = (w - 96 - 12) / 2
        hov = self.hover == "end_restart"
        rr(cv, x0 + 48, by0, x0 + 48 + half, by1, 11,
           fill="#5cf3c8" if hov else C["accent"], outline="", tags=self._T())
        self._txt(x0 + 48 + half / 2, (by0 + by1) / 2, "再开一局", 10, "#03150f",
                  anchor="center", bold=True)
        self._zone("end_restart", x0 + 48, by0, x0 + 48 + half, by1)

        gx = x0 + 48 + half + 12
        hov = self.hover == "end_continue"
        rr(cv, gx, by0, x1 - 48, by1, 11, fill="#1c2b3d" if not hov else "#25384d",
           outline=C["line"], width=1, tags=self._T())
        self._txt(gx + half / 2, (by0 + by1) / 2, "继续玩", 10, C["text"], anchor="center",
                  bold=True)
        self._zone("end_continue", gx, by0, x1 - 48, by1)

    # ================================================================ 事件
    def _hit(self, x, y):
        for name, x0, y0, x1, y1 in reversed(self.zones):
            if x0 <= x <= x1 and y0 <= y <= y1:
                return name
        return None

    def _on_configure(self, e):
        if (e.width, e.height) != self._size:
            self.draw()

    def _on_motion(self, e):
        z = self._hit(e.x, e.y)
        if z != self.hover:
            self.hover = z
            self.cv.configure(cursor="hand2" if z else "")
            self.draw()

    def _on_leave(self, e):
        if self.hover:
            self.hover = None
            self.draw()

    def _on_release(self, e):
        self.pressed = None

    def _on_click(self, e):
        z = self._hit(e.x, e.y)
        app = self.app

        if self.modal:
            if z == "end_restart":
                self.modal = None
                app.end_modal(restart=True)
            elif z == "end_continue":
                self.modal = None
                app.end_modal(restart=False)
            return

        if self.tut:
            if z == "tut_next":
                self.tut_next()
            elif z == "tut_prev":
                self.tut_prev()
            else:
                self.end_tutorial()
            return

        if not z:
            return
        if z.startswith("card:"):
            app.switch_target(z[5:])
        elif z.startswith("itv"):
            idx = int(z[3:])
            app.set_interval(app.cfg["interval_options"][idx])
        elif z == "pause":
            app.toggle_pause()
        elif z == "restart":
            app.confirm_restart()
        elif z == "mods":
            app.open_mod_window()
        elif z == "tut":
            app.start_tutorial()
        elif z == "q10":
            app.set_qty(10)
        elif z == "q50":
            app.set_qty(50)
        elif z == "qmax":
            app.set_qty(-1)
        elif z == "buy":
            app.do_buy()
        elif z == "sell":
            app.do_sell()
        self.draw()
