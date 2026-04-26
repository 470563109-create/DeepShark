"""
Deep Shark Equity Calculator 🦈
Calculates hand equity (win/tie/lose probability) using Monte Carlo simulation.

For preflop: runs random boards against random opponent hands
For postflop: runs random turn/river cards
Supports full enumeration for small states, Monte Carlo for larger ones.
"""

import random
import itertools
from typing import List, Tuple, Optional
from core.hand_evaluator import (
    evaluate_5, evaluate_7, make_card, card_rank, card_suit,
    RANK_NAMES, SUIT_NAMES, parse_card, cards_str, compare_hands
)

# Full deck of 52 cards
FULL_DECK = [make_card(r, s) for r in range(13) for s in range(4)]


def remove_cards(deck: List[int], cards: List[int]) -> List[int]:
    """Remove specified cards from deck"""
    card_set = set(cards)
    return [c for c in deck if c not in card_set]


def random_hand(exclude: List[int]) -> List[int]:
    """Generate a random 2-card hand, excluding specified cards"""
    deck = remove_cards(FULL_DECK, exclude)
    return random.sample(deck, 2)


def random_board(hole_cards: List[int], board_so_far: List[int], 
                 num_cards: int) -> List[int]:
    """Generate random board cards of specified count"""
    all_exclude = hole_cards + board_so_far
    deck = remove_cards(FULL_DECK, all_exclude)
    needed = num_cards - len(board_so_far)
    return random.sample(deck, needed)


def equity_preflop(hole: List[int], num_opponents: int = 1, 
                   trials: int = 10000) -> Tuple[float, float, float]:
    """
    Calculate preflop equity via Monte Carlo.
    Returns (win%, tie%, lose%)
    For 1 opponent, this is exact heads-up evaluation.
    """
    wins = 0
    ties = 0
    total = 0
    
    for _ in range(trials):
        # Deal opponent hand(s)
        excluded = list(hole)
        opp_hands = []
        for _ in range(num_opponents):
            hand = random_hand(excluded)
            opp_hands.append(hand)
            excluded.extend(hand)
        
        # Deal board
        board = random.sample(remove_cards(FULL_DECK, excluded), 5)
        
        # Evaluate hero's best hand
        hero_val = evaluate_7(hole, board)[0]
        
        if num_opponents == 1:
            # Heads-up: higher rank = stronger
            opp_val = evaluate_7(opp_hands[0], board)[0]
            if hero_val > opp_val:
                wins += 1
            elif hero_val == opp_val:
                ties += 1
        else:
            # Multi-way: hero must beat ALL opponents
            hero_wins = True
            tie_occurred = False
            for opp in opp_hands:
                opp_val = evaluate_7(opp, board)[0]
                if hero_val < opp_val:
                    hero_wins = False
                elif hero_val == opp_val:
                    tie_occurred = True
            if hero_wins and not tie_occurred:
                wins += 1
            elif tie_occurred:
                ties += 1
        
        total += 1
    
    return (wins / total * 100, ties / total * 100, 
            (total - wins - ties) / total * 100)


def equity_postflop(hole: List[int], board: List[int], 
                    num_opponents: int = 1, trials: int = 10000
                    ) -> Tuple[float, float, float]:
    """
    Calculate postflop equity via Monte Carlo.
    Runs out the remaining board cards.
    """
    assert len(board) in [3, 4], "Board must have 3 (flop) or 4 (turn) cards"
    
    wins = 0
    ties = 0
    total = 0
    
    for _ in range(trials):
        excluded = list(hole + board)
        
        # Deal opponent hands
        opp_hands = []
        for _ in range(num_opponents):
            hand = random_hand(excluded)
            opp_hands.append(hand)
            excluded.extend(hand)
        
        # Deal remaining board cards
        remaining = 5 - len(board)
        remaining_board = random.sample(
            remove_cards(FULL_DECK, excluded), remaining)
        full_board = board + remaining_board
        
        # Evaluate
        hero_result = evaluate_7(hole, full_board)
        
        if num_opponents == 1:
            opp_val = evaluate_7(opp_hands[0], full_board)[0]
            if hero_result[0] > opp_val:
                wins += 1
            elif hero_result[0] == opp_val:
                ties += 1
        else:
            hero_wins = True
            tie_occurred = False
            for opp in opp_hands:
                opp_val = evaluate_7(opp, full_board)[0]
                if hero_result[0] < opp_val:
                    hero_wins = False
                elif hero_result[0] == opp_val:
                    tie_occurred = True
            if hero_wins and not tie_occurred:
                wins += 1
            elif tie_occurred:
                ties += 1
        
        total += 1
    
    return (wins / total * 100, ties / total * 100,
            (total - wins - ties) / total * 100)


def enumerate_equity_preflop(hole: List[int], num_opponents: int = 1
                              ) -> Tuple[float, float, float]:
    """
    Exact preflop equity via full enumeration (slow, use for verification).
    Enumerates all possible opponent hands and boards.
    """
    deck = remove_cards(FULL_DECK, hole)
    
    wins = 0
    ties = 0
    total = 0
    
    if num_opponents == 1:
        # For 1 opponent, enumerate all possible opponent hands
        for opp_combo in itertools.combinations(deck, 2):
            opp = list(opp_combo)
            remaining = remove_cards(deck, opp)
            
            # Enumerate all possible boards
            for board_combo in itertools.combinations(remaining, 5):
                board = list(board_combo)
                hero_result = evaluate_7(hole, board)
                opp_result = evaluate_7(opp, board)
                
                cmp = compare_hands(hero_result, opp_result)
                if cmp == 1:
                    wins += 1
                elif cmp == 0:
                    ties += 1
                total += 1
    else:
        # Multi-opponent: use Monte Carlo
        return equity_preflop(hole, num_opponents, 50000)
    
    return (wins / total * 100, ties / total * 100,
            (total - wins - ties) / total * 100)


# ---- Preflop hand strength reference ----
# Pre-computed approximate rankings for common hands
PREFLOP_STRENGTH = {
    'AA': 85.0, 'KK': 82.4, 'QQ': 79.9, 'AKs': 67.0, 'JJ': 77.5,
    'TT': 75.1, 'AKo': 65.3, 'AQs': 66.1, 'AQo': 64.4, '99': 72.1,
    'AJs': 65.4, 'AJo': 63.6, 'KQs': 63.4, 'ATs': 64.8, 'ATo': 63.0,
    'KQo': 61.6, '88': 69.1, 'KJs': 62.4, 'KJo': 60.5, 'A9s': 63.0,
    'A9o': 61.2, 'KTs': 61.5, 'QJs': 61.4, 'KTo': 59.7, 'QJo': 59.4,
    'A8s': 62.0, 'A8o': 60.3, '77': 66.2, 'A7s': 61.0, 'A7o': 59.3,
    'QTs': 60.5, 'JTs': 60.3, 'QTo': 58.5, 'JTo': 58.2,
    'A6s': 60.0, 'A6o': 58.3, 'A5s': 59.6, 'A5o': 57.9,
    '66': 63.1, 'A4s': 59.0, 'A4o': 57.4, 'A3s': 58.4, 'A3o': 56.8,
    '55': 60.0, 'A2s': 57.8, 'A2o': 56.2, 'K9s': 58.5, 'K9o': 56.6,
    '44': 56.4, 'K8s': 56.9, 'K8o': 55.1, 'T9s': 57.6, 'T9o': 55.5,
    '33': 53.1, 'K7s': 55.3, '22': 50.3, 'K6s': 54.2, '98s': 55.5,
}


def hand_name_from_cards(hole: List[int]) -> str:
    """Convert 2 hole cards to readable name like 'AKs' or 'T9o'"""
    r1, r2 = card_rank(hole[0]), card_rank(hole[1])
    suited = card_suit(hole[0]) == card_suit(hole[1])
    
    names = [RANK_NAMES[r1], RANK_NAMES[r2]]
    suffix = 's' if suited else 'o'
    
    # Sort by rank (higher first)
    if r1 >= r2:
        return f"{names[0]}{names[1]}{suffix}"
    else:
        return f"{names[1]}{names[0]}{suffix}"


def quick_equity(hole: List[int]) -> float:
    """Get approximate preflop equity from reference table"""
    name = hand_name_from_cards(hole)
    return PREFLOP_STRENGTH.get(name, 50.0)


# ---- Test ----
if __name__ == '__main__':
    # Test equity calculation
    print("=== Equity Calculator Test ===")
    
    hole = [parse_card(c) for c in ['Ah', 'Kh']]
    print(f"Hole: {cards_str(hole)} ({hand_name_from_cards(hole)})")
    print(f"Reference equity: {quick_equity(hole)}%")
    
    # Quick Monte Carlo test
    print("\nRunning Monte Carlo (1000 trials)...")
    win, tie, lose = equity_preflop(hole, num_opponents=1, trials=1000)
    print(f"Equity: Win={win:.1f}% Tie={tie:.1f}% Lose={lose:.1f}%")
    
    # Postflop test
    print("\n=== Postflop Test ===")
    hole2 = [parse_card(c) for c in ['Ah', 'Kh']]
    board2 = [parse_card(c) for c in ['Kd', '7c', '2h']]  # Top pair top kicker
    print(f"Hole: {cards_str(hole2)}, Board: {cards_str(board2)}")
    win2, tie2, lose2 = equity_postflop(hole2, board2, trials=1000)
    print(f"Equity: Win={win2:.1f}% Tie={tie2:.1f}% Lose={lose2:.1f}%")
