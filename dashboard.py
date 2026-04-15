"""
实时面板 - 终端显示运行状态
"""
import os
import time
from config import VOLUME_TARGET, MODE


def clear_screen():
    os.system("clear" if os.name == "posix" else "cls")


def render_dashboard(order_mgr, inventory_mgr, risk_mgr, volume_tracker, mode: str = None):
    """渲染终端面板"""
    mode = mode or MODE
    stats = order_mgr.stats()
    vol = stats["total_volume"]
    fees = stats["total_fees"]
    v_summary = volume_tracker.summary(vol, fees)

    clear_screen()

    print("═" * 60)
    print("  🏆 XAUT Volume Bot - VIP8 实时面板")
    print("═" * 60)
    print(f"  运行时间: {v_summary['elapsed']}")
    print(f"  当前模式: {mode.upper()}")
    print()

    # 交易量
    print("  📊 【交易量】")
    print(f"  {volume_tracker.progress_bar(vol)}")
    print(f"  累计: ${vol:>14,.0f} / ${VOLUME_TARGET:,}")
    print(f"  进度: {v_summary['progress_pct']:.2f}%")
    print(f"  平均速度: ${v_summary['avg_speed_per_hour']:>12,.0f}/h")
    print(f"  近期速度: ${v_summary['recent_speed_per_hour']:>12,.0f}/h")
    print(f"  预计完成: {v_summary['eta']}")
    print()

    # 成本
    net_pnl = inventory_mgr.total_value - (vol * 0) - fees  # 简化
    print("  💰 【成本】")
    print(f"  累计手续费: ${fees:>10,.2f}")
    print(f"  预算剩余:   ${inventory_mgr.total_value:>10,.0f}")
    print()

    # 持仓
    print("  📦 【持仓】")
    print(f"  {inventory_mgr.status_str()}")
    print()

    # 订单
    print("  📋 【订单】")
    print(f"  挂单中 - 买: {stats['active_buys']}单")
    print(f"  挂单中 - 卖: {stats['active_sells']}单")
    print(f"  成交笔数:    {stats['trade_count']}")
    buy_vol = stats["buy_volume"]
    sell_vol = stats["sell_volume"]
    print(f"  买入量: ${buy_vol:>12,.0f} | 卖出量: ${sell_vol:>12,.0f}")
    print()

    # 风控
    print("  🛡️ 【风控】")
    print(f"  {risk_mgr.status_str()}")
    print()

    # 速度建议
    # 简单判断：如果近期速度 < 平均需要速度的80%，提示加速
    remaining = VOLUME_TARGET - vol
    elapsed_h = volume_tracker.elapsed_seconds / 3600
    if elapsed_h > 0.1 and remaining > 0:
        recent_speed = v_summary["recent_speed_per_hour"]
        if recent_speed > 0:
            eta_h = remaining / recent_speed
            if eta_h > 48:
                print("  ⚠️  当前速度不足，建议切换到 mixed 或 turbo 模式")
            elif eta_h > 36:
                print("  ⚡ 速度偏慢，关注是否需要提速")
            else:
                print("  ✅ 速度正常")
        else:
            print("  ⚠️  近期无成交，检查挂单是否正常")

    print()
    print("═" * 60)
    print(f"  Ctrl+C 停止 | 最后更新: {time.strftime('%H:%M:%S')}")
    print("═" * 60)
