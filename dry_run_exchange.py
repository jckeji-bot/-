"""
模拟交易所 - 本地模拟 Binance API，用于 dry-run 测试

模拟逻辑：
- 模拟盘口价格（随机游走）
- 模拟订单簿（自己的挂单 + 虚拟深度）
- Maker 单按概率成交
- Taker 单立即成交
- 完整的余额管理（冻结/释放）
- 手续费扣除
"""
import time
import random
import uuid
from loguru import logger
from config import (
    SYMBOL, BASE, QUOTE,
    MAKER_FEE, TAKER_FEE,
    DRY_RUN_BALANCE_BASE, DRY_RUN_BALANCE_QUOTE,
    DRY_RUN_PRICE, DRY_RUN_FILL_PROB, DRY_RUN_VOLATILITY,
    PRICE_PRECISION,
)


class SimulatedOrder:
    """模拟订单"""
    def __init__(self, order_id, side, price, amount, order_type="limit", params=None):
        self.id = order_id
        self.side = side
        self.price = price
        self.amount = amount
        self.filled = 0.0
        self.remaining = amount
        self.order_type = order_type
        self.status = "open"       # open / closed / canceled
        self.timestamp = time.time()
        self.average = price
        self.is_post_only = (params or {}).get("timeInForce") == "GTX"


class DryRunExchange:
    """
    模拟交易所，实现与 ccxt.binance 相同的接口
    """

    def __init__(self):
        # 余额
        self._balance = {
            BASE: {"free": DRY_RUN_BALANCE_BASE, "used": 0.0, "total": DRY_RUN_BALANCE_BASE},
            QUOTE: {"free": DRY_RUN_BALANCE_QUOTE, "used": 0.0, "total": DRY_RUN_BALANCE_QUOTE},
            "BNB": {"free": 1.0, "used": 0.0, "total": 1.0},
        }

        # 价格
        self._price = DRY_RUN_PRICE
        self._bid = DRY_RUN_PRICE - 0.5
        self._ask = DRY_RUN_PRICE + 0.5

        # 订单簿
        self._orders = {}  # type: Dict[str, SimulatedOrder]

        # 统计
        self._fill_count = 0

        # 市场信息（ccxt兼容）
        self.markets = {
            SYMBOL: {
                "id": "XAUTUSDC",
                "symbol": SYMBOL,
                "base": BASE,
                "quote": QUOTE,
                "active": True,
            }
        }

        logger.info(f"[DryRun] 模拟交易所初始化: {BASE}={DRY_RUN_BALANCE_BASE}, "
                     f"{QUOTE}={DRY_RUN_BALANCE_QUOTE}, 价格=${DRY_RUN_PRICE}")

    # ── ccxt 兼容接口 ────────────────────────────────

    def load_markets(self):
        """模拟 load_markets"""
        return self.markets

    def fetch_balance(self):
        """模拟 fetch_balance"""
        # 更新 total
        for coin in self._balance:
            self._balance[coin]["total"] = (
                self._balance[coin]["free"] + self._balance[coin]["used"]
            )
        return self._balance

    def fetch_order_book(self, symbol, limit=5):
        """模拟 fetch_order_book，返回虚拟盘口"""
        self._tick_price()

        bids = []
        asks = []
        for i in range(limit):
            bid_price = round(self._bid - i * 0.01, 2)
            ask_price = round(self._ask + i * 0.01, 2)
            # 虚拟深度（随机量）
            bid_qty = round(random.uniform(0.01, 0.5), 4)
            ask_qty = round(random.uniform(0.01, 0.5), 4)
            bids.append([bid_price, bid_qty])
            asks.append([ask_price, ask_qty])

        return {"bids": bids, "asks": asks}

    def create_order(self, symbol, type, side, amount, price=None, params=None):
        """模拟 create_order"""
        params = params or {}
        order_id = str(uuid.uuid4())[:12]

        if type == "market":
            return self._execute_market_order(order_id, side, amount)
        else:
            return self._place_limit_order(order_id, side, amount, price, params)

    def cancel_order(self, order_id, symbol=None):
        """模拟 cancel_order"""
        if order_id not in self._orders:
            raise type("OrderNotFound", (Exception,), {})("Order not found")

        order = self._orders[order_id]
        if order.status != "open":
            return {"id": order_id, "status": order.status}

        # 释放冻结资金
        self._unfreeze_order(order)
        order.status = "canceled"

        return {"id": order_id, "status": "canceled"}

    def fetch_open_orders(self, symbol=None):
        """模拟 fetch_open_orders"""
        # 先尝试成交一些挂单
        self._try_fill_orders()

        return [
            {
                "id": o.id,
                "side": o.side,
                "price": o.price,
                "amount": o.amount,
                "filled": o.filled,
                "remaining": o.remaining,
                "status": o.status,
            }
            for o in self._orders.values()
            if o.status == "open"
        ]

    def fetch_order(self, order_id, symbol=None):
        """模拟 fetch_order"""
        if order_id not in self._orders:
            raise type("OrderNotFound", (Exception,), {})("Order not found")

        o = self._orders[order_id]
        return {
            "id": o.id,
            "side": o.side,
            "price": o.price,
            "average": o.average,
            "amount": o.amount,
            "filled": o.filled,
            "remaining": o.remaining,
            "status": o.status,
        }

    # ── 内部逻辑 ─────────────────────────────────────

    def _tick_price(self):
        """模拟价格随机游走"""
        change = self._price * DRY_RUN_VOLATILITY * random.uniform(-1, 1)
        self._price = round(self._price + change, 2)
        spread = random.uniform(0.5, 2.0)
        self._bid = round(self._price - spread / 2, 2)
        self._ask = round(self._price + spread / 2, 2)

    def _place_limit_order(self, order_id, side, amount, price, params):
        """挂限价单"""
        is_post_only = params.get("timeInForce") == "GTX"

        # Post-only 检查：如果会立即成交则拒绝
        if is_post_only:
            if side == "buy" and price >= self._ask:
                from ccxt import InvalidOrder
                raise InvalidOrder(f"Post-only order would cross: buy @ {price} >= ask {self._ask}")
            if side == "sell" and price <= self._bid:
                from ccxt import InvalidOrder
                raise InvalidOrder(f"Post-only order would cross: sell @ {price} <= bid {self._bid}")

        # 冻结资金
        if not self._freeze_order(side, amount, price):
            raise Exception(f"余额不足: {side} {amount} @ {price}")

        order = SimulatedOrder(order_id, side, price, amount, "limit", params)
        self._orders[order_id] = order

        return {
            "id": order_id,
            "side": side,
            "price": price,
            "amount": amount,
            "filled": 0,
            "status": "open",
        }

    def _execute_market_order(self, order_id, side, amount):
        """执行市价单（立即成交）"""
        price = self._ask if side == "buy" else self._bid

        # 检查余额
        if side == "buy":
            needed = amount * price
            if self._balance[QUOTE]["free"] < needed:
                raise Exception(f"USDC不足: 需要{needed:.2f}, 可用{self._balance[QUOTE]['free']:.2f}")
            # 扣除USDC，增加XAUT
            fee = needed * TAKER_FEE
            self._balance[QUOTE]["free"] -= needed
            self._balance[BASE]["free"] += amount
        else:
            if self._balance[BASE]["free"] < amount:
                raise Exception(f"XAUT不足: 需要{amount:.4f}, 可用{self._balance[BASE]['free']:.4f}")
            # 扣除XAUT，增加USDC
            revenue = amount * price
            fee = revenue * TAKER_FEE
            self._balance[BASE]["free"] -= amount
            self._balance[QUOTE]["free"] += revenue - fee

        self._fill_count += 1
        order = SimulatedOrder(order_id, side, price, amount, "market")
        order.filled = amount
        order.remaining = 0
        order.status = "closed"
        order.average = price
        self._orders[order_id] = order

        return {
            "id": order_id,
            "side": side,
            "price": price,
            "average": price,
            "amount": amount,
            "filled": amount,
            "status": "closed",
        }

    def _freeze_order(self, side, amount, price) -> bool:
        """挂单时冻结资金"""
        if side == "buy":
            needed = amount * price
            if self._balance[QUOTE]["free"] < needed:
                return False
            self._balance[QUOTE]["free"] -= needed
            self._balance[QUOTE]["used"] += needed
        else:
            if self._balance[BASE]["free"] < amount:
                return False
            self._balance[BASE]["free"] -= amount
            self._balance[BASE]["used"] += amount
        return True

    def _unfreeze_order(self, order: SimulatedOrder):
        """撤单时释放冻结资金"""
        remaining = order.remaining
        if order.side == "buy":
            release = remaining * order.price
            self._balance[QUOTE]["used"] -= release
            self._balance[QUOTE]["free"] += release
        else:
            self._balance[BASE]["used"] -= remaining
            self._balance[BASE]["free"] += remaining

    def _try_fill_orders(self):
        """尝试成交挂单（买卖交替，模拟真实市场）"""
        self._tick_price()

        open_orders = [o for o in self._orders.values() if o.status == "open"]
        if not open_orders:
            return

        # 按时间排序，老订单优先成交
        open_orders.sort(key=lambda o: o.timestamp)

        for order in open_orders:
            should_fill = False

            if order.side == "buy":
                # 买单成交条件：ask跌到挂单价以下，或概率触发
                if self._ask <= order.price:
                    should_fill = True
                elif abs(order.price - self._bid) <= 0.05:
                    should_fill = random.random() < DRY_RUN_FILL_PROB * 0.2
            else:
                # 卖单成交条件：bid涨到挂单价以上，或概率触发
                if self._bid >= order.price:
                    should_fill = True
                elif abs(order.price - self._ask) <= 0.05:
                    should_fill = random.random() < DRY_RUN_FILL_PROB * 0.2

            if should_fill:
                self._fill_order(order)

    def _fill_order(self, order: SimulatedOrder):
        """成交一个挂单"""
        amount = order.remaining

        if order.side == "buy":
            # 已冻结的USDC → 转为XAUT
            cost = amount * order.price
            fee = cost * MAKER_FEE
            self._balance[QUOTE]["used"] -= cost
            self._balance[BASE]["free"] += amount
            # 手续费从USDC多扣一点（简化处理）
            self._balance[QUOTE]["free"] -= fee
        else:
            # 已冻结的XAUT → 转为USDC
            revenue = amount * order.price
            fee = revenue * MAKER_FEE
            self._balance[BASE]["used"] -= amount
            self._balance[QUOTE]["free"] += revenue - fee

        order.filled = order.amount
        order.remaining = 0
        order.status = "closed"
        order.average = order.price
        self._fill_count += 1
