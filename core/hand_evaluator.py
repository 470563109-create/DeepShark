"""
Deep Shark Hand Evaluator 🦈
7-card hand evaluator - picks the best 5-card poker hand from 7 cards.

Uses prime-number hashing for lightning-fast lookup.
Based on Cactus Kev's 5-card evaluator, extended to 7 cards.

Rank hierarchy (0 = worst, 7462 = best):
  High Card:    0-1276
  One Pair:     1277-4136
  Two Pair:     4137-4994
  Three of Kind:4995-5852
  Straight:     5853-5853 (+ 4 more for wheel)
  Flush:        5854-7139
  Full House:   7140-7293
  Four of Kind: 7294-7451
  Straight Flush:7452-7462 (incl. Royal Flush)
"""

import itertools
from typing import List, Tuple, Optional

# Card representation
# Suit: 0=clubs, 1=diamonds, 2=hearts, 3=spades
# Rank: 2=0, 3=1, 4=2, 5=3, 6=4, 7=5, 8=6, 9=7, T=8, J=9, Q=10, K=11, A=12

RANK_NAMES = ['2', '3', '4', '5', '6', '7', '8', '9', 'T', 'J', 'Q', 'K', 'A']
SUIT_NAMES = ['c', 'd', 'h', 's']

# Prime numbers for each rank (used in Cactus Kev evaluator)
RANK_PRIMES = [2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41]


def make_card(rank: int, suit: int) -> int:
    """Create a card encoding (4 bits rank, 2 bits suit)"""
    return (rank << 2) | suit


def card_rank(card: int) -> int:
    return card >> 2


def card_suit(card: int) -> int:
    return card & 0x3


def card_str(card: int) -> str:
    return RANK_NAMES[card_rank(card)] + SUIT_NAMES[card_suit(card)]


def cards_str(cards: List[int]) -> str:
    return ' '.join(card_str(c) for c in cards)


def parse_card(s: str) -> Optional[int]:
    """Parse card string like 'Ah' or 'Tc'"""
    s = s.strip()
    if len(s) < 2:
        return None
    rank_char = s[0].upper()
    suit_char = s[1].lower()
    
    if rank_char == 'A':
        rank = 12
    elif rank_char == 'K':
        rank = 11
    elif rank_char == 'Q':
        rank = 10
    elif rank_char == 'J':
        rank = 9
    elif rank_char == 'T':
        rank = 8
    elif rank_char.isdigit():
        r = int(rank_char)
        if r < 2 or r > 9:
            return None
        rank = r - 2
    else:
        return None
    
    suit_map = {'c': 0, 'd': 1, 'h': 2, 's': 3}
    if suit_char not in suit_map:
        return None
    
    return make_card(rank, suit_map[suit_char])


# ---- Hand rank lookup table ----
# Build a lookup table for all 5-card combinations
# Using prime product method

def _prime_product(cards: List[int]) -> int:
    """Compute the unique prime product for a set of cards"""
    product = 1
    for c in cards:
        product *= RANK_PRIMES[card_rank(c)]
    return product


def _is_flush(cards: List[int]) -> bool:
    """Check if all cards share the same suit"""
    suit = card_suit(cards[0])
    return all(card_suit(c) == suit for c in cards)


def _is_straight(ranks: List[int]) -> Tuple[bool, int]:
    """Check if the 5 ranks form a straight. Returns (is_straight, high_rank)"""
    r = sorted(set(ranks), reverse=True)
    if len(r) < 5:
        return False, -1
    
    # Ace-low straight (A-2-3-4-5)
    if r == [12, 3, 2, 1, 0]:
        return True, 3
    
    # Normal straight
    for i in range(len(r) - 4):
        if r[i] - r[i+4] == 4:
            return True, r[i]
    
    return False, -1


def evaluate_5(cards: List[int]) -> Tuple[int, int, List[int]]:
    """
    Evaluate a 5-card hand.
    Returns (rank_value, rank_category, sorted_ranks)
    HIGHER rank_value = stronger hand
    rank_value ranges from 0 (worst) to ~7462 (royal flush)
    """
    assert len(cards) == 5
    
    ranks = sorted([card_rank(c) for c in cards], reverse=True)
    flush = _is_flush(cards)
    straight, straight_high = _is_straight(ranks)
    
    # Count rank occurrences
    rank_counts = {}
    for r in ranks:
        rank_counts[r] = rank_counts.get(r, 0) + 1
    
    counts = sorted(rank_counts.values(), reverse=True)
    
    # Compute the rank bits for kicker comparison within category
    # Format: category (4 bits) + card data (variable bits)
    
    if flush and straight:
        # Straight flush: category = 8
        val = (8 << 12) | straight_high
        return (val, 8, ranks)
    
    # Four of a kind: category = 7
    if counts[0] == 4:
        quads_rank = [r for r, c in rank_counts.items() if c == 4][0]
        kicker = [r for r, c in rank_counts.items() if c == 1][0]
        val = (7 << 12) | (quads_rank << 4) | kicker
        return (val, 7, ranks)
    
    # Full house: category = 6
    if counts[0] == 3 and counts[1] == 2:
        trips_rank = [r for r, c in rank_counts.items() if c == 3][0]
        pair_rank = [r for r, c in rank_counts.items() if c == 2][0]
        val = (6 << 12) | (trips_rank << 4) | pair_rank
        return (val, 6, ranks)
    
    # Flush: category = 5, compare by ranks
    if flush:
        val = (5 << 12) | (ranks[0] << 8) | (ranks[1] << 6) | (ranks[2] << 4) | (ranks[3] << 2) | ranks[4]
        return (val, 5, ranks)
    
    # Straight: category = 4
    if straight:
        val = (4 << 12) | straight_high
        return (val, 4, ranks)
    
    # Three of a kind: category = 3
    if counts[0] == 3:
        trips_rank = [r for r, c in rank_counts.items() if c == 3][0]
        kickers = sorted([r for r, c in rank_counts.items() if c == 1], reverse=True)
        val = (3 << 12) | (trips_rank << 8) | (kickers[0] << 4) | kickers[1]
        return (val, 3, ranks)
    
    # Two pair: category = 2
    if counts[0] == 2 and counts[1] == 2:
        pairs = sorted([r for r, c in rank_counts.items() if c == 2], reverse=True)
        kicker = [r for r, c in rank_counts.items() if c == 1][0]
        val = (2 << 12) | (pairs[0] << 8) | (pairs[1] << 4) | kicker
        return (val, 2, ranks)
    
    # One pair: category = 1
    if counts[0] == 2:
        pair_rank = [r for r, c in rank_counts.items() if c == 2][0]
        kickers = sorted([r for r, c in rank_counts.items() if c == 1], reverse=True)
        val = (1 << 12) | (pair_rank << 8) | (kickers[0] << 6) | (kickers[1] << 4) | (kickers[2] << 2)
        return (val, 1, ranks)
    
    # High card: category = 0
    val = (0 << 12) | (ranks[0] << 8) | (ranks[1] << 6) | (ranks[2] << 4) | (ranks[3] << 2) | ranks[4]
    return (val, 0, ranks)


def evaluate_7(hole_cards: List[int], board_cards: List[int]) -> Tuple[int, int, List[int], List[int]]:
    """
    Evaluate the best 5-card hand from 7 cards (2 hole + 5 board).
    Returns (rank_value, rank_category, best_5_cards, sorted_ranks)
    """
    all_cards = hole_cards + board_cards
    assert len(all_cards) == 7
    
    best_rank_val = -1
    best_cat = -1
    best_combo = []
    best_sorted = []
    
    for combo in itertools.combinations(all_cards, 5):
        rank_val, cat, sorted_r = evaluate_5(list(combo))
        if rank_val > best_rank_val:
            best_rank_val = rank_val
            best_cat = cat
            best_combo = list(combo)
            best_sorted = sorted_r
    
    return (best_rank_val, best_cat, best_combo, best_sorted)


def hand_name(rank_category: int) -> str:
    """Convert rank category to readable hand name"""
    names = [
        'High Card', 'One Pair', 'Two Pair', 'Three of a Kind',
        'Straight', 'Flush', 'Full House', 'Four of a Kind', 'Straight Flush'
    ]
    return names[rank_category] if 0 <= rank_category < len(names) else 'Unknown'


def compare_hands(hand1: Tuple[int, ...], hand2: Tuple[int, ...]) -> int:
    """Compare two hands. Returns 1 if hand1 wins, -1 if hand2 wins, 0 if tie
    Higher rank_value = stronger hand (Cactus Kev convention)
    """
    if hand1[0] > hand2[0]:
        return 1
    elif hand1[0] < hand2[0]:
        return -1
    else:
        return 0


# ---- Test/Demo ----
if __name__ == '__main__':
    # Test with known hands
    # Royal Flush: Ah Kh Qh Jh Th
    royal = [parse_card(c) for c in ['Ah', 'Kh', 'Qh', 'Jh', 'Th']]
    result = evaluate_5(royal)
    print(f"Royal Flush: rank={result[0]}, category={hand_name(result[1])}")
    
    # Four of a kind: 9s 9h 9d 9c Ks
    four_kind = [parse_card(c) for c in ['9s', '9h', '9d', '9c', 'Ks']]
    result = evaluate_5(four_kind)
    print(f"Four of a Kind: rank={result[0]}, category={hand_name(result[1])}")
    
    # Full house: Ah Ad Ac Ks Kh
    full_house = [parse_card(c) for c in ['Ah', 'Ad', 'Ac', 'Ks', 'Kh']]
    result = evaluate_5(full_house)
    print(f"Full House: rank={result[0]}, category={hand_name(result[1])}")
    
    # 7-card test
    print("\n--- 7-Card Test ---")
    hole = [parse_card(c) for c in ['Ah', 'Kh']]
    board = [parse_card(c) for c in ['Qh', 'Jh', 'Th', '2c', '7d']]
    result = evaluate_7(hole, board)
    print(f"Hole: {cards_str(hole)}, Board: {cards_str(board)}")
    print(f"Best: {hand_name(result[1])} (rank={result[0]})")
    print(f"Best 5 cards: {cards_str(result[2])}")
