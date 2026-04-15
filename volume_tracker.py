"""
交易量追踪器 - 统计交易量、计算速度、预测完成时间
"""
import time
from typing import Optional
from collections import deque
from config import VOLUME_TARGET


class VolumeTracker:
    """交易量统计与进度预测"""

    def __init__(self):
        self.start_time = time.time()
        # 滑动窗口：最近5分钟的成交记录 (timestamp, volume)
        self.recent_fills: deque = deque(maxlen=10000)

    def record_volume(self, volume: float):
        """记录一笔成交量"""
        self.recent_fills.append((time.time(), volume))

    @property
    def elapsed_seconds(self) -> float:
        return time.time() - self.start_time

    @property
    def elapsed_str(self) -> str:
        s = int(self.elapsed_seconds)
        h, m = divmod(s, 3600)
        m, sec = divmod(m, 60)
        return f"{h}h {m:02d}m {sec:02d}s"

    def volume_per_hour(self, total_volume: float) -> float:
        """平均每小时交易量"""
        hours = self.elapsed_seconds / 3600
        return total_volume / hours if hours > 0 else 0

    def recent_volume_per_hour(self) -> float:
        """最近5分钟的交易速度（外推为每小时）"""
        now = time.time()
        window = 300  # 5分钟
        recent = sum(v for t, v in self.recent_fills if t > now - window)
        return recent * (3600 / window)

    def eta_seconds(self, total_volume: float) -> Optional[float]:
        """预计还需多少秒完成目标"""
        speed = self.recent_volume_per_hour()
        if speed <= 0:
            return None
        remaining = VOLUME_TARGET - total_volume
        if remaining <= 0:
            return 0
        return remaining / speed * 3600

    def eta_str(self, total_volume: float) -> str:
        """预计剩余时间的友好格式"""
        eta = self.eta_seconds(total_volume)
        if eta is None:
            return "无法预测（无近期成交）"
        if eta <= 0:
            return "已完成！"
        h = int(eta // 3600)
        m = int((eta % 3600) // 60)
        return f"{h}h {m:02d}m"

    def progress_pct(self, total_volume: float) -> float:
        """完成百分比"""
        return min(100.0, total_volume / VOLUME_TARGET * 100) if VOLUME_TARGET > 0 else 100.0

    def progress_bar(self, total_volume: float, width: int = 30) -> str:
        """进度条"""
        pct = self.progress_pct(total_volume) / 100
        filled = int(width * pct)
        bar = "█" * filled + "░" * (width - filled)
        return f"[{bar}] {pct:.1%}"

    def needs_speedup(self, total_volume: float, deadline_timestamp: float) -> bool:
        """判断当前速度是否能在deadline前完成"""
        remaining_volume = VOLUME_TARGET - total_volume
        if remaining_volume <= 0:
            return False
        remaining_time = deadline_timestamp - time.time()
        if remaining_time <= 0:
            return True
        needed_speed = remaining_volume / remaining_time * 3600  # 需要的每小时速度
        current_speed = self.recent_volume_per_hour()
        return current_speed < needed_speed * 0.9  # 90%安全边际

    def summary(self, total_volume: float, total_fees: float) -> dict:
        return {
            "elapsed": self.elapsed_str,
            "total_volume": total_volume,
            "target": VOLUME_TARGET,
            "progress_pct": self.progress_pct(total_volume),
            "avg_speed_per_hour": self.volume_per_hour(total_volume),
            "recent_speed_per_hour": self.recent_volume_per_hour(),
            "eta": self.eta_str(total_volume),
            "total_fees": total_fees,
        }
