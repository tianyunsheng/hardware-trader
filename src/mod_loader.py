# -*- coding: utf-8 -*-
"""
mod_loader.py —— MOD 扫描、加载、冲突检测、钩子调度

两种 MOD：
  1. 配置类（.json）：只改数值，不写代码
  2. 功能类（.py）  ：加标的、加事件、加规则

冲突判定：同一个配置键 / 同一个标的 id 被 ≥2 个已启用 MOD 修改，即为冲突。
冲突只提示，不阻断启动（除非玩家选择退出）。
"""

import json
import os
import traceback

CONFIG_KEYS_HINT = {
    "initial_money": "初始资金",
    "fee_rate": "手续费率",
    "min_fee": "最低手续费",
    "price_multiplier": "股价倍率",
    "usage_cap": "占用率上限",
    "price_cap": "股价封顶",
    "up_step": "向上浮动",
    "down_step": "向下浮动",
    "up_probability": "上涨概率",
    "win_asset": "胜利线",
    "refresh_interval": "刷新间隔",
    "history_limit": "历史保留条数",
}


class Mod:
    def __init__(self, path):
        self.path = path
        self.file = os.path.basename(path)
        self.id = os.path.splitext(self.file)[0]
        self.name = self.id
        self.version = "1.0"
        self.type = "config" if path.lower().endswith(".json") else "feature"
        self.description = ""
        self.author = ""
        self.config = {}
        self.targets = []
        self.module = None
        self.error = None
        self.enabled = True


class ModManager:
    def __init__(self, mod_dir, default_cfg, log=None):
        self.mod_dir = mod_dir
        self.default_cfg = default_cfg
        self.mods = []
        self.state_path = os.path.join(os.path.dirname(mod_dir) or ".", "mods_state.json")
        self.state = {}
        self.log = log or (lambda *a, **k: None)
        self.conflicts = []        # [{key, label, owners:[(file, value)]}]
        self.errors = []           # [(file, reason)]
        self.cfg = dict(default_cfg)
        self.extra_targets = []    # [(key, name, read_func)]
        self.hooks = {}            # name -> [(file, func)]

    # ---------------------------------------------------------------- 扫描
    def scan(self):
        self.mods = []
        if not os.path.isdir(self.mod_dir):
            os.makedirs(self.mod_dir, exist_ok=True)
        self._load_state()
        for name in sorted(os.listdir(self.mod_dir)):
            if name.startswith(".") or name.startswith("_"):
                continue
            path = os.path.join(self.mod_dir, name)
            if not os.path.isfile(path):
                continue
            if not (name.lower().endswith(".json") or name.lower().endswith(".py")):
                continue
            mod = Mod(path)
            mod.enabled = self.state.get(mod.id, True)
            self._peek_meta(mod)
            self.mods.append(mod)
        return self.mods

    def _peek_meta(self, mod):
        """不执行代码，先把名字/说明读出来（禁用的 MOD 也要能正常显示）"""
        try:
            if mod.type == "config":
                with open(mod.path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                mod.name = data.get("name", mod.id)
                mod.version = str(data.get("version", "1.0"))
                mod.description = data.get("description", "")
                mod.author = data.get("author", "")
            else:
                import ast
                with open(mod.path, "r", encoding="utf-8") as f:
                    tree = ast.parse(f.read())
                for node in tree.body:
                    if isinstance(node, ast.Assign) and any(
                            getattr(t, "id", None) == "MOD_INFO" for t in node.targets):
                        info = ast.literal_eval(node.value)
                        mod.name = info.get("name", mod.id)
                        mod.version = str(info.get("version", "1.0"))
                        mod.description = info.get("description", "")
                        mod.author = info.get("author", "")
                        break
        except Exception:
            pass

    def _load_state(self):
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                self.state = json.load(f)
        except Exception:
            self.state = {}

    def save_state(self):
        try:
            data = {m.id: bool(m.enabled) for m in self.mods}
            with open(self.state_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def set_enabled(self, mod_id, enabled):
        self.state[mod_id] = bool(enabled)
        for m in self.mods:
            if m.id == mod_id:
                m.enabled = bool(enabled)
        self.save_state()

    # ---------------------------------------------------------------- 加载
    def load(self):
        self.cfg = dict(self.default_cfg)
        self.extra_targets = []
        self.hooks = {}
        self.conflicts = []
        self.errors = []
        claims = {}      # key -> [(file, value)]
        target_claims = {}   # target id -> [file]

        for mod in self.mods:
            if not mod.enabled:
                self.log("[MOD] 跳过（已禁用）：%s" % mod.file)
                continue
            try:
                if mod.type == "config":
                    self._load_json(mod)
                else:
                    self._load_py(mod)
            except Exception:
                mod.error = traceback.format_exc(limit=2).strip().splitlines()[-1]
                self.errors.append((mod.file, mod.error))
                self.log("[MOD] 加载失败：%s → %s" % (mod.file, mod.error))
                continue

            for k, v in mod.config.items():
                if k not in self.default_cfg:
                    self.log("[MOD] 忽略未知配置项 %s（来自 %s）" % (k, mod.file))
                    continue
                claims.setdefault(k, []).append((mod.file, v))
            for t in mod.targets:
                key = t.get("id")
                if not key:
                    continue
                target_claims.setdefault(key, []).append(mod.file)
                self.extra_targets.append((key, t.get("name", key), t.get("read")))
            for name, func in (mod.hooks or {}).items():
                self.hooks.setdefault(name, []).append((mod.file, func))
            self.log("[MOD] 已加载：%s（%s）" % (mod.file, "配置" if mod.type == "config" else "功能"))

        # 冲突检测
        for key, owners in claims.items():
            if len(owners) > 1:
                self.conflicts.append({
                    "kind": "config", "key": key,
                    "label": CONFIG_KEYS_HINT.get(key, key),
                    "owners": owners,
                })
        for key, files in target_claims.items():
            if len(files) > 1:
                self.conflicts.append({
                    "kind": "target", "key": key, "label": key,
                    "owners": [(f, "新增标的") for f in files],
                })

        # 应用配置（按字典序，后加载的覆盖前面的）
        for key, owners in claims.items():
            self.cfg[key] = owners[-1][1]

        return self.cfg

    def _load_json(self, mod):
        with open(mod.path, "r", encoding="utf-8") as f:
            data = json.load(f)
        mod.id = data.get("id", mod.id)
        mod.name = data.get("name", mod.id)
        mod.version = str(data.get("version", "1.0"))
        mod.description = data.get("description", "")
        mod.author = data.get("author", "")
        mod.config = dict(data.get("config") or {})
        mod.targets = []
        mod.hooks = {}

    def _load_py(self, mod):
        import importlib.util
        spec = importlib.util.spec_from_file_location("mod_" + mod.id, mod.path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        mod.module = module
        info = getattr(module, "MOD_INFO", {}) or {}
        mod.id = info.get("id", mod.id)
        mod.name = info.get("name", mod.id)
        mod.version = str(info.get("version", "1.0"))
        mod.description = info.get("description", "")
        mod.author = info.get("author", "")
        mod.config = dict(getattr(module, "CONFIG", {}) or {})
        mod.targets = list(getattr(module, "TARGETS", []) or [])
        hooks = {}
        for name in ("on_game_start", "on_round_start", "on_price_update",
                     "on_before_trade", "on_after_trade", "on_render", "on_game_end"):
            fn = getattr(module, name, None)
            if callable(fn):
                hooks[name] = fn
        mod.hooks = hooks

    # ---------------------------------------------------------------- 钩子
    def call(self, hook, ctx=None):
        for file, func in self.hooks.get(hook, []):
            try:
                ret = func(ctx or {})
                if hook == "on_before_trade" and ret is False:
                    self.log("[MOD] %s 拦截了本次交易" % file)
                    return False
            except Exception:
                self.log("[MOD] %s 的 %s 执行出错，已跳过" % (file, hook))
        return True

    # ---------------------------------------------------------------- 冲突文案
    def conflict_text(self, c):
        lines = ["【MOD 冲突】%s：%s（%s）" % ("配置项" if c["kind"] == "config" else "标的 id",
                                          c["key"], c["label"])]
        for file, value in c["owners"]:
            lines.append("  mods/%s  →  %s" % (file, value))
        return "\n".join(lines)
