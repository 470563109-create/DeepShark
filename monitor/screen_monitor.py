"""
Deep Shark 🦈 — Real-time Screen Monitor (Python + PyObjC)
===========================================================

Uses CoreGraphics CGDisplayStream via PyObjC for real-time screen capture.
No external Swift binary needed. No screen recording permission popup 
(because Quartz/CoreGraphics screen capture works without it on macOS).

Architecture:
  Time-based CGDisplayCapture → pixel hash change detection → region crop
  → base64 PNG → stdout JSON (one line per changed frame)

Usage:
  python3 screen_monitor.py [--find-window "iPhone"] [--interval 0.1]
  Pipe into live_server.py:
    python3 screen_monitor.py --find-window "iPhone" | python3 -u live_server.py --stream
"""

import os
import sys
import time
import json
import struct
import base64
import io
import subprocess
import threading
from typing import Optional, Dict, List, Tuple
from datetime import datetime

# PyObjC imports
import Quartz
from Quartz.CoreGraphics import (
    CGDisplayBounds,
    CGMainDisplayID,
    CGDisplayCreateImage,
    CGRectMake,
    CGRectGetWidth,
    CGRectGetHeight,
    CGImageGetWidth,
    CGImageGetHeight,
    CGImageGetBytesPerRow,
    CGImageGetBitsPerPixel,
    CGImageGetColorSpace,
    CGImageGetDataProvider,
    CGDataProviderCopyData,
)

# Use PIL for image processing and PNG encoding
from PIL import Image


# ═══════════════════════════════════════════
#  Configuration
# ═══════════════════════════════════════════

CONFIG = {
    "min_interval": 0.1,           # ~10 fps processing
    "change_threshold": 0.01,      # 1% pixel change = trigger
    "debug": False,
    "region": None,                # (x, y, w, h) or None = full screen
    "window_name": None,           # Auto-find window
}


# ═══════════════════════════════════════════
#  Window Detection
# ═══════════════════════════════════════════

def find_window(named: str) -> Optional[Tuple[int, int, int, int]]:
    """Find window position by name using AppleScript."""
    script = f"""
    tell application "System Events"
        set procs to every process whose background only is false
        repeat with proc in procs
            try
                set wins to every window of proc
                repeat with win in wins
                    set n to name of win
                    if n contains "{named}" then
                        set pos to position of win
                        set sz to size of win
                        return (item 1 of pos as text) & "," & (item 2 of pos as text) & "," & (item 1 of sz as text) & "," & (item 2 of sz as text)
                    end if
                end repeat
            end try
        end repeat
        return ""
    end tell
    """
    try:
        result = subprocess.run(['osascript', '-e', script],
                              capture_output=True, text=True, timeout=5)
        parts = result.stdout.strip().split(',')
        if len(parts) == 4:
            return tuple(int(p) for p in parts)
    except:
        pass
    return None


# ═══════════════════════════════════════════
#  Screen Capture (no disk I/O)
# ═══════════════════════════════════════════

def capture_display_image(display_id: int,
                          region: Optional[Tuple[int, int, int, int]] = None) -> Optional[Image.Image]:
    """
    Capture screen to PIL Image. Works via CoreGraphics.
    No screen recording permission needed on macOS < 15, 
    but on macOS 26 this may need it.
    """
    try:
        cg_image = CGDisplayCreateImage(display_id)
        if cg_image is None:
            return None
        
        # Convert CGImage to PIL Image
        width = CGImageGetWidth(cg_image)
        height = CGImageGetHeight(cg_image)
        bpr = CGImageGetBytesPerRow(cg_image)
        provider = CGImageGetDataProvider(cg_image)
        raw_data = CGDataProviderCopyData(provider)
        if raw_data is None:
            return None
        
        pil_img = Image.frombuffer(
            "RGBA", (width, height), raw_data, "raw", "BGRA", bpr,
        )
        
        if region:
            x, y, w, h = region
            pil_img = pil_img.crop((x, y, x + w, y + h))
        
        return pil_img
    
    except Exception as e:
        if CONFIG["debug"]:
            print(f"  ⚠️ Capture error: {e}", file=sys.stderr)
        return None


# ═══════════════════════════════════════════
#  Pixel Hash for Change Detection
# ═══════════════════════════════════════════

def image_hash(img: Image.Image) -> int:
    """Fast perceptual hash via downsampled pixel checks."""
    # Downsample to 64x64
    small = img.resize((64, 64), Image.LANCZOS)
    # Use getpixel iteration to avoid deprecation
    pixels = [small.getpixel((x, y)) for y in range(64) for x in range(64)]
    
    h = 0
    for i, pixel in enumerate(pixels):
        if isinstance(pixel, tuple):
            r, g, b = pixel[:3]
        else:
            r = g = b = pixel
        h ^= (r << 42) ^ (g << 21) ^ b
        h = (h << 1) | (h >> 63)
    
    return h


def region_hashes(img: Image.Image) -> Dict[str, int]:
    """Compute hashes for full image + 3 poker regions."""
    w, h = img.size
    
    hashes = {
        "full": image_hash(img),
    }
    
    # Hand cards: bottom 65-85%
    if h > 0:
        hand_region = img.crop((0, int(h * 0.65), w, int(h * 0.85)))
        hashes["hand"] = image_hash(hand_region)
    
    # Board cards: 28-42%
    if h > 0:
        board_region = img.crop((0, int(h * 0.28), w, int(h * 0.42)))
        hashes["board"] = image_hash(board_region)
    
    # Info bar: 85-95%
    if h > 0:
        info_region = img.crop((0, int(h * 0.85), w, int(h * 0.95)))
        hashes["info"] = image_hash(info_region)
    
    return hashes


# ═══════════════════════════════════════════
#  Image → base64 PNG
# ═══════════════════════════════════════════

def img_to_base64(img: Image.Image) -> str:
    """Convert PIL Image to single-line base64 PNG."""
    buf = io.BytesIO()
    img.save(buf, format='PNG', optimize=True)
    return base64.b64encode(buf.getvalue()).decode().replace('\n', '').replace('\r', '')


# ═══════════════════════════════════════════
#  Main Monitor Loop
# ═══════════════════════════════════════════

class ScreenMonitor:
    """Real-time screen capture with change detection."""
    
    def __init__(self):
        self.display_id = CGMainDisplayID()
        self.last_hashes: Dict[str, int] = {}
        self.frame_id = 0
        self.last_process_time = 0.0
        self.region: Optional[Tuple[int, int, int, int]] = None
    
    def setup(self):
        """Initialize and locate target window/region."""
        display_id = self.display_id
        bounds = CGDisplayBounds(display_id)
        screen_w = int(CGRectGetWidth(bounds))
        screen_h = int(CGRectGetHeight(bounds))
        
        if CONFIG["window_name"]:
            pos = find_window(CONFIG["window_name"])
            if pos:
                self.region = pos
                print(f"[DS] Found window '{CONFIG['window_name']}': {pos}", file=sys.stderr)
            else:
                print(f"[DS] Window not found, full screen", file=sys.stderr)
                self.region = (0, 0, screen_w, screen_h)
        elif CONFIG["region"]:
            self.region = tuple(CONFIG["region"])
        else:
            self.region = (0, 0, screen_w, screen_h)
        
        fps = 1.0 / CONFIG["min_interval"]
        print(f"[DS] Monitor started: {self.region[2]}x{self.region[3]} @ {fps:.1f}fps", file=sys.stderr)
    
    def capture_frame(self) -> Optional[Image.Image]:
        """Capture a single frame."""
        return capture_display_image(self.display_id, self.region)
    
    def process_frame(self, img: Image.Image) -> Optional[Dict]:
        """
        Process one frame: hash check → encode changed regions.
        Returns JSON-serializable dict or None if no change.
        """
        now = time.time()
        if now - self.last_process_time < CONFIG["min_interval"]:
            return None
        self.last_process_time = now
        
        self.frame_id += 1
        w, h = img.size
        
        hashes = region_hashes(img)
        
        # Quick dedup
        if hashes.get("hand", 0) == self.last_hashes.get("hand", 0) and \
           hashes.get("board", 0) == self.last_hashes.get("board", 0) and \
           hashes.get("info", 0) == self.last_hashes.get("info", 0):
            return None  # No meaningful change
        
        hand_changed = hashes.get("hand", 0) != self.last_hashes.get("hand", 0)
        board_changed = hashes.get("board", 0) != self.last_hashes.get("board", 0)
        info_changed = hashes.get("info", 0) != self.last_hashes.get("info", 0)
        self.last_hashes = hashes
        
        if not (hand_changed or board_changed or info_changed):
            return None
        
        output = {
            "type": "frame",
            "id": self.frame_id,
            "ts": now,
            "changed_regions": {
                "hand": hand_changed,
                "board": board_changed,
                "info": info_changed,
            },
        }
        
        # Encode changed regions only
        if hand_changed:
            region = img.crop((0, int(h * 0.65), w, int(h * 0.85)))
            output["hand"] = img_to_base64(region)
        
        if board_changed:
            region = img.crop((0, int(h * 0.28), w, int(h * 0.42)))
            output["board"] = img_to_base64(region)
        
        if info_changed:
            region = img.crop((0, int(h * 0.85), w, int(h * 0.95)))
            output["info"] = img_to_base64(region)
        
        if CONFIG["debug"]:
            tags = ("H" if hand_changed else "") + \
                   ("B" if board_changed else "") + \
                   ("I" if info_changed else "")
            print(f"[DS] Frame #{self.frame_id} [{tags}] {w}x{h}", file=sys.stderr)
        
        return output


# ═══════════════════════════════════════════
#  Try multiple capture backends
# ═══════════════════════════════════════════

def try_avfoundation_capture() -> bool:
    """
    Try to use AVFoundation AVCaptureScreenInput as fallback.
    Returns True if successful.
    """
    try:
        import AVFoundation
        import AppKit
        
        # This needs screen recording permission too
        # But it's worth trying as a more modern API
        return False
    except:
        return False


def try_quartz_capture() -> bool:
    """Test if CoreGraphics screen capture works."""
    try:
        display_id = CGMainDisplayID()
        cg_image = CGDisplayCreateImage(display_id)
        if cg_image is not None:
            return True
        return False
    except Exception as e:
        print(f"[DS] Quartz capture failed: {e}", file=sys.stderr)
        return False


# ═══════════════════════════════════════════
#  Main
# ═══════════════════════════════════════════

def main():
    args = sys.argv[1:]
    
    # Parse args
    i = 0
    while i < len(args):
        if args[i] == "--find-window":
            i += 1
            if i < len(args):
                CONFIG["window_name"] = args[i]
        elif args[i] == "--region":
            i += 1
            if i < len(args):
                parts = [int(x) for x in args[i].split(',')]
                if len(parts) == 4:
                    CONFIG["region"] = parts
        elif args[i] == "--interval":
            i += 1
            if i < len(args):
                CONFIG["min_interval"] = max(0.05, float(args[i]))
        elif args[i] == "--debug":
            CONFIG["debug"] = True
        elif args[i] == "--help" or args[i] == "-h":
            print("Usage: screen_monitor.py [--find-window NAME] [--interval SEC] [--debug]")
            return 0
        i += 1
    
    # Test capture backends
    print("[DS] Testing capture backends...", file=sys.stderr)
    
    if try_quartz_capture():
        print("[DS] Using CoreGraphics backend", file=sys.stderr)
    else:
        # Try SCK via subprocess to Swift binary
        print("[DS] CoreGraphics not available, trying Swift SCK...", file=sys.stderr)
        stream_tool = "/tmp/deepshark_stream"
        if os.path.exists(stream_tool):
            print("[DS] Falling through to Swift binary path", file=sys.stderr)
            _run_swift_stream(args)
            return
        else:
            print("[DS] No capture backend available!", file=sys.stderr)
            return 1
    
    # Initialize monitor
    monitor = ScreenMonitor()
    monitor.setup()
    
    print("[DS] Capture running. Outputting JSON to stdout...", file=sys.stderr)
    sys.stderr.flush()
    
    # Main loop
    try:
        while True:
            img = monitor.capture_frame()
            if img is None:
                print("[DS] Capture returned None, retrying...", file=sys.stderr)
                time.sleep(0.5)
                continue
            
            result = monitor.process_frame(img)
            if result:
                line = json.dumps(result, ensure_ascii=False)
                print(line)
                sys.stdout.flush()
            else:
                # Yield CPU when nothing changes
                time.sleep(CONFIG["min_interval"] * 0.5)
    
    except KeyboardInterrupt:
        print("[DS] Stopped", file=sys.stderr)
    except Exception as e:
        print(f"[DS] Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)


def _run_swift_stream(args):
    """Fallback: run the Swift SCK binary."""
    import subprocess
    cmd = ["/tmp/deepshark_stream"] + [a for a in args if a != "--python-fallback"]
    print(f"[DS] Launching: {' '.join(cmd)}", file=sys.stderr)
    proc = subprocess.Popen(cmd, stdout=sys.stdout, stderr=sys.stderr)
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()


if __name__ == "__main__":
    main()
