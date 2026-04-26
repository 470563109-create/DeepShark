"""
Deep Shark Terminal UI 🦈
Full terminal-based poker advisor interface.
Combines OCR (if available) + manual input + GTO engine + AI coach.
"""

import os
import sys
from typing import Dict, Optional

from core.strategy import StrategyAdvisor
from core.ollama_bridge import AIPokerAdvisor, AVAILABLE_MODELS
from ocr import read_table_from_image, manual_entry


def clear_screen():
    """Clear terminal screen."""
    os.system('clear' if os.name == 'posix' else 'cls')


def print_banner():
    """Print Deep Shark banner."""
    banner = r"""
   ╔═══════════════════════════════════════╗
   ║       🦈  Deep Shark  v0.2           ║
   ║     德州扑克 AI 策略教练              ║
   ╚═══════════════════════════════════════╝
    """
    print(banner)


def print_hand_matrix():
    """Print a preflop hand matrix reference."""
    print("   │  A  K  Q  J  T  9  8  7  6  5  4  3  2")
    print("───┼────────────────────────────────────────")
    ranks = ['A', 'K', 'Q', 'J', 'T', '9', '8', '7', '6', '5', '4', '3', '2']
    for i, r in enumerate(ranks):
        line = f" {r} │"
        for j in range(13):
            if i == j:
                line += "  PP"  # Pair
            elif i < j:
                line += f" {ranks[j]}{r}s"  # Suited
            else:
                line += f" {r}{ranks[j]}o"  # Offsuit
        print(line)


def select_quick_scenario() -> Optional[Dict]:
    """Select from common poker scenarios for quick testing."""
    scenarios = [
        ("1", "Top Pair Top Kicker", "Ah Kh", "Kd 7c 2h", 20, "BTN", "flop"),
        ("2", "Pocket Aces", "Ac As", "", 1.5, "UTG", "preflop"),
        ("3", "AKs on Button", "Ah Kh", "", 1.5, "BTN", "preflop"),
        ("4", "Open-ended Straight Draw", "Jh Th", "Qd 9h 2c", 15, "CO", "flop"),
        ("5", "Flush Draw", "Ah 2h", "Kh 7d 3h", 12, "BTN", "flop"),
        ("6", "Bluff Opportunity", "7h 2c", "Kd Qd Jc", 30, "BB", "flop"),
        ("7", "Pocket 9s on Draw Heavy Board", "9h 9d", "8s 7h 6c", 18, "MP", "flop"),
        ("8", "Big Slick (AKo) Under the Gun", "Ac Ks", "", 1.5, "UTG", "preflop"),
        ("9", "Suited Connector (65s)", "6h 5h", "", 1.5, "BTN", "preflop"),
    ]
    
    print("\n📋 快速场景选择:")
    print("-" * 50)
    for key, desc, *_ in scenarios:
        print(f"  [{key}] {desc}")
    print("  [0] 自定义输入")
    
    choice = input("\n选择场景: ").strip()
    
    for key, _, hole, board, pot, pos, street in scenarios:
        if choice == key:
            return {
                "hole": hole, "board": board,
                "pot": pot, "position": pos,
                "street": street, "stack": 100
            }
    
    return None


def input_hand_info() -> Dict:
    """Let user input hand information."""
    print("\n📝 牌局信息输入:")
    print("-" * 50)
    
    # Try OCR first
    try_ocr = input("读取截图? (y/n, default n): ").strip().lower()
    if try_ocr == 'y':
        img_path = input("截图路径: ").strip()
        if os.path.exists(img_path):
            ocr_result = read_table_from_image(img_path)
            if "error" not in ocr_result and ocr_result["card_texts"]:
                print(f"  识别到手牌: {ocr_result['hole_cards']}")
                print(f"  识别到公共牌: {ocr_result['board_cards']}")
                use_ocr = input("使用OCR结果? (y/n): ").strip().lower()
                if use_ocr == 'y':
                    return _ocr_state_to_input(ocr_result)
    
    # Manual input
    hole = input("手牌 (如 'Ah Kh'): ").strip()
    board = input("公共牌 (如 'Kd 7c 2h', 空=预翻牌): ").strip()
    
    pot_str = input("锅底大小 (BB): ").strip()
    pot = float(pot_str) if pot_str else 1.5
    
    pos = input("位置 (BTN/SB/BB/CO/MP/UTG): ").strip().upper() or "BTN"
    
    street = input("阶段 (preflop/flop/turn/river): ").strip().lower() or "preflop"
    
    stack_str = input("有效筹码 (BB, 默认100): ").strip()
    stack = float(stack_str) if stack_str else 100.0
    
    return {
        "hole": hole, "board": board,
        "pot": pot, "position": pos,
        "street": street, "stack": stack
    }


def run_analysis(info: Dict, use_ai: bool = True):
    """Run full analysis and display results."""
    
    # Use the AI-powered advisor
    advisor = AIPokerAdvisor()
    
    # Show what we're analyzing
    hole_display = info['hole'] or "None"
    board_display = info['board'] or "None"
    street = info['street']
    pos = info['position']
    pot = info['pot']
    
    print(f"\n{'='*50}")
    print(f"  手牌: {hole_display}")
    if board_display != "None":
        print(f"  公共牌: {board_display}")
    print(f"  阶段: {street}  |  位置: {pos}  |  锅底: {pot}BB")
    print(f"{'='*50}")
    
    # Run analysis
    result = advisor.analyze(
        hole_str=info['hole'],
        board_str=info['board'],
        pot=pot,
        stack=info.get('stack', 100),
        position=pos,
        street=street,
        use_ai=use_ai
    )
    
    # Display results
    print(f"\n📊 牌型: {result['hand_name']}", end="")
    if result['hand_category']:
        print(f" → {result['hand_category']}", end="")
    print()
    
    print(f"📈 Equity: {result['gto']['equity']}")
    print(f"🎲 GTO建议: {result['gto']['best_action']} ({result['gto']['bet_size']}BB)")
    print(f"📋 混合策略: {result['gto']['strategy']}")
    
    if result['ai_advice'] and not result['ai_advice'].startswith('['):
        print(f"\n🧠 AI教练建议:")
        for line in result['ai_advice'].split('\n'):
            if line.strip():
                print(f"   {line}")
    
    # Position assessment
    pos_assessment = {
        'BTN': '📍 按钮位：行动顺序最后，信息最多',
        'CO': '📍 关刹位：次优位置',
        'MP': '📍 中间位：需要谨慎',
        'UTG': '📍 枪口位：先行动，需要强牌',
        'SB': '📍 小盲位：翻牌后位置差',
        'BB': '📍 大盲位：已经投入盲注',
    }.get(pos, f"📍 {pos}")
    print(f"\n{pos_assessment}")
    
    # Pot odds analysis
    eq_val = float(result['gto']['equity'].rstrip('%'))
    if 'pot_odds' in result['gto']:
        po_val_str = result['gto']['pot_odds'].rstrip('%')
        try:
            po_val = float(po_val_str)
            if eq_val > po_val:
                print(f"✅ Equity {eq_val:.0f}% > 锅底赔率 {po_val:.0f}% → 正期望值")
            else:
                print(f"⚠️ Equity {eq_val:.0f}% < 锅底赔率 {po_val:.0f}% → 负期望值")
        except:
            pass


def main_menu():
    """Main interactive menu."""
    while True:
        clear_screen()
        print_banner()
        
        print("  1️⃣  自定义牌局分析")
        print("  2️⃣  快速牌局（预设场景）")
        print("  3️⃣  📖 起手牌参考")
        print("  4️⃣  🤖 起手牌快速评估")
        print("  0️⃣  退出")
        
        choice = input("\n请选择: ").strip()
        
        if choice == '0':
            print("\n👋 Bye! 下次再来学扑克")
            break
        
        elif choice == '1':
            info = input_hand_info()
            if info['hole']:
                run_analysis(info, use_ai=True)
            input("\n按回车继续...")
        
        elif choice == '2':
            scenario = select_quick_scenario()
            if scenario:
                run_analysis(scenario, use_ai=True)
            input("\n按回车继续...")
        
        elif choice == '3':
            clear_screen()
            print("📖 起手牌参考")
            print("=" * 50)
            print("""
顶级起手牌 (VPIP): AA, KK, QQ, JJ, AKs
强起手牌: TT, AK, AQs, AJs, KQs, 99
中等: 88, ATs, AQ, KJs, QJs, JTs, 77
投机: 66-22, A9s-A2s, KTs, QTs, J9s, T9s-76s
其他: 谨慎对待, 特别是前位
            
位置与起手牌宽度的关系:
- UTG (枪口): ~10% 最紧
- MP (中间): ~15%
- CO (关刹): ~20%
- BTN (按钮): ~30% 最松
- SB/BB: 看赔率决定
            """)
            input("\n按回车继续...")
        
        elif choice == '4':
            hole = input("输入手牌 (如 'Ah Kh'): ").strip()
            if hole:
                from core.ollama_bridge import AIPokerAdvisor
                advisor = AIPokerAdvisor()
                pos = input("位置 (默认BTN): ").strip().upper() or "BTN"
                tip = advisor.quick_tip(hole, pos, use_ai=True)
                print(f"\n💡 {tip}")
            input("\n按回车继续...")


if __name__ == '__main__':
    main_menu()
