"""
《小绿皮书》— Phil Gordon 德州扑克核心知识库
=============================================
"The Little Green Book of Poker" — 全部核心知识形式化。

涵盖：概率公式 | 起手牌 | 赔率 | 位置 | 牌面纹理 | 读牌 | 资金管理
"""

from typing import Dict, List, Optional, Tuple
import math

# ============================================================
# 第一章：概率与数学 — Gordon's 2-4 Rule 等
# ============================================================

def outs_to_probability(outs: int, streets: int = 1) -> float:
    """补牌→成牌概率。Gordon 二四法则：1街×2%，2街×4%。更精确版内建。"""
    if outs <= 0:
        return 0.0
    if streets == 1:
        return outs * 2.13 / 100
    else:
        r = 47 - outs
        return 1.0 - (r / 47) * ((r - 1) / 46)

OUTS_REFERENCE = {
    "pair_to_set": 2,
    "two_pair_to_full_house": 4,
    "inside_straight": 4,
    "open_ended_straight": 8,
    "flush_draw": 9,
    "flush_draw_plus_overs": 15,
    "open_ended_plus_flush": 15,
    "royal_draw": 21,
}

def pot_odds(call_amount: float, total_pot: float) -> float:
    """底池赔率 = 跟注额 / (跟注后总底池)"""
    return call_amount / (total_pot + call_amount)

def implied_odds(call_amount: float, current_pot: float,
                 remaining_stack: float, hit_p: float) -> float:
    """隐含赔率，考虑后续能赢的筹码"""
    expected_win = current_pot + remaining_stack * hit_p
    return call_amount / (call_amount + expected_win)

def total_equity(hand_eq: float, fold_p: float) -> float:
    """总权益 = 弃牌率收益 + 摊牌收益"""
    return fold_p * 1.0 + (1 - fold_p) * hand_eq

def expected_value(win_p: float, win_amt: float, lose_p: float, lose_amt: float) -> float:
    return win_p * win_amt - lose_p * lose_amt

def spr(eff_stack: float, pot: float) -> float:
    """筹码底池比 Stack-to-Pot Ratio"""
    return eff_stack / pot if pot > 0 else 999.0

def spr_zone(spr_val: float) -> str:
    if spr_val < 4:
        return "⚡ 浅筹码区 — 顶对以上即可全下"
    elif spr_val < 12:
        return "📐 中间区 — 需要中等以上牌力"
    else:
        return "📏 深筹码区 — 技巧、位置、范围更重要"


# ============================================================
# 第二章：起手牌选择 + 打分体系
# ============================================================

POSITION_VPIP = {
    "UTG": 0.12, "MP": 0.16, "CO": 0.22, "BTN": 0.28, "SB": 0.20, "BB": 0.15,
}

def hand_strength(card_a: str, card_b: str) -> float:
    """
    Phil Gordon 起手牌打分体系。
    AA=42(最高), 72o=12(最低)
    前位推荐≥28，后位推荐≥18
    
    传入格式: "Ah", "Kh" 或 "A", "A" (对子)
    """
    rmap = {'A': 16, 'K': 14, 'Q': 13, 'J': 12,
            'T': 11, '9': 10, '8': 9, '7': 8,
            '6': 7, '5': 6, '4': 5, '3': 4, '2': 3}
    # 兼容 "Ah" 或 "A" 两种格式
    rank_a = card_a[0] if card_a else '?'
    rank_b = card_b[0] if card_b else '?'
    if rank_a not in rmap or rank_b not in rmap:
        # 尝试用卡牌格式如 "Ah"
        return hand_strength(card_a[0], card_b[0]) if len(card_a) >= 1 and len(card_b) >= 1 else 0
    r1 = rmap[rank_a]
    r2 = rmap[rank_b]
    suited = len(card_a) >= 2 and len(card_b) >= 2 and card_a[1] == card_b[1]
    if rank_a == rank_b:
        base = max(r1, r2) * 2 + 10  # 对子加成
    else:
        high, low = max(r1, r2), min(r1, r2)
        base = high * 2 + low
        if high - low <= 2:
            base += 4  # 连张奖励
        if suited:
            base += 2  # 同花奖励
    return base

def preflop_verdict(hole_str: str, position: str = "BTN") -> Dict:
    """Gordon 起手牌建议"""
    parts = hole_str.strip().upper().split()
    if len(parts) < 2:
        return {"score": 0, "verdict": "无效手牌"}
    score = hand_strength(parts[0], parts[1])
    thresholds = {"UTG": 28, "MP": 24, "CO": 22, "BTN": 18, "SB": 20, "BB": 20}
    th = thresholds.get(position, 22)
    if score >= th + 8:
        v = f"💪 强牌(得分{score})！加注。大牌快速造池。"
    elif score >= th:
        v = f"👍 可玩(得分{score})。位置{position}合适。"
    else:
        v = f"👎 太弱(得分{score})，{position}位建议弃牌。小对子只便宜看翻牌。"
    return {"score": score, "threshold": th, "verdict": v}


# ============================================================
# 第三章：翻牌纹理分析
# ============================================================

def classify_board(board: List[str]) -> Dict:
    """
    翻牌纹理分类 + 推荐下注策略。
    干燥→高频小注，湿润→低频大注，成对→少诈唬。
    """
    if len(board) < 3:
        return {"texture": "翻前"}
    ranks = [c[0] for c in board]
    suits = [c[1] for c in board]
    rv = {'2':2,'3':3,'4':4,'5':5,'6':6,'7':7,'8':8,'9':9,
          'T':10,'J':11,'Q':12,'K':13,'A':14}
    vals = sorted(rv.get(r, 0) for r in ranks)
    has_pair = len(set(ranks)) < 3
    two_tone = len(set(suits)) == 2
    monotone = len(set(suits)) == 1
    gaps = [vals[i+1]-vals[i] for i in range(len(vals)-1)]
    connected = all(g <= 2 for g in gaps)
    wet = two_tone and connected
    dry = not has_pair and not two_tone and not connected

    tags = []
    if has_pair: tags.append("成对")
    if monotone: tags.append("三同花")
    if two_tone and not monotone: tags.append("两同花")
    if connected: tags.append("连张")
    if all(v >= 10 for v in vals): tags.append("高牌")
    if wet: tags.append("💦湿润")
    if dry: tags.append("🌵干燥")

    if has_pair:       freq, size = 0.40, 0.50
    elif monotone:     freq, size = 0.50, 0.50
    elif wet:          freq, size = 0.55, 0.75
    elif dry:          freq, size = 0.80, 0.33
    else:              freq, size = 0.65, 0.50

    tips = []
    if has_pair: tips.append("成对牌面少诈唬")
    if dry: tips.append("干燥→高频小注(1/3)")
    if wet: tips.append("湿润→有牌才大注")
    if monotone: tips.append("三同花多过牌")
    if connected: tips.append("连张注意顺子")
    tips.append(f"c-bet频率{freq*100:.0f}%")

    return {
        "texture": " / ".join(tags),
        "tags": tags,
        "cbet_freq": freq,
        "cbet_size": size,
        "tips": tips,
        "has_pair": has_pair,
        "wet": wet,
        "dry": dry,
    }

def cbet_decision(flop_aggressor: bool, board: Dict, pos: str, opps: int) -> bool:
    f = board.get("cbet_freq", 0.65) if flop_aggressor else 0.3
    f *= (0.6 ** max(0, opps - 1))
    if pos in ("BTN", "CO"): f *= 1.2
    elif pos in ("SB", "BB"): f *= 0.8
    return f >= 0.5


# ============================================================
# 第四章：对手类型与范围阅读
# ============================================================

OPPONENT_STYLES = {
    "TAG": "紧凶—入池15%加注合理，最稳固",
    "LAG": "松凶—入池25%+加注高，难对付",
    "fish": "松被动—入池高但少加注，别诈唬他",
    "rock": "紧弱—只玩强牌，可以诈唬",
}

def detect_style(vpip: float, pfr: float) -> str:
    if vpip > 0.22 and pfr > 0.12:  return "LAG 松凶"
    if vpip < 0.18 and pfr > 0.10:  return "TAG 紧凶"
    if vpip > 0.22 and pfr < 0.08:  return "Calling Station 松被动"
    return "Rock 紧弱"


# ============================================================
# 第五章：经典窍门 20 条 (Phil Gordon)
# ============================================================

TIPS = {
    1: "要么加注要么弃，别跟注后翻牌没中就弃。",
    2: "翻牌中顶对就下注保护。别让对手免费看顺子同花。",
    3: "翻牌前你加注的，翻牌后至少下½底池。",
    4: "拿到大牌别慢打。快速造池。",
    5: "口袋对翻不到三条只是小对子，别跟太重。",
    6: "别在多人底池诈唬。",
    7: "同花听牌约35%命中，需要好赔率。",
    8: "位置就是力量。没位置玩更少的牌。",
    9: "对手翻牌check-call后转牌再check→他没中牌，可以诈唬。",
    10: "小对子只在能便宜看翻牌时玩。",
    11: "AK只是听牌。翻牌没中要小心。",
    12: "下注大小要统一。价值下注和诈唬用一样尺寸。",
    13: "连续两街示弱后，第三街诈唬成功率最高。",
    14: "深筹码时间花连张价值高于AK。",
    15: "新手最爱跟注。别跟注，加注或弃。",
    16: "下注目的：让好牌弃牌，或让差牌跟注。",
    17: "想对手有什么牌，做让他最难打的事。",
    18: "大底池时错误代价大，只做高概率决策。",
    19: "准备翻牌全下时，翻前加注更大。",
    20: "欺骗只对会思考下注意义的对手有用。",
}

# ============================================================
# 第六章：资金管理
# ============================================================

BANKROLL = {
    "cash": "至少20个买入(100BB=1买入)，输5个降级",
    "mtt": "至少50-100个买入，波动更大",
    "tilt": "输1个买入走5分钟，输3个当日下桌",
    "golden": "不要用你输不起的钱打牌。输钱后不要试图翻本。",
}


# ============================================================
# 第七章：综合顾问
# ============================================================

class LittleGreenBookAdvisor:
    """小绿皮书策略顾问——全知识体系应用到具体牌局"""

    def analyze_pot_odds(self, call: float, pot: float, outs: int, streets: int = 1) -> Dict:
        po = pot_odds(call, pot)
        hp = outs_to_probability(outs, streets)
        ev = expected_value(hp, pot+call, 1-hp, call)
        profit = hp >= po
        return {
            "pot_odds": f"{po*100:.1f}%",
            "hit_chance": f"{hp*100:.1f}%",
            "ev": f"{ev:.2f}",
            "profitable": profit,
            "say": "✅ 赔率够，可以跟" if profit else "❌ 赔率不够，弃牌",
        }

    def bluff_advice(self, pot: float, bet: float, fold_est: float, hand_eq: float) -> Dict:
        be = bet / (bet + pot)
        ok = fold_est >= be
        return {
            "break_even": f"{be*100:.0f}%",
            "fold_estimate": f"{fold_est*100:.0f}%",
            "should_bluff": ok,
            "say": "🃏 可以诈唬" if ok else "❌ 别诈唬",
        }

    def analyze_hand(self, hole: str, board: str = "",
                     pot: float = 1.5, stack: float = 100,
                     pos: str = "BTN", street: str = "preflop") -> Dict:
        """
        Gordon 全面分析。返回{advice, tips[], texture{}}。
        内部调用 equity_calc。
        """
        from core.equity_calc import equity_preflop, equity_postflop
        from core.hand_evaluator import parse_card

        # 处理 "72o", "AKs" 等手牌缩写: 先拆成标准格式
        if board:
            bp = [parse_card(c.strip()) for c in board.strip().split() if len(c.strip()) >= 2]
        else:
            bp = []
        
        # 手牌：支持 "Ah Kh" 或 "AA"(对子缩写)
        hole_parts_raw = [c.strip() for c in hole.strip().split() if c.strip()]
        if len(hole_parts_raw) == 2:
            hp = []
            for c in hole_parts_raw:
                if len(c) == 2 and c[0] in 'AKQJT98765432' and c[1] in 'shdc':
                    hp.append(parse_card(c))
                elif len(c) == 1 or (len(c) == 2 and c[1] in 'o'):
                    # 如 "7/2" 或 "A/K" 不带花色 → 跳过 equity 计算只打分
                    pass
            if not hp:
                # 尝试用位置推断（跳过 equity 计算）
                pass
        else:
            hp = [parse_card(c.strip()) for c in hole_parts_raw if len(c.strip()) >= 2]

        if not hp:
            return {"advice": "无手牌", "tips": []}

        # Equity 计算（跳过无花色缩写牌）
        has_equiv = all(len(c) >= 2 and c[0] in 'AKQJT98765432' and c[1] in 'shdc' for c in hole.split())
        if has_equiv:
            if street == "preflop" or not bp:
                w, t, _ = equity_preflop(hp, 1, 300)
            else:
                w, t, _ = equity_postflop(hp, bp, 1, 300)
            eq = w + t * 0.5
        else:
            eq = 50.0  # 默认（用于无花色缩写）

        # 牌面纹理
        tex = classify_board(board.split()) if board else {}
        sp = spr(stack, pot)

        # 构建建议
        tips = []
        advice = ""

        if street == "preflop":
            hole_parts = hole.strip().upper().split()
            if len(hole_parts) >= 2:
                sc = hand_strength(hole_parts[0], hole_parts[1])
            else:
                sc = 0
            th = {"UTG": 28, "MP": 24, "CO": 22, "BTN": 18, "SB": 20}.get(pos, 22)
            if sc >= th + 8:
                advice = f"💪 {hole}({sc}分) 强牌，加注！{TIPS[4]}"
            elif sc >= th:
                advice = f"👍 {hole}({sc}分) {pos}位可入池"
            else:
                advice = f"👎 {hole}({sc}分) {pos}位太弱，弃牌。{TIPS[10]}"
        else:
            if eq > 75:
                advice = f"🔥 强牌！Equity {eq:.0f}%。价值下注。{TIPS[4]}"
            elif eq > 55:
                advice = f"✅ Equity {eq:.0f}%，下注或过牌。{TIPS[2]}"
            elif eq > 40:
                advice = f"🎯 Equity {eq:.0f}% 可能听牌，算赔率。{TIPS[7]}"
            else:
                adv = self.bluff_advice(pot, pot*0.5, 0.5, eq/100)
                advice = f"💨 Equity {eq:.0f}%。{adv['say']}"

            # C-bet
            if tex and cbet_decision(True, tex, pos, 1):
                if street in ("flop",):
                    tips.append(TIPS[3])

        # SPR
        if sp < 4: tips.append(f"⚡ SPR={sp:.0f} 浅筹，顶对以上可全下")
        elif sp > 12: tips.append(f"📏 SPR={sp:.0f} 深筹，重技巧")

        # 位置
        if pos in ("SB", "BB"):
            tips.append(TIPS[8])

        # 牌面纹理提示
        if tex and tex.get("tips"):
            for t in tex["tips"][:2]:
                tips.append(t)

        return {
            "advice": advice,
            "tips": tips[:4],
            "equity": f"{eq:.0f}%",
            "spr": f"{sp:.0f}",
            "texture": tex.get("texture", "") if tex else "",
            "texture_detail": tex,
        }

    def summarize(self, hole: str, board: str = "",
                  pot: float = 1.5, stack: float = 100,
                  pos: str = "BTN", street: str = "preflop") -> str:
        """返回单段文字总结，适合终端显示"""
        r = self.analyze_hand(hole, board, pot, stack, pos, street)
        lines = [r["advice"]]
        if r["texture"]:
            lines.append(f"📋 {r['texture']}")
        for tip in r.get("tips", []):
            if tip:
                lines.append(f"💡 {tip}")
        return "\n".join(lines)


# ============================================================
# 测试入口
# ============================================================

if __name__ == "__main__":
    gordon = LittleGreenBookAdvisor()

    test_cases = [
        ("Ah Kh", "", "BTN", "preflop"),
        ("72o", "", "UTG", "preflop"),
        ("Ac As", "", "MP", "preflop"),
        ("Ah Kh", "Kd 7c 2h", "BTN", "flop"),
        ("Jh Th", "Qd 9h 2c", "CO", "flop"),
        ("7h 2c", "Ad Kd Qs", "BB", "flop"),
    ]

    for hole, board, pos, street in test_cases:
        print(f"\n{'='*50}")
        print(f"🃏 {hole} | {board or '翻前'} | {pos}")
        print(gordon.summarize(hole, board, 20, 100, pos, street))
        print()
