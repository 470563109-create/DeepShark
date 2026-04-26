"""
Deep Shark 🦈 — Live Poker Coach (Real-Time Monitor Edition)
============================================================

Architecture (replace old screenshot polling):
┌──────────────────────────────────────────────────────────────┐
│  iPhone Mirror Window                                         │
│      ↓ (ScreenCaptureKit @ ~10fps)                            │
│  /tmp/deepshark_stream (Swift real-time capture)              │
│      ↓ (JSON lines to stdout, piped to Python)                │
│  live_server.py --stream                                      │
│      ├── FrameDispatcher: receives stream frames              │
│      ├── TableState: tracks game state changes                │
│      ├── OCRPipeline: runs OCR only on changed regions        │
│      ├── GameStateMachine: preflop→flop→turn→river            │
│      ├── GTOEngine → StrategyAdvisor / AIPokerAdvisor        │
│      └── AdviceDisplay: terminal UI with live updates         │
└──────────────────────────────────────────────────────────────┘

Usage:
  # Mode 1: Stream from ScreenCaptureKit (RECOMMENDED)
  /tmp/deepshark_stream --window "iPhone" --interval 0.1 \\
    | python3 -u live_server.py --stream

  # Mode 2: Interactive manual input (fallback)
  python3 live_server.py

  # Mode 3: Test with preset scenarios
  python3 live_server.py --test
"""

import os
import sys
import json
import time
import base64
import re
import subprocess
import tempfile
import threading
import traceback
from datetime import datetime
from typing import Dict, Optional, List, Tuple, Callable
from collections import deque
from dataclasses import dataclass, field
from enum import Enum

# Add project root
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.ollama_bridge import AIPokerAdvisor, AVAILABLE_MODELS
from core.strategy import StrategyAdvisor
from core.hand_evaluator import parse_card
from core.little_green_book import LittleGreenBookAdvisor, preflop_verdict, classify_board

# Card template matcher (learns card visuals from user labels)
try:
    from ocr.card_matcher import CardChangeDetector, CardRegionLocator, CardTemplateLibrary
    CARD_MATCHER_AVAILABLE = True
except ImportError as e:
    CARD_MATCHER_AVAILABLE = False


# ═══════════════════════════════════════════
#  Configuration
# ═══════════════════════════════════════════

CONFIG = {
    "stream_tool": "/tmp/deepshark_stream",
    "ocr_tool": "/tmp/deepshark_ocr",  
    "min_analysis_interval": 0.3,      # Min seconds between GTO analyses
    "stable_frame_count": 2,            # Same state N times before analyzing
    "hand_region_enabled": True,
    "board_region_enabled": True,
    "info_region_enabled": True,
    "use_ai": True,
    "ai_model": "qwen14b",
    "debug": False,
    "sound_enabled": False,
}

# ═══════════════════════════════════════════
#  Game State Types
# ═══════════════════════════════════════════

class Street(Enum):
    PREFLOP = "preflop"
    FLOP = "flop"
    TURN = "turn"
    RIVER = "river"

@dataclass
class TableState:
    """Current detected table state."""
    hole_cards: List[str] = field(default_factory=list)
    board_cards: List[str] = field(default_factory=list)
    pot: Optional[float] = None
    stack: Optional[float] = None
    street: Street = Street.PREFLOP
    position: str = "BTN"
    timestamp: float = 0.0
    frame_id: int = 0
    confidence: float = 0.0
    
    def has_hole(self) -> bool:
        return len(self.hole_cards) == 2
    
    def has_board(self) -> bool:
        return len(self.board_cards) >= 3
    
    def hand_id(self) -> str:
        """Unique ID for current hand state."""
        hole_key = " ".join(sorted(self.hole_cards)) if self.hole_cards else "?"
        board_key = " ".join(self.board_cards) if self.board_cards else ""
        return f"{hole_key}|{board_key}"
    
    def copy(self) -> 'TableState':
        return TableState(
            hole_cards=self.hole_cards.copy(),
            board_cards=self.board_cards.copy(),
            pot=self.pot,
            stack=self.stack,
            street=self.street,
            position=self.position,
            timestamp=self.timestamp,
            frame_id=self.frame_id,
            confidence=self.confidence,
        )


# ═══════════════════════════════════════════
#  Game State Machine
# ═══════════════════════════════════════════

class GameStateMachine:
    """
    Tracks game state transitions (preflop → flop → turn → river).
    Uses frame-to-frame comparison to detect state changes.
    Only triggers GTO analysis when meaningful transitions occur.
    """
    
    def __init__(self, on_hand_change: Optional[Callable] = None):
        self.current = TableState()
        self.previous = TableState()
        self.stable_state = None  # State confirmed stable
        self.stable_count = 0
        self.hand_history = deque(maxlen=20)  # Last 20 hand summaries
        self.last_analysis_time = 0
        self.on_hand_change = on_hand_change
        
        # Change detection thresholds
        self.required_stable_frames = CONFIG["stable_frame_count"]
    
    def update(self, new_state: TableState) -> Optional[Dict]:
        """
        Process a new frame state.
        Returns analysis result if state changed and is stable.
        """
        now = time.time()
        self.previous = self.current
        self.current = new_state
        
        # Check cooldown
        if now - self.last_analysis_time < CONFIG["min_analysis_interval"]:
            return None
        
        # Detect state changes
        change = self._detect_change()
        
        if not change:
            # Same state - accumulate stability
            self.stable_count += 1
            if self.stable_count >= self.required_stable_frames:
                if self.stable_state is None:
                    self.stable_state = self.current.copy()
                    self.last_analysis_time = now
                    return self._build_analysis()
            return None
        
        # State changed - reset stability
        self.stable_state = None
        self.stable_count = 0
        
        # For big changes (new hand, new street), analyze immediately
        if change in ("new_hand", "new_street", "board_added"):
            self.stable_count = self.required_stable_frames  # Fast track
            self.stable_state = self.current.copy()
            self.last_analysis_time = now
            
            if change == "new_hand" and self.on_hand_change:
                self.on_hand_change(new_state)
                
            return self._build_analysis()
        
        return None
    
    def _detect_change(self) -> Optional[str]:
        """Compare current vs previous to determine what changed."""
        c, p = self.current, self.previous
        
        # New hand: hole cards changed
        if c.hole_cards and p.hole_cards and c.hole_cards != p.hole_cards:
            return "new_hand"
        
        # First hand detected
        if c.hole_cards and not p.hole_cards:
            return "new_hand"
        
        # Board cards changed (flop/turn/river)
        if c.board_cards and c.board_cards != p.board_cards:
            if len(c.board_cards) > len(p.board_cards):
                return "board_added"
            return "board_changed"
        
        # Street transition (derived from board length)
        old_street = self._derive_street(p.board_cards)
        new_street = self._derive_street(c.board_cards)
        if new_street != old_street:
            return "new_street"
        
        # Pot changed significantly
        if c.pot and p.pot and abs(c.pot - p.pot) > 1.0:
            return "pot_updated"
        
        return None
    
    def _derive_street(self, board: List[str]) -> Street:
        n = len(board)
        if n == 0: return Street.PREFLOP
        if n <= 3: return Street.FLOP
        if n == 4: return Street.TURN
        return Street.RIVER
    
    def _build_analysis(self) -> Dict:
        """Build analysis payload from current stable state."""
        s = self.current
        street = self._derive_street(s.board_cards)
        s.street = street
        
        return {
            "state": s,
            "street": street.value,
            "hole": " ".join(s.hole_cards) if s.hole_cards else "",
            "board": " ".join(s.board_cards) if s.board_cards else "",
            "pot": s.pot or 12.0,
            "stack": s.stack or 100,
            "position": s.position,
            "frame_id": s.frame_id,
        }


# ═══════════════════════════════════════════
#  OCR Pipeline (on decoded base64 PNGs)
# ═══════════════════════════════════════════

class OCRPipeline:
    """Processes base64 PNG frames → structured game data."""
    
    def __init__(self):
        self.ocr_available = os.path.exists(CONFIG["ocr_tool"])
        if self.ocr_available:
            print(f"  ✅ OCR tool ready: {CONFIG['ocr_tool']}")
        else:
            print(f"  ⚠️  OCR tool not found at {CONFIG['ocr_tool']}")
            print(f"     Will use basic text detection only")
        
        # Card pattern: "Ah", "K♠", "10♥"
        self.card_pattern = re.compile(
            r'([AKQJT2-9]|10)[♠♥♦♣❤◆shdc♤♡♢♧]', re.IGNORECASE
        )
        self.suit_map = {
            '♠': 's', '♥': 'h', '♦': 'd', '♣': 'c',
            '❤': 'h', '◆': 'd', '♤': 's', '♡': 'h',
            '♢': 'd', '♧': 'c',
        }
    
    def decode_frame(self, encoded_png: str) -> Optional[str]:
        """Decode base64 PNG to temp file for OCR processing."""
        try:
            data = base64.b64decode(encoded_png)
            path = f"/tmp/ds_ocr_{int(time.time() * 1000)}.png"
            with open(path, "wb") as f:
                f.write(data)
            return path
        except Exception:
            return None
    
    def run_ocr(self, image_path: str) -> Dict:
        """Run OCR on image, return structured data."""
        if not self.ocr_available or not image_path:
            return {"cards": [], "texts": []}
        
        try:
            result = subprocess.run(
                [CONFIG["ocr_tool"], image_path],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0:
                data = json.loads(result.stdout)
                texts = [t.get("text", "") for t in data.get("all_text", [])]
                cards = data.get("cards", [])
                return {"cards": cards, "texts": texts}
        except Exception:
            pass
        return {"cards": [], "texts": []}
    
    def extract_cards_from_text(self, text: str) -> List[str]:
        """Extract card patterns from text, normalize."""
        cards = []
        for match in self.card_pattern.finditer(text):
            raw = match.group(0).upper().replace('10', 'T')
            rank = raw[0]
            suit_raw = raw[-1]
            suit = self.suit_map.get(suit_raw, suit_raw.lower())
            if suit in 'shdc' and rank in 'AKQJT98765432':
                cards.append(f"{rank}{suit}")
        return cards
    
    def extract_pot(self, texts: List[str]) -> Optional[float]:
        """Extract pot/stack values from text."""
        for text in texts:
            # Numbers like "35.20" or "1611"
            match = re.search(r'(\d+\.?\d*)', text)
            if match:
                try:
                    val = float(match.group(1))
                    if 0 < val < 10000:
                        return val
                except:
                    pass
        return None
    
    def process_region(self, encoded_png: str) -> Dict:
        """
        Process a single region (hand/board/info).
        Returns extracted cards and values.
        """
        img_path = self.decode_frame(encoded_png)
        if not img_path:
            return {"cards": [], "texts": [], "pot": None}
        
        try:
            ocr_result = self.run_ocr(img_path)
            texts = ocr_result.get("texts", [])
            
            # Extract cards
            all_cards = []
            for t in texts:
                all_cards.extend(self.extract_cards_from_text(t))
            tool_cards = ocr_result.get("cards", [])
            
            # Merge and deduplicate
            seen = set()
            cards = []
            for c in tool_cards + all_cards:
                if c not in seen:
                    seen.add(c)
                    cards.append(c)
            
            # Validate cards
            valid_cards = [c for c in cards if parse_card(c) is not None]
            
            pot = self.extract_pot(texts)
            
            # Cleanup temp file
            try:
                os.remove(img_path)
            except:
                pass
            
            return {
                "cards": valid_cards,
                "texts": texts,
                "pot": pot,
                "raw_texts": texts,
            }
        except Exception as e:
            if CONFIG["debug"]:
                print(f"  ⚠️ OCR error: {e}")
            return {"cards": [], "texts": [], "pot": None}


# ═══════════════════════════════════════════
#  Frame Dispatcher (Stream Consumer)
# ═══════════════════════════════════════════

class FrameDispatcher:
    """
    Consumes JSON lines from deepshark_stream.
    Decodes changed regions and builds TableState.
    Uses card template matching + OCR + manual labels.
    """
    
    def __init__(self):
        self.ocr = OCRPipeline()
        self.state_machine = GameStateMachine(on_hand_change=self._on_new_hand)
        self.strategy = StrategyAdvisor()
        self.gordon = LittleGreenBookAdvisor()
        self.ai_advisor = AIPokerAdvisor() if CONFIG["use_ai"] else None
        
        # Card template matcher (learns from labeled cards)
        self.card_matcher = CardChangeDetector() if CARD_MATCHER_AVAILABLE else None
        self.card_locator = CardRegionLocator() if CARD_MATCHER_AVAILABLE else None
        self.template_library = CardTemplateLibrary() if CARD_MATCHER_AVAILABLE else None
        
        # Accumulated temporal data
        self.hole_candidates = []  # Track across frames
        self.board_candidates = []
        self.pot_candidates = []
        
        # Frame tracking
        self.last_frame_id = -1
        self.frames_processed = 0
        self.frames_skipped = 0
    
    def process_frame(self, frame_data: Dict):
        """Process one frame JSON from the stream."""
        frame_id = frame_data.get("id", 0)
        
        # Deduplicate (in case of overlap)
        if frame_id <= self.last_frame_id:
            self.frames_skipped += 1
            return
        self.last_frame_id = frame_id
        
        changed = frame_data.get("changed_regions", {})
        self.frames_processed += 1
        
        # Try template matching first (if available)
        template_results = {}
        if self.card_matcher and "hand" in frame_data:
            # We need the full frame for template matching, not just regions
            # For now stick with OCR + manual labels
            pass
        
        # Initialize state from this frame
        state = TableState(
            timestamp=frame_data.get("ts", time.time()),
            frame_id=frame_id,
        )
        
        # Process hand region
        if changed.get("hand", False) and "hand" in frame_data:
            result = self.ocr.process_region(frame_data["hand"])
            if result["cards"]:
                self.hole_candidates = result["cards"][:2]
        
        # Process board region
        if changed.get("board", False) and "board" in frame_data:
            result = self.ocr.process_region(frame_data["board"])
            if result["cards"]:
                self.board_candidates = result["cards"][:5]
        
        # Process info region (pot, stack)
        if changed.get("info", False) and "info" in frame_data:
            result = self.ocr.process_region(frame_data["info"])
            if result["pot"]:
                self.pot_candidates.append(result["pot"])
                self.pot_candidates = self.pot_candidates[-5:]
        
        # Build current state
        if self.hole_candidates:
            state.hole_cards = self.hole_candidates[:2]
        if self.board_candidates:
            state.board_cards = self.board_candidates[:5]
        if self.pot_candidates:
            state.pot = max(set(self.pot_candidates), key=self.pot_candidates.count)
        
        # Feed to state machine
        analysis = self.state_machine.update(state)
        
        if analysis and analysis.get("state"):
            self._run_analysis(analysis)
    
    def _on_new_hand(self, state: TableState):
        """Callback when a new hand is detected."""
        print(f"\n  🆕 新牌局 @ {datetime.now().strftime('%H:%M:%S')}")
    
    def _on_unknown_cards(self, region_name: str, label: str):
        """Save user-labeled card to template library."""
        if self.card_matcher and label:
            self.card_matcher.label_card(region_name, label, np.zeros((10,10,3), dtype=np.uint8))
            print(f"  ✅ 已记录: {region_name} = {label}")
    
    def _run_analysis(self, analysis: Dict):
        """Run GTO strategy analysis and display results."""
        s = analysis["state"]
        hole_str = analysis["hole"]
        board_str = analysis["board"]
        pot = analysis["pot"]
        street = analysis["street"]
        position = analysis["position"]
        stack = analysis["stack"]
        
        # If no OCR results, show manual input hint
        if not hole_str and not board_str:
            print(f"\n{'─' * 50}")
            print(f"🦈 等待识别卡牌...")
            print(f"💡 提示: 在下面的输入框中输入卡牌信息")
            print(f"   格式: Ah Kh (手牌), Kd 7c 2h (公牌)")
            print(f"   或多个: Ah Kh / Kd 7c 2h")
            print(f"{'─' * 50}")
            sys.stdout.flush()
            return
        
        print(f"\n{'─' * 50}")
        print(f"🃏 手牌: {hole_str or '?'}")
        print(f"📊 街: {street.upper()}")
        if board_str:
            print(f"🃏 公共牌: {board_str}")
        if pot:
            print(f"💰 Pot: {pot}")
        print(f"📍 位置: {position}")
        
        # 《小绿皮书》分析
        if hole_str or board_str:
            gordon_result = self.gordon.analyze_hand(
                hole_str, board_str, pot, stack, position, street
            )
            print(f"📖 {gordon_result['advice']}")
            if gordon_result['texture']:
                print(f"📋 牌面: {gordon_result['texture']}")
            for tip in gordon_result.get('tips', []):
                if tip:
                    print(f"💡 {tip}")
        
        # Run strategy analysis
        try:
            result = self.strategy.analyze_hand(
                hole_str=hole_str,
                board_str=board_str,
                pot=pot,
                stack=stack,
                position=position,
                street=street,
            )
            print(f"📊 胜率: {result.get('equity', '?')}")
            print(f"🎯 建议: {result.get('advice', '?')}")
            
            # AI analysis if available
            if self.ai_advisor and CONFIG["use_ai"]:
                try:
                    ai_result = self.ai_advisor.analyze(
                        hole_str=hole_str,
                        board_str=board_str,
                        pot=pot,
                        stack=stack,
                        position=position,
                        street=street,
                        use_ai=True,
                    )
                    ai_advice = ai_result.get("ai_advice", "")
                    if ai_advice and not ai_advice.startswith("["):
                        print(f"🧠 AI: {ai_advice[:200]}")
                except Exception:
                    pass
        except Exception as e:
            if CONFIG["debug"]:
                print(f"  ⚠️ Strategy error: {e}")
        
        print(f"{'─' * 50}")
        sys.stdout.flush()


# ═══════════════════════════════════════════
#  Stream Runner
# ═══════════════════════════════════════════

def run_stream_mode():
    """
    Main entry for --stream mode.
    Reads JSON lines from stdin (piped from screen_monitor.py).
    Also accepts manual input for card labeling.
    """
    print("🦈 Deep Shark — 实时监控模式")
    print(f"  ⏱  监听 stdin 流...")
    print(f"  🔍 OCR: {'已就绪' if os.path.exists(CONFIG['ocr_tool']) else '未找到'}")
    print(f"  🧠 AI: {'已启用' if CONFIG['use_ai'] else '未启用'}")
    print(f"  📚 卡牌模板: {'可用' if CARD_MATCHER_AVAILABLE else '不可用'}")
    print()
    print("💡 首次打牌: 输入卡牌让 Deep Shark 学习 (格式: Ah Kh / Kd 7c 2h)")
    print("💡 直接在帧流中输入即可自动识别")
    print()
    
    dispatcher = FrameDispatcher()
    
    line_count = 0
    last_status = time.time()
    card_input_buffer = ""
    
    # Start stdin reader thread for non-blocking input
    # Since we're piped, we process all lines as either JSON or card input
    
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        
        line_count += 1
        
        # Try JSON first (stream frames)
        if line.startswith("{"):
            try:
                frame = json.loads(line)
                if frame.get("type") == "frame":
                    dispatcher.process_frame(frame)
                    
                    # Periodic status
                    now = time.time()
                    if now - last_status > 5:
                        last_status = now
                        state = dispatcher.state_machine.current
                        print(f"  [📡 已接收 {line_count} 帧 | "
                              f"手牌: {state.hole_cards or '待检测'} | "
                              f"公牌: {state.board_cards or '待检测'} | "
                              f"Pot: {state.pot or '待检测'}]",
                              flush=True)
                continue
            except json.JSONDecodeError:
                pass  # Not JSON, fall through to card input
        
        # Treat as card input (manual label)
        line = line.strip().upper()
        
        # Format: "Ah Kh / Kd 7c 2h" or "Ah Kh" or "Kd 7c 2h"
        if '/' in line:
            parts = line.split('/')
            hole_input = parts[0].strip()
            board_input = parts[1].strip() if len(parts) > 1 else ""
        elif len(line.split()) == 2:
            hole_input = line
            board_input = ""
        elif len(line.split()) in [3, 4, 5]:
            hole_input = ""
            board_input = line
        else:
            # Try split at any non-card word
            hole_input = ""
            board_input = line
        
        # Validate and apply
        if hole_input:
            cards = [c.strip() for c in hole_input.split()]
            valid = [c for c in cards if parse_card(c)]
            if len(valid) >= 2:
                dispatcher.hole_candidates = valid[:2]
                print(f"  ✅ 手牌: {' '.join(valid[:2])}")
        
        if board_input:
            cards = [c.strip() for c in board_input.split()]
            valid = [c for c in cards if parse_card(c)]
            if 3 <= len(valid) <= 5:
                dispatcher.board_candidates = valid[:5]
                print(f"  ✅ 公共牌: {' '.join(valid[:5])}")
        
        sys.stdout.flush()


# ═══════════════════════════════════════════
#  Interactive Manual Mode
# ═══════════════════════════════════════════

def run_interactive_mode():
    """Manual input mode (same as before, but updated)."""
    from core.strategy import StrategyAdvisor
    
    advisor = StrategyAdvisor()
    ai = AIPokerAdvisor() if CONFIG["use_ai"] else None
    
    print("\n📝 手动输入模式")
    print("输入牌局信息，每项回车确认，留空跳过/自动推断\n")
    
    try:
        while True:
            hole = input("手牌 (如 Ah Kh): ").strip()
            if not hole:
                print("再见！")
                break
            
            board = input("公共牌 (如 Kd 7c 2h): ").strip()
            pot_str = input("Pot 大小 (如 20): ").strip()
            pos = input("位置 (BTN/CO/MP/UTG/SB/BB): ").strip().upper() or "BTN"
            street = input("街 (preflop/flop/turn/river): ").strip().lower() or (
                "preflop" if not board else 
                "flop" if len(board.split()) == 3 else
                "turn" if len(board.split()) == 4 else "river"
            )
            
            pot = float(pot_str) if pot_str else 12.0
            
            result = advisor.analyze_hand(
                hole_str=hole, board_str=board,
                pot=pot, stack=100,
                position=pos, street=street,
            )
            
            print(f"\n{'─' * 50}")
            print(f"🃏 {hole}")
            print(f"📊 {result.get('equity', '?')}")
            print(f"🎯 {result.get('advice', '?')}")
            print(f"{'─' * 50}\n")
            
            if ai and CONFIG["use_ai"]:
                ai_result = ai.analyze(
                    hole_str=hole, board_str=board,
                    pot=pot, stack=100,
                    position=pos, street=street,
                    use_ai=True,
                )
                ai_advice = ai_result.get("ai_advice", "")
                if ai_advice and not ai_advice.startswith("["):
                    print(f"🧠 {ai_advice[:200]}\n")
    
    except KeyboardInterrupt:
        print("\n再见！")


# ═══════════════════════════════════════════
#  Entry
# ═══════════════════════════════════════════

def main():
    args = sys.argv[1:]
    
    if "--stream" in args:
        run_stream_mode()
    elif "--test" in args:
        run_test_mode()
    else:
        run_interactive_mode()


def run_test_mode():
    """Run all preset test scenarios."""
    from core.strategy import StrategyAdvisor
    advisor = StrategyAdvisor()
    
    print("🦈 Deep Shark — 测试模式\n")
    
    tests = [
        ("AKs BTN", "Ah Kh", "", 1.5, "BTN", "preflop"),
        ("AA UTG", "Ac As", "", 1.5, "UTG", "preflop"),
        ("AKs TPTK", "Ah Kh", "Kd 7c 2h", 20, "BTN", "flop"),
        ("JTs 听顺", "Jh Th", "Qd 9h 2c", 15, "CO", "flop"),
        ("72o 空气", "7h 2c", "Kd Qd Jc", 30, "BB", "flop"),
    ]
    
    for label, hole, board, pot, pos, street in tests:
        print(f"\n── {label} ──")
        result = advisor.analyze_hand(
            hole_str=hole, board_str=board,
            pot=pot, stack=100,
            position=pos, street=street,
        )
        print(f"  Hand: {result.get('hand_name', '?')}")
        print(f"  Equity: {result.get('equity', '?')}")
        print(f"  Action: {result.get('advice', '?')[:200]}")


if __name__ == '__main__':
    main()
