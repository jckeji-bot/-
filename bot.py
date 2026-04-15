"""
XAUT Volume Bot - 核心机器人
三种模式：maker / mixed / turbo
"""
import time
import ccxt
from loguru import logger

from config import (
    API_KEY, API_SECRET, SYMBOL, MODE, DRY_RUN,
    ORDER_SIZE, ORDER_LAYERS, LAYER_SPREAD, SPREAD_OFFSET,
    REFRESH_INTERVAL, MAKER_TIMEOUT, TURBO_CYCLE_TIME,
    VOLUME_TARGET,
)
from order_manager import OrderManager, round_price, round_qty
from inventory_manager import InventoryManager
from volume_tracker import VolumeTracker
from risk_manager import RiskManager
from dashboard import render_dashboard
from dry_run_exchange import DryRunExchange


class VolumeBot:
    """XAUT 刷量机器人"""

    def __init__(self, mode: str = None):
        self.mode = mode or MODE
        self.running = False
        self.cycle_count = 0

        # 初始化交易所连接
        if DRY_RUN:
            logger.info("🧪 DRY-RUN 模式 — 使用模拟交易所")
            self.exchange = DryRunExchange()
        else:
            self.exchange = ccxt.binance({
                "apiKey": API_KEY,
                "secret": API_SECRET,
                "options": {
                    "defaultType": "spot",
                    "adjustForTimeDifference": True,
                },
                "enableRateLimit": True,
            })

        # 初始化各模块
        self.order_mgr = OrderManager(self.exchange)
        self.inventory = InventoryManager(self.exchange)
        self.volume_tracker = VolumeTracker()
        self.risk_mgr = RiskManager()

        # 盘口数据
        self.best_bid = 0.0
        self.best_ask = 0.0
        self.mid_price = 0.0

    # ── 初始化 ────────────────────────────────────────

    def initialize(self):
        """启动前初始化"""
        logger.info("=" * 50)
        logger.info("🚀 XAUT Volume Bot 启动中...")
        logger.info(f"模式: {self.mode.upper()}")
        logger.info(f"目标: ${VOLUME_TARGET:,}")
        logger.info(f"Dry-Run: {'是 🧪' if DRY_RUN else '否 🔴 实盘'}")
        logger.info("=" * 50)

        # 测试API连接
        try:
            self.exchange.load_markets()
            logger.info("✅ Binance API 连接成功")
        except Exception as e:
            logger.error(f"❌ API 连接失败: {e}")
            raise

        # 获取初始余额
        self._update_market_data()
        self.inventory.update(self.mid_price)
        self.risk_mgr.set_initial_value(self.inventory.total_value)

        logger.info(f"初始余额: {self.inventory.status_str()}")
        logger.info(f"当前价格: ${self.mid_price:,.2f}")

        # 撤销可能残留的挂单
        self._cleanup_orders()

    def _cleanup_orders(self):
        """撤销该交易对所有残留挂单"""
        try:
            open_orders = self.exchange.fetch_open_orders(SYMBOL)
            if open_orders:
                logger.info(f"发现 {len(open_orders)} 个残留挂单，正在撤销...")
                for o in open_orders:
                    try:
                        self.exchange.cancel_order(o["id"], SYMBOL)
                    except Exception:
                        pass
                logger.info("残留挂单已清理")
        except Exception as e:
            logger.warning(f"清理残留挂单失败: {e}")

    # ── 市场数据 ──────────────────────────────────────

    def _update_market_data(self):
        """更新盘口数据"""
        try:
            orderbook = self.exchange.fetch_order_book(SYMBOL, limit=5)
            if orderbook["bids"] and orderbook["asks"]:
                self.best_bid = float(orderbook["bids"][0][0])
                self.best_ask = float(orderbook["asks"][0][0])
                self.mid_price = (self.best_bid + self.best_ask) / 2
            else:
                logger.warning("盘口数据为空")
        except Exception as e:
            logger.error(f"获取盘口失败: {e}")

    # ── 模式：纯 Maker ──────────────────────────────

    def _run_maker_cycle(self):
        """
        纯 Maker 模式：
        1. 撤超时订单
        2. 同步订单状态
        3. 记录成交到volume tracker
        4. 检查库存平衡，调整买卖量
        5. 补挂买单和卖单到目标层数
        """
        # 撤超时订单
        self.order_mgr.cancel_stale_orders()

        # 同步订单状态（检测已成交的）
        old_volume = self.order_mgr.total_volume
        self.order_mgr.sync_orders()
        new_volume = self.order_mgr.total_volume

        # 记录新增成交量到 volume tracker
        if new_volume > old_volume:
            self.volume_tracker.record_volume(new_volume - old_volume)

        # 库存调整
        adjustment = self.inventory.get_order_adjustment()
        buy_size = round_qty(ORDER_SIZE * adjustment["buy_multiplier"])
        sell_size = round_qty(ORDER_SIZE * adjustment["sell_multiplier"])

        # 补挂买单（检查余额）
        buy_deficit = ORDER_LAYERS - self.order_mgr.buy_count
        if buy_deficit > 0 and self.inventory.can_buy(buy_size, self.best_bid):
            for i in range(buy_deficit):
                price = self.best_bid + SPREAD_OFFSET - i * LAYER_SPREAD
                if price < self.best_ask and self.inventory.can_buy(buy_size, price):
                    self.order_mgr.place_maker_order("buy", price, buy_size)
                    time.sleep(0.05)

        # 补挂卖单（检查余额）
        sell_deficit = ORDER_LAYERS - self.order_mgr.sell_count
        if sell_deficit > 0 and self.inventory.can_sell(sell_size):
            for i in range(sell_deficit):
                price = self.best_ask - SPREAD_OFFSET + i * LAYER_SPREAD
                if price > self.best_bid and self.inventory.can_sell(sell_size):
                    self.order_mgr.place_maker_order("sell", price, sell_size)
                    time.sleep(0.05)

    # ── 模式：混合 ────────────────────────────────────

    def _run_mixed_cycle(self):
        """
        Mixed 模式：
        1. 先跑 Maker 逻辑
        2. 检查是否有长时间未成交的单 → 转Taker
        """
        self._run_maker_cycle()

        # 检查超时的 Maker 单，转为 Taker
        for order_id, order in list(self.order_mgr.active_orders.items()):
            if order.age > MAKER_TIMEOUT:
                # 撤掉 Maker 单
                self.order_mgr.cancel_order(order_id)
                # 用 Taker 快速成交
                logger.info(f"Maker超时 → Taker: {order.side} {order.qty} XAUT")
                self.order_mgr.place_taker_order(order.side, order.qty)
                # 记录到volume tracker
                self.volume_tracker.record_volume(order.qty * self.mid_price)
                time.sleep(0.1)

    # ── 模式：Turbo ───────────────────────────────────

    def _run_turbo_cycle(self):
        """
        Turbo 模式：全 Taker，快速买卖循环
        买入 → 立刻卖出 → 循环
        """
        qty = round_qty(ORDER_SIZE)

        # 判断先买还是先卖
        if self.inventory.base_ratio < 0.5:
            # XAUT偏少，先买后卖
            first, second = "buy", "sell"
        else:
            # XAUT偏多，先卖后买
            first, second = "sell", "buy"

        # 第一笔
        if first == "buy" and self.inventory.can_buy(qty, self.best_ask):
            order = self.order_mgr.place_taker_order("buy", qty)
            if order:
                self.volume_tracker.record_volume(qty * self.mid_price)
                time.sleep(0.2)
        elif first == "sell" and self.inventory.can_sell(qty):
            order = self.order_mgr.place_taker_order("sell", qty)
            if order:
                self.volume_tracker.record_volume(qty * self.mid_price)
                time.sleep(0.2)
        else:
            return

        # 更新余额
        self.inventory.update(self.mid_price)

        # 第二笔（反向）
        if second == "sell" and self.inventory.can_sell(qty):
            order = self.order_mgr.place_taker_order("sell", qty)
            if order:
                self.volume_tracker.record_volume(qty * self.mid_price)
        elif second == "buy" and self.inventory.can_buy(qty, self.best_ask):
            order = self.order_mgr.place_taker_order("buy", qty)
            if order:
                self.volume_tracker.record_volume(qty * self.mid_price)

    # ── 主循环 ────────────────────────────────────────

    def run(self):
        """主运行循环"""
        self.initialize()
        self.running = True
        last_dashboard_time = 0
        dashboard_interval = 10  # 每10秒刷新面板

        logger.info("🏁 开始刷量！")

        try:
            while self.running:
                self.cycle_count += 1

                # 1. 更新市场数据
                self._update_market_data()
                if self.mid_price <= 0:
                    logger.warning("无有效价格，等待...")
                    time.sleep(5)
                    continue

                # 2. 更新库存
                if self.cycle_count % 5 == 0:  # 每5个周期更新一次余额（省API额度）
                    self.inventory.update(self.mid_price)

                # 3. 风控检查
                safe = self.risk_mgr.run_all_checks(
                    price=self.mid_price,
                    total_fees=self.order_mgr.total_fees,
                    total_value=self.inventory.total_value,
                    base_balance=self.inventory.base_balance,
                    quote_balance=self.inventory.quote_balance,
                )
                if not safe:
                    # 风控触发，撤所有单等待
                    self.order_mgr.cancel_all()
                    time.sleep(REFRESH_INTERVAL)
                    continue

                # 4. 检查是否已达标
                if self.order_mgr.total_volume >= VOLUME_TARGET:
                    logger.info(f"🎉 目标达成！总交易量: ${self.order_mgr.total_volume:,.0f}")
                    break

                # 5. 执行策略
                if self.mode == "maker":
                    self._run_maker_cycle()
                    sleep_time = REFRESH_INTERVAL
                elif self.mode == "mixed":
                    self._run_mixed_cycle()
                    sleep_time = REFRESH_INTERVAL
                elif self.mode == "turbo":
                    self._run_turbo_cycle()
                    sleep_time = TURBO_CYCLE_TIME
                else:
                    logger.error(f"未知模式: {self.mode}")
                    break

                # 6. 刷新面板
                now = time.time()
                if now - last_dashboard_time >= dashboard_interval:
                    render_dashboard(
                        self.order_mgr,
                        self.inventory,
                        self.risk_mgr,
                        self.volume_tracker,
                        self.mode,
                    )
                    last_dashboard_time = now

                # 7. 等待下一个周期
                time.sleep(sleep_time)

        except KeyboardInterrupt:
            logger.info("\n⏹ 用户中断，正在停止...")
        except Exception as e:
            logger.error(f"❌ 意外错误: {e}", exc_info=True)
        finally:
            self.shutdown()

    def shutdown(self):
        """安全停机"""
        self.running = False
        logger.info("正在撤销所有挂单...")
        self.order_mgr.cancel_all()

        # 最终统计
        stats = self.order_mgr.stats()
        logger.info("=" * 50)
        logger.info("📊 最终统计")
        logger.info(f"  总交易量: ${stats['total_volume']:,.0f}")
        logger.info(f"  总手续费: ${stats['total_fees']:,.2f}")
        logger.info(f"  成交笔数: {stats['trade_count']}")
        logger.info(f"  运行时间: {self.volume_tracker.elapsed_str}")
        logger.info(f"  {self.inventory.status_str()}")
        logger.info("=" * 50)

    # ── 模式切换 ──────────────────────────────────────

    def switch_mode(self, new_mode: str):
        """运行时切换模式"""
        if new_mode not in ("maker", "mixed", "turbo"):
            logger.error(f"无效模式: {new_mode}")
            return
        old_mode = self.mode
        self.mode = new_mode
        # 切模式时撤所有单重新开始
        self.order_mgr.cancel_all()
        logger.info(f"🔄 模式切换: {old_mode} → {new_mode}")
