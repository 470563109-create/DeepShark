"""
Deep Shark Strategy Advisor 🦈
Combines hand evaluation, equity calculation, range analysis, and GTO solving
into actionable, human-readable advice.

This is the layer that turns numbers into decisions.
"""

from typing import Dict, List, Optional, Tuple
from core.hand_evaluator import (
    evaluate_7, card_rank, card_suit, cards_str, hand_name,
    RANK_NAMES, SUIT_NAMES, parse_card
)
from core.gto_solver import DecisionEngine, compute_mixed_strategy, GameState
from core.equity_calc import equity_preflop, equity_postflop
from core.range_analyzer import range_to_mask, range_to_percent

# 《小绿皮书》知识引擎
from core.little_green_book import LittleGreenBookAdvisor, hand_strength, preflop_verdict, classify_board, spr, outs_to_probability


class StrategyAdvisor:
    """
    Full poker strategy advisor.
    Takes game state → returns structured advice + natural language explanation.
    """
    
    def __init__(self):
        self.engine = DecisionEngine()
        self.gordon = LittleGreenBookAdvisor()
        self.last_analysis: Dict = {}
    
    def analyze_hand(self, hole_str: str, board_str: str = '',
                     pot: float = 1.5, stack: float = 100,
                     position: str = 'BTN', street: str = 'preflop',
                     opponent_range: str = 'TAG_BTN',
                     villain_action: str = '') -> Dict:
        """
        Analyze a poker hand and return comprehensive advice.
        
        Args:
            hole_str: e.g. 'Ah Kh'
            board_str: e.g. 'Kd 7c 2h' (empty for preflop)
            pot: current pot size in big blinds
            stack: effective stack in big blinds
            position: 'BTN', 'BB', 'CO', 'MP', 'UTG', 'SB'
            street: 'preflop', 'flop', 'turn', 'river'
            opponent_range: range string or named range
            villain_action: what opponent did (optional, for narrowing)
        """
        hole = [parse_card(c.strip()) for c in hole_str.split() if c.strip()]
        board = [parse_card(c.strip()) for c in board_str.split() if c.strip()]
        
        if street == 'preflop':
            result = self.engine.analyze(
                hole, board, pot, stack, position, opponent_range, 'preflop'
            )
        else:
            result = self.engine.analyze(
                hole, board, pot, stack, position, opponent_range, street
            )
        
        # Add natural language advice (Gordon-enhanced)
        advice_text = self._generate_advice(result)
        gordon_result = self.gordon.analyze_hand(
            hole_str, board_str, pot, stack, position, street
        )
        
        result['advice'] = advice_text
        result['gordon_advice'] = gordon_result.get('advice', '')
        result['gordon_tips'] = gordon_result.get('tips', [])
        result['gordon_texture'] = gordon_result.get('texture', '')
        result['gordon_spr'] = gordon_result.get('spr', '')
        result['hand_summary'] = self._summarize_hand(hole, board)
        result['position_assessment'] = self._assess_position(position)
        
        # 起手牌打分
        if len(hole) == 2:
            result['hand_score'] = hand_strength(hole_str.split()[0], hole_str.split()[1])
        
        self.last_analysis = result
        
        return result
    
    def _generate_advice(self, result: Dict) -> str:
        """Generate human-readable advice from analysis result."""
        action = result['recommended_action']
        equity_str = result['equity_vs_random']
        pot_odds = result['pot_odds']
        
        # Parse action type (handle 'check' edge case)
        if action == 'fold' or (action == 'check' and result.get('street') == 'preflop' and float(equity_str.rstrip('%')) < 30):
            advice = f"🤷 牌力偏弱（Equity {equity_str}），建议弃牌。"
        elif action == 'check' or action == 'call':
            advice = f"🤔 Equity {equity_str}，建议{'过牌观望' if action == 'check' else '跟住'}。"
            if action == 'call':
                advice += f" 锅底赔率 {pot_odds}，胜率够。"
        elif 'raise' in action or 'bet' in action:
            size = result['recommended_bet']
            verb = '加注到' if 'raise' in action else '下注'
            advice = f"💰 建议{verb} {size}BB。Equity {equity_str}，值得进攻。{result.get('gordon_advice', '')}"
            
            # Add GTO mixing note if applicable
            strategy = result.get('strategy', {})
            if len(strategy) >= 2:
                items = list(strategy.items())[:3]
                strategy_desc = ', '.join([f"{a} {p}" for a, p in items])
                advice += f" GTO混合策略：{strategy_desc}"
        elif 'all_in' in action:
            advice = f"🔥 全下！Equity {equity_str}，优势在我！"
        else:
            advice = f"当前 Equity {equity_str}，锅底赔率 {pot_odds}。{result.get('gordon_advice', '')}"
        
        return advice
    
    def _summarize_hand(self, hole: List[int], board: List[int]) -> str:
        """Summarize what hand the player has."""
        if not board:
            name = self._hand_name(hole)
            return f"你有 {name}"
        
        # If board has cards, evaluate combined hand
        if len(hole + board) == 7:
            result = evaluate_7(hole, board)
            hand = hand_name(result[1])
            return f"你有 {hand}"
        else:
            # Partial board (flop/turn with remaining cards to come)
            name = self._hand_name(hole)
            return f"你有 {name}，翻牌 {cards_str(board)}"
    
    def _hand_name(self, hole: List[int]) -> str:
        """Name a 2-card hand like 'AKs' or 'T9o'"""
        r1, r2 = card_rank(hole[0]), card_rank(hole[1])
        suited = card_suit(hole[0]) == card_suit(hole[1])
        
        if r1 >= r2:
            high, low = r1, r2
        else:
            high, low = r2, r1
        
        name = f"{RANK_NAMES[high]}{RANK_NAMES[low]}"
        if high == low:
            return name  # Pair
        elif suited:
            return f"{name}s"
        else:
            return f"{name}o"
    
    def _assess_position(self, position: str) -> str:
        """Assess position strength."""
        pos_order = ['BB', 'SB', 'UTG', 'MP', 'CO', 'BTN']
        if position in pos_order:
            idx = pos_order.index(position)
            strength = idx / (len(pos_order) - 1)
            if strength >= 0.8:
                return f"位置好（{position}），最后一个行动，信息优势最大"
            elif strength >= 0.5:
                return f"位置一般（{position}），中间位置，需要谨慎"
            else:
                return f"位置差（{position}），先行动，需要强牌才玩"
        return f"位置: {position}"
    
    def quick_tip(self, hole_str: str, position: str = 'BTN') -> str:
        """Quick preflop tip without full analysis."""
        hole = [parse_card(c.strip()) for c in hole_str.split() if c.strip()]
        name = self._hand_name(hole)
        
        # Simple preflop heuristic
        r1, r2 = card_rank(hole[0]), card_rank(hole[1])
        suited = card_suit(hole[0]) == card_suit(hole[1])
        
        if r1 == r2:
            return f"{name}：好牌，翻到三条的机会 12%，可以玩"
        elif r1 >= 10 and r2 >= 10:
            return f"{name}：两张高牌，很不错的起手牌"
        elif r1 >= 10 and r2 >= 5 and suited:
            return f"{name}s：同花连张，有潜力"
        elif r1 >= 10:
            return f"{name}：一张高牌，看翻牌再决定"
        elif suited and abs(r1 - r2) <= 2:
            return f"{name}s：同花连张，投机牌，位置好可以玩"
        else:
            return f"{name}：牌力一般，建议弃牌"


def interactive_loop():
    """Interactive poker advisor. Enter hands and get advice."""
    advisor = StrategyAdvisor()
    
    print("🦊 Deep Shark Strategy Advisor")
    print("=" * 50)
    print("例: 'Ah Kh' / 'Kd 7c 2h' / flop / BTN")
    print("输入 'q' 退出\n")
    
    while True:
        try:
            hole = input("你的手牌: ").strip()
            if hole.lower() in ('q', 'quit', 'exit'):
                break
            
            board = input("公共牌(空=无): ").strip()
            street_input = input("阶段(preflop/flop/turn/river): ").strip().lower()
            pos = input("位置(BTN/SB/BB/CO/MP/UTG): ").strip().upper()
            pot_str = input("锅底(BB): ").strip()
            
            pot = float(pot_str) if pot_str else 1.5
            street = street_input if street_input else 'preflop'
            position = pos if pos else 'BTN'
            
            result = advisor.analyze_hand(
                hole_str=hole,
                board_str=board,
                pot=pot,
                stack=100,
                position=position,
                street=street
            )
            
            print("\n" + "=" * 50)
            print(f"🎯 {result['hand_summary']}")
            print(f"🎲 Equity: {result['equity_vs_random']}")
            print(f"📊 策略: {result['strategy']}")
            print(f"💡 建议: {result['advice']}")
            print(f"📍 {result['position_assessment']}")
            print("=" * 50 + "\n")
            
        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"❌ 错误: {e}")


if __name__ == '__main__':
    print("=== Strategy Advisor Test ===\n")
    
    advisor = StrategyAdvisor()
    
    # Test scenarios
    scenarios = [
        ("Ah Kh", "", "preflop", "BTN"),
        ("Ah Kh", "Kd 7c 2h", "flop", "BTN"),
        ("Ac As", "", "preflop", "UTG"),
        ("Jh Th", "Qd 9h 2c", "flop", "CO"),
        ("7h 2c", "", "preflop", "SB"),
    ]
    
    for hole, board, street, pos in scenarios:
        result = advisor.analyze_hand(hole, board, pot=1.5, stack=100,
                                       position=pos, street=street)
        print(f"🎯 {hole}")
        print(f"   {result['hand_summary']}")
        if board:
            print(f"   翻牌: {board}")
        print(f"   {result['position_assessment']}")
        print(f"   Equity: {result['equity_vs_random']}")
        print(f"   💡 {result['advice']}")
        print()
