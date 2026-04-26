"""
Deep Shark 🦈 — Card Color Matcher
===================================

纯像素颜色匹配方案，专为 AA Poker 30×30 图形渲染卡牌设计。
不需要冷启动，识别基于 HSV 颜色特征 + 花色检测。

原理：
  每张卡牌左上角有固定的花色符号（红心/方块/黑桃/梅花）
  和数字（A/K/Q/J/10/...）。对于30px小卡牌：
  
  1. 取卡牌像素的中心区域 → 匹配数字纹理
  2. 检测卡牌左侧/上方的红色/黑色像素 → 判断花色
  3. 用 HSV 颜色直方图做综合匹配
"""

import os
import json
import base64
import time
import hashlib
from typing import Dict, List, Optional, Tuple, Set
from dataclasses import dataclass, asdict

import cv2
import numpy as np
from PIL import Image


# ═══════════════════════════════════════════
#  配置
# ═══════════════════════════════════════════

TEMPLATE_DIR = os.path.expanduser("~/.deepshark")
TEMPLATE_FILE = os.path.join(TEMPLATE_DIR, "card_templates.json")
os.makedirs(TEMPLATE_DIR, exist_ok=True)

# 标准扑克花色颜色定义 (HSV 范围)
COLOR_RANGES = {
    'red': [   # 红心♥ / 方块♦ — 红色
        ([0, 50, 50], [10, 255, 255]),     # 红色范围1
        ([160, 50, 50], [180, 255, 255]),  # 红色范围2
    ],
    'black': [  # 黑桃♠ / 梅花♣ — 深色
        ([0, 0, 0], [180, 50, 100]),       # 深灰/黑色
    ],
    'white': [  # 卡牌背景
        ([0, 0, 100], [180, 30, 255]),     # 白色/浅灰
    ],
    'green': [  # 牌桌背景
        ([35, 50, 50], [85, 255, 200]),    # 绿色
    ],
}

# 数字/字母的简单像素匹配模板
# 对30×30卡牌，我们直接取中心区域的颜色强度分布直方图
# 作为"指纹"，不尝试OCR具体数字

ALL_RANKS = ['A', 'K', 'Q', 'J', '10', '9', '8', '7', '6', '5', '4', '3', '2']
ALL_SUITS = ['h', 'd', 's', 'c']
SUIT_NAMES = {'h': '♥', 'd': '♦', 's': '♠', 'c': '♣'}
SUIT_COLORS = {'h': 'red', 'd': 'red', 's': 'black', 'c': 'black'}


# ═══════════════════════════════════════════
#  HSV 颜色直方图匹配
# ═══════════════════════════════════════════

def hsv_histogram(img: np.ndarray) -> np.ndarray:
    """Extract normalized HSV histogram from card image."""
    # 已经是灰度图就转三通道
    if len(img.shape) == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    
    # H: 0-180 (180 bins), S: 0-255 (32 bins), V: 0-255 (32 bins)
    hist_h = cv2.calcHist([hsv], [0], None, [36], [0, 180])
    hist_s = cv2.calcHist([hsv], [1], None, [16], [0, 256])
    hist_v = cv2.calcHist([hsv], [2], None, [16], [0, 256])
    
    # 归一化
    hist_h = cv2.normalize(hist_h, hist_h).flatten()
    hist_s = cv2.normalize(hist_s, hist_s).flatten()
    hist_v = cv2.normalize(hist_v, hist_v).flatten()
    
    return np.concatenate([hist_h, hist_s, hist_v])


def histogram_similarity(h1: np.ndarray, h2: np.ndarray) -> float:
    """Compare two histograms using correlation."""
    return cv2.compareHist(h1.astype(np.float32), h2.astype(np.float32), 
                           cv2.HISTCMP_CORREL)


# ═══════════════════════════════════════════
#  花色检测
# ═══════════════════════════════════════════

def detect_color_in_region(roi: np.ndarray, color_name: str) -> float:
    """
    Return fraction of pixels matching the given color in ROI.
    color_name: 'red', 'black', 'white', 'green'
    """
    if roi.size == 0:
        return 0.0
    
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    ranges = COLOR_RANGES[color_name]
    
    mask = np.zeros(roi.shape[:2], dtype=np.uint8)
    for low, high in ranges:
        l = np.array(low, dtype=np.uint8)
        h = np.array(high, dtype=np.uint8)
        m = cv2.inRange(hsv, l, h)
        mask = cv2.bitwise_or(mask, m)
    
    return float(mask.sum()) / (roi.shape[0] * roi.shape[1])


def detect_suit(img: np.ndarray) -> Tuple[str, float]:
    """
    Detect card suit from image.
    Returns (suit_char, confidence).
    suit_char: 'h'(heart), 'd'(diamond), 's'(spade), 'c'(club)
    
    Check center-upper region for red (♥♦) vs black (♠♣).
    Red=red pixels, Black=dark pixels.
    """
    h, w = img.shape[:2]
    
    # 检查卡牌左上角 40% 区域（花色通常在此）
    top_left = img[:max(h//2, 5), :max(w//2, 5)]
    
    red_ratio = detect_color_in_region(top_left, 'red')
    black_ratio = detect_color_in_region(top_left, 'black')
    white_ratio = detect_color_in_region(top_left, 'white')
    
    if red_ratio > 0.05:  # 有明显红色
        # 红色花色: 红心 vs 方块 — 很难区分，暂统一用 'h'
        return ('h', red_ratio)
    elif black_ratio > white_ratio:  # 深色居多
        return ('s', max(black_ratio, 0.01))
    else:
        return ('?', 0.0)


# ═══════════════════════════════════════════
#  像素指纹匹配
# ═══════════════════════════════════════════

def pixel_fingerprint(img: np.ndarray) -> str:
    """
    Create compact pixel fingerprint from card image.
    Resize to 16x16, take average of 2x2 blocks → 8x8 signature.
    Encode as base64.
    """
    small = cv2.resize(img, (16, 16))
    # 3-channel to 1-channel gray
    if len(small.shape) == 3:
        small = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    
    # 8x8 blocks (2x2 per block)
    blocks = small.reshape(8, 2, 8, 2).mean(axis=(1, 3))
    
    # Normalize to 0-255
    block_range = max(blocks.max() - blocks.min(), 1)
    blocks = ((blocks - blocks.min()) / block_range * 255).astype(np.uint8)
    
    return base64.b64encode(blocks.tobytes()).decode()


def fingerprint_similarity(fp1: str, fp2: str) -> float:
    """Compare two pixel fingerprints (normalized correlation)."""
    b1 = np.frombuffer(base64.b64decode(fp1), dtype=np.uint8)
    b2 = np.frombuffer(base64.b64decode(fp2), dtype=np.uint8)
    
    if len(b1) != len(b2):
        return 0.0
    
    # Normalized cross-correlation
    m1, m2 = b1.mean(), b2.mean()
    s1, s2 = max(b1.std(), 0.1), max(b2.std(), 0.1)
    
    corr = ((b1 - m1) * (b2 - m2)).sum() / (len(b1) * s1 * s2)
    return float(max(0.0, min(1.0, corr)))


# ═══════════════════════════════════════════
#  综合判断
# ═══════════════════════════════════════════

def card_to_rank_suit(card: str):
    """Parse 'Ah' → ('A', 'h'), '10c' → ('10', 'c')"""
    card = card.strip().upper()
    if len(card) == 2:
        return card[0], card[1].lower()
    elif len(card) == 3:  # "10s"
        return card[:2], card[2].lower()
    return card, '?'


# ═══════════════════════════════════════════
#  Card Recognizer
# ═══════════════════════════════════════════

class CardRecognizer:
    """
    基于颜色直方图 + 花色检测的卡牌识别器。
    不需要外部模板库即可首次识别：
      - 花色: 通过左上角像素颜色判定（红=♥♦, 黑=♠♣）
      - 数字: 通过卡牌像素指纹与已知模板对比
      - 首次时由用户告知，后续自动匹配
    """
    
    def __init__(self):
        self.templates: Dict[str, dict] = {}  # card_label → {hist, fp, suit}
        self._load()
    
    def _load(self):
        if os.path.exists(TEMPLATE_FILE):
            try:
                with open(TEMPLATE_FILE) as f:
                    self.templates = json.load(f)
                print(f"  📚 卡牌模板: {len(self.templates)} 张")
            except:
                self.templates = {}
    
    def save(self):
        with open(TEMPLATE_FILE, 'w') as f:
            json.dump(self.templates, f, indent=2)
    
    def learn(self, card: str, img: np.ndarray):
        """Learn a new card from its image."""
        rank, suit = card_to_rank_suit(card)
        if suit == '?':
            return
        
        # 提取特征
        hist = hsv_histogram(img)
        fp = pixel_fingerprint(img)
        
        self.templates[card] = {
            'hist': hist.tolist(),
            'fp': fp,
            'suit': suit,
            'rank': rank,
        }
        self.save()
    
    def identify(self, img: np.ndarray) -> Tuple[Optional[str], float]:
        """
        Identify a card image. Returns (card_label, confidence).
        First tries template matching, then falls back to suit-only detection.
        """
        if img.size == 0 or img.shape[0] < 5 or img.shape[1] < 5:
            return None, 0.0
        
        # 确保 3 通道
        if len(img.shape) == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        
        # 检测花色
        detected_suit, suit_conf = detect_suit(img)
        
        if not self.templates:
            # 没有模板，只能检测花色
            if detected_suit != '?':
                return (f'?{detected_suit}', suit_conf)
            return None, 0.0
        
        # 提取待查询的特征
        query_hist = hsv_histogram(img)
        query_fp = pixel_fingerprint(img)
        
        best_match = None
        best_score = 0.0
        
        for label, tmpl in self.templates.items():
            # 花色一致性检查（可选：如果花色都检测不出来，放宽限制）
            suit_ok = True
            if detected_suit != '?' and 'suit' in tmpl:
                # 检测到的花色和模板花色一致
                t_suit = tmpl['suit']
                suit_ok = (detected_suit == t_suit) or \
                          (detected_suit in ('h', 'd') and t_suit in ('h', 'd')) or \
                          (detected_suit in ('s', 'c') and t_suit in ('s', 'c'))
            
            if not suit_ok:
                continue
            
            # 直方图相似度
            t_hist = np.array(tmpl.get('hist', []), dtype=np.float32)
            hist_score = histogram_similarity(query_hist, t_hist) if len(t_hist) > 0 else 0
            
            # 指纹相似度
            t_fp = tmpl.get('fp', '')
            fp_score = fingerprint_similarity(query_fp, t_fp) if t_fp else 0
            
            # 综合评分：直方图60% + 指纹40%
            combined = hist_score * 0.6 + fp_score * 0.4
            
            if combined > best_score:
                best_score = combined
                best_match = label
        
        return (best_match, best_score) if best_score > 0.5 else (detected_suit, suit_conf)


# ═══════════════════════════════════════════
#  卡牌区域定位
# ═══════════════════════════════════════════

class CardRegionLocator:
    """
    在屏幕截图中定位卡牌区域。
    基于 AA Poker 网页版布局（iPhone 镜像）。
    """
    
    # 已知的卡牌位置 (针对 iPhone 镜像 1320×2868)
    # 后期可支持自动检测
    POSITIONS_1320 = {
        # 手牌 (底部)
        "hand_left":  (74, 2060, 165, 2140),    # (x1, y1, x2, y2)
        "hand_right": (1158, 2060, 1248, 2140),
        # 公牌 (中部) 
        "board_1":    (586, 830, 617, 900),
        "board_2":    (702, 830, 738, 900),
        "board_3":    (800, 830, 831, 900),
        "board_4":    (825, 830, 856, 900),        # 需要实测校正
        "board_5":    (858, 830, 889, 900),
    }
    
    def __init__(self, debug: bool = False):
        self.debug = debug
        self.positions: Dict[str, Tuple] = {}
    
    def fit_to_screen(self, width: int, height: int):
        """Scale positions to current screen size."""
        sx = width / 1320.0
        sy = height / 2868.0
        
        self.positions = {}
        for name, (x1, y1, x2, y2) in self.POSITIONS_1320.items():
            self.positions[name] = (
                int(x1 * sx), int(y1 * sy),
                int(x2 * sx), int(y2 * sy),
            )
    
    def get_cards(self, img: np.ndarray) -> Dict[str, np.ndarray]:
        """Extract all card regions from screenshot."""
        h, w = img.shape[:2]
        self.fit_to_screen(w, h)
        
        regions = {}
        for name, (x1, y1, x2, y2) in self.positions.items():
            if 0 <= x1 < x2 <= w and 0 <= y1 < y2 <= h:
                region = img[y1:y2, x1:x2]
                if region.size > 0:
                    regions[name] = region
        
        return regions


# ═══════════════════════════════════════════
#  游戏状态跟踪器
# ═══════════════════════════════════════════

class GameStateTracker:
    """
    实时跟踪牌局状态。
    检测卡牌变化，匹配模板，自动更新。
    """
    
    def __init__(self):
        self.recognizer = CardRecognizer()
        self.locator = CardRegionLocator()
        self.current_state = {
            'hole': [],       # 手牌 ['Ah', 'Ks']
            'board': [],      # 公牌 ['7d', 'Qd', '5s']
            'changed': [],    # 刚变化的牌
        }
    
    def process_frame(self, img: np.ndarray) -> Dict:
        """处理一帧截图，返回当前牌局状态。"""
        regions = self.locator.get_cards(img)
        
        hole = []
        board = []
        changed = []
        
        for name, card_img in sorted(regions.items()):
            label, conf = self.recognizer.identify(card_img)
            
            if label and conf > 0.35:
                if 'hand' in name:
                    hole.append(label)
                elif 'board' in name:
                    board.append(label)
                
                # 记录变化
                prev = self.current_state.get('hole', []) + self.current_state.get('board', [])
                if label not in prev:
                    changed.append(label)
        
        self.current_state = {
            'hole': hole,
            'board': board,
            'changed': changed,
        }
        
        return self.current_state
    
    def learn_card(self, card: str, img: np.ndarray):
        """手动教授一张卡牌并保存模板。"""
        self.recognizer.learn(card, img)


# ═══════════════════════════════════════════
#  冷启动：从命令行手动标定
# ═══════════════════════════════════════════

def interactive_calibration():
    """
    交互式冷启动：
    从屏幕截图提取所有卡牌区域，让用户逐一标注。
    """
    # 从监控器取当前帧
    from monitor.screen_monitor import capture_display_image
    from Quartz.CoreGraphics import CGMainDisplayID
    
    display_id = CGMainDisplayID()
    print("🦈 Deep Shark — 卡牌识别校准")
    print("=" * 50)
    print()
    print("按 Enter 截取当前画面并识别卡牌")
    print("输入卡牌名如 'Ah' 'Ks' '10d' 来标注未知卡牌")
    print("直接 Enter = 跳过后继续监控")
    print("输入 'done' 退出")
    print()
    
    recognizer = CardRecognizer()
    
    while True:
        input("按 Enter 截屏...")
        
        pil_img = capture_display_image(display_id)
        if pil_img is None:
            print("  ❌ 截屏失败")
            continue
        
        img = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
        
        locator = CardRegionLocator()
        h, w = img.shape[:2]
        locator.fit_to_screen(w, h)
        regions = locator.get_cards(img)
        
        if not regions:
            print(f"  ❌ 未找到卡牌区域 (屏幕 {w}x{h})")
            continue
        
        print(f"\n  检测到 {len(regions)} 个卡牌区域:")
        for name, card_img in sorted(regions.items()):
            label, conf = recognizer.identify(card_img)
            
            if label and conf > 0.4:
                print(f"    ✅ {name}: → {label} (conf={conf:.2f})")
            else:
                # 保存预览
                preview = f"/tmp/ds_unknown_{name}.png"
                cv2.imwrite(preview, card_img)
                print(f"    ❓ {name}: 未知 ({card_img.shape[1]}x{card_img.shape[0]})")
                print(f"       预览: {preview}")

    
    print("  💾 已保存模板库")


def train_from_arguments(hole_str: str = "", board_str: str = ""):
    """
    命令行训练模式：
      python3 card_matcher.py --train "Ah Kh" "7d Qd 5s 4d 9h"
    """
    from monitor.screen_monitor import capture_display_image
    from Quartz.CoreGraphics import CGMainDisplayID
    
    print("🦈 Deep Shark — 卡牌快速训练")
    print("=" * 50)
    
    display_id = CGMainDisplayID()
    pil_img = capture_display_image(display_id)
    if pil_img is None:
        # 回退到桌面截图
        import glob
        desktop = os.path.expanduser("~/Desktop")
        screenshots = sorted(glob.glob(os.path.join(desktop, "微信图片*")))
        if not screenshots:
            print("❌ 无法截屏且桌面无截图")
            return
        
        fpath = screenshots[-1]
        pil_img = Image.open(fpath)
        print(f"使用桌面截图: {os.path.basename(fpath)}")
    
    img = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
    h, w = img.shape[:2]
    
    print(f"屏幕: {w}x{h}")
    
    recognizer = CardRecognizer()
    locator = CardRegionLocator()
    locator.fit_to_screen(w, h)
    regions = locator.get_cards(img)
    
    hand_cards = hole_str.upper().split() if hole_str else []
    board_cards = board_str.upper().split() if board_str else []
    
    hand_idx = 0
    board_idx = 0
    
    for name, card_img in sorted(regions.items()):
        if 'hand' in name and hand_idx < len(hand_cards):
            card = hand_cards[hand_idx]
            recognizer.learn(card, card_img)
            print(f"  ✅ {name} → {card} ({card_img.shape[1]}x{card_img.shape[0]})")
            hand_idx += 1
        elif 'board' in name and board_idx < len(board_cards):
            card = board_cards[board_idx]
            recognizer.learn(card, card_img)
            print(f"  ✅ {name} → {card} ({card_img.shape[1]}x{card_img.shape[0]})")
            board_idx += 1
    
    print(f"\n📚 模板库: {len(recognizer.templates)} 张")


# ═══════════════════════════════════════════
#  主入口
# ═══════════════════════════════════════════

if __name__ == "__main__":
    import sys
    
    if "--train" in sys.argv:
        args = [a for a in sys.argv if not a.startswith('--')]
        hole = args[1] if len(args) > 1 else ""
        board = args[2] if len(args) > 2 else ""
        train_from_arguments(hole, board)
    elif "--calibrate" in sys.argv:
        interactive_calibration()
    else:
        print("用法:")
        print("  python3 card_matcher.py --train 'Ah Kh' '7d Qd 5s'    # 快速训练")
        print("  python3 card_matcher.py --calibrate                    # 交互式校准")
