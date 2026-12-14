# -*- coding: utf-8 -*-
"""
hardware.py —— 真实硬件占用率采集模块（正式版直接使用）

原则：所有数字都来自本机真实读数，任何情况下都不使用随机数伪造。
     读不到就返回 None，界面显示 "--"，绝不编一个数出来。

用法：
    from hardware import HardwareMonitor
    hw = HardwareMonitor()
    targets = hw.detect()          # {'cpu': 'CPU 处理器', 'ram': '内存', 'gpu': 'GPU 显卡'}
    data = hw.read_all()           # {'cpu': 43.2, 'ram': 61.8, 'gpu': None}
"""

import subprocess
import sys
import threading

try:
    import psutil
except ImportError:          # 没装 psutil 时不能崩，只是没有数据
    psutil = None


class HardwareMonitor:
    """线程安全、带平滑处理的真实占用率采集器"""

    GPU_FAIL_LIMIT = 3       # GPU 连续三次读不到 → 判定为不可用并隐藏标的

    def __init__(self, sample_interval: float = 0.5, ema_alpha: float = 0.5):
        """
        :param sample_interval: CPU 采样窗口（秒），0.3~1.0 比较合适
        :param ema_alpha: 指数平滑系数，0.5 表示新值占一半权重；
                          调小更平滑但反应慢，调大更灵敏但数字会跳
        """
        self.sample_interval = sample_interval
        self.alpha = ema_alpha
        self._ema = {}                  # key -> 平滑后的值
        self._gpu_fail = 0
        self._gpu_available = None      # None=未探测
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- 探测
    def detect(self) -> dict:
        """返回当前机器可用的标的；读不到的硬件不会出现在结果里"""
        out = {}
        if psutil is not None:
            out["cpu"] = "CPU 处理器"
            out["ram"] = "内存"
        if self.gpu_available():
            out["gpu"] = "GPU 显卡"
        return out

    @property
    def platform_note(self) -> str:
        if sys.platform.startswith("win"):
            return "Windows"
        if sys.platform == "darwin":
            return "macOS"
        return "Linux"

    # ---------------------------------------------------------------- 原始读取
    def _read_cpu_raw(self):
        if psutil is None:
            return None
        try:
            # 阻塞 sample_interval 秒，取这段时间的平均占用，比瞬时值稳
            return float(psutil.cpu_percent(interval=self.sample_interval))
        except Exception:
            return None

    def _read_ram_raw(self):
        if psutil is None:
            return None
        try:
            return float(psutil.virtual_memory().percent)
        except Exception:
            return None

    @staticmethod
    def _read_gpu_raw():
        """只走 nvidia-smi；读不到返回 None（AMD/Intel 可后续用 MOD 扩展）"""
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=2,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if out.returncode != 0 or not out.stdout.strip():
                return None
            first = out.stdout.strip().splitlines()[0].strip()
            return float(first)
        except Exception:
            return None

    # ---------------------------------------------------------------- GPU 可用性
    def gpu_available(self) -> bool:
        with self._lock:
            if self._gpu_available is None:
                self._gpu_available = self._read_gpu_raw() is not None
            return self._gpu_available

    def _mark_gpu_result(self, ok: bool):
        if ok:
            self._gpu_fail = 0
            self._gpu_available = True
        else:
            self._gpu_fail += 1
            if self._gpu_fail >= self.GPU_FAIL_LIMIT:
                self._gpu_available = False

    # ---------------------------------------------------------------- 平滑
    def _smooth(self, key, value):
        if value is None:
            return None
        with self._lock:
            prev = self._ema.get(key)
            val = value if prev is None else (self.alpha * value + (1 - self.alpha) * prev)
            val = max(0.0, min(100.0, val))
            self._ema[key] = val
            return round(val, 1)

    # ---------------------------------------------------------------- 对外接口
    def read_all(self) -> dict:
        """读一轮全部硬件占用率（百分比，0~100，保留 1 位小数）"""
        data = {
            "cpu": self._smooth("cpu", self._read_cpu_raw()),
            "ram": self._smooth("ram", self._read_ram_raw()),
        }
        gpu = self._read_gpu_raw()
        self._mark_gpu_result(gpu is not None)
        data["gpu"] = self._smooth("gpu", gpu) if self.gpu_available() else None
        return data

    def reset(self):
        with self._lock:
            self._ema.clear()
        self._gpu_fail = 0


if __name__ == "__main__":
    hw = HardwareMonitor()
    print("可用标的：", hw.detect())
    for _ in range(3):
        print(hw.read_all())
