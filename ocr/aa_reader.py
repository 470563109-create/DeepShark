"""
Deep Shark AA Poker Screen Reader 🦈
Specialized OCR for AA Poker game screen.

Strategy:
  1. Take screenshot of iPhone Mirror window
  2. Crop known card regions (based on layout analysis)
  3. Each region → specialized OCR with tuned parameters
     - Hand cards: bottom center, magnified 4x
     - Pot: info bar area
     - Player stacks: side panels
  4. If text OCR fails → card template matching via pixel analysis
  5. Output: structured game state
"""

import os
import sys
import subprocess
import tempfile
import re
import time
from PIL import Image, ImageEnhance, ImageFilter, ImageOps
from typing import Dict, Optional, List, Tuple

# Add project root
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.hand_evaluator import parse_card, cards_str, card_rank, card_suit

# ═══════════════════════════════════════════
#  Configuration
# ═══════════════════════════════════════════

# AA Poker iPhone layout (1320x2868 portrait)
# These coordinates target specific UI elements
LAYOUT = {
    # iPhone Mirror window (we detect automatically)
    "mirror_x": 0, "mirror_y": 0, "mirror_w": 1320, "mirror_h": 2868,
    
    # Card regions (as fraction of screen height)
    "hand_cards_y_start": 0.65,    # 65% from top = hand cards area
    "hand_cards_y_end": 0.85,      # 85% = bottom of cards
    "board_cards_y_start": 0.28,   # 28% = board cards
    "board_cards_y_end": 0.42,     # 42%
    "info_bar_y_start": 0.85,      # 85% = pot/stack info
    "info_bar_y_end": 0.95,
    "opponents_y_start": 0.08,     # 8% = top area
    "opponents_y_end": 0.25,
}

# AA Poker card detection: known card graphic patterns
# Cards are rendered as graphical elements, not text
# We detect them by analyzing the pixel region
CARD_WIDTH = 60    # Approximate width of a card in pixels
CARD_HEIGHT = 90   # Approximate height
CARD_GAP = 5       # Gap between cards

# Tesseract path
TESSERACT_CMD = "/opt/homebrew/bin/tesseract"

# Swift OCR tool (for general text)
OCR_TOOL = "/tmp/deepshark_ocr"


# ═══════════════════════════════════════════
#  Screen Capture
# ═══════════════════════════════════════════

def get_mirror_window_region() -> Dict:
    """Get iPhone Mirror window position via AppleScript."""
    script = '''
    tell application "System Events"
        set procs to every process whose background only is false
        repeat with proc in procs
            try
                set wins to every window of proc
                repeat with win in wins
                    set n to name of win
                    if n contains "iPhone" or n contains "Mirror" or n contains "镜像" then
                        set {x, y} to position of win
                        set {w, h} to size of win
                        return x & "," & y & "," & w & "," & h
                    end if
                end repeat
            end try
        end repeat
        return ""
    end tell
    '''
    try:
        result = subprocess.run(['osascript', '-e', script], 
                              capture_output=True, text=True, timeout=5)
        parts = result.stdout.strip().split(',')
        if len(parts) == 4:
            return {"x": int(parts[0]), "y": int(parts[1]),
                    "w": int(parts[2]), "h": int(parts[3])}
    except:
        pass
    return None


def capture_screen_region(region: Optional[Dict] = None) -> Optional[str]:
    """
    Capture screen. If region given, capture that area.
    Returns path to PNG file.
    """
    fd, path = tempfile.mkstemp(suffix='.png', prefix='ds_')
    os.close(fd)
    
    if region:
        r = f"{region['x']},{region['y']},{region['w']},{region['h']}"
        subprocess.run(['screencapture', '-R', r, '-x', path], 
                      capture_output=True, timeout=5)
    else:
        subprocess.run(['screencapture', '-x', path], 
                      capture_output=True, timeout=5)
    
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        return path
    os.remove(path)
    return None


# ═══════════════════════════════════════════
#  OCR - Multiple Techniques
# ═══════════════════════════════════════════

def ocr_with_swift(image_path: str) -> Dict:
    """Use Swift Vision framework for OCR."""
    if not os.path.exists(OCR_TOOL) or not os.path.exists(image_path):
        return {"texts": [], "cards": []}
    
    try:
        result = subprocess.run([OCR_TOOL, image_path], 
                              capture_output=True, text=True, timeout=15)
        if result.returncode == 0:
            import json
            data = json.loads(result.stdout)
            texts = [t.get("text", "") for t in data.get("all_text", [])]
            cards = data.get("cards", [])
            return {"texts": texts, "cards": cards, "raw": data}
    except:
        pass
    return {"texts": [], "cards": []}


def ocr_with_tesseract(image_path: str, psm: int = 6, lang: str = 'eng') -> str:
    """
    Use Tesseract OCR with specific page segmentation mode.
    psm=6: single uniform block
    psm=7: single line
    psm=8: single word
    psm=10: single character
    psm=13: raw line
    """
    if not os.path.exists(TESSERACT_CMD) or not os.path.exists(image_path):
        return ""
    
    try:
        result = subprocess.run(
            [TESSERACT_CMD, image_path, 'stdout', '-l', lang, '--psm', str(psm)],
            capture_output=True, text=True, timeout=15
        )
        return result.stdout.strip()
    except:
        return ""


def enhance_image_for_ocr(image_path: str, output_path: str) -> str:
    """
    Enhance image for better OCR: 
    - Grayscale
    - Increase contrast
    - Sharpen
    - Upscale 3x
    - Threshold (binarize)
    """
    img = Image.open(image_path)
    
    # Upscale 3x
    w, h = img.size
    img = img.resize((w * 3, h * 3), Image.LANCZOS)
    
    # Convert to grayscale
    if img.mode != 'L':
        img = img.convert('L')
    
    # Increase contrast
    from PIL import ImageEnhance
    enhancer = ImageEnhance.Contrast(img)
    img = enhancer.enhance(2.5)
    
    # Sharpen
    img = img.filter(ImageFilter.SHARPEN)
    img = img.filter(ImageFilter.SHARPEN)
    
    # Binarize (threshold)
    img = img.point(lambda x: 255 if x > 180 else 0)
    
    # Invert if needed (white text on dark bg → black text on white)
    # Check if image is mostly dark
    avg_pixel = sum(img.getdata()) / len(list(img.getdata()))
    if avg_pixel < 128:
        img = ImageOps.invert(img)
    
    img.save(output_path)
    return output_path


# ═══════════════════════════════════════════
#  Card Detection via Template Matching
# ═══════════════════════════════════════════

def extract_card_regions(img: Image.Image, region_def: Dict) -> List[Image.Image]:
    """
    Extract individual card regions from an image.
    Screenshot is divided into card-sized sections.
    """
    cards = []
    # For hand cards (2 cards near bottom center)
    h = img.height
    w = img.width
    
    # Hand cards area
    y_start = int(h * LAYOUT["hand_cards_y_start"])
    y_end = int(h * LAYOUT["hand_cards_y_end"])
    
    # Find card-like rectangles in this region
    # Cards are typically bright rectangles with rounded corners
    roi = img.crop((0, y_start, w, y_end))
    roi_gray = roi.convert('L')
    
    # Try to detect card edges by looking for horizontal transitions
    # from dark bg to light card area
    pixels = list(roi_gray.getdata())
    roi_w, roi_h = roi.size
    
    # Find the first bright row (card top edge)
    vertical_profile = []
    for y in range(roi_h):
        row_avg = sum(pixels[y * roi_w:(y + 1) * roi_w]) / roi_w
        vertical_profile.append(row_avg)
    
    # Detect card top edges (sharp transition from dark to bright)
    card_starts = []
    for i in range(1, len(vertical_profile)):
        if vertical_profile[i] - vertical_profile[i-1] > 30:
            card_starts.append(i)
    
    return roi, vertical_profile


def detect_card_pixels(img: Image.Image) -> List[Tuple[int, int, int, int]]:
    """
    Detect card rectangles by finding light-colored rectangles 
    on dark background. Returns list of (x, y, w, h) regions.
    """
    gray = img.convert('L')
    w, h = gray.size
    pixels = list(gray.getdata())
    
    # Simple algorithm: scan for vertical bright columns
    card_regions = []
    
    # Find bright columns (cards are white/light colored)
    column_brightness = []
    for x in range(w):
        col_avg = sum(pixels[y * w + x] for y in range(h)) / h
        column_brightness.append(col_avg)
    
    # Find runs of bright columns
    in_card = False
    card_start = 0
    for x in range(w):
        bright = column_brightness[x] > 80  # threshold
        if bright and not in_card:
            in_card = True
            card_start = x
        elif not bright and in_card:
            in_card = False
            card_width = x - card_start
            if 40 < card_width < 100:  # Card width range
                card_regions.append((card_start, card_width))
    
    # For each card column, find row bounds
    results = []
    for start_x, card_w in card_regions[:4]:  # Max 7 cards (2 hole + 5 board)
        # Find vertical extent
        col_x = start_x + card_w // 2
        in_card_v = False
        card_top = 0
        card_bottom = 0
        for y in range(h):
            pixel = pixels[y * w + col_x]
            bright = pixel > 80
            if bright and not in_card_v:
                in_card_v = True
                card_top = y
            elif not bright and in_card_v:
                in_card_v = False
                card_bottom = y
                card_height = card_bottom - card_top
                if 60 < card_height < 150:  # Card height range
                    results.append((start_x, card_top, card_w, card_height))
    
    # Merge overlapping regions
    merged = []
    for r in sorted(results, key=lambda x: x[0]):
        if merged and abs(r[0] - merged[-1][0]) < 10:
            continue  # Skip overlapping
        merged.append(r)
    
    return merged


def classify_card_image(card_img: Image.Image) -> Optional[str]:
    """
    Use OCR on a single card image to determine rank and suit.
    Cards have rank in top-left and suit in top-right/bottom-left.
    """
    # Magnify 4x for OCR
    w, h = card_img.size
    enlarged = card_img.resize((w * 4, h * 4), Image.LANCZOS)
    
    # Enhance
    if enlarged.mode != 'L':
        enlarged = enlarged.convert('L')
    enhancer = ImageEnhance.Contrast(enlarged)
    enlarged = enhancer.enhance(3.0)
    enlarged = enlarged.filter(ImageFilter.SHARPEN)
    
    # Save and try OCR
    tmp_path = "/tmp/ds_single_card.png"
    enlarged.save(tmp_path)
    
    # Try Tesseract with single character mode
    text = ocr_with_tesseract(tmp_path, psm=10)
    
    # Parse: rank + suit
    text = text.strip().upper()
    rank_match = re.search(r'([AKQJT2-9]|10)', text)
    suit_match = re.search(r'([♠♥♦♣❤◆♠♥]|[SHDCshdc]|[♤♡♢♧])', text)
    
    if rank_match:
        rank = rank_match.group(1)
        if rank == '10':
            rank = 'T'
        suit = None
        if suit_match:
            s = suit_match.group(1)
            suit_map = {'♠': 's', '♥': 'h', '♦': 'd', '♣': 'c',
                        '❤': 'h', '◆': 'd', '♣': 'c',
                        '♤': 's', '♡': 'h', '♢': 'd', '♧': 'c',
                        'S': 's', 'H': 'h', 'D': 'd', 'C': 'c',
                        's': 's', 'h': 'h', 'd': 'd', 'c': 'c'}
            suit = suit_map.get(s, suit_raw := s.lower() 
                               if s.lower() in 'shdc' else None)
        if suit:
            return f"{rank}{suit}"
        # Return rank only if suit detection failed
        return rank
    return None


# ═══════════════════════════════════════════
#  Game State Detection
# ═══════════════════════════════════════════

def detect_text_values(texts: List[str]) -> Dict:
    """
    Extract structured values from OCR text list.
    - Pot: "Pot:1611" or "Pot: 345"
    - Stack: numeric values that look like chip counts
    - Blind level
    - Button labels (Fold, Call, Raise, Ripper, Bomb)
    """
    result = {
        "pot": None,
        "stacks": [],
        "blinds": None,
        "buttons": [],
        "hand_category": None,
    }
    
    for text in texts:
        # Pot
        if text.startswith('Pot:'):
            try:
                val = re.search(r'Pot:(\d+)', text)
                if val:
                    result['pot'] = float(val.group(1))
            except:
                pass
        
        # Large chip counts (3-5 digits)
        if re.match(r'^\d{3,5}$', text):
            val = int(text)
            if val > 100:
                result['stacks'].append(val)
        
        # Button labels
        if text in ['Fold', 'Call', 'Raise', 'Check', 'All In', 'All']:
            result['buttons'].append(text)
        
        # AA Poker special buttons
        if 'Ripper' in text or 'Bomb' in text:
            result['buttons'].append(text)
        
        # Blind level
        if re.search(r'\d+/\d+/\d+', text):
            result['blinds'] = text
        
        # Hand category history
        if text in ['Fullhousen', 'Flush', 'Straight', 'Pair', 'High Card']:
            result['hand_category'] = text
    
    # Sort stacks descending (likely big stacks first)
    result['stacks'].sort(reverse=True)
    
    return result


def read_table_state(screenshot_path: str) -> Dict:
    """
    Read complete table state from a screenshot.
    Returns dict with all detected information.
    """
    img = Image.open(screenshot_path)
    w, h = img.size
    
    # 1. Full-frame OCR with Swift tool
    swift_result = ocr_with_swift(screenshot_path)
    all_texts = swift_result.get('texts', [])
    detected_cards = swift_result.get('cards', [])
    
    # 2. Structured data from text
    text_data = detect_text_values(all_texts)
    
    # 3. Crop and enhance card regions for better OCR
    enhanced_full = enhance_image_for_ocr(screenshot_path, "/tmp/ds_enhanced.png")
    enhanced_ocr = ocr_with_swift("/tmp/ds_enhanced.png")
    enhanced_texts = enhanced_ocr.get('texts', [])
    enhanced_cards = enhanced_ocr.get('cards', [])
    
    # Merge all card detections
    all_cards = list(set(detected_cards + enhanced_cards))
    
    # 4. Try to find more cards via pixel region detection
    # Hand cards are in bottom section (y/h ~0.65-0.85)
    card_region = img.crop((0, int(h*0.65), w, int(h*0.85)))
    card_regions = detect_card_pixels(card_region)
    
    pixel_cards = []
    for cx, cy, cw, ch in card_regions[:3]:  # Max 2 hole cards
        card_sub = card_region.crop((cx, cy, cx+cw, cy+ch))
        card_name = classify_card_image(card_sub)
        if card_name:
            pixel_cards.append(card_name)
    
    # 5. Board cards region (y/h ~0.28-0.42)
    board_region = img.crop((0, int(h*0.28), w, int(h*0.42)))
    board_regions = detect_card_pixels(board_region)
    
    board_cards = []
    for cx, cy, cw, ch in board_regions[:6]:
        card_sub = board_region.crop((cx, cy, cx+cw, cy+ch))
        card_name = classify_card_image(card_sub)
        if card_name:
            board_cards.append(card_name)
    
    # 6. Deduplicate and combine all card sources
    final_hole = list(set(all_cards[:2] + pixel_cards[:2]))
    final_board = list(set(all_cards[2:] + board_cards))
    
    # Validate cards
    valid_hole = []
    for c in final_hole:
        card = c if len(c) == 2 else c  # Some may be just rank
        parsed = parse_card(card) if len(card) == 2 else None
        if parsed:
            valid_hole.append(card)
    
    valid_board = []
    for c in final_board[:5]:
        parsed = parse_card(c) if len(c) == 2 else None
        if parsed:
            valid_board.append(c)
    
    return {
        "hole_cards": valid_hole,
        "board_cards": valid_board,
        "all_texts": all_texts + enhanced_texts,
        "pot": text_data['pot'],
        "stacks": text_data['stacks'],
        "blinds": text_data['blinds'],
        "buttons": text_data['buttons'],
        "hand_category": text_data['hand_category'],
        "image_size": (w, h),
    }


# ═══════════════════════════════════════════
#  Continuous Monitor
# ═══════════════════════════════════════════

def monitor_loop(interval: float = 1.0):
    """
    Continuous screen monitoring.
    Every `interval` seconds, capture mirror window and detect game state.
    Prints structured state changes.
    """
    print("\n🦈 Deep Shark 实时牌桌监控器")
    print("=" * 50)
    print(f"截图间隔: {interval}秒")
    print("按 Ctrl+C 停止\n")
    
    last_state = {}
    frame_count = 0
    
    try:
        while True:
            frame_count += 1
            
            # Find mirror window
            region = get_mirror_window_region()
            if not region:
                if frame_count % 5 == 0:
                    print("⏳ 等待 iPhone 镜像窗口...")
                time.sleep(interval)
                continue
            
            # Capture
            screenshot = capture_screen_region(region)
            if not screenshot:
                continue
            
            # Analyze
            start = time.time()
            state = read_table_state(screenshot)
            elapsed = time.time() - start
            
            # Check for changes
            hole = state.get('hole_cards', [])
            pot = state.get('pot')
            
            # Detect new hand
            hand_key = str(hole) + str(pot)
            
            if hole and hand_key != last_state.get('hand_key'):
                print(f"\n{'─' * 50}")
                print(f"🕐 帧#{frame_count} ({elapsed*1000:.0f}ms)")
                
                if hole:
                    h = [parse_card(c) for c in hole if parse_card(c)]
                    if len(h) == 2:
                        from core.equity_calc import hand_name_from_cards
                        print(f"🃏 底牌: {cards_str(h)} ({hand_name_from_cards(h)})")
                
                board = state.get('board_cards', [])
                if board:
                    b = [parse_card(c) for c in board if parse_card(c)]
                    if b:
                        print(f"📊 公共牌: {cards_str(b)}")
                
                if pot:
                    print(f"💰 锅底: {pot}")
                
                # Run strategy
                if len(hole) >= 2:
                    from .coach import RapidCoach  # lazy import
                    coach = RapidCoach()
                    board_str = " ".join(state.get('board_cards', []))
                    adv = coach.advise(" ".join(hole), board_str, 
                                       pot=pot or 1.5)
                    print(f"🎯 建议: {adv['action_emoji']} {adv['action_cn']}")
                    print(f"📈 Equity: {adv['equity']}")
                
                last_state['hand_key'] = hand_key
            
            # Cleanup
            try:
                os.remove(screenshot)
            except:
                pass
            
            time.sleep(interval)
    
    except KeyboardInterrupt:
        print(f"\n\n停止。共分析 {frame_count} 帧。")


# ═══════════════════════════════════════════
#  Main
# ═══════════════════════════════════════════

if __name__ == '__main__':
    import sys
    
    print("🦈 Deep Shark AA Poker Screen Reader")
    
    if len(sys.argv) > 1 and sys.argv[1] == '--monitor':
        monitor_loop(interval=1.0)
    else:
        # Single frame test
        region = get_mirror_window_region()
        if region:
            print(f"iPhone Mirror 窗口: {region}")
            screenshot = capture_screen_region(region)
        else:
            print("未找到iPhone镜像窗口，用测试截图")
            screenshot = "/Users/dafei/Desktop/微信图片_20260423224405_52_4.png"
        
        if os.path.exists(screenshot):
            print(f"读取: {os.path.basename(screenshot)}")
            state = read_table_state(screenshot)
            print(f"  🃏 底牌: {state['hole_cards']}")
            print(f"  📊 公共牌: {state['board_cards']}")
            print(f"  💰 锅底: {state['pot']}")
            print(f"  👤 筹码: {state['stacks'][:5]}")
            print(f"  🔢 盲注: {state['blinds']}")
            print(f"  🎯 按钮: {state['buttons'][:6]}")
