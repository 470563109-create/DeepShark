"""
Deep Shark Range Analyzer 🦈
Infers opponent's likely hand range based on preflop actions.

Converts poker actions (raise, call, fold) into a hand range.
Supports: preflop position-based ranges, action-based narrowing.

Key concepts:
- RFI (Raise First In) - what hands a player opens with from each position
- 3bet / 4bet ranges - response to aggression
- Position: UTG, MP, CO, BTN, SB, BB
- Range format: '66+, ATs+, KQs, AJo+' (string) or bitmask (13 bits)
"""

from itertools import combinations
from typing import List, Tuple, Optional, Set
from core.hand_evaluator import (
    make_card, card_rank, card_suit,
    RANK_NAMES, SUIT_NAMES, parse_card
)

# ─── Position definitions ───

# 6-max positions (typical for online poker)
POSITIONS_6MAX = ['UTG', 'MP', 'CO', 'BTN', 'SB', 'BB']
# 9-max (full ring)
POSITIONS_9MAX = ['UTG', 'UTG+1', 'UTG+2', 'MP', 'MP+1', 'CO', 'BTN', 'SB', 'BB']


# ─── Range representation ───

def _hand_index(r1: int, r2: int, suited: bool) -> int:
    """Unique index for each of the 169 possible hand combos (13*13)."""
    if r1 >= r2:
        high, low = r1, r2
    else:
        high, low = r2, r1
    
    # Fold 13×13 into 169
    idx = high * 13 + low
    # Offset for suited vs offsuit
    # Suited: 169 + same index
    # Offsuit: 338 + same index
    # Pairs don't have suited/offsuit distinction
    if r1 == r2:
        return idx  # Pairs: 0-12 (AA=0, KK=1, ...)
    elif suited:
        return 169 + idx  # Suited: 169+
    else:
        return 338 + idx  # Offsuit: 338+

# 169 → 1326 possible hand combos
# Each combo = 1 of the 52C2 = 1326 combos


def range_to_mask(range_str: str) -> int:
    """
    Convert range string to a 1326-bit mask.
    Format examples:
      'AA'              - exactly pocket aces
      '66+'             - pocket sixes and above
      'ATs+'            - AT suited and above
      'AJo+'            - AJ offsuit and above
      'KQs'             - KQ suited only
      '77+, ATs+, KQs, AJo+' - mixed
    """
    mask = 0
    
    parts = [p.strip() for p in range_str.split(',')]
    
    for part in parts:
        if not part:
            continue
        
        # Parse the part
        suited = False
        offsuit = False
        plus = part.endswith('+')
        clean = part.rstrip('+')
        
        if clean.endswith('s'):
            suited = True
            clean = clean[:-1]
        elif clean.endswith('o'):
            offsuit = True
            clean = clean[:-1]
        
        if len(clean) == 2:
            # Pair or unsuited hand
            r1 = _rank_char_to_int(clean[0])
            r2 = _rank_char_to_int(clean[1])
        else:
            continue
        
        if r1 is None or r2 is None:
            continue
        
        if plus:
            # X+ means all XY where Y >= X (or in order)
            if r1 == r2:
                # Pairs: 22+ means 22,33,44,...,AA
                for rank in range(r1, 13):
                    mask |= _pair_mask(rank)
            else:
                # Suited or offsuit: ATs+ means ATs, AJs, AQs, AKs
                if suited:
                    for r in range(r2, r1 + 1):
                        mask |= _suited_mask(r1, r)
                elif offsuit:
                    for r in range(r2, r1 + 1):
                        mask |= _offsuit_mask(r1, r)
                else:
                    # Without s/o suffix, includes both
                    for r in range(r2, r1 + 1):
                        mask |= _suited_mask(r1, r)
                        mask |= _offsuit_mask(r1, r)
        else:
            if r1 == r2:
                mask |= _pair_mask(r1)
            elif suited:
                mask |= _suited_mask(r1, r2)
            elif offsuit:
                mask |= _offsuit_mask(r1, r2)
            else:
                mask |= _suited_mask(r1, r2)
                mask |= _offsuit_mask(r1, r2)
    
    return mask


def _rank_char_to_int(c: str) -> Optional[int]:
    """Convert rank character (A/K/Q/J/T/2-9) to 0-12"""
    mapping = {
        '2': 0, '3': 1, '4': 2, '5': 3, '6': 4,
        '7': 5, '8': 6, '9': 7, 'T': 8,
        'J': 9, 'Q': 10, 'K': 11, 'A': 12
    }
    return mapping.get(c.upper())


def _pair_mask(rank: int) -> int:
    """Bitmask for a specific pair (6 combos)"""
    mask = 0
    suit_pairs = list(combinations(range(4), 2))
    for s1, s2 in suit_pairs:
        c1 = make_card(rank, s1)
        c2 = make_card(rank, s2)
        idx = _card_pair_index(c1, c2)
        mask |= (1 << idx)
    return mask


def _suited_mask(r1: int, r2: int) -> int:
    """Bitmask for a specific suited hand (4 combos)"""
    mask = 0
    for suit in range(4):
        c1 = make_card(r1, suit)
        c2 = make_card(r2, suit)
        idx = _card_pair_index(c1, c2)
        mask |= (1 << idx)
    return mask


def _offsuit_mask(r1: int, r2: int) -> int:
    """Bitmask for a specific offsuit hand (12 combos)"""
    mask = 0
    for s1 in range(4):
        for s2 in range(4):
            if s1 == s2:
                continue
            c1 = make_card(r1, s1)
            c2 = make_card(r2, s2)
            idx = _card_pair_index(c1, c2)
            mask |= (1 << idx)
    return mask


def _card_pair_index(c1: int, c2: int) -> int:
    """
    Map 2 cards to 0-1325 unique index.
    This is the standard combinatorial index: C(52,2) = 1326
    """
    v1 = c1  # card values 0-51
    v2 = c2
    if v1 > v2:
        v1, v2 = v2, v1
    # Convert from (rank<<2|suit) to 0-51
    return v1 * 51 - (v1 * (v1 - 1)) // 2 + (v2 - v1 - 1)


def mask_to_range(mask: int, format: str = 'compact') -> str:
    """
    Convert a 1326-bit mask back to human-readable range string.
    Groups by hand type (pairs, suited, offsuit).
    """
    if mask == 0:
        return 'None'
    if mask == (1 << 1326) - 1:
        return 'Any two'
    
    pairs = []
    suited = []
    offsuit = []
    
    # Count combos per hand type
    for r1 in range(13):
        # Pairs
        for suit_idx, (s1, s2) in enumerate(combinations(range(4), 2)):
            c1 = make_card(r1, s1)
            c2 = make_card(r1, s2)
            idx = _card_pair_index(c1, c2)
            if mask & (1 << idx):
                if suit_idx == 0:
                    pairs.append(r1)
                break
        
        # Suited combos (each has 4 combos)
        for r2 in range(r1):
            has_all = True
            has_any = False
            for suit in range(4):
                c1 = make_card(r1, suit)
                c2 = make_card(r2, suit)
                idx = _card_pair_index(c1, c2)
                if mask & (1 << idx):
                    has_any = True
                else:
                    has_all = False
            if has_any:
                suited.append((r1, r2, has_all))
        
        # Offsuit combos (each has 12 combos)
        for r2 in range(r1):
            count = 0
            for s1 in range(4):
                for s2 in range(4):
                    if s1 == s2:
                        continue
                    c1 = make_card(r1, s1)
                    c2 = make_card(r2, s2)
                    idx = _card_pair_index(c1, c2)
                    if mask & (1 << idx):
                        count += 1
            if count > 0:
                offsuit.append((r1, r2, count))
    
    result = []
    
    # Format pairs: AA, KK, QQ, ...
    rank_names = ['22', '33', '44', '55', '66', '77', '88', '99',
                  'TT', 'JJ', 'QQ', 'KK', 'AA']
    if pairs:
        # Try to compact (77+)
        compact_pairs = _compact_ascending(pairs)
        result.append(compact_pairs)
    
    # Format suited: AKs, AQs, ...
    if suited:
        suited_strs = []
        for r1, r2, all_combos in suited:
            name = f"{RANK_NAMES[r1]}{RANK_NAMES[r2]}s"
            suited_strs.append((r1, r2, name))
        
        # Try to compact suited ranges
        result.append(_compact_suited_range(suited_strs))
    
    # Format offsuit: AKo, AQo, ...
    if offsuit:
        offsuit_strs = []
        for r1, r2, count in offsuit:
            name = f"{RANK_NAMES[r1]}{RANK_NAMES[r2]}o"
            offsuit_strs.append((r1, r2, name, count))
        
        result.append(_compact_offsuit_range(offsuit_strs))
    
    return ', '.join(result)


def _compact_ascending(ranks: List[int]) -> str:
    """Convert [0, 1, 2, 5, 6, 7, 12] -> '22-44, 77-99, AA'"""
    rank_names = ['22', '33', '44', '55', '66', '77', '88', '99',
                  'TT', 'JJ', 'QQ', 'KK', 'AA']
    
    if not ranks:
        return ''
    
    ranks = sorted(ranks)
    parts = []
    start = ranks[0]
    prev = ranks[0]
    
    for r in ranks[1:]:
        if r != prev + 1:
            if start == prev:
                parts.append(rank_names[start])
            else:
                parts.append(f"{rank_names[start]}+" if start < prev else 
                           f"{rank_names[start]}-{rank_names[prev]}")
            start = r
        prev = r
    
    # Last group
    if start == prev:
        parts.append(rank_names[start])
    else:
        parts.append(f"{rank_names[start]}+")
    
    return ' '.join(parts)


def _compact_suited_range(hands: List[Tuple]) -> str:
    """Compact suited hands into readable format"""
    # Group by high card: ATs+, KTs+, QTs+, JTs+
    by_high = {}
    for r1, r2, name in hands:
        if r1 not in by_high:
            by_high[r1] = []
        by_high[r1].append((r1, r2, name))
    
    parts = []
    for high_rank in sorted(by_high.keys(), reverse=True):
        these = sorted(by_high[high_rank], key=lambda x: -x[1])
        if len(these) >= 2 and all(these[i][1] == these[i+1][1] + 1 
                                    for i in range(len(these)-1)):
            # Continuous: ATs+ means ATs, AJs, AQs, AKs
            parts.append(f"{RANK_NAMES[high_rank]}{RANK_NAMES[these[-1][1]]}s+")
        else:
            for _, _, name in these:
                parts.append(name)
    
    return ' '.join(parts)


def _compact_offsuit_range(hands: List[Tuple]) -> str:
    """Compact offsuit hands into readable format"""
    by_high = {}
    for r1, r2, name, count in hands:
        if r1 not in by_high:
            by_high[r1] = []
        by_high[r1].append((r1, r2, name, count))
    
    parts = []
    for high_rank in sorted(by_high.keys(), reverse=True):
        these = sorted(by_high[high_rank], key=lambda x: -x[1])
        # Check for 12 combos (full offsuit range)
        full_offsuit = [t for t in these if t[3] == 12]
        partial = [t for t in these if t[3] < 12]
        
        if len(full_offsuit) >= 2 and all(
            full_offsuit[i][1] == full_offsuit[i+1][1] + 1 
            for i in range(len(full_offsuit)-1)
        ):
            parts.append(f"{RANK_NAMES[full_offsuit[-1][1]]}{RANK_NAMES[high_rank]}o+"
                        .replace('o', ''))
            # Wait, naming is tricky. Just do explicit
            for _, _, name, _ in full_offsuit:
                parts.append(name)
        else:
            for _, _, name, _ in these:
                parts.append(name)
    
    return ' '.join(parts)


# ─── Standard preflop ranges ───

# Typical TAG (Tight-Aggressive) ranges by position
STANDARD_RANGES = {
    'TAG_UTG': '77+, ATs+, KQs, AJo+, KQo',
    'TAG_MP':  '55+, A9s+, KTs+, QJs, ATo+, KQo',
    'TAG_CO':  '22+, A2s+, K9s+, Q9s+, J9s+, T9s, A9o+, KTo+, QTo+, JTo',
    'TAG_BTN': '22+, A2s+, K2s+, Q8s+, J8s+, T8s+, 98s, 87s, A2o+, K9o+, Q9o+, J9o+, T9o',
    'TAG_SB':  '22+, A2s+, K2s+, Q7s+, J7s+, T7s+, 97s+, 87s, A2o+, K8o+, Q8o+, J9o+, T9o',
    
    'LAG_UTG': '44+, A7s+, K9s+, QTs+, JTs, A9o+, KTo+, QJo',
    'LAG_CO':  '22+, A2s+, K6s+, Q8s+, J8s+, T8s+, 97s+, 87s, 76s, A5o+, K9o+, Q9o+, J9o+, T9o, 98o',
    
    'FISH_BTN': '22+, A2s+, K2s+, Q2s+, J2s+, T2s+, 92s+, 82s+, A2o+, K2o+, Q5o+, J7o+, T8o+, 98o',
}


def get_range(name: str) -> int:
    """Get a named preflop range as bitmask."""
    if name in STANDARD_RANGES:
        return range_to_mask(STANDARD_RANGES[name])
    
    # Try to parse directly as range string
    try:
        return range_to_mask(name)
    except:
        return 0


# ─── Action-based range narrowing ───

def narrow_range_by_action(
    preflop_range: int,
    action_street: str,  # 'preflop', 'flop', 'turn', 'river'
    action: str,         # 'call', 'raise', 'reraise', 'fold', 'check'
    bet_size: float = 0, # in big blinds or pot fractions
    board: Optional[List[int]] = None,
    position: str = ''
) -> int:
    """
    Narrow a hand range based on observed action.
    
    preflop_range: initial range mask
    action: what the opponent did
    bet_size: relative to pot (0-1 for fold/call, 1+ for raise)
    board: community cards (for flop/turn/river narrowing)
    """
    if preflop_range == 0:
        return 0
    
    if action == 'fold':
        # Fold removes some hands (usually weak ones)
        # Simplified: top X% continue
        return preflop_range  # In practice, fold would narrow to fewer hands
    
    elif action == 'call':
        # Call usually removes very strong (would raise) and very weak (would fold)
        # Simplified: keep mid-range hands
        return preflop_range  # Placeholder
    
    elif action == 'raise' or action == 'reraise':
        # Raise narrows to the top of the range
        # Simplified: top 30% of the range
        return preflop_range  # Placeholder
    
    elif action == 'check':
        # Check usually removes strong hands (would bet) and very weak (would fold)
        return preflop_range  # Placeholder
    
    return preflop_range


def range_to_percent(mask: int) -> float:
    """Convert a bitmask to percentage of all hands."""
    if mask == 0:
        return 0.0
    bits = bin(mask).count('1')
    total = 1326  # 52C2
    return (bits / total) * 100


# ─── Hands sorted by preflop strength ───

# Strength tiers (rough approximations)
PREFLOP_TIERS = {
    'premium': ['AA', 'KK', 'QQ', 'JJ', 'AKs'],
    'strong': ['TT', 'AKo', 'AQs', 'AJs', 'KQs', '99'],
    'medium': ['88', 'ATs', 'AQo', 'KJs', 'QJs', 'JTs', '77'],
    'speculative': ['66', '55', 'A9s', 'A8s', 'KTs', 'QTs', 'J9s', 'T9s', '98s', '87s', '76s'],
    'marginal': ['44', '33', '22', 'A7s', 'A6s', 'A5s', 'A4s', 'A3s', 'A2s', 'K9s', 'K8s'],
}


# ─── Test ───
if __name__ == '__main__':
    print("=== Range Analyzer Test ===")
    
    # Test basic range parsing
    r1 = range_to_mask('AA')
    print(f"'AA': {r1:b} ({range_to_percent(r1):.1f}%)")
    
    r2 = range_to_mask('77+')
    print(f"'77+': {range_to_percent(r2):.1f}%")
    
    r3 = range_to_mask('ATs+')
    print(f"'ATs+': {range_to_percent(r3):.1f}%")
    
    # Test TAG ranges
    for name in ['TAG_UTG', 'TAG_MP', 'TAG_CO', 'TAG_BTN']:
        r = get_range(name)
        pct = range_to_percent(r)
        print(f"{name}: {pct:.1f}%")
    
    # Test range parsing + display
    r4 = range_to_mask('77+, ATs+, KQs, AJo+')
    print(f"\n'77+, ATs+, KQs, AJo+': {range_to_percent(r4):.1f}%")
    
    # Test combo counting
    r_aa = range_to_mask('AA')
    print(f"\nAA combos: {bin(r_aa).count('1')} (expect 6)")
    
    r_ako = range_to_mask('AKo')
    print(f"AKo combos: {bin(r_ako).count('1')} (expect 12)")
    
    r_aks = range_to_mask('AKs')
    print(f"AKs combos: {bin(r_aks).count('1')} (expect 4)")
    
    # Test any two
    r_any = range_to_mask('AA') | range_to_mask('KK') | range_to_mask('QQ')
    print(f"\nAll Pairs: {range_to_percent(r_any):.1f}%")
