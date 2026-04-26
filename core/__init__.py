"""
Deep Shark Core 🦈 - Texas Hold'em AI Engine

Quick start:
    from core.strategy import StrategyAdvisor
    advisor = StrategyAdvisor()
    result = advisor.analyze_hand('Ah Kh', 'Kd 7c 2h', pot=20, position='BTN', street='flop')
    print(result['advice'])
"""

from .hand_evaluator import (
    evaluate_5, evaluate_7, make_card, card_rank, card_suit,
    cards_str, parse_card, compare_hands, hand_name,
    RANK_NAMES, SUIT_NAMES
)

from .equity_calc import (
    equity_preflop, equity_postflop, quick_equity,
    hand_name_from_cards, FULL_DECK
)

from .range_analyzer import (
    range_to_mask, mask_to_range, range_to_percent,
    get_range, STANDARD_RANGES
)

from .gto_solver import (
    DecisionEngine, compute_mixed_strategy, GameState
)

from .strategy import (
    StrategyAdvisor, interactive_loop
)

__version__ = '0.2.0'  # Core engine prototype
