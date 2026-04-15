"""
库存管理器 - 维持 XAUT/USDC 平衡，防止单边持仓
"""
from loguru import logger
from config import (
    TARGET_BASE_RATIO, REBALANCE_THRESHOLD, MAX_IMBALANCE,
    BASE, QUOTE, SYMBOL,
)


class InventoryManager:
    """跟踪并管理 XAUT / USDC 库存平衡"""

    def __init__(self, exchange):
        self.exchange = exchange
        self.base_balance = 0.0      # XAUT free
        self.quote_balance = 0.0     # USDC free
        self.base_locked = 0.0       # XAUT in orders
        self.quote_locked = 0.0      # USDC in orders
        self.last_price = 0.0

    def update(self, current_price: float):
        """从交易所拉取最新余额"""
        self.last_price = current_price
        try:
            balance = self.exchange.fetch_balance()
            self.base_balance = float(balance.get(BASE, {}).get("free", 0))
            self.quote_balance = float(balance.get(QUOTE, {}).get("free", 0))
            self.base_locked = float(balance.get(BASE, {}).get("used", 0))
            self.quote_locked = float(balance.get(QUOTE, {}).get("used", 0))
        except Exception as e:
            logger.error(f"获取余额失败: {e}")

    @property
    def base_total(self) -> float:
        """XAUT 总量（含挂单冻结）"""
        return self.base_balance + self.base_locked

    @property
    def quote_total(self) -> float:
        """USDC 总量（含挂单冻结）"""
        return self.quote_balance + self.quote_locked

    @property
    def base_value(self) -> float:
        """XAUT 总价值 (USD)"""
        return self.base_total * self.last_price

    @property
    def total_value(self) -> float:
        """总资产价值 (USD)"""
        return self.base_value + self.quote_total

    @property
    def base_ratio(self) -> float:
        """XAUT 占总资产比例"""
        tv = self.total_value
        return self.base_value / tv if tv > 0 else 0.5

    @property
    def quote_ratio(self) -> float:
        """USDC 占总资产比例"""
        return 1.0 - self.base_ratio

    @property
    def imbalance(self) -> float:
        """偏离目标比例的绝对值"""
        return abs(self.base_ratio - TARGET_BASE_RATIO)

    @property
    def needs_rebalance(self) -> bool:
        """是否需要再平衡"""
        return self.imbalance > REBALANCE_THRESHOLD

    @property
    def is_critically_imbalanced(self) -> bool:
        """是否严重失衡"""
        return self.base_ratio > MAX_IMBALANCE or self.base_ratio < (1 - MAX_IMBALANCE)

    def get_order_adjustment(self) -> dict:
        """
        根据持仓比例返回买卖单调整建议
        返回 {"buy_multiplier": float, "sell_multiplier": float}
        用于调整两侧挂单量，使持仓回归平衡
        """
        ratio = self.base_ratio

        if ratio > TARGET_BASE_RATIO + REBALANCE_THRESHOLD:
            # XAUT 过多，多卖少买
            excess = (ratio - TARGET_BASE_RATIO) / TARGET_BASE_RATIO
            buy_mult = max(0.2, 1.0 - excess * 2)
            sell_mult = min(2.0, 1.0 + excess * 2)
            logger.debug(f"库存偏多XAUT ({ratio:.1%})，调整 buy×{buy_mult:.2f} sell×{sell_mult:.2f}")
        elif ratio < TARGET_BASE_RATIO - REBALANCE_THRESHOLD:
            # XAUT 过少，多买少卖
            deficit = (TARGET_BASE_RATIO - ratio) / TARGET_BASE_RATIO
            buy_mult = min(2.0, 1.0 + deficit * 2)
            sell_mult = max(0.2, 1.0 - deficit * 2)
            logger.debug(f"库存偏少XAUT ({ratio:.1%})，调整 buy×{buy_mult:.2f} sell×{sell_mult:.2f}")
        else:
            buy_mult = 1.0
            sell_mult = 1.0

        return {"buy_multiplier": buy_mult, "sell_multiplier": sell_mult}

    def can_buy(self, qty: float, price: float) -> bool:
        """是否有足够USDC下买单"""
        needed = qty * price * 1.001  # 留0.1%余量
        return self.quote_balance >= needed

    def can_sell(self, qty: float) -> bool:
        """是否有足够XAUT下卖单"""
        return self.base_balance >= qty

    def max_buy_qty(self, price: float) -> float:
        """当前USDC最多能买多少XAUT"""
        if price <= 0:
            return 0
        return self.quote_balance * 0.99 / price  # 留1%余量

    def max_sell_qty(self) -> float:
        """当前最多能卖多少XAUT"""
        return self.base_balance * 0.99

    def status_str(self) -> str:
        return (
            f"XAUT: {self.base_balance:.4f} (锁定:{self.base_locked:.4f}) "
            f"= ${self.base_value:,.0f} ({self.base_ratio:.1%}) | "
            f"USDC: {self.quote_balance:,.2f} (锁定:{self.quote_locked:,.2f}) "
            f"({self.quote_ratio:.1%}) | "
            f"总: ${self.total_value:,.0f}"
        )
