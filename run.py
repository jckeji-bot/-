#!/usr/bin/env python3
"""
XAUT Volume Bot - 启动入口

用法:
  python run.py                # 默认 maker 模式
  python run.py maker          # 纯 Maker（最省钱）
  python run.py mixed          # Maker + Taker 混合（平衡）
  python run.py turbo          # 纯 Taker（最快最贵）

环境变量:
  BOT_MODE=maker|mixed|turbo   # 也可以通过环境变量设置模式
"""
import sys
import os

# 确保能 import 同目录模块
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from loguru import logger
from config import LOG_FILE, LOG_LEVEL, API_KEY, API_SECRET, DRY_RUN
from bot import VolumeBot


def setup_logging():
    """配置日志"""
    logger.remove()  # 移除默认handler
    # 终端输出
    logger.add(
        sys.stderr,
        level=LOG_LEVEL,
        format="<green>{time:HH:mm:ss}</green> | <level>{level:<7}</level> | {message}",
    )
    # 文件输出
    logger.add(
        LOG_FILE,
        level="DEBUG",
        rotation="50 MB",
        retention="7 days",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level:<7} | {message}",
    )


def validate_config():
    """启动前校验配置"""
    if DRY_RUN:
        logger.info("🧪 Dry-Run 模式，跳过 API Key 校验")
        return

    errors = []
    if not API_KEY:
        errors.append("BINANCE_API_KEY 未设置")
    if not API_SECRET:
        errors.append("BINANCE_API_SECRET 未设置")

    if errors:
        for e in errors:
            logger.error(f"❌ {e}")
        logger.error("请在 .env 文件中填写 API 密钥")
        sys.exit(1)


def main():
    # 解析模式
    mode = None
    if len(sys.argv) > 1:
        mode = sys.argv[1].lower()
        if mode not in ("maker", "mixed", "turbo"):
            print(f"❌ 未知模式: {mode}")
            print("可用模式: maker, mixed, turbo")
            sys.exit(1)

    setup_logging()
    validate_config()

    logger.info("=" * 50)
    logger.info("  XAUT Volume Bot - VIP8 账户")
    logger.info("  Binance XAUT/USDC 交易竞赛刷量")
    logger.info("=" * 50)

    bot = VolumeBot(mode=mode)
    bot.run()


if __name__ == "__main__":
    main()
