"""
风控模块 - 价格波动检测、亏损控制、余额保护
"""
import time
from collections import deque
from loguru import logger
from config import (
    MAX_TOTAL_COST, MAX_SINGLE_LOSS, VOLATILITY_PAUSE_PCT,
    VOLATILITY_WINDOW, MIN_BALANCE_QUOTE, MIN_BALANCE_BASE,
)


class RiskManager:
    """风险控制"""

    def __init__(self):
        self.price_history: deque = deque(maxlen=600)  # 最近10分钟的价格（每秒1个）
        self.is_paused = False
        self.pause_reason = ""
        self.pause_until = 0.0
        self.initial_total_value = 0.0
        self.peak_total_value = 0.0

    def set_initial_value(self, value: float):
        self.initial_total_value = value
        self.peak_total_value = value

    def record_price(self, price: float):
        """记录价格用于波动检测"""
        self.price_history.append((time.time(), price))

    def check_volatility(self) -> bool:
        """
        检测短期价格波动是否过大
        返回 True = 安全, False = 波动过大需暂停
        """
        if len(self.price_history) < 10:
            return True

        now = time.time()
        window_start = now - VOLATILITY_WINDOW

        # 获取窗口内的价格
        prices_in_window = [p for t, p in self.price_history if t >= window_start]
        if len(prices_in_window) < 2:
            return True

        min_p = min(prices_in_window)
        max_p = max(prices_in_window)

        if min_p <= 0:
            return True

        volatility = (max_p - min_p) / min_p

        if volatility > VOLATILITY_PAUSE_PCT:
            self.pause(f"价格波动过大: {volatility:.2%} > {VOLATILITY_PAUSE_PCT:.2%}", duration=60)
            return False

        return True

    def check_cost_limit(self, total_fees: float, total_value: float) -> bool:
        """
        检查总成本是否超限
        总成本 = 手续费 + 浮亏
        """
        self.peak_total_value = max(self.peak_total_value, total_value)

        # 浮亏 = 初始值 - 当前值（正数表示亏损）
        unrealized_loss = max(0, self.initial_total_value - total_value)
        total_cost = total_fees + unrealized_loss

        if total_cost > MAX_TOTAL_COST:
            self.pause(f"总成本超限: ${total_cost:,.0f} > ${MAX_TOTAL_COST:,}", duration=3600)
            return False

        if total_cost > MAX_TOTAL_COST * 0.8:
            logger.warning(f"⚠️ 总成本接近上限: ${total_cost:,.0f} / ${MAX_TOTAL_COST:,}")

        return True

    def check_balance(self, base_balance: float, quote_balance: float) -> bool:
        """检查余额是否足够继续运行"""
        if quote_balance < MIN_BALANCE_QUOTE:
            self.pause(f"USDC余额不足: ${quote_balance:.2f} < ${MIN_BALANCE_QUOTE}", duration=300)
            return False
        if base_balance < MIN_BALANCE_BASE:
            self.pause(f"XAUT余额不足: {base_balance:.4f} < {MIN_BALANCE_BASE}", duration=300)
            return False
        return True

    def pause(self, reason: str, duration: int = 60):
        """暂停交易"""
        self.is_paused = True
        self.pause_reason = reason
        self.pause_until = time.time() + duration
        logger.warning(f"🛑 暂停交易 {duration}s: {reason}")

    def check_pause(self) -> bool:
        """
        检查是否处于暂停状态
        返回 True = 可以交易, False = 暂停中
        """
        if not self.is_paused:
            return True

        if time.time() >= self.pause_until:
            logger.info(f"✅ 暂停结束，恢复交易 (原因: {self.pause_reason})")
            self.is_paused = False
            self.pause_reason = ""
            return True

        return False

    def run_all_checks(self, price: float, total_fees: float,
                       total_value: float, base_balance: float,
                       quote_balance: float) -> bool:
        """
        运行所有风控检查
        返回 True = 一切正常, False = 需要暂停
        """
        # 先检查是否还在暂停中
        if not self.check_pause():
            return False

        self.record_price(price)

        if not self.check_volatility():
            return False

        if not self.check_cost_limit(total_fees, total_value):
            return False

        if not self.check_balance(base_balance, quote_balance):
            return False

        return True

    def status_str(self) -> str:
        status = "正常" if not self.is_paused else f"暂停({self.pause_reason})"
        cost_used = "N/A"
        return f"风控: {status} | 上限: ${MAX_TOTAL_COST:,}"
