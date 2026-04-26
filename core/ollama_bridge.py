"""
Deep Shark Ollama Bridge 🦈
Connects the GTO engine to local Ollama models for natural language advice.

Architecture:
  GTO Engine (Python) → compute equity, strategy, ranges
  ↓
  Ollama Bridge → formats data into prompt → calls local model
  ↓  
  Strategy Advisor → returns structured advice + AI-generated explanation

Two-model strategy:
  Qwen2.5-Coder:32b — backbone logic (GTO, code)
  Qwen2.5-Coder:14b — fast Chinese advice generation
"""

import json
import urllib.request
import urllib.error
from typing import Dict, List, Optional, Tuple
from core.hand_evaluator import (
    evaluate_7, card_rank, card_suit, cards_str, hand_name, parse_card,
    RANK_NAMES, SUIT_NAMES
)
from core.equity_calc import equity_preflop, equity_postflop, hand_name_from_cards
from core.gto_solver import DecisionEngine, compute_mixed_strategy, _preflop_strategy, _postflop_strategy


OLLAMA_HOST = "http://localhost:11434"

# Available models on this machine
AVAILABLE_MODELS = {
    'qwen14b': 'qwen2.5-coder:14b',
    'qwen32b': 'qwen2.5-coder:32b',
    'deepseek': 'deepseek-coder-v2:16b-lite-instruct-q4_K_M',
}

DEFAULT_MODEL = 'qwen14b'  # Best for Chinese advice (fast + accurate)


class OllamaClient:
    """Simple HTTP client for Ollama API."""
    
    def __init__(self, host: str = OLLAMA_HOST):
        self.host = host
    
    def generate(self, model: str, prompt: str, 
                 max_tokens: int = 200,
                 temperature: float = 0.7,
                 timeout: int = 30) -> Tuple[str, int, int]:
        """
        Call Ollama generate API.
        Returns (response_text, token_count, duration_ms)
        """
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "num_predict": max_tokens,
                "temperature": temperature,
                "stop": ["\n\n", "---"]
            }
        }
        
        data = json.dumps(payload).encode('utf-8')
        req = urllib.request.Request(
            f"{self.host}/api/generate",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                result = json.loads(resp.read().decode('utf-8'))
                text = result.get("response", "").strip()
                tokens = result.get("eval_count", 0)
                duration = result.get("eval_duration", 0) // 1000000
                return (text, tokens, duration)
        except urllib.error.URLError as e:
            return (f"[Ollama 连接失败: {e.reason}]", 0, 0)
        except Exception as e:
            return (f"[错误: {str(e)}]", 0, 0)
    
    def is_available(self, model: str = DEFAULT_MODEL) -> bool:
        """Check if a model is available."""
        try:
            _, _, _ = self.generate(model, "ping", max_tokens=1, timeout=5)
            return True
        except:
            return False


class AIPokerAdvisor:
    """
    AI-powered poker advisor that combines:
    - GTO engine (mathematical foundation)
    - Ollama model (natural language, strategy intuition)
    """
    
    def __init__(self):
        self.engine = DecisionEngine()
        self.ollama = OllamaClient()
        self.last_analysis: Dict = {}
        self.last_prompt: str = ""
        self.last_ai_response: str = ""
        
        # Cache model status
        self._models_available = {}
    
    def analyze(self, hole_str: str, board_str: str = '',
                pot: float = 1.5, stack: float = 100,
                position: str = 'BTN', street: str = 'preflop',
                opponent_range: str = 'TAG',
                use_ai: bool = True,
                ai_model: str = DEFAULT_MODEL) -> Dict:
        """
        Full analysis with optional AI-generated advice.
        
        Returns dict with:
        - gto: GTO engine results (equity, strategy, best action)
        - ai_advice: AI-generated natural language advice (if use_ai=True)
        """
        hole = [parse_card(c.strip()) for c in hole_str.split() if c.strip()]
        board = [parse_card(c.strip()) for c in board_str.split() if c.strip()]
        
        # 1️⃣ Get GTO results
        result = self.engine.analyze(
            hole, board, pot, stack, position, opponent_range, street
        )
        
        # Pretty-print the hand info
        hand_info = self._format_hand(hole, board, street)
        hand_cat = self._get_hand_category(hole, board, street)
        
        gto_info = {
            'equity': result['equity_vs_random'],
            'best_action': result['recommended_action'],
            'bet_size': result['recommended_bet'],
            'pot_odds': result['pot_odds'],
            'position': position,
            'street': street,
            'pot': pot,
            'stack': stack,
            'strategy': result['strategy'],
        }
        
        full_result = {
            'gto': gto_info,
            'hand_name': hand_info,
            'hand_category': hand_cat,
            'ai_advice': '',
            'ai_model': '',
            'ai_tokens': 0,
            'ai_duration_ms': 0,
        }
        
        # 2️⃣ Generate AI advice if requested
        if use_ai:
            advice, tokens, duration = self._generate_ai_advice(
                hole, board, pot, stack, position, street,
                result, hand_info, model=ai_model
            )
            full_result['ai_advice'] = advice
            full_result['ai_model'] = ai_model
            full_result['ai_tokens'] = tokens
            full_result['ai_duration_ms'] = duration
        
        self.last_analysis = full_result
        return full_result
    
    def _format_hand(self, hole: List[int], board: List[int], street: str) -> str:
        """Format hand for prompting."""
        name = hand_name_from_cards(hole)
        if not board:
            return name
        b = cards_str(board)
        if street == 'flop' and len(board) == 3:
            return f"{name} on {b}"
        elif street == 'turn' and len(board) == 4:
            return f"{name} on {b}"
        else:
            return f"{name} full board {b}"
    
    def _get_hand_category(self, hole: List[int], board: List[int], street: str) -> str:
        """Get hand category description."""
        if not board or len(board + hole) != 7:
            return ""
        val, cat, best, _ = evaluate_7(hole, board)
        return hand_name(cat)
    
    def _generate_ai_advice(self, hole, board, pot, stack, 
                            position, street, gto_result, hand_info,
                            model=DEFAULT_MODEL) -> Tuple[str, int, int]:
        """
        Generate AI poker advice using local model.
        Constructs a detailed prompt with GTO data for the model to interpret.
        """
        equity = gto_result['equity_vs_random']
        action = gto_result['recommended_action']
        bet = gto_result['recommended_bet']
        strategy_items = list(gto_result['strategy'].items())[:3]
        strategy_str = ', '.join([f"{a}: {p}" for a, p in strategy_items])
        
        hand_cat = self._get_hand_category(hole, board, street)
        if hand_cat:
            hand_desc = "手牌评估: " + hand_cat
        else:
            hand_desc = ""
        
        position_desc = {
            'BTN': '按钮位(位置最好)', 'CO': '关刹位', 
            'MP': '中间位', 'UTG': '枪口位(位置最差)',
            'SB': '小盲', 'BB': '大盲'
        }.get(position, position)
        
        # Build prompt WITHOUT curly braces to avoid f-string issues
        prompt_parts = [
            "你是一个德州扑克GTO策略教练。",
            "",
            "GTO计算结果(必须严格遵守):",
            "- 手牌: " + hand_info,
            "- 评估: " + hand_desc if hand_desc else "",
            "- 位置: " + position_desc + " 阶段: " + street,
            "- 锅底: " + str(pot) + "BB 筹码: " + str(stack) + "BB",
            "- 胜率: " + equity,
            "- 最优动作: " + action + " (" + str(bet) + "BB)",
            "- 混合策略: " + strategy_str,
            "",
            "⚠️ 你的建议必须以最优动作为核心(动作: " + action + ")",
            "",
            "只需1-2句给出行动建议:",
        ]
        prompt = "\n".join(p for p in prompt_parts if p)
        
        # Resolve short model name to full Ollama model name
        full_model = AVAILABLE_MODELS.get(model, model)
        
        try:
            text, tokens, duration = self.ollama.generate(
                full_model, prompt, max_tokens=100, temperature=0.5  # lower temp for reliability
            )
            self.last_prompt = prompt
            self.last_ai_response = text
            return (text, tokens, duration)
        except Exception as e:
            error_msg = f"[AI建议不可用: {str(e)}]"
            return (error_msg, 0, 0)
    
    def quick_tip(self, hole_str: str, position: str = 'BTN',
                  use_ai: bool = True) -> str:
        """Quick preflop tip."""
        hole = [parse_card(c.strip()) for c in hole_str.split() if c.strip()]
        name = hand_name_from_cards(hole)
        
        if not use_ai:
            from core.equity_calc import equity_preflop
            win, tie, lose = equity_preflop(hole, 1, 1000)
            eq = win + tie * 0.5
            strat = _preflop_strategy(eq, position)
            best = max(strat.items(), key=lambda x: x[1])
            
            if best[0] == 'fold':
                return f"{name}: Equity {eq:.0f}%，建议弃牌"
            elif best[0] == 'call':
                return f"{name}: Equity {eq:.0f}%，建议跟注"
            elif 'raise' in best[0]:
                return f"{name}: Equity {eq:.0f}%（vs random），值得加注"
            return f"{name}: Equity {eq:.0f}%"
        
        prompt = f"德州扑克：{name}在{position}位。一句话建议？"
        text, _, _ = self.ollama.generate(
            AVAILABLE_MODELS['qwen14b'], prompt, max_tokens=80
        )
        return text if text else f"{name}: 位置{position}"


# ─── Interactive Shell ───

def interactive_shell():
    """Interactive poker AI advisor shell."""
    advisor = AIPokerAdvisor()
    
    print("\n" + "=" * 50)
    print("🦈 Deep Shark AI Advisor (Ollama Powered)")
    print("=" * 50)
    print()
    
    # Check if Ollama is running
    ollama_up = True
    try:
        ollama_client = OllamaClient()
        test = ollama_client.generate(
            AVAILABLE_MODELS['qwen14b'], 'ping', max_tokens=1, timeout=3
        )
        ollama_up = not test[0].startswith('[Ollama')
    except:
        ollama_up = False
    
    if ollama_up:
        print("✅ Ollama 连接正常 (Qwen2.5-Coder:14b)")
    else:
        print("⚠️ Ollama 未连接，使用纯 GTO 模式")
    print()
    
    print("输入格式: [手牌] [公共牌] [锅底] [位置] [阶段]")
    print("例子: 'Ah Kh | Kd 7c 2h | 20 | BTN | flop'")
    print("例子: 'Ac As | | 1.5 | UTG | preflop'")
    print("输入 'q' 退出\n")
    
    while True:
        try:
            inp = input(">> ").strip()
            if inp.lower() in ('q', 'quit', 'exit'):
                break
            
            parts = [p.strip() for p in inp.split('|')]
            
            if len(parts) >= 1:
                hole = parts[0]
            else:
                print("❌ 需要手牌")
                continue
            
            board = parts[1] if len(parts) > 1 else ''
            pot = float(parts[2]) if len(parts) > 2 and parts[2] else 1.5
            pos = parts[3].upper() if len(parts) > 3 and parts[3] else 'BTN'
            street = parts[4].lower() if len(parts) > 4 and parts[4] else 'preflop'
            
            result = advisor.analyze(
                hole_str=hole, board_str=board,
                pot=pot, stack=100,
                position=pos, street=street,
                use_ai=ollama_up
            )
            
            print()
            print(f"🎯 手牌: {result['hand_name']}")
            if result['hand_category']:
                print(f"📊 牌型: {result['hand_category']}")
            print(f"📈 Equity: {result['gto']['equity']}")
            print(f"🎲 最佳动作: {result['gto']['best_action']} ({result['gto']['bet_size']}BB)")
            print(f"📋 GTO策略: {result['gto']['strategy']}")
            
            if result['ai_advice']:
                print(f"\n🧠 AI教练: {result['ai_advice']}")
                if result['ai_tokens'] > 0:
                    print(f"  ({result['ai_tokens']} tokens, {result['ai_duration_ms']}ms)")
            
            print()
            
        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"❌ 错误: {e}")


# ─── Test ───
if __name__ == '__main__':
    print("=== Deep Shark Ollama Bridge Test ===\n")
    
    advisor = AIPokerAdvisor()
    
    # Check Ollama
    ollama_up = advisor.ollama.is_available(AVAILABLE_MODELS['qwen14b'])
    print(f"Ollama status: {'✅ UP' if ollama_up else '❌ DOWN'}")
    
    if not ollama_up:
        print("⚠️ Ollama 不可用！跳过 AI 测试。")
        exit(1)
    
    # Test 1: Preflop AKs BTN
    print("\n--- 测试1: AKs BTN 位 ---")
    r = advisor.analyze('Ah Kh', '', 1.5, 100, 'BTN', 'preflop', use_ai=True)
    print(f"GTO: {r['gto']['best_action']} ({r['gto']['bet_size']}BB)")
    print(f"AI教练: {r['ai_advice']}")
    print(f"  ({r['ai_tokens']}t, {r['ai_duration_ms']}ms)")
    
    # Test 2: AA UTG
    print("\n--- 测试2: AA UTG ---")
    r = advisor.analyze('Ac As', '', 1.5, 100, 'UTG', 'preflop', use_ai=True)
    print(f"GTO: {r['gto']['best_action']} ({r['gto']['bet_size']}BB)")
    print(f"AI教练: {r['ai_advice']}")
    
    # Test 3: TPTK flop
    print("\n--- 测试3: AKs TPTK flop ---")
    r = advisor.analyze('Ah Kh', 'Kd 7c 2h', 20, 100, 'BTN', 'flop', use_ai=True)
    print(f"GTO: {r['gto']['best_action']} ({r['gto']['bet_size']}BB)")
    print(f"AI教练: {r['ai_advice']}")
    
    # Test 4: Bluff
    print("\n--- 测试4: 72o bluff ---")
    r = advisor.analyze('7h 2c', 'Kd Qh Jc', 30, 100, 'BB', 'flop', use_ai=True)
    print(f"GTO: {r['gto']['best_action']} ({r['gto']['bet_size']}BB)")
    print(f"AI教练: {r['ai_advice']}")
    
    # Test 5: nuts
    print("\n--- 测试5: 天顺 ---")
    r = advisor.analyze('Th 9h', '8h 7d 6c', 15, 100, 'BTN', 'flop', use_ai=True)
    print(f"GTO: {r['gto']['best_action']} ({r['gto']['bet_size']}BB)")
    print(f"AI教练: {r['ai_advice']}")
