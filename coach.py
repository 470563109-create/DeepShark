"""
Deep Shark Rapid Coach 🦈⚡
Ultra-fast poker AI for real-time play.
No AI overhead — pure GTO engine in <100ms.

Workflow:
  1. You: 瞄一眼手牌+公共牌
  2. You: 迅速说出/打出 [手牌] [公共牌] [锅底]
  3. Me: 100ms内给出最优操作指令
  
Format: "Ah Kh" or "Ah Kh | Kd 7c 2h | 20"
"""

import sys
import os
import time
from typing import Dict, Optional, List, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.gto_solver import DecisionEngine
from core.hand_evaluator import parse_card, cards_str, hand_name, evaluate_7
from core.equity_calc import hand_name_from_cards, equity_preflop, equity_postflop

# ═══════════════════════════════════════════
#  Action Mapping (GTO output → human instruction)
# ═══════════════════════════════════════════

ACTION_MAP = {
    'fold':       ('Fold', '弃牌', '❌'),
    'check':      ('Check', '过牌', '👀'),
    'call':       ('Call', '跟注', '✅'),
    'bet_33':     ('Bet 1/3 Pot', '下注33%锅底', '💰'),
    'bet_50':     ('Bet 1/2 Pot', '下注50%锅底', '💰'),
    'bet_75':     ('Bet 3/4 Pot', '下注75%锅底', '💰💰'),
    'bet_100':    ('Bet 100% Pot', '下注等同锅底', '💰💰'),
    'bet_150':    ('Bet 1.5x Pot', '下注1.5倍锅底', '💰💰💰'),
    'raise_2.0':  ('Raise to 2BB', '加注到2BB', '⬆️'),
    'raise_2.5':  ('Raise to 2.5BB', '加注到2.5BB', '⬆️'),
    'raise_3.0':  ('Raise to 3BB', '加注到3BB', '⬆️'),
    'raise_4.5':  ('Raise to 4.5BB', '加注到4.5BB', '⬆️⬆️'),
    'all_in':     ('ALL IN!', '全下！', '💀'),
}

STREET_NAMES = {
    'preflop': '翻牌前',
    'flop': '翻牌', 
    'turn': '转牌',
    'river': '河牌',
}

POSITION_NAMES = {
    'BTN': '按钮位', 'CO': '关刹位', 'MP': '中间位', 
    'UTG': '枪口位', 'SB': '小盲', 'BB': '大盲',
}

# ═══════════════════════════════════════════
#  Engine
# ═══════════════════════════════════════════

class RapidCoach:
    """
    Ultra-fast poker coach. GTO engine only, no AI.
    Optimized for real-time play (<100ms response).
    """
    
    def __init__(self):
        self.engine = DecisionEngine()
        self.last_advice: Dict = {}
        self.hand_history: List[Dict] = []
        self.total_advised = 0
    
    def advise(self, hole_str: str, board_str: str = '',
               pot: float = 1.5, stack: float = 100,
               position: str = 'BTN', street: str = '',
               opponent_range: str = 'TAG') -> Dict:
        """
        Give poker advice. Returns actionable instruction.
        
        Input format:
          "Ah Kh"                    → preflop, 1.5BB
          "Ah Kh | Kd 7c 2h | 20"    → flop, 20BB pot
          "Ac As | Kd 7c 2h | 15 | CO" → flop, 15BB, CO position
        """
        hole = [parse_card(c.strip()) for c in hole_str.split() if c.strip()]
        board = [parse_card(c.strip()) for c in board_str.split() if c.strip()]
        
        # Auto-detect street from board
        if not street:
            if not board:
                street = 'preflop'
            elif len(board) == 3:
                street = 'flop'
            elif len(board) == 4:
                street = 'turn'
            elif len(board) == 5:
                street = 'river'
            else:
                street = 'preflop'
        
        # Run GTO engine
        start = time.time()
        result = self.engine.analyze(
            hole, board, pot, stack, position, opponent_range, street
        )
        elapsed = (time.time() - start) * 1000
        
        action = result['recommended_action']
        bet_size = result['recommended_bet']
        equity = result['equity_vs_random']
        strategy = result['strategy']
        
        # Get hand info
        hand_name = hand_name_from_cards(hole)
        
        # Get hand category (if postflop)
        hand_cat = ""
        if board:
            try:
                val, cat, best, _ = evaluate_7(hole, board)
                hand_cat = hand_name(cat)
            except:
                pass
        
        # Human-readable action
        en, cn, emoji = ACTION_MAP.get(action, (action, action, '🎯'))
        
        # Build advice
        advice = {
            'action': action,
            'action_en': en,
            'action_cn': cn,
            'action_emoji': emoji,
            'bet_size': bet_size,
            'equity': equity,
            'equity_pct': equity,
            'strategy': strategy,
            'hand_name': hand_name,
            'hand_cat': hand_cat,
            'hole': hole_str,
            'board': board_str,
            'pot': pot,
            'position': position,
            'street': street,
            'street_cn': STREET_NAMES.get(street, street),
            'position_cn': POSITION_NAMES.get(position, position),
            'elapsed_ms': f"{elapsed:.0f}ms",
        }
        
        # Store
        self.last_advice = advice
        self.hand_history.append(advice)
        self.total_advised += 1
        
        return advice
    
    def format_advice(self, advice: Dict) -> str:
        """Format advice as a short, clear instruction."""
        lines = [
            "",
            f"  {advice['action_emoji']}  {advice['action_cn']}  ({advice['action_en']})",
            f"  ─── {advice['hand_name']} | {advice['equity']} equity",
        ]
        
        if advice['hand_cat']:
            lines.append(f"  🏆 {advice['hand_cat']}")
        
        if advice['action'] not in ('fold', 'check', 'call'):
            bet = advice['bet_size']
            if bet > 0:
                pot = advice['pot']
                if pot > 0:
                    lines.append(f"  💰 金额: {bet}BB (锅底 {advice['pot']}BB 的 {bet/pot*100:.0f}%)")
                else:
                    lines.append(f"  💰 金额: {bet}BB")
        
        lines.append(f"  ⚡ {advice['elapsed_ms']}")
        
        return '\n'.join(lines)
    
    def format_short(self, advice: Dict) -> str:
        """Ultra short format for rapid play."""
        return f"{advice['action_emoji']} {advice['action_cn']} | {advice['hand_name']} {advice['equity']}"


# ═══════════════════════════════════════════
#  CLI
# ═══════════════════════════════════════════

def clear():
    os.system('clear' if os.name == 'posix' else 'cls')

def main():
    coach = RapidCoach()
    
    clear()
    print("🦈⚡ Deep Shark 极速教练")
    print("─" * 40)
    print("输入格式:")
    print("  Ah Kh                 → 翻牌前(1.5BB按钮位)")
    print("  Ah Kh | Kd 7c 2h      → 翻牌(20BB按钮位)")
    print("  Ah Kh | | 10 | CO     → 翻牌前(10BB枪口位)")
    print("  h history             → 查看历史")
    print("  q quit                → 退出")
    print()
    
    while True:
        try:
            raw = input("🎯 ").strip()
            
            if raw.lower() in ('q', 'quit', 'exit'):
                break
            elif raw.lower() == 'h':
                print(f"\n📋 本局已建议 {coach.total_advised} 手")
                for i, a in enumerate(coach.hand_history[-10:], 1):
                    print(f"  {i}. {a['action_emoji']} {a['hand_name']}: {a['action_cn']} ({a['equity']})")
                print()
                continue
            elif not raw:
                continue
            
            # Parse input
            parts = [p.strip() for p in raw.split('|')]
            
            hole = parts[0] if len(parts) >= 1 else ""
            board = parts[1] if len(parts) >= 2 else ""
            pot = float(parts[2]) if len(parts) >= 3 and parts[2] else 1.5
            pos = parts[3].upper() if len(parts) >= 4 and parts[3] else 'BTN'
            
            if not hole:
                print("  需要输入手牌")
                continue
            
            advice = coach.advise(hole, board, pot, 100, pos)
            print(coach.format_advice(advice))
            print()
            
        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"  ❌ 错误: {e}")
            print("  格式: Ah Kh | Kd 7c 2h | 20 | BTN")
            print()


if __name__ == '__main__':
    main()
