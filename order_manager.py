"""
订单管理器 - 下单、撤单、状态跟踪
"""
import time
from typing import Optional, Dict, List
import ccxt
from loguru import logger
from config import (
    SYMBOL, PRICE_PRECISION, QTY_PRECISION, MIN_NOTIONAL,
    ORDER_SIZE, ORDER_LAYERS, LAYER_SPREAD, SPREAD_OFFSET,
    ORDER_STALE_TIME, MAKER_FEE, TAKER_FEE,
)


def round_price(price: float) -> float:
    """价格取整到 tick size"""
    return round(round(price / PRICE_PRECISION) * PRICE_PRECISION, 2)


def round_qty(qty: float) -> float:
    """数量取整到 lot size"""
    return round(round(qty / QTY_PRECISION) * QTY_PRECISION, 4)


class Order:
    """单个订单的状态封装"""
    def __init__(self, order_id: str, side: str, price: float, qty: float,
                 order_type: str = "maker", timestamp: float = None):
        self.order_id = order_id
        self.side = side          # "buy" / "sell"
        self.price = price
        self.qty = qty
        self.order_type = order_type  # "maker" / "taker"
        self.timestamp = timestamp or time.time()
        self.filled_qty = 0.0
        self.status = "open"      # open / filled / partially_filled / cancelled

    @property
    def notional(self) -> float:
        return self.price * self.qty

    @property
    def age(self) -> float:
        return time.time() - self.timestamp

    @property
    def is_stale(self) -> bool:
        return self.age > ORDER_STALE_TIME

    def __repr__(self):
        return (f"Order({self.side} {self.qty} @ {self.price}, "
                f"type={self.order_type}, age={self.age:.0f}s, status={self.status})")


class OrderManager:
    """管理所有活跃订单"""

    def __init__(self, exchange: ccxt.Exchange):
        self.exchange = exchange
        self.active_orders: Dict[str, Order] = {}  # order_id -> Order
        self.filled_history: list[Order] = []
        self.total_volume = 0.0          # 累计成交额 (USD)
        self.total_fees = 0.0            # 累计手续费 (USD)
        self.total_buy_volume = 0.0
        self.total_sell_volume = 0.0
        self.trade_count = 0

    # ── 下单 ──────────────────────────────────────────

    def place_maker_order(self, side: str, price: float, qty: float) -> Optional[Order]:
        """
        下 Maker (post-only / GTX) 限价单
        如果会立即成交则被拒绝，保证只做maker
        """
        price = round_price(price)
        qty = round_qty(qty)

        if qty * price < MIN_NOTIONAL:
            logger.warning(f"订单金额 {qty * price:.2f} < 最低 {MIN_NOTIONAL}，跳过")
            return None

        try:
            result = self.exchange.create_order(
                symbol=SYMBOL,
                type="limit",
                side=side,
                amount=qty,
                price=price,
                params={"timeInForce": "GTX"}  # post-only
            )
            order = Order(
                order_id=result["id"],
                side=side,
                price=price,
                qty=qty,
                order_type="maker",
            )
            self.active_orders[order.order_id] = order
            logger.info(f"挂单 {side.upper()} {qty} XAUT @ ${price} (maker, id={result['id'][:8]})")
            return order

        except ccxt.InvalidOrder as e:
            # post-only 被拒（会cross book）
            logger.debug(f"Maker单被拒（会穿盘口）: {side} @ {price} - {e}")
            return None
        except Exception as e:
            logger.error(f"下单失败: {side} {qty} @ {price} - {e}")
            return None

    def place_taker_order(self, side: str, qty: float) -> Optional[Order]:
        """
        下 Taker 市价单（立即成交）
        """
        qty = round_qty(qty)

        try:
            result = self.exchange.create_order(
                symbol=SYMBOL,
                type="market",
                side=side,
                amount=qty,
            )
            avg_price = float(result.get("average", 0) or result.get("price", 0))
            order = Order(
                order_id=result["id"],
                side=side,
                price=avg_price,
                qty=qty,
                order_type="taker",
            )
            order.filled_qty = float(result.get("filled", qty))
            order.status = "filled"

            # 直接记录成交
            self._record_fill(order)
            logger.info(f"市价成交 {side.upper()} {qty} XAUT @ ${avg_price:.2f} (taker)")
            return order

        except Exception as e:
            logger.error(f"市价单失败: {side} {qty} - {e}")
            return None

    def place_maker_layers(self, side: str, best_price: float, qty_per_layer: float) -> List[Order]:
        """
        挂多层 Maker 单
        buy: best_bid+offset, best_bid+offset-spread, best_bid+offset-2*spread ...
        sell: best_ask-offset, best_ask-offset+spread, best_ask-offset+2*spread ...
        """
        orders = []
        for i in range(ORDER_LAYERS):
            if side == "buy":
                price = best_price + SPREAD_OFFSET - i * LAYER_SPREAD
            else:
                price = best_price - SPREAD_OFFSET + i * LAYER_SPREAD

            order = self.place_maker_order(side, price, qty_per_layer)
            if order:
                orders.append(order)

            time.sleep(0.05)  # API 限速保护
        return orders

    # ── 撤单 ──────────────────────────────────────────

    def cancel_order(self, order_id: str) -> bool:
        """撤销单个订单"""
        try:
            self.exchange.cancel_order(order_id, SYMBOL)
            if order_id in self.active_orders:
                self.active_orders[order_id].status = "cancelled"
                del self.active_orders[order_id]
            logger.debug(f"撤单成功: {order_id[:8]}")
            return True
        except ccxt.OrderNotFound:
            # 订单已经成交或已撤销
            if order_id in self.active_orders:
                del self.active_orders[order_id]
            return True
        except Exception as e:
            logger.error(f"撤单失败: {order_id[:8]} - {e}")
            return False

    def cancel_all(self) -> int:
        """撤销所有活跃订单"""
        count = 0
        for order_id in list(self.active_orders.keys()):
            if self.cancel_order(order_id):
                count += 1
        logger.info(f"批量撤单完成: {count}单")
        return count

    def cancel_side(self, side: str) -> int:
        """撤销某一侧所有订单"""
        count = 0
        for order_id, order in list(self.active_orders.items()):
            if order.side == side:
                if self.cancel_order(order_id):
                    count += 1
        return count

    def cancel_stale_orders(self) -> int:
        """撤销超时未成交的订单"""
        count = 0
        for order_id, order in list(self.active_orders.items()):
            if order.is_stale:
                logger.debug(f"订单超时({order.age:.0f}s): {order}")
                if self.cancel_order(order_id):
                    count += 1
        return count

    # ── 状态同步 ──────────────────────────────────────

    def sync_orders(self):
        """
        从交易所同步所有挂单状态
        检测已成交的订单并记录
        """
        try:
            open_orders = self.exchange.fetch_open_orders(SYMBOL)
            open_ids = {o["id"] for o in open_orders}

            # 检查哪些订单已经不在open列表里（已成交或已撤销）
            for order_id in list(self.active_orders.keys()):
                if order_id not in open_ids:
                    order = self.active_orders[order_id]
                    # 查询订单最终状态
                    try:
                        result = self.exchange.fetch_order(order_id, SYMBOL)
                        filled = float(result.get("filled", 0))
                        status = result.get("status", "unknown")

                        if filled > 0:
                            order.filled_qty = filled
                            order.status = "filled" if status == "closed" else "partially_filled"
                            order.price = float(result.get("average", order.price) or order.price)
                            self._record_fill(order)
                        else:
                            order.status = "cancelled"

                    except Exception as e:
                        logger.warning(f"查询订单状态失败: {order_id[:8]} - {e}")
                        order.status = "unknown"

                    del self.active_orders[order_id]

        except Exception as e:
            logger.error(f"同步订单失败: {e}")

    # ── 成交记录 ──────────────────────────────────────

    def _record_fill(self, order: Order):
        """记录一笔成交"""
        volume = order.filled_qty * order.price
        fee_rate = MAKER_FEE if order.order_type == "maker" else TAKER_FEE
        fee = volume * fee_rate

        self.total_volume += volume
        self.total_fees += fee
        self.trade_count += 1

        if order.side == "buy":
            self.total_buy_volume += volume
        else:
            self.total_sell_volume += volume

        self.filled_history.append(order)

        logger.info(
            f"✅ 成交 #{self.trade_count}: {order.side.upper()} "
            f"{order.filled_qty} XAUT @ ${order.price:.2f} = ${volume:.2f} "
            f"| 手续费: ${fee:.4f} | 累计量: ${self.total_volume:,.0f}"
        )

    # ── 查询 ──────────────────────────────────────────

    @property
    def buy_orders(self) -> list[Order]:
        return [o for o in self.active_orders.values() if o.side == "buy"]

    @property
    def sell_orders(self) -> list[Order]:
        return [o for o in self.active_orders.values() if o.side == "sell"]

    @property
    def active_count(self) -> int:
        return len(self.active_orders)

    @property
    def buy_count(self) -> int:
        return len(self.buy_orders)

    @property
    def sell_count(self) -> int:
        return len(self.sell_orders)

    def stats(self) -> dict:
        return {
            "total_volume": self.total_volume,
            "total_fees": self.total_fees,
            "trade_count": self.trade_count,
            "buy_volume": self.total_buy_volume,
            "sell_volume": self.total_sell_volume,
            "active_orders": self.active_count,
            "active_buys": self.buy_count,
            "active_sells": self.sell_count,
        }
