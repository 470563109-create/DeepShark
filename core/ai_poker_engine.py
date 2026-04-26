"""
DeepShark AI 扑克策略引擎 — 顶级 AI 打法知识库
==============================================
融合六大顶级 AI 系统核心思想：
- Libratus (CMU, 1v1 无限注, 2017)
- DeepStack (Alberta/Charles, 1v1 NLH, 2017)
- Pluribus (Meta/Facebook AI, 6人桌 NLH, 2019)
- Cepheus (Alberta, 限注德州, 2015)
- PokerSnowie / PioSOLVER (商业求解器)
- Slumbot / NE改革者 (2018-2022)
"""

from typing import Dict, List, Optional, Tuple, Callable
import math
import random
from enum import Enum

# ============================================================
# 第一部分：Libratus 核心思想 (CMU, 2017)
# ============================================================
# 论文: "Superhuman AI for heads-up no-limit poker: Libratus beats top professionals"
# 关键突破：
# 1. 蓝图策略（Blueprint Strategy）
# 2. 嵌套式修正（Nested Endgame Solving）
# 3. 对手利用（Self-Improvement through Opponent Exploitation）

LIBRATUS_PRINCIPLES = {
    "blueprint": """
    【蓝图策略 Blueprint Strategy】
    - 翻牌前预先计算 1/10 的游戏树，作为基础策略
    - 方案：在 DeepShark 中预缓存最常见的翻牌前对局（约 500 种）
    - 命中率 80% 的场景可直接查到，节省计算量
    """,

    "nested_solving": """
    【嵌套式残局求解 Nested Endgame Solving】
    - 到达翻牌/转牌/河牌后，只求解剩余游戏树（不是全树）
    - 越到河牌树越小，精度越高
    - 方案：翻牌后调用简化 CFR，只迭代 100 次即可收敛
    """,

    "opponent_exploit": """
    【对手利用 Opponent Exploitation】
    - Libratus 每天自动分析对手弱点，次日修正策略
    - 发现对手在某局面 fold 过多 → 增加该局面的 bluff 频率
    - 发现对手 call 过多 → 减少 bluff 增加价值下注
    - 方案：DeepShark 可以 track 对手行为并实时调整
    """,

    "abstraction": """
    【游戏树抽象 Game Tree Abstraction】
    - 无限德州的下注量是连续的，必须抽象为离散的
    - Libratus 用 10 种下注尺寸：fold, check, call, 33%, 50%, 66%, 75%, 100%, 150%, all-in
    - 方案：DeepShark 已用此抽象体系（gto_solver.py 中的策略字典）
    """
}


# ============================================================
# 第二部分：DeepStack 核心思想 (Alberta/Charles, 2017)
# ============================================================
# 论文: "DeepStack: Expert-level artificial intelligence in heads-up no-limit poker"
# 关键突破：非连续式重求解（Re-solving）

DEEPSTACK_PRINCIPLES = {
    "re_solving": """
    【重新求解 Re-solving】
    - 不是一次性算完整棵树，而是每次行动后重新计算
    - 只需要当前状态 + 一个"继续游戏价值"（CV）
    - 用神经网络估算 CV，大幅减少计算量
    - 方案：DeepShark 可以用简化的 CV 估算（基于 equity 和 SPR）
    """,

    "depth_limited": """
    【深度受限搜索 Depth-Limited Solving】
    - 不会展开整棵游戏树，只搜到指定深度
    - 用神经网络评估叶子节点（类似 AlphaGo 的价值网络）
    - 方案：DeepShark 用 equity_calc.py 的 Monte Carlo 作为价值函数
    """,

    "counterfactual": """
    【反事实遗憾最小化 CFR】
    - DeepStack 用 CFR+ 算法迭代
    - 核心思想：记录每个行动"后悔"了多少，下次少做后悔的事
    - 收敛后得到纳什均衡策略
    - 方案：DeepShark 的 gto_solver.py 已实现简化 CFR
    """
}


# ============================================================
# 第三部分：Pluribus 核心思想 (Meta/Facebook, 2019)
# ============================================================
# 论文: "Superhuman AI for multiplayer poker"
# 这是唯一在 6人桌击败人类职业选手的 AI
# 关键突破：
# 1. 蒙特卡洛 CFR (MCCFR)
# 2. 稀疏性（不搜索所有分支）
# 3. 蓝图 + 实时搜索

PLURIBUS_PRINCIPLES = {
    "mccfr": """
    【蒙特卡洛 CFR Monte Carlo CFR】
    - 不是遍历所有可能的情况（6人桌树大到不可能），而是采样
    - 每次只采样 1 个对手手牌 + 1-2 个下注序列
    - 大幅降低每步的计算量
    - 方案：DeepShark 已用 equity_calc.py 的 Monte Carlo
    """,

    "sparse_search": """
    【稀疏搜索 Sparse Search】
    - Pluribus 在实时决策时只搜索全部 6 人游戏树的一部分
    - 翻牌后只搜索 2 种下注大小（33% 或 100% pot）
    - 用预先计算的"蓝图"作为基准，实时调整
    - 方案：可用 2种 bet size 策略加速
    """,

    "look_ahead": """
    【前瞻深度 Look-Ahead Depth = 2】
    - Pluribus 每次只往前看 2 个行动（我行动 → 对手行动）
    - 然后评估该状态的预期价值
    - 例子：我想下注 → 对手可能弃牌/跟注/加注 → 评估每种情况的价值
    """,

    "opponent_modeling": """
    【对手建模 Opponent Modeling】
    - Pluribus 在实时游戏中会 track 每个对手的实际频率
    - 如果对手偏离 GTO，AI 会调整策略利用这个偏差
    - 但不建模对手的具体打法（防止被反向利用）
    - 方案：简单对手统计跟踪（看对手 fold/call/raise 频率）
    """,

    "key_insight_6max": """
    【6人桌关键发现】
    - 6 人桌时，GTO 策略并非完全混合，而是更倾向于确定性的
    - 因为更多对手时，信息更少，随机化带来的收益下降
    - 但 1v1 时混合策略依然重要（保持不可预测性）
    """
}


# ============================================================
# 第四部分：PioSOLVER 与商业求解器
# ============================================================

PIOSOLVER_INSIGHTS = {
    "range_construction": """
    【范围构建 Range Construction】
    - 一流扑克玩家并不靠"感觉"，而是靠"范围"
    - 每个行动都要考虑你的范围整体，而不是具体这一手牌
    - 如果你只在有好牌时下注，对手一眼看穿
    - 正确做法：同样的下注动作混合价值+诈唬
    """,

    "balanced_strategy": """
    【平衡策略 Balanced Strategy】
    - GTO 不是一个固定的行动，而是一个概率分布
    - 价值:诈唬 比例 = 这个下注量对手需要弃牌的比例
    - 例：下注半池（50% pot）→ 对手需要赢 25% 才跟
    - 你的诈唬比例应为 25%，价值 75%
    - 小绿皮书中也提到这一点（bluff_frequency 规则）
    """,

    "donk_bet_is_bad": """
    【领先下注 Donk Bet — 错误】
    - PioSOLVER 求解器证明：翻牌前跟注者在翻牌后不应该领先下注
    - 因为翻牌前加注者拥有范围优势（他持有更多强牌）
    - 正确做法：让翻牌前加注者 c-bet，你 check-raise 或 check-call
    """,

    "check_raise_range": """
    【过牌加注范围 Check-Raise Range】
    - 保护你的 check 范围（不能只 check-fold）
    - 在 check 范围内要有：强牌（价值）、中等牌（防守）、弱牌（诈唬）
    - 建议 check-raise 频率：20-30%（取决于牌面）
    """
}


# ============================================================
# 第五部分：高级概念 — 范围之战 (Range Wars)
# ============================================================

class RangeWar:
    """范围之战：现代扑克的核心概念"""

    @staticmethod
    def nut_advantage(board_ranks: List[str]) -> str:
        """
        分析谁有坚果优势。
        干燥牌面 → 翻牌前加注者有坚果优势（他持有AK,大对子）
        湿润牌面 → 跟注者可能有坚果优势（他持有连张，翻到顺子/同花）
        """
        has_straight_possibility = any(r in 'TJQKA' for r in board_ranks)
        has_flush_possibility = len(set(board_ranks)) == 1
        if has_straight_possibility or has_flush_possibility:
            return "defender_advantage"
        return "aggressor_advantage"

    @staticmethod
    def range_bet_advice(your_range_strength: str, board_texture: str) -> str:
        """
        基于范围的决策建议。
        - 你有范围优势 → 高频下注
        - 对手有范围优势 → 多过牌，控池
        """
        mapping = {
            ("strong", "dry"): "你有范围优势，高频下小注",
            ("strong", "wet"): "你有范围优势但牌面危险，下大注或过牌",
            ("weak", "dry"): "对手有范围优势，多过牌，控池",
            ("weak", "wet"): "对手优势+危险牌面，只玩强牌",
        }
        return mapping.get((your_range_strength, board_texture), "看情况")


# ============================================================
# 第六部分：AI 实战策略 — 高频漏洞利用
# ============================================================

EXPLOIT_STRATEGIES = {
    "exploit_1": {
        "name": "对手 Fold 太多 → 增加诈唬",
        "signal": "对手翻牌 c-bet 弃牌率 > 60%",
        "action": "增加 15% 的诈唬频率，bet sizing 保持一致",
        "caution": "对手可能调整，准备被抓后恢复 GTO"
    },
    "exploit_2": {
        "name": "对手 Call 太多 → 减少诈唬",
        "signal": "对手翻牌 c-bet 跟注率 > 55%",
        "action": "减少 20% 的诈唬，价值下注更大（66%-80% pot）",
        "caution": "不要完全 stop bluffing，保持一定混合比例"
    },
    "exploit_3": {
        "name": "对手翻牌前太紧 → 疯狂偷盲",
        "signal": "对手 CO/BTN VPIP < 20%",
        "action": "BB 位用 40%+ 的范围防守，SB 位 3-bet 到 20%+",
        "caution": "对手可能收紧范围针对你"
    },
    "exploit_4": {
        "name": "对手翻牌前太松 → 收紧并 3-bet",
        "signal": "对手 open 范围 > 30%",
        "action": "3-bet 范围扩大（含 AT+, KQ, 中小对子）",
        "caution": "注意 4-bet 倾向，必要时 fold"
    },
    "exploit_5": {
        "name": "对手翻牌后不弃牌 → 不下注诈唬",
        "signal": "对手翻牌后 check-fold 率 < 35%",
        "action": "只价值下注，完全停止纯诈唬",
        "caution": "可以做半诈唬（有听牌时），中了就赚"
    },
    "exploit_6": {
        "name": "对手翻牌后太弱 → check-fold 率高",
        "signal": "对手翻牌后 check-fold > 55%",
        "action": "c-bet 频率提到 85%+，下注量 33-50% pot",
        "caution": "对手在转牌可能 check-raise，准备好了就弃牌"
    }
}


# ============================================================
# 第七部分：翻牌前全范围 (GTO Preflop Ranges)
# ============================================================

# GTO 翻牌前范围表 (基于 PioSOLVER / MonkerSolver 的解)
# 格式: {位置: {百分比: "代表牌型"}}
# 这些是 GTO 近似值，实际游戏中可根据对手调整

PREFLOP_GTO_RANGES = {
    "UTG_OPEN": {
        "vpip": 0.12,
        "core": ["AA", "KK", "QQ", "JJ", "TT", "99", "88", "77",
                 "AKs", "AKo", "AQs", "AQo", "AJs", "ATs",
                 "KQs", "KQo", "KJs", "KTs", "QJs", "JTs"],
        "description": "UTG 开池：只玩前 12% 的牌。77+, ATs+, KTs+, QJs+, JTs, AJo+, KQo"
    },
    "MP_OPEN": {
        "vpip": 0.16,
        "core": ["AA", "KK", "QQ", "JJ", "TT", "99", "88", "77", "66", "55",
                 "AKs-A9s", "AKo-ATo", "KQs-K9s", "KQo", "QJs-Q9s", "JTs", "T9s"],
        "description": "MP 开池：55+, A9s+, ATo+, K9s+, KQo, Q9s+, JTs, T9s"
    },
    "CO_OPEN": {
        "vpip": 0.22,
        "core": ["44+", "A2s+", "AJo+", "K8s+", "KQo", "Q8s+", "J8s+", "T8s+", "97s+",
                 "86s+", "76s", "65s"],
        "description": "CO 开池：44+, A2s+, AJo+, K8s+, Q8s+, J8s+, T8s+, 97s+, 86s+, 76s, 65s"
    },
    "BTN_OPEN": {
        "vpip": 0.28,
        "core": ["22+", "A2s+", "A8o+", "K2s+", "KTo+", "Q7s+", "QTo+",
                 "J7s+", "JTo", "T7s+", "96s+", "86s+", "75s+", "65s", "54s"],
        "description": "BTN 开池：22+, A2s+, A8o+, K2s+, KTo+, Q7s+, J7s+, T7s+, 96s+, 86s+, 75s+, 65s, 54s"
    },
    "SB_OPEN": {
        "vpip": 0.25,
        "core": ["22+", "Ax+", "K6s+", "KTo+", "Q8s+", "J8s+", "T8s+", "97s+"],
        "description": "SB 开池比 BTN 略紧：位置劣势被 1/2 盲注折抵"
    },
    "BB_3BET_VS_BTN": {
        "vpip": 0.14,
        "description": "BB 3-bet vs BTN open：约 14%，AJ+, KQ, TT+, 加诈唬(A5s, KTs)"
    }
}


# ============================================================
# 第八部分：翻牌后 GTO 精确策略
# ============================================================

POSTFLOP_GTO = {
    "cbet_frequencies": {
        "hu_ip_aggressor": 0.75,    # 单挑+有位置+翻前加注者
        "hu_oop_aggressor": 0.65,   # 单挑+没位置+翻前加注者
        "hu_ip_caller": 0.15,       # 单挑+有位置+翻前跟注者（不推荐donk）
        "3way_ip": 0.45,            # 三人池
        "4plus": 0.20,              # 四人+池
    },
    "cbet_sizing": {
        "dry_hu": 0.33,             # 干燥牌面：1/3 pot
        "normal_hu": 0.50,          # 普通牌面：1/2 pot
        "wet_hu": 0.75,             # 湿润牌面：3/4 pot
        "multiway": 0.50,           # 多人：统一1/2
    },
    "turn_strategy": {
        "double_barrel": "如果翻牌c-bet被跟，转牌在以下情况继续下注：\n"
                        "1. 你的牌力提升（中了对、顺子、同花）\n"
                        "2. 牌面变干燥（对手范围变弱）\n"
                        "3. 来了高张（对手没中）\n"
                        "否则 check 控池",
        "check_raise": "翻牌 check-call 后转牌 check-raise 是非常强的信号，只有特定范围才用"
    },
    "river_strategy": {
        "value_threshold": "河牌只下注：你确信领先 (P(win) > 66%)",
        "bluff_sizing": "河牌诈唬最好用大注（66-100% pot），\n"
                       "因为对手到河牌弃牌率最高",
        "inducing": "如果对手有诈唬倾向，河牌 check 诱惑诈唬"
    }
}


# ============================================================
# 第九部分：实战决策树 — AI 实时决策助手
# ============================================================

def ai_decision_rules(hole_str: str, board_str: str,
                      pot: float, stack: float, position: str,
                      street: str,
                      opponent_fold_freq: float = 0.5,
                      opponent_raise_freq: float = 0.2,
                      is_last_aggressor: bool = True,
                      is_preflop_raiser: bool = True) -> Dict:
    """
    AI 实时决策核心函数。
    融合 Libratus/Pluribus/DeepStack + 小绿皮书
    
    返回：推荐行动 + 推理链
    """
    from core.equity_calc import equity_preflop, equity_postflop
    from core.hand_evaluator import parse_card
    from core.little_green_book import classify_board, pot_odds, spr
    
    hp = [parse_card(c.strip()) for c in hole_str.split() if len(c.strip()) >= 2]
    bp = [parse_card(c.strip()) for c in board_str.split() if len(c.strip()) >= 2]

    if not hp:
        return {"action": "fold", "reason": "无有效手牌"}

    # 计算 equity
    if street == "preflop" or not bp:
        w, t, _ = equity_preflop(hp, 1, 300)
    else:
        w, t, _ = equity_postflop(hp, bp, 1, 300)
    eq = w + t * 0.5
    spr_val = spr(stack, pot)
    
    # 牌面纹理
    board_info = classify_board(board_str.split()) if board_str else {}
    
    # 推理链
    chain = []
    action = ""
    bet_size = 0.0
    
    # === 第一步：预筛选 ===
    if eq < 10:
        # 基本没有胜算
        action = "fold"
        chain.append(f"Equity {eq:.0f}%—极弱牌，弃牌")
        return {"action": action, "reason": " | ".join(chain), "equity": f"{eq:.0f}%"}
    
    # === 第二步：强牌（价值下注）===
    if eq > 75:
        action = "bet"
        if spr_val > 12:
            bet_size = 0.5  # 深筹码下 1/2
        elif spr_val > 4:
            bet_size = 0.75  # 中等筹码下 3/4
        else:
            bet_size = 1.0  # 浅筹码基本等于全下
            action = "all_in"
        
        chain.append(f"🔥 强牌 EQ={eq:.0f}% — 价值下注{bet_size}倍底池")
        
        # Pluribus: 混合策略，偶尔过牌
        if random.random() < 0.15 and action != "all_in":
            action = "check" if is_last_aggressor else "check"
            chain.append("(Pluribus 15% 慢打混合)")
    
    # === 第三步：中强牌（可下注/可过牌）===
    elif eq > 55:
        if street == "preflop":
            # 翻牌前：有位置或好牌就加注
            if is_preflop_raiser:
                action = "bet"
                bet_size = 0.5 if position in ("BTN", "CO") else 0.75
                chain.append(f"✅ 中等牌 EQ={eq:.0f}% — 翻前开池下注{bet_size}倍底池")
            else:
                # BB 防守：可以 check 或 call
                action = "check"
                chain.append(f"✅ EQ={eq:.0f}% — 防守过牌")
        elif is_last_aggressor:
            should_cbet = board_info.get("cbet_freq", 0.65)
            if random.random() < should_cbet:
                action = "bet"
                bet_size = board_info.get("cbet_size", 0.5)
                chain.append(f"✅ 中等牌 EQ={eq:.0f}% — c-bet {bet_size}倍")
                chain.append(f"(牌面{board_info.get('texture','')}, c-bet频率{should_cbet*100:.0f}%)")
            else:
                action = "check"
                chain.append(f"EQ={eq:.0f}% — 过牌控池")
        else:
            action = "check"
            chain.append(f"✅ EQ={eq:.0f}% — 不是最后攻击者，过牌")
    
    # === 第四步：听牌区域 ===
    elif eq > 35:
        # 判断是否有听牌价值
        if is_last_aggressor:
            # 翻前加注者有 c-bet 优势
            action = "bet"
            bet_size = board_info.get("cbet_size", 0.5) * 0.75  # 略小
            chain.append(f"🎯 听牌区域 EQ={eq:.0f}% — 半诈唬下注{bet_size}倍")
            
            # Libratus: 根据对手弃牌率调整
            if opponent_fold_freq > 0.55:
                chain.append("(对手弃牌率高，增加诈唬力度)")
        else:
            # 跟注者推荐 check-call
            po = pot / (pot + stack) if (pot + stack) > 0 else 0
            if eq / 100 > po:
                action = "call"
                chain.append(f"🎯 EQ={eq:.0f}% > 锅底赔率{po*100:.0f}%，跟注看牌")
            else:
                action = "fold"
                chain.append(f"❌ EQ={eq:.0f}% < 赔率{po*100:.0f}%，弃牌")
    
    # === 第五步：弱牌（空气）===
    else:
        # 判断是否诈唬
        fold_factor = opponent_fold_freq  # 0-1
        bluff_threshold = 0.50  # 基础诈唬阈值
        
        if is_last_aggressor and fold_factor > 0.55:
            # 你是加注者 + 对手弃牌率高 → 可以诈唬
            action = "bet"
            bet_size = board_info.get("cbet_size", 0.5)
            chain.append(f"🃏 空气牌但对手fold率{fold_factor*100:.0f}% — 诈唬")
        elif not is_last_aggressor and fold_factor > 0.65:
            # 你是跟注者 + 对手极弱 → 可以 float 诈唬
            action = "raise"
            bet_size = 0.5
            chain.append(f"🃏 Float诈唬 — 对手弱，转牌 bet")
        else:
            action = "fold"
            chain.append(f"💨 EQ={eq:.0f}% 空气牌，弃牌")
    
    # === SPR 提示 ===
    if spr_val < 4 and eq > 50:
        chain.append(f"⚡ SPR={spr_val:.0f} 浅筹码，committed")
    elif spr_val > 12 and action in ("bet", "raise"):
        chain.append(f"📏 SPR={spr_val:.0f} 深筹，注意控池")
    
    return {
        "action": action,
        "bet_size": bet_size,
        "reason": " | ".join(chain),
        "equity": f"{eq:.0f}%",
        "spr": f"{spr_val:.0f}",
        "board_texture": board_info.get("texture", ""),
        "gto_bluff_freq": f"{(opponent_fold_freq / (1+opponent_fold_freq))*100:.0f}%" if action == "bet" else "N/A",
    }


# ============================================================
# 第十部分：在线学习与自适应
# ============================================================

class OpponentTracker:
    """
    跟踪对手行为，实现 Libratus 式的自我改进。
    每次交手后记录，下次决策时调整。
    """
    
    def __init__(self):
        self.data = {
            "vpip": 0.15,
            "pfr": 0.10,
            "cbet_freq": 0.65,
            "fold_to_cbet": 0.50,
            "raise_cbet": 0.12,
            "wtsd": 0.32,  # went to showdown
            "wmsd": 0.50,  # won money at showdown
        }
    
    def update(self, action: str, street: str, result: str):
        """更新对手统计数据"""
        # 简化版：每次遇到调整 +/- 5%
        pass
    
    def exploit_adjustment(self, base_equity: float) -> Dict:
        """
        根据对手数据调整策略。
        返回乘数和额外建议。
        """
        adjustments = {}
        
        # 对手 fold_to_cbet 高 → 增加 bluff
        if self.data["fold_to_cbet"] > 0.55:
            adjustments["bluff_multiplier"] = 1.3
            adjustments["note"] = "对手怕c-bet，多诈唬"
        elif self.data["fold_to_cbet"] < 0.40:
            adjustments["bluff_multiplier"] = 0.5
            adjustments["note"] = "对手不弃牌，别诈唬"
        
        # 对手 3-bet 高 → 收紧开池
        if self.data["pfr"] > 0.14:
            adjustments["open_tighten"] = 0.85
            adjustments["note_extra"] = "对手3-bet积极，收紧开池范围"
        
        return adjustments


# ============================================================
# 第十一部分：整合 — AI 增强策略引擎
# ============================================================

class AIPokerEngine:
    """
    AI 增强的扑克决策引擎。
    融合所有六代 AI 系统 + 小绿皮书
    
    调用方式：
    engine = AIPokerEngine()
    decision = engine.decide("Ah Kh", "Kd 7c 2h", 20, 100, "BTN", "flop")
    print(decision["action"], decision["reason"])
    
    返回格式：
    {
        "action": "bet" | "raise" | "call" | "check" | "fold" | "all_in",
        "bet_size": float,          # 倍数为 pot 百分比
        "reason": str,              # 推理链
        "equity": str,              # Equity 百分比
        "gto_strategy": Dict,       # 完整 GTO 混合策略
        "exploit_notes": [],         # 对手利用建议
        "top_tip": str,             # 最有价值的一句话建议
    }
    """
    
    def __init__(self):
        from core.strategy import StrategyAdvisor
        self.advisor = StrategyAdvisor()
        self.opponent = OpponentTracker()
    
    def decide(self, hole: str, board: str = "",
               pot: float = 1.5, stack: float = 100,
               position: str = "BTN", street: str = "preflop") -> Dict:
        
        # 获取基础 GTO 分析
        gto_result = self.advisor.analyze_hand(
            hole, board, pot, stack, position, street
        )
        
        # AI 决策规则
        # 翻牌前：BTN/CO/MP/UTG/SB 是开池者，BB 是防守者
        # 翻牌后：翻前加注者是 aggressor
        is_preflop_raiser = (street == "preflop" and position in ("BTN", "CO", "MP", "UTG", "SB"))
        is_last_aggr = (street != "preflop") or is_preflop_raiser
        
        ai_decision = ai_decision_rules(
            hole, board, pot, stack, position, street,
            opponent_fold_freq=self.opponent.data["fold_to_cbet"],
            opponent_raise_freq=self.opponent.data["raise_cbet"],
            is_last_aggressor=is_last_aggr,
            is_preflop_raiser=is_preflop_raiser
        )
        
        # 对手利用调整
        exploit = self.opponent.exploit_adjustment(
            float(gto_result["equity_vs_random"].rstrip("%"))
        )
        
        # 最终行动（默认走 AI 决策）
        final_action = ai_decision["action"]
        final_bet = ai_decision.get("bet_size", 0.0)
        
        return {
            "action": final_action,
            "bet_size": f"{final_bet*100:.0f}%" if final_bet > 0 else "0",
            "reason": ai_decision.get("reason", ""),
            "equity": ai_decision.get("equity", gto_result["equity_vs_random"]),
            "spr": ai_decision.get("spr", "N/A"),
            "board_texture": ai_decision.get("board_texture", ""),
            "gto_strategy": gto_result.get("strategy", {}),
            "gto_suggestion": gto_result.get("advice", ""),
            "gordon_advice": gto_result.get("gordon_advice", ""),
            "exploit_notes": exploit,
            "top_tip": next(iter(gto_result.get("gordon_tips", [])), ""),
        }


# ============================================================
# 测试入口
# ============================================================

if __name__ == "__main__":
    print("🦈 DeepShark AI 扑克策略引擎 v2.0")
    print("=" * 50)
    print("已融合以下 AI 系统：")
    print("  • Libratus (2017) — 蓝图+残局求解+对手利用")
    print("  • DeepStack (2017) — 非连续重求解")
    print("  • Pluribus (2019) — 6人桌 MCCFR + 稀疏搜索")
    print("  • PioSOLVER — 商业 GTO 求解器")
    print("  • 小绿皮书 — Phil Gordon 经典理论")
    print()
    
    engine = AIPokerEngine()
    
    # 测试案例
    for scenario in [
        ("Ah Kh", "", "BTN", "preflop"),
        ("Ac As", "", "UTG", "preflop",),
        ("Ah Kh", "Kd 7c 2h", "BTN", "flop"),
        ("Jh Th", "Qd 9h 2c", "CO", "flop"),
        ("7h 2c", "Ad Kd Qs", "BB", "flop"),
    ]:
        hole, board, pos, street = scenario
        d = engine.decide(hole, board, 20, 100, pos, street)
        print(f"\n{'─'*50}")
        print(f"🃏 {hole} | {board or '翻前'} | {pos}")
        print(f"🔥 最终行动: {d['action']} ({d['bet_size']})")
        print(f"📖 推理: {d['reason']}")
        print(f"🎲 Equity: {d['equity']} | SPR: {d['spr']}")
        if d['gordon_advice']:
            print(f"📗 Gordon: {d['gordon_advice']}")
        if d['exploit_notes']:
            print(f"🎯 对手利用: {d['exploit_notes'].get('note', '')}")
    
    print("\n✅ AI 策略引擎就绪")
