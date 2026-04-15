"""
XAUT Volume Bot - VIP8 账户配置
"""
import os
from dotenv import load_dotenv

load_dotenv()

# === Binance API ===
API_KEY = os.getenv("BINANCE_API_KEY", "")
API_SECRET = os.getenv("BINANCE_API_SECRET", "")

# === 交易对 ===
SYMBOL = "XAUT/USDC"
BASE = "XAUT"       # 基础币
QUOTE = "USDC"      # 计价币

# === 交易对精度 ===
PRICE_PRECISION = 0.01      # tick size $0.01
QTY_PRECISION = 0.0001      # lot size 0.0001 XAUT
MIN_NOTIONAL = 5.0          # 最小下单金额 $5

# === 手续费 ===
MAKER_FEE = 0.001           # 0.1% (VIP0, 无BNB折扣)
TAKER_FEE = 0.001           # 0.1% (VIP0, 无BNB折扣)

# === Dry-Run 模拟盘 ===
# True: 不连真实API，本地模拟盘口和成交
# False: 连接Binance实盘
DRY_RUN = os.getenv("DRY_RUN", "true").lower() in ("true", "1", "yes")
DRY_RUN_BALANCE_BASE = 2.08     # 模拟初始 XAUT 余额
DRY_RUN_BALANCE_QUOTE = 10000   # 模拟初始 USDC 余额
DRY_RUN_PRICE = 4800.0          # 模拟初始价格
DRY_RUN_FILL_PROB = 0.6         # 模拟 Maker 单成交概率（每次检查）
DRY_RUN_VOLATILITY = 0.0003     # 模拟价格波动幅度（每tick ±0.03%）

# === 运行模式 ===
# "maker"    - 纯Maker挂单等成交（最省钱）
# "mixed"    - Maker为主，超时转Taker（平衡速度和成本）
# "turbo"    - 纯Taker快速循环（最费钱但最快）
MODE = os.getenv("BOT_MODE", "maker")

# === 下单参数 ===
ORDER_SIZE = 0.15            # 每单 XAUT 数量（0.15 XAUT ≈ $720）
ORDER_LAYERS = 2             # 每侧挂单层数（减少以降低资金锁定）
LAYER_SPREAD = 0.03          # 层间距 $0.03
SPREAD_OFFSET = 0.01         # 紧贴盘口偏移 $0.01

# === 刷新与超时 ===
REFRESH_INTERVAL = 5         # 主循环间隔（秒）
ORDER_STALE_TIME = 30        # 挂单超过N秒未成交视为过期，重新挂
MAKER_TIMEOUT = 45           # mixed模式：Maker单超时N秒转Taker
TURBO_CYCLE_TIME = 3         # turbo模式：每N秒一个买卖循环

# === 库存管理 ===
TARGET_BASE_RATIO = 0.5      # 目标 XAUT 占总资产比例
REBALANCE_THRESHOLD = 0.15   # 偏离目标超过15%触发再平衡
MAX_IMBALANCE = 0.75         # 单侧不超总资产75%

# === 风控 ===
MAX_TOTAL_COST = 4000        # 总成本硬上限（手续费+净亏损）$
MAX_SINGLE_LOSS = 50         # 单笔最大亏损 $
VOLATILITY_PAUSE_PCT = 0.015 # 1分钟价格波动 >1.5% 暂停
VOLATILITY_WINDOW = 60       # 波动检测窗口（秒）
MIN_BALANCE_QUOTE = 500      # USDC余额低于此停机
MIN_BALANCE_BASE = 0.1       # XAUT余额低于此停机

# === 交易量目标 ===
VOLUME_TARGET = 2_471_901    # $2.47M 目标 (排名201)

# === 日志 ===
LOG_FILE = "bot.log"
LOG_LEVEL = "INFO"

# === Telegram 通知（可选）===
TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN", "")
TG_CHAT_ID = os.getenv("TG_CHAT_ID", "")
