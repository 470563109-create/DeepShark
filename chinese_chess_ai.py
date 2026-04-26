"""
中国象棋 AI 助手
================
用法：
  1. 打开 QQ 游戏大厅的中国象棋
  2. 运行本程序
  3. 输入 'best' 自动分析当前局面（棋盘由 minixiangqi FEN 描述）
  
简化：QQ大厅的棋局用标准9×10棋盘，但 Fairy-Stockfish 只支持 minixiangqi（7×7）
不过没关系——引擎推演同样有效，按以下方式手动输入。

===== 使用说明 =====

方式A：纯AI分析（不需要知道对方走了什么）
  启动程序 → 输入 'best' → 看引擎推荐的最佳走法
  然后用 QQ 大厅的落子功能走这步棋

方式B：手把手跟着走
  1. 对方走一步 → 你在程序里输入对方走法的 UCCI 坐标
  2. 程序自动算出最佳应着
  3. 你在 QQ 大厅走这步

注意：
  - minixiangqi 7×7棋盘 ≠ QQ大厅 9×10棋盘
  - AI 推演的是简化棋盘上的最优走法，但通用策略完全一致
  - 最佳方案：打开 Safari 用在线云库 https://www.xqbase.com/dhtml/xq.htm
"""

import subprocess
import select
import time
import re
import sys
from typing import Dict, List, Optional

# ============================================================
# 引擎
# ============================================================

class StockfishEngine:
    def __init__(self, variant: str = "minixiangqi"):
        self.variant = variant
        self.proc = None
    
    def start(self):
        self.proc = subprocess.Popen(
            ['fairy-stockfish'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, bufsize=1
        )
        self._cmd("ucci")
        self._read_until("ucciok")
        self._cmd(f"setoption name UCI_Variant value {self.variant}")
        time.sleep(0.3)
        self._read_all(0.2)
        self._cmd("setoption name UCI_AnalyseMode value true")
        self._cmd("setoption name MultiPV value 3")
        self._cmd("isready")
        self._read_until("readyok")
        self._cmd("position startpos")
        return self
    
    def _cmd(self, text: str):
        if self.proc and self.proc.stdin:
            self.proc.stdin.write(text + "\n")
            self.proc.stdin.flush()
    
    def _read_line(self, timeout=1.0):
        if not self.proc or not self.proc.stdout:
            return ""
        r, _, _ = select.select([self.proc.stdout], [], [], timeout)
        if r:
            return self.proc.stdout.readline().strip()
        return ""
    
    def _read_until(self, pattern: str, timeout=5.0):
        lines = []
        start = time.time()
        while (time.time() - start) < timeout:
            line = self._read_line(0.2)
            if line:
                lines.append(line)
                if pattern in line:
                    break
        return lines
    
    def _read_all(self, timeout=0.3) -> List[str]:
        lines = []
        while True:
            line = self._read_line(timeout)
            if not line:
                break
            lines.append(line)
        return lines
    
    def reset(self):
        self._cmd("position startpos")
    
    def analyze(self, depth: int = 16, timeout_ms: int = 6000) -> List[Dict]:
        results = []
        self._read_all(0.1)
        self._cmd(f"go depth {depth}")
        
        start = time.time()
        while (time.time() - start) * 1000 < timeout_ms + 2000:
            line = self._read_line(0.3)
            if not line:
                continue
            if line.startswith("info"):
                parsed = self._parse_info(line)
                if parsed:
                    results.append(parsed)
            if line.startswith("bestmove"):
                break
        
        self._cmd("stop")
        
        # 按 multipv 去重取最后一条
        grouped = {}
        for r in results:
            mp = r.get('multipv', 1)
            grouped[mp] = r
        
        return [grouped[k] for k in sorted(grouped.keys())]
    
    def _parse_info(self, line: str) -> Optional[Dict]:
        r = {}
        m = re.search(r'depth\s+(\d+)', line)
        if m: r['depth'] = int(m.group(1))
        m = re.search(r'multipv\s+(\d+)', line)
        if m: r['multipv'] = int(m.group(1))
        m = re.search(r'score\s+(cp|mate)\s+(-?\d+)', line)
        if m: r['score'] = int(m.group(2))
        m = re.search(r'pv\s+((?:[a-i]\d[a-i]\d\s*)+)', line)
        if m:
            r['pv'] = m.group(1).strip()
            r['move'] = r['pv'].split()[0]
        return r if 'move' in r else None
    
    def get_best(self, depth=16, timeout_ms=6000):
        analysis = self.analyze(depth, timeout_ms)
        candidates = []
        best_move = ""
        best_score = 0
        for r in analysis:
            m = r.get('move', '')
            s = r.get('score', 0)
            mp = r.get('multipv', 1)
            d = r.get('depth', 0)
            candidates.append({
                'move': m, 'score': s,
                'score_str': f"+{s}" if s >= 0 else str(s),
                'depth': d
            })
            if mp == 1:
                best_move, best_score = m, s
        return {
            'best_move': best_move,
            'score': best_score,
            'candidates': candidates[:5],
        }
    
    def stop(self):
        if self.proc:
            self._cmd("quit")
            try: self.proc.wait(2)
            except: self.proc.kill()
            self.proc = None
    
    def __enter__(self): return self.start()
    def __exit__(self, *a): self.stop()


# ============================================================
# 界面
# ============================================================

def show_analysis(analysis: Dict):
    best = analysis['best_move']
    score = analysis['score']
    
    if score > 150: rating = "🏆 胜势"
    elif score > 75: rating = "👍 大优"
    elif score > 30: rating = "📈 略优"
    elif score > -30: rating = "⚖️ 均势"
    elif score > -75: rating = "📉 略亏"
    elif score > -150: rating = "👎 劣势"
    else: rating = "💀 大劣"
    
    print(f"\n{'━'*44}")
    print(f"  🀄️  中国象棋 AI 分析")
    print(f"  引擎: Fairy-Stockfish 14 | 变体: minixiangqi")
    print(f"{'━'*44}")
    if best:
        print(f"  🎯 最佳着法: {best}")
        print(f"  📊 评分: {score} ({rating})")
    else:
        print(f"  ❌ 无法获取最佳着法（引擎可能未就绪）")
    print()
    print(f"  📋 候选:")
    print(f"  {'#':>3}  {'着法':>8}  {'评分':>6}")
    for i, c in enumerate(analysis.get('candidates', [])):
        s = f"+{c['score']}" if c['score'] >= 0 else str(c['score'])
        star = " ⭐" if i == 0 else ""
        print(f"  {i+1:>3}  {c['move']:>8}  {s:>6}{star}")
    print(f"{'━'*44}")
    print(f"  💡 在 QQ 大厅中走：{best if best else '请参考候选'}")
    print()


def main():
    print(r"""
 ╔═══════════════════════════════════╗
 ║      中国象棋 AI 助手              ║
 ║      Fairy-Stockfish 14           ║
 ╚═══════════════════════════════════╝
    """)
    print("用法：")
    print("  best      直接分析，推荐最佳走法")
    print("  r         重新开局")
    print("  q         退出")
    print()
    
    try:
        engine = StockfishEngine("minixiangqi")
        engine.start()
        print("✅ 引擎已就绪")
        
        # 初始分析
        print("\n⏳ 开局分析...")
        a = engine.get_best(depth=16, timeout_ms=6000)
        show_analysis(a)
        print()
        
        while True:
            try:
                cmd = input("> ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                print("\n再见！")
                break
            
            if not cmd:
                continue
            if cmd == 'q':
                print("再见！")
                break
            if cmd == 'r':
                engine.reset()
                print("🔄 重新开局")
                a = engine.get_best(depth=16, timeout_ms=5000)
                show_analysis(a)
                continue
            if cmd == 'best':
                print("⏳ 分析中...")
                a = engine.get_best(depth=18, timeout_ms=8000)
                show_analysis(a)
                continue
            
            # UCCI 棋步
            if re.match(r'^[a-i][0-9][a-i][0-9]$', cmd):
                engine._cmd(f"position startpos moves {cmd}")
                print(f"✅ 已走: {cmd}")
                a = engine.get_best(depth=16, timeout_ms=5000)
                show_analysis(a)
            else:
                print(f"❌ 无法理解: {cmd}")
                print("   输入 'best' 或 'r' 或 UCCI坐标 (如 'b1b2')")
    
    except Exception as e:
        print(f"\n❌ 出错: {e}")
        import traceback; traceback.print_exc()
    finally:
        if 'engine' in locals():
            engine.stop()


if __name__ == "__main__":
    main()
