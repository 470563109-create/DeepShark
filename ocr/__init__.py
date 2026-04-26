"""
Deep Shark Table Reader 🦈
Reads poker table state from screenshots using macOS Vision OCR.

Architecture:
  1. macOS Vision framework (via Swift tool) → raw text
  2. Text parser → card strings (e.g., "Ah", "Kd")
  3. Card deduplication + validation
  4. Table state builder (position, pot, stacks)
"""

import json
import re
import subprocess
import os
from typing import List, Dict, Optional, Tuple
from core.hand_evaluator import parse_card, cards_str


# Path to compiled Swift OCR tool
OCR_TOOL = "/tmp/deepshark_ocr"


# ─── Cards from text ───

CARD_PATTERN = re.compile(r'([AKQJT2-9]|10)[♠♥♦♣shdc]', re.IGNORECASE)
RANK_MAP = {'A': 'A', 'K': 'K', 'Q': 'Q', 'J': 'J', 'T': 'T', '10': 'T'}
SUIT_MAP = {'♠': 's', '♥': 'h', '♦': 'd', '♣': 'c',
            's': 's', 'h': 'h', 'd': 'd', 'c': 'c'}


def extract_cards_from_text(text: str) -> List[str]:
    """Extract card patterns like 'Ah', 'K♠' from text."""
    cards = []
    for match in CARD_PATTERN.finditer(text):
        raw = match.group(0).upper()
        # Normalize 10 → T
        raw = raw.replace('10', 'T')
        # Map suit symbols to letters
        rank = raw[0]
        suit_raw = raw[-1]
        suit = SUIT_MAP.get(suit_raw, suit_raw.lower())
        if suit in ('s', 'h', 'd', 'c') and rank in 'AKQJT98765432':
            cards.append(f"{rank}{suit}")
    return cards


def is_valid_card(card_str: str) -> bool:
    """Check if a card string is valid."""
    return parse_card(card_str) is not None


def deduplicate_cards(cards: List[str]) -> List[str]:
    """Remove duplicates while preserving order."""
    seen = set()
    result = []
    for c in cards:
        if c not in seen:
            seen.add(c)
            result.append(c)
    return result


# ─── OCR via Swift tool ───

def ocr_image(image_path: str) -> Dict:
    """
    Run OCR on an image using the Swift Vision-based tool.
    Returns parsed result with cards, all_text, etc.
    """
    if not os.path.exists(image_path):
        return {"error": f"File not found: {image_path}", "cards": []}
    
    if not os.path.exists(OCR_TOOL):
        return {"error": f"OCR tool not found at {OCR_TOOL}", "cards": []}
    
    try:
        result = subprocess.run(
            [OCR_TOOL, image_path],
            capture_output=True,
            text=True,
            timeout=30
        )
        
        if result.returncode != 0:
            return {"error": f"OCR tool failed: {result.stderr}", "cards": []}
        
        data = json.loads(result.stdout)
        return data
    except subprocess.TimeoutExpired:
        return {"error": "OCR timeout", "cards": []}
    except json.JSONDecodeError:
        return {"error": "OCR output parse failed", "cards": []}
    except Exception as e:
        return {"error": str(e), "cards": []}


def read_table_from_image(image_path: str) -> Dict:
    """
    Main API: read poker table state from an image.
    Returns structured table state with any identified cards.
    """
    ocr_result = ocr_image(image_path)
    
    if "error" in ocr_result:
        return {"error": ocr_result["error"]}
    
    # Collect all raw text
    all_texts = []
    for item in ocr_result.get("all_text", []):
        all_texts.append(item.get("text", ""))
    
    raw_text = " ".join(all_texts)
    
    # Extract cards from all recognized text regions
    raw_cards = extract_cards_from_text(raw_text)
    
    # Also use the tool's built-in card detection
    tool_cards = ocr_result.get("cards", [])
    
    # Merge both sources
    all_cards = deduplicate_cards(tool_cards + raw_cards)
    
    # Validate cards
    valid_cards = [c for c in all_cards if is_valid_card(c)]
    
    # Try to identify hole cards vs board cards
    # Heuristic: board has 3, 4, or 5 cards; hole has 2
    hole_cards = []
    board_cards = []
    
    # If we have at least 2 cards, assume first 2 are hole
    # This is a simplification - real implementation needs position detection
    if len(valid_cards) >= 2:
        hole_cards = valid_cards[:2]
        board_cards = valid_cards[2:]
    
    # Check for known game info in the text
    pot = _extract_pot(all_texts)
    players = _extract_players(all_texts)
    
    return {
        "hole_cards": hole_cards,
        "board_cards": board_cards[:5],  # Max 5 board cards
        "raw_cards": valid_cards,
        "raw_texts": all_texts,
        "pot": pot,
        "players": players,
        "confidence": _calculate_confidence(ocr_result),
        "image": image_path,
    }


def _extract_pot(texts: List[str]) -> Optional[float]:
    """Try to extract pot size from text like '35.20' or 'Pot: 35.2'."""
    for text in texts:
        # Look for dollar amounts
        match = re.search(r'(\d+\.?\d*)', text)
        if match:
            try:
                val = float(match.group(1))
                if 0 < val < 10000:
                    return val
            except:
                pass
    return None


def _extract_players(texts: List[str]) -> List[str]:
    """Try to extract player names/nicknames."""
    players = []
    # Known patterns from AA Poker
    for text in texts:
        if re.match(r'^[a-zA-Z][a-zA-Z0-9]{2,12}$', text):
            players.append(text)
    return players


def _calculate_confidence(ocr_result: Dict) -> float:
    """Calculate overall confidence score."""
    all_texts = ocr_result.get("all_text", [])
    if not all_texts:
        return 0.0
    
    confidences = [item.get("confidence", 0) for item in all_texts]
    return sum(confidences) / len(confidences)


# ─── Manual card entry mode (when OCR fails) ───

def manual_entry(hole: str = "", board: str = "",
                 pot: float = 0, position: str = "BTN",
                 street: str = "preflop") -> Dict:
    """
    Manual entry fallback when OCR is not available or unreliable.
    Usage: manual_entry(hole="Ah Kh", board="Kd 7c 2h", pot=20)
    """
    hole_cards = [c.strip() for c in hole.split() if c.strip()]
    board_cards = [c.strip() for c in board.split() if c.strip()]
    
    # Validate
    hole_valid = [c for c in hole_cards if is_valid_card(c)]
    board_valid = [c for c in board_cards if is_valid_card(c)]
    
    return {
        "hole_cards": hole_valid,
        "board_cards": board_valid,
        "pot": pot,
        "position": position,
        "street": street,
        "source": "manual",
    }


# ─── Test ───
if __name__ == '__main__':
    import sys
    
    print("=== Deep Shark Table Reader Test ===\n")
    
    # Test 1: OCR on available screenshot
    screenshots = [
        "/Users/dafei/Desktop/微信图片_20260423203657_49_4.jpg",
        "/Users/dafei/Desktop/微信图片_20260423203910_50_4.jpg",
    ]
    
    for img in screenshots:
        if os.path.exists(img):
            print(f"Testing OCR on: {os.path.basename(img)}")
            result = read_table_from_image(img)
            
            if "error" in result:
                print(f"  ❌ {result['error']}")
            else:
                print(f"  Cards found: {result['raw_cards']}")
                print(f"  Hole: {result['hole_cards']}")
                print(f"  Board: {result['board_cards']}")
                print(f"  Pot: {result['pot']}")
                print(f"  Players: {result['players']}")
                print(f"  Confidence: {result['confidence']:.2f}")
            print()
    
    # Test 2: Manual entry
    print("--- Manual Entry Test ---")
    manual = manual_entry(hole="Ah Kh", board="Kd 7c 2h", pot=20, position="BTN")
    print(f"Hole: {manual['hole_cards']}")
    print(f"Board: {manual['board_cards']}")
    print(f"Pot: {manual['pot']}")
    
    # Test 3: Integration test - feed into strategy advisor
    print("\n--- Full Pipeline Test (Manual Entry → Strategy) ---")
    from core.strategy import StrategyAdvisor
    
    advisor = StrategyAdvisor()
    
    if manual['hole_cards'] and manual['board_cards']:
        hole_str = " ".join(manual['hole_cards'])
        board_str = " ".join(manual['board_cards'])
        
        result = advisor.analyze_hand(
            hole_str=hole_str,
            board_str=board_str,
            pot=manual['pot'],
            stack=100,
            position=manual['position'],
            street="flop"
        )
        
        print(f"手牌: {result['hand_summary']}")
        print(f"建议: {result['advice']}")
